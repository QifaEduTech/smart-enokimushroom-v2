"""HTTP regressions, isolated SQLite and explicit test fixtures only.
No weights, hardware or external model service are used.
"""
import time
import pytest
from app import api,domain as d,vision
from app.db import transaction,Record,User,records
from app.security import password_hash
from test_core import client,batch


def recipe_payload(**overrides):
    return {key:value for key,value in d.DEFAULT_RECIPE.items() if key!='version'}|overrides


def operator(client):
    with transaction() as db:db.add(User(username='operator',password=password_hash('operator-password'),role='operator'))
    result=client.post('/api/auth/login',json={'username':'operator','password':'operator-password'})
    client.headers['Authorization']='Bearer '+result.json()['token']


def device_headers(monkeypatch):
    monkeypatch.setattr(api,'settings',lambda:{'device_token':'test-device-credential','storage_secret':'separate-internal-credential'})
    return {'X-Device-Token':'test-device-credential'}


def payload(batch_id,device='ctrl-a',message='sample-1',stamp=None):
    return {'batch_id':batch_id,'device_id':device,'message_id':message,'captured_at':time.time() if stamp is None else stamp,
            'metrics':{'temperature':15,'humidity':85,'co2':900,'lux':0}}


def test_recipe_update_cancels_pending_command_and_late_ack(client):
    id=batch(client);client.patch(f'/api/batches/{id}',json={'mode':'MANUAL'});d.tick()
    command=client.post(f'/api/batches/{id}/commands',json={'device':'fan','value':50}).json()
    old_version=client.get(f'/api/batches/{id}/overview').json()['batch']['state']['mode_version']
    updated=client.post(f'/api/batches/{id}/recipe',json=recipe_payload(co2_max=1800))
    assert updated.status_code==200
    overview=client.get(f'/api/batches/{id}/overview').json()
    assert overview['commands'][0]['status']=='cancelled'
    assert overview['batch']['state']['mode_version']==old_version+1
    with transaction() as db:
        row=db.get(Record,command['id']);d.acknowledge(db,row,'succeeded','late receipt')
        assert row.data['status']=='cancelled'
        assert d.get_batch(db,id).state['outputs'].get('fan',0)==0


def test_stage_switch_cancels_old_recipe_command(client):
    id=batch(client);client.patch(f'/api/batches/{id}',json={'mode':'MANUAL'});d.tick()
    assert client.post(f'/api/batches/{id}/commands',json={'device':'fan','value':50}).status_code==200
    assert client.patch(f'/api/batches/{id}',json={'stage':'采收期'}).status_code==200
    assert client.get(f'/api/batches/{id}/overview').json()['commands'][0]['status']=='cancelled'


def test_one_controller_per_batch_and_cross_batch_ack(client,monkeypatch):
    headers=device_headers(monkeypatch)
    a=batch(client,'DEVICE-A','device');b=batch(client,'DEVICE-B','device')
    assert client.post('/api/devices/bind',json={'batch_id':a,'device_id':'ctrl-a'}).status_code==200
    assert client.post('/api/devices/bind',json={'batch_id':a,'device_id':'ctrl-extra'}).status_code==409
    assert client.post('/api/devices/bind',json={'batch_id':b,'device_id':'ctrl-b'}).status_code==200
    client.patch(f'/api/batches/{a}',json={'mode':'MANUAL'})
    assert client.post('/api/devices/telemetry',json=payload(a),headers=headers).status_code==200
    command=client.post(f'/api/batches/{a}/commands',json={'device':'fan','value':50}).json()
    assert client.get('/api/devices/ctrl-b/commands',headers=headers).json()==[]
    wrong=client.post('/api/devices/ctrl-b/ack',json={'command_id':command['command_id'],'status':'succeeded','note':'wrong controller'},headers=headers)
    assert wrong.status_code==404
    right=client.post('/api/devices/ctrl-a/ack',json={'command_id':command['command_id'],'status':'succeeded','note':'fixture only'},headers=headers)
    assert right.status_code==200 and right.json()['status']=='succeeded'
    assert client.post('/api/devices/telemetry',json=payload(b),headers=headers).status_code==403


def test_device_credential_cannot_shutdown_app(client,monkeypatch):
    headers=device_headers(monkeypatch)
    assert client.post('/api/internal/stop',headers=headers).status_code==401


def test_future_device_sample_is_retained_but_cannot_control(client,monkeypatch):
    headers=device_headers(monkeypatch);id=batch(client,source='device')
    client.post('/api/devices/bind',json={'batch_id':id,'device_id':'ctrl-a'})
    client.patch(f'/api/batches/{id}',json={'mode':'MANUAL'})
    future=client.post('/api/devices/telemetry',json=payload(id,stamp=time.time()+30),headers=headers)
    assert future.status_code==200 and future.json()['quality']=='FUTURE'
    assert client.post(f'/api/batches/{id}/commands',json={'device':'fan','value':50}).status_code==409
    assert client.post('/api/devices/telemetry',json=payload(id,message='far-future',stamp=time.time()+120),headers=headers).status_code==422
    duplicate=client.post('/api/devices/telemetry',json=payload(id),headers=headers)
    assert duplicate.json()['id']==future.json()['id'] and duplicate.json()['quality']=='FUTURE'


def test_telemetry_rejects_nonfinite_time_and_boolean_metric(client,monkeypatch):
    import json
    headers=device_headers(monkeypatch);headers['Content-Type']='application/json'
    id=batch(client,source='device');client.post('/api/devices/bind',json={'batch_id':id,'device_id':'ctrl-a'})
    body=payload(id);body['captured_at']=float('nan')
    assert client.post('/api/devices/telemetry',content=json.dumps(body),headers=headers).status_code==422
    body=payload(id);body['metrics']['humidity']=True
    assert client.post('/api/devices/telemetry',json=body,headers=headers).status_code==422


def seed_vision(id):
    with transaction() as db:
        inference=d.add(db,'inference',{'review_status':'pending','risk_level':'PENDING','detections':[],'model_version':'fixture-not-real-model'},id)
        alarm=d.alarm(db,id,f'VISION:{inference.id}','候选等待人工复核','model')
        return inference.id,alarm.id


def test_visual_review_updates_risk_with_actor_and_requires_login(client):
    id=batch(client);inference,alarm=seed_vision(id)
    action={'action':'resolve','risk_level':'HIGH','note':'人工检查原图与记录后要求继续隔离复查'}
    assert client.post(f'/api/alarms/{alarm}/review',json=action,headers={'Authorization':'Bearer invalid'}).status_code==401
    operator(client)
    result=client.post(f'/api/alarms/{alarm}/review',json=action)
    assert result.status_code==200
    with transaction() as db:
        data=db.get(Record,inference).data
        assert data['risk_level']=='HIGH' and data['risk_source']=='manual_review' and data['reviewer']=='operator'
        assert data['review_status']=='resolved'
    assert client.post(f'/api/alarms/{alarm}/review',json={'action':'close','note':'完成复核闭环'}).status_code==200
    assert client.post(f'/api/alarms/{alarm}/review',json=action).status_code==409


def test_visual_review_invalid_risk_and_premature_close_do_not_mutate(client):
    id=batch(client);inference,alarm=seed_vision(id)
    assert client.post(f'/api/alarms/{alarm}/review',json={'action':'close','note':'尚未处置'}).status_code==409
    assert client.post(f'/api/alarms/{alarm}/review',json={'action':'resolve','risk_level':'CRITICAL','note':'invalid level'}).status_code==422
    with transaction() as db:
        assert db.get(Record,inference).data['risk_level']=='PENDING'
        assert db.get(Record,alarm).data['status']=='open'


def test_operator_cannot_register_model_or_bind_hardware(client):
    id=batch(client,source='device');operator(client)
    model={'name':'test','version':'v1','path':'models/missing.pt','classes':['mold']}
    assert client.post('/api/models',json=model).status_code==403
    assert client.post('/api/devices/bind',json={'batch_id':id,'device_id':'ctrl'}).status_code==403
    assert client.get('/api/settings').status_code==403


def test_missing_model_and_invalid_upload_fail_without_records(client,monkeypatch):
    id=batch(client)
    assert client.post(f'/api/batches/{id}/vision',files={'file':('bad.png',b'not image')}).status_code==503
    assert client.post(f'/api/batches/{id}/video',files={'file':('video.mp4',b'not video')}).status_code==503
    monkeypatch.setattr(vision,'model_state',lambda db:{'model_ready':True})
    assert client.post(f'/api/batches/{id}/vision',files={'file':('bad.png',b'not image')}).status_code==422
    assert client.post(f'/api/batches/{id}/video',files={'file':('bad.exe',b'not video')}).status_code==422
    assert client.get(f'/api/batches/{id}/inferences').json()==[]
    assert client.get('/api/jobs').json()==[]


def test_invalid_model_path_and_nonexistent_activation(client):
    model={'name':'test','version':'v1','path':'../outside.pt','classes':['mold']}
    assert client.post('/api/models',json=model).status_code==422
    assert client.post('/api/models/999999/activate').status_code==404
    assert client.get('/api/models').json()['model_ready'] is False


def test_command_strict_numbers_and_extra_fields(client):
    id=batch(client);client.patch(f'/api/batches/{id}',json={'mode':'MANUAL'});d.tick()
    for value in (True,1.5,'50',-1,101):
        assert client.post(f'/api/batches/{id}/commands',json={'device':'fan','value':value}).status_code==422
    assert client.post(f'/api/batches/{id}/commands',json={'device':'fan','value':50,'force':True}).status_code==422


def test_whitespace_review_note_is_not_an_audit_reason(client):
    id=batch(client);_,alarm=seed_vision(id)
    assert client.post(f'/api/alarms/{alarm}/review',json={'action':'resolve','risk_level':'HIGH','note':'   '}).status_code==422

@pytest.mark.parametrize('invalid_id',[None,True,'1',{'id':1},[1]])
def test_device_binding_requires_strict_batch_id(client,invalid_id):
    batch(client,source='device')
    assert client.post('/api/devices/bind',json={'batch_id':invalid_id,'device_id':'ctrl-a'}).status_code==422


def test_model_delete_hides_record_and_blocks_active(client,tmp_path,monkeypatch):
    monkeypatch.setattr(vision,'ROOT',tmp_path)
    (tmp_path/'models').mkdir();(tmp_path/'models/fake.pt').write_bytes(b'contract fixture only')
    model={'name':'m','version':'v1','path':'models/fake.pt','classes':['enoki']}
    reg=client.post('/api/models',json=model).json()
    mid=reg['id']
    assert client.delete(f'/api/models/{mid}').json()['status']=='deleted'
    assert all(item['id']!=mid for item in client.get('/api/models').json()['items'])
    assert client.delete(f'/api/models/{mid}').status_code==404
    assert client.delete('/api/models/999999').status_code==404
def test_recipe_lux_fields_enable_and_validate_auto_light(client):
    id=batch(client)
    ok=client.post(f'/api/batches/{id}/recipe',json=recipe_payload(lux_min=100.0,lux_recover=300.0))
    assert ok.status_code==200
    saved=client.get(f'/api/batches/{id}/recipe').json()
    assert saved['lux_min']==100.0 and saved['lux_recover']==300.0
    assert client.post(f'/api/batches/{id}/recipe',json=recipe_payload(lux_min=300.0,lux_recover=300.0)).status_code==422
    assert client.post(f'/api/batches/{id}/recipe',json=recipe_payload(lux_min=0.0,lux_recover=50.0)).status_code==422
    legacy={k:v for k,v in recipe_payload().items() if not k.startswith('lux_')}
    assert client.post(f'/api/batches/{id}/recipe',json=legacy).status_code==200
    assert client.get(f'/api/batches/{id}/recipe').json()['lux_min']==0.0


def test_recipe_lux_fields_enable_and_validate_auto_light(client):
    id=batch(client)
    ok=client.post(f'/api/batches/{id}/recipe',json=recipe_payload(lux_min=100.0,lux_recover=300.0))
    assert ok.status_code==200
    saved=client.get(f'/api/batches/{id}/recipe').json()
    assert saved['lux_min']==100.0 and saved['lux_recover']==300.0
    assert client.post(f'/api/batches/{id}/recipe',json=recipe_payload(lux_min=300.0,lux_recover=300.0)).status_code==422
    assert client.post(f'/api/batches/{id}/recipe',json=recipe_payload(lux_min=0.0,lux_recover=50.0)).status_code==422
    legacy={k:v for k,v in recipe_payload().items() if not k.startswith('lux_')}
    assert client.post(f'/api/batches/{id}/recipe',json=legacy).status_code==200
    assert client.get(f'/api/batches/{id}/recipe').json()['lux_min']==0.0
