"""Org/room/device registry, user management, telemetry history, control v2,
disease event closed loop, cameras and statistics. Isolated SQLite; no hardware.
"""
import io
import threading
import time
import pytest
from PIL import Image
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.db import initialize, transaction, Record, records
from app.security import create_admin, password_hash
from app.api import router
from app.experiments import router as experiments
from app.agent_api import router as agent
from app.admin_api import router as admin_api
from app.ops_api import router as ops
from app import domain as d


@pytest.fixture
def client(tmp_path):
    initialize('sqlite:///'+str(tmp_path/'test.sqlite'))
    create_admin('tester', 'test-password-123')
    app = FastAPI()
    for r in (router, experiments, agent, admin_api, ops):
        app.include_router(r)
    with TestClient(app) as c:
        token = c.post('/api/auth/login', json={'username': 'tester', 'password': 'test-password-123'}).json()['token']
        c.headers['Authorization'] = 'Bearer ' + token
        yield c


def make_org(c, code='ORG-A'):
    r = c.post('/api/orgs', json={'code': code, 'name': f'组织{code}', 'note': ''})
    assert r.status_code == 200, r.text
    return r.json()['id']


def make_user(c, username, role, org_id, password='user-password-123'):
    r = c.post('/api/users', json={'username': username, 'password': password, 'role': role,
                                   'org_id': org_id, 'display_name': username})
    assert r.status_code == 200, r.text
    return r.json()


def login(c, username, password):
    r = c.post('/api/auth/login', json={'username': username, 'password': password})
    assert r.status_code == 200, r.text
    return r.json()['token']


# ---------- D01 registry & permissions ----------

def test_org_room_device_registry_flow(client):
    org = make_org(client)
    room = client.post('/api/rooms', json={'code': 'ROOM-1', 'name': '一号菌房', 'org_id': org}).json()
    assert room['name'] == '一号菌房'
    assert client.post('/api/rooms', json={'code': 'ROOM-1', 'name': '重复', 'org_id': org}).status_code == 409
    device = client.post('/api/devices', json={'code': 'CTRL-1', 'name': '主控', 'type': 'controller',
                                               'org_id': org, 'room_id': room['id']}).json()
    assert device['secret'] and device['online'] is False
    assert client.post('/api/devices', json={'code': 'CTRL-1', 'name': '重复', 'type': 'controller'}).status_code == 409
    cameras = client.post('/api/cameras', json={'code': 'CAM-1', 'name': '巡检相机', 'org_id': org}).json()
    assert cameras['camera']['protocol'] == 'http_push'
    listed = client.get('/api/devices').json()
    assert {d['device_id'] for d in listed} == {'CTRL-1', 'CAM-1'}
    diag = client.get('/api/devices/CTRL-1/diagnostics').json()
    assert diag['status'] == 'offline' and '预测模型' in diag['note']


def test_device_archive_restore_and_rebind_guard(client):
    org = make_org(client)
    client.post('/api/rooms', json={'code': 'ROOM-AR', 'name': '菌房AR', 'org_id': org})
    device = client.post('/api/devices', json={'code': 'CTRL-AR', 'name': '归档设备', 'type': 'controller',
                                               'org_id': org}).json()
    batch_id = client.post('/api/batches', json={'code': 'AR-B1', 'name': '归档批次', 'room': '菌房',
                                                 'source': 'device', 'org_id': org}).json()['id']
    assert client.post('/api/devices/CTRL-AR/bind', json={'batch_id': batch_id}).status_code == 200
    # a bound device must not be archived; unbind first (safer: refuse instead of auto-unbind)
    assert client.patch('/api/devices/CTRL-AR', json={'archived': True}).status_code == 409
    assert client.post('/api/devices/CTRL-AR/unbind').status_code == 200
    assert client.patch('/api/devices/CTRL-AR', json={'archived': True}).status_code == 200
    # archived devices leave the default list and cannot rebind or rotate
    assert client.get('/api/devices').json() == []
    archived = client.get('/api/devices?include_archived=true').json()
    assert [d['device_id'] for d in archived] == ['CTRL-AR'] and archived[0]['archived'] is True
    assert client.post('/api/devices/CTRL-AR/bind', json={'batch_id': batch_id}).status_code == 409
    assert client.post('/api/devices/CTRL-AR/secret').status_code == 409
    # history stays queryable while archived
    assert client.get('/api/devices/CTRL-AR/events').json()[0]['action'] == 'archive'
    # restore returns the device to service
    assert client.patch('/api/devices/CTRL-AR', json={'archived': False}).status_code == 200
    assert [d['device_id'] for d in client.get('/api/devices').json()] == ['CTRL-AR']
    assert client.post('/api/devices/CTRL-AR/bind', json={'batch_id': batch_id}).status_code == 200


def test_camera_patch_edit_archive_and_push_guard(client):
    org = make_org(client)
    room = client.post('/api/rooms', json={'code': 'ROOM-CAM', 'name': '菌房CAM', 'org_id': org}).json()
    camera = client.post('/api/cameras', json={'code': 'CAM-ED', 'name': '旧名', 'org_id': org,
                                               'interval_s': 5}).json()
    assert camera['camera']['interval_s'] == 5
    # PATCH edits name / org / room / interval
    edited = client.patch('/api/cameras/CAM-ED', json={'name': '新名', 'org_id': org, 'room_id': room['id'],
                                                       'interval_s': 10}).json()
    assert edited['name'] == '新名' and edited['room_id'] == room['id']
    assert edited['camera']['interval_s'] == 10
    # archive hides it from the camera list and blocks snapshot push
    assert client.patch('/api/cameras/CAM-ED', json={'archived': True}).status_code == 200
    assert client.get('/api/cameras').json() == []
    assert [c['device_id'] for c in client.get('/api/cameras?include_archived=true').json()] == ['CAM-ED']
    push = client.post('/api/cameras/CAM-ED/frame', files={'file': ('f.png', png_bytes(), 'image/png')},
                       headers={'X-Device-Id': 'CAM-ED', 'X-Device-Token': camera['secret']})
    assert push.status_code == 404
    assert client.get('/api/cameras/CAM-ED/preview').status_code == 404
    assert client.get('/api/cameras/CAM-ED/stream-ticket').status_code == 404
    # archived camera keeps history and can be restored
    assert client.patch('/api/cameras/CAM-ED', json={'archived': False}).status_code == 200
    assert [c['device_id'] for c in client.get('/api/cameras').json()] == ['CAM-ED']
    # archived code cannot be re-registered; non-camera codes are not editable here
    assert client.post('/api/cameras', json={'code': 'CAM-ED', 'name': 'x'}).status_code == 409
    assert client.patch('/api/cameras/CTRL-1', json={'name': 'x'}).status_code == 404


def test_device_and_camera_views_hide_secret_and_carry_names(client):
    org = make_org(client)
    room = client.post('/api/rooms', json={'code': 'ROOM-VIEW', 'name': '视野菌房', 'org_id': org}).json()
    device = client.post('/api/devices', json={'code': 'CTRL-VIEW', 'name': '视野设备', 'type': 'controller',
                                               'org_id': org, 'room_id': room['id']}).json()
    camera = client.post('/api/cameras', json={'code': 'CAM-VIEW', 'name': '视野相机', 'org_id': org,
                                               'room_id': room['id']}).json()
    # registration responses still carry the one-time secret
    assert device['secret'] and camera['secret']
    listed_devices = {d['device_id']: d for d in client.get('/api/devices').json()}
    listed_cameras = {c['device_id']: c for c in client.get('/api/cameras').json()}
    # list views never expose per-device credentials but do resolve org/room names
    assert 'secret' not in listed_devices['CTRL-VIEW'] and 'secret' not in listed_cameras['CAM-VIEW']
    assert listed_cameras['CAM-VIEW']['org_name']
    assert listed_cameras['CAM-VIEW']['room_name'] == '视野菌房'
    assert listed_devices['CTRL-VIEW']['room_name'] == '视野菌房'
    edited = client.patch('/api/cameras/CAM-VIEW', json={'name': '改名相机'}).json()
    assert edited['room_name'] == '视野菌房' and 'secret' not in edited


def test_org_archive_checks_active_batches_only_and_restores(client):
    org = make_org(client)
    batch_id = client.post('/api/batches', json={'code': 'ORG-AR-B1', 'name': '组织归档批次', 'room': '菌房',
                                                 'source': 'simulated', 'org_id': org}).json()['id']
    # an archived batch no longer blocks archiving its organization
    assert client.patch(f'/api/batches/{batch_id}', json={'archived': True}).status_code == 200
    assert client.patch(f'/api/orgs/{org}', json={'archived': True}).status_code == 200
    assert client.get('/api/orgs').json() == []
    # restore keeps the historical batch reachable
    assert client.patch(f'/api/orgs/{org}', json={'archived': False}).status_code == 200
    overview = client.get(f'/api/batches/{batch_id}/overview').json()
    assert overview['batch']['archived'] is True
    # an active batch still blocks archiving
    active = client.post('/api/batches', json={'code': 'ORG-AR-B2', 'name': '活跃批次', 'room': '菌房',
                                               'source': 'simulated', 'org_id': org}).json()['id']
    assert client.patch(f'/api/orgs/{org}', json={'archived': True}).status_code == 409


def test_room_archive_checks_active_batches_and_restores(client):
    org = make_org(client)
    room = client.post('/api/rooms', json={'code': 'ROOM-AR', 'name': '归档菌房', 'org_id': org}).json()
    rid = room['id']
    batch_id = client.post('/api/batches', json={'code': 'ROOM-AR-B1', 'name': '菌房批次', 'room': '菌房',
                                                 'source': 'simulated', 'org_id': org, 'room_id': rid}).json()['id']
    # an active batch blocks archiving the room
    assert client.patch(f'/api/rooms/{rid}', json={'archived': True}).status_code == 409
    assert client.patch(f'/api/batches/{batch_id}', json={'archived': True}).status_code == 200
    assert client.patch(f'/api/rooms/{rid}', json={'archived': True}).status_code == 200
    assert all(r['id'] != rid for r in client.get('/api/rooms').json())
    # restore via PATCH brings the room back
    assert client.patch(f'/api/rooms/{rid}', json={'archived': False}).status_code == 200
    assert any(r['id'] == rid for r in client.get('/api/rooms').json())


def test_user_management_disable_reset_and_roles(client):
    org = make_org(client)
    make_user(client, 'op1', 'operator', org)
    make_user(client, 'view1', 'viewer', org)
    token = login(client, 'op1', 'user-password-123')
    headers = {'Authorization': 'Bearer ' + token}
    # operator can create a batch inside its org
    created = client.post('/api/batches', json={'code': 'OP-B1', 'name': '操作员批次', 'room': '菌房',
                                                'source': 'simulated'}, headers=headers)
    assert created.status_code == 200
    # viewer is read-only at API level
    vtoken = login(client, 'view1', 'user-password-123')
    vheaders = {'Authorization': 'Bearer ' + vtoken}
    assert client.post('/api/batches', json={'code': 'V-B1', 'name': 'x', 'room': 'x'}, headers=vheaders).status_code == 403
    assert client.get('/api/batches', headers=vheaders).status_code == 200
    # disable blocks login and kills sessions
    users = {u['username']: u for u in client.get('/api/users').json()}
    assert client.post(f"/api/users/{users['view1']['id']}/disable").status_code == 200
    assert client.post('/api/auth/login', json={'username': 'view1', 'password': 'user-password-123'}).status_code == 401
    assert client.get('/api/users', headers=vheaders).status_code == 401
    # password reset invalidates existing sessions
    reset = client.post(f"/api/users/{users['op1']['id']}/password", json={'password': 'new-password-456'})
    assert reset.status_code == 200
    assert client.get('/api/batches', headers=headers).status_code == 401
    assert login(client, 'op1', 'new-password-456')


def test_cross_org_data_isolation(client):
    org_a, org_b = make_org(client, 'ORG-A'), make_org(client, 'ORG-B')
    make_user(client, 'op-b', 'operator', org_b)
    btoken = login(client, 'op-b', 'user-password-123')
    bheaders = {'Authorization': 'Bearer ' + btoken}
    batch_a = client.post('/api/batches', json={'code': 'A-B1', 'name': '甲组织批次', 'room': '菌房',
                                                'source': 'simulated', 'org_id': org_a}).json()['id']
    assert client.get(f'/api/batches/{batch_a}/overview', headers=bheaders).status_code == 404
    assert client.get(f'/api/batches/{batch_a}/telemetry', headers=bheaders).status_code == 404
    assert client.post(f'/api/batches/{batch_a}/disease-demo', json={}, headers=bheaders).status_code == 404
    assert all(b['code'] != 'A-B1' for b in client.get('/api/batches', headers=bheaders).json())


# ---------- D02 telemetry history ----------

def telemetry_payload(batch_id, device='CTRL-1', message='t-1', captured=None, temperature=22.5):
    return {'batch_id': batch_id, 'device_id': device, 'message_id': message,
            'captured_at': captured if captured is not None else time.time(),
            'metrics': {'temperature': temperature, 'humidity': 85, 'co2': 900, 'lux': 0}}


def test_low_temperature_bound_extended(client, monkeypatch):
    from app import api as api_module
    monkeypatch.setattr(api_module, 'settings', lambda: {'device_token': 'dev-token', 'storage_secret': 's'})
    headers = {'X-Device-Token': 'dev-token'}
    org = make_org(client)
    batch_id = client.post('/api/batches', json={'code': 'DEV-B1', 'name': '硬件批次', 'room': '菌房',
                                                 'source': 'device', 'org_id': org}).json()['id']
    client.post('/api/devices/bind', json={'batch_id': batch_id, 'device_id': 'CTRL-1'})
    ok = client.post('/api/devices/telemetry', json=telemetry_payload(batch_id, message='cold-1', temperature=-38.0), headers=headers)
    assert ok.status_code == 200, ok.text
    assert ok.json()['temperature'] == -38.0
    bad = client.post('/api/devices/telemetry', json=telemetry_payload(batch_id, message='cold-2', temperature=-41.0), headers=headers)
    assert bad.status_code == 422


def test_telemetry_history_filters(client, monkeypatch):
    from app import api as api_module
    monkeypatch.setattr(api_module, 'settings', lambda: {'device_token': 'dev-token', 'storage_secret': 's'})
    headers = {'X-Device-Token': 'dev-token'}
    org = make_org(client)
    batch_a = client.post('/api/batches', json={'code': 'HIST-A', 'name': '历史A', 'room': '菌房',
                                                'source': 'device', 'org_id': org}).json()['id']
    batch_b = client.post('/api/batches', json={'code': 'HIST-B', 'name': '历史B', 'room': '菌房',
                                                'source': 'device', 'org_id': org}).json()['id']
    client.post('/api/devices/bind', json={'batch_id': batch_a, 'device_id': 'CTRL-1'})
    client.post('/api/devices/bind', json={'batch_id': batch_b, 'device_id': 'CTRL-2'})
    now = time.time()
    client.post('/api/devices/telemetry', json=telemetry_payload(batch_a, device='CTRL-1', message='h-1', captured=now-3600, temperature=21.0), headers=headers)
    client.post('/api/devices/telemetry', json=telemetry_payload(batch_a, device='CTRL-1', message='h-3', captured=now-10, temperature=25.0), headers=headers)
    client.post('/api/devices/telemetry', json=telemetry_payload(batch_b, device='CTRL-2', message='h-2', captured=now-1800, temperature=23.0), headers=headers)
    items = client.get(f'/api/telemetry?batch_id={batch_a}&device_code=CTRL-1').json()
    assert items['total'] == 2
    assert all(i['device_code'] == 'CTRL-1' for i in items['items'])
    recent = client.get(f'/api/telemetry?batch_id={batch_a}&start={now-60}').json()
    assert recent['total'] == 1
    other = client.get(f'/api/telemetry?batch_id={batch_a}&device_code=CTRL-2').json()
    assert other['total'] == 0
    legacy = client.get(f'/api/batches/{batch_a}/telemetry?device_code=CTRL-1').json()
    assert len(legacy) == 2 and legacy[0]['device_code'] == 'CTRL-1'
    assert client.get(f'/api/batches/{batch_a}/telemetry?device_code=CTRL-2').json() == []


# ---------- D04 control v2 ----------

def test_structured_commands_validation_and_flow(client):
    batch_id = client.post('/api/batches', json={'code': 'CMD-B1', 'name': '控制批次', 'room': '菌房'}).json()['id']
    client.patch(f'/api/batches/{batch_id}', json={'mode': 'AUTO'})
    assert client.post(f'/api/batches/{batch_id}/commands/v2', json={'device': 'fan', 'action': 'duty',
                       'params': {'duty': 40}}).status_code == 409  # AUTO mode rejects manual v2
    client.patch(f'/api/batches/{batch_id}', json={'mode': 'MANUAL'})
    d.tick()
    # invalid params fail first (devices have no pending command yet)
    assert client.post(f'/api/batches/{batch_id}/commands/v2', json={'device': 'rgb',
                       'action': 'config', 'params': {'brightness': 50, 'color': 'red'}}).status_code == 422
    assert client.post(f'/api/batches/{batch_id}/commands/v2', json={'device': 'base',
                       'action': 'move', 'params': {'angle': 36.5}}).status_code == 422
    assert client.post(f'/api/batches/{batch_id}/commands/v2', json={'device': 'cooler',
                       'action': 'target', 'params': {'target': 40}}).status_code == 422
    assert client.post(f'/api/batches/{batch_id}/commands/v2', json={'device': 'humidifier',
                       'action': 'auto', 'params': {'target_humidity': 50}}).status_code == 422
    # valid structured commands
    ok = client.post(f'/api/batches/{batch_id}/commands/v2', json={'device': 'rgb',
                     'action': 'config', 'params': {'brightness': 80, 'color': '#33ccff', 'program': 'flow'}})
    assert ok.status_code == 200, ok.text
    assert ok.json()['params'] == {'brightness': 80, 'color': '#33CCFF', 'program': 'flow'}
    base = client.post(f'/api/batches/{batch_id}/commands/v2', json={'device': 'base',
                       'action': 'move', 'params': {'angle': 36, 'direction': 'cw', 'speed': 10}})
    assert base.status_code == 200 and base.json()['unit'] == '°'
    assert client.post(f'/api/batches/{batch_id}/commands/v2', json={'device': 'cooler',
                       'action': 'target', 'params': {'target': 28}}).status_code == 200
    assert client.post(f'/api/batches/{batch_id}/commands/v2', json={'device': 'humidifier',
                       'action': 'auto', 'params': {'target_humidity': 85}}).status_code == 200
    # legacy percent command still works after pending commands settle
    d.tick()
    legacy = client.post(f'/api/batches/{batch_id}/commands', json={'device': 'fan', 'value': 60})
    assert legacy.status_code == 200 and legacy.json()['action'] == 'duty'


# ---------- D05 disease closed loop ----------

def png_bytes(width=64, height=48, color=(120, 180, 90)):
    buffer = io.BytesIO()
    Image.new('RGB', (width, height), color).save(buffer, format='PNG')
    return buffer.getvalue()


def test_disease_code_mapping_permissions(client):
    """Operator maintains the code→name mapping (demo flow); viewer is rejected."""
    org = client.post('/api/orgs', json={'code': 'org-map', 'name': '映射组织', 'note': ''}).json()['id']
    make_user(client, 'op-map', 'operator', org)
    make_user(client, 'viewer-map', 'viewer', org)
    ot = login(client, 'op-map', 'user-password-123')
    vt = login(client, 'viewer-map', 'user-password-123')
    put = client.put('/api/disease-codes/green_mold', json={'name': '绿霉菌（演示调整）', 'risk_hint': 'MEDIUM',
                     'note': '联排调整，稍后恢复'}, headers={'Authorization': f'Bearer {ot}'})
    assert put.status_code == 200 and put.json()['name'] == '绿霉菌（演示调整）'
    codes = {c['code']: c for c in client.get('/api/disease-codes').json()}
    assert codes['green_mold']['name'] == '绿霉菌（演示调整）'
    denied = client.put('/api/disease-codes/green_mold', json={'name': '越权改名'},
                        headers={'Authorization': f'Bearer {vt}'})
    assert denied.status_code == 403
    restore = client.put('/api/disease-codes/green_mold', json={'name': '绿霉菌', 'risk_hint': 'MEDIUM',
                         'note': '交付参数类别；可维护映射，不可代表模型精度'})
    assert restore.status_code == 200 and restore.json()['name'] == '绿霉菌'


def test_demo_scene_event_and_review_flow(client):
    batch_id = client.post('/api/batches', json={'code': 'DIS-B1', 'name': '病害批次', 'room': '菌房'}).json()['id']
    event = client.post(f'/api/batches/{batch_id}/disease-demo', json={'scenario': 'mixed',
                        'disease_code': 'green_mold', 'risk_level': 'HIGH'})
    assert event.status_code == 200, event.text
    data = event.json()
    assert data['source'] == 'demo' and data['demo'] is True
    assert len(data['boxes']) >= 2 and data['disease_name'] == '绿霉菌'
    assert data['media_url'].startswith('/api/disease-events/')
    assert client.get(data['media_url']).status_code == 200
    codes = client.get('/api/disease-codes').json()
    assert {'green_mold', 'cap_rot'} <= {c['code'] for c in codes}
    # terminal upload with same message id dedups; different id creates second event
    upload = client.post(f'/api/batches/{batch_id}/disease-events', files={'file': ('sample.png', png_bytes(), 'image/png')},
                         data={'message_id': data['message_id'], 'disease_code': 'green_mold',
                               'risk_level': 'MEDIUM', 'risk_source': 'terminal', 'source': 'demo'})
    assert upload.status_code == 200 and upload.json()['deduplicated'] is True
    second = client.post(f'/api/batches/{batch_id}/disease-events', files={'file': ('sample.png', png_bytes(), 'image/png')},
                         data={'message_id': 'term-msg-2', 'disease_code': 'cap_rot', 'detection_time': time.time()-60,
                               'risk_level': 'LOW', 'risk_source': 'terminal', 'source': 'device', 'device_code': 'CTRL-1',
                               'boxes': '[{"bbox":[0.1,0.1,0.5,0.5],"confidence":0.9,"label":"菌盖腐烂"}]'})
    assert second.status_code == 200 and second.json()['deduplicated'] is False
    assert second.json()['boxes'][0]['label'] == '菌盖腐烂'
    # alarms exist and review updates the disease record
    alarms = client.get(f'/api/alarms?batch_id={batch_id}').json()
    vision_alarms = [a for a in alarms if a['type'].startswith('VISION:')]
    assert len(vision_alarms) == 2
    demo_alarm = next(a for a in vision_alarms if a['type'] == f"VISION:{data['id']}")
    review = client.post(f"/api/alarms/{demo_alarm['id']}/review",
                         json={'action': 'ack', 'note': '先确认，安排复检'})
    assert review.status_code == 200
    events = client.get(f'/api/disease-events?batch_id={batch_id}&source=demo').json()
    assert events['total'] == 1
    assert events['items'][0]['review_status'] == 'acknowledged'
    assert client.post(f"/api/disease-events/{events['items'][0]['id']}/review",
                       json={'action': 'resolve', 'note': '人工处置完成：隔离处理'}).status_code == 200
    invalid = client.post(f'/api/batches/{batch_id}/disease-events', files={'file': ('x.png', png_bytes(), 'image/png')},
                          data={'message_id': 'term-msg-3', 'disease_code': 'unknown_code', 'risk_level': 'HIGH',
                                'risk_source': 'terminal', 'source': 'demo'})
    assert invalid.status_code == 422
    bad_boxes = client.post(f'/api/batches/{batch_id}/disease-events', files={'file': ('x.png', png_bytes(), 'image/png')},
                            data={'message_id': 'term-msg-4', 'disease_code': 'green_mold', 'risk_level': 'HIGH',
                                  'risk_source': 'terminal', 'source': 'demo', 'boxes': '[{"bbox":[2,0,0.5,0.5]}]'})
    assert bad_boxes.status_code == 422


def test_device_disease_push_with_per_device_credentials(client):
    org = make_org(client)
    device = client.post('/api/devices', json={'code': 'DEV-CAM', 'name': '巡检终端', 'type': 'controller',
                                               'org_id': org}).json()
    batch_id = client.post('/api/batches', json={'code': 'DEVP-B1', 'name': '终端批次', 'room': '菌房',
                                                 'source': 'device', 'org_id': org}).json()['id']
    client.post(f'/api/devices/DEV-CAM/bind', json={'batch_id': batch_id})
    headers = {'X-Device-Id': 'DEV-CAM', 'X-Device-Token': device['secret']}
    pushed = client.post('/api/devices/DEV-CAM/disease-events', files={'file': ('cam.png', png_bytes(), 'image/png')},
                         data={'message_id': 'cam-msg-1', 'disease_code': 'black_spot', 'risk_level': 'MEDIUM',
                               'risk_source': 'terminal'}, headers=headers)
    assert pushed.status_code == 200, pushed.text
    assert pushed.json()['source'] == 'device' and pushed.json()['device_code'] == 'DEV-CAM'
    assert client.post('/api/devices/DEV-CAM/disease-events', files={'file': ('cam.png', png_bytes(), 'image/png')},
                       data={'message_id': 'cam-msg-2', 'disease_code': 'black_spot'}, headers={'X-Device-Id': 'DEV-CAM',
                       'X-Device-Token': 'wrong'}).status_code == 401
    other = client.post('/api/devices/DEV-CAM/disease-events', files={'file': ('cam.png', png_bytes(), 'image/png')},
                        data={'message_id': 'cam-msg-3', 'disease_code': 'black_spot'},
                        headers={'X-Device-Id': 'OTHER-DEV', 'X-Device-Token': device['secret']})
    assert other.status_code in (401, 404)  # unknown device must not be accepted


# ---------- cameras ----------

def test_camera_frame_push_preview_and_ticket(client):
    org = make_org(client)
    camera = client.post('/api/cameras', json={'code': 'CAM-T1', 'name': '测试相机', 'org_id': org}).json()
    batch_id = client.post('/api/batches', json={'code': 'CAM-B1', 'name': '相机批次', 'room': '菌房',
                                                 'source': 'device', 'org_id': org}).json()['id']
    assert client.post('/api/devices/CAM-T1/bind', json={'batch_id': batch_id}).status_code == 200
    device_headers = {'X-Device-Id': 'CAM-T1', 'X-Device-Token': camera['secret']}
    pushed = client.post('/api/cameras/CAM-T1/frame', files={'file': ('frame.png', png_bytes(), 'image/png')},
                         data={'disease_code': 'green_mold', 'risk_level': 'HIGH', 'risk_source': 'terminal',
                               'message_id': 'cam-frame-1'}, headers=device_headers)
    assert pushed.status_code == 200, pushed.text
    assert pushed['disease_event'] if isinstance(pushed, dict) else True
    assert pushed.json()['disease_event']['source'] == 'device'
    assert client.get('/api/cameras/CAM-T1/preview').status_code == 200
    ticket = client.get('/api/cameras/CAM-T1/stream-ticket').json()
    assert ticket['url'].startswith('/api/cameras/CAM-T1/stream?ticket=')
    with client.stream('GET', ticket['url']) as stream_response:  # MJPEG endless stream: read one frame chunk only
        assert stream_response.status_code == 200
        first_chunk = next(stream_response.iter_bytes(), b'')
        assert b'--frame' in first_chunk
    assert client.get(f"/api/cameras/CAM-T1/stream?ticket=forged&expires={int(time.time())+600}").status_code == 401
    cameras = client.get('/api/cameras').json()
    assert cameras[0]['camera']['latest'] is not None


def test_camera_stream_forwards_new_frames_without_repeats(client):
    from app import ops_api
    org = make_org(client)
    camera = client.post('/api/cameras', json={'code': 'CAM-S1', 'name': '流测试相机', 'org_id': org}).json()
    headers = {'X-Device-Id': 'CAM-S1', 'X-Device-Token': camera['secret']}
    assert client.post('/api/cameras/CAM-S1/frame', files={'file': ('a.png', png_bytes(), 'image/png')},
                       headers=headers).status_code == 200
    ticket = client.get('/api/cameras/CAM-S1/stream-ticket').json()
    assert ticket['expires_in'] == ops_api.CAMERA_STREAM_SECONDS

    delivered = []
    stop = threading.Event()

    def drain(iterator):
        buffer = b''
        while not stop.is_set():
            try:
                buffer += next(iterator)
            except (StopIteration, RuntimeError):
                return
            delivered.append(buffer.count(b'--frame'))

    def settled_within(seconds, count):
        deadline = time.time()+seconds
        while time.time() < deadline:
            if delivered and delivered[-1] >= count:
                return True
            time.sleep(0.05)
        return False

    with client.stream('GET', ticket['url']) as response:
        assert response.status_code == 200
        threading.Thread(target=drain, args=(response.iter_bytes(),), daemon=True).start()
        assert settled_within(3, 1), '首帧未在 3 秒内送达'
        time.sleep(ops_api.CAMERA_FRAME_POLL_S*4)
        assert delivered[-1] == 1, '设备没有推送新快照时实时流重复吐帧'
        assert client.post('/api/cameras/CAM-S1/frame',
                           files={'file': ('b.png', png_bytes(80, 60, (20, 90, 140)), 'image/png')},
                           headers=headers).status_code == 200
        assert settled_within(1, 2), '新快照未在 1 秒内进入实时流'
        stop.set()


# ---------- knowledge document archive/restore ----------

def test_knowledge_document_archive_visible_and_restorable(client, monkeypatch):
    from app import api as api_module
    monkeypatch.setattr(api_module, 'settings', lambda: {'device_token': 'dev-token', 'storage_secret': 's'})
    upload = client.post('/api/knowledge/documents', files={'file': ('说明.txt', '金针菇培育需要低温环境，软件规范仅用于演练。'.encode('utf-8'), 'text/plain')},
                         data={'source': '测试来源'})
    assert upload.status_code == 200, upload.text
    doc_id = upload.json()['id']
    # archive hides it from retrieval but the management list keeps it visible
    assert client.delete(f'/api/knowledge/documents/{doc_id}').status_code == 200
    names = {d['name']: d for d in client.get('/api/knowledge/documents').json()}
    assert doc_id in {d['id'] for d in names.values()} and list(names.values())[0]['status'] == 'archived'
    # restore brings it back for retrieval
    restored = client.post(f'/api/knowledge/documents/{doc_id}/restore')
    assert restored.status_code == 200 and '重建向量索引' in restored.json()['note']
    after = {d['id']: d for d in client.get('/api/knowledge/documents').json()}
    assert after[doc_id]['status'] == 'parsed'
    assert client.post(f'/api/knowledge/documents/{doc_id}/restore').status_code == 200  # idempotent restore

# ---------- D06 statistics ----------

def test_statistics_endpoints(client, monkeypatch):
    from app import api as api_module
    monkeypatch.setattr(api_module, 'settings', lambda: {'device_token': 'dev-token', 'storage_secret': 's'})
    headers = {'X-Device-Token': 'dev-token'}
    org = make_org(client)
    batch_id = client.post('/api/batches', json={'code': 'STAT-B1', 'name': '统计批次', 'room': '菌房',
                                                 'source': 'device', 'org_id': org}).json()['id']
    client.post('/api/devices/bind', json={'batch_id': batch_id, 'device_id': 'CTRL-1'})
    for index in range(3):
        client.post('/api/devices/telemetry', json=telemetry_payload(batch_id, message=f's-{index}',
                    captured=time.time()-15+index*5, temperature=20+index), headers=headers)
    client.post(f'/api/batches/{batch_id}/disease-demo', json={'scenario': 'mold', 'risk_level': 'HIGH'})
    env = client.get(f'/api/stats/environment?batch_id={batch_id}').json()
    assert env['valid_samples'] == 3
    assert env['days'][0]['temperature']['max'] == 22
    disease = client.get('/api/stats/disease').json()
    assert disease['total'] >= 1 and disease['by_source'].get('demo', 0) >= 1
    devices = client.get('/api/stats/devices').json()
    assert devices['devices_total'] >= 1
    growth = client.post(f'/api/batches/{batch_id}/growth', json={'note': '观察记录', 'stage': '生长期', 'height_mm': 42.5})
    assert growth.status_code == 200
    stats = client.get('/api/stats/growth').json()
    assert stats['total_records'] >= 1 and stats['by_stage']['生长期']['latest_height_mm'] == 42.5
    summary = client.get('/api/stats/summary').json()
    assert summary['batches']['total'] >= 1 and 'latest' in summary


def test_hardware_settings_and_p4_jpeg(client, monkeypatch, tmp_path):
    from urllib.parse import urlsplit
    from app import config

    monkeypatch.setattr(config, 'CONFIG_FILE', tmp_path / 'config.json')
    org = make_org(client)
    camera = client.post('/api/cameras', json={'code': 'P4-01', 'org_id': org}).json()
    params = client.get('/api/hardware/settings').json()
    params.pop('mqtt')
    params.pop('emqx_password_configured')
    params.update(mqtt_enabled=True, mqtt_backend='emqx', emqx_password='test-broker-secret',
                  camera_public_origin='http://192.168.1.20:8088', camera_upload_alias='site-a')
    assert client.put('/api/hardware/settings', json=params | {'camera_public_origin': 'javascript:alert(1)'}).status_code == 422
    saved = client.put('/api/hardware/settings', json=params)
    assert saved.status_code == 200, saved.text
    assert saved.json()['emqx_password_configured'] and 'test-broker-secret' not in saved.text
    params.pop('emqx_password')
    assert client.put('/api/hardware/settings', json=params).json()['emqx_password_configured']

    url = client.get('/api/cameras').json()[0]['camera']['upload_url']
    assert url == 'http://192.168.1.20:8088/api/camera-ingress/site-a/P4-01'
    path = urlsplit(url).path
    headers = {'X-Device-Id':'P4-01', 'X-Device-Token':camera['secret'], 'Content-Type':'image/jpeg'}
    assert client.post(path, content=b'bad jpeg', headers=headers).status_code == 422
    assert client.post(path, content=b'bad jpeg', headers=headers | {'X-Device-Token':'wrong'}).status_code == 401
    observed = []
    for color in ('red', 'green', 'blue'):
        buffer = io.BytesIO()
        Image.new('RGB', (18, 12), color).save(buffer, 'JPEG')
        frame = client.post(path, content=buffer.getvalue(), headers=headers)
        assert frame.status_code == 200, frame.text
        observed.append(frame.json()['path'])
    preview = client.get('/api/cameras/P4-01/preview')
    assert preview.status_code == 200
    assert Image.open(io.BytesIO(preview.content)).getpixel((0, 0))[2] > 240
    assert not config.safe_file(observed[0]).exists()
    assert config.safe_file(observed[1]).exists()
    assert client.put('/api/hardware/settings', json=params | {'camera_upload_alias':'site-b'}).status_code == 200
    assert client.post(path, content=buffer.getvalue(), headers=headers).status_code == 404
    assert client.post('/api/cameras/P4-01/frame', content=buffer.getvalue(), headers=headers).status_code == 200
