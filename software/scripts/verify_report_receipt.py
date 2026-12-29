"""Verify a downloaded receipt and the exact report bytes against a pinned node key."""
import argparse
import json
from pathlib import Path
import sys

from cryptography.exceptions import InvalidSignature

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.report_proof import digest, validate_receipt


def main():
    parser = argparse.ArgumentParser(description='使用独立取得的签发节点公钥离线核验报告')
    parser.add_argument('receipt', type=Path)
    parser.add_argument('report', type=Path)
    parser.add_argument('--public-key', required=True, help='可信渠道取得的 64 位十六进制公钥')
    args = parser.parse_args()
    try:
        receipt = json.loads(args.receipt.read_bytes())
        validate_receipt(receipt, args.public_key)
        if digest(args.report.read_bytes()) != receipt['transaction']['file_sha256']:
            raise ValueError('文件与存证不一致')
    except (InvalidSignature, KeyError, OSError, TypeError, ValueError) as error:
        print(f'核验失败：{error or "区块签名无效"}', file=sys.stderr)
        return 1
    print(f"签名有效，文件与存证一致。区块 #{receipt['header']['height']}，交易 {receipt['header']['tx_id']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
