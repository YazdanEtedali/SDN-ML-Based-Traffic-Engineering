# Phase 1: Experimental Topology Design (revision 3: approved 2026-11-14)

Status: **APPROVED for implementation by the user on 2026-11-14.** Implementation status is recorded in §10.

Status labels:

| Label | Meaning |
|---|---|
| **APPROVED** | Decided by the user |
| **PROVISIONAL** | Accepted for now, or proposed by me; may change after Phase 2 validation or the literature review |
| **UNRESOLVED** | Needs a user decision or further research; nothing final |
| **REJECTED** | Decided against by the user; kept for the record |

All numbers are **initial experimental values for Phase 2 validation runs**, not final parameters. "Measured" means measured on this VM, with the evidence cited. "Expected" means a calculation or assumption, not a measurement.

---

## 1. Fixed inputs (APPROVED, from `CLAUDE.md`)

- **Underlays:** three emulated logical underlays (MPLS-like, Internet-like, LTE-like). No real MPLS label switching and no real LTE radio.
- **Application classes:** two, VoIP-like and Bulk Data Transfer.
- **Decisions and capacity:** policy is decided per application class and enforced by per-flow rules; capacity is checked against the aggregate demand of each class.
- **Control split:** Ryu enforces; the Telemetry / Decision Engine runs ML and optimization without blocking Ryu.
- **Timing:** RTT is the delay metric. Telemetry about every 1 s, prediction horizon 5 s.
- **Flow management:** cookies, barriers, make-before-break, never flush.
- **Environment:** one VM with 4 vCPU, ~7.7 GB RAM, ~2.6 GB free disk; kernel 5.15.0-139, iproute2-ss200127, OVS 2.13.8, Mininet 2.3.0.dev6, Ryu 4.34.

---

## 2. Decision register

| # | Decision | Status |
|---|---|---|
| D1 | Flat Layer 2, one IPv4 subnet, static ARP, explicit per-path OpenFlow rules, no flooding | **APPROVED** |
| D2 | One cross-traffic host pair, on the Internet-like underlay only | **APPROVED** |
| D3 | Slot-based jitter for LTE-like, queueing-based jitter for Internet-like, no uncontrolled random per-packet jitter by default, reordering only in explicitly labelled `reorder_*` scenarios, `netem rate` as the documented fallback (§5.3) | **APPROVED** |
| D4 | Per-direction bandwidth and byte-sized buffers per underlay (§5.1), two-stage qdisc placement (§5.2) | **APPROVED as initial experimental parameters**: not validated real-world measurements; Phase 2 validates shaping, queue filling, delay and congestion on the real topology. Values must not be changed silently. |
| D5 | VoIP bidirectional; Bulk A→B, with ACKs returning on the same underlay | **APPROVED** |
| D6 | Disable IPv6 on Mininet interfaces | **REJECTED**: global and interface IPv6 configuration stays unchanged |
| D6b | No IPv6 configuration changes; explicit, counted OVS drop rules for IPv6 (outside the IPv4-only experiment), so it never reaches Ryu; check for IPv4 mDNS and handle it separately with its own counted rule; preserve counters (§7.4) | **APPROVED** |
| D7 | ML features only from information observable at the SD-WAN edge (§7) | **APPROVED** |
| D8 | Underlay identity by switch port; no MPLS labels or tunnels | **APPROVED** |
| D9 | Relative costs MPLS-like 1.0 / Internet-like 0.2 / LTE-like 0.6, plus a sensitivity test plan (§6) | **PROVISIONAL** (modelling assumption only) |
| D10 | Literature review starting from ITU-T G.114, ITU-T Y.1541 Class 0, 3GPP QCI 1 and RFC 3550. Project-specific thresholds kept separate from standard reference values; RTT is never claimed to prove one-way-delay compliance. | **APPROVED** (review). Project thresholds themselves remain **UNRESOLVED** until the review concludes. |
| D11 | LTE-like asymmetric capacity (B→A uplink = half of A→B) | **APPROVED as an initial experimental parameter** |
| D13 | Stage placement P2 (§5.2): netem on the edge→transit access link *before* the HTB+bfifo bottleneck; 1 ms release netem on the cross hosts. Replaces the original placement P0 (rejected); P1 was diagnostic only. | **APPROVED 2026-11-15 subject to validation** |
| D12 | Passive application-performance measurements excluded from the initial ML feature set. Current and historical measurements may be kept in the dataset; measurements available before a decision are kept distinct from future-window outcomes; no future or label-derived information enters features. Revisit only with a clear research justification. | **APPROVED** |

---

## 3. Topology (structure APPROVED via D1/D2/D8; queue placement PROVISIONAL)

```text
        SITE A                         UNDERLAYS (transit)                        SITE B

 hA_voip  ─┐                                                                  ┌─ hB_voip
 hA_bulk  ─┼─ sA ──┬── uM_a ═══════ MPLS-like bottleneck ═══════ uM_b ──┬── sB ─┼─ hB_bulk
 hA_probe ─┘       │                                                     │      └─ hB_probe
                   ├── uI_a ═══════ Internet-like bottleneck ═══ uI_b ──┤
                   │     │                                        │     │
                   │   xI_a  (cross-traffic source)  ───────▶   xI_b    │
                   │                                                     │
                   └── uL_a ═══════ LTE-like bottleneck ════════ uL_b ──┘
```

| Switch | Ports |
|---|---|
| `sA` | 1 = hA_voip, 2 = hA_bulk, 3 = hA_probe, 11 = uM_a, 12 = uI_a, 13 = uL_a |
| `sB` | 1 = hB_voip, 2 = hB_bulk, 3 = hB_probe, 11 = uM_b, 12 = uI_b, 13 = uL_b |
| `uX_a`, `uX_b` | 1 = toward the site edge, 2 = bottleneck; 3 = cross-traffic host (`uI_*` only) |

**Comparability:**
- Every underlay path has the same structure: `sA → uX_a → uX_b → sB`, i.e. 4 OVS hops and 3 inter-switch links.
- Every underlay gets the same two-stage qdisc structure (§5.2), even when a parameter is neutral.
- So differences between underlays come only from configured parameters, not from hop count or qdisc processing. The extra cross-traffic port on `uI_*` is not on the site-to-site path.

**Size:** 8 switches, 8 hosts (6 site hosts + 2 cross-traffic), 17 links.

---

## 4. Metrics and SLA (D10 UNRESOLVED)

### 4.1 Metric definitions

| Metric | Definition in this project | Clock requirement | Use |
|---|---|---|---|
| **RTT** | Probe or VoIP echo: the sender timestamps, the reflector returns, the sender measures the round trip on its own clock | None (single clock) | Primary delay metric (`CLAUDE.md` §6) |
| **One-way delay (OWD)** | Receive time minus send time on different hosts | Synchronized clocks | **Not used** for features or SLA. Mininet hosts share one kernel clock, so OWD is technically computable, but its accuracy has not been validated. Per `CLAUDE.md` §6 it may be investigated later only after validation. |
| **Jitter** | RFC 3550 interarrival jitter J, per direction: a smoothed mean of the change in transit time between consecutive packets | None: a constant clock offset cancels in the differences | VoIP-like SLA, probe feature |
| **Packet loss** | Per direction: 1 − received / sent, from sequence numbers, per evaluation window | None | VoIP-like SLA, probe feature |
| **Goodput** | Bytes delivered to the receiving application per second (iperf3 at `hB_bulk`) | None | Bulk SLA |

### 4.2 Review of the reference standards

These are reference points for choosing parameter ranges, not project SLAs. Exact clause numbers and wording must be confirmed during the Phase 1 literature review.

| Reference | What it actually specifies | Relation to our values |
|---|---|---|
| **ITU-T G.114** | **One-way, mouth-to-ear** delay. About 150 ms is generally acceptable for most interactive voice. It includes codec, packetization and jitter-buffer delay, not only the network. | Our base network RTTs of 20/40/60 ms (≈ 10/20/30 ms one-way, assuming symmetric delay) are **far below** 150 ms. **Our base values do not straddle G.114.** Delay-related violations can only come from queueing under congestion (§4.4). |
| **ITU-T Y.1541, Class 0** (real-time, jitter-sensitive, highly interactive, e.g. VoIP) | **Network one-way** (UNI-to-UNI) objectives: mean IP packet transfer delay ≤ 100 ms; delay variation (IPDV, an upper quantile minus the minimum) ≤ 50 ms; packet loss ratio ≤ 1 × 10⁻³ | IPDV is not the same statistic as RFC 3550 J and must not be equated with it. The 10⁻³ loss objective is **not resolvable** per window at VoIP rates (§4.3). |
| **3GPP QCI 1** (conversational voice, LTE) | Packet delay budget 100 ms (one-way, UE to PCEF, i.e. the LTE access and core part); packet error loss rate 10⁻² | A relevant reference for the LTE-like loss scale, and for the 1% loss candidate |

### 4.3 Candidate project SLAs (UNRESOLVED; proposed for discussion)

These apply per direction, per 5 s evaluation window (the prediction horizon).

| Class | Dimension | Candidate | Justification | Status |
|---|---|---|---|---|
| VoIP-like | Delay | Mean RTT ≤ 200 ms | Y.1541 Class 0 one-way network objective of 100 ms, converted to RTT under an explicit **symmetric-delay assumption** (2 × 100 ms). Stays inside G.114's end-to-end budget only if the endpoints add little delay; document this. | UNRESOLVED |
| VoIP-like | Jitter | RFC 3550 J ≤ 30 ms | Widely used operational guidance for VoIP (to be sourced in the literature review). Deliberately **not** presented as the Y.1541 IPDV value. | UNRESOLVED |
| VoIP-like | Loss | ≤ 1% | QCI 1 uses 10⁻². **Measurability:** at 50 pkt/s, a 5 s window has 250 packets, so the smallest non-zero loss is 0.4%. Y.1541's 10⁻³ cannot be evaluated per window, whereas 1% means at least 3 lost packets, which is resolvable. | UNRESOLVED |
| Bulk | Goodput | Window-mean goodput ≥ 90% of the class's offered demand | Bulk flows are rate-capped (iperf3 `-b`), so the demand is defined and the capacity constraint is meaningful. The 90% margin allows for TCP sawtooth. The demand level is a scenario parameter. | UNRESOLVED |

A window violates the SLA if **any** dimension is violated (`CLAUDE.md` §6).

### 4.4 How compliant *and* violating conditions arise (expected, not measured)

Design principle: violations must come from **mechanisms**: congestion, external load, capacity loss, loss episodes. They should not come from base values that put an underlay permanently over the limits, because then the labels would be trivial.

| Underlay | Nominal state for VoIP (expected) | Main violation mechanism (expected) | Example calculation |
|---|---|---|---|
| MPLS-like | Compliant: RTT ≈ 20 ms, J < 1 ms, loss ≈ 0 | **Self-congestion loss.** When the optimizer puts Bulk demand above the remaining capacity on MPLS, the shallow buffer overflows and VoIP loses packets. Delay stays bounded. | Queue cap 25,000 B ÷ 10 Mbit/s = 20 ms, so RTT ≤ ~40 ms even when full; violation via loss > 1% |
| Internet-like | Compliant at low cross-traffic load | **External congestion:** cross-traffic load around 0.8–1.1 of capacity leads to queueing jitter (J > 30 ms possible) and overflow loss bursts | Full queue 250,000 B ÷ 20 Mbit/s = 100 ms one-way, so RTT ≈ 40 + 100 = 140 ms < 200: delay alone is rarely violated, while **jitter and loss** are |
| LTE-like | Compliant at high capacity | **Capacity drop with a deep buffer:** delay (and then loss) when demand exceeds the varying capacity | 250,000 B ÷ 3 Mbit/s ≈ 667 ms of queue, so RTT ≫ 200 ms (delay violation); at 15 Mbit/s the queue is ≤ 133 ms |

Each mechanism depends on scenario parameters and on the optimizer's own placement. Labels are therefore neither fixed per underlay nor artificial.

---

## 5. Bandwidth, buffering and impairment (D3, D4, D11 PROVISIONAL)

### 5.1 Per-underlay, per-direction parameters

A→B = site A to site B (Bulk data direction). B→A = reverse (VoIP reverse direction plus Bulk ACKs).

| Underlay | Direction | Bandwidth | Queue discipline | Buffer (bytes) | ≈ packets of 1514 B | Buffer duration at configured rate | Expected congestion behaviour |
|---|---|---|---|---|---|---|---|
| MPLS-like | A→B | 10 Mbit/s fixed | HTB (rate = ceil) + **bfifo** tail-drop | 25,000 | ~16 | 20 ms | Delay stays bounded (≤ 20 ms queueing); overload turns into **loss** quickly |
| MPLS-like | B→A | 10 Mbit/s fixed | same | 25,000 | ~16 | 20 ms | same |
| Internet-like | A→B | 20 Mbit/s, shared with cross-traffic | HTB + bfifo | 250,000 | ~165 | 100 ms | Queue builds with combined load, so delay and jitter grow; then **tail-drop bursts** (delay and loss correlated) |
| Internet-like | B→A | 20 Mbit/s | same | 250,000 | ~165 | 100 ms | Little load (VoIP + ACKs); cross-traffic A→B only, unless a scenario says otherwise |
| LTE-like | A→B (downlink to site B) | 10 Mbit/s nominal; trace 3–15 Mbit/s | HTB (rate changed by trace) + bfifo | 250,000 | ~165 | 200 ms at 10; 667 ms at 3; 133 ms at 15 | Fixed byte buffer: as capacity falls, **delay rises first** (cellular-style bufferbloat), loss later |
| LTE-like | B→A (uplink) | 5 Mbit/s nominal; trace 1.5–7.5 Mbit/s (same scaling factor) | same | 125,000 | ~83 | 200 ms at 5 | same; carries ≤ ~1 Mbit/s of VoIP + ACK load, so it rarely binds |

**Rationale:**
- The capacity ratios follow D4 (premium small pipe, large shared best-effort pipe, variable metered pipe).
- The total nominal capacity per direction is 40 Mbit/s, which is CPU-safe (§8).
- Buffer sizes are deliberately different: shallow (MPLS-like), medium (Internet-like), deep (LTE-like). This difference *defines* the distinct congestion behaviour; it is not arbitrary.
- Tail-drop FIFO is used instead of an AQM such as fq_codel, so that queueing is the experimental variable. That is a documented modelling choice.
- The LTE uplink/downlink asymmetry (D11) reflects typical cellular asymmetry and must be sourced in the literature review.

### 5.2 Queue placement: two stages per direction (D13: placement P2)

**Current placement, P2** (approved 2026-11-15 subject to validation):

```text
A→B:  hA* → sA ─[stage 2 on sA:1X egress: netem delay/loss/slot]→ uX_a ─[stage 1 on uX_a:2 egress: HTB rate + bfifo buffer]→ uX_b → sB → hB*
B→A:  hB* → sB ─[stage 2 on sB:1X egress]→ uX_b ─[stage 1 on uX_b:2 egress]→ uX_a → sA → hA*
cross: xI_a ─[netem 1 ms on xIa-eth0]→ uI_a:3 → uI_a:2 [shared stage 1] → uI_b:3 → xI_b   (and the reverse)
```

| Direction | Stage 2: netem (one-way base delay, scenario impairments) | Stage 1: HTB + bfifo bottleneck |
|---|---|---|
| A→B, underlay M / I / L | `sA-eth11` / `sA-eth12` / `sA-eth13` egress | `uMa-eth2` / `uIa-eth2` / `uLa-eth2` egress |
| B→A, underlay M / I / L | `sB-eth11` / `sB-eth12` / `sB-eth13` egress | `uMb-eth2` / `uIb-eth2` / `uLb-eth2` egress |
| Cross-traffic (Internet-like) | `xIa-eth0` / `xIb-eth0` egress: `netem delay 1ms` | shares `uIa-eth2` (A→B) / `uIb-eth2` (B→A) |

- **Stage 1 (bottleneck):** `htb` root, a single class (rate = ceil, `quantum 1514`, `burst/cburst 15k`), and a `bfifo limit <bytes>` leaf. The rate is changed with `tc class change`.
- **Stage 2 (propagation and random effects):** `netem delay <one-way base> [slot …] [loss …] limit 1000`. The **delay must be > 0 ms**; the code rejects 0.
- **Why two stages:** netem's `limit` counts packets in its delay line plus any backlog. Separate stages give a byte-accurate buffer independent of delay.
- **Values unchanged:** all rates, buffers and delays are exactly those of §5.1. Only the stage-2 interface changed.
- **Timers:** `CONFIG_HZ=250` with high-resolution timers. A 15 kB HTB burst exceeds rate/HZ at every configured rate.

**Placement history and rationale:**

| Placement | Order per direction | Status | Evidence |
|---|---|---|---|
| **P0** (rev. 3 original) | HTB+bfifo on `uX_a:2`, then netem on `uX_b:1` | **REJECTED** (2026-11-15) | Phase 2 run `results/phase2/raw_20261114_233211.jsonl`. The 250/125 kB buffers never filled: UDP backlog plateaued at ~68 kB, TCP held 2–4 packets per flow, 0 overflow drops. Queueing delay 26–110 ms instead of 100–200 ms. 25 Mbit/s UDP cross-traffic reached only ~18 Mbit/s. **Cause:** packets stay charged to the sending socket across veth/OVS, so the UDP send buffer and TCP Small Queues throttle senders at any queue placed before netem. netem releases packets from the socket only when it delays them. |
| **P1** (diagnostic) | netem on `uX_a:2`, then HTB+bfifo on `uX_b:1` | **DIAGNOSTIC ONLY, never approved** | Same run. Buffers filled to ≥ 99.9%, with queueing delay within 1% of buffer × 8 / rate. This **confirmed the cause**. It is unusable as a fix: the rate limiter moves to `uI_b:1`, which cross-traffic bypasses (it leaves at `uI_b:3`), so cross-traffic no longer shares the bottleneck. |
| **P2** (current) | netem on `sA:1X` / `sB:1X`, then HTB+bfifo on `uX_a:2` / `uX_b:2`; cross hosts release via a 1 ms netem | **APPROVED subject to validation** | Keeps P1's queue realism, because netem releases packets before the bottleneck. It also keeps the bottleneck on the `uX_a–uX_b` link that cross-traffic shares. |

**P2 trade-offs:**
- **Order of effects:** propagation delay and random loss apply *before* the queue instead of after. The total delay is the same sum. Random loss before the queue slightly reduces the load reaching it, which is negligible at the planned loss levels.
- **Non-zero delay required:** realistic queue filling depends on netem's release behaviour (kernel 5.15), so every underlay needs a stage-2 delay > 0. This is enforced in `topology/underlays.py`.
- **Cross-traffic delay:** cross-traffic gets 1 ms of extra delay from its release netem. It is never measured as application traffic.
- **Comparability:** hop count and qdisc structure stay identical for all three underlays, so they remain comparable.

**Measured (unprivileged namespace on loopback, MTU 1500, offloads off; `phase1_checks/README.md`):**
- HTB with 10 Mbit/s + bfifo 25,000 B: iperf3 sender 9.99 Mbit/s; ping RTT during saturation max 23.4 ms (expected ≤ ~20 ms of queueing plus noise).
- `tc class change` to 3 Mbit/s: accepted.
- A 250,000 B buffer did **not** fill in this setup (RTT max 24.8 ms). With sender and qdisc in one namespace, the Linux TCP Small Queues limit restricts local qdisc backlog.
- *Original expectation (rev. 3):* in Mininet the sender's packet would leave its namespace detached from the socket, so this limit would not apply. **Phase 2 disproved this for kernel 5.15**: the socket reference survives veth/OVS, which led to placement P2 (see above).

### 5.3 Jitter and reordering (D3 PROVISIONAL)

**Measured:** netem options on loopback in an unprivileged namespace. Each run is a 5 s sequence-numbered UDP stream (Phase 0 tool). Script: `phase1_checks/netem_jitter_probe.py`; raw results in `phase1_checks/results/`.

| Config | Reordered at 1000 pkt/s | Reordered at 50 pkt/s | Delay median / p99 (ms, 1000 pkt/s) |
|---|---|---|---|
| A `delay 20ms` (no jitter) | **8 / 5001 (0.16%)** | 0 | 20.32 / 21.38 |
| B `delay 20ms 5ms` (default jitter) | **2946 (58.9%)** | 0 | 20.55 / 25.38 |
| C `delay 20ms 5ms distribution normal` | **3591 (71.8%)** | 0 | 20.40 / 32.48 |
| D `delay 20ms 5ms rate 100mbit` | 4 (0.08%) | 0 | 22.53 / 25.51 |
| E `delay 20ms 5ms` + `pfifo` child | **2940 (58.8%)** | 0 | 20.23 / 25.36 |
| F `slot 5ms 15ms` | 0 | 0 | 5.92 / 14.43 |
| G `delay 20ms slot 5ms 15ms` | 0 | 0 | 25.79 / 34.49 |
| H `delay 20ms slot distribution normal 10ms 5ms` | 0 | 0 | 26.29 / 39.21 |

**Conclusions:**
1. **`netem slot` is available and works** on this kernel (5.15) and iproute2 (ss200127). Configurations F, G and H were accepted and produced delay variation with **zero reordering** at both rates.
2. **Default per-packet jitter (B, C) reorders most packets at Bulk-like packet rates**, while at VoIP rates (20 ms gaps) it does not. Adding a `pfifo` child (E) does not prevent it on this kernel. This confirms that default jitter must not be used.
3. `rate` alongside jitter (D) mostly preserves order (0.08%) and is the **fallback** if slot proves unsuitable on veth.
4. **Even constant delay (A) produced 0.16% depth-limited reordering at 1000 pkt/s.**
   - This is an emulation artefact, not a configured impairment.
   - Hypothesis, not proven: netem releases packets from a timer that can fire on different CPUs, and loopback/veth deliver through per-CPU receive backlogs.
   - This is also a candidate explanation for the Phase 0 anomaly, where the unrelated flow was reordered only in the netem-delayed scenario.
   - **Phase 2 must measure this baseline reordering rate on the veth/OVS path for every configuration and report it.** It defines the noise floor of reordering.

**Proposed jitter sources (order-preserving):**
- **MPLS-like:** none beyond queueing (≤ 1 ms expected).
- **Internet-like:** queueing behind cross-traffic and own traffic (stage 1), plus slow trace-driven changes of stage-2 base delay (step changes no faster than every 1 s).
- **LTE-like:** stage 2 `delay <base> slot distribution normal <mean> <stdev>` (a crude approximation of a scheduled radio MAC, per `tc-netem(8)`), plus capacity-trace queueing in stage 1.

**Controlled reordering scenarios (required by the D3 condition):**
- netem `reorder P% [corr] gap G` in stage 2, with P ∈ {0.5%, 2%} as initial values.
- Used only in scenarios explicitly labelled `reorder_*`, and recorded in the scenario metadata.
- Purpose: measure the sensitivity of Bulk goodput and VoIP to reordering.
- Never mixed into the standard datasets unless the label column states it.

**LTE-like outages:** handover-like short outages are stage-2 `loss 100%` for a short duration. The durations are UNRESOLVED until sourced from literature. Full outages use link down/up on the bottleneck.

---

## 6. Cost assumptions and sensitivity (D9 PROVISIONAL)

Relative costs MPLS-like 1.0 / Internet-like 0.2 / LTE-like 0.6 are **modelling assumptions** with no measurement behind them. Only their **ratios** matter.

**Sensitivity test plan** (Phase 7, on replayed seeded traces, so that only the costs change):

| Test | Values | What it shows |
|---|---|---|
| Scale invariance | All costs × 2 | Decisions must be identical (sanity check of the normalization) |
| One-at-a-time, Internet-like cost | 0.1, 0.2, 0.3, 0.5 (MPLS-like = 1.0) | Break-even point where the VoIP or Bulk policy flips |
| One-at-a-time, LTE-like cost | 0.3, 0.6, 0.9 | same |
| Cost weight α in J | 0, low, nominal, high | Contribution of cost versus SLA risk; α = 0 isolates the risk-only behaviour |
| Small grid | Internet-like × LTE-like cost values above | Interaction effects |

**Reported per setting:**
- decision agreement with the nominal setting (% of windows with the same class policy);
- SLA satisfaction ratio;
- total cost;
- number of path switches;
- break-even ratios.

**Robustness criterion:** the conclusion of the study (the ranking of rule-based vs optimizer without ML vs ML-assisted) must hold across the tested range. If it does not, this is reported as a limitation rather than tuned away.

---

## 7. Telemetry boundaries (D7 APPROVED; implementation rules PROVISIONAL)

### 7.1 Tier E: edge-observable passive data (allowed as ML features)

| Feature source | Examples |
|---|---|
| Edge switch flow counters (`sA`/`sB`), per class and underlay, by cookie | Offered load per class, bytes and packets per underlay sent by this site |
| Edge switch port counters on underlay-facing ports (11–13) | Tx/rx rate on each underlay as seen at the edge (with the noise handling in §7.4) |
| Controller state | Current class-to-underlay assignment, time since last switch, active flow count per class |
| Contract / configuration knowledge | **Nominal** (contracted) capacity per underlay, cost. Never the time-varying true LTE capacity. |

### 7.2 Tier P: probe measurements (allowed as ML features)

- Edge-originated active probes from `hA_probe` ↔ `hB_probe`, one per underlay.
- Measured per underlay and per direction: RTT, RFC 3550 jitter, loss (as a real SD-WAN edge does with its own probes).
- Probe rate and packet size: Phase 3 decision.

### 7.3 Tier G: internal ground truth (NEVER given to the ML model)

| Data | Used for |
|---|---|
| Transit switch (`uX_a`/`uX_b`) port counters | Validation, utilization ground truth |
| qdisc statistics (backlog, drops) on stage 1 and stage 2 | Validating the emulation, explaining violations |
| Cross-traffic volume and load trace | Scenario control, analysis |
| Configured trace values (true LTE capacity, delay, loss at time t) | Reproducibility, analysis |
| **Application performance in the future evaluation window** | **Labels only** |

**D12 (UNRESOLVED): passive application performance.** A real edge could passively observe its own VoIP and TCP flows, but only on the underlay currently carrying them. That makes the feature missing-not-at-random for the other candidates. It is excluded from MVP features and kept as a possible ablation.

**Enforcement:**
- Every feature in the versioned feature schema carries a `tier` tag (`E`, `P` or `G`).
- The dataset builder rejects any `G` column in the feature matrix.
- A unit test asserts this.

### 7.4 IPv6 / mDNS noise without configuration changes (D6b PROVISIONAL)

IPv6 configuration stays unchanged (D6 REJECTED). The noise is handled as follows:

1. **Application-level telemetry** is built only from per-flow IPv4 rules (cookies) for application and probe classes, so IPv6/mDNS can never enter it.
2. **Edge port-level features** are computed from IPv4 flow counters, not raw port counters. If raw port counters are used, the IPv6 count is subtracted (item 3).
3. **Forwarding behaviour is unchanged from Phase 0:** IPv6 is not forwarded, because there is no flooding and no IPv6 rules. Proposed: an explicit lowest-priority-above-table-miss rule `eth_type=0x86dd → drop`, with its own cookie on every switch. Unlike table-miss to the controller, it **counts** the noise in the switch and avoids Packet-In load on Ryu. It does not change any interface or IPv6 setting.
4. The noise rate is reported per run (it was 0–3 packets per 10 s per direction in Phase 0).

---

## 8. Resource and complexity estimate

| Item | Estimate |
|---|---|
| Switches / hosts / links | 8 / 8 / 17 |
| qdiscs | 12 (2 stages × 2 directions × 3 underlays) |
| RAM | < 1 GB of 7.7 GB (OVS ~100 MB, Ryu ~100 MB, Python generators ~20–30 MB each, iperf3 a few MB) |
| Peak packet rate (expected) | Bulk ≤ ~3.3 kpkt/s (≤ 40 Mbit/s of 1514 B), VoIP 10 calls × 50 pkt/s × 2 directions = 1 kpkt/s, probes ~60 pkt/s, cross-traffic ≤ 1.5 kpkt/s; each crosses 4 OVS hops |
| CPU (expected) | Well under 2 of 4 vCPUs; the Python generators dominate. **To be measured** in a Phase 2 benchmark: CPU idle ≥ 50% and steal ≈ 0 per run, as in Phase 0. |
| Disk | Raw per-packet data kept temporarily; stored data aggregated per 1 s window |

**Practical on this VM: yes (expected), pending the Phase 2 benchmark.**

**Mininet / OVS limitations:**
- **Timers:** ~1 ms netem/HTB timer granularity (HZ 250 with high-resolution timers).
- **Shared kernel:** one kernel and one TCP stack (the same congestion control) for all hosts.
- **Datapath cache lag:** OVS can acknowledge a barrier before its kernel flow cache is consistent (Phase 0), so make-before-break grace periods remain necessary.
- **Baseline reordering:** netem baseline reordering at high packet rates (§5.3, measured 0.16% on loopback).
- **CPU contention:** contention inside the VM can distort delay; record CPU idle and steal per run.
- **Sender timing jitter:** Python sender jitter (~5 ms gaps at 500 pkt/s in Phase 0) bounds VoIP jitter precision; measure the generator's own noise floor in Phase 2.
- **Loops:** the three underlays form loops, so flooding stays disabled.

---

## 9. Items that required approval (resolved 2026-11-14)

1. **D3:** approve slot-based LTE-like jitter and queueing-based Internet-like jitter, with `rate`-based jitter as the fallback, and the `reorder_*` scenario rule. Note the measured 0.16% baseline reordering artefact, which Phase 2 must quantify.
2. **D4 and D11:** approve the per-direction bandwidths and byte buffers in §5.1, and the two-stage qdisc placement in §5.2.
3. **D6b:** approve the explicit counted `eth_type=0x86dd → drop` rule (it changes no IPv6 configuration), or keep the Phase 0 behaviour (table-miss to controller).
4. **D10:** the SLA candidates in §4.3 are for discussion only. Should the literature review proceed from G.114, Y.1541 Class 0, QCI 1 and RFC 3550 jitter?
5. **D12:** confirm that passively measured application performance is excluded from MVP features.

Implementation of the Phase 2 topology starts only after your explicit approval.

---

## 10. Implementation notes and status

**Phase naming.** The user authorized "Phase 1 implementation" of this topology on 2026-11-14. In the `PROJECT_OVERVIEW.md` roadmap, building the topology corresponds to *Phase 2: Network Topology*, and the SLA literature review belongs to *Phase 1: Research and Mathematical Design*. Both proceed under this authorization.

**Short Mininet names.** Node names are shortened for interface-name limits. The design is unchanged.

| Design name | Mininet name | DPID |
|---|---|---|
| sA / sB | `sA` / `sB` | 1 / 2 |
| uM_a / uM_b | `uMa` / `uMb` | 0x11 / 0x12 |
| uI_a / uI_b | `uIa` / `uIb` | 0x21 / 0x22 |
| uL_a / uL_b | `uLa` / `uLb` | 0x31 / 0x32 |
| hA_voip, hA_bulk, hA_probe | `hAv`, `hAb`, `hAp` (10.0.0.11–13) | — |
| hB_voip, hB_bulk, hB_probe | `hBv`, `hBb`, `hBp` (10.0.0.21–23) | — |
| xI_a / xI_b | `xIa` / `xIb` (10.0.0.31–32) | — |

**Nominal profile.**
- Bandwidths, buffers (§5.1) and base RTTs 20/40/60 ms (one-way 10/20/30 ms per direction in stage 2) are implemented exactly as approved.
- LTE-like slot parameters and per-underlay random loss are **not set** in the nominal profile. No approved values exist yet; they are scenario parameters to be defined and validated in Phase 2. Validation tests use explicitly labelled test-only impairments.

**Classification in this phase.**
- Class rules match the IPv4 host pair: VoIP = `hAv`↔`hBv`, Bulk = `hAb`↔`hBb`.
- Probe rules match UDP ports 7001/7002/7003, pinned to MPLS-like/Internet-like/LTE-like.
- Port/DSCP-based classification (§4 of revision 1, `PROJECT_OVERVIEW.md` §4) is a later refinement.
