#!/usr/bin/python3
"""HISTORICAL COPY (P0/P1), kept as evidence for results/phase2/raw_20261114_233211.jsonl.
NOTE: the measurement-window fix (counters read at the load window, cross covering the bulk
window) was applied after that run, so this copy differs from the exact code that produced it
in run_case() counter timing only. Do not use for new runs; use validation/phase2_shaping.py.

Phase 2: shaping, queue and congestion validation on the real Mininet/OVS topology.

Measurement only: it writes raw per-case records. Analysis is done by
validation/phase2_analyze.py (no root needed).

Prerequisite: controller/sdwan_controller.py running in Ryu (127.0.0.1:6653, REST :8080).
Run (root, about 15 minutes):
  sudo /usr/bin/python3 -B /home/yazdan/Downloads/mpls/validation/phase2_shaping.py

Placements:
  P0  APPROVED (design rev. 3 §5.2): bottleneck HTB+bfifo first, netem second in each direction.
  P1  DIAGNOSTIC ONLY (not approved): the same qdiscs with the two stages swapped
      (netem first, then HTB+bfifo), on the same interfaces with the same parameter values.
      It tests whether socket back-pressure keeps the P0 bottleneck queue from filling.
      P1 results are evidence for a proposal, not a change to the approved profile.

Tests:
  A/B  per underlay and direction: TCP 1 flow (3 trials), TCP 4 flows, UDP at 1.5x the rate
       (2 trials). Measures goodput, bottleneck delivered rate, drops, backlog over time,
       probe RTT under load and after recovery.
  C    Internet-like congestion: bulk TCP A->B on the Internet-like underlay plus UDP
       cross-traffic at 0/5/10/15/20/25 Mbit/s. Probes on all three underlays.
  D    Delay/loss vs load: UDP A->B at 0.5/0.9/1.2x the rate on each underlay.

Output: results/phase2/raw_<ts>.jsonl (one JSON object per case) and meta_<ts>.json.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'topology'))
import underlays as U  # noqa: E402
from sdwan_topo import build_net, stop_net  # noqa: E402

OUT_DIR = os.path.join(ROOT, 'results', 'phase2')
ECHO = os.path.join(ROOT, 'topology', 'probe_echo.py')
REST = 'http://127.0.0.1:8080'
PY = sys.executable

LOAD_S = 6              # traffic duration per case
OMIT_S = 1              # iperf3 warm-up excluded from goodput
PROBE_INTERVAL = 0.02   # 50 probes/s during load
SAMPLE_S = 0.1          # bottleneck qdisc sampling period
CROSS_LEVELS = [0, 5, 10, 15, 20, 25]
SWEEP_FACTORS = [0.5, 0.9, 1.2]
_port = [5400]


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


# ------------------------------------------------------------------ placements
def bottleneck_iface(u, d, placement):
    s1, s2 = U.stage_ifaces(u, d)
    return s1 if placement == 'P0' else s2


def apply_placement(placement):
    U.clear_all()
    applied = []
    for u in U.UNDERLAYS:
        for d in ('AB', 'BA'):
            p = U.NOMINAL[u][d]
            s1, s2 = U.stage_ifaces(u, d)
            htb_if, netem_if = (s1, s2) if placement == 'P0' else (s2, s1)
            for c in U.stage1_cmds(htb_if, p['rate_mbit'], p['buffer_bytes']) + \
                    [U.stage2_cmd(netem_if, p['delay_ms'])]:
                rc, out = sh(c)
                applied.append(c)
                if rc:
                    raise RuntimeError('%s -> %s' % (c, out))
    return applied


# ------------------------------------------------------------------ measurement helpers
_UNIT = {'b': 1, 'Kb': 1024, 'Mb': 1024 * 1024}


def _size(txt):
    m = re.match(r'([\d.]+)(b|Kb|Mb)', txt)
    return int(float(m.group(1)) * _UNIT[m.group(2)]) if m else None


def bfifo_stats(iface):
    out = sh('tc -s qdisc show dev %s' % iface)[1]
    i = out.find('qdisc bfifo')
    if i < 0:
        return None
    blk = out[i:]
    m = re.search(r'Sent (\d+) bytes (\d+) pkt \(dropped (\d+), overlimits (\d+)', blk)
    b = re.search(r'backlog (\S+) (\d+)p', blk)
    return {'sent_bytes': int(m.group(1)), 'sent_pkts': int(m.group(2)),
            'dropped': int(m.group(3)), 'backlog_bytes': _size(b.group(1)),
            'backlog_pkts': int(b.group(2))}


class Sampler(threading.Thread):
    def __init__(self, iface):
        super(Sampler, self).__init__(daemon=True)
        self.iface, self.samples, self._halt = iface, [], threading.Event()

    def run(self):
        t0 = time.time()
        while not self._halt.is_set():
            st = bfifo_stats(self.iface)
            if st:
                self.samples.append((round(time.time() - t0, 3), st['backlog_bytes'],
                                     st['backlog_pkts'], st['dropped']))
            time.sleep(SAMPLE_S)

    def stop(self):
        self._halt.set()
        self.join(timeout=2)


def iface_rx(iface):
    with open('/sys/class/net/%s/statistics/rx_packets' % iface) as f:
        return int(f.read())


def cpu():
    with open('/proc/stat') as f:
        return [int(x) for x in f.readline().split()[1:9]]


def cpu_pct(a, b):
    d = [y - x for x, y in zip(a, b)]
    t = max(1, sum(d))
    return round(100.0 * (d[3] + d[4]) / t, 1), round(100.0 * d[7] / t, 1)


def probe_cmd(u, count, raw=True):
    return [PY, '-B', ECHO, 'client', '--dst', U.HOSTS['hBp'][0], '--port',
            str(U.PROBE_PORTS[u]), '--count', str(count), '--interval', str(PROBE_INTERVAL),
            '--timeout', '2'] + (['--raw'] if raw else [])


def probe_now(net, u, count=50):
    out = net['hAp'].cmd(' '.join(probe_cmd(u, count, raw=False)))
    try:
        return json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {'error': out[-300:]}


def iperf_server(host):
    _port[0] += 1
    port = _port[0]
    host.cmd('iperf3 -s -1 -D -p %d' % port)
    for _ in range(50):
        if ':%d ' % port in host.cmd('ss -ltnu'):
            break
        time.sleep(0.1)
    return port


def parse_iperf(out):
    try:
        j = json.loads(out[out.index('{'):])
    except ValueError:
        return {'error': out[-800:]}
    e = j.get('end', {})
    r = {'error': j.get('error')}
    if 'sum_received' in e:          # TCP
        r.update(goodput_mbit=e['sum_received']['bits_per_second'] / 1e6,
                 sender_mbit=e['sum_sent']['bits_per_second'] / 1e6,
                 retransmits=e['sum_sent'].get('retransmits'))
    if 'sum' in e:                   # UDP
        s = e['sum']
        r.update(udp_mbit=s.get('bits_per_second', 0) / 1e6, udp_lost_pct=s.get('lost_percent'),
                 udp_packets=s.get('packets'), udp_lost=s.get('lost_packets'),
                 udp_jitter_ms=s.get('jitter_ms'))
    return r


# ------------------------------------------------------------------ one case
def run_case(net, rec, out_f, *, test, placement, u, d, load, trial, rate_mbit=None,
             cross_mbit=0, probe_all=False):
    """Load u/d with `load` ('tcp1','tcp4','udp'); sample the bottleneck; probe RTT."""
    src, dst, rev = (net['hAb'], net['hBb'], '') if d == 'AB' else (net['hAb'], net['hBb'], '-R')
    bif = bottleneck_iface(u, d, placement)
    sender_port_if = 'sA-eth2' if d == 'AB' else 'sB-eth2'      # switch side of the sending host
    case = {'test': test, 'placement': placement, 'underlay': u, 'direction': d, 'load': load,
            'trial': trial, 'rate_mbit_configured': U.NOMINAL[u][d]['rate_mbit'],
            'buffer_bytes': U.NOMINAL[u][d]['buffer_bytes'],
            'expected_max_queue_delay_ms': U.NOMINAL[u][d]['buffer_bytes'] * 8.0 /
            (U.NOMINAL[u][d]['rate_mbit'] * 1e6) * 1000.0,
            'base_rtt_ms': sum(U.NOMINAL[u][x]['delay_ms'] for x in ('AB', 'BA')),
            'bottleneck_iface': bif, 'offered_udp_mbit': rate_mbit, 'cross_mbit': cross_mbit}
    pu = list(U.UNDERLAYS) if probe_all else [u]
    case['probe_before'] = {v: probe_now(net, v) for v in pu}
    port = iperf_server(dst)
    xport = iperf_server(net['xIb']) if cross_mbit else None
    pi0 = rest('GET', '/sdwan/state')['packet_in']['total']
    samp = Sampler(bif)
    samp.start()
    count = int((LOAD_S + 1.5) / PROBE_INTERVAL)
    probes = {v: net['hAp'].popen(probe_cmd(v, count), stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, universal_newlines=True) for v in pu}
    xproc = None
    if cross_mbit:
        xproc = net['xIa'].popen(['iperf3', '-c', U.HOSTS['xIb'][0], '-p', str(xport), '-u',
                                  '-b', '%dM' % cross_mbit, '-l', '1400', '-t', str(LOAD_S + OMIT_S + 2),
                                  '-J'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 universal_newlines=True)
    time.sleep(0.5)
    # Counters start exactly at the load window (fixes window mismatch of run 20261114_233211).
    q0, rx0, c0 = bfifo_stats(bif), iface_rx(sender_port_if), cpu()
    xrx0 = iface_rx('uIa-eth3') if cross_mbit else None
    t_load = time.time()
    if load.startswith('tcp'):
        par = '-P 4' if load == 'tcp4' else ''
        out = src.cmd('iperf3 -c %s -p %d -t %d -O %d -J %s %s'
                      % (U.HOSTS['hBb'][0], port, LOAD_S, OMIT_S, par, rev))
    elif load == 'udp':
        out = src.cmd('iperf3 -c %s -p %d -u -b %gM -l 1400 -t %d -J %s'
                      % (U.HOSTS['hBb'][0], port, rate_mbit, LOAD_S, rev))
    else:   # 'none': probes / cross only
        time.sleep(LOAD_S)
        out = '{}'
    t_end = time.time()
    samp.stop()
    q1, rx1, c1 = bfifo_stats(bif), iface_rx(sender_port_if), cpu()
    case['iperf3'] = parse_iperf(out)
    case['probe_load'] = {}
    for v, p in probes.items():
        o = p.communicate(timeout=30)[0]
        try:
            case['probe_load'][v] = json.loads(o.strip().splitlines()[-1])
        except (ValueError, IndexError):
            case['probe_load'][v] = {'error': o[-300:]}
    if xproc:
        case['cross_iperf3'] = parse_iperf(xproc.communicate(timeout=30)[0])
        case['cross_sender_rx_pkts'] = iface_rx('uIa-eth3') - xrx0
    case['packet_in_delta'] = rest('GET', '/sdwan/state')['packet_in']['total'] - pi0
    dur = t_end - t_load
    case['load_duration_s'] = round(dur, 3)
    case['cpu_idle_pct'], case['cpu_steal_pct'] = cpu_pct(c0, c1)
    case['bottleneck'] = {
        'delivered_mbit': (q1['sent_bytes'] - q0['sent_bytes']) * 8 / dur / 1e6,
        'delivered_pkts': q1['sent_pkts'] - q0['sent_pkts'],
        'dropped_pkts': q1['dropped'] - q0['dropped'],
        'sender_host_tx_pkts': rx1 - rx0,
        'samples': samp.samples}
    time.sleep(1.5)
    case['probe_after'] = {v: probe_now(net, v) for v in pu}
    out_f.write(json.dumps(case) + '\n')
    out_f.flush()
    rec.append(case)
    b, ip = case['bottleneck'], case['iperf3']
    mx = max((s[1] for s in b['samples']), default=0)
    print('  %-4s %s %s %-2s %-5s t%d: goodput %s udp %s | delivered %.2f Mbit/s drops %d '
          'max backlog %d B | probe %s ms | idle %s%%'
          % (test, placement, u, d, load, trial,
             '%.2f' % ip['goodput_mbit'] if ip.get('goodput_mbit') else '-',
             '%.2f' % ip['udp_mbit'] if ip.get('udp_mbit') else '-',
             b['delivered_mbit'], b['dropped_pkts'], mx,
             case['probe_load'].get(u, {}).get('rtt_median'), case['cpu_idle_pct']), flush=True)
    return case


def set_bulk(u):
    rest('POST', '/sdwan/policy', {'class': 'bulk', 'underlay': u, 'grace_s': 0.5})
    time.sleep(1.0)


# ------------------------------------------------------------------ main
def main():
    from mininet.log import setLogLevel
    from mininet.net import VERSION
    if os.geteuid() != 0:
        print('Run with sudo.')
        return 1
    setLogLevel('warning')
    if sh('ovs-vsctl list-br')[1]:
        print('ABORT: OVS bridges already exist')
        return 2
    try:
        rest('GET', '/sdwan/state')
    except Exception as e:
        print('ABORT: Ryu sdwan_controller REST not reachable: %s' % e)
        return 2
    os.makedirs(OUT_DIR, exist_ok=True)
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    raw_path = os.path.join(OUT_DIR, 'raw_%s.jsonl' % ts)
    meta = {'timestamp': ts, 'kernel': sh('uname -r')[1], 'mininet': VERSION,
            'ovs': sh('ovs-vsctl --version | head -1')[1], 'iperf3': sh('iperf3 --version | head -1')[1],
            'sysctl': {k: sh('sysctl -n %s' % k)[1] for k in (
                'net.ipv4.tcp_limit_output_bytes', 'net.core.wmem_default', 'net.core.wmem_max',
                'net.ipv4.tcp_wmem', 'net.ipv4.tcp_congestion_control', 'net.core.default_qdisc')},
            'nominal_profile': U.NOMINAL, 'load_s': LOAD_S, 'omit_s': OMIT_S,
            'probe_interval_s': PROBE_INTERVAL, 'sample_s': SAMPLE_S,
            'cross_levels_mbit': CROSS_LEVELS, 'sweep_factors': SWEEP_FACTORS}
    rec = []
    net = build_net()
    status = 'incomplete'
    try:
        net.build()
        net.start()
        if not net.waitConnected(timeout=20):
            raise RuntimeError('switches did not connect')
        net.staticArp()
        time.sleep(1.0)
        net['hBp'].cmd('%s -B %s server --ports %s --duration 3600 &'
                       % (PY, ECHO, ','.join(str(p) for p in U.PROBE_PORTS.values())))
        rest('POST', '/sdwan/policy', {'class': 'voip', 'underlay': 'M'})
        with open(raw_path, 'w') as f:
            for placement in ('P0', 'P1'):
                meta['tc_%s' % placement] = apply_placement(placement)
                print('*** Placement %s' % placement, flush=True)
                # A/B: bandwidth and queue behaviour per underlay and direction
                for u in U.UNDERLAYS:
                    set_bulk(u)
                    for d in ('AB', 'BA'):
                        r = U.NOMINAL[u][d]['rate_mbit']
                        loads = ([('tcp1', 3), ('tcp4', 1), ('udp', 2)] if placement == 'P0'
                                 else [('tcp1', 2), ('udp', 2)])
                        for load, trials in loads:
                            for t in range(1, trials + 1):
                                run_case(net, rec, f, test='AB', placement=placement, u=u, d=d,
                                         load=load, trial=t,
                                         rate_mbit=1.5 * r if load == 'udp' else None)
                # C: Internet-like congestion with cross-traffic
                set_bulk('I')
                for t in range(1, (2 if placement == 'P0' else 1) + 1):
                    for x in CROSS_LEVELS:
                        run_case(net, rec, f, test='C', placement=placement, u='I', d='AB',
                                 load='tcp1', trial=t, cross_mbit=x, probe_all=True)
                # D: delay and loss vs offered UDP load (A->B)
                for u in U.UNDERLAYS:
                    set_bulk(u)
                    for fac in SWEEP_FACTORS:
                        run_case(net, rec, f, test='D', placement=placement, u=u, d='AB',
                                 load='udp', trial=1, rate_mbit=fac * U.NOMINAL[u]['AB']['rate_mbit'])
        status = 'complete'
    finally:
        meta['status'] = status
        meta['cases'] = len(rec)
        for h in net.hosts:
            h.cmd('pkill -f probe_echo.py; pkill iperf3')
        U.clear_all()
        stop_net(net)
        left = ''
        for _ in range(25):
            left = sh("pgrep -af 'probe_echo|iperf3|mininet:' | grep -v pgrep")[1]
            if not left:
                break
            time.sleep(0.2)
        meta['cleanup'] = {'bridges': sh('ovs-vsctl list-br')[1] or '(none)',
                           'processes': left or '(none)'}
        mp = os.path.join(OUT_DIR, 'meta_%s.json' % ts)
        with open(mp, 'w') as f:
            json.dump(meta, f, indent=1)
        uid, gid = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
        if uid and gid:
            for p in (OUT_DIR, raw_path, mp):
                if os.path.exists(p):
                    os.chown(p, int(uid), int(gid))
        print('\nStatus: %s, %d cases\nRaw: %s\nMeta: %s\nCleanup: %s'
              % (status, len(rec), raw_path, mp, meta['cleanup']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
