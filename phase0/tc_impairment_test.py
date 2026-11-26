#!/usr/bin/python3
"""Phase 0 feasibility test: controlled tc/netem impairment on the s1-s2 link.

Feasibility code only (Phase 0). Not telemetry, not the final topology.

What it does, fully automatically:
  1. Starts the Phase 0 topology (h1 - s1 - s2 - h2) against a running Ryu.
  2. Captures ~20 s of idle traffic on the s1-s2 link and on h1 to identify the
     IPv6 "housekeeping" traffic (no filtering or disabling is done).
  3. Runs one identical ping measurement per test case:
        baseline -> delay one-way -> delay bidirectional -> loss one-way ->
        loss bidirectional -> combined (asymmetric) -> recovery
  4. Records configured netem values, tc qdisc state, ping RTT/loss, netem
     drop counters, interface counters, CPU usage (incl. VM steal), and
     OpenFlow rule counters; compares measured vs expected values.
  5. Removes every qdisc it added, verifies the original qdisc state is back,
     and stops Mininet.

Direction semantics: netem acts on EGRESS of the interface it is attached to.
  s1-eth2 egress = packets s1 -> s2  (h1 -> h2: ICMP echo REQUESTS)
  s2-eth2 egress = packets s2 -> s1  (h2 -> h1: ICMP echo REPLIES)
Ping measures RTT, so it sees the SUM of both directions and cannot tell which
direction a delay was applied to. Loss is attributed per direction using the
netem drop counters of each interface.

Usage (Ryu must already be running on 127.0.0.1:6653):
  sudo /usr/bin/python3 /home/yazdan/Downloads/mpls/phase0/tc_impairment_test.py

Outputs (small text files, owned by the invoking user):
  phase0/logs/tc_impairment_<timestamp>.json   full raw + computed results
  phase0/logs/tc_impairment_<timestamp>.md     human-readable summary
  phase0/logs/ipv6_capture_<timestamp>.txt     idle traffic capture (text)
"""

import json
import math
import os
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
LOG_DIR = os.path.join(SCRIPT_DIR, 'logs')

# ---------------------------------------------------------------------------
# Test configuration (recorded verbatim in the results)
# ---------------------------------------------------------------------------
CONTROLLER_IP = '127.0.0.1'
CONTROLLER_PORT = 6653

LINK_IFACES = ('s1-eth2', 's2-eth2')   # the s1-s2 link, both ends

PING_COUNT = 1000          # same measurement for every test case
PING_INTERVAL_S = 0.01     # 100 pkt/s; sub-0.2 s intervals need root (we are root)
PING_LINGER_S = 2          # -W: wait for late replies
SETTLE_S = 1.0             # pause after changing qdiscs
IDLE_CAPTURE_S = 20        # IPv6 housekeeping identification window
IDLE_CAPTURE_MAX_PKTS = 300

DELAY_TOL_ABS_MS = 2.0     # pass band for delay: max(abs, rel * expected)
DELAY_TOL_REL = 0.05
LOSS_Z = 2.576             # 99 % normal-approximation interval for loss
CPU_IDLE_WARN_PCT = 50.0   # warn about possible CPU contention below this
STEAL_WARN_PCT = 5.0       # warn about hypervisor steal above this

# netem arguments per interface. None = no qdisc (kernel default).
TEST_CASES = [
    {'name': 'baseline', 'direction': 'none',
     'netem': {'s1-eth2': None, 's2-eth2': None},
     'expect_add_ms': 0.0, 'expect_loss': 0.0},
    {'name': 'delay_oneway', 'direction': 'one-way (s1->s2, requests only)',
     'netem': {'s1-eth2': 'delay 50ms', 's2-eth2': None},
     'expect_add_ms': 50.0, 'expect_loss': 0.0},
    {'name': 'delay_bidirectional', 'direction': 'bidirectional (50 ms each way)',
     'netem': {'s1-eth2': 'delay 50ms', 's2-eth2': 'delay 50ms'},
     'expect_add_ms': 100.0, 'expect_loss': 0.0},
    {'name': 'loss_oneway', 'direction': 'one-way (s1->s2, requests only)',
     'netem': {'s1-eth2': 'loss 10%', 's2-eth2': None},
     'expect_add_ms': 0.0, 'expect_loss': 0.10},
    {'name': 'loss_bidirectional', 'direction': 'bidirectional (10 % each way)',
     'netem': {'s1-eth2': 'loss 10%', 's2-eth2': 'loss 10%'},
     'expect_add_ms': 0.0, 'expect_loss': 1 - 0.9 * 0.9},
    {'name': 'combined_asymmetric',
     'direction': 'asymmetric: s1->s2 delay 40 ms + loss 5 %; s2->s1 delay 10 ms',
     'netem': {'s1-eth2': 'delay 40ms loss 5%', 's2-eth2': 'delay 10ms'},
     'expect_add_ms': 50.0, 'expect_loss': 0.05},
    {'name': 'recovery', 'direction': 'none (all impairments removed)',
     'netem': {'s1-eth2': None, 's2-eth2': None},
     'expect_add_ms': 0.0, 'expect_loss': 0.0},
]


# ---------------------------------------------------------------------------
# Small helpers (root namespace)
# ---------------------------------------------------------------------------
def sh(cmd):
    """Run a root-namespace command, return (returncode, combined output)."""
    p = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    return p.returncode, p.stdout.strip()


def qdisc_show(iface):
    return sh('tc qdisc show dev %s' % iface)[1]


def qdisc_stats(iface):
    """Return (sent_pkts, dropped) of the root qdisc, or None if not parsable."""
    out = sh('tc -s qdisc show dev %s' % iface)[1]
    m = re.search(r'Sent \d+ bytes (\d+) pkt \(dropped (\d+)', out)
    return (int(m.group(1)), int(m.group(2))) if m else None


def iface_counters(iface):
    base = '/sys/class/net/%s/statistics/' % iface
    res = {}
    for k in ('tx_packets', 'rx_packets', 'tx_dropped'):
        with open(base + k) as f:
            res[k] = int(f.read())
    return res


def cpu_times():
    with open('/proc/stat') as f:
        vals = [int(x) for x in f.readline().split()[1:]]
    # user nice system idle iowait irq softirq steal ...
    return vals


def cpu_usage(before, after):
    d = [a - b for a, b in zip(after, before)]
    total = sum(d[:8]) or 1
    return {'idle_pct': round(100.0 * (d[3] + d[4]) / total, 1),
            'steal_pct': round(100.0 * d[7] / total, 1) if len(d) > 7 else None}


def loadavg():
    with open('/proc/loadavg') as f:
        return f.read().split()[:3]


def clear_qdisc(iface):
    # Deleting the root qdisc restores the kernel default. An error just means
    # there was nothing to delete; the caller verifies the resulting state.
    sh('tc qdisc del dev %s root' % iface)


def apply_netem(iface, args):
    clear_qdisc(iface)
    if args:
        rc, out = sh('tc qdisc add dev %s root netem %s' % (iface, args))
        if rc != 0:
            raise RuntimeError('tc failed on %s: %s' % (iface, out))


def flow_counters(switch):
    """Sum n_packets of learned (priority=10) and table-miss (priority=0) rules."""
    out = sh('ovs-ofctl -O OpenFlow13 dump-flows %s' % switch)[1]
    learned = miss = 0
    for line in out.splitlines():
        m = re.search(r'n_packets=(\d+)', line)
        if not m:
            continue
        if 'priority=10' in line:
            learned += int(m.group(1))
        elif 'priority=0' in line:
            miss += int(m.group(1))
    return {'learned_pkts': learned, 'table_miss_pkts': miss, 'raw': out}


# ---------------------------------------------------------------------------
# Measurement
# ---------------------------------------------------------------------------
def run_ping(src, dst_ip):
    cmd = 'ping -n -c %d -i %s -W %d %s' % (PING_COUNT, PING_INTERVAL_S,
                                           PING_LINGER_S, dst_ip)
    out = src.cmd(cmd)
    rtts = [float(x) for x in re.findall(r'time=([\d.]+) ms', out)]
    m = re.search(r'(\d+) packets transmitted, (\d+) received', out)
    tx, rx = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    dups = len(re.findall(r'DUP!', out))
    summary = '\n'.join(l for l in out.splitlines()
                        if 'packets transmitted' in l or l.startswith('rtt'))
    res = {'cmd': cmd, 'transmitted': tx, 'received': rx, 'duplicates': dups,
           'lost': tx - rx, 'loss_ratio': (tx - rx) / tx if tx else None,
           'summary': summary}
    if rtts:
        s = sorted(rtts)
        res.update({'rtt_min': s[0], 'rtt_median': statistics.median(s),
                    'rtt_mean': statistics.mean(s),
                    'rtt_p95': s[min(len(s) - 1, int(0.95 * len(s)))],
                    'rtt_max': s[-1],
                    'rtt_stdev': statistics.pstdev(s)})
    return res


def measure_case(net, case):
    h1, h2 = net['h1'], net['h2']
    for iface in LINK_IFACES:
        apply_netem(iface, case['netem'][iface])
    time.sleep(SETTLE_S)

    qdisc_state = {i: qdisc_show(i) for i in LINK_IFACES}
    q_before = {i: qdisc_stats(i) for i in LINK_IFACES}
    if_before = {i: iface_counters(i) for i in LINK_IFACES}
    of_before = flow_counters('s1')
    cpu_b = cpu_times()
    load_b = loadavg()
    t0 = time.time()

    ping = run_ping(h1, h2.IP())

    duration = time.time() - t0
    cpu = cpu_usage(cpu_b, cpu_times())
    q_after = {i: qdisc_stats(i) for i in LINK_IFACES}
    if_after = {i: iface_counters(i) for i in LINK_IFACES}
    of_after = flow_counters('s1')

    netem_drops = {}
    for i in LINK_IFACES:
        if case['netem'][i] and q_before[i] and q_after[i]:
            netem_drops[i] = q_after[i][1] - q_before[i][1]
        else:
            netem_drops[i] = 0
    if_delta = {i: {k: if_after[i][k] - if_before[i][k] for k in if_after[i]}
                for i in LINK_IFACES}

    # Packets that crossed each direction but were not part of the ping stream.
    # s1-eth2 egress carries the requests, s2-eth2 egress carries the replies.
    req_sent = ping['transmitted']
    req_delivered = req_sent - netem_drops['s1-eth2']
    other_traffic = {
        's1-eth2': if_delta['s1-eth2']['tx_packets'] + netem_drops['s1-eth2'] - req_sent,
        's2-eth2': if_delta['s2-eth2']['tx_packets'] + netem_drops['s2-eth2'] - req_delivered,
    }

    return {
        'name': case['name'], 'direction': case['direction'],
        'netem_config': case['netem'], 'qdisc_state': qdisc_state,
        'expect_add_ms': case['expect_add_ms'], 'expect_loss': case['expect_loss'],
        'ping': ping, 'duration_s': round(duration, 2),
        'netem_drops': netem_drops, 'iface_delta': if_delta,
        'other_traffic_pkts': other_traffic,
        'cpu': cpu, 'loadavg_before': load_b,
        'of_s1_learned_pkts_delta': of_after['learned_pkts'] - of_before['learned_pkts'],
        'of_s1_table_miss_pkts_delta': of_after['table_miss_pkts'] - of_before['table_miss_pkts'],
    }


def evaluate(r, baseline):
    """Attach pass/fail checks comparing measured to expected values."""
    checks = []
    p = r['ping']

    def add(name, ok, detail):
        checks.append({'check': name, 'pass': bool(ok), 'detail': detail})

    if p.get('rtt_median') is None:
        add('ping produced RTT samples', False, 'no replies parsed')
        r['checks'] = checks
        return

    # Delay
    if baseline is not None:
        exp = r['expect_add_ms']
        add_med = p['rtt_median'] - baseline['ping']['rtt_median']
        add_min = p['rtt_min'] - baseline['ping']['rtt_min']
        tol = max(DELAY_TOL_ABS_MS, DELAY_TOL_REL * exp)
        r['measured_add_median_ms'] = round(add_med, 3)
        r['measured_add_min_ms'] = round(add_min, 3)
        add('added RTT (median) within %.1f ms of expected %.1f ms' % (tol, exp),
            abs(add_med - exp) <= tol, 'measured %+.3f ms' % add_med)
        if exp > 0:
            add('min RTT increase >= expected - tolerance (netem cannot speed up)',
                add_min >= exp - tol, 'min increase %+.3f ms' % add_min)

    # Loss
    n = p['transmitted']
    exp_p = r['expect_loss']
    obs_p = p['loss_ratio']
    if exp_p == 0:
        add('no packet loss', p['lost'] == 0, '%d/%d lost' % (p['lost'], n))
    else:
        half = LOSS_Z * math.sqrt(exp_p * (1 - exp_p) / n)
        lo, hi = max(0.0, exp_p - half), exp_p + half
        add('loss within 99%% interval [%.1f%%, %.1f%%] of expected %.2f%%'
            % (100 * lo, 100 * hi, 100 * exp_p),
            lo <= obs_p <= hi, 'observed %.2f%% (%d/%d)' % (100 * obs_p, p['lost'], n))
    # Every lost ping must be explained by a netem drop (otherwise something
    # other than the configured impairment, e.g. CPU/queue overflow, lost it).
    drops = sum(r['netem_drops'].values())
    add('lost pings <= netem drops (loss explained by netem)',
        p['lost'] <= drops,
        'lost %d, netem dropped %d (any excess drops hit non-ping packets)'
        % (p['lost'], drops))
    add('no duplicate replies', p['duplicates'] == 0, '%d duplicates' % p['duplicates'])

    # Ping traffic must stay in the datapath (learned rules), not via Ryu.
    # s1's learned rules see every request (before s1-eth2 egress loss) and
    # every reply that reaches s1, so their counter must grow by >= received.
    # Table-miss growth is reported only: it is unrelated multicast/IPv6 noise.
    add('ping forwarded by learned OpenFlow rules, not Packet-In',
        r['of_s1_learned_pkts_delta'] >= p['received'],
        's1 learned-rule pkts +%d (>= %d received), table-miss pkts +%d (info)'
        % (r['of_s1_learned_pkts_delta'], p['received'],
           r['of_s1_table_miss_pkts_delta']))

    r['cpu_warning'] = (r['cpu']['idle_pct'] < CPU_IDLE_WARN_PCT or
                        (r['cpu']['steal_pct'] or 0) > STEAL_WARN_PCT)
    r['checks'] = checks
    r['all_pass'] = all(c['pass'] for c in checks)


# ---------------------------------------------------------------------------
# IPv6 housekeeping identification
# ---------------------------------------------------------------------------
def capture_idle(net):
    h1 = net['h1']
    procs = {}
    for iface in LINK_IFACES:
        procs[iface] = subprocess.Popen(
            ['timeout', str(IDLE_CAPTURE_S), 'tcpdump', '-i', iface, '-n', '-e',
             '-l', '-c', str(IDLE_CAPTURE_MAX_PKTS)],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            universal_newlines=True)
    procs['h1-eth0'] = h1.popen(
        ['timeout', str(IDLE_CAPTURE_S), 'tcpdump', '-i', 'h1-eth0', '-n', '-e',
         '-l', '-c', str(IDLE_CAPTURE_MAX_PKTS)],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        universal_newlines=True)
    lines = {k: p.communicate()[0].splitlines() for k, p in procs.items()}

    macs = {}
    for node in ('s1', 's2'):
        for intf in net[node].intfList():
            if intf.name != 'lo' and '-eth' in intf.name:
                macs[intf.name] = intf.MAC()
    for node in ('h1', 'h2'):
        macs[node + '-eth0'] = net[node].MAC()

    def classify(line):
        l = line.lower()
        if 'router solicitation' in l:
            return 'ICMPv6 Router Solicitation'
        if 'neighbor solicitation' in l:
            return 'ICMPv6 Neighbor Solicitation (incl. DAD)'
        if 'neighbor advertisement' in l:
            return 'ICMPv6 Neighbor Advertisement'
        if 'multicast listener report' in l:
            return 'ICMPv6 MLD/MLDv2 Listener Report'
        if '.5353' in l or 'mdns' in l:
            return 'mDNS (UDP 5353)'
        if '.5355' in l:
            return 'LLMNR (UDP 5355)'
        if 'arp' in l:
            return 'ARP'
        if 'lldp' in l:
            return 'LLDP'
        if 'ipv6' in l:
            return 'other IPv6'
        return 'other'

    summary = {}
    for k, ls in lines.items():
        counts, src_macs = {}, {}
        for line in ls:
            c = classify(line)
            counts[c] = counts.get(c, 0) + 1
            m = re.match(r'\S+ ([0-9a-f:]{17}) >', line)
            if m:
                src_macs[m.group(1)] = src_macs.get(m.group(1), 0) + 1
        owner = {mac: [i for i, v in macs.items() if v == mac] or ['unknown']
                 for mac in src_macs}
        summary[k] = {'packets': len(ls), 'by_type': counts,
                      'by_src_mac': {m: {'count': n, 'owner': owner[m]}
                                     for m, n in src_macs.items()}}

    sysctl = {}
    for iface in LINK_IFACES:
        sysctl[iface] = {
            k: sh('cat /proc/sys/net/ipv6/conf/%s/%s' % (iface, k))[1]
            for k in ('disable_ipv6', 'accept_ra', 'addr_gen_mode')}
        sysctl[iface]['ipv6_addrs'] = sh('ip -6 -br addr show dev %s' % iface)[1]
    services = {s: sh('systemctl is-active %s' % s)[1]
                for s in ('avahi-daemon', 'NetworkManager')}
    return {'window_s': IDLE_CAPTURE_S, 'iface_macs': macs, 'summary': summary,
            'root_ns_ipv6_sysctl': sysctl, 'services': services, 'raw': lines}


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
def write_markdown(path, meta, ipv6, results, cleanup):
    L = []
    L.append('# Phase 0 tc/netem impairment test, %s\n' % meta['timestamp'])
    L.append('Feasibility test only. Values are measured on the Phase 0 VM; '
             'nothing here is a final experimental result.\n')
    L.append('## Configuration\n')
    for k, v in meta['config'].items():
        L.append('- `%s`: %s' % (k, v))
    L.append('\nnetem acts on egress: `s1-eth2` = s1->s2 (echo requests), '
             '`s2-eth2` = s2->s1 (echo replies). Ping RTT sums both directions.\n')

    L.append('## Results\n')
    L.append('| Test | Direction | netem s1-eth2 | netem s2-eth2 | Exp. +RTT ms | '
             'Meas. +RTT median ms | Exp. loss | Meas. loss | netem drops '
             '(s1/s2) | CPU idle / steal % | Pass |')
    L.append('|---|---|---|---|---:|---:|---:|---:|---|---|---|')
    for r in results:
        p = r['ping']
        L.append('| %s | %s | %s | %s | %.1f | %s | %.2f%% | %.2f%% (%d/%d) | %d / %d | %s / %s | %s |' % (
            r['name'], r['direction'],
            r['netem_config']['s1-eth2'] or '-', r['netem_config']['s2-eth2'] or '-',
            r['expect_add_ms'],
            ('%+.3f' % r['measured_add_median_ms']) if 'measured_add_median_ms' in r else 'n/a (reference)',
            100 * r['expect_loss'], 100 * (p['loss_ratio'] or 0), p['lost'], p['transmitted'],
            r['netem_drops']['s1-eth2'], r['netem_drops']['s2-eth2'],
            r['cpu']['idle_pct'], r['cpu']['steal_pct'],
            'PASS' if r.get('all_pass') else 'FAIL'))

    L.append('\n## RTT detail (ms)\n')
    L.append('| Test | min | median | mean | p95 | max | stdev | other pkts s1->s2 / s2->s1 | load avg |')
    L.append('|---|---:|---:|---:|---:|---:|---:|---|---|')
    for r in results:
        p = r['ping']
        L.append('| %s | %.3f | %.3f | %.3f | %.3f | %.3f | %.3f | %d / %d | %s |' % (
            r['name'], p.get('rtt_min', float('nan')), p.get('rtt_median', float('nan')),
            p.get('rtt_mean', float('nan')), p.get('rtt_p95', float('nan')),
            p.get('rtt_max', float('nan')), p.get('rtt_stdev', float('nan')),
            r['other_traffic_pkts']['s1-eth2'], r['other_traffic_pkts']['s2-eth2'],
            ' '.join(r['loadavg_before'])))

    L.append('\n## Checks\n')
    for r in results:
        L.append('**%s**%s' % (r['name'], '  (CPU contention warning)' if r.get('cpu_warning') else ''))
        for c in r['checks']:
            L.append('- [%s] %s: %s' % ('x' if c['pass'] else ' ', c['check'], c['detail']))
        L.append('')

    L.append('## Cleanup\n')
    for k, v in cleanup.items():
        L.append('- %s: %s' % (k, v))

    L.append('\n## IPv6 / idle traffic identification (%d s window)\n' % ipv6['window_s'])
    L.append('Interface MACs: ' + ', '.join('%s=%s' % kv for kv in sorted(ipv6['iface_macs'].items())))
    L.append('\nServices: ' + ', '.join('%s=%s' % kv for kv in ipv6['services'].items()))
    for iface, s in ipv6['summary'].items():
        L.append('\n**%s**: %d packets' % (iface, s['packets']))
        for t, n in sorted(s['by_type'].items(), key=lambda x: -x[1]):
            L.append('- %s: %d' % (t, n))
        for mac, d in s['by_src_mac'].items():
            L.append('- source %s (%s): %d' % (mac, ', '.join(d['owner']), d['count']))
    L.append('\nRoot-namespace IPv6 settings of the link interfaces:')
    for iface, d in ipv6['root_ns_ipv6_sysctl'].items():
        L.append('- %s: %s' % (iface, d))
    with open(path, 'w') as f:
        f.write('\n'.join(L) + '\n')


def chown_to_invoker(paths):
    uid, gid = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
    if uid and gid:
        for p in paths:
            os.chown(p, int(uid), int(gid))


# ---------------------------------------------------------------------------
def main():
    import mininet
    from functools import partial
    from mininet.log import info, setLogLevel
    from mininet.net import Mininet, VERSION
    from mininet.node import OVSSwitch, RemoteController
    from two_switch_topo import TwoSwitchTopo

    if os.geteuid() != 0:
        print('Must be run with sudo (Mininet and tc need root).')
        return 1
    setLogLevel('info')
    os.makedirs(LOG_DIR, exist_ok=True)
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    meta = {'timestamp': ts, 'python': sys.version.split()[0],
            'mininet': '%s (%s)' % (VERSION, mininet.__file__),
            'tc': sh('tc -V')[1], 'kernel': sh('uname -r')[1],
            'config': {'ping': 'h1 -> h2, %d pkts @ %.3f s interval, -W %d'
                       % (PING_COUNT, PING_INTERVAL_S, PING_LINGER_S),
                       'static_arp': 'yes (ARP removed from the measurement)',
                       'delay_tolerance': 'max(%.1f ms, %.0f%% of expected)'
                       % (DELAY_TOL_ABS_MS, 100 * DELAY_TOL_REL),
                       'loss_interval': '99%% normal approximation (z=%.3f)' % LOSS_Z,
                       'controller': '%s:%d' % (CONTROLLER_IP, CONTROLLER_PORT)}}

    switch = partial(OVSSwitch, protocols='OpenFlow13', failMode='secure')
    controller = partial(RemoteController, ip=CONTROLLER_IP, port=CONTROLLER_PORT)
    net = Mininet(topo=TwoSwitchTopo(), switch=switch, controller=controller,
                  autoSetMacs=True, build=False)
    results, cleanup, ipv6 = [], {}, None
    initial_qdisc = {}
    exit_code = 0
    try:
        net.build()
        net.start()
        if not net.waitConnected(timeout=15):
            print('ERROR: switches did not connect to Ryu at %s:%d. Is Ryu running?'
                  % (CONTROLLER_IP, CONTROLLER_PORT))
            return 2
        initial_qdisc = {i: qdisc_show(i) for i in LINK_IFACES}
        for i, q in initial_qdisc.items():
            if 'netem' in q or 'htb' in q or 'tbf' in q:
                raise RuntimeError('Unexpected pre-existing qdisc on %s: %s' % (i, q))

        info('*** Capturing %d s of idle traffic (IPv6 identification)\n' % IDLE_CAPTURE_S)
        ipv6 = capture_idle(net)

        net.staticArp()
        info('*** Warm-up: install learned rules (first packets go via Ryu)\n')
        net['h1'].cmd('ping -n -c 5 -i 0.2 %s' % net['h2'].IP())

        baseline = None
        for case in TEST_CASES:
            info('*** Test %-22s netem %s\n' % (case['name'], case['netem']))
            r = measure_case(net, case)
            evaluate(r, baseline)
            if case['name'] == 'baseline':
                baseline = r
            p = r['ping']
            info('    tx=%d rx=%d loss=%.2f%% rtt median=%.3f ms min=%.3f ms  %s\n'
                 % (p['transmitted'], p['received'], 100 * (p['loss_ratio'] or 0),
                    p.get('rtt_median', float('nan')), p.get('rtt_min', float('nan')),
                    'PASS' if r['all_pass'] else 'FAIL'))
            results.append(r)
    finally:
        for i in LINK_IFACES:
            try:
                clear_qdisc(i)
                restored = qdisc_show(i)
                cleanup['qdisc %s restored' % i] = (
                    'yes (%s)' % restored if restored == initial_qdisc.get(i)
                    else 'NO: now "%s", initially "%s"' % (restored, initial_qdisc.get(i)))
            except Exception as e:  # interface may not exist if build failed
                cleanup['qdisc %s restored' % i] = 'n/a (%s)' % e
        net.stop()

    if results:
        base = os.path.join(LOG_DIR, 'tc_impairment_%s' % ts)
        raw_ipv6 = ipv6.pop('raw') if ipv6 else {}
        with open(base + '.json', 'w') as f:
            json.dump({'meta': meta, 'ipv6': ipv6, 'results': results,
                       'cleanup': cleanup, 'initial_qdisc': initial_qdisc}, f, indent=1)
        write_markdown(base + '.md', meta, ipv6, results, cleanup)
        cap = os.path.join(LOG_DIR, 'ipv6_capture_%s.txt' % ts)
        with open(cap, 'w') as f:
            for k, ls in raw_ipv6.items():
                f.write('### %s (%d lines)\n%s\n\n' % (k, len(ls), '\n'.join(ls)))
        chown_to_invoker([base + '.json', base + '.md', cap])
        print('\nResults: %s.md\n         %s.json\n         %s' % (base, base, cap))
        print('Overall: %d/%d test cases PASS'
              % (sum(1 for r in results if r['all_pass']), len(results)))
        exit_code = 0 if all(r['all_pass'] for r in results) else 1
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
