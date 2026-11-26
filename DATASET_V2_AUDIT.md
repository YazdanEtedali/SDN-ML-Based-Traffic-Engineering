# Dataset Audit: `ds-5392efc0eb88-h5` (pre-ML, read-only)

Audit date: 2026-11-16. The dataset, labels, splits and older datasets were **not modified**.
- Checks: `python3 -B validation/dataset_audit.py ds-5392efc0eb88-h5`. It writes nothing; it only reads the dataset, raw runs and telemetry, and recomputes every number independently of the builder and report code.
- Rebuild test: done in a scratch directory outside the project.

## Verdict

**Ready for initial ML experiments, with conditions.**
- The data is complete and correctly split. It is causal: no feature uses information after the decision time. It is deterministic: rebuilding gives identical content.
- Two feature-selection rules are **mandatory** before training:
  1. Exclude `c_seconds_since_policy_change` and `c_policy_changes_60`. Every run uses the same episode times (20–35, 45–60 and 70–85 s), and these features act as a clock for that schedule (§4.3).
  2. Never feed the sample metadata fields to a model, including the absolute timestamp `T` (§4.2).
- Per-combination evaluation is statistically weak (§6). Report pooled, per-class and event-level results with cluster-bootstrap confidence intervals.

## 1. Dataset integrity

| Item | Value |
|---|---|
| Planned runs (`plan_v2.json`, sha256 76ac9d0a…) | 60 |
| Attempt directories in `dataset/raw/v2` | 60 (all `__a1`, no retries) |
| Accepted (status `validated` **and** manifest sha256 verified) | **60** |
| Rejected | **0** runs, **0** decision points |
| Planned runs present in the dataset | 60 / 60 |
| Samples | **9,000** = 60 runs × 150 (every run has exactly 150) |

- **Samples per run.** Each run gives 75 decision times per class: 90 s of traffic, minus the 10 s warm-up, minus the 5 s label horizon, at 1 s steps. Two classes give 150.
- **8,700 → 9,000.** The increase is exactly 2 runs × 150 samples, from the two additional accepted runs.
  - The runs are `v2-C-VM-MI-c2-r8-s1-k1` (train) and `v2-X-VM-MI-c2-r5-s3-k0` (validation).
  - They were re-validated after the probe-window acceptance fix (`TRAFFIC_AND_RUNNER.md` §8). Each run's `run_status.json[revalidation]` records it.
  - There is no other cause: the feature-definitions change altered values in 64 samples but did not add or remove any samples.

## 2. Split integrity

| Split | Seeds | Runs | Samples | Positive | Negative | Positive rate |
|---|---|---|---|---|---|---|
| train | 1, 2 | 36 | 5,400 | 776 | 4,624 | 0.144 |
| validation | 3 | 12 | 1,800 | 154 | 1,646 | 0.086 |
| test | 4 | 12 | 1,800 | 273 | 1,527 | 0.152 |
| **total** | | 60 | 9,000 | **1,203** | **7,797** | **0.134** |

The 9 leakage checks were recomputed independently; all PASS.

| # | Check | Result |
|---|---|---|
| L1 | every feature has `t_meas <= T` and `t_avail <= T` (all 9,000 × 37 values) | PASS |
| L2 | feature names exactly the catalogued 37, none matches a forbidden pattern | PASS |
| L3 | no provenance or grouping metadata among features | PASS |
| L4 | each run in exactly one split | PASS |
| L5 | each seed in exactly one split, as configured (1,2 → train; 3 → validation; 4 → test) | PASS |
| L6 | no event group (episode + recovery) crosses splits | PASS |
| L7 | every label window is [T, T+5 s) | PASS |
| L8 | Option A: sample underlay = the class's assigned underlay (no counterfactual labels) | PASS |
| L9 | missing values are null **and** flagged in `missing`; no zero fill | PASS |
| extra | `split` field equals the seed mapping; sample ids unique | PASS |

## 3. Label distribution

- **Rows** are positive / negative sample counts.
- **Episodes** are independent target episodes: the class on its own impaired underlay, one episode counted once however many rows it has.
- **Other positive events** counts positive events outside target episodes (baseline periods, normal runs, the other class).

| Combination | Split | Rows + | Rows − | Episodes + | Episodes − | Other positive events |
|---|---|---|---|---|---|---|
| voip/M | train | 207 | 693 | 12 | 6 | 0 |
| voip/M | validation | 34 | 266 | 2 | 1 | 0 |
| voip/M | test | 28 | 272 | 2 | 1 | 0 |
| voip/I | train | 126 | 774 | 8 | 4 | 0 |
| voip/I | validation | 58 | 242 | 4 | 2 | 0 |
| voip/I | test | 53 | 247 | 4 | 2 | 0 |
| voip/L | train | 131 | 769 | 8 | 7 | 0 |
| voip/L | validation | 15 | 285 | **1** | 5 | 0 |
| voip/L | test | 15 | 285 | **1** | 2 | 0 |
| bulk/M | train | 146 | 754 | 11 | 1 | 0 |
| bulk/M | validation | 0 | 300 | **0** | 6 | 0 |
| bulk/M | test | 63 | 237 | 4 | 2 | 0 |
| bulk/I | train | 64 | 836 | 4 | 8 | 0 |
| bulk/I | validation | 47 | 253 | 3 | 3 | 0 |
| bulk/I | test | 67 | 233 | 5 | 1 | 0 |
| bulk/L | train | 102 | 798 | 8 | 7 | 0 |
| bulk/L | validation | 0 | 300 | **0** | 3 | 0 |
| bulk/L | test | 47 | 253 | 3 | 3 | 0 |

**Independent positive events.**
- Totals: train 51, validation 10, test 19, out of 480 event groups.
- Per class:
  - VoIP: train 28, validation 7, test 7.
  - Bulk: train 23, validation 3, test 12.

**All 1,203 positive rows lie in target episodes.** No baseline period, normal run or non-target class has a violation. The impairments are therefore well isolated, but the task is in effect "is an impairment active on my underlay".

**Onset rows.** 232 positive rows (19%) are *onset* rows: the decision time is before the episode starts, and the label window overlaps the start. In each split: train 152, validation 29, test 51.
- The emulated impairments are step changes with no precursor, so telemetry at T cannot predict these rows.
- Only the schedule clock of §4.3 could predict them. They are therefore the main mechanism by which schedule leakage would inflate scores.

## 4. Feature integrity

### 4.1 Model features (37; plus `app_class` and `underlay` as categorical inputs)

| # | Feature | Definition | Unit | Tier | Req. | Audit note |
|---|---|---|---|---|---|---|
| 1 | `p_rtt_median_ms_last` | median probe RTT, latest window with replies | ms | P | R |  |
| 2 | `p_rtt_p95_ms_last` | p95 probe RTT, latest window with replies | ms | P | O |  |
| 3 | `p_rtt_min_ms_last` | min probe RTT, latest window with replies | ms | P | O |  |
| 4 | `p_loss_fwd_ratio_last` | lost_fwd/sent, latest recorded window incl. 100%-loss windows (A->B) | ratio | P | R |  |
| 5 | `p_loss_rev_ratio_last` | lost_rev/sent, latest recorded window incl. 100%-loss windows (B->A) | ratio | P | R |  |
| 6 | `p_loss_unknown_ratio_last` | lost_unknown/sent, latest recorded window (1.0 when no probe returned) | ratio | P | O |  |
| 7 | `p_jitter_fwd_ms_last` | RFC 3550 interarrival jitter estimator, forward | ms | P | O |  |
| 8 | `p_jitter_rev_ms_last` | RFC 3550 interarrival jitter estimator, reverse | ms | P | O |  |
| 9 | `p_age_s` | T - t_meas of the latest probe window with replies (grows during total loss) | s | P | R |  |
| 10 | `p_rtt_median_ms_mean_5` | mean of window median RTT over 5 s lookback | ms | P | O |  |
| 11 | `p_rtt_median_ms_mean_10` | mean of window median RTT over 10 s lookback | ms | P | O |  |
| 12 | `p_rtt_median_ms_max_10` | max of window median RTT over 10 s | ms | P | O |  |
| 13 | `p_rtt_median_ms_slope_10` | least-squares slope of window median RTT over 10 s | ms/s | P | O |  |
| 14 | `p_loss_total_ratio_mean_10` | sum(sent-replies)/sum(sent) over 10 s | ratio | P | O |  |
| 15 | `p_jitter_fwd_ms_max_10` | max forward RFC 3550 J over 10 s | ms | P | O |  |
| 16 | `p_windows_n_10` | number of available probe windows over 10 s | count | P | O | constant (7) |
| 17 | `f_class_ab_rate_bps_last` | rate of sA ingress rule of (class, underlay) | bit/s | E | O |  |
| 18 | `f_class_ba_rate_bps_last` | rate of sB ingress rule of (class, underlay) | bit/s | E | O |  |
| 19 | `f_class_ab_rate_bps_mean_10` | mean of f_class_ab_rate_bps over 10 s | bit/s | E | O |  |
| 20 | `f_class_ab_pps_last` | packets/s of sA ingress rule of (class, underlay) | pkt/s | E | O |  |
| 21 | `f_other_ab_rate_bps_last` | sA ingress rate of the other class if it is on the same underlay, 0 if controller shows it elsewhere, null if unknown | bit/s | E | O | constant (0) |
| 22 | `port_ab_tx_rate_bps_last` | tx rate of sA underlay port (A->B into the underlay) | bit/s | E | R |  |
| 23 | `port_ba_tx_rate_bps_last` | tx rate of sB underlay port (B->A) | bit/s | E | O |  |
| 24 | `port_ab_tx_rate_bps_mean_10` | mean of port_ab_tx_rate_bps over 10 s | bit/s | E | O |  |
| 25 | `port_ab_util_ratio_last` | port_ab_tx_rate_bps_last / contracted A->B rate | ratio | E | O |  |
| 26 | `port_ab_tx_dropped_delta_last` | tx drops at the sA underlay port, latest interval | pkts | E | O | constant (0) |
| 27 | `c_seconds_since_policy_change` | time since the last policy change of the class | s | C | O | **exclude**: schedule clock |
| 28 | `c_policy_changes_60` | policy_change events of the class in the last 60 s | count | C | O | **exclude**: schedule clock |
| 29 | `c_policy_applied` | class policy confirmed applied on both edges | bool | C | R | constant (1) |
| 30 | `cfg_contract_rate_ab_mbit` | contracted (nominal) A->B rate of the underlay | Mbit/s | E | R | underlay identity |
| 31 | `cfg_contract_rate_ba_mbit` | contracted (nominal) B->A rate of the underlay | Mbit/s | E | R | underlay identity |
| 32 | `ctx_M_rtt_median_ms_last` | latest probe RTT median of underlay M (context) | ms | P | O |  |
| 33 | `ctx_M_loss_total_ratio_last` | total probe loss ratio of underlay M, latest recorded window incl. 100%-loss windows | ratio | P | O |  |
| 34 | `ctx_I_rtt_median_ms_last` | latest probe RTT median of underlay I (context) | ms | P | O |  |
| 35 | `ctx_I_loss_total_ratio_last` | total probe loss ratio of underlay I, latest recorded window incl. 100%-loss windows | ratio | P | O |  |
| 36 | `ctx_L_rtt_median_ms_last` | latest probe RTT median of underlay L (context) | ms | P | O |  |
| 37 | `ctx_L_loss_total_ratio_last` | total probe loss ratio of underlay L, latest recorded window incl. 100%-loss windows | ratio | P | O |  |


**Recommended model input:** 31 features plus `app_class` and `underlay`.
- Excluded for schedule leakage: 2 features.
- Dropped as constant in this dataset (they carry no information here and stay in the schema): 4 features.
- `cfg_contract_rate_*` encode the underlay identity, which is redundant with the `underlay` input but not leaky.

### 4.2 Fields that must never be model inputs

Every sample also carries these fields: `T`, `run_id`, `seed`, `split`, `scenario_family`, `event_group`, `episode_kind`, `is_target_class`, `label`, `label_meta` (outcomes), `sample_id`, `dataset_id`, `feature_time`, `missing`, `horizon_s`, `schema`.
- They are stored outside the `features` object, and check L3 confirms none is a feature.
- The training loader must read **only** `features` + `app_class` + `underlay`, and must assert it. `T` in particular is an absolute timestamp, and seed or family reveal the scenario.
- `missing` flags may be used as indicators, but they are set in only 29 rows.

### 4.3 Schedule proxy (new finding)

- `c_seconds_since_policy_change` equals time-in-run + 8.0–9.05 s in all 9,000 samples, because the policy is set once before traffic starts.
- `c_policy_changes_60` is 1 until about 51 s and 0 afterwards.
- Every run uses the identical episode schedule, so the positive rate depends strongly on time-in-run alone. By 5 s bin of time-in-run, the rate goes from 0.00 (10 s) to 0.21–0.26 (20–30 s and 45–55 s), back to 0.00–0.003 (35 s, 60 s), and up to 0.11–0.17 (65–80 s).
- A tree model would learn the clock and score well on the onset rows, which no real system could predict.
- These features are causal (`t_avail <= T`), so L1–L9 cannot catch this. It is a scenario-design confound, not a timestamp leak.
- They become legitimate only in data with policy changes during runs and randomised episode timing.

### 4.4 Blackout behaviour (verified against raw probe telemetry)

The two runs with total-loss windows on the MPLS-like path were checked.

| Check | v2-C-VM-MI-c2-r8-s1-k1 | v2-X-VM-MI-c2-r5-s3-k0 |
|---|---|---|
| samples with `p_loss_unknown_ratio_last` = 1.0 | 21 | 11 |
| RTT median and forward jitter equal the last window **with replies**, and its `t_meas` | 21/21 | 11/11 |
| `p_age_s` strictly increasing during the blackout | yes (4 → 13 s) | yes (4 → 14 s) |
| all 75 M samples match raw telemetry (loss of latest recorded window, RTT/age of latest valid window) | 75/75 | 75/75 |
| blackout samples labelled violation | 20/21 | 10/11 |

L1 (`t_avail <= T`) holds for every feature of every sample, including these.

### 4.5 Missing and stale values

- **Nulls.** Only 5 optional rolling features are ever null:
  - `p_rtt_median_ms_mean_5`: 29.
  - `_mean_10`, `_max_10` and `p_jitter_fwd_ms_max_10`: 14 each.
  - `_slope_10`: 24.
  - They are null because a blackout leaves no windows with replies in the lookback. All are null and flagged (L9), and no required feature is ever null.
- **Staleness.** `p_age_s` is 3.0 s in 99% of samples: about 2.5 s probe availability lag, plus integer decision times. It exceeds 4 s in 29 samples, all in the two blackout runs (max 14 s). Staleness is handled the same way everywhere: values are held, and `p_age_s` grows.
- **Model note.** The 29 rows with nulls are all blackout rows. XGBoost, CatBoost and LightGBM accept null natively. For LR or RF, impute **and** add the missing indicator, fitting the imputer on train only.

## 5. Reproducibility

- **Feature-definitions version 2** is included in the dataset-id hash key, and in `metadata.json` as `feature_definitions_version: 2`.
- **Rebuild test.** Same runs, config and thresholds, into a scratch directory:
  - same dataset id;
  - decompressed `samples.jsonl` byte-identical (sha256 03e113c0…);
  - `splits.json` and `missing_report.json` identical;
  - `metadata.json` differs only in `created` and `storage`.
  - The `.gz` file hashes differ only because gzip stores the write time in its header. Compare the decompressed content.
- **Raw inputs.** All 60 run manifests verify (sha256 of every file).

| Artifact | sha256 |
|---|---|
| `samples.jsonl.gz` (file) | 7ae2ba1dff01df425f30f42b68fad4cebb5b473b9e3b54fc86d46cad4724fe17 |
| `samples.jsonl` (decompressed content, rebuild-stable) | 03e113c0a282305c… |
| `splits.json` | 7304cff40a05b5a2c6c513c93923bce15af661623bdcecbcf2b20a50262df008 |
| `metadata.json` | 506b002d6de3cc77a033f77b56f08e0209a45c2d26b85ea0719bf9712248a2a1 |
| `missing_report.json` | 80fd058608db720b1cbf35256b168be43bee94c82eff5381c62a05f8086f52a7 |
| `rejects.jsonl.gz` | f304d7995ceb690ae08b5207d4dbd0928a75c7e08b9eb63dd06179c06082209b |
| `dataset_config_v2.json` / `sla_thresholds_v2.json` / `plan_v2.json` | b8004666… / c9bcaa22… / 76ac9d0a… |
| `builder.py` / `features.py` / `labels.py` / `ds_schema.py` | 45df250a… / c1f8dbfa… / 4d0ffb17… / 3c717afd… |

**Provenance gaps (not data errors):**
1. The dataset id hashes runs, config, thresholds and versions, but not the builder code. The code hashes above are therefore part of this record.
2. The id uses absolute run paths, so the same build from another directory gets a different id.
3. Each run's `run_config.json` records the sha256 of the **v1** `dataset_config.json` (be4c00af…), because `runner.py` hardcodes that path.
   - The v2 config was last modified at 14:16, before the runs started at 18:09.
   - The thresholds and plan hashes recorded in the runs do match the v2 files.

## 6. ML readiness

### 6.1 Too few independent positive episodes for reliable evaluation

- **Test (seed 4)**, positive target episodes: voip/L **1**, voip/M **2**, bulk/L 3, voip/I 4, bulk/M 4, bulk/I 5.
- **Validation (seed 3)**: bulk/M **0** and bulk/L **0**; voip/L **1**; voip/M 2; bulk/I 3; voip/I 4.
- **Rows are not independent.** Consecutive 1 s decisions have overlapping 5 s label windows and nearly identical features. The effective sample size is close to the number of episodes (test: 19 positive events, about 96 event groups), not 1,800 rows.

### 6.2 What can and cannot be claimed

**Can be reported responsibly**, with 95% cluster-bootstrap confidence intervals resampling runs or event groups (not rows):
- Pooled test PR-AUC, ROC-AUC, Brier score and log loss, and per class (VoIP: 7 positive test events; Bulk: 12).
- Event-level detection recall: the fraction of positive episodes flagged, and detection delay from episode start.
- False-alarm rate in normal and baseline periods (these periods contain no violations at all, so every alarm there is false).
- Separate scores for **ongoing** rows (T inside an episode) and **onset** rows. The onset rows should be near chance for any legitimate model; a high onset score is a red flag for leakage.
- Comparison against the required baselines on the same test set: persistence, rule-based thresholds on probe features, and logistic regression. Use paired bootstrap differences.

**Statistically weak or unsupported:**
- Any per class/underlay comparison: with 1–5 positive test events, even perfect recall has a wide 95% interval (Wilson: 1/1 → 0.21–1.00; 4/4 → 0.51–1.00).
- Model rankings whose paired-bootstrap interval includes 0.
- Hyperparameter or threshold tuning per combination on validation: two combinations have no positives there.
- Claims about predicting impairment *onset*: the emulated step impairments have no precursor.
- Generalisation beyond this setup: one fixed episode schedule, 5 scenario families, one topology, emulated (not real) MPLS, Internet and LTE paths.
- Row-level metrics presented as if rows were independent.

### 6.3 Recommended strategy (keeps the seed separation)

1. **Inputs.** Load only `features` + `app_class` + `underlay`, and assert the list.
   - Drop the 2 schedule-proxy features and the 4 constant features: 31 features remain.
   - Freeze the list in the model card.
2. **Model selection on train only (seeds 1, 2).** Use GroupKFold over **runs**, about 6 folds, stratified so every fold has each family and combination.
   - Do not use the validation seed for per-combination tuning.
3. **Validation (seed 3).** Use it once per candidate model, for early stopping and probability calibration (Platt or isotonic), with class-pooled metrics.
   - Choose the decision threshold on pooled per-class validation data, not per combination.
4. **Optional final fit** on seeds 1–3, with hyperparameters frozen, then a single evaluation on test (seed 4).
   - Test is touched once. Record its sha256 and the model card before looking at results.
5. **Imbalance.** The positive rate is 0.09–0.15. Use class weights or the boosting equivalent, not oversampling across runs.
6. **Report** the §6.2 metrics with run-level bootstrap intervals, and list per-combination numbers only as descriptive counts.
7. **Before the paper.** Generate a supplementary dataset with randomised episode offsets and some runs with policy changes during traffic. Only then can the `c_*` timing features be re-evaluated, and the per-combination evidence strengthened (the main shortfalls: voip/L, bulk/M and bulk/L in validation and test). This needs your approval; nothing was generated.
