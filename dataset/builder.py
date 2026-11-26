#!/usr/bin/python3
"""Dataset builder: runs -> samples (features at T + label over [T, T+H)). No root, no traffic.

  python3 -B dataset/builder.py --runs <run_dir> [<run_dir> ...] --out results/datasets [--horizon 5]

Each run directory must contain normalized/telemetry.jsonl (rotated/.gz ok), gt_app/ (tier L ground
truth) and run_config.json. Raw telemetry is read in place (never copied or rewritten).
Outputs to <out>/<dataset_id>/: samples.jsonl.gz, rejects.jsonl.gz, metadata.json,
missing_report.json, splits.json.
"""

import argparse
import gzip
import hashlib
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
from ds_schema import (CLASSES, FEATURE_DEFINITIONS_VERSION, FEATURES, REQUIRED, SCHEMA_VERSION, LeakageError,  # noqa: E402
                       validate_feature_names, validate_feature_times)
from features import TelemetryIndex  # noqa: E402
from labels import bulk_label, load_thresholds, voip_label  # noqa: E402
from rotation import iter_records  # noqa: E402
from splits import assign_split, check_run_separation  # noqa: E402
from storage_monitor import CRITICAL, StorageMonitor  # noqa: E402

DEFAULT_CONFIG = os.path.join(HERE, 'config', 'dataset_config.json')


def _read_json(path):
    with open(path) as f:
        return json.load(f)


def _write_json(path, obj):
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(obj, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _file_inventory(run_dir):
    inv = []
    for dp, _, fs in os.walk(run_dir):
        for f in sorted(fs):
            p = os.path.join(dp, f)
            inv.append({'file': os.path.relpath(p, run_dir), 'bytes': os.path.getsize(p),
                        'mtime': round(os.path.getmtime(p), 3)})
    return inv


def event_group(rc, T, H):
    """(group, kind) for a label window [T, T+H) of a run with an episode schedule (matrix v2).

    Group = the latest episode whose start lies before the window end (episode + its recovery),
    or 'baseline' before the first episode. Episodes are >= 10 s apart (> H), so no window
    overlaps two episodes."""
    eps = rc.get('episodes')
    if not eps:
        return None
    o = T - rc['traffic_start']
    cur = ('baseline', 'baseline')
    for e in sorted(eps, key=lambda e: e['start_s']):
        if e['start_s'] < o + H:
            cur = ('ep%d' % e['k'], e['kind'])
    return cur


def build(run_dirs, out_root, horizon=None, config_path=None, thresholds_path=None, monitor=None, echo=print):
    cfg = _read_json(config_path or DEFAULT_CONFIG)
    thr = load_thresholds(thresholds_path)
    H = horizon or cfg['horizon_s']
    step = cfg['decision_step_s']
    validate_feature_names(FEATURES)
    run_cfgs = []
    for rd in run_dirs:
        p = os.path.join(rd, 'run_config.json')
        run_cfgs.append(_read_json(p) if os.path.exists(p) else None)
    key = json.dumps({'runs': sorted(os.path.abspath(r) for r in run_dirs), 'H': H, 'cfg': cfg, 'thr': thr,
                      'schema': SCHEMA_VERSION, 'feature_definitions': FEATURE_DEFINITIONS_VERSION}, sort_keys=True)
    dataset_id = 'ds-%s-h%d' % (hashlib.sha256(key.encode()).hexdigest()[:12], H)
    out = os.path.join(out_root, dataset_id)
    os.makedirs(out, exist_ok=True)
    monitor = monitor or StorageMonitor(out_root, None, run_dir=out)
    monitor.preflight('dataset build %s' % dataset_id)

    meta = {'dataset_id': dataset_id, 'schema_version': SCHEMA_VERSION,
            'feature_definitions_version': FEATURE_DEFINITIONS_VERSION, 'created': time.time(), 'horizon_s': H,
            'decision_step_s': step, 'config': cfg, 'thresholds': thr,
            'status': 'building', 'final': False, 'runs': [], 'counts': {}, 'prevalence': {}}
    if thr.get('status') != 'APPROVED':
        meta['final_blocked_reason'] = 'SLA thresholds status is %s' % thr.get('status')
    missing_count = {n: 0 for n in FEATURES}
    counts = {'samples': 0, 'rejects': 0, 'by_reason': {}}
    prev = {}
    run_split = {}
    fs = gzip.open(os.path.join(out, 'samples.jsonl.gz'), 'wt')
    fr = gzip.open(os.path.join(out, 'rejects.jsonl.gz'), 'wt')
    stopped = None

    def reject(rid, T, cls, reason, extra=None):
        counts['rejects'] += 1
        counts['by_reason'][reason] = counts['by_reason'].get(reason, 0) + 1
        fr.write(json.dumps(dict({'run_id': rid, 'T': T, 'app_class': cls, 'reason': reason}, **(extra or {}))) + '\n')

    seen_runs = set()
    try:
        for rd, rc in zip(run_dirs, run_cfgs):
            if rc is None:
                reject(os.path.basename(rd), None, None, 'missing_run_config')
                continue
            rid = rc['run_id']
            st_path = os.path.join(rd, 'run_status.json')
            if os.path.exists(st_path):          # produced by dataset/runner.py: only accepted runs are used
                import run_validation as RV
                if not RV.is_accepted(rd):
                    reject(rid, None, None, 'run_not_validated',
                           {'dir': os.path.relpath(rd, ROOT), 'status': RV.run_status(rd)})
                    meta.setdefault('runs_rejected', []).append({'dir': os.path.relpath(rd, ROOT),
                                                                 'status': RV.run_status(rd)})
                    continue
            if rid in seen_runs:                 # e.g. two attempts of one planned run
                reject(rid, None, None, 'duplicate_run_id', {'dir': os.path.relpath(rd, ROOT)})
                meta.setdefault('runs_rejected', []).append({'dir': os.path.relpath(rd, ROOT),
                                                             'status': 'duplicate_run_id'})
                continue
            seen_runs.add(rid)
            split = assign_split(rc, cfg)
            run_split[rid] = split
            idx = TelemetryIndex(os.path.join(rd, 'normalized', 'telemetry.jsonl'))
            if idx.counts.get('schema_mismatch'):
                raise LeakageError('run %s: %d telemetry records with an unexpected schema version'
                                   % (rid, idx.counts['schema_mismatch']))
            vp = os.path.join(rd, 'gt_app', 'voip_packets.jsonl')
            bp = os.path.join(rd, 'gt_app', 'bulk_rx.jsonl')
            voip = list(iter_records(vp if os.path.exists(vp) else vp + '.gz')) if (
                os.path.exists(vp) or os.path.exists(vp + '.gz')) else []
            bulk = sorted((r['t'], r['rx_payload_bytes']) for r in (iter_records(bp if os.path.exists(bp) else bp + '.gz')
                          if (os.path.exists(bp) or os.path.exists(bp + '.gz')) else []))
            tw = (rc['traffic_start'] + cfg['warmup_s'], rc['traffic_end'])
            meta['runs'].append({'run_id': rid, 'dir': os.path.relpath(rd, ROOT), 'split': split,
                                 'attempt': rc.get('attempt'), 'assignment': rc.get('assignment'),
                                 'demand': rc.get('demand'), 'thresholds_at_run': rc.get('thresholds'),
                                 'scenario_family': rc.get('scenario_family'), 'seed': rc.get('seed'),
                                 'telemetry_records': idx.counts, 'inputs': _file_inventory(rd)})
            T = math.ceil(tw[0])
            while T + H <= tw[1] and stopped is None:
                for cls in CLASSES:
                    u = idx.actual_underlay(T, cls)
                    if u is None:
                        reject(rid, T, cls, 'no_applied_policy')
                        continue
                    vals, times, missing = idx.feature_vector(T, cls, u, cfg['lookbacks_s'])
                    validate_feature_times(T, times)
                    req_missing = [n for n in REQUIRED if vals.get(n) is None]
                    if req_missing:
                        reject(rid, T, cls, 'missing_required_feature', {'features': req_missing, 'underlay': u})
                        continue
                    if not idx.policy_stable(cls, u, T - cfg['policy_stability_pre_s'], T + H):
                        reject(rid, T, cls, 'policy_change_in_window', {'underlay': u})
                        continue
                    if cls == 'voip':
                        lab, lm = voip_label(voip, T, H, rc['demand']['voip_calls'], thr, tw)
                    else:
                        lab, lm = bulk_label(bulk, T, H, rc['demand']['bulk_mbit'], thr, tw)
                    if lm['label_window'][0] < T:
                        raise LeakageError('label window starts before T')
                    if lab is None:
                        reject(rid, T, cls, lm['label_reason'], {'underlay': u})
                        continue
                    for n in missing:
                        missing_count[n] += 1
                    eg = event_group(rc, T, H)
                    s = {'schema': SCHEMA_VERSION, 'dataset_id': dataset_id, 'sample_id': '%s|%.3f|%s' % (rid, T, cls),
                         'run_id': rid, 'scenario_family': rc.get('scenario_family'), 'seed': rc.get('seed'),
                         'split': split, 'T': T, 'horizon_s': H, 'app_class': cls, 'underlay': u,
                         'features': vals, 'feature_time': times, 'missing': {n: True for n in missing},
                         'label': lab, 'label_meta': lm,
                         # provenance/grouping only (never features): overlapping label windows of one
                         # degradation episode share an event group and are not independent events
                         'event_group': '%s|%s' % (rid, eg[0]) if eg else None,
                         'episode_kind': eg[1] if eg else None,
                         'is_target_class': (rc.get('target') or {}).get('class') == cls if rc.get('target') else None}
                    fs.write(json.dumps(s) + '\n')
                    counts['samples'] += 1
                    k = '%s|%s|%s' % (split, cls, u)
                    p = prev.setdefault(k, [0, 0])
                    p[0] += 1
                    p[1] += lab
                    if counts['samples'] % cfg.get('storage_check_every_samples', 500) == 0:
                        if monitor.check('dataset build %s' % dataset_id)['level'] == CRITICAL:
                            stopped = 'insufficient_storage'
                            break
                T += step
            if stopped:
                break
    finally:
        fs.close()
        fr.close()
    meta['counts'] = counts
    meta['prevalence'] = {k: {'n': n, 'violations': v, 'rate': v / n if n else None} for k, (n, v) in sorted(prev.items())}
    meta['status'] = 'stopped_insufficient_storage' if stopped else 'complete'
    meta['storage'] = {k: (monitor.last or {}).get(k) for k in ('level', 'avail_bytes', 'run_bytes')}
    _write_json(os.path.join(out, 'metadata.json'), meta)
    _write_json(os.path.join(out, 'missing_report.json'),
                {'total_samples': counts['samples'], 'missing_by_feature': missing_count})
    _write_json(os.path.join(out, 'splits.json'), run_split)
    with gzip.open(os.path.join(out, 'samples.jsonl.gz'), 'rt') as f:
        check_run_separation(json.loads(l) for l in f)
    echo('dataset %s: %d samples, %d rejects %s, status %s' % (dataset_id, counts['samples'], counts['rejects'],
                                                                counts['by_reason'], meta['status']))
    return out, meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--runs', nargs='+', required=True)
    ap.add_argument('--out', default=os.path.join(ROOT, 'results', 'datasets'))
    ap.add_argument('--horizon', type=int, default=None)
    ap.add_argument('--config', default=None, help='dataset config (default dataset/config/dataset_config.json)')
    ap.add_argument('--thresholds', default=None, help='SLA config (default dataset/config/sla_thresholds.json)')
    a = ap.parse_args()
    build(a.runs, a.out, a.horizon, config_path=a.config, thresholds_path=a.thresholds)


if __name__ == '__main__':
    main()
