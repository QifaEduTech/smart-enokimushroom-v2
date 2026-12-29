"""物联网岗现场敲码：按批次回查光照遥测、光照偏低告警和补光指令回执。"""
import sys
from getpass import getpass
sys.path.insert(0, 'scripts')
import livekit as kit
head = kit.login('demo', getpass('演示账号密码: '))
kit.health_ok(head)
rows = kit.telemetry_query(head, 1, 'ESP32-CTRL-01', limit=30)
print('遥测', len(rows), '条；最新光照', rows[0]['lux'], 'lux', rows[0]['quality'])
print('光照偏低告警', [(a['id'], a['status']) for a in kit.alarms(head, 1) if a['type'] == 'LOW_LUX'])
print('补光指令', [(c['id'], c['params'], c['status']) for c in kit.commands(head, 1) if c['device'] == 'light'])
