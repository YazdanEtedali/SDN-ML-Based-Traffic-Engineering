"""Run-level splits: every sample of a run goes to exactly one partition (no adjacent-window leakage)."""

from ds_schema import LeakageError


def assign_split(run_cfg, cfg):
    fam = run_cfg.get('scenario_family')
    if fam in cfg.get('held_out_families', []):
        return 'test_heldout_family'
    return cfg['split_by_seed'].get(str(run_cfg.get('seed')), 'unassigned')


def check_run_separation(samples):
    """Raise if any run_id appears in more than one split."""
    seen = {}
    for s in samples:
        prev = seen.setdefault(s['run_id'], s['split'])
        if prev != s['split']:
            raise LeakageError('run %s appears in splits %s and %s' % (s['run_id'], prev, s['split']))
    return {k: v for k, v in seen.items()}
