#!/usr/bin/python3
"""Telemetry integration validation (TELEMETRY_DESIGN.md §10, T1-T10). Run as root, Ryu running.

  sudo /usr/bin/python3 -B /home/yazdan/Downloads/mpls/validation/telemetry_validation.py

Starts the P2 topology, probe reflector/agent and the collector (with --gt), runs a timed
sequence of phases, then analyses the collector's raw/normalized output against independent
ground truth (sysfs counters read by this script) and writes:
  results/telemetry/<run_id>/validation_report.{md,json}
"""

import json
import math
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
PROBE = os.path.join(ROOT, 'telemetry', 'probe.py')
COLLECTOR = os.path.join(ROOT, 'telemetry', 'collector.py')
BASE_RTT = {u: sum(U.NOMINAL[u][d]['delay_ms'] for d in ('AB', 'BA')) for u in U.UNDERLAYS}


def sh(cmd):
    p = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    return p.returncode, p.stdout.strip()


def rest(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(REST + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def sysfs(intf, field):
    with open('/sys/class/net/%s/statistics/%s' % (intf, field)) as f:
        return int(f.read())


def cpu():
    with open('/proc/stat') as f:
        return [int(x) for x in f.readline().split()[1:9]]


def cpu_busy(a, b):
    d = [y - x for x, y in zip(a, b)]
    t = max(1, sum(d))
    return round(100.0 - 100.0 * (d[3] + d[4]) / t, 2), round(100.0 * d[7] / t, 2)


class Run:
    def __init__(self):
        self.marks = {}
        self.extra = {}

    def mark(self, name, **kw):
        self.marks[name] = dict(t=time.time(), **kw)
        print('  [%7.1f] %s %s' % (time.time() - self.marks.get('start', {'t': time.time()})['t'],
                                   name, kw or ''), flush=True)


def start_collector(run_dir):
    log = open(os.path.join(run_dir, 'collector.log'), 'a')
    return subprocess.Popen([PY, '-B', COLLECTOR, '--run-dir', run_dir, '--gt'],
                            stdout=log, stderr=subprocess.STDOUT)


def iperf_udp(net, mbit, secs, port):
    net['hBb'].cmd('iperf3 -s -1 -D -p %d' % port)
    for _ in range(50):
        if ':%d ' % port in net['hBb'].cmd('ss -ltnu'):
            break
        time.sleep(0.1)
    return net['hAb'].cmd('iperf3 -c %s -p %d -u -b %gM -l 1400 -t %d -J'
                          % (U.HOSTS['hBb'][0], port, mbit, secs))


def iperf_tcp(net, secs, port):
    net['hBb'].cmd('iperf3 -s -1 -D -p %d' % port)
    for _ in range(50):
        if ':%d ' % port in net['hBb'].cmd('ss -ltnu'):
            break
        time.sleep(0.1)
    out = net['hAb'].cmd('iperf3 -c %s -p %d -t %d -O 1 -J' % (U.HOSTS['hBb'][0], port, secs))
    try:
        j = json.loads(out[out.index('{'):])
        return j['end']['sum_received']['bits_per_second'] / 1e6
    except (ValueError, KeyError):
        return None


# ------------------------------------------------------------------ phases
def run_phases(net, R, run_dir, procs):
    port = [5600]

    def nport():
        port[0] += 1
        return port[0]

    R.mark('start')
    R.mark('T1_idle_start')
    time.sleep(22)
    R.mark('T1_idle_end')

    # T2 flow / port counter accuracy: constant-rate UDP 5 Mbit/s bulk on each underlay
    R.extra['T2'] = {}
    for u in U.UNDERLAYS:
        rest('POST', '/sdwan/policy', {'class': 'bulk', 'underlay': u, 'grace_s': 0.5})
        time.sleep(1.5)
        net['hBb'].cmd('iperf3 -s -1 -D -p %d' % (port[0] + 1))
        p = nport()
        time.sleep(0.5)
        proc = net['hAb'].popen(['iperf3', '-c', U.HOSTS['hBb'][0], '-p', str(p), '-u', '-b', '5M',
                                 '-l', '1400', '-t', '10', '-J'], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
        time.sleep(3.0)
        ws = time.time()
        rx0 = sysfs('sA-eth2', 'rx_bytes')
        time.sleep(5.0)
        we = time.time()
        rx1 = sysfs('sA-eth2', 'rx_bytes')
        proc.communicate(timeout=30)
        R.extra['T2'][u] = {'ws': ws, 'we': we, 'sysfs_rx_bps': (rx1 - rx0) * 8 / (we - ws)}
        R.mark('T2_%s' % u)
    rest('POST', '/sdwan/policy', {'class': 'bulk', 'underlay': 'M', 'grace_s': 0.5})
    time.sleep(2)

    # T3 probe RTT step: +30 ms on Internet-like A->B (test-only impairment)
    R.mark('T3_impair_start')
    U.set_stage2('I', 'AB', U.NOMINAL['I']['AB']['delay_ms'] + 30)
    time.sleep(8)
    U.set_stage2('I', 'AB', U.NOMINAL['I']['AB']['delay_ms'])
    R.mark('T3_impair_end')
    time.sleep(4)

    # T4 directional loss: 10 % loss on Internet-like A->B only (test-only)
    R.mark('T4_loss_start')
    U.set_stage2('I', 'AB', U.NOMINAL['I']['AB']['delay_ms'], 'loss 10%')
    time.sleep(12)
    U.set_stage2('I', 'AB', U.NOMINAL['I']['AB']['delay_ms'])
    R.mark('T4_loss_end')
    time.sleep(4)

    # T5 missing replies: 100 % loss on Internet-like B->A for 2.5 s (test-only)
    R.mark('T5_blackhole_start')
    U.set_stage2('I', 'BA', U.NOMINAL['I']['BA']['delay_ms'], 'loss 100%')
    time.sleep(2.5)
    U.set_stage2('I', 'BA', U.NOMINAL['I']['BA']['delay_ms'])
    R.mark('T5_blackhole_end')
    time.sleep(5)

    # T6 counter reset / expiry: migration and clearing of class rules
    R.mark('T6_start')
    net['hAb'].cmd('ping -c 20 -i 0.05 %s' % U.HOSTS['hBb'][0])         # some bulk traffic on M
    rest('POST', '/sdwan/policy', {'class': 'bulk', 'underlay': 'I', 'grace_s': 0.5})
    time.sleep(3)
    rest('POST', '/sdwan/clear_policies')
    time.sleep(3)
    rest('POST', '/sdwan/policy', {'class': 'voip', 'underlay': 'M'})
    rest('POST', '/sdwan/policy', {'class': 'bulk', 'underlay': 'M'})
    R.mark('T6_end')
    time.sleep(3)

    # T7 lost controller connection on sB for 5 s; forwarding must continue (fail_mode secure keeps
    # flows). NOTE: 'ovs-vsctl del-controller' is NOT used: removing the last configured controller
    # makes OVS flush the flow table (run 20261115_102113 finding). Pointing sB at an unreachable
    # controller keeps a controller configured, which is what a real controller/TCP failure looks like.
    R.mark('T7_disconnect')
    pp = net['hAv'].popen(['ping', '-c', '120', '-i', '0.05', U.HOSTS['hBv'][0]],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    sh('ovs-vsctl set-controller sB tcp:127.0.0.1:6699')     # nothing listens on 6699
    time.sleep(5)
    sh('ovs-vsctl set-controller sB tcp:127.0.0.1:6653')
    R.mark('T7_reconnect')
    out = pp.communicate(timeout=30)[0]
    m = re.search(r'(\d+) packets transmitted, (\d+) received', out)
    R.extra['T7_ping'] = {'tx': int(m.group(1)), 'rx': int(m.group(2))} if m else {'error': out[-200:]}
    time.sleep(5)

    # T8 delayed processing: pause the collector 5 s
    R.mark('T8_pause')
    procs['collector'].send_signal(signal.SIGSTOP)
    time.sleep(5)
    procs['collector'].send_signal(signal.SIGCONT)
    R.mark('T8_resume')
    time.sleep(4)

    # T9 crash + restart
    R.mark('T9_kill')
    procs['collector'].kill()
    procs['collector'].wait()
    time.sleep(5)
    procs['collector'] = start_collector(run_dir)
    R.mark('T9_restart')
    time.sleep(6)

    # T10 overhead & non-interference: telemetry ON vs OFF, idle and loaded
    R.extra['T10'] = {}

    def window(label, loaded):
        c0 = cpu()
        t0 = time.time()
        gp = None
        if loaded:
            xp = nport()
            net['xIb'].cmd('iperf3 -s -1 -D -p %d' % xp)
            time.sleep(0.3)
            x = net['xIa'].popen(['iperf3', '-c', U.HOSTS['xIb'][0], '-p', str(xp), '-u', '-b', '10M',
                                  '-l', '1400', '-t', '14'], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            gp = iperf_tcp(net, 12, nport())
            x.wait(timeout=30)
        else:
            time.sleep(12)
        c1 = cpu()
        busy, steal = cpu_busy(c0, c1)
        pol = []
        for u in ('I', 'M'):
            r = rest('POST', '/sdwan/policy', {'class': 'voip', 'underlay': u, 'grace_s': 0.5})
            pol.append({'duration_ms': r.get('duration_ms'), 'barrier_egress_ms': r.get('barrier_egress_ms'),
                        'barrier_switchover_ms': r.get('barrier_switchover_ms')})
        lat = []
        for _ in range(20):
            t = time.time()
            rest('GET', '/sdwan/state')
            lat.append((time.time() - t) * 1000)
        R.extra['T10'][label] = {'t0': t0, 't1': time.time(), 'vm_cpu_busy_pct': busy,
                                 'vm_cpu_steal_pct': steal, 'bulk_goodput_mbit': gp,
                                 'policy_changes': pol, 'rest_latency_ms_median': sorted(lat)[10]}
        R.mark('T10_' + label, busy=busy, goodput=gp)

    rest('POST', '/sdwan/policy', {'class': 'bulk', 'underlay': 'I'})
    time.sleep(1)
    window('on_idle', False)
    window('on_loaded', True)
    # telemetry OFF: stop collector, probes; disable Ryu polling
    procs['collector'].send_signal(signal.SIGTERM)
    procs['collector'].wait(timeout=10)
    for h, k in (('hAp', 'agent'), ('hBp', 'reflector')):
        net[h].cmd('pkill -TERM -f "probe.py %s"' % k)
    rest('POST', '/telemetry/config', {'interval': 0})
    time.sleep(2)
    window('off_idle', False)
    window('off_loaded', True)
    rest('POST', '/telemetry/config', {'interval': 1.0})
    R.mark('end')


# ------------------------------------------------------------------ analysis
def load(path):
    out = []
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                if line.strip():
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    return out


def binom_ci(p, n, z=2.576):
    h = z * math.sqrt(max(p * (1 - p), 1e-12) / max(n, 1))
    return max(0.0, p - h), p + h


def analyse(R, run_dir):
    tel = load(os.path.join(run_dir, 'normalized', 'telemetry.jsonl'))
    gt = load(os.path.join(run_dir, 'normalized', 'ground_truth.jsonl'))
    raw_stats = load(os.path.join(run_dir, 'raw', 'ryu_stats.jsonl'))
    events = load(os.path.join(run_dir, 'raw', 'ryu_events.jsonl'))
    meta = load(os.path.join(run_dir, 'meta.jsonl'))
    M = {k: v['t'] for k, v in R.marks.items()}
    checks = []

    def check(tid, name, status, detail):
        checks.append({'test': tid, 'check': name, 'status': status, 'detail': detail})
        print('  [%-12s] %s %s: %s' % (status, tid, name, detail), flush=True)

    def ok(c):
        return 'PASS' if c else 'FAIL'

    probes = [r for r in tel if r['source'] == 'probe' and r['kind'] == 'sample']

    def pw(u, a, b):          # probe windows fully inside [a, b]
        return [r for r in probes if r['entity']['underlay'] == u and r['t_start'] >= a and r['t_end'] <= b]

    # --- T1 idle baseline
    a, b = M['T1_idle_start'] + 3, M['T1_idle_end']
    for u in U.UNDERLAYS:
        w = pw(u, a, b)
        med = sorted(x['values']['rtt_median_ms'] for x in w if x['values']['rtt_median_ms'] is not None)
        lost = sum(x['values']['sent'] - x['values']['replies'] for x in w)
        check('T1', 'probe windows %s: one per second, valid, RTT ~%g ms, no loss' % (u, BASE_RTT[u]),
              ok(len(w) >= int(b - a) - 1 and all(x['valid'] for x in w) and med and
                 abs(med[len(med) // 2] - BASE_RTT[u]) <= 3 and lost == 0),
              '%d windows in %.0f s, median RTT %.2f ms, lost %d' % (len(w), b - a, med[len(med) // 2] if med else -1, lost))
    for sw in U.DPIDS:
        src = tel if sw in ('sA', 'sB') else gt
        ts = sorted({round(r['t_end'], 1) for r in src if r['source'] == 'of_flow' and r['kind'] == 'sample'
                     and r['entity'].get('switch') == sw and a <= r['t_end'] <= b})
        check('T1', 'OF flow stats every interval: %s' % sw, ok(len(ts) >= 0.9 * (b - a)),
              '%d samples in %.0f s' % (len(ts), b - a))
    miss = [r for r in tel + gt if r['kind'] == 'missing' and a <= (r['t_end'] or 0) <= b]
    check('T1', 'no missing records during idle', ok(not miss), '%d missing' % len(miss))

    # --- T2 accuracy
    for u, d in R.extra['T2'].items():
        recs = [r for r in tel if r['source'] == 'of_flow' and r['kind'] == 'sample' and r['valid']
                and r['entity'].get('switch') == 'sA' and r['entity'].get('class') == 'bulk'
                and r['entity'].get('kind') == 'ingress' and r['entity'].get('underlay') == u
                and r['t_start'] >= d['ws'] - 0.2 and r['t_end'] <= d['we'] + 0.2]
        tb = sum(r['values']['delta_bytes'] for r in recs)
        ti = sum(r['values']['interval_s'] for r in recs)
        rate = tb * 8 / ti if ti else None
        err = abs(rate - d['sysfs_rx_bps']) / d['sysfs_rx_bps'] if rate else None
        check('T2', 'flow-counter rate vs sysfs ground truth (bulk via %s)' % u,
              ok(err is not None and err <= 0.02),
              'telemetry %.3f Mbit/s over %.1f s, sysfs %.3f Mbit/s, error %s' % (
                  (rate or 0) / 1e6, ti, d['sysfs_rx_bps'] / 1e6, '%.2f%%' % (100 * err) if err is not None else '-'))
        prt = [r for r in tel if r['source'] == 'of_port' and r['kind'] == 'sample' and r['valid']
               and r['entity'].get('switch') == 'sA' and r['entity'].get('port_no') == 2
               and r['t_start'] >= d['ws'] - 0.2 and r['t_end'] <= d['we'] + 0.2]
        pb = sum(r['values']['delta_rx_bytes'] for r in prt)
        pi = sum(r['values']['interval_s'] for r in prt)
        prate = pb * 8 / pi if pi else None
        perr = abs(prate - d['sysfs_rx_bps']) / d['sysfs_rx_bps'] if prate else None
        check('T2', 'port-counter rate vs sysfs (sA port 2, bulk via %s)' % u,
              ok(perr is not None and perr <= 0.02),
              'telemetry %.3f, sysfs %.3f Mbit/s, error %s' % ((prate or 0) / 1e6, d['sysfs_rx_bps'] / 1e6,
                                                               '%.2f%%' % (100 * perr) if perr is not None else '-'))

    # --- T3 RTT step
    a, b = M['T3_impair_start'], M['T3_impair_end']
    for u in U.UNDERLAYS:
        w = pw(u, a + 0.5, b)
        med = sorted(x['values']['rtt_median_ms'] for x in w if x['values']['rtt_median_ms'] is not None)
        exp = BASE_RTT[u] + (30 if u == 'I' else 0)
        check('T3', '+30 ms on I A->B: %s RTT ~%g ms' % (u, exp),
              ok(med and abs(med[len(med) // 2] - exp) <= 3),
              'median of %d windows %.2f ms' % (len(w), med[len(med) // 2] if med else -1))
    first = sorted((x for x in probes if x['entity']['underlay'] == 'I' and x['t_end'] > a
                    and (x['values']['rtt_median_ms'] or 0) > BASE_RTT['I'] + 15), key=lambda x: x['t_avail'])
    det = first[0]['t_avail'] - a if first else None
    check('T3', 'detection latency (impairment start -> record available)',
          ok(det is not None and det <= 4.5), '%.2f s (window 1 s + timeout 2 s + collection)' % det if det else 'none')

    # --- T4 directional loss
    a, b = M['T4_loss_start'] + 0.5, M['T4_loss_end']
    w = pw('I', a, b)
    sent = sum(x['values']['sent'] for x in w)
    fwd = sum(x['values']['lost_fwd'] for x in w)
    rev = sum(x['values']['lost_rev'] for x in w)
    unk = sum(x['values']['lost_unknown'] for x in w)
    lo, hi = binom_ci(0.10, sent)
    check('T4', 'forward loss attributed to forward direction (10% on I A->B)',
          ok(sent and lo <= fwd / sent <= hi), 'lost_fwd %d/%d = %.1f%% (99%% band %.1f-%.1f%%)' % (
              fwd, sent, 100 * fwd / max(sent, 1), 100 * lo, 100 * hi))
    check('T4', 'no loss attributed to reverse direction', ok(rev <= 1), 'lost_rev %d, unknown %d' % (rev, unk))
    others = [x for u in ('M', 'L') for x in pw(u, a, b)]
    check('T4', 'M and L unaffected', ok(sum(x['values']['sent'] - x['values']['replies'] for x in others) == 0),
          'lost %d' % sum(x['values']['sent'] - x['values']['replies'] for x in others))

    # --- T5 missing replies
    a, b = M['T5_blackhole_start'] + 0.3, M['T5_blackhole_end']
    w = [x for x in probes if x['entity']['underlay'] == 'I' and x['t_start'] >= a - 0.05 and x['t_end'] <= b + 0.05]
    allw = [x for x in tel if x['source'] == 'probe' and x['entity'].get('underlay') == 'I'
            and x['t_start'] is not None and x['t_start'] >= a - 0.05 and x['t_end'] <= b + 0.05]
    full = [x for x in allw if x['values'].get('n_rtt') == 0]
    check('T5', 'windows without replies are invalid with null RTT (never zero)',
          ok(full and all((not x['valid']) and x['values']['rtt_median_ms'] is None and
                          x['missing_reason'] == 'no_replies' for x in full)),
          '%d windows with n_rtt=0: %s' % (len(full), [(x['values']['sent'], x['values']['lost_rev'],
                                                        x['values']['lost_fwd'], x['valid']) for x in full]))
    check('T5', 'lost probes attributed to the reverse direction',
          ok(full and all(x['values']['lost_rev'] >= 0.9 * x['values']['sent'] and x['values']['lost_fwd'] == 0
                          for x in full)), 'see above (sent, lost_rev, lost_fwd, valid)')

    # --- T6 reset / expiry
    a, b = M['T6_start'], M['T6_end'] + 2
    rem = [e for e in events if e['type'] == 'flow_removed' and a <= e['t'] <= b]
    exp_ = [r for r in tel if r['kind'] == 'expired' and a <= r['t_end'] <= b + 2]
    remrec = [r for r in tel if r['kind'] == 'removed' and a <= r['t_end'] <= b]
    check('T6', 'flow_removed events with final counters for migrated/cleared class rules',
          ok(len(rem) >= 8 and all('packets' in e for e in rem) and len(remrec) == len(
              [e for e in rem if e['switch'] in ('sA', 'sB')])),
          '%d flow_removed events; %d normalized removed records; final bulk-M packets %s' % (
              len(rem), len(remrec), [e['packets'] for e in rem][:4]))
    check('T6', 'expired identities recorded', ok(len(exp_) >= 4), '%d expired records' % len(exp_))
    neg = [r for r in tel + gt for k, v in r['values'].items()
           if k.startswith('delta_') and isinstance(v, (int, float)) and v < 0]
    check('T6', 'no negative counter deltas anywhere in the run', ok(not neg), '%d negative deltas' % len(neg))

    # --- T7 disconnected switch
    a, b = M['T7_disconnect'], M['T7_reconnect']
    ev = [e for e in events if e.get('switch') == 'sB' and a - 1 <= e['t'] <= b + 5]
    types_ = [e['type'] for e in ev]
    check('T7', 'disconnect and reconnect events for sB',
          ok('switch_disconnected' in types_ and 'switch_connected' in types_), str(types_))
    m = [r for r in tel if r['kind'] == 'missing' and r['entity'].get('switch') == 'sB' and a <= r['t_end'] <= b + 1]
    # 'no_stats_reply' is correct right after reconnect (connected, first stats reply pending).
    check('T7', 'sB samples marked missing (switch_disconnected / no_stats_reply), not zero',
          ok(sum(r['missing_reason'] == 'switch_disconnected' for r in m) >= 3 and
             all(r['missing_reason'] in ('switch_disconnected', 'no_stats_reply') and not r['values'] for r in m)),
          '%d missing records: %s' % (len(m), [r['missing_reason'] for r in m]))
    lostcls = [r for r in tel if r['kind'] == 'expired' and r['entity'].get('switch') == 'sB'
               and a <= r['t_end'] <= b + 6]
    check('T7', 'class rules on sB survive a lost controller connection (no expiry)', ok(not lostcls),
          '%d sB identities expired' % len(lostcls))
    rs = [r for r in tel if r['source'] == 'of_flow' and r['entity'].get('switch') == 'sB'
          and r['missing_reason'] == 'counter_reset' and b <= r['t_end'] <= b + 8]
    # Since the policy-resync change (2026-11-15) the controller reconciles instead of blindly
    # re-adding base rules on reconnect, so counters must NOT reset (earlier runs expected >= 1 reset).
    rec_ev = [e for e in events if e['type'] == 'reconcile_result' and e.get('switch') == 'sB'
              and b - 1 <= e['t'] <= b + 8]
    check('T7', 'reconnect reconciled without re-installing rules (no counter resets)',
          ok(len(rs) == 0 and rec_ev and rec_ev[-1]['ok'] and rec_ev[-1]['installed'] == 0),
          '%d counter_reset records; reconcile %s' % (len(rs), [(e['ok'], e['installed'], e['removed'])
                                                              for e in rec_ev]))
    p = R.extra.get('T7_ping', {})
    check('T7', 'forwarding continued during controller disconnect', ok(p.get('rx') == p.get('tx') and p.get('tx')),
          str(p))

    # --- T8 delayed processing
    seqs = [s['seq'] for s in raw_stats]
    dup = len(seqs) - len(set(seqs))
    gaps = [(x, y) for x, y in zip(sorted(set(seqs)), sorted(set(seqs))[1:]) if y != x + 1]
    off = R.extra['T10']['off_idle']['t0']
    check('T8/T9', 'Ryu stats sequence contiguous, no duplicates (pause + restart)',
          ok(not dup and not gaps), 'seqs %d..%d, duplicates %d, gaps %s' % (
              min(seqs), max(seqs), dup, gaps[:5]))
    for u in U.UNDERLAYS:
        ws = sorted(r['t_start'] for r in probes if r['entity']['underlay'] == u and r['t_end'] < off - 1)
        holes = [(x, y) for x, y in zip(ws, ws[1:]) if y - x > 1.5]
        mrec = [r for r in tel if r['source'] == 'probe' and r['missing_reason'] == 'probe_window_missing'
                and r['entity'].get('underlay') == u]
        check('T8/T9', 'probe windows contiguous across pause/restart (%s)' % u,
              ok(not holes and not mrec), '%d windows, holes %s, missing records %d' % (len(ws), holes[:3], len(mrec)))
    a, b = M['T8_pause'], M['T8_resume']
    delayed = [r for r in tel if r['source'] == 'of_flow' and a + 1 <= r['t_end'] <= b - 0.5]
    lag = sorted(r['t_collect'] - r['t_end'] for r in delayed)
    check('T8', 'records from the paused period keep measurement timestamps',
          ok(delayed and lag[-1] >= 3.0 and lag[0] >= 0),
          '%d records with t_end inside pause; processing lag %.1f-%.1f s' % (
              len(delayed), lag[0] if lag else -1, lag[-1] if lag else -1))

    # --- T9 restart
    check('T9', 'collector restart recorded and resumed from checkpoint',
          ok(len(meta) >= 2 and meta[-1]['restart']), '%d meta entries, last restart=%s' % (
              len(meta), meta[-1]['restart'] if meta else None))
    t9 = M['T9_restart']
    after = sorted((r for r in tel if r['source'] == 'of_flow' and r['kind'] == 'sample'
                    and r['entity'].get('switch') == 'sA' and r['t_collect'] >= t9),
                   key=lambda r: r['t_collect'])[:30]
    firsts = {}
    for r in after:
        firsts.setdefault(r['entity']['key'], r)
    reasons = [r['missing_reason'] for r in firsts.values()]
    check('T9', 'first counter deltas after restart use the persisted state (no first_sample)',
          ok(firsts and all(x is None for x in reasons)),
          '%d identities, reasons %s, gap-flagged %d' % (len(firsts), sorted(set(map(str, reasons))),
                                                        sum('gap' in r['flags'] for r in firsts.values())))

    # --- global data-quality checks
    zeros = [r for r in tel + gt if r['kind'] == 'missing' and any(
        isinstance(v, (int, float)) for v in r['values'].values())]
    check('ALL', 'missing records carry no numeric placeholders', ok(not zeros), '%d offending' % len(zeros))
    check('ALL', 'feature file contains no ground-truth tier', ok(not any(r['tier'] == 'G' for r in tel)),
          'tiers in telemetry.jsonl: %s' % sorted({r['tier'] for r in tel}))
    check('ALL', 'ground-truth file contains only tier G', ok(all(r['tier'] == 'G' for r in gt)),
          '%d records' % len(gt))

    # --- T10 overhead
    T = R.extra['T10']
    proc = [r for r in tel if r['source'] == 'system' and r['entity'].get('item') == 'process' and r['valid']]

    def pstats(name, a, b):
        xs = [r['values'] for r in proc if r['entity']['name'] == name and a <= r['t_end'] <= b]
        if not xs:
            return None
        c = sorted(x['cpu_pct'] for x in xs)
        return {'cpu_pct_median': round(c[len(c) // 2], 2), 'cpu_pct_max': round(c[-1], 2),
                'rss_mb': round(max(x['rss_kb'] for x in xs) / 1024, 1), 'n': len(xs)}
    comp = {}
    for lbl in ('on_idle', 'on_loaded'):
        comp[lbl] = {n: pstats(n, T[lbl]['t0'], T[lbl]['t1'])
                     for n in ('ryu', 'collector', 'probe_agent', 'probe_reflector')}
    R.extra['T10_components'] = comp
    g_on, g_off = T['on_loaded']['bulk_goodput_mbit'], T['off_loaded']['bulk_goodput_mbit']
    check('T10', 'bulk goodput unaffected by telemetry (loaded: on vs off)',
          ok(g_on and g_off and abs(g_on - g_off) / g_off <= 0.02),
          'on %s, off %s Mbit/s' % (g_on and round(g_on, 3), g_off and round(g_off, 3)))
    pon = [x['duration_ms'] for k in ('on_idle', 'on_loaded') for x in T[k]['policy_changes']]
    poff = [x['duration_ms'] for k in ('off_idle', 'off_loaded') for x in T[k]['policy_changes']]
    bon = [x['barrier_switchover_ms'] for k in ('on_idle', 'on_loaded') for x in T[k]['policy_changes']]
    check('T10', 'Ryu event loop not blocked (policy change & barrier latency, telemetry on vs off)',
          ok(max(pon) - max(poff) <= 50 and max(bon) <= 10),
          'policy change ms on %s off %s; switchover barrier ms on %s' % (pon, poff, bon))
    check('T10', 'overhead measured (VM CPU busy %, component CPU/RSS)', 'PASS',
          'VM busy on/off idle %s/%s %%, loaded %s/%s %%; components %s' % (
              T['on_idle']['vm_cpu_busy_pct'], T['off_idle']['vm_cpu_busy_pct'],
              T['on_loaded']['vm_cpu_busy_pct'], T['off_loaded']['vm_cpu_busy_pct'], comp))
    return checks, {'telemetry_records': len(tel), 'ground_truth_records': len(gt),
                    'raw_stats': len(raw_stats), 'events': len(events)}


def write_report(run_dir, R, checks, counts):
    sizes = {}
    for dp, _, fs in os.walk(run_dir):
        for f in fs:
            p = os.path.join(dp, f)
            sizes[os.path.relpath(p, run_dir)] = os.path.getsize(p)
    dur = R.marks['end']['t'] - R.marks['start']['t']
    rep = {'marks': R.marks, 'extra': R.extra, 'checks': checks, 'counts': counts, 'file_sizes': sizes,
           'duration_s': dur}
    with open(os.path.join(run_dir, 'validation_report.json'), 'w') as f:
        json.dump(rep, f, indent=1, default=str)
    L = ['# Telemetry validation, run %s\n' % os.path.basename(run_dir),
         'Duration %.0f s. Records: %s.\n' % (dur, counts), '| Test | Check | Status | Detail |', '|---|---|---|---|']
    for c in checks:
        L.append('| %s | %s | %s | %s |' % (c['test'], c['check'], c['status'], str(c['detail']).replace('|', '/')))
    L.append('\nFile sizes (bytes): %s' % sizes)
    with open(os.path.join(run_dir, 'validation_report.md'), 'w') as f:
        f.write('\n'.join(L) + '\n')
    passed = sum(c['status'] == 'PASS' for c in checks)
    print('\nReport: %s/validation_report.md\nOverall: %d/%d PASS' % (run_dir, passed, len(checks)))


def main():
    from mininet.log import setLogLevel
    if os.geteuid() != 0:
        print('Run with sudo.')
        return 1
    setLogLevel('warning')
    if sh('ovs-vsctl list-br')[1]:
        print('ABORT: OVS bridges exist')
        return 2
    st = rest('GET', '/sdwan/state')
    if st.get('stats_interval_s') is None:
        print('ABORT: Ryu controller without telemetry support')
        return 2
    rest('POST', '/telemetry/config', {'interval': 1.0})
    run_id = datetime.now().strftime('%Y%m%d_%H%M%S')
    run_dir = os.path.join(ROOT, 'results', 'telemetry', run_id)
    os.makedirs(os.path.join(run_dir, 'raw'), exist_ok=True)
    R = Run()
    net = build_net()
    procs = {}
    try:
        net.build()
        net.start()
        if not net.waitConnected(timeout=20):
            raise RuntimeError('switches did not connect')
        net.staticArp()
        U.apply_profile()
        U.apply_cross_release(net)
        time.sleep(1)
        rest('POST', '/sdwan/policy', {'class': 'voip', 'underlay': 'M'})
        rest('POST', '/sdwan/policy', {'class': 'bulk', 'underlay': 'M'})
        net['hBp'].cmd('%s -B %s reflector --ports 7001,7002,7003 > %s/raw/reflector.log 2>&1 &'
                       % (PY, PROBE, run_dir))
        net['hAp'].cmd('%s -B %s agent --dst %s --out-dir %s/raw > %s/raw/agent.log 2>&1 &'
                       % (PY, PROBE, U.HOSTS['hBp'][0], run_dir, run_dir))
        procs['collector'] = start_collector(run_dir)
        time.sleep(4)
        run_phases(net, R, run_dir, procs)
    finally:
        c = procs.get('collector')
        if c and c.poll() is None:
            c.send_signal(signal.SIGTERM)
            try:
                c.wait(timeout=10)
            except subprocess.TimeoutExpired:
                c.kill()
        for h in net.hosts:
            h.cmd('pkill -TERM -f "probe.py"; pkill iperf3')
        time.sleep(1)
        U.clear_all()
        stop_net(net)
        try:
            rest('POST', '/telemetry/config', {'interval': 1.0})
        except Exception:
            pass
    left = ''
    for _ in range(25):
        left = sh("pgrep -af 'probe.py|collector.py|iperf3|mininet:' | grep -v pgrep")[1]
        if not left:
            break
        time.sleep(0.2)
    R.extra['cleanup'] = {'bridges': sh('ovs-vsctl list-br')[1] or '(none)', 'processes': left or '(none)'}
    checks, counts = analyse(R, run_dir)
    checks.append({'test': 'ALL', 'check': 'cleanup', 'status': 'PASS' if all(
        v == '(none)' for v in R.extra['cleanup'].values()) else 'FAIL', 'detail': R.extra['cleanup']})
    write_report(run_dir, R, checks, counts)
    uid, gid = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
    if uid and gid:
        for dp, ds, fs in os.walk(os.path.join(ROOT, 'results', 'telemetry')):
            for x in [dp] + [os.path.join(dp, f) for f in fs]:
                os.chown(x, int(uid), int(gid))
    return 0


if __name__ == '__main__':
    sys.exit(main())
