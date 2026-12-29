import time
from pathlib import Path
import pytest
from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.db import initialize,transaction,Batch,Record,records
from app.security import create_admin
from app.api import router
from app.experiments import router as experiments
from app import domain as d

@pytest.fixture
def client(tmp_path):
    initialize('sqlite:///'+str(tmp_path/'test.sqlite'))
    create_admin('tester','test-password-123')
    app=FastAPI();app.include_router(router);app.include_router(experiments)
    with TestClient(app) as c:
        token=c.post('/api/auth/login',json={'username':'tester','password':'test-password-123'}).json()['token']
        c.headers['Authorization']='Bearer '+token
        yield c

def batch(c,code='TEST',source='simulated'):
    r=c.post('/api/batches',json={'code':code,'name':'测试批次','room':'测试菌房','source':source})
    assert r.status_code==200,r.text
    return r.json()['id']

def test_auth_and_admin(client):
    assert client.post('/api/auth/login',json={'username':'tester','password':'wrong'}).status_code==401
    assert client.get('/api/batches',headers={'Authorization':'Bearer invalid'}).status_code==401
    assert client.post('/api/devices/telemetry',json={}).status_code==401

def test_initial_admin_password_and_existing_account(client):
    assert create_admin('admin', '123456') is True
    assert client.post('/api/auth/login', json={'username': 'admin', 'password': '123456'}).status_code == 200
    assert create_admin('admin', 'different-password') is False
    assert client.post('/api/auth/login', json={'username': 'admin', 'password': '123456'}).status_code == 200

def test_batch_isolation_and_conflict(client):
    a=batch(client);b=batch(client,'SECOND')
    assert client.post('/api/batches',json={'code':'TEST','name':'x','room':'x'}).status_code==409
    with transaction() as db:d.add(db,'event',{'title':'only first'},a)
    assert not client.get(f'/api/batches/{b}/archive').json()['inference']
    assert all(x['batch_id']==b for x in client.get(f'/api/batches/{b}/archive').json()['event'])

def test_simulated_control_and_ack(client):
    id=batch(client)
    client.patch(f'/api/batches/{id}',json={'mode':'AUTO','scenario':'HIGH_CO2'})
    with transaction() as db:
        d.add(db,'recipe',d.DEFAULT_RECIPE|{'hold_seconds':0},id)
    d.tick()
    with transaction() as db:
        commands=records(db,'command',id);assert len(commands)==1
        cmd=commands[0];assert cmd.data['status']=='dispatched';cmd.at-=3
        get=d.get_batch(db,id);get.state=get.state|{'last_tick':0}
    d.tick()
    output=client.get(f'/api/batches/{id}/overview').json()
    assert output['commands'][0]['status']=='succeeded'
    assert output['latest']['co2']==900
    assert output['alarms'][0]['status']=='recovered'

def test_expiry_and_replay_ack(client):
    id=batch(client);client.patch(f'/api/batches/{id}',json={'mode':'MANUAL'})
    d.tick()
    response=client.post(f'/api/batches/{id}/commands',json={'device':'fan','value':50})
    assert response.status_code==200
    with transaction() as db:
        cmd=db.get(Record,response.json()['id']);cmd.data=cmd.data|{'expires_at':time.time()-1}
        d.acknowledge(db,cmd,'succeeded','late')
        assert cmd.data['status']=='timed_out'
        d.acknowledge(db,cmd,'succeeded','duplicate')
        assert cmd.data['status']=='timed_out'

def test_mode_switch_cancels(client):
    id=batch(client);client.patch(f'/api/batches/{id}',json={'mode':'MANUAL'});d.tick()
    assert client.post(f'/api/batches/{id}/commands',json={'device':'fan','value':50}).status_code==200
    client.patch(f'/api/batches/{id}',json={'mode':'PAUSED'})
    assert client.get(f'/api/batches/{id}/overview').json()['commands'][0]['status']=='cancelled'
    assert client.post(f'/api/batches/{id}/commands',json={'device':'fan','value':50}).status_code==409

def test_offline_cannot_control(client):
    id=batch(client);client.patch(f'/api/batches/{id}',json={'mode':'MANUAL','scenario':'OFFLINE'});d.tick()
    assert client.post(f'/api/batches/{id}/commands',json={'device':'fan','value':50}).status_code==409
    assert client.get(f'/api/batches/{id}/overview').json()['latest']['humidity'] is None

def test_recipe_hysteresis_validation(client):
    id=batch(client)
    payload={k:v for k,v in d.DEFAULT_RECIPE.items() if k!='version'}
    payload['co2_recover']=payload['co2_max']
    assert client.post(f'/api/batches/{id}/recipe',json=payload).status_code==422

def test_telemetry_idempotent_and_range(client):
    id=batch(client)
    with transaction() as db:
        b=d.get_batch(db,id);p={'temperature':15,'humidity':85,'co2':900,'lux':0}
        a=d.sample(db,b,p,'simulated','same');other=d.sample(db,b,p,'simulated','same')
        assert a.id==other.id and len(records(db,'telemetry',id))==1
        with pytest.raises(HTTPException):d.validate_metrics(p|{'humidity':float('nan')})
        with pytest.raises(HTTPException):d.validate_metrics(p|{'humidity':True})

def test_report_repeat_and_batch_scope(client):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    id=batch(client);other=batch(client,'OTHER');day=datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    with transaction() as db:
        d.sample(db,d.get_batch(db,id),{'temperature':15,'humidity':85,'co2':900,'lux':0},'simulated','one')
        d.sample(db,d.get_batch(db,other),{'temperature':40,'humidity':40,'co2':3000,'lux':10},'simulated','two')
    first=client.post(f'/api/batches/{id}/reports?date={day}').json()
    second=client.post(f'/api/batches/{id}/reports?date={day}').json()
    assert first['id']==second['id'] and second['statistics']['temperature']['avg']==15
    assert client.get(f'/api/reports/{first["id"]}/export?format=csv').status_code==200

def test_missing_model_fails_closed(client):
    id=batch(client)
    response=client.post(f'/api/batches/{id}/vision',files={'file':('any.png',b'not an image')})
    assert response.status_code==503 and response.json()['detail']['status']=='model_not_ready'
    assert client.get(f'/api/batches/{id}/inferences').json()==[]

def test_growth_not_fake_prediction(client):
    id=batch(client)
    assert client.post(f'/api/batches/{id}/growth',json={'note':'人工观察','stage':'生长期','height_mm':40,'method':'标尺'}).status_code==200
    result=client.get(f'/api/batches/{id}/growth').json()
    assert result['prediction'] is None and result['items'][0]['source']=='manual'

def test_experiment_metrics_validation(client):
    payload={'name':'外部评估','dataset_version':'data1','model_version':'v1','split':'test','metrics':{'map50':99},'source':'用户后续评估'}
    assert client.post('/api/experiments',json=payload).status_code==422
    payload['metrics']['map50']=.6
    r=client.post('/api/experiments',json=payload)
    assert r.status_code==200 and not r.json()['verified_by_app']
