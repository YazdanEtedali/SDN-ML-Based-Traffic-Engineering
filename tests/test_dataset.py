#!/usr/bin/python3
"""Dataset pipeline tests (stdlib unittest, no root, synthetic telemetry + ground truth).

  python3 -B -m unittest -v tests/test_dataset.py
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
sys.path.insert(0, os.path.join(ROOT, 'dataset'))
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
import builder as B  # noqa: E402
import ds_schema as S  # noqa: E402
import experiments as X  # noqa: E402
import labels as Lb  # noqa: E402
import rotation as RT  # noqa: E402
from features import TelemetryIndex  # noqa: E402
from splits import check_run_separation  # noqa: E402

T0 = 1794800000.0
AVAIL_LAG = 2.5


class FakeStat:
    def __init__(self, avail, total=24_000_000_000, frsize=4096):
        self.f_frsize = frsize
        self.f_blocks = total // frsize
        self.f_bavail = avail // frsize
        self.f_bfree = self.f_bavail


def fake_monitor(avail, run_dir):
    sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
    from storage_monitor import StorageMonitor, load_config
    m = StorageMonitor(run_dir, load_config(), run_dir=run_dir, statvfs=lambda p: FakeStat(avail[0]),
                       log_path='', echo=lambda *_: None)
    return m


def make_run(d, run_id='S0-vM-bI-c2-r5-s1', seed=1, dur=40, voip_u='M', bulk_u='I', voip_loss_after=None,
             probe_gap=None, rid_dupes=False, compress=False):
    """Synthetic run: telemetry (E/P/C), application ground truth (L) and run_config."""
    os.makedirs(os.path.join(d, 'normalized'), exist_ok=True)
    os.makedirs(os.path.join(d, 'gt_app'), exist_ok=True)
    recs = []
    base_rtt = {'M': 20.0, 'I': 40.0, 'L': 60.0}
    for u in 'MIL':
        for dd, rate in (('AB', {'M': 10, 'I': 20, 'L': 10}[u]), ('BA', {'M': 10, 'I': 20, 'L': 5}[u])):
            recs.append({'source': 'config', 'tier': 'E', 'kind': 'sample', 't_start': T0, 't_end': T0, 't_avail': T0,
                         'entity': {'underlay': u, 'direction': dd},
                         'values': {'contract_rate_mbit': rate, 'contract_buffer_bytes': 1, 'relative_cost': 1},
                         'valid': True, 'rid': 'cfg:%s:%s' % (u, dd)})
    for k in range(dur):
        t = T0 + k
        for u in 'MIL':
            if probe_gap and probe_gap[0] <= k < probe_gap[1]:
                continue
            rtt = base_rtt[u] + (30.0 if (u == 'I' and k >= 25) else 0.0)
            recs.append({'source': 'probe', 'tier': 'P', 'kind': 'sample', 't_start': t, 't_end': t + 1,
                         't_avail': t + 1 + AVAIL_LAG, 'entity': {'underlay': u},
                         'values': {'sent': 20, 'replies': 20, 'lost_fwd': 0, 'lost_rev': 0, 'lost_unknown': 0,
                                    'rtt_median_ms': rtt, 'rtt_p95_ms': rtt + 1, 'rtt_min_ms': rtt - 1,
                                    'jitter_rfc3550_fwd_ms': 0.2, 'jitter_rfc3550_rev_ms': 0.2},
                         'valid': True, 'rid': 'probe:%s:%.3f' % (u, t)})
        for cls, u in (('voip', voip_u), ('bulk', bulk_u)):
            for sw in ('sA', 'sB'):
                recs.append({'source': 'of_flow', 'tier': 'E', 'kind': 'sample', 't_start': t, 't_end': t + 0.5,
                             't_avail': t + 0.5, 'entity': {'switch': sw, 'class': cls, 'underlay': u, 'kind': 'ingress'},
                             'values': {'rate_bps': 1e5 if cls == 'voip' else 5e6, 'pps': 100.0},
                             'valid': True, 'rid': 'ryu:%d:%s:%s' % (k, sw, cls)})
        for u, port in (('M', 11), ('I', 12), ('L', 13)):
            for sw in ('sA', 'sB'):
                recs.append({'source': 'of_port', 'tier': 'E', 'kind': 'sample', 't_start': t, 't_end': t + 0.5,
                             't_avail': t + 0.5, 'entity': {'switch': sw, 'port_no': port},
                             'values': {'tx_rate_bps': 1e6, 'delta_tx_dropped': 0}, 'valid': True,
                             'rid': 'ryu:%d:%s:p%d' % (k, sw, port)})
        for cls, u in (('voip', voip_u), ('bulk', bulk_u)):
            recs.append({'source': 'controller', 'tier': 'C', 'kind': 'sample', 't_start': t + 0.2, 't_end': t + 0.2,
                         't_avail': t + 0.2, 'entity': {'item': 'policy', 'class': cls},
                         'values': {'policy_underlay': u, 'applied_underlay_sA': u, 'applied_underlay_sB': u,
                                    'policy_applied': True, 'seconds_since_policy_change': 100.0 + k}, 'valid': True})
        # a transit record (tier G) that must never be used: lives only in ground_truth.jsonl
    if rid_dupes:
        recs = recs + [r for r in recs if r.get('rid', '').startswith('probe:I')]
    tel = os.path.join(d, 'normalized', 'telemetry.jsonl')
    with open(tel, 'w') as f:
        f.write(''.join(json.dumps(r) + '\n' for r in recs))
    with open(os.path.join(d, 'normalized', 'ground_truth.jsonl'), 'w') as f:
        f.write(json.dumps({'source': 'gt_qdisc', 'tier': 'G', 't_end': T0, 't_avail': T0,
                            'entity': {'dev': 'uIa-eth2'}, 'values': {'backlog_bytes': 1}}) + '\n')
    if compress:                       # rotate the first half into a verified .gz segment
        man = RT.Manifest(os.path.join(d, 'rotation_manifest.jsonl'))
        with open(tel) as f:
            lines = f.readlines()
        half = len(lines) // 2
        seg = tel[:-6] + '.000001.jsonl'
        with open(seg, 'w') as f:
            f.writelines(lines[:half])
        with open(tel, 'w') as f:
            f.writelines(lines[half:])
        RT.compress_segment(seg, man)
    pk = []
    for k in range(dur):
        for i in range(50):
            for dd in ('AB', 'BA'):
                for call in (0, 1):
                    t = T0 + k + i / 50.0
                    lost = voip_loss_after is not None and k >= voip_loss_after and i % 20 == 0
                    pk.append({'call': call, 'dir': dd, 'seq': k * 50 + i, 't_tx': t,
                               't_rx': None if lost else t + 0.01, 'rtt_ms': 20.0 if dd == 'AB' else None})
    with gzip.open(os.path.join(d, 'gt_app', 'voip_packets.jsonl.gz'), 'wt') as f:
        f.write(''.join(json.dumps(p) + '\n' for p in pk))
    with open(os.path.join(d, 'gt_app', 'bulk_rx.jsonl'), 'w') as f:
        for j in range(dur * 10 + 1):
            f.write(json.dumps({'t': T0 + j / 10.0, 'rx_payload_bytes': int(j / 10.0 * 5e6 / 8), 'demand_mbit': 5}) + '\n')
    with open(os.path.join(d, 'run_config.json'), 'w') as f:
        json.dump({'run_id': run_id, 'scenario_family': 'S0', 'seed': seed, 'traffic_start': T0,
                   'traffic_end': T0 + dur, 'assignment': {'voip': voip_u, 'bulk': bulk_u},
                   'demand': {'voip_calls': 2, 'bulk_mbit': 5}}, f)
    return d


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.out = os.path.join(self.d, 'out')

    def tearDown(self):
        shutil.rmtree(self.d)

    def build(self, runs, **kw):
        mon = fake_monitor([5_000_000_000], self.out)
        return B.build(runs, self.out, monitor=mon, echo=lambda *_: None, **kw)

    def samples(self, out):
        with gzip.open(os.path.join(out, 'samples.jsonl.gz'), 'rt') as f:
            return [json.loads(l) for l in f]


class TestReading(Base):
    def test_plain_and_gz_give_identical_features(self):
        a = make_run(os.path.join(self.d, 'a'))
        b = make_run(os.path.join(self.d, 'b'), compress=True)
        self.assertTrue(any(f.endswith('.gz') for f in os.listdir(os.path.join(b, 'normalized'))))
        ia = TelemetryIndex(os.path.join(a, 'normalized', 'telemetry.jsonl'))
        ib = TelemetryIndex(os.path.join(b, 'normalized', 'telemetry.jsonl'))
        for T in (T0 + 15, T0 + 30):
            self.assertEqual(ia.feature_vector(T, 'voip', 'M')[0], ib.feature_vector(T, 'voip', 'M')[0])

    def test_deduplication_by_rid(self):
        a = make_run(os.path.join(self.d, 'a'))
        b = make_run(os.path.join(self.d, 'b'), rid_dupes=True)
        ia = TelemetryIndex(os.path.join(a, 'normalized', 'telemetry.jsonl'))
        ib = TelemetryIndex(os.path.join(b, 'normalized', 'telemetry.jsonl'))
        self.assertEqual(len(ia.probe['I'].recs), len(ib.probe['I'].recs))
        self.assertEqual(ia.feature_vector(T0 + 20, 'bulk', 'I')[0], ib.feature_vector(T0 + 20, 'bulk', 'I')[0])


class TestCausality(Base):
    def test_availability_time_respected_and_preserved(self):
        a = make_run(os.path.join(self.d, 'a'))
        idx = TelemetryIndex(os.path.join(a, 'normalized', 'telemetry.jsonl'))
        T = T0 + 20.0
        v, tm, _ = idx.feature_vector(T, 'voip', 'M')
        t_meas, t_avail = tm['p_rtt_median_ms_last']
        # window [T0+16, T0+17) becomes available at T0+19.5; [T0+17, T0+18) only at T0+20.5 (> T)
        self.assertEqual(t_meas, T0 + 17)
        self.assertEqual(t_avail, T0 + 17 + AVAIL_LAG)
        self.assertLessEqual(t_avail, T)
        self.assertAlmostEqual(v['p_age_s'], 3.0)
        # the +30 ms step on I at k=25 must not be visible at T0+27 (available only at T0+28.5)
        vi = idx.feature_vector(T0 + 27.0, 'bulk', 'I')[0]
        self.assertEqual(vi['p_rtt_median_ms_last'], 40.0)
        vi2 = idx.feature_vector(T0 + 28.5, 'bulk', 'I')[0]
        self.assertEqual(vi2['p_rtt_median_ms_last'], 70.0)

    def test_future_feature_time_rejected(self):
        with self.assertRaises(S.LeakageError):
            S.validate_feature_times(100.0, {'p_rtt_median_ms_last': (99.0, 100.5)})
        with self.assertRaises(S.LeakageError):
            S.validate_feature_times(100.0, {'p_rtt_median_ms_last': (100.2, 99.0)})
        self.assertTrue(S.validate_feature_times(100.0, {'p_rtt_median_ms_last': (99.0, 100.0), 'x': None}))

    def test_build_output_has_no_future_data(self):
        a = make_run(os.path.join(self.d, 'a'))
        out, meta = self.build([a])
        ss = self.samples(out)
        self.assertGreater(len(ss), 20)
        for s in ss:
            for n, tt in s['feature_time'].items():
                if tt is not None:
                    self.assertLessEqual(tt[0], s['T'])
                    self.assertLessEqual(tt[1], s['T'])
            self.assertGreaterEqual(s['label_meta']['label_window'][0], s['T'])


class TestGroundTruthRejection(Base):
    def test_forbidden_feature_names(self):
        for bad in ('backlog_bytes', 'cross_rate_bps', 'true_capacity_mbit', 'scenario_family', 'seed', 'run_id',
                    'sla_violation', 'goodput_mbit', 'cpu_idle_pct', 'uIa_rate', 'contract_buffer_bytes', 'made_up'):
            with self.assertRaises(S.LeakageError, msg=bad):
                S.validate_feature_names([bad])
        self.assertTrue(S.validate_feature_names(list(S.FEATURES)))

    def test_ground_truth_file_and_transit_records_refused(self):
        a = make_run(os.path.join(self.d, 'a'))
        with self.assertRaises(S.LeakageError):
            TelemetryIndex(os.path.join(a, 'normalized', 'ground_truth.jsonl'))
        with self.assertRaises(S.LeakageError):
            S.validate_record_tier({'tier': 'G', 'source': 'gt_qdisc'})
        with self.assertRaises(S.LeakageError):
            S.validate_record_tier({'tier': 'E', 'source': 'of_flow', 'entity': {'switch': 'uIa'}})

    def test_samples_contain_only_catalogued_features(self):
        a = make_run(os.path.join(self.d, 'a'))
        out, _ = self.build([a])
        for s in self.samples(out):
            S.validate_feature_names(s['features'].keys())
            self.assertNotIn('contract_buffer_bytes', json.dumps(s['features']))


class TestMissing(Base):
    def test_missing_never_zero(self):
        a = make_run(os.path.join(self.d, 'a'), probe_gap=(8, 30))
        idx = TelemetryIndex(os.path.join(a, 'normalized', 'telemetry.jsonl'))
        v, tm, missing = idx.feature_vector(T0 + 25, 'voip', 'M', lookbacks=(5, 10))
        self.assertIsNone(v['p_rtt_median_ms_mean_10'])
        self.assertIn('p_rtt_median_ms_mean_10', missing)
        self.assertEqual(v['p_windows_n_10'], 0)               # a count, not a missing value
        self.assertGreater(v['p_age_s'], 10)                   # stale but present (last window k=7)

    def test_total_loss_windows_drive_loss_features(self):
        """Feature definitions v2: a no_replies window (probes sent, none returned) is a 100% loss
        measurement for the loss features; RTT/jitter/age stay on the latest window with replies."""
        a = make_run(os.path.join(self.d, 'a'))
        tel = os.path.join(a, 'normalized', 'telemetry.jsonl')
        out = []
        with open(tel) as f:
            for line in f:
                r = json.loads(line)
                if r.get('source') == 'probe' and r['entity']['underlay'] == 'M' and 10 <= r['t_start'] - T0 < 20:
                    r['valid'], r['missing_reason'] = False, 'no_replies'
                    r['values'].update(replies=0, lost_unknown=20, rtt_median_ms=None, rtt_p95_ms=None,
                                       rtt_min_ms=None, jitter_rfc3550_fwd_ms=None, jitter_rfc3550_rev_ms=None)
                out.append(json.dumps(r) + '\n')
        with open(tel, 'w') as f:
            f.write(''.join(out))
        idx = TelemetryIndex(tel)
        T = T0 + 18                                    # windows k <= 14 available (t_end + 2.5 <= T)
        v, tm, missing = idx.feature_vector(T, 'voip', 'M', lookbacks=(5, 10))
        self.assertEqual(v['p_loss_unknown_ratio_last'], 1.0)
        self.assertEqual(v['ctx_M_loss_total_ratio_last'], 1.0)
        self.assertEqual(v['p_loss_fwd_ratio_last'], 0.0)       # direction undetermined, not missing
        self.assertEqual(tm['p_loss_unknown_ratio_last'][0], T0 + 15)   # the k=14 window
        self.assertEqual(v['p_rtt_median_ms_last'], 20.0)       # last window with replies (k=9)
        self.assertEqual(tm['p_rtt_median_ms_last'][0], T0 + 10)
        self.assertAlmostEqual(v['p_age_s'], 8.0)
        self.assertEqual(v['ctx_I_loss_total_ratio_last'], 0.0)  # other underlays unaffected
        self.assertNotIn('p_loss_unknown_ratio_last', missing)
        for name, (t_meas, t_avail) in ((n, t) for n, t in tm.items() if t):
            self.assertLessEqual(t_avail, T, name)               # still causal
        v2 = idx.feature_vector(T0 + 26, 'voip', 'M', lookbacks=(5, 10))[0]   # replies again from k=20
        self.assertEqual(v2['p_loss_unknown_ratio_last'], 0.0)
        self.assertAlmostEqual(v2['p_age_s'], 26 - 23.0)

    def test_missing_required_rejected_with_reason(self):
        a = make_run(os.path.join(self.d, 'a'), probe_gap=(0, 40))
        out, meta = self.build([a])
        self.assertEqual(meta['counts']['samples'], 0)
        self.assertIn('missing_required_feature', meta['counts']['by_reason'])
        with gzip.open(os.path.join(out, 'rejects.jsonl.gz'), 'rt') as f:
            rj = [json.loads(l) for l in f]
        self.assertTrue(all(r['reason'] for r in rj))


class TestLabels(unittest.TestCase):
    thr = Lb.load_thresholds()

    def pk(self, n_calls=2, H=5, loss_every=0, jitter=0.0, rtt=20.0, T=100.0):
        out = []
        for call in range(n_calls):
            for d in ('AB', 'BA'):
                for i in range(50 * H):
                    t = T + i / 50.0
                    lost = loss_every and i % loss_every == 0
                    out.append({'call': call, 'dir': d, 'seq': i, 't_tx': t,
                                't_rx': None if lost else t + 0.01 + (jitter if i % 2 else 0.0), 'rtt_ms': rtt})
        return out

    def test_voip_ok_and_each_condition(self):
        self.assertEqual(Lb.voip_label(self.pk(), 100.0, 5, 2, self.thr)[0], 0)
        lab, m = Lb.voip_label(self.pk(loss_every=20), 100.0, 5, 2, self.thr)
        self.assertEqual(lab, 1)
        self.assertIn('loss_ab', m['violated'])
        lab, m = Lb.voip_label(self.pk(jitter=0.08), 100.0, 5, 2, self.thr)
        self.assertEqual(lab, 1)
        self.assertIn('jitter_ab', m['violated'])
        lab, m = Lb.voip_label(self.pk(rtt=250.0), 100.0, 5, 2, self.thr)
        self.assertEqual((lab, m['violated']), (1, ['rtt_mean']))
        self.assertEqual(m['thresholds_status'], 'PROVISIONAL')

    def test_voip_insufficient_and_outside(self):
        lab, m = Lb.voip_label(self.pk(n_calls=1), 100.0, 5, 2, self.thr)
        self.assertEqual((lab, m['label_reason']), (None, 'insufficient_send'))
        lab, m = Lb.voip_label([], 100.0, 5, 2, self.thr)
        self.assertEqual((lab, m['label_reason']), (None, 'no_ground_truth'))
        lab, m = Lb.voip_label(self.pk(), 100.0, 5, 2, self.thr, traffic_window=(102.0, 200.0))
        self.assertEqual((lab, m['label_reason']), (None, 'outside_traffic_period'))
        self.assertIn('low_loss_resolution', Lb.voip_label(self.pk(H=2), 100.0, 2, 2, self.thr)[1]['flags'])

    def test_bulk(self):
        rx = [(100 + j / 10.0, int(j / 10.0 * 5e6 / 8)) for j in range(80)]
        self.assertEqual(Lb.bulk_label(rx, 101.0, 5, 5, self.thr)[0], 0)
        self.assertEqual(Lb.bulk_label(rx, 101.0, 5, 8, self.thr)[0], 1)
        lab, m = Lb.bulk_label(rx[:30], 101.0, 5, 5, self.thr)
        self.assertEqual((lab, m['label_reason']), (None, 'incomplete_goodput'))

    def test_end_to_end_label_changes_with_ground_truth(self):
        d = tempfile.mkdtemp()
        try:
            a = make_run(os.path.join(d, 'a'), voip_loss_after=20)
            mon = fake_monitor([5_000_000_000], os.path.join(d, 'out'))
            out, meta = B.build([a], os.path.join(d, 'out'), monitor=mon, echo=lambda *_: None)
            with gzip.open(os.path.join(out, 'samples.jsonl.gz'), 'rt') as f:
                ss = [json.loads(l) for l in f if '"voip"' in l]
            early = [s['label'] for s in ss if s['T'] + 5 <= T0 + 20]
            late = [s['label'] for s in ss if s['T'] >= T0 + 20]
            self.assertTrue(early and set(early) == {0})
            self.assertTrue(late and set(late) == {1})
            self.assertFalse(meta['final'])
            self.assertIn('PROVISIONAL', meta['final_blocked_reason'])
        finally:
            shutil.rmtree(d)


class TestSplitsAndMatrix(Base):
    def test_run_separation(self):
        a = make_run(os.path.join(self.d, 'a'), run_id='S0-a-s1', seed=1)
        b = make_run(os.path.join(self.d, 'b'), run_id='S0-b-s3', seed=3)
        out, meta = self.build([a, b])
        with open(os.path.join(out, 'splits.json')) as f:
            splits = json.load(f)
        self.assertEqual(splits, {'S0-a-s1': 'train', 'S0-b-s3': 'test'})
        with self.assertRaises(S.LeakageError):
            check_run_separation([{'run_id': 'r', 'split': 'train'}, {'run_id': 'r', 'split': 'test'}])

    def test_matrix_deterministic_and_valid(self):
        m = X.load_matrix()
        runs = X.enumerate_runs(m, pilot=True)
        self.assertEqual(len(runs), 4 * 3)
        for r in X.enumerate_runs(m):
            if r['scenario_family'] != 'S0' and r['seed'] == 1 and r['demand']['bulk_mbit'] == 5:
                self.assertEqual(X.schedule(r, m), X.schedule(r, m))   # same seed -> same schedule
        with self.assertRaises(ValueError):
            X.validate_schedule([(0, 'delay', {'jitter_ms': 5})])
        with self.assertRaises(ValueError):
            X.validate_schedule([(0, 'rate', {'underlay': 'L', 'dir': 'AB', 'rate_mbit': 30})])


if __name__ == '__main__':
    unittest.main()
