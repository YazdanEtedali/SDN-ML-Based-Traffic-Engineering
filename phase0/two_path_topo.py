#!/usr/bin/python3
"""Phase 0 two-path test topology (migration feasibility only).

    h1 --+                       +-- h2
         s1 ==== path 1 ==== s2
    h3 --+  ==== path 2 ====     +-- h4

Two parallel s1-s2 links form an L2 loop, so this topology must only be used
with phase0/path_migration_app.py, which installs explicit per-path rules and
never floods. It is NOT the final three-underlay topology.

Fixed port numbers (the Ryu app relies on them):
  s1: 1=h1, 2=path1, 3=path2, 4=h3        s2: 1=h2, 2=path1, 3=path2, 4=h4
  path1 interfaces: s1-eth2 <-> s2-eth2   path2 interfaces: s1-eth3 <-> s2-eth3
"""

from mininet.topo import Topo

HOSTS = {  # name: (ip, switch, switch port)
    'h1': ('10.0.0.1', 's1', 1),
    'h2': ('10.0.0.2', 's2', 1),
    'h3': ('10.0.0.3', 's1', 4),
    'h4': ('10.0.0.4', 's2', 4),
}
PATH_PORTS = {1: 2, 2: 3}   # path id -> port number on both switches


class TwoPathTopo(Topo):
    def build(self):
        s1 = self.addSwitch('s1', dpid='0000000000000001')
        s2 = self.addSwitch('s2', dpid='0000000000000002')
        sw = {'s1': s1, 's2': s2}
        # Inter-switch links first so path ports get numbers 2 and 3.
        for path_id in sorted(PATH_PORTS):
            p = PATH_PORTS[path_id]
            self.addLink(s1, s2, port1=p, port2=p)
        for name in sorted(HOSTS):
            ip, s, port = HOSTS[name]
            h = self.addHost(name, ip=ip + '/24')
            self.addLink(h, sw[s], port2=port)


topos = {'twopath': (lambda: TwoPathTopo())}
