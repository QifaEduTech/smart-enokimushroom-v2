"""Add organization/room/device registry scope.

Old data has no org or room entities; backfill is explicit and traceable:
one default organization, one room record per existing batch.room string,
and non-admin users join the default organization. Downgrade is not
supported; restore from backup instead.

Column additions are idempotent because MySQL DDL commits implicitly: a
failed data backfill leaves added columns behind, and rerunning the
migration must still succeed.
"""
import json
import time

import sqlalchemy as sa
from alembic import op

revision = '0003_org_room_device'
down_revision = '0002_epoch_double'


def _columns(conn, table):
    inspector = sa.inspect(conn)
    return {col['name'] for col in inspector.get_columns(table)}


def upgrade():
    conn = op.get_bind()
    user_columns = _columns(conn, 'app_user')
    if 'org_id' not in user_columns:
        op.add_column('app_user', sa.Column('org_id', sa.Integer(), nullable=True))
    if 'display_name' not in user_columns:
        op.add_column('app_user', sa.Column('display_name', sa.String(length=80), nullable=True))
    if 'disabled' not in user_columns:
        op.add_column('app_user', sa.Column('disabled', sa.Boolean(), nullable=False, server_default=sa.false()))
    batch_columns = _columns(conn, 'batch')
    if 'org_id' not in batch_columns:
        op.add_column('batch', sa.Column('org_id', sa.Integer(), nullable=True))
    if 'room_id' not in batch_columns:
        op.add_column('batch', sa.Column('room_id', sa.Integer(), nullable=True))

    now = time.time()
    has_default_org = conn.execute(sa.text("SELECT COUNT(*) FROM record WHERE `key` = 'org:default'")).scalar_one()
    if not has_default_org:
        org_data = json.dumps({'code': 'default', 'name': '默认组织',
                               'note': '迁移回填的默认归属，可追溯；可在设备与组织页修改名称',
                               'backfill': True, 'created_at': now}, ensure_ascii=False)
        conn.execute(sa.text('INSERT INTO record (kind, batch_id, `key`, at, data) '
                             "VALUES ('org', NULL, 'org:default', :at, :data)"),
                     {'at': now, 'data': org_data})
    org_id = conn.execute(sa.text("SELECT id FROM record WHERE `key` = 'org:default'")).scalar_one()

    rooms = conn.execute(sa.text('SELECT DISTINCT room FROM batch WHERE room IS NOT NULL')).fetchall()
    for index, (name,) in enumerate(rooms, 1):
        code = f'legacy-{index:02d}'
        key = f'room:{code}'
        exists = conn.execute(sa.text('SELECT COUNT(*) FROM record WHERE `key` = :key'), {'key': key}).scalar_one()
        if not exists:
            room_data = json.dumps({'code': code, 'name': name, 'org_id': org_id,
                                    'note': '迁移回填自既有批次的菌房名；历史归属可追溯',
                                    'backfill': True, 'created_at': now}, ensure_ascii=False)
            conn.execute(sa.text('INSERT INTO record (kind, batch_id, `key`, at, data) '
                                 "VALUES ('room', NULL, :key, :at, :data)"),
                         {'key': key, 'at': now, 'data': room_data})
        room_pk = conn.execute(sa.text('SELECT id FROM record WHERE `key` = :key'), {'key': key}).scalar_one()
        conn.execute(sa.text('UPDATE batch SET org_id = :org, room_id = :room WHERE room = :name AND room_id IS NULL'),
                     {'org': org_id, 'room': room_pk, 'name': name})
    conn.execute(sa.text('UPDATE batch SET org_id = :org WHERE org_id IS NULL'), {'org': org_id})
    conn.execute(sa.text("UPDATE app_user SET org_id = :org WHERE role <> 'admin' AND org_id IS NULL"), {'org': org_id})


def downgrade():
    raise NotImplementedError('结构变更不支持降级；如需回退请从备份恢复')
