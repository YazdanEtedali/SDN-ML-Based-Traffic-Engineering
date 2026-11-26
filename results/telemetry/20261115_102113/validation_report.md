# Telemetry validation, run 20261115_102113

Duration 212 s. Records: {'telemetry_records': 12355, 'ground_truth_records': 16505, 'raw_stats': 4150, 'events': 167}.

| Test | Check | Status | Detail |
|---|---|---|---|
| T1 | probe windows M: one per second, valid, RTT ~20 ms, no loss | PASS | 18 windows in 19 s, median RTT 21.06 ms, lost 0 |
| T1 | probe windows I: one per second, valid, RTT ~40 ms, no loss | PASS | 18 windows in 19 s, median RTT 41.12 ms, lost 0 |
| T1 | probe windows L: one per second, valid, RTT ~60 ms, no loss | PASS | 18 windows in 19 s, median RTT 61.19 ms, lost 0 |
| T1 | OF flow stats every interval: sA | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: sB | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uMa | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uMb | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uIa | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uIb | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uLa | PASS | 19 samples in 19 s |
| T1 | OF flow stats every interval: uLb | PASS | 19 samples in 19 s |
| T1 | no missing records during idle | PASS | 0 missing |
| T2 | flow-counter rate vs sysfs ground truth (bulk via M) | PASS | telemetry 5.155 Mbit/s over 5.0 s, sysfs 5.148 Mbit/s, error 0.13% |
| T2 | port-counter rate vs sysfs (sA port 2, bulk via M) | PASS | telemetry 5.150, sysfs 5.148 Mbit/s, error 0.04% |
| T2 | flow-counter rate vs sysfs ground truth (bulk via I) | PASS | telemetry 5.154 Mbit/s over 4.0 s, sysfs 5.149 Mbit/s, error 0.10% |
| T2 | port-counter rate vs sysfs (sA port 2, bulk via I) | PASS | telemetry 5.151, sysfs 5.149 Mbit/s, error 0.04% |
| T2 | flow-counter rate vs sysfs ground truth (bulk via L) | PASS | telemetry 5.156 Mbit/s over 4.0 s, sysfs 5.151 Mbit/s, error 0.08% |
| T2 | port-counter rate vs sysfs (sA port 2, bulk via L) | PASS | telemetry 5.150, sysfs 5.151 Mbit/s, error 0.03% |
| T3 | +30 ms on I A->B: M RTT ~20 ms | PASS | median of 6 windows 21.54 ms |
| T3 | +30 ms on I A->B: I RTT ~70 ms | PASS | median of 6 windows 71.15 ms |
| T3 | +30 ms on I A->B: L RTT ~60 ms | PASS | median of 6 windows 61.25 ms |
| T3 | detection latency (impairment start -> record available) | PASS | 3.13 s (window 1 s + timeout 2 s + collection) |
| T4 | forward loss attributed to forward direction (10% on I A->B) | PASS | lost_fwd 20/200 = 10.0% (99% band 4.5-15.5%) |
| T4 | no loss attributed to reverse direction | PASS | lost_rev 0, unknown 0 |
| T4 | M and L unaffected | PASS | lost 0 |
| T5 | windows without replies are invalid with null RTT (never zero) | PASS | 1 windows with n_rtt=0: [(20, 20, 0, False)] |
| T5 | lost probes attributed to the reverse direction | PASS | see above (sent, lost_rev, lost_fwd, valid) |
| T6 | flow_removed events with final counters for migrated/cleared class rules | PASS | 12 flow_removed events; 12 normalized removed records; final bulk-M packets [21, 21, 21, 21] |
| T6 | expired identities recorded | PASS | 12 expired records |
| T6 | no negative counter deltas anywhere in the run | PASS | 0 negative deltas |
| T7 | disconnect and reconnect events for sB | PASS | ['switch_disconnected', 'base_rules_installed', 'switch_connected'] |
| T7 | sB samples marked missing (switch_disconnected), not zero | FAIL | 6 missing records |
| T7 | counter resets detected for re-installed base rules after reconnect | PASS | 9 counter_reset records (e.g. ['noise_drop_ipv4_mdns', 'noise_drop_ipv6', 'probe', 'table_miss']) |
| T7 | forwarding continued during controller disconnect | FAIL | {'tx': 120, 'rx': 0} |
| T8/T9 | Ryu stats sequence contiguous, no duplicates (pause + restart) | PASS | seqs 1093..5242, duplicates 0, gaps [] |
| T8/T9 | probe windows contiguous across pause/restart (M) | PASS | 183 windows, holes [], missing records 0 |
| T8/T9 | probe windows contiguous across pause/restart (I) | PASS | 183 windows, holes [], missing records 0 |
| T8/T9 | probe windows contiguous across pause/restart (L) | PASS | 183 windows, holes [], missing records 0 |
| T8 | records from the paused period keep measurement timestamps | PASS | 88 records with t_end inside pause; processing lag 0.8-3.8 s |
| T9 | collector restart recorded and resumed from checkpoint | PASS | 2 meta entries, last restart=True |
| T9 | first counter deltas after restart use the persisted state (no first_sample) | PASS | 13 identities, reasons ['None'], gap-flagged 0 |
| ALL | missing records carry no numeric placeholders | PASS | 0 offending |
| ALL | feature file contains no ground-truth tier | PASS | tiers in telemetry.jsonl: ['C', 'E', 'O', 'P'] |
| ALL | ground-truth file contains only tier G | PASS | 16505 records |
| T10 | bulk goodput unaffected by telemetry (loaded: on vs off) | PASS | on 9.264, off 9.28 Mbit/s |
| T10 | Ryu event loop not blocked (policy change & barrier latency, telemetry on vs off) | PASS | policy change ms on [504.57, 505.527, 506.538, 505.432] off [504.757, 505.02, 505.526, 504.65]; switchover barrier ms on [0.668, 0.642, 0.657, 0.862] |
| T10 | overhead measured (VM CPU busy %, component CPU/RSS) | PASS | VM busy on/off idle 1.08/0.17 %, loaded 3.26/3.75 %; components {'on_idle': {'ryu': {'cpu_pct_median': 1.0, 'cpu_pct_max': 2.0, 'rss_mb': 53.2, 'n': 13}, 'collector': {'cpu_pct_median': 2.0, 'cpu_pct_max': 3.87, 'rss_mb': 18.1, 'n': 13}, 'probe_agent': {'cpu_pct_median': 1.0, 'cpu_pct_max': 2.0, 'rss_mb': 14.1, 'n': 13}, 'probe_reflector': {'cpu_pct_median': 1.0, 'cpu_pct_max': 1.04, 'rss_mb': 12.4, 'n': 13}}, 'on_loaded': {'ryu': {'cpu_pct_median': 1.0, 'cpu_pct_max': 3.0, 'rss_mb': 53.2, 'n': 16}, 'collector': {'cpu_pct_median': 1.0, 'cpu_pct_max': 3.0, 'rss_mb': 18.1, 'n': 16}, 'probe_agent': {'cpu_pct_median': 1.0, 'cpu_pct_max': 2.0, 'rss_mb': 14.1, 'n': 16}, 'probe_reflector': {'cpu_pct_median': 0.0, 'cpu_pct_max': 2.0, 'rss_mb': 12.4, 'n': 16}}} |
| ALL | cleanup | PASS | {'bridges': '(none)', 'processes': '(none)'} |

File sizes (bytes): {'collector.log': 0, 'state.json': 30367, 'meta.jsonl': 701, 'normalized/telemetry.jsonl': 8836689, 'normalized/ground_truth.jsonl': 11450398, 'raw/probe_packets.csv.gz': 199720, 'raw/ryu_stats.jsonl': 5254277, 'raw/agent.log': 0, 'raw/reflector.log': 0, 'raw/probe_windows.jsonl': 329545, 'raw/ryu_events.jsonl': 34737}
