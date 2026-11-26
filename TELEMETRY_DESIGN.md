# Telemetry Design (Telemetry stage)

Status: **implemented and validated 2026-11-15 (49/49 integration checks, 18/18 unit tests; see `TELEMETRY_VALIDATION_REPORT.md`). Awaiting review.** Scope: collect and store edge-observable telemetry plus separately tagged ground truth.
**Out of scope:** ML, the Decision Engine, the optimizer, predictive steering, dataset labelling.
Topology, P2 placement and underlay parameters are unchanged.

---

## 1. Architecture

```text
           ┌───────────────────── Ryu 4.34 (controller/sdwan_controller.py) ─────────────────────┐
           │ forwarding rules · policy (MBB) · event log (seq) · stats poller (hub thread)        │
           │   every interval: OFPFlowStatsRequest + OFPPortStatsRequest to all 8 switches        │
           │   replies stored RAW in a bounded ring buffer (no processing in Ryu)                 │
           │   REST: GET /telemetry/stats?since=N   GET /telemetry/events?since=M   GET /sdwan/state│
           └───────────────────────────────▲─────────────────────────────────────────────────────┘
                                           │ HTTP (127.0.0.1), pull, non-blocking for Ryu
  hAp: probe_agent.py ──UDP 7001/2/3──▶ hBp: probe_reflector.py
     │ (pinned to M / I / L by probe rules)
     │ writes 1 s probe windows (JSONL) + raw per-probe log (CSV.gz) to the run directory
     ▼
  Telemetry Collector (telemetry/collector.py, one process, no root needed)
     · pulls Ryu stats/events/state  · tails probe windows  · samples /proc (overhead)
     · samples ground truth (transit qdisc + cross counters) into a SEPARATE file
     · normalizes: counter deltas, reset/expiry/missing detection, tier tags, timestamps
     · checkpoints offsets/sequence numbers → restart-safe
     ▼
  results/telemetry/<run_id>/
     raw/ryu_stats.jsonl  raw/ryu_events.jsonl  raw/probe_windows.jsonl  raw/probe_packets.csv.gz
     normalized/telemetry.jsonl     (tiers E, P, C, O)
     normalized/ground_truth.jsonl  (tier G only)
     state.json  meta.json
```

**Responsibilities:**
- **Ryu** sends stats requests on a timer and stores the replies verbatim. It handles no data processing, no files and no ML.
- **Probe agent and reflector** are separate processes in the probe-host namespaces, the edge-originated active measurement.
- **Collector**: everything else (normalization, storage, recovery).
- **Decision Engine (future)**: reads the normalized files through the snapshot builder (`telemetry/snapshot.py`), which enforces tiers and causality.

**Why pull over REST:** Ryu stays the single owner of OpenFlow sessions (`CLAUDE.md` §5). The REST read is a cheap slice of an in-memory deque, and the collector can restart independently. Stats arrive through Ryu's async event handlers, so nothing blocks the event loop.

**Why the probe agent writes files:** Mininet hosts share the filesystem but not the network namespace, so the collector (root namespace) cannot reach `hAp` over IP. An append-only file with a collector-side byte offset is restart-safe without extra machinery.

---

## 2. Probes (tier P)

- **Streams:** one UDP stream per underlay from `hAp` to `hBp`, dst port 7001/7002/7003, pinned by the existing probe rules. Replies come from the same port and are pinned to the same underlay.
- **Rate:** 20 probes/s per underlay (configurable), 64-byte payload. Load is 120 pkt/s in total, both directions.
- **Packet format (TWAMP-light style):** `seq, t_tx_A, t_rx_B, t_tx_B, rx_bitmap_B(64 bit), rx_count_B`. The reflector fills in the B fields.
- **RTT:** `(t_rx_A − t_tx_A) − (t_tx_B − t_rx_B)`. This is the round trip minus the reflector's processing time, measured on the agent's clock.
  - RTT is **not** a one-way delay and does not establish one-way SLA compliance.
- **Directional loss:**
  - A probe with no reply within the timeout (2 s) is lost.
  - Its direction comes from the reflector's 64-probe receive bitmap carried in later replies. Received at B → **reverse** loss; not received → **forward** loss.
  - No later reply covering it → **direction unknown**, reported as such and never guessed.
- **Jitter:** **RFC 3550 interarrival jitter estimator** J (`J += (|D| − J)/16`), computed per direction.
  - Forward: `D` from `t_rx_B − t_tx_A` of consecutive received probes.
  - Reverse: from `t_rx_A − t_tx_B`.
  - A constant clock offset cancels in `D`. The running J value is reported at window end and carried across windows. It is labelled `jitter_rfc3550_*` everywhere.
- **Window:** 1 s (configurable), aligned to wall-clock boundaries `[k, k+1)`. A probe belongs to the window of its send time.
  - A window is **finalized only after the timeout**, so its record becomes available ≈ 2–3 s after the window ends (`t_avail`).
  - Fields: `sent, replies, lost_fwd, lost_rev, lost_unknown, loss_rtt_ratio, rtt_{min,median,mean,p95,max}, n_rtt, jitter_rfc3550_fwd/rev, seq_first/seq_last`.
- **Validity:** with no replies, the RTT fields are `null` with `valid=false` and `missing_reason="no_replies"`. They are **never zero**.

---

## 3. OpenFlow counters

**Flow counters (`of_flow`).**
- **Source:** full flow-table stats of every switch each interval.
- **Identity:** `(switch, cookie, priority, match)`. Decoding the cookie gives class (voip/bulk/probe/cross/base), underlay, rule kind (ingress/egress/transit/noise/table-miss) and direction:
  - `sA ingress` = A→B traffic leaving site A;
  - `sA egress` = B→A traffic arriving at site A;
  - and mirrored for `sB`.
- **Tier:** edge switches (`sA`, `sB`) are tier **E**; transit switches are tier **G**.
- **Deltas:** computed by the collector between consecutive samples of the same identity. The interval comes from the **switch-reported flow duration** (`duration_sec/nsec`), not collector time.
  - **First sample:** the identity is new, so `delta_valid=false, reason=first_sample`.
  - **Counter reset:** packets, bytes or duration decreased (rule re-added, e.g. after a switch reconnect) → `reason=counter_reset`. The delta is never negative and never zero-filled.
  - **Expired or removed:** the identity is absent from a complete reply → one `flow_expired` record. If an `OFPFlowRemoved` arrived (class rules carry `OFPFF_SEND_FLOW_REM`), its final counters are recorded too.
  - **Gap:** samples more than 2.5 intervals apart → the delta is still computed over the true interval, flagged `gap=true`.

**Port counters (`of_port`).**
- **Source:** OF1.3 port stats: rx/tx packets, bytes, dropped, errors and port duration.
- **Association:** edge ports 11/12/13 ↔ M/I/L; ports 1/2/3 ↔ voip/bulk/probe host. Tier E on `sA`/`sB`, G on transit.
- **Background traffic:** port counters include traffic that is not application traffic (e.g. IPv6 router solicitations and mDNS that arrive at a port and are then dropped by the counted noise rule). The collector therefore derives `rx_unclassified_bytes = port rx bytes − Σ bytes of flow rules matching that `in_port``. Port traffic is **never** assumed to be application traffic.

**Missing samples.**
- **Disconnected switch:** a switch that is connected but sent no reply within an interval gets a `missing` record (`reason=no_stats_reply`). A disconnected switch gets `reason=switch_disconnected`, from controller connectivity.
- **Ring-buffer overrun:** if collector downtime exceeds the Ryu ring buffer, the sequence-number gap is recorded as `reason=ryu_buffer_overrun`.

---

## 4. Controller state and events (tier C)

- **Snapshot each interval** from `GET /sdwan/state`: connected switches, current class→underlay policy, migration count, Packet-In totals and error count.
- **Event log** with `GET /telemetry/events?since=M`, sequence-numbered and timestamped by Ryu:
  - `switch_connected`, `switch_disconnected`, `base_rules_installed`;
  - `policy_change` (from, to, barrier timings, duration);
  - `flow_removed` (cookie, final counters, reason);
  - `port_status`, `ofp_error`.

---

## 5. Overhead (tier O)

- **What is sampled each interval:** VM CPU (busy/idle/steal from `/proc/stat`), memory (`/proc/meminfo`), and per-process CPU% and RSS (`/proc/<pid>/stat`, `status`) for Ryu, the collector and the probe agent/reflector.
- **Not features:** tier O measures the emulation, not the network, so it is **not** an ML feature.

---

## 6. Ground truth (tier G, separate file)

**What is collected:**
- transit-switch flow and port counters;
- stage-1 bottleneck qdisc stats (`tc -s`: sent, drops, backlog);
- stage-2 netem stats;
- cross-traffic counters (`uIa-eth3`/`uIb-eth3`);
- *(future)* trace-derived values, including true LTE capacity, and future-window outcomes and labels.

**How it is kept apart:**
- written only to `normalized/ground_truth.jsonl`;
- every record is tagged `tier: "G"`;
- rejected by the snapshot builder and by `schema.assert_feature_columns`.

---

## 7. Data model

**One JSON object per measurement entity per sample** (wide-per-entity, long-over-time):

```json
{"schema": 1, "run_id": "...", "source": "probe|of_flow|of_port|controller|event|system|gt_qdisc|gt_counter",
 "tier": "E|P|C|O|G", "t_start": 1794730000.0, "t_end": 1794730001.0, "t_avail": 1794730003.1,
 "interval_s": 1.0, "entity": {"switch": "sA", "underlay": "I", "direction": "AB", "class": "bulk", "kind": "ingress", "cookie": "0x5d..."},
 "values": {"bytes": 123, "packets": 4, "delta_bytes": 120, "rate_bps": 960.0},
 "valid": true, "missing_reason": null, "flags": ["gap"]}
```

**Tiers:**

| Tier | Meaning | ML feature? |
|---|---|---|
| E | Edge passive: edge flow and port counters, configured/contracted capacity | allowed |
| P | Edge-originated probe measurements | allowed |
| C | Controller state and events | allowed |
| O | System and telemetry overhead | **no** (describes the emulator) |
| G | Ground truth: transit counters, queue stats, cross-traffic, traces, true LTE capacity | **never** |
| L | Future-window outcomes and labels (Dataset stage) | **never** as a feature |

**Timestamps:**
- **Clock:** all components run on one VM and use `CLOCK_REALTIME` (`time.time()`, UTC epoch seconds). Intervals inside a process use `CLOCK_MONOTONIC`.
- **`t_start` / `t_end`:** the period the value describes. For OpenFlow counters, `t_end` is Ryu's reply-receive time, and the interval comes from switch durations. For probe windows, `t_start`/`t_end` are the window boundaries.
- **`t_avail`:** when the measurement became available to the edge, i.e. when it could have been used for a decision. For probes this is after the timeout; for OpenFlow it is the reply time.
- **Causality rule:** a feature for decision time `T` may use a record only if `t_avail ≤ T` and `t_end ≤ T`.

**Sampling:** default interval 1 s for every source (configurable per source). Sources are **not** assumed synchronous; each record carries its own interval. Probe windows lag by the timeout. Nothing is resampled in the raw or normalized files.

**Raw versus derived:**
- `raw/` keeps source data verbatim: Ryu replies, events, probe windows and per-probe logs.
- `normalized/` holds the derived records.
- Features are built only on demand by `telemetry/snapshot.py` and are not stored in this stage.

---

## 8. Feature observability enforcement

- `telemetry/schema.py` declares every metric with `tier`, `unit`, `source` and `feature_allowed`.
- `assert_feature_columns(cols)` raises on any column that is unknown or whose tier is G, L or O.
- `telemetry/snapshot.py: build_snapshot(records, T, lookback)`:
  - drops tier ∉ {E, P, C};
  - rejects records with `t_avail > T` or `t_end > T`;
  - returns values with explicit `*_missing` flags, never zero-fill.
- `normalized/ground_truth.jsonl` is never opened by the snapshot builder.
- Unit tests assert all of the above (§10).

---

## 9. Reliability rules

- **No zero substitution:** missing data is a record with `valid=false` plus a reason.
- **Restart-safe collector:**
  - `state.json` stores the Ryu stats/event sequence numbers, the probe-file byte offset and the last counter values. It is written atomically each interval.
  - On restart the collector resumes from them.
  - Data still in Ryu's ring buffer (~60 s at 1 s polling) is recovered. Anything older is flagged as an overrun.
- **Timing:** collector work runs off the forwarding path. Ryu's poller only sends requests; replies are appended in event handlers (O(1)).
- **Poll timing check:** the collector checks reply latency (`t_reply − t_request`) per switch and flags slow samples (> 0.5 interval) as `late`.

---

## 10. Test plan

**Unit tests (no root; `tests/test_telemetry.py`, stdlib `unittest`):**
- RFC 3550 jitter against a hand-computed reference;
- directional loss from bitmaps, including the unknown case;
- counter deltas: first sample, normal, reset, gap, expiry;
- tier validation rejects G/L/O and unknown columns;
- the snapshot builder excludes future (`t_avail > T`) and ground-truth records and flags missing values instead of zero-filling;
- collector checkpoint round-trip.

**Integration tests (root; `validation/telemetry_validation.py` on the P2 topology):**

| ID | Test | Pass criterion |
|---|---|---|
| T1 | Idle baseline, 30 s | probe windows every second for M/I/L; RTT within ±3 ms of the configured base; 0 loss; OF stats from all 8 switches every interval; no missing records |
| T2 | Flow-counter accuracy: UDP 5 Mbit/s bulk on each underlay | telemetry rate from the `sA` bulk-ingress cookie within 2% of the sysfs port counter (ground truth) over the same window |
| T3 | Probe accuracy: test-only +30 ms stage-2 delay on I A→B | probe RTT for I rises by 30 ± 3 ms within ≤ 3 windows; M and L unchanged |
| T4 | Directional loss: test-only 10% netem loss on I A→B only | I `lost_fwd` ≈ 10% (99% binomial interval); `lost_rev` ≈ 0; M and L 0 |
| T5 | Missing replies: 100% loss on I B→A for 3 s | those windows have `n_rtt=0`, RTT null, `valid=false`, loss attributed to the reverse direction; never zero RTT |
| T6 | Counter reset and expiry: bulk policy M→I (MBB), then clear | `flow_removed` events with final counters; old identities marked `flow_expired`; no negative deltas |
| T7 | Disconnected switch: `del-controller sB` 5 s, then restore | `switch_disconnected` event; `sB` stats records `missing/switch_disconnected` (not zero); on reconnect, counter resets detected for re-installed base rules; forwarding continues |
| T8 | Delayed processing: collector SIGSTOP 5 s, then SIGCONT | no Ryu stats or probe windows lost (sequence continuity); record timestamps reflect measurement time |
| T9 | Collector crash and restart: SIGKILL, restart after 5 s | resumes from the checkpoint; no duplicate or lost Ryu seqs within ring retention; the first counter after restart is either delta-valid via the persisted state or `first_sample` |
| T10 | Overhead and non-interference: telemetry off vs on, idle and loaded (bulk TCP on I + 25 Mbit/s cross) | CPU and RSS of telemetry components reported; bulk goodput with telemetry on within 2% of off; policy-change duration and barrier latency unchanged within noise |

---

## 11. Implementation notes (from validation)

- **Ryu attribute names must not shadow `RyuApp` internals.** `self.events` is Ryu's event queue, so the telemetry log is `self.tel_events`.
- **Never use `ovs-vsctl del-controller` to simulate a controller failure.** Removing a bridge's last controller makes OVS flush its flow table. Point the bridge at an unreachable controller instead.
- **Probe records become available ≈ 2–3 s after their window** (reply timeout). This is encoded in `t_avail`.
- **Storage is ≈ 335 MB/hour uncompressed** at 1 s for all sources. Compress or rotate before long dataset runs.

---

## 12. Storage rotation and compression (added 2026-11-15)

**Rotated files:** collector-owned JSONL files (`normalized/telemetry.jsonl`, `normalized/ground_truth.jsonl`, `raw/ryu_stats.jsonl`, `raw/ryu_events.jsonl`) rotate into `<name>.NNNNNN.jsonl` every `--rotate-seconds` (default 600) or `--rotate-mb` (default 50).

**Compression:** a background thread gzips each segment (level 6), verifies it (sha256, lines, bytes), and only then removes the plain copy. Every step is in `rotation_manifest.jsonl`. `recover()` completes interrupted work at startup and never deletes unverified data.

**Reading:** use `telemetry/rotation.iter_records(<active path>)` or `snapshot.load_records`. They read gz and plain segments in order, then the active file.

**Record ids:** normalized records carry a deterministic `rid`. After a hard kill, a cycle may be re-processed (at-least-once storage); the reader de-duplicates by `rid`, or by `(seq, time)` for raw Ryu files, so reads are exactly-once.

**Measured:** ratio 18.2–18.7, ≈ 18 MB/h instead of 335 MB/h, 0.2–0.5% of one core. See `TELEMETRY_COMPRESSION_REPORT.md`.

## 13. Controller policy state in telemetry (added 2026-11-15)

- **Controller records (tier C)** now include `policy_underlay` (desired), `applied_underlay_sA/sB` (confirmed by barrier + read-back), `policy_applied`, `policy_consistent` and `reconcile_*_total`.
- **`reconcile_result` events** record installed and removed rule counts, verification and duration.
- **Base rules are no longer re-added on reconnect,** so OpenFlow counters of existing rules are not reset by a controller reconnect.
- See `POLICY_RESYNC_REPORT.md`.
