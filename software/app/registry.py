"""Organization/room/device registry, user management and disease code mapping.

Registry entities are typed records (kind=org/room/device/device_event/disease_code/camera)
so history stays in the same journal as business facts. Devices reuse the existing
kind='device' binding record (key=device:{code}) and extend it with registry fields.
"""
import re
import secrets
import time
from fastapi import HTTPException
from sqlalchemy import select, func
from .db import Batch, Record, User, public, records, transaction
from .security import password_hash, ROLES

CODE_PATTERN = re.compile(r'^[A-Za-z0-9_-]{1,80}$')
DISEASE_DEFAULTS = [
    {'code': 'green_mold', 'name': '绿霉菌', 'risk_hint': 'HIGH'},
    {'code': 'cap_rot', 'name': '菌盖腐烂', 'risk_hint': 'HIGH'},
    {'code': 'black_spot', 'name': '黑斑病', 'risk_hint': 'MEDIUM'},
    {'code': 'pest', 'name': '虫害区域', 'risk_hint': 'MEDIUM'},
]
DEVICE_TYPES = ('controller', 'camera', 'sensor', 'actuator')

def clean_code(value, label='编号'):
    if not isinstance(value, str) or not CODE_PATTERN.fullmatch(value):
        raise HTTPException(422, f'{label}只能使用字母、数字、下划线或中划线，最长80位')
    return value

def _by_key(db, key):
    return db.scalar(select(Record).where(Record.key == key))

# ---------- scope ----------

def is_global(user):
    return user['role'] == 'admin' and user['org_id'] is None

def scope_org_ids(db, user):
    """Organization ids the user may see; None means unrestricted.

    Admins without an org are unrestricted. Non-admin users always get an org
    at creation time (API-enforced) and via the migration backfill, so an
    org-less non-admin can only exist in legacy fixtures, where unrestricted
    access keeps old behaviour.
    """
    if user['org_id'] is None:
        return None
    return [user['org_id']]

def scoped_batches(db, user):
    ids = scope_org_ids(db, user)
    query = select(Batch).order_by(Batch.id.desc())
    if ids is not None:
        query = query.where(Batch.org_id.in_(ids))
    return list(db.scalars(query))

def check_batch_scope(db, user, batch):
    ids = scope_org_ids(db, user)
    if ids is not None and batch.org_id not in ids:
        raise HTTPException(404, '批次不存在')  # Do not leak cross-org batches.

def check_org_scope(db, user, org_id):
    ids = scope_org_ids(db, user)
    if ids is not None and org_id not in ids:
        raise HTTPException(403, '组织范围无效')

def check_room_scope(db, user, room):
    ids = scope_org_ids(db, user)
    if ids is not None and room.data.get('org_id') not in ids:
        raise HTTPException(404, '菌房不存在')

def scoped_record_window(db, user, kind, batch_id=None, org_id=None, start=None, end=None, limit=5000, offset=0):
    """Org-scoped, time-windowed record query shared by telemetry/disease/stat paths.

    Batch-scoped access returns 404 for cross-org batches instead of leaking existence.
    """
    stmt = select(Record).where(Record.kind == kind).order_by(Record.id.desc())
    ids = scope_org_ids(db, user)
    if batch_id:
        batch = db.get(Batch, batch_id)
        if not batch:
            raise HTTPException(404, '批次不存在')
        check_batch_scope(db, user, batch)
        stmt = stmt.where(Record.batch_id == batch_id)
    elif ids is not None:
        batch_ids = list(db.scalars(select(Batch.id).where(Batch.org_id.in_(ids))))
        stmt = stmt.where(Record.batch_id.in_(batch_ids or [0]))
    if org_id:
        if ids is not None and org_id not in ids:
            raise HTTPException(403, '组织范围无效')
        org_batch_ids = list(db.scalars(select(Batch.id).where(Batch.org_id == org_id)))
        stmt = stmt.where(Record.batch_id.in_(org_batch_ids or [0]))
    if start is not None:
        stmt = stmt.where(Record.at >= start)
    if end is not None:
        stmt = stmt.where(Record.at < end)
    total = db.scalar(select(func.count()).select_from(stmt.limit(20000).subquery()))
    return {'items': list(db.scalars(stmt.limit(limit).offset(offset))), 'total': int(total or 0)}

def org_view(row):
    return public(row)

def room_view(row):
    data = public(row)
    return data

def get_org(db, org_id, allow_archived=False):
    row = db.get(Record, org_id)
    if not row or row.kind != 'org' or (not allow_archived and row.data.get('archived')):
        raise HTTPException(404, '组织不存在')
    return row

def get_room(db, room_id, allow_archived=False):
    row = db.get(Record, room_id)
    if not row or row.kind != 'room' or (not allow_archived and row.data.get('archived')):
        raise HTTPException(404, '菌房不存在')
    return row

def get_device(db, device_code, allow_archived=False):
    row = _by_key(db, f'device:{device_code}')
    if not row or (not allow_archived and row.data.get('archived')):
        raise HTTPException(404, '设备不存在')
    return row

def find_device(db, device_code):
    """Lookup without raising; used by paths that may create the record instead."""
    return _by_key(db, f'device:{device_code}')

# ---------- orgs / rooms ----------

def create_org(db, code, name, note, actor):
    clean_code(code, '组织编号')
    if _by_key(db, f'org:{code}'):
        raise HTTPException(409, '组织编号已存在')
    return add_org(db, {'code': code, 'name': name.strip(), 'note': note.strip()[:500], 'actor': actor})

def add_org(db, data):
    return _add(db, 'org', f"org:{data['code']}", data)

def create_room(db, code, name, org_id, note, actor):
    clean_code(code, '菌房编号')
    get_org(db, org_id)
    if _by_key(db, f'room:{code}'):
        raise HTTPException(409, '菌房编号已存在')
    return _add(db, 'room', f'room:{code}', {'code': code, 'name': name.strip(), 'org_id': org_id,
                'note': note.strip()[:500], 'actor': actor})

def _add(db, kind, key, data):
    row = Record(kind=kind, key=key, at=time.time(), data=data)
    db.add(row)
    db.flush()
    return row

def update_org(db, org_id, body, actor):
    row = get_org(db, org_id, allow_archived=True)
    changes = {}
    if body.get('name'):
        changes['name'] = body['name'].strip()[:120]
    if body.get('note') is not None:
        changes['note'] = body['note'].strip()[:500]
    if body.get('archived') is not None:
        if body['archived']:
            in_use = db.scalar(select(func.count()).select_from(Batch).where(Batch.org_id == org_id, Batch.archived == False))
            if in_use:
                raise HTTPException(409, '组织下仍有活跃批次，不能归档')
            changes['archived'] = True
        else:
            changes['archived'] = False
    row.data = row.data | changes | {'updated_at': time.time(), 'updated_by': actor}
    return row

def update_room(db, room_id, body, actor):
    row = get_room(db, room_id, allow_archived=True)
    changes = {}
    if body.get('name'):
        changes['name'] = body['name'].strip()[:120]
    if body.get('note') is not None:
        changes['note'] = body['note'].strip()[:500]
    if body.get('org_id'):
        get_org(db, body['org_id'])
        changes['org_id'] = body['org_id']
    if body.get('archived') is not None:
        if body['archived']:
            in_use = db.scalar(select(func.count()).select_from(Batch).where(Batch.room_id == room_id, Batch.archived == False))
            if in_use:
                raise HTTPException(409, '菌房下仍有活跃批次，不能归档')
            changes['archived'] = True
        else:
            changes['archived'] = False
    row.data = row.data | changes | {'updated_at': time.time(), 'updated_by': actor}
    return row

def list_rooms(db, user, org_id=None):
    ids = scope_org_ids(db, user)
    rows = [r for r in records(db, 'room', None, 2000) if not r.data.get('archived')]
    if ids is not None:
        rows = [r for r in rows if r.data.get('org_id') in ids]
    if org_id:
        rows = [r for r in rows if r.data.get('org_id') == org_id]
    return rows

def list_orgs(db, user):
    ids = scope_org_ids(db, user)
    rows = [r for r in records(db, 'org', None, 1000) if not r.data.get('archived')]
    if ids is not None:
        rows = [r for r in rows if r.id in ids]
    return rows

# ---------- devices ----------

def device_view(row):
    data = public(row)
    data.pop('secret', None)  # per-device credentials never appear in list views
    online = bool(row.data.get('online'))
    last_seen = row.data.get('last_seen')
    stale = not last_seen or time.time()-last_seen > 60
    data['online'] = online and not stale
    data['recently_seen'] = bool(last_seen and not stale)
    return data

def list_devices(db, user, org_id=None, room_id=None, include_archived=False):
    ids = scope_org_ids(db, user)
    rows = records(db, 'device', None, 2000)
    if not include_archived:
        rows = [r for r in rows if not r.data.get('archived')]
    if ids is not None:
        rows = [r for r in rows if r.data.get('org_id') in ids]
    if org_id:
        rows = [r for r in rows if r.data.get('org_id') == org_id]
    if room_id:
        rows = [r for r in rows if r.data.get('room_id') == room_id]
    return rows

def register_device(db, code, name, device_type, org_id, room_id, actor):
    clean_code(code, '设备编号')
    if device_type not in DEVICE_TYPES:
        raise HTTPException(422, '设备类型须为controller/camera/sensor/actuator')
    existing = _by_key(db, f'device:{code}')
    if existing:
        if existing.data.get('archived'):
            raise HTTPException(409, '设备编号已存在（该编号已归档，可恢复后使用）')
        raise HTTPException(409, '设备编号已存在')
    if org_id:
        get_org(db, org_id)
    if room_id:
        get_room(db, room_id)
    secret = secrets.token_urlsafe(24)
    row = _add(db, 'device', f'device:{code}', {'device_id': code, 'name': (name or code).strip()[:120],
               'type': device_type, 'org_id': org_id, 'room_id': room_id, 'secret': secret,
               'status': 'registered', 'online': False, 'last_seen': None,
               'registered_by': actor, 'registered_at': time.time()})
    device_event(db, code, 'register', {'type': device_type}, actor)
    return row

def update_device(db, row, body, actor):
    changes = {}
    if body.get('name'):
        changes['name'] = body['name'].strip()[:120]
    if 'room_id' in body and body['room_id']:
        get_room(db, body['room_id'])
        changes['room_id'] = body['room_id']
    if 'org_id' in body and body['org_id']:
        get_org(db, body['org_id'])
        changes['org_id'] = body['org_id']
    if body.get('archived') is not None:
        if body['archived']:
            if row.batch_id:
                raise HTTPException(409, '设备仍绑定批次，请先解绑再归档')
            changes['archived'] = True
            changes['online'] = False
        else:
            changes['archived'] = False
    row.data = row.data | changes | {'updated_at': time.time()}
    if changes.get('room_id') is not None or changes.get('org_id') is not None:
        device_event(db, row.data['device_id'], 'relocate', {'org_id': changes.get('org_id'), 'room_id': changes.get('room_id')}, actor)
    if 'archived' in changes:
        device_event(db, row.data['device_id'], 'restore' if not changes['archived'] else 'archive',
                     {'batch_id': row.batch_id}, actor)
    return row

def rotate_secret(db, row, actor):
    secret = secrets.token_urlsafe(24)
    row.data = row.data | {'secret': secret, 'secret_rotated_at': time.time()}
    device_event(db, row.data['device_id'], 'secret_rotated', {}, actor)
    return secret

def bind_device_batch(db, row, batch_id, actor):
    from .domain import get_batch, event as domain_event
    if row.data.get('archived'):
        raise HTTPException(409, '已归档设备不能绑定批次，请先恢复')
    batch = get_batch(db, batch_id)
    if batch.source != 'device':
        raise HTTPException(409, '只能绑定device来源批次')
    if row.batch_id and row.batch_id != batch_id:
        raise HTTPException(409, '设备已绑定其他批次，请先解绑')
    if row.data.get('type') not in ('controller', 'camera'):
        raise HTTPException(409, '只有控制器或摄像头可以绑定批次')
    if row.data.get('type') == 'controller':
        others = [d for d in records(db, 'device', batch_id, 10) if d.id != row.id and d.data.get('type') == 'controller']
        if others:
            raise HTTPException(409, '首版每个批次仅绑定一个控制器，控制器负责该批次全部执行器')
    previous = row.batch_id
    row.batch_id = batch_id
    row.data = row.data | {'status': 'bound', 'bound_at': time.time(), 'bound_by': actor}
    device_event(db, row.data['device_id'], 'bind', {'batch_id': batch_id, 'previous_batch_id': previous}, actor)
    domain_event(db, batch_id, '设备绑定批次', {'device_id': row.data['device_id']}, 'manual')
    return row

def unbind_device(db, row, actor):
    previous = row.batch_id
    if not previous:
        raise HTTPException(409, '设备未绑定批次')
    row.batch_id = None
    row.data = row.data | {'status': 'registered', 'online': False, 'unbound_at': time.time()}
    device_event(db, row.data['device_id'], 'unbind', {'previous_batch_id': previous}, actor)
    return row

def device_event(db, device_code, action, detail, actor):
    return _add(db, 'device_event', None, {'device_id': device_code, 'action': action,
                'detail': detail, 'actor': actor, 'at': time.time()})

def touch_device(db, device_code):
    """Record last-seen for any authenticated device message; used by HTTP and MQTT paths."""
    row = _by_key(db, f'device:{device_code}')
    if row:
        row.data = row.data | {'online': True, 'last_seen': time.time()}
    return row

def device_diagnostics(db, row, batch=None):
    """Rule-based status judgement, not a trained prediction model."""
    now = time.time()
    last_seen = row.data.get('last_seen')
    online = bool(row.data.get('online')) and last_seen and now-last_seen <= 60
    commands = [public(r) for r in records(db, 'command', row.batch_id, 50)] if row.batch_id else []
    dispatched = [c for c in commands if c['status'] == 'dispatched']
    timed_out = [c for c in commands if c['status'] == 'timed_out']
    if not online:
        status, reason = 'offline', '超过60秒未收到设备消息'
    elif dispatched:
        status, reason = 'awaiting_ack', f"有{len(dispatched)}条待回执命令"
    elif timed_out and row.batch_id:
        status, reason = 'degraded', '近期存在超时命令；自动控制保持可用但需检查链路'
    else:
        status, reason = 'normal', '设备在线且命令反馈正常'
    return {'device': device_view(row), 'status': status, 'reason': reason, 'last_seen': last_seen,
            'batch_id': row.batch_id, 'pending_commands': dispatched, 'recent_timeouts': timed_out[:10],
            'note': '状态由在线时间与命令回执规则判定，不是预测模型'}

# ---------- users ----------

def user_view(user, db=None):
    data = {'id': user.id, 'username': user.username, 'role': user.role, 'org_id': user.org_id,
            'display_name': user.display_name, 'disabled': user.disabled}
    if db is not None and user.org_id:
        org = db.get(Record, user.org_id)
        data['org_name'] = org.data.get('name') if org and org.kind == 'org' else None
    return data

def list_users(db, user):
    rows = list(db.scalars(select(User).order_by(User.id)))
    if not is_global(user):
        rows = [u for u in rows if u.org_id == user['org_id']]
    return rows

def create_user(db, username, password, role, org_id, display_name, actor):
    if not isinstance(username, str) or not CODE_PATTERN.fullmatch(username):
        raise HTTPException(422, '用户名只能使用字母、数字、下划线或中划线，最长80位')
    if role not in ROLES:
        raise HTTPException(422, '角色须为admin/operator/viewer')
    if len(password) < 10:
        raise HTTPException(422, '口令至少10位')
    if db.scalar(select(User).where(User.username == username)):
        raise HTTPException(409, '用户名已存在')
    if role != 'admin':
        if not org_id:
            raise HTTPException(422, '非管理员账号必须指定所属组织')
        get_org(db, org_id)
    row = User(username=username, password=password_hash(password), role=role,
               org_id=None if role == 'admin' else org_id, display_name=(display_name or '').strip()[:80] or None)
    db.add(row)
    db.flush()
    return row

def update_user(db, target, body, actor):
    changes = {}
    if body.get('role'):
        if body['role'] not in ROLES:
            raise HTTPException(422, '角色无效')
        if target.role == 'admin' and body['role'] != 'admin':
            enabled = db.scalar(select(func.count()).select_from(User).where(User.role == 'admin', User.disabled == False))
            if enabled <= 1 and not target.disabled:
                raise HTTPException(409, '不能降级最后一个可用管理员')
        changes['role'] = body['role']
    if 'org_id' in body and body['org_id']:
        get_org(db, body['org_id'])
        changes['org_id'] = body['org_id']
    if body.get('display_name') is not None:
        changes['display_name'] = body['display_name'].strip()[:80] or None
    if changes.get('role') == 'admin':
        changes['org_id'] = None
    for key, value in changes.items():
        setattr(target, key, value)
    return target

def reset_password(db, target, password):
    if len(password) < 10:
        raise HTTPException(422, '口令至少10位')
    target.password = password_hash(password)
    from .db import LoginSession
    from sqlalchemy import delete as _delete
    db.execute(_delete(LoginSession).where(LoginSession.user_id == target.id))
    return {'id': target.id, 'password_reset': True}

# ---------- disease codes ----------

def ensure_disease_codes(db):
    if db.scalar(select(func.count()).select_from(Record).where(Record.kind == 'disease_code')):
        return
    for item in DISEASE_DEFAULTS:
        _add(db, 'disease_code', f"disease-code:{item['code']}", item | {'seeded': True, 'note': '交付参数类别；可维护映射，不可代表模型精度'})

def list_disease_codes(db):
    ensure_disease_codes(db)
    return records(db, 'disease_code', None, 200)

def get_disease_code(db, code):
    ensure_disease_codes(db)
    row = _by_key(db, f'disease-code:{code}')
    if not row:
        raise HTTPException(422, f'病害类别代码 {code} 未登记；请先在类别映射中维护')
    return row

def upsert_disease_code(db, code, name, risk_hint, note, actor):
    clean_code(code, '类别代码')
    if risk_hint not in ('LOW', 'MEDIUM', 'HIGH', 'PENDING'):
        raise HTTPException(422, '风险提示无效')
    row = _by_key(db, f'disease-code:{code}')
    data = {'code': code, 'name': name.strip()[:80], 'risk_hint': risk_hint, 'note': (note or '').strip()[:500],
            'updated_by': actor, 'updated_at': time.time()}
    if row:
        row.data = row.data | data
        return row
    return _add(db, 'disease_code', f'disease-code:{code}', data | {'created_at': time.time()})
