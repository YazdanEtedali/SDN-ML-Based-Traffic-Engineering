"""Cumulative-counter delta logic (pure functions; unit-tested).

Interval is taken from the switch-reported duration (flows and ports in OF1.3), so collector
timing jitter does not distort rates. Never returns a negative or zero-filled delta.
"""

GAP_FACTOR = 2.5


def dur_ns(row):
    return int(row['dur_s']) * 1_000_000_000 + int(row['dur_ns'])


def counter_delta(prev, cur, fields, nominal_interval_s, t_prev=None, t_cur=None):
    """Return (values, valid, reason, flags) for one identity.

    prev / cur: dicts with the cumulative `fields` and dur_s/dur_ns (prev may be None).
    reason: None | 'first_sample' | 'counter_reset' | 'zero_interval'
    flags:  ['gap'] if the samples are further apart than GAP_FACTOR * nominal interval.
    """
    values = {f: cur[f] for f in fields}
    if prev is None:
        return values, False, 'first_sample', []
    d_ns = dur_ns(cur) - dur_ns(prev)
    if d_ns < 0 or any(cur[f] < prev[f] for f in fields):
        return values, False, 'counter_reset', []
    if d_ns == 0:
        # Same switch timestamp (duplicate sample) or duration not advancing.
        if t_prev is not None and t_cur is not None and t_cur > t_prev:
            d_ns = int((t_cur - t_prev) * 1e9)       # fall back to reply times, flagged
            flags = ['interval_from_reply_time']
        else:
            return values, False, 'zero_interval', []
    else:
        flags = []
    dt = d_ns / 1e9
    for f in fields:
        values['delta_' + f] = cur[f] - prev[f]
    if 'bytes' in fields:
        values['rate_bps'] = (cur['bytes'] - prev['bytes']) * 8 / dt
    for f in ('rx_bytes', 'tx_bytes'):
        if f in fields:
            values[f.split('_')[0] + '_rate_bps'] = (cur[f] - prev[f]) * 8 / dt
    if 'packets' in fields:
        values['pps'] = (cur['packets'] - prev['packets']) / dt
    values['interval_s'] = dt
    if dt > GAP_FACTOR * nominal_interval_s:
        flags.append('gap')
    return values, True, None, flags


def flow_key(switch, row):
    m = row.get('match', {})
    return '%s|%x|%d|%s' % (switch, row['cookie'], row['priority'],
                            ','.join('%s=%s' % (k, m[k]) for k in sorted(m)))


def expired_keys(prev_keys, cur_keys):
    """Identities present before but absent from a complete new reply."""
    return sorted(set(prev_keys) - set(cur_keys))
