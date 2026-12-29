from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select

from app import api, report_proof as report_chain
from app.db import Record, transaction
from app.report_proof_api import router
from app.security import authorized
from test_core import batch, client


@pytest.fixture
def report(client, monkeypatch, tmp_path):
    client.app.include_router(router)
    monkeypatch.setattr(report_chain, 'settings', lambda: {'storage_secret': 'isolated-test-key'})
    monkeypatch.setattr(api, 'RUNTIME', tmp_path)
    (tmp_path/'reports').mkdir()
    bid = batch(client)
    row = client.post(f'/api/batches/{bid}/reports?date=2026-11-23').raise_for_status().json()
    return row['id']


@pytest.mark.parametrize('fmt', ['html', 'csv'])
def test_exact_export_public_verification_and_retries(client, report, fmt):
    route = f'/api/reports/{report}/proofs?format={fmt}'
    with ThreadPoolExecutor(max_workers=3) as pool:
        issued = list(pool.map(lambda _: client.post(route).raise_for_status().json(), range(3)))
    assert sum(r['created'] for r in issued) == 1
    receipt = issued[0]['receipt']
    assert receipt['header']['previous'] == report_chain.genesis(receipt['header']['authority'])
    assert len(client.get(route).json()) == 1
    url = '/api/report-proofs/' + receipt['header']['tx_id']
    content = client.get(f'/api/reports/{report}/export?format={fmt}').content
    assert content == client.get(url+'/file').raise_for_status().content
    client.headers.pop('Authorization')
    assert client.get(url).raise_for_status().json() == receipt
    assert client.get(url+'/file').status_code == 401
    assert client.post(url+'/verify', content=content).json()['matched']
    assert not client.post(url+'/verify', content=content+b'\n').json()['matched']
    assert client.post(url+'/verify', content=b'x'*(8*1024*1024+1)).status_code == 413


def test_revision_preserves_previous_snapshot_and_permissions(client, report):
    url = f'/api/reports/{report}/proofs'
    first = client.post(url).json()['receipt']
    old_path = '/api/report-proofs/'+first['header']['tx_id']+'/file'
    original = client.get(old_path).content
    with transaction() as db:
        row = db.get(Record, report)
        row.data = row.data | {'note': '新增现场观察'}
    second = client.post(url).json()['receipt']
    assert second['header']['previous'] == first['block_hash']
    assert second['transaction']['version'] == 2
    assert client.get(old_path).content == original
    assert client.get(url).json() == [second, first]
    client.app.dependency_overrides[authorized] = lambda: {'role': 'viewer', 'org_id': None, 'id': 2}
    assert client.get(url).status_code == 200
    assert client.post(url).status_code == 403
    client.app.dependency_overrides[authorized] = lambda: {'role': 'operator', 'org_id': 999, 'id': 2}
    for r in (client.post(url), client.get(url), client.get(old_path), client.get(f'/api/reports/{report}/export')):
        assert r.status_code == 404


@pytest.mark.parametrize('damage', ['signature', 'transaction', 'tip', 'missing_block'])
def test_chain_damage_fails_closed(client, report, damage):
    url = f'/api/reports/{report}/proofs'
    receipt = client.post(url).json()['receipt']
    with transaction() as db:
        block = db.scalar(select(Record).where(Record.key == 'proof-report-block:1'))
        if damage == 'signature':
            block.data = block.data | {'signature': '00'*64}
        elif damage == 'transaction':
            block.data = block.data | {'transaction': block.data['transaction'] | {'version': 55}}
        elif damage == 'missing_block':
            db.delete(block)
        else:
            db.scalar(select(Record).where(Record.key == 'report-chain:tip')).data = {}
    assert client.post(url).status_code == 409
    assert client.get('/api/report-proofs/'+receipt['header']['tx_id']).status_code == 409


def test_external_copy_can_be_verified_without_local_snapshot(client, report):
    issued = client.post(f'/api/reports/{report}/proofs').json()['receipt']
    tx = issued['header']['tx_id']
    route = '/api/report-proofs/'+tx
    content = client.get(route+'/file').content
    with transaction() as db:
        db.delete(db.scalar(select(Record).where(Record.key == 'report-file:'+tx)))
    assert client.get(route+'/file').status_code == 409
    assert client.post(route+'/verify', content=content).json()['matched']


def test_browser_node_reads_configured_key_and_actual_parent_in_scope(client, report):
    path = f'/api/reports/{report}/proofs'
    first = client.post(path).raise_for_status().json()['receipt']
    second = client.post(path+'?format=csv').raise_for_status().json()['receipt']
    def context(receipt):
        return client.get(path+'/'+receipt['header']['tx_id']+'/node-context')
    key = report_chain.authority().public_key().public_bytes_raw().hex()
    assert context(first).raise_for_status().json() == {
        'authority': key, 'parent_height': 0, 'parent_hash': report_chain.genesis(key), 'head_height': 2}
    assert context(second).raise_for_status().json()['parent_hash'] == first['block_hash']
    client.app.dependency_overrides[authorized] = lambda: {'role':'viewer','org_id':999,'id':2}
    assert context(first).status_code == 404
