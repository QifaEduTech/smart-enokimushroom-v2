"""Per-batch product event chain and package-scoped source verification."""
import hashlib
import secrets
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from cryptography.exceptions import InvalidSignature
from fastapi import HTTPException
from sqlalchemy import func, select

from .db import Record
from .domain import add
from .ledger import digest
from .report_proof import authority, encoded

PROTOCOL = 'enoki-product/v1'
DIFFICULTY = 3
SOURCE_KINDS = ('growth', 'telemetry', 'proof_trace_harvest', 'proof_trace_inspection')
ZERO = '0' * 64


def rows(db, bid, kinds):
    return db.scalars(select(Record).where(Record.batch_id == bid, Record.kind.in_(kinds)).order_by(Record.id))


def by_key(db, key):
    return db.scalar(select(Record).where(Record.key == key))


def public_counts(counts):
    return {kind.removeprefix('proof_'): count for kind, count in counts.items()}


def identity(batch):
    return {'code': batch.code, 'name': batch.name, 'room': batch.room, 'source': batch.source}


def fingerprint(row):
    return digest(encoded([row.id, row.batch_id, row.kind, row.at, row.data]))


def block_hash(header, nonce):
    return digest(encoded(header) + b'\n' + str(nonce).encode('ascii'))


def inspect_chain(db, bid):
    blocks = [row.data for row in rows(db, bid, ['proof_trace_block'])]
    previous = ZERO
    pub = authority().public_key()
    broken = None
    for height, block in enumerate(blocks):
        try:
            h = block['header']
            if (h['protocol'] != PROTOCOL or h['batch_id'] != bid or h['height'] != height
                    or h['previous'] != previous or (height == 0) != (h['event'] == 'origin')
                    or block_hash(h, block['nonce']) != block['hash']
                    or not block['hash'].startswith('0' * DIFFICULTY)):
                raise ValueError('区块链接或工作量不符')
            pub.verify(bytes.fromhex(block['signature']), bytes.fromhex(block['hash']))
            previous = block['hash']
        except (TypeError, KeyError, ValueError, InvalidSignature):
            broken = height
            break
    tip = by_key(db, f'proof-trace-tip:{bid}')
    if broken is None and (tip or blocks):
        if not tip or tip.data != {'count': len(blocks), 'hash': previous}:
            broken = len(blocks)
    return blocks, broken


def append(db, batch, blocks, event, ref, commitment):
    height = len(blocks)
    h = {'protocol': PROTOCOL, 'batch_id': batch.id, 'height': height, 'event': event,
         'ref': ref, 'commitment': commitment, 'at': int(time.time()),
         'previous': blocks[-1]['hash'] if blocks else ZERO}
    prefix = encoded(h) + b'\n'
    nonce = 0
    while True:
        value = digest(prefix + str(nonce).encode('ascii'))
        if value.startswith('0' * DIFFICULTY):
            break
        nonce += 1
    block = {'header': h, 'nonce': nonce, 'hash': value,
             'signature': authority().sign(bytes.fromhex(value)).hex()}
    add(db, 'proof_trace_block', block, batch.id, key=f'proof-trace-block:{batch.id}:{height}')
    blocks.append(block)
    tip = by_key(db, f'proof-trace-tip:{batch.id}')
    state = {'count': len(blocks), 'hash': value}
    if tip:
        tip.data = state
    else:
        add(db, 'proof_trace_tip', state, batch.id, key=f'proof-trace-tip:{batch.id}')


def package_digest(batch, package, source_rows):
    # Signed cutoff IDs keep later additions out. Row digests include ID, kind,
    # batch, timestamp and the complete payload. Missing rows change the digest.
    h = hashlib.sha256(encoded([PROTOCOL, identity(batch), package]))
    counts = {kind: 0 for kind in SOURCE_KINDS}
    latest = {}
    for row in source_rows:
        h.update(bytes.fromhex(fingerprint(row)))
        counts[row.kind] += 1
        latest[row.kind] = row
    return h.hexdigest(), counts, latest


def scoped_sources(db, bid, cutoff):
    return db.scalars(select(Record).where(Record.batch_id == bid, Record.kind.in_(SOURCE_KINDS),
                                           Record.id <= cutoff).order_by(Record.id))


def record(db, batch, kind, fields, request_id, user):
    key = f'proof-trace-request:{batch.id}:{request_id}'
    old = by_key(db, key)
    if old:
        if old.kind != 'proof_trace_'+kind or old.data['fields'] != fields or old.data['actor'] != user['id']:
            raise HTTPException(409, '提交编号已用于另一条记录')
        return summary(old)
    blocks, broken = inspect_chain(db, batch.id)
    if broken is not None:
        raise HTTPException(409, f'事件链在高度 {broken} 校验异常')
    if not blocks and db.scalar(select(Record.id).where(
            Record.batch_id == batch.id, Record.kind.in_(['proof_trace_harvest', 'proof_trace_inspection', 'proof_trace_label'])).limit(1)):
        raise HTTPException(409, '已有生产记录缺少对应事件链')
    if not blocks:
        append(db, batch, blocks, 'origin', batch.code, digest(encoded(identity(batch))))
    data = {'fields': fields, 'actor': user['id']}
    if kind == 'package':
        # The maximum primary key is a compact range boundary for append-only
        # source IDs. Every eligible row within the boundary contributes its ID.
        cutoff = db.scalar(select(func.max(Record.id)).where(
            Record.batch_id == batch.id, Record.kind.in_(SOURCE_KINDS))) or 0
        day = datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d')
        code = f'JG{day}-{secrets.token_hex(8).upper()}'
        package = {'code': code, 'batch_id': batch.id, 'cutoff': cutoff, 'fields': fields,
                   'packed_at': int(time.time())}
        signed_sources = {str(r.id): fingerprint(r) for r in rows(db, batch.id, ['proof_trace_harvest', 'proof_trace_inspection'])}
        expected_sources = {b['header']['ref']: b['header']['commitment'] for b in blocks
                            if b['header']['event'] in ('harvest', 'inspection')}
        if signed_sources != expected_sources:
            raise HTTPException(409, '采收或质检原始记录与登记时的区块不一致')
        commitment, _, _ = package_digest(batch, package, scoped_sources(db, batch.id, cutoff))
        data.update(package=package, digest=commitment)
    row = add(db, 'proof_trace_'+kind, data, batch.id, key=key)
    if kind == 'package':
        add(db, 'proof_trace_label', {'package_id': row.id}, batch.id, key='proof-trace-label:'+code)
        append(db, batch, blocks, kind, code, commitment)
    else:
        db.refresh(row)  # Hash the representation persisted by this database.
        append(db, batch, blocks, kind, str(row.id), fingerprint(row))
    return summary(row)


def summary(row):
    result = {'id': row.id, 'kind': row.kind.removeprefix('proof_trace_'), 'at': row.at, **row.data['fields']}
    if row.kind == 'proof_trace_package':
        result['code'] = row.data['package']['code']
    return result


def lookup_package(db, batch, row, code):
    blocks, broken = inspect_chain(db, batch.id)
    package = row.data['package']
    actual, counts, latest = package_digest(batch, package, scoped_sources(db, batch.id, package['cutoff']))
    # Only verified blocks may be rendered as a public anchor.
    trusted = blocks if broken is None else blocks[:broken]
    anchor = next((b for b in trusted if b['header']['event'] == 'package'
                   and b['header']['ref'] == code), None)
    verified = (actual == row.data['digest'] and package['code'] == code and package['batch_id'] == batch.id
                and row.data['fields'] == package['fields'])
    anchored = bool(anchor and anchor['header']['commitment'] == row.data['digest'])
    # Keep public disclosure to fields explicitly used on the product label.
    stages = []
    for kind in ('proof_trace_harvest','proof_trace_inspection'):
        if kind in latest:
            stages.append(summary(latest[kind]))
    sample = latest.get('telemetry')
    growth = latest.get('growth')
    return {'batch': identity(batch), 'package': package['fields'], 'code': code,
            'packed_at': package['packed_at'], 'counts': public_counts(counts), 'stages': stages,
            'growth': {k: growth.data.get(k) for k in ('stage','height_mm','count')} if growth else None,
            'environment': {k: sample.data.get(k) for k in ('temperature','humidity','source')} if sample else None,
            'data_verified': verified and (anchor is None or anchored), 'chain_verified': broken is None and anchored,
            'broken_height': broken, 'data_hash': row.data['digest'], 'actual_hash': actual,
            'block': anchor, 'chain_length': len(blocks)}
