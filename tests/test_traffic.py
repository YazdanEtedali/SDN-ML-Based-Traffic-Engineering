#!/usr/bin/python3
"""Traffic generator tests on loopback (no root, no Mininet): real processes, real sockets.

  python3 -B -m unittest -v tests/test_traffic.py
"""

import gzip
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'traffic'))
sys.path.insert(0, os.path.join(ROOT, 'dataset'))
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
import labels as Lb  # noqa: E402
import voip as V  # noqa: E402

PY = sys.executable
VOIP = os.path.join(ROOT, 'traffic', 'voip.py')
BULK = os.path.join(ROOT, 'traffic', 'bulk.py')
CROSS = os.path.join(ROOT, 'traffic', 'cross.py')


def jload(p):
    with open(p) as f:
        return json.load(f)


def jlines(p):
    with open(p) as f:
        return [json.loads(l) for l in f]


def free_port_base():
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return 20000 + (p % 20000)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d)

    def voip_pair(self, calls=2, dur=3.0, linger=1.0):
        pa, pb = free_port_base(), free_port_base() + 100
        t0 = time.time() + 0.5
        la, lb = os.path.join(self.d, 'a.log'), os.path.join(self.d, 'b.log')
        common = ['--calls', str(calls), '--start-at', str(t0), '--duration', str(dur), '--linger', str(linger)]
        pB = subprocess.Popen([PY, '-B', VOIP, 'run', '--role', 'B', '--peer', '127.0.0.1', '--base-port', str(pb),
                               '--peer-base-port', str(pa), '--log', lb] + common)
        pA = subprocess.Popen([PY, '-B', VOIP, 'run', '--role', 'A', '--peer', '127.0.0.1', '--base-port', str(pa),
                               '--peer-base-port', str(pb), '--log', la] + common)
        return pA, pB, la, lb, t0


class TestVoip(Base):
    def test_bidirectional_accounting_and_rtt(self):
        pA, pB, la, lb, t0 = self.voip_pair(calls=2, dur=3.0)
        self.assertEqual(pA.wait(15), 0)
        self.assertEqual(pB.wait(15), 0)
        out = os.path.join(self.d, 'voip_packets.jsonl.gz')
        s = V.merge(la, lb, out, os.path.join(self.d, 'summary.json'))
        for d in ('AB', 'BA'):
            x = s['directions'][d]
            self.assertGreaterEqual(x['sent'], 2 * 50 * 3 - 2, x)        # 50 pkt/s per call per direction
            self.assertLessEqual(x['sent'], 2 * 50 * 3, x)
            self.assertEqual(x['received'], x['sent'], x)                  # loopback: no loss
            self.assertEqual((x['rx_without_tx'], x['timestamp_mismatch'], x['duplicates']), (0, 0, 0))
            self.assertGreater(x['rtt_samples'], 0.8 * x['sent'])
        with gzip.open(out, 'rt') as f:
            recs = [json.loads(l) for l in f]
        self.assertEqual(set(recs[0]), {'call', 'dir', 'seq', 't_tx', 't_rx', 'rtt_ms'})   # DATASET_SCHEMA §5
        rtts = [r['rtt_ms'] for r in recs if r['rtt_ms'] is not None]
        self.assertTrue(all(-1.0 < r < 25.0 for r in rtts), (min(rtts), max(rtts)))      # loopback app RTT
        self.assertTrue(all(r['t_tx'] >= t0 - 0.01 for r in recs))
        # per-call 20 ms spacing (50 pkt/s)
        ab0 = sorted(r['t_tx'] for r in recs if r['dir'] == 'AB' and r['call'] == 0)
        gaps = [b - a for a, b in zip(ab0, ab0[1:])]
        self.assertAlmostEqual(sum(gaps) / len(gaps), 0.02, delta=0.002)
        # labels from real generator output: no violation on loopback
        lab, lm = Lb.voip_label(recs, t0 + 0.5, 2, 2, Lb.load_thresholds(), (t0, t0 + 3))
        self.assertEqual(lab, 0, lm)

    def test_sequence_loss_detection(self):
        a, b = os.path.join(self.d, 'a.log'), os.path.join(self.d, 'b.log')
        with open(a, 'w') as f:                   # A sent 0..99 on call 0; received B's 0..99
            for s in range(100):
                f.write('T 0 %d %.6f\n' % (s, 100 + s * 0.02))
            for s in range(100):
                f.write('R 0 %d %.6f %.6f\n' % (s, 200 + s * 0.02, 200 + s * 0.02 + 0.03))
        with open(b, 'w') as f:                   # B sent 0..99; received A's except every 10th; one duplicate
            for s in range(100):
                f.write('T 0 %d %.6f\n' % (s, 200 + s * 0.02))
            for s in range(100):
                if s % 10:
                    f.write('R 0 %d %.6f %.6f\n' % (s, 100 + s * 0.02, 100 + s * 0.02 + 0.03))
            f.write('R 0 5 %.6f %.6f\n' % (100.1, 100.2))
        s = V.merge(a, b, os.path.join(self.d, 'o.jsonl.gz'))
        self.assertEqual(s['directions']['AB'], dict(s['directions']['AB'], sent=100, received=90, lost=10,
                                                     duplicates=1))
        self.assertEqual(s['directions']['BA']['lost'], 0)
        with gzip.open(os.path.join(self.d, 'o.jsonl.gz'), 'rt') as f:
            recs = [json.loads(l) for l in f]
        lost = sorted(r['seq'] for r in recs if r['dir'] == 'AB' and r['t_rx'] is None)
        self.assertEqual(lost, list(range(0, 100, 10)))
        lab, lm = Lb.voip_label(recs, 100, 2, 1, Lb.load_thresholds())
        self.assertAlmostEqual(lm.get('loss_ab'), 0.1)                    # 10 of 100 sent in [100, 102)

    def test_shutdown_on_sigterm(self):
        pA, pB, la, lb, _ = self.voip_pair(calls=1, dur=60.0)
        time.sleep(1.5)
        for p in (pA, pB):
            p.send_signal(signal.SIGTERM)
        for p in (pA, pB):
            self.assertEqual(p.wait(5), 0)
        meta = V.read_log(la)['meta']
        self.assertEqual(meta[-1]['event'], 'stop')
        self.assertTrue(meta[-1]['interrupted'])


class TestJitter(unittest.TestCase):
    def test_rfc3550(self):
        self.assertEqual(Lb.rfc3550_jitter([0.05] * 50), 0.0)                 # constant transit
        self.assertAlmostEqual(Lb.rfc3550_jitter([0.0, 0.016]), 0.001)        # J += (|D| - J)/16
        j = Lb.rfc3550_jitter([0.0, 0.01] * 500)                               # alternating 10 ms
        self.assertAlmostEqual(j, 0.01, delta=1e-4)                            # converges to |D|
        # clock offset cancels: same transits + constant offset -> same J
        self.assertAlmostEqual(Lb.rfc3550_jitter([x + 3.0 for x in [0.0, 0.01] * 50]),
                               Lb.rfc3550_jitter([0.0, 0.01] * 50))


class TestBulk(Base):
    def run_bulk(self, mbit=4.0, dur=3.0, term_after=None):
        port = free_port_base()
        t0 = time.time() + 0.5
        out = os.path.join(self.d, 'bulk_rx.jsonl')
        srclog = os.path.join(self.d, 'src.json')
        k = subprocess.Popen([PY, '-B', BULK, 'sink', '--port', str(port), '--start-at', str(t0), '--duration', str(dur),
                              '--linger', '1', '--demand-mbit', str(mbit), '--out', out])
        time.sleep(0.2)
        s = subprocess.Popen([PY, '-B', BULK, 'source', '--dst', '127.0.0.1', '--port', str(port), '--start-at',
                              str(t0), '--duration', str(dur), '--rate-mbit', str(mbit), '--log', srclog])
        if term_after:
            time.sleep(term_after)
            s.send_signal(signal.SIGTERM)
            k.send_signal(signal.SIGTERM)
        return k, s, out, srclog, t0

    def test_receiver_goodput(self):
        k, s, out, srclog, t0 = self.run_bulk(4.0, 3.0)
        self.assertEqual(s.wait(15), 0)
        self.assertEqual(k.wait(15), 0)
        with open(out) as f:
            rx = [json.loads(l) for l in f]
        self.assertTrue(all(b['rx_payload_bytes'] >= a['rx_payload_bytes'] for a, b in zip(rx, rx[1:])))
        self.assertGreaterEqual(len(rx), 0.95 * 4.0 / 0.1)                     # 100 ms samples incl. linger
        self.assertTrue(all(r['demand_mbit'] == 4.0 for r in rx))
        samples = [(r['t'], r['rx_payload_bytes']) for r in rx]
        lab, lm = Lb.bulk_label(samples, t0 + 0.5, 2, 4.0, Lb.load_thresholds(), (t0, t0 + 3))
        self.assertEqual(lab, 0, lm)
        self.assertAlmostEqual(lm['goodput_mbit'], 4.0, delta=0.4)            # receiver-side, paced at 4
        src = jload(srclog)
        self.assertAlmostEqual(src['offered_mbit'], 4.0, delta=0.2)
        self.assertFalse(src['interrupted'])
        meta = jload(out + '.meta.json')
        self.assertEqual(meta['rx_payload_bytes'], src['bytes_written'])     # every written byte was received
        lab, lm = Lb.bulk_label(samples, t0 + 0.5, 2, 8.0, Lb.load_thresholds(), (t0, t0 + 3))
        self.assertEqual(lab, 1)                                               # 4 < 0.9 x 8 -> violation

    def test_shutdown_on_sigterm(self):
        k, s, out, srclog, _ = self.run_bulk(2.0, 60.0, term_after=1.5)
        self.assertEqual(s.wait(5), 0)
        self.assertEqual(k.wait(5), 0)
        self.assertTrue(jload(srclog)['interrupted'])
        self.assertTrue(jload(out + '.meta.json')['interrupted'])


class TestCross(Base):
    def test_schedule_followed(self):
        port = free_port_base()
        t0 = time.time() + 0.5
        sched = [[t0, 4.0], [t0 + 1.0, 8.0], [t0 + 2.0, 0.0]]
        sp = os.path.join(self.d, 's.json')
        with open(sp, 'w') as f:
            json.dump(sched, f)
        k = subprocess.Popen([PY, '-B', CROSS, 'sink', '--port', str(port), '--until', str(t0 + 3),
                              '--out', os.path.join(self.d, 'rx.json')])
        s = subprocess.Popen([PY, '-B', CROSS, 'source', '--dst', '127.0.0.1', '--port', str(port), '--schedule', sp,
                              '--until', str(t0 + 2.5), '--log', os.path.join(self.d, 'tx.jsonl')])
        self.assertEqual(s.wait(10), 0)
        self.assertEqual(k.wait(10), 0)
        steps = jlines(os.path.join(self.d, 'tx.jsonl'))
        app = [x for x in steps if 't_planned' in x]
        self.assertEqual([x['rate_mbit'] for x in app], [4.0, 8.0, 0.0])
        self.assertTrue(all(x['t_applied'] - x['t_planned'] < 0.05 for x in app))
        self.assertAlmostEqual(app[1]['prev_step_bytes'] * 8 / 1e6, 4.0, delta=0.4)    # step 1 at 4 Mbit/s
        self.assertAlmostEqual(app[2]['prev_step_bytes'] * 8 / 1e6, 8.0, delta=0.8)    # step 2 at 8 Mbit/s


if __name__ == '__main__':
    unittest.main()
