# Rotation/compression validation, run 20261115_120005

| Check | Status | Detail |
|---|---|---|
| rotation occurred repeatedly during collection (every 15 s, 4 files) | PASS | 21 rotations, 21 compressions |
| collector killed right after a rotation; restart recovered pending work | PASS | at kill: {'rotated': 12, 'compressed': 11, 'plain_segments': ['ryu_stats.000004.jsonl'], 'tmp_files': ['ryu_stats.000004.jsonl.gz.tmp', 'ryu_stats.000004.jsonl.gz.tmp']}; recover events after restart: ['recover_removed_partial_tmp'] |
| final state: every completed segment compressed, no plain or .tmp leftovers | PASS | plain/missing {'normalized/telemetry.jsonl': [], 'normalized/ground_truth.jsonl': [], 'raw/ryu_stats.jsonl': [], 'raw/ryu_events.jsonl': []} tmp [] |
| every compression verified (sha256 + line count) | PASS | 21/21 verified |
| decompressed segments are byte-identical to the original plain bytes | PASS | 0 mismatches |
| record accounting: logged counts == stored lines for every segment; reader == segments + active | PASS | {'telemetry.jsonl': {'segments': 7, 'stored_in_segments': 8840, 'active': 215, 'reader_total': 9055, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ground_truth.jsonl': {'segments': 7, 'stored_in_segments': 11559, 'active': 271, 'reader_total': 11830, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ryu_stats.jsonl': {'segments': 7, 'stored_in_segments': 2993, 'active': 47, 'reader_total': 3040, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ryu_events.jsonl': {'segments': 0, 'stored_in_segments': 0, 'active': 91, 'reader_total': 91, 'count_mismatches': [], 'segments_without_rotation_log': []}} |
| storage after hard kill is at-least-once (informational): repeated ids are present only as exact re-processing | PASS | {'normalized/telemetry.jsonl': {'records': 9055, 'stored_duplicates': 40, 'records_without_id': 1024}, 'normalized/ground_truth.jsonl': {'records': 11830, 'stored_duplicates': 54, 'records_without_id': 1568}, 'raw/ryu_stats.jsonl': {'records': 3040, 'stored_duplicates': 16, 'records_without_id': 0}, 'raw/ryu_events.jsonl': {'records': 91, 'stored_duplicates': 0, 'records_without_id': 0}} |
| Ryu stats seqs: no duplicates, no gaps across rotation, kill and restart | PASS | 3024 records, seq 827..3850, duplicates 0, gaps [], ordered True |
| Ryu event seqs: no duplicates | PASS | 91 events |
| read path exactly-once: no repeated record ids after de-duplication | PASS | 7991 records with ids |
| normalized probe windows: no duplicates, no holes across kill/restart | PASS | 339 windows, duplicates 0, holes {'M': [], 'I': [], 'L': []} |
| numeric precision preserved (full float repr round-trips) | PASS | checked 2000 records |
| collection non-blocking: cycle time during rotation/compression stays far below the 1 s interval | FAIL | cycle ms median 23.1 p95 41.4 max 592.2; within 2 s of a rotation: max 54.8 (n=32) |
| overhead measured | PASS | collector CPU% median 2.0 max 15.5; compression CPU 0.61 s over 115 s run (0.53% of one core); compressed 19.76 MB -> 1.057 MB (ratio 18.7) |
| cleanup | PASS | (none) |
