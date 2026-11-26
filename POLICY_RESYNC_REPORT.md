# Policy Resynchronization Report (Task 1)

Date: 2026-11-15. Code: `controller/sdwan_controller.py`. Test: `validation/resync_validation.py`.

**Result: 32/32 checks PASS** (run `results/resync/20261115_115204/`). Regression afterwards: topology 55/55, telemetry 49/49.

## 1. Problem

Ryu kept its in-memory policy after a switch disconnect or a topology restart and reported it as active, even when the switch no longer held the class-policy rules. Re-requesting the same policy was a no-op. Observed in telemetry run `20261115_102113`: sB came back with an empty table and VoIP/Bulk forwarding stopped.

## 2. Design

| Concept | Implementation |
|---|---|
| **Desired policy** (intent) | `policy` + per-class priority generation `gen`. Persisted atomically (tmp + fsync + rename) to `SDWAN_POLICY_FILE`, default `controller/state/policy_state.json`. Loaded at Ryu start. Updated *before* applying a change. |
| **Applied policy** (fact) | `applied[switch] = {class: underlay}`. Set **only** after barrier confirmation **and** a read-back of the switch's flow table showing exactly the expected rules. Cleared when the switch disconnects: controller memory never counts as proof. |
| **Reconciliation** | On every switch connection (MAIN state), from a background greenthread serialized with policy operations: |
| | 1. dump all `0x5D`-cookie rules (flow-stats request filtered by `cookie_mask`); |
| | 2. compute the expected set: base rules, plus class rules of the desired policy on edge switches; |
| | 3. **install only missing rules** (egress/base before ingress); |
| | 4. **delete only stale class rules** (wrong underlay or old generation) with `DELETE_STRICT` on exact cookie + match + priority; |
| | 5. barrier; |
| | 6. read back and compare; on success set applied, otherwise retry up to 3 times. |
| | Base and unrelated rules are never deleted, and the table is never flushed. Rule identity is `(cookie, priority, match)`, and output ports are compared too. |
| **Idempotency** | Re-applying the current policy (or `POST /sdwan/reconcile`) runs reconciliation. With nothing missing it installs and deletes nothing. `OFPFC_ADD` of an identical rule is never issued for rules already present, so counters are preserved. |
| **No blind re-install** | Base rules are no longer re-added in the switch-features handler. That previously reset every base-rule counter on reconnect. |
| **Make-before-break** | Unchanged. After the existing egress → ingress → grace → delete sequence, a read-back reconcile confirms the applied state (+~15 ms). |
| **Disconnected edge** | Policy changes are **refused** (HTTP 400, desired unchanged) while an edge switch is disconnected, because make-before-break spans both edges. Reconnection then applies the latest desired policy. |
| **Datapath identity** | The reconcile task is bound to the specific datapath object. A newer connection of the same DPID supersedes it. A disconnect clears the applied state of that switch name. |
| **Telemetry** | `/sdwan/state` adds `desired`, `applied`, `policy_consistent`, `reconcile` counters and `policy_file`. The collector emits `applied_underlay_sA/sB`, `policy_applied`, `policy_consistent` and `reconcile_*_total` (tier C). `reconcile_result` events (installed, removed, verified, duration) are recorded. |

## 3. Validation (run `20261115_115204`)

| Requirement / test | Status | Evidence |
|---|---|---|
| Fresh controller: base rules reconciled on first connect | PASS | 9 / 9 / 5 / 5 / 7 / 7 / 5 / 5 rules on sA, sB, uMa, uMb, uIa, uIb, uLa, uLb |
| Policy applied only after barrier + read-back; desired persisted | PASS | `applied=True` for voip→M and bulk→I; file `{"desired": {"voip": "M", "bulk": "I"}, ...}` |
| Make-before-break intact | PASS | voip M→L→M under 20 pkt/s ping: 60/60 received; 520 / 518 ms per move (previously ~505 ms; +15 ms read-back) |
| Reapply / repeated reconcile is idempotent (R3) | PASS | 1 re-apply + 3 full reconciles: installed 0, removed 0; 4 class rules per edge; 0 rules reinstalled (all durations kept growing) |
| No duplicate rules | PASS | Unique `(cookie, match)` on all switches in R3, R1, R2, R4, R5 |
| Edge switch loses its controller connection, topology running (R1) | PASS | sB pointed at an unreachable controller for ~3.5 s |
| Forwarding continues during the outage | PASS | VoIP 140/140, Bulk 140/140 pings |
| Applied state not trusted while disconnected | PASS | `applied` without sB; `policy_consistent=false`; policy change refused (HTTP 400) |
| Reconnect with rules intact → nothing reinstalled | PASS | reconcile: verified, installed 0, removed 0, 13 → 13 rules |
| Unrelated flows unaffected (R1/R6) | PASS | 0 rules on any switch reinstalled or removed |
| Reconnect with an **empty** flow table (R2) | PASS | OVS flushes when the last controller is removed (precondition: 0 rules). Reconcile installed 13 (9 base + 4 class) in 6.6 ms, verified |
| Restored policy = **latest** desired | PASS | voip changed M→I before the flush; restored class rules are all Internet-like; VoIP RTT 41.5 ms (Internet-like base 40) |
| Other switches untouched during R2 | PASS | 0 changes |
| Whole Mininet topology restarted (R4) | PASS | Policy restored without any request; 4 class rules per edge; VoIP and Bulk 20/20 via Internet-like (RTT 41.6 / 41.4 ms) |
| Ryu restarted (R5) | PASS | Desired reloaded from file (`policy_file=loaded`); all 8 switches reconciled with installed 0, removed 0; ping 200/200 during the restart; 0 rules reinstalled (counters preserved) |
| Telemetry reports actual policy state (R7) | PASS | During the outage `applied_underlay_sB=null`, `policy_applied=false`; after reconcile `policy_applied=true`; 62 `reconcile_result` events, including after the Ryu restart; collector detected the Ryu restart (`ryu_restart` record) |
| Cleanup | PASS | No bridges or processes |

**Reconciliation cost:**
- **No-op reconcile:** median 3.8 ms, max 8.4 ms per switch.
- **Full install:** 5–13 rules in 4–148 ms; the longest occur when all 8 switches reconcile at once after a topology start.
- **Failures:** 0 failed reconciliations.

**Regression with the reconciling controller:**
- Topology validation: 55/55 (`results/phase1/topology_validation_20261115_120301.md`).
- Telemetry validation: 49/49 (`results/telemetry/20261115_120548/`).
- Telemetry T7 now expects **0 counter resets** and a verified no-op reconcile on reconnect (the old controller expected ≥ 1 reset). Observed: 0 resets, reconcile (ok, 0 installed, 0 removed).

## 4. Limitations

1. **Policy changes are refused while an edge switch is disconnected.** This is a deliberate safety choice, documented here. A future Decision Engine must handle HTTP 400 and retry.
2. **Losing the desired-policy file changes the outcome.** If the file is deleted or another path is used, Ryu starts with an empty desired policy and **removes** stale class rules it finds (convergence to "no policy"). Validation runs therefore use a fresh `SDWAN_POLICY_FILE` per run.
3. **Short gap after an empty-table reconnect.** Rules arrive about 0.2 s plus the reconcile time after the switch connects; in secure mode packets are dropped until then. This only happens when the switch really lost its table.
4. **Read-back verification adds ~15 ms to each policy change.**

## 5. Data

- `results/resync/20261115_115204/`: `resync_report.{md,json}`, Ryu logs per instance, `policy_state.json`, and collector raw/normalized telemetry.
- `results/resync/examples_reconcile_events.jsonl`: one full-restore and one no-op `reconcile_result` event.

## Test-harness fix (2026-11-16): R7 "policy applied again after reconcile"

Regression run `results/resync/20261116_154341` failed this check (31/32). This was a harness timing race, not a controller fault:

- The check's window ended at `R2_flush`, but the test itself posts a policy change (VoIP M→I) just before that mark.
- The last controller sample in the window (t = …248.147) fell inside that make-before-break migration and correctly showed `applied = None / False`.
- The samples between reconnect and that change (…245–247 s) all show the policy applied on both edges (`M, M, True`).

Fix in `validation/resync_validation.py`:
- New mark `R2_policy` immediately before the R2 policy change.
- The R7 window is now `[R1_reconnect + 0.5 s, R2_policy)`.
- The old start (`+ 3 s`) left no sample, because the R1 checks finish about 4 s after reconnect.

Re-evaluating the stored telemetry of all four resync runs with the corrected window: all PASS (last sample applied = True). Controller code is unchanged. The fix still has to be confirmed by a new root regression run.

## Test-harness fix 2 (2026-11-16): R5 "all 8 switches reconciled"

Regression run `results/resync/20261116_180121` failed this check (31/32, "5 verified switches"). This was a harness timing race, not a controller fault:

- After the Ryu restart, the raw Ryu events show all 8 switches reconciled `ok` with 0 installed and 0 removed, between +1.249 s and +1.272 s.
- The check read the event list as soon as the edge switches were consistent (sA finished at +1.262 s). At that moment uIa, uIb and uMb were a few ms from finishing.
- Earlier runs passed only because the switch connect order happened to let the edges finish last.

Fix: the check now waits (up to 10 s) until reconcile results for all 8 switches are present, then evaluates them.

The other checks were reviewed for the same pattern:
- R0 already waits for all 8 switches.
- R1, R2 and R4 only judge the edge switches whose consistency they wait for.

Controller code is unchanged.
