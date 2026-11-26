#!/usr/bin/python3
"""Approved Phase 1 topology: 8 switches, 8 hosts, 17 links (PHASE1_TOPOLOGY_DESIGN.md rev. 3).

 hAv ─┐                                                    ┌─ hBv
 hAb ─┼─ sA ──┬── uMa ══ MPLS-like bottleneck ══ uMb ──┬── sB ─┼─ hBb
 hAp ─┘       ├── uIa ══ Internet-like bottleneck ═ uIb ──┤      └─ hBp
              │    xIa ─────── cross-traffic ──────▶ xIb   │
              └── uLa ══ LTE-like bottleneck ══ uLb ──┘

Use only with controller/sdwan_controller.py: the three underlays form loops,
so there is no flooding; all forwarding is explicit.

Interactive use (Ryu must be running):
  sudo /usr/bin/python3 -B /home/yazdan/Downloads/mpls/topology/sdwan_topo.py [--no-tc]
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mininet.topo import Topo  # noqa: E402

import underlays as U  # noqa: E402


class SdwanTopo(Topo):
    def build(self):
        sw = {}
        for name, dpid in U.DPIDS.items():
            sw[name] = self.addSwitch(name, dpid='%016x' % dpid)
        for u in U.UNDERLAYS:
            a, b = U.transit(u, 'a'), U.transit(u, 'b')
            p = U.EDGE_UNDERLAY_PORT[u]
            self.addLink(sw['sA'], sw[a], port1=p, port2=U.TRANSIT_EDGE_PORT)
            self.addLink(sw[a], sw[b], port1=U.TRANSIT_BOTTLENECK_PORT,
                         port2=U.TRANSIT_BOTTLENECK_PORT)
            self.addLink(sw[b], sw['sB'], port1=U.TRANSIT_EDGE_PORT, port2=p)
        for name in sorted(U.HOSTS):
            ip, s, port, _ = U.HOSTS[name]
            h = self.addHost(name, ip=ip + '/24')
            self.addLink(h, sw[s], port2=port)


topos = {'sdwan': (lambda: SdwanTopo())}


def build_net(controller_ip='127.0.0.1', controller_port=6653):
    from functools import partial
    from mininet.net import Mininet
    from mininet.node import OVSSwitch, RemoteController
    switch = partial(OVSSwitch, protocols='OpenFlow13', failMode='secure')
    controller = partial(RemoteController, ip=controller_ip, port=controller_port)
    return Mininet(topo=SdwanTopo(), switch=switch, controller=controller,
                   autoSetMacs=True, build=False)


def stop_net(net):
    """net.stop() plus termination of RemoteController helper shells.

    In Mininet 2.3.0.dev6 RemoteController.stop() is overridden to do nothing, so its
    'mininet:c0' shell survives net.stop() until the parent process exits
    (Phase 1 validation run 2 finding). Node.terminate() ends it explicitly.
    """
    net.stop()
    for c in net.controllers:
        try:
            c.terminate()
        except Exception:
            pass


def main():
    from mininet.cli import CLI
    from mininet.log import info, setLogLevel
    ap = argparse.ArgumentParser()
    ap.add_argument('--ip', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=6653)
    ap.add_argument('--no-tc', action='store_true', help='do not apply the nominal tc profile')
    a = ap.parse_args()
    setLogLevel('info')
    net = build_net(a.ip, a.port)
    try:
        net.build()
        net.start()
        net.waitConnected(timeout=20)
        net.staticArp()
        if not a.no_tc:
            U.apply_profile()
            U.apply_cross_release(net)
            info('*** Nominal tc profile (P2 placement) applied\n')
        CLI(net)
    finally:
        U.clear_all()
        stop_net(net)


if __name__ == '__main__':
    main()
