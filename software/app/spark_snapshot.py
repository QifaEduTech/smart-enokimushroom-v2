"""Shared input encoding for the Spark workstation and HDFS export."""
import json

import numpy as np
import pandas as pd

from .batch_analysis import METRICS

VALUES = ('captured_at', *METRICS)


def normalize_samples(rows):
    frame = pd.DataFrame(rows, columns=['key', 'message_id', 'device_code', 'captured_at', 'quality', *METRICS])
    # Share numeric parsing semantics with the server before Spark evaluates quality and conflicts.
    numeric = frame[list(VALUES)].apply(pd.to_numeric, errors='coerce')
    boolean_value = frame[list(VALUES)].map(lambda value: isinstance(value, bool)).any(axis=1)
    normalized = numeric.replace([np.inf, -np.inf], np.nan)
    records = []
    for position, row in enumerate(rows):
        records.append({'position': position, 'message_id': row.get('message_id') or '',
                        'device_code': row.get('device_code'), 'quality': str(row.get('quality')),
                        'boolean_value': bool(boolean_value.iloc[position]),
                        **{field: float(normalized[field].iloc[position]) if pd.notna(normalized[field].iloc[position]) else None
                           for field in VALUES}})
    frame[list(VALUES)] = numeric
    return frame, records


def encode_records(records):
    return json.dumps(records, ensure_ascii=False, allow_nan=False).encode('utf-8')
