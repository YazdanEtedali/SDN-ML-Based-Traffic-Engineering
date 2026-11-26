# Phase 1 design checks (no root, no system changes)

These are small checks that support decisions in `PHASE1_TOPOLOGY_DESIGN.md`. They are not topology code.

All of them run inside an **unprivileged user + network namespace** (`unshare -rn`) on the loopback interface. They need no sudo, and they change no system or interface configuration outside that throwaway namespace.

| Check | Command | Result file |
|---|---|---|
| netem jitter options vs reordering (D3) | `unshare -rn sh -c "ip link set lo up && python3 -B /home/yazdan/Downloads/mpls/phase1_checks/netem_jitter_probe.py 1000"` (and `... 50`) | `results/jitter_probe_1000.json`, `results/jitter_probe_50.json` |
| HTB rate + bfifo buffer (D4) | Inline commands, recorded in `PHASE1_TOPOLOGY_DESIGN.md` §5.4 | — |

Caveats:
- Loopback in one namespace is not the Mininet veth/OVS path.
- TCP Small Queues limit qdisc backlog for a local sender, so large-buffer filling could not be observed here.
- All behaviour must be re-validated on the real topology in Phase 2.
