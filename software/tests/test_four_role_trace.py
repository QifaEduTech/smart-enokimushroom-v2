import builtins
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import getpass
import runpy
import sys
import time
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import analysis_handoff, api, batch_analysis_api, ledger, planting_agent, product_trace, report_chain
from app import domain
from app.db import Record, User, initialize, transaction
from app.security import create_admin
from pathlib import Path


@pytest.fixture
def workflow(tmp_path, monkeypatch):
    initialize(f'sqlite:///{tmp_path / "four-role.sqlite"}')
    monkeypatch.setattr(ledger, 'settings', lambda: {'storage_secret': 'isolated-test-key'})
    monkeypatch.setattr(api, 'RUNTIME', tmp_path)
    (tmp_path / 'reports').mkdir()
    create_admin('operator-a', 'isolated-test-password')
    create_admin('operator-b', 'isolated-test-password')
    app = FastAPI()
    for item in (api, analysis_handoff, batch_analysis_api, report_chain, product_trace):
        app.include_router(item.router)
    with TestClient(app) as client:
        def sign_in(name):
            response = client.post('/api/auth/login', json={'username': name, 'password': 'isolated-test-password'})
            return {'Authorization': 'Bearer ' + response.json()['token']}
        yield client, sign_in('operator-a'), sign_in('operator-b')


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def bootstrap(client, auth, code='WHITE-DEMO'):
    return ok(client.post('/api/batches', headers=auth, json={
        'code': code, 'name': '白灵菇演示', 'room': '隔离菌房', 'source': 'simulated',
    }))['id']


def seal_report(client, auth, batch_id):
    date = datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    report = ok(client.post(f'/api/batches/{batch_id}/reports', params={'date': date}, headers=auth))
    url = f'/api/reports/{report["id"]}/seals'
    receipt = ok(client.post(url, headers=auth, json={'format': 'html'}))
    return report, receipt, url


def test_report_versions_and_file_verification(workflow):
    client, auth, _ = workflow
    batch_id = bootstrap(client, auth)
    report, receipt, url = seal_report(client, auth, batch_id)
    tx = receipt['transaction_id']
    assert receipt['created'] and receipt['transaction']['version'] == 1
    again = ok(client.post(url, headers=auth, json={}))
    assert again['transaction_id'] == tx and not again['created']
    export = client.get(f'/api/reports/{report["id"]}/export', headers=auth)
    download = client.get(f'/api/report-seals/{tx}/file', headers=auth)
    assert download.status_code == 200 and download.content == export.content
    assert client.get(f'/api/report-seals/{tx}/file').status_code == 401
    path = f'/api/public/report-seals/{tx}'
    assert ok(client.get(path))['verified']
    assert ok(client.post(path + '/verify', files={'file': ('report.html', download.content)}))['verified']
    wrong = ok(client.post(path + '/verify', files={'file': ('report.html', download.content + b'changed')}))
    assert not wrong['file_valid'] and wrong['signature_valid'] and wrong['chain_valid']
    with transaction() as db:
        row = db.get(Record, report['id'])
        row.data = row.data | {'note': '新版本'}
    revised = ok(client.post(url, headers=auth, json={}))
    assert revised['transaction']['version'] == 2 and revised['transaction_id'] != tx
    assert ok(client.get(path))['verified']


def test_same_batch_handoff_analysis_and_consumer_trace(workflow, monkeypatch, capsys):
    client, auth, other_auth = workflow
    batch_id = bootstrap(client, auth)
    base = f'/api/batches/{batch_id}'
    with transaction() as db:
        now = time.time()
        batch = domain.get_batch(db, batch_id)
        domain.sample(db, batch, {'temperature': 25, 'humidity': 85, 'co2': 1800, 'lux': 350},
                      'simulated', 'joint-sample', now, device_code='TEST-CTRL')
        command = domain.add(db, 'command', {'command_id': 'joint-test-command', 'status': 'succeeded',
                                             'device': 'fan', 'action': 'duty', 'source': 'simulated'}, batch_id)
        command_id = command.id
    preparation = ok(client.post(base + '/analysis/demo-history', headers=auth))
    assert preparation['count'] == 243
    assert ok(client.post(base + '/analysis/demo-history', headers=auth)) == preparation
    _, receipt, _ = seal_report(client, auth, batch_id)
    assert receipt['transaction']['command_receipts'][0]['status'] == 'succeeded'
    with transaction() as db:
        user_id = db.scalar(select(User).where(User.username == 'operator-a')).id
    evidence = []
    result = planting_agent.co2_response(batch_id, evidence, [])
    assert '[E1]' in result['answer'] and '[E2]' in result['answer']
    with transaction() as db:
        turn = domain.add(db, 'chat_turn', {'owner_id': user_id, 'status': 'succeeded', 'message': '私有问题',
                          'answer': result['answer'], 'evidence': evidence}, batch_id)
        turn_id = turn.id
    path = base + f'/handoffs/turns/{turn_id}'
    assert client.post(path, headers=other_auth).status_code == 404
    handoff = ok(client.post(path, headers=auth))
    assert [entry['evidence_id'] for entry in handoff['evidence']] == ['E1', 'E2']
    assert 'message' not in handoff and 'answer' not in handoff
    assert ok(client.post(path, headers=auth))['id'] == handoff['id']
    assert ok(client.get(base + '/handoffs', headers=other_auth))[0]['id'] == handoff['id']
    snapshot_url = base + '/analysis/snapshots'
    params = {'source': 'ai_history', 'handoff_id': handoff['id'], 'evidence_id': 'E2', 'window_minutes': 10}
    assert client.post(snapshot_url, headers=other_auth, json=params | {'evidence_id': 'E1'}).status_code == 422
    assert client.post(snapshot_url, headers=other_auth, json=params | {'source': 'demo_fixture'}).status_code == 422
    original_ids = evidence[1]['input_scope']['record_ids']
    with transaction() as db:
        row = db.get(Record, original_ids[0])
        original = row.data
        row.data = original | {'temperature': 40}
    assert client.post(snapshot_url, headers=other_auth, json=params).status_code == 409
    with transaction() as db:
        row = db.get(Record, original_ids[0])
        row.data = original
        domain.add(db, 'telemetry', original | {'message_id': 'late-arrival'}, batch_id, at=row.at)
    snapshot = ok(client.post(snapshot_url, headers=other_auth, json=params))
    assert [row['record_id'] for row in snapshot['rows']] == original_ids
    assert snapshot['history_evidence']['input_digest'] == evidence[1]['input_scope']['digest']
    # Run the project entry point against the isolated platform API.
    client_class = httpx.Client
    def forward(request):
        response = client.request(request.method, request.url.raw_path.decode(),
                                  headers=dict(request.headers), content=request.content)
        return httpx.Response(response.status_code, content=response.content)

    with monkeypatch.context() as patch:
        patch.setattr(httpx, 'Client', lambda **kwargs: client_class(transport=httpx.MockTransport(forward), **kwargs))
        patch.setattr(getpass, 'getpass', lambda _: 'isolated-test-password')
        patch.setattr(builtins, 'input', lambda _: 'operator-b')
        patch.setattr(sys, 'path', sys.path.copy())
        script = Path(__file__).resolve().parents[1] / 'scripts' / 'show_data.py'
        patch.setattr(sys, 'argv', [str(script), '--batch-id', str(batch_id), '--snapshot-id', str(snapshot['id']),
                                    '--url', 'http://testserver', '--ask-username'])
        with pytest.raises(SystemExit) as exited:
            runpy.run_path(str(script), run_name='__main__')
        assert exited.value.code == 0
    runs_url = base + '/analysis/runs'
    entry = ok(client.get(runs_url, headers=other_auth))[0]
    assert entry['snapshot_id'] == snapshot['id'] and entry['terminal_verified']
    assert f"#{entry['id']} | 输入快照 #{snapshot['id']}" in capsys.readouterr().out
    analysis = ok(client.get(f"{runs_url}/{entry['id']}", headers=other_auth))
    assert analysis['terminal_verified']
    assert analysis['result']['counts']['input'] == 244
    assert analysis['result']['counts']['excluded'] == 3
    assert analysis['result']['counts']['eligible'] == 120
    rule = next(r for r in analysis['result']['rules'] if r['left'] == 'temperature' and r['right'] == 'humidity')
    assert (rule['matches'], rule['support'], rule['confidence'], rule['lift']) == (36, .3, .75, 1.5)
    trace = base + '/trace'
    ok(client.post(trace + '/harvests', headers=other_auth,
                   json={'weight_kg': 2, 'note': '内部采收备注', 'request_id': 'harvest-001'}))
    ok(client.post(trace + '/inspections', headers=other_auth,
                   json={'passed': True, 'note': '内部质检备注', 'request_id': 'inspection-001'}))
    request = {'product': '白灵菇', 'mock': True, 'analysis_id': analysis['id'], 'command_id': command_id,
               'transaction_id': receipt['transaction_id'], 'request_id': 'package-first'}
    first = ok(client.post(trace + '/packages', headers=other_auth, json=request))
    code = first['label']['code']
    path = trace + '/packages/' + code
    details = ok(client.get(path, headers=other_auth))
    assert details['verified'] and details['analysis']['digest_valid']
    assert details['links']['history_evidence'] == snapshot['history_evidence']
    assert details['handoff']['turn_id'] == turn_id and details['command']['status'] == 'succeeded'
    consumer = ok(client.get(f'/api/public/packages/{code}'))
    assert consumer['verified'] and consumer['label']['source'] == 'demo'
    assert set(consumer['label']) == {'code', 'product', 'batch_code', 'published_at', 'source', 'inspection'}
    public_html = client.get(f'/trace/{code}')
    assert '白灵菇' in public_html.text and '内部采收备注' not in public_html.text
    qr = client.get(path + '/qr', headers=other_auth, params={'origin': 'http://192.168.1.4:8088'})
    assert qr.status_code == 200 and qr.content.startswith(b'\x89PNG')
    with ThreadPoolExecutor(max_workers=3) as pool:
        repeated = list(pool.map(lambda _: ok(client.post(trace + '/packages', headers=other_auth, json=request)), range(3)))
    assert {row['id'] for row in repeated} == {first['id']}
    ok(client.post(trace + '/harvests', headers=other_auth, json={'weight_kg': 1.5, 'request_id': 'harvest-002'}))
    second = ok(client.post(trace + '/packages', headers=other_auth, json=request | {'request_id': 'package-second'}))
    again = ok(client.get(path, headers=other_auth))
    assert again['verified'] and again['digest'] == first['digest'] and again['scope'] == first['scope']
    assert second['scope']['counts']['trace_harvest'] == 2
    with transaction() as db:
        member = db.scalar(select(Record).where(Record.kind == 'trace_harvest').order_by(Record.id))
        member.data = member.data | {'changed': True}
    broken = ok(client.get(f'/api/public/packages/{code}'))
    assert not broken['data_valid'] and broken['chain_valid'] and broken['label'] is None
    with transaction() as db:
        first_event = db.scalar(select(Record).where(Record.kind == 'trace_block').order_by(Record.id))
        db.delete(first_event)
    assert not ok(client.get(f'/api/public/packages/{code}'))['chain_valid']
