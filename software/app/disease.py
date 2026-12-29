"""Disease event ingestion: terminal/model/demo results with images, dedup and review hooks.

Risk level always carries its provider (risk_source). Confidence is never converted
into a risk level, and demo results stay marked so statistics can separate them.
"""
import io
import json
import math
import time
import uuid
from zoneinfo import ZoneInfo
from datetime import datetime
from PIL import Image
from fastapi import HTTPException
from .db import Record, public, records
from .domain import add, alarm, event, DISEASE_RISK, RISK_SOURCES, DISEASE_SOURCES
from . import registry
from .config import RUNTIME

def save_image(content, filename):
    if len(content) > 10*1024*1024:
        raise HTTPException(413, '图片最大10MB')
    try:
        image = Image.open(io.BytesIO(content))
        if image.format not in ('JPEG', 'PNG', 'WEBP') or image.width*image.height > 16000000:
            raise ValueError('仅PNG/JPEG/WEBP且不超过1600万像素')
        image.load()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(422, f'图片无效：{e}') from e
    folder = RUNTIME/'uploads'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/f'{uuid.uuid4().hex}.png'
    image.convert('RGB').save(path)
    return path

def parse_boxes(raw):
    """Normalized YOLO-style boxes [x1,y1,x2,y2] in 0~1; optional metadata from terminals."""
    if raw in (None, ''):
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raise HTTPException(422, 'boxes须为JSON数组')
    if not isinstance(raw, list) or len(raw) > 50:
        raise HTTPException(422, 'boxes须为数组且不超过50项')
    result = []
    for index, box in enumerate(raw):
        if not isinstance(box, dict):
            raise HTTPException(422, f'第{index+1}个框格式无效')
        coords = box.get('bbox')
        if not isinstance(coords, list) or len(coords) != 4:
            raise HTTPException(422, f'第{index+1}个框bbox须为[x1,y1,x2,y2]')
        try:
            x1, y1, x2, y2 = [float(v) for v in coords]
        except (TypeError, ValueError):
            raise HTTPException(422, f'第{index+1}个框坐标须为数值')
        if not all(math.isfinite(v) and 0 <= v <= 1 for v in (x1, y1, x2, y2)) or x2 <= x1 or y2 <= y1:
            raise HTTPException(422, f'第{index+1}个框坐标须为0~1且x2>x1、y2>y1')
        entry = {'bbox': [round(v, 4) for v in (x1, y1, x2, y2)], 'x': round(x1, 4), 'y': round(y1, 4),
                 'width': round(x2-x1, 4), 'height': round(y2-y1, 4)}
        if box.get('label'):
            entry['label'] = str(box['label'])[:80]
        confidence = box.get('confidence')
        if confidence is not None:
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                raise HTTPException(422, f'第{index+1}个框置信度须为0~1')
            entry['confidence'] = round(float(confidence), 4)
        result.append(entry)
    return result

def parse_detection_time(value):
    now = time.time()
    if value in (None, ''):
        return now
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    try:
        text = str(value).replace('T', ' ')
        for pattern in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d'):
            try:
                return datetime.strptime(text[:19], pattern).replace(tzinfo=ZoneInfo('Asia/Shanghai')).timestamp()
            except ValueError:
                continue
        raise ValueError
    except ValueError:
        raise HTTPException(422, '检测时间格式无效；使用Unix秒或YYYY-MM-DD[ HH:MM:SS]')

def save_event(db, batch, image_path, message_id, disease_code, detection_time, risk_level,
               risk_source, source, device_code=None, boxes=None, actor=None):
    """Deduplicated disease event; the linked alarm reuses the VISION review state machine."""
    mapping = registry.get_disease_code(db, disease_code)
    if risk_level not in DISEASE_RISK:
        raise HTTPException(422, '风险等级须为LOW/MEDIUM/HIGH/PENDING')
    if risk_source not in RISK_SOURCES:
        raise HTTPException(422, '风险来源须为terminal/model/manual')
    if source not in DISEASE_SOURCES:
        raise HTTPException(422, '结果来源须为demo/device/model/manual')
    if source == 'device' and not device_code:
        raise HTTPException(422, '设备来源结果必须带设备编号')
    if isinstance(detection_time, bool) or detection_time > time.time()+60 or detection_time < time.time()-86400*365:
        raise HTTPException(422, '检测时间超出允许范围')
    key = f'disease:{batch.id}:{message_id}'
    from sqlalchemy import select as _select
    old = db.scalar(_select(Record).where(Record.key == key))
    if old:
        return public(old) | {'deduplicated': True, 'media_url': f'/api/disease-events/{old.id}/image'}
    boxes = parse_boxes(boxes) if boxes else []
    data = {'message_id': message_id, 'disease_code': disease_code, 'disease_name': mapping.data['name'],
            'detection_time': detection_time, 'received_at': time.time(), 'risk_level': risk_level,
            'risk_source': risk_source, 'source': source, 'device_code': device_code, 'boxes': boxes,
            'image_path': relative(image_path),
            'review_status': 'pending', 'review_note': '', 'reviewer': '', 'actor': actor,
            'note': '识别结果为线索；风险等级由提供方标注，未经训练模型不能确认病害'}
    row = add(db, 'disease', data, batch.id, key=key)
    alarm(db, batch.id, f'VISION:{row.id}', f"病害事件：{data['disease_name']}（{risk_level}，来源{source}）", source)
    event(db, batch.id, '病害结果接入', {'disease_id': row.id, 'disease_code': disease_code,
          'risk_level': risk_level, 'risk_source': risk_source, 'source': source, 'device_code': device_code}, source)
    return public(row) | {'media_url': f'/api/disease-events/{row.id}/image', 'deduplicated': False}

def relative(path):
    from .config import ROOT
    try:
        return str(path.resolve().relative_to(ROOT)).replace('\\', '/')
    except ValueError:
        raise HTTPException(422, '图像路径越界')

def review_disease(db, disease_id, action, note, risk_level, actor):
    """Route disease review through the shared alarm state machine (operator + basis preserved)."""
    from .domain import review
    row = db.get(Record, disease_id)
    if not row or row.kind != 'disease':
        raise HTTPException(404, '病害记录不存在')
    alarm_row = next((a for a in records(db, 'alarm', row.batch_id) if a.data['type'] == f'VISION:{row.id}'), None)
    if not alarm_row:
        raise HTTPException(409, '病害事件缺少关联告警')
    review(db, alarm_row, action, note, risk_level, actor)
    return public(db.get(Record, disease_id))

def list_events(db, user, batch_id=None, org_id=None, disease_code=None, risk_level=None,
                status=None, source=None, start=None, end=None, limit=100, offset=0):
    """Combined filter for disease events; status comes from the linked alarm lifecycle."""
    window = registry.scoped_record_window(db, user, 'disease', batch_id, org_id, start, end, 5000, 0)
    alarms = {a.data['type']: public(a) for a in records(db, 'alarm', None, 3000) if a.data['type'].startswith('VISION:')}
    result = []
    for row in window['items']:
        data = public(row) | {'media_url': f'/api/disease-events/{row.id}/image'}
        linked = alarms.get(f'VISION:{row.id}')
        data['alarm_id'] = linked['id'] if linked else None
        data['alarm_status'] = linked['status'] if linked else 'unknown'
        if disease_code and row.data.get('disease_code') != disease_code:
            continue
        if risk_level and row.data.get('risk_level') != risk_level:
            continue
        if source and row.data.get('source') != source:
            continue
        if status and data['alarm_status'] != status:
            continue
        result.append(data)
    total = len(result)
    limit = max(1, min(limit, 500))
    return {'items': result[offset:offset+limit], 'total': total}

# ---------- demo scene (no weights needed; always marked demo) ----------

def demo_scene(scenario='mold'):
    """Generate a synthetic enoki image with painted disease regions and YOLO-style boxes.

    The output is clearly synthetic demo material for pipeline rehearsal, not real
    agronomic imagery, and never counts as model accuracy evidence.
    """
    from PIL import ImageDraw, ImageFilter
    width, height = 960, 720
    image = Image.new('RGB', (width, height), (168, 152, 126))
    draw = ImageDraw.Draw(image)
    for y in range(0, height, 6):
        draw.line([(0, y), (width, y)], fill=(168+((y//6) % 3)*4, 152, 126))
    import random
    rng = random.Random(20261121)
    for _ in range(64):  # synthetic enoki stalks
        base_x = rng.uniform(60, width-60)
        base_y = height-rng.uniform(10, 60)
        top_x = base_x+rng.uniform(-40, 40)
        top_y = rng.uniform(60, height*0.35)
        shade = rng.randint(222, 244)
        draw.line([(base_x, base_y), (top_x, top_y)], fill=(shade, shade-6, shade-18), width=rng.randint(4, 9))
        cap = rng.randint(28, 44)
        draw.ellipse([top_x-cap/2, top_y-cap*0.7, top_x+cap/2, top_y+cap*0.55],
                     fill=(240, 226, 180), outline=(196, 178, 130))
    boxes = []
    regions = []
    if scenario in ('mold', 'mixed'):
        regions.append(('green_mold', '绿霉菌', (70, 430, 300, 640), (62, 132, 70), 0.93))
    if scenario in ('spot', 'mixed'):
        regions.append(('black_spot', '黑斑病', (560, 180, 850, 470), (28, 26, 24), 0.91))
    if scenario in ('pest', 'mixed'):
        regions.append(('pest', '虫害区域', (360, 480, 620, 690), (170, 108, 40), 0.88))
    if not regions:
        regions.append(('green_mold', '绿霉菌', (70, 430, 300, 640), (62, 132, 70), 0.93))
    for index, (code, label, (x1, y1, x2, y2), color, confidence) in enumerate(regions):
        patch = Image.new('RGB', (x2-x1, y2-y1), color)
        mask = Image.new('L', patch.size, 0)
        mdraw = ImageDraw.Draw(mask)
        for _ in range(160):
            cx = rng.uniform(0, patch.size[0]); cy = rng.uniform(0, patch.size[1])
            r = rng.uniform(4, 26)
            mdraw.ellipse([cx-r, cy-r, cx+r, cy+r], fill=rng.randint(120, 230))
        patch.putalpha(mask)
        image.paste(patch, (x1, y1), patch)
        for _ in range(70):
            cx = rng.uniform(x1, x2); cy = rng.uniform(y1, y2); r = rng.uniform(3, 14)
            draw.ellipse([cx-r, cy-r, cx+r, cy+r], fill=color)
        if code == 'pest':
            for _ in range(26):
                cx = rng.uniform(x1+10, x2-10); cy = rng.uniform(y1+10, y2-10)
                draw.ellipse([cx-3, cy-2, cx+3, cy+2], fill=(96, 62, 20))
        boxes.append({'label': label, 'class_id': index, 'confidence': confidence,
                      'bbox': [round(x1/width, 4), round(y1/height, 4), round(x2/width, 4), round(y2/height, 4)],
                      'x': round(x1/width, 4), 'y': round(y1/height, 4),
                      'width': round((x2-x1)/width, 4), 'height': round((y2-y1)/height, 4)})
    image = image.filter(ImageFilter.GaussianBlur(0.6))
    folder = RUNTIME/'uploads'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/f'demo-{uuid.uuid4().hex}.png'
    image.save(path)
    return path, boxes
