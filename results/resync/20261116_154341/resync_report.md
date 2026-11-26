# Policy resynchronization validation, run 20261116_154341

| Test | Check | Status | Detail |
|---|---|---|---|
| R0 | fresh controller: no desired policy, persistence file absent | PASS | absent |
| R0 | base rules reconciled on first connect (9 edge / 5 transit / 7 Internet transit) | PASS | {'sA': 9, 'sB': 9, 'uMa': 5, 'uMb': 5, 'uIa': 7, 'uIb': 7, 'uLa': 5, 'uLb': 5} |
| R0 | policy voip->M applied (barriers + read-back) | PASS | http 200 barriers_ok True applied True |
| R0 | policy bulk->I applied (barriers + read-back) | PASS | http 200 barriers_ok True applied True |
| R0 | desired == applied on both edges; persisted | PASS | {'sA': {'voip': 'M', 'bulk': 'I'}, 'sB': {'voip': 'M', 'bulk': 'I'}} / file {'desired': {'voip': 'M', 'bulk': 'I'}, 'gen': {'voip': 0, 'bulk': 0}, 't': 1794831234.6562574} |
| R0 | make-before-break unchanged: loss-free moves M->L->M under ping | PASS | ping {'tx': 60, 'rx': 60, 'rtt_median': 21.9}; durations 518/513 ms |
| R3 | re-applying the installed policy is a verified no-op | PASS | changed=False applied=True installed=0 removed=0 over 1 re-apply + 3 full reconciles |
| R3 | no duplicate rules; class rule count unchanged (4 per edge) | PASS | sA 4 sB 4 class rules |
| R3 | no rule (class or unrelated) reinstalled by repeated reconcile | PASS | 0 touched [] |
| R1 | policy change refused while an edge switch is disconnected (desired unchanged) | PASS | http 400 switches not connected: ['sB'] |
| R1 | applied state of sB forgotten while disconnected; policy_consistent false | PASS | applied {'sA': {'voip': 'M', 'bulk': 'I'}} consistent False |
| R1 | forwarding continued during the outage (VoIP and Bulk) | PASS | voip {'tx': 140, 'rx': 140, 'rtt_median': 21.0} bulk {'tx': 140, 'rx': 140, 'rtt_median': 40.9} |
| R1 | reconcile on reconnect: verified, nothing installed or removed | PASS | {'seq': 65, 't': 1794831244.6383028, 'type': 'reconcile_result', 't_start': 1794831244.6344845, 'desired': {'voip': 'M', 'bulk': 'I'}, 'ok': True, 'installed': 0, 'removed': 0, 'rules_before': 13, 'rules_after': 13, 'installed_kinds': [], 'barrier_ms': [0.359, 0.0], 't_end': 1794831244.6382935, 'duration_ms': 3.809, 'switch': 'sB'} |
| R1 | applied state restored == latest desired | PASS | {'sA': {'voip': 'M', 'bulk': 'I'}, 'sB': {'voip': 'M', 'bulk': 'I'}} |
| R1/R6 | all rules (incl. unrelated base/probe/transit) kept, none reinstalled | PASS | 0 touched [] |
| R2 | latest desired policy set (voip -> I) | PASS | True |
| R2 | sB flow table empty after controller removal (precondition) | PASS | 0 rules |
| R2 | missing rules restored (9 base + 4 class), verified | PASS | {'seq': 75, 't': 1794831249.912364, 'type': 'reconcile_result', 't_start': 1794831249.9079232, 'desired': {'voip': 'I', 'bulk': 'I'}, 'ok': True, 'installed': 13, 'removed': 0, 'rules_before': 0, 'rules_after': 13, 'installed_kinds': ['egress', 'ingress', 'noise', 'probe', 'table_miss'], 'barrier_ms': [0.45, 0.0], 't_end': 1794831249.9123557, 'duration_ms': 4.432, 'switch': 'sB'} |
| R2 | restored class rules match the LATEST desired policy (both classes on I) | PASS | underlay codes [2] applied {'sA': {'voip': 'I', 'bulk': 'I'}, 'sB': {'voip': 'I', 'bulk': 'I'}} |
| R2 | VoIP forwarding restored via Internet-like (RTT ~40 ms) | PASS | {'tx': 20, 'rx': 20, 'rtt_median': 41.3} |
| R2/R6 | other switches untouched | PASS | 0 touched |
| R4 | policy restored on fresh switches without a new request | PASS | applied {'sA': {'voip': 'I', 'bulk': 'I'}, 'sB': {'voip': 'I', 'bulk': 'I'}}, class rules sA 4 sB 4 |
| R4 | forwarding works on the restored policy (VoIP and Bulk via I) | PASS | voip {'tx': 20, 'rx': 20, 'rtt_median': 41.0} bulk {'tx': 20, 'rx': 20, 'rtt_median': 40.9} |
| R5 | restarted controller reloaded desired policy from file | PASS | loaded {'voip': 'I', 'bulk': 'I'} |
| R5 | all 8 switches reconciled; nothing installed or removed | PASS | 8 verified switches, installed 0 removed 0 |
| R5 | forwarding uninterrupted across the controller restart | PASS | {'tx': 200, 'rx': 200, 'rtt_median': 40.9} |
| R5/R6 | no rule reinstalled after controller restart (counters preserved) | PASS | 0 touched [] |
| R7 | telemetry shows sB not applied during the outage | PASS | 2 records |
| R7 | telemetry shows policy applied again after reconcile | FAIL | {'policy_underlay': 'I', 'applied_underlay_sA': None, 'applied_underlay_sB': None, 'policy_applied': False, 'seconds_since_policy_change': 11.440537214279175} |
| R7 | reconcile events recorded in telemetry (incl. after Ryu restart) | PASS | 62 reconcile events |
| R7 | collector detected the Ryu restart (event/stat sequence reset) | PASS | 1 records |
| ALL | cleanup | PASS | (none) |
