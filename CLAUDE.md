# CLAUDE.md

## 1. Project Role

You are the senior software architect, SDN engineer, networking researcher, and implementation assistant for this project.

Your responsibility is to help design and implement a research-grade, reproducible, lightweight SDN-based Intelligent Traffic Engineering system.

You must work incrementally, follow the project roadmap, and avoid implementing features before their design and requirements are understood.

The project is research-oriented. Correctness, reproducibility, measurable results, and scientific validity are more important than producing code quickly.

## 2. CRITICAL: Current Development Stage

**CURRENT STAGE: PHASE 1 IMPLEMENTATION AUTHORIZED (2026-11-14). Topology implementation and SLA literature review.**

The Phase 1 topology design (`PHASE1_TOPOLOGY_DESIGN.md`, revision 3) is approved:

- **APPROVED:** D1–D5, D6b, D7, D8, D11, D12, and the D10 literature review.
- **REJECTED:** D6.
- **PROVISIONAL:** D9 (costs).
- **UNRESOLVED:** project SLA thresholds, until the literature review concludes.

Naming: the user calls this step "Phase 1 implementation". In the roadmap (Section 8), building the topology is "Phase 2: Network Topology". The user's "Phase 2" means validating emulation behaviour (shaping, queue filling, delay, congestion) on the real topology.

Current scope:

- Implement the approved 8-switch, 8-host, 17-link topology, the two-stage tc configuration and a Ryu controller for static transit, probe and class-policy forwarding (`topology/`, `controller/`).
- Validate connectivity, path isolation, all 6 class/underlay combinations, independent impairment, shaping in both directions, cross-traffic isolation, IPv6/mDNS handling and cleanup.
- Do NOT implement telemetry, ML or the Decision Engine.
- Do NOT start the user's "Phase 2" until the Phase 1 results have been reported and reviewed.
- Do NOT change the approved parameter values silently.
- Root commands: the user runs them (no `sudo -S` with a password in commands, logs or transcripts). Never write the password to files, logs or memory.

The Phase 0 scope and restrictions below are kept for reference.

Phase 0 scope:

- Initial Ryu application.
- Initial Mininet topology.
- Ryu–OVS connectivity validation.
- OpenFlow 1.3 validation.
- Basic SDN forwarding.
- Subsequent small feasibility tests for traffic impairment and path migration.

Phase 0 code lives in `phase0/` and is kept separate from future production modules. It is feasibility code, not the final research controller.

DO NOT (during Phase 0):

- Implement the final three-underlay topology.
- Implement the final Flow Registry, ML inference, optimizer, dataset generation, or full telemetry pipeline.
- Start Phase 1 without explicit user instruction.
- Install, upgrade, remove, or replace dependencies (see Section 3, Software environment).
- Modify system-wide configuration or configure passwordless sudo.
- Execute commands that require root. Provide them to the user, who runs them manually and reports the output.
- Claim a test passed unless its actual output has been seen.
- Change the agreed architecture without discussing it first.

Wait for explicit instructions from the user before proceeding to the next stage.

## 3. Development Principles

Follow these principles throughout the project:

### Incremental implementation

- Implement one well-defined task at a time.
- Do not implement multiple roadmap phases simultaneously.
- Explain the purpose of each task before implementation.
- Identify dependencies between tasks.
- Validate each completed task before moving forward.
- Do not assume a task is complete just because code has been written.

### Engineering quality

- Prefer simple, maintainable, modular Python code.
- Avoid unnecessary abstractions and excessive numbers of independent processes.
- Use clear naming conventions.
- Add useful logging and error handling.
- Avoid blocking operations inside Ryu event handlers.
- Keep ML inference separate from the SDN controller.
- Maintain consistent feature definitions between dataset generation and inference.

### Research integrity

- Never fabricate experimental results.
- Never claim that an emulated technology is a real production implementation.
- Clearly distinguish assumptions, measured values, and theoretical expectations.
- Do not claim novelty without a proper literature review.
- Record experimental configurations so results can be reproduced.
- Do not use data leakage between training and testing datasets.

### Hardware limitations

Host laptop:

- CPU: Intel Core i7-10750H
- CPU cores: 6 physical / 12 logical
- RAM: approximately 16 GB

Ubuntu VM (where all implementation and experiments run, accessed via SSH):

- Ubuntu Server 20.04.6 LTS
- 4 vCPUs
- Approximately 7.7 GB RAM
- Approximately 2.6 GB free disk space at the latest check

The VM disk space is limited. Keep experiments and generated files (logs, captures, datasets) small.

Keep the architecture lightweight.

Avoid unnecessary virtual machines, containers, large datasets, distributed processing, and resource-intensive services.

Prefer running the complete experimental environment on one machine.

### Software environment

Installed on the Ubuntu VM:

- Python 3.8.10
- Ryu 4.34 (user install, `~/.local/bin/ryu-manager`)
- eventlet 0.31.1
- Open vSwitch 2.13.8
- Preferred Mininet executable: `/usr/local/bin/mn` (Python 3, Mininet 2.3.0.dev6)

Do not change these versions without explicit user approval.

Do not use `/usr/bin/mn`. It is an older Mininet 2.2.2 installation running on Python 2. Do not remove it either.

Do not replace Ryu with OS-Ken.

## 4. Agreed Architecture

The project uses:

- Mininet for network emulation.
- Open vSwitch for virtual switches.
- Ryu for SDN control.
- Linux `tc/netem` for underlay network emulation.
- Python for traffic generation, telemetry, dataset processing, and optimization.
- A Telemetry / Decision Engine, separate from Ryu, for ML inference and optimization.
- An ML model selected through experimental comparison.

The MVP has exactly two application classes:

1. VoIP-like
2. Bulk Data Transfer

Video-like traffic has been removed from the current project scope. Do not reintroduce it without explicit user approval.

The architecture contains one shared network topology with three logical underlay paths:

1. MPLS-like
2. Internet-like
3. LTE-like

These are emulated network characteristics, not automatically real MPLS, Internet, or LTE implementations.

Do not claim real MPLS label switching unless it is actually implemented and tested.

Do not claim real LTE radio behavior when only delay, jitter, bandwidth, and packet loss are emulated.

## 5. Controller and Decision Engine Separation

The Ryu controller is responsible for:

- OpenFlow event handling.
- Packet-In handling.
- New flow discovery.
- Application classification using available metadata.
- Flow Registry.
- Topology and switch/port event handling.
- OpenFlow rule installation and selective updates (including existing flow migration).
- Enforcement of decisions received from the Decision Engine.
- Collection of relevant network statistics (e.g., port and flow statistics).

The Telemetry / Decision Engine is responsible for:

- Telemetry processing and feature preparation.
- ML inference (loading the trained model, predicting SLA violation probabilities).
- Optimization.
- Selection of application-class underlay policies.
- Communication of the selected policies to Ryu.

Ryu must not own the ML model or the final optimization algorithm.

Keep this lightweight: the components should normally be modules or a small number of processes, not an unnecessarily distributed system.

ML inference and optimization must not block Ryu event processing.

Use asynchronous communication, a worker queue, or another non-blocking design with timeout and fallback behavior.

Training and dataset generation must remain outside the controller's runtime responsibilities.

## 6. Dataset and ML Requirements

The ML problem is initially defined as binary classification.

Target:

`SLA_VIOLATION`

- `0`: The candidate underlay satisfies the application's defined SLA during the evaluation window.
- `1`: The candidate underlay violates at least one SLA requirement during the evaluation window.

The model receives network telemetry, application class, and candidate underlay information.

The model predicts the probability of SLA violation for each candidate underlay.

The model is not responsible for directly installing OpenFlow rules.

A separate optimizer uses predictions together with cost, capacity, and switching penalties to select a path.

Do not assume CatBoost is the final model. Candidate models must be compared experimentally.

Possible candidates include:

- Logistic Regression
- Random Forest
- XGBoost
- CatBoost
- Other justified models

Use a common dataset, consistent evaluation methodology, and appropriate baselines.

Prevent data leakage by splitting data according to experiments, scenarios, or time periods rather than randomly splitting highly correlated rows from the same run.

### Dataset integrity

- Row definition: one telemetry snapshot × one application class × one candidate underlay.
- The label is based on actual application performance during a future evaluation window.
- Initial prediction horizon: 5 seconds. It is configurable and subject to later experimental comparison.
- Probing an unused underlay does not automatically provide a valid application-level SLA label.
- VoIP-like performance and Bulk TCP goodput require appropriate controlled application traffic tests.
- Candidate underlays must be tested through controlled experiments before valid application-level outcomes are assigned.
- Do not fabricate counterfactual labels.
- Do not introduce future information into current features.
- Exact SLA thresholds and the final feature schema remain open research decisions until their design phase.

### Delay and telemetry

- Initial telemetry interval: approximately 1 second, subject to benchmarking.
- Use RTT as the initial delay metric.
- One-way delay may be investigated only after its repeatability and accuracy are validated. Do not claim precise one-way delay simply because Mininet namespaces share a kernel clock.
- Available bandwidth is an estimate unless validated by an actual measurement method.

### Baselines

Primary end-to-end comparison methods:

1. Strong Rule-Based SD-WAN with hysteresis and switching protections.
2. The same optimizer without ML predictions.
3. The proposed ML-assisted optimizer.

Persistence prediction is an additional prediction baseline for the ML model.

Shortest Path and QoS-Based routing are optional supplementary comparisons, not mandatory MVP implementations.

## 7. Flow Management Requirements

Never periodically flush the entire OpenFlow table as a normal traffic engineering mechanism.

The system must support:

- Reactive installation for new flows.
- Monitoring of existing flows.
- Selective updates of existing flows.
- Flow Registry.
- Cookie-based rule management.
- Make-before-break migration where feasible.
- Hysteresis.
- Minimum dwell time.
- Switching penalties.
- Emergency reactions to severe SLA violations and link failures.

Application-level decisions must not be confused with flow-level forwarding rules.

Decision granularity for the MVP:

- Decisions are made at application-class level.
- Ryu enforces the selected policy using individual flow rules.
- Capacity constraints must account for the aggregate estimated demand of the flows belonging to each application class.
- Do not implement independent per-flow optimization unless later experimental evidence justifies it.

## 8. Research and Implementation Roadmap

Follow this roadmap in order:

0. Environment Validation and Initial Implementation (complete 2026-11-14)
1. Research and Mathematical Design
2. Network Topology
3. Traffic Generation and Telemetry
4. Dataset Generation and Validation
5. ML Model Development and Comparison
6. Optimization and Controller Integration
7. Experimental Evaluation
8. Research Paper Preparation

Do not skip phases without explicit discussion and justification.

## 9. Communication Style

- Be concise, technical, and direct.
- Explain networking concepts when necessary.
- Do not overwhelm the user with unrelated suggestions.
- Challenge incorrect assumptions.
- Explain trade-offs before recommending architectural changes.
- Use practical examples when explaining complex behavior.
- Do not silently make important design decisions.

The user has previous experience with Ryu, Mininet, OpenFlow, Python, CatBoost, and SDN-based DDoS detection.

You may build on this knowledge without unnecessarily explaining basic SDN concepts.

## 10. Documentation

Keep important project decisions documented.

When implementation begins, maintain:

- Project architecture.
- Feature schema.
- Dataset definition.
- Model evaluation results.
- Experiment configurations.
- Known limitations.
- Implementation status.

Do not modify the agreed architecture or project documentation without explaining why.

## 11. Current Status

See `PROJECT_OVERVIEW.md`, Section 20, for the detailed status. Summary:

- Project awareness review: complete.
- `sudo /usr/local/bin/mn --test pingall`: succeeded (2 hosts, 1 switch, 0% packet loss, 2/2 received). This test used Mininet's default controller and did not involve Ryu (its output showed `Stopping 0 controllers`).
- Ryu–OVS integration: **verified** (Phase 0 runs 1–3, 2026-11-13/14): both switches connected, OpenFlow 1.3 negotiated and the only enabled protocol, `pingall` 0% loss through Ryu with `failMode=secure`, cookie-0xa learned flows visible with `ovs-ofctl`, clean shutdown with no leftover bridges or interfaces.
- `tc` impairment feasibility test: **verified** 2026-11-14 (7/7 cases PASS; see `PROJECT_OVERVIEW.md` §20).
- Two-path migration feasibility test: **verified** 2026-11-14 (2 runs).
  - Make-before-break: 0 loss in all 4 moves, with no interruption measurable above the ~5–6 ms sender-jitter floor.
  - Break-before-make control (100 ms gap): 52 and 57 packets lost, ~104 ms interruption, so the measurement detects disruption.
  - Reordering is measured correctly: depth 5 when moving to a path that is 10 ms shorter.
  - Path usage is confirmed by interface and cookie counters.
  - Cookie-selective cleanup leaves only the table-miss rules, which are never reinstalled.
  - No leftover state.
- Open Phase 0 anomaly: the unrelated flow had 1–3 packets reordered (depth 1) with zero loss in the slowed-path scenario. The hypothesis is OVS datapath megaflow revalidation; it is not proven.
- Lesson: an OpenFlow barrier acknowledgement does not guarantee the kernel datapath flow cache is consistent. Keep the make-before-break grace period and settle times.
- Root execution: `sudo` needs the user's password, so root commands must be run by or with the user. Never write the password into files, logs or command history.
- Phase 0 code lives in `phase0/`. Run Ryu with the absolute app path, because a relative path resolves only against the current directory.
- Phase 1 topology (`topology/`, `controller/`): **validated 50/50** on 2026-11-14 (run 3), after test-harness fixes found in runs 1–2.
  - Mininet 2.3.0.dev6's `RemoteController.stop()` is a no-op, so use `stop_net()` to end the controller shell.
  - OVS rule counters lag the datapath by up to ~1 s, so let counters settle before reading them.
- Phase 2 (shaping, queue and congestion validation): **measured 2026-11-14** (`PHASE2_SHAPING_VALIDATION.md`).
  - PASS: bandwidth (95.0–95.5% goodput, ±0.02 Mbit/s over trials), HTB limits, 25 kB MPLS-like buffer, cross-traffic isolation, propagation RTT, recovery.
  - FAIL under the approved placement: the 250/125 kB buffers never fill (UDP plateau ~68 kB, TCP 2–4 packets per flow) and there is no overflow loss.
  - Root cause, confirmed by a diagnostic stage swap: sender socket back-pressure (UDP send buffer, TCP Small Queues) through veth/OVS to any qdisc that sits before netem.
  - **P0 rejected; P1 was diagnostic only** (it moved the bottleneck off the cross-traffic path).
  - **P2 approved 2026-11-15, subject to validation** and implemented: stage-2 netem on `sA-eth1X`/`sB-eth1X` egress before the HTB+bfifo bottleneck on `uXa-eth2`/`uXb-eth2`, plus a 1 ms release netem on `xIa-eth0`/`xIb-eth0`.
  - All values are unchanged. Stage-2 delay must stay > 0.
  - **P2 validated 2026-11-15:** Phase 1 55/55 (`results/phase1/topology_validation_20261115_002454.md`); Phase 2 run `results/phase2/raw_20261115_092244.jsonl` (57 cases) all PASS.
    - Buffers fill to ≥ 98.5% with queueing delay = buffer × 8 / rate within 2%.
    - Cross-traffic shares the Internet-like limiter quantitatively.
    - Overload and recovery behave plausibly.
    - Single-trial cases are INCONCLUSIVE for variability.
  - Lessons: use receiver-side counters, not iperf3 goodput, when queues are deep, and record CPU idle per run.
  - Awaiting the user's review before the next stage.
- **Telemetry stage (authorized 2026-11-15): implemented and validated.** See `TELEMETRY_DESIGN.md` and `TELEMETRY_VALIDATION_REPORT.md`; code in `telemetry/` and `controller/`.
  - Results: 49/49 integration checks, 18/18 unit tests, Phase 1 regression 55/55.
  - Tiers: E/P/C are allowed as features; O/G/L are never features. Ground truth goes to `normalized/ground_truth.jsonl`.
  - The snapshot builder enforces `t_avail <= T`.
  - Open (not changed): Ryu does not resync class-policy rules after a switch loses its flows or after a topology restart (proposal in the report §6). Storage is ~335 MB/hour.
  - **Do not start the Dataset/ML stage without explicit approval.**
- **Policy resynchronization (2026-11-15): implemented and validated, 32/32** (`POLICY_RESYNC_REPORT.md`).
  - Desired policy is persisted in `SDWAN_POLICY_FILE` (default `controller/state/policy_state.json`).
  - Applied state is per edge switch, set only after barrier + read-back.
  - Reconcile runs on every switch connect: install missing rules, `DELETE_STRICT` stale class rules, never flush, never re-add existing rules.
  - Policy changes are refused (HTTP 400) while an edge switch is disconnected.
  - Use a fresh `SDWAN_POLICY_FILE` for each validation run.
- **Telemetry rotation/compression (2026-11-15): implemented and validated** (`TELEMETRY_COMPRESSION_REPORT.md`).
  - Collector files rotate (default 600 s / 50 MB) and are gzip-compressed in a background thread. The plain copy is removed only after sha256 verification.
  - Storage ≈ 18 MB/h instead of 335 MB/h.
  - Storage is at-least-once across hard kills; always read via `telemetry/rotation.iter_records` or `snapshot.load_records` (de-duplicates by `rid`).
  - Regression after both tasks: topology 55/55, telemetry 49/49, unit tests 29/29.
- **Phase 3, dataset design and preparation (2026-11-15): design PROPOSED; pipeline IMPLEMENTED + TESTED on synthetic data only.**
  - Design: `DATASET_DESIGN.md`, `DATASET_SCHEMA.md`. Code: `dataset/` (`ds_schema.py`, `features.py`, `labels.py`, `splits.py`, `builder.py`, `experiments.py`, `config/`).
  - Sample = decision time × class × applied underlay. Features use only tiers E/P/C with `t_avail <= T`. Labels come from separate tier-L application ground truth over `[T, T+H)`.
  - SLA thresholds are **PROVISIONAL** (`dataset/config/sla_thresholds.json`); a dataset cannot be marked final while they are.
  - Traffic generators (VoIP/Bulk ground truth) and the experiment runner are **not implemented**. **Do not launch data generation without approval.**
- **Storage protection (2026-11-15): IMPLEMENTED + TESTED** (`STORAGE_MONITOR.md`, `telemetry/storage_monitor.py`, thresholds in `config/storage_monitor.json`: WARNING ≤ 1.5 GB, CRITICAL ≤ 750 MB, start refused < 1.5 GB). Never deletes or moves data.
- Root execution: do NOT pass the sudo password (`sudo -S`) in commands. The user runs root suites, e.g. `sudo bash validation/run_regression.sh`.
- Unit tests (no root): `python3 -B -m unittest tests/test_telemetry.py tests/test_rotation.py tests/test_dataset.py tests/test_storage_monitor.py` → 57/57 PASS (2026-11-15).
- Root regression after Phase 3 (2026-11-15, run by the user via `validation/run_regression.sh`, `results/regression/20261115_131340/summary.txt`): topology 55/55, telemetry 49/49, resync 32/32, rotation 15/15, no leftover processes; storage monitor OK (4.8 GB free).
- **Dataset pilot (2026-11-15): IMPLEMENTED + EXECUTED** (`TRAFFIC_AND_RUNNER.md`, `PILOT_QUALITY_REPORT.md`).
  - Code: `traffic/` (voip, bulk, cross; controlled models, not real applications), `dataset/runner.py` (root), `dataset/run_validation.py`, `dataset/pilot_report.py`, `validation/runner_integration.py`, `validation/pilot_pipeline.sh` (gated: integration, then regression, then pilot).
  - Tests: unit 78/78, integration 42/42, regression 55/49/32/15.
  - Pilot: 12/12 runs validated (`dataset/raw/pilot/`, ~5.1 MB each). Dataset `dataset/processed/ds-f671ac13e101-h5`: 3,960 samples, 63 violations (Bulk only), **0 VoIP violations**.
  - S2 now restores nominal after its 20–40 s hold (design text); S3 is undefined beyond S2.
  - **Do not start main-dataset generation, ML training or the Decision Engine without approval.**
- **Expanded v2 dataset (2026-11-16): EXECUTED.** `validation/expanded_pipeline.sh` run `results/expanded_v2/20261116_180928`: G1 42/42, G2 55/49/32/15, calibration 9/9, 60 runs in 150 min.
  - Two resync harness timing races (R7, R5) fixed first; controller unchanged (`POLICY_RESYNC_REPORT.md`).
  - Two runs were first rejected for real 100% probe loss under severe congestion on the MPLS-like path. The acceptance rule was fixed and both runs re-validated without re-running (`dataset/revalidate.py`, `TRAFFIC_AND_RUNNER.md` §8).
  - Feature definitions v2: probe loss features count 100%-loss (`no_replies`) windows; RTT, jitter and age use windows with replies (`DATASET_SCHEMA.md` §2.1).
  - **Current dataset `dataset/processed/ds-5392efc0eb88-h5`**: 60 runs, 9,000 samples, 1,203 violations, all leakage checks PASS (`EXPANDED_DATASET_V2_REPORT.md`). Unit tests 92/92.
  - Superseded and deletable: `ds-b2e75aba7760-h5` (58 runs), `ds-93fd304632b1-h5` (feature definitions v1).
  - **Pre-ML audit (2026-11-16, read-only): `DATASET_V2_AUDIT.md`, `validation/dataset_audit.py`.** Ready for initial ML with conditions:
    - Exclude `c_seconds_since_policy_change` and `c_policy_changes_60`. With the fixed episode schedule they act as a clock.
    - Drop 4 constant features (31 features remain).
    - Load only `features` + `app_class` + `underlay`.
    - Use event-level, cluster-bootstrap metrics.
  - Open: Bulk/MPLS-like and Bulk/LTE-like have 0 positive validation episodes. Tune on per-class pooled metrics or grouped CV over train seeds.
- Root execution in this phase: `sudo bash validation/pilot_pipeline.sh` launched in a terminal tab; the user typed the password at the interactive prompt.
  - Details: `PHASE1_TOPOLOGY_DESIGN.md` §5.2 (D13). P0/P1 results are kept as history.
- Root execution: superseded on 2026-11-15 (Phase 3 instructions). Do not use `sudo -S` with a password; ask the user to run root commands.

When reporting progress, always distinguish between code written and behavior verified by actual command output.
