#!/usr/bin/python3
"""Lightweight storage-capacity monitor (STORAGE_MONITOR.md). Stdlib only, no root.

Never deletes, moves, compresses or overwrites anything. It only measures, logs, warns, refuses to
start a run below the safe minimum, and tells the caller to stop at the critical threshold.

CLI:
  python3 -B telemetry/storage_monitor.py status      [--path DIR] [--run-dir DIR]
  python3 -B telemetry/storage_monitor.py candidates  [--results results]
"""

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG = os.path.join(ROOT, 'config', 'storage_monitor.json')

OK, WARNING, CRITICAL = 'OK', 'WARNING', 'CRITICAL'


class InsufficientStorage(RuntimeError):
    """Raised by preflight() when a new run must not start."""


def load_config(path=None):
    with open(path or DEFAULT_CONFIG) as f:
        cfg = json.load(f)
    cfg = {k: v for k, v in cfg.items() if not k.startswith('_')}
    if cfg['critical_free_bytes'] > cfg['warning_free_bytes']:
        raise ValueError('critical_free_bytes must be <= warning_free_bytes')
    return cfg


def dir_size(path):
    """Bytes of all regular files under path (cheap scandir walk; symlinks not followed)."""
    total = 0
    stack = [path]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def fmt_bytes(n):
    if n is None:
        return '-'
    for unit, div in (('GB', 1e9), ('MB', 1e6), ('kB', 1e3)):
        if abs(n) >= div:
            return '%.2f %s' % (n / div, unit)
    return '%d B' % n


class StorageMonitor:
    def __init__(self, path, config=None, run_dir=None, statvfs=os.statvfs, clock=time.time,
                 log_path=None, echo=print):
        self.path = path
        self.cfg = config if isinstance(config, dict) else load_config(config)
        self.run_dir = run_dir
        self._statvfs, self._clock, self._echo = statvfs, clock, echo
        # Persistent logs: the global log (config, or env SDWAN_STORAGE_LOG) plus an optional per-run log.
        lp = log_path if log_path is not None else os.environ.get('SDWAN_STORAGE_LOG', self.cfg.get('log_path'))
        self.log_path = lp if (not lp or os.path.isabs(lp)) else os.path.join(ROOT, lp)
        self.run_log_path = os.path.join(run_dir, 'storage_monitor.log') if run_dir else None
        self.history = []          # (t, avail) for the growth estimate
        self.last_level = None
        self._run_size = (None, 0.0)
        self.last = None

    # ------------------------------------------------------------------ measurement
    def fs(self):
        st = self._statvfs(self.path)
        total = st.f_blocks * st.f_frsize
        avail = st.f_bavail * st.f_frsize            # available to unprivileged users (df "Avail")
        used = (st.f_blocks - st.f_bfree) * st.f_frsize
        pct = 100.0 * used / max(1, used + avail)   # df "Use%" semantics
        return {'total_bytes': total, 'used_bytes': used, 'avail_bytes': avail, 'used_pct': round(pct, 2)}

    def run_size(self, force=False):
        if not self.run_dir:
            return None
        size, t = self._run_size
        now = self._clock()
        if force or size is None or now - t >= self.cfg.get('run_size_interval_s', 60):
            self._run_size = (dir_size(self.run_dir), now)
        return self._run_size[0]

    def level(self, avail, pct):
        c = self.cfg
        if avail <= c['critical_free_bytes'] or (c.get('critical_used_pct') is not None and pct >= c['critical_used_pct']):
            return CRITICAL
        if avail <= c['warning_free_bytes'] or (c.get('warning_used_pct') is not None and pct >= c['warning_used_pct']):
            return WARNING
        return OK

    def _growth(self, now, avail):
        self.history.append((now, avail))
        win = self.cfg.get('growth_window_s', 600)
        self.history = [(t, a) for t, a in self.history if now - t <= win]
        t0, a0 = self.history[0]
        if now - t0 < 30 or a0 <= avail:
            return None                         # not enough history, or space is not decreasing
        return (a0 - avail) / (now - t0)        # bytes consumed per second (whole filesystem)

    # ------------------------------------------------------------------ API
    def check(self, context=''):
        now = self._clock()
        s = self.fs()
        s['t'] = now
        s['path'] = self.path
        s['level'] = self.level(s['avail_bytes'], s['used_pct'])
        s['run_dir'] = self.run_dir
        s['run_bytes'] = self.run_size()
        rate = self._growth(now, s['avail_bytes'])
        s['consumption_bytes_per_s'] = rate
        if rate:
            s['est_s_to_warning'] = max(0.0, (s['avail_bytes'] - self.cfg['warning_free_bytes']) / rate)
            s['est_s_to_critical'] = max(0.0, (s['avail_bytes'] - self.cfg['critical_free_bytes']) / rate)
        else:
            s['est_s_to_warning'] = s['est_s_to_critical'] = None
        s['context'] = context
        s['thresholds'] = {k: self.cfg.get(k) for k in ('warning_free_bytes', 'critical_free_bytes',
                                                         'warning_used_pct', 'critical_used_pct',
                                                         'min_start_free_bytes')}
        self._log(s)
        if s['level'] != OK or s['level'] != self.last_level:
            self._echo(self.describe(s))
        self.last_level = s['level']
        self.last = s
        return s

    def preflight(self, context='run start'):
        """Refuse to start a new data-generation run below the safe minimum."""
        s = self.check(context=context)
        need = max(self.cfg['min_start_free_bytes'], self.cfg['critical_free_bytes'])
        if s['avail_bytes'] < need or s['level'] == CRITICAL:
            s['refused'] = True
            self._log(dict(s, event='start_refused'))
            msg = ('STORAGE: refusing to start (%s): available %s < safe minimum %s on %s. '
                   'Transfer completed runs to external storage first (see `storage_monitor.py candidates`). '
                   'Nothing was deleted or moved.' % (context, fmt_bytes(s['avail_bytes']), fmt_bytes(need), self.path))
            self._echo(msg)
            raise InsufficientStorage(msg)
        return s

    def describe(self, s):
        est = ''
        if s.get('est_s_to_critical') is not None:
            est = ', est. %.0f min to critical' % (s['est_s_to_critical'] / 60)
        return ('STORAGE %s: %s available of %s (%.1f%% used) on %s; run output %s%s%s' % (
            s['level'], fmt_bytes(s['avail_bytes']), fmt_bytes(s['total_bytes']), s['used_pct'], s['path'],
            fmt_bytes(s['run_bytes']), est, (' [%s]' % s['context']) if s.get('context') else ''))

    def _log(self, s):
        for path in (self.log_path, self.run_log_path):
            if not path:
                continue
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, 'a') as f:
                    f.write(json.dumps(s) + '\n')
            except OSError as e:                   # logging must never break collection
                self._echo('STORAGE: cannot write monitor log %s: %s' % (path, e))


# ---------------------------------------------------------------------- transfer candidates
def transfer_candidates(results_root, active_paths=(), min_age_s=3600, now=None):
    """Completed run directories that could be copied to external storage. Read-only: lists only."""
    now = now or time.time()
    out = []
    for cat in sorted(os.listdir(results_root)):
        cdir = os.path.join(results_root, cat)
        if not os.path.isdir(cdir):
            continue
        for run in sorted(os.listdir(cdir)):
            rdir = os.path.join(cdir, run)
            if not os.path.isdir(rdir):
                continue
            newest = 0.0
            for dp, _, fs in os.walk(rdir):
                for fn in fs:
                    try:
                        newest = max(newest, os.path.getmtime(os.path.join(dp, fn)))
                    except OSError:
                        pass
            age = now - newest if newest else None
            active = any(os.path.abspath(p).startswith(os.path.abspath(rdir)) for p in active_paths)
            reports = [f for f in os.listdir(rdir) if f.endswith(('_report.md', 'report.md', '.md'))]
            out.append({'path': os.path.relpath(rdir, os.path.dirname(results_root)), 'bytes': dir_size(rdir),
                        'age_s': age, 'has_report': bool(reports), 'active': active,
                        'candidate': (not active) and age is not None and age >= min_age_s})
    return sorted(out, key=lambda r: -r['bytes'])


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('status')
    s.add_argument('--path', default=ROOT)
    s.add_argument('--run-dir', default=None)
    s.add_argument('--config', default=None)
    c = sub.add_parser('candidates')
    c.add_argument('--results', default=os.path.join(ROOT, 'results'))
    c.add_argument('--config', default=None)
    a = ap.parse_args()
    cfg = load_config(a.config)
    if a.cmd == 'status':
        m = StorageMonitor(a.path, cfg, run_dir=a.run_dir, log_path='')
        st = m.check(context='status command')
        print(json.dumps({k: st[k] for k in ('level', 'total_bytes', 'used_bytes', 'avail_bytes', 'used_pct',
                                             'run_bytes', 'thresholds')}, indent=1))
    else:
        rows = transfer_candidates(a.results, min_age_s=cfg.get('transfer_candidate_min_age_s', 3600))
        print('%-48s %10s %8s %7s %s' % ('run directory', 'size', 'age', 'report', 'transfer candidate'))
        for r in rows:
            print('%-48s %10s %8s %7s %s' % (r['path'], fmt_bytes(r['bytes']),
                                             '%.1fh' % (r['age_s'] / 3600) if r['age_s'] else '-',
                                             'yes' if r['has_report'] else 'no',
                                             'yes' if r['candidate'] else ('ACTIVE' if r['active'] else 'too recent')))
        print('\nListed only. Nothing was moved or deleted. Copy candidates to external storage manually '
              'and verify the copy before removing anything.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
