#!/usr/bin/python3
"""Rotation / compression unit tests (stdlib unittest, no root).

  python3 -B -m unittest -v tests/test_rotation.py
"""

import gzip
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# keep test entries out of the real results/storage_monitor.log
import tempfile as _tf  # noqa: E402
os.environ.setdefault('SDWAN_STORAGE_LOG', os.path.join(_tf.gettempdir(), 'sdwan_test_storage_monitor.log'))
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
import rotation as R  # noqa: E402


def rec(i):
    # floats with full precision, nested fields, unicode: must survive byte-exact
    return json.dumps({'seq': i, 't': 1794730000.123456789 + i / 7.0, 'v': {'x': i * 0.1, 'u': 'µ'}}) + '\n'


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.active = os.path.join(self.d, 'telemetry.jsonl')
        self.man = R.Manifest(os.path.join(self.d, 'rotation_manifest.jsonl'))

    def tearDown(self):
        shutil.rmtree(self.d)

    def manifest(self):
        with open(self.man.path) as f:
            return [json.loads(l) for l in f]

    def all_text(self):
        return ''.join(R.iter_lines(self.active))


class TestRotation(Base):
    def test_rotate_while_writing_exact(self):
        comp = R.Compressor(self.man)
        comp.start()
        w = R.RotatingJsonl(self.active, self.man, comp, rotate_s=1e9, rotate_bytes=20000)
        expected = []
        reader_errors = []

        def reader():                       # concurrent reader must never crash or see duplicates
            for _ in range(20):
                try:
                    seqs = [json.loads(l)['seq'] for l in R.iter_lines(self.active)]
                    if len(seqs) != len(set(seqs)):
                        reader_errors.append('duplicate while rotating')
                except Exception as e:
                    reader_errors.append(repr(e))
                time.sleep(0.01)
        th = threading.Thread(target=reader)
        th.start()
        for i in range(5000):
            s = rec(i)
            expected.append(s)
            w.write(s)
        th.join()
        w.close()
        comp.stop()
        got = self.all_text()
        self.assertEqual(got, ''.join(expected))                 # byte-exact, ordered, no dup/miss
        m = self.manifest()
        rot = [x for x in m if x['event'] == 'rotated']
        cmp_ = [x for x in m if x['event'] == 'compressed']
        self.assertGreaterEqual(len(rot), 5)
        self.assertEqual(len(cmp_), len(rot))
        self.assertTrue(all(x['verified'] for x in cmp_))
        with open(self.active) as f:
            active_lines = sum(1 for _ in f)
        self.assertEqual(sum(x['records'] for x in rot) + active_lines, 5000)
        self.assertEqual(sum(x['records'] for x in cmp_), sum(x['records'] for x in rot))
        self.assertFalse(reader_errors, reader_errors)
        # only .gz segments remain, each removal recorded
        segs = R.segments(self.active)
        self.assertTrue(all(p is None and g for _, p, g in segs))
        self.assertEqual(len([x for x in m if x['event'] == 'plain_removed_after_verification']), len(rot))

    def test_rotation_by_age_and_reader_mixed(self):
        w = R.RotatingJsonl(self.active, self.man, None, rotate_s=0.05, rotate_bytes=1 << 40)
        exp = []
        for i in range(30):
            exp.append(rec(i))
            w.write(exp[-1])
            time.sleep(0.01)
        w.close()
        segs = R.segments(self.active)
        self.assertGreaterEqual(len(segs), 2)
        R.compress_segment(segs[0][1], self.man)           # mix: first gz, others plain
        self.assertEqual(self.all_text(), ''.join(exp))
        self.assertEqual([r['seq'] for r in R.iter_records(self.active)], list(range(30)))

    def test_interrupted_compression_recovery(self):
        w = R.RotatingJsonl(self.active, self.man, None, rotate_s=1e9, rotate_bytes=1 << 40)
        exp = ''.join(rec(i) for i in range(1000))
        w.write(exp)
        seg = w.rotate()
        w.close()
        with self.assertRaises(RuntimeError):
            R.compress_segment(seg, self.man, _crash_after_tmp=True)
        self.assertTrue(os.path.exists(seg + '.gz.tmp') and os.path.exists(seg))
        self.assertEqual(self.all_text(), exp)                  # tmp is never read
        acts = R.recover(self.active, self.man)
        self.assertIn(('removed_partial_tmp', os.path.basename(seg) + '.gz.tmp'), acts)
        self.assertFalse(os.path.exists(seg + '.gz.tmp') or os.path.exists(seg))
        self.assertEqual(self.all_text(), exp)

    def test_crash_between_rename_and_plain_removal(self):
        w = R.RotatingJsonl(self.active, self.man, None, rotate_s=1e9, rotate_bytes=1 << 40)
        exp = ''.join(rec(i) for i in range(500))
        w.write(exp)
        seg = w.rotate()
        w.close()
        R.compress_segment(seg, self.man, keep_plain=True)      # both copies exist (as after a crash)
        self.assertEqual(self.all_text(), exp)                  # no duplicate read
        acts = R.recover(self.active, self.man)
        self.assertIn(('verified_existing_gz', os.path.basename(seg) + '.gz'), acts)
        self.assertFalse(os.path.exists(seg))
        self.assertEqual(self.all_text(), exp)

    def test_corrupt_gz_never_loses_plain(self):
        w = R.RotatingJsonl(self.active, self.man, None, rotate_s=1e9, rotate_bytes=1 << 40)
        exp = ''.join(rec(i) for i in range(500))
        w.write(exp)
        seg = w.rotate()
        w.close()
        with open(seg + '.gz', 'wb') as f:                      # truncated garbage .gz
            f.write(gzip.compress(exp.encode())[:50])
        acts = R.recover(self.active, self.man)
        self.assertIn(('recompress', os.path.basename(seg)), acts)
        self.assertEqual(self.all_text(), exp)
        self.assertTrue(os.path.exists(seg + '.gz') and not os.path.exists(seg))

    def test_restart_during_rotation(self):
        # crash right after rename (segment exists, no manifest entry, no new active, not compressed)
        w = R.RotatingJsonl(self.active, self.man, None, rotate_s=1e9, rotate_bytes=1 << 40)
        part1 = ''.join(rec(i) for i in range(300))
        w.write(part1)
        w.f.flush()
        w.f.close()
        os.replace(self.active, self.active[:-6] + '.000001.jsonl')
        # restart: recover + new writer continues numbering and appends
        acts = R.recover(self.active, self.man)
        self.assertIn(('compress_pending', 'telemetry.000001.jsonl'), acts)
        w2 = R.RotatingJsonl(self.active, self.man, None, rotate_s=1e9, rotate_bytes=1 << 40)
        self.assertEqual(w2.next_seq, 2)
        part2 = ''.join(rec(i) for i in range(300, 600))
        w2.write(part2)
        w2.rotate()
        w2.close()
        self.assertEqual(self.all_text(), part1 + part2)

    def test_reopen_existing_active_counts_lines(self):
        with open(self.active, 'w') as f:
            f.write(''.join(rec(i) for i in range(10)))
        w = R.RotatingJsonl(self.active, self.man, None, rotate_s=1e9, rotate_bytes=1 << 40)
        self.assertEqual(w.lines, 10)
        w.write(rec(10))
        w.rotate()
        w.close()
        self.assertEqual([x['records'] for x in self.manifest() if x['event'] == 'rotated'], [11])

    def test_partial_active_line_not_yielded(self):
        with open(self.active, 'w') as f:
            f.write(rec(0) + '{"seq": 1, "t"')
        self.assertEqual([r['seq'] for r in R.iter_records(self.active)], [0])

    def test_plain_and_gz_single_files(self):
        p = os.path.join(self.d, 'x.jsonl.gz')
        with gzip.open(p, 'wt') as f:
            f.write(rec(1) + rec(2))
        self.assertEqual([r['seq'] for r in R.iter_records(p)], [1, 2])


class TestDedupe(Base):
    def test_rid_and_raw_seq_dedupe(self):
        recs = [{'rid': 'a', 'v': 1}, {'rid': 'b', 'v': 2}, {'rid': 'a', 'v': 1},        # repeat after crash
                {'seq': 5, 'kind': 'flow', 't_request': 1.0}, {'seq': 5, 'kind': 'flow', 't_request': 1.0},
                {'seq': 5, 'kind': 'flow', 't_request': 9.0}]                            # Ryu restarted: legit
        with open(self.active, 'w') as f:
            f.write(''.join(json.dumps(r) + '\n' for r in recs))
        got = list(R.iter_records(self.active))
        self.assertEqual(len(got), 4)
        self.assertEqual(len(list(R.iter_records(self.active, dedupe=False))), 6)

    def test_collector_reprocessing_is_deduplicated(self):
        """Simulate a hard kill after records were written but before the checkpoint."""
        sys.path.insert(0, os.path.join(ROOT, 'topology'))
        sys.path.insert(0, os.path.join(ROOT, 'tests'))
        import types
        import collector as C
        from test_telemetry import FakeRyu, ck
        ryu = FakeRyu()
        try:
            now = time.time()
            ryu.connected = ['sA', 'sB']
            row = lambda p, b, d: {'cookie': ck(2, 2, 1), 'priority': 200, 'table_id': 0, 'packets': p,
                                   'bytes': b, 'dur_s': d, 'dur_ns': 0, 'match': {'in_port': 2}}
            ryu.flow(1, 'sA', now - 2, [row(1, 100, 1)])
            ryu.flow(2, 'sA', now - 1, [row(2, 200, 2)])
            a = types.SimpleNamespace(run_dir=self.d, ryu=ryu.url, interval=1.0, probe_windows=None,
                                      probe_window=1.0, gt=False, duration=0, rotate_seconds=0, rotate_mb=0,
                                      keep_plain=False)
            c = C.Collector(a)
            st_before = json.dumps(c.st)              # checkpoint content before the cycle
            c.cycle()
            with open(c.state_path, 'w') as f:        # "crash": checkpoint of this cycle never happened
                f.write(st_before)
            c2 = C.Collector(a)
            c2.cycle()                                # re-processes seq 1 and 2
            p = os.path.join(self.d, 'normalized', 'telemetry.jsonl')
            stored = [r for r in R.iter_records(p, dedupe=False) if r['source'] == 'of_flow' and r['kind'] == 'sample']
            read = [r for r in R.iter_records(p) if r['source'] == 'of_flow' and r['kind'] == 'sample']
            self.assertEqual(len(stored), 4)          # at-least-once in storage
            self.assertEqual(len(read), 2)            # exactly-once when read
            raw = os.path.join(self.d, 'raw', 'ryu_stats.jsonl')
            self.assertEqual([r['seq'] for r in R.iter_records(raw)], [1, 2])
        finally:
            ryu.srv.shutdown()
        ryu.srv.server_close()


if __name__ == '__main__':
    unittest.main()
