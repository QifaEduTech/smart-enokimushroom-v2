"""Checks student install guards with tiny fixture ZIPs; never runs a model."""
import importlib.util
import json
from pathlib import Path
import zipfile
import io
import httpx

import pytest


@pytest.fixture
def installer(tmp_path,monkeypatch):
    scripts=Path(__file__).resolve().parents[1]/'scripts'
    monkeypatch.syspath_prepend(str(scripts))
    spec=importlib.util.spec_from_file_location('student_agent_test',scripts/'student_agent.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    monkeypatch.setattr(module,'ROOT',tmp_path)
    monkeypatch.setattr(module,'RUNTIME',tmp_path/'runtime')
    monkeypatch.setattr(module,'HOME',tmp_path/'env/ollama')
    monkeypatch.setattr(module,'EXE',module.HOME/'ollama.exe')
    monkeypatch.setattr(module,'STATE',module.RUNTIME/'process.json')
    return module


def fixture_zip(module,files):
    folder=module.RUNTIME/'cache/student-agent';folder.mkdir(parents=True)
    archive=folder/f'ollama-{module.VERSION}-windows-amd64.zip'
    with zipfile.ZipFile(archive,'w') as z:
        for name,content in files.items():z.writestr(name,content)
    module.ARCHIVE_SHA256=module.checksum(archive)


def test_runtime_zip_integrity_and_project_local_extract(installer):
    fixture_zip(installer,{'ollama.exe':'not executable; test fixture only'})
    installer.install_runtime()
    assert installer.EXE.read_text()=='not executable; test fixture only'
    assert json.loads((installer.HOME/'distribution.json').read_text())['sha256']==installer.ARCHIVE_SHA256


def test_zip_traversal_rejected(installer):
    fixture_zip(installer,{'../escape.txt':'not allowed'})
    with pytest.raises(RuntimeError,match='越界'):installer.install_runtime()
    assert not (installer.HOME.parent/'escape.txt').exists()


def test_foreign_port_never_started_or_stopped(installer,monkeypatch):
    monkeypatch.setattr(installer,'port_open',lambda port:True)
    monkeypatch.setattr(installer,'owned',lambda:None)
    monkeypatch.setattr(installer.subprocess,'Popen',lambda *a,**k:pytest.fail('Must not start process'))
    monkeypatch.setattr(installer.subprocess,'run',lambda *a,**k:pytest.fail('Must not stop process'))
    with pytest.raises(RuntimeError,match='占用'):installer.start()
    with pytest.raises(RuntimeError,match='未停止'):installer.stop()


def test_existing_unverified_program_preserved(installer):
    installer.HOME.mkdir(parents=True);installer.EXE.write_text('existing')
    with pytest.raises(RuntimeError,match='来源不匹配'):installer.install_runtime()
    assert installer.EXE.read_text()=='existing'


def test_runtime_download_falls_back_and_checks_archive(installer, monkeypatch):
    content = io.BytesIO()
    with zipfile.ZipFile(content, 'w') as z:
        z.writestr('ollama.exe', 'verified fixture')
    payload = content.getvalue()
    import hashlib
    monkeypatch.setattr(installer, 'ARCHIVE_SHA256', hashlib.sha256(payload).hexdigest())
    monkeypatch.setattr(installer.time, 'sleep', lambda _: None)
    requests = []
    def respond(request):
        requests.append(str(request.url))
        if len(requests) == 1:
            return httpx.Response(503)
        return httpx.Response(200, content=payload)
    client = httpx.Client
    monkeypatch.setattr(installer.httpx, 'Client', lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    installer.install_runtime()
    assert requests == list(installer.DOWNLOAD_URLS)
    assert installer.EXE.read_text() == 'verified fixture'


def test_runtime_download_rejects_tampered_mirror(installer, monkeypatch):
    monkeypatch.setattr(installer.time, 'sleep', lambda _: None)
    client = httpx.Client
    monkeypatch.setattr(installer.httpx, 'Client', lambda **kwargs: client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b'bad archive')), **kwargs))
    with pytest.raises(RuntimeError, match='SHA256'):
        installer.install_runtime()
    assert not installer.EXE.exists()


def test_runtime_resumes_partial_download(installer, monkeypatch):
    content = io.BytesIO()
    with zipfile.ZipFile(content, 'w') as z:
        z.writestr('ollama.exe', 'resume fixture')
    payload = content.getvalue()
    import hashlib
    monkeypatch.setattr(installer, 'ARCHIVE_SHA256', hashlib.sha256(payload).hexdigest())
    cache = installer.RUNTIME/'cache/student-agent'
    cache.mkdir(parents=True)
    (cache/f'ollama-{installer.VERSION}-windows-amd64.part').write_bytes(payload[:12])
    def respond(request):
        assert request.headers['range'] == 'bytes=12-'
        return httpx.Response(206, headers={'Content-Range': f'bytes 12-{len(payload)-1}/{len(payload)}'}, content=payload[12:])
    client = httpx.Client
    monkeypatch.setattr(installer.httpx, 'Client', lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    installer.install_runtime()
    assert installer.EXE.read_text() == 'resume fixture'


def test_model_validation_rejects_missing_tool_call(installer,monkeypatch):
    monkeypatch.setattr(installer,'owned',lambda:{'test':True})
    def respond(request):return httpx.Response(200,json={'message':{'content':'普通回复，没有调用工具'}})
    monkeypatch.setattr(installer,'client',lambda *args:httpx.Client(base_url='http://fixture.invalid',transport=httpx.MockTransport(respond)))
    with pytest.raises(RuntimeError,match='未正确调用'):installer.validate_model()
    assert not (installer.RUNTIME/'student-agent-model-validation.json').exists()


def test_model_validation_records_only_successful_synthetic_check(installer,monkeypatch):
    monkeypatch.setattr(installer,'owned',lambda:{'test':True})
    installer.RUNTIME.mkdir(parents=True)
    calls=[]
    def respond(request):
        body=json.loads(request.content);calls.append(body)
        assert body['think'] is False and body['options']['num_ctx']==4096
        if len(calls)==1:return httpx.Response(200,json={'message':{'role':'assistant','content':'',
              'tool_calls':[{'function':{'name':'read_test_room','arguments':{}}}]}})
        assert '合成测试数据' in body['messages'][-1]['content']
        return httpx.Response(200,json={'message':{'role':'assistant','content':'合成测试菌房CO₂为900ppm。'}})
    monkeypatch.setattr(installer,'client',lambda *args:httpx.Client(base_url='http://fixture.invalid',transport=httpx.MockTransport(respond)))
    installer.validate_model()
    result=json.loads((installer.RUNTIME/'student-agent-model-validation.json').read_text('utf-8'))
    assert result['synthetic_value_verified'] and len(calls)==2
