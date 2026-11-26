"""Run-level validation and provenance for experiment runs (no root, no network).

A run directory (one attempt of one planned run) produced by dataset/runner.py:

  <out>/<run_id>__a<N>/
    run_config.json          run id, attempt, family, seed, assignment, demand, traffic window, hashes
    run_status.json          runner status: running | validated | failed | incomplete_storage | interrupted
    manifest.json            every file with size and sha256 (written last, before run_status)
    controller/              ryu.log, policy_state.json
    raw/, normalized/        collector output (telemetry.jsonl = tiers E/P/C/O; ground_truth.jsonl = tier G)
    collector_status.json    the collector's own status
    gt_app/                  tier L: voip_packets.jsonl.gz, voip_summary.json, bulk_rx.jsonl, logs
    gt_scenario/             tier G: schedule.json, actions.jsonl, cross logs
    runner.log

validate_run() checks that the run was EXECUTED AND RECORDED correctly. It never looks at SLA
outcomes: a run full of violations is as valid as a run without any.
"""

import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'telemetry'))
from rotation import iter_records  # noqa: E402

DEFAULT_RUNNER_CONFIG = os.path.join(HERE, 'config', 'runner_config.json')
ACCEPTED = 'validated'
REQUIRED_RUN_CONFIG = ('run_id', 'attempt', 'scenario_family', 'seed', 'assignment', 'demand', 'duration_s',
                       'traffic_start', 'traffic_end', 'thresholds', 'matrix')


def load_runner_config(path=None):
    with open(path or DEFAULT_RUNNER_CONFIG) as f:
        return json.load(f)


def sha256_file(path, bufsize=1 << 20):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(bufsize), b''):
            h.update(b)
    return h.hexdigest()


def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip()]


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(obj, f, indent=1, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def dir_bytes(path):
    n = 0
    for dp, _, fs in os.walk(path):
        for f in fs:
            try:
                n += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return n


def write_manifest(run_dir):
    files = []
    for dp, _, fs in os.walk(run_dir):
        for f in sorted(fs):
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, run_dir)
            if rel in ('manifest.json', 'run_status.json') or rel.endswith('.tmp'):
                continue
            files.append({'file': rel, 'bytes': os.path.getsize(p), 'sha256': sha256_file(p)})
    files.sort(key=lambda x: x['file'])
    m = {'run_dir': os.path.basename(os.path.abspath(run_dir)), 'files': files,
         'total_bytes': sum(x['bytes'] for x in files)}
    write_json(os.path.join(run_dir, 'manifest.json'), m)
    return m


def verify_manifest(run_dir):
    m = read_json(os.path.join(run_dir, 'manifest.json'))
    if not m:
        return False, 'manifest missing'
    for x in m['files']:
        p = os.path.join(run_dir, x['file'])
        if not os.path.exists(p):
            return False, 'missing file %s' % x['file']
        if os.path.getsize(p) != x['bytes'] or sha256_file(p) != x['sha256']:
            return False, 'changed file %s' % x['file']
    return True, '%d files verified' % len(m['files'])


def run_status(run_dir):
    return (read_json(os.path.join(run_dir, 'run_status.json')) or {}).get('status')


def is_accepted(run_dir):
    """Validated status AND unchanged files (manifest). Used for resume and by the builder."""
    if run_status(run_dir) != ACCEPTED:
        return False
    return verify_manifest(run_dir)[0]


def validate_run(run_dir, rcfg=None):
    """Return (ok, checks) where checks = [{check, ok, detail}]. Pure function of the run directory."""
    rcfg = rcfg or load_runner_config()
    acc = rcfg['acceptance']
    checks = []

    def chk(name, ok, detail=''):
        checks.append({'check': name, 'ok': bool(ok), 'detail': detail})
        return ok

    rc = read_json(os.path.join(run_dir, 'run_config.json'))
    if not chk('run_config present and complete', rc and all(k in rc for k in REQUIRED_RUN_CONFIG),
               'missing keys %s' % ([k for k in REQUIRED_RUN_CONFIG if k not in (rc or {})])):
        return False, checks
    ts, te, dur = rc['traffic_start'], rc['traffic_end'], rc['duration_s']
    chk('traffic window consistent', ts and te and abs((te - ts) - dur) < 1e-3, '%s..%s (%s s)' % (ts, te, dur))
    cs = read_json(os.path.join(run_dir, 'collector_status.json')) or {}
    chk('collector completed', cs.get('status') == 'completed', 'collector status %s' % cs.get('status'))

    # ---- telemetry (features side)
    tel = os.path.join(run_dir, 'normalized', 'telemetry.jsonl')
    probes = {u: set() for u in 'MIL'}        # recorded windows: valid, or all probes sent and none returned
    probes_valid = {u: set() for u in 'MIL'}
    pol = {'voip': [0, 0], 'bulk': [0, 0]}
    n_tel = 0
    schema_bad = 0
    exists = os.path.exists(tel) or os.path.exists(tel + '.gz') or os.path.isdir(os.path.dirname(tel))
    if exists:
        for r in iter_records(tel):
            n_tel += 1
            if r.get('schema') != 1:
                schema_bad += 1
            if r.get('tier') == 'G':
                schema_bad += 1
            e = r.get('entity', {})
            if r.get('kind') != 'sample' or r.get('t_end') is None or not ts <= r['t_end'] <= te:
                continue
            if r['source'] == 'probe' and (r.get('valid') or (r.get('missing_reason') == 'no_replies'
                                                              and (r.get('values') or {}).get('sent'))):
                # A no_replies window with probes sent is a recorded 100% loss measurement, not a gap.
                probes[e['underlay']].add(int(r['t_start']))
                if r.get('valid'):
                    probes_valid[e['underlay']].add(int(r['t_start']))
            elif r['source'] == 'controller' and e.get('item') == 'policy' and e.get('class') in pol:
                v = r['values']
                want = rc['assignment'][e['class']]
                p = pol[e['class']]
                p[0] += 1
                p[1] += int(bool(v.get('policy_applied')) and v.get('applied_underlay_sA') == want
                            and v.get('applied_underlay_sB') == want)
    chk('telemetry present, schema 1, no tier G in feature file', n_tel > 0 and schema_bad == 0,
        '%d records, %d bad' % (n_tel, schema_bad))
    for u in 'MIL':
        chk('probe windows %s' % u, len(probes[u]) >= acc['probe_min_window_fraction'] * dur,
            '%d of %d s recorded (%d with replies)' % (len(probes[u]), dur, len(probes_valid[u])))
        # guard: a dead echo responder would record only no_replies windows
        chk('probe replies %s' % u, len(probes_valid[u]) >= acc.get('probe_min_valid_fraction', 0.5) * dur,
            '%d of %d s with replies' % (len(probes_valid[u]), dur))
    for c, (n, okn) in pol.items():
        chk('policy %s=%s applied on both edges' % (c, rc['assignment'][c]),
            n >= acc['policy_min_record_fraction'] * dur and okn == n, '%d/%d records match' % (okn, n))

    # ---- VoIP ground truth
    vs = read_json(os.path.join(run_dir, 'gt_app', 'voip_summary.json'))
    vp = os.path.join(run_dir, 'gt_app', 'voip_packets.jsonl.gz')
    if chk('voip ground truth present', vs and os.path.exists(vp)):
        exp = rc['demand']['voip_calls'] * rc.get('voip_pps', 50) * dur
        for d in ('AB', 'BA'):
            x = vs['directions'][d]
            chk('voip %s sent >= %.0f%% of %d' % (d, 100 * acc['voip_min_sent_fraction'], exp),
                x['sent'] >= acc['voip_min_sent_fraction'] * exp, 'sent %d' % x['sent'])
            chk('voip %s accounting consistent' % d, x['rx_without_tx'] == 0 and x['timestamp_mismatch'] == 0
                and x['received'] <= x['sent'], json.dumps(x))
    # ---- Bulk ground truth (receiver side)
    bp = os.path.join(run_dir, 'gt_app', 'bulk_rx.jsonl')
    bs = [(r['t'], r['rx_payload_bytes']) for r in iter_records(bp)] if os.path.exists(bp) else []
    inside = [s for s in bs if ts <= s[0] <= te]
    period = 0.1
    chk('bulk receiver samples cover the traffic period', len(inside) >= acc['bulk_min_sample_coverage'] * dur / period,
        '%d samples, expected %d' % (len(inside), dur / period))
    chk('bulk cumulative counter monotonic and > 0',
        bs and all(b[1] >= a[1] for a, b in zip(bs, bs[1:])) and bs[-1][1] > 0,
        'final %s bytes' % (bs[-1][1] if bs else None))
    src = read_json(os.path.join(run_dir, 'gt_app', 'bulk_source.json')) or {}
    chk('bulk source ran the full period', src.get('event') == 'source_stop' and not src.get('interrupted'),
        json.dumps({k: src.get(k) for k in ('event', 'interrupted', 'offered_mbit', 'debt_dropped_bytes')}))

    # ---- scenario
    sched = read_json(os.path.join(run_dir, 'gt_scenario', 'schedule.json')) or []
    ap = os.path.join(run_dir, 'gt_scenario', 'actions.jsonl')
    acts = read_lines(ap)
    late = [a for a in acts if a.get('lateness_s', 0) > acc['action_max_lateness_s']]
    chk('all scenario actions applied on time', len(acts) == len(sched) and all(a.get('rc') == 0 for a in acts)
        and not late, '%d planned, %d applied, %d failed, %d late' % (
            len(sched), len(acts), sum(a.get('rc') != 0 for a in acts), len(late)))
    if any(a[1] == 'cross_load' for a in sched):
        cl = os.path.join(run_dir, 'gt_scenario', 'cross_tx.jsonl')
        steps = read_lines(cl)
        steps = [s for s in steps if 't_planned' in s]
        lat = max([s['t_applied'] - s['t_planned'] for s in steps] or [99])
        chk('cross-traffic schedule followed', len(steps) == sum(a[1] == 'cross_load' for a in sched)
            and lat <= acc['action_max_lateness_s'], '%d steps, max lateness %.3f s' % (len(steps), lat))

    # ---- environment
    st = read_json(os.path.join(run_dir, 'run_status.json')) or {}
    cl = st.get('cleanup') or {}
    chk('environment clean after the run', cl.get('clean') is True, json.dumps(cl)[:300])
    chk('storage never critical', (st.get('storage') or {}).get('worst_level') != 'CRITICAL',
        json.dumps(st.get('storage'))[:200])
    return all(c['ok'] for c in checks), checks
