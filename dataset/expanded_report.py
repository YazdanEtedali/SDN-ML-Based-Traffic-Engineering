#!/usr/bin/python3
"""Quality report for the expanded dataset v2 (no root).

  python3 -B dataset/expanded_report.py --raw dataset/raw/v2 --plan dataset/config/plan_v2.json \
      --dataset dataset/processed/<id> --t0 <epoch> --out EXPANDED_DATASET_V2_REPORT.md
"""

import argparse
import collections
import glob
import gzip
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
import run_validation as RV  # noqa: E402
from ds_schema import FEATURES, validate_feature_names  # noqa: E402
from pilot_report import raw_line_count  # noqa: E402

COMBOS = [('voip', 'M'), ('voip', 'I'), ('voip', 'L'), ('bulk', 'M'), ('bulk', 'I'), ('bulk', 'L')]
SPLITS = ['train', 'validation', 'test']
META_KEYS = ('run_id', 'seed', 'scenario', 'family', 'event_group', 'episode', 'split', 'target', 'demand')


def pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q / 100.0 * (len(xs) - 1))))]


def dist(xs, fmt='%.1f'):
    if not xs:
        return 'n/a'
    return ' / '.join(fmt % pct(xs, q) for q in (5, 50, 95)) + ' / max ' + fmt % max(xs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--raw', default=os.path.join(ROOT, 'dataset', 'raw', 'v2'))
    ap.add_argument('--plan', default=os.path.join(ROOT, 'dataset', 'config', 'plan_v2.json'))
    ap.add_argument('--dataset', required=True)
    ap.add_argument('--t0', type=float, required=True, help='task start epoch (wall-clock budget origin)')
    ap.add_argument('--calibration', default=None, help='calibration_gate.json')
    ap.add_argument('--pipeline', default=None, help='pipeline summary.txt')
    ap.add_argument('--out', default=os.path.join(ROOT, 'EXPANDED_DATASET_V2_REPORT.md'))
    a = ap.parse_args()
    plan = json.load(open(a.plan))['runs']
    meta = RV.read_json(os.path.join(a.dataset, 'metadata.json'))
    with gzip.open(os.path.join(a.dataset, 'samples.jsonl.gz'), 'rt') as f:
        S = [json.loads(l) for l in f]
    with gzip.open(os.path.join(a.dataset, 'rejects.jsonl.gz'), 'rt') as f:
        Rj = [json.loads(l) for l in f]
    pspec = {r['run_id']: r for r in plan}

    # ---------------- runs
    runs, acc_dirs = [], {}
    for r in plan:
        for d in sorted(glob.glob(os.path.join(a.raw, r['run_id'] + '__a*'))):
            st = RV.read_json(os.path.join(d, 'run_status.json')) or {}
            ok = RV.is_accepted(d)
            if ok:
                acc_dirs[r['run_id']] = d
            runs.append({'run_id': r['run_id'], 'dir': d, 'status': st.get('status'), 'accepted': ok,
                         'error': st.get('error'), 'bytes': st.get('run_dir_bytes') or RV.dir_bytes(d),
                         't': (st.get('t_start'), st.get('t_end')),
                         'failed': [c['check'] for c in st.get('validation', []) if not c['ok']]})
    started = {r['run_id'] for r in runs}
    not_started = [r['run_id'] for r in plan if r['run_id'] not in started]
    tel_lines = tel_uni = 0
    for d in acc_dirs.values():
        p = os.path.join(d, 'normalized', 'telemetry.jsonl')
        tel_lines += raw_line_count(p)
        from rotation import iter_records
        tel_uni += sum(1 for _ in iter_records(p))

    # ---------------- samples
    def cu(s):
        return (s['app_class'], s['underlay'])
    cnt = collections.defaultdict(lambda: [0, 0])
    cnt_split = collections.defaultdict(lambda: [0, 0])
    for s in S:
        cnt[cu(s)][0] += 1
        cnt[cu(s)][1] += s['label']
        cnt_split[(cu(s), s['split'])][0] += 1
        cnt_split[(cu(s), s['split'])][1] += s['label']
    # independent events: (run, event group, class) -> any positive
    ev = collections.defaultdict(list)
    for s in S:
        ev[(s['run_id'], s['event_group'], s['app_class'])].append(s)
    events = []
    for (rid, g, c), xs in ev.items():
        x0 = xs[0]
        events.append({'run_id': rid, 'group': g.split('|')[-1], 'class': c, 'underlay': x0['underlay'],
                       'split': x0['split'], 'target': x0['is_target_class'], 'kind': x0['episode_kind'],
                       'type': pspec.get(rid, {}).get('scenario_type'),
                       'positive': any(x['label'] for x in xs), 'n': len(xs),
                       'reasons': sorted({v for x in xs for v in x['label_meta'].get('violated', [])})})
    ev_tab = collections.defaultdict(lambda: collections.Counter())
    for e in events:
        if e['group'] == 'baseline':
            k = 'baseline'
        elif e['kind'] == 'none':
            k = 'normal_episode'
        elif e['target']:
            k = 'target_episode'
        else:
            k = 'nontarget_episode'
        ev_tab[((e['class'], e['underlay']), e['split'])][(k, e['positive'])] += 1

    # ---------------- distributions (per combination, label windows)
    D = collections.defaultdict(lambda: collections.defaultdict(list))
    for s in S:
        m = s['label_meta']
        k = cu(s)
        if s['app_class'] == 'voip':
            D[k]['rtt'].append(m['rtt_mean_ms'])
            D[k]['jit_ab'].append(m['jitter_ab_ms'])
            D[k]['jit_ba'].append(m['jitter_ba_ms'])
            D[k]['loss_ab'].append(100 * m['loss_ab'])
            D[k]['loss_ba'].append(100 * m['loss_ba'])
        else:
            D[k]['gp_ratio'].append(m['goodput_mbit'] / m['demand_mbit'])

    # ---------------- leakage checks
    L_checks = []
    fut = sum(1 for s in S for t in s['feature_time'].values() if t and (t[1] > s['T'] or t[0] > s['T']))
    L_checks.append(('every feature has t_meas <= T and t_avail <= T', fut == 0, '%d violations' % fut))
    names = sorted({n for s in S for n in s['features']})
    try:
        validate_feature_names(names)
        okn = set(names) <= set(FEATURES)
    except Exception as e:  # noqa
        okn = False
    L_checks.append(('feature names catalogued and none forbidden (ds_schema)', okn, '%d feature names' % len(names)))
    mk = [n for n in names if any(k in n for k in META_KEYS)]
    L_checks.append(('no provenance/grouping metadata among features', not mk, mk))
    rs = collections.defaultdict(set)
    for s in S:
        rs[s['run_id']].add(s['split'])
    L_checks.append(('each run in exactly one split', all(len(v) == 1 for v in rs.values()), ''))
    seed_split = collections.defaultdict(set)
    for s in S:
        seed_split[s['seed']].add(s['split'])
    L_checks.append(('each seed in exactly one split (1,2 train; 3 validation; 4 test)',
                     all(len(v) == 1 for v in seed_split.values()), {k: sorted(v) for k, v in seed_split.items()}))
    gs = collections.defaultdict(set)
    for s in S:
        gs[s['event_group']].add(s['split'])
    L_checks.append(('no event group crosses splits', all(len(v) == 1 for v in gs.values()), ''))
    lw = sum(1 for s in S if s['label_meta']['label_window'][0] < s['T'])
    L_checks.append(('label windows start at T (future only)', lw == 0, '%d' % lw))
    ou = sum(1 for s in S if pspec.get(s['run_id']) and s['underlay'] != pspec[s['run_id']]['assignment'][s['app_class']])
    L_checks.append(('samples only for the used underlay (Option A, no counterfactual labels)', ou == 0, '%d' % ou))
    nz = sum(1 for s in S for n, v in s['features'].items() if v is None and n not in s['missing'])
    L_checks.append(('missing values are null and flagged (never zero-filled)', nz == 0, '%d' % nz))
    dup = len(S) - len({s['sample_id'] for s in S})

    # ---------------- write
    now = time.time()
    O = ['# Expanded Dataset v2: Quality Report', '',
         'Dataset `%s` built from `%s` with SLA **`%s` (%s)** and dataset config `%s`. Generated %s.' % (
             meta['dataset_id'], os.path.relpath(a.raw, ROOT), meta['thresholds']['version'],
             meta['thresholds']['status'], meta['config']['version'], time.strftime('%F %T')), '',
         '## 1. Runs and wall-clock', '',
         '- Task start %s; report generated %s; **elapsed %.1f min** (budget 240 min).' % (
             time.strftime('%T', time.localtime(a.t0)), time.strftime('%T', time.localtime(now)), (now - a.t0) / 60),
         '- Planned %d; started %d; validated (accepted) %d; failed/incomplete attempts %d; not started (deadline) %d.' % (
             len(plan), len(started), len(acc_dirs), sum(1 for r in runs if not r['accepted']), len(not_started))]
    if a.pipeline and os.path.exists(a.pipeline):
        import re
        m = re.search(r'=== end (\d\d):(\d\d):(\d\d)', open(a.pipeline).read())
        if m:
            lt = time.localtime(a.t0)
            pend = time.mktime(lt[:3] + tuple(int(x) for x in m.groups()) + lt[6:])
            if pend < a.t0:
                pend += 86400
            O.append('- Data-collection pipeline ended %s: **pipeline elapsed %.1f min** (the figure above also '
                     'includes dataset building and reporting).' % (':'.join(m.groups()), (pend - a.t0) / 60))
    for r in runs:
        if not r['accepted']:
            O.append('  - FAILED `%s`: %s %s' % (os.path.basename(r['dir']), r['error'], r['failed']))
    for r in runs:
        for rv in (RV.read_json(os.path.join(r['dir'], 'run_status.json')) or {}).get('revalidation', []):
            O.append('  - REVALIDATED `%s` (%s -> %s, previously failed %s): %s' % (
                os.path.basename(r['dir']), rv['previous_status'], r['status'], rv['previous_failed_checks'],
                rv['reason']))
    if not_started:
        O.append('  - Not started: %s' % ', '.join(not_started))
    if a.pipeline and os.path.exists(a.pipeline):
        O += ['', '```', open(a.pipeline).read().strip()[-3000:].split('\n', 1)[-1], '```']
    tot = sum(r['bytes'] for r in runs)
    st = os.statvfs(ROOT)
    O += ['', '## 2. Samples and labels', '',
          'Total %d samples, %d violations (%.3f). Rejected decision points: %d %s. Duplicate sample ids: %d.' % (
              len(S), sum(s['label'] for s in S), sum(s['label'] for s in S) / max(1, len(S)), len(Rj),
              dict(collections.Counter(r['reason'] for r in Rj)), dup), '',
          '| Class | Underlay | Samples | Normal (0) | Violation (1) | Rate | ' + ' | '.join(
              '%s n / viol / rate' % x for x in SPLITS) + ' |', '|---|---|---|---|---|---|' + '---|' * len(SPLITS)]
    for k in COMBOS:
        n, v = cnt[k]
        row = '| %s | %s | %d | %d | %d | %.3f |' % (k[0], k[1], n, n - v, v, v / n if n else 0)
        for sp in SPLITS:
            a_, b_ = cnt_split[(k, sp)]
            row += ' %d / %d / %s |' % (a_, b_, ('%.3f' % (b_ / a_)) if a_ else '-')
        O.append(row)
    O += ['', '## 3. Independent events (episode level)', '',
          'An event = one (run, episode incl. its recovery, class) group; all its overlapping 5 s label windows count '
          'once. **Positive** = at least one violating window. Target episodes impair the class\'s own underlay; '
          'non-target episodes are the concurrent class on another (unimpaired) underlay; normal episodes are the '
          'same time slots in normal runs.', '',
          '| Class | Underlay | Split | Target episodes pos / neg | Normal-run episodes pos / neg | Baseline pos / neg | Non-target episodes pos / neg |',
          '|---|---|---|---|---|---|---|']
    cov_fail, test_pos = [], {}
    for k in COMBOS:
        for sp in SPLITS:
            c = ev_tab[(k, sp)]
            f = lambda kk: '%d / %d' % (c[(kk, True)], c[(kk, False)])  # noqa
            O.append('| %s | %s | %s | %s | %s | %s | %s |' % (k[0], k[1], sp, f('target_episode'), f('normal_episode'),
                                                               f('baseline'), f('nontarget_episode')))
            if sp == 'test':
                test_pos[k] = c[('target_episode', True)]
        if sum(ev_tab[(k, sp)][('target_episode', True)] for sp in SPLITS) == 0:
            cov_fail.append(k)
    reasons = collections.Counter((e['class'], e['underlay'], r) for e in events if e['positive'] for r in e['reasons'])
    O += ['', 'Violated conditions in positive events: %s' % ', '.join(
        '%s/%s %s: %d' % (c, u, r, n) for (c, u, r), n in sorted(reasons.items())), '',
          '### 3.1 Positive target events by scenario type', '', '| Class | Underlay | N | D | L | C | X |',
          '|---|---|---|---|---|---|---|']
    for k in COMBOS:
        O.append('| %s | %s | ' % k + ' | '.join('%d/%d' % (
            sum(1 for e in events if (e['class'], e['underlay']) == k and e['type'] == t and e['group'] != 'baseline'
                and e['positive']),
            sum(1 for e in events if (e['class'], e['underlay']) == k and e['type'] == t and e['group'] != 'baseline'))
            for t in 'NDLCX') + ' |')
    O += ['', 'Cells: positive / total episode groups (class on its own underlay, all splits).', '',
          '## 4. Distributions (per label window: p5 / p50 / p95 / max)', '',
          '| Class | Underlay | Mean RTT ms | Jitter AB ms | Jitter BA ms | Loss AB % | Loss BA % | Goodput / demand |',
          '|---|---|---|---|---|---|---|---|']
    for k in COMBOS:
        d = D[k]
        O.append('| %s | %s | %s | %s | %s | %s | %s | %s |' % (
            k[0], k[1], dist(d['rtt']), dist(d['jit_ab']), dist(d['jit_ba']), dist(d['loss_ab'], '%.2f'),
            dist(d['loss_ba'], '%.2f'), dist(d['gp_ratio'], '%.2f')))
    miss = RV.read_json(os.path.join(a.dataset, 'missing_report.json')) or {}
    mf = {k: v for k, v in (miss.get('missing_by_feature') or {}).items() if v}
    O += ['', '## 5. Missing, rejected, duplicates', '',
          '- Rejected decision points: %d %s.' % (len(Rj), dict(collections.Counter(r['reason'] for r in Rj))),
          '- Optional features missing (null, flagged): %s.' % (mf or 'none'),
          '- Telemetry records: %d raw lines, %d unique after rid de-duplication (%d duplicates).' % (
              tel_lines, tel_uni, tel_lines - tel_uni),
          '- Duplicate sample ids: %d.' % dup, '',
          '## 6. Storage', '',
          '- Run directories: %.1f MB total (%d attempts; %.2f MB per run). Dataset output: %.2f MB.' % (
              tot / 1e6, len(runs), tot / max(1, len(runs)) / 1e6, RV.dir_bytes(a.dataset) / 1e6),
          '- Free space now: %.2f GB (WARNING 1.5 GB / CRITICAL 0.75 GB unchanged).' % (st.f_bavail * st.f_frsize / 1e9),
          '', '## 7. Leakage and integrity checks', '', '| Check | Result | Detail |', '|---|---|---|']
    for name, ok, det in L_checks:
        O.append('| %s | %s | %s |' % (name, 'PASS' if ok else 'FAIL', str(det)[:200]))
    if a.calibration and os.path.exists(a.calibration):
        cg = json.load(open(a.calibration))
        O += ['', '## 8. Calibration gate', '', '| Id | Check | Status | Detail |', '|---|---|---|---|']
        for c in cg['checks']:
            O.append('| %s | %s | %s | %s |' % (c['id'], c['check'], c['status'], c['detail'].replace('|', '/')[:300]))
    O += ['', '## 9. Coverage and readiness', '']
    O.append('- Combinations with **no genuine positive target event** (coverage failure): %s.' % (
        ', '.join('%s/%s' % k for k in cov_fail) if cov_fail else 'none'))
    O.append('- Positive target events in the **test** split (seed 4) per combination: %s.' % (
        ', '.join('%s/%s %d' % (k[0], k[1], v) for k, v in test_pos.items())))
    RV.write_json(os.path.splitext(a.out)[0] + '.json', {
        'samples': len(S), 'violations': sum(s['label'] for s in S), 'events': events, 'leakage': L_checks,
        'coverage_failures': cov_fail, 'test_positive_events': {'%s|%s' % k: v for k, v in test_pos.items()},
        'runs': runs, 'not_started': not_started})
    with open(a.out, 'w') as f:
        f.write('\n'.join(O) + '\n')
    print('report %s: %d samples, %d violations; coverage failures %s; test positives %s' % (
        a.out, len(S), sum(s['label'] for s in S), cov_fail, test_pos))


if __name__ == '__main__':
    main()
