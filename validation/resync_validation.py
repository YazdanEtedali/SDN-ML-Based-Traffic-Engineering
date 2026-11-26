#!/usr/bin/python3
"""Policy resynchronization validation (Task 1). Run as root; no Ryu may be running on 6653/8080.

  sudo /usr/bin/python3 -B /home/yazdan/Downloads/mpls/validation/resync_validation.py

The script starts and restarts Ryu itself (fresh policy state file), runs the P2 topology and the
telemetry collector, and checks:
  R0 initial policy applied and confirmed; make-before-break still loss-free
  R3 idempotent re-apply / repeated reconcile: no duplicates, nothing reinstalled
  R1 edge switch loses its controller connection (rules kept): forwarding continues,
     reconcile on reconnect installs nothing, applied state restored, unrelated rules untouched
  R2 edge switch reconnects with an EMPTY flow table: missing rules restored to the LATEST desired policy
  R4 whole Mininet topology restarted: policy restored without any new request
  R5 Ryu restarted: desired policy reloaded, nothing reinstalled, forwarding uninterrupted
  R7 telemetry reports desired/applied state and reconcile events
Output: results/resync/<run_id>/resync_report.{md,json} (+ collector telemetry in the same dir)
"""

import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'topology'))
import underlays as U  # noqa: E402
from sdwan_topo import build_net, stop_net  # noqa: E402

REST = 'http://127.0.0.1:8080'
PY = sys.executable
RYU = '/home/yazdan/.local/bin/ryu-manager'
CTRL = os.path.join(ROOT, 'controller', 'sdwan_controller.py')
COLLECTOR = os.path.join(ROOT, 'telemetry', 'collector.py')
CLASS_KINDS = (1, 2)


def sh(cmd):
    p = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    return p.returncode, p.stdout.strip()


def rest(method, path, body=None, ok_codes=(200,)):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(REST + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or '{}')


def state():
    return rest('GET', '/sdwan/state')[1]


def flows(sw):
    """All 0x5D rules of a switch: list of dicts (cookie, priority, match, n_packets, duration)."""
    out = sh('ovs-ofctl -O OpenFlow13 dump-flows %s' % sw)[1]
    res = []
    for line in out.splitlines():
        m = re.search(r'cookie=(0x[0-9a-f]+), duration=([\d.]+)s.*?n_packets=(\d+).*?priority=(\d+),?(\S*)', line)
        if m and int(m.group(1), 16) >> 56 == 0x5D:
            res.append({'cookie': int(m.group(1), 16), 'duration': float(m.group(2)),
                        'n_packets': int(m.group(3)), 'priority': int(m.group(4)),
                        'match': m.group(5).split(' actions')[0], 'line': line.strip()})
    return res


def snapshot():
    return {sw: flows(sw) for sw in U.DPIDS}


def ident(r):
    return (r['cookie'], r['priority'], r['match'])


def kind(r):
    return (r['cookie'] >> 32) & 0xFF


def wait_until(fn, timeout=15, step=0.25):
    t = time.time()
    while time.time() - t < timeout:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return None


class Ryu:
    def __init__(self, run_dir, policy_file):
        self.run_dir, self.policy_file, self.p, self.n = run_dir, policy_file, None, 0

    def start(self):
        self.n += 1
        env = dict(os.environ, SDWAN_POLICY_FILE=self.policy_file)
        log = open(os.path.join(self.run_dir, 'ryu_%d.log' % self.n), 'w')
        self.p = subprocess.Popen([PY, RYU, '--ofp-listen-host', '127.0.0.1', '--ofp-tcp-listen-port', '6653',
                                   '--wsapi-host', '127.0.0.1', '--wsapi-port', '8080', CTRL],
                                  stdout=log, stderr=subprocess.STDOUT, env=env)
        if not wait_until(lambda: self._up(), 20):
            raise RuntimeError('Ryu did not start')

    def _up(self):
        try:
            state()
            return True
        except Exception:
            return False

    def stop(self):
        if self.p and self.p.poll() is None:
            self.p.send_signal(signal.SIGTERM)
            try:
                self.p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait()


class Report:
    def __init__(self):
        self.checks, self.data, self.marks = [], {}, {}

    def check(self, tid, name, ok, detail):
        st = 'PASS' if ok else 'FAIL'
        self.checks.append({'test': tid, 'check': name, 'status': st, 'detail': detail})
        print('  [%s] %s %s: %s' % (st, tid, name, detail), flush=True)

    def mark(self, k):
        self.marks[k] = time.time()


def consistent(desired):
    s = state()
    ok = s.get('desired') == desired and all(s.get('applied', {}).get(n) == desired for n in ('sA', 'sB'))
    return s if ok and s.get('policy_consistent') else None


def class_rules(snap, sw):
    return [r for r in snap[sw] if kind(r) in CLASS_KINDS]


def no_duplicates(snap):
    ids = [(sw, r['cookie'], r['match']) for sw in snap for r in snap[sw]]
    return len(ids) == len(set(ids))


def untouched(before, after, sws, kinds_excluded=CLASS_KINDS):
    """Non-class rules present before must still be present with growing duration (not reinstalled)."""
    bad = []
    for sw in sws:
        a = {ident(r): r for r in after[sw]}
        for r in before[sw]:
            if kind(r) in kinds_excluded:
                continue
            x = a.get(ident(r))
            if x is None or x['duration'] < r['duration']:
                bad.append((sw, hex(r['cookie']), r['match'][:40]))
    return bad


def ping_bg(net, src, dst, count, interval=0.05):
    return net[src].popen(['ping', '-n', '-c', str(count), '-i', str(interval), U.HOSTS[dst][0]],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)


def ping_result(p):
    out = p.communicate(timeout=120)[0]
    m = re.search(r'(\d+) packets transmitted, (\d+) received', out)
    rtts = [float(x) for x in re.findall(r'time=([\d.]+) ms', out)]
    med = sorted(rtts)[len(rtts) // 2] if rtts else None
    return {'tx': int(m.group(1)), 'rx': int(m.group(2)), 'rtt_median': med} if m else {'error': out[-200:]}


def events_since(seq):
    return rest('GET', '/telemetry/events?since=%d' % seq)[1]['items']


def start_net():
    net = build_net()
    net.build()
    net.start()
    if not net.waitConnected(timeout=20):
        raise RuntimeError('switches did not connect')
    net.staticArp()
    U.apply_profile()
    U.apply_cross_release(net)
    return net


def main():
    from mininet.log import setLogLevel
    if os.geteuid() != 0:
        print('Run with sudo.')
        return 1
    setLogLevel('warning')
    if sh('ovs-vsctl list-br')[1] or sh("ss -ltn | grep -E '127.0.0.1:(6653|8080) '")[1]:
        print('ABORT: OVS bridges exist or a controller is already listening on 6653/8080')
        return 2
    run_id = datetime.now().strftime('%Y%m%d_%H%M%S')
    run_dir = os.path.join(ROOT, 'results', 'resync', run_id)
    os.makedirs(os.path.join(run_dir, 'raw'), exist_ok=True)
    pf = os.path.join(run_dir, 'policy_state.json')
    ryu = Ryu(run_dir, pf)
    R = Report()
    net = None
    coll = None
    try:
        ryu.start()
        R.check('R0', 'fresh controller: no desired policy, persistence file absent',
                state()['desired'] == {} and state()['policy_file'] == 'absent', state()['policy_file'])
        net = start_net()
        coll = subprocess.Popen([PY, '-B', COLLECTOR, '--run-dir', run_dir],
                                stdout=open(os.path.join(run_dir, 'collector.log'), 'w'), stderr=subprocess.STDOUT)
        wait_until(lambda: consistent({}), 15)
        wait_until(lambda: len({e.get('switch') for e in events_since(0)
                                if e['type'] == 'reconcile_result' and e['ok']}) == 8, 15)
        time.sleep(1.5)
        snap0 = snapshot()
        R.check('R0', 'base rules reconciled on first connect (9 edge / 5 transit / 7 Internet transit)',
                {sw: len(v) for sw, v in snap0.items()} == {'sA': 9, 'sB': 9, 'uMa': 5, 'uMb': 5, 'uIa': 7,
                                                            'uIb': 7, 'uLa': 5, 'uLb': 5},
                {sw: len(v) for sw, v in snap0.items()})

        # ---- R0: initial policy, applied only after confirmation
        desired = {'voip': 'M', 'bulk': 'I'}
        for c, u in desired.items():
            code, r = rest('POST', '/sdwan/policy', {'class': c, 'underlay': u})
            R.check('R0', 'policy %s->%s applied (barriers + read-back)' % (c, u),
                    code == 200 and r.get('barriers_ok') and r.get('applied'),
                    'http %s barriers_ok %s applied %s' % (code, r.get('barriers_ok'), r.get('applied')))
        s = consistent(desired)
        R.check('R0', 'desired == applied on both edges; persisted', bool(s) and json.load(open(pf))['desired'] == desired,
                '%s / file %s' % (s and s['applied'], json.load(open(pf))))
        # MBB still loss-free
        p = ping_bg(net, 'hAv', 'hBv', 60)
        time.sleep(0.5)
        code, r = rest('POST', '/sdwan/policy', {'class': 'voip', 'underlay': 'L'})
        time.sleep(0.5)
        code2, r2 = rest('POST', '/sdwan/policy', {'class': 'voip', 'underlay': 'M'})
        pr = ping_result(p)
        R.check('R0', 'make-before-break unchanged: loss-free moves M->L->M under ping',
                pr.get('rx') == pr.get('tx') and r.get('applied') and r2.get('applied'),
                'ping %s; durations %.0f/%.0f ms' % (pr, r.get('duration_ms', -1), r2.get('duration_ms', -1)))

        # ---- R3: idempotency
        time.sleep(1.5)
        before = snapshot()
        code, r = rest('POST', '/sdwan/policy', {'class': 'voip', 'underlay': 'M'})
        rec = [x for x in r.get('reconcile', [])]
        res = [rest('POST', '/sdwan/reconcile')[1] for _ in range(3)]
        time.sleep(1.5)
        after = snapshot()
        inst = sum(x.get('installed', 0) for x in rec) + sum(y.get('installed', 0) for x in res for y in x)
        rem = sum(x.get('removed', 0) for x in rec) + sum(y.get('removed', 0) for x in res for y in x)
        R.check('R3', 're-applying the installed policy is a verified no-op',
                code == 200 and r.get('changed') is False and r.get('applied') and inst == 0 and rem == 0,
                'changed=%s applied=%s installed=%d removed=%d over 1 re-apply + 3 full reconciles' % (
                    r.get('changed'), r.get('applied'), inst, rem))
        R.check('R3', 'no duplicate rules; class rule count unchanged (4 per edge)',
                no_duplicates(after) and len(class_rules(after, 'sA')) == 4 and len(class_rules(after, 'sB')) == 4,
                'sA %d sB %d class rules' % (len(class_rules(after, 'sA')), len(class_rules(after, 'sB'))))
        bad = untouched(before, after, list(U.DPIDS), kinds_excluded=())
        R.check('R3', 'no rule (class or unrelated) reinstalled by repeated reconcile', not bad, '%d touched %s' % (len(bad), bad[:3]))

        # ---- R1: lost controller connection on sB (rules stay)
        before = snapshot()
        seq0 = state()['event_seq']
        pv = ping_bg(net, 'hAv', 'hBv', 140)
        pb = ping_bg(net, 'hAb', 'hBb', 140)
        R.mark('R1_disconnect')
        sh('ovs-vsctl set-controller sB tcp:127.0.0.1:6699')
        wait_until(lambda: 'sB' not in state()['connected'], 10)
        time.sleep(1.5)
        s_dis = state()
        code, r = rest('POST', '/sdwan/policy', {'class': 'voip', 'underlay': 'I'})
        R.check('R1', 'policy change refused while an edge switch is disconnected (desired unchanged)',
                code == 400 and state()['desired'] == desired, 'http %s %s' % (code, r.get('error')))
        R.check('R1', 'applied state of sB forgotten while disconnected; policy_consistent false',
                'sB' not in s_dis['applied'] and s_dis['policy_consistent'] is False,
                'applied %s consistent %s' % (s_dis['applied'], s_dis['policy_consistent']))
        time.sleep(2)
        sh('ovs-vsctl set-controller sB tcp:127.0.0.1:6653')
        R.mark('R1_reconnect')
        s_re = wait_until(lambda: consistent(desired), 15)
        rv, rb = ping_result(pv), ping_result(pb)
        R.check('R1', 'forwarding continued during the outage (VoIP and Bulk)',
                rv.get('rx') == rv.get('tx') and rb.get('rx') == rb.get('tx'), 'voip %s bulk %s' % (rv, rb))
        ev = [e for e in events_since(seq0) if e['type'] == 'reconcile_result' and e.get('switch') == 'sB']
        R.check('R1', 'reconcile on reconnect: verified, nothing installed or removed',
                bool(ev) and ev[-1]['ok'] and ev[-1]['installed'] == 0 and ev[-1]['removed'] == 0,
                ev[-1] if ev else 'no reconcile event')
        R.check('R1', 'applied state restored == latest desired', bool(s_re), s_re and s_re['applied'])
        after = snapshot()
        bad = untouched(before, after, list(U.DPIDS), kinds_excluded=())
        R.check('R1/R6', 'all rules (incl. unrelated base/probe/transit) kept, none reinstalled',
                not bad and no_duplicates(after), '%d touched %s' % (len(bad), bad[:3]))

        # ---- R2: reconnect with an EMPTY flow table, after a desired-policy change
        R.mark('R2_policy')                  # R7 window ends here: the migration below is transient by design
        code, r = rest('POST', '/sdwan/policy', {'class': 'voip', 'underlay': 'I'})
        desired = {'voip': 'I', 'bulk': 'I'}
        R.check('R2', 'latest desired policy set (voip -> I)', code == 200 and r.get('applied'), r.get('applied'))
        before_other = snapshot()
        seq0 = state()['event_seq']
        R.mark('R2_flush')
        sh('ovs-vsctl del-controller sB')            # OVS flushes all flows when the last controller goes
        time.sleep(1.0)
        empty = len(flows('sB'))
        R.check('R2', 'sB flow table empty after controller removal (precondition)', empty == 0, '%d rules' % empty)
        sh('ovs-vsctl set-controller sB tcp:127.0.0.1:6653')
        s_re = wait_until(lambda: consistent(desired), 15)
        ev = [e for e in events_since(seq0) if e['type'] == 'reconcile_result' and e.get('switch') == 'sB']
        after = snapshot()
        cr = class_rules(after, 'sB')
        und = sorted({(r['cookie'] >> 40) & 0xFF for r in cr})
        R.check('R2', 'missing rules restored (9 base + 4 class), verified',
                bool(ev) and ev[-1]['ok'] and ev[-1]['installed'] == 13 and len(after['sB']) == 13,
                ev[-1] if ev else 'no event')
        R.check('R2', 'restored class rules match the LATEST desired policy (both classes on I)',
                und == [U.UNDERLAYS['I']['code']] and bool(s_re), 'underlay codes %s applied %s' % (
                    und, s_re and s_re['applied']))
        pr = ping_result(ping_bg(net, 'hAv', 'hBv', 20))
        R.check('R2', 'VoIP forwarding restored via Internet-like (RTT ~40 ms)',
                pr.get('rx') == 20 and abs(pr['rtt_median'] - 40) < 4, pr)
        bad = untouched(before_other, after, [sw for sw in U.DPIDS if sw != 'sB'], kinds_excluded=())
        R.check('R2/R6', 'other switches untouched', not bad, '%d touched' % len(bad))

        # ---- R4: whole topology restarted (Ryu keeps desired)
        R.mark('R4_topology_restart')
        U.clear_all()
        stop_net(net)
        net = None
        time.sleep(2)
        net = start_net()
        s_re = wait_until(lambda: consistent(desired), 20)
        snap = snapshot()
        R.check('R4', 'policy restored on fresh switches without a new request',
                bool(s_re) and len(class_rules(snap, 'sA')) == 4 and len(class_rules(snap, 'sB')) == 4
                and no_duplicates(snap), 'applied %s, class rules sA %d sB %d' % (
                    s_re and s_re['applied'], len(class_rules(snap, 'sA')), len(class_rules(snap, 'sB'))))
        pv, pb = ping_result(ping_bg(net, 'hAv', 'hBv', 20)), ping_result(ping_bg(net, 'hAb', 'hBb', 20))
        R.check('R4', 'forwarding works on the restored policy (VoIP and Bulk via I)',
                pv.get('rx') == 20 and pb.get('rx') == 20 and abs(pv['rtt_median'] - 40) < 4, 'voip %s bulk %s' % (pv, pb))

        # ---- R5: Ryu restarted (desired reloaded from file; rules stay in the switches)
        time.sleep(1.5)
        before = snapshot()
        pv = ping_bg(net, 'hAv', 'hBv', 200)
        R.mark('R5_ryu_stop')
        ryu.stop()
        time.sleep(3)
        ryu.start()
        R.mark('R5_ryu_start')
        s0 = state()
        R.check('R5', 'restarted controller reloaded desired policy from file',
                s0['policy_file'] == 'loaded' and s0['desired'] == desired, '%s %s' % (s0['policy_file'], s0['desired']))
        s_re = wait_until(lambda: consistent(desired), 20)

        def all_reconciled():
            # The edges can become consistent a few ms before the transit switches finish their own
            # reconcile (run 20261116_180121: 8/8 done at +1.272 s, check read them at ~+1.262 s -> 5).
            ev_ = [e for e in events_since(0) if e['type'] == 'reconcile_result']
            return ev_ if len({e['switch'] for e in ev_ if e['ok']}) == 8 else None
        evs = wait_until(all_reconciled, 10) or [e for e in events_since(0) if e['type'] == 'reconcile_result']
        rv = ping_result(pv)
        R.check('R5', 'all 8 switches reconciled; nothing installed or removed',
                bool(s_re) and len({e['switch'] for e in evs if e['ok']}) == 8 and
                sum(e['installed'] + e['removed'] for e in evs) == 0,
                '%d verified switches, installed %d removed %d' % (len({e['switch'] for e in evs if e['ok']}),
                                                                  sum(e['installed'] for e in evs),
                                                                  sum(e['removed'] for e in evs)))
        R.check('R5', 'forwarding uninterrupted across the controller restart', rv.get('rx') == rv.get('tx'), rv)
        time.sleep(1.0)
        after = snapshot()
        bad = untouched(before, after, list(U.DPIDS), kinds_excluded=())
        R.check('R5/R6', 'no rule reinstalled after controller restart (counters preserved)',
                not bad and no_duplicates(after), '%d touched %s' % (len(bad), bad[:3]))
        time.sleep(3)
    finally:
        if coll and coll.poll() is None:
            coll.send_signal(signal.SIGTERM)
            coll.wait(timeout=10)
        if net is not None:
            for h in net.hosts:
                h.cmd('pkill ping')
            U.clear_all()
            stop_net(net)
        ryu.stop()

    # ---- R7: telemetry view (collector ran throughout; it also survived the Ryu restart)
    tel = []
    with open(os.path.join(run_dir, 'normalized', 'telemetry.jsonl')) as f:
        tel = [json.loads(l) for l in f if l.strip()]
    M = R.marks
    pol = [r for r in tel if r['source'] == 'controller' and r['entity'].get('item') == 'policy'
           and r['entity'].get('class') == 'voip']
    dis = [r for r in pol if M['R1_disconnect'] + 1.5 <= r['t_end'] <= M['R1_reconnect']]
    R.check('R7', 'telemetry shows sB not applied during the outage',
            dis and all(r['values']['applied_underlay_sB'] is None and r['values']['policy_applied'] is False
                        for r in dis), '%d records' % len(dis))
    # Window ends at the R2 policy change, not at R2_flush: between the two the test itself migrates
    # voip M->I, and telemetry then correctly shows the in-flight migration as not applied (run
    # 20261116_154341 sampled exactly that half second and failed; harness race, not a controller fault).
    aft = [r for r in pol if M['R1_reconnect'] + 0.5 <= r['t_end'] < M['R2_policy']]
    R.check('R7', 'telemetry shows policy applied again after reconcile',
            aft and aft[-1]['values']['policy_applied'] is True, aft and aft[-1]['values'])
    rev = [r for r in tel if r['source'] == 'event' and r['entity'].get('type') == 'reconcile_result']
    R.check('R7', 'reconcile events recorded in telemetry (incl. after Ryu restart)',
            len(rev) >= 8 and any(r['t_end'] > M['R5_ryu_start'] for r in rev), '%d reconcile events' % len(rev))
    rr = [r for r in tel if r.get('missing_reason') == 'ryu_restart']
    R.check('R7', 'collector detected the Ryu restart (event/stat sequence reset)', len(rr) >= 1, '%d records' % len(rr))

    left = sh("pgrep -af 'collector.py|ryu-manager|mininet:' | grep -v pgrep")[1]
    R.check('ALL', 'cleanup', not sh('ovs-vsctl list-br')[1] and not left, left or '(none)')
    rep = {'checks': R.checks, 'marks': M}
    with open(os.path.join(run_dir, 'resync_report.json'), 'w') as f:
        json.dump(rep, f, indent=1, default=str)
    L = ['# Policy resynchronization validation, run %s\n' % run_id, '| Test | Check | Status | Detail |',
         '|---|---|---|---|']
    L += ['| %s | %s | %s | %s |' % (c['test'], c['check'], c['status'], str(c['detail']).replace('|', '/'))
          for c in R.checks]
    with open(os.path.join(run_dir, 'resync_report.md'), 'w') as f:
        f.write('\n'.join(L) + '\n')
    uid, gid = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
    if uid and gid:
        for dp, ds, fs in os.walk(os.path.join(ROOT, 'results', 'resync')):
            for x in [dp] + [os.path.join(dp, f) for f in fs]:
                os.chown(x, int(uid), int(gid))
    passed = sum(c['status'] == 'PASS' for c in R.checks)
    print('\nReport: %s/resync_report.md\nOverall: %d/%d PASS' % (run_dir, passed, len(R.checks)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
