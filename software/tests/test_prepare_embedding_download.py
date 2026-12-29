import hashlib

import httpx
import pytest

from scripts import prepare_embedding as prepare


def test_sources_fall_back_on_timeout_and_checksum_error(monkeypatch):
    calls = []

    def download(source):
        calls.append(source)
        if source == 'mirror':
            raise httpx.ConnectTimeout('timed out')
        return {'config.json': {'sha256': 'verified'}}

    monkeypatch.setattr(prepare, 'SOURCES', ('mirror', 'official'))
    monkeypatch.setattr(prepare, 'download_from_source', download)
    assert prepare.download_from_sources() == {'config.json': {'sha256': 'verified'}}
    assert calls == ['mirror', 'official']

    def corrupt(source):
        calls.append(source)
        raise RuntimeError('SHA-256 mismatch')

    monkeypatch.setattr(prepare, 'download_from_source', corrupt)
    with pytest.raises(RuntimeError, match='All embedding sources failed'):
        prepare.download_from_sources()


def test_corrupt_model_file_is_never_installed(tmp_path, monkeypatch):
    name = 'config.json'
    content = b'valid model data'
    expected = hashlib.sha256(content).hexdigest()

    def respond(request):
        if '/api/models/' in request.url.path:
            return httpx.Response(200, json=[{'type': 'file', 'path': name, 'size': len(content)}])
        return httpx.Response(200, content=b'x' * len(content))

    original_client = httpx.Client
    monkeypatch.setattr(prepare, 'MODEL_DIR', tmp_path)
    monkeypatch.setattr(prepare, 'FILES', (name,))
    monkeypatch.setattr(prepare, 'EXPECTED_SHA256', {name: expected})
    monkeypatch.setattr(httpx, 'Client', lambda **kw: original_client(transport=httpx.MockTransport(respond), **kw))
    with pytest.raises(RuntimeError, match='SHA-256 mismatch'):
        prepare.download_from_source('https://example.invalid')
    assert not (tmp_path / name).exists()
