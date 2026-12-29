import csv
import io
import math
import re
import time
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select
from fastapi import HTTPException
from .db import Batch, Record, records, public, transaction

SCENARIOS = {'NORMAL', 'LOW_HUMIDITY', 'HIGH_CO2', 'HIGH_TEMP', 'OFFLINE', 'COMMAND_TIMEOUT', 'RECOVERY'}
MODES = {'AUTO', 'MANUAL', 'PAUSED'}
ZONED_LIGHTS = {'light_upper', 'light_lower'}
SWITCH_ACTUATORS = {'fan_upper', 'fan_lower', 'irrigation'}
LIGHT_COLORS = ('white', 'red', 'blue', 'mixed')
DEVICES = {'fan', 'humidifier', 'light', 'cooler', 'rgb', 'base'} | ZONED_LIGHTS | SWITCH_ACTUATORS
DISEASE_RISK = {'LOW', 'MEDIUM', 'HIGH', 'PENDING'}
DISEASE_SOURCES = {'demo', 'device', 'model', 'manual'}
RISK_SOURCES = {'terminal', 'model', 'manual'}
DEFAULT_RECIPE = {'temperature_max': 25.0, 'humidity_min': 75.0, 'humidity_recover': 80.0,
                  'co2_max': 1500.0, 'co2_recover': 1300.0, 'hold_seconds': 5,
                  'cooldown_seconds': 15, 'version': 1, 'note': '软件演示配方，需种植专业人员确认',
                  # 光照自动补光默认关闭：lux_min 为 0 时不产生 LOW_LUX 告警，也不下发补光指令。
                  'lux_min': 0.0, 'lux_recover': 0.0,
                  # AUTO 模式补光亮度：光照低于 lux_min 时上下排灯的开启亮度（0~100）。
                  'light_brightness': 80}

def add(db, kind, data, batch_id=None, key=None, at=None):
    row = Record(kind=kind, batch_id=batch_id, key=key, at=time.time() if at is None else at, data=data)
    db.add(row)
    db.flush()
    return row

def get_batch(db, id):
    row = db.get(Batch, id)
    if not row:
        raise HTTPException(404, '批次不存在')
    return row

def event(db, batch_id, title, detail, source='manual'):
    return add(db, 'event', {'title': title, 'detail': detail, 'source': source}, batch_id)

def recipe(db, batch_id):
    batch=get_batch(db,batch_id)
    rows = records(db, 'recipe', batch_id, 500)
    current=next((row for row in rows if row.data.get('stage',batch.stage)==batch.stage),None)
    # These are software exercise profiles, not agronomic prescriptions.
    presets={'催蕾期':{'temperature_max':22.0,'humidity_min':80.0,'humidity_recover':85.0,'co2_max':1200.0,'co2_recover':1000.0},
             '生长期':{'temperature_max':20.0,'humidity_min':80.0,'humidity_recover':85.0,'co2_max':1400.0,'co2_recover':1200.0},
             '采收期':{'temperature_max':18.0,'co2_max':1200.0,'co2_recover':1000.0}}
    return DEFAULT_RECIPE | presets.get(batch.stage,{}) | {'stage':batch.stage} | (current.data if current else {})

ALARM_TRANSITIONS = {'ack': 'acknowledged', 'resolve': 'resolved', 'close': 'closed', 'false_positive': 'false_positive'}

def review(db, row, action, note, risk_level, actor):
    """Shared alarm/disease review state machine; operator and basis are preserved."""
    if action not in ALARM_TRANSITIONS:
        raise HTTPException(422, '处理动作无效')
    if risk_level is not None and risk_level not in DISEASE_RISK:
        raise HTTPException(422, '风险等级无效')
    status = row.data['status']
    if status in ('closed', 'false_positive'):
        raise HTTPException(409, '告警已结束')
    if action == 'close' and status not in ('resolved', 'recovered'):
        raise HTTPException(409, '先处置或恢复后才能关闭')
    row.data = row.data | {'status': ALARM_TRANSITIONS[action], 'notes': row.data.get('notes', [])+[{'action': action, 'note': note, 'actor': actor, 'at': time.time()}]}
    ref = row.data['type']
    if ref.startswith('VISION:'):
        detection = db.get(Record, int(ref.split(':', 1)[1]))
        if detection and detection.kind in ('inference', 'disease') and detection.batch_id == row.batch_id:
            detection.data = detection.data | {'review_status': ALARM_TRANSITIONS[action], 'review_note': note, 'reviewer': actor,
                'risk_level': risk_level or detection.data.get('risk_level', 'PENDING'), 'risk_source': 'manual_review'}
    event(db, row.batch_id, '告警处理', {'alarm_id': row.id, 'action': action, 'note': note})
    return row

def active_alarm(db, batch_id, type):
    return next((r for r in records(db, 'alarm', batch_id, 500) if r.data['type'] == type and r.data['status'] not in ('closed', 'false_positive', 'resolved', 'recovered')), None)

def alarm(db, batch_id, type, reason, source):
    row = active_alarm(db, batch_id, type)
    if row:
        return row
    row = add(db, 'alarm', {'type': type, 'reason': reason, 'status': 'open', 'source': source, 'notes': []}, batch_id)
    event(db, batch_id, '告警产生', {'alarm_id': row.id, 'reason': reason}, source)
    return row

LEGACY_DEVICES = {'fan', 'humidifier', 'light', 'cooler'}
RGB_PROGRAMS = ('solid', 'breath', 'flow', 'off')

def validate_command_params(device, action, params):
    """Structured v2 command contracts derived from delivered hardware parameters.

    Units and ranges are explicit here; step resolution matches the 1.8° stepper
    (±0.09° positioning). The server never generates pulse timing itself.
    """
    if not isinstance(params, dict):
        raise HTTPException(422, '命令参数必须是对象')
    if device in ZONED_LIGHTS:
        if action != 'set' or set(params) != {'enabled', 'color', 'brightness'}:
            raise HTTPException(422, '分区灯光须使用 set，提供 enabled、color、brightness')
        enabled, color, brightness = params['enabled'], params['color'], params['brightness']
        if type(enabled) is not bool or color not in LIGHT_COLORS or type(brightness) is not int or not 0 <= brightness <= 100:
            raise HTTPException(422, '灯光开关须为布尔值，光色须为 white/red/blue/mixed，亮度须为 0~100 整数')
        return {'enabled': enabled, 'color': color, 'brightness': brightness}, '%', brightness if enabled else 0
    if device in SWITCH_ACTUATORS:
        if action not in ('on', 'off') or params:
            raise HTTPException(422, '分区风机及灌溉须使用 on/off，params 为空对象')
        return {}, '%', 100 if action == 'on' else 0
    if device in ('fan', 'light'):
        if action != 'duty':
            raise HTTPException(422, '风机/补光灯命令动作为duty（PWM占空比）')
        duty = params.get('duty')
        if isinstance(duty, bool) or not isinstance(duty, int) or not 0 <= duty <= 100:
            raise HTTPException(422, 'duty占空比须为0~100的整数（%）')
        return {'duty': duty}, '%', duty
    if device == 'humidifier':
        if action not in ('on', 'off', 'auto'):
            raise HTTPException(422, '加湿器动作为on/off/auto')
        spec = {'mode': action}
        if action == 'auto':
            target = params.get('target_humidity')
            if isinstance(target, bool) or not isinstance(target, (int, float)) or not math.isfinite(target) or not 60 <= target <= 95:
                raise HTTPException(422, '自动模式目标湿度须为60~95%RH')
            spec['target_humidity'] = round(float(target), 1)
        return spec, '%RH', 100 if action != 'off' else 0
    if device == 'rgb':
        if action != 'config':
            raise HTTPException(422, 'RGB灯命令动作为config')
        brightness = params.get('brightness')
        color = params.get('color')
        program = params.get('program', 'solid')
        if isinstance(brightness, bool) or not isinstance(brightness, int) or not 0 <= brightness <= 100:
            raise HTTPException(422, 'brightness须为0~100的整数')
        if not isinstance(color, str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}', color):
            raise HTTPException(422, 'color须为#RRGGBB格式')
        if program not in RGB_PROGRAMS:
            raise HTTPException(422, 'program须为solid/breath/flow/off')
        return {'brightness': brightness, 'color': color.upper(), 'program': program}, '', None
    if device == 'base':
        if action not in ('move', 'stop', 'home'):
            raise HTTPException(422, '底座动作为move/stop/home')
        if action in ('stop', 'home'):
            return {'action': action}, '°', None
        angle = params.get('angle')
        direction = params.get('direction', 'cw')
        speed = params.get('speed', 10)
        if isinstance(angle, bool) or not isinstance(angle, (int, float)) or not math.isfinite(angle) or not 0 <= angle <= 360:
            raise HTTPException(422, 'angle须为0~360°')
        if round(angle/1.8)*1.8 != round(angle, 6):
            raise HTTPException(422, 'angle须为1.8°步距角的整数倍（步进定位±0.09°）')
        if direction not in ('cw', 'ccw'):
            raise HTTPException(422, 'direction须为cw/ccw')
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not math.isfinite(speed) or not 1 <= speed <= 90:
            raise HTTPException(422, 'speed须为1~90°/秒')
        return {'angle': round(float(angle), 1), 'direction': direction, 'speed': round(float(speed), 1)}, '°', None
    if device == 'cooler':
        if action != 'target':
            raise HTTPException(422, '温控命令动作为target')
        target = params.get('target')
        if isinstance(target, bool) or not isinstance(target, (int, float)) or not math.isfinite(target) or not 5 <= target <= 35:
            raise HTTPException(422, '温控目标须为5~35℃')
        return {'target': round(float(target), 1)}, '℃', None
    raise HTTPException(422, '设备类型无效')

def new_command(db, batch, device, value, origin, reason):
    """Legacy 0~100 percent control used by the rules engine and existing clients."""
    if device not in LEGACY_DEVICES or isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
        raise HTTPException(422, '设备或目标值无效')
    if batch.archived or batch.mode == 'PAUSED':
        raise HTTPException(409, '批次已归档或暂停')
    if batch.source == 'replay':
        raise HTTPException(409, '历史回放只用于分析，不能发出设备指令')
    latest = records(db, 'telemetry', batch.id, 1)
    if not latest or latest[0].data.get('quality') != 'VALID' or not 0 <= time.time()-latest[0].at <= 20:
        raise HTTPException(409, '无新鲜有效采样，禁止控制')
    if any(r.data['device'] == device and r.data['status'] == 'dispatched' for r in records(db, 'command', batch.id)):
        raise HTTPException(409, '该设备已有待执行命令')
    if device == 'humidifier':
        spec, unit, action, numeric = {'mode': 'on' if value else 'off', 'duty': value}, '%RH', 'on' if value else 'off', value
    elif device in ('fan', 'light'):
        spec, unit, action, numeric = {'duty': value}, '%', 'duty', value
    else:
        spec, unit, action, numeric = {'percent': value}, '%', 'power', value
    now = time.time()
    row = add(db, 'command', {'command_id': uuid.uuid4().hex, 'device': device, 'action': action, 'params': spec,
        'unit': unit, 'value': numeric, 'status': 'dispatched', 'source': batch.source, 'origin': origin, 'reason': reason,
        'recipe_version': recipe(db, batch.id)['version'], 'recipe_stage': batch.stage, 'expires_at': now+15,
        'mode_version': batch.state.get('mode_version', 1)}, batch.id)
    event(db, batch.id, '发出控制指令', {'command_id': row.id, 'device': device, 'action': action, 'params': spec, 'reason': reason}, batch.source)
    _publish_mqtt(db, batch, row)
    return row

def _publish_mqtt(db, batch, row):
    try:
        from . import mqtt_gateway
        mqtt_gateway.invalidate()
        mqtt_gateway.publish_command(db, batch, row)
    except HTTPException as error:
        row.data = row.data | {'status': 'failed', 'note': str(error.detail), 'finished_at': time.time()}
        raise
    except Exception:
        pass

def create_command(db, batch, device, action, params, origin, reason):
    """Structured v2 command path for manual/device operations."""
    if batch.archived or batch.mode == 'PAUSED':
        raise HTTPException(409, '批次已归档或暂停')
    if device not in DEVICES:
        raise HTTPException(422, '设备类型无效')
    if batch.source == 'replay':
        raise HTTPException(409, '历史回放只用于分析，不能发出设备指令')
    # 人工现场操控不强制 20 秒新鲜采样：操作员在场可自行判断设备状态；
    # 设备离线时指令会以失败/超时记录呈现，不再前端拦截。
    if any(r.data['device'] == device and r.data['status'] == 'dispatched' for r in records(db, 'command', batch.id)):
        raise HTTPException(409, '该设备已有待执行命令')
    spec, unit, numeric = validate_command_params(device, action, params or {})
    now = time.time()
    row = add(db, 'command', {'command_id': uuid.uuid4().hex, 'device': device, 'action': action, 'params': spec,
        'unit': unit, 'value': numeric, 'status': 'dispatched', 'source': batch.source, 'origin': origin, 'reason': reason,
        'recipe_version': recipe(db, batch.id)['version'], 'recipe_stage': batch.stage, 'expires_at': now+15,
        'mode_version': batch.state.get('mode_version', 1)}, batch.id)
    event(db, batch.id, '发出控制指令', {'command_id': row.id, 'device': device, 'action': action, 'params': spec, 'reason': reason}, batch.source)
    _publish_mqtt(db, batch, row)
    return row

def acknowledge(db, command, status, note):
    if status not in ('succeeded', 'failed'):
        raise HTTPException(422, '回执状态只能是succeeded/failed')
    if command.data['status'] != 'dispatched':
        return command  # idempotent, never re-execute
    batch = get_batch(db, command.batch_id)
    data = command.data.copy()
    if time.time() > data['expires_at']:
        data['status'] = 'timed_out'
    elif batch.archived or batch.mode == 'PAUSED' or batch.state.get('mode_version', 1) != data['mode_version']:
        data['status'] = 'cancelled'
    else:
        data['status'] = status
        if status == 'succeeded':
            state = batch.state.copy()
            if data.get('value') is not None:
                state['outputs'] = state.get('outputs', {}) | {data['device']: data['value']}
            state['output_params'] = state.get('output_params', {}) | {data['device']: {
                'action': data.get('action'), 'params': data.get('params', {}), 'unit': data.get('unit', ''), 'at': time.time()}}
            batch.state = state
    data.update(finished_at=time.time(), note=note)
    command.data = data
    event(db, batch.id, '指令回执', {'command_id': command.id, 'status': data['status'], 'note': note}, batch.source)
    return command

def validate_metrics(metrics):
    # Sensor ranges follow delivered hardware parameters: -40~80℃ etc. 0 values are valid readings.
    bounds = {'temperature': (-40, 80), 'humidity': (0, 100), 'co2': (0, 10000), 'lux': (0, 20000)}
    result = {}
    for key, (lo, hi) in bounds.items():
        value = metrics.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not lo <= value <= hi:
            raise HTTPException(422, f'{key} 缺失或超出允许量程')
        result[key] = float(value)
    return result

def sample(db, batch, metrics, source, message_id, captured_at=None, quality='VALID', device_code=None):
    key = f'telemetry:{batch.id}:{message_id}'
    old = db.scalar(select(Record).where(Record.key == key))
    if old:
        return old
    now = time.time()
    captured_at = now if captured_at is None else captured_at
    if isinstance(captured_at, bool) or not isinstance(captured_at, (int, float)) or not math.isfinite(captured_at) or captured_at > now+60 or captured_at < now-86400*365:
        raise HTTPException(422, '采样时间无效')
    data = validate_metrics(metrics) if quality == 'VALID' else {k: None for k in ('temperature','humidity','co2','lux')}
    if captured_at > now:
        quality = 'FUTURE'
    elif source == 'device' and now-captured_at > 20:
        quality = 'STALE'
    if device_code:
        data['device_code'] = device_code
    row = add(db, 'telemetry', data | {'source': source, 'quality': quality, 'captured_at': captured_at,
              'received_at': now, 'message_id': message_id}, batch.id, key=key, at=captured_at)
    evaluate(db, batch, row)
    return row

def evaluate(db, batch, telemetry):
    p = telemetry.data
    state = batch.state.copy()
    breaches = dict(state.get('breaches', {}))
    recipe_data = recipe(db, batch.id)
    if p['quality'] != 'VALID':
        alarm(db, batch.id, 'OFFLINE', '设备离线、采样过期或时钟异常', p['source'])
        state['breaches'] = {}
        batch.state = state
        return
    # 每条规则携带目标执行器列表 (device, on_params, off_params)；on_params 为 None 表示旧版 0~100 占空比契约。
    rules = [('LOW_HUMIDITY', p['humidity'] < recipe_data['humidity_min'], p['humidity'] >= recipe_data['humidity_recover'],
              [('humidifier', None, None)], None, None),
             ('HIGH_CO2', p['co2'] > recipe_data['co2_max'], p['co2'] <= recipe_data['co2_recover'],
              [('fan', None, None)], None, None),
             ('HIGH_TEMP', p['temperature'] > recipe_data['temperature_max'], p['temperature'] <= recipe_data['temperature_max']-1,
              [('cooler', None, None)], None, None)]
    # 光照补光规则仅在配方 lux_min>0 时启用；种植架批次同时开关上下排灯，亮度取配方 light_brightness，
    # 其余批次沿用旧版 light/duty 契约。与其它规则共用持续时间、回差、冷却和输出互斥逻辑。
    lux_min = recipe_data.get('lux_min') or 0
    if lux_min > 0 and p.get('lux') is not None:
        from .mqtt_gateway import bound_controller, uses_rack_protocol
        if uses_rack_protocol(bound_controller(db, batch.id)):
            brightness = max(0, min(100, int(recipe_data.get('light_brightness') or 80)))
            on_params = {'enabled': True, 'color': 'white', 'brightness': brightness}
            off_params = {'enabled': False, 'color': 'white', 'brightness': brightness}
            targets = [('light_upper', on_params, off_params), ('light_lower', on_params, off_params)]
        else:
            targets = [('light', None, None)]
        rules.append(('LOW_LUX', p['lux'] < lux_min, p['lux'] >= recipe_data.get('lux_recover', 0),
                      targets, '光照持续偏低', '光照已达到恢复阈值，停止补光'))
    now = time.time()
    offline = active_alarm(db, batch.id, 'OFFLINE')
    if offline:
        offline.data = offline.data | {'status': 'recovered', 'recovered_at': now}
    for type, breached, recovered, targets, breach_text, recover_text in rules:
        if breached:
            breaches.setdefault(type, now)
            if now-breaches[type] >= recipe_data['hold_seconds']:
                alarm(db, batch.id, type, f'{breach_text or type+"持续超限"}；配方v{recipe_data["version"]}', p['source'])
                if batch.mode == 'AUTO':
                    for device, on_params, off_params in targets:
                        previous = next((r for r in records(db, 'command', batch.id) if r.data['device'] == device), None)
                        if (previous is None or now-previous.at >= recipe_data['cooldown_seconds']) and batch.state.get('outputs', {}).get(device, 0) == 0:
                            try:
                                if on_params is None:
                                    new_command(db, batch, device, 70, 'recipe', breach_text or f'{type}持续超限')
                                else:
                                    create_command(db, batch, device, 'set', on_params, 'recipe', breach_text or f'{type}持续超限')
                            except HTTPException:
                                pass
        else:
            # Hysteresis controls recovery, not continuous-breach duration.
            # Entering the neutral band must break the consecutive violation timer.
            breaches.pop(type, None)
            if recovered:
                row = active_alarm(db, batch.id, type)
                if row:
                    row.data = row.data | {'status': 'recovered', 'recovered_at': now}
                    event(db, batch.id, '环境恢复', {'alarm_id': row.id}, p['source'])
                if batch.mode == 'AUTO':
                    for device, on_params, off_params in targets:
                        previous = next((r for r in records(db, 'command', batch.id) if r.data['device'] == device), None)
                        if previous is None or now-previous.at >= recipe_data['cooldown_seconds']:
                            if batch.state.get('outputs', {}).get(device, 0) > 0:
                                try:
                                    if off_params is None:
                                        new_command(db, batch, device, 0, 'recipe', recover_text or f'{type}已达到恢复阈值，停止执行器')
                                    else:
                                        create_command(db, batch, device, 'set', off_params, 'recipe', recover_text or f'{type}已达到恢复阈值，停止补光')
                                except HTTPException:
                                    pass
    # 结尾合并写入：保留免回执下发在事务内写入的 outputs/output_params，只刷新 breaches。
    final = batch.state.copy()
    final['breaches'] = breaches
    batch.state = final

def simulated_metrics(batch, limits):
    """Deterministic accelerated demo dynamics, not a calibrated physical model.

    Actuation moves rapidly to a recovery value. After stopping, a persistent
    scenario drifts slowly back toward its disturbance, instead of jumping
    immediately outside the threshold and causing five-second relay chatter.
    """
    outputs = batch.state.get('outputs', {})
    disturbed = {'temperature': max(30.0, limits['temperature_max']+5) if batch.scenario == 'HIGH_TEMP' else 15.0,
                 'humidity': max(0.0,min(65.0, limits['humidity_min']-5)) if batch.scenario == 'LOW_HUMIDITY' else 85.0,
                 'co2': max(2200.0, limits['co2_max']+500) if batch.scenario in ('HIGH_CO2','COMMAND_TIMEOUT') else 900.0}
    same_scenario = batch.state.get('simulation_scenario') == batch.scenario
    previous = batch.state.get('simulation', {}) if same_scenario else {}
    result = {}
    for metric, device, rate, recovery in [
        ('temperature','cooler',.3,min(15.0,limits['temperature_max']-2)),
        ('humidity','humidifier',.5,min(100.0,max(85.0,limits['humidity_recover']+2))),
        ('co2','fan',40.0,max(0.0,min(900.0,limits['co2_recover']-100)))] :
        target = disturbed[metric]
        old = previous.get(metric, target)
        if old is None:
            old = target
        if outputs.get(device, 0) > 0:
            result[metric] = recovery
        else:
            result[metric] = round(old + max(-rate, min(rate, target-old)), 3)
    result['lux'] = outputs.get('light',0)*100
    return result


def tick():
    with transaction() as db:
        for batch in db.scalars(select(Batch).where(Batch.archived == False)):
            now = time.time()
            for cmd in records(db, 'command', batch.id, 100):
                if cmd.data['status'] != 'dispatched':
                    continue
                if cmd.data['expires_at'] < now:
                    cmd.data = cmd.data | {'status': 'timed_out', 'finished_at': now}
                    alarm(db, batch.id, 'COMMAND_TIMEOUT', '指令未收到有效执行回执', batch.source)
                elif batch.source == 'simulated' and batch.scenario not in ('OFFLINE', 'COMMAND_TIMEOUT') and now-cmd.at >= 2:
                    acknowledge(db, cmd, 'succeeded', '模拟回执，未连接真实硬件')
            if batch.source != 'simulated':
                latest = records(db, 'telemetry', batch.id, 1)
                if latest and now-latest[0].at > 20:
                    alarm(db, batch.id, 'OFFLINE', '采样超过20秒未更新', batch.source)
                continue
            if batch.mode == 'PAUSED':
                continue
            state = batch.state.copy()
            if now-state.get('last_tick', 0) < 5:
                continue
            metrics = simulated_metrics(batch, recipe(db, batch.id))
            batch.state = state | {'simulation': metrics, 'simulation_scenario': batch.scenario}
            sample(db, batch, metrics, 'simulated', uuid.uuid4().hex, quality='OFFLINE' if batch.scenario == 'OFFLINE' else 'VALID')
            batch.state = batch.state | {'last_tick': now}

def overview(db, batch_id):
    from .mqtt_gateway import bound_controller, uses_rack_protocol
    b = get_batch(db, batch_id)
    recent = records(db, 'telemetry', batch_id, 1)
    return {'batch': public(b), 'rack_only': uses_rack_protocol(bound_controller(db, batch_id)),
            'latest': public(recent[0]) if recent else None,
            'alarms': [public(r) for r in records(db,'alarm',batch_id,30)],
            'commands': [public(r) for r in records(db,'command',batch_id,30)],
            'recipe': recipe(db, batch_id),
            'counts': {k: len(records(db,k,batch_id,10000)) for k in ('telemetry','inference','alarm','command')}}

def make_report(db, batch_id, day, period='day'):
    get_batch(db, batch_id)
    zone = ZoneInfo('Asia/Shanghai')
    start = datetime.strptime(day,'%Y-%m-%d').replace(tzinfo=zone)
    if period not in ('day','week'):
        raise HTTPException(422, 'period应为day或week')
    end = start+timedelta(days=7 if period == 'week' else 1)
    rows = list(db.scalars(select(Record).where(Record.batch_id==batch_id, Record.at>=start.timestamp(), Record.at<end.timestamp(), Record.kind.in_(['telemetry','alarm','command','inference','event']))))
    valid = [r for r in rows if r.kind=='telemetry' and r.data.get('quality')=='VALID']
    stats = {}
    for key in ('temperature','humidity','co2','lux'):
        values = [r.data[key] for r in valid if isinstance(r.data.get(key),(float,int))]
        stats[key] = {'min':min(values),'max':max(values),'avg':round(sum(values)/len(values),2),'count':len(values)} if values else {'min':None,'max':None,'avg':None,'count':0}
    data = {'date':day,'period':period,'statistics':stats,'counts':{k:sum(r.kind==k for r in rows) for k in ('telemetry','alarm','command','inference')},
            'sources':sorted(set(r.data.get('source','manual') for r in rows)), 'record_ids':sorted(r.id for r in rows),
            'commands': [{'id': row.id, **{key: row.data.get(key) for key in ('command_id', 'device', 'status')}}
                         for row in sorted(rows, key=lambda row: row.id) if row.kind == 'command'],
            'note':'基于已记录事实生成；模拟数据不能代表种植效果；未接入真实硬件。'}
    key=f'report:{batch_id}:{day}:{period}'
    existing=db.scalar(select(Record).where(Record.key==key))
    if existing:
        existing.data=data
        return existing
    return add(db,'report',data,batch_id,key=key)
