"""Agent service tests. Model doubles are explicit; no local weights are used."""
import asyncio
import json
import time
import threading
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app import db, planting_agent as service, agent_api, api, batch_analysis_api
from app.config import DEFAULTS
from app.domain import add
from app.security import password_hash


@pytest.fixture
def client(tmp_path, monkeypatch):
    db.initialize('sqlite:///' + str(tmp_path / 'agent.sqlite'))
    config = DEFAULTS | {'agent_enabled': True, 'agent_model':'protocol-double'}
    monkeypatch.setattr(service,'settings',lambda:config)
    monkeypatch.setattr(agent_api,'settings',lambda:config)
    monkeypatch.setattr(service,'GATE',asyncio.Lock())
    with db.transaction() as session:
        session.add_all([db.User(username='a',password=password_hash('test-password'),role='admin'),
                         db.User(username='b',password=password_hash('test-password'),role='operator'),
                         db.Batch(code='A',name='当前批次',room='一号菌房',state={}),
                         db.Batch(code='B',name='其他批次',room='二号菌房',state={})])
    app=FastAPI();app.include_router(api.router);app.include_router(agent_api.router);app.include_router(batch_analysis_api.router)
    with TestClient(app) as c:
        auth=c.post('/api/auth/login',json={'username':'a','password':'test-password'}).json()
        c.headers['Authorization']='Bearer '+auth['token']
        yield c,config
    db._engine.dispose()


def create(c,bid=1):
    r=c.post('/api/agent/sessions',json={'batch_id':bid});assert r.status_code==200,r.text
    return r.json()['id']


def send(c,sid,message='当前菌房情况',rid='request-0001'):
    return c.post(f'/api/agent/sessions/{sid}/messages',json={'message':message,'request_id':rid})


def fake_success(monkeypatch):
    calls=[]
    monkeypatch.setattr(service,'build_llm',lambda:object())
    async def generate(question,batch_id,history,evidence,trace,llm):
        calls.append({'question':question,'batch_id':batch_id,'history':history})
        return {'answer':'测试替身回答，非模型分析。','warnings':['test-double']}
    monkeypatch.setattr(service,'generate',generate)
    return calls


def test_session_owner_and_batch_isolation(client):
    c,_=client;sid=create(c)
    assert c.get('/api/agent/sessions?batch_id=2').json()==[]
    assert c.get('/api/agent/sessions').json()==[]
    auth=c.post('/api/auth/login',json={'username':'b','password':'test-password'}).json()
    c.headers['Authorization']='Bearer '+auth['token']
    assert c.get('/api/agent/sessions?batch_id=1').json()==[]
    assert c.get(f'/api/agent/sessions/{sid}').status_code==404
    assert send(c,sid).status_code==404
    assert c.post(f'/api/agent/sessions/{sid}/archive').status_code==404
    assert c.get('/api/agent/settings').status_code==403
    c.headers.pop('Authorization');assert c.get('/api/agent/sessions').status_code==401


def test_multiturn_persists_and_idempotency(client,monkeypatch):
    c,_=client;calls=fake_success(monkeypatch);sid=create(c)
    first=send(c,sid);assert first.status_code==200
    duplicate=send(c,sid);assert duplicate.json()['id']==first.json()['id'];assert len(calls)==1
    assert send(c,sid,'不同消息').status_code==409
    second=send(c,sid,'那怎么处理？','request-0002');assert second.json()['status']=='succeeded'
    assert [h['role'] for h in calls[1]['history']]==['user','assistant']
    assert calls[1]['history'][0]['content']=='当前菌房情况'
    another=create(c,2);send(c,another,'另一个批次','request-0003')
    assert calls[-1]['history']==[] and calls[-1]['batch_id']==2
    turns=c.get(f'/api/agent/sessions/{sid}').json()['turns'];assert len(turns)==2
    c.post(f'/api/agent/sessions/{sid}/archive');assert send(c,sid,rid='request-0004').status_code==409


def test_unconfigured_no_fake_answer(client):
    c,config=client;config['agent_enabled']=False;sid=create(c)
    assert c.get('/api/agent/status').json()['ready'] is False
    assert send(c,sid).status_code==503
    assert c.get(f'/api/agent/sessions/{sid}').json()['turns']==[]


def test_failure_redacts_provider_error_and_allows_new_turn(client,monkeypatch):
    c,_=client;sid=create(c);monkeypatch.setattr(service,'build_llm',lambda:object())
    async def broken(*args):raise RuntimeError('secret-key https://private-provider.example')
    monkeypatch.setattr(service,'generate',broken)
    r=send(c,sid);assert r.json()['status']=='failed' and r.json()['answer']==''
    assert 'secret-key' not in r.text and 'private-provider' not in r.text
    calls=fake_success(monkeypatch);assert send(c,sid,rid='request-0002').json()['status']=='succeeded'
    assert calls[0]['history']==[]


def test_timeout_is_recorded(client,monkeypatch):
    c,_=client;sid=create(c);monkeypatch.setattr(service,'build_llm',lambda:object())
    async def slow(*args):await asyncio.sleep(1)
    monkeypatch.setattr(service,'generate',slow);monkeypatch.setattr(service,'TIMEOUT',.01)
    result=send(c,sid).json();assert result['status']=='failed' and '超时' in result['error']


def test_single_model_concurrency_rejects_other_session(client,monkeypatch):
    c,_=client;a=create(c);b=create(c);started=threading.Event();release=threading.Event()
    monkeypatch.setattr(service,'build_llm',lambda:object())
    async def waiting(*args):
        started.set()
        while not release.is_set():await asyncio.sleep(.01)
        return {'answer':'并发测试替身','warnings':['test-double']}
    monkeypatch.setattr(service,'generate',waiting)
    with ThreadPoolExecutor() as pool:
        first=pool.submit(send,c,a)
        try:
            assert started.wait(5)
            assert send(c,b).status_code==429
            assert send(c,a,rid='request-0002').status_code==409
        finally:release.set()
        assert first.result(timeout=5).json()['status']=='succeeded'


def test_pending_and_restart_recovery(client,monkeypatch):
    c,_=client;sid=create(c)
    with db.transaction() as session:
        add(session,'chat_turn',{'session_id':sid,'owner_id':1,'request_id':'request-0001',
            'message':'当前菌房情况','status':'running','answer':''},1,key=f'chat-turn:{sid}:request-0001')
    assert send(c,sid).status_code==409
    assert send(c,sid,rid='request-0002').status_code==409
    assert c.post(f'/api/agent/sessions/{sid}/archive').status_code==409
    service.recover_interrupted()
    assert c.get(f'/api/agent/sessions/{sid}').json()['turns'][0]['status']=='interrupted'
    fake_success(monkeypatch);assert send(c,sid,rid='request-0003').json()['status']=='succeeded'


def test_message_validation(client):
    c,_=client;sid=create(c)
    assert send(c,sid,'   ').status_code==422
    assert send(c,sid,rid='bad').status_code==422
    assert c.post('/api/agent/sessions',json={'batch_id':999}).status_code==404
    assert c.post('/api/agent/sessions',json={'batch_id':True}).status_code==422


def test_read_tools_cannot_cross_batch_and_report_quality(client):
    c,_=client;now=time.time()-1
    with db.transaction() as session:
        add(session,'telemetry',{'temperature':15,'humidity':80,'co2':900,'lux':0,'quality':'VALID','source':'simulated'},1,at=now)
        add(session,'telemetry',{'temperature':99,'humidity':99,'co2':9999,'lux':999,'quality':'VALID','source':'device'},2,at=now)
        add(session,'telemetry',{'temperature':55,'humidity':10,'co2':8000,'lux':900,'quality':'STALE','source':'device'},1,at=now)
        add(session,'alarm',{'type':'OTHER-SECRET','source':'device'},2,at=now)
    evidence=[];trace=[];tools={t.metadata.name:t for t in service.toolset(1,evidence,trace)}
    payload=tools['read_environment'].call().raw_output
    assert payload['statistics']['co2']['avg']==900 and payload['statistics']['lux']['min']==0
    assert payload['statistics']['co2']['count']==1
    assert tools['read_events'].call(kind='alarm').raw_output['items']==[]
    current=tools['read_current_batch'].call().raw_output
    assert current['sample_is_fresh'] is False  # Most recent record is STALE.
    with pytest.raises(ValueError):tools['read_events'].call(kind='chat_turn')
    assert 'batch_id' not in tools['read_environment'].metadata.get_parameters_dict()['properties']
    assert set(tools)=={'read_current_batch','read_environment','read_events','search_knowledge'}
    with pytest.raises(ValueError):service.toolset(None,[],[])[0].call()


def test_window_and_tool_budget(client):
    with pytest.raises(ValueError):service.parse_window('2020-01-01','2026-01-01')
    with pytest.raises(ValueError):service.parse_window('invalid','')
    evidence=[];trace=[];tool=service.toolset(1,evidence,trace)[0]
    for _ in range(service.MAX_TOOL_CALLS):assert not tool.call().is_error
    with pytest.raises(ValueError):tool.call()
    assert len(evidence)==service.MAX_TOOL_CALLS


def test_settings_only_allowed_fields_and_secret_not_returned(client,monkeypatch):
    c,config=client;saved={};monkeypatch.setattr(agent_api,'save_settings',saved.update)
    body={'agent_enabled':True,'agent_provider':'ollama','agent_base_url':'http://127.0.0.1:11434','agent_model':'qwen3:4b'}
    assert c.put('/api/agent/settings',json=body|{'extra':'bad'}).status_code==422
    assert c.put('/api/agent/settings',json=body|{'agent_base_url':'http://outside.example'}).status_code==422
    assert c.put('/api/agent/settings',json=body|{'agent_base_url':'http://localhost:11434/v1'}).status_code==422
    assert c.put('/api/agent/settings',json=body|{'agent_api_key':''}).status_code==200
    assert 'agent_api_key' not in saved
    config['agent_api_key']='secret-actual';assert 'secret-actual' not in c.get('/api/agent/settings').text


def test_ollama_build_uses_non_thinking_mode(client):
    llm = service.build_llm()
    assert llm.thinking is False
    assert llm._model_kwargs['num_predict'] == 2048


@pytest.mark.asyncio
@pytest.mark.parametrize('fresh', [True, False])
async def test_co2_handling_uses_current_and_historical_evidence(client, monkeypatch, fresh):
    evidence, trace = [], []
    now = time.time()
    values = [
        ('read_current_batch', {'batch': {'source':'simulated'}, 'latest': {'co2':2200, 'at':now, 'source':'simulated'},
                                'sample_is_fresh':fresh, 'recipe':{'co2_max':1500}}),
        ('read_environment', {'statistics':{'co2':{'min':900,'max':2200,'avg':1215.38,'count':78}},
                              'total_records':78,'loaded_records':78,'truncated':False,'sources':['simulated']}),
    ]
    class Tool:
        def __init__(self, name, payload): self.name, self.payload = name, payload
        def call(self):
            eid = f'E{len(evidence)+1}'
            evidence.append({'id':eid,'tool':self.name,'data':self.payload})
            trace.append({'tool':self.name,'evidence_id':eid})
    monkeypatch.setattr(service, 'toolset', lambda *args: [Tool(*item) for item in values])
    result = await service.generate('CO₂超限后如何处理', 1, [], evidence, trace, llm=object())
    answer = result['answer']
    assert result['answer_origin'] == 'system_evidence'
    assert '2200 ppm' in answer and '1215.38 ppm' in answer
    assert '1500 ppm' in answer and '1000-1200' not in answer
    assert '模拟' in answer and '[E1]' in answer and '[E2]' in answer
    assert '暂停生长' not in answer and '历史最高值不代表当前读数' in answer
    assert ('最新有效采样为 2200 ppm' in answer) is fresh
    assert ('无法判断当前是否超限' in answer) is (not fresh)


@pytest.mark.parametrize('question', ['CO₂超限后如何处理', 'CO2高怎么办', '二氧化碳报警需要怎么处理'])
def test_co2_guidance_matches_common_questions(question):
    assert service.is_co2_response_request(question)


def test_co2_guidance_does_not_intercept_measurement_question():
    assert not service.is_co2_response_request('如何测量二氧化碳？')


@pytest.mark.asyncio
async def test_real_function_agent_ollama_protocol_and_history(client):
    """Runs actual FunctionAgent and Ollama adapter against a transport double."""
    from llama_index.llms.ollama import Ollama
    from ollama import AsyncClient
    captured=[]
    def respond(request):
        payload=json.loads(request.content);captured.append(payload)
        assert payload['think'] is False and payload['options']['num_ctx']==4096
        if payload['messages'][-1]['role']=='tool':
            msg={'role':'assistant','thinking':'不应显示的模型思考','content':'当前是一号菌房，数据来自模拟批次。[E1]'}
        else:
            assert len(payload['tools'])==4
            msg={'role':'assistant','content':'','tool_calls':[{'function':{'name':'read_current_batch','arguments':{}}}]}
        return httpx.Response(200,json={'model':'protocol-double','message':msg,'done':True,'done_reason':'stop','prompt_eval_count':100,'eval_count':20})
    llm=Ollama(model='protocol-double',base_url='http://model.invalid',context_window=4096,
               thinking=False,async_client=AsyncClient(host='http://model.invalid',transport=httpx.MockTransport(respond),trust_env=False))
    evidence=[];trace=[]
    result=await service.generate('请查询本菌房的最新环境记录',1,[{'role':'user','content':'请用中文'},
                    {'role':'assistant','content':'好的。［ｅ９９９］'}],evidence,trace,llm)
    assert '一号菌房' in result['answer'] and trace[0]['tool']=='read_current_batch'
    assert '不应显示的模型思考' not in result['answer']
    assert any(m['content']=='请用中文' for m in captured[0]['messages'])
    assert any(m['content']=='好的。' for m in captured[0]['messages'])
    assert '９９９' not in json.dumps(captured,ensure_ascii=False)
    assert evidence[0]['data']['batch']['id']==1
    assert '二号菌房' not in json.dumps(captured,ensure_ascii=False)


@pytest.mark.parametrize(('raw','expected'), [
    ('<think>内部内容</think>最终答案', '最终答案'),
    ('缺少开标签的思考</think>最终答案', '最终答案'),
    ('最终答案<think>未结束的思考', '最终答案'),
    ('<think>只有未结束的思考', ''),
])
def test_final_answer_does_not_expose_tagged_thinking(raw, expected):
    assert service.final_answer_text(raw) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize('question', ['请解释金针菇栽培的一般流程', '菌房编号 ROOM-A 当前环境怎么样？'])
async def test_openai_compatible_adapter_and_invalid_citation(client, question):
    from llama_index.llms.openai_like import OpenAILike
    captured=[]
    def respond(request):
        body=json.loads(request.content);captured.append(body)
        return httpx.Response(200,json={'id':'test-only','object':'chat.completion','created':1,'model':'protocol-double',
          'choices':[{'index':0,'message':{'role':'assistant','content':'不存在的引用[E999]'},'finish_reason':'stop'}],
          'usage':{'prompt_tokens':10,'completion_tokens':8,'total_tokens':18}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond),trust_env=False) as transport:
        llm=OpenAILike(model='protocol-double',api_base='http://model.invalid/v1',api_key='test-only',
             is_chat_model=True,is_function_calling_model=True,context_window=4096,max_retries=0,
             async_http_client=transport)
        with db.transaction() as session:
            room = add(session, 'room', {'name':'一号菌房','code':'ROOM-A','org_id':None})
            session.get(db.Batch, 1).room_id = room.id
        evidence = []
        result = await service.generate(question,1,[],evidence,[],llm)
    assert result['answer_origin']=='system_evidence'
    assert '[E999]' not in result['answer']
    if question.startswith('菌房编号'):
        assert evidence[0]['tool']=='read_current_batch' and '[E1]' in result['answer']
        assert '平台补查' in result['answer']
    else:
        assert '证据编号' in result['answer'] and not evidence
    assert 'tools' in captured[0] and len(captured[0]['tools'])==4


def test_unknown_room_is_not_substituted_with_current_room_even_for_co2(client):
    c,_=client; sid=create(c)
    result=send(c,sid,'９９９号菇房 CO₂ 高怎么处理？').json()
    assert result['status']=='succeeded' and result['answer_origin']=='system_evidence'
    assert '未匹配' in result['answer'] and '一号菌房' in result['answer']
    assert result['tool_calls']==[] and result['evidence']==[]


def test_room_identity_uses_registration_not_batch_id_or_stale_name(client):
    c,_=client; sid=create(c)
    with db.transaction() as session:
        room=add(session,'room',{'name':'示范菌房','code':'ROOM-A','org_id':10})
        batch=session.get(db.Batch,1); batch.org_id=10; batch.room_id=room.id
    result=send(c,sid,'当前菌房编号是多少？').json()
    assert 'ROOM-A' in result['answer'] and '一号菌房' not in result['answer']
    assert result['evidence'][0]['data']['batch']['room_registration']=='verified'
    with db.transaction() as session:
        session.get(db.Batch,1).room_id=999999
    legacy=send(c,sid,'当前菌房编号是多少？','request-0002').json()
    assert '没有可核验' in legacy['answer'] and '999999' not in str(legacy)
    assert legacy['evidence'][0]['data']['batch']['room_registration']=='unverified'


def test_session_batch_respects_organization_on_create_and_read(client):
    c,_=client
    with db.transaction() as session:
        session.get(db.Batch,1).org_id=10
        session.get(db.Batch,2).org_id=20
        session.get(db.User,1).org_id=10
    sid=create(c)
    assert c.post('/api/agent/sessions',json={'batch_id':2}).status_code==404
    assert c.get('/api/agent/sessions?batch_id=2').status_code==404
    with db.transaction() as session:
        session.get(db.Batch,1).org_id=20
    assert c.get(f'/api/agent/sessions/{sid}').status_code==404
    assert send(c,sid).status_code==404


@pytest.mark.parametrize('bad', ['当前是999号菇房。[E1]', '该批次空气正常。［ｅ９］', '菌房编号为 OTHER-ROOM。[E1]',
                                 '菌房 ROOM-NOT-FOUND 当前无数据。[E1]', '菌房 #999 当前离线。[E1]', '<think>只有思考</think>'])
def test_unusable_model_text_preserves_only_real_evidence(bad):
    evidence=[{'id':'E1','tool':'read_current_batch','data':{'latest':None}}]
    room={'id':10,'name':'一号菌房','code':'ROOM-A'}
    result=service.validate_answer(bad,evidence,room)
    assert result['answer_origin']=='system_evidence'
    assert '[E1]' in result['answer'] and bad not in result['answer']
    assert '没有采样记录' in result['answer']


def test_valid_room_code_and_fullwidth_citation():
    result=service.validate_answer('菌房编号为 `ROOM-A`。［ｅ１］',[{'id':'E1'}],
                                   {'id':10,'name':'一号菌房','code':'ROOM-A'})
    assert result['answer']=='菌房编号为 `ROOM-A`。[E1]' and result['warnings']==[]


@pytest.mark.parametrize(('exc','code'), [(httpx.ConnectError('private URL'),'unavailable'),
                                           (httpx.ReadTimeout('private URL'),'timeout'),
                                           (service.EmptyModelAnswer(),'empty_answer')])
def test_generation_error_categories_are_redacted(exc,code):
    result=service.generation_failure(exc,[])
    assert result['error_code']==code and 'private URL' not in result['error']


@pytest.mark.asyncio
@pytest.mark.parametrize(('initial', 'retry', 'expected'), [
    ('彩虹由光在水滴中折射和色散形成。', None, '折射'),
    ('', '请补充你所在的城市。', '补充'),
    (400, '彩虹由光在水滴中折射和色散形成。', '折射'),
    ('<think>无最终正文</think>', '', '暂时无法回答'),
])
async def test_general_answer_and_one_plain_retry(client, initial, retry, expected):
    from llama_index.llms.ollama import Ollama
    from ollama import AsyncClient
    calls = []

    def respond(request):
        body = json.loads(request.content)
        calls.append(body)
        content = initial if len(calls) == 1 else retry
        if content == 400:
            return httpx.Response(400, json={'error': 'tools not accepted'})
        return httpx.Response(200, json={'message': {'role':'assistant','content':content},'done':True})

    transport = AsyncClient(host='http://model.invalid', transport=httpx.MockTransport(respond), trust_env=False)
    llm = Ollama(model='protocol-double', context_window=4096, thinking=False, async_client=transport)
    evidence, trace = [], []
    try:
        result = await service.generate('彩虹是怎么形成的？', 1, [], evidence, trace, llm)
    finally:
        await transport._client.aclose()
    assert expected in result['answer'] and not result['warnings'] and not evidence and not trace
    assert len(calls) == (1 if retry is None else 2)
    if retry is not None:
        assert not calls[1].get('tools')


@pytest.mark.asyncio
@pytest.mark.parametrize(('question', 'tool', 'arguments', 'expected'), [
    ('当前批次最近24小时平均湿度是多少？', 'read_current_batch', {}, '没有取得所需的历史环境统计'),
    ('当前批次有哪些风机指令回执？', 'read_events', {'kind':'alarm'}, '没有取得所需的指令与回执'),
    ('请查知识库里的栽培资料', 'search_knowledge', {'question':'金针菇'}, '没有匹配资料'),
    ('当前批次的历史温度是多少？', 'read_environment', {'start_time':'错误日期'}, '没有取得所需的历史环境统计'),
])
async def test_platform_does_not_use_wrong_or_missing_evidence(client, monkeypatch, question, tool, arguments, expected):
    from llama_index.llms.ollama import Ollama
    from ollama import AsyncClient
    monkeypatch.setattr(service.knowledge, 'retrieve', lambda _: {'citations':[], 'warnings':[]})
    calls = []

    def respond(request):
        body = json.loads(request.content)
        calls.append(body)
        message = {'role':'assistant','content':'未经核实的模型判断。'}
        if len(calls) == 1:
            message = {'role':'assistant','content':'','tool_calls':[{'function':{'name':tool,'arguments':arguments}}]}
        return httpx.Response(200, json={'message':message,'done':True})

    transport = AsyncClient(host='http://model.invalid', transport=httpx.MockTransport(respond), trust_env=False)
    llm = Ollama(model='protocol-double', context_window=4096, thinking=False, async_client=transport)
    evidence, trace = [], []
    try:
        result = await service.generate(question, 1, [], evidence, trace, llm)
    finally:
        await transport._client.aclose()
    assert result['answer_origin'] == 'system_evidence' and expected in result['answer']
    assert '未经核实' not in result['answer'] and len(calls) == 2
    assert len(evidence) == (0 if 'start_time' in arguments else 1)


def test_saved_analysis_handoff_is_visible_to_other_account(client, monkeypatch):
    c, _ = client
    base = '/api/batches/1/analysis'
    snapshot = c.post(f'{base}/snapshots', json={'source': 'demo_fixture'}).json()
    run = c.post(f'{base}/runs', json={'snapshot_id': snapshot['id']}).json()
    body = {'batch_id': 1, 'analysis_id': run['id']}
    assert c.post('/api/agent/sessions', json=body).status_code == 404
    handoff = c.post(f"{base}/runs/{run['id']}/assistant-handoff")
    assert handoff.status_code == 200
    auth = c.post('/api/auth/login', json={'username': 'b', 'password': 'test-password'}).json()
    c.headers['Authorization'] = 'Bearer ' + auth['token']
    assert c.get(f'{base}/runs').json()[0]['assistant_handoff'] is True
    assert c.post('/api/agent/sessions', json=body | {'batch_id': 2}).status_code == 404
    created = c.post('/api/agent/sessions', json=body)
    assert created.status_code == 200, created.text
    sid = created.json()['id']

    class Model:
        async def achat(self, messages):
            context = json.loads(messages[0].content.split('本轮证据 [E1]：')[1])
            assert context['analysis_id'] == run['id']
            assert context['counts'] == run['result']['counts']
            assert context['metrics']['temperature']['flagged_count'] == 48
            return SimpleNamespace(message=SimpleNamespace(content='温度偏高窗口见分析。[E1]'))

    monkeypatch.setattr(service, 'build_llm', Model)
    for index in range(2):
        response = send(c, sid, '哪些时段需要关注？', f'analysis-test-{index}').json()
        assert response['status'] == 'succeeded', response
        assert response['answer'].endswith('[E1]')
        assert response['evidence'][0]['data']['analysis_id'] == run['id']
        assert response['evidence'][0]['tool'] == 'read_batch_analysis'


@pytest.mark.asyncio
async def test_analysis_prompt_uses_beijing_display_times_without_changing_evidence():
    payload = {'analysis_id': 42, 'batch_id': 1, 'source': 'demo_fixture',
               'start_time': 1796083200, 'end_time': 1796084100, 'counts': {'eligible': 1},
               'metrics': {'temperature': {'name': '温度', 'threshold': 26, 'flagged_count': 1,
                   'examples': [{'start': 1796083200, 'end': 1796084100, 'mean': 28}]}}}
    before = json.dumps(payload, ensure_ascii=False)

    class Model:
        async def achat(self, messages):
            prompt = messages[0].content
            context = json.loads(prompt.split('本轮证据 [E1]：')[1])
            assert context['start_time'] == '2026-12-01 08:00'
            assert context['metrics']['temperature']['examples'][0]['end'] == '2026-12-01 08:15'
            assert '不复述问题' in prompt and '不连续窗口' in prompt
            assert context['timezone'] == 'Asia/Shanghai'
            return SimpleNamespace(message=SimpleNamespace(content='温度需要关注。[E1]'))

    answer = await service.ask_about_analysis(Model(), '哪些指标要关注？', [], payload)
    assert answer == '温度需要关注。[E1]'
    assert json.dumps(payload, ensure_ascii=False) == before
