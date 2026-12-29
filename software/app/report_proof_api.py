import hashlib
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from . import report_proof as report_chain
from .db import transaction
from .report_chain import report_scope
from .security import authorized, operator

router = APIRouter(prefix='/api')
Format = Literal['html', 'csv']
TxId = Annotated[str, Path(pattern='^[0-9a-f]{64}$')]
FILE_LIMIT = 8 * 1024 * 1024


@router.get('/reports/{report_id}/proofs')
def report_history(report_id: int, format: Format = 'html', user=Depends(authorized)):
    with transaction() as db:
        report_scope(db, report_id, user)
        return report_chain.history(report_chain.read_chain(db), report_id, format)


@router.post('/reports/{report_id}/proofs')
def seal_report(report_id: int, format: Format = 'html', reissue: bool = False, user=Depends(operator)):
    with transaction() as db:
        batch, report = report_scope(db, report_id, user)
        return report_chain.seal(db, batch, report.data | {'id': report.id}, format, user, reissue=reissue)


@router.get('/reports/{report_id}/proofs/{tx_id}/node-context')
def verification_context(report_id: int, tx_id: TxId, user=Depends(authorized)):
    """Serve the configured trust root and actual predecessor without other reports' transactions."""
    with transaction() as db:
        report_scope(db, report_id, user)
        authority = report_chain.authority().public_key().public_bytes_raw().hex()
        chain = report_chain.checked_chain(db, authority)
        previous = report_chain.genesis(authority)
        for block in chain:
            header = block['header']
            if header['tx_id'] == tx_id and block['transaction']['report_id'] == report_id:
                return {'authority': authority, 'parent_height': header['height'] - 1,
                        'parent_hash': previous, 'head_height': len(chain)}
            previous = block['block_hash']
        raise HTTPException(404, '此报告没有对应的区块')


@router.get('/report-proofs/{tx_id}/file')
def download_snapshot(tx_id: TxId, user=Depends(authorized)):
    with transaction() as db:
        receipt = report_chain.lookup(db, tx_id)
        tx = receipt['transaction']
        report_scope(db, tx['report_id'], user)
        content = report_chain.snapshot(db, receipt)
    name = f"report-{tx['report_id']}-v{tx['version']}.{tx['format']}"
    return Response(content, media_type='application/octet-stream',
                    headers={'Content-Disposition': f'attachment; filename="{name}"'})


@router.get('/report-proofs/{tx_id}')
def shared_receipt(tx_id: TxId):
    with transaction() as db:
        return report_chain.lookup(db, tx_id)


@router.post('/report-proofs/{tx_id}/verify')
async def verify_file(tx_id: TxId, request: Request):
    receipt = await run_in_threadpool(shared_receipt, tx_id)
    file_hash = hashlib.sha256()
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > FILE_LIMIT:
            raise HTTPException(413, '单份待核验文件上限为 8 MiB')
        file_hash.update(chunk)
    actual = file_hash.hexdigest()
    expected = receipt['transaction']['file_sha256']
    return {'matched': actual == expected, 'actual': actual, 'expected': expected, 'size': size,
            'tx_id': tx_id, 'height': receipt['header']['height']}
