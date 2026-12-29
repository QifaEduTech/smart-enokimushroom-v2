import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from . import registry, vision
from .config import ROOT
from .db import Record, transaction, public, records
from .domain import event, get_batch
from .security import admin, authorized

router = APIRouter(prefix='/api/training', tags=['本地模型训练'])
POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='yolo-training')
PROCESSES = {}
PROCESS_LOCK = threading.Lock()
SHUTTING_DOWN = threading.Event()
ACTIVE = ('pending', 'running')


class TrainingCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    dataset_id: int = Field(gt=0, strict=True)
    mode: str = 'dry_run'
    epochs: int = Field(default=100, ge=1, le=1000, strict=True)
    batch_size: int = Field(default=4, ge=1, le=64, strict=True)
    imgsz: int = Field(default=640, ge=320, le=1280, strict=True)
    device: str = Field(default='auto', max_length=20)
    note: str = Field(default='', max_length=500)


def _dataset(db, dataset_id, user):
    row = db.get(Record, dataset_id)
    if not row or row.kind != 'annotation_dataset':
        raise HTTPException(404, '标注数据集不存在')
    registry.check_batch_scope(db, user, get_batch(db, row.batch_id))
    return row


def _job(db, job_id, user):
    row = db.get(Record, job_id)
    if not row or row.kind != 'training_job':
        raise HTTPException(404, '训练任务不存在')
    dataset = db.get(Record, row.data['dataset_id'])
    if not dataset:
        raise HTTPException(404, '训练数据集不存在')
    registry.check_batch_scope(db, user, get_batch(db, dataset.batch_id))
    return row


def environment():
    base = ROOT / 'models' / 'pretrained' / 'yolo11s.pt'
    return {'ultralytics_installed': importlib.util.find_spec('ultralytics') is not None,
            'base_model_exists': base.is_file(), 'base_model': 'models/pretrained/yolo11s.pt',
            'device_note': 'auto由Ultralytics选择；无可用GPU时可能使用CPU，真实训练前请确认资源。',
            'python': sys.executable}


def recover_interrupted():
    with transaction() as db:
        for row in records(db, 'training_job', None, 1000):
            if row.data.get('status') in ACTIVE:
                row.data = row.data | {'status': 'interrupted', 'finished_at': time.time(),
                                       'error': '服务重启，训练任务未完成；不会自动恢复或激活模型'}


def terminate_active():
    SHUTTING_DOWN.set()
    with PROCESS_LOCK:
        processes = list(PROCESSES.items())
    stopped = []
    for job_id, process in processes:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        stopped.append(job_id)
    if stopped:
        with transaction() as db:
            for row in records(db, 'training_job', None, 1000):
                if row.id in stopped and row.data.get('status') in ACTIVE:
                    row.data = row.data | {'status': 'interrupted', 'finished_at': time.time(),
                                           'error': '服务停机，训练子进程已终止；请重新提交任务'}
    return stopped


@router.get('/environment')
def training_environment(user=Depends(authorized)):
    return environment()


@router.get('/jobs')
def jobs(user=Depends(authorized)):
    with transaction() as db:
        allowed = {b.id for b in registry.scoped_batches(db, user)}
        items = []
        for row in records(db, 'training_job', None, 1000):
            dataset = db.get(Record, row.data.get('dataset_id'))
            if dataset and dataset.batch_id in allowed:
                items.append(public(row))
        return items


@router.post('/jobs')
def start(body: TrainingCreate, user=Depends(admin)):
    if body.mode not in ('dry_run', 'real'):
        raise HTTPException(422, '训练模式须为dry_run或real')
    if body.device not in ('auto', 'cpu', '0', 'cuda:0'):
        raise HTTPException(422, '设备仅支持auto/cpu/0/cuda:0')
    env = environment()
    if body.mode == 'real' and not env['ultralytics_installed']:
        raise HTTPException(503, '未安装Ultralytics，无法真实训练；可先使用dry_run验证流程')
    if body.mode == 'real' and not env['base_model_exists']:
        raise HTTPException(503, '缺少预训练权重 models/pretrained/yolo11s.pt，请先准备可信权重')
    with transaction() as db:
        dataset = _dataset(db, body.dataset_id, user)
        if any(row.data.get('status') in ACTIVE for row in records(db, 'training_job', None, 1000)):
            raise HTTPException(409, '已有训练任务正在排队或运行，请等待完成或取消')
        if not dataset.data.get('last_export_path'):
            raise HTTPException(422, '请先校验并导出YOLO数据集')
        export_path = ROOT / dataset.data['last_export_path']
        manifest_file = export_path / 'manifest.json'
        if not export_path.is_relative_to((ROOT / 'runtime' / 'annotation-exports').resolve()) or not manifest_file.is_file():
            raise HTTPException(422, '导出快照缺失或路径无效，请重新导出')
        manifest = json.loads(manifest_file.read_text('utf-8'))
        if body.mode == 'real' and any(item.get('source') == 'synthetic' for item in manifest.get('images', [])):
            raise HTTPException(422, '真实训练拒绝合成演示图；请移除非真实样本，或使用 dry-run 仅检查数据流程')
        if manifest.get('dataset_revision') != dataset.data.get('revision'):
            raise HTTPException(409, '标注已更新，请重新导出数据集后再训练')
        data = body.model_dump() | {'status': 'pending', 'progress': 0, 'created_at': time.time(),
                                    'created_by': user['username'], 'dataset_revision': manifest['dataset_revision'],
                                    'dataset_export_path': dataset.data['last_export_path'],
                                    'dataset_sha256': manifest['dataset_sha256'], 'cancel_requested': False,
                                    'simulated': body.mode == 'dry_run'}
        row = Record(kind='training_job', key=f'training_job:{uuid.uuid4().hex}',
                     batch_id=dataset.batch_id, at=time.time(), data=data)
        db.add(row)
        db.flush()
        job_id = row.id
        event(db, dataset.batch_id, '创建模型训练任务', {'job_id': job_id, 'mode': body.mode}, 'manual')
    POOL.submit(_run, job_id)
    with transaction() as db:
        return public(db.get(Record, job_id))


@router.get('/jobs/{job_id}')
def detail(job_id: int, user=Depends(authorized)):
    with transaction() as db:
        return public(_job(db, job_id, user))


@router.post('/jobs/{job_id}/cancel')
def cancel(job_id: int, user=Depends(admin)):
    with transaction() as db:
        row = _job(db, job_id, user)
        if row.data['status'] not in ACTIVE:
            raise HTTPException(409, '只有排队或运行中的任务可以取消')
        row.data = row.data | {'cancel_requested': True, 'cancel_requested_at': time.time(), 'cancel_requested_by': user['username']}
        if row.data['status'] == 'pending':
            row.data = row.data | {'status': 'cancelled', 'finished_at': time.time(), 'progress': row.data.get('progress', 0)}
        return public(row)


def _run(job_id):
    process = None
    run_dir = None
    try:
        if SHUTTING_DOWN.is_set():
            with transaction() as db:
                row = db.get(Record, job_id)
                row.data = row.data | {'status': 'interrupted', 'finished_at': time.time(),
                                       'error': '服务停机，训练任务未启动'}
            return
        with transaction() as db:
            row = db.get(Record, job_id)
            if row.data.get('cancel_requested') or row.data['status'] == 'cancelled':
                row.data = row.data | {'status': 'cancelled', 'finished_at': time.time()}
                return
            row.data = row.data | {'status': 'running', 'started_at': time.time(), 'progress': 5}
            params = row.data.copy()
            batch_id = row.batch_id
        run_dir = ROOT / 'models' / 'training-runs' / f'annotation-{job_id}-{uuid.uuid4().hex[:8]}'
        run_dir.mkdir(parents=True, exist_ok=False)
        if params['mode'] == 'dry_run':
            _dry_run(job_id, run_dir, params)
            return
        command = [sys.executable, str(ROOT / 'scripts' / 'train_annotation_model.py'),
                   '--data', str(ROOT / params['dataset_export_path'] / 'data.yaml'),
                   '--project', str(run_dir), '--name', 'yolo11s',
                   '--epochs', str(params['epochs']), '--batch', str(params['batch_size']),
                   '--imgsz', str(params['imgsz']), '--device', params['device']]
        env = os.environ.copy()
        env['YOLO_CONFIG_DIR'] = str(ROOT / 'runtime' / 'cache' / 'ultralytics')
        log_file = run_dir / 'training.log'
        with log_file.open('w', encoding='utf-8') as log:
            process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env=env)
            with PROCESS_LOCK:
                PROCESSES[job_id] = process
            with transaction() as db:
                row = db.get(Record, job_id)
                row.data = row.data | {'pid': process.pid, 'progress': 10, 'run_path': str(run_dir.relative_to(ROOT)),
                                       'log_path': str(log_file.relative_to(ROOT))}
            if SHUTTING_DOWN.is_set():
                process.terminate()
            while process.poll() is None:
                with transaction() as db:
                    row = db.get(Record, job_id)
                    if row.data.get('cancel_requested'):
                        process.terminate()
                        try:
                            process.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=5)
                        row.data = row.data | {'status': 'cancelled', 'finished_at': time.time(),
                                               'error': '用户取消训练；未登记或激活模型'}
                        return
                time.sleep(0.5)
        if process.returncode != 0:
            tail = (run_dir / 'training.log').read_text('utf-8', errors='replace')[-2000:]
            raise RuntimeError(f'训练进程退出码{process.returncode}：{tail}')
        weights = run_dir / 'yolo11s' / 'weights' / 'best.pt'
        if not weights.is_file():
            raise RuntimeError('训练结束但未生成best.pt，请查看训练日志')
        with transaction() as db:
            row = db.get(Record, job_id)
            if row.data.get('cancel_requested'):
                row.data = row.data | {'status': 'cancelled', 'finished_at': time.time(),
                                       'error': '用户在训练完成登记前取消；未登记或激活模型'}
                return
            manifest = json.loads((ROOT / row.data['dataset_export_path'] / 'manifest.json').read_text('utf-8'))
            model = vision.register_model(db, {'name': f'标注集{row.data["dataset_id"]}-任务{job_id}',
                                               'version': f'annotation-{job_id}-{int(time.time())}',
                                               'path': str(weights.relative_to(ROOT)), 'classes': manifest['classes'],
                                               'license': '基于项目标注集训练，数据许可待复核',
                                               'metrics': {'training_job_id': job_id, 'dataset_id': row.data['dataset_id'],
                                                           'dataset_sha256': row.data['dataset_sha256'],
                                                           'verified_by_app': False}})
            row.data = row.data | {'status': 'succeeded', 'progress': 100, 'finished_at': time.time(),
                                   'model_id': model.id, 'model_path': str(weights.relative_to(ROOT)),
                                   'note': '训练完成，权重已登记但未激活；需独立测试和现有模型激活流程验收。'}
            event(db, batch_id, '模型训练完成', {'job_id': job_id, 'model_id': model.id, 'mode': 'real'}, 'model')
    except Exception as exc:
        with transaction() as db:
            row = db.get(Record, job_id)
            if row and row.data.get('status') not in ('cancelled', 'succeeded', 'interrupted'):
                row.data = row.data | {'status': 'failed', 'finished_at': time.time(), 'error': str(exc)[-3000:]}
    finally:
        with PROCESS_LOCK:
            PROCESSES.pop(job_id, None)


def _dry_run(job_id, run_dir, params):
    with transaction() as db:
        row = db.get(Record, job_id)
        row.data = row.data | {'run_path': str(run_dir.relative_to(ROOT)), 'progress': 35}
    time.sleep(0.4)
    report = {'simulated': True, 'mode': 'dry_run', 'dataset_export_path': params['dataset_export_path'],
              'dataset_sha256': params['dataset_sha256'], 'epochs': params['epochs'], 'batch_size': params['batch_size'],
              'imgsz': params['imgsz'], 'device': params['device'], 'generated_at': time.time(),
              'note': '仅验证数据快照、任务状态和产物登记流程；未加载模型、未训练、未生成权重、无精度指标。'}
    (run_dir / 'dry-run-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), 'utf-8')
    with transaction() as db:
        row = db.get(Record, job_id)
        if row.data.get('cancel_requested'):
            row.data = row.data | {'status': 'cancelled', 'finished_at': time.time()}
            return
        row.data = row.data | {'status': 'succeeded', 'progress': 100, 'finished_at': time.time(),
                               'report_path': str((run_dir / 'dry-run-report.json').relative_to(ROOT)),
                               'note': report['note']}
        event(db, row.batch_id, '模型训练流程演练完成', {'job_id': job_id, 'mode': 'dry_run'}, 'manual')
