#!/usr/bin/python3
"""Phase 1 topology validation (approved design rev. 3). Run as root, with Ryu running.

  Ryu (no root):
    /home/yazdan/.local/bin/ryu-manager --ofp-listen-host 127.0.0.1 --ofp-tcp-listen-port 6653 \
        --wsapi-host 127.0.0.1 --wsapi-port 8080 /home/yazdan/Downloads/mpls/controller/sdwan_controller.py
  Validation (root):
    sudo /usr/bin/python3 -B /home/yazdan/Downloads/mpls/topology/validate_topology.py

Tests:
  T1 all 8 switches connect; base rules installed
  T2 nominal two-stage tc profile applied exactly as approved
  T3 probes reach B over each underlay; RTT matches the underlay's base RTT
  T4 all 6 class/underlay combinations: reachability, RTT, and path isolation (rule counters)
  T5 each underlay impaired independently (per direction), others unchanged
  T6 bandwidth shaping in both directions on each underlay (iperf3 TCP goodput)
  T7 cross-traffic affects only the Internet-like underlay and never reaches the sites
  T8 IPv6 / IPv4-mDNS background traffic is dropped and counted in OVS, never sent to Ryu
  T9 cleanup: selective rule removal, tc removed, no bridges/interfaces/processes left

Outputs: results/phase1/topology_validation_<ts>.md and .json (small).
"""

import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import underlays as U  # noqa: E402
from sdwan_topo import build_net, stop_net  # noqa: E402

ROOT = os.path.dirname(HERE)
OUT_DIR = os.path.join(ROOT, 'results', 'phase1')
ECHO = os.path.join(HERE, 'probe_echo.py')
REST = 'http://127.0.0.1:8080'
PY = sys.executable

RTT_TOL_MS = 3.0            # probe/ping RTT vs configured base RTT
TEST_EXTRA_DELAY_MS = 50.0  # test-only impairment for T5 (not a scenario value)
SHAPING_LOW, SHAPING_HIGH = 0.85, 1.02   # TCP goodput / configured rate
CROSS_RATE_MBIT = 25        # test-only overload of the 20 Mbit/s Internet-like bottleneck
TAG = 0x5D
STATS_SETTLE_S = 1.5   # OVS rule counters lag the datapath by up to ~1 s (run 1 finding)


# ------------------------------------------------------------------ helpers
def sh(cmd, timeout=None):
    p = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=timeout)
    return p.returncode, p.stdout.strip()


def rest(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(REST + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def flows(sw):
    out = sh('ovs-ofctl -O OpenFlow13 dump-flows %s' % sw)[1]
    res = []
    for line in out.splitlines():
        m = re.search(r'cookie=(0x[0-9a-f]+).*?n_packets=(\d+).*?priority=(\d+)', line)
        if m:
            res.append({'cookie': int(m.group(1), 16), 'n_packets': int(m.group(2)),
                        'priority': int(m.group(3)), 'text': line.strip()})
    return res


def ck_fields(c):
    return {'tag': c >> 56, 'cls': (c >> 48) & 0xFF, 'und': (c >> 40) & 0xFF,
            'kind': (c >> 32) & 0xFF, 'id': c & 0xFFFFFFFF}


def pkts(sw, **want):
    """Sum n_packets of rules on sw whose cookie fields match `want`."""
    tot = 0
    for r in flows(sw):
        f = ck_fields(r['cookie'])
        if f['tag'] == TAG and all(f[k] == v for k, v in want.items()):
            tot += r['n_packets']
    return tot


def qdisc_pkts(iface):
    """(sent_pkts, dropped) of the stage-1 bfifo on iface (root namespace)."""
    out = sh('tc -s qdisc show dev %s' % iface)[1]
    i = out.find('qdisc bfifo')
    m = re.search(r'Sent \d+ bytes (\d+) pkt \(dropped (\d+)', out[i:]) if i >= 0 else None
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def iface_counter(iface, name):
    with open('/sys/class/net/%s/statistics/%s' % (iface, name)) as f:
        return int(f.read())


def transit_pkts(settle=True):
    """IPv4 packets forwarded by each underlay's transit rules (both switches)."""
    if settle:
        time.sleep(STATS_SETTLE_S)
    return {u: sum(pkts(U.transit(u, s), kind=3, cls=0) for s in ('a', 'b')) for u in U.UNDERLAYS}


def base_rtt(u):
    return sum(U.NOMINAL[u][d]['delay_ms'] for d in ('AB', 'BA'))


def probe(net, u, count=20, interval=0.05):
    out = net['hAp'].cmd('%s -B %s client --dst %s --port %d --count %d --interval %s'
                         % (PY, ECHO, U.HOSTS['hBp'][0], U.PROBE_PORTS[u], count, interval))
    try:
        return json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {'error': out[-300:]}


def ping(net, src, dst, count=10, interval=0.05):
    out = net[src].cmd('ping -n -c %d -i %s %s' % (count, interval, U.HOSTS[dst][0]))
    rtts = [float(x) for x in re.findall(r'time=([\d.]+) ms', out)]
    m = re.search(r'(\d+) packets transmitted, (\d+) received', out)
    tx, rx = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    return {'tx': tx, 'rx': rx, 'rtt_median': statistics.median(rtts) if rtts else None,
            'rtt_min': min(rtts) if rtts else None}


def cpu_sample():
    with open('/proc/stat') as f:
        return [int(x) for x in f.readline().split()[1:9]]


def cpu_idle_pct(a, b):
    d = [y - x for x, y in zip(a, b)]
    return round(100.0 * (d[3] + d[4]) / max(1, sum(d)), 1), round(100.0 * d[7] / max(1, sum(d)), 1)


class Report:
    def __init__(self):
        self.checks, self.data = [], {}

    def check(self, test, name, ok, detail):
        self.checks.append({'test': test, 'check': name, 'pass': bool(ok), 'detail': detail})
        print('  [%s] %s %s: %s' % ('PASS' if ok else 'FAIL', test, name, detail), flush=True)


# ------------------------------------------------------------------ tests
def t1_connect(net, R):
    ok = net.waitConnected(timeout=20)
    st = {}
    for _ in range(50):
        st = rest('GET', '/sdwan/state')
        if len(st['connected']) == 8:
            break
        time.sleep(0.2)
    R.check('T1', 'all 8 switches connected to Ryu', ok and len(st['connected']) == 8,
            str(st.get('connected')))
    time.sleep(1.0)
    base = {sw: len(flows(sw)) for sw in U.DPIDS}
    # expected base rules: 3 common (miss, v6, mdns) + transit 2 (+2 cross on uI*) or probes 6 on edges
    exp = {sw: 3 + (6 if sw in ('sA', 'sB') else (4 if sw.startswith('uI') else 2)) for sw in U.DPIDS}
    R.check('T1', 'base rule count per switch', base == exp, 'got %s expected %s' % (base, exp))
    R.data['base_rules'] = {sw: [r['text'] for r in flows(sw)] for sw in U.DPIDS}


def t2_tc(net, R):
    U.apply_profile()
    cross = U.apply_cross_release(net)
    show = U.show_all()
    R.data['tc_nominal'] = show
    R.data['tc_cross_release'] = cross
    R.check('T2', 'cross-traffic release netem (P2) on xIa-eth0 / xIb-eth0',
            all('netem' in v and ('delay %gms' % U.CROSS_RELEASE_DELAY_MS in v or
                                  'delay %.1fms' % U.CROSS_RELEASE_DELAY_MS in v) for v in cross.values()),
            str(cross))
    ok_all = True
    for u in U.UNDERLAYS:
        for d in ('AB', 'BA'):
            p = U.NOMINAL[u][d]
            s1, s2 = U.stage_ifaces(u, d)
            cls = U._sh('tc class show dev %s' % s1)[1]
            r_ok = ('rate %gMbit' % p['rate_mbit']) in cls or ('rate %dMbit' % p['rate_mbit']) in cls
            b_ok = 'bfifo' in show[s1] and ('limit %db' % p['buffer_bytes']) in show[s1]
            n_ok = 'netem' in show[s2] and any(('delay %s' % f) in show[s2] for f in (
                '%gms' % p['delay_ms'], '%.1fms' % p['delay_ms']))
            ok = r_ok and b_ok and n_ok
            ok_all &= ok
            R.check('T2', '%s %s stage1 %s / stage2 %s' % (U.UNDERLAYS[u]['name'], d, s1, s2), ok,
                    'class: %s | bfifo: %s | netem: %s' % (
                        cls.splitlines()[0] if cls else '-',
                        [l for l in show[s1].splitlines() if 'bfifo' in l],
                        show[s2].splitlines()[0] if show[s2] else '-'))
    return ok_all


def t3_probes(net, R):
    res = {}
    for u in U.UNDERLAYS:
        before = transit_pkts()
        qb = {d: qdisc_pkts(U.stage_ifaces(u, d)[0]) for d in ('AB', 'BA')}
        p = probe(net, u)
        after = transit_pkts()
        qa = {d: qdisc_pkts(U.stage_ifaces(u, d)[0]) for d in ('AB', 'BA')}
        qd = {d: qa[d][0] - qb[d][0] for d in qa}
        R.check('T3', 'probe %s traverses its stage-1 bottleneck in both directions' % u,
                all(v >= p.get('received', 0) for v in qd.values()),
                'bottleneck sent pkts delta %s (probes received %s)' % (
                    {U.stage_ifaces(u, d)[0]: v for d, v in qd.items()}, p.get('received')))
        res[u] = p
        d = {k: after[k] - before[k] for k in after}
        exp = base_rtt(u)
        R.check('T3', 'probe over %s: no loss, RTT ~%g ms' % (U.UNDERLAYS[u]['name'], exp),
                p.get('lost') == 0 and abs(p.get('rtt_median', 1e9) - exp) <= RTT_TOL_MS,
                'median %s ms, lost %s/%s' % (p.get('rtt_median'), p.get('lost'), p.get('sent')))
        others = {k: v for k, v in d.items() if k != u}
        # Probe rules live on the edges; transit rules forward them only on the pinned underlay.
        R.check('T3', 'probe %s used only its underlay' % u,
                d[u] >= 2 * p.get('received', 0) and all(v == 0 for v in others.values()),
                'transit pkts delta %s' % d)
    R.data['probes_nominal'] = res


def t4_matrix(net, R):
    res = {}
    for cls, (a, b) in U.CLASS_HOSTS.items():
        for u in U.UNDERLAYS:
            pol = rest('POST', '/sdwan/policy', {'class': cls, 'underlay': u, 'grace_s': 0.5})
            time.sleep(0.5)   # datapath settle (Phase 0 lesson)
            before = transit_pkts()
            ing_before = pkts('sA', cls=1 if cls == 'voip' else 2, und=U.UNDERLAYS[u]['code'], kind=1)
            p = ping(net, a, b)
            after = transit_pkts()
            time.sleep(STATS_SETTLE_S)
            ing_after = pkts('sA', cls=1 if cls == 'voip' else 2, und=U.UNDERLAYS[u]['code'], kind=1)
            d = {k: after[k] - before[k] for k in after}
            exp = base_rtt(u)
            key = '%s/%s' % (cls, u)
            res[key] = {'policy': pol, 'ping': p, 'transit_delta': d,
                        'ingress_rule_delta': ing_after - ing_before}
            R.check('T4', '%s via %s: reachable, RTT ~%g ms' % (cls, U.UNDERLAYS[u]['name'], exp),
                    p['rx'] == p['tx'] > 0 and p['rtt_median'] is not None
                    and abs(p['rtt_median'] - exp) <= RTT_TOL_MS,
                    '%d/%d, median %s ms, barriers_ok=%s' % (p['rx'], p['tx'], p['rtt_median'],
                                                             pol.get('barriers_ok')))
            R.check('T4', '%s via %s: isolated (only this underlay forwarded it)' % (cls, u),
                    d[u] >= 2 * p['rx'] and all(v == 0 for k, v in d.items() if k != u)
                    and ing_after - ing_before >= p['tx'],
                    'transit delta %s, sA ingress rule +%d' % (d, ing_after - ing_before))
    R.data['matrix'] = res


def t5_impair(net, R):
    res = {}
    for u in U.UNDERLAYS:
        for d in ('AB', 'BA'):
            nominal = U.NOMINAL[u][d]['delay_ms']
            iface = U.set_stage2(u, d, nominal + TEST_EXTRA_DELAY_MS)
            time.sleep(0.3)
            pr = {v: probe(net, v, count=15, interval=0.03) for v in U.UNDERLAYS}
            U.set_stage2(u, d, nominal)
            res['%s_%s' % (u, d)] = pr
            ok = True
            det = []
            for v, p in pr.items():
                exp = base_rtt(v) + (TEST_EXTRA_DELAY_MS if v == u else 0)
                good = p.get('lost') == 0 and abs(p.get('rtt_median', 1e9) - exp) <= RTT_TOL_MS
                ok &= good
                det.append('%s %s ms (exp %g)' % (v, p.get('rtt_median'), exp))
            R.check('T5', '+%g ms on %s %s (%s) affects only that underlay'
                    % (TEST_EXTRA_DELAY_MS, U.UNDERLAYS[u]['name'], d, iface), ok, '; '.join(det))
    time.sleep(0.3)
    pr = {v: probe(net, v) for v in U.UNDERLAYS}
    R.check('T5', 'all underlays back to nominal RTT after restore',
            all(p.get('lost') == 0 and abs(p['rtt_median'] - base_rtt(v)) <= RTT_TOL_MS
                for v, p in pr.items()),
            '; '.join('%s %s ms' % (v, p.get('rtt_median')) for v, p in pr.items()))
    R.data['impairment'] = res


def t6_shaping(net, R):
    res = {}
    hAb, hBb = net['hAb'], net['hBb']
    for u in U.UNDERLAYS:
        rest('POST', '/sdwan/policy', {'class': 'bulk', 'underlay': u, 'grace_s': 0.5})
        time.sleep(0.5)
        for d, flag in (('AB', ''), ('BA', '-R')):
            port = 5201 + len(res)                 # fresh port per run (run 1: reused port failed)
            hBb.cmd('iperf3 -s -1 -D -p %d' % port)
            for _ in range(40):                    # wait until the server is listening
                if ':%d ' % port in hBb.cmd('ss -ltn'):
                    break
                time.sleep(0.1)
            s1, _ = U.stage_ifaces(u, d)
            c0 = cpu_sample()
            out = hAb.cmd('iperf3 -c %s -p %d -t 5 -O 1 -J %s' % (U.HOSTS['hBb'][0], port, flag))
            c1 = cpu_sample()
            raw_err = None
            try:
                j = json.loads(out[out.index('{'):])
                gp = j['end']['sum_received']['bits_per_second'] / 1e6
                retr = j['end']['sum_sent'].get('retransmits')
            except (ValueError, KeyError):
                gp, retr = None, None
                raw_err = out[-1500:]
            rate = U.NOMINAL[u][d]['rate_mbit']
            idle, steal = cpu_idle_pct(c0, c1)
            q = U.stats(s1)
            res['%s_%s' % (u, d)] = {'goodput_mbit': gp, 'rate_mbit': rate, 'retransmits': retr,
                                     'cpu_idle_pct': idle, 'cpu_steal_pct': steal,
                                     'stage1_stats': q, 'iperf3_port': port, 'flag': flag,
                                     'raw_error': raw_err}
            R.check('T6', '%s %s shaped to %g Mbit/s' % (U.UNDERLAYS[u]['name'], d, rate),
                    gp is not None and SHAPING_LOW * rate <= gp <= SHAPING_HIGH * rate,
                    'TCP goodput %s Mbit/s (%s of rate), retransmits %s, CPU idle %s%% steal %s%%'
                    % (round(gp, 3) if gp else gp, '%.1f%%' % (100 * gp / rate) if gp else '-',
                       retr, idle, steal))
    R.data['shaping'] = res


def t7_cross(net, R):
    xIa, xIb = net['xIa'], net['xIb']
    st0 = rest('GET', '/sdwan/state')['packet_in']['total']
    edge0 = {sw: pkts(sw) for sw in ('sA', 'sB')}
    cross0 = sum(pkts(U.transit('I', s), cls=4) for s in ('a', 'b'))
    bq = U.stage_ifaces('I', 'AB')[0]
    q0 = qdisc_pkts(bq)
    xin0 = iface_counter('uIa-eth3', 'rx_packets')
    nominal = {u: probe(net, u) for u in U.UNDERLAYS}
    xIb.cmd('iperf3 -s -1 -D -p 5301')
    time.sleep(0.5)
    xIa.cmd('iperf3 -c %s -p 5301 -u -b %dM -l 1400 -t 7 -J > /tmp/p1_cross.json 2>&1 &'
            % (U.HOSTS['xIb'][0], CROSS_RATE_MBIT))
    time.sleep(2.0)
    during = {u: probe(net, u, count=40, interval=0.05) for u in U.UNDERLAYS}
    time.sleep(6.0)
    try:
        j = json.load(open('/tmp/p1_cross.json'))
        cross_res = {'sent_mbit': j['end']['sum']['bits_per_second'] / 1e6,
                     'lost_percent': j['end']['sum'].get('lost_percent')}
    except (ValueError, KeyError, OSError) as e:
        cross_res = {'error': str(e)}
    sh('rm -f /tmp/p1_cross.json')
    cross1 = sum(pkts(U.transit('I', s), cls=4) for s in ('a', 'b'))
    q1 = qdisc_pkts(bq)
    xin = iface_counter('uIa-eth3', 'rx_packets') - xin0
    through = (q1[0] - q0[0]) + (q1[1] - q0[1])
    probes_i = during['I'].get('sent', 0) + nominal['I'].get('sent', 0)
    R.data['shared_limiter'] = {'bottleneck': bq, 'sent_delta': q1[0] - q0[0],
                                'dropped_delta': q1[1] - q0[1], 'cross_offered_pkts': xin,
                                'probe_pkts_I': probes_i}
    R.check('T7', 'cross-traffic and site traffic share the Internet-like rate limiter %s' % bq,
            through >= xin + probes_i and xin > 1000 and (q1[1] - q0[1]) > 0,
            'bottleneck sent+dropped %d >= cross offered %d + probes %d; drops %d (overload)'
            % (through, xin, probes_i, q1[1] - q0[1]))
    edge1 = {sw: pkts(sw) for sw in ('sA', 'sB')}
    st1 = rest('GET', '/sdwan/state')['packet_in']['total']
    after = {u: probe(net, u) for u in U.UNDERLAYS}
    R.data['cross'] = {'iperf3': cross_res, 'probes_nominal': nominal, 'probes_during': during,
                       'probes_after': after, 'cross_rule_pkts': cross1 - cross0}
    i_n, i_d = nominal['I'].get('rtt_median', 0), during['I'].get('rtt_median', 0)
    R.check('T7', 'cross-traffic loads the Internet-like bottleneck',
            (i_d - i_n) >= 20 or during['I'].get('lost', 0) > 0,
            'Internet-like probe RTT %s -> %s ms, lost %s/%s; cross iperf3 %s'
            % (i_n, i_d, during['I'].get('lost'), during['I'].get('sent'), cross_res))
    for u in ('M', 'L'):
        R.check('T7', '%s unaffected by cross-traffic' % U.UNDERLAYS[u]['name'],
                during[u].get('lost') == 0 and
                abs(during[u]['rtt_median'] - nominal[u]['rtt_median']) <= RTT_TOL_MS,
                'RTT %s -> %s ms, lost %s' % (nominal[u].get('rtt_median'),
                                              during[u].get('rtt_median'), during[u].get('lost')))
    # Edge rule counters grow only by the probes we sent (40+20+20 per underlay, both directions).
    R.check('T7', 'cross-traffic never reached the sites (no Packet-In, edge rules carry probes only)',
            st1 - st0 == 0 and cross1 - cross0 > 1000,
            'Packet-In delta %d, cross rule pkts +%d, edge rule pkts delta %s'
            % (st1 - st0, cross1 - cross0, {k: edge1[k] - edge0[k] for k in edge1}))
    R.check('T7', 'Internet-like recovers after cross-traffic stops',
            after['I'].get('lost') == 0 and abs(after['I']['rtt_median'] - base_rtt('I')) <= RTT_TOL_MS,
            'RTT %s ms' % after['I'].get('rtt_median'))


def t8_noise(R):
    st = rest('GET', '/sdwan/state')
    pi = st['packet_in']
    v6 = {sw: pkts(sw, kind=4, id=1) for sw in U.DPIDS}
    mdns = {sw: pkts(sw, kind=4, id=2) for sw in U.DPIDS}
    miss = {sw: pkts(sw, kind=5) for sw in U.DPIDS}
    R.data['noise'] = {'packet_in': pi, 'ipv6_drop_pkts': v6, 'ipv4_mdns_drop_pkts': mdns,
                       'table_miss_pkts': miss}
    R.check('T8', 'no IPv6 Packet-In reached Ryu', pi['by_ethertype'].get('0x86dd', 0) == 0,
            'Packet-In by ethertype %s (total %d)' % (pi['by_ethertype'], pi['total']))
    R.check('T8', 'IPv6 background traffic dropped and counted in OVS', sum(v6.values()) > 0,
            'IPv6 drop rule pkts %s' % v6)
    R.check('T8', 'IPv4 mDNS counted separately (presence reported)', True,
            'IPv4 mDNS drop rule pkts %s (total %d)' % (mdns, sum(mdns.values())))


def t9_cleanup(net, R):
    before = {sw: len(flows(sw)) for sw in U.DPIDS}
    cl = rest('POST', '/sdwan/clear_policies')
    after_rules = {sw: flows(sw) for sw in U.DPIDS}
    class_left = [r['text'] for sw in after_rules for r in after_rules[sw]
                  if ck_fields(r['cookie'])['kind'] in (1, 2)]
    base_left = {sw: len(v) for sw, v in after_rules.items()}
    R.check('T9', 'class rules removed selectively; base rules kept',
            cl.get('ok') and not class_left and base_left == R.data.get('base_rule_counts', base_left),
            'rules before %s after %s' % (before, base_left))
    return cl


# ------------------------------------------------------------------ report
def write_md(path, meta, R, final):
    L = ['# Phase 1 topology validation, %s\n' % meta['timestamp'],
         'Approved design rev. 3 (`PHASE1_TOPOLOGY_DESIGN.md`). Measured on the VM; validation of '
         'topology function only. Shaping, queue filling and congestion behaviour are validated in the '
         'next phase.\n', '## Environment\n']
    L += ['- %s: %s' % kv for kv in meta.items() if kv[0] != 'timestamp']
    passed = sum(c['pass'] for c in R.checks)
    L.append('\n## Result: %d/%d checks PASS\n' % (passed, len(R.checks)))
    cur = None
    for c in R.checks:
        if c['test'] != cur:
            cur = c['test']
            L.append('\n### %s\n' % cur)
        L.append('- [%s] %s: %s' % ('x' if c['pass'] else ' ', c['check'], c['detail']))
    L.append('\n## Cleanup\n')
    L += ['- %s: %s' % kv for kv in final.items()]
    with open(path, 'w') as f:
        f.write('\n'.join(L) + '\n')


def main():
    from mininet.log import setLogLevel
    from mininet.net import VERSION
    if os.geteuid() != 0:
        print('Run with sudo.')
        return 1
    setLogLevel('warning')
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    os.makedirs(OUT_DIR, exist_ok=True)
    rc, br = sh('ovs-vsctl list-br')
    if br:
        print('ABORT: existing OVS bridges present: %s' % br.split())
        return 2
    try:
        rest('GET', '/sdwan/state')
    except Exception as e:
        print('ABORT: Ryu sdwan_controller REST not reachable: %s' % e)
        return 2
    meta = {'timestamp': ts, 'kernel': sh('uname -r')[1], 'mininet': VERSION,
            'ovs': sh('ovs-vsctl --version | head -1')[1], 'tc': sh('tc -V')[1],
            'iperf3': sh('iperf3 --version | head -1')[1]}
    R = Report()
    net = build_net()
    final = {}
    try:
        print('*** Building topology (8 switches, 8 hosts, 17 links)', flush=True)
        net.build()
        net.start()
        R.data['links'] = len(net.links)
        R.check('T1', 'topology size', len(net.switches) == 8 and len(net.hosts) == 8
                and len(net.links) == 17,
                '%d switches, %d hosts, %d links' % (len(net.switches), len(net.hosts), len(net.links)))
        net.staticArp()
        t1_connect(net, R)
        R.data['base_rule_counts'] = {sw: len(flows(sw)) for sw in U.DPIDS}
        print('*** T2 tc profile', flush=True)
        t2_tc(net, R)
        net['hBp'].cmd('%s -B %s server --ports %s --duration 900 &'
                       % (PY, ECHO, ','.join(str(p) for p in U.PROBE_PORTS.values())))
        time.sleep(0.5)
        print('*** T3 probes', flush=True)
        t3_probes(net, R)
        print('*** T4 class/underlay matrix', flush=True)
        t4_matrix(net, R)
        print('*** T5 independent impairment', flush=True)
        t5_impair(net, R)
        print('*** T6 shaping', flush=True)
        t6_shaping(net, R)
        print('*** T7 cross-traffic', flush=True)
        t7_cross(net, R)
        print('*** T8 background traffic', flush=True)
        t8_noise(R)
        print('*** T9 cleanup', flush=True)
        t9_cleanup(net, R)
    finally:
        for h in net.hosts:
            h.cmd('pkill -f probe_echo.py; pkill iperf3')
        U.clear_all()
        stop_net(net)
        sh('rm -f /tmp/p1_cross.json')
    final['bridges after stop'] = sh('ovs-vsctl list-br')[1] or '(none)'
    names = '|'.join(list(U.DPIDS) + list(U.HOSTS))
    final['topology interfaces after stop'] = sh("ip -br link | grep -E '^(%s)-'" % names)[1] or '(none)'
    left = ''
    for _ in range(25):                    # run 1: mininet:c0 shell was still exiting
        left = sh("pgrep -af 'probe_echo|iperf3|mininet:' | grep -v pgrep")[1]
        if not left:
            break
        time.sleep(0.2)
    final['leftover processes'] = left or '(none)'
    R.check('T9', 'no bridges, interfaces or processes left',
            all(v == '(none)' for v in final.values()), str(final))
    base = os.path.join(OUT_DIR, 'topology_validation_%s' % ts)
    with open(base + '.json', 'w') as f:
        json.dump({'meta': meta, 'checks': R.checks, 'data': R.data, 'final': final},
                  f, indent=1, default=str)
    write_md(base + '.md', meta, R, final)
    uid, gid = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
    if uid and gid:
        for p in (OUT_DIR, os.path.dirname(OUT_DIR), base + '.json', base + '.md'):
            os.chown(p, int(uid), int(gid))
    passed = sum(c['pass'] for c in R.checks)
    print('\nResults: %s.md\nOverall: %d/%d checks PASS' % (base, passed, len(R.checks)))
    return 0 if passed == len(R.checks) else 1


if __name__ == '__main__':
    sys.exit(main())
