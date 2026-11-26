# Runner integration test 20261116_153142

| Test | Check | Status | Detail |
|---|---|---|---|
| R1 | runner exit code 0 for 3 scenario runs | PASS | rc=0, 210 s |
| R1 | S2-vM-bI-c2-r5-s1 validated | PASS | validated; failed checks []; error None |
| R1 | S2-vM-bI-c2-r5-s1 actions applied on time | PASS | [('loss', 0.0179, 'sA-eth12'), ('nominal', 0.0088, 'sA-eth12,uIa-eth2,sB-eth12,uIb-eth2'), ('nominal', 0.0437, 'sA-eth11,uMa-eth2,sB-eth11,uMb-eth2,sA-eth12,uIa-eth2,sB-eth12,uIb-eth2,sA-eth13,uLa-eth2,sB-eth13,uLb-eth2')] |
| R1 | S2-vM-bI-c2-r5-s1 environment clean afterwards | PASS | {'clean': True, 'problems': [], 'forced_cleanup': False} |
| R1 | S4-vI-bL-c2-r5-s1 validated | PASS | validated; failed checks []; error None |
| R1 | S4-vI-bL-c2-r5-s1 actions applied on time | PASS | [('cross_load', 0.0028, 'delegated to cross.py schedule'), ('cross_load', 0.0278, 'delegated to cross.py schedule'), ('cross_load', 0.0148, 'delegated to cross.py schedule'), ('cross_load', 0.0415, 'delegated to cross.py schedule'), ('cross_load', 0.0397, 'delegated to cross.py schedule'), ('cross_load', 0.0377, 'delegated to cross.py schedule')] |
| R1 | S4-vI-bL-c2-r5-s1 environment clean afterwards | PASS | {'clean': True, 'problems': [], 'forced_cleanup': False} |
| R1 | S5-vL-bM-c2-r5-s1 validated | PASS | validated; failed checks []; error None |
| R1 | S5-vL-bM-c2-r5-s1 actions applied on time | PASS | [('rate', 0.0124, 'uLa-eth2'), ('rate', 0.0173, 'uLb-eth2'), ('rate', 0.0048, 'uLa-eth2'), ('rate', 0.0103, 'uLb-eth2'), ('rate', 0.0492, 'uLa-eth2'), ('rate', 0.0541, 'uLb-eth2')] |
| R1 | S5-vL-bM-c2-r5-s1 environment clean afterwards | PASS | {'clean': True, 'problems': [], 'forced_cleanup': False} |
| R2 | S2-vM-bI-c2-r5-s1 VoIP AB nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S2-vM-bI-c2-r5-s1 VoIP BA nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S2-vM-bI-c2-r5-s1 VoIP app RTT ~ base RTT of M (20 ms) | PASS | median 20.728 ms, n=1900 |
| R2 | S2-vM-bI-c2-r5-s1 Bulk receiver goodput ~ 5 Mbit/s (nominal) | PASS | 4.998 Mbit/s |
| R2 | S4-vI-bL-c2-r5-s1 VoIP AB nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S4-vI-bL-c2-r5-s1 VoIP BA nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S4-vI-bL-c2-r5-s1 VoIP app RTT ~ base RTT of I (40 ms) | PASS | median 40.706 ms, n=1417 |
| R2 | S4-vI-bL-c2-r5-s1 Bulk receiver goodput ~ 5 Mbit/s (nominal) | PASS | 5.002 Mbit/s |
| R2 | S5-vL-bM-c2-r5-s1 VoIP AB nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S5-vL-bM-c2-r5-s1 VoIP BA nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S5-vL-bM-c2-r5-s1 VoIP app RTT ~ base RTT of L (60 ms) | PASS | median 60.807 ms, n=1900 |
| R2 | S5-vL-bM-c2-r5-s1 Bulk receiver goodput ~ 5 Mbit/s (nominal) | PASS | 5.000 Mbit/s |
| R3 | S2-vM-bI-c2-r5-s1 starts nominal on M (probe RTT ~20 ms) | PASS | median 20.993947982788086 ms (n=13) |
| R3 | S2-vM-bI-c2-r5-s1 starts nominal on I (probe RTT ~40 ms) | PASS | median 40.98808765411377 ms (n=13) |
| R3 | S2-vM-bI-c2-r5-s1 starts nominal on L (probe RTT ~60 ms) | PASS | median 60.941457748413086 ms (n=13) |
| R3 | S4-vI-bL-c2-r5-s1 starts nominal on M (probe RTT ~20 ms) | PASS | median 20.800471305847168 ms (n=13) |
| R3 | S4-vI-bL-c2-r5-s1 starts nominal on I (probe RTT ~40 ms) | PASS | median 40.862083435058594 ms (n=13) |
| R3 | S4-vI-bL-c2-r5-s1 starts nominal on L (probe RTT ~60 ms) | PASS | median 60.74059009552002 ms (n=13) |
| R3 | S5-vL-bM-c2-r5-s1 starts nominal on M (probe RTT ~20 ms) | PASS | median 20.94578742980957 ms (n=13) |
| R3 | S5-vL-bM-c2-r5-s1 starts nominal on I (probe RTT ~40 ms) | PASS | median 40.90380668640137 ms (n=13) |
| R3 | S5-vL-bM-c2-r5-s1 starts nominal on L (probe RTT ~60 ms) | PASS | median 60.947537422180176 ms (n=13) |
| R4 | resume skips validated runs, no new run directory | PASS | SKIP lines 3, run dirs before 3 after 3, rc 0 |
| R5 | injected failure -> status failed, environment clean | PASS | failed / injected failure (test only) / {'clean': True, 'problems': [], 'forced_cleanup': False} |
| R5 | failed run data preserved (manifest verifies; telemetry and ground truth present) | PASS | 29 files verified |
| R5 | retry creates attempt 2 and validates it; attempt 1 untouched | PASS | ['S0-vM-bI-c2-r5-s1__a1', 'S0-vM-bI-c2-r5-s1__a2']; validated |
| R6 | CRITICAL -> run stopped safely, status incomplete_storage | PASS | incomplete_storage / storage CRITICAL (0.50 GB free): run stopped safely |
| R6 | collector files closed (collector status final), environment clean | PASS | completed / {'clean': True, 'problems': [], 'forced_cleanup': False} |
| R6 | plan stopped: no further run started | PASS | ['runner.log', 'S0-vI-bL-c2-r5-s1__a1', 'plan_summary_20261116_153732.json'] |
| R6 | nothing deleted: data kept and manifest verifies | PASS | 29 files verified |
| R7 | builder: samples from every validated run, failed runs rejected | PASS | 200 samples; rejects {'run_not_validated': 2} |
| R7 | no feature available after T; one split per run | PASS | future 0 |
| R7 | samples only for the applied underlay of each class (Option A) | PASS |  |
