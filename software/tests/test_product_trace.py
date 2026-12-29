"""大数据岗五项测试：旧包装不变、改删可发现、断链与数据异常分判、并发同码、越权被拒。

全部跑在 MUSHROOM_TEST_DB 指向的临时 sqlite 库，不碰业务库 mushroom_v2。
"""
import os
import threading
import time

import pytest
from sqlalchemy import select

from app import db
from app import product_trace as pt
from app.db import Batch, Record


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv('MUSHROOM_TEST_DB', 'sqlite:///' + str(tmp_path / 'trace.sqlite'))
    db.initialize()
    session = db.Session()
    batch = Batch(code='TRACE-1', name='测试批次', room='测试菌房', org_id=7)
    session.add(batch)
    session.flush()
    for i in range(5):
        session.add(Record(kind='telemetry', batch_id=batch.id, at=time.time(), data={'t': i}))
    session.commit()
    yield session, batch
    session.close()


def pack(session, batch, request_id):
    cutoff, rows = pt.block2(session, batch.id)
    data = pt.block3(session, batch, request_id, cutoff, rows)
    session.commit()
    return data


def package_rows(session):
    return session.scalars(select(Record).where(Record.kind == 'package')).all()


def test_old_package_survives_backfill(ctx):
    session, batch = ctx
    first = pack(session, batch, 'req-0001')
    session.add(Record(kind='harvest', batch_id=batch.id, at=time.time(), data={'weight': 12}))
    session.commit()
    second = pack(session, batch, 'req-0002')

    assert pt.block1(session, batch.id, 'req-0001') == first
    assert pt.verify_package(session, first['code'])['ok'] is True
    assert second['count'] == first['count'] + 1
    assert second['digest'] != first['digest']


def test_modified_or_deleted_record_detected(ctx):
    session, batch = ctx
    data = pack(session, batch, 'req-0001')

    row = session.scalars(select(Record).where(Record.kind == 'telemetry')).first()
    row.data = {'t': 99}
    session.commit()
    report = pt.verify_package(session, data['code'])
    assert report['data_ok'] is False and report['chain_ok'] is True
    assert report['reasons'] == ['DATA_MISMATCH']

    row = session.scalars(select(Record).where(Record.kind == 'telemetry')).first()
    session.delete(row)
    session.commit()
    assert pt.verify_package(session, data['code'])['data_ok'] is False


def test_chain_break_reported_separately(ctx):
    session, batch = ctx
    data = pack(session, batch, 'req-0001')
    row = next(r for r in package_rows(session) if r.key == f'package:{batch.id}:{data["cutoff"]}')
    row.data = dict(row.data, prev='tampered')
    session.commit()

    report = pt.verify_package(session, data['code'])
    assert report['data_ok'] is True and report['chain_ok'] is False
    assert report['reasons'] == ['CHAIN_BREAK']


def test_concurrent_same_request_returns_same_code(ctx):
    session, batch = ctx
    cutoff, rows = pt.block2(session, batch.id)
    barrier, results = threading.Barrier(2), []

    def submit():
        own = db.Session()
        try:
            barrier.wait()
            data = pt.block3(own, batch, 'req-0001', cutoff, rows)
            own.commit()
            results.append((data['code'], data['digest']))
        finally:
            own.close()

    threads = [threading.Thread(target=submit) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(results) == 2 and results[0] == results[1]
    assert len(package_rows(session)) == 2


def test_cross_org_rejected(ctx):
    _, batch = ctx
    with pytest.raises(PermissionError):
        pt.require_scope(batch, 8)
    pt.require_scope(batch, 7)
    pt.require_scope(batch, None)