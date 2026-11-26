#!/usr/bin/python3
"""Storage monitor tests: injected capacity values only (the real disk is never filled).

  python3 -B -m unittest -v tests/test_storage_monitor.py
"""

import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
sys.path.insert(0, os.path.join(ROOT, 'topology'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))
sys.path.insert(0, os.path.join(ROOT, 'dataset'))
import storage_monitor as SM  # noqa: E402

GB = 1_000_000_000


class FakeStat:
    def __init__(self, avail, total=24 * GB, frsize=4096, reserved=0):
        self.f_frsize = frsize
        self.f_blocks = total // frsize
        self.f_bavail = avail // frsize
        self.f_bfree = (avail + reserved) // frsize


def cfg(**kw):
    c = SM.load_config()
    c.update(kw)
    return c


def tree(path):
    out = {}
    for dp, _, fs in os.walk(path):
        for f in fs:
            p = os.path.join(dp, f)
            out[os.path.relpath(p, path)] = os.path.getsize(p)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.log = os.path.join(self.d, 'storage_monitor.log')
        self.echo = []

    def tearDown(self):
        shutil.rmtree(self.d)

    def mon(self, avail, c=None, clock=time.time, run_dir=None):
        self.avail = [avail]
        return SM.StorageMonitor(self.d, c or cfg(), run_dir=run_dir, statvfs=lambda p: FakeStat(self.avail[0]),
                                 clock=clock, log_path=self.log, echo=self.echo.append)


class TestThresholds(Base):
    def test_levels_by_free_bytes(self):
        m = self.mon(5 * GB)
        self.assertEqual(m.check()['level'], 'OK')
        self.avail[0] = int(1.4 * GB)
        self.assertEqual(m.check()['level'], 'WARNING')
        self.avail[0] = int(0.7 * GB)
        self.assertEqual(m.check()['level'], 'CRITICAL')
        self.assertTrue(any('STORAGE WARNING' in e for e in self.echo))      # console
        self.assertTrue(any('STORAGE CRITICAL' in e for e in self.echo))
        with open(self.log) as f:                                             # persistent log
            levels = [json.loads(l)['level'] for l in f]
        self.assertEqual(levels, ['OK', 'WARNING', 'CRITICAL'])

    def test_boundaries_inclusive(self):
        m = self.mon(int(1.5 * GB))
        self.assertEqual(m.check()['level'], 'WARNING')
        self.avail[0] = int(0.75 * GB)
        self.assertEqual(m.check()['level'], 'CRITICAL')

    def test_percent_threshold_is_more_conservative(self):
        m = self.mon(3 * GB, cfg(warning_used_pct=85.0, critical_used_pct=95.0))
        st = m.check()
        self.assertGreater(st['used_pct'], 85.0)                 # 21 of 24 GB used
        self.assertEqual(st['level'], 'WARNING')                 # bytes alone would say OK

    def test_invalid_config_rejected(self):
        p = os.path.join(self.d, 'bad.json')
        with open(p, 'w') as f:
            json.dump({'warning_free_bytes': 1, 'critical_free_bytes': 2, 'min_start_free_bytes': 3}, f)
        with self.assertRaises(ValueError):
            SM.load_config(p)

    def test_growth_estimate(self):
        now = [1000.0]
        m = self.mon(3 * GB, clock=lambda: now[0])
        m.check()
        now[0] += 100
        self.avail[0] = 3 * GB - 100_000_000            # 1 MB/s consumption
        st = m.check()
        self.assertAlmostEqual(st['consumption_bytes_per_s'], 1e6, delta=1e4)
        self.assertAlmostEqual(st['est_s_to_critical'], (2.9 * GB - 0.75 * GB) / 1e6, delta=50)


class TestPreflight(Base):
    def test_refuses_below_safe_minimum(self):
        m = self.mon(int(1.2 * GB))
        with self.assertRaises(SM.InsufficientStorage):
            m.preflight('test run')
        with open(self.log) as f:
            self.assertTrue(any(json.loads(l).get('event') == 'start_refused' for l in f))
        self.assertTrue(any('refusing to start' in e for e in self.echo))

    def test_allows_above_minimum(self):
        self.assertEqual(self.mon(3 * GB).preflight('ok run')['level'], 'OK')

    def test_collector_refuses_to_start(self):
        c = cfg(min_start_free_bytes=10 ** 18)       # unreachable minimum -> real collector must refuse
        p = os.path.join(self.d, 'cfg.json')
        with open(p, 'w') as f:
            json.dump(c, f)
        run = os.path.join(self.d, 'run')
        r = subprocess.run([sys.executable, '-B', os.path.join(ROOT, 'telemetry', 'collector.py'), '--run-dir', run,
                            '--storage-config', p, '--ryu', 'http://127.0.0.1:9'],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=60,
                           env=dict(os.environ, SDWAN_STORAGE_LOG=self.log))
        self.assertEqual(r.returncode, 3, r.stdout)
        with open(os.path.join(run, 'run_status.json')) as f:
            self.assertEqual(json.load(f)['status'], 'refused_insufficient_storage')
        self.assertFalse(os.path.exists(os.path.join(run, 'normalized')))      # nothing started


class TestSafeStop(Base):
    def test_collector_critical_stops_safely_and_keeps_data(self):
        import collector as C
        from test_telemetry import FakeRyu, ck
        ryu = FakeRyu()
        try:
            ryu.connected = ['sA']
            now = time.time()
            row = {'cookie': ck(2, 2, 1), 'priority': 200, 'table_id': 0, 'packets': 1, 'bytes': 10,
                   'dur_s': 1, 'dur_ns': 0, 'match': {'in_port': 2}}
            ryu.flow(1, 'sA', now - 1, [row])
            run = os.path.join(self.d, 'run')
            a = types.SimpleNamespace(run_dir=run, ryu=ryu.url, interval=1.0, probe_windows=None, probe_window=1.0,
                                      gt=False, duration=0, rotate_seconds=600, rotate_mb=50, keep_plain=False,
                                      storage_config=None)
            c = C.Collector(a)
            c.storage._echo = self.echo.append
            c.storage.log_path = self.log
            c.cycle()
            self.assertIsNone(c.stop_reason)
            before = tree(run)
            c.storage._statvfs = lambda p: FakeStat(int(0.5 * GB))         # disk becomes critical
            c._storage_next = 0
            c.cycle()
            self.assertEqual(c.stop_reason, 'insufficient_storage')
            c.checkpoint()
            c.close()
            c.write_status('stopped_insufficient_storage')
            self.assertTrue(c.f_tel.f.closed and c.f_gt.f.closed and c.f_rstats.f.closed)
            with open(os.path.join(run, 'run_status.json')) as f:
                st = json.load(f)
            self.assertEqual((st['status'], st['stop_reason']), ('stopped_insufficient_storage', 'insufficient_storage'))
            after = tree(run)
            # nothing deleted; data and log files never shrink (state.json / run_status.json are
            # checkpoint files that are rewritten by design every cycle, so only their existence is checked)
            for k, v in before.items():
                self.assertIn(k, after)
                if k.endswith(('.jsonl', '.gz', '.log')):
                    self.assertGreaterEqual(after[k], v, k)
            sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
            import rotation as RT
            recs = list(RT.iter_records(os.path.join(run, 'normalized', 'telemetry.jsonl')))
            self.assertTrue(any(r['source'] == 'storage' and r['values']['level'] == 'CRITICAL' for r in recs))
            self.assertTrue(any(r['source'] == 'of_flow' for r in recs))        # earlier data preserved
        finally:
            ryu.srv.shutdown()
            ryu.srv.server_close()

    def test_dataset_build_stops_at_critical(self):
        import builder as B
        from test_dataset import make_run
        run = make_run(os.path.join(self.d, 'a'), dur=60)
        out_root = os.path.join(self.d, 'out')
        m = self.mon(3 * GB, run_dir=out_root)
        orig = m.check

        def check(context=''):
            self.avail[0] = int(0.5 * GB)       # becomes critical after the preflight
            return orig(context)
        m.preflight('build')
        m.check = check
        with open(os.path.join(ROOT, 'dataset', 'config', 'dataset_config.json')) as f:
            dcfg = json.load(f)
        dcfg['storage_check_every_samples'] = 5
        p = os.path.join(self.d, 'dcfg.json')
        with open(p, 'w') as f:
            json.dump(dcfg, f)
        m.preflight = lambda ctx: None
        out, meta = B.build([run], out_root, config_path=p, monitor=m, echo=lambda *_: None)
        self.assertEqual(meta['status'], 'stopped_insufficient_storage')
        self.assertEqual(meta['counts']['samples'], 5)
        with gzip.open(os.path.join(out, 'samples.jsonl.gz'), 'rt') as f:   # closed + readable
            self.assertEqual(sum(1 for _ in f), 5)


class TestNoDeletion(Base):
    def test_candidates_list_only(self):
        res = os.path.join(self.d, 'results')
        for cat, run, age in (('telemetry', 'old', 7200), ('telemetry', 'new', 10), ('resync', 'r1', 7200)):
            rd = os.path.join(res, cat, run)
            os.makedirs(rd)
            p = os.path.join(rd, 'validation_report.md')
            with open(p, 'w') as f:
                f.write('x' * 100)
            t = time.time() - age
            os.utime(p, (t, t))
        before = tree(res)
        rows = SM.transfer_candidates(res, active_paths=[os.path.join(res, 'resync', 'r1')], min_age_s=3600)
        self.assertEqual(tree(res), before)                                    # nothing moved or deleted
        by = {r['path']: r for r in rows}
        self.assertTrue(by['results/telemetry/old']['candidate'])
        self.assertFalse(by['results/telemetry/new']['candidate'])
        self.assertFalse(by['results/resync/r1']['candidate'])                 # active run never offered
        self.assertTrue(all(r['has_report'] for r in rows))

    def test_monitor_never_touches_files(self):
        rd = os.path.join(self.d, 'run')
        os.makedirs(rd)
        with open(os.path.join(rd, 'data.jsonl'), 'w') as f:
            f.write('{}\n')
        before = tree(rd)
        m = self.mon(int(0.1 * GB), run_dir=rd)
        for _ in range(3):
            m.check()
        with self.assertRaises(SM.InsufficientStorage):
            m.preflight()
        after = tree(rd)
        self.assertEqual({k: v for k, v in after.items() if k != 'storage_monitor.log'}, before)


if __name__ == '__main__':
    unittest.main()
