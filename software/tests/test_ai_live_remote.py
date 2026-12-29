"""HTTP 展示入口：真实 TCP，请求鉴权与代码版本校验；生成进程使用可控替身。"""
import hashlib
import json
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
import uvicorn
from fastapi import FastAPI
from app import agent_api
from app.security import operator


def test_live_request_over_tcp(monkeypatch):
    script = Path(__file__).resolve().parents[1] / 'scripts/show_ai_live.py'
    digest = hashlib.sha256(script.read_bytes()).hexdigest()
    captured = []
    def worker(path, payload):
        captured.append((path, payload))
        return SimpleNamespace(returncode=0, stdout=json.dumps({'result': {
            'session_id': 'session-1', 'turn': {'status': 'succeeded'}}}))
    monkeypatch.setattr(agent_api, '_live_worker', worker)
    app = FastAPI()
    app.include_router(agent_api.router)
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    sock.listen(16)
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.02)
        assert server.started
        url = f'http://127.0.0.1:{port}/api/agent/live-demo'
        def post(body):
            request = Request(url, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
            with urlopen(request, timeout=5) as response:
                return json.load(response)
        body = {'script_sha256': digest, 'analysis_id': 42, 'stage': 'analysis', 'question': '分析'}
        with pytest.raises(HTTPError) as unauthorized:
            post(body)
        assert unauthorized.value.code == 401
        app.dependency_overrides[operator] = lambda: {'id': 7, 'role': 'operator', 'org_id': None}
        with pytest.raises(HTTPError) as mismatch:
            post(body | {'script_sha256': '0' * 64})
        assert mismatch.value.code == 409 and not captured
        result = post(body)
        assert result['session_id'] == 'session-1'
        assert captured[0][1]['user']['id'] == 7
        assert captured[0][1]['analysis_id'] == 42
        assert post(body | {'stage': 'knowledge'})['turn']['status'] == 'succeeded'
        assert captured[1][1]['stage'] == 'knowledge'
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        sock.close()


def test_real_worker_rejects_missing_analysis(tmp_path, monkeypatch):
    from app import db
    db_url = 'sqlite:///' + str(tmp_path / 'worker.sqlite')
    db.initialize(db_url)
    db._engine.dispose()
    monkeypatch.setenv('MUSHROOM_TEST_DB', db_url)
    script = Path(__file__).resolve().parents[1] / 'scripts/show_ai_live.py'
    process = agent_api._live_worker(script, {'user': {'id': 1, 'role': 'admin', 'org_id': None},
        'analysis_id': 42, 'stage': 'analysis', 'question': '分析'})
    result = json.loads(process.stdout.strip().splitlines()[-1])
    assert process.returncode == 1
    assert '找不到这条批次分析' in result['error']
