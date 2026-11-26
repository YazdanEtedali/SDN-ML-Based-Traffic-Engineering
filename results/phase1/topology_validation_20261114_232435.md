# Phase 1 topology validation, 20261114_232435

Approved design rev. 3 (`PHASE1_TOPOLOGY_DESIGN.md`). Measured on the VM; validation of topology function only. Shaping, queue filling and congestion behaviour are validated in the next phase.

## Environment

- kernel: 5.15.0-139-generic
- mininet: 2.3.0.dev6
- ovs: ovs-vsctl (Open vSwitch) 2.13.8
- tc: tc utility, iproute2-ss200127
- iperf3: iperf 3.7 (cJSON 1.5.2)

## Result: 50/50 checks PASS


### T1

- [x] topology size: 8 switches, 8 hosts, 17 links
- [x] all 8 switches connected to Ryu: ['sA', 'sB', 'uIa', 'uIb', 'uLa', 'uLb', 'uMa', 'uMb']
- [x] base rule count per switch: got {'sA': 9, 'sB': 9, 'uMa': 5, 'uMb': 5, 'uIa': 7, 'uIb': 7, 'uLa': 5, 'uLb': 5} expected {'sA': 9, 'sB': 9, 'uMa': 5, 'uMb': 5, 'uIa': 7, 'uIb': 7, 'uLa': 5, 'uLb': 5}

### T2

- [x] MPLS-like AB stage1 uMa-eth2 / stage2 uMb-eth1: class: class htb 1:10 root leaf 10: prio 0 rate 10Mbit ceil 10Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 25000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 10.0ms
- [x] MPLS-like BA stage1 uMb-eth2 / stage2 uMa-eth1: class: class htb 1:10 root leaf 10: prio 0 rate 10Mbit ceil 10Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 25000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 10.0ms
- [x] Internet-like AB stage1 uIa-eth2 / stage2 uIb-eth1: class: class htb 1:10 root leaf 10: prio 0 rate 20Mbit ceil 20Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 250000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 20.0ms
- [x] Internet-like BA stage1 uIb-eth2 / stage2 uIa-eth1: class: class htb 1:10 root leaf 10: prio 0 rate 20Mbit ceil 20Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 250000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 20.0ms
- [x] LTE-like AB stage1 uLa-eth2 / stage2 uLb-eth1: class: class htb 1:10 root leaf 10: prio 0 rate 10Mbit ceil 10Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 250000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 30.0ms
- [x] LTE-like BA stage1 uLb-eth2 / stage2 uLa-eth1: class: class htb 1:10 root leaf 10: prio 0 rate 5Mbit ceil 5Mbit burst 15Kb cburst 15Kb | bfifo: ['qdisc bfifo 10: parent 1:10 limit 125000b'] | netem: qdisc netem 1: root refcnt 129 limit 1000 delay 30.0ms

### T3

- [x] probe over MPLS-like: no loss, RTT ~20 ms: median 21.527 ms, lost 0/20
- [x] probe M used only its underlay: transit pkts delta {'M': 80, 'I': 0, 'L': 0}
- [x] probe over Internet-like: no loss, RTT ~40 ms: median 41.314 ms, lost 0/20
- [x] probe I used only its underlay: transit pkts delta {'M': 0, 'I': 80, 'L': 0}
- [x] probe over LTE-like: no loss, RTT ~60 ms: median 61.435 ms, lost 0/20
- [x] probe L used only its underlay: transit pkts delta {'M': 0, 'I': 0, 'L': 80}

### T4

- [x] voip via MPLS-like: reachable, RTT ~20 ms: 10/10, median 21.2 ms, barriers_ok=True
- [x] voip via M: isolated (only this underlay forwarded it): transit delta {'M': 40, 'I': 0, 'L': 0}, sA ingress rule +10
- [x] voip via Internet-like: reachable, RTT ~40 ms: 10/10, median 41.3 ms, barriers_ok=True
- [x] voip via I: isolated (only this underlay forwarded it): transit delta {'M': 0, 'I': 40, 'L': 0}, sA ingress rule +10
- [x] voip via LTE-like: reachable, RTT ~60 ms: 10/10, median 61.1 ms, barriers_ok=True
- [x] voip via L: isolated (only this underlay forwarded it): transit delta {'M': 0, 'I': 0, 'L': 40}, sA ingress rule +10
- [x] bulk via MPLS-like: reachable, RTT ~20 ms: 10/10, median 20.95 ms, barriers_ok=True
- [x] bulk via M: isolated (only this underlay forwarded it): transit delta {'M': 40, 'I': 0, 'L': 0}, sA ingress rule +10
- [x] bulk via Internet-like: reachable, RTT ~40 ms: 10/10, median 40.8 ms, barriers_ok=True
- [x] bulk via I: isolated (only this underlay forwarded it): transit delta {'M': 0, 'I': 40, 'L': 0}, sA ingress rule +10
- [x] bulk via LTE-like: reachable, RTT ~60 ms: 10/10, median 61.1 ms, barriers_ok=True
- [x] bulk via L: isolated (only this underlay forwarded it): transit delta {'M': 0, 'I': 0, 'L': 40}, sA ingress rule +10

### T5

- [x] +50 ms on MPLS-like AB (uMb-eth1) affects only that underlay: M 71.685 ms (exp 70); I 41.302 ms (exp 40); L 61.521 ms (exp 60)
- [x] +50 ms on MPLS-like BA (uMa-eth1) affects only that underlay: M 71.418 ms (exp 70); I 41.24 ms (exp 40); L 61.614 ms (exp 60)
- [x] +50 ms on Internet-like AB (uIb-eth1) affects only that underlay: M 21.461 ms (exp 20); I 91.778 ms (exp 90); L 61.142 ms (exp 60)
- [x] +50 ms on Internet-like BA (uIa-eth1) affects only that underlay: M 21.55 ms (exp 20); I 91.561 ms (exp 90); L 61.452 ms (exp 60)
- [x] +50 ms on LTE-like AB (uLb-eth1) affects only that underlay: M 21.102 ms (exp 20); I 41.458 ms (exp 40); L 111.193 ms (exp 110)
- [x] +50 ms on LTE-like BA (uLa-eth1) affects only that underlay: M 21.56 ms (exp 20); I 41.636 ms (exp 40); L 110.976 ms (exp 110)
- [x] all underlays back to nominal RTT after restore: M 21.413 ms; I 41.485 ms; L 61.296 ms

### T6

- [x] MPLS-like AB shaped to 10 Mbit/s: TCP goodput 9.562 Mbit/s (95.6% of rate), retransmits 0, CPU idle 98.3% steal 0.0%
- [x] MPLS-like BA shaped to 10 Mbit/s: TCP goodput 9.569 Mbit/s (95.7% of rate), retransmits 0, CPU idle 98.1% steal 0.0%
- [x] Internet-like AB shaped to 20 Mbit/s: TCP goodput 19.121 Mbit/s (95.6% of rate), retransmits 0, CPU idle 97.4% steal 0.0%
- [x] Internet-like BA shaped to 20 Mbit/s: TCP goodput 19.12 Mbit/s (95.6% of rate), retransmits 0, CPU idle 98.2% steal 0.0%
- [x] LTE-like AB shaped to 10 Mbit/s: TCP goodput 9.558 Mbit/s (95.6% of rate), retransmits 0, CPU idle 98.2% steal 0.0%
- [x] LTE-like BA shaped to 5 Mbit/s: TCP goodput 4.779 Mbit/s (95.6% of rate), retransmits 0, CPU idle 98.9% steal 0.0%

### T7

- [x] cross-traffic loads the Internet-like bottleneck: Internet-like probe RTT 41.122 -> 68.082 ms, lost 0/40; cross iperf3 {'sent_mbit': 19.501803801998054, 'lost_percent': 0}
- [x] MPLS-like unaffected by cross-traffic: RTT 21.016 -> 20.728 ms, lost 0
- [x] LTE-like unaffected by cross-traffic: RTT 60.932 -> 60.769 ms, lost 0
- [x] cross-traffic never reached the sites (no Packet-In, edge rules carry probes only): Packet-In delta 0, cross rule pkts +24442, edge rule pkts delta {'sA': 439, 'sB': 435}
- [x] Internet-like recovers after cross-traffic stops: RTT 41.433 ms

### T8

- [x] no IPv6 Packet-In reached Ryu: Packet-In by ethertype {} (total 0)
- [x] IPv6 background traffic dropped and counted in OVS: IPv6 drop rule pkts {'sA': 62, 'sB': 75, 'uMa': 28, 'uMb': 36, 'uIa': 32, 'uIb': 34, 'uLa': 24, 'uLb': 24}
- [x] IPv4 mDNS counted separately (presence reported): IPv4 mDNS drop rule pkts {'sA': 0, 'sB': 0, 'uMa': 0, 'uMb': 0, 'uIa': 0, 'uIb': 0, 'uLa': 0, 'uLb': 0} (total 0)

### T9

- [x] class rules removed selectively; base rules kept: rules before {'sA': 13, 'sB': 13, 'uMa': 5, 'uMb': 5, 'uIa': 7, 'uIb': 7, 'uLa': 5, 'uLb': 5} after {'sA': 9, 'sB': 9, 'uMa': 5, 'uMb': 5, 'uIa': 7, 'uIb': 7, 'uLa': 5, 'uLb': 5}
- [x] no bridges, interfaces or processes left: {'bridges after stop': '(none)', 'topology interfaces after stop': '(none)', 'leftover processes': '(none)'}

## Cleanup

- bridges after stop: (none)
- topology interfaces after stop: (none)
- leftover processes: (none)
