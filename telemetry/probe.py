#!/usr/bin/python3
"""Underlay probes (tier P): agent on hAp, reflector on hBp. See TELEMETRY_DESIGN.md §2.

  reflector: probe.py reflector --ports 7001,7002,7003
  agent:     probe.py agent --dst 10.0.0.23 --out-dir <run>/raw [--rate 20 --window 1 --timeout 2]

Packet (48 B + padding): seq, stream, flags, t_tx_A, t_rx_B, t_tx_B, ref_seq, rx_bitmap, rx_count
  RTT        = (t_rx_A - t_tx_A) - (t_tx_B - t_rx_B)         (agent clock; reflector time removed)
  jitter     = RFC 3550 interarrival jitter estimator, per direction, from transit differences
               (forward: t_rx_B - t_tx_A, reverse: t_rx_A - t_tx_B); constant clock offset cancels.
  loss dir   = from the reflector's 64-probe receive bitmap carried in later replies.
RTT is not one-way delay and does not establish one-way SLA compliance.
"""

import argparse
import bisect
import gzip
import json
import os
import select
import signal
import socket
import statistics
import struct
import time

PKT = struct.Struct('!IHHdddIQI')
PAD = b'\0' * (64 - PKT.size)
UNDERLAY_PORTS = {'M': 7001, 'I': 7002, 'L': 7003}
_RUN = [True]


def _stop(*_):
    _RUN[0] = False


# ------------------------------------------------------------------ reflector
def reflector(a):
    socks = {}
    for p in [int(x) for x in a.ports.split(',')]:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(('0.0.0.0', p))
        s.setblocking(False)
        socks[s.fileno()] = s
    state = {}   # (addr, port) -> [max_seq, bitmap, rx_count]
    signal.signal(signal.SIGTERM, _stop)
    while _RUN[0]:
        r, _, _ = select.select(list(socks.values()), [], [], 0.5)
        for s in r:
            try:
                data, addr = s.recvfrom(2048)
            except OSError:
                continue
            t_rx = time.time()
            if len(data) < PKT.size:
                continue
            seq, stream, flags, t_tx_a, _, _, _, _, _ = PKT.unpack_from(data)
            key = (addr, s.getsockname()[1])
            st = state.get(key)
            if st is None:
                st = state[key] = [seq, 1, 0]
            else:
                mx, bm = st[0], st[1]
                if seq > mx:
                    sh = seq - mx
                    bm = ((bm << sh) | 1) & 0xFFFFFFFFFFFFFFFF if sh < 64 else 1
                    mx = seq
                elif mx - seq < 64:
                    bm |= 1 << (mx - seq)
                st[0], st[1] = mx, bm
            st[2] += 1
            out = PKT.pack(seq, stream, flags, t_tx_a, t_rx, time.time(), st[0], st[1], st[2]) + PAD
            try:
                s.sendto(out, addr)
            except OSError:
                pass


# ------------------------------------------------------------------ agent
class Stream:
    def __init__(self, u, port, dst):
        self.u, self.port, self.dst = u, port, dst
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.seq = 0
        self.sent = {}          # seq -> t_tx_A
        self.reply = {}         # seq -> (t_tx_A, t_rx_B, t_tx_B, t_rx_A)
        self.rx_at_b = set()    # seqs known received by the reflector (bitmaps)
        self.refs = []          # sorted ref_seq values seen in replies (coverage)
        self.j_fwd = self.j_rev = 0.0
        self.prev_fwd = self.prev_rev = None
        self.n_j = 0
        self.j_snap = {}        # window -> (j_fwd, j_rev, n_j) after its last reply


def rfc3550_update(j, prev_transit, transit):
    """One step of the RFC 3550 interarrival jitter estimator (seconds)."""
    if prev_transit is None:
        return j
    return j + (abs(transit - prev_transit) - j) / 16.0


def classify_losses(lost_seqs, rx_at_b, refs):
    """Split unreplied probes into forward / reverse / unknown using reflector bitmaps."""
    fwd = rev = unk = 0
    for q in lost_seqs:
        if q in rx_at_b:
            rev += 1
        else:
            i = bisect.bisect_left(refs, q)          # any reply whose bitmap covers q?
            if i < len(refs) and refs[i] - q < 64:
                fwd += 1
            else:
                unk += 1
    return fwd, rev, unk


def agent(a):
    os.makedirs(a.out_dir, exist_ok=True)
    win_f = open(os.path.join(a.out_dir, 'probe_windows.jsonl'), 'a', buffering=1)
    pkt_f = gzip.open(os.path.join(a.out_dir, 'probe_packets.csv.gz'), 'at')
    streams = [Stream(u, p, a.dst) for u, p in UNDERLAY_PORTS.items() if u in a.underlays]
    by_fd = {s.sock.fileno(): s for s in streams}
    interval = 1.0 / a.rate
    t0 = time.time()
    next_tx = {s.u: t0 + i * interval / len(streams) for i, s in enumerate(streams)}
    W = a.window
    pending_windows = set()
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    def finalize(w_start):
        t_avail = time.time()
        for s in streams:
            seqs = sorted(q for q, t in s.sent.items() if w_start <= t < w_start + W)
            if not seqs:
                continue
            rep = [q for q in seqs if q in s.reply]
            lost = [q for q in seqs if q not in s.reply]
            fwd, rev, unk = classify_losses(lost, s.rx_at_b, s.refs)
            rtts = sorted((s.reply[q][3] - s.reply[q][0]) - (s.reply[q][2] - s.reply[q][1]) for q in rep)
            jf, jr, nj = s.j_snap.get(w_start, (None, None, 0))
            rec = {'underlay': s.u, 'port': s.port, 'window_start': w_start, 'window_end': w_start + W,
                   't_avail': t_avail, 'sent': len(seqs), 'replies': len(rep),
                   'lost_fwd': fwd, 'lost_rev': rev, 'lost_unknown': unk,
                   'loss_rtt_ratio': len(lost) / len(seqs), 'seq_first': seqs[0], 'seq_last': seqs[-1],
                   'n_rtt': len(rtts), 'n_jitter_total': nj}
            if rtts:
                rec.update(rtt_min_ms=rtts[0] * 1e3, rtt_median_ms=statistics.median(rtts) * 1e3,
                           rtt_mean_ms=statistics.mean(rtts) * 1e3,
                           rtt_p95_ms=rtts[min(len(rtts) - 1, int(0.95 * (len(rtts) - 1) + 0.5))] * 1e3,
                           rtt_max_ms=rtts[-1] * 1e3,
                           jitter_rfc3550_fwd_ms=jf * 1e3 if jf is not None else None,
                           jitter_rfc3550_rev_ms=jr * 1e3 if jr is not None else None,
                           valid=True, missing_reason=None)
            else:
                rec.update(rtt_min_ms=None, rtt_median_ms=None, rtt_mean_ms=None, rtt_p95_ms=None,
                           rtt_max_ms=None, jitter_rfc3550_fwd_ms=None, jitter_rfc3550_rev_ms=None,
                           valid=False, missing_reason='no_replies')
            win_f.write(json.dumps(rec) + '\n')
            for q in seqs:
                r = s.reply.get(q)
                pkt_f.write('%s,%d,%.6f,%s\n' % (s.u, q, s.sent[q], '' if r is None else
                                                 '%.6f,%.6f,%.6f' % (r[1], r[2], r[3])))
                s.sent.pop(q, None)
                s.reply.pop(q, None)
            s.j_snap.pop(w_start, None)
            # bound memory: forget bitmap knowledge far behind
            if s.refs and len(s.refs) > 5000:
                s.refs = s.refs[-2000:]
            if len(s.rx_at_b) > 5000:
                lo = min(s.sent) if s.sent else seqs[-1]
                s.rx_at_b = {q for q in s.rx_at_b if q >= lo - 64}

    while _RUN[0]:
        now = time.time()
        for s in streams:
            if now >= next_tx[s.u]:
                t_tx = time.time()
                s.sent[s.seq] = t_tx
                pending_windows.add(int(t_tx // W) * W)
                try:
                    s.sock.sendto(PKT.pack(s.seq, s.port, 0, t_tx, 0.0, 0.0, 0, 0, 0) + PAD,
                                  (s.dst, s.port))
                except OSError:
                    pass
                s.seq += 1
                next_tx[s.u] += interval
                if next_tx[s.u] < now - 1.0:          # resync after a long stall
                    next_tx[s.u] = now + interval
        timeout = max(0.0, min(next_tx.values()) - time.time())
        r, _, _ = select.select([s.sock for s in streams], [], [], min(timeout, 0.05))
        for sock in r:
            s = by_fd[sock.fileno()]
            while True:
                try:
                    data = sock.recv(2048)
                except (BlockingIOError, OSError):
                    break
                t_rx_a = time.time()
                if len(data) < PKT.size:
                    continue
                seq, _, _, t_tx_a, t_rx_b, t_tx_b, ref, bm, _ = PKT.unpack_from(data)
                if seq not in s.sent or seq in s.reply:
                    continue                           # late (window closed) or duplicate
                s.reply[seq] = (t_tx_a, t_rx_b, t_tx_b, t_rx_a)
                for i in range(64):
                    if bm >> i & 1:
                        s.rx_at_b.add(ref - i)
                bisect.insort(s.refs, ref)
                fwd_tr, rev_tr = t_rx_b - t_tx_a, t_rx_a - t_tx_b
                s.j_fwd = rfc3550_update(s.j_fwd, s.prev_fwd, fwd_tr)
                s.j_rev = rfc3550_update(s.j_rev, s.prev_rev, rev_tr)
                if s.prev_fwd is not None:
                    s.n_j += 1
                s.prev_fwd, s.prev_rev = fwd_tr, rev_tr
                s.j_snap[int(t_tx_a // W) * W] = (s.j_fwd, s.j_rev, s.n_j)
        now = time.time()
        for w in sorted(pending_windows):
            if now >= w + W + a.timeout:
                finalize(w)
                pending_windows.discard(w)
    for w in sorted(pending_windows):        # graceful stop: finalize what we have
        finalize(w)
    win_f.close()
    pkt_f.close()


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='mode', required=True)
    r = sub.add_parser('reflector')
    r.add_argument('--ports', default='7001,7002,7003')
    g = sub.add_parser('agent')
    g.add_argument('--dst', required=True)
    g.add_argument('--out-dir', required=True)
    g.add_argument('--rate', type=float, default=20.0, help='probes/s per underlay')
    g.add_argument('--window', type=float, default=1.0)
    g.add_argument('--timeout', type=float, default=2.0)
    g.add_argument('--underlays', default='MIL')
    a = ap.parse_args()
    reflector(a) if a.mode == 'reflector' else agent(a)


if __name__ == '__main__':
    main()
