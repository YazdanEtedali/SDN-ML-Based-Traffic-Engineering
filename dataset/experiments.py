"""Experiment matrix (PROPOSED) -> deterministic run specs and seeded impairment schedules.

Planning only: nothing here touches the network. A future runner will execute schedules with the
approved mechanisms (stage-2 netem delay/loss, netem slot, HTB rate, cross-traffic, link down/up).
"""

import itertools
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'topology'))
import underlays as U  # noqa: E402

DEFAULT_MATRIX = os.path.join(HERE, 'config', 'experiment_matrix.json')
ALLOWED_ACTIONS = {'delay', 'loss', 'rate', 'cross_load', 'link_down', 'link_up', 'nominal'}


def load_matrix(path=None):
    with open(path or DEFAULT_MATRIX) as f:
        return json.load(f)


def enumerate_runs(m, pilot=False):
    src = m['pilot'] if pilot else m
    fams = src['families'] if pilot else sorted(m['families'])
    runs = []
    for fam, (vu, bu), calls, bulk, seed in itertools.product(
            fams, src['assignments'], src['demand']['voip_calls'], src['demand']['bulk_mbit'], src['seeds']):
        rid = '%s-v%s-b%s-c%d-r%g-s%d' % (fam, vu, bu, calls, bulk, seed)
        runs.append({'run_id': rid, 'scenario_family': fam, 'seed': seed, 'assignment': {'voip': vu, 'bulk': bu},
                     'demand': {'voip_calls': calls, 'bulk_mbit': bulk}})
    return runs


def schedule(spec, m):
    """Seeded action list [(t_offset_s, action, params)] for one run. Ground truth (tier G)."""
    rnd = random.Random('%s|%d' % (spec['run_id'], spec['seed']))
    fam = m['families'][spec['scenario_family']]
    t0 = m['lead_in_s']
    dur = m['scenario_s']
    target = spec['assignment'][rnd.choice(['voip', 'bulk'])]
    acts = []
    name = fam['name']
    if name == 'gradual_degradation':
        steps = 10
        for i in range(steps + 1):
            t = t0 + i * fam['ramp_s'] / steps
            acts.append((t, 'delay', {'underlay': target, 'dir': 'AB',
                                      'extra_ms': fam['delay_ramp_ms'][0] + i * (fam['delay_ramp_ms'][1] - fam['delay_ramp_ms'][0]) / steps}))
    elif name in ('sudden_degradation', 'recovery'):
        hold = rnd.uniform(*m['families']['S2']['hold_s'])
        kind = rnd.choice(['delay', 'loss', 'rate'])
        p = {'underlay': target, 'dir': 'AB'}
        if kind == 'delay':
            p['extra_ms'] = m['families']['S2']['delay_step_ms']
        elif kind == 'loss':
            p['loss'] = m['families']['S2']['loss_step']
        else:
            p['rate_mbit'] = U.NOMINAL[target]['AB']['rate_mbit'] * m['families']['S2']['rate_step_fraction']
        acts.append((t0, kind, p))
        # DATASET_DESIGN.md §4.1: S2 step is "held 20-40 s", then nominal (fixed 2026-11-15; the
        # first implementation held it for the whole 90 s scenario period). S3 currently has the
        # same shape; its distinct definition is an open design item.
        acts.append((t0 + hold, 'nominal', {'underlay': target}))
    elif name == 'internet_congestion':
        t = t0
        while t < t0 + dur:
            acts.append((t, 'cross_load', {'fraction': round(rnd.uniform(*fam['cross_load_fraction']), 3)}))
            t += rnd.uniform(*fam['step_s'])
        acts.append((t0 + dur, 'cross_load', {'fraction': 0.0}))
    elif name == 'lte_capacity_variation':
        t = t0
        while t < t0 + dur:
            f = rnd.random()
            for d, key in (('AB', 'rate_ab_mbit'), ('BA', 'rate_ba_mbit')):
                lo, hi = fam[key]
                acts.append((t, 'rate', {'underlay': 'L', 'dir': d, 'rate_mbit': round(lo + f * (hi - lo), 2)}))
            t += rnd.uniform(*fam['step_s'])
        acts.append((t0 + dur, 'nominal', {'underlay': 'L'}))
    elif name == 'loss_episodes':
        t = t0
        while t < t0 + dur:
            on = rnd.uniform(*fam['on_s'])
            acts.append((t, 'loss', {'underlay': target, 'dir': rnd.choice(['AB', 'BA']),
                                     'loss': round(rnd.uniform(*fam['loss_on']), 3)}))
            acts.append((t + on, 'nominal', {'underlay': target}))
            t += on + rnd.uniform(*fam['off_s'])
    elif name == 'outage':
        down = rnd.uniform(*fam['down_s'])
        acts.append((t0, 'link_down', {'underlay': target}))
        acts.append((t0 + down, 'link_up', {'underlay': target}))
    elif name == 'mixed':
        sub = dict(spec, scenario_family='S2')
        acts += schedule(sub, m)
        acts += schedule(dict(spec, scenario_family='S4'), m)
    if name != 'normal':
        acts.append((t0 + dur, 'nominal', {'underlay': 'all'}))
    acts.sort(key=lambda a: a[0])
    validate_schedule(acts)
    return acts


def validate_schedule(acts):
    """Reject actions outside the approved mechanisms (no random per-packet jitter, delay > 0, LTE ranges)."""
    for t, a, p in acts:
        if a not in ALLOWED_ACTIONS:
            raise ValueError('action %s not allowed' % a)
        if 'jitter' in p or 'jitter_ms' in p:
            raise ValueError('random per-packet netem jitter is not allowed (D3)')
        if a == 'delay' and p.get('extra_ms', 0) < 0:
            raise ValueError('negative delay')
        if a == 'rate' and p.get('underlay') == 'L':
            lo, hi = {'AB': (3, 15), 'BA': (1.5, 7.5)}[p['dir']]
            if not lo <= p['rate_mbit'] <= hi:
                raise ValueError('LTE rate outside approved trace range')
        if a == 'loss' and not 0 <= p['loss'] <= 1:
            raise ValueError('loss out of range')
    return True
