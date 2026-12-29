"""Initialize a self-contained, explicitly simulated competition scenario."""
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .db import Batch, Record, transaction
from . import disease, domain, registry

SEED_KEY = 'demo-seed:competition-v1'
ORG_CODE = 'ENOKI-DEMO-ORG'
ROOM_CODE = 'ENOKI-DEMO-ROOM'
BATCH_CODE = 'ENOKI-DEMO-001'


def seed_demo():
    """Create once, without modifying records not owned by this initializer.

    All database changes commit together. A successfully created image is
    removed if the transaction fails; no pre-existing files are touched.
    """
    image_path = None
    try:
        with transaction() as db:
            existing = db.scalar(select(Record).where(Record.key == SEED_KEY))
            if existing:
                if existing.kind != 'demo_seed':
                    raise RuntimeError('演示初始化标记冲突，未修改数据')
                return {'status': 'already_initialized', 'batch_code': BATCH_CODE}

            conflicts = [code for code, found in (
                (ORG_CODE, db.scalar(select(Record.id).where(Record.key == f'org:{ORG_CODE}'))),
                (ROOM_CODE, db.scalar(select(Record.id).where(Record.key == f'room:{ROOM_CODE}'))),
                (BATCH_CODE, db.scalar(select(Batch.id).where(Batch.code == BATCH_CODE))),
            ) if found is not None]
            if conflicts:
                raise RuntimeError('演示编号已被已有数据使用，未修改数据：' + ', '.join(conflicts))

            actor = 'demo-initializer'
            org = registry.create_org(db, ORG_CODE, '竞赛演示组织', '模拟演示数据，不代表真实业务', actor)
            room = registry.create_room(db, ROOM_CODE, '一号演示菌房', org.id, '模拟演示菌房', actor)
            batch = Batch(code=BATCH_CODE, name='竞赛演示批次', room=room.data['name'],
                          source='simulated', stage='培育期', scenario='NORMAL', mode='MANUAL',
                          org_id=org.id, room_id=room.id, state={'outputs': {}, 'mode_version': 1})
            db.add(batch)
            db.flush()
            domain.event(db, batch.id, '演示批次创建', {'source': 'simulated', 'actor': actor}, 'simulated')

            now = time.time()
            for index in range(12):
                metrics = {'temperature': round(14.3 + (index % 4) * .3, 1),
                           'humidity': round(83.0 + (index % 5) * .6, 1),
                           'co2': 850 + (index % 5) * 25, 'lux': (index % 4) * 10}
                domain.sample(db, batch, metrics, 'simulated', f'initial-demo-{index:02d}',
                              captured_at=now - (11 - index) * 60)

            image_path, boxes = disease.demo_scene('mixed')
            disease.save_event(db, batch, image_path, 'initial-demo-disease', 'green_mold', now,
                               'HIGH', 'terminal', 'demo', boxes=boxes, actor=actor)
            domain.make_report(db, batch.id, datetime.fromtimestamp(now, ZoneInfo('Asia/Shanghai')).date().isoformat())
            domain.add(db, 'demo_seed', {'version': 1, 'source': 'simulated', 'batch_code': BATCH_CODE,
                                        'batch_id': batch.id, 'note': '演示数据，不代表实采或模型效果'},
                       key=SEED_KEY)
        return {'status': 'created', 'batch_code': BATCH_CODE}
    except Exception:
        if image_path is not None:
            image_path.unlink(missing_ok=True)
        raise
