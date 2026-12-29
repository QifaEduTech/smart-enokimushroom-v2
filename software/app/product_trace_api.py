from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from . import domain, product_proof as trace, registry
from .db import Batch, Record, transaction
from .security import authorized, operator

router = APIRouter(prefix='/api/product-trace')


class Submission(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    request_id: UUID
    date: date


class Harvest(Submission):
    weight_g: int = Field(gt=0, le=100_000_000)
    grade: str = Field(min_length=1, max_length=60)


class Inspection(Submission):
    item: str = Field(min_length=1, max_length=100)
    result: Literal['合格', '不合格', '待复核']


class Package(Submission):
    lot: str = Field(min_length=1, max_length=80)
    spec: str = Field(min_length=1, max_length=100)
    weight_g: int = Field(gt=0, le=100_000_000)


def scoped(db, bid, user):
    batch = domain.get_batch(db, bid)
    registry.check_batch_scope(db, user, batch)
    return batch


@router.get('/batches/{bid}')
def workspace(bid: int, user=Depends(authorized)):
    with transaction() as db:
        batch = scoped(db, bid, user)
        blocks, broken = trace.inspect_chain(db, bid)
        counts = dict(db.execute(select(Record.kind, func.count(Record.id)).where(
            Record.batch_id == bid, Record.kind.in_(trace.SOURCE_KINDS)).group_by(Record.kind)).all())
        business = [trace.summary(r) for r in trace.rows(db, bid, ['proof_trace_harvest','proof_trace_inspection','proof_trace_package'])]
        return {'batch': trace.identity(batch), 'counts': trace.public_counts(counts), 'records': business[::-1],
                'chain_length': len(blocks), 'broken_height': broken, 'blocks': (blocks if broken is None else blocks[:broken])[-12:][::-1]}


def save(bid, kind, body, user):
    with transaction() as db:
        batch = scoped(db, bid, user)
        return trace.record(db, batch, kind, body.model_dump(mode='json', exclude={'request_id'}), body.request_id, user)


@router.post('/batches/{bid}/harvest')
def harvest(bid: int, body: Harvest, user=Depends(operator)):
    return save(bid, 'harvest', body, user)


@router.post('/batches/{bid}/inspection')
def inspection(bid: int, body: Inspection, user=Depends(operator)):
    return save(bid, 'inspection', body, user)


@router.post('/batches/{bid}/package')
def package(bid: int, body: Package, user=Depends(operator)):
    return save(bid, 'package', body, user)


@router.get('/labels/{code}')
def label(code: str):
    with transaction() as db:
        code = code.strip().upper()
        entry = trace.by_key(db, 'proof-trace-label:'+code)
        if not entry:
            raise HTTPException(404, '未找到该包装码')
        row = db.get(Record, entry.data.get('package_id'))
        if not row or row.kind != 'proof_trace_package' or row.batch_id != entry.batch_id:
            raise HTTPException(409, '标签绑定的包装记录异常')
        return trace.lookup_package(db, domain.get_batch(db, row.batch_id), row, code)


@router.get('/published/{batch_code}')
def published(batch_code: str):
    with transaction() as db:
        batch = db.scalar(select(Batch).where(Batch.code == batch_code))
        labels = list(trace.rows(db, batch.id, ['proof_trace_label'])) if batch else []
        if not labels:
            raise HTTPException(404, '未找到已发布包装的批次')
        return {'batch_code': batch.code, 'labels': [r.key.removeprefix('proof-trace-label:') for r in reversed(labels)]}
