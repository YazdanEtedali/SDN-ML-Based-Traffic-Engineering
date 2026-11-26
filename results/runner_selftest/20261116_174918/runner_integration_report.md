# Runner integration test 20261116_174918

| Test | Check | Status | Detail |
|---|---|---|---|
| R1 | runner exit code 0 for 3 scenario runs | PASS | rc=0, 210 s |
| R1 | S2-vM-bI-c2-r5-s1 validated | PASS | validated; failed checks []; error None |
| R1 | S2-vM-bI-c2-r5-s1 actions applied on time | PASS | [('loss', 0.0008, 'sA-eth12'), ('nominal', 0.044, 'sA-eth12,uIa-eth2,sB-eth12,uIb-eth2'), ('nominal', 0.035, 'sA-eth11,uMa-eth2,sB-eth11,uMb-eth2,sA-eth12,uIa-eth2,sB-eth12,uIb-eth2,sA-eth13,uLa-eth2,sB-eth13,uLb-eth2')] |
| R1 | S2-vM-bI-c2-r5-s1 environment clean afterwards | PASS | {'clean': True, 'problems': [], 'forced_cleanup': False} |
| R1 | S4-vI-bL-c2-r5-s1 validated | PASS | validated; failed checks []; error None |
| R1 | S4-vI-bL-c2-r5-s1 actions applied on time | PASS | [('cross_load', 0.0163, 'delegated to cross.py schedule'), ('cross_load', 0.0404, 'delegated to cross.py schedule'), ('cross_load', 0.0299, 'delegated to cross.py schedule'), ('cross_load', 0.005, 'delegated to cross.py schedule'), ('cross_load', 0.0501, 'delegated to cross.py schedule'), ('cross_load', 0.049, 'delegated to cross.py schedule')] |
| R1 | S4-vI-bL-c2-r5-s1 environment clean afterwards | PASS | {'clean': True, 'problems': [], 'forced_cleanup': False} |
| R1 | S5-vL-bM-c2-r5-s1 validated | PASS | validated; failed checks []; error None |
| R1 | S5-vL-bM-c2-r5-s1 actions applied on time | PASS | [('rate', 0.0134, 'uLa-eth2'), ('rate', 0.0187, 'uLb-eth2'), ('rate', 0.0122, 'uLa-eth2'), ('rate', 0.0178, 'uLb-eth2'), ('rate', 0.0116, 'uLa-eth2'), ('rate', 0.0165, 'uLb-eth2')] |
| R1 | S5-vL-bM-c2-r5-s1 environment clean afterwards | PASS | {'clean': True, 'problems': [], 'forced_cleanup': False} |
| R2 | S2-vM-bI-c2-r5-s1 VoIP AB nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S2-vM-bI-c2-r5-s1 VoIP BA nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S2-vM-bI-c2-r5-s1 VoIP app RTT ~ base RTT of M (20 ms) | PASS | median 20.76 ms, n=1900 |
| R2 | S2-vM-bI-c2-r5-s1 Bulk receiver goodput ~ 5 Mbit/s (nominal) | PASS | 4.996 Mbit/s |
| R2 | S4-vI-bL-c2-r5-s1 VoIP AB nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S4-vI-bL-c2-r5-s1 VoIP BA nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S4-vI-bL-c2-r5-s1 VoIP app RTT ~ base RTT of I (40 ms) | PASS | median 40.775 ms, n=1409 |
| R2 | S4-vI-bL-c2-r5-s1 Bulk receiver goodput ~ 5 Mbit/s (nominal) | PASS | 4.999 Mbit/s |
| R2 | S5-vL-bM-c2-r5-s1 VoIP AB nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S5-vL-bM-c2-r5-s1 VoIP BA nominal loss == 0 | PASS | 950 sent, 0 lost |
| R2 | S5-vL-bM-c2-r5-s1 VoIP app RTT ~ base RTT of L (60 ms) | PASS | median 60.808 ms, n=1900 |
| R2 | S5-vL-bM-c2-r5-s1 Bulk receiver goodput ~ 5 Mbit/s (nominal) | PASS | 4.996 Mbit/s |
| R3 | S2-vM-bI-c2-r5-s1 starts nominal on M (probe RTT ~20 ms) | PASS | median 21.059155464172363 ms (n=13) |
| R3 | S2-vM-bI-c2-r5-s1 starts nominal on I (probe RTT ~40 ms) | PASS | median 40.99631309509277 ms (n=13) |
| R3 | S2-vM-bI-c2-r5-s1 starts nominal on L (probe RTT ~60 ms) | PASS | median 61.01524829864502 ms (n=13) |
| R3 | S4-vI-bL-c2-r5-s1 starts nominal on M (probe RTT ~20 ms) | PASS | median 20.842552185058594 ms (n=13) |
| R3 | S4-vI-bL-c2-r5-s1 starts nominal on I (probe RTT ~40 ms) | PASS | median 40.8930778503418 ms (n=13) |
| R3 | S4-vI-bL-c2-r5-s1 starts nominal on L (probe RTT ~60 ms) | PASS | median 60.85169315338135 ms (n=13) |
| R3 | S5-vL-bM-c2-r5-s1 starts nominal on M (probe RTT ~20 ms) | PASS | median 21.077990531921387 ms (n=13) |
| R3 | S5-vL-bM-c2-r5-s1 starts nominal on I (probe RTT ~40 ms) | PASS | median 41.06020927429199 ms (n=13) |
| R3 | S5-vL-bM-c2-r5-s1 starts nominal on L (probe RTT ~60 ms) | PASS | median 61.01846694946289 ms (n=13) |
| R4 | resume skips validated runs, no new run directory | PASS | SKIP lines 3, run dirs before 3 after 3, rc 0 |
| R5 | injected failure -> status failed, environment clean | PASS | failed / injected failure (test only) / {'clean': True, 'problems': [], 'forced_cleanup': False} |
| R5 | failed run data preserved (manifest verifies; telemetry and ground truth present) | PASS | 29 files verified |
| R5 | retry creates attempt 2 and validates it; attempt 1 untouched | PASS | ['S0-vM-bI-c2-r5-s1__a1', 'S0-vM-bI-c2-r5-s1__a2']; validated |
| R6 | CRITICAL -> run stopped safely, status incomplete_storage | PASS | incomplete_storage / storage CRITICAL (0.50 GB free): run stopped safely |
| R6 | collector files closed (collector status final), environment clean | PASS | completed / {'clean': True, 'problems': [], 'forced_cleanup': False} |
| R6 | plan stopped: no further run started | PASS | ['runner.log', 'plan_summary_20261116_175508.json', 'S0-vI-bL-c2-r5-s1__a1'] |
| R6 | nothing deleted: data kept and manifest verifies | PASS | 29 files verified |
| R7 | builder: samples from every validated run, failed runs rejected | PASS | 200 samples; rejects {'run_not_validated': 2} |
| R7 | no feature available after T; one split per run | PASS | future 0 |
| R7 | samples only for the applied underlay of each class (Option A) | PASS |  |
