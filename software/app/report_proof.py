"""Single-authority report blockchain. One signed transaction per block."""
import base64
import hashlib
import hmac
import json
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from fastapi import HTTPException
from sqlalchemy import select

from .config import settings
from .db import Record
from .domain import add
from .report_render import render_report

PROTOCOL = 'enoki-report-chain/v1'


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def digest(content):
    return hashlib.sha256(content).hexdigest()


def authority():
    secret = settings().get('storage_secret')
    if not secret:
        raise HTTPException(503, '签发节点缺少实例密钥')
    # The deployment generates a random instance secret. Domain separation keeps
    # the Ed25519 seed distinct from credentials for other project services.
    seed = hmac.digest(secret.encode(), b'enoki/report-chain/ed25519/v1', 'sha256')
    return Ed25519PrivateKey.from_private_bytes(seed)


def genesis(public_key):
    return digest(encoded({'protocol': PROTOCOL, 'authority': public_key, 'height': 0}))


def validate_receipt(receipt, trusted_key):
    """Offline-verifiable inclusion of one transaction in an authority-signed block."""
    header = receipt['header']
    if header['protocol'] != PROTOCOL or header['authority'] != trusted_key:
        raise ValueError('签发身份不匹配')
    if digest(encoded(receipt['transaction'])) != header['tx_id']:
        raise ValueError('交易摘要不匹配')
    if digest(encoded(header)) != receipt['block_hash']:
        raise ValueError('区块摘要不匹配')
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(trusted_key)).verify(
        bytes.fromhex(receipt['signature']), encoded(header))


def checked_chain(db, public_key):
    previous = genesis(public_key)
    receipts = []
    rows = db.scalars(select(Record).where(Record.kind == 'proof_report_block').order_by(Record.id))
    try:
        for height, row in enumerate(rows, 1):
            receipt = row.data
            validate_receipt(receipt, public_key)
            header = receipt['header']
            if (row.key != f'proof-report-block:{height}' or header['height'] != height
                    or header['previous'] != previous or receipt['transaction']['batch_id'] != row.batch_id):
                raise ValueError('区块链接异常')
            receipts.append(receipt)
            previous = receipt['block_hash']
        tip = db.scalar(select(Record).where(Record.key == 'report-chain:tip'))
        if tip or receipts:
            if not tip or tip.data != {'height': len(receipts), 'block_hash': previous}:
                raise ValueError('链头不匹配')
    except (InvalidSignature, KeyError, TypeError, ValueError) as error:
        raise HTTPException(409, '存证链完整性检查失败，请检查签发密钥和数据库备份') from error
    return receipts


def history(chain, report_id, fmt):
    return [block for block in reversed(chain)
            if block['transaction']['report_id'] == report_id and block['transaction']['format'] == fmt]


def save_sealed_report(db, batch, height, content, receipt):
    # 区块、文件快照和链头由调用方在同一事务内提交。
    add(db, 'proof_report_block', receipt, batch.id, key=f'proof-report-block:{height}')
    add(db, 'report_snapshot', {'content': base64.b64encode(content).decode('ascii')},
        batch.id, key='report-file:' + receipt['header']['tx_id'])
    tip_data = {'height': height, 'block_hash': receipt['block_hash']}
    tip = db.scalar(select(Record).where(Record.key == 'report-chain:tip'))
    if tip:
        tip.data = tip_data
    else:
        add(db, 'report_chain_tip', tip_data, key='report-chain:tip')


def seal(db, batch, report, fmt, user, reissue=False):
    """reissue=True 供演示使用：内容相同也生成新版本区块，方便重复演示签发流程。"""
    signer = authority()
    public_key = signer.public_key().public_bytes_raw().hex()
    # 现场键入 C1 开始
    # 我先校验凭证链，确认之前的签发记录可以继续使用。
    chain = checked_chain(db, public_key)
    # 我读取同一报告、同一格式的历史版本。
    versions = history(chain, report['id'], fmt)
    # 我按选定格式生成这一批次的报告文件。
    content = render_report(batch.code, report, fmt)
    # 我对生成的原件计算文件摘要。
    file_hash = digest(content)
    # 我比较这次和上次的摘要，判断报告是否发生变化。
    if versions and not reissue and versions[0]['transaction']['file_sha256'] == file_hash:
        # 摘要相同时，我先检查旧凭证对应的原件快照。
        snapshot(db, versions[0])
        # 我直接返回旧凭证，避免重复签发。
        return {'created': False, 'receipt': versions[0]}
    # 现场键入 C1 结束

    # 现场键入 C2 开始
    # 我把报告编号、版本和文件摘要写进交易，绑定报告原件。
    tx = {'report_id': report['id'], 'batch_id': batch.id, 'batch_code': batch.code,
          'date': report['date'], 'period': report['period'], 'format': fmt,
          'version': len(versions) + 1, 'file_sha256': file_hash, 'size': len(content),
          'issued_at': int(time.time()), 'operator_id': user['id']}
    # 我按已有区块数确定新区块的高度。
    height = len(chain) + 1
    # 我把前块哈希和本次交易摘要一起写入区块头。
    header = {'protocol': PROTOCOL, 'authority': public_key, 'height': height,
              'previous': chain[-1]['block_hash'] if chain else genesis(public_key),
              'tx_id': digest(encoded(tx))}
    # 我计算区块头的哈希并签名，供后续独立核验。
    receipt = {'transaction': tx, 'header': header, 'block_hash': digest(encoded(header)),
               'signature': signer.sign(encoded(header)).hex()}
    # 现场键入 C2 结束

    # 现场键入 C3 开始
    # 我在同一事务中写入区块、报告原件和链头。
    save_sealed_report(db, batch, height, content, receipt)
    # 我返回新签发的凭证，供页面展示和验证。
    return {'created': True, 'receipt': receipt}
    # 现场键入 C3 结束


def read_chain(db):
    return checked_chain(db, authority().public_key().public_bytes_raw().hex())


def lookup(db, tx_id):
    # A holder can still validate their own copy if the off-chain snapshot is lost.
    known = db.scalar(select(Record.id).where(Record.kind == 'proof_report_block',
                      Record.data['header']['tx_id'].as_string() == tx_id))
    if not known and not db.scalar(select(Record.id).where(Record.key == 'report-file:' + tx_id)):
        raise HTTPException(404, '未找到此存证凭证')
    for receipt in read_chain(db):
        if receipt['header']['tx_id'] == tx_id:
            return receipt
    raise HTTPException(409, '存证凭证缺少对应区块')


def snapshot(db, receipt):
    row = db.scalar(select(Record).where(Record.key == 'report-file:' + receipt['header']['tx_id']))
    try:
        content = base64.b64decode(row.data['content'], validate=True) if row else None
        if content is None or digest(content) != receipt['transaction']['file_sha256']:
            raise ValueError('文件摘要异常')
    except (TypeError, ValueError, KeyError) as error:
        raise HTTPException(409, '已存证的文件快照缺失或校验失败') from error
    return content
