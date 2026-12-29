"""Embedded MQTT broker: per-device auth, telemetry ingest with dedup,
topic isolation and last-will offline marking. Local broker on 127.0.0.1 only.
"""
import asyncio
import json
import time

import pytest

pytest.importorskip('amqtt')
pytest.importorskip('paho.mqtt.client')

from app import mqtt_gateway as mg
from app import registry
from app.db import Batch, Record, initialize, transaction
from app.security import create_admin
from sqlalchemy import select

PORT = 18898


@pytest.fixture
def setup(tmp_path):
    initialize('sqlite:///'+str(tmp_path/'mqtt.sqlite'))
    create_admin('tester', 'test-password-123')
    with transaction() as db:
        org = registry.create_org(db, 'MQTT-ORG', 'MQTT测试组织', '', 'tester')
        room = registry.create_room(db, 'MQTT-ROOM', 'MQTT菌房', org.id, '', 'tester')
        device = registry.register_device(db, 'CTRL-MQTT', 'MQTT控制器', 'controller', org.id, room.id, 'tester')
        batch = Batch(code='MQTT-B1', name='MQTT批次', room='MQTT菌房', source='device',
                      org_id=org.id, room_id=room.id, state={'outputs': {}, 'mode_version': 1})
        db.add(batch); db.flush()
        registry.bind_device_batch(db, device, batch.id, 'tester')
        secret = device.data['secret']
        batch_id = batch.id
    mg.settings = lambda: {'mqtt_enabled': True, 'mqtt_host': '127.0.0.1', 'mqtt_port': PORT,
                           'storage_secret': 'mqtt-internal-secret'}
    mg.invalidate()
    yield {'secret': secret, 'batch_id': batch_id, 'org': 'MQTT-ORG', 'device': 'CTRL-MQTT'}
    asyncio.run(mg.stop())


def run(coro):
    return asyncio.run(coro)


def make_client(cid, secret):
    import paho.mqtt.client as paho
    client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=cid)
    client.username_pw_set('CTRL-MQTT', secret)
    client.will_set(f'enoki/v1/MQTT-ORG/CTRL-MQTT/status', json.dumps({'online': False}), qos=1, retain=False)
    return client


async def _connect(client, timeout=6.0):
    import paho.mqtt.client as paho
    outcome = {'rc': None}
    def on_connect(c, u, f, rc, props=None):
        outcome['rc'] = rc
    client.on_connect = on_connect
    client.connect('127.0.0.1', PORT, keepalive=30)
    client.loop_start()
    deadline = time.time()+timeout
    while time.time() < deadline and outcome['rc'] is None:
        await asyncio.sleep(0.05)
    return outcome['rc']


def test_mqtt_device_pipeline(setup):
    import paho.mqtt.client as paho

    async def flow():
        state = await mg.start()
        assert state['running'], state['reason']

        rejected = make_client('bad-auth', 'wrong-secret')
        rc_bad = await _connect(rejected)
        assert rc_bad is not None and getattr(rc_bad, 'is_failure', False), f'错误凭据应被拒绝: {rc_bad}'

        good = make_client('good-auth', setup['secret'])
        rc = await _connect(good)
        assert rc is not None and not getattr(rc, 'is_failure', False), f'连接被拒绝: {rc}'
        await asyncio.sleep(0.3)

        payload = {'message_id': 'mqtt-msg-1', 'captured_at': time.time(),
                   'metrics': {'temperature': 22.5, 'humidity': 88.0, 'co2': 1200.0, 'lux': 0.0}}
        topic = f"enoki/v1/{setup['org']}/{setup['device']}/telemetry"
        good.publish(topic, json.dumps(payload), qos=1)
        await asyncio.sleep(1.5)
        with transaction() as db:
            rows = list(db.scalars(select(Record).where(Record.kind == 'telemetry')))
            assert len(rows) == 1, f'遥测应入库一条: {[r.data for r in rows]}'
            assert rows[0].data['device_code'] == setup['device']
            assert rows[0].data['quality'] == 'VALID'
            device_row = db.scalar(select(Record).where(Record.key == f"device:{setup['device']}"))
            assert device_row.data['online'] is True

        good.publish(topic, json.dumps(payload), qos=1)  # duplicate message id
        await asyncio.sleep(1.0)
        foreign = good.publish(f"enoki/v1/{setup['org']}/OTHER-DEVICE/telemetry", json.dumps(payload), qos=1)
        await asyncio.sleep(1.0)
        with transaction() as db:
            assert len(list(db.scalars(select(Record).where(Record.kind == 'telemetry')))) == 1
            assert foreign.is_published()  # client-side publish accepted; broker ACL dropped it

        good._sock.close()  # abrupt drop triggers the will
        await asyncio.sleep(2.5)
        with transaction() as db:
            device_row = db.scalar(select(Record).where(Record.key == f"device:{setup['device']}"))
            assert device_row.data['online'] is False, '遗嘱离线未生效'
            actions = [r.data.get('action') for r in db.scalars(select(Record).where(Record.kind == 'device_event'))]
            assert 'offline' in actions

    run(flow())


def test_mqtt_command_roundtrip(setup):
    """Server publishes dispatched commands to the bound controller; device ack closes the loop."""
    import paho.mqtt.client as paho
    from app import domain as d
    from app.db import records as db_records

    received = []

    async def flow():
        state = await mg.start()
        assert state['running'], state['reason']
        good = make_client('cmd-device', setup['secret'])
        rc = await _connect(good)
        assert rc is not None and not getattr(rc, 'is_failure', False), f'连接被拒绝: {rc}'

        def on_command(client, userdata, message):
            received.append(json.loads(message.payload.decode('utf-8')))
            client.publish(f"enoki/v1/{setup['org']}/{setup['device']}/ack",
                           json.dumps({'command_id': received[-1]['command_id'], 'status': 'succeeded',
                                       'note': 'pytest模拟回执'}), qos=1)
        good.on_message = on_command
        good.subscribe(f"enoki/v1/{setup['org']}/{setup['device']}/commands", qos=1)

        with transaction() as db:
            batch = db.get(Batch, setup['batch_id'])
            batch.mode = 'MANUAL'
            d.sample(db, batch, {'temperature': 22.0, 'humidity': 85.0, 'co2': 900.0, 'lux': 0.0},
                     'device', 'cmd-fresh-1', time.time(), device_code=setup['device'])
        with transaction() as db:
            batch = db.get(Batch, setup['batch_id'])
            command = d.create_command(db, batch, 'fan', 'duty', {'duty': 45}, 'manual', 'pytest MQTT回路')
            command_id = command.data['command_id']
        deadline = time.time()+8
        while time.time() < deadline and not any(r.get('command_id') == command_id for r in received):
            await asyncio.sleep(0.1)
        assert any(r.get('command_id') == command_id for r in received), '控制器未通过MQTT收到命令'
        assert received[0]['device'] == 'fan' and received[0]['params'] == {'duty': 45}
        deadline = time.time()+8
        while time.time() < deadline:
            with transaction() as db:
                row = next(r for r in db_records(db, 'command', setup['batch_id'])
                           if r.data.get('command_id') == command_id)
                if row.data['status'] == 'succeeded':
                    break
            await asyncio.sleep(0.2)
        with transaction() as db:
            row = next(r for r in db_records(db, 'command', setup['batch_id'])
                       if r.data.get('command_id') == command_id)
            assert row.data['status'] == 'succeeded', f"回执未闭环: {row.data['status']}"
        good.disconnect();good.loop_stop()

    run(flow())


def test_iot_demo_auto_co2_to_fan_receipt(setup):
    """The actual demonstration terminal drives the automatic rule over MQTT."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    from app import domain as d
    from app.db import records as db_records

    async def flow():
        state = await mg.start()
        assert state['running'], state['reason']
        # Test recipe only; production settings and existing business data are untouched.
        with transaction() as db:
            batch = db.get(Batch, setup['batch_id'])
            batch.mode = 'AUTO'
            d.add(db, 'recipe', d.recipe(db, batch.id) | {'hold_seconds': 1}, batch.id)
        root = Path(__file__).resolve().parents[1]
        # Windows getpass reads the console even with piped stdin; replace only the
        # prompt in this isolated subprocess, never place a secret in arguments.
        launcher = ("import getpass,runpy,sys; "
                    "getpass.getpass=lambda prompt:sys.stdin.readline().strip(); "
                    "sys.path.insert(0,sys.argv[1]); sys.argv=sys.argv[2:]; "
                    "runpy.run_path(sys.argv[0],run_name='__main__')")
        args = [sys.executable, '-c', launcher, str(root / 'scripts'), str(root / 'scripts' / 'show_iot.py'), '--host', '127.0.0.1',
                '--port', str(PORT), '--org', setup['org'], '--device', setup['device'],
                '--simulate', '--co2', '2500', '--seconds', '7']
        task = asyncio.create_task(asyncio.to_thread(
            subprocess.run, args, input=setup['secret'] + '\n', text=True, capture_output=True,
            encoding='utf-8', env=os.environ | {'PYTHONIOENCODING': 'utf-8'}, timeout=15))
        try:
            result = await asyncio.wait_for(task, 20)
            assert result.returncode == 0, result.stdout + result.stderr
            assert '收到风机指令' in result.stdout and '设备回执' in result.stdout
            with transaction() as db:
                telemetry = db_records(db, 'telemetry', setup['batch_id'])
                alarms = db_records(db, 'alarm', setup['batch_id'])
                commands = db_records(db, 'command', setup['batch_id'])
                assert any(t.data['co2'] == 2500 and t.data['quality'] == 'VALID' and t.data['source'] == 'simulated' for t in telemetry)
                assert any(a.data['type'] == 'HIGH_CO2' for a in alarms)
                fans = [c for c in commands if c.data['device'] == 'fan']
                assert len(fans) == 1
                assert fans[0].data['origin'] == 'recipe'
                assert fans[0].data['status'] == 'succeeded'
                assert '模拟风机' in fans[0].data['note']
        finally:
            if not task.done():
                await task

    run(flow())


def test_iot_demo_auto_low_lux_to_light_receipt(setup):
    """The demonstration terminal drives the automatic light rule over MQTT."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    from app import domain as d
    from app.db import records as db_records

    async def flow():
        state = await mg.start()
        assert state['running'], state['reason']
        with transaction() as db:
            batch = db.get(Batch, setup['batch_id'])
            batch.mode = 'AUTO'
            d.add(db, 'recipe', d.recipe(db, batch.id) | {'hold_seconds': 1, 'lux_min': 100.0, 'lux_recover': 300.0}, batch.id)
        root = Path(__file__).resolve().parents[1]
        launcher = ("import getpass,runpy,sys; "
                    "getpass.getpass=lambda prompt:sys.stdin.readline().strip(); "
                    "sys.path.insert(0,sys.argv[1]); sys.argv=sys.argv[2:]; "
                    "runpy.run_path(sys.argv[0],run_name='__main__')")
        args = [sys.executable, '-c', launcher, str(root / 'scripts'), str(root / 'scripts' / 'show_iot.py'), '--host', '127.0.0.1',
                '--port', str(PORT), '--org', setup['org'], '--device', setup['device'],
                '--simulate', '--lux', '20', '--seconds', '7']
        task = asyncio.create_task(asyncio.to_thread(
            subprocess.run, args, input=setup['secret'] + '\n', text=True, capture_output=True,
            encoding='utf-8', env=os.environ | {'PYTHONIOENCODING': 'utf-8'}, timeout=15))
        try:
            result = await asyncio.wait_for(task, 20)
            assert result.returncode == 0, result.stdout + result.stderr
            assert '收到补光灯指令' in result.stdout and '设备回执' in result.stdout
            with transaction() as db:
                telemetry = db_records(db, 'telemetry', setup['batch_id'])
                alarms = db_records(db, 'alarm', setup['batch_id'])
                commands = db_records(db, 'command', setup['batch_id'])
                assert any(t.data['lux'] == 20 and t.data['quality'] == 'VALID' for t in telemetry)
                assert any(a.data['type'] == 'LOW_LUX' for a in alarms)
                assert not any(a.data['type'] == 'HIGH_CO2' for a in alarms)
                lights = [c for c in commands if c.data['device'] == 'light']
                assert len(lights) == 1 and lights[0].data['origin'] == 'recipe'
                assert lights[0].data['params'] == {'duty': 70} and lights[0].data['status'] == 'succeeded'
                assert '模拟补光灯' in lights[0].data['note']
                assert any(t.data['lux'] >= 300 for t in telemetry), '补光后模拟照度应达到恢复阈值'
        finally:
            if not task.done():
                await task

    run(flow())

def test_external_broker_zoned_actuators(setup, monkeypatch):
    """Connect in EMQX mode to a separate MQTT broker as a transport-level regression."""
    from amqtt.broker import Broker
    from app import domain
    from app.db import records as db_records
    from fastapi import HTTPException

    async def until(condition):
        deadline = time.monotonic() + 5
        while not condition():
            assert time.monotonic() < deadline, 'MQTT operation timed out'
            await asyncio.sleep(0.05)

    config = mg.settings() | {'mqtt_backend':'emqx', 'emqx_host':'127.0.0.1', 'emqx_port':PORT,
                              'emqx_username':'enoki-internal', 'emqx_password':'mqtt-internal-secret'}
    monkeypatch.setattr(mg, 'settings', lambda: config)
    expected = {
        'light_upper': ('set', {'enabled': True, 'color': 'red', 'brightness': 30}),
        'light_lower': ('set', {'enabled': False, 'color': 'mixed', 'brightness': 60}),
        'fan_upper': ('on', {}), 'fan_lower': ('off', {}), 'irrigation': ('on', {}),
    }
    root = f"enoki/v1/{setup['org']}/{setup['device']}"
    seen = {}

    async def flow():
        broker = Broker({'listeners': {'default': {'type':'tcp', 'bind':f'127.0.0.1:{PORT}'}},
                         'plugins': {'app.mqtt_gateway.DeviceAuthPlugin': {}, 'app.mqtt_gateway.DeviceTopicPlugin': {}}})
        await broker.start()
        device = make_client('zoned-control-esp32', setup['secret'])
        try:
            await mg.start()
            assert mg._broker is None
            await until(lambda: mg.state()['running'])
            assert mg.state()['backend'] == 'emqx'
            assert await _connect(device) == 0
            subscribed = []
            device.on_subscribe = lambda c, u, mid, codes, props: subscribed.append(codes)

            def acknowledge(client, userdata, message):
                body = json.loads(message.payload)
                seen[body['device']] = (body['action'], body['params'], message.retain)
                client.publish(root + '/ack', json.dumps({'command_id':body['command_id'], 'status':'succeeded'}), qos=1)

            device.on_message = acknowledge
            device.subscribe(root + '/commands', qos=1)
            await until(lambda: subscribed)
            sample = {'message_id':'external-sample', 'captured_at':time.time(),
                      'metrics':{'temperature':16, 'humidity':82, 'co2':900, 'lux':0}}
            device.publish(root + '/telemetry', json.dumps(sample), qos=1)

            def read(kind):
                with transaction() as db:
                    return [r.data for r in db_records(db, kind, setup['batch_id'])]

            await until(lambda: len(read('telemetry')) == 1)
            assert read('telemetry')[0]['lux'] == 0
            with transaction() as db:
                batch = db.get(Batch, setup['batch_id'])
                batch.mode = 'MANUAL'
                for key, (action, params) in expected.items():
                    domain.create_command(db, batch, key, action, params, 'manual', '分区执行测试')
            await until(lambda: len(seen) == 5 and all(row['status'] == 'succeeded' for row in read('command')))
            assert seen == {key:(action,params,False) for key,(action,params) in expected.items()}
            with pytest.raises(HTTPException):
                domain.validate_command_params('light_upper','set',{'enabled':'true','color':'white','brightness':101})
            with pytest.raises(HTTPException):
                domain.validate_command_params('irrigation','set',{'enabled':True})
            config['emqx_port'] = PORT + 1
            assert mg.state()['restart_required']
        finally:
            device.disconnect()
            device.loop_stop()
            await mg.stop()
            await broker.shutdown()

    run(flow())
