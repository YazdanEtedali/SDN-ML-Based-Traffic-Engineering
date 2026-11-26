"""Expanded dataset matrix v2 (approved 2026-11-16): 60 runs x 90 s, episode schedule, 4 seeds.

  python3 -B dataset/matrix_v2.py --out dataset/config/plan_v2.json [--calibration]

Per assignment (MI, IL, LM) and target class (voip, bulk): 10 runs = 5 scenario types x 2:
  N normal, D controlled delay, L controlled loss, C underlay-specific congestion/capacity,
  X combined impairment/recovery.
Every impairment acts on the TARGET application's actual underlay (assignment[target]).
Episode timeline (offsets from traffic start, s): warm-up 0-10, baseline 10-20,
  ep1 20-35, recovery 35-45, ep2 45-60, recovery 60-70, ep3 70-85, recovery 85-90.
Severity per episode is 'moderate' (designed clearly below the SLA boundary) or 'severe'
(clearly above); order is seeded per run. Schedules are tier G (never features).
"""

import argparse
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'topology'))
import underlays as U  # noqa: E402

VERSION = 'matrix-v2-1'
DURATION = 90.0
EPISODES = [(20.0, 35.0), (45.0, 60.0), (70.0, 85.0)]
ASSIGNMENTS = {'MI': {'voip': 'M', 'bulk': 'I'}, 'IL': {'voip': 'I', 'bulk': 'L'}, 'LM': {'voip': 'L', 'bulk': 'M'}}
TYPES = ['N', 'D', 'L', 'C', 'X']
TYPE_NAME = {'N': 'normal', 'D': 'delay', 'L': 'loss', 'C': 'congestion_capacity', 'X': 'combined_recovery'}
SEED_PATTERN = [1, 2, 3, 4, 1, 2, 1, 2, 3, 4]       # 10 runs per combination: seeds 1,2 x3; 3,4 x2
BASE_RTT = {u: U.NOMINAL[u]['AB']['delay_ms'] + U.NOMINAL[u]['BA']['delay_ms'] for u in U.UNDERLAYS}
RTT_TARGET = {'moderate': 100.0, 'severe': 220.0}    # SLA 140 ms: -40 / +80 ms margin
LOSS = {'moderate': 0.003, 'severe': 0.04}           # SLA 1%: 0.3% / 4%
VOIP_WIRE_BYTES = 172 + 8 + 20 + 14                  # payload + UDP + IP + Ethernet


def voip_mbit(calls):
    return calls * 50 * VOIP_WIRE_BYTES * 8 / 1e6


def _delay(u, sev):
    extra = max(1.0, (RTT_TARGET[sev] - BASE_RTT[u]) / 2.0)
    return [('delay', {'underlay': u, 'dir': d, 'extra_ms': round(extra, 1)}) for d in ('AB', 'BA')]


def _loss(u, sev, dirs):
    return [('loss', {'underlay': u, 'dir': d, 'loss': LOSS[sev]}) for d in dirs]


def _congestion(u, sev, spec, target):
    """I: cross-traffic; L: capacity (approved trace range); M: capacity (HTB, validated mechanism)."""
    dem = spec['demand']
    if u == 'I':
        load = dem['bulk_mbit'] if spec['assignment']['bulk'] == 'I' else voip_mbit(dem['voip_calls'])
        mbit = 0.7 * (20.0 - load) if sev == 'moderate' else 1.15 * 20.0
        return [('cross_load', {'fraction': round(mbit / 20.0, 4), 'rate_mbit': round(mbit, 3)})]
    if u == 'L':
        ab, ba = (6.0, 3.0) if sev == 'moderate' else (3.0, 1.5)          # medium / low capacity
        return [('rate', {'underlay': 'L', 'dir': 'AB', 'rate_mbit': ab}),
                ('rate', {'underlay': 'L', 'dir': 'BA', 'rate_mbit': ba})]
    # M
    if target == 'bulk':
        r = 6.5 if sev == 'moderate' else round(0.5 * dem['bulk_mbit'], 3)
    else:
        v = voip_mbit(dem['voip_calls'])
        r = round(4.0 * v, 3) if sev == 'moderate' else round(0.6 * v, 3)
    return [('rate', {'underlay': 'M', 'dir': d, 'rate_mbit': r}) for d in ('AB', 'BA')]


def episode_actions(typ, u, sev, k, spec, target, rnd):
    if typ == 'D':
        return _delay(u, sev), 'delay_%s' % sev
    if typ == 'L':
        dirs = ('AB', 'BA') if sev == 'moderate' else rnd.choice([('AB',), ('AB', 'BA'), ('BA',)])
        return _loss(u, sev, dirs), 'loss_%s_%s' % (sev, ''.join(dirs))
    if typ == 'C':
        return _congestion(u, sev, spec, target), 'congestion_%s' % sev
    if typ == 'X':                     # three different combinations, seeded order
        combo = spec['_x_order'][k]
        if combo == 'dm_lm':
            return _delay(u, 'moderate') + _loss(u, 'moderate', ('AB', 'BA')), 'delay_moderate+loss_moderate'
        if combo == 'cs_dm':
            return _congestion(u, 'severe', spec, target) + _delay(u, 'moderate'), 'congestion_severe+delay_moderate'
        return _delay(u, 'severe') + _loss(u, 'moderate', ('AB', 'BA')), 'delay_severe+loss_moderate'
    return [], 'none'


def build_plan():
    runs = []
    for ci, (aname, asg) in enumerate(sorted(ASSIGNMENTS.items())):
        j = 0
        for ti, target in enumerate(('voip', 'bulk')):
            combo_idx = 2 * ci + ti
            order = [(t, rep) for rep in (0, 1) for t in TYPES]
            rot = SEED_PATTERN[2 * combo_idx % 10:] + SEED_PATTERN[:2 * combo_idx % 10]
            for (typ, rep), seed in zip(order, rot):
                calls = (2, 6)[j % 2]
                bulk = (2, 5, 8)[j % 3]
                j += 1
                u = asg[target]
                rid = 'v2-%s-%s%s-%s-c%d-r%d-s%d-k%d' % (typ, target[0].upper(), u, aname, calls, bulk, seed, rep)
                spec = {'run_id': rid, 'scenario_family': TYPE_NAME[typ], 'scenario_type': typ, 'seed': seed,
                        'target': {'class': target, 'underlay': u}, 'assignment': dict(asg),
                        'demand': {'voip_calls': calls, 'bulk_mbit': bulk}, 'duration_s': DURATION,
                        'matrix_version': VERSION}
                rnd = random.Random('%s|%d' % (rid, seed))
                sevs = ['moderate', 'severe', 'severe']
                rnd.shuffle(sevs)
                xo = ['dm_lm', 'cs_dm', 'ds_lm']
                rnd.shuffle(xo)
                spec['_x_order'] = xo
                sched, eps = [], []
                for k, (s, e) in enumerate(EPISODES):
                    acts, label = episode_actions(typ, u, sevs[k], k, spec, target, rnd)
                    eps.append({'k': k + 1, 'start_s': s, 'end_s': e, 'kind': label if typ != 'N' else 'none',
                                'severity': (sevs[k] if typ in 'DLC' else ('combined' if typ == 'X' else 'none'))})
                    for a, p in acts:
                        sched.append((s, a, p))
                    if acts:
                        if any(a == 'cross_load' for a, _ in acts):
                            sched.append((e, 'cross_load', {'fraction': 0.0, 'rate_mbit': 0.0}))
                        sched.append((e, 'nominal', {'underlay': u}))
                del spec['_x_order']
                spec['schedule'] = sched
                spec['episodes'] = eps
                validate(spec)
                runs.append(spec)
    return runs


def validate(spec):
    u = spec['target']['underlay']
    for t, a, p in spec['schedule']:
        if a == 'cross_load':
            assert u == 'I', spec['run_id']
        else:
            assert p['underlay'] == u, (spec['run_id'], a, p)          # impair only the target's underlay
        assert 'jitter' not in p
        if a == 'rate' and u == 'L':
            lo, hi = U.LTE_TRACE_RANGE_MBIT[p['dir']]
            assert lo <= p['rate_mbit'] <= hi, p
        if a == 'delay':
            assert p['extra_ms'] > 0
        if a == 'loss':
            assert 0 < p['loss'] < 1
        assert 0 <= t <= spec['duration_s']
    return True


def calibration_plan():
    """6 short-list runs covering all underlays and both classes (separate run ids, not part of the 60)."""
    pick = {('D', 'voip', 'M'), ('C', 'voip', 'I'), ('L', 'voip', 'L'),
            ('L', 'bulk', 'M'), ('C', 'bulk', 'L'), ('X', 'bulk', 'I')}
    out, seen = [], set()
    for r in build_plan():
        key = (r['scenario_type'], r['target']['class'], r['target']['underlay'])
        if key in pick and key not in seen:
            seen.add(key)
            c = json.loads(json.dumps(r))
            c['run_id'] = 'cal-' + r['run_id']
            c['calibration_of'] = r['run_id']
            out.append(c)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--calibration', action='store_true')
    a = ap.parse_args()
    plan = calibration_plan() if a.calibration else build_plan()
    with open(a.out, 'w') as f:
        json.dump({'version': VERSION, 'calibration': a.calibration, 'runs': plan}, f, indent=1)
    print('%d runs -> %s' % (len(plan), a.out))


if __name__ == '__main__':
    main()
