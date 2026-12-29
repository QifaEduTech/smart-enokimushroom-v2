"""Registry administration: orgs, rooms, devices, users and disease code mapping."""
import hmac
import time
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from .config import settings
from .db import Batch, Record, User, transaction, public, records
from .security import authorized, admin, operator, disable_user
from .domain import get_batch
from . import registry

router = APIRouter(prefix='/api', tags=['组织与设备管理'])

class Body(BaseModel):
    model_config = ConfigDict(extra='forbid')

class OrgInput(Body):
    code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    note: str = Field(default='', max_length=500)

class OrgEdit(Body):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=500)
    archived: bool | None = None

class RoomInput(Body):
    code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    org_id: int = Field(gt=0, strict=True)
    note: str = Field(default='', max_length=500)

class RoomEdit(Body):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=500)
    org_id: int | None = Field(default=None, gt=0, strict=True)
    archived: bool | None = None

class DeviceInput(Body):
    code: str = Field(min_length=1, max_length=80)
    name: str = Field(default='', max_length=120)
    type: str = Field(default='controller', max_length=20)
    org_id: int | None = Field(default=None, gt=0, strict=True)
    room_id: int | None = Field(default=None, gt=0, strict=True)

class DeviceEdit(Body):
    name: str | None = Field(default=None, max_length=120)
    org_id: int | None = Field(default=None, gt=0, strict=True)
    room_id: int | None = Field(default=None, gt=0, strict=True)
    archived: bool | None = None

class DeviceBind(Body):
    batch_id: int = Field(gt=0, strict=True)

class UserInput(Body):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=10, max_length=200)
    role: str = Field(default='operator', max_length=20)
    org_id: int | None = Field(default=None, gt=0, strict=True)
    display_name: str | None = Field(default=None, max_length=80)

class UserEdit(Body):
    role: str | None = Field(default=None, max_length=20)
    org_id: int | None = Field(default=None, gt=0, strict=True)
    display_name: str | None = Field(default=None, max_length=80)

class PasswordReset(Body):
    password: str = Field(min_length=10, max_length=200)

class DiseaseCodeInput(Body):
    name: str = Field(min_length=1, max_length=80)
    risk_hint: str = Field(default='PENDING', max_length=10)
    note: str = Field(default='', max_length=500)

def device_credentials(x_device_id: str | None = Header(default=None),
                       x_device_token: str | None = Header(default=None)):
    """Per-device credential check for device-facing endpoints.

    The legacy shared device_token is intentionally NOT accepted here: new
    device-facing endpoints must prove single-device identity so one leaked
    server-wide secret cannot submit data for every organization.
    """
    if not x_device_id or not x_device_token:
        raise HTTPException(401, '设备须提供X-Device-Id与X-Device-Token')
    with transaction() as db:
        row = registry.get_device(db, x_device_id)
        secret = row.data.get('secret', '')
        if not secret or not hmac.compare_digest(secret, x_device_token):
            raise HTTPException(401, '设备凭据无效')
        registry.touch_device(db, x_device_id)
        return public(row)

def _named(db, org_id, room_id):
    names = {}
    if org_id:
        org = db.get(Record, org_id)
        names['org_name'] = org.data.get('name') if org and org.kind == 'org' else None
    if room_id:
        room = db.get(Record, room_id)
        names['room_name'] = room.data.get('name') if room and room.kind == 'room' else None
    return names

def _view_device(row, db):
    data = registry.device_view(row)
    data |= _named(db, row.data.get('org_id'), row.data.get('room_id'))
    if row.batch_id:
        batch = db.get(Batch, row.batch_id)
        data['batch_code'] = batch.code if batch else None
    return data

# ---------- orgs ----------

@router.get('/orgs')
def orgs(user=Depends(authorized)):
    with transaction() as db:
        return [registry.org_view(r) | {'rooms': len(registry.list_rooms(db, user, r.id)),
                'devices': len(registry.list_devices(db, user, r.id))}
                for r in registry.list_orgs(db, user)]

@router.post('/orgs')
def create_org(body: OrgInput, user=Depends(admin)):
    with transaction() as db:
        return registry.org_view(registry.create_org(db, body.code, body.name, body.note, user['username']))

@router.patch('/orgs/{org_id}')
def edit_org(org_id: int, body: OrgEdit, user=Depends(admin)):
    with transaction() as db:
        return registry.org_view(registry.update_org(db, org_id, body.model_dump(exclude_none=True), user['username']))

# ---------- rooms ----------

@router.get('/rooms')
def rooms(org_id: int | None = None, user=Depends(authorized)):
    with transaction() as db:
        return [{'id': r.id, **registry.room_view(r)} for r in registry.list_rooms(db, user, org_id)]

@router.post('/rooms')
def create_room(body: RoomInput, user=Depends(operator)):
    with transaction() as db:
        registry.check_org_scope(db, user, body.org_id)
        row = registry.create_room(db, body.code, body.name, body.org_id, body.note, user['username'])
        return {'id': row.id, **registry.room_view(row)}

@router.patch('/rooms/{room_id}')
def edit_room(room_id: int, body: RoomEdit, user=Depends(operator)):
    with transaction() as db:
        row = registry.get_room(db, room_id, allow_archived=True)
        registry.check_room_scope(db, user, row)
        row = registry.update_room(db, room_id, body.model_dump(exclude_none=True), user['username'])
        return {'id': row.id, **registry.room_view(row)}

# ---------- devices ----------

@router.get('/devices')
def devices(org_id: int | None = None, room_id: int | None = None, include_archived: bool = False,
            user=Depends(authorized)):
    with transaction() as db:
        return [_view_device(r, db) for r in registry.list_devices(db, user, org_id, room_id, include_archived)]

@router.post('/devices')
def register_device(body: DeviceInput, user=Depends(admin)):
    with transaction() as db:
        if body.org_id:
            registry.check_org_scope(db, user, body.org_id)
        row = registry.register_device(db, body.code, body.name, body.type, body.org_id, body.room_id, user['username'])
        return registry.device_view(row) | {'secret': row.data['secret'],
            'note': '设备凭据仅登记时完整返回一次；请保存到终端配置，不要出现在投屏或Git中'}

@router.patch('/devices/{device_code}')
def edit_device(device_code: str, body: DeviceEdit, user=Depends(admin)):
    with transaction() as db:
        row = registry.get_device(db, device_code, allow_archived=True)
        return registry.device_view(registry.update_device(db, row, body.model_dump(exclude_none=True), user['username']))

@router.post('/devices/{device_code}/secret')
def rotate_device_secret(device_code: str, user=Depends(admin)):
    with transaction() as db:
        row = registry.get_device(db, device_code, allow_archived=True)
        if row.data.get('archived'):
            raise HTTPException(409, '设备已归档，请先恢复再轮换凭据')
        secret = registry.rotate_secret(db, row, user['username'])
        return {'device_id': device_code, 'secret': secret, 'rotated_at': time.time(),
                'note': '旧凭据立即失效，请同步更新终端'}

@router.post('/devices/{device_code}/bind')
def bind_device(device_code: str, body: DeviceBind, user=Depends(admin)):
    with transaction() as db:
        row = registry.get_device(db, device_code, allow_archived=True)
        if row.batch_id:
            batch = get_batch(db, row.batch_id)
            registry.check_batch_scope(db, user, batch)
        registry.check_batch_scope(db, user, get_batch(db, body.batch_id))
        row = registry.bind_device_batch(db, row, body.batch_id, user['username'])
        return registry.device_view(row)

@router.post('/devices/{device_code}/unbind')
def unbind_device(device_code: str, user=Depends(admin)):
    with transaction() as db:
        row = registry.get_device(db, device_code)
        if row.batch_id:
            registry.check_batch_scope(db, user, get_batch(db, row.batch_id))
        return registry.device_view(registry.unbind_device(db, row, user['username']))

@router.get('/devices/{device_code}/events')
def device_history(device_code: str, user=Depends(authorized)):
    with transaction() as db:
        row = registry.get_device(db, device_code, allow_archived=True)
        if not registry.is_global(user) and row.data.get('org_id') != user['org_id']:
            raise HTTPException(404, '设备不存在')
        return [public(r) for r in records(db, 'device_event', None, 500) if r.data.get('device_id') == device_code]

@router.get('/devices/{device_code}/diagnostics')
def device_diagnostics(device_code: str, user=Depends(authorized)):
    with transaction() as db:
        row = registry.get_device(db, device_code, allow_archived=True)
        if not registry.is_global(user) and row.data.get('org_id') != user['org_id']:
            raise HTTPException(404, '设备不存在')
        return registry.device_diagnostics(db, row)

# ---------- users ----------

@router.get('/users')
def users(user=Depends(admin)):
    with transaction() as db:
        return [registry.user_view(u, db) for u in registry.list_users(db, user)]

@router.post('/users')
def create_user(body: UserInput, user=Depends(admin)):
    with transaction() as db:
        if body.org_id:
            registry.check_org_scope(db, user, body.org_id)
        row = registry.create_user(db, body.username, body.password, body.role, body.org_id, body.display_name, user['username'])
        return registry.user_view(row, db)

@router.patch('/users/{user_id}')
def edit_user(user_id: int, body: UserEdit, user=Depends(admin)):
    with transaction() as db:
        target = db.get(User, user_id)
        if not target:
            raise HTTPException(404, '用户不存在')
        return registry.user_view(registry.update_user(db, target, body.model_dump(exclude_none=True), user['username']), db)

@router.post('/users/{user_id}/password')
def reset_password(user_id: int, body: PasswordReset, user=Depends(admin)):
    with transaction() as db:
        target = db.get(User, user_id)
        if not target:
            raise HTTPException(404, '用户不存在')
        return registry.reset_password(db, target, body.password)

@router.post('/users/{user_id}/disable')
def disable(user_id: int, user=Depends(admin)):
    return disable_user(user_id)

@router.post('/users/{user_id}/enable')
def enable(user_id: int, user=Depends(admin)):
    with transaction() as db:
        target = db.get(User, user_id)
        if not target:
            raise HTTPException(404, '用户不存在')
        target.disabled = False
        return {'id': user_id, 'disabled': False}

# ---------- disease code mapping ----------

@router.get('/disease-codes')
def disease_codes(user=Depends(authorized)):
    with transaction() as db:
        return [public(r) for r in registry.list_disease_codes(db)]

@router.put('/disease-codes/{code}')
def upsert_disease_code(code: str, body: DiseaseCodeInput, user=Depends(operator)):
    with transaction() as db:
        row = registry.upsert_disease_code(db, code, body.name, body.risk_hint, body.note, user['username'])
        return public(row)
