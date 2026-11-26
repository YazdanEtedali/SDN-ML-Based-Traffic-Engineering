# Dataset Design (Phase 3: design and preparation)

Status labels used in this document: **IMPLEMENTED**, **TESTED** (unit tests, no root, synthetic data), **PROPOSED** (needs your approval), **NOT YET VALIDATED** (needs real experiment data).

No large-scale data generation has been run. The pipeline code (`dataset/`) is IMPLEMENTED and TESTED on synthetic telemetry. Traffic generators for the application ground truth are **not yet implemented** (§5).

Schema details: `DATASET_SCHEMA.md`. Storage protection: `STORAGE_MONITOR.md`.

---

## 1. Prediction task (APPROVED in `CLAUDE.md` §6)

- **Target:** `P(SLA_VIOLATION = 1 | features at T)` for application class `c ∈ {voip, bulk}` on underlay `u ∈ {M, I, L}`, where `u` is the underlay that actually carried the class.
- **One sample** = `decision_time T × application_class c × actual_underlay u`.
- **Horizon:** `H = 5 s` initially. The pipeline is parameterized so `H ∈ {2, 5, 10}` can be generated from the same raw data without re-running experiments.

## 2. Sample definition (PROPOSED)

- **Decision grid:** `T_k = t0 + k·Δ`, with `Δ = 1 s` (equal to the telemetry interval), aligned to whole seconds.
- **Actual underlay:** `u` is the policy **applied and confirmed** on both edges at `T` (controller tier C: `policy_applied = true`, `applied_underlay_sA = applied_underlay_sB = u`).
- **A sample is VALID only if all of these hold:**
  1. the applied underlay of class `c` is the same on both edges throughout `[T − 1 s, T + H]`. There is no policy change, migration or reconcile gap inside the label window, so the label describes one underlay;
  2. the label window satisfies the minimum-measurement rules (§3.3);
  3. every **required** feature has at least one record with `t_avail ≤ T`. Optional features may be missing; they are carried as `null` with a missing flag.

  Invalid samples are **kept in a separate rejects file with a reason**, and never silently dropped or zero-filled.
- **Counterfactual policy:** labels exist only for the underlay actually used (no counterfactual labels, `CLAUDE.md` §6). All six (class, underlay) combinations are covered because the experiment matrix pins each class to each underlay in separate runs or segments (§4).

## 3. Labels and SLA evaluation (definitions PROPOSED; thresholds UNRESOLVED)

The thresholds are **not final**. They live in `dataset/config/sla_thresholds.json`, marked `"status": "PROVISIONAL"`. The pipeline refuses to tag a dataset as `final` while they are provisional. The candidate values below come from the Phase 1 literature anchors (`PHASE1_TOPOLOGY_DESIGN.md` §4). The literature review is still open.

### 3.1 VoIP-like

**Measured from the VoIP application's own packets** (tier L ground truth, never features). The future VoIP generator must log, per packet: sequence number, send time, receive time, echo-return time.

| Condition | Statistic over the label window | Candidate threshold | Note |
|---|---|---|---|
| Delay | mean application **RTT** (echo) | ≤ 200 ms | **RTT, not one-way delay.** Derived from Y.1541 Class 0 (100 ms one-way) **assuming symmetric delay**. With RTT we cannot establish one-way compliance and will not claim it. |
| Jitter | RFC 3550 interarrival jitter J, **per direction**, value at window end | ≤ 30 ms | J uses transit-time differences, so a constant clock offset cancels. It is not the Y.1541 IPDV statistic. |
| Loss | per direction: 1 − received / sent for packets **sent** in the window | ≤ 1% | Packets arriving after a playout deadline are **not** counted as lost (no playout model yet). |

**Label:** 1 if **any** condition fails in **either** direction, otherwise 0.

### 3.2 Bulk Data Transfer

| Condition | Statistic | Candidate threshold | Note |
|---|---|---|---|
| Goodput | receiver-side payload goodput over the window, from receiver-side counters sampled every 100 ms, **not** iperf3 interval goodput (Phase 2 lesson) | ≥ 0.9 × class demand | Bulk flows are rate-capped (iperf3 `-b`), so the demand is defined. The 0.9 margin absorbs the TCP sawtooth. |

There are no other Bulk conditions. Bulk is not delay-sensitive in this project.

### 3.3 Minimum measurement rules (PROPOSED)

| Class | Rule | If violated |
|---|---|---|
| VoIP | ≥ 90% of the expected packets were **sent** in the window per direction (50 pkt/s × H); ≥ 10 RTT samples | label = `null`, reason `insufficient_send` / `insufficient_rtt` |
| VoIP | Loss resolution: with H = 2 s, 100 packets, so 1% = 1 packet | flag `low_loss_resolution` for H < 5 s |
| Bulk | receiver counters present for ≥ 90% of the window; flow active for the whole window | label = `null`, reason `incomplete_goodput` |
| Both | the label window lies entirely inside the experiment's active traffic period (no ramp-up or tail) | label = `null`, reason `outside_traffic_period` |

**Missing ground truth always gives a `null` label, never 0.**

### 3.4 What RTT-based measurement allows us to claim

- **Probe features and VoIP labels are both RTT-based.** Delay results are reported as "RTT ≤ X ms under a symmetric-delay assumption", never as ITU one-way compliance.
- **Probe directional loss and per-direction RFC 3550 jitter are legitimate one-way statistics,** because they need no clock synchronization.
- **One-way delay is not used** anywhere until it is validated (`CLAUDE.md` §6).

## 4. Experiment matrix (PROPOSED, not executed)

Every run uses the validated P2 topology and the nominal profile. Scenario changes are applied only through approved mechanisms:
- stage-2 netem **delay steps** and **loss** (no random per-packet jitter);
- `netem slot` for LTE-like jitter (D3);
- HTB **rate changes** for LTE-like capacity;
- **cross-traffic** for Internet-like congestion;
- **link down/up** for outages.

All randomness comes from a per-run `seed`. Each run stores its full trace (tier G) and configuration.

### 4.1 Scenario families

| ID | Family | What changes (ground truth, tier G) | Main target |
|---|---|---|---|
| S0 | Normal | nominal profile only | negatives on every combination |
| S1 | Gradual degradation | delay ramp (+0 → +120 ms over 60 s) or loss ramp (0 → 3%) on one underlay | early-warning behaviour |
| S2 | Sudden degradation | step: +80 ms delay, or 5% loss, or rate drop; held 20–40 s | abrupt transitions |
| S3 | Recovery | S1/S2 followed by a return to nominal | the label returns to 0; lag effects |
| S4 | Internet-like congestion | cross-traffic UDP load trace: steps and bursts at 0–125% of 20 Mbit/s | queueing delay + overflow loss |
| S5 | LTE-like capacity variation | HTB rate trace in [3, 15] / [1.5, 7.5] Mbit/s (asymmetric); random walk or step, seeded | deep-buffer delay |
| S6 | Loss episodes | Gilbert-like on/off loss bursts (netem `loss`, seeded schedule) | loss-driven violations |
| S7 | Outage | bottleneck link down 2–5 s, then up | emergency cases (rare) |
| S8 | Mixed | two underlays degraded simultaneously | |

### 4.2 Factors and run plan

- **Placement:** the 9 `(voip_underlay, bulk_underlay)` assignments. Each run pins both classes, so each run yields samples for 2 of the 6 combinations, including co-location (both classes on one underlay → self-congestion).
- **Demand:** VoIP {2, 6} calls (G.711-like, 50 pkt/s per direction per call); Bulk {2, 5, 8} Mbit/s, rate-capped.
- **Seeds:** 3 per cell initially. Run length 180 s (60 s nominal lead-in, 90 s scenario, 30 s tail/recovery).
- **Staging:**
  - **Pilot** (about 12 runs, about 1 h): S0 + S2 + S4 + S5 on a subset. Purpose: validate the generators, label quality, prevalence and storage rate.
    - **EXECUTED 2026-11-15** with the user's matrix: S0/S2/S4/S5 × MI, IL, LM; 2 calls, 5 Mbit/s; seed 1. 12/12 runs validated; 3,960 samples; 63 violations (1.6%), all Bulk; **0 VoIP violations**. See `PILOT_QUALITY_REPORT.md` and `TRAFFIC_AND_RUNNER.md`.
    - **Deviation:** S2 now returns to nominal after its 20–40 s hold, as this table specifies. The first implementation held the step until the end of the scenario period. S3 currently has the same schedule shape as S2; it needs a distinct definition before the main dataset.
  - **Main:** sized from the pilot's measured class prevalence. The upper bound is about 9 assignments × 8 families × 2 demand levels × 3 seeds ≈ 430 runs (about 22 h). The pilot will be used to **prune** combinations that produce no violations or only violations.
- **Storage estimate:** compressed telemetry is about 18 MB/h, i.e. about 1 MB per 3-min run, plus ground truth and labels (to be measured in the pilot). The storage monitor (§6) protects the disk either way.

### 4.3 Class and scenario imbalance

- **Report prevalence** of `SLA_VIOLATION` per (class, underlay, family, demand). The test set is **never resampled**.
- **Training only:** use class weights or threshold tuning on the validation set. Use per-family sample weights so that S0 (normal) cannot dominate. Optional undersampling of S0 applies within the training split only.
- **Evaluation:** PR-AUC, recall at a fixed precision and calibration are reported **per combination**, not only pooled.

### 4.4 Splits (leakage control)

- **Unit of splitting: the run.** Every sample inherits `run_id`, and all samples of a run go to exactly one split. Adjacent 1 s windows are strongly autocorrelated and are never split.
- **Default split:** per family × assignment, seeds go 1 → train, 2 → validation, 3 → test. This is deterministic and recorded in the dataset metadata.
- **Generalization test:** an additional held-out **family** (e.g. S8 mixed, or S6 loss bursts never seen in training) and a held-out **demand level**.
- `dataset/splits.py` refuses any split in which a `run_id` appears in more than one partition.

### 4.5 Baselines in the later evaluation plan

| Baseline | Prediction at T | Inputs |
|---|---|---|
| **Persistence** (required) | The label of the most recent *completed and available* past window `[T − H − a, T − a)` on the same class/underlay, where `a` = 1 s availability lag | past ground truth; baseline only, never an ML feature (D12) |
| Probe-threshold rule | Violation if the latest available probe RTT, loss or jitter exceeds the SLA thresholds | features only |
| Prevalence | Constant prior per combination (training set) | none |

## 5. Pipeline (IMPLEMENTED + TESTED on synthetic data)

```text
raw telemetry run (plain or .gz, rotated)  --rotation.iter_records (dedupe by rid)-->  normalized E/P/C records
ground-truth application records (tier L)  --dataset/labels.py-->                      labels per (T, class, underlay)
controller policy records (C)              --dataset/builder.py: actual underlay, policy stability
                                                    |
                         dataset/features.py: feature vector at T (t_avail ≤ T only, lookback windows)
                                                    |
               dataset/schema.py validators: forbidden-feature rejection, leakage check, missing report
                                                    |
     out/<dataset_id>/{samples.jsonl.gz, rejects.jsonl.gz, metadata.json, missing_report.json, splits.json}
```

- **Inputs:** telemetry is read through `telemetry/rotation.iter_records`, so plain and `.gz` work and duplicates are removed by `rid`. Raw files are never rewritten or copied.
- **Separation:**
  - features are built only from tiers E, P and C in `normalized/telemetry.jsonl`;
  - labels are built only from tier L application ground truth in a **separate** file;
  - tier G scenario ground truth stays in `ground_truth.jsonl` and run metadata, used for analysis only.
- **Validation at build time:**
  - `ds_schema.validate_feature_names` raises on any forbidden or unknown feature;
  - `builder` asserts that for every feature `t_avail ≤ T` and `t_meas ≤ T`, and that the label window starts at or after `T`;
  - any violation aborts the build. It is not a warning.
- **Outputs:**
  - one JSON object per sample with feature values, per-feature `t_meas`, `t_avail` and missing flags, label, label metadata, `run_id`, `scenario_id`, `seed` and split;
  - `metadata.json` with the dataset id, a code/config hash, source runs and file hashes, thresholds (with status), horizon, Δ, counts and prevalence;
  - a missing-data report per feature.
- **Not yet implemented:**
  - the VoIP and Bulk traffic generators that produce tier L ground truth;
  - the experiment runner that executes §4.

  These come after your approval. The label code is tested against the specified ground-truth schema with synthetic data.

## 6. Storage protection (IMPLEMENTED + TESTED)

See `STORAGE_MONITOR.md`. The collector and any future runner check disk space before starting and every 30 s during a run. They stop safely at the critical threshold and never delete, move or compress anything automatically.

## 6b. Pilot findings that affect the main design (2026-11-15, measured)

- **VoIP:** with the pilot impairments, VoIP never crossed the PROVISIONAL thresholds (max mean RTT 140 ms vs 200 ms; max jitter 22.5 ms vs 30 ms; max loss 0.4% vs 1%). The largest RTT the Internet-like path can produce is base + buffer/rate = 140 ms. VoIP positives need impairments that reach the VoIP underlay (loss steps on it, larger delay steps, LTE overload with co-located classes) or different thresholds. **Decision required.**
- **Bulk:** positives came from 3 of 12 runs (loss step, congestion, LTE rate below demand).
- **Wasted runs:** S4 runs without traffic on the Internet-like path and S5 runs without traffic on the LTE-like path produce only negatives for the used underlays.
- **Storage:** about 5.1 MB per 3-minute run (all telemetry, ground truth and logs), so 200 runs ≈ 1 GB.

## 7. Decisions requiring approval

1. **SLA thresholds:** VoIP mean RTT ≤ 200 ms, per-direction J ≤ 30 ms, per-direction loss ≤ 1%; Bulk goodput ≥ 0.9 × demand. All PROVISIONAL.
2. **Sample validity rule:** the policy must be stable across `[T − 1 s, T + H]`, so samples straddling a migration are excluded rather than labelled.
3. **Minimum measurement rules** in §3.3.
4. **Experiment matrix and pilot** (§4). The ramp, step and trace magnitudes in §4.1 are proposals to check against literature for LTE and Internet behaviour.
5. **Split policy:** seed-based run split plus a held-out family.
6. **Feature set** (`DATASET_SCHEMA.md` §2). In particular: whether to include the probe features of the *other* underlays as context (currently included as optional `ctx_*` features), and the 5 s / 10 s lookback lengths.
