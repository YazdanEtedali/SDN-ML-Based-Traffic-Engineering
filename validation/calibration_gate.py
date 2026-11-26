#!/usr/bin/python3
"""Calibration gate for matrix v2 (no root needed). Builds the calibration runs with SLA v2 and checks:

 C1 all calibration runs validated
 C2 baseline windows (before the first episode) compliant for both classes in every run
 C3 VoIP RTT violation (> 140 ms) observed in a severe delay episode, with clear margin (mean RTT >= 170 ms)
 C4 VoIP directional loss violation (> 1%) observed
 C5 Bulk violation (receiver goodput < 0.9 x demand) observed
 C6 impairments isolated: the non-target class (other underlay) has no violation in any run
 C7 VoIP moderate episodes stay clearly compliant (no violation; mean RTT <= 120 ms)
 C8 no reordering introduced (VoIP reordered == 0 in delay-changing runs)
 C9 every run with a severe episode for the target class shows the impairment in the target class's
    ground truth (RTT up, loss up, or goodput down vs its baseline)

  python3 -B validation/calibration_gate.py --runs <dirs> --out <dir>
"""

import argparse
import gzip
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'dataset'))
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
import builder as B  # noqa: E402
import run_validation as RV  # noqa: E402

THR = os.path.join(ROOT, 'dataset', 'config', 'sla_thresholds_v2.json')
CFG = os.path.join(ROOT, 'dataset', 'config', 'dataset_config_v2.json')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--runs', nargs='+', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    checks = []

    def chk(cid, name, ok, detail=''):
        checks.append({'id': cid, 'check': name, 'status': 'PASS' if ok else 'FAIL', 'detail': str(detail)[:500]})
        print('  [%s] %s %s: %s' % ('PASS' if ok else 'FAIL', cid, name, str(detail)[:300]), flush=True)

    st = {os.path.basename(d): RV.run_status(d) for d in a.runs}
    chk('C1', 'all calibration runs validated', all(v == 'validated' for v in st.values()), st)
    ok_dirs = [d for d in a.runs if RV.is_accepted(d)]
    out, meta = B.build(ok_dirs, a.out, config_path=CFG, thresholds_path=THR, echo=print)
    with gzip.open(os.path.join(out, 'samples.jsonl.gz'), 'rt') as f:
        S = [json.loads(l) for l in f]
    base = [s for s in S if s['event_group'] and s['event_group'].endswith('|baseline')]
    chk('C2', 'baseline windows compliant (both classes, all runs)', base and not any(s['label'] for s in base),
        '%d baseline samples, %d violations' % (len(base), sum(s['label'] for s in base)))
    v = [s for s in S if s['app_class'] == 'voip' and s['is_target_class']]
    sev_d = [s for s in v if 'delay_severe' in (s['episode_kind'] or '') and 'rtt_mean' in s['label_meta'].get('violated', [])]
    mx = max([s['label_meta']['rtt_mean_ms'] for s in v] or [0])
    chk('C3', 'VoIP RTT violation > 140 ms with margin', sev_d and mx >= 170,
        '%d RTT-violating windows; max window mean RTT %.1f ms' % (len(sev_d), mx))
    lv = [s for s in v if any(x.startswith('loss') for x in s['label_meta'].get('violated', []))]
    ml = max([max(s['label_meta'].get('loss_ab', 0), s['label_meta'].get('loss_ba', 0)) for s in v] or [0])
    chk('C4', 'VoIP directional loss violation > 1%', bool(lv), '%d loss-violating windows; max loss %.3f' % (len(lv), ml))
    bv = [s for s in S if s['app_class'] == 'bulk' and s['is_target_class'] and s['label'] == 1]
    mg = min([s['label_meta']['goodput_mbit'] / s['label_meta']['demand_mbit'] for s in S if s['app_class'] == 'bulk'] or [1])
    chk('C5', 'Bulk violation (goodput < 0.9 x demand)', bool(bv), '%d violating windows; min goodput/demand %.2f' % (len(bv), mg))
    nt = [s for s in S if s['is_target_class'] is False and s['label'] == 1]
    chk('C6', 'non-target class unaffected (impairment isolated to target underlay)', not nt,
        '%d non-target violations %s' % (len(nt), sorted({(s['run_id'], s['app_class']) for s in nt})[:5]))
    mod = [s for s in v if (s['episode_kind'] or '') in ('delay_moderate', 'loss_moderate_ABBA', 'congestion_moderate')]
    mmax = max([s['label_meta']['rtt_mean_ms'] for s in mod] or [0])
    chk('C7', 'VoIP moderate episodes clearly compliant', not any(s['label'] for s in mod) and mmax <= 120,
        '%d moderate windows, %d violations, max mean RTT %.1f ms' % (len(mod), sum(s['label'] for s in mod), mmax))
    reo = {}
    for d in ok_dirs:
        rc = RV.read_json(os.path.join(d, 'run_config.json'))
        if any(a_[1] == 'delay' for a_ in json.load(open(os.path.join(d, 'gt_scenario', 'schedule.json')))):
            vs = RV.read_json(os.path.join(d, 'gt_app', 'voip_summary.json'))
            reo[rc['run_id']] = {k: x['reordered'] for k, x in vs['directions'].items()}
    chk('C8', 'no reordering in runs with delay changes', reo and all(x == 0 for r in reo.values() for x in r.values()), reo)
    eff = {}
    for d in ok_dirs:
        rc = RV.read_json(os.path.join(d, 'run_config.json'))
        cls = rc['target']['class']
        mine = [s for s in S if s['run_id'] == rc['run_id'] and s['app_class'] == cls]
        b = [s for s in mine if s['event_group'].endswith('|baseline')]
        e = [s for s in mine if (s['episode_kind'] or '') not in ('baseline', 'none') and
             ('severe' in (s['episode_kind'] or ''))]
        def probe_max(xs):
            r = [x['features'].get('p_rtt_median_ms_last') for x in xs if x['features'].get('p_rtt_median_ms_last') is not None]
            l = [x['features'].get('p_loss_total_ratio_mean_10') for x in xs
                 if x['features'].get('p_loss_total_ratio_mean_10') is not None]
            return (max(r) if r else None, max(l) if l else None)
        pb, pe = probe_max(b), probe_max(e)
        probe_effect = bool(pe[0] and pb[0] and (pe[0] > pb[0] + 30 or (pe[1] or 0) > (pb[1] or 0) + 0.01))
        if cls == 'voip':
            f = lambda s: (s['label_meta']['rtt_mean_ms'], max(s['label_meta']['loss_ab'], s['label_meta']['loss_ba']))  # noqa
            br, bl = max(f(s)[0] for s in b), max(f(s)[1] for s in b)
            er, el = max(f(s)[0] for s in e), max(f(s)[1] for s in e)
            eff[rc['run_id']] = {'baseline_rtt_max': round(br, 1), 'severe_rtt_max': round(er, 1),
                                 'baseline_loss_max': round(bl, 4), 'severe_loss_max': round(el, 4),
                                 'probe_rtt_max_base_vs_severe': (pb[0], pe[0]), 'probe_loss_mean10_max': (pb[1], pe[1]),
                                 'effect': er > br + 30 or el > bl + 0.01}
        else:
            g = lambda s: s['label_meta']['goodput_mbit']  # noqa
            eff[rc['run_id']] = {'baseline_goodput_min': round(min(g(s) for s in b), 3),
                                 'severe_goodput_min': round(min(g(s) for s in e), 3),
                                 'demand': rc['demand']['bulk_mbit'],
                                 'probe_rtt_max_base_vs_severe': (pb[0], pe[0]), 'probe_loss_mean10_max': (pb[1], pe[1]),
                                 'app_effect': min(g(s) for s in e) < 0.95 * min(g(s) for s in b),
                                 'effect': min(g(s) for s in e) < 0.95 * min(g(s) for s in b) or probe_effect}
    chk('C9', 'severe impairment visible on the target underlay (VoIP: app ground truth; Bulk: goodput or probes)',
        eff and all(x['effect'] for x in eff.values()), eff)
    rep = {'checks': checks, 'dataset': out, 'samples': len(S), 'violations': sum(s['label'] for s in S),
           'per_run': {r: {'n': sum(1 for s in S if s['run_id'] == r), 'viol': sum(s['label'] for s in S if s['run_id'] == r)}
                       for r in sorted({s['run_id'] for s in S})}, 'effects': eff}
    RV.write_json(os.path.join(a.out, 'calibration_gate.json'), rep)
    n = sum(c['status'] == 'PASS' for c in checks)
    print('Calibration gate: %d/%d PASS' % (n, len(checks)))
    return 0 if n == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
