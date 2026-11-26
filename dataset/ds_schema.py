"""Dataset feature/label schema and validators (module ds_schema; DATASET_SCHEMA.md mirrors it).

Every feature: name, definition, unit, source, tier, observed/derived, required/optional.
Validation rejects (LeakageError): unknown names, forbidden patterns, tiers other than E/P/C,
and any feature value whose measurement or availability time is after the decision time.
"""

import importlib.util
import os
import re

# Share the LeakageError class with telemetry/schema.py (loaded by path: the module names differ).
_tp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'telemetry', 'schema.py')
_spec = importlib.util.spec_from_file_location('telemetry_schema', _tp)
_tschema = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_tschema)
LeakageError = _tschema.LeakageError

SCHEMA_VERSION = 1
# Version of the feature DEFINITIONS (meaning), part of the dataset id. Changes:
#   2 (2026-11-16): probe loss features (p_loss_*_last, ctx_*_loss_total_ratio_last) use the latest RECORDED
#     window, including 100%-loss (no_replies) windows; RTT/jitter/age still use the latest window with replies.
FEATURE_DEFINITIONS_VERSION = 2
ALLOWED_TIERS = {'E', 'P', 'C'}
UNDERLAYS = ('M', 'I', 'L')
CLASSES = ('voip', 'bulk')


def F(name, definition, unit, source, tier, kind, required=False):
    return name, {'definition': definition, 'unit': unit, 'source': source, 'tier': tier,
                  'kind': kind, 'required': required}


_FEATURES = [
    F('p_rtt_median_ms_last', 'median probe RTT, latest window with replies', 'ms', 'probe', 'P', 'observed', True),
    F('p_rtt_p95_ms_last', 'p95 probe RTT, latest window with replies', 'ms', 'probe', 'P', 'observed'),
    F('p_rtt_min_ms_last', 'min probe RTT, latest window with replies', 'ms', 'probe', 'P', 'observed'),
    F('p_loss_fwd_ratio_last', 'lost_fwd/sent, latest recorded window incl. 100%-loss windows (A->B)', 'ratio', 'probe', 'P', 'derived', True),
    F('p_loss_rev_ratio_last', 'lost_rev/sent, latest recorded window incl. 100%-loss windows (B->A)', 'ratio', 'probe', 'P', 'derived', True),
    F('p_loss_unknown_ratio_last', 'lost_unknown/sent, latest recorded window (1.0 when no probe returned)', 'ratio', 'probe', 'P', 'derived'),
    F('p_jitter_fwd_ms_last', 'RFC 3550 interarrival jitter estimator, forward', 'ms', 'probe', 'P', 'observed'),
    F('p_jitter_rev_ms_last', 'RFC 3550 interarrival jitter estimator, reverse', 'ms', 'probe', 'P', 'observed'),
    F('p_age_s', 'T - t_meas of the latest probe window with replies (grows during total loss)', 's', 'probe', 'P', 'derived', True),
    F('p_rtt_median_ms_mean_5', 'mean of window median RTT over 5 s lookback', 'ms', 'probe', 'P', 'derived'),
    F('p_rtt_median_ms_mean_10', 'mean of window median RTT over 10 s lookback', 'ms', 'probe', 'P', 'derived'),
    F('p_rtt_median_ms_max_10', 'max of window median RTT over 10 s', 'ms', 'probe', 'P', 'derived'),
    F('p_rtt_median_ms_slope_10', 'least-squares slope of window median RTT over 10 s', 'ms/s', 'probe', 'P', 'derived'),
    F('p_loss_total_ratio_mean_10', 'sum(sent-replies)/sum(sent) over 10 s', 'ratio', 'probe', 'P', 'derived'),
    F('p_jitter_fwd_ms_max_10', 'max forward RFC 3550 J over 10 s', 'ms', 'probe', 'P', 'derived'),
    F('p_windows_n_10', 'number of available probe windows over 10 s', 'count', 'probe', 'P', 'derived'),
    F('f_class_ab_rate_bps_last', 'rate of sA ingress rule of (class, underlay)', 'bit/s', 'of_flow', 'E', 'derived'),
    F('f_class_ba_rate_bps_last', 'rate of sB ingress rule of (class, underlay)', 'bit/s', 'of_flow', 'E', 'derived'),
    F('f_class_ab_rate_bps_mean_10', 'mean of f_class_ab_rate_bps over 10 s', 'bit/s', 'of_flow', 'E', 'derived'),
    F('f_class_ab_pps_last', 'packets/s of sA ingress rule of (class, underlay)', 'pkt/s', 'of_flow', 'E', 'derived'),
    F('f_other_ab_rate_bps_last', 'sA ingress rate of the other class if it is on the same underlay, '
      '0 if controller shows it elsewhere, null if unknown', 'bit/s', 'of_flow', 'E', 'derived'),
    F('port_ab_tx_rate_bps_last', 'tx rate of sA underlay port (A->B into the underlay)', 'bit/s', 'of_port', 'E',
      'derived', True),
    F('port_ba_tx_rate_bps_last', 'tx rate of sB underlay port (B->A)', 'bit/s', 'of_port', 'E', 'derived'),
    F('port_ab_tx_rate_bps_mean_10', 'mean of port_ab_tx_rate_bps over 10 s', 'bit/s', 'of_port', 'E', 'derived'),
    F('port_ab_util_ratio_last', 'port_ab_tx_rate_bps_last / contracted A->B rate', 'ratio', 'of_port', 'E', 'derived'),
    F('port_ab_tx_dropped_delta_last', 'tx drops at the sA underlay port, latest interval', 'pkts', 'of_port', 'E',
      'observed'),
    F('c_seconds_since_policy_change', 'time since the last policy change of the class', 's', 'controller', 'C',
      'derived'),
    F('c_policy_changes_60', 'policy_change events of the class in the last 60 s', 'count', 'event', 'C', 'derived'),
    F('c_policy_applied', 'class policy confirmed applied on both edges', 'bool', 'controller', 'C', 'observed', True),
    F('cfg_contract_rate_ab_mbit', 'contracted (nominal) A->B rate of the underlay', 'Mbit/s', 'config', 'E',
      'observed', True),
    F('cfg_contract_rate_ba_mbit', 'contracted (nominal) B->A rate of the underlay', 'Mbit/s', 'config', 'E',
      'observed', True),
]
for _u in UNDERLAYS:
    _FEATURES.append(F('ctx_%s_rtt_median_ms_last' % _u, 'latest probe RTT median of underlay %s (context)' % _u,
                       'ms', 'probe', 'P', 'observed'))
    _FEATURES.append(F('ctx_%s_loss_total_ratio_last' % _u, 'total probe loss ratio of underlay %s, latest recorded window incl. 100%%-loss windows' % _u,
                       'ratio', 'probe', 'P', 'derived'))

FEATURES = dict(_FEATURES)
REQUIRED = [n for n, m in FEATURES.items() if m['required']]

# Patterns that must never appear as feature names (DATASET_SCHEMA.md §3).
FORBIDDEN = [r'backlog', r'qdisc', r'bfifo', r'htb', r'netem', r'cross', r'xI[ab]', r'true_capacity',
             r'actual_rate', r'trace', r'buffer', r'scenario', r'family', r'seed', r'impair', r'run_id',
             r'segment', r'demand', r'sla', r'label', r'violation', r'^u[MIL][ab]', r'transit', r'gt_',
             r'cpu', r'mem', r'goodput', r'voip_rx', r'bulk_rx', r'time_of_day', r'hour']
_FORBIDDEN_RE = re.compile('|'.join(FORBIDDEN), re.IGNORECASE)

LABEL_FIELDS = ['label_window', 'horizon_s', 'sla_violation', 'label_reason', 'violated', 'thresholds_version',
                'thresholds_status']


def validate_feature_names(names):
    """Raise LeakageError unless every name is a catalogued, allowed-tier, non-forbidden feature."""
    bad = []
    for n in names:
        if _FORBIDDEN_RE.search(n):
            bad.append((n, 'forbidden pattern'))
        elif n not in FEATURES:
            bad.append((n, 'not in feature catalog'))
        elif FEATURES[n]['tier'] not in ALLOWED_TIERS:
            bad.append((n, 'tier %s not allowed' % FEATURES[n]['tier']))
    if bad:
        raise LeakageError('rejected feature columns: %s' % bad)
    return True


def validate_record_tier(rec):
    """Only E/P/C telemetry records may feed features; transit OpenFlow records are tier G."""
    if rec.get('tier') not in ALLOWED_TIERS:
        raise LeakageError('record tier %s may not feed features (source %s)' % (rec.get('tier'), rec.get('source')))
    if rec.get('source') in ('of_flow', 'of_port') and rec.get('entity', {}).get('switch') not in ('sA', 'sB', None):
        raise LeakageError('transit-switch OpenFlow record offered as feature input')
    return True


def validate_feature_times(T, feature_time):
    """Every present feature must have t_meas <= T and t_avail <= T."""
    late = [(n, tt) for n, tt in feature_time.items()
            if tt is not None and (tt[0] > T + 1e-9 or tt[1] > T + 1e-9)]
    if late:
        raise LeakageError('future data at T=%.3f: %s' % (T, late[:5]))
    return True


# Fail at import time if a catalogued name would itself be rejected.
validate_feature_names(FEATURES)
