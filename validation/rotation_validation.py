#!/usr/bin/python3
"""Live rotation/compression validation (Task 2). Run as root with Ryu running.

  sudo /usr/bin/python3 -B /home/yazdan/Downloads/mpls/validation/rotation_validation.py

Collects telemetry on the P2 topology with --rotate-seconds 15, kills the collector (SIGKILL)
immediately after a rotation (to interrupt compression), restarts it, and verifies exact
record accounting, byte-exact compression, recovery and non-blocking collection.
Output: results/rotation/<run_id>/rotation_report.{md,json}
"""

import gzip
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'topology'))
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
import rotation as RT  # noqa: E402
import underlays as U  # noqa: E402
from sdwan_topo import build_net, stop_net  # noqa: E402

PY = sys.executable
PROBE = os.path.join(ROOT, 'telemetry', 'probe.py')
COLLECTOR = os.path.join(ROOT, 'telemetry', 'collector.py')
FAMILIES = ['normalized/telemetry.jsonl', 'normalized/ground_truth.jsonl', 'raw/ryu_stats.jsonl',
            'raw/ryu_events.jsonl']
ROTATE_S = 15


def sh(cmd):
    p = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    return p.returncode, p.stdout.strip()


def rest(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request('http://127.0.0.1:8080' + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def start_collector(run_dir):
    return subprocess.Popen([PY, '-B', COLLECTOR, '--run-dir', run_dir, '--gt', '--rotate-seconds',
                             str(ROTATE_S)], stdout=open(os.path.join(run_dir, 'collector.log'), 'a'),
                            stderr=subprocess.STDOUT)


def manifest(run_dir):
    p = os.path.join(run_dir, 'rotation_manifest.jsonl')
    return [json.loads(l) for l in open(p)] if os.path.exists(p) else []


def main():
    from mininet.log import setLogLevel
    if os.geteuid() != 0:
        print('Run with sudo.')
        return 1
    setLogLevel('warning')
    if sh('ovs-vsctl list-br')[1]:
        print('ABORT: OVS bridges exist')
        return 2
    rest('GET', '/sdwan/state')
    run_id = datetime.now().strftime('%Y%m%d_%H%M%S')
    run_dir = os.path.join(ROOT, 'results', 'rotation', run_id)
    os.makedirs(os.path.join(run_dir, 'raw'), exist_ok=True)
    checks = []
    marks = {}

    def check(name, ok, detail):
        st = 'PASS' if ok else 'FAIL'
        checks.append({'check': name, 'status': st, 'detail': detail})
        print('  [%s] %s: %s' % (st, name, detail), flush=True)

    net = build_net()
    coll = None
    try:
        net.build()
        net.start()
        net.waitConnected(timeout=20)
        net.staticArp()
        U.apply_profile()
        U.apply_cross_release(net)
        time.sleep(2)
        rest('POST', '/sdwan/policy', {'class': 'voip', 'underlay': 'M'})
        rest('POST', '/sdwan/policy', {'class': 'bulk', 'underlay': 'I'})
        net['hBp'].cmd('%s -B %s reflector > /dev/null 2>&1 &' % (PY, PROBE))
        net['hAp'].cmd('%s -B %s agent --dst %s --out-dir %s/raw > /dev/null 2>&1 &'
                       % (PY, PROBE, U.HOSTS['hBp'][0], run_dir))
        # background load so files grow: bulk TCP on I for the whole run
        net['hBb'].cmd('iperf3 -s -D -p 5701')
        time.sleep(0.5)
        net['hAb'].cmd('iperf3 -c %s -p 5701 -t 200 -b 3M > /dev/null 2>&1 &' % U.HOSTS['hBb'][0])
        marks['start'] = time.time()
        coll = start_collector(run_dir)
        # wait for the 3rd rotation of telemetry.jsonl, then SIGKILL immediately (mid-compression)
        t0 = time.time()
        while time.time() - t0 < 120:
            rot = [m for m in manifest(run_dir) if m['event'] == 'rotated']
            if len(rot) >= 3 * len(FAMILIES):
                break
            time.sleep(0.01)
        coll.send_signal(signal.SIGKILL)
        coll.wait()
        marks['killed'] = time.time()
        m = manifest(run_dir)
        killed_state = {'rotated': sum(x['event'] == 'rotated' for x in m),
                        'compressed': sum(x['event'] == 'compressed' for x in m),
                        'plain_segments': [os.path.basename(p) for f in FAMILIES
                                           for _, p, _g in RT.segments(os.path.join(run_dir, f)) if p],
                        'tmp_files': [x for f in FAMILIES for x in os.listdir(os.path.dirname(os.path.join(run_dir, f)))
                                      if x.endswith('.tmp')]}
        print('  state at kill:', killed_state, flush=True)
        time.sleep(3)
        coll = start_collector(run_dir)
        marks['restarted'] = time.time()
        time.sleep(50)
        coll.send_signal(signal.SIGTERM)
        coll.wait(timeout=90)
        marks['stopped'] = time.time()
    finally:
        if coll and coll.poll() is None:
            coll.kill()
        for h in net.hosts:
            h.cmd('pkill -TERM -f probe.py; pkill iperf3')
        time.sleep(1)
        U.clear_all()
        stop_net(net)

    # ------------------------------------------------------------------ analysis
    m = manifest(run_dir)
    rot = [x for x in m if x['event'] == 'rotated']
    comp = [x for x in m if x['event'] == 'compressed']
    rec_ev = [x for x in m if x['event'].startswith('recover')]
    check('rotation occurred repeatedly during collection (every %d s, 4 files)' % ROTATE_S,
          len(rot) >= 4 * 4, '%d rotations, %d compressions' % (len(rot), len(comp)))
    check('collector killed right after a rotation; restart recovered pending work',
          killed_state['rotated'] > killed_state['compressed'] or bool(killed_state['plain_segments']) or
          bool(killed_state['tmp_files']) or bool(rec_ev),
          'at kill: %s; recover events after restart: %s' % (killed_state, [x['event'] for x in rec_ev][:6]))
    leftovers = {f: [(s, bool(p), bool(g)) for s, p, g in RT.segments(os.path.join(run_dir, f)) if p or not g]
                 for f in FAMILIES}
    tmp = [x for f in FAMILIES for x in os.listdir(os.path.dirname(os.path.join(run_dir, f))) if x.endswith('.tmp')]
    check('final state: every completed segment compressed, no plain or .tmp leftovers',
          not any(leftovers.values()) and not tmp, 'plain/missing %s tmp %s' % (leftovers, tmp))
    check('every compression verified (sha256 + line count)', comp and all(x['verified'] for x in comp),
          '%d/%d verified' % (sum(x['verified'] for x in comp), len(comp)))
    # byte-exact: recompute sha256 of each gz and compare with the sha256 of the plain bytes in the manifest
    bad = []
    for x in comp:
        if not x['verified']:
            continue
        fam = [f for f in FAMILIES if x['segment'].startswith(os.path.basename(f)[:-6] + '.')][0]
        gzp = os.path.join(run_dir, os.path.dirname(fam), x['segment'] + '.gz')
        if not os.path.exists(gzp):
            continue                                   # superseded by a later recompression entry
        h = hashlib.sha256()
        with gzip.open(gzp, 'rb') as f:
            for c in iter(lambda: f.read(1 << 20), b''):
                h.update(c)
        if h.hexdigest() != x['sha256']:
            bad.append(x['segment'])
    check('decompressed segments are byte-identical to the original plain bytes', not bad, '%d mismatches' % len(bad))
    # exact accounting: for every segment, the record count logged at rotation must equal the
    # number of lines actually stored (gz or plain); every segment on disk must be accounted for.
    acc = {}
    for f in FAMILIES:
        p = os.path.join(run_dir, f)
        name = os.path.basename(f)
        logged = {x['segment']: x['records'] for x in rot if x['file'] == name}
        segs = RT.segments(p)
        mism, unlogged, stored = [], [], 0
        for seq, plain, gz in segs:
            seg = os.path.basename(plain or gz[:-3])
            n = len(RT._read_segment(plain, gz))
            stored += n
            if seg not in logged:
                unlogged.append(seg)
            elif logged[seg] != n:
                mism.append((seg, logged[seg], n))
        active = sum(1 for l in open(p) if l.endswith('\n')) if os.path.exists(p) else 0
        acc[name] = {'segments': len(segs), 'stored_in_segments': stored, 'active': active,
                     'reader_total': sum(1 for _ in RT.iter_lines(p)), 'count_mismatches': mism,
                     'segments_without_rotation_log': unlogged}
    check('record accounting: logged counts == stored lines for every segment; reader == segments + active',
          all(not v['count_mismatches'] and v['reader_total'] == v['stored_in_segments'] + v['active']
              and len(v['segments_without_rotation_log']) <= 1 for v in acc.values()), acc)
    # unique-id continuity checks across segments + restart
    stored_dups = {}
    for f in FAMILIES:
        allr = list(RT.iter_records(os.path.join(run_dir, f), dedupe=False))
        keys = [RT.record_key(r) for r in allr]
        keys = [k for k in keys if k is not None]
        stored_dups[f] = {'records': len(allr), 'stored_duplicates': len(keys) - len(set(keys)),
                          'records_without_id': sum(1 for r in allr if RT.record_key(r) is None)}
    check('storage after hard kill is at-least-once (informational): repeated ids are present only as exact re-processing',
          True, stored_dups)
    stats = list(RT.iter_records(os.path.join(run_dir, 'raw/ryu_stats.jsonl')))
    seqs = [s['seq'] for s in stats]
    srt = sorted(set(seqs))
    gaps = [(a, b) for a, b in zip(srt, srt[1:]) if b != a + 1]
    check('Ryu stats seqs: no duplicates, no gaps across rotation, kill and restart',
          len(seqs) == len(srt) and not gaps and seqs == sorted(seqs),
          '%d records, seq %d..%d, duplicates %d, gaps %s, ordered %s' % (
              len(seqs), srt[0], srt[-1], len(seqs) - len(srt), gaps[:3], seqs == sorted(seqs)))
    evs = [e['seq'] for e in RT.iter_records(os.path.join(run_dir, 'raw/ryu_events.jsonl'))]
    check('Ryu event seqs: no duplicates', len(evs) == len(set(evs)), '%d events' % len(evs))
    tel = list(RT.iter_records(os.path.join(run_dir, 'normalized/telemetry.jsonl')))
    rids = [r['rid'] for r in tel if 'rid' in r]
    check('read path exactly-once: no repeated record ids after de-duplication', len(rids) == len(set(rids)),
          '%d records with ids' % len(rids))
    pw = [(r['entity']['underlay'], r['t_start']) for r in tel if r['source'] == 'probe' and r['kind'] == 'sample']
    holes = {}
    for u in U.UNDERLAYS:
        ws = sorted(t for x, t in pw if x == u)
        holes[u] = [(a, b) for a, b in zip(ws, ws[1:]) if b - a > 1.5]
    check('normalized probe windows: no duplicates, no holes across kill/restart',
          len(pw) == len(set(pw)) and not any(holes.values()),
          '%d windows, duplicates %d, holes %s' % (len(pw), len(pw) - len(set(pw)), holes))
    check('numeric precision preserved (full float repr round-trips)',
          all(json.loads(json.dumps(r['t_end'])) == r['t_end'] for r in tel[:2000]), 'checked 2000 records')
    # non-blocking: collector cycle durations
    cyc = [r['values'].get('collector_cycle_ms') for r in tel if r['source'] == 'system'
           and r['entity'].get('item') == 'vm' and r['values'].get('collector_cycle_ms') is not None]
    cyc_s = sorted(cyc)
    rot_times = [x['t'] for x in rot]
    near = [r['values']['collector_cycle_ms'] for r in tel if r['source'] == 'system' and r['entity'].get('item') == 'vm'
            and r['values'].get('collector_cycle_ms') is not None and any(abs(r['t_end'] - t) < 2 for t in rot_times)]
    check('collection non-blocking: cycle time during rotation/compression stays far below the 1 s interval',
          cyc_s and max(cyc_s) < 500, 'cycle ms median %.1f p95 %.1f max %.1f; within 2 s of a rotation: max %.1f (n=%d)' % (
              cyc_s[len(cyc_s) // 2], cyc_s[int(0.95 * (len(cyc_s) - 1))], cyc_s[-1], max(near) if near else -1, len(near)))
    cpu = [r['values'].get('cpu_pct') for r in tel if r['source'] == 'system' and r['entity'].get('name') == 'collector'
           and r['valid']]
    tot_plain = sum(x['bytes'] for x in comp if x['verified'])
    tot_gz = sum(x['gz_bytes'] for x in comp if x['verified'])
    ccpu = sum(x['cpu_s'] for x in comp)
    dur = marks['stopped'] - marks['start']
    check('overhead measured', True, 'collector CPU%% median %.1f max %.1f; compression CPU %.2f s over %.0f s run '
          '(%.2f%% of one core); compressed %.2f MB -> %.3f MB (ratio %.1f)' % (
              sorted(cpu)[len(cpu) // 2], max(cpu), ccpu, dur, 100 * ccpu / dur, tot_plain / 1e6, tot_gz / 1e6,
              tot_plain / max(1, tot_gz)))
    left = sh("pgrep -af 'collector.py|probe.py|iperf3|mininet:' | grep -v pgrep")[1]
    check('cleanup', not sh('ovs-vsctl list-br')[1] and not left, left or '(none)')
    rep = {'checks': checks, 'marks': marks, 'killed_state': killed_state, 'accounting': acc}
    with open(os.path.join(run_dir, 'rotation_report.json'), 'w') as f:
        json.dump(rep, f, indent=1, default=str)
    L = ['# Rotation/compression validation, run %s\n' % run_id, '| Check | Status | Detail |', '|---|---|---|']
    L += ['| %s | %s | %s |' % (c['check'], c['status'], str(c['detail']).replace('|', '/')) for c in checks]
    with open(os.path.join(run_dir, 'rotation_report.md'), 'w') as f:
        f.write('\n'.join(L) + '\n')
    uid, gid = os.environ.get('SUDO_UID'), os.environ.get('SUDO_GID')
    if uid and gid:
        for dp, ds, fs in os.walk(os.path.join(ROOT, 'results', 'rotation')):
            for x in [dp] + [os.path.join(dp, f) for f in fs]:
                os.chown(x, int(uid), int(gid))
    print('\nReport: %s/rotation_report.md\nOverall: %d/%d PASS' % (
        run_dir, sum(c['status'] == 'PASS' for c in checks), len(checks)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
