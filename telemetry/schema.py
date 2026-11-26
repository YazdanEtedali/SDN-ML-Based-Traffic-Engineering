"""Telemetry schema: tiers, metric catalog, cookie decoding, feature-column validation.

Tiers (TELEMETRY_DESIGN.md §7):
  E edge passive (allowed)   P probe (allowed)   C controller state (allowed)
  O overhead (not a feature) G ground truth (never a feature)   L labels/outcomes (never a feature)

Feature column naming used by snapshot.py:  "<tier>|<source>|<entity-key>|<metric>"
"""

SCHEMA_VERSION = 1
FEATURE_TIERS = {'E', 'P', 'C'}
FORBIDDEN_TIERS = {'G', 'L', 'O'}
EDGE_SWITCHES = {'sA', 'sB'}

# source -> {metric: unit}; the tier is carried by each record (edge vs transit decides E vs G).
METRICS = {
    'probe': {'sent': 'pkts', 'replies': 'pkts', 'lost_fwd': 'pkts', 'lost_rev': 'pkts',
              'lost_unknown': 'pkts', 'loss_rtt_ratio': 'ratio', 'n_rtt': 'count',
              'rtt_min_ms': 'ms', 'rtt_median_ms': 'ms', 'rtt_mean_ms': 'ms', 'rtt_p95_ms': 'ms',
              'rtt_max_ms': 'ms', 'jitter_rfc3550_fwd_ms': 'ms (RFC 3550 estimator)',
              'jitter_rfc3550_rev_ms': 'ms (RFC 3550 estimator)'},
    'of_flow': {'packets': 'pkts (cum)', 'bytes': 'bytes (cum)', 'delta_packets': 'pkts',
                'delta_bytes': 'bytes', 'rate_bps': 'bit/s', 'pps': 'pkt/s', 'interval_s': 's',
                'duration_s': 's'},
    'of_port': {'rx_packets': 'pkts (cum)', 'tx_packets': 'pkts (cum)', 'rx_bytes': 'bytes (cum)',
                'tx_bytes': 'bytes (cum)', 'rx_dropped': 'pkts (cum)', 'tx_dropped': 'pkts (cum)',
                'rx_errors': 'pkts (cum)', 'tx_errors': 'pkts (cum)', 'delta_rx_packets': 'pkts',
                'delta_tx_packets': 'pkts', 'delta_rx_bytes': 'bytes', 'delta_tx_bytes': 'bytes',
                'delta_rx_dropped': 'pkts', 'delta_tx_dropped': 'pkts', 'delta_rx_errors': 'pkts',
                'delta_tx_errors': 'pkts', 'rx_rate_bps': 'bit/s', 'tx_rate_bps': 'bit/s',
                'interval_s': 's', 'rx_unclassified_bytes': 'bytes (approx.)'},
    'controller': {'connected_switches': 'count', 'policy_underlay': 'enum M/I/L',
                   'migrations_total': 'count', 'packet_in_total': 'count (cum)',
                   'ofp_errors_total': 'count (cum)', 'seconds_since_policy_change': 's',
                   'applied_underlay_sA': 'enum M/I/L (confirmed by barrier + read-back)',
                   'applied_underlay_sB': 'enum M/I/L (confirmed by barrier + read-back)',
                   'policy_applied': 'bool (desired == applied on both edges)',
                   'policy_consistent': 'bool', 'reconciliations_total': 'count (cum)',
                   'reconcile_installed_total': 'rules (cum)', 'reconcile_removed_total': 'rules (cum)',
                   'reconcile_failed_total': 'count (cum)'},
    'config': {'contract_rate_mbit': 'Mbit/s', 'contract_buffer_bytes': 'bytes',
               'contract_base_rtt_ms': 'ms', 'relative_cost': 'unitless (provisional, D9)'},
}

UNDERLAY_CODE = {1: 'M', 2: 'I', 3: 'L'}
CLASS_CODE = {0: None, 1: 'voip', 2: 'bulk', 3: 'probe', 4: 'cross'}
KIND_CODE = {1: 'ingress', 2: 'egress', 3: 'transit', 4: 'noise_drop', 5: 'table_miss', 6: 'probe'}
EDGE_PORT_UNDERLAY = {11: 'M', 12: 'I', 13: 'L'}
EDGE_PORT_HOST = {1: 'voip', 2: 'bulk', 3: 'probe'}


class LeakageError(ValueError):
    """Raised when prohibited (ground-truth, label, overhead or future) data would enter features."""


def tier_for_switch(switch):
    return 'E' if switch in EDGE_SWITCHES else 'G'


def decode_cookie(ck, switch=None, match=None):
    """Decode the 0x5D cookie layout into class / underlay / kind / direction."""
    if ck >> 56 != 0x5D:
        return {'class': None, 'underlay': None, 'kind': 'foreign', 'direction': None}
    cls = CLASS_CODE.get((ck >> 48) & 0xFF)
    und = UNDERLAY_CODE.get((ck >> 40) & 0xFF)
    kind = KIND_CODE.get((ck >> 32) & 0xFF, 'unknown')
    ident = ck & 0xFFFFFFFF
    if kind == 'noise_drop':
        kind = {1: 'noise_drop_ipv6', 2: 'noise_drop_ipv4_mdns'}.get(ident, kind)
    direction = None
    if switch in ('sA', 'sB') and kind in ('ingress', 'egress'):
        # ingress at sA and egress at sB carry A->B; the mirror carries B->A.
        direction = 'AB' if (switch == 'sA') == (kind == 'ingress') else 'BA'
    elif kind == 'probe' and match:
        direction = 'AB' if 'udp_dst' in match else 'BA'
    return {'class': cls, 'underlay': und, 'kind': kind, 'direction': direction}


def port_entity(switch, port_no):
    e = {'switch': switch, 'port_no': port_no}
    if switch in EDGE_SWITCHES:
        if port_no in EDGE_PORT_UNDERLAY:
            e.update(role='underlay', underlay=EDGE_PORT_UNDERLAY[port_no])
        elif port_no in EDGE_PORT_HOST:
            e.update(role='host', host_class=EDGE_PORT_HOST[port_no])
        else:
            e.update(role='local')
    else:
        e.update(role={1: 'transit_edge', 2: 'bottleneck', 3: 'cross_host'}.get(port_no, 'local'))
    return e


def column_name(tier, source, entity_key, metric):
    return '%s|%s|%s|%s' % (tier, source, entity_key, metric)


def assert_feature_columns(columns):
    """Reject any column that is not an allowed-tier, known metric. Raises LeakageError."""
    bad = []
    for c in columns:
        base = c[:-len('__missing')] if c.endswith('__missing') else \
            (c[:-len('__age_s')] if c.endswith('__age_s') else c)
        parts = base.split('|')
        if len(parts) != 4:
            bad.append((c, 'malformed'))
            continue
        tier, source, _, metric = parts
        if tier in FORBIDDEN_TIERS:
            bad.append((c, 'forbidden tier %s' % tier))
        elif tier not in FEATURE_TIERS:
            bad.append((c, 'unknown tier %s' % tier))
        elif source not in METRICS or metric not in METRICS[source]:
            bad.append((c, 'unknown metric %s.%s' % (source, metric)))
        elif source in ('of_flow', 'of_port') and tier != 'E':
            bad.append((c, 'OpenFlow counters must be edge tier E'))
    if bad:
        raise LeakageError('prohibited feature columns: %s' % bad)
    return True
