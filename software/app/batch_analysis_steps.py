"""Shared processing steps with marked sections for live coding."""
import numpy as np


def duplicate_masks(candidates, numeric, identity, value_columns, row_index):
    # BEGIN LIVE CODING 1
    sample_values = numeric.loc[candidates.index].join(candidates[identity])
    variants = sample_values.groupby(identity, dropna=False)[value_columns].transform('nunique')
    conflict = variants.gt(1).any(axis=1).reindex(row_index, fill_value=False)
    duplicate = candidates.duplicated(identity).reindex(row_index, fill_value=False)
    return conflict, duplicate
    # END LIVE CODING 1


def group_windows(scoped, start, width, metric_columns):
    # BEGIN LIVE CODING 2
    scoped['window'] = ((scoped['captured_at'] - start) // width).astype('int64')
    grouped = scoped.groupby('window', sort=True)
    means = grouped[metric_columns].mean()
    counts = grouped.size()
    return grouped, means, counts
    # END LIVE CODING 2


def score_association(comparable, left_flag, right_flag, min_windows, min_matches):
    # BEGIN LIVE CODING 3
    hits = left_flag & right_flag
    total = int(np.count_nonzero(comparable))
    left_count = int(np.count_nonzero(left_flag))
    right_count = int(np.count_nonzero(right_flag))
    matches = int(np.count_nonzero(hits))
    if total < min_windows or matches < min_matches:
        return None
    support = matches / total
    confidence = matches / left_count
    lift = confidence / (right_count / total)
    # END LIVE CODING 3
    return hits, {'windows': total, 'left_count': left_count, 'right_count': right_count,
                  'matches': matches, 'support': round(support, 6),
                  'confidence': round(confidence, 6), 'lift': round(lift, 6)}
