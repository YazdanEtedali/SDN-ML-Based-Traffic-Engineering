# Telemetry Validation Report

Stage: Telemetry. Date: 2026-11-15. Design: `TELEMETRY_DESIGN.md`.

**Result: 49/49 integration checks PASS (run `20261115_105722`); 18/18 unit tests PASS; Phase 1 regression 55/55 PASS.**

**Scope:**
- Implemented: telemetry only.
- Not implemented: ML, the Decision Engine, the optimizer, dataset labelling.
- Unchanged: the topology, the P2 placement and the underlay parameters.

| Item | Location |
|---|---|
| Controller (stats poller, event log, REST) | `controller/sdwan_controller.py` |
| Probe agent and reflector | `telemetry/probe.py` |
| Collector | `telemetry/collector.py` |
| Counter logic | `telemetry/counters.py` |
| Tiers and metric catalog | `telemetry/schema.py` |
| Causal snapshot builder | `telemetry/snapshot.py` |
| Unit tests | `tests/test_telemetry.py` (`python3 -B -m unittest -v tests/test_telemetry.py`) |
| Integration validation (root) | `validation/telemetry_validation.py` |
| Run data | `results/telemetry/20261115_105722/` (raw/, normalized/, state.json, meta.jsonl, validation_report.{md,json}) |
| Earlier run (2 T7 failures, kept) | `results/telemetry/20261115_102113/` |
| Raw telemetry examples | `results/telemetry/examples/` (one file per record type, 64 kB) |

---

## 1. Collection accuracy

| Property | Result | Evidence |
|---|---|---|
| OpenFlow flow-counter rate vs independent kernel counter (sysfs) | **error 0.02–0.08%** (M, I, L) | T2: 5.151 / 5.153 / 5.153 Mbit/s vs 5.150 / 5.151 / 5.149 Mbit/s |
| OpenFlow port-counter rate vs sysfs | **error 0.00–0.03%** | T2 |
| Stats completeness | 19/19 samples in 19 s for all 8 switches; 0 missing records at idle | T1 |
| Probe RTT vs configured base RTT | M 21.54, I 41.25, L 61.12 ms (configured 20/40/60; +1.1–1.5 ms host/processing offset, inside the ±3 ms tolerance) | T1 |
| Probe RTT step (+30 ms on Internet-like A→B) | I 71.17 ms (expected 70); M 21.40 and L 61.19 ms unchanged | T3 |
| Detection latency of an RTT change | **2.77 s** from onset to an available record (1 s window + 2 s reply timeout + collection) | T3 |
| Directional loss (10% netem loss on Internet-like A→B only) | lost_fwd 25/220 = 11.4% (99% binomial band 4.8–15.2%); **lost_rev 0, unknown 0**; M and L 0 | T4 |
| Reverse blackhole (100% loss B→A, 2.5 s) | the fully affected window: `n_rtt=0`, RTT `null`, `valid=false`, `missing_reason=no_replies`; 20/20 losses attributed to the reverse direction | T5 |

The RFC 3550 jitter estimator matches a hand-computed reference, and a constant clock offset cancels (unit tests). Jitter values in these runs are small (sub-millisecond), because no jitter impairment was applied. **Jitter accuracy under impairment has not been tested in this stage** (see §5).

## 2. Missing-data, reset and failure handling

| Case | Behaviour observed | Test |
|---|---|---|
| Missing probe replies | Window invalid, RTT null, losses attributed by direction; never zero | T5 |
| Flow migration / removal | 12 `flow_removed` events with final counters (e.g. 21 packets per bulk-M rule) → 12 `removed` records; 12 `expired` identities | T6 |
| Counter reset (base rules re-installed after reconnect) | 9 `counter_reset` records (no delta emitted) | T7 |
| Negative deltas | **0** in 9,000 + 11,896 records | T6 |
| Lost controller connection (sB, 5 s) | `switch_disconnected` event; 5 `missing/switch_disconnected` records with empty values; **forwarding continued: 120/120 pings**; class rules survived (0 expired) | T7 |
| Delayed processing (collector paused 5 s) | 104 records from the paused period kept their measurement timestamps (processing lag 0.7–3.7 s); no data lost | T8 |
| Collector crash and restart (killed, 5 s down) | Resumed from checkpoint: Ryu stats seqs 1..2826 contiguous, 0 duplicates; probe windows contiguous (172 per underlay, 0 holes); first deltas after restart valid from persisted state | T8/T9 |
| Malformed or partial probe lines | Partial line deferred, malformed line skipped and recorded (`malformed_probe_record`); no crash | unit test |
| Missing records | carry no numeric placeholders (0 offending) | ALL |

## 3. Tier separation and leakage protection

- **Feature file:** `normalized/telemetry.jsonl` contains tiers {C, E, O, P} only.
- **Ground-truth file:** `normalized/ground_truth.jsonl` contains only tier G (11,896 records: transit counters, qdisc stats, cross-traffic).
- **Unit tests confirm:**
  - forbidden columns (G, L, O, unknown, transit OpenFlow) raise `LeakageError`;
  - the snapshot builder refuses G/L records and the ground-truth file, drops O, excludes records not yet available at decision time (`t_avail > T`), and flags missing values instead of zero-filling;
  - `assert_no_overlap` rejects feature timestamps inside an outcome window.

## 4. Resource overhead

| Measure | Telemetry ON | Telemetry OFF |
|---|---|---|
| VM CPU busy, idle network | 0.93% | 0.42% |
| VM CPU busy, loaded (bulk TCP on I + 10 Mbit/s cross) | 4.58% | 1.92% |
| Bulk TCP goodput, loaded | 9.243 Mbit/s | 9.251 Mbit/s (difference 0.09%) |
| Policy change duration (MBB) | 504.2–505.6 ms | 503.7–505.6 ms |
| Switchover barrier latency | 0.50–0.57 ms | — |

| Component | CPU median / max | RSS |
|---|---|---|
| Ryu (incl. 1 s polling of 8 switches) | 1.0 / 3.0% | 53.4 MB |
| Collector | 1.0 / 2.9% | 18.2 MB |
| Probe agent (60 probes/s) | 1.0 / 2.0% | 14.1 MB |
| Probe reflector | 0.0 / 2.0% | 12.4 MB |

**Non-interference:**
- telemetry adds ≈ 0.5–2.7 percentage points of VM CPU;
- no measurable effect on forwarding throughput;
- no effect on Ryu's policy or barrier timing, so the event loop is not blocked.

**Storage: a real constraint.**
- The run produced 18.7 MB in 201 s (≈ 335 MB/hour uncompressed).
- The largest files are `ground_truth.jsonl` (8.2 MB), `telemetry.jsonl` (6.4 MB) and raw Ryu stats (3.6 MB).
- With ~3 GB free, long dataset runs need compression or rotation (§6).

## 5. Limitations and open points

1. **Probe-window availability lags by ~2–3 s** (reply timeout), which is part of the causality rule (`t_avail`). The Decision Engine must expect it.
2. **Probe RTT has a +1.1–1.5 ms offset** above the configured propagation RTT (host/Python processing). It is consistent across underlays, but it is a measurement offset, not network delay.
3. **Jitter estimator accuracy under real jitter** (netem `slot` on LTE-like, queueing on Internet-like) was not validated here. Only the estimator mathematics is unit-tested. This should be done when jitter scenarios are defined.
4. **`rx_unclassified_bytes` is approximate,** because flow and port replies are separate snapshots. It was not quantitatively validated.
5. **Storage volume** (§4).
6. **Unidirectional probe origin:** probes originate at site A only. B-originated measurements are not collected (not required by the current design).

## 6. Findings outside telemetry scope (for your decision; not changed)

1. **No policy resync after a switch loses its flows.**
   - **Where it showed up:** run `20261115_102113` used `ovs-vsctl del-controller`, so OVS flushed all flows on sB; that is OVS behaviour when a bridge's last controller is removed. When sB reconnected, Ryu reinstalled only base rules: the class-policy rules stayed missing and VoIP/Bulk forwarding stopped, while Ryu still reported the policy as active. Telemetry recorded this correctly, as `expired` class identities.
   - **The same gap after a topology restart:** Ryu keeps its policy state, so a request for the same underlay becomes a no-op and installs nothing.
   - **Proposal:** on edge-switch (re)connect, reinstall the rules of the current policy, or clear policy state on disconnect.
   - **Status:** not implemented. It changes controller enforcement behaviour.
2. **Storage:** gzip the normalized/raw JSONL files (or rotate per N minutes) for long runs. That's a small collector change, worth doing before dataset generation.

## 7. Run history

| Run | Result | Notes |
|---|---|---|
| `20261115_102113` | 46/48 | 2 T7 failures caused by the test method: `del-controller` flushes flows (not a lost connection); one `no_stats_reply` record right after reconnect is correct but the check was too strict. Kept as evidence of finding 6.1. |
| `20261115_105722` | **49/49** | T7 corrected: sB pointed at an unreachable controller (keeps a controller configured, like a real failure); missing-record check accepts `no_stats_reply` after reconnect; added a class-rule survival check. Fresh Ryu instance. |

Before the telemetry runs, the Phase 1 topology validation was re-run with the telemetry-enabled controller: **55/55 PASS** (`results/phase1/topology_validation_20261115_101821.md`).
