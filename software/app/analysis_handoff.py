"""Publish scoped, minimal AI evidence for the next competition workbench."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from . import ledger, registry
from .db import Record, transaction
from .domain import add, get_batch
from .security import authorized, operator

router = APIRouter(prefix='/api/batches/{batch_id}/handoffs', tags=['evidence handoff'])


def scoped_handoff(db, batch_id, handoff_id):
    row = db.get(Record, handoff_id)
    if not row or row.batch_id != batch_id or row.kind != 'analysis_handoff':
        raise HTTPException(404, '证据交接不存在')
    return row


def detail(row):
    return {'id': row.id, 'batch_id': row.batch_id, 'created_at': row.at, **row.data}


@router.post('/turns/{turn_id}')
def publish_handoff(batch_id: int, turn_id: int, user=Depends(operator)):
    with transaction() as db:
        registry.check_batch_scope(db, user, get_batch(db, batch_id))
        turn = db.get(Record, turn_id)
        if (not turn or turn.kind != 'chat_turn' or turn.batch_id != batch_id
                or turn.data.get('owner_id') != user['id']):
            raise HTTPException(404, '会话消息不存在')
        if turn.data['status'] != 'succeeded':
            raise HTTPException(409, '请选择已完成的分析回答')
        key = f'analysis-handoff:{turn.id}'
        existing = ledger.by_key(db, key)
        if existing:
            return detail(existing)
        evidence = []
        for item in turn.data.get('evidence', []):
            data = item['data']
            if item['tool'] == 'read_current_batch' and data.get('latest'):
                sample = data['latest']
                evidence.append({'kind': 'sample',
                                 **{field: sample.get(field) for field in ('id', 'captured_at', 'source', 'quality', 'co2')},
                                 'evidence_id': item['id'], 'fresh': data.get('sample_is_fresh')})
            if item['tool'] == 'read_environment':
                scope = item.get('input_scope')
                evidence.append({'evidence_id': item['id'], 'kind': 'history',
                                 'input_digest': scope['digest'] if scope else None,
                                 'devices': scope['devices'] if scope else [], **{
                    field: data.get(field) for field in ('start_time', 'end_time', 'total_records', 'loaded_records', 'truncated', 'sources')
                }})
        if not evidence:
            raise HTTPException(422, '这轮回答没有可交接的环境证据')
        row = add(db, 'analysis_handoff', {'turn_id': turn.id, 'evidence': evidence}, batch_id, key=key)
        return detail(row)


@router.get('')
def list_handoffs(batch_id: int, user=Depends(authorized)):
    with transaction() as db:
        registry.check_batch_scope(db, user, get_batch(db, batch_id))
        rows = db.scalars(select(Record).where(Record.kind == 'analysis_handoff', Record.batch_id == batch_id)
                          .order_by(Record.id.desc()).limit(30))
        return [detail(row) for row in rows]
