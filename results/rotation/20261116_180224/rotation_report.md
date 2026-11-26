# Rotation/compression validation, run 20261116_180224

| Check | Status | Detail |
|---|---|---|
| rotation occurred repeatedly during collection (every 15 s, 4 files) | PASS | 21 rotations, 21 compressions |
| collector killed right after a rotation; restart recovered pending work | PASS | at kill: {'rotated': 12, 'compressed': 11, 'plain_segments': ['ryu_stats.000004.jsonl'], 'tmp_files': []}; recover events after restart: [] |
| final state: every completed segment compressed, no plain or .tmp leftovers | PASS | plain/missing {'normalized/telemetry.jsonl': [], 'normalized/ground_truth.jsonl': [], 'raw/ryu_stats.jsonl': [], 'raw/ryu_events.jsonl': []} tmp [] |
| every compression verified (sha256 + line count) | PASS | 21/21 verified |
| decompressed segments are byte-identical to the original plain bytes | PASS | 0 mismatches |
| record accounting: logged counts == stored lines for every segment; reader == segments + active | PASS | {'telemetry.jsonl': {'segments': 7, 'stored_in_segments': 6004, 'active': 211, 'reader_total': 6215, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ground_truth.jsonl': {'segments': 7, 'stored_in_segments': 7843, 'active': 271, 'reader_total': 8114, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ryu_stats.jsonl': {'segments': 7, 'stored_in_segments': 1905, 'active': 47, 'reader_total': 1952, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ryu_events.jsonl': {'segments': 0, 'stored_in_segments': 0, 'active': 22, 'reader_total': 22, 'count_mismatches': [], 'segments_without_rotation_log': []}} |
| storage after hard kill is at-least-once (informational): repeated ids are present only as exact re-processing | PASS | {'normalized/telemetry.jsonl': {'records': 6215, 'stored_duplicates': 13, 'records_without_id': 1038}, 'normalized/ground_truth.jsonl': {'records': 8114, 'stored_duplicates': 3, 'records_without_id': 1582}, 'raw/ryu_stats.jsonl': {'records': 1952, 'stored_duplicates': 16, 'records_without_id': 0}, 'raw/ryu_events.jsonl': {'records': 22, 'stored_duplicates': 0, 'records_without_id': 0}} |
| Ryu stats seqs: no duplicates, no gaps across rotation, kill and restart | PASS | 1936 records, seq 1..1936, duplicates 0, gaps [], ordered True |
| Ryu event seqs: no duplicates | PASS | 22 events |
| read path exactly-once: no repeated record ids after de-duplication | PASS | 5164 records with ids |
| normalized probe windows: no duplicates, no holes across kill/restart | PASS | 342 windows, duplicates 0, holes {'M': [], 'I': [], 'L': []} |
| numeric precision preserved (full float repr round-trips) | PASS | checked 2000 records |
| collection non-blocking: cycle time during rotation/compression stays far below the 1 s interval | PASS | cycle ms median 17.0 p95 26.7 max 51.7; within 2 s of a rotation: max 31.5 (n=34) |
| overhead measured | PASS | collector CPU% median 1.0 max 5.0; compression CPU 0.42 s over 116 s run (0.36% of one core); compressed 13.01 MB -> 0.789 MB (ratio 16.5) |
| cleanup | PASS | (none) |
