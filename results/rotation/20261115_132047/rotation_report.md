# Rotation/compression validation, run 20261115_132047

| Check | Status | Detail |
|---|---|---|
| rotation occurred repeatedly during collection (every 15 s, 4 files) | PASS | 21 rotations, 21 compressions |
| collector killed right after a rotation; restart recovered pending work | PASS | at kill: {'rotated': 12, 'compressed': 11, 'plain_segments': ['ryu_stats.000004.jsonl'], 'tmp_files': []}; recover events after restart: [] |
| final state: every completed segment compressed, no plain or .tmp leftovers | PASS | plain/missing {'normalized/telemetry.jsonl': [], 'normalized/ground_truth.jsonl': [], 'raw/ryu_stats.jsonl': [], 'raw/ryu_events.jsonl': []} tmp [] |
| every compression verified (sha256 + line count) | PASS | 21/21 verified |
| decompressed segments are byte-identical to the original plain bytes | PASS | 0 mismatches |
| record accounting: logged counts == stored lines for every segment; reader == segments + active | PASS | {'telemetry.jsonl': {'segments': 7, 'stored_in_segments': 6013, 'active': 222, 'reader_total': 6235, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ground_truth.jsonl': {'segments': 7, 'stored_in_segments': 7881, 'active': 285, 'reader_total': 8166, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ryu_stats.jsonl': {'segments': 7, 'stored_in_segments': 1905, 'active': 47, 'reader_total': 1952, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ryu_events.jsonl': {'segments': 0, 'stored_in_segments': 0, 'active': 22, 'reader_total': 22, 'count_mismatches': [], 'segments_without_rotation_log': []}} |
| storage after hard kill is at-least-once (informational): repeated ids are present only as exact re-processing | PASS | {'normalized/telemetry.jsonl': {'records': 6235, 'stored_duplicates': 33, 'records_without_id': 1038}, 'normalized/ground_truth.jsonl': {'records': 8166, 'stored_duplicates': 50, 'records_without_id': 1582}, 'raw/ryu_stats.jsonl': {'records': 1952, 'stored_duplicates': 16, 'records_without_id': 0}, 'raw/ryu_events.jsonl': {'records': 22, 'stored_duplicates': 0, 'records_without_id': 0}} |
| Ryu stats seqs: no duplicates, no gaps across rotation, kill and restart | PASS | 1936 records, seq 1..1936, duplicates 0, gaps [], ordered True |
| Ryu event seqs: no duplicates | PASS | 22 events |
| read path exactly-once: no repeated record ids after de-duplication | PASS | 5164 records with ids |
| normalized probe windows: no duplicates, no holes across kill/restart | PASS | 342 windows, duplicates 0, holes {'M': [], 'I': [], 'L': []} |
| numeric precision preserved (full float repr round-trips) | PASS | checked 2000 records |
| collection non-blocking: cycle time during rotation/compression stays far below the 1 s interval | PASS | cycle ms median 17.5 p95 38.2 max 59.4; within 2 s of a rotation: max 43.1 (n=34) |
| overhead measured | PASS | collector CPU% median 1.0 max 5.1; compression CPU 0.46 s over 116 s run (0.40% of one core); compressed 13.06 MB -> 0.798 MB (ratio 16.4) |
| cleanup | PASS | (none) |
