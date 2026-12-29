import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import batch_analysis as analysis
from app.api import router as main_router
from app.batch_analysis_api import router
from app.db import initialize, transaction
from app.domain import add
from app.security import create_admin


@pytest.fixture
def analysis_client(tmp_path):
    initialize(f'sqlite:///{tmp_path / "analysis.sqlite"}')
    create_admin('analyst', 'test-analysis-password')
    app = FastAPI()
    app.include_router(main_router)
    app.include_router(router)
    with TestClient(app) as client:
        login = client.post('/api/auth/login', json={'username': 'analyst', 'password': 'test-analysis-password'})
        client.headers['Authorization'] = 'Bearer ' + login.json()['token']
        yield client


def create_batch(client, code):
    response = client.post('/api/batches', json={'code': code, 'name': code, 'room': '测试菌房', 'source': 'simulated'})
    assert response.status_code == 200, response.text
    return response.json()['id']


def test_fixture_analysis_is_reproducible_and_traceable(analysis_client):
    batch_id = create_batch(analysis_client, 'ANALYSIS-DEMO')
    base = f'/api/batches/{batch_id}/analysis'
    response = analysis_client.post(f'{base}/snapshots', json={'source': 'demo_fixture'})
    assert response.status_code == 200, response.text
    snapshot = response.json()
    assert analysis_client.get(f'{base}/snapshots/{snapshot["id"]}').json() == snapshot
    local = analysis.analyze(snapshot['rows'], snapshot['settings'])
    assert local['counts'] == {'input': 243, 'kept': 240, 'excluded': 3, 'windows': 121, 'eligible': 120, 'empty': 1}
    rule = next(rule for rule in local['rules'] if rule['left'] == 'temperature' and rule['right'] == 'humidity')
    assert (rule['matches'], rule['windows'], rule['support'], rule['confidence'], rule['lift']) == (36, 120, .3, .75, 1.5)
    assert analysis_client.post(f'{base}/runs', json={'snapshot_id': snapshot['id'], 'expected_digest': '0'*64}).status_code == 409
    assert analysis_client.get(f'{base}/runs').json() == []
    response = analysis_client.post(f'{base}/runs', json={'snapshot_id': snapshot['id'], 'expected_digest': analysis.result_digest(local)})
    assert response.status_code == 200, response.text
    run = response.json()
    assert run['result'] == local
    assert analysis_client.get(f'{base}/runs/{run["id"]}').json() == run
    assert analysis_client.get(f'{base}/runs').json()[0]['id'] == run['id']
    path = f'{base}/runs/{run["id"]}/samples'
    assert {row['reason'] for row in analysis_client.get(path).json()} == {'duplicate', 'range', 'malformed'}
    assert len(analysis_client.get(path, params={'window_start': rule['hit_windows'][0]}).json()) == 2
    other = create_batch(analysis_client, 'ANOTHER-BATCH')
    assert analysis_client.get(f'/api/batches/{other}/analysis/runs/{run["id"]}').status_code == 404
    assert analysis_client.get(f'/api/batches/{other}/analysis/snapshots/{snapshot["id"]}').status_code == 404


def test_device_scope_filters_before_analysis_and_counts_distinct_slots(analysis_client):
    batch_id = create_batch(analysis_client, 'ANALYSIS-REAL')
    start = int(time.time()) - 600
    with transaction() as db:
        for i, (device, source, offset, quality) in enumerate([
            ('A', 'device', 2, 'VALID'), ('A', 'device', 3, 'VALID'), ('A', 'device', 62, 'VALID'),
            ('A', 'device', 125, 'STALE'), ('B', 'device', 122, 'VALID'), ('A', 'simulated', 122, 'VALID'),
        ]):
            add(db, 'telemetry', {'device_code': device, 'source': source, 'message_id': str(i), 'quality': quality,
                                  'temperature': 0, 'humidity': 70, 'co2': 800, 'lux': 0}, batch_id, at=start + offset)
    base = f'/api/batches/{batch_id}/analysis'
    body = {'source': 'device', 'start': start, 'end': start + 360, 'window_minutes': 2, 'expected_interval': 60}
    assert analysis_client.post(f'{base}/snapshots', json=body).status_code == 422
    response = analysis_client.post(f'{base}/snapshots', json=body | {'device_code': 'A'})
    assert response.status_code == 200, response.text
    snapshot = response.json()
    response = analysis_client.post(f'{base}/runs', json={'snapshot_id': snapshot['id']})
    assert response.status_code == 200, response.text
    result = response.json()['result']
    assert result['counts'] == {'input': 4, 'kept': 3, 'excluded': 1, 'windows': 3, 'eligible': 1, 'empty': 2}
    assert result['windows'][0]['coverage'] == 1
    assert result['windows'][0]['means']['lux'] == 0
    assert result['rules'] == []


def test_conflicting_message_is_excluded_and_empty_windows_are_unknown():
    start, end, rows = analysis.demonstration_snapshot()
    row = rows[0]
    scoped = [row, row | {'key': 'conflicting', 'temperature': 24}]
    settings = {'start': start, 'end': end, 'window_seconds': 900, 'min_samples': 2,
                'min_windows': 10, 'min_matches': 3, 'thresholds': analysis.DEFAULT_THRESHOLDS}
    result = analysis.analyze(scoped, settings)
    assert result['counts']['kept'] == 0
    assert {item['reason'] for item in result['rejected']} == {'conflict'}
    assert next(iter(result['windows']))['flags']['temperature'] is None
    assert result['rules'] == []
    json.dumps(result, allow_nan=False)


def test_live_script_offline_runs_shared_calculation():
    entry = Path(__file__).resolve().parents[1] / 'scripts' / 'show_data.py'
    completed = subprocess.run([sys.executable, '-X', 'utf8', str(entry), '--offline'],
                               encoding='utf-8', capture_output=True, check=True)
    assert '有效 240 条' in completed.stdout
    assert '置信度 75.0%' in completed.stdout
    assert '结果未保存到平台' in completed.stdout
