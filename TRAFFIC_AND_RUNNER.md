# Traffic Generators and Experiment Runner (dataset pilot)

Status (2026-11-15): **IMPLEMENTED; unit-tested; integration-tested on the real P2 topology** (`validation/runner_integration.py`, 42/42). Results of the 12-run pilot are in `PILOT_QUALITY_REPORT.md`.

These are **controlled traffic models** for labelling, not real applications:
- the VoIP-like generator is not an RTP/SIP stack (no codec, no playout buffer, no RTCP);
- the Bulk generator is a rate-capped TCP stream, not a file-transfer application.

## 1. VoIP-like generator (`traffic/voip.py`)

| Item | Implementation |
|---|---|
| Processes | One per endpoint: role A on `hAv`, role B on `hBv`. Both start at the same absolute epoch (`--start-at`), so the start is aligned. |
| Traffic | Per call, one UDP socket on port 16000 + call. 50 packets/s in **each** direction. 172-byte UDP payload (160 B G.711-like voice + 12 B RTP-sized header). Calls are staggered inside the 20 ms interval. |
| Packet | magic, call, seq, `t_tx`, echo seq, echo hold time |
| RTT | RTCP LSR/DLSR idea, so no extra packets are sent. Each packet echoes the newest unechoed peer sequence number and how long it was held. The originator computes `rtt = t_rx − t_tx(echoed) − hold` and attributes it to the **original** packet. This is an application RTT, **not one-way delay**. |
| Loss | By sequence number: a packet that was sent but never received counts as lost. Duplicates count once (first arrival). Reordering is counted. |
| Jitter | RFC 3550 interarrival jitter per direction, computed in `dataset/labels.py` from transit differences `t_rx − t_tx` ordered by arrival (J += (\|D\| − J)/16). The constant clock offset cancels. |
| Ground truth (tier L) | Raw endpoint logs `gt_app/voip_{A,B}.log.gz` (tx/rx/rtt events). Merged: `gt_app/voip_packets.jsonl.gz`, one record per sent packet `{call, dir, seq, t_tx, t_rx|null, rtt_ms|null}` (DATASET_SCHEMA.md §5). Per-direction accounting in `gt_app/voip_summary.json`: sent, received, lost, duplicates, reordered, rtt_samples, rx_without_tx, timestamp_mismatch. |
| Shutdown | Stops sending at `start + duration`, receives for a further 2 s (linger), then flushes and exits. SIGTERM stops it cleanly; `interrupted` is recorded. |

## 2. Bulk generator (`traffic/bulk.py`)

**iperf3 was evaluated and not reused.** Its interval goodput was unreliable with deep queues (Phase 2), and per-run process and port lifetime is harder to control.

| Item | Implementation |
|---|---|
| Direction | TCP A→B (`hAb` → `hBb`, port 5001). The reverse ACK stream (about 1 per 2 segments, ~0.1 Mbit/s at 5 Mbit/s) uses the same class rules and the B→A bottleneck of the same underlay. It appears in B→A counters and is not part of goodput. |
| Offered demand | Application-paced: writes every 10 ms at the demand rate with blocking `sendall`. A backlog is caught up later; debt older than 1 s is dropped and logged (`debt_dropped_bytes`). |
| Goodput (authoritative) | Sink side: cumulative **application payload bytes read**, sampled every 100 ms from the traffic start: `gt_app/bulk_rx.jsonl` `{t, rx_payload_bytes, demand_mbit}`. Sender-side counts (`bulk_source.json`) are diagnostic only. |
| Timestamps | Source: `t_start`, `t_end`. Sink: accept, EOF and stop times (`bulk_rx.jsonl.meta.json`). |
| Shutdown | Both sides stop at their end time or on SIGTERM. |

## 3. Cross-traffic (`traffic/cross.py`, scenario S4)

UDP from `xIa` to `xIb`, 1400 B payload, paced in 1 ms slots. It follows a precomputed seeded schedule `[[t_abs, rate_mbit], ...]` (fraction × 20 Mbit/s). Every step is logged with planned and actual time and the bytes sent (`gt_scenario/cross_tx.jsonl`, tier G).

## 4. Experiment runner (`dataset/runner.py`, root)

```
sudo /usr/bin/python3 -B dataset/runner.py --plan pilot --out dataset/raw/pilot [--only RUN_ID ...]
```

| Step | What happens |
|---|---|
| 1–2 Preflight | Root check. The environment must be clean: no OVS bridges, ports 6653/8080 free, no project processes, no topology interfaces. A dirty environment gets a targeted cleanup; if it is still dirty, the runner aborts. Then the storage preflight (start refused below 1.5 GB). |
| Directory | `<out>/<run_id>__a<N>`, created exclusively, so an existing directory is never reused or overwritten. |
| 3 Controller | Fresh Ryu with its own `SDWAN_POLICY_FILE` in the run directory; telemetry interval 1 s |
| 4 Topology | P2 topology, nominal profile and cross-release netem; every stage interface is checked |
| 5 Assignment | `POST /sdwan/policy` for both classes, then verified from `/sdwan/state`: desired == applied on sA and sB |
| 6 Telemetry | Probe reflector and agent, then the collector with `--gt --rotate-seconds 60` (so all but the last minute is gzip-compressed). 6 s warm-up. |
| 7 Traffic | Sinks first, then sources, all with the same absolute start time (now + 3 s), for 180 s |
| 8 Scenario | Seeded actions at `traffic_start + offset`, through approved mechanisms only: stage-2 netem delay/loss (state composed per underlay and direction), HTB rate, cross-traffic schedule. Each action is logged with planned/applied time, lateness, target interface and return code (`gt_scenario/actions.jsonl`). |
| Monitoring (each loop) | Storage check every 10 s (CRITICAL leads to a safe stop); the collector must stay alive (exit code 4 means storage); no generator may exit early; SIGTERM/SIGINT leads to a safe stop |
| 9–11 Stop | Generators end by themselves, then a 3 s settle. Teardown order: generators, probes, collector (SIGTERM; files closed, compression finished), tc cleared, Mininet stopped, Ryu stopped. VoIP logs are merged and compressed (the plain copy is removed only after the sha256 of the decompressed data matches). |
| 12 Cleanup check | The environment must be clean again, or targeted cleanup runs and the result is recorded |
| 13 Validation | `run_validation.validate_run()`, then `manifest.json` (sha256 of every file), then `run_status.json` |

**Run status** is one of `validated`, `failed`, `incomplete_storage` or `interrupted`. Failed runs are kept for diagnosis. The plan stops after `incomplete_storage`, or after a failed run that left the environment dirty.

**Resume:** a run is skipped only if one of its attempts is `validated` **and** its manifest still verifies. Otherwise a new attempt directory is created.

**Run acceptance** (`dataset/config/runner_config.json`) checks execution and recording only, never SLA outcomes:
- run config complete;
- collector completed;
- telemetry schema 1, with no tier G in the feature file;
- probe windows ≥ 90% of the seconds for every underlay (a window counts as recorded if it is valid, or if probes were sent and none returned, `missing_reason: no_replies`, which is a measured 100% loss); at least 50% of the seconds must have replies (`probe_min_valid_fraction`, guards against a dead echo responder). Rule changed 2026-11-16, see §8;
- assignment applied on both edges in ≥ 90% of controller records, all of them matching;
- VoIP sent ≥ 98% of the expected packets per direction, with consistent accounting;
- Bulk receiver samples ≥ 95% coverage and a monotonic counter;
- all scenario actions rc = 0 and ≤ 0.5 s late;
- cross schedule followed;
- environment clean;
- storage never CRITICAL.

## 5. Dataset builder changes

- If a run directory has a `run_status.json`, it must be accepted (validated status + unchanged manifest). Otherwise it is rejected as `run_not_validated`.
- A second directory with the same `run_id` is rejected as `duplicate_run_id`.
- A telemetry record with an unexpected `schema` aborts the build.
- `metadata.json` records attempt, assignment, demand and the thresholds in force at run time.

## 6. Root execution

`validation/pilot_pipeline.sh [all|tests|pilot]` is started once with an interactive `sudo` prompt (no password in commands, files or environment). It runs three gates in order and stops at the first failure: G1 runner integration test, G2 regression suites (55/49/32/15), G3 the pilot.

## 7. Limitations

- **VoIP model:** constant bit rate with no silence suppression and no playout or jitter buffer. Late packets are not counted as lost.
- **RTT samples:** one sample per echoed packet (about 1 per received packet). RTT includes Python scheduling noise, measured at about 1 ms above the netem base RTT at nominal.
- **Process timing:** all generators are Python processes sharing 4 vCPUs with OVS, Ryu, the probes and the collector. Send lateness is recorded (`max_send_late_s`).
- **Bulk demand:** offered demand includes up to 1 s of catch-up after a stall, so goodput just after recovery can exceed demand.
- **Unused underlays:** S4 runs whose assignment does not use the Internet-like path, and S5 runs that do not use the LTE-like path, can only produce negative labels for the used underlays.
- **Not implemented in runner version 1:** link down/up (S7) and loss/delay ramps (S1); the runner refuses these families.

## 8. Acceptance-rule change: total-loss probe windows (2026-11-16)

- **Problem.** Two v2 runs were rejected on `probe windows M`: 79 and 68 of 90 s recorded. Both runs are VoIP on the MPLS-like path under severe congestion: `v2-X-VM-MI-c2-r5-s3-k0`, `v2-C-VM-MI-c2-r8-s1-k1`.
  - During the severe episodes, the 25 kB MPLS-like buffer was overloaded. The probe sent 20 packets per second and got 0 replies for about 11 s per episode.
  - VoIP ground truth agrees: about 1,100 packets lost per direction.
  - The recording was complete. The rule counted only `valid` windows, so a measured total loss counted as missing data. This contradicts the gate's purpose: it checks recording, never outcomes.
- **Fix.**
  - `dataset/run_validation.py`: windows with `missing_reason == "no_replies"` and `sent > 0` count as recorded.
  - New check `probe replies <u>`: at least `probe_min_valid_fraction` (0.5) of the seconds must have replies.
  - The setting is in `dataset/config/runner_config.json`.
  - Unit tests: total-loss windows pass; dropped windows still fail; an all-`no_replies` run fails. Unit suite 91/91.
- **Re-validation without re-running.** `dataset/revalidate.py`, dry run by default; `--apply` to write.
  - It verifies each manifest, re-runs `validate_run()`, and promotes only `failed` runs with no runner error that now pass every check.
  - Each promotion is recorded in `run_status.json['revalidation']`; `run_status.json` is outside the manifest.
  - Result over all 60 v2 runs: 58 still validated, 2 promoted, all manifests verified.
- **Dataset.** `ds-93fd304632b1-h5`: 60 runs, 9,000 samples, 1,203 violations. It supersedes `ds-b2e75aba7760-h5` (58 runs).
- **Feature fix (same day, feature definitions version 2).** During a blackout, the loss features `p_loss_*_last` and `ctx_*_loss_total_ratio_last` used the last window *with replies*.
  - They now use the latest *recorded* window, so a blackout reads 1.0 (definitions in `DATASET_SCHEMA.md` §2.1).
  - RTT, jitter and `p_age_s` are unchanged: they stay on the latest window with replies, so `p_age_s` grows during an outage.
  - `FEATURE_DEFINITIONS_VERSION` is part of the dataset id, so datasets with different feature meanings never share an id.
  - New unit test; unit suite 92/92.
- **Effect on the dataset.** `ds-5392efc0eb88-h5` replaces `ds-93fd304632b1-h5`; same 9,000 samples, same labels, all leakage checks PASS.
  - 64 samples changed: 32 `p_loss_unknown_ratio_last` and 64 `ctx_M_loss_total_ratio_last` values, all in the 2 blackout runs.
  - In those samples the old value was 0.45–0.65; the new value is 1.0. 30 of the 32 own-underlay samples (94%) are SLA violations.
