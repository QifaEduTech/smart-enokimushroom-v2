import time
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import registry
from .config import settings
from .db import Record, transaction, public, records
from .domain import get_batch, sample, event
from .security import authorized, operator

router = APIRouter(prefix='/api/hardware', tags=['硬件联调中心'])
SENSOR_CONTRACT = {
    'controller': 'ESP32-S3', 'bus': 'RS485 / UART1', 'address': '0x03', 'baudrate': 9600,
    'frame': '8N1', 'tx_pin': 'GPIO10', 'rx_pin': 'GPIO9', 'poll_seconds': 2,
    'register_start': '0x0000', 'register_count': 5,
    'registers': ['humidity_x10', 'temperature_x10', 'co2_ppm', 'light_high16', 'light_low16'],
    'ranges': {'temperature': [-40, 100], 'humidity': [0, 100], 'co2': [0, 5000], 'light': [0, 200000]},
}
MQTT_CONTRACT = {
    'topic_root': 'enoki/v1/{org}/{device}',
    'telemetry': {'qos': 1, 'retain': False, 'interval_seconds': 5},
    'commands': {'qos': 1, 'retain': False, 'expiry_seconds': 15},
    'ack': {'qos': 1, 'retain': False},
    'fields': ['message_id', 'captured_at', 'metrics.temperature', 'metrics.humidity', 'metrics.co2', 'metrics.lux'],
    'script_contract': 'QF_enoki_test/telemetry|cmd|ack（逐字稿固件样例，和平台v1主题需由网关适配）',
}


class SimulationInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    batch_id: int = Field(gt=0, strict=True)
    scenario: str = Field(pattern=r'^(normal|high_co2|stale|no_data|ack_fault)$')


class FrameInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    frame: str = Field(min_length=1, max_length=200)


def crc16(data):
    crc = 0xFFFF
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def build_request():
    frame = bytes((0x03, 0x03, 0x00, 0x00, 0x00, 0x05))
    crc = crc16(frame)
    return frame + bytes((crc & 0xFF, crc >> 8))


def parse_response(frame):
    errors = []
    if len(frame) != 15:
        return {'valid': False, 'errors': [f'长度应为15字节，实际{len(frame)}字节'], 'metrics': None}
    if frame[0] != 0x03:
        errors.append('从机地址不是0x03')
    if frame[1] != 0x03:
        errors.append('功能码不是0x03')
    if frame[2] != 10:
        errors.append('字节数不是0x0A')
    crc = crc16(frame[:13])
    if frame[13:15] != bytes((crc & 0xFF, crc >> 8)):
        errors.append('CRC16校验失败')
    if errors:
        return {'valid': False, 'errors': errors, 'metrics': None}
    be16 = lambda offset: (frame[offset] << 8) | frame[offset + 1]
    humidity = be16(3) / 10
    raw_temp = be16(5)
    temperature = (raw_temp - 65536 if raw_temp >= 32768 else raw_temp) / 10
    co2 = be16(7)
    light = (be16(9) << 16) | be16(11)
    metrics = {'temperature': temperature, 'humidity': humidity, 'co2': co2, 'lux': light}
    for key, (low, high) in SENSOR_CONTRACT['ranges'].items():
        metric_key = 'lux' if key == 'light' else key
        if not low <= metrics[metric_key] <= high:
            errors.append(f'{key}越界：{metrics[metric_key]}')
    return {'valid': not errors, 'errors': errors, 'metrics': metrics if not errors else None,
            'sensor_errors': len(errors), 'sensor_timeouts': 0,
            'note': '仅验证样例帧格式、CRC与量程；不代表实物采样精度。'}


def _bytes(value):
    try:
        return bytes.fromhex(value.replace(':', ' ').replace('-', ' '))
    except ValueError as exc:
        raise HTTPException(422, '帧必须是十六进制字节，可用空格或冒号分隔') from exc


def _batch(db, user, batch_id):
    batches = registry.scoped_batches(db, user)
    if batch_id is None:
        return batches[0] if batches else None
    batch = get_batch(db, batch_id)
    registry.check_batch_scope(db, user, batch)
    return batch


def _device_view(row):
    data = public(row)
    data.pop('secret', None)
    last_seen = data.get('last_seen')
    data['online'] = bool(data.get('online')) and bool(last_seen and time.time() - last_seen <= 60)
    data['recently_seen'] = bool(last_seen and time.time() - last_seen <= 60)
    return data


@router.get('/workbench')
def workbench(batch_id: int | None = None, user=Depends(authorized)):
    with transaction() as db:
        batch = _batch(db, user, batch_id)
        if not batch:
            return {'batch': None, 'latest': None, 'devices': [], 'commands': [], 'sessions': [],
                    'mode': 'no_data', 'checklist': [], 'sensor_contract': SENSOR_CONTRACT,
                    'mqtt_contract': MQTT_CONTRACT, 'note': '当前账号没有可展示批次，请先创建菌房批次。'}
        telemetry = records(db, 'telemetry', batch.id, 20)
        commands = records(db, 'command', batch.id, 20)
        devices = [row for row in registry.list_devices(db, user)
                   if row.batch_id == batch.id or (not row.batch_id and row.data.get('org_id') == batch.org_id)]
        sessions = [r for r in records(db, 'hardware_session', batch.id, 20)]
        cfg = settings()
        aliases = cfg.get('mqtt_topic_aliases', {})
        root = next((aliases[row.data['device_id']] for row in devices
                     if row.batch_id == batch.id and row.data.get('device_id') in aliases), None)
        contract = MQTT_CONTRACT if not root else {
            'topic_root': root, 'telemetry': {'topic': root + '/data', 'qos': 0, 'retain': False},
            'commands': {'topic': root + '/comands', 'qos': 0, 'retain': False},
            'fields': ['temperature', 'humidity', 'lux', 'co2'],
        }
        checklist = [
            {'item': '平台批次与组织范围', 'ready': True, 'detail': '当前页面数据按批次和组织权限过滤。'},
            {'item': 'HTTP/MQTT 设备接入', 'ready': bool(cfg.get('mqtt_enabled')), 'detail': 'MQTT已启用' if cfg.get('mqtt_enabled') else 'MQTT当前关闭；HTTP设备接口仍可按配置联调。'},
            {'item': '实物设备在线证据', 'ready': any(row.data.get('online') for row in devices), 'detail': '存在设备在线记录' if any(row.data.get('online') for row in devices) else '未获得实物设备在线证据。'},
            {'item': 'RS485 实物采集', 'ready': False, 'detail': '待传感器/ESP32-S3到位后按0x03、9600、5寄存器联调。'},
            {'item': '执行器实际动作', 'ready': False, 'detail': '软件回执不代表风机/加湿器等实际动作，需实物验收。'},
        ]
        return {'batch': public(batch), 'latest': public(telemetry[0]) if telemetry else None,
                'devices': [_device_view(row) for row in devices], 'commands': [public(row) for row in commands],
                'sessions': [public(row) for row in sessions],
                'mode': 'device' if batch.source == 'device' else 'simulated',
                'checklist': checklist, 'sensor_contract': SENSOR_CONTRACT, 'mqtt_contract': contract,
                'mqtt_runtime': {'enabled': bool(cfg.get('mqtt_enabled')), 'host': cfg.get('mqtt_host'),
                                 'port': cfg.get('mqtt_port'), 'secret_exposed': False},
                'note': 'simulated为软件模拟，device为设备来源；两者都不能替代未完成的实物精度和动作验收。'}


@router.get('/rs485/request')
def request_frame(user=Depends(authorized)):
    frame = build_request()
    return {'frame_hex': frame.hex(' '), 'length': len(frame), 'crc16': f'0x{crc16(frame[:6]):04X}',
            'note': '地址0x03，功能码0x03，起始0x0000，数量5，CRC低字节在前。'}


@router.post('/rs485/parse')
def parse_frame(body: FrameInput, user=Depends(authorized)):
    return parse_response(_bytes(body.frame))


@router.post('/simulations')
def simulate(body: SimulationInput, user=Depends(operator)):
    with transaction() as db:
        batch = _batch(db, user, body.batch_id)
        if not batch:
            raise HTTPException(404, '批次不存在')
        if batch.source == 'device':
            raise HTTPException(409, '设备来源批次禁止注入模拟采样，请使用模拟批次')
        scenarios = {
            'normal': {'temperature': 15.0, 'humidity': 85.0, 'co2': 900, 'lux': 320},
            'high_co2': {'temperature': 15.0, 'humidity': 85.0, 'co2': 2500, 'lux': 0},
            'stale': {'temperature': 15.0, 'humidity': 85.0, 'co2': 900, 'lux': 320},
            'no_data': {'temperature': 15.0, 'humidity': 85.0, 'co2': 900, 'lux': 320},
        }
        session_data = {'scenario': body.scenario, 'source': 'simulated', 'actor': user['username'],
                        'started_at': time.time(), 'physical_device': False}
        if body.scenario == 'ack_fault':
            session_data |= {'status': 'simulated_fault', 'command_id': f'sim-{uuid.uuid4().hex[:12]}',
                             'expected_topic': f'enoki/v1/{{org}}/{{device}}/ack',
                             'actual_topic': 'enoki/v1/{org}/{device}/isolated-ack',
                             'note': '仅模拟回执主题不一致的排查记录，不创建或执行真实控制命令。'}
        else:
            quality = 'VALID' if body.scenario in ('normal', 'high_co2') else 'STALE'
            captured_at = time.time() - 30 if body.scenario in ('stale', 'no_data') else time.time()
            row = sample(db, batch, scenarios[body.scenario], 'simulated', f'hardware-{uuid.uuid4().hex}',
                         captured_at=captured_at, quality=quality, device_code='SIM-HARDWARE')
            session_data |= {'status': 'succeeded', 'telemetry_id': row.id, 'quality': quality,
                             'metrics': row.data, 'note': '明确标记为软件模拟采样；不是实物测量。'}
            event(db, batch.id, '硬件联调模拟采样', {'scenario': body.scenario, 'telemetry_id': row.id}, 'simulated')
        session = Record(kind='hardware_session', key=f'hardware_session:{uuid.uuid4().hex}',
                         batch_id=batch.id, at=time.time(), data=session_data)
        db.add(session)
        db.flush()
        return public(session)
