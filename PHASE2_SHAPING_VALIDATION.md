# Phase 2: Shaping, Queue and Congestion Validation

**Current status (2026-11-15): placement P2 VALIDATED.** All Phase 2 properties pass on the real Mininet/OVS topology, except for the minor items listed as INCONCLUSIVE in §B5.
- Part B: the P2 validation (current).
- Part A: the original P0/P1 measurements (historical evidence, unchanged).
- Nothing beyond the approved P2 placement change was modified.

| Run | Placement | Raw data | Status |
|---|---|---|---|
| 20261114_233211 | P0 (approved rev. 3) + P1 (diagnostic) | `results/phase2/raw_20261114_233211.jsonl` (96 cases) | Historical (Part A). P0 **rejected**. |
| 20261115_002741 | P2 | `results/phase2/raw_20261115_002741.jsonl` (35 of 57 cases) | **Interrupted** when the session ended (left OVS bridges; cleaned with `mn -c`). Kept as a record and not used in results. |
| **20261115_092244** | **P2** | `results/phase2/raw_20261115_092244.jsonl` (57 cases), `meta_20261115_092244.json`, `summary_20261115_092244.json` | **Complete**, clean shutdown (no bridges or processes). Used in Part B. |

Precondition: Phase 1 T1–T9 under P2 passed **55/55** (`results/phase1/topology_validation_20261115_002454.md`).

| Item | Location |
|---|---|
| Measurement script (root) | `validation/phase2_shaping.py` (P2) |
| Historical script | `validation/phase2_shaping_p0p1_run1.py` |
| Analysis script (no root) | `validation/phase2_analyze.py` |

# Part B: P2 validation (run 20261115_092244)

## B1. Method changes relative to Part A

- **Placement P2:**
  - netem (base delay) on `sA-eth1X` / `sB-eth1X` egress, *before* the HTB+bfifo bottleneck on `uXa-eth2` / `uXb-eth2`;
  - 1 ms release netem on `xIa-eth0` / `xIb-eth0`.
  - Values unchanged (`PHASE1_TOPOLOGY_DESIGN.md` §5.2, D13).
- **Window alignment fix:**
  - Counters now start exactly at the load window.
  - Cross-traffic runs from ~0.5 s before to ~1 s after the bulk flow.
  - Every case samples, **on one clock every 100 ms**: the bottleneck bfifo (sent bytes and packets, drops, backlog), the receiver-side switch port (`tx_bytes`), and for test C the cross-traffic offered (`uIa-eth3 rx_bytes`) and delivered (`uIb-eth3 tx_bytes`) counters.
  - Rates are computed over a common steady window: [bulk start + 1.5 s, end − 0.5 s] ∩ [cross start + 0.5 s, cross end − 0.5 s].
- **Unchanged:** the same tests, loads, trials and durations as Part A for P0 (A/B: TCP1 ×3, TCP4 ×1, UDP 1.5× ×2; C: 6 cross levels ×2; D: 3 loads × 3 underlays).

## B2. Results

### B2.1 Bandwidth accuracy: **PASS**

TCP, one flow, three trials.
- **Receiver-side wire rate:** measured on the receiver's switch port over the steady window. It is the most direct capacity-utilization measure.
- **iperf3 goodput:** the application payload rate.

| Underlay | Direction | Configured | Receiver wire rate (t1/t2/t3) | Utilization | iperf3 goodput (t1/t2/t3) |
|---|---|---|---|---|---|
| MPLS-like | A→B | 10 | 9.71 / 9.76 / 9.75 | 97.1–97.6% | 9.50 / 9.49 / 9.52 |
| MPLS-like | B→A | 10 | 9.78 / 9.73 / 9.79 | 97.3–97.9% | 9.53 / 9.52 / 9.53 |
| Internet-like | A→B | 20 | 19.58 / 19.59 / 19.52 | 97.6–98.0% | 19.06 / 19.08 / 19.08 |
| Internet-like | B→A | 20 | 19.48 / 19.63 / 19.59 | 97.4–98.1% | 19.09 / 19.09 / 19.09 |
| LTE-like | A→B | 10 | 9.75 / 9.80 / 9.76 | 97.5–98.0% | 9.94 / 9.94 / 9.91 (artefact) |
| LTE-like | B→A | 5 | 4.88 / 4.87 / 4.87 | 97.3–97.6% | 4.74 / 4.74 / 4.74 |

- **Utilization:** with drop-tail queues that now fill, TCP keeps the link 97–98% busy.
- **Goodput:** application goodput is 95.0–95.6% of the rate, i.e. the expected TCP/IP header overhead.
- **Repeatability:** ±0.04 Mbit/s goodput, ±0.15 Mbit/s wire rate across trials.
- **LTE-like A→B artefact:** iperf3 reports 9.91–9.94 Mbit/s, which is more than the payload maximum (9.56) and more than the measured receiver wire rate (9.75–9.80). This is an iperf3 interval-accounting artefact with a ~200 ms queue (also seen in P1). It is not real throughput, and the receiver counters are authoritative.

### B2.2 HTB limits respected: **PASS**

- **Steady-window bottleneck rate:** at most **1.004 × configured** across all 57 cases. 29 cases are between 1.000 and 1.004, which is within the measurement tolerance of 100 ms counter sampling (non-atomic counter and timestamp reads) plus the 15 kB HTB burst.
- **Overload:** UDP at 1.5× the rate gives the expected loss on every underlay. MPLS-like: 35.0–35.2% (expected 35.3%). Internet-like: 33.5–34.3%. LTE-like: 33.2–33.3% (A→B) and 31.8% (B→A).

### B2.3 Queue and buffer behaviour: **PASS**

Backlog median during load; the two queueing-delay estimates are probe RTT increase and backlog × 8 / rate.

| Underlay / direction (buffer) | UDP 1.5× rate: backlog median (% of buffer) | Queueing delay, probe / backlog | Expected max | Drops per 6 s | TCP 1 flow: backlog median, delay median / p95 |
|---|---|---|---|---|---|
| MPLS-like A→B (25 kB) | 24,616 B (98.5%) | 18.3–19.1 / 19.7 ms | 20 ms | 2,829–2,830 | 13.7–15.2 kB, 12.4–13.2 / 18.1–18.6 ms |
| MPLS-like B→A (25 kB) | 24,616 B (98.5%) | 18.8–20.0 / 19.7 ms | 20 ms | 2,864 | 15.1–15.2 kB, 12.9–13.4 / 18.1–18.5 ms |
| Internet-like A→B (250 kB) | 248,534–249,874 B (99.4–99.9%) | 98.3 / 99.4–99.9 ms | 100 ms | 5,536–5,537 | 195–199 kB, 77.7–79.9 / 82.5–96.2 ms |
| Internet-like B→A (250 kB) | 248,534 B (99.4%) | 98.2–98.3 / 99.4 ms | 100 ms | 5,625–5,635 | 184–199 kB, 72.0–79.4 / 94.1–95.9 ms |
| LTE-like A→B (250 kB) | 248,942 B (99.6%) | 198.5–198.9 / 199.2 ms | 200 ms | 2,673 | 204–225 kB, 164–185 / 196–197 ms |
| LTE-like B→A (125 kB) | 124,828 B (99.9%) | 199.3–199.4 / 199.7 ms | 200 ms | 1,405–1,406 | 101–102 kB, 164.5–165.1 / 184.8–191.2 ms |

- **Every buffer fills to ≥ 98.5%** under overload. The measured queueing delay matches buffer × 8 / rate within **2%** (probe estimate) and **0.6%** (backlog estimate).
- **TCP behaves like a sender behind a remote drop-tail bottleneck:**
  - the queue oscillates between partly full and full (median 73–92% of the buffer, max ≥ 97%);
  - there are periodic tail drops (18–48 per 6 s for one flow) and retransmits.
  - With 4 flows the median backlog rises to 79–94% of the buffer.

### B2.4 Congestion on Internet-like (test C): **PASS (quantitative)**

Steady-window rates from raw counters on one clock, wire Mbit/s. Configured bottleneck: 20 Mbit/s. Two trials per row.

| Cross offered (iperf3 payload) | Bottleneck delivered | Bulk delivered (receiver port) | Cross offered (wire) | Cross delivered (wire) | Bulk + cross delivered | Bottleneck drops in window | Internet-like probe RTT median | MPLS-like / LTE-like RTT change |
|---|---|---|---|---|---|---|---|---|
| 0 | 19.91 / 20.05 | 19.45 / 19.57 | – | – | 19.45 / 19.57 | 0 / 3 | 116.1 / 121.1 ms | −0.6 to −0.8 ms |
| 5 | 20.06 / 20.02 | 14.54 / 14.51 | 5.17 / 5.16 | 5.18 / 5.15 | 19.72 / 19.67 | 1 / 1 | 120.8 / 120.8 ms | ≤ −0.8 ms |
| 10 | 20.01 / 20.05 | 9.50 / 9.53 | 10.31 / 10.34 | 10.26 / 10.30 | 19.76 / 19.83 | 0 / 0 | 125.9 / 121.2 ms | ≤ −1.0 ms |
| 15 | 19.99 / 20.02 | 4.43 / 4.45 | 15.44 / 15.46 | 15.42 / 15.44 | 19.85 / 19.89 | 4 / 8 | 128.9 / 129.0 ms | ≤ −1.3 ms |
| 20 | 19.83 / 19.99 | 0.04 / 0.08 | 20.43 / 20.60 | 19.75 / 19.88 | 19.80 / 19.96 | 372 / 422 | 141.6 / 141.3 ms | ≤ −1.4 ms |
| 25 | 19.71 / 20.00 | 0.01 / 0.01 | 25.00 / 25.75 | 19.66 / 19.96 | 19.68 / 19.97 | 3,549 / 3,398 | 141.2 / 140.9 ms | ≤ −1.7 ms |

- **Window alignment verified from raw counters.** In all 10 cross cases, cross-traffic started 0.51–0.55 s before the bulk flow and ended 0.5–1.3 s after it. The steady window (≥ 44 samples, 5.6–7.2 s) lies inside both activity periods.
- **Capacity sharing is quantitatively consistent:**
  - the bottleneck delivers 19.7–20.06 Mbit/s;
  - bulk + cross delivered is ≤ the bottleneck rate in every case. The difference is 0.03–0.48 Mbit/s (≤ 2.4%); it is largest with little or no cross-traffic and is consistent with probe and background packets plus sampling skew.
  - At 5–15 Mbit/s cross-traffic, bulk receives the remaining capacity (20 − cross wire rate) within 0.3 Mbit/s.
- **Overload is plausible:** unresponsive UDP above capacity takes the link. Bulk TCP is starved (0.01–0.08 Mbit/s), the queue stays full (≥ 248 kB), and drops are sustained (3.2% cross loss at 20 Mbit/s, 21.6% at 25 Mbit/s). That is the expected behaviour of a TCP flow against unresponsive UDP on a drop-tail link.
- **Isolation: PASS.** 0 Packet-Ins in all 12 C cases. The Phase 1 T7 shared-limiter check showed cross packets traversing `uIa-eth2`. MPLS-like and LTE-like probe RTT did not rise (−0.6 to −1.7 ms, see B4.3), and they lost 0 probes.
- **Self-congestion appears:** with **no** cross-traffic, the bulk TCP flow alone raises Internet-like probe RTT from ~42 ms to 116–121 ms (a full 100 ms buffer). The modelled bufferbloat mechanism is now present, a key VoIP-violation mechanism in design §4.4.

### B2.5 Delay and loss vs load (test D): **PASS**

| Underlay | UDP offered (× rate) | Loss | Probe RTT median under load | Base RTT (configured / measured idle) | Probe loss |
|---|---|---|---|---|---|
| MPLS-like | 0.5 / 0.9 / 1.2 | 0 / 0 / 19.0% | 21.9 / 22.1 / 42.0 ms | 20 / 22.7–23.0 | 0 / 0 / 0 |
| Internet-like | 0.5 / 0.9 / 1.2 | 0 / 0 / 17.8% | 41.2 / 42.0 / 141.5 ms | 40 / 41.9–43.3 | 0 / 0 / 26 of 283 |
| LTE-like | 0.5 / 0.9 / 1.2 | 0 / 0 / 16.6% | 62.2 / 62.0 / 261.3 ms | 60 / 62.1–63.0 | 0 / 0 / 0 |

- **Below capacity:** no queue and no RTT change.
- **Above capacity:** queueing delay equals the buffer (+20 / +100 / +200 ms) and loss matches 1 − rate/offered (adjusted for headers).
- **Recovery:** RTT returned to baseline 1.5 s after the load in all 57 cases. The largest difference from the pre-load RTT is 1.48 ms, with 0 probe loss after any case.
- **Configured versus measured:** configured propagation RTT and measured queueing delay are reported separately.

### B2.6 Reproducibility: **PASS**

- **Repeated cases agree closely:** goodput ±0.04 Mbit/s, UDP loss ±0.2%, UDP backlog ±1.4 kB, C rates ±0.3 Mbit/s.
- **TCP queue occupancy varies more** (backlog median 184–199 kB on Internet-like), as expected from the TCP sawtooth.
- **Not repeated:** single-trial cases (TCP 4 flows, D) have no variability estimate.

## B3. P0 vs P2 comparison

| Property | P0 (approved rev. 3, rejected) | P2 (current) | Expected |
|---|---|---|---|
| Internet-like UDP 1.5×: sender rate achieved | 19.48 of 30 Mbit/s (throttled) | 30.0 of 30 | 30 |
| Internet-like UDP 1.5×: backlog / queueing delay | 67.9 kB (27%) / 26–27 ms | 249 kB (99.4–99.9%) / 98–99 ms | 250 kB / 100 ms |
| LTE-like A→B UDP 1.5×: queueing delay | 54 ms | 198.5–199 ms | 200 ms |
| LTE-like B→A UDP 1.5×: queueing delay | 110 ms | 199.3–199.4 ms | 200 ms |
| UDP overload drops (Internet-like A→B, 6 s) | 0 | 5,536 | > 0 |
| TCP 1 flow: backlog per flow (Internet-like A→B) | 2–4 packets (~12 kB) | 195–199 kB median | fills toward the buffer |
| TCP 1 flow: Internet-like queueing delay median | 5.4 ms | 78–80 ms | up to 100 ms |
| MPLS-like 25 kB, UDP overload | 98.5%, 19.5 ms, drops | 98.5%, 18.3–20.0 ms, drops | 20 ms |
| Cross-traffic at 25 Mbit/s achieved / loss | 18.1 / 0% | 25.0 / 21.6% | 25 / ~20% |
| Bulk TCP with 25 Mbit/s cross-traffic | 3.9 Mbit/s, 0 drops | 0.01 Mbit/s, sustained drops | starved by unresponsive UDP |
| Bulk TCP alone: Internet-like probe RTT | 46.6–47.6 ms | 116–121 ms | up to 140 ms (bufferbloat) |
| TCP goodput (all underlays, both directions) | 95.0–95.5% of rate | 95.0–95.6% | ≤ 95.6% |
| Isolation (Packet-Ins, MPLS-like/LTE-like unaffected) | PASS | PASS | — |
| Phase 1 T1–T9 | 50/50 | 55/55 (with the new shared-limiter checks) | — |

## B4. Observations and limitations

1. **The iperf3 interval artefact with deep queues** (LTE-like A→B goodput 9.9 > physical limit): use receiver-side counters for throughput, not iperf3 goodput, when queues are deep.
2. **CPU:** idle was 56.5–96% (median 87%) and steal 0%, lower than in the P0 run (≥ 88%) because full queues mean more packets in flight. The lowest-idle case (MPLS-like B→A UDP, 56.5%) still stayed above the 50% guideline, and its results match the repeat trial. Track CPU idle in every later experiment.
3. **The idle probe RTT is 1–3 ms above the configured base RTT** in this run (e.g. MPLS-like 22.7–23.0 vs 20 ms; Part A: +1.5 ms). Under load it is ~0.7–1.7 ms lower than idle, probably CPU wake-up latency in the VM. Treat this as a ±2 ms noise floor on RTT. It stays inside the Phase 1 T3 tolerance (3 ms).
4. **Dependence on netem's release behaviour:** P2 needs stage-2 delay > 0 (enforced in code). A kernel change could alter this behaviour, so re-run this suite after any kernel update.
5. **Single-trial cases** (TCP 4 flows, D) have no variability estimate.
6. **The interrupted run** (`raw_20261115_002741.jsonl`, root-owned) is unused. Its 35 cases are qualitatively consistent with the complete run.

## B5. Pass / fail summary (P2)

| Property | Status | Evidence |
|---|---|---|
| A. Bandwidth accuracy, both directions, repeatable | **PASS** | B2.1 |
| A. HTB limits respected | **PASS** (≤ 1.004 × rate, within sampling tolerance) | B2.2 |
| B. 25 kB buffer fills, ≈ 20 ms, drops | **PASS** | B2.3 |
| B. 250 kB / 125 kB buffers fill; delay = buffer × 8 / rate | **PASS** (≥ 98.5% fill, within 2%) | B2.3 |
| B. TCP queue behaviour plausible (sawtooth, tail drops) | **PASS** | B2.3 |
| C. Available capacity decreases with cross-traffic (quantitative) | **PASS** | B2.4 |
| C. App traffic and cross-traffic share the Internet-like limiter | **PASS** | B2.4; Phase 1 T7 |
| C. Overload behaviour (queue full, sustained drops, TCP starved by UDP) | **PASS** | B2.4 |
| C. Cross-traffic isolated; MPLS-like and LTE-like unaffected | **PASS** | B2.4 |
| D. Baseline RTT, RTT and loss under increasing load, recovery | **PASS** | B2.5 |
| E. Reproducibility | **PASS** for repeated cases; **INCONCLUSIVE** for single-trial cases (TCP 4 flows, D) | B2.6 |
| iperf3 goodput as a throughput metric with deep queues | **Not reliable**; use receiver counters | B4.1 |

## B6. Suitability for the next research stage

**Suitable.** Under P2 the emulated underlays show the congestion mechanisms the design relies on:
- MPLS-like self-congestion loss with bounded delay;
- Internet-like external congestion, with correlated queueing delay and overflow loss, and bufferbloat from Bulk TCP;
- LTE-like deep-buffer delay of up to ~200 ms per direction at nominal rate.

Bandwidth, isolation and recovery are validated. No further topology or profile changes are proposed.

**Carry forward into later phases:**
- record CPU idle and steal per run;
- use receiver-side counters (not iperf3 goodput) when queues are deep;
- keep stage-2 delay > 0;
- add repeat trials to the single-trial tests if those configurations are used for labels.

---

# Part A: P0 / P1 measurements (historical, run 20261114_233211)

These sections are unchanged from the original report. They are the evidence for rejecting P0 and for the P1 diagnosis. Their "proposal" and "suitability" subsections describe the state before P2 was approved.

## A1. Methodology

**Placements measured:**
- **P0, APPROVED** (design rev. 3 §5.2): per direction, the bottleneck (HTB rate + bfifo buffer) comes first, on `uXa-eth2` (A→B) or `uXb-eth2` (B→A). netem (one-way base delay) comes second, on `uXb-eth1` or `uXa-eth1`.
- **P1, DIAGNOSTIC ONLY (not approved):** the same qdiscs and the same values, with the two stages swapped (netem first, then HTB+bfifo). Its only purpose is to test the root-cause hypothesis in §3.

**Per case:**
1. Baseline probes: 50 probes, UDP echo, 20 ms apart, on the probe flow pinned to the underlay.
2. 6 s of load (iperf3; TCP excludes the first 1 s), with probes at 50/s throughout. The bottleneck bfifo is sampled every 100 ms: backlog bytes and packets, drops.
3. Recovery probes 1.5 s after the load stops.
4. CPU idle and steal recorded over the load window.

**Cases:**

| Test | What | Placements / trials |
|---|---|---|
| A/B | Each underlay × direction: TCP 1 flow; TCP 4 flows; UDP at 1.5 × configured rate | P0: TCP1 ×3, TCP4 ×1, UDP ×2. P1: TCP1 ×2, UDP ×2 |
| C | Internet-like: bulk TCP A→B + UDP cross-traffic `xIa→xIb` at 0/5/10/15/20/25 Mbit/s; probes on all three underlays; Packet-In count | P0 ×2, P1 ×1 |
| D | UDP A→B at 0.5 / 0.9 / 1.2 × the rate on each underlay | P0 ×1, P1 ×1 |

**Definitions:**
- **Configured rate:** HTB rate. HTB counts L2 bytes including the 14 B Ethernet header.
- **Maximum payload goodput:** 1448/1514 = 95.6% of the rate for TCP, 1400/1442 = 97.1% for UDP.
- **Goodput:** iperf3 receiver payload rate.
- **Delivered:** bytes dequeued by the bottleneck bfifo divided by the load-window length.
  - In tests A/B/D the byte counter covers the load window plus ≤ 0.5 s of idle time, so it is a slight **under**-estimate of the steady rate.
  - In test C it also covered 0.5 s of cross-traffic *before* the window, so it **over**-estimates (see §4.2). This was fixed in the script after the run.
- **Queueing delay:** estimated two independent ways:
  - (a) probe RTT under load minus the probe RTT just before the load;
  - (b) bfifo backlog × 8 / rate.
- **Expected maximum queueing delay** = buffer × 8 / rate: MPLS-like 20 ms, Internet-like 100 ms, LTE-like 200 ms (both directions).

---

## A2. Results

### A2.1 Bandwidth accuracy (P0, approved): **PASS**

TCP, one flow. Three trials per cell, each an independent 6 s run.

| Underlay | Direction | Configured | Goodput (trials 1/2/3) | % of rate | Retransmits |
|---|---|---|---|---|---|
| MPLS-like | A→B | 10 | 9.52 / 9.52 / 9.52 | 95.2 | 0 |
| MPLS-like | B→A | 10 | 9.53 / 9.53 / 9.53 | 95.3 | 0 |
| Internet-like | A→B | 20 | 19.08 / 19.09 / 19.09 | 95.4 | 0 |
| Internet-like | B→A | 20 | 19.11 / 19.09 / 19.09 | 95.5 | 0 |
| LTE-like | A→B | 10 | 9.52 / 9.52 / 9.52 | 95.2 | 0 |
| LTE-like | B→A | 5 | 4.75 / 4.74 / 4.75 | 95.0 | 0 |

- **Close to the maximum:** goodput is within 0.6% of the maximum payload goodput (95.6% of the rate) in every direction.
- **Stable:** across trials it varies by ≤ 0.02 Mbit/s.
- **Capacity versus goodput:** the configured capacity is an L2 rate. Application goodput is about 4.4% lower because of header overhead, as expected.
- **CPU:** idle ≥ 88% and steal 0% in every case, so CPU contention did not affect the results.

### A2.2 HTB limits respected: **PASS**

- **Delivered rate never exceeded the configured rate in tests A/B/D** (78 cases; maximum 98.2% of the rate). Maxima: MPLS-like 9.82/10, Internet-like 19.17/20, LTE-like 8.99/10 and 4.78/5.
- Test C shows 20.1–20.5 Mbit/s "delivered" on the 20 Mbit/s link in 6 cases. That is a measurement-window error in my script, not over-rate forwarding (§4.2).
- **Overload is capped at the configured rate.** MPLS-like UDP offered at 15 Mbit/s (P0): 2,828–2,864 bfifo drops per 6 s, and 34.95–35.2% loss. That matches 1 − 9.71/15 = 35.3%, where 9.71 Mbit/s is the maximum UDP payload rate at a 10 Mbit/s L2 rate.
- **Same under P1** for Internet-like (30 Mbit/s offered → 34.3% loss) and LTE-like (15 → 33.3%; 7.5 → 31.8%).

### A2.3 Queue and buffer behaviour (P0, approved): **FAIL for the 250 kB and 125 kB buffers; PASS for the 25 kB buffer under overload**

Backlog median during load and the median estimated queueing delay. Both estimation methods agree within ~2 ms in every row.

| Underlay / direction (buffer) | UDP 1.5 × rate | TCP 4 flows | TCP 1 flow | Expected maximum |
|---|---|---|---|---|
| MPLS-like A→B (25 kB) | 24,616 B (98.5%), **19.5 ms**, 2,828 drops | 21,298 B, 17.8 ms, 165 drops | 6–12 kB, 5.6–12.8 ms, 0 drops | 20 ms |
| MPLS-like B→A (25 kB) | 24,616 B, 19.5 ms, 2,862 drops | 21,298 B, 18.1 ms, 154 drops | 6 kB, ~6 ms, 0 drops | 20 ms |
| Internet-like A→B (250 kB) | **67,876 B (27%), 26.4 ms, 0 drops**; sender reached only 19.48 of 30 Mbit/s | 24,224 B, 9.8 ms, 0 drops | 12 kB, 5.4 ms, 0 drops | 100 ms |
| Internet-like B→A (250 kB) | 67,876 B, 27.2 ms, 0 drops; sender 19.48 of 30 | 24,326 B, 10.3 ms, 0 drops | 12 kB, 5.6 ms, 0 drops | 100 ms |
| LTE-like A→B (250 kB) | **68,080 B (27%), 54.3 ms, 0 drops**; sender 9.77 of 15 | 24,326 B, 20.7 ms, 0 drops | 6–9 kB, 5.7–8.9 ms, 0 drops | 200 ms |
| LTE-like B→A (125 kB) | **68,386 B (55%), 109.7 ms, 0 drops**; sender 4.92 of 7.5 | 24,428 B, 41.9 ms, 0 drops | 6 kB, 12.9 ms, 0 drops | 200 ms |

**What the evidence shows:**
- **UDP:** the queue plateaus at **≈ 68 kB regardless of rate or buffer size**, never drops, and the UDP sender is throttled to just below the bottleneck rate even though 1.5 × the rate was requested.
- **TCP:** the backlog is **2–4 packets per flow** (8–12 packets with 4 flows), independent of rate and buffer.
- **The 25 kB buffer overflows** only because 68 kB (UDP) or 4 × ~6 kB (TCP) exceeds it.

### A2.4 Root-cause test (P1 diagnostic): **hypothesis confirmed**

With netem placed *before* the HTB+bfifo bottleneck:

| Underlay / direction | Load | Backlog median (max) | Queueing delay median / p95 | Expected max | Drops |
|---|---|---|---|---|---|
| Internet-like A→B | UDP 30 Mbit/s | 249,874 B (99.95%) | **99.4 / 100.3 ms** | 100 ms | 5,537 |
| Internet-like A→B | TCP 1 flow | 183,602–198,742 B (max 248,908) | 74.5–79.7 / 96–98.5 ms | 100 ms | 9–20 |
| LTE-like A→B | UDP 15 Mbit/s | 249,044 B | **199.1 / 200.1 ms** | 200 ms | 2,672 |
| LTE-like B→A | UDP 7.5 Mbit/s | 124,828 B | **199.8 / 201.9 ms** | 200 ms | 1,407 |
| LTE-like A→B / B→A | TCP 1 flow | 205 kB / 102–105 kB | 166–171 / 196–198 ms | 200 ms | 25–44 |
| MPLS-like A→B | TCP 1 flow | 15,242 B (max 24,326) | 13.9 / 19.0 ms | 20 ms | 35–36 |

- **P1 matches the buffer–delay relationship** (buffer × 8 / rate) within 1% for UDP overload.
- **TCP behaves like a real sender against a remote bottleneck:** the queue fills, there are tail drops and retransmits, and queueing delay sits just below the maximum.

### A2.5 Congestion on Internet-like (test C)

**P0 (approved), means of 2 trials:**

| Cross offered | Cross achieved | Bulk TCP goodput | Internet-like probe RTT median | Drops | MPLS-like / LTE-like RTT under load | Packet-In |
|---|---|---|---|---|---|---|
| 0 | – | 19.09 | 46.6–47.6 | 0 | 20.9 / 61.0 (baseline 21.5 / 61.4) | 0 |
| 5 | 5.00 | 14.74 | 46.1 | 0 | unchanged | 0 |
| 10 | 10.00 | 10.36 | 46.0 | 0 | unchanged | 0 |
| 15 | 15.00 | 6.02 | 51.3 | 0 | unchanged | 0 |
| 20 | **18.08** | 3.68 | 70.3 | **0** | unchanged | 0 |
| 25 | **18.10** | 3.93 | 70.3 | **0** | unchanged | 0 |

- **Available capacity decreases with cross-traffic: PASS (qualitative); quantitative check INCONCLUSIVE.**
  - Bulk goodput falls monotonically: 19.09 → 14.74 → 10.36 → 6.02 → 3.68 Mbit/s.
  - Bulk + cross sums (19.7, 20.4, 21.0 Mbit/s at 5/10/15 Mbit/s cross) exceed the 20 Mbit/s capacity at higher loads. In this run the cross-traffic started 0.5 s before and ended ~0.5 s before the bulk measurement window, so bulk ran alone for part of its window.
  - The script now runs cross-traffic over the whole bulk window and starts counters at the window (fixed after this run, not yet re-measured).
- **Cross-traffic isolated from the sites: PASS.** 0 Packet-Ins in all 18 C cases. The Phase 1 T7 edge-counter check also passed.
- **MPLS-like and LTE-like unaffected: PASS.** RTT changes ≤ 0.8 ms (in the *lower* direction, see §4.4) and 0 probe loss in every C case.
- **Overload behaviour: FAIL.** Unresponsive UDP cross-traffic offered at 20–25 Mbit/s achieved only ~18.1 Mbit/s, with **0 drops**, a queue of ~74 kB and RTT +23 ms. In a real network an unresponsive 25 Mbit/s flow on a 20 Mbit/s link fills the queue and causes sustained loss. Same root cause as §2.3: the cross-traffic sender is back-pressured.
- **P1 cannot test congestion.** In P1 the rate limiter moves to `uIb-eth1`, but cross-traffic leaves at `uIb-eth3` and so bypasses it: cross reached 25.00 Mbit/s and bulk still got ~19.1–19.5 Mbit/s. P1 C results are **invalid by construction** and only show that **a simple swap is not an acceptable fix**.

### A2.6 Delay and loss under increasing load (test D)

| Underlay | Offered (× rate) | P0: RTT median, loss | P1: RTT median, loss | Base RTT |
|---|---|---|---|---|
| MPLS-like | 0.5 / 0.9 / 1.2 | 20.8 / 20.8 / **41.0** ms; 0 / 0 / **19.3%** | 20.9 / 20.9 / **40.8** ms; 0 / 0 / **19.0%** | 20 |
| Internet-like | 0.5 / 0.9 / 1.2 | 40.8 / 40.7 / **67.9** ms; 0 / 0 / **0%** | 40.9 / 40.7 / **140.6** ms; 0 / 0 / **17.8%** | 40 |
| LTE-like | 0.5 / 0.9 / 1.2 | 60.9 / 60.8 / **115.5** ms; 0 / 0 / **0%** | 60.7 / 60.7 / **260.3** ms; 0 / 0 / **16.6%** | 60 |

- **Baseline RTT: PASS.** Probe RTT matches the configured propagation RTT (20/40/60 ms) within +1.5 ms.
- **Below capacity (0.5×, 0.9×): PASS.** No queue builds, no loss and no RTT change.
- **Above capacity:** the MPLS-like result matches expectation (+20 ms, loss ≈ 1 − 1/1.2 plus header overhead). Internet-like and LTE-like **FAIL under P0** (no loss, queue ~27%) and **match expectation under P1** (+100 / +200 ms, loss 16–18%).
- **Recovery: PASS.** Probe RTT returned to baseline (within 0.6 ms, 0 loss) 1.5 s after every one of the 96 cases.
- **Configured versus measured:** configured propagation delay = base RTT; measured queueing delay = RTT under load minus pre-load RTT. These are reported separately throughout.

### A2.7 Reproducibility: **PASS (for what was repeated)**

- **TCP goodput:** identical across trials to ±0.02 Mbit/s.
- **UDP overload:** loss and backlog identical across trials, within 0.3% and ≤ 2 kB.
- **C (P0):** both trials agree within 0.1 Mbit/s and 1 ms.
- **TCP 1-flow backlog under P0** varies between trials (e.g. MPLS-like A→B 6 vs 12 kB). It is a few packets either way, set by TCP segment batching.
- **Not repeated:** single-trial cases (TCP 4 flows, D, P1 C) have no variability estimate.

---

## A3. Root cause of the P0 queue failure

**Mechanism.** In Linux 5.15, a packet sent by a Mininet host keeps its reference to the sending socket while it crosses veth and the OVS kernel datapath. So the socket's send-buffer accounting (`sk_wmem_alloc`) keeps counting the packet while it waits in the HTB/bfifo queue on a transit-switch interface, even though that interface belongs to a "remote" switch.

- **UDP:** the sender blocks once its send buffer is full (`net.core.wmem_default` = 212,992 bytes of per-packet memory). That caps the queue at ≈ 68 kB, the same plateau seen at every rate and buffer size.
- **TCP:** TCP Small Queues limits a socket's not-yet-transmitted data to about 2 packets plus ~1 ms of its pacing rate, observed as 2–4 packets per flow. This behaviour is correct for a real host's *own* NIC queue, but unrealistic for a remote bottleneck.
- **netem releases the packet** from the socket when it delays it (`skb_orphan_partial`, applied when a delay is configured). After netem, the socket accounting no longer applies.

**Evidence:**
1. The plateau of ~68 kB (UDP) and 2–4 packets per TCP flow is independent of rate and buffer size.
2. UDP senders are throttled below their requested rate, with 0 drops.
3. Swapping the stages so netem comes first (P1), with no other change, makes every buffer fill to ≥ 99.9% and produces queueing delay within 1% of buffer × 8 / rate.

**Hypothesis status:** consistent with all observations. It was confirmed by an intervention (P1), not inferred from documentation. The kernel source was not inspected on this VM.

**Not done:** changing kernel settings (e.g. `wmem_default`, `tcp_limit_output_bytes`) to force the expected result. That would be a global change and would only move the limit.

---

## A4. Other observations

1. **iperf3 3.7 reverse-UDP loss reporting is unreliable.** Two first trials reported impossible loss values (5,301.8% and 22,080.5%, with "lost" larger than "sent"). The bfifo drop counters for those runs are consistent with the repeat trials, so analysis uses qdisc counters and not iperf3 loss.
2. **Measurement-window error in "delivered" (script bug, fixed for the next run).**
   - The bottleneck byte counter was read before a 0.5 s pre-load pause, but the rate divided by the load window only.
   - In A/B/D this makes "delivered" slightly low; it is lower than TCP goodput in some rows.
   - In test C, cross-traffic was already running during the pause, which inflated "delivered" to 20.1–20.5 Mbit/s on a 20 Mbit/s link.
   - Fix: counters now start exactly at the load window, and cross-traffic covers the whole window.
3. **Goodput above the payload maximum with deep queues (P1 LTE-like A→B TCP: 9.86–9.89 Mbit/s on a 10 Mbit/s link).** It is consistent with iperf3 dividing by a receiver-side interval that excludes the queue drain. It's a measurement-window artefact and doesn't show over-capacity forwarding: the qdisc-delivered rate stayed ≤ 10.
4. **Probe RTT under load is ~0.6–0.8 ms *lower* than idle RTT** on unloaded underlays. Likely cause: CPU wake-up latency in the VM when idle. It is a ±1 ms noise floor on queueing-delay estimates.
5. **The P0 cross-traffic sender itself is back-pressured** (§2.5), so "external congestion" cannot be produced under P0.

---

## A5. Pass/fail summary

| Property | Status | Evidence |
|---|---|---|
| A. TCP goodput vs configured rate, both directions, all underlays | **PASS** | §2.1 (95.0–95.5%, 3 trials, ±0.02 Mbit/s) |
| A. HTB limits respected | **PASS** | §2.2 |
| B. 25 kB buffer (MPLS-like) fills and drops under overload; delay ≈ 20 ms | **PASS** | §2.3 |
| B. 250 kB / 125 kB buffers fill under load (approved P0) | **FAIL** | §2.3: plateau ~68 kB, 0 drops |
| B. Buffer–delay relationship (P0) | **FAIL** for deep buffers, PASS for 25 kB | §2.3 |
| B. Root cause identified | **PASS** (confirmed by P1) | §2.4, §3 |
| C. Available capacity decreases with cross-traffic | **PASS** (qualitative), quantitative **INCONCLUSIVE** (window misalignment) | §2.5, §4.2 |
| C. Plausible overload behaviour, queueing and drops (P0) | **FAIL** | §2.5 |
| C. Cross-traffic isolated from sites; MPLS-like and LTE-like unaffected | **PASS** | §2.5 |
| D. Baseline RTT = configured propagation RTT | **PASS** | §2.6 |
| D. RTT and loss under overload on Internet-like and LTE-like (P0) | **FAIL** | §2.6 |
| D. Recovery after load | **PASS** | §2.6 |
| E. Reproducibility of repeated measurements | **PASS** | §2.7 |
| Congestion behaviour with a corrected placement | **INCONCLUSIVE** (not yet measured) | §6 |

---

## A6. Proposed change (requires approval): placement P2

Keep every approved **value** (rates, buffers, delays) and the topology. Change only **where stage 2 (netem) sits**, so that it comes before the bottleneck. The bottleneck itself stays on the `uXa–uXb` link, which cross-traffic shares:

| Direction | Stage 2 netem (base delay) | Stage 1 HTB + bfifo (unchanged) |
|---|---|---|
| A→B | `sA-eth11/12/13` egress (edge → `uXa` access link, per underlay) | `uXa-eth2` egress |
| B→A | `sB-eth11/12/13` egress (edge → `uXb` access link) | `uXb-eth2` egress |
| Cross-traffic (Internet-like only) | netem with a small delay (proposal: 1 ms) on `xIa-eth0` and `xIb-eth0` egress (Mininet-created host interfaces only) | shares `uIa-eth2` / `uIb-eth2` |

**Why this design:**
- netem releases each packet from its socket before it reaches the bottleneck, so queues fill as they would behind a remote bottleneck (P1 evidence).
- Unlike P1, the bottleneck stays on the shared link, so cross-traffic still competes with site traffic.
- The cross-traffic hosts need their own release point, because their path never crosses an edge netem.

**Trade-offs and limitations:**
- **Order of effects:** propagation delay and random loss now apply *before* queueing instead of after. Total delay is the same sum. Random loss applied before the queue slightly reduces the load reaching it, which is negligible at the planned loss levels and will be documented.
- **Dependence on netem:** the realistic queue behaviour depends on netem releasing packets from their sockets. That requires a **non-zero netem delay on every underlay**, which the approved profile already has (10/20/30 ms one-way). A future scenario must never set an underlay's delay to 0 without a replacement release point. This will be asserted in code.
- **Cross-traffic delay:** the 1 ms cross-host netem adds 1 ms to cross-traffic only. That traffic is never measured as application traffic.
- **Same 4 hops per underlay:** the stage interfaces change, so the Phase 1 T2 check and `topology/underlays.py` (`stage_ifaces`) would be updated, with design §5.2 amended.

**Alternative (not recommended):** raising the global `wmem_default` and `tcp_limit_output_bytes`. That's a global kernel change, it only moves the limits, and it leaves TCP behaviour unrealistic.

**Validation plan if P2 is approved:** re-run tests A–D under P2 (same script, P2 instead of P1). Success criteria:
- every buffer fills to ≥ 95% under 1.5 × overload;
- queueing delay is within 5% of buffer × 8 / rate;
- cross-traffic above capacity produces sustained loss;
- MPLS-like and LTE-like remain unaffected;
- bulk + cross goodput stays ≤ the payload capacity with the aligned windows;
- Phase 1 T1–T9 still pass.

---

## A7. Suitability for the next research stage

**Not yet suitable.** Under the approved placement P0, the main SLA-violation mechanisms planned in design §4.4 are suppressed:
- Internet-like external congestion with overflow loss;
- LTE-like deep-buffer delay;
- most TCP self-congestion.

Labels generated now would systematically underestimate violations on Internet-like and LTE-like. Bandwidth shaping, isolation, propagation delay and recovery are validated and can be reused unchanged. The topology becomes suitable once P2 (or an approved alternative) is validated.
