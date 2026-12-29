"""Shared calculations for the batch analysis page and the live coding CLI."""
import hashlib
import json
from itertools import permutations

import numpy as np
import pandas as pd

from .batch_analysis_steps import duplicate_masks, group_windows, score_association

BOUNDS = {'temperature': (-40, 80), 'humidity': (0, 100), 'co2': (0, 10000), 'lux': (0, 20000)}
METRICS = tuple(BOUNDS)
DEFAULT_THRESHOLDS = {'temperature': 26.0, 'humidity': 85.0, 'co2': 1500.0, 'lux': 100.0}
VERSION = 1
MAX_ROWS = 5000
MAX_WINDOWS = 336


def clean_samples(rows):
    """Return clean observations and one explicit rejection reason per excluded row."""
    columns = ['key', 'message_id', 'device_code', 'captured_at', 'quality', *METRICS]
    frame = pd.DataFrame(rows, columns=columns)
    numeric = frame[['captured_at', *METRICS]].apply(pd.to_numeric, errors='coerce')
    invalid_type = frame[['captured_at', *METRICS]].map(lambda value: isinstance(value, bool)).any(axis=1)
    malformed = invalid_type | ~np.isfinite(numeric.to_numpy(dtype=float)).all(axis=1)
    out_of_range = pd.Series(False, index=frame.index)
    for field, (minimum, maximum) in BOUNDS.items():
        out_of_range |= ~numeric[field].between(minimum, maximum)
    identity = ['device_code', 'message_id']
    identified = frame['message_id'].fillna('').ne('')
    candidates = frame.loc[identified & frame['quality'].eq('VALID') & ~malformed & ~out_of_range]
    conflict, duplicate = duplicate_masks(candidates, numeric, identity, ['captured_at', *METRICS], frame.index)
    reason = np.select(
        [frame['quality'].ne('VALID'), malformed, out_of_range, conflict, duplicate],
        ['quality', 'malformed', 'range', 'conflict', 'duplicate'], default='',
    )
    rejected = [{'key': key, 'reason': why} for key, why in zip(frame['key'], reason) if why]
    frame[['captured_at', *METRICS]] = numeric
    return frame.loc[reason == ''].sort_values(['captured_at', 'key']), rejected


def summarize_windows(clean, settings):
    """Assign eligible samples to half-open time windows and summarize observations."""
    start, end, width = settings['start'], settings['end'], settings['window_seconds']
    expected_interval = settings.get('expected_interval')
    min_samples = settings['min_samples']
    scoped = clean.loc[clean['captured_at'].ge(start) & clean['captured_at'].lt(end)].copy()
    grouped, means, counts = group_windows(scoped, start, width, list(METRICS))
    members = grouped['key'].agg(list)
    windows = []
    for index, left in enumerate(range(start, end, width)):
        right = min(left + width, end)
        count = int(counts.get(index, 0))
        distinct = 0
        expected = None
        if count and expected_interval:
            slots = ((grouped.get_group(index)['captured_at'] - left) // expected_interval)
            distinct = int(slots.nunique())
        if expected_interval:
            expected = (right - left + expected_interval - 1) // expected_interval
        coverage = round(distinct / expected, 6) if expected else None
        eligible = count >= min_samples and (coverage is None or distinct * 2 >= expected)
        values = {field: round(float(means.loc[index, field]), 4) if count else None for field in METRICS}
        flags = {}
        for field, threshold in settings['thresholds'].items():
            value = means.loc[index, field] if eligible else None
            flags[field] = None if value is None else bool(value < threshold if field == 'lux' else value > threshold)
        windows.append({'start': left, 'end': right, 'samples': count, 'expected_samples': expected,
                        'coverage': coverage, 'eligible': eligible, 'means': values, 'flags': flags,
                        'sample_keys': members.get(index, [])})
    return windows


def mine_associations(windows, min_windows=10, min_matches=3):
    """Count ordered pairs over windows where both metrics are observable."""
    flags = pd.DataFrame([window['flags'] for window in windows], columns=METRICS)
    starts = np.asarray([window['start'] for window in windows], dtype=np.int64)
    rules = []
    for left, right in permutations(METRICS, 2):
        comparable = flags[left].notna().to_numpy() & flags[right].notna().to_numpy()
        left_flag = flags[left].eq(True).to_numpy(dtype=bool) & comparable
        right_flag = flags[right].eq(True).to_numpy(dtype=bool) & comparable
        scored = score_association(comparable, left_flag, right_flag, min_windows, min_matches)
        if scored is None:
            continue
        hits, scores = scored
        rules.append({'left': left, 'right': right, **scores, 'hit_windows': starts[hits].tolist()})
    return sorted(rules, key=lambda item: (-item['lift'], -item['matches'], item['left'], item['right']))


def analyze(rows, settings, *, cleaner=clean_samples):
    clean, rejected = cleaner(rows)
    windows = summarize_windows(clean, settings)
    analyzed = sum(window['eligible'] for window in windows)
    return {
        'version': VERSION,
        'counts': {'input': len(rows), 'kept': len(clean), 'excluded': len(rejected),
                   'windows': len(windows), 'eligible': analyzed,
                   'empty': sum(window['samples'] == 0 for window in windows)},
        'rejected': rejected,
        'windows': windows,
        'rules': mine_associations(windows, settings['min_windows'], settings['min_matches']),
    }


def result_digest(result):
    encoded = json.dumps(result, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()


def demonstration_snapshot(start=1796083200, width=900):
    """Produce an isolated fixture with verifiable rule counts and quality cases."""
    rows = []
    for index in range(120):
        high_temp = index < 48
        high_humidity = index < 36 or 48 <= index < 72
        for offset in (60, 360):
            key = f'demo-{index}-{offset}'
            rows.append({'key': key, 'message_id': key, 'device_code': 'DEMO-ENV', 'quality': 'VALID',
                         'captured_at': start + index * width + offset, 'temperature': 28 if high_temp else 23,
                         'humidity': 92 if high_humidity else 75, 'co2': 750, 'lux': 350})
    rows.extend([rows[0] | {'key': 'demo-duplicate'},
                 rows[1] | {'key': 'demo-range', 'message_id': 'demo-range', 'humidity': 130},
                 rows[1] | {'key': 'demo-format', 'message_id': 'demo-format', 'temperature': '无读数'}])
    return start, start + 121 * width, rows
