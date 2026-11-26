#!/usr/bin/python3
"""Minimal UDP probe echo (validation tool; not the Phase 3 telemetry probe).

  server: probe_echo.py server --ports 7001,7002,7003 --duration 300
  client: probe_echo.py client --dst 10.0.0.23 --port 7001 --count 20 --interval 0.05

The client prints one JSON line: sent, received, lost, RTT stats (ms, own clock).
Replies come from the server's port, so the probe rules can pin both directions.
"""

import argparse
import json
import selectors
import socket
import statistics
import struct
import time

HDR = struct.Struct('!Id')


def server(a):
    sel = selectors.DefaultSelector()
    for p in [int(x) for x in a.ports.split(',')]:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(('0.0.0.0', p))
        s.setblocking(False)
        sel.register(s, selectors.EVENT_READ)
    end = time.time() + a.duration
    while time.time() < end:
        for key, _ in sel.select(timeout=0.5):
            try:
                data, addr = key.fileobj.recvfrom(2048)
                key.fileobj.sendto(data, addr)
            except OSError:
                pass


def client(a):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.01)
    sent_at, rtts = {}, {}
    nxt = time.time()
    seq = 0
    deadline = None
    while True:
        now = time.time()
        if seq < a.count and now >= nxt:
            sent_at[seq] = time.time()
            s.sendto(HDR.pack(seq, sent_at[seq]) + b'\0' * 48, (a.dst, a.port))
            seq += 1
            nxt += a.interval
            if seq == a.count:
                deadline = time.time() + a.timeout
        try:
            data = s.recv(2048)
            q, _ = HDR.unpack_from(data)
            if q in sent_at and q not in rtts:
                rtts[q] = (time.time() - sent_at[q]) * 1000.0
        except socket.timeout:
            pass
        if deadline and (time.time() > deadline or len(rtts) == a.count):
            break
    r = sorted(rtts.values())
    out = {'dst': a.dst, 'port': a.port, 'sent': seq, 'received': len(r), 'lost': seq - len(r)}
    if r:
        out.update(rtt_min=round(r[0], 3), rtt_median=round(statistics.median(r), 3),
                   rtt_max=round(r[-1], 3), rtt_mean=round(statistics.mean(r), 3))
    if a.raw:
        out['rtts'] = [round(rtts[q], 3) if q in rtts else None for q in range(seq)]
    print(json.dumps(out))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='mode', required=True)
    s = sub.add_parser('server')
    s.add_argument('--ports', required=True)
    s.add_argument('--duration', type=float, default=300)
    c = sub.add_parser('client')
    c.add_argument('--dst', required=True)
    c.add_argument('--port', type=int, required=True)
    c.add_argument('--count', type=int, default=20)
    c.add_argument('--interval', type=float, default=0.05)
    c.add_argument('--timeout', type=float, default=2.0)
    c.add_argument('--raw', action='store_true', help='include per-probe RTTs (None = lost)')
    a = ap.parse_args()
    server(a) if a.mode == 'server' else client(a)


if __name__ == '__main__':
    main()
