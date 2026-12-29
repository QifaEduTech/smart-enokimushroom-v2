"""Permission-scoped snapshots and saved runs for environmental batch analysis."""
import math
import time

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import batch_analysis as analysis, hdfs_snapshot, ledger, registry
from .analysis_handoff import scoped_handoff
from .db import Batch, Record, transaction
from .domain import add, get_batch
from .environment_evidence import sample_digest, sample_row
from .security import authorized, operator

router = APIRouter(prefix='/api/batches/{batch_id}/analysis', tags=['batch analysis'])


class SnapshotInput(BaseModel):
    source: Literal['device', 'simulated', 'replay', 'demo_fixture', 'ai_history']
    start: int | None = Field(default=None, ge=0, le=253402300799)
    end: int | None = Field(default=None, ge=0, le=253402300799)
    device_code: str | None = Field(default=None, max_length=80)
    window_minutes: int = Field(default=15, ge=1, le=1440)
    expected_interval: int | None = Field(default=None, ge=1, le=86400)
    min_samples: int = Field(default=2, ge=1, le=5000)
    min_windows: int = Field(default=10, ge=2, le=analysis.MAX_WINDOWS)
    min_matches: int = Field(default=3, ge=1, le=analysis.MAX_WINDOWS)
    thresholds: dict[str, float] | None = None
    terminal: bool = False
    handoff_id: int | None = Field(default=None, gt=0)
    evidence_id: str | None = Field(default=None, pattern=r'^E[1-9][0-9]*$', max_length=16)


class RunInput(BaseModel):
    snapshot_id: int = Field(gt=0)
    expected_digest: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')


def checked_batch(db, batch_id, user):
    batch = get_batch(db, batch_id)
    registry.check_batch_scope(db, user, batch)
    return batch


def scoped_item(db, batch_id, item_id, kind):
    item = db.get(Record, item_id)
    if not item or item.batch_id != batch_id or item.kind != kind:
        raise HTTPException(404, '分析记录不存在')
    return item


def snapshot_settings(body, start, end):
    width = body.window_minutes * 60
    if start is None or end is None or end <= start:
        raise HTTPException(422, '请选择有效的开始和结束时间')
    if (end - start + width - 1) // width > analysis.MAX_WINDOWS:
        raise HTTPException(422, f'窗口最多 {analysis.MAX_WINDOWS} 个，请缩短范围或增大窗口')
    if body.min_matches > body.min_windows:
        raise HTTPException(422, '最少共同出现次数不能大于最少有效窗口数')
    thresholds = body.thresholds if body.thresholds is not None else analysis.DEFAULT_THRESHOLDS
    if thresholds.keys() != analysis.BOUNDS.keys() or any(
        not minimum <= thresholds[field] <= maximum for field, (minimum, maximum) in analysis.BOUNDS.items()
    ):
        raise HTTPException(422, '请填写四项量程内的分析阈值')
    return {'start': start, 'end': end, 'window_seconds': width, 'expected_interval': body.expected_interval,
            'min_samples': body.min_samples, 'min_windows': body.min_windows, 'min_matches': body.min_matches,
            'thresholds': thresholds}


def read_evidence_samples(db, batch_id, handoff_id, evidence_id):
    handoff = scoped_handoff(db, batch_id, handoff_id)
    history = next((entry for entry in handoff.data['evidence']
                    if entry['kind'] == 'history' and entry['evidence_id'] == evidence_id), None)
    if not history:
        raise HTTPException(422, '请选择该交接中的历史环境证据')
    turn = scoped_item(db, batch_id, handoff.data['turn_id'], 'chat_turn')
    item = next((entry for entry in turn.data['evidence']
                 if entry['tool'] == 'read_environment' and entry['id'] == evidence_id), None)
    membership = item.get('input_scope') if item else None
    if not membership or membership['digest'] != history.get('input_digest'):
        raise HTTPException(409, '这条历史证据缺少可复核的原始明细，请重新提问并交接')
    ids = membership['record_ids']
    if not ids:
        raise HTTPException(422, '这条历史证据没有采样记录')
    selected = list(db.scalars(select(Record).where(Record.batch_id == batch_id, Record.kind == 'telemetry',
                                                     Record.id.in_(ids)).order_by(Record.id)))
    rows = [sample_row(row) for row in selected]
    if [row.id for row in selected] != ids or sample_digest(rows) != membership['digest']:
        raise HTTPException(409, '原始记录已变更或缺失，请重新查询并交接')
    sources = {row['source'] for row in rows}
    devices = {row['device_code'] or '' for row in rows}
    if len(devices) != 1 or len(sources) != 1 or not sources <= {'device', 'simulated', 'replay'}:
        raise HTTPException(422, '该历史证据需来自单一设备与单一来源，请重新选择合适的批次或时间范围')
    evidence = {**history, 'turn_id': turn.id}
    return evidence, devices.pop() or None, sources.pop(), rows


@router.post('/demo-history')
def prepare_demo_history(batch_id: int, user=Depends(operator)):
    with transaction() as db:
        batch = db.scalar(select(Batch).where(Batch.id == batch_id).with_for_update())
        if batch is None:
            raise HTTPException(404, '批次不存在')
        registry.check_batch_scope(db, user, batch)
        if batch.archived:
            raise HTTPException(409, '请使用未归档的演示批次')
        key = f'analysis-demo-history:{batch.id}'
        now = int(time.time())
        previous = ledger.by_key(db, key)
        if previous:
            if previous.data['start'] < now - 86400:
                raise HTTPException(409, '该批次的教学历史已超出最近 24 小时，请使用新的演示批次')
            return previous.data
        telemetry = [Record.batch_id == batch.id, Record.kind == 'telemetry']
        source = Record.data['source'].as_string()
        non_demo = db.scalar(select(Record.id).where(*telemetry, (source != 'simulated') | source.is_(None)).limit(1))
        latest = db.scalar(select(Record).where(*telemetry, source == 'simulated').order_by(Record.at.desc()).limit(1))
        if non_demo is not None or (batch.source != 'simulated' and (batch.source != 'device' or latest is None)):
            raise HTTPException(409, '请使用模拟批次，或已收到模拟控制器上报的专用演示批次')
        device = latest.data.get('device_code') if latest else None
        width = 600
        start = (now // width - 122) * width
        _, _, fixture = analysis.demonstration_snapshot(start=start, width=width)
        for index, sample in enumerate(sorted(fixture, key=lambda item: item['captured_at'])):
            metrics = {field: sample[field] for field in analysis.METRICS}
            # Historical examples are stored without invoking live rules. Keep invalid teaching
            # readings numeric so existing telemetry consumers can display them safely.
            quality = 'VALID'
            if sample['key'] in {'demo-range', 'demo-format'}:
                quality = 'INVALID'
                metrics = {'temperature': 23, 'humidity': 75, 'co2': 750, 'lux': 350}
            payload = metrics | {'source': 'simulated', 'quality': quality, 'device_code': device,
                                 'message_id': f'analysis-history-{sample["message_id"]}',
                                 'captured_at': sample['captured_at'], 'received_at': now}
            add(db, 'telemetry', payload, batch.id, key=f'{key}:{index}', at=sample['captured_at'])
        prepared = {'start': start, 'end': start + 121 * width, 'count': len(fixture),
                    'window_minutes': width // 60, 'device_code': device}
        add(db, 'analysis_demo_history', prepared, batch.id, key=key)
        return prepared


@router.post('/snapshots')
def create_snapshot(batch_id: int, body: SnapshotInput, user=Depends(operator)):
    terminal = body.terminal
    with transaction() as db:
        batch = checked_batch(db, batch_id, user)
        source = body.source
        evidence = None
        if source == 'ai_history':
            if not body.handoff_id or not body.evidence_id:
                raise HTTPException(422, '请选择 AI 交接和历史证据编号')
            evidence, device, source, rows = read_evidence_samples(db, batch.id, body.handoff_id, body.evidence_id)
            width = body.window_minutes * 60
            start, end = math.floor(evidence['start_time'] / width) * width, math.ceil(evidence['end_time'])
        elif body.handoff_id or body.evidence_id:
            raise HTTPException(422, '带 AI 交接的分析请使用历史证据作为输入')
        elif source == 'demo_fixture':
            start, end, rows = analysis.demonstration_snapshot()
            body = SnapshotInput(source='demo_fixture')
            device = 'DEMO-ENV'
        else:
            start, end = body.start, body.end
            snapshot_settings(body, start, end)
            scope = [Record.batch_id == batch.id, Record.kind == 'telemetry', Record.at >= start, Record.at < end,
                     Record.data['source'].as_string() == source]
            if body.device_code:
                scope.append(Record.data['device_code'].as_string() == body.device_code)
            selected = list(db.scalars(select(Record).where(*scope).order_by(Record.id).limit(analysis.MAX_ROWS + 1)))
            if len(selected) > analysis.MAX_ROWS:
                raise HTTPException(422, f'样本超过 {analysis.MAX_ROWS} 条，请缩短时间范围')
            if not selected:
                raise HTTPException(422, '此范围内没有采样')
            devices = {row.data.get('device_code') or '' for row in selected}
            if len(devices) > 1:
                raise HTTPException(422, '范围内有多个设备，请指定设备编号')
            device = devices.pop() or None
            rows = [sample_row(row) for row in selected]
        settings = snapshot_settings(body, start, end)
        data = {'batch_code': batch.code, 'source': source, 'device_code': device, 'settings': settings,
                'last_record_id': rows[-1].get('record_id'), 'handoff_id': body.handoff_id, 'rows': rows}
        if evidence:
            data['history_evidence'] = evidence
        if not terminal:
            record = add(db, 'analysis_snapshot', data, batch_id)
            return {'id': record.id, 'batch_id': batch_id, **data}
    try:
        if reference := hdfs_snapshot.export_snapshot(batch_id, rows):
            data['hdfs'] = reference
    except hdfs_snapshot.HdfsError as error:
        raise HTTPException(503, str(error)) from error
    with transaction() as db:
        checked_batch(db, batch_id, user)
        record = add(db, 'analysis_snapshot', data, batch_id)
        return {'id': record.id, 'batch_id': batch_id, **data}


@router.get('/snapshots/{snapshot_id}')
def get_snapshot(batch_id: int, snapshot_id: int, user=Depends(operator)):
    with transaction() as db:
        checked_batch(db, batch_id, user)
        snapshot = scoped_item(db, batch_id, snapshot_id, 'analysis_snapshot')
        return {'id': snapshot.id, 'batch_id': batch_id, **snapshot.data}


@router.post('/runs')
def create_run(batch_id: int, body: RunInput, user=Depends(operator)):
    with transaction() as db:
        checked_batch(db, batch_id, user)
        snapshot = scoped_item(db, batch_id, body.snapshot_id, 'analysis_snapshot')
        snapshot_data = snapshot.data
    evidence = snapshot_data.get('history_evidence')
    if evidence and sample_digest(snapshot_data['rows']) != evidence['input_digest']:
        raise HTTPException(409, '快照原始明细摘要不一致，本次未保存')
    result = analysis.analyze(snapshot_data['rows'], snapshot_data['settings'])
    digest = analysis.result_digest(result)
    if body.expected_digest is not None and digest != body.expected_digest:
        raise HTTPException(409, '现场脚本与系统的计算结果不同，本次未保存')
    with transaction() as db:
        checked_batch(db, batch_id, user)
        scope = {key: value for key, value in snapshot_data.items() if key != 'rows'}
        run = add(db, 'batch_analysis', {'snapshot_id': body.snapshot_id, 'digest': digest, 'scope': scope,
                                         'result': result,
                                         'terminal_verified': body.expected_digest is not None}, batch_id)
        return run_detail(run)


def run_detail(run):
    return {'id': run.id, 'batch_id': run.batch_id, 'created_at': datetime.fromtimestamp(run.at, timezone.utc).isoformat(),
            **run.data}


@router.get('/runs')
def list_runs(batch_id: int, user=Depends(authorized)):
    with transaction() as db:
        checked_batch(db, batch_id, user)
        rows = db.scalars(select(Record).where(Record.kind == 'batch_analysis', Record.batch_id == batch_id)
                          .order_by(Record.id.desc()).limit(30))
        return [{'id': row.id, 'at': row.at, 'source': row.data['scope']['source'],
                 'snapshot_id': row.data['snapshot_id'],
                 'terminal_verified': row.data.get('terminal_verified', False),
                 'assistant_handoff': row.data.get('assistant_handoff', False),
                 'counts': row.data['result']['counts']} for row in rows]


@router.post('/runs/{run_id}/assistant-handoff')
def handoff_to_assistant(batch_id: int, run_id: int, user=Depends(operator)):
    with transaction() as db:
        checked_batch(db, batch_id, user)
        run = scoped_item(db, batch_id, run_id, 'batch_analysis')
        run.data = run.data | {'assistant_handoff': True}
        return {'id': run.id, 'batch_id': batch_id}


@router.get('/runs/{run_id}')
def get_run(batch_id: int, run_id: int, user=Depends(authorized)):
    with transaction() as db:
        checked_batch(db, batch_id, user)
        return run_detail(scoped_item(db, batch_id, run_id, 'batch_analysis'))


@router.get('/runs/{run_id}/samples')
def get_samples(batch_id: int, run_id: int, window_start: int | None = None, user=Depends(authorized)):
    with transaction() as db:
        checked_batch(db, batch_id, user)
        run = scoped_item(db, batch_id, run_id, 'batch_analysis')
        snapshot = scoped_item(db, batch_id, run.data['snapshot_id'], 'analysis_snapshot')
        result = run.data['result']
        if window_start is None:
            reasons = {row['key']: row['reason'] for row in result['rejected']}
        else:
            window = next((row for row in result['windows'] if row['start'] == window_start), None)
            if window is None:
                raise HTTPException(404, '时间窗口不存在')
            reasons = dict.fromkeys(window['sample_keys'], None)
        return [{'reason': reasons[row['key']], **row} for row in snapshot.data['rows'] if row['key'] in reasons]
