# """平台岗技能展示编排：按批次核对遥测、病害事件与来源统计，全部调用 livekit。"""
# import sys
# from getpass import getpass
# sys.path.insert(0, 'scripts')
# import livekit as kit
# head = kit.login('demo', getpass('演示账号密码: '))
# kit.health_ok(head)
# rows = kit.telemetry_query(head, 1, 'ESP32-CTRL-01', limit=50)
# print('遥测', len(rows), '条；最新光照', rows[0]['lux'], 'lux', rows[0]['quality'])
# evs = kit.disease_events(head, 1)
# print('病害事件', len(evs), '条；演示来源', sum(e['source'] == 'demo' for e in evs))
# print('病害统计', kit.stats_disease(head, 1).get('by_source'))
#
"""平台岗技能展示编排：按批次核对遥测、病害事件与来源统计，全部调用 livekit。"""
import sys
sys.path.insert(0, 'scripts')
import livekit as kit
head = kit.login('admin')
kit.health_ok(head)
print('核对批次 2 的环境遥测（控制器 ENOKI-CTRL-01）')
rows = kit.telemetry_query(head, 2, 'ENOKI-CTRL-01', limit=50)
if not rows:
    raise SystemExit('没有查到遥测：请先启动终端，并核对批次编号')
print('遥测', len(rows), '条；最新光照', rows[0]['lux'], 'lux', rows[0]['quality'])
for r in rows[:3]:
    print('   采样', r['id'], '温度', r['temperature'], '湿度', r['humidity'], 'CO2', r['co2'], '光照', r['lux'])
print('核对病害事件与来源')
evs = kit.disease_events(head, 2)
print('病害事件', len(evs), '条；演示来源', sum(e['source'] == 'demo' for e in evs))
for e in evs[:5]:
    print('   事件', e['id'], e['disease_name'], '报警', e['alarm_id'], e['alarm_status'], '原图', e['media_url'])
print('核对统计口径')
print('病害统计', kit.stats_disease(head, 2).get('by_source'))
