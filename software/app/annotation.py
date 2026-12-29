import hashlib
import io
import json
import math
import re
from pathlib import Path
import shutil
import time
import uuid
import zipfile

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from . import registry, vision
from .config import ROOT, RUNTIME, safe_file
from .db import Record, transaction, public, records
from .domain import get_batch, event
from .security import authorized, operator

router = APIRouter(prefix='/api/annotation', tags=['AI 数据工坊'])
CLASSES = [
    {'id': 0, 'code': 'green_mold', 'name': '绿霉菌', 'rule': '按可见绿色霉斑区域框选，不框整瓶。'},
    {'id': 1, 'code': 'cap_rot', 'name': '菌盖腐烂', 'rule': '按菌盖变色、软腐或明显病斑区域框选。'},
    {'id': 2, 'code': 'enoki', 'name': '整丛白玉菇', 'rule': '一个菌丛一个框，含可见菌盖和菌柄，不含菌瓶。'},
    {'id': 3, 'code': 'black_spot', 'name': '黑斑病', 'rule': '按可见黑色或褐色病斑区域框选，不框背景。'},
    {'id': 4, 'code': 'pest', 'name': '虫害区域', 'rule': '按可见虫害或虫体活动区域框选，保留原图供复核。'},
]
CLASS_NAMES = [item['code'] for item in CLASSES]
SPLITS = ('train', 'val', 'test')
EXPORT_ROOT = RUNTIME / 'annotation-exports'


class Body(BaseModel):
    model_config = ConfigDict(extra='forbid')


class DatasetCreate(Body):
    batch_id: int = Field(gt=0, strict=True)
    name: str = Field(min_length=1, max_length=120)
    note: str = Field(default='', max_length=500)


class Box(BaseModel):
    model_config = ConfigDict(extra='forbid')
    class_id: int = Field(ge=0, lt=len(CLASSES), strict=True)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)

    @field_validator('x', 'y', 'width', 'height')
    @classmethod
    def finite(cls, value):
        if not math.isfinite(value):
            raise ValueError('坐标必须是有限数值')
        return value

    def validate(self):
        values = (self.x, self.y, self.width, self.height)
        if not all(math.isfinite(v) for v in values):
            raise HTTPException(422, '标注框坐标必须是有限数值')
        if self.width < 0.002 or self.height < 0.002:
            raise HTTPException(422, '标注框过小，请重新框选目标')
        if self.x - self.width / 2 < -1e-6 or self.y - self.height / 2 < -1e-6:
            raise HTTPException(422, '标注框超出图片左边界或上边界')
        if self.x + self.width / 2 > 1 + 1e-6 or self.y + self.height / 2 > 1 + 1e-6:
            raise HTTPException(422, '标注框超出图片右边界或下边界')
        return self.model_dump()



class AnnotationSave(Body):
    boxes: list[Box] = Field(max_length=500)
    split: str = 'train'
    review_status: str = 'draft'
    note: str = Field(default='', max_length=500)
    expected_revision: int = Field(gt=0, strict=True)

    @field_validator('split')
    @classmethod
    def valid_split(cls, value):
        if value not in SPLITS:
            raise ValueError('分区须为train/val/test')
        return value

    @field_validator('review_status')
    @classmethod
    def valid_review(cls, value):
        if value not in ('draft', 'reviewed'):
            raise ValueError('复核状态须为draft/reviewed')
        return value


class DemoCreate(Body):
    count: int = Field(default=3, ge=3, le=5, strict=True)


class ImportExisting(Body):
    record_ids: list[int] = Field(min_length=1, max_length=100)


def _dataset(db, dataset_id, user):
    row = db.get(Record, dataset_id)
    if not row or row.kind != 'annotation_dataset':
        raise HTTPException(404, '标注数据集不存在')
    registry.check_batch_scope(db, user, get_batch(db, row.batch_id))
    return row


def _images(db, dataset_id):
    return [r for r in records(db, 'annotation_image', None, 10000)
            if r.data.get('dataset_id') == dataset_id]


def _image(db, image_id, user):
    row = db.get(Record, image_id)
    if not row or row.kind != 'annotation_image':
        raise HTTPException(404, '标注图片不存在')
    _dataset(db, row.data['dataset_id'], user)
    return row


def _stats(images):
    counts = {split: {'images': 0, 'boxes': 0, 'classes': {name: 0 for name in CLASS_NAMES}} for split in SPLITS}
    sources = {}
    reviewed = 0
    for row in images:
        data = row.data
        split = data['split']
        source = data.get('source', 'unknown')
        sources[source] = sources.get(source, 0) + 1
        counts[split]['images'] += 1
        counts[split]['boxes'] += len(data.get('boxes', []))
        reviewed += data.get('review_status') == 'reviewed'
        for box in data.get('boxes', []):
            name = CLASS_NAMES[box['class_id']]
            counts[split]['classes'][name] += 1
    synthetic = sources.get('synthetic', 0)
    return {'total_images': len(images), 'reviewed_images': reviewed,
            'pending_images': len(images) - reviewed, 'sources': sources,
            'real_images': len(images) - synthetic, 'synthetic_images': synthetic,
            'splits': counts}


def _view(row, images=None):
    data = public(row)
    data['stats'] = _stats(images if images is not None else [])
    return data


def _display_filename(value):
    name = Path(str(value or 'image.jpg')).name.split('?', 1)[0]
    name = re.sub(r'[^\w.\-\u4e00-\u9fff]', '_', name).strip('._')
    if not name or len(name) > 80:
        name = f'image-{uuid.uuid4().hex[:12]}{Path(name).suffix.lower()}'
    return name


def _add_image(db, dataset, path, *, filename, split='train', boxes=None, source='upload', source_record_id=None):
    path = path.resolve()
    if not path.is_relative_to((RUNTIME / 'uploads').resolve()) or not path.is_file():
        raise HTTPException(422, '图片路径不在允许目录或文件不存在')
    try:
        with Image.open(path) as image:
            image.load()
            width, height = image.size
    except Exception as exc:
        raise HTTPException(422, f'图片无法解码：{exc}') from exc
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    data = {'dataset_id': dataset.id, 'filename': _display_filename(filename), 'path': str(path.relative_to(ROOT)),
            'width': width, 'height': height, 'sha256': digest, 'split': split,
            'boxes': boxes or [], 'review_status': 'draft', 'source': source,
            'source_record_id': source_record_id, 'created_at': time.time(), 'revision': 1,
            'note': ''}
    row = Record(kind='annotation_image', key=f'annotation_image:{uuid.uuid4().hex}',
                 batch_id=dataset.batch_id, at=time.time(), data=data)
    db.add(row)
    db.flush()
    return row


@router.get('/classes')
def classes(user=Depends(authorized)):
    return {'classes': CLASSES, 'format': 'YOLO',
            'rules': ['框边界贴住目标，不框背景', '遮挡超过七成不标', '每行：类别 中心x 中心y 宽 高', '坐标归一化到0~1'],
            'note': '标注规则来自逐字稿；真实病害标签仍需人工复核。'}


@router.get('/datasets')
def datasets(user=Depends(authorized)):
    with transaction() as db:
        allowed = {b.id for b in registry.scoped_batches(db, user)}
        rows = [r for r in records(db, 'annotation_dataset', None, 1000) if r.batch_id in allowed]
        return [_view(r, _images(db, r.id)) for r in rows]


@router.post('/datasets')
def create_dataset(body: DatasetCreate, user=Depends(operator)):
    with transaction() as db:
        batch = get_batch(db, body.batch_id)
        registry.check_batch_scope(db, user, batch)
        count = len(records(db, 'annotation_dataset', batch.id, 1000))
        if count >= 100:
            raise HTTPException(409, '单批次最多100个标注数据集')
        data = {'name': body.name.strip(), 'note': body.note.strip(), 'classes': CLASS_NAMES,
                'revision': 1, 'export_version': 0, 'created_by': user['username'], 'created_at': time.time()}
        row = Record(kind='annotation_dataset', key=f'annotation_dataset:{uuid.uuid4().hex}',
                     batch_id=batch.id, at=time.time(), data=data)
        db.add(row)
        db.flush()
        event(db, batch.id, '创建标注数据集', {'dataset_id': row.id, 'name': body.name}, 'manual')
        return _view(row, [])


@router.get('/datasets/{dataset_id}')
def dataset_detail(dataset_id: int, user=Depends(authorized)):
    with transaction() as db:
        row = _dataset(db, dataset_id, user)
        images = _images(db, dataset_id)
        return _view(row, images) | {'images': [public(image) for image in images]}


@router.post('/datasets/{dataset_id}/images')
async def upload_images(dataset_id: int, files: list[UploadFile] = File(...), user=Depends(operator)):
    if not 1 <= len(files) <= 10:
        raise HTTPException(422, '一次上传1至10张图片')
    with transaction() as db:
        dataset = _dataset(db, dataset_id, user)
        if len(_images(db, dataset_id)) + len(files) > 200:
            raise HTTPException(413, '单数据集最多200张图片')
    created = []
    for upload in files:
        content = await upload.read(10 * 1024 * 1024 + 1)
        path = vision.save_image(content, upload.filename or 'image.png')
        with transaction() as db:
            dataset = _dataset(db, dataset_id, user)
            created.append(public(_add_image(db, dataset, path, filename=upload.filename or path.name)))
    return {'items': created}


@router.post('/datasets/{dataset_id}/import-existing')
def import_existing(dataset_id: int, body: ImportExisting, user=Depends(operator)):
    created = []
    with transaction() as db:
        dataset = _dataset(db, dataset_id, user)
        for record_id in body.record_ids:
            source = db.get(Record, record_id)
            if not source or source.kind not in ('inference', 'disease') or source.batch_id != dataset.batch_id:
                raise HTTPException(422, '只能导入当前批次的识别或病害图片记录')
            relative = source.data.get('image_path') or source.data.get('path')
            if not relative:
                raise HTTPException(422, '源记录没有可导入图片')
            path = safe_file(relative)
            created.append(public(_add_image(db, dataset, path, filename=path.name,
                                              source=source.kind, source_record_id=source.id)))
    return {'items': created}


@router.post('/datasets/{dataset_id}/demo-images')
def demo_images(dataset_id: int, body: DemoCreate, user=Depends(operator)):
    with transaction() as db:
        dataset = _dataset(db, dataset_id, user)
        if len(_images(db, dataset_id)) + body.count > 200:
            raise HTTPException(413, '单数据集最多200张图片')
        created = []
        for index in range(body.count):
            path, boxes = _demo_image(index)
            created.append(public(_add_image(db, dataset, path, filename=f'synthetic-{index + 1}.png',
                                              split=SPLITS[index % 3], boxes=boxes, source='synthetic')))
        return {'items': created, 'note': '已生成带初标的合成演示图；不代表真实病害或识别效果。'}


def _demo_image(index):
    width, height = 960, 720
    image = Image.new('RGB', (width, height), (164, 149, 125))
    draw = ImageDraw.Draw(image)
    for x in range(80, 900, 95):
        draw.line((x, 680, x + (index - 2) * 8, 160), fill=(232, 226, 198), width=8)
        draw.ellipse((x - 30, 125, x + 30, 175), fill=(240, 226, 180), outline=(190, 172, 125), width=2)
    disease = index % 3
    rect = (90 + index * 17, 430, 300 + index * 17, 625) if disease != 1 else (540, 150, 790, 360)
    color = (62, 132, 70) if disease != 1 else (188, 152, 55)
    draw.rectangle(rect, fill=color)
    boxes = [Box(class_id=2, x=0.5, y=0.46, width=0.78, height=0.76).validate(),
             Box(class_id=disease, x=(rect[0] + rect[2]) / (2 * width),
                 y=(rect[1] + rect[3]) / (2 * height), width=(rect[2] - rect[0]) / width,
                 height=(rect[3] - rect[1]) / height).validate()]
    path = RUNTIME / 'uploads' / f'annotation-demo-{uuid.uuid4().hex}.png'
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return path, boxes


@router.put('/annotation-images/{image_id}')
def save_annotations(image_id: int, body: AnnotationSave, user=Depends(operator)):
    boxes = [box.validate() for box in body.boxes]
    if body.review_status == 'reviewed' and not boxes:
        raise HTTPException(422, '复核通过的图片至少需要一个标注框；空标签不能进入训练集')
    with transaction() as db:
        image = _image(db, image_id, user)
        if image.data.get('revision', 1) != body.expected_revision:
            raise HTTPException(409, '该图片已被其他操作更新，请刷新后重新标注')
        dataset = _dataset(db, image.data['dataset_id'], user)
        changes = {'boxes': boxes, 'split': body.split, 'review_status': body.review_status,
                   'note': body.note.strip(), 'revision': image.data.get('revision', 1) + 1,
                   'updated_at': time.time(), 'updated_by': user['username']}
        image.data = image.data | changes
        dataset.data = dataset.data | {'revision': dataset.data.get('revision', 1) + 1}
        review = Record(kind='annotation_review', key=f'annotation_review:{uuid.uuid4().hex}',
                        batch_id=dataset.batch_id, at=time.time(),
                        data={'dataset_id': dataset.id, 'image_id': image.id, 'actor': user['username'],
                              'review_status': body.review_status, 'box_count': len(boxes),
                              'split': body.split, 'note': body.note.strip(), 'image_revision': image.data['revision']})
        db.add(review)
        return public(image)


@router.get('/annotation-images/{image_id}/file')
def image_file(image_id: int, user=Depends(authorized)):
    with transaction() as db:
        image = _image(db, image_id, user)
        path = safe_file(image.data['path'])
    if not path.is_file():
        raise HTTPException(404, '图片文件缺失')
    return FileResponse(path)


@router.post('/datasets/{dataset_id}/validate')
def validate_dataset(dataset_id: int, user=Depends(authorized)):
    with transaction() as db:
        dataset = _dataset(db, dataset_id, user)
        images = _images(db, dataset_id)
        errors = []
        hashes = {}
        for image in images:
            data = image.data
            split = data['split']
            digest = data['sha256']
            if digest in hashes and hashes[digest] != split:
                errors.append(f'{data["filename"]}与其他分区图片完全重复')
            hashes[digest] = split
            if not data.get('boxes'):
                errors.append(f'{split}/{data["filename"]}为空标签')
            if data.get('review_status') != 'reviewed':
                errors.append(f'{split}/{data["filename"]}尚未复核')
            if not safe_file(data['path']).is_file():
                errors.append(f'{split}/{data["filename"]}图片文件缺失')
            for index, box in enumerate(data.get('boxes', []), 1):
                try:
                    Box(**box).validate()
                except HTTPException as exc:
                    errors.append(f'{data["filename"]}第{index}框：{exc.detail}')
        stats = _stats(images)
        for split in SPLITS:
            if not stats['splits'][split]['images']:
                errors.append(f'{split}分区没有图片')
        report = {'valid': not errors, 'errors': errors[:200], 'stats': stats,
                  'classes': CLASS_NAMES, 'dataset_revision': dataset.data.get('revision', 1),
                  'note': '自动校验格式、范围、空标签、复核状态和跨分区完全重复；近重复与标注质量仍需人工复核。'}
        audit = Record(kind='annotation_review', key=f'annotation_review:{uuid.uuid4().hex}',
                       batch_id=dataset.batch_id, at=time.time(),
                       data={'dataset_id': dataset.id, 'actor': user['username'], 'action': 'validate',
                             'valid': report['valid'], 'errors': report['errors']})
        db.add(audit)
        return report


@router.post('/datasets/{dataset_id}/export')
def export_dataset(dataset_id: int, user=Depends(operator)):
    with transaction() as db:
        dataset = _dataset(db, dataset_id, user)
        report = validate_dataset(dataset_id, user)
        if not report['valid']:
            raise HTTPException(422, {'message': '数据集校验未通过', 'validation': report})
        images = _images(db, dataset_id)
        version = dataset.data.get('export_version', 0) + 1
        target = EXPORT_ROOT / f'dataset-{dataset.id}-v{version}-{uuid.uuid4().hex[:8]}'
        target.mkdir(parents=True, exist_ok=False)
        manifest = {'dataset_id': dataset.id, 'dataset_name': dataset.data['name'], 'version': version,
                    'dataset_revision': dataset.data['revision'], 'classes': CLASS_NAMES,
                    'created_at': time.time(), 'created_by': user['username'], 'images': []}
        try:
            for split in SPLITS:
                (target / split / 'images').mkdir(parents=True)
                (target / split / 'labels').mkdir(parents=True)
            for image in images:
                data = image.data
                source = safe_file(data['path'])
                filename = f'{image.id:06d}{source.suffix.lower()}'
                destination = target / data['split'] / 'images' / filename
                shutil.copy2(source, destination)
                label = target / data['split'] / 'labels' / f'{image.id:06d}.txt'
                lines = [f'{box["class_id"]} {box["x"]:.6f} {box["y"]:.6f} {box["width"]:.6f} {box["height"]:.6f}'
                         for box in data['boxes']]
                label.write_text('\n'.join(lines) + '\n', encoding='utf-8')
                manifest['images'].append({'image_id': image.id, 'split': data['split'], 'image': filename,
                                           'label': label.name, 'sha256': data['sha256'],
                                           'source': data.get('source'), 'review_status': data['review_status']})
            (target / 'classes.txt').write_text('\n'.join(CLASS_NAMES) + '\n', encoding='utf-8')
            (target / 'data.yaml').write_text(
                f'train: train/images\nval: val/images\ntest: test/images\n'
                f'nc: {len(CLASS_NAMES)}\nnames: {json.dumps(CLASS_NAMES, ensure_ascii=False)}\n', encoding='utf-8')
            manifest['dataset_sha256'] = hashlib.sha256(
                ''.join(item['sha256'] for item in manifest['images']).encode()).hexdigest()
            (target / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
            archive = target.with_suffix('.zip')
            with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
                for file in sorted(target.rglob('*')):
                    if file.is_file():
                        bundle.write(file, file.relative_to(target))
            dataset.data = dataset.data | {'export_version': version, 'last_export_path': str(target.relative_to(ROOT)),
                                           'last_export_dataset_revision': dataset.data['revision'],
                                           'last_export_sha256': manifest['dataset_sha256'], 'last_export_at': time.time()}
            result = {'dataset_id': dataset.id, 'version': version, 'path': str(target.relative_to(ROOT)),
                      'data_yaml': str((target / 'data.yaml').relative_to(ROOT)),
                      'archive_path': str(archive.relative_to(ROOT)), 'sha256': manifest['dataset_sha256'],
                      'stats': report['stats'], 'classes_file': str((target / 'classes.txt').relative_to(ROOT))}
            event(db, dataset.batch_id, '导出 YOLO 标注集', result, 'manual')
            return result
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise


@router.get('/datasets/{dataset_id}/exports/{version}/download')
def download_export(dataset_id: int, version: int, user=Depends(authorized)):
    with transaction() as db:
        dataset = _dataset(db, dataset_id, user)
        if dataset.data.get('export_version') != version:
            raise HTTPException(404, '导出版本不存在')
        archive = ROOT / (dataset.data['last_export_path'] + '.zip')
    if not archive.is_file():
        raise HTTPException(404, '导出压缩包缺失')
    return FileResponse(archive, filename=f'annotation-dataset-{dataset.id}-v{version}.zip', media_type='application/zip')
