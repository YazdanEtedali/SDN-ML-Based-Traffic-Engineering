#!/usr/bin/python3
"""Runner integration test on the real P2 topology (root). Short 40 s runs; writes to
results/runner_selftest/<ts>/ (never to the pilot directory).

  sudo /usr/bin/python3 -B /home/yazdan/Downloads/mpls/validation/runner_integration.py

R1  scenario mechanisms: S2 (step on a used underlay), S4 (cross-traffic), S5 (LTE rate trace)
    -> each run validated, actions applied on time, environment clean afterwards
R2  generators on the real topology: nominal VoIP loss ~0, VoIP RTT ~ base RTT, Bulk receiver goodput ~ demand
R3  no state leaks between runs: probe RTT in the first seconds of every run == nominal base RTT
R4  resume / duplicate protection: re-running the plan skips validated runs, creates no directory
R5  failure recovery: injected failure -> status failed, data kept, environment clean; retry -> new
    attempt validated, failed attempt untouched
R6  storage CRITICAL (injected statvfs) -> run stopped, status incomplete_storage, files closed, plan stops
R7  builder on the validated self-test runs: samples, run-level split, no future data, rejected runs reported
"""

import gzip
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in ('dataset', 'telemetry', 'topology', 'traffic'):
    sys.path.insert(0, os.path.join(ROOT, p))
import experiments as E  # noqa: E402
import run_validation as RV  # noqa: E402
import underlays as U  # noqa: E402
from rotation import iter_records  # noqa: E402

PY = '/usr/bin/python3'
RUNNER = os.path.join(ROOT, 'dataset', 'runner.py')
BASE_RTT = {u: sum(U.NOMINAL[u][d]['delay_ms'] for d in ('AB', 'BA')) for u in U.UNDERLAYS}
checks = []


def check(test, name, ok, detail=''):
    checks.append({'test': test, 'check': name, 'status': 'PASS' if ok else 'FAIL', 'detail': str(detail)[:400]})
    print('  [%s] %s %s: %s' % ('PASS' if ok else 'FAIL', test, name, str(detail)[:200]), flush=True)


def run_runner(out, matrix, only, *extra):
    cmd = [PY, '-B', RUNNER, '--plan', 'pilot', '--out', out, '--matrix', matrix, '--only'] + only + list(extra)
    t = time.time()
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    with open(os.path.join(os.path.dirname(out), 'console_%s.log' % os.path.basename(out)), 'a') as f:
        f.write('$ %s\n%s\n' % (' '.join(cmd), p.stdout))
    return p.returncode, p.stdout, time.time() - t


def dirs(out, rid):
    return sorted(os.path.join(out, d) for d in os.listdir(out) if d.startswith(rid + '__a')) if os.path.isdir(out) else []


def main():
    if os.geteuid() != 0:
        print('run with sudo')
        return 1
    ts = time.strftime('%Y%m%d_%H%M%S')
    base = os.path.join(ROOT, 'results', 'runner_selftest', ts)
    os.makedirs(base)
    m = E.load_matrix()
    m.update(run_duration_s=40, lead_in_s=12, scenario_s=16, tail_s=12, version='selftest-short')
    m['families']['S2']['hold_s'] = [6, 8]
    m['families']['S4']['step_s'] = [3, 5]
    m['families']['S5']['step_s'] = [2, 4]
    mp = os.path.join(base, 'matrix_selftest.json')
    RV.write_json(mp, m)
    runs = {r['run_id']: r for r in E.enumerate_runs(m, pilot=True)}
    sel = ['S2-vM-bI-c2-r5-s1', 'S4-vI-bL-c2-r5-s1', 'S5-vL-bM-c2-r5-s1']
    sched = {r: E.schedule(runs[r], m) for r in sel}
    print('selftest schedules: %s' % json.dumps(sched)[:600], flush=True)

    # ---- R1 / R2 / R3
    out = os.path.join(base, 'mech')
    rc, so, dt = run_runner(out, mp, sel)
    print(so[-1500:], flush=True)
    check('R1', 'runner exit code 0 for 3 scenario runs', rc == 0, 'rc=%s, %.0f s' % (rc, dt))
    valid = []
    for rid in sel:
        ds = dirs(out, rid)
        st = RV.read_json(os.path.join(ds[-1], 'run_status.json')) if ds else {}
        bad = [c for c in st.get('validation', []) if not c['ok']]
        check('R1', '%s validated' % rid, st.get('status') == 'validated' and RV.is_accepted(ds[-1]),
              '%s; failed checks %s; error %s' % (st.get('status'), [(c['check'], c['detail']) for c in bad],
                                                  st.get('error')))
        if st.get('status') == 'validated':
            valid.append(ds[-1])
            acts = RV.read_lines(os.path.join(ds[-1], 'gt_scenario', 'actions.jsonl'))
            check('R1', '%s actions applied on time' % rid, len(acts) == len(sched[rid]) and all(
                a['rc'] == 0 and a['lateness_s'] < 0.5 for a in acts),
                [(a['action'], a['lateness_s'], a.get('target')) for a in acts][:6])
            check('R1', '%s environment clean afterwards' % rid, st['cleanup']['clean'], st['cleanup'])
    # R2 generators on the real topology (nominal periods only: before the scenario starts)
    for d in valid:
        rcfg = RV.read_json(os.path.join(d, 'run_config.json'))
        t0 = rcfg['traffic_start']
        nominal_end = t0 + rcfg['lead_in_s']
        with gzip.open(os.path.join(d, 'gt_app', 'voip_packets.jsonl.gz'), 'rt') as f:
            pk = [json.loads(l) for l in f]
        nom = [p for p in pk if t0 + 2 <= p['t_tx'] < nominal_end - 0.5]
        vu = rcfg['assignment']['voip']
        for dd in ('AB', 'BA'):
            x = [p for p in nom if p['dir'] == dd]
            lost = sum(p['t_rx'] is None for p in x)
            check('R2', '%s VoIP %s nominal loss == 0' % (rcfg['run_id'], dd), x and lost == 0,
                  '%d sent, %d lost' % (len(x), lost))
        rt = sorted(p['rtt_ms'] for p in nom if p['rtt_ms'] is not None)
        med = rt[len(rt) // 2] if rt else None
        check('R2', '%s VoIP app RTT ~ base RTT of %s (%g ms)' % (rcfg['run_id'], vu, BASE_RTT[vu]),
              med is not None and BASE_RTT[vu] <= med <= BASE_RTT[vu] + 6, 'median %s ms, n=%d' % (med, len(rt)))
        bx = [(r['t'], r['rx_payload_bytes']) for r in iter_records(os.path.join(d, 'gt_app', 'bulk_rx.jsonl'))]
        a = [s for s in bx if s[0] >= t0 + 2][0]
        b = [s for s in bx if s[0] <= nominal_end - 0.5][-1]
        gp = (b[1] - a[1]) * 8 / (b[0] - a[0]) / 1e6
        check('R2', '%s Bulk receiver goodput ~ 5 Mbit/s (nominal)' % rcfg['run_id'], 4.75 <= gp <= 5.25,
              '%.3f Mbit/s' % gp)
    # R3: every run starts nominal (nothing leaked from the previous run)
    for d in valid:
        rcfg = RV.read_json(os.path.join(d, 'run_config.json'))
        t0 = rcfg['traffic_start']
        pr = [r for r in iter_records(os.path.join(d, 'normalized', 'telemetry.jsonl'))
              if r['source'] == 'probe' and r.get('kind') == 'sample' and r.get('valid')
              and t0 - 5 <= r['t_start'] < t0 + 8]
        for u in 'MIL':
            meds = sorted(r['values']['rtt_median_ms'] for r in pr if r['entity']['underlay'] == u)
            mm = meds[len(meds) // 2] if meds else None
            check('R3', '%s starts nominal on %s (probe RTT ~%g ms)' % (rcfg['run_id'], u, BASE_RTT[u]),
                  mm is not None and BASE_RTT[u] <= mm <= BASE_RTT[u] + 3, 'median %s ms (n=%d)' % (mm, len(meds)))

    # ---- R4 resume / duplicate protection
    before = sorted(os.listdir(out))
    rc, so, dt = run_runner(out, mp, sel)
    after = sorted(os.listdir(out))
    check('R4', 'resume skips validated runs, no new run directory',
          so.count('SKIP') == len(valid) and [x for x in after if '__a' in x] == [x for x in before if '__a' in x],
          'SKIP lines %d, run dirs before %d after %d, rc %s' % (so.count('SKIP'), len([x for x in before if '__a' in x]),
                                                                 len([x for x in after if '__a' in x]), rc))

    # ---- R5 failure recovery
    out5 = os.path.join(base, 'fail')
    rid = 'S0-vM-bI-c2-r5-s1'
    rc, so, dt = run_runner(out5, mp, [rid], '--inject-failure-after', '12')
    d1 = dirs(out5, rid)
    st1 = RV.read_json(os.path.join(d1[0], 'run_status.json')) if d1 else {}
    check('R5', 'injected failure -> status failed, environment clean', st1.get('status') == 'failed'
          and st1.get('cleanup', {}).get('clean'), '%s / %s / %s' % (st1.get('status'), st1.get('error'), st1.get('cleanup')))
    kept = RV.verify_manifest(d1[0]) if d1 else (False, 'no dir')
    files1 = RV.read_json(os.path.join(d1[0], 'manifest.json')) or {'files': []}
    check('R5', 'failed run data preserved (manifest verifies; telemetry and ground truth present)',
          kept[0] and any(f['file'].startswith('normalized/') for f in files1['files'])
          and any(f['file'].startswith('gt_app/') for f in files1['files']), kept[1])
    rc, so, dt = run_runner(out5, mp, [rid])
    d2 = dirs(out5, rid)
    st2 = RV.read_json(os.path.join(d2[-1], 'run_status.json')) if len(d2) == 2 else {}
    check('R5', 'retry creates attempt 2 and validates it; attempt 1 untouched',
          len(d2) == 2 and st2.get('status') == 'validated' and RV.verify_manifest(d1[0])[0]
          and RV.run_status(d1[0]) == 'failed', '%s; %s' % ([os.path.basename(x) for x in d2], st2.get('status')))
    if st2.get('status') == 'validated':
        valid.append(d2[-1])

    # ---- R6 storage critical
    out6 = os.path.join(base, 'storage')
    rc, so, dt = run_runner(out6, mp, ['S0-vI-bL-c2-r5-s1', 'S0-vL-bM-c2-r5-s1'],
                            '--inject-storage-critical-after', '25')
    d6 = dirs(out6, 'S0-vI-bL-c2-r5-s1')
    st6 = RV.read_json(os.path.join(d6[0], 'run_status.json')) if d6 else {}
    check('R6', 'CRITICAL -> run stopped safely, status incomplete_storage',
          st6.get('status') == 'incomplete_storage' and 'storage CRITICAL' in (st6.get('error') or ''),
          '%s / %s' % (st6.get('status'), st6.get('error')))
    cs = RV.read_json(os.path.join(d6[0], 'collector_status.json')) if d6 else {}
    check('R6', 'collector files closed (collector status final), environment clean',
          cs.get('status') in ('completed', 'stopped_insufficient_storage') and st6.get('cleanup', {}).get('clean'),
          '%s / %s' % (cs.get('status'), st6.get('cleanup')))
    check('R6', 'plan stopped: no further run started', dirs(out6, 'S0-vL-bM-c2-r5-s1') == [],
          os.listdir(out6))
    check('R6', 'nothing deleted: data kept and manifest verifies', d6 and RV.verify_manifest(d6[0])[0],
          RV.verify_manifest(d6[0])[1] if d6 else '')

    # ---- R7 builder
    sys.path.insert(0, os.path.join(ROOT, 'dataset'))
    import builder as B
    fail_dirs = d1[:1] + d6[:1]
    outb, meta = B.build(valid + fail_dirs, os.path.join(base, 'dataset'), echo=print)
    with gzip.open(os.path.join(outb, 'samples.jsonl.gz'), 'rt') as f:
        S = [json.loads(l) for l in f]
    check('R7', 'builder: samples from every validated run, failed runs rejected',
          {s['run_id'] for s in S} == {RV.read_json(os.path.join(d, 'run_config.json'))['run_id'] for d in valid}
          and meta['counts']['by_reason'].get('run_not_validated') == len(fail_dirs),
          '%d samples; rejects %s' % (len(S), meta['counts']['by_reason']))
    fut = sum(1 for s in S for t in s['feature_time'].values() if t and t[1] > s['T'])
    check('R7', 'no feature available after T; one split per run', fut == 0 and len(
        {(s['run_id'], s['split']) for s in S}) == len({s['run_id'] for s in S}), 'future %d' % fut)
    check('R7', 'samples only for the applied underlay of each class (Option A)', all(
        s['underlay'] == RV.read_json(os.path.join([d for d in valid if RV.read_json(os.path.join(
            d, 'run_config.json'))['run_id'] == s['run_id']][0], 'run_config.json'))['assignment'][s['app_class']]
        for s in S), '')

    # ---- report
    rep = os.path.join(base, 'runner_integration_report.md')
    with open(rep, 'w') as f:
        f.write('# Runner integration test %s\n\n| Test | Check | Status | Detail |\n|---|---|---|---|\n' % ts)
        for c in checks:
            f.write('| %s | %s | %s | %s |\n' % (c['test'], c['check'], c['status'], c['detail'].replace('|', '/')))
    RV.write_json(os.path.join(base, 'runner_integration_report.json'), checks)
    uid, gid = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
    if uid and gid:
        for dp, ds_, fs in os.walk(os.path.join(ROOT, 'results', 'runner_selftest')):
            for x in [dp] + [os.path.join(dp, y) for y in fs]:
                os.chown(x, int(uid), int(gid))
    n = sum(c['status'] == 'PASS' for c in checks)
    print('\nReport: %s\nOverall: %d/%d PASS' % (rep, n, len(checks)))
    return 0 if n == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
