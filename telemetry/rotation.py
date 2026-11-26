"""Lossless rotation + gzip compression of append-only JSONL telemetry files (stdlib only).

Layout for an active file  <dir>/<name>.jsonl :
  <dir>/<name>.jsonl                   active, plain, always writable/readable
  <dir>/<name>.000001.jsonl            completed segment awaiting compression (plain)
  <dir>/<name>.000001.jsonl.gz.tmp     compression in progress (never read)
  <dir>/<name>.000001.jsonl.gz         compressed, verified segment
  <run>/rotation_manifest.jsonl        rotated / compressed / verified / plain_removed records

Guarantees:
  * rotation = flush + fsync + close + atomic rename + reopen; no record is rewritten;
  * compression runs in a background thread (zlib releases the GIL), never in the collection path;
  * a plain segment is removed ONLY after the .gz was fsynced, renamed, re-read and its decompressed
    bytes matched the plain bytes exactly (sha256 + line count); every removal is in the manifest;
  * recover() completes interrupted work after a crash and never deletes unverified data.
"""

import glob
import gzip
import hashlib
import json
import os
import queue
import re
import threading
import time

SEG_RE = re.compile(r'^(?P<base>.+)\.(?P<seq>\d{6})\.jsonl(?P<gz>\.gz)?$')


def _fsync_dir(d):
    fd = os.open(d, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _digest(chunks):
    h, n, size = hashlib.sha256(), 0, 0
    for c in chunks:
        h.update(c)
        n += c.count(b'\n')
        size += len(c)
    return h.hexdigest(), n, size


def _iter_file(path, opener=open, bs=1 << 20):
    with opener(path, 'rb') as f:
        while True:
            c = f.read(bs)
            if not c:
                return
            yield c


class Manifest:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def add(self, **rec):
        rec['t'] = time.time()
        with self.lock, open(self.path, 'a') as f:
            f.write(json.dumps(rec) + '\n')
            f.flush()
            os.fsync(f.fileno())


def compress_segment(seg, manifest, keep_plain=False, level=6, _crash_after_tmp=False):
    """Compress + verify one plain segment. Returns info dict. Never removes unverified data."""
    t0 = time.time()
    c0 = time.process_time()
    sha, lines, size = _digest(_iter_file(seg))
    gz, tmp = seg + '.gz', seg + '.gz.tmp'
    with open(seg, 'rb') as src, gzip.open(tmp, 'wb', compresslevel=level) as dst:
        while True:
            c = src.read(1 << 20)
            if not c:
                break
            dst.write(c)
    with open(tmp, 'rb') as f:
        os.fsync(f.fileno())
    if _crash_after_tmp:                     # test hook: simulate a crash before rename
        raise RuntimeError('simulated crash')
    os.replace(tmp, gz)
    _fsync_dir(os.path.dirname(seg) or '.')
    sha2, lines2, size2 = _digest(_iter_file(gz, gzip.open))
    ok = (sha2 == sha and lines2 == lines and size2 == size)
    info = {'segment': os.path.basename(seg), 'records': lines, 'bytes': size,
            'gz_bytes': os.path.getsize(gz), 'sha256': sha, 'verified': ok,
            'ratio': round(size / max(1, os.path.getsize(gz)), 2),
            'cpu_s': round(time.process_time() - c0, 3), 'wall_s': round(time.time() - t0, 3)}
    manifest.add(event='compressed', **info)
    if not ok:
        os.remove(gz)                         # keep the plain segment; report the failure
        manifest.add(event='verify_failed', segment=os.path.basename(seg))
        return info
    if not keep_plain:
        os.remove(seg)
        _fsync_dir(os.path.dirname(seg) or '.')
        manifest.add(event='plain_removed_after_verification', segment=os.path.basename(seg), sha256=sha)
    return info


class Compressor(threading.Thread):
    def __init__(self, manifest, keep_plain=False):
        super(Compressor, self).__init__(daemon=True)
        self.q, self.manifest, self.keep_plain = queue.Queue(), manifest, keep_plain
        self.done = []
        self.errors = []

    def run(self):
        while True:
            seg = self.q.get()
            if seg is None:
                return
            try:
                self.done.append(compress_segment(seg, self.manifest, self.keep_plain))
            except Exception as e:              # leave the plain segment for recover()
                self.errors.append((seg, str(e)))
                self.manifest.add(event='compress_error', segment=os.path.basename(seg), error=str(e))
            finally:
                self.q.task_done()

    def stop(self, timeout=60):
        self.q.put(None)
        self.join(timeout)


def segments(active_path):
    """Completed segments of an active file, ordered: [(seq, plain_path_or_None, gz_path_or_None)]."""
    d, name = os.path.split(active_path)
    base = name[:-len('.jsonl')]
    found = {}
    for p in glob.glob(os.path.join(d or '.', base + '.[0-9][0-9][0-9][0-9][0-9][0-9].jsonl*')):
        m = SEG_RE.match(os.path.basename(p))
        if not m or m.group('base') != base or p.endswith('.tmp'):
            continue
        e = found.setdefault(int(m.group('seq')), [None, None])
        e[1 if m.group('gz') else 0] = p
    return [(s, found[s][0], found[s][1]) for s in sorted(found)]


def recover(active_path, manifest, compressor=None, keep_plain=False):
    """Finish interrupted rotation/compression. Returns a list of actions taken."""
    d, name = os.path.split(active_path)
    base = name[:-len('.jsonl')]
    actions = []
    for tmp in glob.glob(os.path.join(d or '.', base + '.[0-9]*.jsonl.gz.tmp')):
        os.remove(tmp)                       # partial output; the plain segment still exists
        actions.append(('removed_partial_tmp', os.path.basename(tmp)))
        manifest.add(event='recover_removed_partial_tmp', file=os.path.basename(tmp))
    for seq, plain, gz in segments(active_path):
        if plain and gz:                     # crashed between rename and plain removal
            sha, n, size = _digest(_iter_file(plain))
            try:
                sha2, n2, size2 = _digest(_iter_file(gz, gzip.open))
            except (OSError, EOFError):
                sha2 = None
            if sha2 == sha:
                if not keep_plain:
                    os.remove(plain)
                    manifest.add(event='recover_plain_removed_after_verification',
                                 segment=os.path.basename(plain), sha256=sha)
                actions.append(('verified_existing_gz', os.path.basename(gz)))
            else:
                os.remove(gz)                # bad/partial gz: redo from the plain segment
                manifest.add(event='recover_bad_gz_removed', file=os.path.basename(gz))
                actions.append(('recompress', os.path.basename(plain)))
                (compressor.q.put(plain) if compressor else compress_segment(plain, manifest, keep_plain))
        elif plain:
            actions.append(('compress_pending', os.path.basename(plain)))
            (compressor.q.put(plain) if compressor else compress_segment(plain, manifest, keep_plain))
    return actions


class RotatingJsonl:
    """Append-only JSONL writer with rotation by age or size (same interface as a file: write)."""

    def __init__(self, active_path, manifest, compressor, rotate_s=600.0, rotate_bytes=50 << 20):
        self.path, self.manifest, self.comp = active_path, manifest, compressor
        self.rotate_s, self.rotate_bytes = rotate_s, rotate_bytes
        segs = segments(active_path)
        self.next_seq = (segs[-1][0] + 1) if segs else 1
        self._open()

    def _open(self):
        self.f = open(self.path, 'a', buffering=1)
        self.size = os.path.getsize(self.path)
        self.lines = 0
        if self.size:
            with open(self.path, 'rb') as f:
                self.lines = sum(c.count(b'\n') for c in iter(lambda: f.read(1 << 20), b''))
        self.t_open = time.time()

    def write(self, s):
        self.f.write(s)
        self.size += len(s)
        self.lines += s.count('\n')
        if self.size >= self.rotate_bytes or (self.lines and time.time() - self.t_open >= self.rotate_s):
            self.rotate()

    def rotate(self):
        if not self.lines:
            return None
        self.f.flush()
        os.fsync(self.f.fileno())
        self.f.close()
        seg = '%s.%06d.jsonl' % (self.path[:-len('.jsonl')], self.next_seq)
        os.replace(self.path, seg)
        _fsync_dir(os.path.dirname(self.path) or '.')
        self.manifest.add(event='rotated', file=os.path.basename(self.path), segment=os.path.basename(seg),
                          records=self.lines, bytes=self.size)
        self.next_seq += 1
        self._open()
        if self.comp is not None:
            self.comp.q.put(seg)
        return seg

    def flush(self):
        self.f.flush()

    def close(self):
        self.f.flush()
        os.fsync(self.f.fileno())
        self.f.close()


def _read_segment(plain, gz):
    """Lines of one segment. If the plain copy was removed after verified compression between
    listing and opening, fall back to the .gz (it always exists before the plain copy is removed)."""
    if plain:
        try:
            with open(plain) as f:
                return f.readlines()
        except FileNotFoundError:
            gz = gz or plain + '.gz'
    with gzip.open(gz, 'rt') as f:
        return f.readlines()


def iter_lines(active_path):
    """All lines of a rotated file family in write order: segments (gz or plain), then active.

    * A segment present both plain and compressed (interrupted cleanup) is read once (plain).
    * Safe against concurrent compression (plain copy vanishing -> its verified .gz is read).
    * Segments that appear while reading (concurrent rotation) are picked up before the active file.
    Reading while the collector writes is best-effort for the most recent rotation; after the
    collector has stopped, the result is exact."""
    last = 0
    while True:
        new = [x for x in segments(active_path) if x[0] > last]
        if not new:
            break
        for seq, plain, gz in new:
            for line in _read_segment(plain, gz):
                yield line
            last = seq
    if os.path.exists(active_path):
        with open(active_path) as f:
            for line in f:
                if line.endswith('\n'):        # skip a partial last line being written right now
                    yield line


def record_key(rec):
    """Identity used for de-duplication: collector 'rid', else Ryu raw 'seq' (stats/events)."""
    if 'rid' in rec:
        return rec['rid']
    if 'seq' in rec and ('kind' in rec or 'type' in rec):
        return ('seq', rec['seq'], rec.get('t_request', rec.get('t')))
    return None


def iter_records(path, dedupe=True):
    """Read JSON records from a plain/.gz file or a rotated family (given the active path).

    dedupe=True drops records whose identity (record_key) was already seen. The collector's storage
    is at-least-once across a hard kill (a cycle can be re-processed before its checkpoint); with
    deterministic ids this reader is exactly-once."""
    if path.endswith('.gz'):
        def lines():
            with gzip.open(path, 'rt') as f:
                for line in f:
                    yield line
        src = lines()
    else:
        src = iter_lines(path)
    seen = set()
    for line in src:
        if not line.strip():
            continue
        r = json.loads(line)
        if dedupe:
            k = record_key(r)
            if k is not None:
                if k in seen:
                    continue
                seen.add(k)
        yield r
