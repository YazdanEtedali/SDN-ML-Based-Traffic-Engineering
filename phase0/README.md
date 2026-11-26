# Phase 0: Ryu–OVS Validation (feasibility code)

This folder contains Phase 0 code only. It is not the final research controller or topology.

| File | Purpose |
|---|---|
| `two_switch_topo.py` | Mininet topology `h1 - s1 - s2 - h2`, remote controller, OpenFlow 1.3, `failMode=secure` |
| `l2_learning_app.py` | Ryu OpenFlow 1.3 MAC-learning switch with connection, MAC-learning and Flow-Mod logging |
| `tc_impairment_test.py` | Automated tc/netem impairment test on the s1–s2 link: baseline, delay, loss, combined and recovery cases, plus identification of idle IPv6 traffic. Writes small reports to `logs/`. |
| `two_path_topo.py` | Migration test topology: h1, h3 on s1; h2, h4 on s2; two parallel s1–s2 links (path 1 = port 2, path 2 = port 3). Contains a loop, so use only with `path_migration_app.py`. |
| `path_migration_app.py` | Ryu app: explicit per-path rules, cookies `0xB0<flow><path>` (table-miss `0xB000`), barrier-confirmed MBB and BBM migration, cookie-selective cleanup, REST on 127.0.0.1:8080. Never floods. |
| `udp_seq_stream.py` | Sequence-numbered, timestamped UDP sender and receiver |
| `migration_test.py` | Automated migration test (two scenarios: equal paths, and path 1 +10 ms). Writes `logs/migration_<ts>.md/.json`. |
| `logs/` | Small test logs and reports |

Fixed addressing: h1 = `10.0.0.1` / `00:00:00:00:00:01`, h2 = `10.0.0.2` / `00:00:00:00:00:02`.
Port numbers: `s1-eth1`→h1, `s1-eth2`→s2, `s2-eth1`→h2, `s2-eth2`→s1. DPIDs: s1 = 1, s2 = 2.
Every rule the app installs carries cookie `0xa`.

## Validation status

| Check | Status |
|---|---|
| `ryu-manager` loads the app and listens (non-root, spare port 16653) | Verified (it loaded and listened, then was stopped after 6 s) |
| Both switches connect to Ryu; OF1.3 (0x04) negotiated | Verified, run 1 (`logs/ryu_phase0.log`) |
| h1↔h2 via Ryu (`pingall` 0% dropped, `failMode=secure`) | Verified, run 1 |
| Flow-Mods sent by Ryu | Verified in the Ryu log, run 1 |
| Flow entries visible with `ovs-ofctl`; only OF1.3 enabled | Verified, run 3 |
| Mininet stops cleanly, no leftover bridges or interfaces | Verified, run 3 |
| tc/netem delay, loss, combined, recovery on s1–s2 | Verified 2026-11-14: 7/7 PASS (`logs/tc_impairment_20261114_012443.md`) |
| Two-path migration, run 1 | 58/60 PASS. Failures: one first-ping loss after setup (not reproduced); 3 reordered packets on the unrelated flow, outside the analysis windows (`logs/migration_20261114_014400.md`) |
| Two-path migration, run 2 | Equal paths: all PASS. Path 1 +10 ms: all PASS except 1 reordered packet (depth 1, no loss) on the unrelated flow (`logs/migration_20261114_014617.md`) |

**Phase 0 status: complete with documented limitations** (see `PROJECT_OVERVIEW.md` §20).

## Manual validation

All paths are absolute, so these commands work from any current directory.
Ryu resolves a relative app path only against the current directory; from anywhere
else it treats the path as a module name and fails with `ModuleNotFoundError`.

Start Ryu first and leave it running. Mininet only warns ("Unable to contact the
remote controller") when Ryu is not listening yet.

Terminal A (Ryu, no root):

```bash
/home/yazdan/.local/bin/ryu-manager --ofp-tcp-listen-port 6653 /home/yazdan/Downloads/mpls/phase0/l2_learning_app.py 2>&1 | tee /home/yazdan/Downloads/mpls/phase0/logs/ryu_phase0.log
```

Terminal B (Mininet, root):

```bash
sudo /usr/bin/python3 /home/yazdan/Downloads/mpls/phase0/two_switch_topo.py --ip 127.0.0.1 --port 6653
```

Inside `mininet>`:

```
pingall
h1 ping -c 3 h2
sh ovs-vsctl show
sh ovs-vsctl get bridge s1 protocols
sh ovs-ofctl -O OpenFlow13 dump-flows s1
sh ovs-ofctl -O OpenFlow13 dump-flows s2
sh ovs-ofctl -O OpenFlow10 dump-flows s1
exit
```

After exit (Terminal B):

```bash
sudo ovs-vsctl show
ip -br link | grep -E 's1-|s2-' || echo "no leftover interfaces"
```

Equivalent alternative using the preferred `mn` executable (never `/usr/bin/mn`):

```bash
sudo /usr/local/bin/mn --custom /home/yazdan/Downloads/mpls/phase0/two_switch_topo.py --topo twoswitch --controller remote,ip=127.0.0.1,port=6653 --switch ovsk,protocols=OpenFlow13 --mac
```

Negative control (optional): with Ryu stopped, `pingall` must show 100% loss, because `failMode=secure` stops the switches from forwarding on their own.

If a run is aborted and leaves state behind: `sudo /usr/local/bin/mn -c`.

## tc/netem impairment test

With Ryu running in Terminal A (as above), and no other Mininet instance running:

```bash
sudo /usr/bin/python3 /home/yazdan/Downloads/mpls/phase0/tc_impairment_test.py
```

It takes about 2 minutes. The script builds its own copy of the topology and makes no global changes: every qdisc it adds is on the Mininet-created `s1-eth2`/`s2-eth2` interfaces, and it removes them and checks the original state is back before stopping Mininet.

netem shapes **egress** only. `s1-eth2` egress carries h1→h2 (echo requests); `s2-eth2` egress carries h2→h1 (echo replies). Ping RTT is the sum of both directions.

| Case | s1-eth2 (s1→s2) | s2-eth2 (s2→s1) | Expected change vs baseline |
|---|---|---|---|
| baseline | — | — | reference |
| delay_oneway | delay 50ms | — | +50 ms RTT, 0% loss |
| delay_bidirectional | delay 50ms | delay 50ms | +100 ms RTT, 0% loss |
| loss_oneway | loss 10% | — | ~10% loss (requests only) |
| loss_bidirectional | loss 10% | loss 10% | ~19% loss (1 − 0.9²) |
| combined_asymmetric | delay 40ms loss 5% | delay 10ms | +50 ms RTT, ~5% loss |
| recovery | — | — | same as baseline, 0% loss |

Every case uses the same measurement: h1→h2, 1000 pings at 10 ms intervals, with static ARP.

Safeguards against confounders:
- **netem drop counters:** every lost ping must be matched by a netem drop. Excess drops hit non-ping packets.
- **Unrelated traffic:** interface counters separate non-ping packets from the ping stream.
- **CPU:** idle and hypervisor steal time are recorded for each case.
- **Datapath forwarding:** OpenFlow rule counters confirm the pings travel on learned rules rather than through Ryu.
- **Robust delay check:** delay is judged on median and minimum RTT, not the mean.

Outputs: `logs/tc_impairment_<ts>.md`, `.json` and `logs/ipv6_capture_<ts>.txt`.

## Two-path migration test

Ryu (no root; REST and OpenFlow bound to localhost):

```bash
/home/yazdan/.local/bin/ryu-manager --ofp-listen-host 127.0.0.1 --ofp-tcp-listen-port 6653 --wsapi-host 127.0.0.1 --wsapi-port 8080 /home/yazdan/Downloads/mpls/phase0/path_migration_app.py
```

Test (root, about 1 minute; `-B` avoids root-owned `__pycache__`):

```bash
sudo /usr/bin/python3 -B /home/yazdan/Downloads/mpls/phase0/migration_test.py
```

Per scenario: F1 (h1→h2) and F2 (h3→h4, unrelated) start on path 1, each carrying 500 pkt/s of sequence-numbered UDP for 14 s. The test then moves F1:
- **t=3 s:** make-before-break to path 2.
- **t=7 s:** make-before-break back to path 1.
- **t=10.5 s:** break-before-make to path 2 with a 100 ms gap. This is the control: it must show loss.

Steady windows between the moves check path usage with interface and rule counters. At the end, a cookie-selective cleanup must leave only the table-miss rules.

Make-before-break sequence in the app:
1. Add the new path's egress rules on both switches, then wait for the barrier.
2. Add the new ingress rules at a higher priority (an atomic takeover), then wait for the barrier.
3. Wait a 0.5 s grace period.
4. Delete the old path's rules by exact cookie, then wait for the barrier.
