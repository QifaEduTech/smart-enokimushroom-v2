from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from app import product_proof as trace
from app.db import Batch, Record, transaction
from app.domain import add
from app.product_trace_api import router
from app.security import authorized
from test_core import batch, client


@pytest.fixture
def bid(client, monkeypatch):
    from app import report_proof as report_chain
    monkeypatch.setattr(report_chain, 'settings', lambda: {'storage_secret':'test-product-trace'})
    client.app.include_router(router)
    return batch(client)


def submit(c, bid, kind, **fields):
    return c.post(f'/api/product-trace/batches/{bid}/{kind}', json={
        'request_id':str(uuid4()), 'date':'2026-11-24', **fields})


def pack(c, bid):
    return submit(c,bid,'package',lot='DEMO-A',spec='试用装',weight_g=200).raise_for_status().json()['code']


def lookup(c, code):
    return c.get('/api/product-trace/labels/'+code).raise_for_status().json()


def test_pack_lock_and_public_query(client,bid):
    submit(client,bid,'harvest',grade='一级',weight_g=1000).raise_for_status()
    submit(client,bid,'inspection',item='外观',result='待复核').raise_for_status()
    with transaction() as db:
        add(db,'telemetry',{'temperature':16.0,'humidity':82,'source':'simulated'},bid)
        add(db,'growth',{'stage':'培育期','note':'private-note','actor':'private-user'},bid)
    code=pack(client,bid)
    first=lookup(client,code)
    assert first['data_verified'] and first['chain_verified']
    assert first['counts']=={'growth':1,'telemetry':1,'trace_harvest':1,'trace_inspection':1}
    assert 'private-note' not in str(first) and 'private-user' not in str(first)
    assert first['block']['hash'].startswith('000')
    with transaction() as db:
        db.get(Batch,bid).stage='采收期'
    submit(client,bid,'harvest',grade='二级',weight_g=500).raise_for_status()
    later=pack(client,bid)
    client.headers.pop('Authorization')
    retained=lookup(client,code)
    assert retained['data_verified'] and retained['actual_hash']==first['data_hash']
    assert retained['counts']['trace_harvest']==1 and lookup(client,later)['counts']['trace_harvest']==2
    assert client.get('/api/product-trace/published/TEST').json()['labels']==[later,code]
    assert client.get(f'/api/product-trace/batches/{bid}').status_code==401


@pytest.mark.parametrize('damage',['change','delete','break_chain'])
def test_scope_and_chain_are_independent(client,bid,damage):
    item=submit(client,bid,'inspection',item='外观',result='合格').json()
    code=pack(client,bid)
    with transaction() as db:
        row=db.get(Record,item['id'])
        if damage=='change':
            row.data=row.data|{'fields':row.data['fields']|{'result':'不合格'}}
        elif damage=='delete':
            db.delete(row)
        else:
            block=trace.by_key(db,f'proof-trace-block:{bid}:1')
            block.data=block.data|{'signature':'00'*64}
    report=lookup(client,code)
    assert report['data_verified']==(damage=='break_chain')
    assert report['chain_verified']==(damage!='break_chain')
    assert submit(client,bid,'package',lot='A',spec='B',weight_g=5).status_code==409


def test_permissions_validation_and_idempotency(client,bid):
    assert client.get('/api/product-trace/published/TEST').status_code==404
    assert submit(client,bid,'package',lot=' ',spec='规格',weight_g=0).status_code==422
    fields={'request_id':str(uuid4()),'lot':'LOT','spec':'盒','weight_g':200}
    with ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(lambda _:submit(client,bid,'package',**fields).raise_for_status().json(),range(3)))
    assert len({r['code'] for r in results})==1
    assert lookup(client,results[0]['code'])['chain_length']==2
    assert submit(client,bid,'package',**(fields|{'lot':'DIFF'})).status_code==409
    client.app.dependency_overrides[authorized]=lambda:{'id':2,'role':'viewer','org_id':None}
    assert submit(client,bid,'package',**fields).status_code==403
    client.app.dependency_overrides[authorized]=lambda:{'id':2,'role':'operator','org_id':999}
    assert submit(client,bid,'package',**fields).status_code==404
    assert client.get(f'/api/product-trace/batches/{bid}').status_code==404
