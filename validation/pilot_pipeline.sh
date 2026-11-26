#!/bin/bash
# Root pipeline for the dataset pilot. No password is ever passed: start it with an interactive sudo prompt
#   sudo bash /home/yazdan/Downloads/mpls/validation/pilot_pipeline.sh [all|tests|pilot]
# Gates (each must pass before the next starts):
#   G1 runner integration test on the real topology (validation/runner_integration.py, ~8 min)
#   G2 root regression suites: topology 55, telemetry 49, resync 32, rotation 15 (~10 min)
#   G3 the 12-run pilot (dataset/runner.py --plan pilot, ~45 min), sequential, resumable
# Summary: results/pilot_pipeline/<ts>/summary.txt
set -u
ROOT=/home/yazdan/Downloads/mpls
PY=/usr/bin/python3
MODE=${1:-all}
TS=$(date +%Y%m%d_%H%M%S)
OUT=$ROOT/results/pilot_pipeline/$TS
mkdir -p "$OUT"
SUM=$OUT/summary.txt
say() { echo "$*" | tee -a "$SUM"; }
fin() { if [ -n "${SUDO_UID:-}" ]; then chown -R "$SUDO_UID:$SUDO_GID" "$ROOT/results" "$ROOT/dataset/raw" 2>/dev/null; fi; say "=== end $(date +%T): $1"; exit "$2"; }

if [ "$(id -u)" != "0" ]; then echo "run with sudo"; exit 1; fi
say "=== pilot pipeline $TS mode=$MODE (started $(date +%T))"
df -B1 --output=avail / | tail -1 | xargs -I{} echo "free bytes at start: {}" | tee -a "$SUM"

if [ "$MODE" = "all" ] || [ "$MODE" = "tests" ]; then
  say "=== G1 runner integration ($(date +%T))"
  $PY -B $ROOT/validation/runner_integration.py > "$OUT/runner_integration.log" 2>&1
  rc=$?
  grep -E "^Report:|^Overall:|\[FAIL\]" "$OUT/runner_integration.log" | tee -a "$SUM"
  if [ $rc -ne 0 ]; then fin "G1 FAILED (rc=$rc); pilot NOT started" 10; fi

  say "=== G2 regression suites ($(date +%T))"
  bash $ROOT/validation/run_regression.sh > "$OUT/regression.log" 2>&1
  grep -E "^Summary:|Overall|FAIL|ABORT|WARNING" "$OUT/regression.log" | tee -a "$SUM"
  ok=1
  for want in "Overall: 55/55 checks PASS" "Overall: 49/49 PASS" "Overall: 32/32 PASS" "Overall: 15/15 PASS"; do
    grep -qF "$want" "$OUT/regression.log" || { say "missing: $want"; ok=0; }
  done
  if [ $ok -ne 1 ]; then fin "G2 FAILED; pilot NOT started" 20; fi
fi

if [ "$MODE" = "all" ] || [ "$MODE" = "pilot" ]; then
  say "=== G3 pilot: 12 runs ($(date +%T))"
  $PY -B $ROOT/dataset/runner.py --plan pilot --out $ROOT/dataset/raw/pilot > "$OUT/pilot.log" 2>&1
  rc=$?
  grep -E "=== |REFUSED|STORAGE|ABORT|SKIP" "$OUT/pilot.log" | tee -a "$SUM"
  if [ $rc -ne 0 ]; then fin "G3 pilot finished with failed/incomplete runs (rc=$rc)" 30; fi
fi
df -B1 --output=avail / | tail -1 | xargs -I{} echo "free bytes at end: {}" | tee -a "$SUM"
pgrep -af 'ryu-manager|collector.py|probe.py|traffic/|iperf3|mininet:' | grep -v pgrep | tee -a "$SUM" || say "(no leftover processes)"
fin "OK" 0
