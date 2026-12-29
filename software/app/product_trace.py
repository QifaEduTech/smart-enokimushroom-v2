"""Production records, package commitments and consumer verification."""
import io
import re
import secrets
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import qrcode
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, Response
from jinja2 import Environment, select_autoescape
from pydantic import BaseModel, Field, FiniteFloat
from sqlalchemy import select

from . import ledger, registry, report_chain
from .analysis_handoff import scoped_handoff
from .db import Record, transaction
from .domain import add, get_batch
from .environment_evidence import sample_digest, sample_row
from .security import authorized, operator

router = APIRouter(tags=['package traceability'])
CHAIN = 'trace_block'
SOURCE_KINDS = ('telemetry', 'growth', 'trace_harvest', 'trace_inspection')
MAX_MEMBERS = 50000


class RequestId(BaseModel):
    request_id: str = Field(pattern=r'^[A-Za-z0-9_-]{8,64}$')


class HarvestInput(RequestId):
    weight_kg: FiniteFloat = Field(gt=0, le=100000)
    note: str = Field(default='', max_length=400)


class InspectionInput(RequestId):
    passed: bool
    note: str = Field(default='', max_length=400)


class PackageInput(RequestId):
    product: str = Field(min_length=1, max_length=80)
    mock: bool
    analysis_id: int | None = Field(default=None, gt=0)
    command_id: int | None = Field(default=None, gt=0)
    transaction_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')


def checked_batch(db, batch_id, user):
    batch = get_batch(db, batch_id)
    registry.check_batch_scope(db, user, batch)
    return batch


def trace_row(row):
    return {'id': row.id, 'at': row.at, 'kind': row.kind, **row.data}


def fingerprint(row):
    return ledger.digest(ledger.encoded([row.id, row.kind, row.batch_id, row.at, row.data]))


def sources(db, batch_id, cutoff=None):
    query = select(Record).where(Record.batch_id == batch_id, Record.kind.in_(SOURCE_KINDS)).order_by(Record.id)
    if cutoff is not None:
        query = query.where(Record.id <= cutoff)
    return list(db.scalars(query.limit(MAX_MEMBERS + 1)))


def package_digest(data, members):
    return ledger.digest(ledger.encoded({'label': data['label'], 'scope': data['scope'], 'links': data['links'],
                                         'members': [fingerprint(row) for row in members]}))


def verified_chain(db, batch_id):
    rows, valid = ledger.inspect_chain(db, batch_id, CHAIN)
    if not valid:
        raise HTTPException(409, '包装事件链校验失败')
    return rows


def existing_request(db, batch_id, kind, fields, body, user):
    key = f'trace-request:{batch_id}:{body.request_id}'
    row = ledger.by_key(db, key)
    if row and (row.kind != kind or row.data['request'] != fields or row.data['actor'] != user['id']):
        raise HTTPException(409, '该请求编号已用于其他登记')
    return key, row


def record(db, batch_id, kind, body, user):
    fields = body.model_dump(exclude={'request_id'})
    if kind == 'trace_package':
        fields['product'] = fields['product'].strip()
        if not fields['product']:
            raise HTTPException(422, '请输入产品名称')
    key, row = existing_request(db, batch_id, kind, fields, body, user)
    if row:
        return row
    blocks = verified_chain(db, batch_id)
    data = {'request': fields, 'actor': user['id']}
    if kind != 'trace_package':
        row = add(db, kind, data, batch_id, key=key)
        db.refresh(row)
        ledger.append(db, batch_id, CHAIN, blocks, kind, str(row.id), fingerprint(row))
        return row
    batch = get_batch(db, batch_id)
    members = sources(db, batch_id)
    if len(members) > MAX_MEMBERS:
        raise HTTPException(422, '批次记录超过单包核验上限')
    counts = Counter(row.kind for row in members)
    newest_inspection = next((row for row in reversed(members) if row.kind == 'trace_inspection'), None)
    if not counts['trace_harvest'] or not newest_inspection or not newest_inspection.data['request']['passed']:
        raise HTTPException(422, '发布前需要采收记录和最新的合格质检')
    signed = {row.data['header']['reference']: row.data['header']['commitment'] for row in blocks
              if row.data['header']['event'] in ('trace_harvest', 'trace_inspection')}
    if signed != {str(row.id): fingerprint(row) for row in members if row.kind in ('trace_harvest', 'trace_inspection')}:
        raise HTTPException(409, '采收或质检原始记录与登记凭证不一致')
    links = checked_links(db, batch, fields, members)
    demo_samples = any(row.kind == 'telemetry' and row.data.get('source') == 'simulated' for row in members)
    label = {'code': 'JG-' + secrets.token_hex(12).upper(), 'product': fields['product'], 'batch_code': batch.code,
             'published_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
             'source': 'demo' if fields['mock'] or demo_samples or batch.source != 'device' else 'production',
             'inspection': 'pass'}
    data.update(label=label, scope={'cutoff': members[-1].id, 'counts': dict(counts), 'total': len(members)}, links=links)
    data['digest'] = package_digest(data, members)
    row = add(db, kind, data, batch_id, key=key)
    add(db, 'trace_label', {'package_id': row.id}, batch_id, key=f'trace-label:{label["code"]}')
    ledger.append(db, batch_id, CHAIN, blocks, 'trace_package', label['code'], data['digest'])
    return row


def checked_links(db, batch, fields, members):
    links = {key: fields[key] for key in ('analysis_id', 'command_id', 'transaction_id')}
    links['handoff_id'] = None
    if links['analysis_id']:
        run = db.get(Record, links['analysis_id'])
        if not run or run.kind != 'batch_analysis' or run.batch_id != batch.id:
            raise HTTPException(422, '分析记录需来自同一批次')
        if run.data['scope'].get('source') == 'demo_fixture' and not fields['mock'] and batch.source == 'device':
            raise HTTPException(422, '包含教学模拟分析时，请发布为演示标签')
        links['analysis_digest'] = run.data['digest']
        evidence = run.data['scope'].get('history_evidence')
        if evidence:
            snapshot = db.get(Record, run.data['snapshot_id'])
            if not snapshot or snapshot.kind != 'analysis_snapshot' or snapshot.batch_id != batch.id:
                raise HTTPException(409, '分析输入快照不存在')
            ids = {sample['record_id'] for sample in snapshot.data['rows']}
            packaged_inputs = [sample_row(row) for row in members if row.id in ids and row.kind == 'telemetry']
            if sample_digest(packaged_inputs) != evidence['input_digest']:
                raise HTTPException(409, '包装范围内的采样与 AI 历史证据不一致')
            links['history_evidence'] = evidence
        handoff_id = run.data['scope'].get('handoff_id')
        if handoff_id:
            links['handoff_id'] = scoped_handoff(db, batch.id, handoff_id).id
    if bool(links['command_id']) != bool(links['transaction_id']):
        raise HTTPException(422, '联合验收需同时填写指令记录和报告交易')
    if links['command_id']:
        command = db.get(Record, links['command_id'])
        receipt = report_chain.lookup(db, links['transaction_id'])
        tx = receipt.data['receipt']['transaction']
        if (not command or command.kind != 'command' or command.batch_id != batch.id
                or receipt.batch_id != batch.id or not any(
                    entry['id'] == command.id and entry['command_id'] == command.data['command_id']
                    and entry['status'] == command.data.get('status') and entry['status'] in ('succeeded', 'failed')
                    for entry in tx.get('command_receipts', []))):
            raise HTTPException(422, '报告凭证与所选批次或指令不匹配')
        if command.data.get('status') not in ('succeeded', 'failed'):
            raise HTTPException(422, '所选指令尚无执行回执')
        if not report_chain.receipt_status(db, receipt, links['transaction_id'])['verified']:
            raise HTTPException(409, '报告凭证校验失败')
    return links


def package_status(db, row):
    data = row.data
    members = sources(db, row.batch_id, data['scope']['cutoff'])
    data_valid = len(members) == data['scope']['total'] and package_digest(data, members) == data['digest']
    blocks, signed = ledger.inspect_chain(db, row.batch_id, CHAIN)
    chain_valid = signed and any(block.data['header']['event'] == 'trace_package'
                                 and block.data['header']['reference'] == data['label']['code']
                                 and block.data['header']['commitment'] == data['digest'] for block in blocks)
    return {'data_valid': data_valid, 'chain_valid': chain_valid, 'verified': data_valid and chain_valid}


def by_code(db, code):
    if not re.fullmatch(r'JG-[A-F0-9]{24}', code):
        raise HTTPException(404, '包装码不存在')
    label = ledger.by_key(db, 'trace-label:' + code)
    row = db.get(Record, label.data['package_id']) if label else None
    if not row or row.kind != 'trace_package' or row.batch_id != label.batch_id or row.data['label']['code'] != code:
        raise HTTPException(404, '包装码不存在')
    return row


def register(batch_id, kind, body, user):
    with transaction() as db:
        checked_batch(db, batch_id, user)
        return trace_row(record(db, batch_id, kind, body, user))


@router.post('/api/batches/{batch_id}/trace/harvests')
def harvest(batch_id: int, body: HarvestInput, user=Depends(operator)):
    return register(batch_id, 'trace_harvest', body, user)


@router.post('/api/batches/{batch_id}/trace/inspections')
def inspection(batch_id: int, body: InspectionInput, user=Depends(operator)):
    return register(batch_id, 'trace_inspection', body, user)


@router.post('/api/batches/{batch_id}/trace/packages')
def package(batch_id: int, body: PackageInput, user=Depends(operator)):
    return register(batch_id, 'trace_package', body, user)


@router.get('/api/batches/{batch_id}/trace')
def list_trace(batch_id: int, user=Depends(authorized)):
    with transaction() as db:
        checked_batch(db, batch_id, user)
        return {kind: [trace_row(row) for row in db.scalars(select(Record).where(Record.batch_id == batch_id,
                  Record.kind == kind).order_by(Record.id.desc()).limit(30))]
                for kind in ('trace_package', 'trace_harvest', 'trace_inspection')}


@router.get('/api/batches/{batch_id}/trace/packages/{code}')
def internal_package(batch_id: int, code: str, user=Depends(authorized)):
    with transaction() as db:
        checked_batch(db, batch_id, user)
        row = by_code(db, code)
        if row.batch_id != batch_id:
            raise HTTPException(404, '包装码不存在')
        links = row.data['links']
        command = db.get(Record, links['command_id']) if links['command_id'] else None
        run = db.get(Record, links['analysis_id']) if links['analysis_id'] else None
        if run and (run.batch_id != batch_id or run.kind != 'batch_analysis'):
            run = None
        handoff = scoped_handoff(db, batch_id, links['handoff_id']) if links['handoff_id'] else None
        if command and (command.batch_id != batch_id or command.kind != 'command'):
            command = None
        return trace_row(row) | package_status(db, row) | {
            'command': {field: command.data.get(field) for field in ('command_id', 'device', 'status')} if command else None,
            'analysis': {**run.data['result']['counts'], 'digest_valid': run.data['digest'] == links['analysis_digest']
                         and ledger.digest(ledger.encoded(run.data['result'])) == links['analysis_digest']}
            if run else None,
            'handoff': handoff.data if handoff else None,
        }


@router.get('/api/public/packages/{code}')
def consumer_package(code: str):
    with transaction() as db:
        row = by_code(db, code)
        status = package_status(db, row)
        return status | {'label': row.data['label'] if status['verified'] else None}


_PAGE = Environment(autoescape=select_autoescape(default=True)).from_string(
    (Path(__file__).parent / 'templates' / 'consumer_trace.html').read_text(encoding='utf-8'))


@router.get('/trace', response_class=HTMLResponse)
@router.get('/trace/{code}', response_class=HTMLResponse)
def consumer_screen(code: str = ''):
    data = None
    if code:
        try:
            data = consumer_package(code.strip().upper())
        except HTTPException as error:
            if error.status_code != 404:
                raise
    published_at = (datetime.fromisoformat(data['label']['published_at']).astimezone(ZoneInfo('Asia/Shanghai'))
                    .strftime('%Y-%m-%d %H:%M') if data and data['label'] else None)
    return HTMLResponse(_PAGE.render(data=data, missing=bool(code), code=code.strip(), published_at=published_at),
                        status_code=404 if code and data is None else 200)


@router.get('/api/batches/{batch_id}/trace/packages/{code}/qr')
def package_qr(batch_id: int, code: str, origin: str, user=Depends(authorized)):
    try:
        url = urlsplit(origin)
        port = url.port
    except ValueError:
        raise HTTPException(422, '请输入可供手机访问的系统地址') from None
    if (len(origin) > 220 or url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password
            or url.path not in ('', '/') or url.query or url.fragment or (port is not None and port < 1)):
        raise HTTPException(422, '请输入可供手机访问的系统地址')
    with transaction() as db:
        checked_batch(db, batch_id, user)
        row = by_code(db, code)
        if row.batch_id != batch_id:
            raise HTTPException(404, '包装码不存在')
    image = qrcode.make(f'{url.scheme}://{url.netloc}/trace/{code}')
    output = io.BytesIO()
    image.save(output, format='PNG')
    return Response(output.getvalue(), media_type='image/png')
