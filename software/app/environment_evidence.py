"""Canonical projection of telemetry used by evidence and analysis snapshots."""
import hashlib
import json

METRICS = ('temperature', 'humidity', 'co2', 'lux')
FIELDS = ('message_id', 'device_code', 'quality', 'received_at', 'source', *METRICS)
MAX_HISTORY_ROWS = 5000


def sample_row(row):
    return {'key': str(row.id), 'record_id': row.id, 'captured_at': row.at,
            **{field: row.data.get(field) for field in FIELDS}}


def sample_digest(rows):
    encoded = json.dumps(rows, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()
