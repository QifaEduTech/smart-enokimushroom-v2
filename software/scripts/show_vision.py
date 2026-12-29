"""视觉岗技能展示编排：病害事件接入 → 去重 → 回查 → 类别映射，全部调用 livekit。"""
import sys
from getpass import getpass
sys.path.insert(0, 'scripts')
import livekit as kit
head = kit.login('demo', getpass('演示账号密码: '))
kit.health_ok(head)
ev = kit.demo_event(head, 1, 'live-green-001')
print('事件:', ev['id'], ev['disease_name'], ev['source'], 'boxes:', len(ev.get('boxes') or []))
dup = kit.demo_event(head, 1, 'live-green-001')
print('重发去重:', dup.get('deduplicated'), dup['id'] == ev['id'])
mine = kit.find_event(head, 1, 'live-green-001')
print('回查:', mine['disease_name'], mine['source'], '报警:', mine['alarm_id'], mine['alarm_status'])
kit.assert_mapping(head, mine)
if mine['alarm_status'] == 'open':
    kit.review(head, mine['alarm_id'], 'ack', '现场编码演练：先确认复核')
print('统计来源:', kit.stats_disease(head, 1).get('by_source'))
