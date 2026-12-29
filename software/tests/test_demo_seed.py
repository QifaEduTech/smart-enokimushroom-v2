"""Demo initialization must be repeatable and protect unrelated data."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import config, disease, domain
from app.api import router
from app.db import Batch, Record, initialize, transaction
from app.demo_seed import BATCH_CODE, ORG_CODE, ROOM_CODE, SEED_KEY, seed_demo
from app.ops_api import router as ops_router
from app.security import create_admin


@pytest.fixture
def seeded_db(tmp_path, monkeypatch):
    initialize('sqlite:///' + str(tmp_path / 'demo.sqlite'))
    monkeypatch.setattr(config, 'ROOT', tmp_path)
    monkeypatch.setattr(config, 'RUNTIME', tmp_path / 'runtime')
    monkeypatch.setattr(disease, 'RUNTIME', tmp_path / 'runtime')
    create_admin('tester', 'test-password-123')
    yield tmp_path


def counts(db):
    return (db.scalar(select(func.count()).select_from(Batch)),
            db.scalar(select(func.count()).select_from(Record)))


def test_seed_is_idempotent_and_visible_via_api(seeded_db):
    assert seed_demo()['status'] == 'created'
    with transaction() as db:
        batch = db.scalar(select(Batch).where(Batch.code == BATCH_CODE))
        batch_id = batch.id
        assert batch.source == 'simulated' and batch.room_id and batch.org_id
        rows = list(db.scalars(select(Record).where(Record.batch_id == batch_id)))
        telemetry = [r for r in rows if r.kind == 'telemetry']
        assert len(telemetry) == 12 and all(r.data['source'] == 'simulated' for r in telemetry)
        assert all(r.data['quality'] == 'VALID' for r in telemetry)
        event = next(r for r in rows if r.kind == 'disease')
        assert event.data['source'] == 'demo'
        assert (seeded_db / event.data['image_path']).is_file()
        assert any(r.kind == 'alarm' and r.data['source'] == 'demo' for r in rows)
        assert any(r.kind == 'report' and 'simulated' in r.data['sources'] for r in rows)
        before = counts(db)
        # Repeated execution must not restore an intentionally archived batch.
        batch.archived = True
    assert seed_demo()['status'] == 'already_initialized'
    with transaction() as db:
        assert counts(db) == before
        assert db.get(Batch, batch_id).archived

    app = FastAPI()
    app.include_router(router)
    app.include_router(ops_router)
    with TestClient(app) as client:
        login = client.post('/api/auth/login', json={'username': 'tester', 'password': 'test-password-123'})
        client.headers['Authorization'] = 'Bearer ' + login.json()['token']
        listed = client.get('/api/batches').json()
        assert any(b['code'] == BATCH_CODE and b['source'] == 'simulated' for b in listed)
        events = client.get('/api/disease-events', params={'batch_id': batch_id, 'source': 'demo'}).json()
        assert events['total'] == 1
        assert client.get(events['items'][0]['media_url']).status_code == 200


@pytest.mark.parametrize('conflict', ['batch', 'org', 'room'])
def test_conflicting_existing_data_is_preserved(seeded_db, conflict):
    with transaction() as db:
        if conflict == 'batch':
            db.add(Batch(code=BATCH_CODE, name='原有批次', room='原有菌房', source='device', state={}))
        else:
            code = ORG_CODE if conflict == 'org' else ROOM_CODE
            domain.add(db, conflict, {'name': '原有数据'}, key=f'{conflict}:{code}')
        db.flush()
        before = counts(db)
    with pytest.raises(RuntimeError, match='未修改数据'):
        seed_demo()
    with transaction() as db:
        assert counts(db) == before
        assert db.scalar(select(Record).where(Record.key == SEED_KEY)) is None


def test_failed_seed_rolls_back_database_and_created_image(seeded_db, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError('模拟写入失败')
    monkeypatch.setattr(disease, 'save_event', fail)
    with transaction() as db:
        before = counts(db)
    with pytest.raises(RuntimeError, match='模拟写入失败'):
        seed_demo()
    with transaction() as db:
        assert counts(db) == before
    assert not list((seeded_db / 'runtime' / 'uploads').glob('*.png'))


@pytest.mark.parametrize('existing', [False, True])
def test_setup_seeds_only_new_install_and_retries_if_seed_fails(tmp_path, monkeypatch, existing):
    from scripts import manage
    import app.db
    import app.demo_seed
    import app.security

    runtime = tmp_path / 'runtime'
    runtime.mkdir()
    data = runtime / 'mysql-data'
    if existing:
        (data / 'mysql').mkdir(parents=True)
    mysqld = tmp_path / 'mysqld.exe'
    mysqld.touch()
    monkeypatch.setattr(manage, 'RUNTIME', runtime)
    monkeypatch.setattr(manage, 'directories', lambda: None)
    monkeypatch.setattr(manage, 'require_app_stopped', lambda: None)
    monkeypatch.setattr(manage, 'exe', lambda _: mysqld)
    monkeypatch.setattr(manage, 'settings', lambda: {'database': 'test_db', 'db_user': 'test_user',
                        'db_password': 'set', 'mysql_root_password': 'set', 'mysql_port': 13306, 'web_port': 8088})
    monkeypatch.setattr(manage, 'port_open', lambda _: False)
    monkeypatch.setattr(manage, 'start_mysql', lambda **_: None)
    monkeypatch.setattr(manage, 'assert_mysql', lambda: None)
    monkeypatch.setattr(manage, 'migrate', lambda: None)
    monkeypatch.setattr(manage, 'restrict_application', lambda: None)
    monkeypatch.setattr(app.db, 'initialize', lambda: None)
    monkeypatch.setattr(app.security, 'create_admin', lambda *_: False)

    class FakeConnection:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def cursor(self): return self
        def execute(self, *_): pass
    monkeypatch.setattr(manage, 'connection', lambda **_: FakeConnection())

    def initialize_mysql(*_args, **_kwargs):
        (data / 'mysql').mkdir(parents=True)
    monkeypatch.setattr(manage.subprocess, 'run', initialize_mysql)
    calls = []
    def seed():
        calls.append(True)
        if len(calls) == 1:
            raise RuntimeError('模拟初始化中断')
        return {'status': 'created'}
    monkeypatch.setattr(app.demo_seed, 'seed_demo', seed)
    marker = runtime / 'demo-seed.pending'
    if existing:
        manage.prepare()
        assert calls == [] and not marker.exists()
    else:
        with pytest.raises(RuntimeError, match='模拟初始化中断'):
            manage.prepare()
        assert marker.is_file()
        manage.prepare()
        assert len(calls) == 2 and not marker.exists()
        manage.prepare()
        assert len(calls) == 2
