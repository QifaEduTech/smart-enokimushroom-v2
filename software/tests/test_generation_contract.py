"""Provider contract checks use an HTTP test double, not actual LLM evaluation."""
import json
import httpx
from app import knowledge as k
from app.db import initialize,transaction,Batch

def prepare(tmp_path,monkeypatch):
    initialize('sqlite:///'+str(tmp_path/'generation.sqlite'))
    monkeypatch.setattr(k,'RUNTIME',tmp_path)
    monkeypatch.setattr(k,'local_embedding_state',lambda:{'ready':False})
    monkeypatch.setattr(k,'documents',lambda:[{'id':1,'name':'操作规范','source':'项目文档','sha256':'x','chunks':['CO₂超限需要核验采样时间和批次归属。']}])
    monkeypatch.setattr(k,'settings',lambda:{'embedding_base_url':'','embedding_model':'','embedding_api_key':'',
        'llm_base_url':'http://127.0.0.1:9999/v1','llm_model':'contract-only','llm_api_key':'test-only'})
    with transaction() as db:
        a=Batch(code='MATCH',name='当前批次',room='ROOM-A',state={});b=Batch(code='OTHER',name='其他批次',room='ROOM-B',state={})
        db.add_all([a,b]);db.flush();return a.id

def test_generation_receives_only_current_batch_and_real_citation(tmp_path,monkeypatch):
    id=prepare(tmp_path,monkeypatch);captured={}
    def post(url,**kw):
        captured.update(kw['json'])
        return httpx.Response(200,json={'choices':[{'message':{'content':'请核对采样时间与当前批次。[1]'}}]},request=httpx.Request('POST',url))
    monkeypatch.setattr(httpx,'post',post)
    result=k.ask('CO₂超限如何核验？',id)
    context=captured['messages'][1]['content']
    assert 'ROOM-A' in context and 'ROOM-B' not in context and '操作规范' in context
    assert result['mode']=='lexical_generated' and result['citations'][0]['document_id']==1

def test_invalid_generated_citation_falls_back_to_evidence(tmp_path,monkeypatch):
    id=prepare(tmp_path,monkeypatch)
    monkeypatch.setattr(httpx,'post',lambda url,**kw:httpx.Response(200,json={'choices':[{'message':{'content':'不可信结论。[99]'}}]},request=httpx.Request('POST',url)))
    result=k.ask('CO₂超限如何核验？',id)
    assert result['mode']=='lexical_evidence'
    assert '不可信结论' not in result['answer']
    assert result['warnings']
