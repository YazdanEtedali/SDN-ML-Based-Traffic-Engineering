#!/usr/bin/python3
"""Run inside `unshare -rn`: compare netem jitter options on lo (no root needed).

For each qdisc config: send a sequence-numbered UDP stream over 127.0.0.1,
then report one-way delay stats (same clock), RFC 3550 interarrival jitter,
reordering, and loss.
"""
import json, os, statistics, subprocess, sys, time

TOOL = '/home/yazdan/Downloads/mpls/phase0/udp_seq_stream.py'
TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'results')
RATE = float(sys.argv[1]) if len(sys.argv) > 1 else 1000
DUR = 5

CONFIGS = [
    ('A delay 20ms (no jitter)', ['netem delay 20ms']),
    ('B delay 20ms 5ms (default uniform jitter)', ['netem delay 20ms 5ms']),
    ('C delay 20ms 5ms distribution normal', ['netem delay 20ms 5ms distribution normal']),
    ('D delay 20ms 5ms + rate 100mbit', ['netem delay 20ms 5ms rate 100mbit']),
    ('E delay 20ms 5ms + pfifo child', ['handle 1: netem delay 20ms 5ms', 'pfifo child']),
    ('F slot 5ms 15ms', ['netem slot 5ms 15ms']),
    ('G delay 20ms + slot 5ms 15ms', ['netem delay 20ms slot 5ms 15ms']),
    ('H delay 20ms + slot distribution normal 10ms 5ms',
     ['netem delay 20ms slot distribution normal 10ms 5ms']),
]


def sh(c):
    return subprocess.run(c, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True)


def run(name, q):
    sh('tc qdisc del dev lo root')
    r = sh('tc qdisc add dev lo root ' + q[0])
    if r.returncode:
        return {'config': name, 'error': r.stdout.strip()}
    if len(q) > 1:
        r = sh('tc qdisc add dev lo parent 1:1 handle 10: pfifo limit 1000')
        if r.returncode:
            return {'config': name, 'error': 'child: ' + r.stdout.strip()}
    show = sh('tc qdisc show dev lo').stdout.strip()
    rc, sj = os.path.join(TMP, 'jp_recv.csv'), os.path.join(TMP, 'jp_sent.json')
    recv = subprocess.Popen([sys.executable, '-B', TOOL, 'recv', '--port', '15999',
                             '--duration', str(DUR + 2), '--out', rc])
    time.sleep(0.3)
    sh('%s -B %s send --dst 127.0.0.1 --port 15999 --rate %s --duration %s --out %s'
       % (sys.executable, TOOL, RATE, DUR, sj))
    recv.wait()
    sent = json.load(open(sj))['sent']
    rows = [tuple(int(x) for x in l.split(',')) for l in open(rc) if l.strip()]
    d = [(r[2] - r[1]) / 1e6 for r in rows]            # one-way delay, ms
    seen, reord = -1, 0
    for s, _, _ in rows:
        if s < seen:
            reord += 1
        seen = max(seen, s)
    # RFC 3550 interarrival jitter, in arrival order
    J, prev = 0.0, None
    for s, snd, rcv in rows:
        tr = (rcv - snd) / 1e6
        if prev is not None:
            J += (abs(tr - prev) - J) / 16.0
        prev = tr
    ds = sorted(d)
    return {'config': name, 'qdisc': show, 'sent': sent, 'received': len(rows),
            'reordered': reord, 'reorder_pct': round(100.0 * reord / max(1, len(rows)), 2),
            'delay_min': round(ds[0], 2), 'delay_median': round(statistics.median(ds), 2),
            'delay_p99': round(ds[int(0.99 * (len(ds) - 1))], 2), 'delay_max': round(ds[-1], 2),
            'delay_stdev': round(statistics.pstdev(ds), 2), 'rfc3550_jitter_final': round(J, 2)}


out = [run(n, q) for n, q in CONFIGS]
sh('tc qdisc del dev lo root')
json.dump(out, open(os.path.join(TMP, 'jitter_probe_%d.json' % RATE), 'w'), indent=1)
for r in out:
    print(json.dumps(r))
