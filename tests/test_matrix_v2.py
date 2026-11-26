#!/usr/bin/python3
"""Matrix v2, SLA v2, event groups, reorder guard and deadline handling (no root).

  python3 -B -m unittest -v tests/test_matrix_v2.py
"""

import collections
import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in ('dataset', 'telemetry', 'topology', 'tests', 'traffic'):
    sys.path.insert(0, os.path.join(ROOT, p))
import builder as B  # noqa: E402
import labels as Lb  # noqa: E402
import matrix_v2 as MV  # noqa: E402
import run_validation as RV  # noqa: E402
import runner as RN  # noqa: E402
import underlays as U  # noqa: E402

THR2 = os.path.join(ROOT, 'dataset', 'config', 'sla_thresholds_v2.json')
CFG2 = os.path.join(ROOT, 'dataset', 'config', 'dataset_config_v2.json')


class TestPlan(unittest.TestCase):
    def setUp(self):
        self.P = MV.build_plan()

    def test_counts_and_balance(self):
        P = self.P
        self.assertEqual(len(P), 60)
        self.assertEqual(len({r['run_id'] for r in P}), 60)
        combo = collections.Counter((r['target']['class'], r['target']['underlay']) for r in P)
        self.assertEqual(set(combo.values()), {10})
        self.assertEqual(len(combo), 6)
        ct = collections.Counter((r['target']['class'], r['target']['underlay'], r['scenario_type']) for r in P)
        self.assertEqual(set(ct.values()), {2})                               # 2 runs per type per combination
        for c in combo:
            seeds = collections.Counter(r['seed'] for r in P if (r['target']['class'], r['target']['underlay']) == c)
            self.assertEqual(seeds, {1: 3, 2: 3, 3: 2, 4: 2})
        self.assertEqual(collections.Counter(r['demand']['voip_calls'] for r in P), {2: 30, 6: 30})
        b = collections.Counter(r['demand']['bulk_mbit'] for r in P)
        self.assertEqual(set(b), {2, 5, 8})
        self.assertLessEqual(max(b.values()) - min(b.values()), 3)

    def test_impairments_hit_the_target_underlay_only(self):
        for r in self.P:
            u = r['target']['underlay']
            self.assertEqual(r['assignment'][r['target']['class']], u)
            for t, a, p in r['schedule']:
                if a == 'cross_load':
                    self.assertEqual(u, 'I')
                else:
                    self.assertEqual(p['underlay'], u)
                self.assertNotIn('jitter', p)
            if r['scenario_type'] == 'N':
                self.assertEqual(r['schedule'], [])
            else:
                starts = sorted({t for t, a, p in r['schedule'] if a not in ('nominal',) and
                                 not (a == 'cross_load' and p['fraction'] == 0)})
                self.assertEqual(starts, [20.0, 45.0, 70.0])
                ends = sorted({t for t, a, p in r['schedule'] if a == 'nominal'})
                self.assertEqual(ends, [35.0, 60.0, 85.0])

    def test_severity_margins(self):
        for u in 'MIL':
            ext = MV._delay(u, 'severe')[0][1]['extra_ms']
            self.assertAlmostEqual(MV.BASE_RTT[u] + 2 * ext, 220.0)      # +80 ms above 140
            ext = MV._delay(u, 'moderate')[0][1]['extra_ms']
            self.assertAlmostEqual(MV.BASE_RTT[u] + 2 * ext, 100.0)      # -40 ms below 140
        self.assertEqual(MV.LOSS, {'moderate': 0.003, 'severe': 0.04})
        for r in self.P:                                                  # LTE rates within approved range
            for t, a, p in r['schedule']:
                if a == 'rate' and p['underlay'] == 'L':
                    lo, hi = U.LTE_TRACE_RANGE_MBIT[p['dir']]
                    self.assertTrue(lo <= p['rate_mbit'] <= hi)

    def test_deterministic(self):
        self.assertEqual(json.dumps(self.P), json.dumps(MV.build_plan()))

    def test_calibration_covers_all_underlays_and_classes(self):
        C = MV.calibration_plan()
        self.assertEqual(len(C), 6)
        self.assertEqual({r['target']['underlay'] for r in C}, {'M', 'I', 'L'})
        self.assertEqual({r['target']['class'] for r in C}, {'voip', 'bulk'})
        self.assertTrue(all(r['run_id'].startswith('cal-') for r in C))


class TestSlaV2(unittest.TestCase):
    def test_versioned_and_boundary(self):
        t1 = Lb.load_thresholds()
        t2 = Lb.load_thresholds(THR2)
        self.assertEqual((t1['version'], t1['voip']['rtt_mean_ms_max']), ('sla-candidates-1', 200.0))   # pilot kept
        self.assertEqual((t2['version'], t2['voip']['rtt_mean_ms_max']), ('sla-project-2', 140.0))
        self.assertEqual((t2['voip']['jitter_ms_max'], t2['voip']['loss_ratio_max'], t2['bulk']['goodput_ratio_min']),
                         (30.0, 0.01, 0.9))

        def pk(rtt):
            out = []
            for k in range(250):
                for d in ('AB', 'BA'):
                    out.append({'call': 0, 'dir': d, 'seq': k, 't_tx': 100 + k * 0.02, 't_rx': 100 + k * 0.02 + 0.01,
                                'rtt_ms': rtt})
            return out
        self.assertEqual(Lb.voip_label(pk(140.0), 100, 5, 1, t2)[0], 0)          # exactly 140 compliant
        self.assertEqual(Lb.voip_label(pk(140.5), 100, 5, 1, t2)[0], 1)
        self.assertEqual(Lb.voip_label(pk(150.0), 100, 5, 1, t1)[0], 0)          # same data, v1: compliant

    def test_dataset_config_v2_splits(self):
        c = RV.read_json(CFG2)
        self.assertEqual(c['split_by_seed'], {'1': 'train', '2': 'train', '3': 'validation', '4': 'test'})
        self.assertEqual((c['horizon_s'], c['decision_step_s'], c['warmup_s']), (5, 1.0, 10))


class TestEventGroup(unittest.TestCase):
    def test_groups(self):
        rc = {'traffic_start': 1000.0, 'episodes': [{'k': i + 1, 'start_s': s, 'end_s': e, 'kind': 'x%d' % i}
                                                    for i, (s, e) in enumerate(MV.EPISODES)]}
        g = lambda o: B.event_group(rc, 1000.0 + o, 5)[0]  # noqa
        self.assertEqual([g(10), g(15), g(16), g(30), g(39), g(40), g(41), g(64), g(65), g(66), g(85)],
                         ['baseline', 'baseline', 'ep1', 'ep1', 'ep1', 'ep1', 'ep2', 'ep2', 'ep2', 'ep3', 'ep3'])
        self.assertIsNone(B.event_group({'traffic_start': 0}, 5, 5))


class TestGuard(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.orig = U.set_stage2
        U.set_stage2 = lambda u, d, delay, extra='': self.calls.append((u, d, delay, extra)) or 'x'

    def tearDown(self):
        U.set_stage2 = self.orig

    def test_reorder_guard_from_first_delay_change(self):
        st = RN.Stage2State()
        RN.apply_action(st, 'loss', {'underlay': 'M', 'dir': 'AB', 'loss': 0.04})
        self.assertEqual(self.calls[-1], ('M', 'AB', 10.0, 'loss 4%'))               # no guard before a delay change
        RN.apply_action(st, 'delay', {'underlay': 'M', 'dir': 'AB', 'extra_ms': 100})
        self.assertEqual(self.calls[-1], ('M', 'AB', 110.0, 'loss 4% rate 1000mbit'))
        U_rate = U.set_rate
        U.set_rate = lambda *a: 'h'
        try:
            RN.apply_action(st, 'nominal', {'underlay': 'M'})
        finally:
            U.set_rate = U_rate
        self.assertIn(('M', 'AB', 10.0, 'rate 1000mbit'), self.calls)                # decrease is FIFO-guarded
        self.assertIn(('M', 'BA', 10.0, ''), self.calls)                              # untouched direction


class TestDeadline(unittest.TestCase):
    def test_no_run_started_after_deadline(self):
        d = tempfile.mkdtemp()
        os.environ['SDWAN_STORAGE_LOG'] = os.path.join(d, 'sm.log')
        pf = os.path.join(d, 'plan.json')
        with open(pf, 'w') as f:
            json.dump({'runs': MV.build_plan()[:2]}, f)
        a = types.SimpleNamespace(runner_config=None, matrix=None, out=os.path.join(d, 'out'), plan='pilot',
                                  only=None, storage_config=None, inject_failure_after=None,
                                  inject_storage_critical_after=None, plan_file=pf, deadline=time.time() + 60,
                                  run_overhead_s=40.0, thresholds=None)
        r = RN.Runner(a)
        try:
            summ = r.run_all()
        finally:
            r.log_f.close()
            os.environ.pop('SDWAN_STORAGE_LOG', None)
        self.assertEqual([s['status'] for s in summ], ['not_started_deadline'] * 2)   # 90 + 40 s > 60 s left
        self.assertEqual([x for x in os.listdir(a.out) if '__a' in x], [])
        shutil.rmtree(d)


if __name__ == '__main__':
    unittest.main()
