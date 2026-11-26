#!/usr/bin/python3
"""Phase 0 feasibility test: migrating a live flow between two parallel paths.

Feasibility code only (Phase 0). Not telemetry, ML, or the final topology.

Prerequisite: phase0/path_migration_app.py running in Ryu (no root needed):
  /home/yazdan/.local/bin/ryu-manager --ofp-tcp-listen-port 6653 --wsapi-port 8080 \
      /home/yazdan/Downloads/mpls/phase0/path_migration_app.py
Then (root):
  sudo /usr/bin/python3 -B /home/yazdan/Downloads/mpls/phase0/migration_test.py

Per scenario (equal paths; path 1 slowed by 10 ms each way):
  - flows F1 (h1->h2, test flow) and F2 (h3->h4, unrelated) start on path 1
  - both carry a 500 pkt/s sequence-numbered UDP stream for 14 s
  - t=3.0  F1 path 1 -> 2  make-before-break
  - t=7.0  F1 path 2 -> 1  make-before-break   (recovery / return)
  - t=10.5 F1 path 1 -> 2  break-before-make with a 100 ms gap (negative control:
           proves the measurement detects an interruption when there is one)
  - steady windows between events check, from interface counters, which path
    carries which flow
At the end: selective cleanup by cookie (the table-miss rule must survive),
netem removed, Mininet stopped, leftover state checked.

Outputs: phase0/logs/migration_<ts>.md and .json (small). Raw per-packet CSVs
are kept in a temp directory only during analysis and then deleted.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
LOG_DIR = os.path.join(SCRIPT_DIR, 'logs')
STREAM_TOOL = os.path.join(SCRIPT_DIR, 'udp_seq_stream.py')

REST = 'http://127.0.0.1:8080'
CONTROLLER = ('127.0.0.1', 6653)

RATE_PPS = 500
STREAM_S = 14.0
NOMINAL_MS = 1000.0 / RATE_PPS
EVENT_WINDOW_BEFORE_S = 0.2
EVENT_WINDOW_AFTER_S = 0.5
POST_SETUP_SETTLE_S = 1.0

EVENTS = [  # (time after stream start, flow, to_path, mode, params)
    (3.0, 1, 2, 'mbb', {'grace_s': 0.5}),
    (7.0, 1, 1, 'mbb', {'grace_s': 0.5}),
    (10.5, 1, 2, 'bbm', {'bbm_gap_s': 0.1}),
]
WINDOWS = [  # (name, start, end, expected path of F1, expected path of F2)
    ('A_initial', 1.0, 2.8, 1, 1),
    ('B_after_mbb_to_p2', 4.5, 6.5, 2, 1),
    ('C_after_mbb_back_to_p1', 8.5, 10.2, 1, 1),
    ('D_after_bbm_to_p2', 12.0, 13.5, 2, 1),
]
SCENARIOS = [
    {'name': 'equal_paths', 'path1_delay_ms': 0},
    {'name': 'path1_slower_10ms', 'path1_delay_ms': 10},
]
PATH_IFACES = {1: ('s1-eth2', 's2-eth2'), 2: ('s1-eth3', 's2-eth3')}
COOKIES = {'table_miss': 0xB000, 'F1P1': 0xB011, 'F1P2': 0xB012,
           'F2P1': 0xB021, 'F2P2': 0xB022}


# --------------------------------------------------------------------- utils
def sh(cmd):
    p = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    return p.returncode, p.stdout.strip()


def rest(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(REST + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError('REST %s %s -> %s %s' % (method, path, e.code, e.read().decode()))


def tx_packets(iface):
    with open('/sys/class/net/%s/statistics/tx_packets' % iface) as f:
        return int(f.read())


def dump_flows(sw):
    out = sh('ovs-ofctl -O OpenFlow13 dump-flows %s' % sw)[1]
    rules = []
    for line in out.splitlines():
        m = re.search(r'cookie=(0x[0-9a-f]+), duration=([\d.]+)s.*n_packets=(\d+)'
                      r'.*priority=(\d+)', line)
        if m:
            rules.append({'cookie': int(m.group(1), 16), 'duration': float(m.group(2)),
                          'n_packets': int(m.group(3)), 'priority': int(m.group(4)),
                          'text': line.strip()})
    return rules


def flows_snapshot():
    return {sw: dump_flows(sw) for sw in ('s1', 's2')}


def cookie_rules(snap, cookie):
    return [r for sw in snap for r in snap[sw] if r['cookie'] == cookie]


def set_netem(delay_ms):
    for iface in PATH_IFACES[1]:
        sh('tc qdisc del dev %s root' % iface)
        if delay_ms:
            rc, out = sh('tc qdisc add dev %s root netem delay %dms' % (iface, delay_ms))
            if rc:
                raise RuntimeError('tc: %s' % out)


# ------------------------------------------------------------------ analysis
def load_stream(csv_path, sent_info):
    rows = []
    with open(csv_path) as f:
        for line in f:
            s, a, b = line.split(',')
            rows.append((int(s), int(a) / 1e9, int(b) / 1e9))
    return rows, sent_info


def analyse_window(rows, sent_info, ws, we):
    """Loss, reordering and the largest arrival gap for packets in [ws, we]."""
    # Reordering and gaps are counted for packets received inside the window;
    # the sequence high-water mark includes everything received before it.
    reordered = 0
    max_depth = 0
    seen_max = -1
    prev_recv = None
    max_gap = 0.0
    gap_at = None
    for seq, sent_t, recv_t in rows:
        in_win = ws <= recv_t <= we
        if in_win:
            if seq < seen_max:
                reordered += 1
                max_depth = max(max_depth, seen_max - seq)
            if prev_recv is not None:
                g = recv_t - prev_recv
                if g > max_gap:
                    max_gap, gap_at = g, recv_t
        seen_max = max(seen_max, seq)
        prev_recv = recv_t
    # Loss among packets *sent* inside the window (expected send time).
    received = {seq for seq, _, _ in rows}
    t0, rate = sent_info['t_start'], sent_info['rate']
    first = max(0, int((ws - t0) * rate))
    last = min(sent_info['sent'] - 1, int((we - t0) * rate))
    lost = [s for s in range(first, last + 1) if s not in received]
    return {'window_s': [round(ws, 4), round(we, 4)],
            'lost': len(lost), 'lost_seq_range': [lost[0], lost[-1]] if lost else None,
            'reordered': reordered, 'max_reorder_depth': max_depth,
            'max_gap_ms': round(max_gap * 1000, 3),
            'interruption_ms': round(max(0.0, max_gap * 1000 - NOMINAL_MS), 3),
            'max_gap_at': gap_at}


def analyse_stream(rows, sent_info, events_abs, quiet):
    seqs = [r[0] for r in rows]
    uniq = set(seqs)
    seen_max, reordered = -1, 0
    reorder_events = []   # where reordering happened (time relative to stream start)
    for s, sent_t, recv_t in rows:
        if s < seen_max:
            reordered += 1
            if len(reorder_events) < 50:
                reorder_events.append({'seq': s, 'depth': seen_max - s,
                                       't_recv_rel_s': round(recv_t - sent_info['t_start'], 4)})
        seen_max = max(seen_max, s)
    res = {'sent': sent_info['sent'], 'received': len(seqs), 'unique': len(uniq),
           'duplicates': len(seqs) - len(uniq), 'lost': sent_info['sent'] - len(uniq),
           'reordered_total': reordered, 'reorder_events': reorder_events,
           'quiet_window': analyse_window(rows, sent_info, *quiet),
           'events': []}
    for ev in events_abs:
        ws = ev['t_start'] - EVENT_WINDOW_BEFORE_S
        we = ev['t_end'] + EVENT_WINDOW_AFTER_S
        res['events'].append(dict(analyse_window(rows, sent_info, ws, we),
                                  label=ev['label']))
    return res


# ---------------------------------------------------------------------- run
def run_scenario(net, sc, tmp, report):
    h = {n: net[n] for n in ('h1', 'h2', 'h3', 'h4')}
    out = {'name': sc['name'], 'path1_delay_ms': sc['path1_delay_ms'], 'checks': []}

    def check(name, ok, detail):
        out['checks'].append({'check': name, 'pass': bool(ok), 'detail': detail})
        print('    [%s] %s: %s' % ('PASS' if ok else 'FAIL', name, detail))

    rest('POST', '/phase0/cleanup')
    set_netem(sc['path1_delay_ms'])
    out['qdisc'] = {i: sh('tc qdisc show dev %s' % i)[1]
                    for p in PATH_IFACES.values() for i in p}
    out['setup'] = rest('POST', '/phase0/setup')
    # Diagnostic: OVS acknowledges barriers before its kernel datapath flow
    # cache (megaflows) is revalidated. Record what the datapath holds right
    # after setup, then let it settle before testing connectivity.
    out['dp_flows_right_after_setup'] = sh('ovs-appctl dpctl/dump-flows')[1]
    out['dp_ports'] = sh('ovs-appctl dpif/show')[1]
    time.sleep(POST_SETUP_SETTLE_S)
    out['dp_flows_after_settle'] = sh('ovs-appctl dpctl/dump-flows')[1]

    # 1. Traffic over path 1 (connectivity before streaming).
    out['ping_output'] = {}
    for a, b in (('h1', 'h2'), ('h3', 'h4')):
        r = h[a].cmd('ping -n -c 3 -i 0.2 %s' % h[b].IP())
        out['ping_output']['%s->%s' % (a, b)] = r
        m = re.search(r'(\d+) received', r)
        check('ping %s->%s on path 1' % (a, b), m and m.group(1) == '3',
              (m.group(0) if m else 'no output'))
    snap0 = flows_snapshot()
    out['flows_initial'] = snap0
    check('initial rules: F1 and F2 on path 1 only (4 rules each)',
          len(cookie_rules(snap0, COOKIES['F1P1'])) == 4
          and len(cookie_rules(snap0, COOKIES['F2P1'])) == 4
          and not cookie_rules(snap0, COOKIES['F1P2']),
          'F1P1=%d F2P1=%d F1P2=%d' % (len(cookie_rules(snap0, COOKIES['F1P1'])),
                                       len(cookie_rules(snap0, COOKIES['F2P1'])),
                                       len(cookie_rules(snap0, COOKIES['F1P2']))))

    # 2. Start the two streams.
    files = {}
    procs = []
    for fid, (src, dst, port) in {1: ('h1', 'h2', 5001), 2: ('h3', 'h4', 5002)}.items():
        files[fid] = (os.path.join(tmp, '%s_f%d_recv.csv' % (sc['name'], fid)),
                      os.path.join(tmp, '%s_f%d_sent.json' % (sc['name'], fid)))
        procs.append(h[dst].popen([sys.executable, '-B', STREAM_TOOL, 'recv', '--port', str(port),
                                   '--duration', str(STREAM_S + 3), '--out', files[fid][0]]))
    time.sleep(0.5)
    for fid, (src, dst, port) in {1: ('h1', 'h2', 5001), 2: ('h3', 'h4', 5002)}.items():
        procs.append(h[src].popen([sys.executable, '-B', STREAM_TOOL, 'send', '--dst', h[dst].IP(),
                                   '--port', str(port), '--rate', str(RATE_PPS),
                                   '--duration', str(STREAM_S), '--out', files[fid][1]]))
    t0 = time.time()

    # 3-5. Scheduled events and steady-window path verification.
    plan = []
    for name, ws, we, p1, p2 in WINDOWS:
        plan.append((ws, 'win_start', name))
        plan.append((we, 'win_end', (name, ws, we, p1, p2)))
    for e in EVENTS:
        plan.append((e[0], 'event', e))
    plan.sort(key=lambda x: x[0])
    win_state, events_abs, windows = {}, [], []
    f2_durations = [(time.time(), cookie_rules(snap0, COOKIES['F2P1']))]
    for t_rel, kind, arg in plan:
        delay = t0 + t_rel - time.time()
        if delay > 0:
            time.sleep(delay)
        if kind == 'win_start':
            win_state[arg] = ({i: tx_packets(i) for p in PATH_IFACES.values() for i in p},
                              time.time(), flows_snapshot())
        elif kind == 'win_end':
            name, ws, we, p1, p2 = arg
            c0, ta, s0 = win_state[name]
            c1 = {i: tx_packets(i) for p in PATH_IFACES.values() for i in p}
            tb = time.time()
            s1 = flows_snapshot()
            d = {i: c1[i] - c0[i] for i in c1}
            dur = tb - ta
            exp_on = {1: 0, 2: 0}
            exp_on[p1] += RATE_PPS * dur
            exp_on[p2] += RATE_PPS * dur
            w = {'name': name, 'duration_s': round(dur, 3), 'tx_delta': d,
                 'expected_s1_to_s2_pkts_per_path': {k: round(v) for k, v in exp_on.items()},
                 'f1_expected_path': p1}
            for path, (s1_if, _) in PATH_IFACES.items():
                exp = exp_on[path]
                got = d[s1_if]
                ok = (abs(got - exp) <= 0.05 * exp + 10) if exp else got <= 10
                check('%s: %s carries %s' % (name, s1_if,
                      '~%d pkts' % exp if exp else 'no stream traffic'), ok,
                      'tx delta %d (expected %d)' % (got, exp))
            # Rule counters: F1's active cookie must be the one growing.
            f1_cookie = COOKIES['F1P%d' % p1]
            grow = sum(r['n_packets'] for r in cookie_rules(s1, f1_cookie)) - \
                sum(r['n_packets'] for r in cookie_rules(s0, f1_cookie))
            w['f1_active_cookie'] = hex(f1_cookie)
            w['f1_active_cookie_pkts_delta'] = grow
            check('%s: F1 rules with cookie %s match the stream' % (name, hex(f1_cookie)),
                  grow >= 0.9 * RATE_PPS * dur, '+%d packets' % grow)
            f2_durations.append((tb, cookie_rules(s1, COOKIES['F2P1'])))
            windows.append(w)
        elif kind == 'event':
            t_rel_e, fid, to, mode, params = arg
            body = dict(params, to=to, mode=mode)
            tl = rest('POST', '/phase0/migrate/%d' % fid, body)
            tl['label'] = '%s F%d p%d->p%d' % (mode, fid, tl['from'], to)
            snap = flows_snapshot()
            new_c, old_c = COOKIES['F%dP%d' % (fid, to)], COOKIES['F%dP%d' % (fid, tl['from'])]
            check('%s: barriers acknowledged, no OpenFlow errors' % tl['label'],
                  tl.get('barriers_ok') and not tl.get('ofp_errors'),
                  'duration %.1f ms, errors %d' % (tl['duration_ms'], len(tl.get('ofp_errors', []))))
            check('%s: new cookie %s has 4 rules, old cookie %s removed'
                  % (tl['label'], hex(new_c), hex(old_c)),
                  len(cookie_rules(snap, new_c)) == 4 and not cookie_rules(snap, old_c),
                  'new=%d old=%d' % (len(cookie_rules(snap, new_c)), len(cookie_rules(snap, old_c))))
            tl['flows_after'] = snap
            events_abs.append(tl)
            f2_durations.append((time.time(), cookie_rules(snap, COOKIES['F2P1'])))

    for p in procs:
        p.wait(timeout=STREAM_S + 10)

    # 6. Unrelated flow untouched: same 4 rules, durations keep growing, never reset.
    ok = True
    detail = []
    prev = None
    for ts, rules in f2_durations:
        # A reinstalled rule would restart at duration ~0, so the youngest
        # F2 rule must keep getting older from one snapshot to the next.
        youngest = min((r['duration'] for r in rules), default=-1.0)
        if len(rules) != 4 or (prev is not None and youngest < prev):
            ok = False
        prev = youngest
        detail.append('%d rules, youngest %.1fs' % (len(rules), youngest))
    check('F2 rules never reinstalled (4 rules, durations monotonic)', ok, '; '.join(detail[-3:]))

    # Stream analysis.
    out['events'] = [{k: v for k, v in e.items() if k != 'flows_after'} for e in events_abs]
    out['windows'] = windows
    out['streams'] = {}
    for fid in (1, 2):
        with open(files[fid][1]) as f:
            sent_info = json.load(f)
        rows, _ = load_stream(files[fid][0], sent_info)
        quiet = (t0 + WINDOWS[0][1], t0 + WINDOWS[0][2])
        out['streams'][fid] = analyse_stream(rows, sent_info, events_abs, quiet)
    f1, f2 = out['streams'][1], out['streams'][2]
    for ev, mbb_like in zip(f1['events'], [e[3] == 'mbb' for e in EVENTS]):
        if mbb_like:
            check('F1 %s: zero loss' % ev['label'], ev['lost'] == 0, '%d lost' % ev['lost'])
        else:
            check('F1 %s (control): interruption detected' % ev['label'],
                  ev['lost'] > 0 or ev['interruption_ms'] >= 50,
                  '%d lost, interruption %.1f ms' % (ev['lost'], ev['interruption_ms']))
    check('F2 (unrelated) stream: zero loss, zero reordering over whole run',
          f2['lost'] == 0 and f2['reordered_total'] == 0,
          'lost %d, reordered %d, sent %d' % (f2['lost'], f2['reordered_total'], f2['sent']))
    for ev in f2['events']:
        check('F2 during "%s": no loss' % ev['label'], ev['lost'] == 0,
              'lost %d, max gap %.2f ms' % (ev['lost'], ev['max_gap_ms']))
    set_netem(0)
    out['all_pass'] = all(c['pass'] for c in out['checks'])
    report.append(out)


def write_markdown(path, meta, scenarios, final):
    L = ['# Phase 0 two-path flow migration test, %s\n' % meta['timestamp'],
         'Feasibility test only, measured on the Phase 0 VM. Not a final experimental result.\n',
         '## Configuration\n']
    for k, v in meta['config'].items():
        L.append('- %s: %s' % (k, v))
    for sc in scenarios:
        L.append('\n## Scenario `%s` (path 1 delay %d ms each way): %s\n'
                 % (sc['name'], sc['path1_delay_ms'], 'PASS' if sc['all_pass'] else 'FAIL'))
        L.append('### Migration events (F1 = h1->h2 test flow)\n')
        L.append('| Event | Ryu op duration ms | barrier new egress ms | barrier switchover ms '
                 '| barrier delete ms | F1 lost | F1 reordered (max depth) | F1 max gap ms '
                 '| F1 interruption ms | F2 lost | F2 max gap ms |')
        L.append('|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|')
        for ev, a, b in zip(sc['events'], sc['streams'][1]['events'], sc['streams'][2]['events']):
            L.append('| %s | %.1f | %s | %s | %s | %d | %d (%d) | %.2f | %.2f | %d | %.2f |' % (
                ev['label'], ev['duration_ms'], ev.get('barrier_new_egress_ms', '-'),
                ev.get('barrier_switchover_ms', '-'), ev.get('barrier_delete_old_ms', '-'),
                a['lost'], a['reordered'], a['max_reorder_depth'], a['max_gap_ms'],
                a['interruption_ms'], b['lost'], b['max_gap_ms']))
        q = sc['streams'][1]['quiet_window']
        L.append('\nQuiet reference window (no migration) for F1: max gap %.2f ms, '
                 'interruption %.2f ms, lost %d.' % (q['max_gap_ms'], q['interruption_ms'], q['lost']))
        L.append('\n### Whole-stream totals\n')
        L.append('| Flow | sent | unique received | lost | duplicates | reordered |')
        L.append('|---|---:|---:|---:|---:|---:|')
        for fid, s in sc['streams'].items():
            L.append('| F%s | %d | %d | %d | %d | %d |' % (fid, s['sent'], s['unique'], s['lost'],
                                                        s['duplicates'], s['reordered_total']))
        L.append('\n### Path usage (s1->s2 interface tx packets per steady window)\n')
        L.append('| Window | F1 expected path | s1-eth2 (path 1) | s1-eth3 (path 2) | expected p1 / p2 | F1 active cookie +pkts |')
        L.append('|---|---:|---:|---:|---|---|')
        for w in sc['windows']:
            e = w['expected_s1_to_s2_pkts_per_path']
            L.append('| %s | %d | %d | %d | %s / %s | %s +%d |' % (
                w['name'], w['f1_expected_path'], w['tx_delta']['s1-eth2'], w['tx_delta']['s1-eth3'],
                e[1], e[2], w['f1_active_cookie'], w['f1_active_cookie_pkts_delta']))
        L.append('\n### Checks\n')
        for c in sc['checks']:
            L.append('- [%s] %s: %s' % ('x' if c['pass'] else ' ', c['check'], c['detail']))
    L.append('\n## Cleanup\n')
    for k, v in final.items():
        L.append('- %s: %s' % (k, v))
    with open(path, 'w') as f:
        f.write('\n'.join(L) + '\n')


def main():
    from functools import partial
    from mininet.log import setLogLevel
    from mininet.net import Mininet, VERSION
    from mininet.node import OVSSwitch, RemoteController
    from two_path_topo import TwoPathTopo

    if os.geteuid() != 0:
        print('Must be run with sudo.')
        return 1
    setLogLevel('info')
    os.makedirs(LOG_DIR, exist_ok=True)
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    try:
        st = rest('GET', '/phase0/state')
    except Exception as e:
        print('ERROR: Ryu path_migration_app REST not reachable at %s: %s' % (REST, e))
        return 2
    meta = {'timestamp': ts, 'mininet': VERSION, 'kernel': sh('uname -r')[1],
            'ovs': sh('ovs-vsctl --version | head -1')[1],
            'config': {'stream': '%d pkt/s, 64 B UDP, %.0f s, F1 h1->h2:5001, F2 h3->h4:5002'
                       % (RATE_PPS, STREAM_S),
                       'events': str([(e[0], 'F%d' % e[1], 'to p%d' % e[2], e[3], e[4]) for e in EVENTS]),
                       'event analysis window': '[op start - %.1f s, op end + %.1f s]'
                       % (EVENT_WINDOW_BEFORE_S, EVENT_WINDOW_AFTER_S),
                       'interruption': 'largest receive gap in the window minus the %.0f ms send interval'
                       % NOMINAL_MS,
                       'scenarios': str(SCENARIOS)}}
    switch = partial(OVSSwitch, protocols='OpenFlow13', failMode='secure')
    controller = partial(RemoteController, ip=CONTROLLER[0], port=CONTROLLER[1])
    net = Mininet(topo=TwoPathTopo(), switch=switch, controller=controller,
                  autoSetMacs=True, build=False)
    tmp = tempfile.mkdtemp(prefix='p0mig_')
    os.chmod(tmp, 0o777)
    scenarios, final = [], {}
    rc = 1
    try:
        net.build()
        net.start()
        if not net.waitConnected(timeout=15):
            print('ERROR: switches did not connect to Ryu')
            return 2
        # Wait until Ryu has registered both datapaths.
        for _ in range(50):
            if rest('GET', '/phase0/state')['connected'] == [1, 2]:
                break
            time.sleep(0.1)
        net.staticArp()
        for sc in SCENARIOS:
            print('*** Scenario %s' % sc['name'])
            run_scenario(net, sc, tmp, scenarios)

        # 7. Selective cleanup: flow rules go, table-miss must remain untouched.
        before = flows_snapshot()
        cl = rest('POST', '/phase0/cleanup')
        after = flows_snapshot()
        tm_before = cookie_rules(before, COOKIES['table_miss'])
        tm_after = cookie_rules(after, COOKIES['table_miss'])
        others = [r for sw in after for r in after[sw] if r['cookie'] != COOKIES['table_miss']]
        final['cleanup REST'] = cl
        final['rules left after cleanup'] = '%d table-miss, %d other' % (len(tm_after), len(others))
        final['table-miss survived (not reinstalled)'] = (
            len(tm_after) == 2 and all(a['duration'] >= b['duration']
                                       for a, b in zip(sorted(tm_after, key=lambda r: r['text']),
                                                       sorted(tm_before, key=lambda r: r['text']))))
        final['table-miss durations s'] = [r['duration'] for r in tm_after]
        final['ryu state'] = rest('GET', '/phase0/state')
        final['qdisc after'] = {i: sh('tc qdisc show dev %s' % i)[1] for i in PATH_IFACES[1]}
    finally:
        try:
            set_netem(0)
        except Exception:
            pass
        net.stop()
        shutil.rmtree(tmp, ignore_errors=True)
    final['bridges after stop'] = sh('ovs-vsctl list-br')[1] or '(none)'
    final['s1/s2 interfaces after stop'] = sh("ip -br link | grep -E 's1-|s2-'")[1] or '(none)'

    base = os.path.join(LOG_DIR, 'migration_%s' % ts)
    with open(base + '.json', 'w') as f:
        json.dump({'meta': meta, 'scenarios': scenarios, 'final': final}, f, indent=1, default=str)
    write_markdown(base + '.md', meta, scenarios, final)
    uid, gid = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
    if uid and gid:
        for p in (base + '.json', base + '.md'):
            os.chown(p, int(uid), int(gid))
    allok = all(s['all_pass'] for s in scenarios) and final.get('table-miss survived (not reinstalled)') \
        and final['bridges after stop'] == '(none)'
    print('\nResults: %s.md\nOverall: %s' % (base, 'PASS' if allok else 'FAIL'))
    rc = 0 if allok else 1
    return rc


if __name__ == '__main__':
    sys.exit(main())
