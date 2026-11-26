#!/usr/bin/python3
"""Phase 0 Mininet topology: h1 - s1 - s2 - h2, remote Ryu controller, OpenFlow 1.3.

Feasibility code only. This is NOT the final three-underlay research topology.

Two ways to run it (both use the Python 3 Mininet 2.3.0.dev6 in /usr/local):

  1) Standalone (recommended):
       sudo /usr/bin/python3 /home/yazdan/Downloads/mpls/phase0/two_switch_topo.py [--ip 127.0.0.1] [--port 6653]

  2) Through the preferred mn executable:
       sudo /usr/local/bin/mn --custom /home/yazdan/Downloads/mpls/phase0/two_switch_topo.py --topo twoswitch \
            --controller remote,ip=127.0.0.1,port=6653 \
            --switch ovsk,protocols=OpenFlow13 --mac

Do not use /usr/bin/mn (Mininet 2.2.2, Python 2).
"""

import argparse
import sys

from mininet.topo import Topo


class TwoSwitchTopo(Topo):
    """h1 -- s1 -- s2 -- h2 (no loops, so plain L2 flooding is safe)."""

    def build(self):
        s1 = self.addSwitch('s1', dpid='0000000000000001')
        s2 = self.addSwitch('s2', dpid='0000000000000002')
        h1 = self.addHost('h1', ip='10.0.0.1/24')
        h2 = self.addHost('h2', ip='10.0.0.2/24')
        # Fixed port numbers make flow tables easy to read:
        # s1-eth1 = h1, s1-eth2 = s2; s2-eth1 = h2, s2-eth2 = s1.
        self.addLink(h1, s1, port2=1)
        self.addLink(h2, s2, port2=1)
        self.addLink(s1, s2, port1=2, port2=2)


# Lets `mn --custom ... --topo twoswitch` find the topology.
topos = {'twoswitch': (lambda: TwoSwitchTopo())}


def parse_args():
    parser = argparse.ArgumentParser(description='Phase 0 two-switch topology')
    parser.add_argument('--ip', default='127.0.0.1', help='Ryu controller IP')
    parser.add_argument('--port', type=int, default=6653, help='Ryu OpenFlow port')
    parser.add_argument('--no-cli', action='store_true',
                        help='Run an automatic pingall and exit instead of opening the CLI')
    return parser.parse_args()


def main():
    import mininet
    from mininet.cli import CLI
    from mininet.log import info, setLogLevel
    from mininet.net import Mininet, VERSION
    from mininet.node import OVSSwitch, RemoteController
    from functools import partial

    args = parse_args()
    setLogLevel('info')
    info('*** Python %s, Mininet %s from %s\n'
         % (sys.version.split()[0], VERSION, mininet.__file__))

    # failMode='secure': if Ryu is unreachable the switches do NOT fall back to
    # standalone L2 learning, so a successful ping really proves Ryu forwarding.
    switch = partial(OVSSwitch, protocols='OpenFlow13', failMode='secure')
    controller = partial(RemoteController, ip=args.ip, port=args.port)

    net = Mininet(topo=TwoSwitchTopo(), switch=switch, controller=controller,
                  autoSetMacs=True, waitConnected=False, build=False)
    exit_code = 0
    try:
        net.build()
        net.start()
        info('*** Waiting for switches to connect to %s:%d\n' % (args.ip, args.port))
        if not net.waitConnected(timeout=15):
            info('*** WARNING: not all switches connected to the controller\n')
            exit_code = 2
        if args.no_cli:
            loss = net.pingAll()
            exit_code = exit_code or (0 if loss == 0 else 1)
        else:
            CLI(net)
    finally:
        info('*** Stopping network\n')
        net.stop()
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
