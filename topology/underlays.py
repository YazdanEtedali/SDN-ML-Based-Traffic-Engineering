"""Underlay definitions and the two-stage tc configuration (approved design rev. 3).

Single source of truth for topology names, ports, addresses and the APPROVED
initial experimental parameters (PHASE1_TOPOLOGY_DESIGN.md §5.1, D4/D11).
These are initial experimental parameters, not validated real-world values.
Do not change them without updating the design document.

Stage placement P2 (approved 2026-11-15 subject to validation; see PHASE1_TOPOLOGY_DESIGN.md §5.2):
Per underlay X (M, I, L) and per direction:
  A->B  stage 2 (netem: one-way base delay [+ scenario impairments]) on sA-eth1X egress (edge->transit)
        stage 1 (bottleneck: HTB rate + bfifo buffer)                  on uXa-eth2 egress
  B->A  stage 2 on sB-eth1X egress, stage 1 on uXb-eth2 egress
  cross-traffic (Internet-like): netem delay 1 ms on xIa-eth0 / xIb-eth0 egress, then it shares
        the uIa-eth2 / uIb-eth2 stage-1 bottleneck.
netem must come BEFORE the bottleneck with a NON-ZERO delay: netem releases each packet from the
sending socket, otherwise the sender's socket accounting (UDP send buffer, TCP Small Queues)
throttles it at the bottleneck queue and deep buffers never fill (Phase 2 finding, P0 placement).
"""

import subprocess

UNDERLAYS = {
    # id: name, short, numeric code (cookies/dpids)
    'M': {'name': 'MPLS-like', 'code': 1},
    'I': {'name': 'Internet-like', 'code': 2},
    'L': {'name': 'LTE-like', 'code': 3},
}

# APPROVED initial experimental parameters (design §5.1). rate in Mbit/s, buffer in bytes,
# one-way base delay in ms (base RTT 20 / 40 / 60 ms, split equally per direction).
NOMINAL = {
    'M': {'AB': {'rate_mbit': 10.0, 'buffer_bytes': 25000, 'delay_ms': 10.0},
          'BA': {'rate_mbit': 10.0, 'buffer_bytes': 25000, 'delay_ms': 10.0}},
    'I': {'AB': {'rate_mbit': 20.0, 'buffer_bytes': 250000, 'delay_ms': 20.0},
          'BA': {'rate_mbit': 20.0, 'buffer_bytes': 250000, 'delay_ms': 20.0}},
    'L': {'AB': {'rate_mbit': 10.0, 'buffer_bytes': 250000, 'delay_ms': 30.0},
          'BA': {'rate_mbit': 5.0, 'buffer_bytes': 125000, 'delay_ms': 30.0}},
}
# LTE-like capacity trace ranges (design §5.1), used by later scenario traces.
LTE_TRACE_RANGE_MBIT = {'AB': (3.0, 15.0), 'BA': (1.5, 7.5)}
# Not set in the nominal profile (no approved values yet; Phase 2 scenario parameters):
#   LTE-like netem slot parameters, per-underlay random loss.

HTB_QUANTUM = 1514
HTB_BURST = '15k'          # > rate/HZ for every configured rate (HZ=250)
NETEM_LIMIT = 1000         # packets in the stage-2 delay line (not the bottleneck buffer)

# ---------------------------------------------------------------- naming / ports
EDGE = {'A': 'sA', 'B': 'sB'}
DPIDS = {'sA': 0x1, 'sB': 0x2, 'uMa': 0x11, 'uMb': 0x12,
         'uIa': 0x21, 'uIb': 0x22, 'uLa': 0x31, 'uLb': 0x32}
EDGE_UNDERLAY_PORT = {'M': 11, 'I': 12, 'L': 13}       # on sA and sB
TRANSIT_EDGE_PORT, TRANSIT_BOTTLENECK_PORT, TRANSIT_CROSS_PORT = 1, 2, 3

HOSTS = {  # name: (ip, switch, port, role)
    'hAv': ('10.0.0.11', 'sA', 1, 'voip'),
    'hAb': ('10.0.0.12', 'sA', 2, 'bulk'),
    'hAp': ('10.0.0.13', 'sA', 3, 'probe'),
    'hBv': ('10.0.0.21', 'sB', 1, 'voip'),
    'hBb': ('10.0.0.22', 'sB', 2, 'bulk'),
    'hBp': ('10.0.0.23', 'sB', 3, 'probe'),
    'xIa': ('10.0.0.31', 'uIa', 3, 'cross'),
    'xIb': ('10.0.0.32', 'uIb', 3, 'cross'),
}
CLASS_HOSTS = {'voip': ('hAv', 'hBv'), 'bulk': ('hAb', 'hBb')}
PROBE_PORTS = {'M': 7001, 'I': 7002, 'L': 7003}


def transit(u, side):
    return 'u%s%s' % (u, side.lower())


def stage_ifaces(u, direction):
    """Return (stage1_bottleneck_iface, stage2_netem_iface) for underlay u, direction 'AB'/'BA' (P2).

    Packet order per direction: stage 2 (edge egress) first, then stage 1 (bottleneck egress).
    """
    a, b = transit(u, 'a'), transit(u, 'b')
    ep = EDGE_UNDERLAY_PORT[u]
    if direction == 'AB':
        return '%s-eth%d' % (a, TRANSIT_BOTTLENECK_PORT), 'sA-eth%d' % ep
    return '%s-eth%d' % (b, TRANSIT_BOTTLENECK_PORT), 'sB-eth%d' % ep


# Cross-traffic release point (P2): a small non-zero netem delay on each cross host's own
# interface, so cross-traffic reaches the shared bottleneck detached from its socket.
CROSS_RELEASE = {'xIa': 'xIa-eth0', 'xIb': 'xIb-eth0'}
CROSS_RELEASE_DELAY_MS = 1.0


def all_stage_ifaces():
    return sorted({i for u in UNDERLAYS for d in ('AB', 'BA') for i in stage_ifaces(u, d)})


# ---------------------------------------------------------------- tc commands
def _sh(cmd):
    p = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    return p.returncode, p.stdout.strip()


def stage1_cmds(iface, rate_mbit, buffer_bytes):
    r = '%gmbit' % rate_mbit
    return ['tc qdisc add dev %s root handle 1: htb default 10' % iface,
            'tc class add dev %s parent 1: classid 1:10 htb rate %s ceil %s quantum %d '
            'burst %s cburst %s' % (iface, r, r, HTB_QUANTUM, HTB_BURST, HTB_BURST),
            'tc qdisc add dev %s parent 1:10 handle 10: bfifo limit %d' % (iface, buffer_bytes)]


def stage2_cmd(iface, delay_ms, extra=''):
    if not delay_ms > 0:
        # P2 requirement: netem only releases packets from their socket with a non-zero delay.
        raise ValueError('stage-2 delay must be > 0 ms (got %r) on %s' % (delay_ms, iface))
    return 'tc qdisc add dev %s root handle 1: netem delay %gms %s limit %d' % (
        iface, delay_ms, extra.strip(), NETEM_LIMIT)


def clear(iface):
    _sh('tc qdisc del dev %s root' % iface)


def apply_profile(profile=None, log=None):
    """Apply a full profile {u: {dir: params}}; returns list of (cmd, rc, out)."""
    profile = profile or NOMINAL
    done = []
    for u, dirs in profile.items():
        for d, p in dirs.items():
            s1, s2 = stage_ifaces(u, d)
            clear(s1)
            clear(s2)
            cmds = stage1_cmds(s1, p['rate_mbit'], p['buffer_bytes']) + \
                [stage2_cmd(s2, p['delay_ms'], p.get('netem_extra', ''))]
            for c in cmds:
                rc, out = _sh(c)
                done.append((c, rc, out))
                if log:
                    log(c, rc, out)
                if rc:
                    raise RuntimeError('tc failed: %s -> %s' % (c, out))
    return done


def set_stage2(u, direction, delay_ms, extra=''):
    """Replace stage-2 netem of one underlay/direction (scenario or test impairment)."""
    if not delay_ms > 0:
        raise ValueError('stage-2 delay must be > 0 ms (P2 requirement)')
    _, s2 = stage_ifaces(u, direction)
    rc, out = _sh('tc qdisc change dev %s root handle 1: netem delay %gms %s limit %d'
                  % (s2, delay_ms, extra.strip(), NETEM_LIMIT))
    if rc:
        raise RuntimeError('tc change failed on %s: %s' % (s2, out))
    return s2


def set_rate(u, direction, rate_mbit):
    """Change the stage-1 bottleneck rate (e.g. LTE-like capacity trace)."""
    s1, _ = stage_ifaces(u, direction)
    r = '%gmbit' % rate_mbit
    rc, out = _sh('tc class change dev %s parent 1: classid 1:10 htb rate %s ceil %s '
                  'quantum %d burst %s cburst %s' % (s1, r, r, HTB_QUANTUM, HTB_BURST, HTB_BURST))
    if rc:
        raise RuntimeError('tc class change failed on %s: %s' % (s1, out))
    return s1


def apply_cross_release(net):
    """Install the cross-traffic release netem inside the cross hosts' namespaces."""
    out = {}
    for h, intf in CROSS_RELEASE.items():
        net[h].cmd('tc qdisc del dev %s root' % intf)
        r = net[h].cmd('tc qdisc add dev %s root netem delay %gms limit %d; echo rc=$?'
                       % (intf, CROSS_RELEASE_DELAY_MS, NETEM_LIMIT))
        if 'rc=0' not in r:
            raise RuntimeError('cross release netem failed on %s: %s' % (intf, r))
        out[intf] = net[h].cmd('tc qdisc show dev %s' % intf).strip()
    return out


def clear_all():
    for i in all_stage_ifaces():
        clear(i)


def show_all():
    return {i: _sh('tc qdisc show dev %s' % i)[1] for i in all_stage_ifaces()}


def stats(iface):
    return _sh('tc -s qdisc show dev %s' % iface)[1]
