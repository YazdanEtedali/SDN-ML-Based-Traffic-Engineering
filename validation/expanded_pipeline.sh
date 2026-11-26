#!/bin/bash
# Expanded dataset v2 root pipeline (interactive sudo; no password anywhere):
#   sudo bash validation/expanded_pipeline.sh <run_deadline_epoch> [all|cal|matrix]
# G1 runner integration  G2 regression 55/49/32/15  G3 calibration (6 runs) + automated gate
# G4 60-run matrix (sequential; no run starts that cannot finish before <run_deadline_epoch>)
set -u
ROOT=/home/yazdan/Downloads/mpls
PY=/usr/bin/python3
DL=${1:?run deadline epoch required}
MODE=${2:-all}
TS=$(date +%Y%m%d_%H%M%S)
OUT=$ROOT/results/expanded_v2/$TS
mkdir -p "$OUT"
SUM=$OUT/summary.txt
THR=$ROOT/dataset/config/sla_thresholds_v2.json
say() { echo "$*" | tee -a "$SUM"; }
fin() { if [ -n "${SUDO_UID:-}" ]; then chown -R "$SUDO_UID:$SUDO_GID" "$ROOT/results" "$ROOT/dataset/raw" 2>/dev/null; fi; say "=== end $(date +%T): $1"; exit "$2"; }
if [ "$(id -u)" != "0" ]; then echo "run with sudo"; exit 1; fi
say "=== expanded v2 pipeline $TS mode=$MODE start $(date +%T); run deadline $(date -d @${DL%.*} +%T)"
say "free bytes at start: $(df -B1 --output=avail / | tail -1)"

if [ "$MODE" = "all" ]; then
  say "=== G1 runner integration ($(date +%T))"
  $PY -B $ROOT/validation/runner_integration.py > "$OUT/runner_integration.log" 2>&1; rc=$?
  grep -E "^Report:|^Overall:|\[FAIL\]" "$OUT/runner_integration.log" | tee -a "$SUM"
  [ $rc -ne 0 ] && fin "G1 FAILED (rc=$rc)" 10
  say "=== G2 regression ($(date +%T))"
  bash $ROOT/validation/run_regression.sh > "$OUT/regression.log" 2>&1
  grep -E "^Summary:|Overall|FAIL|ABORT" "$OUT/regression.log" | tee -a "$SUM"
  for want in "Overall: 55/55 checks PASS" "Overall: 49/49 PASS" "Overall: 32/32 PASS" "Overall: 15/15 PASS"; do
    grep -qF "$want" "$OUT/regression.log" || fin "G2 FAILED: missing '$want'" 20
  done
fi

if [ "$MODE" = "all" ] || [ "$MODE" = "cal" ]; then
  say "=== G3 calibration ($(date +%T))"
  CAL=$ROOT/dataset/raw/v2_calibration
  $PY -B $ROOT/dataset/runner.py --plan-file $ROOT/dataset/config/plan_v2_calibration.json --out $CAL \
      --thresholds $THR --deadline $DL > "$OUT/calibration_runs.log" 2>&1
  grep -E "=== |DEADLINE|REFUSED|STORAGE C" "$OUT/calibration_runs.log" | tee -a "$SUM"
  if [ -n "${SUDO_UID:-}" ]; then chown -R "$SUDO_UID:$SUDO_GID" "$CAL"; fi
  LATEST=$(ls -d $CAL/cal-*__a* | sort -t_ -k3 | awk -F'__a' '{print $1}' | sort -u | while read r; do ls -d ${r}__a* | tail -1; done)
  $PY -B $ROOT/validation/calibration_gate.py --runs $LATEST --out "$OUT/calibration" > "$OUT/calibration_gate.log" 2>&1; rc=$?
  grep -E "\[(PASS|FAIL)\]|Calibration gate" "$OUT/calibration_gate.log" | cut -c1-400 | tee -a "$SUM"
  [ $rc -ne 0 ] && fin "G3 calibration gate FAILED; matrix NOT started" 30
fi

if [ "$MODE" = "all" ] || [ "$MODE" = "cal" ] || [ "$MODE" = "matrix" ]; then
  say "=== G4 matrix: 60 runs ($(date +%T))"
  $PY -B $ROOT/dataset/runner.py --plan-file $ROOT/dataset/config/plan_v2.json --out $ROOT/dataset/raw/v2 \
      --thresholds $THR --deadline $DL > "$OUT/matrix.log" 2>&1; rc=$?
  grep -E "=== [^R]|DEADLINE|REFUSED|STORAGE (W|C)|SKIP" "$OUT/matrix.log" | cut -c1-300 | tee -a "$SUM"
  say "G4 runner rc=$rc"
fi
say "free bytes at end: $(df -B1 --output=avail / | tail -1)"
pgrep -af 'ryu-manager|collector.py|probe.py|traffic/|mininet:' | grep -v pgrep | tee -a "$SUM" || say "(no leftover processes)"
fin "OK" 0
