"""Knowledge integrity tests plus real pretrained Chinese-vector retrieval.

Real model tests skip only before the explicit prepare_embedding step; no fake
embeddings are substituted for production behavior.
"""
import json
from pathlib import Path
import tempfile

import httpx
import pytest
from fastapi import HTTPException

from app import knowledge as k
from app.db import initialize, transaction, Record


@pytest.fixture
def knowledge_store(monkeypatch):
    cache = k.ROOT / 'runtime' / 'cache'
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='knowledge-test-', dir=cache) as folder:
        runtime = Path(folder)
        for name in ('uploads', 'rag'):
            (runtime / name).mkdir()
        initialize('sqlite:///' + str(runtime / 'knowledge.sqlite'))
        monkeypatch.setattr(k, 'RUNTIME', runtime)
        monkeypatch.setattr(k, 'settings', lambda: dict(embedding_base_url='', embedding_model='', embedding_api_key='',
                                                     llm_base_url='', llm_model='', llm_api_key=''))
        yield runtime
        # Release SQLite handles before the temporary directory is removed on Windows.
        from app import db
        db._engine.dispose()


def test_missing_model_does_not_attempt_network(monkeypatch, tmp_path):
    monkeypatch.setattr(k, 'LOCAL_MODEL_DIR', tmp_path / 'missing')
    monkeypatch.setattr(k, 'settings', lambda: dict(embedding_base_url='', embedding_model='', embedding_api_key=''))
    monkeypatch.setattr(httpx.Client, 'send', lambda *a, **kw: pytest.fail('Missing model must not download from a request'))
    assert not k.embedding_state()['ready']
    with pytest.raises(HTTPException) as failure:
        k.embedding()
    assert failure.value.status_code == 503


def test_remote_configuration_is_preserved(monkeypatch):
    monkeypatch.setattr(k, 'settings', lambda: dict(embedding_base_url='http://localhost:9000/v1',
                                                 embedding_model='custom-model', embedding_api_key=''))
    state = k.embedding_state()
    assert state['provider'] == 'remote_openai'
    assert state['model'] == 'custom-model'
    monkeypatch.setattr(k, 'settings', lambda: dict(embedding_base_url='http://localhost:9000/v1',
                                                 embedding_model='', embedding_api_key=''))
    assert not k.embedding_state()['ready']


def test_document_fingerprint_tracks_chunks_and_not_order():
    a = {'id': 1, 'sha256': 'a', 'chunks': ['first text']}
    b = {'id': 2, 'sha256': 'b', 'chunks': ['second text']}
    assert k.fingerprint([a, b]) == k.fingerprint([b, a])
    assert k.fingerprint([a]) != k.fingerprint([a | {'chunks': ['changed parser output']}])


def test_corrupt_manifest_falls_back_with_warning(knowledge_store):
    k.ingest('操作规范：二氧化碳升高时应检查模拟风机回执，再核对环境趋势。'.encode(), '操作规范.md', '测试文档')
    (knowledge_store / 'rag' / 'current.json').write_text('invalid json', 'utf-8')
    result = k.ask('二氧化碳升高如何检查？')
    assert result['mode'] == 'lexical_evidence'
    assert result['warnings']
    assert result['citations'][0]['name'] == '操作规范.md'


def test_long_chinese_document_does_not_load_nltk_or_download(knowledge_store, monkeypatch):
    monkeypatch.setattr(httpx.Client, 'send', lambda *a, **kw: pytest.fail('Document splitting attempted HTTP'))
    text = ('# 软件操作规范\n\n检查设备回执与环境采样。数据过期时必须停止自动控制。\n' * 40)
    document = k.ingest(text.encode(), '长文档.md', '测试资料')
    assert document['chunk_count'] > 1
    with transaction() as db:
        chunks = db.get(Record, document['id']).data['chunks']
        assert all(0 < len(chunk) <= 420 for chunk in chunks)


def test_actual_chinese_embedding_and_index_offline(knowledge_store, monkeypatch):
    if not k.local_embedding_state()['ready']:
        pytest.skip('Run scripts/prepare_embedding.py before the real model check')
    ventilation = k.ingest('通风操作说明：菌房二氧化碳持续偏高时，先检查排风机的启停状态、执行回执和进排气口是否堵塞，再观察气体浓度变化。'.encode(),
                           '通风操作说明.md', '软件联调测试资料，不是农艺标准')
    k.ingest('平台账号管理：登录凭据由管理员配置。账号密码不应记录在日志中，退出登录后应清除浏览器本地令牌。'.encode(),
             '账号管理.md', '软件联调测试资料')
    # Downloads are forbidden during both indexing and querying.
    monkeypatch.setenv('HF_HUB_OFFLINE', '1')
    monkeypatch.setattr(httpx.Client, 'send', lambda *a, **kw: pytest.fail('Offline local embedding attempted HTTP'))
    manifest = k.build_index()
    assert manifest['embedding']['provider'] == 'local_fastembed'
    result = k.ask('菇房气体不易排出，应该怎样排查换气设备？')
    assert result['mode'] == 'vector_evidence'
    assert result['citations'][0]['document_id'] == ventilation['id']
    assert result['citations'][0]['score'] > 0.35
    assert result['embedding_model'] == k.LOCAL_MODEL_NAME
    assert '未调用生成模型' in result['answer']
    assert not result['warnings']


def test_deleted_document_invalidates_vector_index(knowledge_store):
    if not k.local_embedding_state()['ready']:
        pytest.skip('Run scripts/prepare_embedding.py before the real model check')
    doc = k.ingest('告警处理规范：先核对批次和采样时间，然后填写处理依据并确认告警。'.encode(), '告警规范.md', '软件测试资料')
    k.build_index()
    with transaction() as db:
        row = db.get(Record, doc['id'])
        row.data = row.data | {'active': False}
    result = k.ask('如何确认告警？')
    assert result['mode'] == 'lexical_evidence'
    assert result['citations'] == []
    assert any('变更' in message for message in result['warnings'])
