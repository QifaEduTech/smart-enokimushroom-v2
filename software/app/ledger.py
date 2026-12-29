"""Deterministic encoding and signed, batch-scoped event chains."""
import hashlib
import hmac
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from fastapi import HTTPException
from sqlalchemy import select

from .config import settings
from .db import Record
from .domain import add


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest(value):
    return hashlib.sha256(value).hexdigest()


def authority():
    secret = settings().get('storage_secret')
    if not secret:
        raise HTTPException(503, '当前实例缺少存证签名配置')
    seed = hmac.digest(secret.encode('utf-8'), b'enoki/record-attestation/v1', 'sha256')
    return Ed25519PrivateKey.from_private_bytes(seed)


def by_key(db, key):
    return db.scalar(select(Record).where(Record.key == key))


def inspect_chain(db, batch_id, name):
    rows = list(db.scalars(select(Record).where(Record.batch_id == batch_id, Record.kind == name)
                           .order_by(Record.id)))
    head = by_key(db, f'{name}:head:{batch_id}')
    public_key = authority().public_key()
    key_hex = public_key.public_bytes_raw().hex()
    previous = '0' * 64
    for height, row in enumerate(rows, 1):
        block = row.data
        try:
            header = block['header']
            block_hash = digest(encoded(header))
            if (header['batch_id'], header['chain'], header['height'], header['previous'], header['authority']) != (
                batch_id, name, height, previous, key_hex
            ) or block_hash != block['hash']:
                return rows, False
            public_key.verify(bytes.fromhex(block['signature']), encoded(header))
            previous = block_hash
        except (KeyError, TypeError, ValueError, InvalidSignature):
            return rows, False
    if head is None:
        return rows, not rows
    return rows, bool(rows and head.data == {'hash': previous, 'height': len(rows)})


def standalone_valid(block, key_hex):
    try:
        header = block['header']
        if header['authority'] != key_hex or block['hash'] != digest(encoded(header)):
            return False
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key_hex))
        key.verify(bytes.fromhex(block['signature']), encoded(header))
        return True
    except (KeyError, TypeError, ValueError, InvalidSignature):
        return False


def append(db, batch_id, name, rows, event, reference, commitment):
    key = authority()
    header = {'batch_id': batch_id, 'chain': name, 'height': len(rows) + 1,
              'previous': rows[-1].data['hash'] if rows else '0' * 64,
              'authority': key.public_key().public_bytes_raw().hex(),
              'event': event, 'reference': reference, 'commitment': commitment}
    block = {'header': header, 'hash': digest(encoded(header)), 'signature': key.sign(encoded(header)).hex()}
    add(db, name, block, batch_id, key=f'{name}:{batch_id}:{header["height"]}')
    head_key = f'{name}:head:{batch_id}'
    head = by_key(db, head_key)
    data = {'hash': block['hash'], 'height': header['height']}
    if head:
        head.data = data
    else:
        add(db, f'{name}_head', data, batch_id, key=head_key)
    return block
