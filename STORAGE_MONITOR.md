# Storage Capacity Monitoring and Protection

Status: **IMPLEMENTED + TESTED** (12 unit tests with injected capacity values; the real disk was never filled).
Integrated into the telemetry collector and the dataset builder. A future experiment runner must call the same `preflight()`.

## 1. Current disk status (measured 2026-11-15, before this work)

| Item | Value |
|---|---|
| Filesystem | `/dev/sda5`, ext4, mounted at `/` (holds the project and all `results/`) |
| Total | 24.65 GB |
| Used | 18.54 GB (80%) |
| Available (to non-root) | **4.84 GB** (was ~2.9 GB earlier; space was freed outside this session) |
| Project size | 75 MB; `results/` ≈ 74 MB (telemetry 63 MB, resync 4.0 MB, rotation 3.7 MB, phase2 2.7 MB, phase1 0.4 MB); `phase0/logs` 0.16 MB |
| Telemetry being written at inspection | No (no collector, Ryu, Mininet or traffic processes; no file under `results/` modified in the previous 10 min) |

## 2. Design

**Module:** `telemetry/storage_monitor.py`. Stdlib only, no root.

| Item | Behaviour |
|---|---|
| What is measured | `os.statvfs` of the filesystem holding the run directory: total, used, available to non-root (df "Avail"), used % (df semantics); size of the current run's output directory |
| Cost | statvfs is constant-time. The run-directory size uses a `scandir` walk at most every `run_size_interval_s` (60 s). No full-disk scans. |
| Thresholds | `config/storage_monitor.json`, the single place they are defined: `warning_free_bytes` 1.5 GB; `critical_free_bytes` 750 MB; optional `warning_used_pct` / `critical_used_pct` (off by default); `min_start_free_bytes` 1.5 GB. A level triggers when **either** of its conditions is met, so the more conservative applies. The config is validated (critical ≤ warning). |
| Growth estimate | Bytes per second consumed on the filesystem over the last `growth_window_s` (600 s), giving estimated time to WARNING and to CRITICAL. Reported only when there are ≥ 30 s of history and space is decreasing. |
| Visibility | (1) console line on every non-OK check and on every level change; (2) persistent JSON log `results/storage_monitor.log` (override with `SDWAN_STORAGE_LOG`) **and** a per-run `storage_monitor.log` in the run directory; (3) tier-O `storage` records in the run's telemetry; (4) `run_status.json` (status, stop reason, last storage state); (5) dataset `metadata.json` (`status`, `storage`). |
| Before a run | `preflight()` refuses to start (raises `InsufficientStorage`) if available < `min_start_free_bytes` or the level is CRITICAL. The collector then writes `run_status.json` = `refused_insufficient_storage`, exits with code 3 and creates no data files. The dataset builder refuses the same way. |
| During a run | The collector checks every `check_interval_s` (30 s) at the end of a cycle. The dataset builder checks every 500 samples. |
| At CRITICAL | The collector finishes the current cycle, writes a checkpoint, flushes and closes all files (the compression thread finishes queued *completed* segments, which frees space), writes `run_status.json` = `stopped_insufficient_storage`, and exits with code 4. The builder closes its gzip outputs (readable) and records `stopped_insufficient_storage`. No new workload is started. |
| Never | delete, move, compress active or unclosed files, overwrite experiment data, or remove reports or raw telemetry |
| Transfer candidates | `python3 -B telemetry/storage_monitor.py candidates` lists run directories under `results/<category>/<run>` with size, age, whether a report exists, and whether they are a candidate (no file changed for ≥ 1 h and not active). **Listing only.** |

## 3. Validation (tests/test_storage_monitor.py, 12 tests, all PASS)

| Requirement | Test | Result |
|---|---|---|
| WARNING threshold (≤ 1.5 GB) | `test_levels_by_free_bytes`, `test_boundaries_inclusive` | PASS |
| CRITICAL threshold (≤ 750 MB) | same | PASS |
| More conservative threshold applies (percent) | `test_percent_threshold_is_more_conservative` | PASS |
| Visible in console and persistent log | `test_levels_by_free_bytes` | PASS |
| Invalid configuration rejected | `test_invalid_config_rejected` | PASS |
| Remaining-time estimate | `test_growth_estimate` (fake clock, 1 MB/s) | PASS |
| Refuse to start below the safe minimum | `test_refuses_below_safe_minimum`, `test_collector_refuses_to_start` (real collector process: exit 3, `refused_insufficient_storage`, no data directories created) | PASS |
| Start allowed above the minimum | `test_allows_above_minimum` | PASS |
| Safe stop at CRITICAL, files closed, data kept | `test_collector_critical_stops_safely_and_keeps_data`: stop reason set, all writers closed, `run_status.json`, the CRITICAL storage record and earlier data present; no file deleted; data/log files never shrink | PASS (15 extra repeats) |
| Dataset build stops safely | `test_dataset_build_stops_at_critical`: status `stopped_insufficient_storage`, gzip output closed and readable | PASS |
| No automatic deletion or movement | `test_candidates_list_only`, `test_monitor_never_touches_files` | PASS |

One test assertion was corrected during development. It had required *every* run file to keep growing, but `state.json` (the collector checkpoint) is rewritten each cycle by design and can shrink by a few bytes. The test now requires that every file still exists and that data and log files never shrink. The protection itself was not weakened.

## 4. Transfer candidates now (listing only, nothing moved)

| Run directory | Size | Age | Candidate |
|---|---|---|---|
| `results/telemetry/20261115_102113` | 26.2 MB | 2.5 h | yes |
| `results/telemetry/20261115_105722` | 18.7 MB | 1.9 h | yes |
| `results/resync/20261115_115204` | 4.1 MB | 1.1 h | yes |
| `results/telemetry/examples` | 17 kB | 1.9 h | yes (but it is referenced by reports) |
| `results/telemetry/20261115_120548`, `results/rotation/*` | 20.2 / 1.9 / 1.5 MB | < 1 h | not yet (too recent) |

`results/phase1` and `results/phase2` hold files directly rather than run subdirectories, so they are not listed as runs. They are small (0.4 MB and 2.7 MB).

## 5. Limitations

- **Free-space semantics:** thresholds use the space available to non-root users. Root can still write into the 5% reserved blocks.
- **Growth estimate covers the whole filesystem:** other processes writing to `/` affect it.
- **Check granularity:** checks run every 30 s, so a very fast writer could pass from WARNING to below CRITICAL between checks. At the measured 18 MB/h compressed this is not a practical risk.
- **No automatic transfer:** moving data to external storage is a manual step by design.
