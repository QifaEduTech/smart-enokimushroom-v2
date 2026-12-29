"""Live verification for the completion features: registry, permissions, telemetry
history, control v2, disease closed loop, cameras, statistics and (optionally) MQTT.

Runs against the real local service and real MySQL, mirroring scripts/verify_live.py.
Writes runtime/completion-verification.json. Demo accounts are created once and
their credentials are appended to runtime/login.local.txt (never committed).
"""
import argparse
import io
import json
import re
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx
from PIL import Image

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

CFG = json.loads((ROOT/'runtime/config.json').read_text('utf-8')) if (ROOT/'runtime/config.json').exists() else {}
BASE = f"http://127.0.0.1:{CFG.get('web_port', 8088)}"
CHECKS = []


def check(condition, label):
    CHECKS.append({'label': label, 'passed': bool(condition), 'at': time.time()})
    print(('PASS ' if condition else 'FAIL ')+label)
    if not condition:
        raise AssertionError(label)
    return True


def png_bytes(width=320, height=240, color=(150, 190, 120)):
    buffer = io.BytesIO()
    Image.new('RGB', (width, height), color).save(buffer, format='PNG')
    return buffer.getvalue()


def login(client, username, password):
    response = client.post(f'{BASE}/api/auth/login', json={'username': username, 'password': password})
    response.raise_for_status()
    return response.json()


def main(mqtt=False):
    suffix = uuid.uuid4().hex[:6]
    evidence = {'started_at': time.time(), 'base': BASE, 'checks': CHECKS}
    with httpx.Client(timeout=30) as c:
        admin = login(c, 'admin', re.search(r'Password:\s*(\S+)', (ROOT/'runtime/login.local.txt').read_text('utf-8')).group(1))
        c.headers['Authorization'] = 'Bearer '+admin['token']
        health = c.get(f'{BASE}/api/health').json()
        check(health['database'] == 'ready', '健康检查：数据库就绪')
        check('mqtt' in health, '健康检查：包含MQTT状态')

        # ---------- D01 registry ----------
        org = c.post(f'{BASE}/api/orgs', json={'code': f'org-{suffix}', 'name': f'验证组织{suffix}', 'note': 'verify_completion创建'}).json()
        check(org.get('id'), '组织创建')
        org_b = c.post(f'{BASE}/api/orgs', json={'code': f'orgb-{suffix}', 'name': f'对照组织{suffix}', 'note': ''}).json()
        room = c.post(f'{BASE}/api/rooms', json={'code': f'room-{suffix}', 'name': '验证菌房', 'org_id': org['id']}).json()
        check(room.get('id'), '菌房创建并归属组织')
        device = c.post(f'{BASE}/api/devices', json={'code': f'ctrl-{suffix}', 'name': '验证控制器',
                        'type': 'controller', 'org_id': org['id'], 'room_id': room['id']}).json()
        check(bool(device.get('secret')), '设备登记返回一次性凭据')
        diag = c.get(f"{BASE}/api/devices/{device['device_id']}/diagnostics").json()
        check(diag['status'] == 'offline', '设备诊断：未上线判定为offline')

        viewer_pw = 'viewer-pass-123'
        op_pw = 'operator-pass-123'
        viewer = c.post(f'{BASE}/api/users', json={'username': f'viewer-{suffix}', 'password': viewer_pw,
                        'role': 'viewer', 'org_id': org['id'], 'display_name': '只读账号'}).json()
        operator = c.post(f'{BASE}/api/users', json={'username': f'op-{suffix}', 'password': op_pw,
                          'role': 'operator', 'org_id': org['id'], 'display_name': '操作账号'}).json()
        check(viewer.get('role') == 'viewer' and operator.get('role') == 'operator', '用户创建（operator/viewer）')
        vtoken = login(c, f"viewer-{suffix}", viewer_pw)['token']
        response = c.post(f'{BASE}/api/batches', json={'code': f'v-{suffix}', 'name': 'x', 'room': 'y'},
                          headers={'Authorization': 'Bearer '+vtoken})
        check(response.status_code == 403, '只读账号写接口被后端拒绝（403）')
        disabled = c.post(f"{BASE}/api/users/{viewer['id']}/disable")
        check(disabled.status_code == 200, '账号停用')
        response = c.get(f'{BASE}/api/users', headers={'Authorization': 'Bearer '+vtoken})
        check(response.status_code == 401, '停用后原会话失效（401）')

        # cross-org isolation
        batch_a = c.post(f'{BASE}/api/batches', json={'code': f'a-{suffix}', 'name': '甲批次', 'room': '验证菌房',
                         'source': 'device', 'org_id': org['id']}).json()['id']
        batch_b = c.post(f'{BASE}/api/batches', json={'code': f'b-{suffix}', 'name': '乙批次', 'room': '菌房',
                         'source': 'device', 'org_id': org_b['id']}).json()['id']
        op_b_pw = 'opb-pass-123'
        c.post(f'{BASE}/api/users', json={'username': f'opb-{suffix}', 'password': op_b_pw,
               'role': 'operator', 'org_id': org_b['id'], 'display_name': '乙组织操作员'})
        btoken = login(c, f"opb-{suffix}", op_b_pw)['token']
        bheaders = {'Authorization': 'Bearer '+btoken}
        check(c.get(f'{BASE}/api/batches/{batch_a}/overview', headers=bheaders).status_code == 404, '跨组织批次访问返回404')
        check(all(b['code'] != f'a-{suffix}' for b in c.get(f'{BASE}/api/batches', headers=bheaders).json()), '跨组织批次不在列表中')

        # ---------- D02 telemetry ----------
        check(c.post(f'{BASE}/api/devices/{device["device_id"]}/bind', json={'batch_id': batch_a}).status_code == 200, '设备绑定device批次')
        device_headers = {'X-Device-Token': CFG.get('device_token', '')}
        now = time.time()
        cold = c.post(f'{BASE}/api/devices/telemetry', json={'batch_id': batch_a, 'device_id': device['device_id'],
                      'message_id': f'cold-{suffix}', 'captured_at': now-5,
                      'metrics': {'temperature': -38.0, 'humidity': 88.0, 'co2': 1000.0, 'lux': 0.0}}, headers=device_headers)
        check(cold.status_code == 200 and cold.json()['temperature'] == -38.0, '温度-38℃按新量程接收（0值与负值有效）')
        rejected = c.post(f'{BASE}/api/devices/telemetry', json={'batch_id': batch_a, 'device_id': device['device_id'],
                          'message_id': f'cold2-{suffix}', 'captured_at': now-5,
                          'metrics': {'temperature': -41.0, 'humidity': 88.0, 'co2': 1000.0, 'lux': 0.0}}, headers=device_headers)
        check(rejected.status_code == 422, '温度-41℃超出量程被拒绝')
        c.post(f'{BASE}/api/devices/telemetry', json={'batch_id': batch_a, 'device_id': device['device_id'],
               'message_id': f'warm-{suffix}', 'captured_at': now-3,
               'metrics': {'temperature': 24.0, 'humidity': 84.0, 'co2': 1400.0, 'lux': 120.0}}, headers=device_headers)
        history = c.get(f'{BASE}/api/telemetry', params={'batch_id': batch_a, 'device_code': device['device_id']}).json()
        check(history['total'] == 2 and all(i['device_code'] == device['device_id'] for i in history['items']), '遥测组合筛选（批次+设备）')
        recent = c.get(f'{BASE}/api/telemetry', params={'batch_id': batch_a, 'start': now-60}).json()
        check(recent['total'] == 2, '遥测时间范围筛选')

        # ---------- D04 control v2 ----------
        c.patch(f'{BASE}/api/batches/{batch_a}', json={'mode': 'MANUAL'})
        bad_rgb = c.post(f'{BASE}/api/batches/{batch_a}/commands/v2', json={'device': 'rgb', 'action': 'config',
                         'params': {'brightness': 70, 'color': 'red'}})
        check(bad_rgb.status_code == 422, '非法颜色被拒绝（422）')
        rgb = c.post(f'{BASE}/api/batches/{batch_a}/commands/v2', json={'device': 'rgb', 'action': 'config',
                     'params': {'brightness': 70, 'color': '#22cc88', 'program': 'breath'}, 'reason': '验证补光'})
        check(rgb.status_code == 200 and rgb.json()['params']['program'] == 'breath', 'RGB结构化指令（亮度/颜色/程序）')
        base = c.post(f'{BASE}/api/batches/{batch_a}/commands/v2', json={'device': 'base', 'action': 'move',
                      'params': {'angle': 36, 'direction': 'cw', 'speed': 10}, 'reason': '验证底座'})
        check(base.status_code == 200 and base.json()['unit'] == '°', '步进底座指令（1.8°步距）')
        legacy = c.post(f'{BASE}/api/batches/{batch_a}/commands', json={'device': 'fan', 'value': 65})
        check(legacy.status_code in (200, 409), '旧版百分比指令兼容')

        # ---------- D05 disease closed loop ----------
        demo = c.post(f'{BASE}/api/batches/{batch_a}/disease-demo', json={'scenario': 'mixed', 'disease_code': 'green_mold',
                      'risk_level': 'HIGH', 'message_id': f'demo-{suffix}'}).json()
        check(demo.get('demo') is True and len(demo.get('boxes', [])) >= 2, '合成演示场景生成（含识别框）')
        upload = c.post(f'{BASE}/api/batches/{batch_a}/disease-events', files={'file': ('sample.png', png_bytes(), 'image/png')},
                        data={'message_id': f'demo-{suffix}', 'disease_code': 'green_mold', 'risk_level': 'HIGH',
                              'risk_source': 'terminal', 'source': 'demo'})
        check(upload.status_code == 200 and upload.json().get('deduplicated') is True, '重复message_id上传不产生新记录')
        codes = c.get(f'{BASE}/api/disease-codes').json()
        check({'green_mold', 'cap_rot'} <= {x['code'] for x in codes}, '病害类别映射已就绪（绿霉菌/菌盖腐烂）')
        listed = c.get(f'{BASE}/api/disease-events', params={'batch_id': batch_a, 'source': 'demo'}).json()
        check(listed['total'] == 1 and listed['items'][0]['review_status'] == 'pending', '病害事件列表与demo筛选')
        image = c.get(f"{BASE}{listed['items'][0]['media_url']}")
        check(image.status_code == 200, '病害原图可回查')
        alarm_id = listed['items'][0]['alarm_id']
        reviewed = c.post(f'{BASE}/api/alarms/{alarm_id}/review', json={'action': 'resolve', 'note': '验证脚本处置：确认后隔离处理'})
        check(reviewed.status_code == 200, '告警处置（复核状态机）')
        events = c.get(f'{BASE}/api/disease-events', params={'batch_id': batch_a, 'source': 'demo'}).json()
        check(events['items'][0]['review_status'] == 'resolved', '处置后病害记录状态同步')

        # ---------- cameras ----------
        camera = c.post(f'{BASE}/api/cameras', json={'code': f'cam-{suffix}', 'name': '验证相机', 'org_id': org['id']}).json()
        check(bool(camera.get('secret')), '摄像头登记')
        batch_c = c.post(f'{BASE}/api/batches', json={'code': f'c-{suffix}', 'name': '相机批次', 'room': '验证菌房',
                         'source': 'device', 'org_id': org['id']}).json()['id']
        check(c.post(f'{BASE}/api/devices/{camera["device_id"]}/bind', json={'batch_id': batch_c}).status_code == 200,
              '摄像头绑定device批次')
        cam_headers = {'X-Device-Id': camera['device_id'], 'X-Device-Token': camera['secret']}
        frame = c.post(f'{BASE}/api/cameras/{camera["device_id"]}/frame', files={'file': ('frame.png', png_bytes(), 'image/png')},
                       data={'disease_code': 'black_spot', 'risk_level': 'MEDIUM', 'risk_source': 'terminal',
                             'message_id': f'frame-{suffix}'}, headers=cam_headers)
        check(frame.status_code == 200 and frame.json().get('disease_event', {}).get('source') == 'device', '摄像头快照推送并生成病害事件')
        preview = c.get(f'{BASE}/api/cameras/{camera["device_id"]}/preview')
        check(preview.status_code == 200, '摄像头预览')
        ticket = c.get(f'{BASE}/api/cameras/{camera["device_id"]}/stream-ticket').json()
        with c.stream('GET', f'{BASE}{ticket["url"]}') as stream_response:  # endless MJPEG: read one frame chunk
            check(stream_response.status_code == 200 and b'--frame' in next(stream_response.iter_bytes(), b''),
                  'MJPEG签名票据有效且可取帧')
        check(c.get(f'{BASE}/api/cameras/{camera["device_id"]}/stream', params={'ticket': 'forged', 'expires': int(time.time())+600}).status_code == 401,
              '伪造票据被拒绝')

        # ---------- D06 statistics ----------
        env = c.get(f'{BASE}/api/stats/environment', params={'batch_id': batch_a}).json()
        check(env['valid_samples'] >= 2 and env['days'], '环境统计（含有效样本计数）')
        disease_stats = c.get(f'{BASE}/api/stats/disease', params={'batch_id': batch_a}).json()
        check(disease_stats['demo_count'] >= 1 and 'by_source' in disease_stats, '病害统计（demo与真实分列）')
        devices_stats = c.get(f'{BASE}/api/stats/devices', params={'org_id': org['id']}).json()
        check(devices_stats['devices_total'] >= 2, '设备使用统计（在线/总数）')
        growth = c.get(f'{BASE}/api/stats/growth', params={'org_id': org['id']}).json()
        check('by_stage' in growth, '生长日志统计')
        summary = c.get(f'{BASE}/api/stats/summary').json()
        check(summary['batches']['total'] >= 2 and 'latest' in summary, '大屏汇总接口')

        # ---------- demo accounts for presentation ----------
        login_file = ROOT/'runtime/login.local.txt'
        content = login_file.read_text('utf-8')
        default_org = next((o for o in c.get(f'{BASE}/api/orgs').json() if o.get('code') == 'default'), None)
        demo_created = []
        for username, role, password, display in (('demo', 'operator', 'demo-pass-2026', '现场操作员'),
                                                  ('guest', 'viewer', 'guest-pass-2026', '只读访客')):
            r = c.post(f'{BASE}/api/users', json={'username': username, 'password': password, 'role': role,
                       'org_id': default_org['id'] if default_org else None, 'display_name': display})
            if r.status_code == 409:
                demo_created.append(f'{username}（已存在）')
            elif r.status_code == 200:
                demo_created.append(username)
                content += f'{display}账号 {username} / {password}（验证脚本创建）\n'
        login_file.write_text(content, 'utf-8')
        check(True, '演示账号就绪：'+', '.join(demo_created))

        # ---------- MQTT (optional phase) ----------
        if mqtt:
            mqtt_state = health['mqtt']
            if not mqtt_state.get('running'):
                print('SKIP MQTT：服务未启用或未运行（config.mqtt_enabled需为true并重启）')
                evidence['mqtt'] = {'skipped': True, 'reason': mqtt_state.get('reason')}
            else:
                import paho.mqtt.client as paho
                client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f'verify-{suffix}')
                client.username_pw_set(device['device_id'], device['secret'])
                connected = {}
                client.on_connect = lambda cl, u, f, rc, props=None: connected.update(rc=rc)
                client.connect('127.0.0.1', int(mqtt_state.get('port', 18883)), keepalive=30)
                client.loop_start()
                deadline = time.time()+8
                while time.time() < deadline and 'rc' not in connected:
                    time.sleep(0.1)
                check(connected and not getattr(connected.get('rc'), 'is_failure', False), 'MQTT设备凭据连接成功')
                payload = {'message_id': f'mqtt-{suffix}', 'captured_at': time.time(),
                           'metrics': {'temperature': 23.5, 'humidity': 86.0, 'co2': 1600.0, 'lux': 0.0}}
                client.publish(f"enoki/v1/{org['code']}/{device['device_id']}/telemetry", json.dumps(payload), qos=1)
                time.sleep(2.5)
                rows = c.get(f'{BASE}/api/telemetry', params={'batch_id': batch_a, 'device_code': device['device_id']}).json()
                check(any(i['message_id'] == f'mqtt-{suffix}' for i in rows['items']), 'MQTT遥测入库（与HTTP共享校验/去重）')
                client.disconnect();client.loop_stop()
        evidence['finished_at'] = time.time()
        evidence['passed'] = len(CHECKS)
        evidence['failed'] = sum(1 for x in CHECKS if not x['passed'])
        out = ROOT/'runtime/completion-verification.json'
        out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f"\n完成：{evidence['passed']}项通过，{evidence['failed']}项失败；证据写入 {out}")
        return 0 if not evidence['failed'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--mqtt', action='store_true', help='包含MQTT链路检查（需先启用mqtt_enabled并重启）')
    args = parser.parse_args()
    sys.exit(main(mqtt=args.mqtt))
