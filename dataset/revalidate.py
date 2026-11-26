#!/usr/bin/python3
"""Re-run run-level validation on existing run directories after an acceptance-rule change (no root).

Nothing is re-executed; the recorded files are re-checked with the current validate_run().
  * every directory: manifest must verify (recorded files unchanged since the run)
  * a run whose status is 'failed' with no runner error and whose checks now all pass is promoted to
    'validated'; the previous status, failed checks, date and reason are appended to
    run_status.json['revalidation'] (run_status.json is outside the manifest, so the manifest stays valid)
  * already-validated runs are only re-checked and reported, never modified
  * any other status (interrupted, incomplete_storage, runner error) is never promoted

  python3 -B dataset/revalidate.py --reason "..." [--apply] RUN_DIR [RUN_DIR ...]
Without --apply it is a dry run.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_validation as RV  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('runs', nargs='+')
    ap.add_argument('--reason', required=True)
    ap.add_argument('--apply', action='store_true')
    a = ap.parse_args()
    bad = 0
    for rd in a.runs:
        name = os.path.basename(os.path.abspath(rd))
        st = RV.read_json(os.path.join(rd, 'run_status.json')) or {}
        m_ok, m_detail = RV.verify_manifest(rd)
        ok, checks = RV.validate_run(rd)
        failed = [c['check'] for c in checks if not c['ok']]
        old = st.get('status')
        if not m_ok:
            verdict = 'MANIFEST FAIL (%s)' % m_detail
        elif old == RV.ACCEPTED:
            verdict = 'still validated' if ok else 'WOULD FAIL NOW %s' % failed
        elif old == 'failed' and st.get('error') is None and ok:
            verdict = 'PROMOTE failed -> validated'
            if a.apply:
                st.setdefault('revalidation', []).append({
                    'time': time.time(), 'reason': a.reason, 'previous_status': old,
                    'previous_failed_checks': [c['check'] for c in st.get('validation', []) if not c['ok']]})
                st['status'] = RV.ACCEPTED
                st['validation'] = checks
                RV.write_json(os.path.join(rd, 'run_status.json'), st)
                verdict += ' (applied)'
        else:
            verdict = 'unchanged (%s, error %s, failing %s)' % (old, st.get('error'), failed)
        bad += verdict.startswith(('MANIFEST', 'WOULD'))
        print('%-36s %s' % (name, verdict))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
