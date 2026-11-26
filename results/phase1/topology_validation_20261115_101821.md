# Phase 1 topology validation, 20261115_101821

Approved design rev. 3 (`PHASE1_TOPOLOGY_DESIGN.md`). Measured on the VM; validation of topology function only. Shaping, queue filling and congestion behaviour are validated in the next phase.

## Environment

- kernel: 5.15.0-139-generic
- mininet: 2.3.0.dev6
- ovs: ovs-vsctl (Open vSwitch) 2.13.8
- tc: tc utility, iproute2-ss200127
- iperf3: iperf 3.7 (cJSON 1.5.2)

## Result: 55/55 checks PASS


### T1

- [x] topology size: 8 switches, 8 hosts, 17 links
- [x] all 8 switches connected to Ryu: ['sA', 'sB', 'uIa', 'uIb', 'uLa', 'uLb', 'uMa', 'uMb']
- [x] base rule count per switch: got {'sA': 9, 'sB': 9, 'uMa': 5, 'uMb': 5, 'uIa': 7, 'uIb': 7, 'uLa': 5, 'uLb': 5} expected {'sA': 9, 'sB': 9, 'uMa': 5, 'uMb': 5, 'uIa': 7, 'uIb': 7, 'uLa': 5, 'uLb': 5}

### T2

- [x] cross-traffic release netem (P2) on xIa-eth0 / xIb-eth0: {'xIa-eth0': 'qdisc netem 8005: root refcnt 129 limit 1000 delay 1.0ms', 'xIb-eth0': 'qdisc netem 8006: root refcnt 129 limit 1000 delay 1.0ms'}
- [x] MPLS-like AB stage1 uMa-eth2 / stage2 sA-eth11: class: class htb 1:10 root leaf 10: prio 0 rate 10Mbit ceil 10Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 25000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 10.0ms
- [x] MPLS-like BA stage1 uMb-eth2 / stage2 sB-eth11: class: class htb 1:10 root leaf 10: prio 0 rate 10Mbit ceil 10Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 25000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 10.0ms
- [x] Internet-like AB stage1 uIa-eth2 / stage2 sA-eth12: class: class htb 1:10 root leaf 10: prio 0 rate 20Mbit ceil 20Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 250000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 20.0ms
- [x] Internet-like BA stage1 uIb-eth2 / stage2 sB-eth12: class: class htb 1:10 root leaf 10: prio 0 rate 20Mbit ceil 20Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 250000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 20.0ms
- [x] LTE-like AB stage1 uLa-eth2 / stage2 sA-eth13: class: class htb 1:10 root leaf 10: prio 0 rate 10Mbit ceil 10Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 250000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 30.0ms
- [x] LTE-like BA stage1 uLb-eth2 / stage2 sB-eth13: class: class htb 1:10 root leaf 10: prio 0 rate 5Mbit ceil 5Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 125000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 30.0ms

### T3

- [x] probe M traverses its stage-1 bottleneck in both directions: bottleneck sent pkts delta {'uMa-eth2': 21, 'uMb-eth2': 20} (probes received 20)
- [x] probe over MPLS-like: no loss, RTT ~20 ms: median 21.742 ms, lost 0/20
- [x] probe M used only its underlay: transit pkts delta {'M': 80, 'I': 0, 'L': 0}
- [x] probe I traverses its stage-1 bottleneck in both directions: bottleneck sent pkts delta {'uIa-eth2': 20, 'uIb-eth2': 20} (probes received 20)
- [x] probe over Internet-like: no loss, RTT ~40 ms: median 41.97 ms, lost 0/20
- [x] probe I used only its underlay: transit pkts delta {'M': 0, 'I': 80, 'L': 0}
- [x] probe L traverses its stage-1 bottleneck in both directions: bottleneck sent pkts delta {'uLa-eth2': 20, 'uLb-eth2': 20} (probes received 20)
- [x] probe over LTE-like: no loss, RTT ~60 ms: median 61.781 ms, lost 0/20
- [x] probe L used only its underlay: transit pkts delta {'M': 0, 'I': 0, 'L': 80}

### T4

- [x] voip via MPLS-like: reachable, RTT ~20 ms: 10/10, median 21.4 ms, barriers_ok=True
- [x] voip via M: isolated (only this underlay forwarded it): transit delta {'M': 40, 'I': 0, 'L': 0}, sA ingress rule +10
- [x] voip via Internet-like: reachable, RTT ~40 ms: 10/10, median 41.7 ms, barriers_ok=True
- [x] voip via I: isolated (only this underlay forwarded it): transit delta {'M': 0, 'I': 40, 'L': 0}, sA ingress rule +10
- [x] voip via LTE-like: reachable, RTT ~60 ms: 10/10, median 61.0 ms, barriers_ok=True
- [x] voip via L: isolated (only this underlay forwarded it): transit delta {'M': 0, 'I': 0, 'L': 40}, sA ingress rule +10
- [x] bulk via MPLS-like: reachable, RTT ~20 ms: 10/10, median 21.0 ms, barriers_ok=True
- [x] bulk via M: isolated (only this underlay forwarded it): transit delta {'M': 40, 'I': 0, 'L': 0}, sA ingress rule +10
- [x] bulk via Internet-like: reachable, RTT ~40 ms: 10/10, median 40.9 ms, barriers_ok=True
- [x] bulk via I: isolated (only this underlay forwarded it): transit delta {'M': 0, 'I': 40, 'L': 0}, sA ingress rule +10
- [x] bulk via LTE-like: reachable, RTT ~60 ms: 10/10, median 60.650000000000006 ms, barriers_ok=True
- [x] bulk via L: isolated (only this underlay forwarded it): transit delta {'M': 0, 'I': 0, 'L': 40}, sA ingress rule +10

### T5

- [x] +50 ms on MPLS-like AB (sA-eth11) affects only that underlay: M 71.356 ms (exp 70); I 41.307 ms (exp 40); L 61.562 ms (exp 60)
- [x] +50 ms on MPLS-like BA (sB-eth11) affects only that underlay: M 71.457 ms (exp 70); I 41.581 ms (exp 40); L 61.425 ms (exp 60)
- [x] +50 ms on Internet-like AB (sA-eth12) affects only that underlay: M 21.937 ms (exp 20); I 91.469 ms (exp 90); L 61.62 ms (exp 60)
- [x] +50 ms on Internet-like BA (sB-eth12) affects only that underlay: M 21.599 ms (exp 20); I 91.495 ms (exp 90); L 61.668 ms (exp 60)
- [x] +50 ms on LTE-like AB (sA-eth13) affects only that underlay: M 21.522 ms (exp 20); I 41.65 ms (exp 40); L 111.167 ms (exp 110)
- [x] +50 ms on LTE-like BA (sB-eth13) affects only that underlay: M 21.903 ms (exp 20); I 41.68 ms (exp 40); L 111.405 ms (exp 110)
- [x] all underlays back to nominal RTT after restore: M 21.669 ms; I 41.741 ms; L 61.679 ms

### T6

- [x] MPLS-like AB shaped to 10 Mbit/s: TCP goodput 9.559 Mbit/s (95.6% of rate), retransmits 14, CPU idle 98.2% steal 0.0%
- [x] MPLS-like BA shaped to 10 Mbit/s: TCP goodput 9.525 Mbit/s (95.3% of rate), retransmits 15, CPU idle 98.2% steal 0.0%
- [x] Internet-like AB shaped to 20 Mbit/s: TCP goodput 19.121 Mbit/s (95.6% of rate), retransmits 7, CPU idle 96.8% steal 0.0%
- [x] Internet-like BA shaped to 20 Mbit/s: TCP goodput 19.128 Mbit/s (95.6% of rate), retransmits 14, CPU idle 97.8% steal 0.0%
- [x] LTE-like AB shaped to 10 Mbit/s: TCP goodput 10.054 Mbit/s (100.5% of rate), retransmits 9, CPU idle 97.2% steal 0.0%
- [x] LTE-like BA shaped to 5 Mbit/s: TCP goodput 4.784 Mbit/s (95.7% of rate), retransmits 7, CPU idle 98.7% steal 0.0%

### T7

- [x] cross-traffic and site traffic share the Internet-like rate limiter uIa-eth2: bottleneck sent+dropped 15704 >= cross offered 15644 + probes 60; drops 3309 (overload)
- [x] cross-traffic loads the Internet-like bottleneck: Internet-like probe RTT 41.608 -> 140.727 ms, lost 0/40; cross iperf3 {'sent_mbit': 24.99867864127182, 'lost_percent': 21.1776}
- [x] MPLS-like unaffected by cross-traffic: RTT 21.706 -> 21.217 ms, lost 0
- [x] LTE-like unaffected by cross-traffic: RTT 61.515 -> 61.193 ms, lost 0
- [x] cross-traffic never reached the sites (no Packet-In, edge rules carry probes only): Packet-In delta 0, cross rule pkts +28005, edge rule pkts delta {'sA': 504, 'sB': 464}
- [x] Internet-like recovers after cross-traffic stops: RTT 41.524 ms

### T8

- [x] no IPv6 Packet-In reached Ryu: Packet-In by ethertype {} (total 0)
- [x] IPv6 background traffic dropped and counted in OVS: IPv6 drop rule pkts {'sA': 54, 'sB': 62, 'uMa': 20, 'uMb': 25, 'uIa': 27, 'uIb': 26, 'uLa': 21, 'uLb': 26}
- [x] IPv4 mDNS counted separately (presence reported): IPv4 mDNS drop rule pkts {'sA': 0, 'sB': 0, 'uMa': 0, 'uMb': 0, 'uIa': 0, 'uIb': 0, 'uLa': 0, 'uLb': 0} (total 0)

### T9

- [x] class rules removed selectively; base rules kept: rules before {'sA': 13, 'sB': 13, 'uMa': 5, 'uMb': 5, 'uIa': 7, 'uIb': 7, 'uLa': 5, 'uLb': 5} after {'sA': 9, 'sB': 9, 'uMa': 5, 'uMb': 5, 'uIa': 7, 'uIb': 7, 'uLa': 5, 'uLb': 5}
- [x] no bridges, interfaces or processes left: {'bridges after stop': '(none)', 'topology interfaces after stop': '(none)', 'leftover processes': '(none)'}

## Cleanup

- bridges after stop: (none)
- topology interfaces after stop: (none)
- leftover processes: (none)
