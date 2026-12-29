"""本机演示代码执行测试；模型与索引使用可控替身。"""
import asyncio
import importlib.util
from pathlib import Path

import pytest

path = Path(__file__).resolve().parents[1] / 'scripts' / 'show_ai_live.py'
spec = importlib.util.spec_from_file_location('ai_live_local_test', path)
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)


def test_invalid_citation_is_intercepted():
    evidence = [{'id': 'E1', 'tool': 'search_knowledge', 'data': {'citations': []}}]
    answer = live.validate_answer('不应展示 [E2]', evidence, None)
    assert '不应展示' not in answer['answer']
    assert '[E1]' in answer['answer']


def test_local_auto_login_and_stale_password(tmp_path, monkeypatch):
    (tmp_path / 'runtime').mkdir()
    (tmp_path / 'runtime/login.local.txt').write_text('Username: demo\nPassword: test-secret\n', encoding='utf-8')
    monkeypatch.setattr(live, 'ROOT', tmp_path)
    monkeypatch.setattr(live, 'login', lambda user, password: {'user': {'username': user}} if password == 'test-secret' else None)
    assert live.local_demo_user()['username'] == 'demo'
    with pytest.raises(RuntimeError, match='不一致'):
        live.local_demo_user('another')
    monkeypatch.setattr(live, 'login', lambda *args: (_ for _ in ()).throw(ValueError('bad password')))
    with pytest.raises(RuntimeError, match='账号密码可能已变更'):
        live.local_demo_user()


def test_resolve_analysis_uses_its_batch_and_requires_handoff(tmp_path):
    from app import db
    db.initialize('sqlite:///' + str(tmp_path / 'analysis.sqlite'))
    try:
        with db.transaction() as session:
            session.add(db.Batch(id=7, code='BATCH-7', name='演示批次', room='菇房', state={}))
            session.add(db.Record(id=42, kind='batch_analysis', batch_id=7, at=1,
                                  data={'assistant_handoff': True}))
            session.add(db.Record(id=43, kind='batch_analysis', batch_id=7, at=1,
                                  data={'assistant_handoff': False}))
        user = {'id': 1, 'role': 'admin', 'org_id': None}
        assert live.resolve_analysis_batch(user, 42) == {'id': 7, 'name': '演示批次', 'code': 'BATCH-7'}
        with pytest.raises(Exception):
            live.resolve_analysis_batch(user, 43)
        with pytest.raises(ValueError, match='找不到'):
            live.resolve_analysis_batch(user, 44)
    finally:
        db._engine.dispose()


def test_knowledge_registers_real_retrieval_result(monkeypatch):
    monkeypatch.setattr(live.knowledge, 'retrieve', lambda question: {
        'citations': [{'text': 'a' * 800}], 'mode': 'vector_evidence', 'warnings': []})
    def record(name, arguments, result):
        return {'name': name, 'arguments': arguments, 'result': result}
    result = asyncio.run(live.search_knowledge('栽培资料', record))
    assert result['name'] == 'search_knowledge'
    assert len(result['result']['citations'][0]['text']) == 700
    with pytest.raises(ValueError):
        asyncio.run(live.search_knowledge(' ', record))


def test_vector_choice_and_fallback(tmp_path, monkeypatch):
    import json
    (tmp_path / 'rag').mkdir()
    (tmp_path / 'rag/current.json').write_text(json.dumps({'fingerprint': 'same', 'embedding': 'model'}))
    monkeypatch.setattr(live.knowledge, 'RUNTIME', tmp_path)
    monkeypatch.setattr(live.knowledge, 'documents', lambda: [])
    monkeypatch.setattr(live.knowledge, 'embedding_state', lambda: {'ready': True})
    monkeypatch.setattr(live, 'fingerprint', lambda docs: 'same')
    monkeypatch.setattr(live, 'embedding_signature', lambda state: 'model')
    monkeypatch.setattr(live, 'vector_citations', lambda manifest, question: [{'text': '向量'}])
    monkeypatch.setattr(live.knowledge, 'lexical', lambda question, docs: [{'text': '关键词'}])
    assert live.retrieve('问题')['mode'] == 'vector_evidence'
    monkeypatch.setattr(live, 'fingerprint', lambda docs: 'different')
    result = live.retrieve('问题')
    assert result['mode'] == 'lexical_evidence' and result['warnings']
    assert result['citations'][0]['text'] == '关键词'
