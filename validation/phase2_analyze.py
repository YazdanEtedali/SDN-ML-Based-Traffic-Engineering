#!/usr/bin/python3
"""Analyse Phase 2 raw measurements (no root needed).

  python3 -B validation/phase2_analyze.py results/phase2/raw_<ts>.jsonl

Prints summary tables and writes results/phase2/summary_<ts>.json.

Definitions:
  configured rate        HTB rate (L2 bytes incl. 14 B Ethernet header, no preamble/FCS)
  delivered rate         bytes dequeued by the bottleneck bfifo during the load window
  goodput                application payload rate at the iperf3 receiver
  queueing delay (est.)  probe RTT under load minus the median probe RTT just before load
  expected max queueing  buffer_bytes * 8 / rate
"""

import json
import os
import statistics
import sys


def pct(xs, q):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    return xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))]


def summarize(c):
    u = c['underlay']
    b = c['bottleneck']
    load_samples = [s for s in b['samples'] if 0.6 <= s[0] <= 0.5 + c['load_duration_s']]
    bl = [s[1] for s in load_samples]
    pl = c['probe_load'].get(u, {})
    rtts = pl.get('rtts') or []
    base = c['probe_before'].get(u, {}).get('rtt_median')
    # Steady-state probe RTTs: skip the first 1 s of load.
    skip = int(1.0 / 0.02) + int(0.5 / 0.02)
    steady = [r for r in rtts[skip:skip + int((c['load_duration_s'] - 1.0) / 0.02)] if r is not None]
    lost_steady = sum(1 for r in rtts[skip:skip + int((c['load_duration_s'] - 1.0) / 0.02)] if r is None)
    qd = [r - base for r in steady] if base else []
    ip = c['iperf3']
    s = {
        'test': c['test'], 'placement': c['placement'], 'underlay': u, 'direction': c['direction'],
        'load': c['load'], 'trial': c['trial'], 'cross_mbit': c.get('cross_mbit', 0),
        'rate': c['rate_mbit_configured'], 'buffer': c['buffer_bytes'],
        'offered_udp': c.get('offered_udp_mbit'),
        'goodput': ip.get('goodput_mbit'), 'retransmits': ip.get('retransmits'),
        'udp_mbit': ip.get('udp_mbit'), 'udp_lost_pct': ip.get('udp_lost_pct'),
        'iperf_error': ip.get('error'),
        'delivered': b['delivered_mbit'], 'dropped': b['dropped_pkts'],
        'sender_tx_pkts': b['sender_host_tx_pkts'], 'delivered_pkts': b['delivered_pkts'],
        'backlog_max': max(bl) if bl else None, 'backlog_median': pct(bl, 0.5),
        'backlog_p95': pct(bl, 0.95),
        'exp_qdelay_ms': c['expected_max_queue_delay_ms'],
        'base_rtt_probe': base, 'rtt_load_median': pct(steady, 0.5), 'rtt_load_p95': pct(steady, 0.95),
        'rtt_load_max': max(steady) if steady else None,
        'qdelay_median': pct(qd, 0.5), 'qdelay_p95': pct(qd, 0.95),
        'probe_loss_steady': lost_steady, 'probe_steady_n': len(steady) + lost_steady,
        'rtt_after': c['probe_after'].get(u, {}).get('rtt_median'),
        'lost_after': c['probe_after'].get(u, {}).get('lost'),
        'cpu_idle': c['cpu_idle_pct'], 'cpu_steal': c['cpu_steal_pct'],
        'packet_in_delta': c.get('packet_in_delta'),
    }
    # Backlog-based queueing delay estimate (bytes / rate), independent of probes.
    if s['backlog_median'] is not None:
        s['qdelay_from_backlog_median_ms'] = s['backlog_median'] * 8 / (c['rate_mbit_configured'] * 1e6) * 1000
        s['qdelay_from_backlog_max_ms'] = (s['backlog_max'] or 0) * 8 / (c['rate_mbit_configured'] * 1e6) * 1000
    s['steady'] = window_rates(c)
    if c['test'] == 'C':
        s['others'] = {v: {'before': c['probe_before'][v].get('rtt_median'),
                           'load_median': c['probe_load'][v].get('rtt_median'),
                           'load_lost': c['probe_load'][v].get('lost')}
                       for v in c['probe_load'] if v != u}
        x = c.get('cross_iperf3') or {}
        s['cross_udp_mbit'] = x.get('udp_mbit')
        s['cross_lost_pct'] = x.get('udp_lost_pct')
        s['cross_sender_pkts'] = c.get('cross_sender_rx_pkts')
    return s


def window_rates(c, lead=None, trail=0.5):
    """Rates (Mbit/s) over a steady window, all from samples taken on one clock.

    Window: [t_load + OMIT + 0.5 s, t_end - trail], intersected with the cross-traffic
    activity [t_cross_start + 0.5, t_cross_end - 0.5] when cross-traffic is present.
    Returns None for runs without raw window samples (P0/P1 run).
    """
    raw = c.get('window_raw')
    if not raw or 't_load' not in c:
        return None
    ws = c['t_load'] + (1.0 if lead is None else lead) + 0.5
    we = c['t_end'] - trail
    if c.get('t_cross_start'):
        ws = max(ws, c['t_cross_start'] + 0.5)
        we = min(we, c['t_cross_end'] - 0.5)
    pts = [r for r in raw if ws <= r['t'] <= we]
    if len(pts) < 5:
        return {'error': 'window too short', 'ws': ws, 'we': we, 'n': len(pts)}
    a, b = pts[0], pts[-1]
    dt = b['t'] - a['t']
    out = {'window_s': round(dt, 3), 'n_samples': len(pts),
           'bottleneck_mbit': (b['sent_bytes'] - a['sent_bytes']) * 8 / dt / 1e6,
           'bottleneck_drops': b['dropped'] - a['dropped']}
    for k in a['c']:
        out[k] = (b['c'][k] - a['c'][k]) * 8 / dt / 1e6
    return out


def fmt(v, f='%.2f'):
    return '-' if v is None else (f % v)


def main():
    path = sys.argv[1]
    cases = [json.loads(l) for l in open(path)]
    S = [summarize(c) for c in cases]
    out = os.path.join(os.path.dirname(path), os.path.basename(path).replace('raw_', 'summary_').replace('.jsonl', '.json'))
    json.dump(S, open(out, 'w'), indent=1)
    placements = sorted({s['placement'] for s in S})
    for pl in placements:
        print('\n==== %s  A/B: bandwidth and queue per underlay/direction' % pl)
        print('%-2s %-2s %-5s %-2s | %7s %7s %5s | %6s %6s %5s | %7s %7s %7s | %6s %6s %6s %6s | %5s' % (
            'u', 'd', 'load', 't', 'goodput', 'deliv', 'retr', 'udp', 'udplos', 'drops',
            'blk_med', 'blk_max', 'buffer', 'qd_med', 'qd_p95', 'exp_qd', 'blkQD', 'idle'))
        for s in S:
            if s['placement'] == pl and s['test'] == 'AB':
                print('%-2s %-2s %-5s %-2d | %7s %7s %5s | %6s %6s %5d | %7s %7s %7d | %6s %6s %6.0f %6s | %5s' % (
                    s['underlay'], s['direction'], s['load'], s['trial'], fmt(s['goodput']),
                    fmt(s['delivered']), fmt(s['retransmits'], '%d'), fmt(s['udp_mbit']),
                    fmt(s['udp_lost_pct'], '%.1f'), s['dropped'], fmt(s['backlog_median'], '%d'),
                    fmt(s['backlog_max'], '%d'), s['buffer'], fmt(s['qdelay_median'], '%.1f'),
                    fmt(s['qdelay_p95'], '%.1f'), s['exp_qdelay_ms'],
                    fmt(s.get('qdelay_from_backlog_median_ms'), '%.1f'), fmt(s['cpu_idle'], '%.0f')))
        print('\n==== %s  C: Internet-like congestion (bulk TCP A->B + UDP cross)' % pl)
        for s in S:
            if s['placement'] == pl and s['test'] == 'C':
                o = s['others']
                print('t%d cross %2d | cross got %s lost %s%% | bulk goodput %s | delivered %s drops %d '
                      'blk_med %s | I rtt med %s p95 %s lostSteady %d | M %s->%s L %s->%s | PI %s' % (
                          s['trial'], s['cross_mbit'], fmt(s['cross_udp_mbit']), fmt(s['cross_lost_pct'], '%.1f'),
                          fmt(s['goodput']), fmt(s['delivered']), s['dropped'], fmt(s['backlog_median'], '%d'),
                          fmt(s['rtt_load_median'], '%.1f'), fmt(s['rtt_load_p95'], '%.1f'),
                          s['probe_loss_steady'], fmt(o['M']['before'], '%.1f'), fmt(o['M']['load_median'], '%.1f'),
                          fmt(o['L']['before'], '%.1f'), fmt(o['L']['load_median'], '%.1f'), s['packet_in_delta']))
        cs = [s for s in S if s['placement'] == pl and s['test'] == 'C' and s.get('steady')
              and 'error' not in s['steady']]
        if cs:
            print('\n==== %s  C aligned steady window (raw counters, one clock), Mbit/s on the wire' % pl)
            for s in cs:
                w = s['steady']
                bulk = w.get('sB-eth2:tx_bytes')
                xin, xout = w.get('uIa-eth3:rx_bytes'), w.get('uIb-eth3:tx_bytes')
                print('t%d cross %2d | window %.2fs | bottleneck %.2f drops %d | bulk delivered %s | cross offered %s '
                      'delivered %s | bulk+cross %s' % (
                          s['trial'], s['cross_mbit'], w['window_s'], w['bottleneck_mbit'], w['bottleneck_drops'],
                          fmt(bulk), fmt(xin), fmt(xout),
                          fmt((bulk or 0) + (xout or 0))))
        print('\n==== %s  D: UDP A->B load sweep' % pl)
        for s in S:
            if s['placement'] == pl and s['test'] == 'D':
                print('%s offered %5.1f/%4.1f | udp got %s lost %s%% | deliv %s drops %d | blk_med %s max %s | '
                      'rtt base %s load med %s p95 %s | probe lost %d/%d | after %s' % (
                          s['underlay'], s['offered_udp'], s['rate'], fmt(s['udp_mbit']),
                          fmt(s['udp_lost_pct'], '%.1f'), fmt(s['delivered']), s['dropped'],
                          fmt(s['backlog_median'], '%d'), fmt(s['backlog_max'], '%d'),
                          fmt(s['base_rtt_probe'], '%.1f'), fmt(s['rtt_load_median'], '%.1f'),
                          fmt(s['rtt_load_p95'], '%.1f'), s['probe_loss_steady'], s['probe_steady_n'],
                          fmt(s['rtt_after'], '%.1f')))
    print('\nsummary written to', out)


if __name__ == '__main__':
    main()
