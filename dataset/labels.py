"""SLA labels from application ground truth (tier L). Never reads telemetry features.

Thresholds come from dataset/config/sla_thresholds.json (status PROVISIONAL until D10 concludes).
A label is 1 (violation), 0 (all conditions met) or None (insufficient/missing ground truth).
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_THRESHOLDS = os.path.join(HERE, 'config', 'sla_thresholds.json')


def load_thresholds(path=None):
    with open(path or DEFAULT_THRESHOLDS) as f:
        return json.load(f)


def rfc3550_jitter(transits):
    """RFC 3550 interarrival jitter over consecutive transit times (seconds), started at 0."""
    j, prev = 0.0, None
    for tr in transits:
        if prev is not None:
            j += (abs(tr - prev) - j) / 16.0
        prev = tr
    return j


def _meta(thr, H, T):
    return {'label_window': [T, T + H], 'horizon_s': H, 'thresholds_version': thr.get('version'),
            'thresholds_status': thr.get('status')}


def voip_label(packets, T, H, n_calls, thr, traffic_window=None):
    """packets: dicts {call, dir, seq, t_tx, t_rx|None, rtt_ms|None}. Window = packets SENT in [T, T+H)."""
    v = thr['voip']
    m = _meta(thr, H, T)
    if traffic_window and (T < traffic_window[0] or T + H > traffic_window[1]):
        return None, dict(m, label_reason='outside_traffic_period')
    win = [p for p in packets if T <= p['t_tx'] < T + H]
    if not win:
        return None, dict(m, label_reason='no_ground_truth')
    expected = n_calls * v['pkt_rate_per_call_pps'] * H
    res, violated = {}, []
    for d in ('AB', 'BA'):
        pd = [p for p in win if p['dir'] == d]
        sent = len(pd)
        recv = [p for p in pd if p.get('t_rx') is not None]
        res['n_sent_%s' % d.lower()] = sent
        if sent < v['min_sent_fraction'] * expected:
            return None, dict(m, label_reason='insufficient_send', **res)
        loss = 1.0 - len(recv) / sent
        jit = 0.0
        for call in sorted({p['call'] for p in recv}):
            rc = sorted((p for p in recv if p['call'] == call), key=lambda p: p['t_rx'])
            jit = max(jit, rfc3550_jitter([p['t_rx'] - p['t_tx'] for p in rc]))
        res['loss_%s' % d.lower()] = loss
        res['jitter_%s_ms' % d.lower()] = jit * 1e3
        if loss > v['loss_ratio_max']:
            violated.append('loss_%s' % d.lower())
        if jit * 1e3 > v['jitter_ms_max']:
            violated.append('jitter_%s' % d.lower())
    rtts = [p['rtt_ms'] for p in win if p.get('rtt_ms') is not None]
    res['n_rtt'] = len(rtts)
    if len(rtts) < v['min_rtt_samples']:
        return None, dict(m, label_reason='insufficient_rtt', **res)
    res['rtt_mean_ms'] = sum(rtts) / len(rtts)
    if res['rtt_mean_ms'] > v['rtt_mean_ms_max']:
        violated.append('rtt_mean')
    flags = ['low_loss_resolution'] if H < 5 else []
    return (1 if violated else 0), dict(m, label_reason=None, violated=violated, flags=flags, **res)


def bulk_label(rx_samples, T, H, demand_mbit, thr, traffic_window=None):
    """rx_samples: sorted (t, cumulative receiver payload bytes) every ~0.1 s."""
    b = thr['bulk']
    m = _meta(thr, H, T)
    if traffic_window and (T < traffic_window[0] or T + H > traffic_window[1]):
        return None, dict(m, label_reason='outside_traffic_period')
    tol = 2 * b['sample_period_s']
    before = [s for s in rx_samples if T - tol <= s[0] <= T]
    after = [s for s in rx_samples if T + H <= s[0] <= T + H + tol]
    inside = [s for s in rx_samples if T <= s[0] < T + H]
    coverage = len(inside) / (H / b['sample_period_s'])
    if not before or not after or coverage < b['min_coverage']:
        return None, dict(m, label_reason='incomplete_goodput', coverage=coverage)
    t0, c0 = before[-1]
    t1, c1 = after[0]
    if c1 < c0:
        return None, dict(m, label_reason='counter_reset', coverage=coverage)
    goodput = (c1 - c0) * 8 / (t1 - t0) / 1e6
    violated = ['goodput'] if goodput < b['goodput_ratio_min'] * demand_mbit else []
    return (1 if violated else 0), dict(m, label_reason=None, violated=violated, goodput_mbit=goodput,
                                         demand_mbit=demand_mbit, coverage=coverage)
