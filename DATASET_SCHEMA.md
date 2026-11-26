# Dataset Schema (version 1)

The machine-readable source of truth is `dataset/ds_schema.py` (`FEATURES`, `FORBIDDEN`, `LABEL_FIELDS`). This document mirrors it. The feature list is **PROPOSED** (see `DATASET_DESIGN.md` §7). The validators are **IMPLEMENTED + TESTED**.

## 1. Time semantics (all components share one clock, `CLOCK_REALTIME` epoch seconds)

| Field | Meaning |
|---|---|
| `T` | Decision time. The sample may use information known at T, and nothing later. |
| `t_meas` | End of the period a measurement describes (probe window end, or OpenFlow reply time for counter deltas). |
| `t_avail` | When the measurement became available to the edge: probe windows ≈ `t_meas` + 2–3 s (reply timeout); OpenFlow ≈ reply time; static config = run start. |
| Causality rule | A feature may use a record only if `t_avail ≤ T` **and** `t_meas ≤ T`. The builder asserts this for every feature value and stores both timestamps per feature. |
| Label window | `[T, T + H)`, H ∈ {2, 5, 10} s (default 5). Labels never use data from before T. Features never use data from after T. |
| Lookback `L` | Aggregates over records with `t_meas ∈ (T − L, T]` **and** `t_avail ≤ T`. |

## 2. Features (only tiers E, P, C are allowed)

**Notation:**
- `u` is the sample's actual underlay; `c` is its class; `c'` is the other class.
- **Required (R):** if no record is available, the sample is rejected (`missing_required_feature`).
- **Optional (O):** if missing, the value is `null` with `<name>__missing = true`. Never 0.
- **Obs/Der:** whether the feature is directly observed or derived.

### 2.1 Probe features (tier P, source: `probe` windows of underlay `u`; `t_meas` = window end)

Feature definitions version 2 (2026-11-16; `ds_schema.FEATURE_DEFINITIONS_VERSION`, part of the dataset id).
- A probe window is *recorded* if it is valid, or if probes were sent and none returned (`missing_reason: no_replies`), which is a measured 100% loss.
- Loss features use the latest recorded window.
- RTT, jitter and `p_age_s` use the latest window with replies, because RTT is undefined without replies.
- In version 1, loss features also used the latest window with replies, so during a blackout they reported the loss of the last partial-loss window (0.45–0.65 in v2 data) instead of 1.0.

| Name | Definition | Unit | Obs/Der | R/O |
|---|---|---|---|---|
| `p_rtt_median_ms_last` | median probe RTT of the latest window with replies | ms | observed | R |
| `p_rtt_p95_ms_last` | 95th percentile probe RTT, latest window with replies | ms | observed | O |
| `p_rtt_min_ms_last` | minimum probe RTT, latest window with replies | ms | observed | O |
| `p_loss_fwd_ratio_last` | `lost_fwd / sent`, latest recorded window, including 100%-loss windows (A→B) | ratio | derived | R |
| `p_loss_rev_ratio_last` | `lost_rev / sent`, latest recorded window, including 100%-loss windows (B→A) | ratio | derived | R |
| `p_loss_unknown_ratio_last` | `lost_unknown / sent` (direction undetermined), latest recorded window; 1.0 when no probe returned | ratio | derived | O |
| `p_jitter_fwd_ms_last` | RFC 3550 interarrival jitter estimator, forward, at window end | ms | observed | O |
| `p_jitter_rev_ms_last` | RFC 3550 interarrival jitter estimator, reverse | ms | observed | O |
| `p_age_s` | `T − t_meas` of the latest window with replies (grows during total loss) | s | derived | R |
| `p_rtt_median_ms_mean_5`, `_mean_10` | mean of window medians over lookback 5 / 10 s | ms | derived | O |
| `p_rtt_median_ms_max_10` | max of window medians over 10 s | ms | derived | O |
| `p_rtt_median_ms_slope_10` | least-squares slope of window medians over 10 s | ms/s | derived | O |
| `p_loss_total_ratio_mean_10` | Σ(sent − replies) / Σ sent over 10 s | ratio | derived | O |
| `p_jitter_fwd_ms_max_10` | max forward J over 10 s | ms | derived | O |
| `p_windows_n_10` | number of available probe windows over 10 s (missing-data indicator) | count | derived | O |
| `ctx_<X>_rtt_median_ms_last`, X ∈ {M, I, L} | latest probe RTT median of **each** underlay (context) | ms | observed | O |
| `ctx_<X>_loss_total_ratio_last` | total probe loss ratio of each underlay, latest recorded window including 100%-loss windows | ratio | derived | O |

### 2.2 Edge flow features (tier E, source: `of_flow` records of **sA/sB only**, class rules by cookie; `t_meas` = OpenFlow reply time)

| Name | Definition | Unit | Obs/Der | R/O |
|---|---|---|---|---|
| `f_class_ab_rate_bps_last` | rate of the `sA` ingress rule of `(c, u)` (A→B load of the class) | bit/s | derived (counter delta) | O |
| `f_class_ba_rate_bps_last` | rate of the `sB` ingress rule of `(c, u)` (B→A) | bit/s | derived | O |
| `f_class_ab_rate_bps_mean_10` | mean of the above over 10 s | bit/s | derived | O |
| `f_class_ab_pps_last` | packets/s of the `sA` ingress rule | pkt/s | derived | O |
| `f_other_ab_rate_bps_last` | rate of the `sA` ingress rule of the other class `c'` **if it is on the same underlay u**, else 0 by definition (documented: co-location load) | bit/s | derived | O |

The "0 by definition" applies **only** when the controller state at T shows `c'` on a different underlay; in that case no traffic of `c'` can be on `u`. If the controller state is unknown, the value is `null`.

### 2.3 Edge port features (tier E, source: `of_port` records of `sA`/`sB` underlay ports 11/12/13)

| Name | Definition | Unit | Obs/Der | R/O |
|---|---|---|---|---|
| `port_ab_tx_rate_bps_last` | tx rate of `sA` port of `u` (everything sent into the underlay A→B, including probes) | bit/s | derived | R |
| `port_ba_tx_rate_bps_last` | tx rate of `sB` port of `u` (B→A) | bit/s | derived | O |
| `port_ab_tx_rate_bps_mean_10` | mean over 10 s | bit/s | derived | O |
| `port_ab_util_ratio_last` | `port_ab_tx_rate_bps_last / (cfg_contract_rate_ab_mbit · 10⁶)` | ratio | derived | O |
| `port_ab_tx_dropped_delta_last` | tx drops at the edge port in the latest interval | pkts | observed | O |

### 2.4 Controller features (tier C, source: `controller` state and `event` records)

| Name | Definition | Unit | Obs/Der | R/O |
|---|---|---|---|---|
| `c_seconds_since_policy_change` | time since the last policy change of class `c` | s | derived | O |
| `c_policy_changes_60` | number of `policy_change` events of class `c` in the last 60 s | count | derived | O |
| `c_policy_applied` | the policy of `c` is confirmed applied on both edges (always true for valid samples; kept for audit) | bool | observed | R |

### 2.5 Configuration (tier E, static, contract-level; `t_meas = t_avail` = run start)

| Name | Definition | Unit | R/O |
|---|---|---|---|
| `cfg_contract_rate_ab_mbit` | contracted (nominal) A→B rate of `u` | Mbit/s | R |
| `cfg_contract_rate_ba_mbit` | contracted (nominal) B→A rate of `u` | Mbit/s | R |

### 2.6 Keys (not numeric features; categorical identity of the sample)

`app_class`, `underlay`. These are part of every sample and may be one-hot encoded by the model.

## 3. Forbidden as features (rejected by `ds_schema.validate_feature_names` and by the builder)

| Category | Examples / patterns | Why |
|---|---|---|
| Transit-switch counters | any `of_flow`/`of_port` from `uMa/uMb/uIa/uIb/uLa/uLb` (tier G) | not visible to an SD-WAN edge |
| Queue statistics | `backlog`, `qdisc`, `bfifo`, `htb`, `netem` stats (tier G) | internal to the underlay |
| Cross-traffic volume | `cross`, `xIa`, `xIb` counters | foreign traffic, not observable |
| Hidden or true capacity | `true_capacity`, `actual_rate`, trace rate values | the edge only knows the contract |
| Buffer sizes | `buffer`, `contract_buffer_bytes` | emulation internals, not contractual |
| Scenario ground truth | `scenario`, `family`, `trace`, `seed`, `impairment`, configured delay/loss | would leak the answer |
| Run identity | `run_id`, `segment`, wall-clock time of day | would enable memorization |
| Configured application demand | `demand_*` | use the *measured* edge rates instead |
| Labels / outcomes | `sla_*`, `label`, `violation`, anything from the label window | leakage |
| Overhead | tier O (`system`: CPU, memory) | describes the emulator |
| Passive application performance | VoIP or Bulk receiver metrics, past or future | excluded by D12 (used only for the persistence *baseline*) |

**Rule:** a feature name must be in the `FEATURES` catalog, **and** must not match a forbidden pattern, **and** its source record tier must be E, P or C. All three checks are enforced.

## 4. Label record (tier L, separate from features)

| Field | Meaning |
|---|---|
| `label_window` | `[T, T+H)` |
| `horizon_s` | H |
| `sla_violation` | 1 / 0 / `null` |
| `label_reason` | `null`, or `insufficient_send`, `insufficient_rtt`, `incomplete_goodput`, `outside_traffic_period`, `no_ground_truth` |
| VoIP: `rtt_mean_ms`, `jitter_ab_ms`, `jitter_ba_ms`, `loss_ab`, `loss_ba`, `n_sent_ab`, `n_sent_ba`, `n_rtt`, `violated` | per-condition values and the list of violated conditions |
| Bulk: `goodput_mbit`, `demand_mbit`, `coverage`, `violated` | |
| `thresholds_version`, `thresholds_status` | e.g. `"PROVISIONAL"` |

## 5. Application ground-truth inputs (tier L; produced by `traffic/voip.py` and `traffic/bulk.py` since 2026-11-15)

| File (per run) | Record |
|---|---|
| `gt_app/voip_packets.jsonl[.gz]` | `{"call": int, "dir": "AB"/"BA", "seq": int, "t_tx": s, "t_rx": s or null, "rtt_ms": float or null}` |
| `gt_app/bulk_rx.jsonl[.gz]` | `{"t": s, "rx_payload_bytes": cumulative int, "demand_mbit": float}` (receiver side, 100 ms) |
| `run_config.json` | run id, scenario family and parameters, seed, class→underlay assignment, demand, traffic start/end, thresholds file hash |

### 5.1 Run directory produced by `dataset/runner.py` (implemented 2026-11-15)

| Path | Content | Tier |
|---|---|---|
| `run_config.json` | run id, attempt, family, seed, assignment, demand, `voip_pps`, duration, `traffic_start`/`traffic_end`, matrix/thresholds/config sha256, code sha256, environment | metadata |
| `run_status.json` | `validated` / `failed` / `incomplete_storage` / `interrupted`, stage, error, validation checks, cleanup result, storage, sizes | metadata |
| `manifest.json` | every file with bytes + sha256 (the builder only accepts runs whose manifest still verifies) | metadata |
| `normalized/telemetry.jsonl[.NNNNNN.jsonl.gz]` | features source | E/P/C (+O) |
| `normalized/ground_truth.jsonl…` | qdisc backlog, cross-traffic counters | G |
| `raw/` | Ryu stats/events, probe windows and packets | raw |
| `gt_app/voip_packets.jsonl.gz`, `voip_summary.json`, `voip_{A,B}.log.gz` | VoIP per-packet ground truth and accounting | L |
| `gt_app/bulk_rx.jsonl` (+ `.meta.json`), `bulk_source.json` | Bulk receiver samples (authoritative), source log (diagnostic) | L |
| `gt_scenario/schedule.json`, `actions.jsonl`, `cross_*.json[l]` | planned and applied scenario actions | G |
| `controller/ryu.log`, `policy_state.json`, `collector.log`, `collector_status.json` | process logs and state | — |

Note: the per-packet `t_rx` / `t_tx` difference is used **only** for RFC 3550 jitter (offset-free) and loss. It is never reported as one-way delay.

## 6. Sample record (`samples.jsonl.gz`)

```json
{"schema": 1, "dataset_id": "...", "sample_id": "<run_id>|<T>|<class>", "run_id": "...", "scenario_family": "S4",
 "seed": 2, "split": "validation", "T": 1794730000.0, "horizon_s": 5, "app_class": "voip", "underlay": "I",
 "features": {"p_rtt_median_ms_last": 41.2, "...": null},
 "feature_time": {"p_rtt_median_ms_last": [t_meas, t_avail], "...": null},
 "missing": {"...": true},
 "label": 0, "label_meta": {"...": "..."}}
```

`scenario_family` and `seed` are **metadata for splitting and analysis only**. The training loader must drop them; the schema validator rejects them as feature names.
