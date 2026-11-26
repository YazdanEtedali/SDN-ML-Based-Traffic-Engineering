"""Causal, tier-checked feature snapshots from normalized telemetry (no ML).

build_snapshot(records, T, lookback_s) returns, for decision time T, the latest valid value of each
allowed metric whose record was AVAILABLE by T (t_avail <= T and t_end <= T) and not older than
lookback_s. Missing values are None with an explicit '__missing' flag; nothing is zero-filled.

Ground truth (G), labels (L) are refused with LeakageError; overhead (O) is dropped.
"""

import json  # noqa: F401

from rotation import iter_records

from schema import (FEATURE_TIERS, FORBIDDEN_TIERS, METRICS, LeakageError,
                    assert_feature_columns, column_name)


def entity_key(rec):
    e = rec.get('entity', {})
    if rec['source'] == 'probe':
        return 'u=%s' % e.get('underlay')
    if rec['source'] == 'of_flow':
        return 'sw=%s,cls=%s,u=%s,kind=%s,dir=%s' % (e.get('switch'), e.get('class'), e.get('underlay'),
                                                      e.get('kind'), e.get('direction'))
    if rec['source'] == 'of_port':
        return 'sw=%s,port=%s' % (e.get('switch'), e.get('port_no'))
    if rec['source'] == 'controller':
        return e.get('item', 'state') + (('/' + e['class']) if e.get('class') else '')
    if rec['source'] == 'config':
        return 'u=%s,dir=%s' % (e.get('underlay'), e.get('direction'))
    return 'x'


def load_records(path):
    """Records of a telemetry file: plain, .gz, or a rotated family (pass the active .jsonl path)."""
    if 'ground_truth' in path:
        raise LeakageError('refusing to load ground-truth file for features: %s' % path)
    return iter_records(path)


def build_snapshot(records, T, lookback_s=5.0, static_sources=('config',)):
    latest = {}          # column -> (t_end, value, valid)
    for r in records:
        tier = r.get('tier')
        if tier in ('G', 'L'):
            raise LeakageError('record of tier %s offered to the snapshot builder' % tier)
        if tier not in FEATURE_TIERS:
            continue                                   # O (overhead) is not a feature
        if r.get('t_avail') is None or r['t_avail'] > T or r.get('t_end', T) > T:
            continue                                   # not yet available at T: future
        if r['source'] not in static_sources and r['t_end'] < T - lookback_s:
            continue
        if r.get('kind') in ('missing', 'expired'):
            continue
        metrics = METRICS.get(r['source'], {})
        ek = entity_key(r)
        for m, v in (r.get('values') or {}).items():
            if m not in metrics:
                continue
            col = column_name(tier, r['source'], ek, m)
            cur = latest.get(col)
            if cur is None or r['t_end'] >= cur[0]:
                latest[col] = (r['t_end'], v, bool(r.get('valid', False)) and v is not None)
    feats = {}
    for col, (t_end, v, ok) in sorted(latest.items()):
        feats[col] = v if ok else None
        feats[col + '__missing'] = not ok
        feats[col + '__age_s'] = round(T - t_end, 3)
    assert_feature_columns(feats.keys())
    return feats


def assert_no_overlap(feature_times, outcome_start):
    """Pre-decision measurements must end before the future outcome window starts."""
    late = [t for t in feature_times if t > outcome_start]
    if late:
        raise LeakageError('%d feature timestamps fall inside the outcome window' % len(late))
    return True
