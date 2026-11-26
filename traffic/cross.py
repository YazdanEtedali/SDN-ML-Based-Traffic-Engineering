#!/usr/bin/python3
"""Internet-like cross-traffic (scenario S4): UDP xIa -> xIb following a precomputed, seeded
load schedule. Ground truth tier G (scenario), never a feature.

  cross.py sink   --port 5201 --until T --out cross_rx.json
  cross.py source --dst 10.0.0.32 --port 5201 --schedule sched.json --until T --log cross_tx.jsonl

schedule.json: [[t_abs_epoch, rate_mbit], ...] sorted; the rate holds until the next entry.
Packets of 1400 B payload are paced in 1 ms slots. Every applied step is logged with its
actual time and the bytes sent during the previous step.
"""

import argparse
import json
import signal
import socket
import sys
import time

_RUN = [True]
PKT = 1400


def _stop(*_):
    _RUN[0] = False


def source(a):
    signal.signal(signal.SIGTERM, _stop)
    with open(a.schedule) as f:
        sched = [(float(t), float(r)) for t, r in json.load(f)]
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    payload = bytes(PKT)
    log = open(a.log, 'w', buffering=1)
    i, rate, credit_t = -1, 0.0, time.time()
    step_bytes = total = errors = 0
    while _RUN[0]:
        now = time.time()
        if now >= a.until:
            break
        while i + 1 < len(sched) and now >= sched[i + 1][0]:
            i += 1
            log.write(json.dumps({'t_planned': sched[i][0], 't_applied': now, 'rate_mbit': sched[i][1],
                                  'prev_rate_mbit': rate, 'prev_step_bytes': step_bytes}) + '\n')
            rate, step_bytes, credit_t = sched[i][1], 0, now
        if rate > 0:
            n = int((now - credit_t) * rate * 1e6 / 8 / PKT)
            n = min(n, 50)                                   # no catch-up bursts after a stall
            for _ in range(n):
                try:
                    s.sendto(payload, (a.dst, a.port))
                    step_bytes += PKT
                    total += PKT
                except OSError:
                    errors += 1
            credit_t = max(credit_t + n * PKT * 8 / (rate * 1e6), now - 0.01)
        nxt = sched[i + 1][0] if i + 1 < len(sched) else a.until
        time.sleep(max(0.0, min(0.001, nxt - time.time())))
    log.write(json.dumps({'event': 'stop', 't': time.time(), 'total_bytes': total, 'send_errors': errors,
                          'last_step_bytes': step_bytes}) + '\n')
    log.close()
    return 0


def sink(a):
    signal.signal(signal.SIGTERM, _stop)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(('0.0.0.0', a.port))
    s.settimeout(0.2)
    total = pkts = 0
    per_s = {}
    while _RUN[0] and time.time() < a.until:
        try:
            n = len(s.recv(4096))
        except socket.timeout:
            continue
        total += n
        pkts += 1
        k = int(time.time())
        per_s[k] = per_s.get(k, 0) + n
    with open(a.out, 'w') as f:
        json.dump({'rx_bytes': total, 'rx_pkts': pkts, 'per_second_bytes': per_s}, f)
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='mode', required=True)
    k = sub.add_parser('sink')
    k.add_argument('--port', type=int, default=5201)
    k.add_argument('--until', type=float, required=True)
    k.add_argument('--out', required=True)
    s = sub.add_parser('source')
    s.add_argument('--dst', required=True)
    s.add_argument('--port', type=int, default=5201)
    s.add_argument('--schedule', required=True)
    s.add_argument('--until', type=float, required=True)
    s.add_argument('--log', required=True)
    a = ap.parse_args()
    return sink(a) if a.mode == 'sink' else source(a)


if __name__ == '__main__':
    sys.exit(main())
