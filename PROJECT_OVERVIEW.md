# PROJECT OVERVIEW
## Application-Aware, Cost-Optimized Traffic Engineering in Multi-Underlay SD-WAN Networks Using Machine Learning

---

# 1. Research Objective

The goal of this project is to develop an intelligent traffic engineering system for an SD-WAN-like network with multiple underlay paths.

The system should dynamically select suitable network paths for different application traffic classes based on:

- Network performance.
- Application requirements.
- SLA compliance.
- Available bandwidth.
- Network utilization.
- Path cost.
- Stability of path selection.

Machine learning will estimate the probability of SLA violations on candidate underlay paths.

A separate optimization component will use these predictions to make traffic engineering decisions.

The objective is not simply to classify network traffic. It is to improve end-to-end network performance through intelligent path selection and controlled migration of existing flows.

# 2. Main Research Questions

The project should investigate:

1. Can ML predict SLA violations for different application classes across multiple underlay paths?
2. Can ML-assisted optimization improve traffic engineering compared with conventional routing and rule-based approaches?
3. Can existing flows be migrated dynamically without unnecessarily interrupting traffic?
4. Can hysteresis and switching penalties reduce unnecessary path changes?
5. Can the proposed architecture operate with acceptable inference latency and controller overhead?
6. Does the ML component provide measurable benefits over a non-ML optimizer?

# 3. Network Architecture

The system uses one shared topology and one Ryu controller.

Three logical underlay paths connect the source and destination sites.

## 3.1 Underlay Types

### Underlay 1: MPLS-like

Represents a relatively stable private network path.

Expected characteristics:

- Lower delay.
- Lower jitter.
- Relatively low packet loss.
- More predictable bandwidth.
- Potentially higher operational cost.

### Underlay 2: Internet-like

Represents a public Internet path.

Expected characteristics:

- Variable delay.
- Variable jitter.
- Congestion.
- Variable packet loss.
- Potentially lower cost.

### Underlay 3: LTE-like

Represents a wireless-access-like path.

Expected characteristics:

- Variable delay.
- Variable jitter.
- Variable available bandwidth.
- Possible packet loss.
- Different cost and capacity characteristics.

IMPORTANT:

These are logical emulated underlays.

Unless actual MPLS forwarding or LTE infrastructure is implemented, the research must describe them as MPLS-like, Internet-like, and LTE-like emulated paths.

## 3.2 Conceptual Topology

```text
                 SOURCE SITE
                      |
                     S1
                 /    |    \
                /     |     \
           MPLS    Internet   LTE
             |        |       |
            S2       S3      S4
                \     |     /
                 \    |    /
                     S5
                      |
                DESTINATION
```

The final Mininet topology should avoid unintended Layer 2 loops.

A routed Layer 3 design is preferred if it simplifies path separation and traffic engineering.

All three underlays must belong to the same experimental topology.

# 4. Application Traffic Classes

The MVP has exactly two application classes: VoIP-like and Bulk Data Transfer.

Video-like traffic has been removed from the current project scope. It must not be reintroduced without explicit approval.

## 4.1 VoIP-like

Traffic characteristics:

- UDP-based.
- Small packets.
- Relatively constant packet rate.
- Low latency requirements.
- Low jitter requirements.
- Low packet loss tolerance.

## 4.2 Bulk Data Transfer

Traffic characteristics:

- Usually TCP-based.
- Large data transfers.
- High throughput requirements.
- Less latency-sensitive.
- Can use available bandwidth efficiently.

IMPORTANT:

These are controlled experimental traffic profiles, not necessarily real VoIP or bulk transfer applications.

For PCAP-based experiments, application labels must come from reliable metadata, controlled ports, DSCP markings, or another explicitly documented classification method.

Do not assume encrypted traffic can always be classified accurately.

# 5. Traffic Generation and Validation

Two traffic generation methods will be used.

## 5.1 iperf3

iperf3 will be used for controlled traffic generation.

Examples:

- UDP traffic for VoIP-like behavior.
- TCP bulk transfers for Bulk Data Transfer.

It will also support repeatable experiments under different network conditions.

## 5.2 PCAP Replay

PCAP replay will provide additional realistic traffic validation.

PCAP traffic must pass through the same telemetry collection and feature extraction pipeline as iperf3 traffic.

The ML model must not receive raw PCAP files as direct input.

The model should receive structured network features extracted from the experimental environment.

PCAP replay is an additional validation method, not proof of production deployment capability.

# 6. Network Emulation

Linux traffic control will emulate the behavior of the three underlays.

Tools:

- `tc`
- `netem`
- HTB or TBF where bandwidth shaping is required.

Possible configurable parameters:

- Delay.
- Jitter.
- Packet loss.
- Bandwidth.
- Queueing and congestion behavior.

`netem` alone does not provide bandwidth limitation. Use appropriate shaping mechanisms when necessary.

Both traffic directions should be considered.

All experiment configurations must be recorded.

# 7. Telemetry Collection

The system must continuously collect network information.

Initial sampling interval: approximately one second.

This is a starting point and must be benchmarked experimentally.

Ryu collects relevant OpenFlow statistics (port and flow counters). Processing telemetry into features is the responsibility of the Telemetry / Decision Engine (Section 12).

Possible telemetry sources:

| Metric | Collection Method |
|---|---|
| Throughput | Open vSwitch port statistics |
| Link utilization | Port statistics and configured capacity |
| Packet loss | Sequence-number-based probes |
| RTT | Active probes |
| Jitter | Timestamped UDP probes |
| Available bandwidth | Estimated from configured capacity and measured load |
| Active flow count | Flow Registry |
| Link status | OpenFlow port status and topology monitoring |

Latency and jitter measurements must be validated.

Use RTT as the initial delay metric.

One-way delay may be investigated only after its repeatability and accuracy have been validated. Do not claim precise one-way delay simply because Mininet namespaces share a kernel clock.

Available bandwidth should be described as an estimate unless it is measured using a validated measurement method.

# 8. Dataset Generation

This is one of the most important research components.

The dataset must represent the relationship between:

- Application class.
- Candidate underlay.
- Current network conditions.
- Actual future SLA performance.

## 8.1 Dataset Generation Process

For every experimental scenario:

1. Configure the three underlay paths.
2. Set their bandwidth, delay, jitter, and packet loss.
3. Generate one or more application traffic classes.
4. Collect network telemetry.
5. Evaluate each candidate underlay's performance.
6. Store telemetry snapshots.
7. Observe actual performance during a future evaluation window.
8. Assign the corresponding SLA violation label.

Repeat this process under different network conditions.

Example scenarios:

- Normal network.
- MPLS congestion.
- Internet degradation.
- LTE degradation.
- Simultaneous underlay degradation.
- Traffic burst.
- Link failure.
- Link recovery.
- Mixed application load.

## 8.2 Dataset Row Definition

One dataset row represents:

**One network snapshot × one application class × one candidate underlay.**

For example:

| Application | Underlay | Delay | Jitter | Loss | Utilization |
|---|---|---:|---:|---:|---:|
| VoIP | MPLS | 15 ms | 2 ms | 0.1% | 40% |
| VoIP | Internet | 45 ms | 12 ms | 1.5% | 75% |
| VoIP | LTE | 35 ms | 8 ms | 0.5% | 55% |
| Bulk | MPLS | 15 ms | 2 ms | 0.1% | 40% |
| Bulk | Internet | 45 ms | 12 ms | 1.5% | 75% |
| Bulk | LTE | 35 ms | 8 ms | 0.5% | 55% |

These values are illustrative only.

## 8.3 Initial Feature Schema

Potential features:

| Feature | Description |
|---|---|
| application_class | VoIP-like or Bulk Data Transfer |
| underlay_type | MPLS-like, Internet-like, or LTE-like |
| latency | Measured RTT (initial metric) |
| jitter | Measured jitter |
| packet_loss | Measured packet loss |
| throughput | Measured throughput |
| utilization | Link utilization |
| available_bandwidth | Estimated available bandwidth |
| offered_load | Traffic demand |
| link_cost | Configured path cost |
| active_flow_count | Number of active flows |
| previous_underlay | Previous selected path, where relevant |

This list is not final. The final schema is an open research decision and must be decided before dataset generation.

Feature extraction during training and live inference must be identical.

Use a version-controlled feature schema.

## 8.4 Dataset Label

The initial ML task is binary classification.

Target column:

`SLA_VIOLATION`

Possible values:

- `0`: The candidate underlay satisfied the application's SLA during the future evaluation window.
- `1`: The candidate underlay violated at least one defined SLA requirement during the future evaluation window.

Example:

| Application | Underlay | Latency | Jitter | Loss | SLA_VIOLATION |
|---|---|---:|---:|---:|---:|
| VoIP | MPLS | 15 ms | 2 ms | 0.1% | 0 |
| VoIP | Internet | 45 ms | 12 ms | 1.5% | 1 |
| VoIP | LTE | 35 ms | 8 ms | 0.5% | 1 |

The label is based on actual application performance during a future evaluation window.

Initial prediction horizon: 5 seconds. It is configurable and subject to later experimental comparison.

The label must be assigned using observed future performance, not simply by copying a threshold-based decision from the same instantaneous input features.

Otherwise, the model will only learn to reproduce a manually defined rule.

SLA thresholds must be explicitly defined for each application class and documented as experimental requirements, not automatically presented as universal industry standards.

## 8.5 Important Dataset Integrity Rules

- Do not use random row splitting when rows from the same experiment are highly correlated.
- Split by experiment, scenario, or time period.
- Avoid feature leakage from the future evaluation window. Do not introduce future information into current features.
- Do not assume candidate underlays have equivalent observed outcomes unless they were actually tested under comparable conditions.
- Probing an unused underlay does not automatically provide a valid application-level SLA label.
- VoIP-like performance and Bulk TCP goodput require appropriate controlled application traffic tests.
- Candidate underlays must be tested through controlled experiments before valid application-level outcomes are assigned.
- Do not fabricate counterfactual labels.
- Preserve the original test distribution.
- Evaluate class imbalance before applying balancing techniques.

# 9. Machine Learning Model Selection

The final ML model has not been selected.

The project should compare suitable algorithms.

Potential candidates:

- Logistic Regression.
- Random Forest.
- XGBoost.
- CatBoost.
- Other justified models.

The model selection must be based on experimental performance, not assumptions.

Evaluation metrics:

- Precision.
- Recall.
- F1-score.
- PR-AUC.
- Confusion matrix.
- Inference latency.
- Model size.
- Generalization to unseen scenarios.

False negatives are particularly important because they represent cases where an underlay is predicted as safe even though it violates SLA requirements.

## 9.1 ML Prediction Output

For each application class and candidate underlay, the model estimates:

`P(SLA_VIOLATION = 1 | current_features)`

Illustrative output:

| Application | Underlay | Predicted SLA Violation Probability |
|---|---|---:|
| VoIP | MPLS | 0.05 |
| VoIP | Internet | 0.75 |
| VoIP | LTE | 0.20 |

These are illustrative values, not measured results.

The model does not directly select or install the path.

# 10. Optimization Engine

The optimization component receives:

- ML risk predictions.
- Underlay cost.
- Available capacity.
- Application requirements.
- Current path assignments.
- Switching penalties.

A proposed objective function is:

```text
J = alpha * C
  + beta  * R_SLA
  + gamma * U
  + delta * S
```

Where:

- `C`: Path cost.
- `R_SLA`: Predicted SLA violation risk.
- `U`: Network utilization imbalance.
- `S`: Switching penalty.

The optimizer should minimize this objective.

Decisions are made at application-class level (Section 11). Capacity must be a hard constraint over the aggregate estimated demand of each application class assigned to a path:

```text
sum over application classes k assigned to path p of D_k  <=  capacity_p
```

where `D_k` is the aggregate estimated demand of all flows belonging to application class `k`.

The optimizer must not assign traffic to a path that exceeds its configured capacity.

Independent per-flow optimization is not part of the MVP and should only be considered if later experimental evidence justifies it.

The weights must be justified and evaluated through experiments.

A non-ML optimizer must also be implemented as a baseline to measure the actual contribution of machine learning.

# 11. Prediction Frequency and Decision Stability

The system will not make ML predictions for every packet.

The initial design uses periodic telemetry collection and prediction.

Starting point:

- Telemetry sampling: approximately every one second.
- Predictions: after each validated telemetry snapshot.
- Initial path selection: when a new flow is established.
- Existing flow review: periodically and when important network events occur.

The exact timing must be benchmarked.

## 11.1 Application-Level Prediction

Predictions are made for combinations of:

- Application class.
- Candidate underlay.
- Current network state.

The optimizer then determines whether a policy change is necessary.

## 11.2 Flow-Level Enforcement

OpenFlow rules are installed and maintained at individual flow level.

Application-level policy decisions must not be confused with individual flow entries.

For the MVP, Ryu enforces the selected application-class policy using individual flow rules. Capacity is checked against the aggregate estimated demand of each application class; per-flow load estimates contribute to that aggregate and to migration handling.

## 11.3 Prediction Flapping Prevention

Frequent changes between safe and unsafe predictions must not cause continuous path migration.

Use:

1. Hysteresis.
2. Minimum dwell time.
3. Switching penalty.
4. Emergency override for severe SLA violations and link failures.

These mechanisms must be evaluated experimentally.

# 12. Ryu Controller Architecture

Ryu handles:

- OpenFlow event handling.
- Packet-In events.
- New flow discovery.
- Application classification.
- Flow Registry.
- Topology and switch/port event handling (including link failure).
- OpenFlow rule installation and selective updates of existing flows.
- Enforcement of policies received from the Telemetry / Decision Engine.
- Collection of relevant network statistics.

It must not handle:

- Model training.
- Large dataset processing.
- Ownership of the ML model or the final optimization algorithm.
- Blocking ML inference or optimization.
- Experimental analysis.

## 12.1 Telemetry / Decision Engine

A component separate from Ryu, responsible for:

- Telemetry processing and feature preparation.
- ML inference.
- Optimization.
- Selection of application-class underlay policies.
- Communication of selected policies to Ryu.

Communication with Ryu must be non-blocking for Ryu (asynchronous messaging or a worker queue, with timeout and fallback behavior).

Keep this lightweight: modules or a small number of processes, not an unnecessarily distributed system.

## 12.2 Flow Registry

Maintain information such as:

- Flow 5-tuple.
- Application class.
- Current underlay.
- Current path.
- OpenFlow cookie.
- Estimated traffic load.
- Creation timestamp.
- Last update timestamp.
- Flow status.

The Flow Registry enables selective management of existing flows.

# 13. Existing Flow Migration

A major requirement is the ability to migrate existing flows when the selected policy changes.

The system must not solve path updates by flushing the entire Flow Table.

Use a Make-Before-Break approach where feasible:

1. Install the new path's downstream forwarding rules.
2. Confirm the new path is ready.
3. Update the ingress forwarding rule.
4. Allow a short drain or grace period.
5. Remove obsolete rules selectively using cookies.

Evaluate:

- Packet loss during migration.
- Packet reordering.
- Migration latency.
- Flow interruption.
- Controller overhead.

Do not assume migration is lossless. Measure it.

# 14. Baseline Algorithms

The three primary end-to-end comparison methods are:

1. Strong Rule-Based SD-WAN with hysteresis and switching protections.
2. The same optimizer without ML predictions.
3. The proposed ML-assisted optimizer.

The optimizer without ML is especially important because it isolates the contribution of machine learning.

Persistence prediction (predicting that the current state continues over the horizon) is an additional baseline for the ML prediction task.

Shortest Path and QoS-Based routing may be used as optional supplementary comparisons. They are not mandatory MVP implementations.

# 15. Experimental Scenarios

The evaluation should include:

- Normal operation.
- MPLS-like congestion.
- Internet-like degradation.
- LTE-like degradation.
- Simultaneous degradation.
- Traffic burst.
- Link failure.
- Link recovery.
- Mixed application load.

Evaluate behavior during both degradation and recovery.

# 16. Evaluation Metrics

## 16.1 ML Metrics

- Precision.
- Recall.
- F1-score.
- PR-AUC.
- Confusion matrix.
- Inference latency.
- Model size.

## 16.2 Network Metrics

- End-to-end latency.
- Jitter.
- Packet loss.
- Throughput.
- SLA satisfaction ratio.
- Total path cost.
- Link utilization.
- Utilization imbalance.
- Number of path switches.
- Migration packet loss.
- Migration duration.
- Controller overhead.
- Decision latency.

The primary success criterion is improved end-to-end network performance, not merely high ML classification accuracy.

# 17. Ablation Studies

Evaluate the effect of individual components:

- ML-assisted optimizer versus optimizer without ML.
- Reactive-only routing versus reactive plus proactive updates.
- Migration with versus without Make-Before-Break.
- Hysteresis enabled versus disabled.
- Switching penalty enabled versus disabled.
- Different ML algorithms.

# 18. Proposed Software Structure

The following structure is a starting proposal, not an instruction to create these files immediately.

```text
Hybrid-Traffic-Engineering/
│
├── CLAUDE.md
├── PROJECT_OVERVIEW.md
│
├── phase0/            # Phase 0 feasibility code only (exists); not production
│
├── topology/
│   └── topology.py
│
├── controller/
│   ├── controller.py
│   ├── flow_registry.py
│   ├── topology_manager.py
│   ├── monitoring.py
│   ├── path_manager.py
│   └── policy_manager.py
│
├── ai/                # Telemetry / Decision Engine
│   ├── model_service.py
│   ├── optimizer.py
│   ├── feature_schema.py
│   └── train_model.py
│
├── traffic/
│   ├── traffic_generator.py
│   ├── traffic_replay.py
│   └── probe_generator.py
│
├── dataset/
│   ├── raw/
│   ├── processed/
│   └── feature_schema.json
│
├── experiments/
│   ├── congestion.py
│   ├── link_failure.py
│   ├── traffic_burst.py
│   └── evaluation.py
│
└── results/
    ├── metrics/
    ├── figures/
    └── logs/
```

Keep the number of independent processes small.

The conceptual main components are:

1. Mininet/OVS environment.
2. Ryu controller.
3. Telemetry / Decision Engine (telemetry processing, ML inference, optimization), separate from Ryu.
4. Experiment runner and traffic generation.

Other components should normally be modules rather than independent services.

# 19. Implementation Roadmap

## Phase 0: Environment Validation and Initial Implementation (complete 2026-11-14; see Section 20)

- Initial Ryu application (OpenFlow 1.3, basic L2 forwarding).
- Initial Mininet topology (two hosts, two switches).
- Ryu–OVS connectivity validation.
- OpenFlow 1.3 validation.
- Basic SDN forwarding.
- Subsequent small feasibility tests for traffic impairment (`tc`) and path migration.

Phase 0 code is kept in `phase0/`, separate from future production modules. The final three-underlay topology is not implemented in Phase 0.

## Phase 1: Research and Mathematical Design

> Status 2026-11-14: topology design approved (`PHASE1_TOPOLOGY_DESIGN.md` rev. 3). SLA literature review authorized, starting from ITU-T G.114, Y.1541 Class 0, 3GPP QCI 1 and RFC 3550. Project SLA thresholds are still open.

- Literature review.
- Research gap identification.
- Define SLA requirements.
- Define objective function.
- Define dataset schema.
- Define experiment methodology.

## Phase 2: Network Topology

> Status 2026-11-14: implementation of the approved topology authorized (the user calls this "Phase 1 implementation"). Validation of shaping, queue filling, delay and congestion behaviour follows after review (the user's "Phase 2").

- Build Mininet topology.
- Configure three underlay paths.
- Connect Ryu.
- Verify forwarding.
- Verify path separation.

No ML integration at this stage.

## Phase 3: Traffic and Telemetry

> Status 2026-11-15: telemetry subsystem implemented and validated (`TELEMETRY_DESIGN.md`, `TELEMETRY_VALIDATION_REPORT.md`). Application traffic generators for VoIP-like/Bulk scenarios are not yet built.

- Generate the two application traffic classes (VoIP-like, Bulk Data Transfer).
- Implement probes.
- Collect OVS statistics.
- Measure RTT, jitter, and packet loss.
- Validate telemetry.

## Phase 4: Dataset Generation

> Status 2026-11-15 (user's "Phase 3"): design in `DATASET_DESIGN.md` / `DATASET_SCHEMA.md` (PROPOSED); pipeline `dataset/` implemented and unit-tested on synthetic data; storage protection in `STORAGE_MONITOR.md`. Traffic generators and the experiment runner are not yet implemented; generation awaits approval.

> Pilot 2026-11-15: traffic generators (`traffic/`), experiment runner (`dataset/runner.py`), run validation and the 12-run pilot implemented and executed (`TRAFFIC_AND_RUNNER.md`, `PILOT_QUALITY_REPORT.md`). 12/12 runs validated; 3,960 samples; 63 Bulk violations; 0 VoIP violations because the pilot impairments stay below the PROVISIONAL VoIP thresholds. Main-dataset generation is not approved.

- Implement controlled scenarios.
- Generate iperf3 traffic.
- Replay PCAP traffic.
- Build feature extraction pipeline.
- Generate future-window SLA labels.
- Validate dataset quality and leakage controls.

## Phase 5: ML Development

- Compare candidate models.
- Train and evaluate models.
- Test generalization.
- Measure inference latency.
- Select the best model based on evidence.

## Phase 6: Optimization and Integration

- Implement objective function.
- Implement capacity constraints.
- Build the Telemetry / Decision Engine (ML inference + optimizer).
- Connect the Decision Engine to Ryu (non-blocking).
- Implement application-class path policies.
- Implement existing flow migration.
- Implement stability mechanisms.

## Phase 7: Performance Evaluation

- Implement baselines (Section 14).
- Run congestion and failure scenarios.
- Test mixed application traffic.
- Evaluate path stability.
- Evaluate migration.
- Perform ablation studies.

## Phase 8: Research Paper

- Methodology.
- Related work.
- Experimental setup.
- Results.
- Discussion.
- Limitations.
- Conclusion.

# 20. Current Project Status

Status: **Phase 0 complete (2026-11-14). Phase 1 topology implemented and validated (50/50, 2026-11-14). Phase 2: the original placement P0 failed deep-buffer and overload validation (root cause identified). P2 approved 2026-11-15 and **validated**: Phase 1 55/55, Phase 2 run 20261115_092244 all properties PASS (`PHASE2_SHAPING_VALIDATION.md` Part B). Telemetry stage implemented and validated 2026-11-15 (49/49). Policy resynchronization (32/32) and telemetry rotation/compression (335 → ~18 MB/h) implemented and validated 2026-11-15. Phase 3 dataset design PROPOSED and pipeline prepared (tested on synthetic data); storage protection implemented. 12-run dataset pilot EXECUTED 2026-11-15 (12/12 validated, 3,960 samples, 1.6% violations, 0 VoIP violations); awaiting review.**

Verified (by actual command output):

| Test | Result | Limitation |
|---|---|---|
| `sudo /usr/local/bin/mn --test pingall` | 2 hosts, 1 switch, 0% packet loss, 2/2 received | Used Mininet's default controller; output showed `Stopping 0 controllers`. Did **not** validate Ryu integration. |
| Phase 0 run 1 (2026-11-13): Ryu `phase0/l2_learning_app.py` + `phase0/two_switch_topo.py` | Both switches (dpid 1, 2) connected to Ryu; OpenFlow version 0x04 (1.3) negotiated; MAC learning and unicast Flow-Mods logged on both switches; `pingall` 0% dropped (2/2) with `failMode=secure`; Mininet stopped 1 controller, 3 links, 2 switches, 2 hosts and Ryu logged port deletions and both disconnects | — |
| Phase 0 run 3 (2026-11-14): same setup | `ovs-vsctl get bridge s1 protocols` = `[OpenFlow13]`; `dump-flows` on s1 and s2 shows the cookie `0xa` table-miss rule (priority 0 → CONTROLLER) and two learned priority-10 rules (`in_port`, `dl_src`, `dl_dst`, `idle_timeout=60`); after `exit`, `ovs-vsctl show` lists no bridges and no `s1-*`/`s2-*` interfaces remain | Ryu log: `phase0/logs/ryu_phase0.log` (contains a stray line `sudo show` typed into the Ryu terminal) |
| Phase 0 tc/netem impairment test (2026-11-14, `phase0/tc_impairment_test.py`) | 7/7 cases PASS. Added RTT (median): one-way 50 ms → +50.63 ms; bidirectional 50+50 ms → +100.93 ms; asymmetric 40+10 ms → +51.13 ms. Loss: one-way 10% → 9.7%; bidirectional 10%+10% → 20.4% (expected 19%, 99% interval 15.8–22.2%); combined 5% → 4.4%. Every lost ping matched a netem drop; CPU idle ≥ 96.8%, steal 0%; pings forwarded by learned rules. Recovery equals baseline (median 0.056 vs 0.067 ms, 0% loss); qdiscs restored to `noqueue`; no leftover bridges/interfaces | One unexplained 500 ms RTT outlier in `delay_oneway` (p95 51.6 ms); ping prints RTT at 0.1 ms resolution above 10 ms and 1 ms above 100 ms. Report: `phase0/logs/tc_impairment_20261114_012443.md` |
| Phase 0 two-path migration, run 1 (2026-11-14 01:44, `phase0/migration_test.py`) | 58/60 checks PASS. Make-before-break (MBB) moves: 0 loss in both scenarios; break-before-make (BBM) control with 100 ms gap: 52 and 56 packets lost | 2 FAIL in scenario `path1_slower_10ms`: first ping h1→h2 after setup lost 1/3 (not reproduced in run 2); unrelated flow F2 had 3 reordered packets outside the analysis windows. Report: `phase0/logs/migration_20261114_014400.md` |
| Phase 0 two-path migration, run 2 (2026-11-14 01:46, 1 s settle after setup + diagnostics) | Scenario `equal_paths` PASS. Scenario `path1_slower_10ms`: all checks PASS except F2 whole-run reordering (1 packet, depth 1). Details below | Report: `phase0/logs/migration_20261114_014617.md` |
| Phase 1 topology validation, run 1 (2026-11-14 23:04, `topology/validate_topology.py`) | 42/50 PASS: topology 8/8/17, all switches connected, tc profile exactly as approved, all 6 class/underlay combinations reachable with base RTTs, independent impairment, A→B shaping 95.6% of rate, cross-traffic isolated, no IPv6 at Ryu | 8 FAIL, all test-harness faults: OVS rule-counter lag (≤ ~1 s) in back-to-back measurements (4); reverse iperf3 runs sent no data because of server port reuse (3); `mininet:c0` shell alive at check (1). Report `results/phase1/topology_validation_20261114_230442.md` |
| Phase 1 topology validation, run 2 (23:17, harness fixes: 1.5 s counter settle, fresh iperf3 port per run) | 49/50 PASS. Isolation exact (80 / 40 transit packets on the chosen underlay, 0 elsewhere). B→A shaping 95.4–95.6% of rate. | T9: `mininet:c0` shell outlives `net.stop()`. Root cause: in Mininet 2.3.0.dev6 `RemoteController.stop()` is a no-op. Fixed by `stop_net()` terminating controller shells. |
| Phase 1 topology validation, run 3 (23:24) | **50/50 PASS.** TCP goodput A→B / B→A: MPLS-like 9.562 / 9.569, Internet-like 19.121 / 19.12, LTE-like 9.558 / 4.779 Mbit/s (95.6–95.7% of the configured rate, 0 retransmits, CPU idle ≥ 97.4%, steal 0%). No leftover bridges, interfaces or processes. | Queues never filled during TCP tests (0 drops); 25 Mbit/s UDP cross-traffic reached only ~19.5 Mbit/s with 0% loss. Investigated in Phase 2. Report `results/phase1/topology_validation_20261114_232435.md` |
| Phase 2, P0/P1 (2026-11-14 23:32, `results/phase2/raw_20261114_233211.jsonl`) | P0: bandwidth, HTB limits, 25 kB buffer, isolation, recovery PASS | P0 FAIL: 250/125 kB buffers never fill (socket back-pressure). P1 diagnostic confirmed the cause. P0 rejected. |
| Phase 1 validation under P2 (2026-11-15 00:24) | **55/55 PASS**, including the new checks: probes traverse each stage-1 bottleneck in both directions; cross and site traffic share `uIa-eth2` (sent+dropped 15,703 ≥ 15,642 cross + 60 probes; 3,311 overload drops) | `results/phase1/topology_validation_20261115_002454.md` |
| Phase 2 under P2 (2026-11-15 09:22, `results/phase2/raw_20261115_092244.jsonl`, 57 cases) | **All PASS.** Buffers fill ≥ 98.5% (Internet-like 99.4–99.9%, LTE-like 99.6/99.9%) with queueing delay within 2% of buffer × 8 / rate. Capacity sharing is quantitative (bottleneck 19.7–20.06 Mbit/s; bulk + cross ≤ bottleneck; bulk gets 20 − cross within 0.3). Overload: TCP starved by unresponsive UDP, sustained drops. Isolation and recovery PASS. | Single-trial cases INCONCLUSIVE for variability; iperf3 goodput unreliable with deep queues (use counters); CPU idle down to 56.5%. An interrupted run (`raw_20261115_002741.jsonl`) is kept and not used. |
| Telemetry validation (2026-11-15, `results/telemetry/20261115_105722/`) | **49/49 PASS**. Flow/port counter rates within 0.00–0.08% of kernel counters; probe RTT step and directional loss correctly measured (10% forward loss → 11.4% fwd, 0 rev); missing data never zero-filled; reset, expiry, disconnect, pause and restart handled with contiguous sequences; tier separation enforced. Overhead: components ≤ 3% CPU each, VM +0.5–2.7 pp, goodput unaffected (9.243 vs 9.251 Mbit/s). | Probe availability lag ~2–3 s; storage ~335 MB/h; jitter accuracy under impairment not yet validated; Ryu policy resync gap found (not fixed). Earlier run `20261115_102113` (46/48, test-method error) kept. |
| Policy resynchronization (2026-11-15, `results/resync/20261115_115204/`) | **32/32 PASS.** Desired policy persisted; applied state set only after barrier + read-back; reconcile on connect installs only missing rules and strict-deletes only stale class rules. Edge outage: forwarding continued (140/140); empty-table reconnect restored 13 rules to the LATEST desired policy; topology restart and Ryu restart both reconcile with no reinstalls; idempotent re-apply installs 0. | Policy changes refused while an edge is disconnected; +15 ms per policy change for the read-back; a lost policy file means convergence to no policy. `POLICY_RESYNC_REPORT.md` |
| Telemetry rotation/compression (2026-11-15, `results/rotation/20261115_120005/`) | **14/15** (all rotation/compression properties PASS): 21 rotations, 21/21 verified byte-identical gzip; kill mid-compression recovered; exact per-segment counts; read path exactly-once; storage 335 → ~18 MB/h (ratio 18.2–18.7) at 0.2–0.5% of one core. | The 1 FAIL is the collector's first startup cycle (592 ms, Ryu backlog), not rotation (≤ 55 ms near rotations). Storage at-least-once after hard kill (dedupe on read). Run 1 (11/13) exposed this and is kept. `TELEMETRY_COMPRESSION_REPORT.md` |
| Regression after both tasks (2026-11-15) | Topology 55/55 (`topology_validation_20261115_120301`); telemetry 49/49 (`results/telemetry/20261115_120548/`); unit tests 29/29 | Telemetry T7 now expects 0 counter resets on reconnect (reconcile does not re-add rules) |
| Dataset pipeline + storage protection (2026-11-15, unit tests) | 57/57 unit tests PASS (telemetry 18, rotation 11, dataset 16, storage 12): plain/.gz reading, rid dedupe, `t_meas`/`t_avail` preserved, ground-truth and forbidden-feature rejection, future-data rejection, missing ≠ 0, VoIP/Bulk labels, run-level split separation; storage WARNING/CRITICAL, start refusal, safe stop with closed files, no deletion/movement | Synthetic data only; root regression run by the user 2026-11-15 (`results/regression/20261115_131340`): topology 55/55, telemetry 49/49, resync 32/32, rotation 15/15; SLA thresholds PROVISIONAL |
| Dataset pilot (2026-11-15) | Unit tests 78/78 (adds traffic 7, runner 14); runner integration on the real topology 42/42; regression 55/49/32/15; pilot 12/12 runs validated on attempt 1 (20–21 run checks each); dataset 3,960 samples, 0 rejects, 0 duplicates | 1.6% violations, all Bulk; 0 VoIP violations (impairments below PROVISIONAL thresholds); one seed, so no split; ~5.1 MB per run |

Ryu–OVS basic forwarding validation is complete.

Two-path migration results (run 2, 500 pkt/s sequence-numbered UDP; F1 = migrated flow h1→h2, F2 = unrelated flow h3→h4 on path 1 throughout):

| Scenario | Event | F1 lost | F1 reordered (max depth) | F1 max arrival gap | F2 lost | Barriers (egress / switchover / delete) |
|---|---|---:|---|---:|---:|---|
| equal paths | MBB p1→p2 | 0 | 0 | 5.02 ms | 0 | 1.26 / 1.19 / 0.98 ms |
| equal paths | MBB p2→p1 | 0 | 0 | 5.25 ms | 0 | 1.05 / 0.68 / 0.84 ms |
| equal paths | BBM p1→p2, 100 ms gap (control) | 52 | 0 | 105.64 ms | 0 | – / 0.77 / 1.90 ms |
| path 1 +10 ms each way | MBB p1→p2 (to faster path) | 0 | 5 (5) | 5.30 ms | 0 | 0.63 / 0.28 / 1.88 ms |
| path 1 +10 ms each way | MBB p2→p1 (to slower path) | 0 | 0 | 12.13 ms | 0 | 0.61 / 0.53 / 0.93 ms |
| path 1 +10 ms each way | BBM p1→p2, 100 ms gap (control) | 57 | 0 | 106.52 ms | 0 | – / 1.16 / 0.86 ms |

Quiet reference windows (no migration): F1 max arrival gap 4.89 ms and 6.02 ms. The sender's own timing jitter sets this noise floor.

Interpretation (verified by the measurements above):

- MBB migration: no loss, and no interruption measurable above the ~5–6 ms sender-jitter noise floor. Total Ryu operation time ~505 ms, dominated by the 500 ms grace period; each barrier round-trip was under 2 ms.
- The measurement detects real disruption. The BBM control lost 52/57 packets (expected ~50 for a 100 ms gap at 500 pkt/s) with a ~104 ms interruption.
- Reordering is measured correctly. Moving to a path that is 10 ms shorter reordered 5 packets at depth 5 (= 10 ms × 500 pkt/s). Moving to the slower path produced a ~10 ms arrival gap with no loss.
- Path usage is verified from interface counters. After each move, `s1-eth3` (path 2) carried F1's ~500 pkt/s and `s1-eth2` (path 1) carried only F2, and vice versa. The active cookie's rule counters grew with the stream.
- Selective cleanup works. After cleanup, only the 2 table-miss rules (cookie `0xB000`) remain, with durations of ~39.5 s, so they were never reinstalled and the table was never flushed. No OpenFlow errors. Bridges, interfaces, temp files and processes are gone after stop.

Open anomalies (not resolved):

- **F2 reordering:** the unrelated flow F2 had 1 packet reordered (depth 1) in run 2, and 3 in run 1, only in the scenario where path 1 is slowed by 10 ms. F2's OpenFlow rules were never touched (same 4 rules, durations monotonic) and it lost no packets. In run 2 the event occurred 11.547 s into the stream, about 0.45 s after the BBM rule change on the same switches. Hypothesis, not proven: OVS kernel-datapath megaflow revalidation, triggered by F1's rule changes on the shared bridge, sent some F2 packets briefly through the userspace slow path. The default revalidation interval is up to 500 ms.
- **First-ping loss:** in run 1, the first ping after scenario setup was lost once. It was not reproduced in run 2 after adding a 1 s settle. Barrier acknowledgement does not guarantee the kernel datapath flow cache is already consistent.

Idle (non-application) traffic, identified from a 20 s capture in the impairment test:

- ICMPv6 Router Solicitations from every IPv6-enabled veth: hosts `h1-eth0`, `h2-eth0` and the root-namespace switch ports (`accept_ra=1`). This is standard kernel behaviour, sent in a short burst after link-up.
- mDNS (UDP 5353, `ff02::fb`) from the root-namespace switch ports only, originating from the VM's `avahi-daemon` (hostname announcements for `yeezy.local` and `_ipp`/`_ipps` printer queries). Continues periodically at a low rate.
- Rate during the tests: 0–3 non-ping packets per 10 s per direction.

Decision: nothing is disabled or filtered now. This traffic is not application traffic. It must be excluded from per-application telemetry; flow-based (5-tuple) application metrics exclude it naturally. It does appear in OVS port counters and as table-miss Packet-Ins, so port-level utilization must either account for it or suppress it at the source. Suppressing it at the source (e.g., per-interface `disable_ipv6` on Mininet-created interfaces only, or an avahi interface deny list) is a later decision requiring approval.

Phase 0 code (`phase0/`): two-switch topology and L2 learning Ryu app; tc/netem impairment test; two-path topology, path migration Ryu app (cookies, barriers, MBB/BBM, localhost REST), UDP sequence stream tool and migration test.

Known limitations and remaining technical risks after Phase 0:

- Interruption resolution is limited by the Python sender's timing jitter (~5–6 ms gaps at 500 pkt/s). A more precise generator is needed for fine-grained jitter SLAs.
- OpenFlow barrier acknowledgement ≠ kernel datapath consistency (megaflow revalidation lag). MBB's grace period covers it for the migrated flow. Small side effects on other flows (reordering) may occur and must be measured in Phase 7.
- Path identity in Phase 0 is by switch port; there is no label-based tunnelling.
- Unexplained single 500 ms RTT outlier in the impairment test (`delay_oneway`).
- Phase 0 used one migrated flow at 500 pkt/s. Behaviour with many concurrent flows, TCP Bulk traffic and higher rates is untested.
- Root commands need the sudo password typed by the user. Automated root execution from the assistant is restricted by the environment.

The following decisions are currently established:

| Decision | Selected Approach |
|---|---|
| Topology | One shared topology |
| Underlays | MPLS-like, Internet-like, LTE-like |
| Traffic classes (MVP) | VoIP-like, Bulk Data Transfer (Video-like removed from scope) |
| Traffic validation | iperf3 + PCAP replay |
| Decision granularity | Application-class level |
| Enforcement granularity | Individual flow rules |
| Capacity constraint | Aggregate estimated demand per application class |
| Controller / decision split | Ryu enforces; Telemetry / Decision Engine runs ML inference and optimization |
| Initial delay metric | RTT |
| Initial prediction horizon | 5 seconds (configurable) |
| Primary baselines | Strong rule-based SD-WAN; optimizer without ML; ML-assisted optimizer |
| Topology (approved 2026-11-14) | Flat L2, static ARP, explicit per-path rules, no flooding; sA/sB edges; 2 transit switches per underlay; 8 switches, 8 hosts, 17 links (`PHASE1_TOPOLOGY_DESIGN.md`) |
| Underlay shaping (initial, approved) | Per direction: MPLS-like 10/10 Mbit/s, 25 kB; Internet-like 20/20 Mbit/s, 250 kB, shared with cross-traffic; LTE-like 10/5 Mbit/s nominal (trace 3–15 / 1.5–7.5), 250/125 kB; base RTT 20/40/60 ms |
| Stage placement (D13, approved 2026-11-15 subject to validation) | **P2:** netem on edge→transit egress (`sA/sB-eth1X`) before the HTB+bfifo bottleneck (`uXa/uXb-eth2`), plus a 1 ms release netem on the cross hosts. P0 (bottleneck before netem) rejected: socket back-pressure prevented deep-buffer filling. P1 diagnostic only. See `PHASE1_TOPOLOGY_DESIGN.md` §5.2. |
| Jitter / reordering | Queueing-based (Internet-like), netem slot (LTE-like); no default random jitter; reordering only in labelled scenarios |
| IPv6 / mDNS noise | IPv6 configuration unchanged; explicit counted OVS drop rules; never sent to Ryu |
| ML feature boundary | Edge-observable (E) and probe (P) only; internal ground truth (G) never; passive application performance excluded initially |
| Existing flow migration | Required |
| Migration strategy | Make-Before-Break where feasible |
| Initial telemetry interval | Approximately 1 second |
| ML target | Binary SLA violation |
| Model selection | Experimental comparison |
| Optimization | Multi-objective, capacity-constrained |
| Flow table management | Selective updates; no periodic full flush |

# 21. Important Open Research Decisions

These details must be finalized during the relevant roadmap phases:

- Exact SLA thresholds for each application class.
- Exact future evaluation window for SLA labels (initial horizon is 5 seconds; to be compared experimentally).
- Final telemetry feature schema.
- Traffic generation parameters.
- Model comparison methodology.
- Dataset size and scenario distribution.
- Objective function weights.
- Hysteresis thresholds.
- Minimum dwell time.
- Migration grace period.
- Final topology and addressing scheme.

Do not invent final values before the relevant design and experiments.

# 22. Development Environment

Host laptop:

- Intel Core i7-10750H.
- 6 physical cores / 12 logical processors.
- Approximately 16 GB RAM.

Ubuntu VM (all implementation and experiments run here, accessed via SSH):

- Ubuntu Server 20.04.6 LTS.
- 4 vCPUs.
- Approximately 7.7 GB RAM.
- Approximately 2.6 GB free disk space at the latest check. Keep experiments and generated files small.

Installed software on the VM:

| Component | Version / Path |
|---|---|
| Python | 3.8.10 |
| Ryu | 4.34 (`~/.local/bin/ryu-manager`) |
| eventlet | 0.31.1 |
| Open vSwitch | 2.13.8 |
| Mininet (preferred) | 2.3.0.dev6, `/usr/local/bin/mn` (Python 3) |

`/usr/bin/mn` is an older Mininet 2.2.2 on Python 2. It must not be used and must not be removed.

These versions must not be changed without explicit approval.

---

**Core research principle:**

The ML model predicts the risk of SLA violation for each application class and candidate underlay. The optimization engine selects a suitable path based on predicted risk, cost, capacity, and switching penalties. The Ryu controller enforces that decision through selective flow-level forwarding updates while maintaining network stability.
