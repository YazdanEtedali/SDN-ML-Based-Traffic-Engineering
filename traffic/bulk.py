#!/usr/bin/python3
"""Bulk Data Transfer: rate-capped TCP A->B with RECEIVER-side goodput ground truth (tier L).

iperf3 is not used: its interval goodput was unreliable with deep queues (Phase 2 lesson) and
its process lifetime/ports are awkward to control per run. Here:

  sink   (hBb): accepts one TCP connection, counts application payload bytes as they are read,
                and writes a cumulative sample every 100 ms from --start-at until the end:
                {"t": epoch, "rx_payload_bytes": cumulative, "demand_mbit": D}
                (the authoritative goodput source; t is the read time at the receiver).
  source (hAb): paces writes at the demand (one write every 10 ms); blocking sendall. If the
                network cannot carry the demand, the socket buffer absorbs the backlog and the
                source catches up later, but debt older than --max-debt-s (1 s) is dropped (logged),
                so the offered load never exceeds demand + 1 s of backlog.

Reverse-direction TCP ACKs (B->A, about 1 ACK per 2 segments, ~66 B each: ~0.1 Mbit/s at 5 Mbit/s)
share the B->A bottleneck of the same underlay with VoIP B->A if co-located. They are carried
through the class rules (match on host IPs) and appear in the B->A flow/port counters.

  bulk.py sink   --port 5001 --start-at T --duration 180 --demand-mbit 5 --out bulk_rx.jsonl
  bulk.py source --dst 10.0.0.22 --port 5001 --start-at T --duration 180 --rate-mbit 5 --log src.json
"""

import argparse
import json
import select
import signal
import socket
import sys
import time

_RUN = [True]


def _stop(*_):
    _RUN[0] = False


def sink(a):
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ls.bind(('0.0.0.0', a.port))
    ls.listen(1)
    ls.setblocking(False)
    out = open(a.out, 'w', buffering=1 << 15)
    ev = {'event': 'sink_start', 't': time.time(), 'port': a.port}
    conn, total, eof = None, 0, False
    t_accept = t_eof = None
    t_end = a.start_at + a.duration + a.linger
    nxt = a.start_at
    buf = bytearray(1 << 16)
    n_samples = 0
    while _RUN[0]:
        now = time.time()
        if now >= t_end:
            break
        rl = [ls] if conn is None else ([conn] if not eof else [])
        timeout = max(0.0, min(nxt, t_end) - now)
        r, _, _ = select.select(rl, [], [], timeout) if rl else ([], [], time.sleep(timeout))
        if conn is None and ls in r:
            conn, peer = ls.accept()
            conn.setblocking(False)
            t_accept = time.time()
        elif conn is not None and conn in r:
            while True:
                try:
                    n = conn.recv_into(buf)
                except BlockingIOError:
                    break
                except OSError:
                    n = 0
                if n == 0:
                    eof, t_eof = True, time.time()
                    break
                total += n
        now = time.time()
        while now >= nxt:
            if nxt >= a.start_at:
                out.write(json.dumps({'t': round(now, 6), 'rx_payload_bytes': total, 'demand_mbit': a.demand_mbit}) + '\n')
                n_samples += 1
            nxt += a.period
            if now - nxt > 1.0:          # stalled process: do not emit a burst of identical samples
                nxt = now + a.period
    out.close()
    if conn is not None:
        conn.close()
    ls.close()
    ev.update(event='sink_stop', t_stop=time.time(), t_accept=t_accept, t_eof=t_eof, rx_payload_bytes=total,
              samples=n_samples, interrupted=bool(not _RUN[0]))
    with open(a.out + '.meta.json', 'w') as f:
        json.dump(ev, f, indent=1)
    return 0


def source(a):
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    rate = a.rate_mbit * 1e6 / 8                     # bytes/s
    tick = 0.01
    chunk = bytes(65536)
    s = None
    deadline = a.start_at
    while _RUN[0] and s is None and time.time() < a.start_at + 10:
        try:
            s = socket.create_connection((a.dst, a.port), timeout=2)
        except OSError:
            time.sleep(0.1)
    if s is None:
        with open(a.log, 'w') as f:
            json.dump({'event': 'source_failed', 'reason': 'connect', 't': time.time()}, f)
        return 2
    s.settimeout(None)
    while _RUN[0] and time.time() < deadline:
        time.sleep(min(0.01, max(0, deadline - time.time())))
    t_start = time.time()
    t_stop = a.start_at + a.duration
    sent = dropped = 0
    credit_t = t_start
    while _RUN[0]:
        now = time.time()
        if now >= t_stop:
            break
        owed = (min(now, t_stop) - credit_t) * rate
        if owed > a.max_debt_s * rate:              # far behind (network could not carry it)
            dropped += owed - a.max_debt_s * rate
            credit_t = now - a.max_debt_s
            owed = a.max_debt_s * rate
        n = int(owed)
        while n > 0 and _RUN[0]:
            k = min(n, len(chunk))
            try:
                s.sendall(chunk[:k])
            except OSError:
                _RUN[0] = False
                break
            sent += k
            n -= k
            credit_t += k / rate
        time.sleep(max(0.0, min(tick, t_stop - time.time())))
    t_end = time.time()
    try:
        s.shutdown(socket.SHUT_WR)
        s.close()
    except OSError:
        pass
    with open(a.log, 'w') as f:
        json.dump({'event': 'source_stop', 't_start': t_start, 't_end': t_end, 'bytes_written': sent,
                   'debt_dropped_bytes': int(dropped), 'rate_mbit': a.rate_mbit,
                   'offered_mbit': sent * 8 / max(1e-9, t_end - t_start) / 1e6,
                   'interrupted': t_end < t_stop - 0.05}, f, indent=1)
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='mode', required=True)
    k = sub.add_parser('sink')
    k.add_argument('--port', type=int, default=5001)
    k.add_argument('--start-at', type=float, required=True)
    k.add_argument('--duration', type=float, required=True)
    k.add_argument('--linger', type=float, default=2.0)
    k.add_argument('--period', type=float, default=0.1)
    k.add_argument('--demand-mbit', type=float, required=True)
    k.add_argument('--out', required=True)
    s = sub.add_parser('source')
    s.add_argument('--dst', required=True)
    s.add_argument('--port', type=int, default=5001)
    s.add_argument('--start-at', type=float, required=True)
    s.add_argument('--duration', type=float, required=True)
    s.add_argument('--rate-mbit', type=float, required=True)
    s.add_argument('--max-debt-s', type=float, default=1.0)
    s.add_argument('--log', required=True)
    a = ap.parse_args()
    return sink(a) if a.mode == 'sink' else source(a)


if __name__ == '__main__':
    sys.exit(main())
