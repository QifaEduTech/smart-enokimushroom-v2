"""Telemetry history, structured control v2, disease events, cameras and statistics."""
import asyncio
import hashlib
import hmac
import logging
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import quote, urlsplit
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from .config import RUNTIME, safe_file, save_settings, settings
from .db import Batch, Record, transaction, public, records
from .security import authorized, optional_user, operator, admin
from .admin_api import device_credentials, _named
from .domain import create_command, get_batch, DEVICES
from . import camera_ingress, disease, mqtt_gateway, registry

router = APIRouter(prefix='/api', tags=['监测与病害运营'])
log = logging.getLogger(__name__)

class Body(BaseModel):
    model_config = ConfigDict(extra='forbid')

class CommandV2(Body):
    device: str = Field(min_length=1, max_length=40)
    action: str = Field(min_length=1, max_length=40)
    params: dict = Field(default_factory=dict)
    reason: str = Field(default='人工操作', min_length=1, max_length=500)

class HardwareSettings(Body):
    mqtt_enabled: bool
    mqtt_backend: str = Field(pattern='^(embedded|emqx)$')
    emqx_host: str = Field(min_length=1, max_length=253, pattern=r'^[a-zA-Z0-9.:-]+$')
    emqx_port: int = Field(ge=1, le=65535)
    emqx_username: str = Field(max_length=120)
    emqx_password: str | None = Field(default=None, max_length=256)
    emqx_tls: bool
    emqx_dashboard_url: str = Field(max_length=512)
    camera_public_origin: str = Field(max_length=512)
    camera_upload_alias: str = Field(max_length=40, pattern=r'^[a-zA-Z0-9_-]*$')


def _http_url(value, *, origin_only=False):
    value = value.strip().rstrip('/')
    if not value:
        return ''
    try:
        parsed = urlsplit(value)
        port = parsed.port
        valid = (not any(ch.isspace() for ch in value) and '\\' not in value
                 and parsed.scheme in ('http', 'https') and parsed.hostname
                 and not parsed.username and not parsed.password and '@' not in parsed.netloc
                 and not parsed.fragment and not parsed.query and (port is None or port > 0)
                 and (not origin_only or not parsed.path))
    except ValueError:
        valid = False
    if not valid:
        raise HTTPException(422, '请输入有效的 HTTP(S) 地址，不含账号、查询参数或锚点；照片服务地址不含路径')
    return value


@router.get('/hardware/settings')
def hardware_settings(user=Depends(admin)):
    cfg = settings()
    values = {key: cfg[key] for key in HardwareSettings.model_fields if key != 'emqx_password'}
    return values | {'emqx_password_configured': bool(cfg['emqx_password']), 'mqtt': mqtt_gateway.state()}


@router.put('/hardware/settings')
def set_hardware_settings(body: HardwareSettings, user=Depends(admin)):
    values = body.model_dump(exclude_none=True)
    values['emqx_dashboard_url'] = _http_url(body.emqx_dashboard_url)
    values['camera_public_origin'] = _http_url(body.camera_public_origin, origin_only=True)
    if body.mqtt_enabled and body.mqtt_backend == 'emqx' and not (
        body.emqx_username.strip() and values.get('emqx_password', settings()['emqx_password'])
    ):
        raise HTTPException(422, '启用 EMQX 时须提供平台账号和密码')
    save_settings(values)
    return hardware_settings(user)


class ReviewInput(Body):
    action: str = Field(min_length=1, max_length=20)
    note: str = Field(min_length=1, max_length=1000)
    risk_level: str | None = Field(default=None, max_length=10)

class DemoEventInput(Body):
    scenario: str = Field(default='mixed', max_length=20)
    disease_code: str = Field(default='green_mold', max_length=80)
    risk_level: str = Field(default='MEDIUM', max_length=10)
    message_id: str | None = Field(default=None, max_length=80)

class CameraInput(Body):
    code: str = Field(min_length=1, max_length=80)
    name: str = Field(default='', max_length=120)
    org_id: int | None = Field(default=None, gt=0, strict=True)
    room_id: int | None = Field(default=None, gt=0, strict=True)
    interval_s: int = Field(default=1, ge=1, le=60)

class CameraEdit(Body):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    org_id: int | None = Field(default=None, gt=0, strict=True)
    room_id: int | None = Field(default=None, gt=0, strict=True)
    interval_s: int | None = Field(default=None, ge=1, le=60)
    archived: bool | None = None

def time_bound(value, end=False):
    """Accept Unix seconds or a YYYY-MM-DD day (Asia/Shanghai)."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    try:
        day = datetime.strptime(str(value), '%Y-%m-%d').replace(tzinfo=ZoneInfo('Asia/Shanghai'))
    except ValueError:
        raise HTTPException(422, '时间参数须为Unix秒或YYYY-MM-DD')
    return day.timestamp() + (86400 if end else 0)

def stats_range(start, end):
    start = time_bound(start) or time.time()-7*86400
    end = time_bound(end, end=True) or time.time()
    if end <= start:
        raise HTTPException(422, '结束时间须晚于开始时间')
    if end-start > 92*86400:
        raise HTTPException(422, '统计范围最长92天')
    return start, end

# ---------- telemetry history ----------

@router.get('/telemetry')
def telemetry_history(batch_id: int | None = None, device_code: str | None = None, org_id: int | None = None,
                      start: str | None = None, end: str | None = None, limit: int = 500, offset: int = 0,
                      user=Depends(authorized)):
    with transaction() as db:
        window = registry.scoped_record_window(db, user, 'telemetry', batch_id, org_id,
                                               time_bound(start), time_bound(end, end=True), 2000, offset)
        items = window['items']
        if device_code:
            items = [r for r in items if r.data.get('device_code') == device_code]
        total = window['total'] if not device_code else len(items)
        return {'items': [public(r) for r in items[:max(1, min(limit, 2000))]], 'total': total,
                'note': 'captured_at为采集时间，received_at为到达时间；quality标记过期/未来数据；0值为有效读数'}

# ---------- structured control v2 ----------

@router.post('/batches/{batch_id}/commands/v2')
def command_v2(batch_id: int, body: CommandV2, user=Depends(operator)):
    if body.device not in DEVICES:
        raise HTTPException(422, '设备类型无效')
    with transaction() as db:
        batch = get_batch(db, batch_id)
        registry.check_batch_scope(db, user, batch)
        if batch.mode != 'MANUAL':
            raise HTTPException(409, '结构化控制须在手动模式下执行')
        return public(create_command(db, batch, body.device, body.action, body.params, 'manual',
                                     f'{body.reason[:200]}：{user["username"]}'))

# ---------- disease events ----------

@router.get('/disease-events')
def disease_events(batch_id: int | None = None, org_id: int | None = None, disease_code: str | None = None,
                   risk_level: str | None = None, status: str | None = None, source: str | None = None,
                   start: str | None = None, end: str | None = None, limit: int = 100, offset: int = 0,
                   user=Depends(authorized)):
    with transaction() as db:
        return disease.list_events(db, user, batch_id, org_id, disease_code, risk_level,
                                   status, source, time_bound(start), time_bound(end, end=True), limit, offset)

@router.get('/disease-events/{event_id}/image')
def disease_image(event_id: int, user=Depends(authorized)):
    with transaction() as db:
        row = db.get(Record, event_id)
        if not row or row.kind != 'disease':
            raise HTTPException(404, '病害记录不存在')
        registry.check_batch_scope(db, user, get_batch(db, row.batch_id))
        path = safe_file(row.data['image_path'])
    if not path.is_file():
        raise HTTPException(404, '图像文件缺失')
    return FileResponse(path)

@router.post('/disease-events/{event_id}/review')
def review_disease_event(event_id: int, body: ReviewInput, user=Depends(operator)):
    with transaction() as db:
        row = db.get(Record, event_id)
        if not row or row.kind != 'disease':
            raise HTTPException(404, '病害记录不存在')
        registry.check_batch_scope(db, user, get_batch(db, row.batch_id))
        return disease.review_disease(db, event_id, body.action, body.note, body.risk_level, user['username'])

@router.post('/batches/{batch_id}/disease-events')
async def upload_disease_event(batch_id: int, file: UploadFile = File(...), message_id: str = Form(...),
                               disease_code: str = Form(...), detection_time: str | None = Form(default=None),
                               risk_level: str = Form(default='PENDING'), risk_source: str = Form(default='terminal'),
                               source: str = Form(default='demo'), device_code: str | None = Form(default=None),
                               boxes: str | None = Form(default=None), user=Depends(operator)):
    path = disease.save_image(await file.read(10*1024*1024+1), file.filename)
    with transaction() as db:
        batch = get_batch(db, batch_id)
        registry.check_batch_scope(db, user, batch)
        message_id = message_id.strip()
        if not 4 <= len(message_id) <= 80:
            raise HTTPException(422, 'message_id须为4~80字符')
        return disease.save_event(db, batch, path, message_id, disease_code.strip(),
                                  disease.parse_detection_time(detection_time), risk_level.strip(), risk_source.strip(),
                                  source.strip(), device_code.strip() if device_code else None, boxes, user['username'])

@router.post('/devices/{device_code}/disease-events')
async def device_disease_event(device_code: str, file: UploadFile = File(...), message_id: str = Form(...),
                               disease_code: str = Form(...), detection_time: str | None = Form(default=None),
                               risk_level: str = Form(default='PENDING'), risk_source: str = Form(default='terminal'),
                               boxes: str | None = Form(default=None), device=Depends(device_credentials)):
    """Terminal push with per-device credentials; the device can only submit into its own bound batch."""
    if device['device_id'] != device_code:
        raise HTTPException(403, '凭据与路径设备不一致')
    with transaction() as db:
        row = registry.get_device(db, device_code)
        batch = db.get(Batch, row.batch_id) if row.batch_id else None
        if not batch or batch.archived:
            raise HTTPException(409, '设备未绑定有效批次或批次已归档')
        path = disease.save_image(await file.read(10*1024*1024+1), file.filename)
        return disease.save_event(db, batch, path, message_id.strip(), disease_code.strip(),
                                  disease.parse_detection_time(detection_time), risk_level.strip(),
                                  risk_source.strip(), 'device', device_code, boxes, None)

@router.post('/batches/{batch_id}/disease-demo')
async def generate_demo_event(batch_id: int, body: DemoEventInput, user=Depends(operator)):
    """Demo closed loop without weights: synthetic scene → event → alarm → review."""
    with transaction() as db:
        batch = get_batch(db, batch_id)
        registry.check_batch_scope(db, user, batch)
        path, boxes = disease.demo_scene(body.scenario)
        message_id = body.message_id or f'demo-{uuid.uuid4().hex[:12]}'
        result = disease.save_event(db, batch, path, message_id, body.disease_code, time.time(),
                                    body.risk_level, 'terminal', 'demo', None, boxes, user['username'])
        return result | {'demo': True, 'note': '合成演示图像与结果，不代表模型识别效果'}

# ---------- cameras (registry devices of type camera; HTTP snapshot push) ----------

@router.get('/cameras')
def cameras(request: Request, include_archived: bool = False, user=Depends(authorized)):
    cfg = settings()
    origin = cfg['camera_public_origin'] or str(request.base_url).rstrip('/')
    alias = cfg['camera_upload_alias']
    with transaction() as db:
        items = []
        for row in registry.list_devices(db, user, include_archived=include_archived):
            if row.data.get('type') != 'camera':
                continue
            camera = row.data.get('camera', {})
            code = quote(row.data['device_id'], safe='')
            path = f'/api/camera-ingress/{alias}/{code}' if alias else f'/api/cameras/{code}/frame'
            items.append(registry.device_view(row) | _named(db, row.data.get('org_id'), row.data.get('room_id'))
                         | {'camera': camera | {'upload_url': origin + path}})
        return items

@router.get('/cameras/receiver')
def camera_receiver(request: Request, user=Depends(authorized)):
    """接收端状态：区分“平台没在听”和“设备没推图”，并给出摄像头侧该填的推送地址。"""
    info = camera_ingress.status()
    if info.get('listening'):
        host = urlsplit(settings()['camera_public_origin'] or str(request.base_url)).hostname or '127.0.0.1'
        info['push_url'] = f'http://{host}:{info["port"]}/snapshot'
    else:
        info['push_url'] = ''
    return info

@router.patch('/cameras/{code}')
def edit_camera(code: str, body: CameraEdit, user=Depends(admin)):
    with transaction() as db:
        row = registry.get_device(db, code, allow_archived=True)
        if row.data.get('type') != 'camera':
            raise HTTPException(404, '摄像头不存在')
        if body.org_id:
            registry.check_org_scope(db, user, body.org_id)
        changes = body.model_dump(exclude_none=True)
        interval = changes.pop('interval_s', None)
        if interval is not None:
            row.data = row.data | {'camera': (row.data.get('camera') or {}) | {'interval_s': interval}}
        if changes.get('archived') is False:
            changes['online'] = False
        if changes:
            registry.update_device(db, row, changes, user['username'])
        return registry.device_view(row) | _named(db, row.data.get('org_id'), row.data.get('room_id'))

@router.post('/cameras')
def register_camera(body: CameraInput, user=Depends(admin)):
    with transaction() as db:
        if body.org_id:
            registry.check_org_scope(db, user, body.org_id)
        row = registry.register_device(db, body.code, body.name or body.code, 'camera', body.org_id, body.room_id, user['username'])
        row.data = row.data | {'camera': {'protocol': 'http_push', 'interval_s': body.interval_s, 'latest': None,
                              'note': '协议为HTTP快照推送；MJPEG预览经签名票据提供'}}
        return registry.device_view(row) | {'secret': row.data['secret']}

def ingest_camera_frame(code, content, *, filename='snapshot.jpg', message_id=None, disease_code=None,
                        detection_time=None, risk_level='PENDING', risk_source='terminal', boxes=None,
                        register=False):
    """Store one pushed snapshot (+optional disease result), shared by the API route and the LAN receiver.

    register=True lets an unknown code file itself: the P4 firmware cannot carry credentials, so the
    platform-side receiver trusts the camera LAN it listens on. The HTTP route never self-files.
    """
    code = registry.clean_code(code, '摄像头编号')
    with transaction() as db:
        row = registry.find_device(db, code)
        if row and row.data.get('archived'):
            raise HTTPException(404, '摄像头已归档，恢复后才能接收推送')
        if row and row.data.get('type') != 'camera':
            raise HTTPException(404, '摄像头不存在')
        if not row:
            if not register:
                raise HTTPException(404, '摄像头不存在')
            row = registry.register_device(db, code, code, 'camera', None, None, 'lan-ingress')
        camera = row.data.get('camera') or {'protocol': 'http_push', 'interval_s': 1,
                                            'note': '局域网自动建档：由平台 500 接收端首次收到推送时创建'}
        path = disease.save_image(content, filename)
        result = {'camera': code, 'captured_at': time.time(), 'path': disease.relative(path)}
        discard = camera.get('previous_snapshot')
        latest = camera.get('latest') or {}
        row.data = row.data | {'camera': camera | {
            'latest': {'path': result['path'], 'at': result['captured_at'], 'by': code, 'snapshot_only': not disease_code},
            'previous_snapshot': latest.get('path') if latest.get('snapshot_only') else None,
        }}
        registry.touch_device(db, code)
        if disease_code:
            batch = db.get(Batch, row.batch_id) if row.batch_id else None
            if not batch:
                raise HTTPException(409, '摄像头未绑定批次，无法生成病害事件；请先绑定device来源批次')
            event_row = disease.save_event(db, batch, path, (message_id or f'cam-{uuid.uuid4().hex[:12]}').strip(),
                                           disease_code.strip(), disease.parse_detection_time(detection_time),
                                           risk_level.strip(), risk_source.strip(), 'device', code, boxes, None)
            result['disease_event'] = event_row
        result['auto_registered'] = row.data.get('registered_by') == 'lan-ingress'
    if discard:
        try:
            safe_file(discard).unlink(missing_ok=True)
        except (OSError, ValueError):
            log.warning('摄像头旧快照清理失败 (%s)', code)
    return result

@router.post('/camera-ingress/{alias}/{code}')
@router.post('/cameras/{code}/frame')
async def camera_frame(code: str, request: Request, file: UploadFile | None = File(default=None), message_id: str | None = Form(default=None),
                       disease_code: str | None = Form(default=None), detection_time: str | None = Form(default=None),
                       risk_level: str = Form(default='PENDING'), risk_source: str = Form(default='terminal'),
                       boxes: str | None = Form(default=None),
                       x_device_id: str | None = Header(default=None),
                       x_device_token: str | None = Header(default=None),
                       user=Depends(optional_user)):
    """Push a snapshot; optionally attach a disease result so access→alarm→review works without weights."""
    alias = request.path_params.get('alias')
    if alias is not None and alias != settings()['camera_upload_alias']:
        raise HTTPException(404, '照片接收路径未启用')
    _authenticate_camera(code, x_device_id, x_device_token, user)
    limit = 10 * 1024 * 1024
    if file is not None:
        content = await file.read(limit + 1)
        filename = file.filename
    elif request.headers.get('content-type', '').split(';', 1)[0].strip().lower() == 'image/jpeg':
        content = bytearray()
        async for chunk in request.stream():
            if len(content) + len(chunk) > limit:
                raise HTTPException(413, '图片最大10MB')
            content.extend(chunk)
        if not content.startswith(b'\xff\xd8'):
            raise HTTPException(422, '请求体不是 JPEG 图片')
        filename = 'snapshot.jpg'
    else:
        raise HTTPException(415, '请发送 image/jpeg 或 multipart 文件字段 file')
    return ingest_camera_frame(code, bytes(content), filename=filename, message_id=message_id,
                               disease_code=disease_code, detection_time=detection_time,
                               risk_level=risk_level, risk_source=risk_source, boxes=boxes)

def _authenticate_camera(code, x_device_id, x_device_token, user):
    """Either the camera's own per-device credentials or an operator session."""
    if not (x_device_id or x_device_token or (user and user['role'] in ('admin', 'operator'))):
        raise HTTPException(401, '需要设备凭据或操作员登录')
    with transaction() as db:
        row = registry.get_device(db, code)
        if row.data.get('type') != 'camera':
            raise HTTPException(404, '摄像头不存在')
        if x_device_id or x_device_token:
            secret = row.data.get('secret', '')
            if x_device_id != code or not secret or not x_device_token or not hmac.compare_digest(secret, x_device_token):
                raise HTTPException(401, '设备凭据无效')
            return
        registry.check_org_scope(db, user, row.data.get('org_id'))

def _active_camera(db, code):
    """Resolve a live (non-archived) camera or raise the shared 404."""
    row = registry.get_device(db, code)
    if row.data.get('type') != 'camera':
        raise HTTPException(404, '摄像头不存在')
    return row

@router.get('/cameras/{code}/preview')
def camera_preview(code: str, user=Depends(authorized)):
    with transaction() as db:
        row = _active_camera(db, code)
        registry.check_org_scope(db, user, row.data.get('org_id'))
        latest = (row.data.get('camera') or {}).get('latest')
        if not latest:
            raise HTTPException(404, '暂无快照')
        path = safe_file(latest['path'])
        if not path.is_file():
            raise HTTPException(404, '快照文件缺失')
        return FileResponse(path)

CAMERA_STREAM_SECONDS = 1800
CAMERA_FRAME_POLL_S = 0.3

@router.get('/cameras/{code}/stream-ticket')
def camera_stream_ticket(code: str, user=Depends(authorized)):
    with transaction() as db:
        row = _active_camera(db, code)
        registry.check_org_scope(db, user, row.data.get('org_id'))
    expiry = int(time.time())+CAMERA_STREAM_SECONDS
    ticket = hmac.new(settings()['storage_secret'].encode(), f'camera-stream:{code}:{expiry}'.encode(), hashlib.sha256).hexdigest()
    return {'url': f'/api/cameras/{code}/stream?ticket={ticket}&expires={expiry}', 'expires_in': CAMERA_STREAM_SECONDS,
            'note': f'签名票据供<img>/MJPEG播放器使用，{CAMERA_STREAM_SECONDS}秒内有效'}

@router.get('/cameras/{code}/stream')
def camera_stream(code: str, ticket: str, expires: int):
    expected = hmac.new(settings()['storage_secret'].encode(), f'camera-stream:{code}:{expires}'.encode(), hashlib.sha256).hexdigest()
    if expires < time.time() or not hmac.compare_digest(expected, ticket):
        raise HTTPException(401, '流媒体票据无效或已过期')
    with transaction() as db:
        _active_camera(db, code)

    async def frames():
        deadline = time.time()+CAMERA_STREAM_SECONDS
        pushed_at = None
        while time.time() < deadline:
            try:
                with transaction() as db:
                    latest = (registry.get_device(db, code).data.get('camera') or {}).get('latest')
            except HTTPException:
                break  # 摄像头已归档或删除：正常收尾，播放器按断流重连
            # 只推送新快照，重复帧不占用带宽；轮询间隔决定首帧延迟上限。
            if latest and latest.get('at') != pushed_at:
                pushed_at = latest['at']
                path = safe_file(latest['path'])
                try:
                    data = path.read_bytes()
                except FileNotFoundError:
                    data = None
                if data is not None:
                    media_type = b'image/png' if path.suffix.lower() == '.png' else b'image/jpeg'
                    yield (b'--frame\r\nContent-Type: ' + media_type + b'\r\nContent-Length: ' +
                           str(len(data)).encode() + b'\r\n\r\n' + data + b'\r\n')
            await asyncio.sleep(CAMERA_FRAME_POLL_S)
    return StreamingResponse(frames(), media_type='multipart/x-mixed-replace; boundary=frame')

# ---------- statistics (DB facts only; demo sources separated) ----------

@router.get('/stats/environment')
def stats_environment(start: str | None = None, end: str | None = None, org_id: int | None = None,
                      batch_id: int | None = None, device_code: str | None = None, user=Depends(authorized)):
    lo, hi = stats_range(start, end)
    with transaction() as db:
        window = registry.scoped_record_window(db, user, 'telemetry', batch_id, org_id, lo, hi, 20000, 0)
        days = {}
        total = 0
        for row in window['items']:
            if row.data.get('quality') != 'VALID':
                continue
            if device_code and row.data.get('device_code') != device_code:
                continue
            day = datetime.fromtimestamp(row.at, ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d')
            bucket = days.setdefault(day, {k: [] for k in ('temperature', 'humidity', 'co2', 'lux')})
            for key in bucket:
                value = row.data.get(key)
                if isinstance(value, (int, float)):
                    bucket[key].append(value)
            total += 1
        series = [{'date': day, **{k: ({'min': min(v), 'max': max(v), 'avg': round(sum(v)/len(v), 2), 'count': len(v)}
                    if v else {'min': None, 'max': None, 'avg': None, 'count': 0}) for k, v in bucket.items()}}
                  for day, bucket in sorted(days.items())]
        return {'days': series, 'valid_samples': total, 'scanned': window['total'],
                'note': '仅统计VALID质量样本；模拟/回放/设备来源混合统计时以记录来源为准'}

@router.get('/stats/disease')
def stats_disease(start: str | None = None, end: str | None = None, org_id: int | None = None,
                  batch_id: int | None = None, user=Depends(authorized)):
    lo, hi = stats_range(start, end)
    with transaction() as db:
        events = disease.list_events(db, user, batch_id, org_id, None, None, None, None, lo, hi, 500, 0)
        items = events['items']
        by_code, by_risk, by_status, by_source = {}, {}, {}, {}
        for item in items:
            by_code[item['disease_name']] = by_code.get(item['disease_name'], 0)+1
            by_risk[item['risk_level']] = by_risk.get(item['risk_level'], 0)+1
            by_status[item['alarm_status']] = by_status.get(item['alarm_status'], 0)+1
            by_source[item['source']] = by_source.get(item['source'], 0)+1
        return {'total': events['total'], 'by_disease': by_code, 'by_risk': by_risk, 'by_status': by_status,
                'by_source': by_source, 'demo_count': by_source.get('demo', 0), 'recent': items[:20],
                'note': '演示(demo)与真实来源分开计数；风险等级为提供方标注'}

@router.get('/stats/devices')
def stats_devices(start: str | None = None, end: str | None = None, org_id: int | None = None,
                  user=Depends(authorized)):
    lo, hi = stats_range(start, end)
    with transaction() as db:
        window = registry.scoped_record_window(db, user, 'command', None, org_id, lo, hi, 20000, 0)
        per_device = {}
        for row in window['items']:
            entry = per_device.setdefault(row.data['device'], {'command_count': 0, 'succeeded': 0, 'failed': 0,
                'timed_out': 0, 'cancelled': 0, 'software_link_seconds': [], 'runtime_known': False})
            entry['command_count'] += 1
            status = row.data.get('status')
            if status in entry and isinstance(entry[status], int) and status != 'software_link_seconds':
                entry[status] += 1
            if status == 'succeeded' and row.data.get('finished_at'):
                entry['software_link_seconds'].append(round(row.data['finished_at']-row.at, 2))
        devices_online = 0
        devices_total = 0
        for row in registry.list_devices(db, user, org_id):
            devices_total += 1
            devices_online += 1 if registry.device_view(row)['online'] else 0
        result = []
        for name, entry in per_device.items():
            durations = entry.pop('software_link_seconds')
            entry['avg_software_link_seconds'] = round(sum(durations)/len(durations), 2) if durations else None
            entry['runtime'] = 'unknown' if not durations else 'software_link_only'
            result.append({'device': name, **entry})
        return {'devices': sorted(result, key=lambda x: -x['command_count']), 'devices_total': devices_total,
                'devices_online': devices_online,
                'note': '指令次数来自命令记录；运行时长仅在设备回执反馈时可得，无反馈显示未知；software_link_seconds为软件链路时长，不是硬件实际运行时长'}

@router.get('/stats/growth')
def stats_growth(start: str | None = None, end: str | None = None, org_id: int | None = None,
                 user=Depends(authorized)):
    lo, hi = stats_range(start, end)
    with transaction() as db:
        window = registry.scoped_record_window(db, user, 'growth', None, org_id, lo, hi, 20000, 0)
        by_stage = {}
        for row in window['items']:
            stage = row.data.get('stage', '未知')
            entry = by_stage.setdefault(stage, {'records': 0, 'measured': 0, 'latest_height_mm': None})
            entry['records'] += 1
            if row.data.get('height_mm') is not None:
                entry['measured'] += 1
                entry['latest_height_mm'] = row.data['height_mm']
        batches = registry.scoped_batches(db, user)
        return {'total_records': window['total'], 'by_stage': by_stage,
                'batches': [{'id': b.id, 'code': b.code, 'name': b.name, 'stage': b.stage, 'archived': b.archived}
                            for b in batches[:50]],
                'note': '生长数据为人工记录；按已记录数据计算变化，不做成熟度或采收预测'}

@router.get('/stats/summary')
def stats_summary(user=Depends(authorized)):
    """One-call summary for the big screen; all numbers from recorded facts."""
    with transaction() as db:
        batches = registry.scoped_batches(db, user)
        active = [b for b in batches if not b.archived]
        devices_list = registry.list_devices(db, user)
        online = [d for d in devices_list if registry.device_view(d)['online']]
        alarms = [a for a in records(db, 'alarm', None, 3000) if a.data.get('status') in ('open', 'acknowledged')]
        events = disease.list_events(db, user, None, None, None, None, None, None,
                                     time.time()-86400, None, 500, 0)
        latest_by_batch = []
        for batch in active[:8]:
            rows = records(db, 'telemetry', batch.id, 1)
            if rows:
                latest_by_batch.append({'batch': batch.code, 'batch_id': batch.id, 'room': batch.room,
                                        'reading': {k: rows[0].data.get(k) for k in ('temperature', 'humidity', 'co2', 'lux')},
                                        'quality': rows[0].data.get('quality'), 'at': rows[0].at})
        return {'batches': {'active': len(active), 'total': len(batches)},
                'devices': {'online': len(online), 'total': len(devices_list)},
                'alarms_open': len(alarms),
                'disease_today': {'total': events['total'], 'demo': events['items'] and sum(1 for e in events['items'] if e['source'] == 'demo')},
                'latest': latest_by_batch,
                'time': time.time(), 'note': '大屏数据来自业务记录；演示来源单独标记'}
