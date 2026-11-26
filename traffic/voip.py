#!/usr/bin/python3
"""VoIP-like controlled UDP traffic model (NOT a real VoIP/RTP stack). Ground truth tier L.

One process per endpoint (role A on hAv, role B on hBv). Per call: one UDP socket on
base_port + call, a constant 50 packet/s stream in each direction (G.711-like: 20 ms
packetization, 172-byte UDP payload = 160 B voice + 12 B RTP-sized header), sequence numbers and
send timestamps in every packet.

RTT without extra traffic (RTCP LSR/DLSR idea): every packet carries the sequence number of the
newest not-yet-echoed packet received from the peer on that call and how long it was held
(hold = t_send_now - t_rx_of_that_packet). When the originator receives it:
    rtt = t_rx_now - t_tx(echoed seq) - hold
The RTT is attributed to the ORIGINAL packet (its direction and seq). It is an application RTT,
never a one-way delay.

Log (plain text, one event per line, flushed every second; merged afterwards by merge()):
    T <call> <seq> <t_tx>                    packet sent by this endpoint
    R <call> <seq> <t_tx> <t_rx>             packet received from the peer
    E <call> <seq> <rtt_ms>                  RTT sample for this endpoint's own packet <seq>
    # <json>                                 start / stop metadata

  voip.py run --role A --peer 10.0.0.21 --calls 2 --start-at <epoch> --duration 180 --log a.log
  voip.py merge --a a.log --b b.log --out voip_packets.jsonl.gz --summary summary.json
"""

import argparse
import gzip
import json
import select
import signal
import socket
import struct
import sys
import time

MAGIC = 0x564F                  # 'VO'
HDR = struct.Struct('!HHIdid')  # magic, call, seq, t_tx, echo_seq (-1 = none), echo_hold_s
PAYLOAD = 172
PPS = 50
DIRS = {'A': 'AB', 'B': 'BA'}
_RUN = [True]


def _stop(*_):
    _RUN[0] = False


def pack(call, seq, t_tx, echo_seq=-1, hold=0.0, size=PAYLOAD):
    h = HDR.pack(MAGIC, call, seq, t_tx, echo_seq, hold)
    return h + b'\0' * max(0, size - len(h))


def unpack(data):
    if len(data) < HDR.size:
        return None
    m, call, seq, t_tx, es, hold = HDR.unpack_from(data)
    return None if m != MAGIC else (call, seq, t_tx, es, hold)


def run(a):
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    period = 1.0 / a.pps
    socks, by_fd = [], {}
    for c in range(a.calls):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(('0.0.0.0', a.base_port + c))
        s.setblocking(False)
        socks.append(s)
        by_fd[s.fileno()] = c
    pbase = a.peer_base_port if a.peer_base_port is not None else a.base_port
    peer = [(a.peer, pbase + c) for c in range(a.calls)]
    t0 = a.start_at
    t_stop = t0 + a.duration
    # stagger calls inside one packetization interval
    nxt = [t0 + c * period / a.calls for c in range(a.calls)]
    seq = [0] * a.calls
    sent_t = [dict() for _ in range(a.calls)]          # seq -> t_tx (for RTT)
    last_rx = [None] * a.calls                          # (seq, t_rx) newest unechoed
    log = open(a.log, 'w', buffering=1 << 16)
    log.write('# %s\n' % json.dumps({'event': 'start', 'role': a.role, 'peer': a.peer, 'calls': a.calls,
                                     'pps': a.pps, 'payload': a.payload, 'start_at': t0, 'duration': a.duration,
                                     'base_port': a.base_port, 't': time.time()}))
    n_tx = n_rx = n_rtt = n_bad = n_send_err = 0
    max_late = 0.0
    last_flush = time.time()
    poll = select.poll()
    for s in socks:
        poll.register(s, select.POLLIN)
    while _RUN[0]:
        now = time.time()
        sending = now < t_stop
        if not sending and now >= t_stop + a.linger:
            break
        due = min(nxt) if sending else t_stop + a.linger
        timeout_ms = max(0, (due - now) * 1000.0)
        for fd, _ in poll.poll(min(timeout_ms, 50)):
            c = by_fd[fd]
            s = socks[c]
            while True:
                try:
                    data = s.recv(2048)
                except BlockingIOError:
                    break
                t_rx = time.time()
                u = unpack(data)
                if u is None or u[0] != c:
                    n_bad += 1
                    continue
                _, pseq, ptx, es, hold = u
                n_rx += 1
                log.write('R %d %d %.6f %.6f\n' % (c, pseq, ptx, t_rx))
                if last_rx[c] is None or pseq > last_rx[c][0]:
                    last_rx[c] = (pseq, t_rx)
                if es >= 0 and es in sent_t[c]:
                    rtt = (t_rx - sent_t[c].pop(es) - hold) * 1e3
                    n_rtt += 1
                    log.write('E %d %d %.3f\n' % (c, es, rtt))
        now = time.time()
        if sending:
            for c in range(a.calls):
                if now >= nxt[c] and now < t_stop:
                    max_late = max(max_late, now - nxt[c])
                    t_tx = time.time()
                    es, hold = -1, 0.0
                    if last_rx[c] is not None:
                        es, hold = last_rx[c][0], t_tx - last_rx[c][1]
                        last_rx[c] = None                    # echo each received packet once
                    try:
                        socks[c].sendto(pack(c, seq[c], t_tx, es, hold, a.payload), peer[c])
                    except OSError:
                        n_send_err += 1                      # not sent -> not logged as sent (counted)
                        nxt[c] += period
                        continue
                    sent_t[c][seq[c]] = t_tx
                    if len(sent_t[c]) > 2000:               # bound memory: echoes older than ~40 s are stale
                        for k in sorted(sent_t[c])[:500]:
                            del sent_t[c][k]
                    log.write('T %d %d %.6f\n' % (c, seq[c], t_tx))
                    n_tx += 1
                    seq[c] += 1
                    nxt[c] += period
        if now - last_flush >= 1.0:
            log.flush()
            last_flush = now
    log.write('# %s\n' % json.dumps({'event': 'stop', 't': time.time(), 'tx': n_tx, 'rx': n_rx, 'rtt': n_rtt,
                                     'bad': n_bad, 'send_errors': n_send_err, 'max_send_late_s': round(max_late, 6),
                                     'interrupted': not _RUN[0] and time.time() < t_stop}))
    log.close()
    for s in socks:
        s.close()
    return 0


def read_log(path):
    tx, rx, rtt, meta = {}, {}, {}, []
    dup = 0
    op = gzip.open if path.endswith('.gz') else open
    with op(path, 'rt') as f:
        for line in f:
            p = line.split()
            if not p:
                continue
            if p[0] == '#':
                meta.append(json.loads(line[2:]))
            elif p[0] == 'T' and len(p) == 4:
                tx[(int(p[1]), int(p[2]))] = float(p[3])
            elif p[0] == 'R' and len(p) == 5:
                k = (int(p[1]), int(p[2]))
                if k in rx:
                    dup += 1                       # first arrival counts
                else:
                    rx[k] = (float(p[3]), float(p[4]))
            elif p[0] == 'E' and len(p) == 4:
                rtt[(int(p[1]), int(p[2]))] = float(p[3])
    return {'tx': tx, 'rx': rx, 'rtt': rtt, 'meta': meta, 'dup': dup}


def merge(a_log, b_log, out_path, summary_path=None):
    """Per-packet ground truth {call, dir, seq, t_tx, t_rx|null, rtt_ms|null} (DATASET_SCHEMA.md §5)."""
    A, B = read_log(a_log), read_log(b_log)
    recs, summ = [], {'payload_bytes': None, 'directions': {}}
    for d, snd, rcv in (('AB', A, B), ('BA', B, A)):
        unknown = [k for k in rcv['rx'] if k not in snd['tx']]
        n_rx = 0
        ts_mismatch = 0
        for (c, s), t_tx in snd['tx'].items():
            r = rcv['rx'].get((c, s))
            if r is not None:
                n_rx += 1
                if abs(r[0] - t_tx) > 1e-5:
                    ts_mismatch += 1
            recs.append({'call': c, 'dir': d, 'seq': s, 't_tx': t_tx, 't_rx': r[1] if r else None,
                         'rtt_ms': snd['rtt'].get((c, s))})
        reorder = 0
        for c in {k[0] for k in rcv['rx']}:
            seqs = [s for (cc, s), _ in sorted(((k, v) for k, v in rcv['rx'].items() if k[0] == c),
                                                key=lambda kv: kv[1][1])]
            hi = -1
            for s in seqs:
                if s < hi:
                    reorder += 1
                hi = max(hi, s)
        summ['directions'][d] = {'sent': len(snd['tx']), 'received': n_rx, 'lost': len(snd['tx']) - n_rx,
                                 'duplicates': rcv['dup'], 'reordered': reorder, 'rtt_samples': len(snd['rtt']),
                                 'rx_without_tx': len(unknown), 'timestamp_mismatch': ts_mismatch}
    summ['meta'] = {'A': A['meta'], 'B': B['meta']}
    recs.sort(key=lambda r: (r['t_tx'], r['dir'], r['call']))
    with gzip.open(out_path, 'wt') as f:
        for r in recs:
            f.write(json.dumps(r) + '\n')
    summ['records'] = len(recs)
    if summary_path:
        with open(summary_path, 'w') as f:
            json.dump(summ, f, indent=1)
    return summ


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='mode', required=True)
    r = sub.add_parser('run')
    r.add_argument('--role', choices=('A', 'B'), required=True)
    r.add_argument('--peer', required=True)
    r.add_argument('--calls', type=int, required=True)
    r.add_argument('--pps', type=float, default=PPS)
    r.add_argument('--payload', type=int, default=PAYLOAD)
    r.add_argument('--base-port', type=int, default=16000)
    r.add_argument('--peer-base-port', type=int, default=None, help='default: same as --base-port')
    r.add_argument('--start-at', type=float, required=True, help='absolute epoch time of the first packet')
    r.add_argument('--duration', type=float, required=True)
    r.add_argument('--linger', type=float, default=2.0, help='keep receiving after the last send')
    r.add_argument('--log', required=True)
    m = sub.add_parser('merge')
    m.add_argument('--a', required=True)
    m.add_argument('--b', required=True)
    m.add_argument('--out', required=True)
    m.add_argument('--summary', default=None)
    a = ap.parse_args()
    if a.mode == 'run':
        return run(a)
    print(json.dumps(merge(a.a, a.b, a.out, a.summary)['directions']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
