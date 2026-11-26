# Rotation/compression validation, run 20261115_115616

| Check | Status | Detail |
|---|---|---|
| rotation occurred repeatedly during collection (every 15 s, 4 files) | PASS | 21 rotations, 21 compressions |
| collector killed right after a rotation; restart recovered pending work | PASS | at kill: {'rotated': 12, 'compressed': 11, 'plain_segments': ['ryu_stats.000004.jsonl'], 'tmp_files': ['ryu_stats.000004.jsonl.gz.tmp', 'ryu_stats.000004.jsonl.gz.tmp']}; recover events after restart: ['recover_removed_partial_tmp'] |
| final state: every completed segment compressed, no plain or .tmp leftovers | PASS | plain/missing {'normalized/telemetry.jsonl': [], 'normalized/ground_truth.jsonl': [], 'raw/ryu_stats.jsonl': [], 'raw/ryu_events.jsonl': []} tmp [] |
| every compression verified (sha256 + line count) | PASS | 21/21 verified |
| decompressed segments are byte-identical to the original plain bytes | PASS | 0 mismatches |
| record accounting: logged counts == stored lines for every segment; reader == segments + active | PASS | {'telemetry.jsonl': {'segments': 7, 'stored_in_segments': 5965, 'active': 215, 'reader_total': 6180, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ground_truth.jsonl': {'segments': 7, 'stored_in_segments': 7791, 'active': 271, 'reader_total': 8062, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ryu_stats.jsonl': {'segments': 7, 'stored_in_segments': 1875, 'active': 47, 'reader_total': 1922, 'count_mismatches': [], 'segments_without_rotation_log': []}, 'ryu_events.jsonl': {'segments': 0, 'stored_in_segments': 0, 'active': 22, 'reader_total': 22, 'count_mismatches': [], 'segments_without_rotation_log': []}} |
| Ryu stats seqs: no duplicates, no gaps across rotation, kill and restart | FAIL | 1922 records, seq 1..1906, duplicates 16, gaps [], ordered False |
| Ryu event seqs: no duplicates | PASS | 22 events |
| normalized probe windows: no duplicates, no holes across kill/restart | FAIL | 342 windows, duplicates 3, holes {'M': [], 'I': [], 'L': []} |
| numeric precision preserved (full float repr round-trips) | PASS | checked 2000 records |
| collection non-blocking: cycle time during rotation/compression stays far below the 1 s interval | PASS | cycle ms median 22.5 p95 40.6 max 62.7; within 2 s of a rotation: max 49.2 (n=34) |
| overhead measured | PASS | collector CPU% median 2.0 max 6.0; compression CPU 0.50 s over 116 s run (0.43% of one core); compressed 12.00 MB -> 0.709 MB (ratio 16.9) |
| cleanup | PASS | (none) |
