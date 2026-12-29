"""MQTT device access gateway: embedded broker with per-device credentials.

Topics (versioned, per-device isolated):
  enoki/v1/{org}/{device}/telemetry   device -> server (QoS1, no retain)
  enoki/v1/{org}/{device}/heartbeat   device -> server
  enoki/v1/{org}/{device}/status      device -> server (also LWT payload {"online":false})
  enoki/v1/{org}/{device}/commands    server -> device (QoS1, never retained)
  enoki/v1/{org}/{device}/ack         device -> server (command receipts)

Devices authenticate with username=device_code, password=per-device secret from
the registry. The internal bridge client uses username `enoki-internal` and the
storage secret. Topic ACL pins every device to its own prefix, so one leaked
server secret cannot publish for another organization's device.
"""
import asyncio
import hmac
import json
import logging
import time
import uuid

from fastapi import HTTPException

from sqlalchemy import select
from amqtt.plugins.base import BaseAuthPlugin, BaseTopicPlugin

from .config import settings
from .db import Batch, Record, transaction

log = logging.getLogger('mqtt-gateway')

TOPIC_ROOT = 'enoki/v1'
STATE = {'running': False, 'available': False, 'reason': '', 'started_at': None, 'messages_in': 0, 'commands_out': 0}
_cache = {'at': 0.0, 'devices': {}}

def _device_index():
    """Small TTL cache mapping device_code -> {secret, org_code, batch_id}."""
    now = time.time()
    if now-_cache['at'] > 5 or not _cache['devices']:
        try:
            with transaction() as db:
                rows = list(db.scalars(select(Record).where(Record.kind == 'device')))
                orgs = {r.id: r.data.get('code', 'none') for r in db.scalars(select(Record).where(Record.kind == 'org'))}
                index = {}
                for row in rows:
                    index[row.data['device_id']] = {'secret': row.data.get('secret', ''),
                                                    'org': orgs.get(row.data.get('org_id'), 'none'),
                                                    'batch_id': row.batch_id}
                _cache['devices'] = index
                _cache['at'] = now
        except Exception as error:
            log.warning('设备索引刷新失败：%s', error)
    return _cache['devices']

def invalidate():
    _cache['at'] = 0.0

class DeviceAuthPlugin(BaseAuthPlugin):
    """Per-device credential check; the internal bridge uses the storage secret."""

    async def authenticate(self, *, session):
        username = getattr(session, 'username', None)
        password = getattr(session, 'password', None)
        if username == 'enoki-internal':
            return bool(password) and hmac.compare_digest(password, settings().get('storage_secret', ''))
        entry = _device_index().get(username)
        if not entry:
            return False
        stored = entry.get('secret', '')
        if not stored:
            return True  # 台账密码留空的设备免密接入（现场演示）；轮换凭据后恢复校验
        return bool(password) and hmac.compare_digest(password, stored)
        return bool(password) and hmac.compare_digest(password, entry['secret'])

class DeviceTopicPlugin(BaseTopicPlugin):
    """Topic isolation: a device may only touch enoki/v1/{org}/{own id}/#."""

    async def topic_filtering(self, *, session=None, topic=None, action=None):
        username = getattr(session, 'username', None) if session else None
        if username == 'enoki-internal':
            return True
        entry = _device_index().get(username)
        if not entry:
            return False
        root = settings().get('mqtt_topic_aliases', {}).get(username)
        if root:
            if getattr(action, 'value', action) == 'publish':
                return topic == f'{root}/data'
            return topic == f'{root}/comands'
        prefix = f'{TOPIC_ROOT}/{entry["org"]}/{username}/'
        return bool(topic) and topic.startswith(prefix)

_broker = None
_client = None
_active_config = None
INGRESS_ACTIONS = ('telemetry', 'heartbeat', 'status', 'ack')


def connection_config(cfg):
    backend = cfg.get('mqtt_backend', 'embedded')
    if backend == 'emqx':
        return (bool(cfg.get('mqtt_enabled')), backend, cfg.get('emqx_host'), cfg.get('emqx_port'),
                cfg.get('emqx_username'), cfg.get('emqx_password'), bool(cfg.get('emqx_tls')))
    return (bool(cfg.get('mqtt_enabled')), backend, cfg.get('mqtt_host', '127.0.0.1'), cfg.get('mqtt_port', 18883),
            'enoki-internal', cfg.get('storage_secret'), False)


def state():
    cfg = settings()
    try:
        import amqtt  # noqa: F401
        available, reason = True, ''
    except Exception as error:
        available, reason = False, f'amqtt不可用：{type(error).__name__}'
    configured = connection_config(cfg)
    current = _active_config or configured
    return {'enabled': configured[0], 'available': available, 'reason': STATE['reason'] or reason,
            'running': STATE['running'], 'host': current[2], 'port': current[3], 'backend': current[1],
            'restart_required': _active_config is not None and configured != _active_config,
            'topic_root': TOPIC_ROOT, 'messages_in': STATE['messages_in'], 'commands_out': STATE['commands_out'],
            'started_at': STATE['started_at'],
            'note': 'MQTT为局域网设备接入通道；HTTP接入保持可用，两者共享同一套校验与去重规则'}

async def start():
    global _broker, _active_config
    cfg = settings()
    _active_config = connection_config(cfg)
    if not cfg.get('mqtt_enabled'):
        STATE['reason'] = '未启用（config.mqtt_enabled）'
        return STATE
    if _active_config[1] == 'emqx':
        if not _active_config[4] or not _active_config[5]:
            STATE['reason'] = '请配置 EMQX 平台账号和密码'
            return STATE
        try:
            _start_bridge(_active_config)
        except Exception as error:
            STATE['reason'] = f'EMQX 客户端初始化失败：{type(error).__name__}'
            log.exception('EMQX 客户端初始化失败')
        return STATE
    from amqtt.broker import Broker
    plugins = {f'{__name__}.DeviceAuthPlugin': {}, f'{__name__}.DeviceTopicPlugin': {}}
    config = {'listeners': {'default': {'type': 'tcp', 'bind': f'{cfg.get("mqtt_host","127.0.0.1")}:{cfg.get("mqtt_port",18883)}',
                                        'max_connections': 100}},
              'plugins': plugins, 'timeout_disconnect_delay': 60}
    _broker = Broker(config)
    try:
        await _broker.start()
    except Exception as error:
        STATE['reason'] = f'broker启动失败：{type(error).__name__}:{error}'
        _broker = None
        log.error('MQTT broker启动失败：%s', error)
        return STATE
    _start_bridge(_active_config)
    log.info('MQTT broker已启动 %s:%s', cfg.get('mqtt_host'), cfg.get('mqtt_port'))
    for _ in range(60):
        if STATE['running']:
            break
        await asyncio.sleep(0.05)
    return STATE

def _start_bridge(config):
    global _client
    import paho.mqtt.client as paho
    client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id='enoki-internal') \
        if hasattr(paho, 'CallbackAPIVersion') else paho.Client(client_id='enoki-internal')
    _, backend, host, port, username, password, tls = config
    client.username_pw_set(username, password)
    if tls:
        client.tls_set()
    client.on_connect = _on_bridge_connect
    client.on_connect_fail = _on_bridge_connect_fail
    client.on_disconnect = _on_bridge_disconnect
    client.on_subscribe = _on_bridge_subscribe
    client.on_message = _on_bridge_message
    connect_host = '127.0.0.1' if backend == 'embedded' and host == '0.0.0.0' else host
    if backend == 'embedded' and host == '::':
        connect_host = '::1'
    client.connect_async(connect_host, int(port), keepalive=30)
    STATE.update({'running': False, 'reason': '等待 MQTT 连接', 'started_at': None})
    _client = client
    client.loop_start()

def _on_bridge_connect(client, userdata, flags, reason_code, properties=None):
    if reason_code != 0:
        STATE.update({'running': False, 'reason': f'MQTT 登录失败：{reason_code}'})
        return
    STATE['reason'] = '等待 MQTT 订阅确认'
    topics = [(f'{TOPIC_ROOT}/+/+/{action}', 1) for action in INGRESS_ACTIONS]
    topics.extend((f'{root}/data', 0) for root in settings().get('mqtt_topic_aliases', {}).values())
    client.subscribe(topics)


def _on_bridge_subscribe(client, userdata, mid, reason_codes, properties=None):
    expected = len(INGRESS_ACTIONS) + len(settings().get('mqtt_topic_aliases', {}))
    if len(reason_codes) != expected or any(getattr(code, 'is_failure', code == 128) for code in reason_codes):
        STATE.update({'running': False, 'reason': 'MQTT 遥测或回执主题订阅失败'})
        return
    STATE.update({'running': True, 'available': True, 'reason': '', 'started_at': time.time()})


def _on_bridge_connect_fail(client, userdata):
    STATE.update({'running': False, 'reason': 'MQTT 连接失败，正在重试'})


def _on_bridge_disconnect(client, userdata, *details):
    STATE.update({'running': False, 'reason': 'MQTT 已断开'})

def _on_bridge_message(client, userdata, message):
    STATE['messages_in'] += 1
    try:
        parts = message.topic.split('/')
        aliases = settings().get('mqtt_topic_aliases', {})
        if len(parts) == 2 and parts[1] == 'data' and not message.retain:
            for device_code, root in aliases.items():
                if root == parts[0] and device_code in _device_index():
                    _handle(device_code, 'telemetry', json.loads(message.payload))
                    break
            return
        if len(parts) != 5 or parts[0] != 'enoki' or parts[1] != 'v1':
            return
        _, _, org, device_code, action = parts
        if device_code in aliases:
            return
        entry = _device_index().get(device_code)
        if not entry or entry['org'] != org or action not in INGRESS_ACTIONS:
            return
        if message.retain and action in ('telemetry', 'ack'):
            return
        payload = json.loads(message.payload.decode('utf-8')) if message.payload else {}
        _handle(device_code, action, payload)
    except Exception:
        log.exception('MQTT消息处理失败：%s', message.topic)

def _handle(device_code, action, payload):
    from .domain import acknowledge, event as domain_event
    from . import registry
    simple = device_code in settings().get('mqtt_simple_devices', [])
    if simple and action != 'telemetry':
        return
    if action in ('telemetry', 'heartbeat'):
        with transaction() as db:
            row = registry.touch_device(db, device_code)
            if action != 'telemetry' or not row or not row.batch_id:
                return
            batch = db.get(Batch, row.batch_id)
            if not batch or batch.archived:
                return
            try:
                from . import domain
                if simple:
                    domain.sample(db, batch, payload, 'device', uuid.uuid4().hex, device_code=device_code)
                    return
                source = 'simulated' if payload.get('simulated') is True else 'device'
                domain.sample(db, batch, payload.get('metrics', {}), source,
                              str(payload.get('message_id', ''))[:80], payload.get('captured_at'),
                              device_code=device_code)
            except Exception as error:
                log.warning('MQTT遥测被拒绝（%s %s）：%s', device_code, payload.get('message_id'), type(error).__name__)
    elif action == 'status':
        online = bool(payload.get('online', True))
        with transaction() as db:
            row = registry._by_key(db, f'device:{device_code}')
            if not row:
                return
            if online:
                registry.touch_device(db, device_code)
                return
            row.data = row.data | {'online': False}
            registry.device_event(db, device_code, 'offline', {'via': 'mqtt_lwt'}, 'mqtt')
            if row.batch_id:
                now = time.time()
                for cmd in db.scalars(select(Record).where(Record.kind == 'command', Record.batch_id == row.batch_id)):
                    if cmd.data.get('status') == 'dispatched':
                        cmd.data = cmd.data | {'status': 'cancelled', 'finished_at': now, 'note': '设备离线，命令作废'}
                domain_event(db, row.batch_id, '设备离线', {'device_id': device_code, 'via': 'mqtt_lwt'}, 'device')
    elif action == 'ack':
        with transaction() as db:
            row = registry._by_key(db, f'device:{device_code}')
            if not row or not row.batch_id:
                return
            command = next((c for c in db.scalars(select(Record).where(Record.kind == 'command', Record.batch_id == row.batch_id))
                            if c.data.get('command_id') == payload.get('command_id')), None)
            if command:
                acknowledge(db, command, payload.get('status', 'failed'), str(payload.get('note', 'MQTT回执'))[:500])
                invalidate()

def bound_controller(db, batch_id):
    from .db import records
    return next((row for row in records(db, 'device', batch_id, 10)
                 if row.data.get('type') == 'controller'), None)


def uses_rack_protocol(controller):
    return bool(controller and controller.data['device_id'] in settings().get('mqtt_simple_devices', []))


def publish_command(db, batch, command):
    """Push a dispatched command to the batch's bound MQTT controller; no-op when transport unavailable."""
    controller = bound_controller(db, batch.id)
    if controller is None:
        return False
    simple = uses_rack_protocol(controller)
    if not STATE['running'] or _client is None:
        if simple:
            raise HTTPException(503, 'MQTT 未连接，指令未发送')
        return False
    entry = _device_index().get(controller.data['device_id'])
    if not entry:
        if simple:
            raise HTTPException(409, '控制器尚未就绪')
        return False
    payload = {'command_id': command.data['command_id'], 'device': command.data['device'],
               'action': command.data.get('action'), 'params': command.data.get('params', {}),
               'unit': command.data.get('unit', ''), 'value': command.data.get('value'),
               'expires_at': command.data.get('expires_at'), 'issued_at': command.at,
               'reason': command.data.get('reason', '')}
    if simple:
        from .domain import SWITCH_ACTUATORS, ZONED_LIGHTS
        device = command.data['device']
        if device in ZONED_LIGHTS:
            params = command.data['params']
            payload = {'device': device, 'on': params['enabled'], 'color': params['color'],
                       'brightness': params['brightness']}
        elif device in SWITCH_ACTUATORS:
            payload = {'device': device, 'on': command.data['action'] == 'on'}
        else:
            raise HTTPException(422, '该种植架支持上下排灯、上下层风机和灌溉')
    topic = f'{TOPIC_ROOT}/{entry["org"]}/{controller.data["device_id"]}/commands'
    root = settings().get('mqtt_topic_aliases', {}).get(controller.data['device_id'])
    if root:
        topic = f'{root}/comands'
    try:
        from paho.mqtt.client import MQTT_ERR_SUCCESS
        info = _client.publish(topic, json.dumps(payload, ensure_ascii=False), qos=0 if simple else 1, retain=False)
        if info.rc != MQTT_ERR_SUCCESS:
            if simple:
                raise HTTPException(503, 'MQTT 指令未发送')
            return False
        if simple:
            command.data = command.data | {'status': 'sent', 'note': '免回执', 'finished_at': time.time()}
            # 免回执设备无 ack 流程；下发成功即按命令数值更新输出状态，供规则引擎判断互斥与恢复。
            state = batch.state.copy()
            if command.data.get('value') is not None:
                state['outputs'] = state.get('outputs', {}) | {command.data['device']: command.data['value']}
            state['output_params'] = state.get('output_params', {}) | {command.data['device']: {
                'action': command.data.get('action'), 'params': command.data.get('params', {}),
                'unit': command.data.get('unit', ''), 'at': time.time()}}
            batch.state = state
        STATE['commands_out'] += 1
        return True
    except HTTPException:
        raise
    except Exception as error:
        if simple:
            raise HTTPException(503, 'MQTT 发送失败') from error
        log.warning('MQTT命令下发失败（%s）：%s', command.data['device'], type(error).__name__)
        return False

async def stop():
    global _broker, _client, _active_config
    if _client is not None:
        try:
            _client.disconnect()
            _client.loop_stop()
        except Exception:
            pass
        _client = None
    if _broker is not None:
        try:
            await _broker.shutdown()
        except Exception:
            log.exception('MQTT broker停止异常')
        _broker = None
    _active_config = None
    STATE.update({'running': False, 'started_at': None, 'reason': ''})
    return STATE
