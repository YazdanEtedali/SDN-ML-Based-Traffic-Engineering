#!/usr/bin/python3
"""Telemetry unit tests (stdlib unittest, no root).

  python3 -B -m unittest -v tests/test_telemetry.py   (run from the project root)
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# keep test entries out of the real results/storage_monitor.log
import tempfile as _tf  # noqa: E402
os.environ.setdefault('SDWAN_STORAGE_LOG', os.path.join(_tf.gettempdir(), 'sdwan_test_storage_monitor.log'))
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
sys.path.insert(0, os.path.join(ROOT, 'topology'))

import collector as C  # noqa: E402
from counters import counter_delta, expired_keys  # noqa: E402
from probe import classify_losses, rfc3550_update  # noqa: E402
from schema import LeakageError, assert_feature_columns, decode_cookie  # noqa: E402
from snapshot import assert_no_overlap, build_snapshot, load_records  # noqa: E402


def ck(cls, und, kind, ident=0):
    return (0x5D << 56) | (cls << 48) | (und << 40) | (kind << 32) | ident


class TestJitterAndLoss(unittest.TestCase):
    def test_rfc3550_reference(self):
        transits = [0.010, 0.012, 0.011, 0.015]           # seconds
        j, prev = 0.0, None
        for t in transits:
            j = rfc3550_update(j, prev, t)
            prev = t
        # hand computation: D = 2, 1, 4 ms
        ref = 0.0
        for d in (0.002, 0.001, 0.004):
            ref += (d - ref) / 16.0
        self.assertAlmostEqual(j, ref, places=12)

    def test_constant_offset_cancels(self):
        j1 = j2 = 0.0
        p1 = p2 = None
        for t in (0.010, 0.013, 0.009):
            j1, p1 = rfc3550_update(j1, p1, t), t
            j2, p2 = rfc3550_update(j2, p2, t + 123.0), t + 123.0
        self.assertAlmostEqual(j1, j2, places=9)

    def test_directional_loss(self):
        fwd, rev, unk = classify_losses([3, 5, 100], rx_at_b={5}, refs=[10])
        self.assertEqual((fwd, rev, unk), (1, 1, 1))   # 3 covered by ref 10 -> fwd; 5 seen at B; 100 unknown


class TestCounters(unittest.TestCase):
    def row(self, p, b, s, ns=0):
        return {'packets': p, 'bytes': b, 'dur_s': s, 'dur_ns': ns}

    def test_first(self):
        v, ok, why, _ = counter_delta(None, self.row(1, 100, 5), ['packets', 'bytes'], 1.0)
        self.assertFalse(ok)
        self.assertEqual(why, 'first_sample')
        self.assertNotIn('delta_bytes', v)

    def test_normal_rate(self):
        v, ok, why, fl = counter_delta(self.row(10, 1000, 5), self.row(20, 2250, 6),
                                       ['packets', 'bytes'], 1.0)
        self.assertTrue(ok)
        self.assertEqual(v['delta_bytes'], 1250)
        self.assertAlmostEqual(v['rate_bps'], 10000.0)
        self.assertEqual(fl, [])

    def test_reset_by_counter_and_duration(self):
        for cur in (self.row(5, 500, 7), self.row(30, 3000, 2)):
            v, ok, why, _ = counter_delta(self.row(10, 1000, 5), cur, ['packets', 'bytes'], 1.0)
            self.assertFalse(ok)
            self.assertEqual(why, 'counter_reset')
            self.assertNotIn('delta_bytes', v)          # never a negative delta

    def test_gap_flag(self):
        _, ok, _, fl = counter_delta(self.row(1, 1, 1), self.row(2, 2, 5), ['packets', 'bytes'], 1.0)
        self.assertTrue(ok)
        self.assertIn('gap', fl)

    def test_zero_interval(self):
        _, ok, why, _ = counter_delta(self.row(1, 1, 3), self.row(1, 1, 3), ['packets', 'bytes'], 1.0)
        self.assertFalse(ok)
        self.assertEqual(why, 'zero_interval')

    def test_expired(self):
        self.assertEqual(expired_keys(['a', 'b', 'c'], ['a', 'c']), ['b'])


class TestSchema(unittest.TestCase):
    def test_cookie_directions(self):
        self.assertEqual(decode_cookie(ck(2, 2, 1), 'sA')['direction'], 'AB')
        self.assertEqual(decode_cookie(ck(2, 2, 2), 'sA')['direction'], 'BA')
        self.assertEqual(decode_cookie(ck(1, 1, 1), 'sB')['direction'], 'BA')
        d = decode_cookie(ck(2, 3, 1), 'sA')
        self.assertEqual((d['class'], d['underlay'], d['kind']), ('bulk', 'L', 'ingress'))
        self.assertEqual(decode_cookie(ck(0, 0, 4, 1))['kind'], 'noise_drop_ipv6')

    def test_feature_columns(self):
        ok = ['P|probe|u=I|rtt_median_ms', 'E|of_flow|sw=sA|rate_bps', 'C|controller|policy/voip|policy_underlay',
              'E|config|u=M,dir=AB|contract_rate_mbit', 'P|probe|u=I|rtt_median_ms__missing']
        self.assertTrue(assert_feature_columns(ok))
        for bad in ('G|gt_qdisc|dev=uIa-eth2|backlog_bytes', 'L|label|x|sla_violation',
                    'O|system|vm|cpu_idle_pct', 'G|of_flow|sw=uMa|rate_bps', 'P|probe|u=I|made_up',
                    'malformed'):
            with self.assertRaises(LeakageError):
                assert_feature_columns([bad])


class TestSnapshot(unittest.TestCase):
    def rec(self, tier, source, t_end, t_avail, values, valid=True, entity=None):
        return {'tier': tier, 'source': source, 't_start': t_end - 1, 't_end': t_end, 't_avail': t_avail,
                'entity': entity or {'underlay': 'I'}, 'values': values, 'valid': valid, 'kind': 'sample'}

    def test_future_excluded_and_latest_used(self):
        recs = [self.rec('P', 'probe', 99.0, 101.0, {'rtt_median_ms': 40.0}),
                self.rec('P', 'probe', 100.0, 102.5, {'rtt_median_ms': 140.0})]   # available after T
        f = build_snapshot(recs, T=102.0, lookback_s=5)
        self.assertEqual(f['P|probe|u=I|rtt_median_ms'], 40.0)
        self.assertEqual(f['P|probe|u=I|rtt_median_ms__age_s'], 3.0)

    def test_ground_truth_refused(self):
        with self.assertRaises(LeakageError):
            build_snapshot([self.rec('G', 'gt_qdisc', 99, 99, {'backlog_bytes': 1})], T=100)
        with self.assertRaises(LeakageError):
            build_snapshot([self.rec('L', 'label', 99, 99, {'sla': 1})], T=100)
        with self.assertRaises(LeakageError):
            list(load_records('/tmp/x/normalized/ground_truth.jsonl'))

    def test_overhead_dropped_and_missing_flagged(self):
        recs = [self.rec('O', 'system', 99, 99, {'cpu_idle_pct': 50}, entity={'item': 'vm'}),
                self.rec('P', 'probe', 99, 99, {'rtt_median_ms': None}, valid=False)]
        f = build_snapshot(recs, T=100)
        self.assertFalse(any(k.startswith('O|') for k in f))
        self.assertIsNone(f['P|probe|u=I|rtt_median_ms'])
        self.assertTrue(f['P|probe|u=I|rtt_median_ms__missing'])

    def test_lookback_and_static_config(self):
        recs = [self.rec('P', 'probe', 50, 50, {'rtt_median_ms': 40.0}),
                self.rec('E', 'config', 1, 1, {'contract_rate_mbit': 20.0},
                         entity={'underlay': 'I', 'direction': 'AB'})]
        f = build_snapshot(recs, T=100, lookback_s=5)
        self.assertNotIn('P|probe|u=I|rtt_median_ms', f)          # too old
        self.assertEqual(f['E|config|u=I,dir=AB|contract_rate_mbit'], 20.0)

    def test_outcome_overlap(self):
        self.assertTrue(assert_no_overlap([90, 99.9], outcome_start=100))
        with self.assertRaises(LeakageError):
            assert_no_overlap([90, 100.5], outcome_start=100)


# ---------------------------------------------------------------- offline collector test
class FakeRyu:
    """Scripted Ryu REST: /sdwan/state, /telemetry/stats, /telemetry/events."""
    def __init__(self):
        self.stats, self.events, self.connected, self.policy = [], [], [], {}
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                u = urlparse(self.path)
                since = int(parse_qs(u.query).get('since', ['0'])[0])
                import time
                if u.path == '/sdwan/state':
                    body = {'connected': fake.connected, 'policy': fake.policy, 'migrations': 0,
                            'packet_in': {'total': 0}, 'errors': [], 't': time.time()}
                elif u.path == '/telemetry/stats':
                    items = [s for s in fake.stats if s['seq'] > since]
                    body = {'interval_s': 1.0, 'latest_seq': fake.stats[-1]['seq'] if fake.stats else 0,
                            'oldest_seq': fake.stats[0]['seq'] if fake.stats else None, 'items': items}
                else:
                    items = [e for e in fake.events if e['seq'] > since]
                    body = {'latest_seq': fake.events[-1]['seq'] if fake.events else 0,
                            'oldest_seq': fake.events[0]['seq'] if fake.events else None, 'items': items}
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.srv = HTTPServer(('127.0.0.1', 0), H)
        self.url = 'http://127.0.0.1:%d' % self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def flow(self, seq, sw, t, rows):
        self.stats.append({'seq': seq, 'kind': 'flow', 'switch': sw, 't_request': t - 0.01,
                           't_reply': t, 'complete': True, 'body': rows})


class TestCollectorOffline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ryu = FakeRyu()

    def tearDown(self):
        self.ryu.srv.shutdown()
        self.ryu.srv.server_close()
        shutil.rmtree(self.tmp)

    def make(self):
        a = types.SimpleNamespace(run_dir=self.tmp, ryu=self.ryu.url, interval=1.0, probe_windows=None,
                                  probe_window=1.0, gt=False, duration=0)
        return C.Collector(a)

    def records(self, name='telemetry.jsonl'):
        with open(os.path.join(self.tmp, 'normalized', name)) as f:
            return [json.loads(l) for l in f]

    def test_deltas_reset_expiry_missing_restart(self):
        import time
        now = time.time()
        bulk = ck(2, 2, 1)
        r = lambda p, b, s, cookie=bulk: {'cookie': cookie, 'priority': 200, 'table_id': 0, 'packets': p,
                                          'bytes': b, 'dur_s': s, 'dur_ns': 0, 'match': {'in_port': 2}}
        self.ryu.connected = ['sA']                       # sB etc. disconnected
        self.ryu.flow(1, 'sA', now - 3, [r(10, 1000, 10), r(1, 1, 10, cookie=ck(2, 1, 1))])
        self.ryu.flow(2, 'sA', now - 2, [r(20, 2250, 11)])            # second rule expired
        c = self.make()
        c.cycle()
        # restart: a new collector instance must resume from the checkpoint
        self.ryu.flow(3, 'sA', now - 1, [r(5, 500, 1)])              # rule re-added -> reset
        c2 = self.make()
        self.assertTrue(c2.restarted)
        c2.cycle()
        recs = self.records()
        samples = [x for x in recs if x['source'] == 'of_flow' and x['kind'] == 'sample'
                   and x['entity'].get('cookie') == '0x%x' % bulk]
        self.assertEqual([s['missing_reason'] for s in samples], ['first_sample', None, 'counter_reset'])
        self.assertAlmostEqual(samples[1]['values']['rate_bps'], 10000.0)
        self.assertTrue(all(s['values'].get('delta_bytes', 0) >= 0 for s in samples))
        self.assertEqual(sum(1 for x in recs if x['kind'] == 'expired'), 1)
        miss = {x['entity']['switch'] for x in recs if x.get('missing_reason') == 'switch_disconnected'}
        self.assertIn('sB', miss)
        self.assertNotIn('sA', miss)
        # raw stats written once each (no duplicates across restart)
        with open(os.path.join(self.tmp, 'raw', 'ryu_stats.jsonl')) as f:
            seqs = [json.loads(l)['seq'] for l in f]
        self.assertEqual(seqs, [1, 2, 3])
        # strict separation: no tier G in the feature file; the ground-truth file holds only tier G
        # (transit-switch records are G even with --gt off, because they arrive via Ryu)
        self.assertFalse(any(x['tier'] == 'G' for x in recs))
        gt = self.records('ground_truth.jsonl')
        self.assertTrue(gt and all(x['tier'] == 'G' for x in gt))
        self.assertTrue(all(x['entity']['switch'].startswith('u') for x in gt))
        self.assertFalse(any(v == 0 for x in recs if not x['valid'] for v in x['values'].values()
                             if isinstance(v, (int, float)) and x['kind'] == 'missing'))

    def test_probe_window_gap_and_partial_line(self):
        os.makedirs(os.path.join(self.tmp, 'raw'), exist_ok=True)
        p = os.path.join(self.tmp, 'raw', 'probe_windows.jsonl')
        w = lambda ws: {'underlay': 'M', 'port': 7001, 'window_start': ws, 'window_end': ws + 1,
                        't_avail': ws + 3, 'sent': 20, 'replies': 20, 'lost_fwd': 0, 'lost_rev': 0,
                        'lost_unknown': 0, 'loss_rtt_ratio': 0.0, 'n_rtt': 20, 'rtt_min_ms': 20,
                        'rtt_median_ms': 21, 'rtt_mean_ms': 21, 'rtt_p95_ms': 22, 'rtt_max_ms': 23,
                        'jitter_rfc3550_fwd_ms': 0.1, 'jitter_rfc3550_rev_ms': 0.1, 'seq_first': 0,
                        'seq_last': 19, 'valid': True, 'missing_reason': None}
        with open(p, 'w') as f:
            f.write(json.dumps(w(100)) + '\n' + json.dumps(w(103)) + '\n' + '{"partial')
        c = self.make()
        c.cycle()
        recs = [x for x in self.records() if x['source'] == 'probe']
        self.assertEqual(sum(1 for x in recs if x['kind'] == 'sample'), 2)
        self.assertEqual(sorted(x['t_start'] for x in recs if x['missing_reason'] == 'probe_window_missing'),
                         [101, 102])
        with open(p, 'a') as f:                                    # complete the partial line later
            f.write('ignored": 1}\n')
        c.cycle()   # the completed line is malformed JSON: skipped and recorded, never a crash
        bad = [x for x in self.records() if x.get('missing_reason') == 'malformed_probe_record']
        self.assertEqual(len(bad), 1)


if __name__ == '__main__':
    unittest.main()
