#!/usr/bin/python3
"""Experiment-runner logic without root: plan, scenario actions (tc mocked), attempt directories,
duplicate-run protection, run validation, storage refusal and builder integration.

  python3 -B -m unittest -v tests/test_runner.py
"""

import gzip
import json
import os
import shutil
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in ('dataset', 'telemetry', 'topology', 'tests', 'traffic'):
    sys.path.insert(0, os.path.join(ROOT, p))
import builder as B  # noqa: E402
import experiments as X  # noqa: E402
import run_validation as RV  # noqa: E402
import runner as RN  # noqa: E402
import underlays as U  # noqa: E402
from ds_schema import LeakageError  # noqa: E402
from test_dataset import T0, make_run  # noqa: E402

DUR = 40


def make_runner_run(d, run_id='S0-vM-bI-c2-r5-s1', seed=1, voip_u='M', bulk_u='I', status='validated', **kw):
    """Synthetic run in the runner's directory format (telemetry/ground truth from test_dataset.make_run)."""
    make_run(d, run_id=run_id, seed=seed, dur=DUR, voip_u=voip_u, bulk_u=bulk_u, **kw)
    tel = os.path.join(d, 'normalized', 'telemetry.jsonl')
    with open(tel) as f:
        recs = [json.loads(l) for l in f]
    with open(tel, 'w') as f:
        for r in recs:
            r.setdefault('schema', 1)
            f.write(json.dumps(r) + '\n')
    rc = RV.read_json(os.path.join(d, 'run_config.json'))
    rc.update(attempt=1, duration_s=float(DUR), voip_pps=50, thresholds={'status': 'PROVISIONAL'},
              matrix={'version': 'test'})
    RV.write_json(os.path.join(d, 'run_config.json'), rc)
    RV.write_json(os.path.join(d, 'collector_status.json'), {'status': 'completed'})
    n = 2 * 50 * DUR
    RV.write_json(os.path.join(d, 'gt_app', 'voip_summary.json'), {'directions': {
        dd: {'sent': n, 'received': n, 'lost': 0, 'duplicates': 0, 'reordered': 0, 'rtt_samples': n,
             'rx_without_tx': 0, 'timestamp_mismatch': 0} for dd in ('AB', 'BA')}})
    RV.write_json(os.path.join(d, 'gt_app', 'bulk_source.json'), {'event': 'source_stop', 'interrupted': False})
    os.makedirs(os.path.join(d, 'gt_scenario'), exist_ok=True)
    RV.write_json(os.path.join(d, 'gt_scenario', 'schedule.json'), [[5, 'delay', {'underlay': 'I', 'dir': 'AB',
                                                                                   'extra_ms': 80}]])
    with open(os.path.join(d, 'gt_scenario', 'actions.jsonl'), 'w') as f:
        f.write(json.dumps({'i': 0, 'rc': 0, 'lateness_s': 0.01}) + '\n')
    RV.write_json(os.path.join(d, 'run_status.json'), {'status': 'validating', 'cleanup': {'clean': True},
                                                       'storage': {'worst_level': 'OK'}})
    ok, checks = RV.validate_run(d)
    RV.write_manifest(d)
    st = RV.read_json(os.path.join(d, 'run_status.json'))
    st['status'] = status if ok else 'failed'
    RV.write_json(os.path.join(d, 'run_status.json'), st)
    return d, ok, checks


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self._log = os.environ.get('SDWAN_STORAGE_LOG')
        os.environ['SDWAN_STORAGE_LOG'] = os.path.join(self.d, 'storage_monitor.log')   # never the real log

    def tearDown(self):
        if self._log is None:
            os.environ.pop('SDWAN_STORAGE_LOG', None)
        else:
            os.environ['SDWAN_STORAGE_LOG'] = self._log
        shutil.rmtree(self.d)


class TestPlan(unittest.TestCase):
    def test_pilot_is_exactly_the_12_approved_runs(self):
        m = X.load_matrix()
        runs = X.enumerate_runs(m, pilot=True)
        got = sorted((r['scenario_family'], r['assignment']['voip'], r['assignment']['bulk']) for r in runs)
        want = sorted((f, v, b) for f in ('S0', 'S2', 'S4', 'S5') for v, b in (('M', 'I'), ('I', 'L'), ('L', 'M')))
        self.assertEqual(got, want)
        self.assertTrue(all(r['seed'] == 1 and r['demand'] == {'voip_calls': 2, 'bulk_mbit': 5} for r in runs))
        combos = {(c, r['assignment'][c]) for r in runs for c in ('voip', 'bulk')}
        self.assertEqual(len(combos), 6)                                   # all class/underlay combinations
        self.assertEqual(len({r['run_id'] for r in runs}), 12)
        self.assertEqual(m['run_duration_s'], 180)

    def test_s2_step_is_held_then_restored(self):
        m = X.load_matrix()
        for r in X.enumerate_runs(m, pilot=True):
            s = X.schedule(r, m)
            if r['scenario_family'] == 'S2':
                self.assertEqual(s[0][0], m['lead_in_s'])
                self.assertEqual(s[1][1], 'nominal')
                self.assertTrue(20 <= s[1][0] - s[0][0] <= 40)
            if r['scenario_family'] == 'S0':
                self.assertEqual(s, [])
            self.assertEqual(s, X.schedule(r, m))                          # deterministic


class TestActions(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.orig = (U.set_stage2, U.set_rate)
        U.set_stage2 = lambda u, d, delay, extra='': self.calls.append(('s2', u, d, delay, extra)) or 'n'
        U.set_rate = lambda u, d, r: self.calls.append(('rate', u, d, r)) or 'h'

    def tearDown(self):
        U.set_stage2, U.set_rate = self.orig

    def test_delay_and_loss_compose_and_nominal_restores(self):
        st = RN.Stage2State()
        RN.apply_action(st, 'delay', {'underlay': 'I', 'dir': 'AB', 'extra_ms': 80})
        RN.apply_action(st, 'loss', {'underlay': 'I', 'dir': 'AB', 'loss': 0.05})
        self.assertEqual(self.calls[-1], ('s2', 'I', 'AB', 100.0, 'loss 5% rate 1000mbit'))   # 20+80 ms, loss, FIFO guard
        RN.apply_action(st, 'rate', {'underlay': 'L', 'dir': 'BA', 'rate_mbit': 2.5})
        self.assertEqual(self.calls[-1], ('rate', 'L', 'BA', 2.5))
        self.calls.clear()
        RN.apply_action(st, 'nominal', {'underlay': 'I'})
        self.assertIn(('s2', 'I', 'AB', 20.0, 'rate 1000mbit'), self.calls)   # guard kept after a delay change
        self.assertIn(('rate', 'I', 'AB', 20.0), self.calls)
        self.calls.clear()
        RN.apply_action(st, 'nominal', {'underlay': 'all'})
        self.assertEqual(len([c for c in self.calls if c[0] == 's2']), 6)
        self.assertIn(('rate', 'L', 'BA', 5.0), self.calls)
        with self.assertRaises(ValueError):
            RN.apply_action(st, 'link_down', {'underlay': 'M'})


class TestAttempts(Base):
    def test_attempt_dirs_never_reused(self):
        a, n1 = RN.next_attempt_dir(self.d, 'R1')
        b, n2 = RN.next_attempt_dir(self.d, 'R1')
        self.assertEqual((n1, n2), (1, 2))
        self.assertNotEqual(a, b)
        self.assertEqual(RN.attempts(self.d, 'R1'), [a, b])

    def test_resume_skips_only_validated_unchanged_runs(self):
        d1, ok, _ = make_runner_run(os.path.join(self.d, 'S0-vM-bI-c2-r5-s1__a1'))
        self.assertTrue(ok)
        self.assertEqual(RN.accepted_attempt(self.d, 'S0-vM-bI-c2-r5-s1'), d1)
        with open(os.path.join(d1, 'gt_app', 'bulk_rx.jsonl'), 'a') as f:      # tampered after validation
            f.write('\n')
        self.assertIsNone(RN.accepted_attempt(self.d, 'S0-vM-bI-c2-r5-s1'))
        d2, _, _ = make_runner_run(os.path.join(self.d, 'S2-vM-bI-c2-r5-s1__a1'), run_id='S2-vM-bI-c2-r5-s1',
                                   status='failed')
        self.assertIsNone(RN.accepted_attempt(self.d, 'S2-vM-bI-c2-r5-s1'))

    def test_storage_refusal_creates_no_run(self):
        cfgp = os.path.join(self.d, 'st.json')
        import storage_monitor as SM
        c = SM.load_config()
        c['min_start_free_bytes'] = 10 ** 18
        RV.write_json(cfgp, c)
        a = types.SimpleNamespace(runner_config=None, matrix=None, out=os.path.join(self.d, 'out'), plan='pilot',
                                  only=None, storage_config=cfgp, inject_failure_after=None,
                                  inject_storage_critical_after=None)
        orig = RN.env_problems
        RN.env_problems = lambda: []
        try:
            r = RN.Runner(a)
            spec = X.enumerate_runs(r.m, pilot=True)[0]
            st = r.run_one(spec)
        finally:
            RN.env_problems = orig
            r.log_f.close()
        self.assertEqual(st['status'], 'refused_insufficient_storage')
        self.assertEqual(RN.attempts(a.out, spec['run_id']), [])


class TestValidation(Base):
    def test_valid_run_passes_all_checks(self):
        _, ok, checks = make_runner_run(os.path.join(self.d, 'r'))
        self.assertTrue(ok, [c for c in checks if not c['ok']])

    def failing(self, mutate, expect):
        d, ok, _ = make_runner_run(os.path.join(self.d, 'r'))
        mutate(d)
        ok, checks = RV.validate_run(d)
        self.assertFalse(ok)
        bad = [c['check'] for c in checks if not c['ok']]
        self.assertTrue(any(expect in b for b in bad), bad)

    def test_missing_metadata(self):
        def m(d):
            rc = RV.read_json(os.path.join(d, 'run_config.json'))
            del rc['seed']
            RV.write_json(os.path.join(d, 'run_config.json'), rc)
        self.failing(m, 'run_config')

    def test_wrong_assignment_detected(self):
        def m(d):
            rc = RV.read_json(os.path.join(d, 'run_config.json'))
            rc['assignment']['voip'] = 'L'                     # telemetry says M was applied
            RV.write_json(os.path.join(d, 'run_config.json'), rc)
        self.failing(m, 'policy voip=L')

    def test_insufficient_voip_send(self):
        def m(d):
            s = RV.read_json(os.path.join(d, 'gt_app', 'voip_summary.json'))
            s['directions']['BA']['sent'] = 100
            s['directions']['BA']['received'] = 100
            RV.write_json(os.path.join(d, 'gt_app', 'voip_summary.json'), s)
        self.failing(m, 'voip BA sent')

    def test_failed_action_and_dirty_cleanup(self):
        def m(d):
            with open(os.path.join(d, 'gt_scenario', 'actions.jsonl'), 'w') as f:
                f.write(json.dumps({'i': 0, 'rc': 1, 'lateness_s': 0.0}) + '\n')
            st = RV.read_json(os.path.join(d, 'run_status.json'))
            st['cleanup'] = {'clean': False, 'problems': ['ovs bridges: sA']}
            RV.write_json(os.path.join(d, 'run_status.json'), st)
        self.failing(m, 'scenario actions')
        d = os.path.join(self.d, 'r')
        ok, checks = RV.validate_run(d)
        self.assertIn('environment clean after the run', [c['check'] for c in checks if not c['ok']])

    @staticmethod
    def probe_mutate(d, ks, drop=False, u='M'):
        """Turn probe windows k in ks of underlay u into no_replies windows (or drop them)."""
        tel = os.path.join(d, 'normalized', 'telemetry.jsonl')
        out = []
        with open(tel) as f:
            for line in f:
                r = json.loads(line)
                if r.get('source') == 'probe' and r['entity']['underlay'] == u and int(r['t_start'] - T0) in ks:
                    if drop:
                        continue
                    r['valid'], r['missing_reason'] = False, 'no_replies'
                    r['values'].update(replies=0, lost_unknown=20, rtt_median_ms=None, rtt_p95_ms=None,
                                       rtt_min_ms=None, jitter_rfc3550_fwd_ms=None, jitter_rfc3550_rev_ms=None)
                out.append(json.dumps(r) + '\n')
        with open(tel, 'w') as f:
            f.write(''.join(out))

    def test_total_loss_windows_count_as_recorded(self):
        d, ok, _ = make_runner_run(os.path.join(self.d, 'r'))
        self.probe_mutate(d, range(10, 25))                       # 15 of 40 s with 100% probe loss
        ok, checks = RV.validate_run(d)
        self.assertTrue(ok, [c for c in checks if not c['ok']])

    def test_missing_probe_windows_still_fail(self):
        self.failing(lambda d: self.probe_mutate(d, range(10, 25), drop=True), 'probe windows M')

    def test_dead_echo_responder_fails(self):
        self.failing(lambda d: self.probe_mutate(d, range(0, DUR)), 'probe replies M')

    def test_collector_not_completed(self):
        self.failing(lambda d: RV.write_json(os.path.join(d, 'collector_status.json'),
                                             {'status': 'stopped_insufficient_storage'}), 'collector')


class TestBuilderIntegration(Base):
    def build(self, dirs):
        return B.build(dirs, os.path.join(self.d, 'out'), echo=lambda *_: None)

    def test_accepted_runs_only_and_split_integrity(self):
        a, _, _ = make_runner_run(os.path.join(self.d, 'a__a1'), run_id='S0-vM-bI-c2-r5-s1', seed=1)
        b, _, _ = make_runner_run(os.path.join(self.d, 'b__a1'), run_id='S0-vI-bL-c2-r5-s2', seed=2,
                                  voip_u='I', bulk_u='L', voip_loss_after=20)
        f, _, _ = make_runner_run(os.path.join(self.d, 'f__a1'), run_id='S2-vM-bI-c2-r5-s1', status='failed')
        dup, _, _ = make_runner_run(os.path.join(self.d, 'a__a2'), run_id='S0-vM-bI-c2-r5-s1', seed=1)
        out, meta = self.build([a, b, f, dup])
        self.assertEqual(meta['status'], 'complete')
        self.assertEqual(meta['counts']['by_reason'].get('run_not_validated'), 1)
        self.assertEqual(meta['counts']['by_reason'].get('duplicate_run_id'), 1)
        with gzip.open(os.path.join(out, 'samples.jsonl.gz'), 'rt') as fh:
            S = [json.loads(l) for l in fh]
        self.assertEqual({s['run_id'] for s in S}, {'S0-vM-bI-c2-r5-s1', 'S0-vI-bL-c2-r5-s2'})
        self.assertEqual({s['run_id']: s['split'] for s in S},
                         {'S0-vM-bI-c2-r5-s1': 'train', 'S0-vI-bL-c2-r5-s2': 'validation'})
        per = {}
        for s in S:
            per.setdefault((s['run_id'], s['app_class']), set()).add(s['underlay'])
        self.assertEqual(per[('S0-vI-bL-c2-r5-s2', 'voip')], {'I'})     # only the used underlay (Option A)
        self.assertEqual(per[('S0-vI-bL-c2-r5-s2', 'bulk')], {'L'})
        self.assertTrue(any(s['label'] == 1 for s in S if s['run_id'] == 'S0-vI-bL-c2-r5-s2'
                            and s['app_class'] == 'voip'))                 # injected VoIP loss -> violations
        for s in S:                                                          # no future data in features
            for t in s['feature_time'].values():
                if t:
                    self.assertLessEqual(t[1], s['T'])
            self.assertNotIn('ground_truth', json.dumps(s['features']))
        self.assertEqual(len({s['sample_id'] for s in S}), len(S))           # no duplicate samples

    def test_schema_mismatch_refused(self):
        a, _, _ = make_runner_run(os.path.join(self.d, 'a__a1'))
        tel = os.path.join(a, 'normalized', 'telemetry.jsonl')
        with open(tel, 'a') as f:
            f.write(json.dumps({'schema': 2, 'source': 'probe', 'tier': 'P', 'kind': 'sample', 't_start': T0,
                                't_end': T0 + 1, 't_avail': T0 + 1, 'entity': {'underlay': 'M'}, 'values': {},
                                'valid': True, 'rid': 'x'}) + '\n')
        RV.write_manifest(a)                                               # keep it 'accepted'
        with self.assertRaises(LeakageError):
            self.build([a])


if __name__ == '__main__':
    unittest.main()
