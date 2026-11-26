#!/usr/bin/python3
"""Read-only audit of a built dataset. Writes nothing into the project; prints JSON to stdout."""
import collections
import glob
import gzip
import json
import os
import sys

ROOT = '/home/yazdan/Downloads/mpls'
sys.path.insert(0, os.path.join(ROOT, 'dataset'))
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
import ds_schema as S  # noqa: E402
import run_validation as RV  # noqa: E402
from rotation import iter_records  # noqa: E402

DS = os.path.join(ROOT, 'dataset/processed', sys.argv[1])
OUT = {}
with gzip.open(os.path.join(DS, 'samples.jsonl.gz'), 'rt') as f:
    SM = [json.loads(l) for l in f]
meta = json.load(open(os.path.join(DS, 'metadata.json')))
splits = json.load(open(os.path.join(DS, 'splits.json')))
plan = json.load(open(os.path.join(ROOT, 'dataset/config/plan_v2.json')))
plan = plan['runs'] if isinstance(plan, dict) else plan
cfg = meta['config']

# ---------- 1 runs
raw = sorted(glob.glob(os.path.join(ROOT, 'dataset/raw/v2/*__a*')))
st = {os.path.basename(d): RV.run_status(d) for d in raw}
man = {os.path.basename(d): RV.verify_manifest(d)[0] for d in raw}
acc = {os.path.basename(d): RV.is_accepted(d) for d in raw}
reval = [os.path.basename(d) for d in raw if (RV.read_json(os.path.join(d, 'run_status.json')) or {}).get('revalidation')]
per_run = collections.Counter(s['run_id'] for s in SM)
planned = {r['run_id'] for r in plan}
OUT['runs'] = {
    'attempt_dirs': len(raw), 'status': collections.Counter(st.values()), 'manifest_ok': sum(man.values()),
    'accepted': sum(acc.values()), 'revalidated': reval,
    'planned': len(planned), 'planned_in_dataset': len(planned & set(per_run)),
    'in_metadata': len(meta['runs']), 'samples_per_run': collections.Counter(per_run.values()),
    'total_samples': len(SM), 'rejects': meta['counts'],
}

# ---------- 2 splits
sp = collections.defaultdict(lambda: {'runs': set(), 'samples': 0, 'seeds': set()})
for s in SM:
    x = sp[s['split']]
    x['runs'].add(s['run_id']); x['samples'] += 1; x['seeds'].add(s['seed'])
OUT['splits'] = {k: {'runs': len(v['runs']), 'samples': v['samples'], 'seeds': sorted(v['seeds'])} for k, v in sp.items()}
run_splits = collections.defaultdict(set); grp_splits = collections.defaultdict(set); seed_splits = collections.defaultdict(set)
for s in SM:
    run_splits[s['run_id']].add(s['split']); grp_splits[s['event_group']].add(s['split']); seed_splits[s['seed']].add(s['split'])
cfg_split = {int(k): v for k, v in cfg['split_by_seed'].items()}
rcs = {}
for r in meta['runs']:
    rcs[r['run_id']] = json.load(open(os.path.join(ROOT, r['dir'], 'run_config.json')))

# independent recomputation of the 9 leakage checks
chk = {}
bad_t = [(s['sample_id'], n) for s in SM for n, t in s['feature_time'].items() if t and (t[0] > s['T'] or t[1] > s['T'])]
chk['L1 t_meas<=T and t_avail<=T'] = len(bad_t) == 0
names = set().union(*(s['features'].keys() for s in SM))
try:
    S.validate_feature_names(names); chk['L2 names catalogued, none forbidden'] = names == set(S.FEATURES)
except Exception as e:
    chk['L2 names catalogued, none forbidden'] = False
meta_like = [n for n in names if any(k in n for k in ('run', 'seed', 'split', 'scenario', 'family', 'event', 'episode', 'target', 'label', 'demand'))]
chk['L3 no provenance metadata among features'] = not meta_like
chk['L4 each run in one split'] = all(len(v) == 1 for v in run_splits.values())
chk['L5 each seed in one split, as configured'] = all(len(v) == 1 and next(iter(v)) == cfg_split[k] for k, v in seed_splits.items())
chk['L6 no event group crosses splits'] = all(len(v) == 1 for v in grp_splits.values())
chk['L7 label window starts at T, length H'] = all(s['label_meta']['label_window'][0] == s['T'] and
                                                   s['label_meta']['label_window'][1] - s['T'] == s['horizon_s'] for s in SM)
chk['L8 Option A: underlay == assigned underlay of class'] = all(rcs[s['run_id']]['assignment'][s['app_class']] == s['underlay'] for s in SM)
mz = 0
for s in SM:
    nulls = {n for n, v in s['features'].items() if v is None}
    if nulls != set(s['missing']):
        mz += 1
chk['L9 missing = null and flagged (no zero fill)'] = mz == 0
chk['extra: split field == seed mapping'] = all(s['split'] == cfg_split[s['seed']] for s in SM)
chk['extra: unique sample ids'] = len({s['sample_id'] for s in SM}) == len(SM)
OUT['leakage_checks'] = chk

# ---------- 3 labels
lab = collections.Counter((s['split'], s['label']) for s in SM)
OUT['labels'] = {'pos': sum(s['label'] for s in SM), 'neg': sum(1 - s['label'] for s in SM),
                 'by_split': {k: {'pos': lab[(k, 1)], 'neg': lab[(k, 0)], 'rate': round(lab[(k, 1)] / (lab[(k, 1)] + lab[(k, 0)]), 4)}
                              for k in ('train', 'validation', 'test')}}
combo = collections.Counter((s['app_class'], s['underlay'], s['split'], s['label']) for s in SM)
ev = collections.defaultdict(list)
for s in SM:
    ev[(s['run_id'], s['event_group'], s['app_class'])].append(s)
evc = collections.Counter()
for (rid, g, c), ss in ev.items():
    x = ss[0]
    pos = any(t['label'] for t in ss)
    kind = 'baseline' if x['episode_kind'] == 'baseline' else ('target' if x['is_target_class'] and x['episode_kind'] != 'none' else
                                                               ('normal' if x['episode_kind'] == 'none' else 'nontarget'))
    evc[(c, x['underlay'], x['split'], kind, pos)] += 1
tab = []
for c in ('voip', 'bulk'):
    for u in 'MIL':
        for sp_ in ('train', 'validation', 'test'):
            tab.append({'combo': '%s/%s' % (c, u), 'split': sp_, 'rows_pos': combo[(c, u, sp_, 1)], 'rows_neg': combo[(c, u, sp_, 0)],
                        'events_pos_total': sum(evc[(c, u, sp_, k, True)] for k in ('target', 'normal', 'baseline', 'nontarget')),
                        'target_ep_pos': evc[(c, u, sp_, 'target', True)], 'target_ep_neg': evc[(c, u, sp_, 'target', False)],
                        'nontarget_or_normal_pos': evc[(c, u, sp_, 'nontarget', True)] + evc[(c, u, sp_, 'normal', True)] + evc[(c, u, sp_, 'baseline', True)]})
OUT['combo_table'] = tab
# positives outside target episodes
OUT['positive_rows_by_episode_type'] = collections.Counter(
    ('target' if s['is_target_class'] and s['episode_kind'] not in ('none', 'baseline') else s['episode_kind'] if s['episode_kind'] in ('none', 'baseline') else 'nontarget')
    for s in SM if s['label'])
OUT['events_total'] = {'groups': len(ev), 'positive': sum(1 for v in ev.values() if any(t['label'] for t in v))}
# distinct positive events per split (all kinds)
OUT['pos_events_by_split'] = collections.Counter(v[0]['split'] for v in ev.values() if any(t['label'] for t in v))

# ---------- 4 features
OUT['features'] = [(n, m['definition'], m['unit'], m['source'], m['tier'], 'R' if m['required'] else 'O') for n, m in S.FEATURES.items()]
OUT['non_feature_fields'] = sorted(k for k in SM[0] if k != 'features')
OUT['missing_by_feature'] = {n: c for n, c in json.load(open(os.path.join(DS, 'missing_report.json')))['missing_by_feature'].items() if c}
ages = sorted(s['features']['p_age_s'] for s in SM)
OUT['p_age_s'] = {'min': ages[0], 'p50': ages[len(ages) // 2], 'p99': ages[int(len(ages) * .99)], 'max': ages[-1],
                  'n_gt_4': sum(a > 4 for a in ages)}

# blackout verification against raw telemetry
bo = {}
for rid in ('v2-C-VM-MI-c2-r8-s1-k1', 'v2-X-VM-MI-c2-r5-s3-k0'):
    rd = os.path.join(ROOT, [r['dir'] for r in meta['runs'] if r['run_id'] == rid][0])
    pr = sorted((r for r in iter_records(os.path.join(rd, 'normalized/telemetry.jsonl'))
                 if r.get('source') == 'probe' and r['entity']['underlay'] == 'M' and r.get('kind') == 'sample'),
                key=lambda r: r['t_end'])
    ss = sorted((s for s in SM if s['run_id'] == rid and s['underlay'] == 'M'), key=lambda s: s['T'])
    res = {'samples_M': len(ss), 'loss1': 0, 'loss1_ok_rtt_from_last_valid': 0, 'age_monotone_in_blackout': True,
           'blackout_T_runs': [], 'loss1_labels_pos': 0, 'mismatch': []}
    prev_age = None
    for s in ss:
        T, fv = s['T'], s['features']
        av = [r for r in pr if r['t_avail'] <= T]
        lastv = [r for r in av if r.get('valid')][-1]
        lastr = av[-1]
        exp_unknown = lastr['values']['lost_unknown'] / lastr['values']['sent']
        if abs(fv['p_loss_unknown_ratio_last'] - exp_unknown) > 1e-9 or fv['p_rtt_median_ms_last'] != lastv['values']['rtt_median_ms'] \
                or abs(fv['p_age_s'] - (T - lastv['t_end'])) > 1e-6:
            res['mismatch'].append(T)
        if fv['p_loss_unknown_ratio_last'] == 1.0:
            res['loss1'] += 1
            res['loss1_labels_pos'] += s['label']
            res['loss1_ok_rtt_from_last_valid'] += (fv['p_rtt_median_ms_last'] == lastv['values']['rtt_median_ms']
                                                    and fv['p_jitter_fwd_ms_last'] == lastv['values']['jitter_rfc3550_fwd_ms']
                                                    and s['feature_time']['p_rtt_median_ms_last'][0] == lastv['t_end'])
            if prev_age is not None and fv['p_age_s'] <= prev_age:
                res['age_monotone_in_blackout'] = False
            prev_age = fv['p_age_s']
            res['blackout_T_runs'].append((round(T - rcs[rid]['traffic_start']), fv['p_age_s'], s['app_class']))
        else:
            prev_age = None
    res['blackout_T_runs'] = res['blackout_T_runs'][:3] + ['...'] + res['blackout_T_runs'][-3:]
    bo[rid] = res
OUT['blackout'] = bo

# schedule-proxy check: c_seconds_since_policy_change vs time into run
diffs, pos_by_bin, pos_by_t = [], collections.Counter(), collections.Counter()
nb, nt = collections.Counter(), collections.Counter()
for s in SM:
    o = s['T'] - rcs[s['run_id']]['traffic_start']
    c = s['features']['c_seconds_since_policy_change']
    if c is not None:
        diffs.append(c - o)
    b = int(o // 5) * 5
    nt[b] += 1; pos_by_t[b] += s['label']
diffs.sort()
OUT['schedule_proxy'] = {
    'c_seconds_since_policy_change_minus_time_in_run': {'min': round(diffs[0], 2), 'p50': round(diffs[len(diffs) // 2], 2), 'max': round(diffs[-1], 2)},
    'c_policy_changes_60_values': collections.Counter(s['features']['c_policy_changes_60'] for s in SM),
    'c_policy_applied_values': collections.Counter(s['features']['c_policy_applied'] for s in SM),
    'positive_rate_by_time_in_run_5s': {b: round(pos_by_t[b] / nt[b], 3) for b in sorted(nt)},
}
# constant / near-constant features
const = {}
for n in S.FEATURES:
    vals = {s['features'][n] for s in SM}
    if len(vals) <= 3:
        const[n] = sorted(vals, key=str)
OUT['low_cardinality_features'] = const
print(json.dumps(OUT, indent=1, default=lambda o: sorted(o) if isinstance(o, set) else str(o)))
