# Expanded Dataset v2: Quality Report

Dataset `ds-5392efc0eb88-h5` built from `dataset/raw/v2` with SLA **`sla-project-2` (APPROVED)** and dataset config `dataset-config-2`. Generated 2026-11-16 21:21:15.

## 1. Runs and wall-clock

- Task start 18:09:28; report generated 21:21:15; **elapsed 191.8 min** (budget 240 min).
- Planned 60; started 60; validated (accepted) 60; failed/incomplete attempts 0; not started (deadline) 0.
- Data-collection pipeline ended 20:39:07: **pipeline elapsed 149.7 min** (the figure above also includes dataset building and reporting).
  - REVALIDATED `v2-X-VM-MI-c2-r5-s3-k0__a1` (failed -> validated, previously failed ['probe windows M']): 2026-11-16 probe-window rule: no_replies windows with probes sent count as recorded 100% loss (runner_config probe_min_valid_fraction 0.5 guard)
  - REVALIDATED `v2-C-VM-MI-c2-r8-s1-k1__a1` (failed -> validated, previously failed ['probe windows M']): 2026-11-16 probe-window rule: no_replies windows with probes sent count as recorded 100% loss (runner_config probe_min_valid_fraction 0.5 guard)

```
19:50:10 === v2-N-BM-LM-c6-r2-s2-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 7.95 MB; fs consumed 8.17 MB
19:52:10 === v2-D-BM-LM-c2-r5-s3-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 6.76 MB; fs consumed 7.00 MB
19:54:17 === v2-L-BM-LM-c6-r8-s4-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 7.96 MB; fs consumed 8.19 MB
19:56:22 === v2-C-BM-LM-c2-r2-s1-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 6.77 MB; fs consumed 6.99 MB
19:58:25 === v2-X-BM-LM-c6-r5-s2-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 7.95 MB; fs consumed 8.16 MB
20:00:30 === v2-N-VM-MI-c2-r2-s3-k0 VALIDATED: no error; 20/20 checks ok; ; run dir 6.77 MB; fs consumed 15.39 MB
20:02:33 === v2-D-VM-MI-c6-r5-s4-k0 VALIDATED: no error; 20/20 checks ok; ; run dir 7.96 MB; fs consumed 8.20 MB
20:04:34 === v2-L-VM-MI-c2-r8-s1-k0 VALIDATED: no error; 20/20 checks ok; ; run dir 6.77 MB; fs consumed 7.00 MB
20:06:36 === v2-C-VM-MI-c6-r2-s2-k0 VALIDATED: no error; 20/20 checks ok; ; run dir 7.79 MB; fs consumed 8.01 MB
20:08:36 === v2-X-VM-MI-c2-r5-s3-k0 FAILED: no error; 19/20 checks ok; probe windows M (79 of 90 s); run dir 6.75 MB; fs consumed 6.97 MB
20:10:37 === v2-N-VM-MI-c6-r8-s4-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 7.92 MB; fs consumed 8.15 MB
20:12:37 === v2-D-VM-MI-c2-r2-s1-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 6.75 MB; fs consumed 6.96 MB
20:14:42 === v2-L-VM-MI-c6-r5-s2-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 7.95 MB; fs consumed 8.17 MB
20:16:46 === v2-C-VM-MI-c2-r8-s1-k1 FAILED: no error; 19/20 checks ok; probe windows M (68 of 90 s); run dir 6.73 MB; fs consumed 6.96 MB
20:18:50 === v2-X-VM-MI-c6-r2-s2-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 7.87 MB; fs consumed 8.09 MB
20:20:50 === v2-N-BI-MI-c2-r5-s1-k0 VALIDATED: no error; 20/20 checks ok; ; run dir 6.76 MB; fs consumed 6.98 MB
20:22:52 === v2-D-BI-MI-c6-r8-s2-k0 VALIDATED: no error; 20/20 checks ok; ; run dir 7.93 MB; fs consumed 8.16 MB
20:24:52 === v2-L-BI-MI-c2-r2-s3-k0 VALIDATED: no error; 20/20 checks ok; ; run dir 6.77 MB; fs consumed 6.99 MB
20:27:04 === v2-C-BI-MI-c6-r5-s4-k0 VALIDATED: no error; 21/21 checks ok; ; run dir 7.97 MB; fs consumed 8.20 MB
20:29:05 === v2-X-BI-MI-c2-r8-s1-k0 VALIDATED: no error; 21/21 checks ok; ; run dir 6.76 MB; fs consumed 7.00 MB
20:31:01 === v2-N-BI-MI-c6-r2-s2-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 7.90 MB; fs consumed 16.51 MB
20:33:02 === v2-D-BI-MI-c2-r5-s1-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 6.75 MB; fs consumed 6.98 MB
20:35:04 === v2-L-BI-MI-c6-r8-s2-k1 VALIDATED: no error; 20/20 checks ok; ; run dir 7.95 MB; fs consumed 8.18 MB
20:37:05 === v2-C-BI-MI-c2-r2-s3-k1 VALIDATED: no error; 21/21 checks ok; ; run dir 6.90 MB; fs consumed 7.14 MB
20:39:06 === v2-X-BI-MI-c6-r5-s4-k1 VALIDATED: no error; 21/21 checks ok; ; run dir 7.96 MB; fs consumed 8.19 MB
G4 runner rc=5
free bytes at end: 3915694080
=== end 20:39:07: OK
```

## 2. Samples and labels

Total 9000 samples, 1203 violations (0.134). Rejected decision points: 0 {}. Duplicate sample ids: 0.

| Class | Underlay | Samples | Normal (0) | Violation (1) | Rate | train n / viol / rate | validation n / viol / rate | test n / viol / rate |
|---|---|---|---|---|---|---|---|---|
| voip | M | 1500 | 1231 | 269 | 0.179 | 900 / 207 / 0.230 | 300 / 34 / 0.113 | 300 / 28 / 0.093 |
| voip | I | 1500 | 1263 | 237 | 0.158 | 900 / 126 / 0.140 | 300 / 58 / 0.193 | 300 / 53 / 0.177 |
| voip | L | 1500 | 1339 | 161 | 0.107 | 900 / 131 / 0.146 | 300 / 15 / 0.050 | 300 / 15 / 0.050 |
| bulk | M | 1500 | 1291 | 209 | 0.139 | 900 / 146 / 0.162 | 300 / 0 / 0.000 | 300 / 63 / 0.210 |
| bulk | I | 1500 | 1322 | 178 | 0.119 | 900 / 64 / 0.071 | 300 / 47 / 0.157 | 300 / 67 / 0.223 |
| bulk | L | 1500 | 1351 | 149 | 0.099 | 900 / 102 / 0.113 | 300 / 0 / 0.000 | 300 / 47 / 0.157 |

## 3. Independent events (episode level)

An event = one (run, episode incl. its recovery, class) group; all its overlapping 5 s label windows count once. **Positive** = at least one violating window. Target episodes impair the class's own underlay; non-target episodes are the concurrent class on another (unimpaired) underlay; normal episodes are the same time slots in normal runs.

| Class | Underlay | Split | Target episodes pos / neg | Normal-run episodes pos / neg | Baseline pos / neg | Non-target episodes pos / neg |
|---|---|---|---|---|---|---|
| voip | M | train | 12 / 6 | 0 / 6 | 0 / 12 | 0 / 12 |
| voip | M | validation | 2 / 1 | 0 / 3 | 0 / 4 | 0 / 6 |
| voip | M | test | 2 / 1 | 0 / 3 | 0 / 4 | 0 / 6 |
| voip | I | train | 8 / 4 | 0 / 9 | 0 / 12 | 0 / 15 |
| voip | I | validation | 4 / 2 | 0 / 3 | 0 / 4 | 0 / 3 |
| voip | I | test | 4 / 2 | 0 / 0 | 0 / 4 | 0 / 6 |
| voip | L | train | 8 / 7 | 0 / 9 | 0 / 12 | 0 / 12 |
| voip | L | validation | 1 / 5 | 0 / 0 | 0 / 4 | 0 / 6 |
| voip | L | test | 1 / 2 | 0 / 3 | 0 / 4 | 0 / 6 |
| bulk | M | train | 11 / 1 | 0 / 9 | 0 / 12 | 0 / 15 |
| bulk | M | validation | 0 / 6 | 0 / 0 | 0 / 4 | 0 / 6 |
| bulk | M | test | 4 / 2 | 0 / 3 | 0 / 4 | 0 / 3 |
| bulk | I | train | 4 / 8 | 0 / 6 | 0 / 12 | 0 / 18 |
| bulk | I | validation | 3 / 3 | 0 / 3 | 0 / 4 | 0 / 3 |
| bulk | I | test | 5 / 1 | 0 / 3 | 0 / 4 | 0 / 3 |
| bulk | L | train | 8 / 7 | 0 / 9 | 0 / 12 | 0 / 12 |
| bulk | L | validation | 0 / 3 | 0 / 3 | 0 / 4 | 0 / 6 |
| bulk | L | test | 3 / 3 | 0 / 0 | 0 / 4 | 0 / 6 |

Violated conditions in positive events: bulk/I goodput: 12, bulk/L goodput: 11, bulk/M goodput: 15, voip/I loss_ab: 5, voip/I loss_ba: 3, voip/I rtt_mean: 12, voip/L loss_ab: 3, voip/L loss_ba: 3, voip/L rtt_mean: 6, voip/M jitter_ab: 3, voip/M jitter_ba: 3, voip/M loss_ab: 7, voip/M loss_ba: 9, voip/M rtt_mean: 12

### 3.1 Positive target events by scenario type

| Class | Underlay | N | D | L | C | X |
|---|---|---|---|---|---|---|
| voip | M | 0/12 | 4/12 | 4/12 | 4/12 | 4/12 |
| voip | I | 0/12 | 4/12 | 4/12 | 4/12 | 4/12 |
| voip | L | 0/12 | 4/12 | 4/12 | 0/12 | 2/12 |
| bulk | M | 0/12 | 3/12 | 2/12 | 4/12 | 6/12 |
| bulk | I | 0/12 | 0/12 | 2/12 | 4/12 | 6/12 |
| bulk | L | 0/12 | 0/12 | 3/12 | 2/12 | 6/12 |

Cells: positive / total episode groups (class on its own underlay, all splits).

## 4. Distributions (per label window: p5 / p50 / p95 / max)

| Class | Underlay | Mean RTT ms | Jitter AB ms | Jitter BA ms | Loss AB % | Loss BA % | Goodput / demand |
|---|---|---|---|---|---|---|---|
| voip | M | 20.8 / 20.9 / 854.7 / max 3955.9 | 0.3 / 0.4 / 2.4 / max 53.0 | 0.3 / 0.4 / 2.6 / max 41.6 | 0.00 / 0.00 / 23.12 / max 46.60 | 0.00 / 0.00 / 22.60 / max 45.60 | n/a |
| voip | I | 40.8 / 40.8 / 200.2 / max 221.3 | 0.3 / 0.4 / 0.9 / max 6.3 | 0.3 / 0.3 / 0.6 / max 5.5 | 0.00 / 0.00 / 0.60 / max 5.40 | 0.00 / 0.00 / 0.33 / max 4.60 | n/a |
| voip | L | 60.8 / 60.9 / 183.3 / max 221.7 | 0.3 / 0.4 / 0.6 / max 5.4 | 0.3 / 0.4 / 0.6 / max 5.3 | 0.00 / 0.00 / 0.40 / max 5.20 | 0.00 / 0.00 / 0.40 / max 6.40 | n/a |
| bulk | M | n/a | n/a | n/a | n/a | n/a | 0.48 / 1.00 / 1.08 / max 1.41 |
| bulk | I | n/a | n/a | n/a | n/a | n/a | 0.21 / 1.00 / 1.01 / max 1.36 |
| bulk | L | n/a | n/a | n/a | n/a | n/a | 0.57 / 1.00 / 1.02 / max 1.61 |

## 5. Missing, rejected, duplicates

- Rejected decision points: 0 {}.
- Optional features missing (null, flagged): {'p_rtt_median_ms_mean_5': 29, 'p_rtt_median_ms_mean_10': 14, 'p_rtt_median_ms_max_10': 14, 'p_rtt_median_ms_slope_10': 24, 'p_jitter_fwd_ms_max_10': 14}.
- Telemetry records: 337647 raw lines, 337647 unique after rid de-duplication (0 duplicates).
- Duplicate sample ids: 0.

## 6. Storage

- Run directories: 440.0 MB total (60 attempts; 7.33 MB per run). Dataset output: 3.35 MB.
- Free space now: 3.90 GB (WARNING 1.5 GB / CRITICAL 0.75 GB unchanged).

## 7. Leakage and integrity checks

| Check | Result | Detail |
|---|---|---|
| every feature has t_meas <= T and t_avail <= T | PASS | 0 violations |
| feature names catalogued and none forbidden (ds_schema) | PASS | 37 feature names |
| no provenance/grouping metadata among features | PASS | [] |
| each run in exactly one split | PASS |  |
| each seed in exactly one split (1,2 train; 3 validation; 4 test) | PASS | {3: ['validation'], 4: ['test'], 1: ['train'], 2: ['train']} |
| no event group crosses splits | PASS |  |
| label windows start at T (future only) | PASS | 0 |
| samples only for the used underlay (Option A, no counterfactual labels) | PASS | 0 |
| missing values are null and flagged (never zero-filled) | PASS | 0 |

## 8. Calibration gate

| Id | Check | Status | Detail |
|---|---|---|---|
| C1 | all calibration runs validated | PASS | {'cal-v2-C-BL-IL-c6-r5-s2-k0__a1': 'validated', 'cal-v2-C-VI-IL-c6-r2-s4-k0__a1': 'validated', 'cal-v2-D-VM-MI-c6-r5-s4-k0__a1': 'validated', 'cal-v2-L-BM-LM-c2-r2-s3-k0__a1': 'validated', 'cal-v2-L-VL-LM-c2-r8-s1-k0__a1': 'validated', 'cal-v2-X-BI-MI-c2-r8-s1-k0__a1': 'validated'} |
| C2 | baseline windows compliant (both classes, all runs) | PASS | 60 baseline samples, 0 violations |
| C3 | VoIP RTT violation > 140 ms with margin | PASS | 28 RTT-violating windows; max window mean RTT 220.8 ms |
| C4 | VoIP directional loss violation > 1% | PASS | 42 loss-violating windows; max loss 0.054 |
| C5 | Bulk violation (goodput < 0.9 x demand) | PASS | 78 violating windows; min goodput/demand 0.00 |
| C6 | non-target class unaffected (impairment isolated to target underlay) | PASS | 0 non-target violations [] |
| C7 | VoIP moderate episodes clearly compliant | PASS | 75 moderate windows, 0 violations, max mean RTT 100.8 ms |
| C8 | no reordering in runs with delay changes | PASS | {'cal-v2-D-VM-MI-c6-r5-s4-k0': {'AB': 0, 'BA': 0}, 'cal-v2-X-BI-MI-c2-r8-s1-k0': {'AB': 0, 'BA': 0}} |
| C9 | severe impairment visible on the target underlay (VoIP: app ground truth; Bulk: goodput or probes) | PASS | {'cal-v2-C-BL-IL-c6-r5-s2-k0': {'baseline_goodput_min': 4.992, 'severe_goodput_min': 2.503, 'demand': 5, 'probe_rtt_max_base_vs_severe': (60.84620952606201, 720.8009958267212), 'probe_loss_mean10_max': (0.0, 0.0), 'app_effect': True, 'effect': True}, 'cal-v2-C-VI-IL-c6-r2-s4-k0': {'baseline_rtt_max' |

## 9. Coverage and readiness

- Combinations with **no genuine positive target event** (coverage failure): none.
- Positive target events in the **test** split (seed 4) per combination: voip/M 2, voip/I 4, voip/L 1, bulk/M 4, bulk/I 5, bulk/L 3.
