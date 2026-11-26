# Telemetry validation, run 20261116_153957

Duration 201 s. Records: {'telemetry_records': 9298, 'ground_truth_records': 12112, 'raw_stats': 2886, 'events': 101}.

| Test | Check | Status | Detail |
|---|---|---|---|
| T1 | probe windows M: one per second, valid, RTT ~20 ms, no loss | PASS | 18 windows in 19 s, median RTT 21.43 ms, lost 0 |
| T1 | probe windows I: one per second, valid, RTT ~40 ms, no loss | PASS | 18 windows in 19 s, median RTT 41.22 ms, lost 0 |
| T1 | probe windows L: one per second, valid, RTT ~60 ms, no loss | PASS | 18 windows in 19 s, median RTT 61.24 ms, lost 0 |
| T1 | OF flow stats every interval: sA | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: sB | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uMa | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uMb | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uIa | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uIb | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uLa | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uLb | PASS | 19 samples in 19 s |
| T1 | no missing records during idle | PASS | 0 missing |
| T2 | flow-counter rate vs sysfs ground truth (bulk via M) | PASS | telemetry 5.151 Mbit/s over 4.0 s, sysfs 5.148 Mbit/s, error 0.06% |
| T2 | port-counter rate vs sysfs (sA port 2, bulk via M) | PASS | telemetry 5.147, sysfs 5.148 Mbit/s, error 0.02% |
| T2 | flow-counter rate vs sysfs ground truth (bulk via I) | PASS | telemetry 5.153 Mbit/s over 4.0 s, sysfs 5.149 Mbit/s, error 0.07% |
| T2 | port-counter rate vs sysfs (sA port 2, bulk via I) | PASS | telemetry 5.150, sysfs 5.149 Mbit/s, error 0.02% |
| T2 | flow-counter rate vs sysfs ground truth (bulk via L) | PASS | telemetry 5.156 Mbit/s over 4.0 s, sysfs 5.148 Mbit/s, error 0.15% |
| T2 | port-counter rate vs sysfs (sA port 2, bulk via L) | PASS | telemetry 5.147, sysfs 5.148 Mbit/s, error 0.01% |
| T3 | +30 ms on I A->B: M RTT ~20 ms | PASS | median of 7 windows 21.57 ms |
| T3 | +30 ms on I A->B: I RTT ~70 ms | PASS | median of 7 windows 71.25 ms |
| T3 | +30 ms on I A->B: L RTT ~60 ms | PASS | median of 7 windows 61.29 ms |
| T3 | detection latency (impairment start -> record available) | PASS | 2.72 s (window 1 s + timeout 2 s + collection) |
| T4 | forward loss attributed to forward direction (10% on I A->B) | PASS | lost_fwd 16/220 = 7.3% (99% band 4.8-15.2%) |
| T4 | no loss attributed to reverse direction | PASS | lost_rev 0, unknown 0 |
| T4 | M and L unaffected | PASS | lost 0 |
| T5 | windows without replies are invalid with null RTT (never zero) | PASS | 1 windows with n_rtt=0: [(20, 20, 0, False)] |
| T5 | lost probes attributed to the reverse direction | PASS | see above (sent, lost_rev, lost_fwd, valid) |
| T6 | flow_removed events with final counters for migrated/cleared class rules | PASS | 12 flow_removed events; 12 normalized removed records; final bulk-M packets [21, 21, 21, 21] |
| T6 | expired identities recorded | PASS | 12 expired records |
| T6 | no negative counter deltas anywhere in the run | PASS | 0 negative deltas |
| T7 | disconnect and reconnect events for sB | PASS | ['switch_disconnected', 'switch_connected', 'reconcile_result'] |
| T7 | sB samples marked missing (switch_disconnected / no_stats_reply), not zero | PASS | 5 missing records: ['switch_disconnected', 'switch_disconnected', 'switch_disconnected', 'switch_disconnected', 'switch_disconnected'] |
| T7 | class rules on sB survive a lost controller connection (no expiry) | PASS | 0 sB identities expired |
| T7 | reconnect reconciled without re-installing rules (no counter resets) | PASS | 0 counter_reset records; reconcile [(True, 0, 0)] |
| T7 | forwarding continued during controller disconnect | PASS | {'tx': 120, 'rx': 120} |
| T8/T9 | Ryu stats sequence contiguous, no duplicates (pause + restart) | PASS | seqs 1..2886, duplicates 0, gaps [] |
| T8/T9 | probe windows contiguous across pause/restart (M) | PASS | 172 windows, holes [], missing records 0 |
| T8/T9 | probe windows contiguous across pause/restart (I) | PASS | 172 windows, holes [], missing records 0 |
| T8/T9 | probe windows contiguous across pause/restart (L) | PASS | 172 windows, holes [], missing records 0 |
| T8 | records from the paused period keep measurement timestamps | PASS | 104 records with t_end inside pause; processing lag 0.7-3.7 s |
| T9 | collector restart recorded and resumed from checkpoint | PASS | 2 meta entries, last restart=True |
| T9 | first counter deltas after restart use the persisted state (no first_sample) | PASS | 13 identities, reasons ['None'], gap-flagged 0 |
| ALL | missing records carry no numeric placeholders | PASS | 0 offending |
| ALL | feature file contains no ground-truth tier | PASS | tiers in telemetry.jsonl: ['C', 'E', 'O', 'P'] |
| ALL | ground-truth file contains only tier G | PASS | 12112 records |
| T10 | bulk goodput unaffected by telemetry (loaded: on vs off) | PASS | on 9.256, off 9.275 Mbit/s |
| T10 | Ryu event loop not blocked (policy change & barrier latency, telemetry on vs off) | PASS | policy change ms on [514.236, 513.484, 513.623, 512.517] off [515.41, 512.817, 532.874, 521.849]; switchover barrier ms on [0.394, 0.491, 0.579, 0.483] |
| T10 | overhead measured (VM CPU busy %, component CPU/RSS) | PASS | VM busy on/off idle 1.56/0.42 %, loaded 5.13/5.4 %; components {'on_idle': {'ryu': {'cpu_pct_median': 1.0, 'cpu_pct_max': 2.94, 'rss_mb': 54.1, 'n': 13}, 'collector': {'cpu_pct_median': 1.02, 'cpu_pct_max': 3.91, 'rss_mb': 18.3, 'n': 13}, 'probe_agent': {'cpu_pct_median': 1.0, 'cpu_pct_max': 2.0, 'rss_mb': 14.1, 'n': 13}, 'probe_reflector': {'cpu_pct_median': 0.0, 'cpu_pct_max': 2.0, 'rss_mb': 12.4, 'n': 13}}, 'on_loaded': {'ryu': {'cpu_pct_median': 1.0, 'cpu_pct_max': 3.0, 'rss_mb': 54.1, 'n': 16}, 'collector': {'cpu_pct_median': 1.0, 'cpu_pct_max': 3.01, 'rss_mb': 18.3, 'n': 16}, 'probe_agent': {'cpu_pct_median': 1.0, 'cpu_pct_max': 1.0, 'rss_mb': 14.1, 'n': 16}, 'probe_reflector': {'cpu_pct_median': 0.0, 'cpu_pct_max': 1.0, 'rss_mb': 12.4, 'n': 16}}} |
| ALL | cleanup | PASS | {'bridges': '(none)', 'processes': '(none)'} |

File sizes (bytes): {'collector.log': 328, 'state.json': 30395, 'meta.jsonl': 699, 'storage_monitor.log': 5680, 'run_status.json': 212, 'normalized/telemetry.jsonl': 7277775, 'normalized/ground_truth.jsonl': 9062058, 'raw/probe_packets.csv.gz': 190530, 'raw/ryu_stats.jsonl': 3669645, 'raw/agent.log': 0, 'raw/reflector.log': 0, 'raw/probe_windows.jsonl': 311372, 'raw/ryu_events.jsonl': 28861}
