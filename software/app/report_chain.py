"""Issue and verify fixed report files and their signed receipts."""
import base64
import time
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from . import ledger, registry
from .db import Record, transaction
from .domain import add, get_batch
from .report_render import render_report
from .security import authorized, operator

router = APIRouter(prefix='/api', tags=['report attestations'])
CHAIN = 'report_block'
MAX_FILE = 2 * 1024 * 1024


class SealInput(BaseModel):
    format: Literal['html', 'csv'] = 'html'


def report_scope(db, report_id, user):
    report = db.get(Record, report_id)
    if not report or report.kind != 'report':
        raise HTTPException(404, '报告不存在')
    batch = get_batch(db, report.batch_id)
    registry.check_batch_scope(db, user, batch)
    return batch, report


def versions(db, batch_id, report_id, format=None):
    statement = select(Record).where(Record.kind == 'report_seal', Record.batch_id == batch_id,
                                     Record.data['receipt']['transaction']['report_id'].as_integer() == report_id)
    if format:
        statement = statement.where(Record.data['receipt']['transaction']['format'].as_string() == format)
    return list(db.scalars(statement.order_by(Record.id.desc())))


def lookup(db, transaction_id):
    if len(transaction_id) != 64 or any(char not in '0123456789abcdef' for char in transaction_id):
        raise HTTPException(404, '凭证不存在')
    record = ledger.by_key(db, 'report-seal:' + transaction_id)
    if not record:
        raise HTTPException(404, '凭证不存在')
    return record


def seal(db, batch, report, format):
    rows, valid = ledger.inspect_chain(db, batch.id, CHAIN)
    if not valid:
        raise HTTPException(409, '报告链校验失败')
    history = versions(db, batch.id, report.id, format)
    content = render_report(batch.code, report.data | {'id': report.id}, format)
    if len(content) > MAX_FILE:
        raise HTTPException(422, '报告超过存证文件大小上限')
    file_hash = ledger.digest(content)
    latest = history[0] if history else None
    command_receipts = report.data.get('commands', [])
    command_ids = [row['id'] for row in command_receipts]
    if latest:
        prior = latest.data['receipt']['transaction']
        if prior['file_sha256'] == file_hash and prior.get('command_receipts') == command_receipts:
            transaction_id = latest.key.removeprefix('report-seal:')
            if not receipt_status(db, latest, transaction_id, content)['verified']:
                raise HTTPException(409, '既有报告凭证校验失败')
            return {'created': False, **latest.data['receipt']}
    tx = {'report_id': report.id, 'batch_id': batch.id, 'batch_code': batch.code,
          'date': report.data['date'], 'period': report.data['period'], 'format': format,
          'version': len(history) + 1, 'file_sha256': file_hash, 'size': len(content),
          'issued_at': int(time.time()), 'command_ids': command_ids, 'command_receipts': command_receipts}
    transaction_id = ledger.digest(ledger.encoded(tx))
    block = ledger.append(db, batch.id, CHAIN, rows, 'report_sealed', transaction_id, transaction_id)
    receipt = {'transaction_id': transaction_id, 'transaction': tx, 'block': block}
    add(db, 'report_seal', {'receipt': receipt, 'snapshot': base64.b64encode(content).decode('ascii')},
        batch.id, key='report-seal:' + transaction_id)
    return {'created': True, **receipt}


def receipt_status(db, item, transaction_id, candidate=None):
    receipt = item.data['receipt']
    tx = receipt['transaction']
    rows, chain_valid = ledger.inspect_chain(db, item.batch_id, CHAIN)
    block = receipt['block']
    header = block['header']
    signature_valid = (
        receipt['transaction_id'] == transaction_id == ledger.digest(ledger.encoded(tx))
        and header['reference'] == header['commitment'] == transaction_id
        and ledger.standalone_valid(block, ledger.authority().public_key().public_bytes_raw().hex())
        and any(row.data == block for row in rows)
    )
    try:
        snapshot = base64.b64decode(item.data['snapshot'], validate=True)
    except (ValueError, TypeError):
        snapshot = b''
    snapshot_valid = len(snapshot) == tx['size'] and ledger.digest(snapshot) == tx['file_sha256']
    file_valid = snapshot_valid if candidate is None else len(candidate) == tx['size'] and ledger.digest(candidate) == tx['file_sha256']
    return {'chain_valid': chain_valid, 'signature_valid': signature_valid, 'snapshot_valid': snapshot_valid,
            'file_valid': file_valid, 'verified': all((chain_valid, signature_valid, snapshot_valid, file_valid))}


@router.post('/reports/{report_id}/seals')
def issue(report_id: int, body: SealInput, user=Depends(operator)):
    with transaction() as db:
        batch, report = report_scope(db, report_id, user)
        return seal(db, batch, report, body.format)


@router.get('/reports/{report_id}/seals')
def list_seals(report_id: int, user=Depends(authorized)):
    with transaction() as db:
        batch, report = report_scope(db, report_id, user)
        return [row.data['receipt'] for row in versions(db, batch.id, report.id)]


@router.get('/public/report-seals/{transaction_id}')
def verify_receipt(transaction_id: str):
    with transaction() as db:
        item = lookup(db, transaction_id)
        return item.data['receipt'] | receipt_status(db, item, transaction_id)


@router.post('/public/report-seals/{transaction_id}/verify')
async def verify_file(transaction_id: str, file: UploadFile = File(...)):
    content = await file.read(MAX_FILE + 1)
    if len(content) > MAX_FILE:
        raise HTTPException(413, '文件过大')
    with transaction() as db:
        item = lookup(db, transaction_id)
        return receipt_status(db, item, transaction_id, content)


@router.get('/report-seals/{transaction_id}/file')
def download(transaction_id: str, user=Depends(authorized)):
    with transaction() as db:
        item = lookup(db, transaction_id)
        registry.check_batch_scope(db, user, get_batch(db, item.batch_id))
        if not receipt_status(db, item, transaction_id)['verified']:
            raise HTTPException(409, '报告凭证校验失败')
        receipt = item.data['receipt']['transaction']
        format = receipt['format']
        body = base64.b64decode(item.data['snapshot'])
        return Response(body, media_type='application/octet-stream', headers={
            'Content-Disposition': f'attachment; filename="report-{receipt["report_id"]}-v{receipt["version"]}.{format}"',
            'X-Content-Type-Options': 'nosniff',
        })
