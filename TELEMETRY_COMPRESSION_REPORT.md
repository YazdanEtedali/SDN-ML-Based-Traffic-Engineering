# Telemetry Rotation and Compression Report (Task 2)

Date: 2026-11-15.
- **Code:** `telemetry/rotation.py`, `telemetry/collector.py` (`--rotate-seconds`, default 600; `--rotate-mb`, default 50; `--keep-plain`), and `telemetry/snapshot.py` (`load_records` reads plain, `.gz` and rotated families).
- **Tests:** `tests/test_rotation.py` (11), `validation/rotation_validation.py` (live, root).

**Result:**
- **Unit tests:** 11/11 rotation, plus 18/18 telemetry still passing.
- **Live validation run 2:** 14/15. The one FAIL is a check-definition issue explained in §3.2. Every rotation and compression property passed.
- **Regression:** telemetry 49/49.
- **Storage:** reduced from **≈ 335 MB/h to ≈ 18 MB/h** (ratio 18.2–18.7) at **≈ 0.2–0.5% of one CPU core**.

## 1. Design

- **Files:** collector-owned files rotate: `normalized/telemetry.jsonl`, `normalized/ground_truth.jsonl`, `raw/ryu_stats.jsonl` and `raw/ryu_events.jsonl` (≈ 95% of volume). The probe agent's `probe_windows.jsonl` is written by another process and is not rotated (≈ 5 MB/h); `probe_packets.csv.gz` was already gzip.
- **Rotation (in the collection loop, milliseconds):** flush → fsync → close → atomic rename to `<name>.NNNNNN.jsonl` → fsync dir → manifest `rotated` (record count, bytes) → reopen the active file. Records are never rewritten.
- **Compression (background thread; zlib releases the GIL):**
  1. stream to `<seg>.jsonl.gz.tmp` (gzip level 6), then fsync;
  2. rename to `.gz` and fsync the directory;
  3. **re-read the `.gz` and compare sha256, line count and byte count with the plain segment**;
  4. only then remove the plain segment.
  - Every step is logged in `rotation_manifest.jsonl`: `compressed` (sha256, records, ratio, CPU time), then `plain_removed_after_verification`.
- **Recovery at startup:**
  - partial `.gz.tmp` → deleted (the plain segment still exists);
  - plain only → compressed;
  - plain + `.gz` → the `.gz` is verified against the plain; on a match the plain is removed, otherwise the bad `.gz` is removed and the segment recompressed.
  - **Unverified data is never deleted.**
- **Reader (`rotation.iter_records` / `iter_lines`):**
  - order: segments in sequence, then the active file;
  - each segment is read once, even if it exists in both forms;
  - falls back to `.gz` if a plain copy is removed while reading;
  - picks up segments created during the read;
  - ignores a partial last line in the active file.
- **Schema unchanged:** the JSON field names and values are identical to before. Normalized records gain an extra `rid` field (below).

**At-least-once storage, exactly-once read (finding during validation):**
- **The gap:** the collector checkpoints its read positions at the end of each cycle. A SIGKILL after a cycle's records were written but before its checkpoint makes the restarted collector re-process that cycle. This was a pre-existing collector property; the earlier telemetry T9 kill happened to land between cycles.
- **Fix:** every normalized record now carries a **deterministic `rid`**, built from the Ryu sequence number + request time + flow key, the event sequence number + time, or the probe underlay + window start. `iter_records` drops repeated ids, and repeated `(seq, time)` pairs in raw Ryu files.
- **Result:** storage is at-least-once across hard kills, and the read path is exactly-once.

## 2. Compression ratio and CPU (benchmark on copies of the 201 s telemetry run `20261115_105722`)

The historical files were only read; md5 checksums were verified unchanged afterwards.

| gzip level | 18.2 MB of telemetry → | Ratio | CPU time | % of one core | Storage per hour |
|---|---|---|---|---|---|
| 1 | 1.61 MB | 11.3 | 0.26 s | 0.13% | 28.8 MB/h |
| **6 (used)** | **1.00 MB** | **18.2** | **0.33 s** | **0.16%** | **17.9 MB/h** |
| 9 | 0.91 MB | 19.9 | 0.71 s | 0.35% | 16.3 MB/h |

All 9 benchmark compressions were verified byte-identical.

## 3. Live validation (`results/rotation/`, rotation every 15 s, SIGKILL right after a rotation)

### 3.1 Run 2 (`20261115_120005`): 14/15

| Requirement | Status | Evidence |
|---|---|---|
| Rotate while collection continues | PASS | 21 rotations over 4 files in 115 s, during collection with background bulk traffic |
| Interrupted compression + restart during rotation | PASS | Kill landed mid-compression: two `.gz.tmp` files and one plain segment on disk. Restart: `recover_removed_partial_tmp`, then the segment was recompressed |
| Final state | PASS | Every completed segment is `.gz`; no plain or `.tmp` leftovers |
| Compression verified | PASS | 21/21 verified (sha256 + line count) |
| Decompressed == original | PASS | sha256 of every decompressed `.gz` equals the plain-segment sha256 logged before compression (0 mismatches) |
| Exact record counts | PASS | For every segment, the count logged at rotation equals the stored lines. Reader total = segments + active (telemetry 9,055; ground truth 11,830; ryu_stats 3,040; events 91) |
| No duplicates / no missing (read path) | PASS | Ryu stats seqs 827..3850 contiguous, 0 duplicates, ordered; 91 events unique; 339 probe windows, 0 duplicates, 0 holes; 7,991 record ids unique |
| Storage across a hard kill (informational) | — | At-least-once as designed: 16–54 repeated ids per file from the re-processed cycle, all dropped by the reader |
| Numeric precision / ordering | PASS | Float repr round-trips (2,000 records checked); ryu_stats seq order preserved |
| Non-blocking collection | **FAIL as defined; PASS for rotation** | See §3.2 |
| CPU / memory / storage overhead | PASS (measured) | Collector CPU median 2.0%, max 15.5% (startup catch-up). Compression 0.61 s CPU over 115 s (0.53% of one core). 19.76 MB → 1.06 MB (ratio 18.7) |
| Cleanup | PASS | No bridges or processes |

### 3.2 The one FAIL: check definition, not rotation

- **What the check required:** every collector cycle under 500 ms. One cycle took **592 ms**: the collector's *first* cycle after starting (t = 1.2 s, no rotation within 3 s). It processed Ryu's buffered backlog of ~800 stats snapshots accumulated before the collector started.
- **What the rotation-specific measure shows:** cycles within 2 s of a rotation peaked at **54.8 ms** (n = 32), median 23 ms, p95 41 ms.
- **Conclusion:** rotation and compression do not block collection. The startup catch-up limitation is listed in §4. I did not change the check definition after the fact.

### 3.3 Run 1 (`20261115_115616`): 11/13, kept

It exposed the at-least-once duplicate behaviour (16 duplicate Ryu stats records, 3 duplicate probe windows after the SIGKILL restart). Rotation itself was exact in that run as well. Run 2 validates the `rid` fix.

### 3.4 Regression

- **Telemetry:** 49/49 with the rotating collector (`results/telemetry/20261115_120548/`; default 600 s rotation, so no rotation occurred in this 200 s run).
- **Unit tests:** 29/29 (18 telemetry + 11 rotation).

## 4. Limitations

1. **Collector startup catch-up:** the first cycle can take ~0.6 s when Ryu has a full buffer. No data is lost, but that cycle exceeds half the interval.
2. **Hard kills:** after a SIGKILL, storage can hold repeated records. Always read through `rotation.iter_records` / `snapshot.load_records` (de-duplicating).
3. **Live reads:** reading while the collector writes is best-effort for the most recent rotation. Post-run reads are exact.
4. **`probe_windows.jsonl` is not rotated** (≈ 5 MB/h).
5. **Read-time de-duplication** keeps a set of record ids in memory (≈ 100 bytes each; ~1 M records ≈ 100 MB per file for very long runs). Bounded windowed de-duplication can be added if needed.
6. **No deletion:** compressed segments are never deleted automatically; disk-space management of finished runs stays manual.
7. **Historical files** were not compressed or rewritten, as required.

## 5. Examples

`results/rotation/examples/`:
- `telemetry.000001.jsonl.gz`: a real compressed segment (3,833 records, ratio 22.2);
- `telemetry.000001.first5.decompressed.jsonl`: its first 5 records, decompressed;
- `telemetry.active.first5.plain.jsonl`: first 5 records of the uncompressed active file;
- `manifest_entries_telemetry.000001.json`: rotated / compressed / verified / plain_removed entries with the sha256.
