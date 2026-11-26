#!/usr/bin/python3
"""Experiment runner: executes planned runs one at a time, each fully independent. Run as root.

  sudo /usr/bin/python3 -B dataset/runner.py --plan pilot --out dataset/raw/pilot

Per run (lifecycle, see RUNNER.md):
  1 preflight (root, clean environment, storage preflight)   2 exclusive new attempt directory
  3 fresh Ryu (own policy file)                              4 P2 topology + nominal profile
  5 class->underlay assignment, verified (barrier + read-back by Ryu, then state check)
  6 probes + collector (--gt)                                7 traffic generators (VoIP both ways, Bulk A->B)
  8 seeded scenario actions at their planned offsets          9 ground truth collected by the generators
  10 stop traffic, probes, collector (SIGTERM, files closed) 11 merge/flush ground truth
  12 cleanup (tc, Mininet, Ryu) and verification             13 run validation, manifest, run_status
Resume: a run with an accepted attempt (status validated + unchanged manifest) is skipped; other
runs get a NEW attempt directory. Nothing is ever overwritten or deleted.
"""

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
import traceback
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'topology'))
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
import experiments as E  # noqa: E402
import run_validation as RV  # noqa: E402
import underlays as U  # noqa: E402
from storage_monitor import CRITICAL, WARNING, InsufficientStorage, StorageMonitor  # noqa: E402

PY = '/usr/bin/python3'
RYU = '/home/yazdan/.local/bin/ryu-manager'
CTRL = os.path.join(ROOT, 'controller', 'sdwan_controller.py')
PROBE = os.path.join(ROOT, 'telemetry', 'probe.py')
COLLECTOR = os.path.join(ROOT, 'telemetry', 'collector.py')
VOIP = os.path.join(ROOT, 'traffic', 'voip.py')
BULK = os.path.join(ROOT, 'traffic', 'bulk.py')
CROSS = os.path.join(ROOT, 'traffic', 'cross.py')
REST = 'http://127.0.0.1:8080'
THRESHOLDS = os.path.join(HERE, 'config', 'sla_thresholds.json')
DATASET_CFG = os.path.join(HERE, 'config', 'dataset_config.json')
PROC_PATTERN = 'ryu-manager|collector.py|probe.py|traffic/voip.py|traffic/bulk.py|traffic/cross.py|mininet:'
CODE_FILES = ['dataset/runner.py', 'dataset/run_validation.py', 'dataset/experiments.py', 'traffic/voip.py',
              'traffic/bulk.py', 'traffic/cross.py', 'telemetry/collector.py', 'telemetry/probe.py',
              'controller/sdwan_controller.py', 'topology/underlays.py', 'topology/sdwan_topo.py']
_STOP = [False]


class RunAborted(Exception):
    pass


def sh(cmd, timeout=30):
    p = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=timeout)
    return p.returncode, p.stdout.strip()


def rest(method, path, body=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(REST + path, data=data, method=method, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def port_busy(port):
    s = socket.socket()
    try:
        return s.connect_ex(('127.0.0.1', port)) == 0
    finally:
        s.close()


def env_problems():
    """Everything that would let one run leak into the next. Empty list = clean."""
    probs = []
    br = sh('ovs-vsctl list-br')[1]
    if br:
        probs.append('ovs bridges: %s' % br.replace('\n', ','))
    for p in (6653, 8080):
        if port_busy(p):
            probs.append('port %d in use' % p)
    left = sh("pgrep -af '%s' | grep -v pgrep" % PROC_PATTERN)[1]
    if left:
        probs.append('processes: %s' % left.replace('\n', ' | ')[:300])
    links = sh("ip -o link show | grep -E ' (s[AB]|u[MIL][ab]|h[AB][vbp]|xI[ab])-eth' | awk -F': ' '{print $2}'")[1]
    if links:
        probs.append('interfaces: %s' % links.replace('\n', ',')[:300])
    return probs


def force_cleanup(log):
    """Targeted cleanup of this project's processes and Mininet state (never touches data)."""
    sh("pkill -TERM -f '%s'" % PROC_PATTERN)
    time.sleep(1.5)
    sh("pkill -KILL -f '%s'" % PROC_PATTERN)
    rc, out = sh('/usr/local/bin/mn -c', timeout=120)
    log('force cleanup: mn -c rc=%d' % rc)


def chown_tree(path):
    uid, gid = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
    if not (uid and gid):
        return
    for dp, ds, fs in os.walk(path):
        for x in [dp] + [os.path.join(dp, f) for f in fs]:
            try:
                os.chown(x, int(uid), int(gid))
            except OSError:
                pass


def next_attempt_dir(out_root, run_id):
    n = 1
    while True:
        d = os.path.join(out_root, '%s__a%d' % (run_id, n))
        try:
            os.makedirs(d)            # exclusive: never reuse an existing directory
            return d, n
        except FileExistsError:
            n += 1


def attempts(out_root, run_id):
    if not os.path.isdir(out_root):
        return []
    return sorted(os.path.join(out_root, d) for d in os.listdir(out_root) if d.startswith(run_id + '__a'))


def accepted_attempt(out_root, run_id):
    for d in attempts(out_root, run_id):
        if RV.is_accepted(d):
            return d
    return None


REORDER_GUARD = 'rate 1000mbit'


class Stage2State:
    """Current stage-2 netem (delay, loss) per underlay/direction, so delay and loss compose.

    Reordering guard (matrix v2): netem orders its queue by time_to_send, so lowering the delay
    while packets are queued would release newer packets first (reordering). With a netem `rate`
    configured, the kernel schedules every packet after the previous one (FIFO). From the first
    delay change on an underlay/direction until the end of the run its netem carries
    `rate 1000mbit` (12 us per 1500 B packet: no measurable rate limit at <= 25 Mbit/s)."""

    def __init__(self):
        self.s = {(u, d): {'delay_ms': U.NOMINAL[u][d]['delay_ms'], 'loss': 0.0, 'guard': False}
                  for u in U.UNDERLAYS for d in ('AB', 'BA')}

    def apply(self, u, d):
        x = self.s[(u, d)]
        extra = 'loss %g%%' % (100 * x['loss']) if x['loss'] > 0 else ''
        if x.get('guard'):
            extra = (extra + ' ' + REORDER_GUARD).strip()
        return U.set_stage2(u, d, x['delay_ms'], extra)


def apply_action(st, action, p):
    """Apply one scenario action through the approved mechanisms. Returns a description."""
    if action == 'delay':
        x = st.s[(p['underlay'], p['dir'])]
        x['delay_ms'] = U.NOMINAL[p['underlay']][p['dir']]['delay_ms'] + p['extra_ms']
        x['guard'] = True
        return st.apply(p['underlay'], p['dir'])
    if action == 'loss':
        st.s[(p['underlay'], p['dir'])]['loss'] = p['loss']
        return st.apply(p['underlay'], p['dir'])
    if action == 'rate':
        return U.set_rate(p['underlay'], p['dir'], p['rate_mbit'])
    if action == 'nominal':
        us = list(U.UNDERLAYS) if p['underlay'] == 'all' else [p['underlay']]
        done = []
        for u in us:
            for d in ('AB', 'BA'):
                st.s[(u, d)].update(delay_ms=U.NOMINAL[u][d]['delay_ms'], loss=0.0)    # guard kept
                done.append(st.apply(u, d))
                done.append(U.set_rate(u, d, U.NOMINAL[u][d]['rate_mbit']))
        return ','.join(done)
    if action == 'cross_load':
        return 'delegated to cross.py schedule'
    raise ValueError('action %s not supported by the runner' % action)


class Runner:
    def __init__(self, a):
        self.a = a
        self.rcfg = RV.load_runner_config(a.runner_config)
        self.m = E.load_matrix(a.matrix)
        self.out = os.path.abspath(a.out)
        os.makedirs(self.out, exist_ok=True)
        self.log_f = open(os.path.join(self.out, 'runner.log'), 'a')

    def log(self, msg):
        line = '%s %s' % (time.strftime('%H:%M:%S'), msg)
        print(line, flush=True)
        self.log_f.write(line + '\n')
        self.log_f.flush()

    # ------------------------------------------------------------------ plan
    def plan(self):
        if self.a.plan_file:
            with open(self.a.plan_file) as f:
                pf = json.load(f)
            runs = pf['runs']
            if self.a.only:
                runs = [r for r in runs if r['run_id'] in self.a.only]
            return runs
        runs = E.enumerate_runs(self.m, pilot=(self.a.plan == 'pilot'))
        if self.a.only:
            runs = [r for r in runs if r['run_id'] in self.a.only]
        for r in runs:
            fam = self.m['families'][r['scenario_family']]['name']
            if fam in ('outage', 'gradual_degradation'):
                # link down/up and loss ramps are not implemented in this runner version
                raise SystemExit('family %s not supported by runner version 1' % fam)
        return runs

    def run_all(self):
        runs = self.plan()
        self.log('plan %s: %d runs -> %s' % (self.a.plan, len(runs), self.out))
        summary = []
        for spec in runs:
            if _STOP[0]:
                self.log('stop requested; remaining runs not started')
                break
            if self.a.deadline:
                need = spec.get('duration_s', self.m['run_duration_s']) + self.a.run_overhead_s
                left = self.a.deadline - time.time()
                if need > left:
                    self.log('DEADLINE: %s not started (needs ~%.0f s, %.0f s left before the run deadline)'
                             % (spec['run_id'], need, left))
                    summary.append({'run_id': spec['run_id'], 'status': 'not_started_deadline'})
                    continue
            acc = accepted_attempt(self.out, spec['run_id'])
            if acc:
                self.log('SKIP %s: already validated (%s)' % (spec['run_id'], os.path.basename(acc)))
                summary.append({'run_id': spec['run_id'], 'status': 'skipped_validated', 'dir': acc})
                continue
            st = self.run_one(spec)
            summary.append(st)
            if st['status'] == 'incomplete_storage':
                self.log('STORAGE: stopping the plan; no further runs are started')
                break
            if st['status'] != 'validated' and not st.get('cleanup', {}).get('clean', False):
                self.log('environment not clean after a failed run; stopping the plan')
                break
        RV.write_json(os.path.join(self.out, 'plan_summary_%s.json' % time.strftime('%Y%m%d_%H%M%S')), summary)
        chown_tree(self.out)
        return summary

    # ------------------------------------------------------------------ one run
    def run_one(self, spec):
        rid = spec['run_id']
        probs = env_problems()
        if probs:
            self.log('environment not clean before %s: %s -> targeted cleanup' % (rid, probs))
            force_cleanup(self.log)
            probs = env_problems()
            if probs:
                raise SystemExit('ABORT: environment still not clean: %s' % probs)
        mon = StorageMonitor(self.out, self.a.storage_config, run_dir=None)
        try:
            mon.preflight('experiment run %s' % rid)
        except InsufficientStorage as e:
            self.log('REFUSED %s: %s' % (rid, e))
            return {'run_id': rid, 'status': 'refused_insufficient_storage', 'cleanup': {'clean': True}}
        rd, n = next_attempt_dir(self.out, rid)
        mon = StorageMonitor(self.out, self.a.storage_config, run_dir=rd, statvfs=self._statvfs_injector())
        avail0 = mon.fs()['avail_bytes']
        for sub in ('controller', 'raw', 'gt_app', 'gt_scenario'):
            os.makedirs(os.path.join(rd, sub))
        self.log('=== RUN %s attempt %d -> %s' % (rid, n, rd))
        status = {'run_id': rid, 'attempt': n, 'status': 'running', 't_start': time.time(), 'stage': 'init',
                  'storage': {'worst_level': 'OK', 'avail_start': avail0}}
        RV.write_json(os.path.join(rd, 'run_status.json'), status)
        sched = [tuple(x) for x in spec['schedule']] if 'schedule' in spec else E.schedule(spec, self.m)
        rc = self._run_config(spec, n, sched)
        RV.write_json(os.path.join(rd, 'gt_scenario', 'schedule.json'), sched)
        ctx = {'rd': rd, 'procs': {}, 'host_procs': [], 'net': None, 'ryu': None, 'mon': mon, 'status': status}
        err = None
        try:
            self._execute(spec, rc, sched, ctx)
        except RunAborted as e:
            err = str(e)
        except Exception as e:                             # keep data, record, clean up
            err = '%s: %s' % (type(e).__name__, e)
            self.log(traceback.format_exc())
        finally:
            self._teardown(ctx)
        status['error'] = err
        status['stage'] = 'postprocess'
        try:
            self._postprocess(rd)
        except Exception as e:
            status['postprocess_error'] = '%s: %s' % (type(e).__name__, e)
            self.log(traceback.format_exc())
        status['cleanup'] = self._verify_clean()
        status['t_end'] = time.time()
        fs = mon.fs()
        status['storage'].update(avail_end=fs['avail_bytes'], fs_consumed_bytes=avail0 - fs['avail_bytes'])
        RV.write_json(os.path.join(rd, 'run_status.json'), status)
        ok, checks = RV.validate_run(rd, self.rcfg)
        status['validation'] = checks
        if status['storage']['worst_level'] == CRITICAL:
            status['status'] = 'incomplete_storage'
        elif err and _STOP[0]:
            status['status'] = 'interrupted'
        elif err or status.get('postprocess_error') or not ok:
            status['status'] = 'failed'
        else:
            status['status'] = 'validated'
        man = RV.write_manifest(rd)
        status['run_dir_bytes'] = man['total_bytes']
        RV.write_json(os.path.join(rd, 'run_status.json'), status)
        chown_tree(rd)
        bad = [c for c in checks if not c['ok']]
        self.log('=== %s %s: %s; %d/%d checks ok; %s; run dir %.2f MB; fs consumed %.2f MB' % (
            rid, status['status'].upper(), err or 'no error', len(checks) - len(bad), len(checks),
            '; '.join('%s (%s)' % (c['check'], c['detail']) for c in bad)[:600],
            man['total_bytes'] / 1e6, status['storage']['fs_consumed_bytes'] / 1e6))
        return {'run_id': rid, 'attempt': n, 'status': status['status'], 'dir': rd, 'error': err,
                'failed_checks': [c['check'] for c in bad], 'run_dir_bytes': man['total_bytes'],
                'cleanup': status['cleanup']}

    def _statvfs_injector(self):
        """Test-only: --inject-storage-critical-after S makes statvfs report 0.5 GB free after S seconds."""
        if self.a.inject_storage_critical_after is None:
            return os.statvfs
        t_inj = time.time() + self.a.inject_storage_critical_after

        class Fake:
            def __init__(self, real):
                self.f_frsize, self.f_blocks, self.f_bfree = real.f_frsize, real.f_blocks, real.f_bfree
                self.f_bavail = 500_000_000 // real.f_frsize

        return lambda p: Fake(os.statvfs(p)) if time.time() >= t_inj else os.statvfs(p)

    def _run_config(self, spec, n, sched):
        with open(THRESHOLDS) as f:
            thr = json.load(f)
        code = {f: RV.sha256_file(os.path.join(ROOT, f)) for f in CODE_FILES}
        v2 = 'schedule' in spec
        mfile = self.a.plan_file if v2 else (self.a.matrix or E.DEFAULT_MATRIX)
        rc = {
            'run_id': spec['run_id'], 'attempt': n, 'scenario_family': spec['scenario_family'],
            'scenario_name': spec['scenario_family'] if v2 else self.m['families'][spec['scenario_family']]['name'],
            'seed': spec['seed'], 'target': spec.get('target'), 'episodes': spec.get('episodes'),
            'calibration_of': spec.get('calibration_of'),
            'assignment': spec['assignment'], 'demand': spec['demand'], 'voip_pps': 50,
            'duration_s': float(spec['duration_s'] if v2 else self.m['run_duration_s']),
            'lead_in_s': None if v2 else self.m['lead_in_s'],
            'scenario_s': None if v2 else self.m['scenario_s'], 'tail_s': None if v2 else self.m['tail_s'],
            'traffic_start': None, 'traffic_end': None, 'schedule_file': 'gt_scenario/schedule.json',
            'matrix': {'version': spec.get('matrix_version') if v2 else self.m['version'],
                       'status': 'APPROVED_V2' if v2 else self.m['status'],
                       'pilot_status': None if v2 else self.m.get('pilot', {}).get('status'),
                       'file': os.path.relpath(mfile, ROOT), 'sha256': RV.sha256_file(mfile)},
            'reorder_guard': REORDER_GUARD if v2 else None,
            'thresholds': {'version': thr.get('version'), 'status': thr.get('status'),
                           'sha256': RV.sha256_file(THRESHOLDS)},
            'dataset_config_sha256': RV.sha256_file(DATASET_CFG),
            'runner_config': self.rcfg, 'nominal_profile': U.NOMINAL, 'code_sha256': code,
            'environment': {'kernel': os.uname().release, 'python': sys.version.split()[0],
                            'ovs': sh('ovs-vsctl --version | head -1')[1], 'ryu': '4.34'},
            'hosts': {k: v[0] for k, v in U.HOSTS.items()},
        }
        RV.write_json(os.path.join(self._rd_for(spec, n), 'run_config.json'), rc)
        return rc

    def _rd_for(self, spec, n):
        return os.path.join(self.out, '%s__a%d' % (spec['run_id'], n))

    def _set_stage(self, ctx, stage):
        ctx['status']['stage'] = stage
        RV.write_json(os.path.join(ctx['rd'], 'run_status.json'), ctx['status'])
        self.log('  [%s] %s' % (os.path.basename(ctx['rd']), stage))

    def _execute(self, spec, rc, sched, ctx):
        from sdwan_topo import build_net
        rd, R = ctx['rd'], self.rcfg
        asg = spec['assignment']
        # 3 Ryu
        self._set_stage(ctx, 'start_ryu')
        env = dict(os.environ, SDWAN_POLICY_FILE=os.path.join(rd, 'controller', 'policy_state.json'))
        ctx['ryu'] = subprocess.Popen([PY, RYU, '--ofp-listen-host', '127.0.0.1', '--ofp-tcp-listen-port', '6653',
                                       '--wsapi-host', '127.0.0.1', '--wsapi-port', '8080', CTRL],
                                      stdout=open(os.path.join(rd, 'controller', 'ryu.log'), 'w'),
                                      stderr=subprocess.STDOUT, env=env, start_new_session=True)
        if not self._wait(lambda: self._rest_ok(), 30):
            raise RunAborted('Ryu REST did not come up')
        rest('POST', '/telemetry/config', {'interval': 1.0})
        # 4 topology
        self._set_stage(ctx, 'start_topology')
        net = build_net()
        ctx['net'] = net
        net.build()
        net.start()
        if not net.waitConnected(timeout=30):
            raise RunAborted('switches did not connect')
        net.staticArp()
        U.apply_profile()
        U.apply_cross_release(net)
        shown = U.show_all()
        bad = [i for i, q in shown.items() if not ('htb' in q or 'netem' in q)]
        if bad:
            raise RunAborted('nominal profile not applied on %s' % bad)
        # 5 assignment
        self._set_stage(ctx, 'assign')
        for cls in ('voip', 'bulk'):
            r = rest('POST', '/sdwan/policy', {'class': cls, 'underlay': asg[cls], 'grace_s': 0.5})
            if 'error' in r:
                raise RunAborted('policy %s=%s refused: %s' % (cls, asg[cls], r))
        st = rest('GET', '/sdwan/state')
        want = {'voip': asg['voip'], 'bulk': asg['bulk']}
        if not (st.get('policy_consistent') and all(st['applied'].get(e) == want for e in ('sA', 'sB'))):
            raise RunAborted('assignment not applied: %s' % st.get('applied'))
        ctx['status']['assignment_verified'] = st['applied']
        # 6 probes + collector
        self._set_stage(ctx, 'start_telemetry')
        raw = os.path.join(rd, 'raw')
        ctx['host_procs'].append(('reflector', net['hBp'].popen(
            [PY, '-B', PROBE, 'reflector', '--ports', '7001,7002,7003'],
            stdout=open(os.path.join(raw, 'reflector.log'), 'w'), stderr=subprocess.STDOUT)))
        ctx['host_procs'].append(('agent', net['hAp'].popen(
            [PY, '-B', PROBE, 'agent', '--dst', U.HOSTS['hBp'][0], '--out-dir', raw],
            stdout=open(os.path.join(raw, 'agent.log'), 'w'), stderr=subprocess.STDOUT)))
        cmd = [PY, '-B', COLLECTOR, '--run-dir', rd, '--gt', '--status-file', 'collector_status.json',
               '--rotate-seconds', str(R['collector_rotate_s'])]
        if self.a.storage_config:
            cmd += ['--storage-config', self.a.storage_config]
        ctx['procs']['collector'] = subprocess.Popen(cmd, stdout=open(os.path.join(rd, 'collector.log'), 'w'),
                                                     stderr=subprocess.STDOUT, start_new_session=True)
        time.sleep(R['telemetry_warmup_s'])
        if ctx['procs']['collector'].poll() is not None:
            raise RunAborted('collector exited early rc=%s' % ctx['procs']['collector'].returncode)
        # 7 traffic
        self._set_stage(ctx, 'traffic')
        dur = rc['duration_s']
        ts = round(time.time() + R['traffic_start_delay_s'], 3)
        te = ts + dur
        rc['traffic_start'], rc['traffic_end'] = ts, te
        RV.write_json(os.path.join(rd, 'run_config.json'), rc)
        g = os.path.join(rd, 'gt_app')
        gs = os.path.join(rd, 'gt_scenario')
        calls, mbit = spec['demand']['voip_calls'], spec['demand']['bulk_mbit']
        hp = ctx['host_procs']
        lg = str(R['generator_linger_s'])
        hp.append(('bulk_sink', net['hBb'].popen(
            [PY, '-B', BULK, 'sink', '--port', str(R['bulk_port']), '--start-at', str(ts), '--duration', str(dur),
             '--linger', lg, '--demand-mbit', str(mbit), '--out', os.path.join(g, 'bulk_rx.jsonl')],
            stdout=open(os.path.join(g, 'bulk_sink.out'), 'w'), stderr=subprocess.STDOUT)))
        for role, h, peer in (('B', 'hBv', 'hAv'), ('A', 'hAv', 'hBv')):
            hp.append(('voip_%s' % role, net[h].popen(
                [PY, '-B', VOIP, 'run', '--role', role, '--peer', U.HOSTS[peer][0], '--calls', str(calls),
                 '--base-port', str(R['voip_base_port']), '--start-at', str(ts), '--duration', str(dur),
                 '--linger', lg, '--log', os.path.join(g, 'voip_%s.log' % role)],
                stdout=open(os.path.join(g, 'voip_%s.out' % role), 'w'), stderr=subprocess.STDOUT)))
        cross = [(ts + t, round(p['fraction'] * U.NOMINAL['I']['AB']['rate_mbit'], 3))
                 for t, a, p in sched if a == 'cross_load']
        if cross:
            RV.write_json(os.path.join(gs, 'cross_schedule.json'), cross)
            hp.append(('cross_sink', net['xIb'].popen(
                [PY, '-B', CROSS, 'sink', '--port', str(R['cross_port']), '--until', str(te + 2),
                 '--out', os.path.join(gs, 'cross_rx.json')], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)))
        time.sleep(0.5)
        hp.append(('bulk_source', net['hAb'].popen(
            [PY, '-B', BULK, 'source', '--dst', U.HOSTS['hBb'][0], '--port', str(R['bulk_port']), '--start-at', str(ts),
             '--duration', str(dur), '--rate-mbit', str(mbit), '--log', os.path.join(g, 'bulk_source.json')],
            stdout=open(os.path.join(g, 'bulk_source.out'), 'w'), stderr=subprocess.STDOUT)))
        if cross:
            hp.append(('cross_source', net['xIa'].popen(
                [PY, '-B', CROSS, 'source', '--dst', U.HOSTS['xIb'][0], '--port', str(R['cross_port']),
                 '--schedule', os.path.join(gs, 'cross_schedule.json'), '--until', str(te),
                 '--log', os.path.join(gs, 'cross_tx.jsonl')], stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT)))
        # 8 scenario + monitoring
        st2 = Stage2State()
        af = open(os.path.join(gs, 'actions.jsonl'), 'w', buffering=1)
        pending = sorted(enumerate(sched), key=lambda x: x[1][0])
        next_storage = time.time()
        inj = self.a.inject_failure_after
        try:
            while time.time() < te + R['generator_linger_s']:
                now = time.time()
                while pending and now >= ts + pending[0][1][0]:
                    i, (off, action, p) = pending.pop(0)
                    t_app = time.time()
                    try:
                        desc, rcode, er = apply_action(st2, action, p), 0, None
                    except Exception as e:
                        desc, rcode, er = None, 1, str(e)
                    af.write(json.dumps({'i': i, 'offset_s': off, 't_planned': ts + off, 't_applied': t_app,
                                         'lateness_s': round(t_app - (ts + off), 4), 'action': action,
                                         'params': p, 'target': desc, 'rc': rcode, 'error': er}) + '\n')
                    if rcode:
                        raise RunAborted('scenario action failed: %s %s: %s' % (action, p, er))
                if now >= next_storage:
                    s = ctx['mon'].check('run %s' % spec['run_id'])
                    lv = s['level']
                    if lv == CRITICAL or (lv == WARNING and ctx['status']['storage']['worst_level'] == 'OK'):
                        ctx['status']['storage']['worst_level'] = lv
                    if lv == CRITICAL:
                        raise RunAborted('storage CRITICAL (%.2f GB free): run stopped safely' % (s['avail_bytes'] / 1e9))
                    next_storage = now + R['storage_check_s']
                c = ctx['procs']['collector'].poll()
                if c is not None:
                    if c == 4:
                        ctx['status']['storage']['worst_level'] = CRITICAL
                    raise RunAborted('collector exited during the run (rc=%s)' % c)
                for name, pr in hp:
                    if pr.poll() is not None and now < te - 1 and name not in ('cross_sink',):
                        raise RunAborted('%s exited early (rc=%s)' % (name, pr.returncode))
                if inj is not None and now >= ts + inj:
                    raise RunAborted('injected failure (test only)')
                if _STOP[0]:
                    raise RunAborted('stop requested (signal)')
                time.sleep(0.05)
        finally:
            af.close()
        # 10 wait for generators to finish by themselves (they own their end time)
        self._set_stage(ctx, 'drain')
        for name, pr in hp:
            if name.startswith(('voip', 'bulk', 'cross')):
                try:
                    pr.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    raise RunAborted('%s did not finish' % name)
        time.sleep(R['post_traffic_settle_s'])

    def _teardown(self, ctx):
        """Stop everything in a safe order. Called on success and on failure."""
        self._set_stage(ctx, 'teardown')
        for name, pr in reversed(ctx['host_procs']):     # generators, then probes (agent finalizes windows)
            if pr.poll() is None:
                pr.send_signal(signal.SIGTERM)
        for name, pr in ctx['host_procs']:
            try:
                pr.wait(timeout=8)
            except subprocess.TimeoutExpired:
                pr.kill()
        c = ctx['procs'].get('collector')
        if c and c.poll() is None:
            time.sleep(1.5)                                 # one more collector cycle reads the last windows
            c.send_signal(signal.SIGTERM)
            try:
                c.wait(timeout=90)                          # closes files, finishes compression
            except subprocess.TimeoutExpired:
                c.kill()
        try:
            U.clear_all()
        except Exception:
            pass
        if ctx['net'] is not None:
            from sdwan_topo import stop_net
            try:
                stop_net(ctx['net'])
            except Exception as e:
                self.log('stop_net error: %s' % e)
        r = ctx['ryu']
        if r and r.poll() is None:
            r.send_signal(signal.SIGTERM)
            try:
                r.wait(timeout=10)
            except subprocess.TimeoutExpired:
                r.kill()

    def _postprocess(self, rd):
        import gzip
        import shutil
        import voip as V
        g = os.path.join(rd, 'gt_app')
        a, b = os.path.join(g, 'voip_A.log'), os.path.join(g, 'voip_B.log')
        if os.path.exists(a) and os.path.exists(b):
            V.merge(a, b, os.path.join(g, 'voip_packets.jsonl.gz'), os.path.join(g, 'voip_summary.json'))
            for p in (a, b):                                # compress this run's own raw logs; keep both
                with open(p, 'rb') as fi, gzip.open(p + '.gz', 'wb') as fo:
                    shutil.copyfileobj(fi, fo)
                h_plain = RV.sha256_file(p)
                import hashlib
                hh = hashlib.sha256()
                with gzip.open(p + '.gz', 'rb') as f:
                    for blk in iter(lambda: f.read(1 << 20), b''):
                        hh.update(blk)
                if hh.hexdigest() == h_plain:
                    os.remove(p)                            # verified gzip copy replaces this run's plain log
        os.sync()

    def _verify_clean(self):
        probs = []
        for _ in range(20):
            probs = env_problems()
            if not probs:
                break
            time.sleep(0.5)
        forced = False
        if probs:
            self.log('cleanup incomplete: %s -> targeted cleanup' % probs)
            force_cleanup(self.log)
            forced = True
            probs = env_problems()
        return {'clean': not probs, 'problems': probs, 'forced_cleanup': forced}

    @staticmethod
    def _rest_ok():
        try:
            rest('GET', '/sdwan/state', timeout=2)
            return True
        except Exception:
            return False

    @staticmethod
    def _wait(fn, timeout):
        t = time.time() + timeout
        while time.time() < t:
            if fn():
                return True
            time.sleep(0.3)
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--plan', choices=('pilot', 'full'), default='pilot')
    ap.add_argument('--out', default=os.path.join(ROOT, 'dataset', 'raw', 'pilot'))
    ap.add_argument('--only', nargs='*', default=None, help='run ids to execute (default: whole plan)')
    ap.add_argument('--matrix', default=None)
    ap.add_argument('--plan-file', default=None, help='JSON plan with explicit run specs (matrix v2)')
    ap.add_argument('--deadline', type=float, default=None, help='epoch: no run starts that cannot end before it')
    ap.add_argument('--run-overhead-s', type=float, default=40.0, help='setup+teardown estimate per run')
    ap.add_argument('--thresholds', default=None, help='SLA config recorded in run_config (default v1)')
    ap.add_argument('--runner-config', default=None)
    ap.add_argument('--storage-config', default=None)
    ap.add_argument('--inject-failure-after', type=float, default=None, help='TEST ONLY')
    ap.add_argument('--inject-storage-critical-after', type=float, default=None, help='TEST ONLY')
    a = ap.parse_args()
    if os.geteuid() != 0:
        print('run with sudo')
        return 1
    if a.plan == 'full':
        print('the full plan is not approved; only --plan pilot or --plan-file is allowed')
        return 1
    if a.thresholds:
        global THRESHOLDS
        THRESHOLDS = os.path.abspath(a.thresholds)
    sys.path.insert(0, os.path.join(ROOT, 'traffic'))

    def stop(*_):
        _STOP[0] = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    from mininet.log import setLogLevel
    setLogLevel('warning')
    summ = Runner(a).run_all()
    print(json.dumps([{k: s.get(k) for k in ('run_id', 'status', 'failed_checks', 'run_dir_bytes')} for s in summ],
                     indent=1))
    return 0 if all(s['status'] in ('validated', 'skipped_validated', 'not_started_deadline') for s in summ) else 5


if __name__ == '__main__':
    sys.exit(main())
