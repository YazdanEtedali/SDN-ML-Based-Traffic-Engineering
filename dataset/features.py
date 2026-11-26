"""Causal feature extraction from normalized telemetry (tiers E/P/C only).

TelemetryIndex holds time-sorted, de-duplicated records of one run. feature_vector(T, c, u) only
ever looks at records with t_avail <= T and t_end <= T; every returned value carries its
(t_meas, t_avail). Missing values are None (never 0) and listed in `missing`.
"""

import bisect
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'telemetry'))
from rotation import iter_records  # noqa: E402
TELEMETRY_SCHEMA_VERSION = 1          # telemetry/schema.py SCHEMA_VERSION (records carry 'schema')
from ds_schema import (CLASSES, FEATURES, UNDERLAYS, LeakageError, validate_feature_times,  # noqa: E402
                    validate_record_tier)

EDGE_PORT = {'M': 11, 'I': 12, 'L': 13}


class Series:
    """Records sorted by t_avail; query returns those available by T (and t_end <= T)."""

    def __init__(self):
        self.recs = []

    def add(self, r):
        self.recs.append(r)

    def finalize(self):
        self.recs.sort(key=lambda r: (r['t_avail'], r['t_end'] or 0))
        self.keys = [r['t_avail'] for r in self.recs]

    def available(self, T, lookback=None):
        i = bisect.bisect_right(self.keys, T)
        out = [r for r in self.recs[:i] if r['t_end'] is not None and r['t_end'] <= T]
        if lookback is not None:
            out = [r for r in out if r['t_end'] > T - lookback]
        return sorted(out, key=lambda r: r['t_end'])

    def latest(self, T, valid_only=True, pred=None):
        av = [r for r in self.available(T) if (pred(r) if pred else (r.get('valid') or not valid_only))]
        return av[-1] if av else None


def probe_recorded(r):
    """A probe window that measured something: valid, or probes sent and none returned (100% loss)."""
    return bool(r.get('valid') or (r.get('missing_reason') == 'no_replies' and (r.get('values') or {}).get('sent')))


class TelemetryIndex:
    def __init__(self, telemetry_path):
        if 'ground_truth' in telemetry_path:
            raise LeakageError('features may not be built from the ground-truth file')
        self.probe = {u: Series() for u in UNDERLAYS}
        self.flow = {}
        self.port = {}
        self.policy = {c: Series() for c in CLASSES}
        self.policy_events = {c: [] for c in CLASSES}
        self.config = {}
        self.counts = {'records': 0, 'used': 0, 'schema_mismatch': 0}
        for r in iter_records(telemetry_path):           # rotated families, .gz, dedupe by rid
            self.counts['records'] += 1
            if r.get('schema', 1) != TELEMETRY_SCHEMA_VERSION:
                self.counts['schema_mismatch'] += 1
                continue
            if r.get('tier') not in ('E', 'P', 'C') or r.get('kind') not in ('sample', None):
                continue
            src = r['source']
            e = r.get('entity', {})
            if src in ('of_flow', 'of_port') and e.get('switch') not in ('sA', 'sB'):
                continue
            validate_record_tier(r)
            if r.get('t_avail') is None:
                continue
            self.counts['used'] += 1
            if src == 'probe':
                self.probe[e['underlay']].add(r)
            elif src == 'of_flow' and e.get('kind') in ('ingress', 'egress') and e.get('class') in CLASSES:
                self.flow.setdefault((e['switch'], e['class'], e['underlay'], e['kind']), Series()).add(r)
            elif src == 'of_port':
                self.port.setdefault((e['switch'], e['port_no']), Series()).add(r)
            elif src == 'controller' and e.get('item') == 'policy' and e.get('class') in CLASSES:
                self.policy[e['class']].add(r)
            elif src == 'event' and e.get('type') == 'policy_change':
                cls = r['values'].get('class')
                if cls in CLASSES:
                    self.policy_events[cls].append((r['t_end'], r['t_avail']))
            elif src == 'config':
                self.config[(e['underlay'], e['direction'])] = r
        for s in [*self.probe.values(), *self.flow.values(), *self.port.values(), *self.policy.values()]:
            s.finalize()

    # ------------------------------------------------------------------ controller view
    def policy_at(self, T, cls):
        r = self.policy[cls].latest(T, valid_only=False)
        if r is None:
            return None
        v = r['values']
        return {'desired': v.get('policy_underlay'), 'applied_sA': v.get('applied_underlay_sA'),
                'applied_sB': v.get('applied_underlay_sB'), 'applied': bool(v.get('policy_applied')),
                'since': v.get('seconds_since_policy_change'), 't_end': r['t_end'], 't_avail': r['t_avail']}

    def actual_underlay(self, T, cls):
        p = self.policy_at(T, cls)
        if p and p['applied'] and p['applied_sA'] == p['applied_sB'] and p['applied_sA'] in UNDERLAYS:
            return p['applied_sA']
        return None

    def policy_stable(self, cls, u, t0, t1):
        """Label-side check (not a feature): applied underlay == u for every controller record in [t0, t1]."""
        recs = [r for r in self.policy[cls].recs if t0 <= r['t_end'] <= t1]
        if not recs:
            return False
        return all(r['values'].get('policy_applied') and r['values'].get('applied_underlay_sA') == u
                   and r['values'].get('applied_underlay_sB') == u for r in recs)

    # ------------------------------------------------------------------ features
    def feature_vector(self, T, cls, u, lookbacks=(5, 10)):
        val, tm = {}, {}

        def put(name, value, rec_or_times):
            if name not in FEATURES:
                raise LeakageError('feature %s not in catalog' % name)
            if value is None or rec_or_times is None:
                val[name], tm[name] = None, None
                return
            t = rec_or_times if isinstance(rec_or_times, tuple) else (rec_or_times['t_end'], rec_or_times['t_avail'])
            val[name], tm[name] = value, t

        def span(recs):
            return (max(r['t_end'] for r in recs), max(r['t_avail'] for r in recs)) if recs else None

        # ---- probes of the actual underlay
        ps = self.probe[u]
        last = ps.latest(T)                              # latest window WITH replies: RTT, jitter, age
        lv = last['values'] if last else {}
        rec = ps.latest(T, pred=probe_recorded)          # latest RECORDED window (incl. 100% loss): loss
        rv = rec['values'] if rec else {}
        sent = rv.get('sent') or 0
        put('p_rtt_median_ms_last', lv.get('rtt_median_ms'), last)
        put('p_rtt_p95_ms_last', lv.get('rtt_p95_ms'), last)
        put('p_rtt_min_ms_last', lv.get('rtt_min_ms'), last)
        put('p_loss_fwd_ratio_last', (rv['lost_fwd'] / sent) if sent else None, rec)
        put('p_loss_rev_ratio_last', (rv['lost_rev'] / sent) if sent else None, rec)
        put('p_loss_unknown_ratio_last', (rv['lost_unknown'] / sent) if sent else None, rec)
        put('p_jitter_fwd_ms_last', lv.get('jitter_rfc3550_fwd_ms'), last)
        put('p_jitter_rev_ms_last', lv.get('jitter_rfc3550_rev_ms'), last)
        put('p_age_s', (T - last['t_end']) if last else None, last)
        for L in lookbacks:
            w = [r for r in ps.available(T, L) if r.get('valid')]
            meds = [(r['t_end'], r['values']['rtt_median_ms']) for r in w if r['values'].get('rtt_median_ms') is not None]
            if L in (5, 10):
                put('p_rtt_median_ms_mean_%d' % L, (sum(m for _, m in meds) / len(meds)) if meds else None, span(w))
            if L == 10:
                put('p_rtt_median_ms_max_10', max(m for _, m in meds) if meds else None, span(w))
                if len(meds) >= 3:
                    xs = [t for t, _ in meds]
                    ys = [m for _, m in meds]
                    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
                    den = sum((x - mx) ** 2 for x in xs)
                    put('p_rtt_median_ms_slope_10', (sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den)
                        if den else None, span(w))
                else:
                    put('p_rtt_median_ms_slope_10', None, None)
                allw = ps.available(T, L)
                s_tot = sum(r['values'].get('sent') or 0 for r in allw)
                lost = sum((r['values'].get('sent') or 0) - (r['values'].get('replies') or 0) for r in allw)
                put('p_loss_total_ratio_mean_10', (lost / s_tot) if s_tot else None, span(allw))
                jf = [r['values']['jitter_rfc3550_fwd_ms'] for r in w if r['values'].get('jitter_rfc3550_fwd_ms') is not None]
                put('p_jitter_fwd_ms_max_10', max(jf) if jf else None, span(w))
                put('p_windows_n_10', len(allw), (T, T) if allw or True else None)
        for x in UNDERLAYS:
            r = self.probe[x].latest(T)
            v = r['values'] if r else {}
            put('ctx_%s_rtt_median_ms_last' % x, v.get('rtt_median_ms'), r)
            r = self.probe[x].latest(T, pred=probe_recorded)
            v = r['values'] if r else {}
            put('ctx_%s_loss_total_ratio_last' % x,
                (((v.get('sent') or 0) - (v.get('replies') or 0)) / v['sent']) if v.get('sent') else None, r)

        # ---- edge flow counters (class rules by cookie)
        def flow_last(sw, c, field):
            s = self.flow.get((sw, c, u, 'ingress'))
            r = s.latest(T) if s else None
            return (r['values'].get(field), r) if r else (None, None)

        v, r = flow_last('sA', cls, 'rate_bps')
        put('f_class_ab_rate_bps_last', v, r)
        v, r = flow_last('sB', cls, 'rate_bps')
        put('f_class_ba_rate_bps_last', v, r)
        v, r = flow_last('sA', cls, 'pps')
        put('f_class_ab_pps_last', v, r)
        s = self.flow.get(('sA', cls, u, 'ingress'))
        w = [x for x in (s.available(T, 10) if s else []) if x.get('valid') and x['values'].get('rate_bps') is not None]
        put('f_class_ab_rate_bps_mean_10', (sum(x['values']['rate_bps'] for x in w) / len(w)) if w else None, span(w))
        other = [c for c in CLASSES if c != cls][0]
        ou = self.actual_underlay(T, other)
        if ou is None:
            put('f_other_ab_rate_bps_last', None, None)
        elif ou != u:
            pol = self.policy_at(T, other)
            put('f_other_ab_rate_bps_last', 0.0, (pol['t_end'], pol['t_avail']))
        else:
            so = self.flow.get(('sA', other, u, 'ingress'))
            ro = so.latest(T) if so else None
            put('f_other_ab_rate_bps_last', ro['values'].get('rate_bps') if ro else None, ro)

        # ---- edge port counters of the underlay
        pa = self.port.get(('sA', EDGE_PORT[u]))
        pb = self.port.get(('sB', EDGE_PORT[u]))
        ra = pa.latest(T) if pa else None
        rb = pb.latest(T) if pb else None
        put('port_ab_tx_rate_bps_last', ra['values'].get('tx_rate_bps') if ra else None, ra)
        put('port_ba_tx_rate_bps_last', rb['values'].get('tx_rate_bps') if rb else None, rb)
        w = [x for x in (pa.available(T, 10) if pa else []) if x.get('valid')]
        put('port_ab_tx_rate_bps_mean_10', (sum(x['values']['tx_rate_bps'] for x in w) / len(w)) if w else None, span(w))
        put('port_ab_tx_dropped_delta_last', ra['values'].get('delta_tx_dropped') if ra else None, ra)
        cfg_ab = self.config.get((u, 'AB'))
        cfg_ba = self.config.get((u, 'BA'))
        put('cfg_contract_rate_ab_mbit', cfg_ab['values']['contract_rate_mbit'] if cfg_ab and cfg_ab['t_avail'] <= T else None,
            cfg_ab if cfg_ab and cfg_ab['t_avail'] <= T else None)
        put('cfg_contract_rate_ba_mbit', cfg_ba['values']['contract_rate_mbit'] if cfg_ba and cfg_ba['t_avail'] <= T else None,
            cfg_ba if cfg_ba and cfg_ba['t_avail'] <= T else None)
        if val.get('port_ab_tx_rate_bps_last') is not None and val.get('cfg_contract_rate_ab_mbit'):
            put('port_ab_util_ratio_last', val['port_ab_tx_rate_bps_last'] / (val['cfg_contract_rate_ab_mbit'] * 1e6),
                (max(tm['port_ab_tx_rate_bps_last'][0], tm['cfg_contract_rate_ab_mbit'][0]),
                 max(tm['port_ab_tx_rate_bps_last'][1], tm['cfg_contract_rate_ab_mbit'][1])))
        else:
            put('port_ab_util_ratio_last', None, None)

        # ---- controller
        pol = self.policy_at(T, cls)
        put('c_policy_applied', (1 if pol['applied'] else 0) if pol else None,
            (pol['t_end'], pol['t_avail']) if pol else None)
        put('c_seconds_since_policy_change', pol['since'] if pol and pol['since'] is not None else None,
            (pol['t_end'], pol['t_avail']) if pol and pol['since'] is not None else None)
        ev = [(te, ta) for te, ta in self.policy_events[cls] if ta <= T and te <= T and te > T - 60]
        put('c_policy_changes_60', len(ev), (max(x[0] for x in ev), max(x[1] for x in ev)) if ev else (T, T))

        validate_feature_times(T, tm)
        missing = sorted(n for n in FEATURES if val.get(n) is None)
        return val, tm, missing
