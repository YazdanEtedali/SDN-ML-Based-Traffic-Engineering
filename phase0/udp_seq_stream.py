#!/usr/bin/python3
"""Phase 0 sequence-numbered UDP stream (sender / receiver).

Payload: !IQ = (sequence number, sender CLOCK_REALTIME in ns), padded to --size.
All Mininet hosts share one kernel clock, so send/receive timestamps are
comparable for interruption timing. They are not used as a validated one-way
delay metric.

  send:  udp_seq_stream.py send --dst 10.0.0.2 --port 5001 --rate 500 --duration 14 --out sent.json
  recv:  udp_seq_stream.py recv --port 5001 --duration 16 --out recv.csv

The receiver writes one CSV line per packet: seq,send_ns,recv_ns
"""

import argparse
import json
import socket
import struct
import time

HDR = struct.Struct('!IQ')


def send(a):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    pad = b'\0' * max(0, a.size - HDR.size)
    interval = 1.0 / a.rate
    t_start = time.time()
    next_t = t_start
    seq = 0
    while True:
        now = time.time()
        if now - t_start >= a.duration:
            break
        if now < next_t:
            time.sleep(next_t - now)
        sock.sendto(HDR.pack(seq, time.time_ns()) + pad, (a.dst, a.port))
        seq += 1
        next_t += interval
    with open(a.out, 'w') as f:
        json.dump({'sent': seq, 'rate': a.rate, 'size': a.size,
                   't_start': t_start, 't_end': time.time()}, f)


def recv(a):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    sock.bind(('0.0.0.0', a.port))
    sock.settimeout(0.2)
    deadline = time.time() + a.duration
    rows = []
    while time.time() < deadline:
        try:
            data = sock.recv(2048)
        except socket.timeout:
            continue
        t = time.time_ns()
        if len(data) >= HDR.size:
            seq, sent_ns = HDR.unpack_from(data)
            rows.append('%d,%d,%d' % (seq, sent_ns, t))
    with open(a.out, 'w') as f:
        f.write('\n'.join(rows) + ('\n' if rows else ''))


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='mode', required=True)
    s = sub.add_parser('send')
    s.add_argument('--dst', required=True)
    s.add_argument('--port', type=int, required=True)
    s.add_argument('--rate', type=float, default=500.0)
    s.add_argument('--duration', type=float, default=14.0)
    s.add_argument('--size', type=int, default=64)
    s.add_argument('--out', required=True)
    r = sub.add_parser('recv')
    r.add_argument('--port', type=int, required=True)
    r.add_argument('--duration', type=float, default=16.0)
    r.add_argument('--out', required=True)
    a = p.parse_args()
    send(a) if a.mode == 'send' else recv(a)


if __name__ == '__main__':
    main()
