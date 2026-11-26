#!/bin/bash
# Root regression suites (run by the user; no password is ever passed on the command line):
#   sudo bash /home/yazdan/Downloads/mpls/validation/run_regression.sh
# Runs: topology (55), telemetry (49), policy resync (32), rotation/compression (15), each against a
# fresh Ryu instance with its own policy state file. Takes about 12-15 minutes.
# Output: results/regression/<ts>/summary.txt (+ per-suite console logs).
set -u
ROOT=/home/yazdan/Downloads/mpls
PY=/usr/bin/python3
RYU=/home/yazdan/.local/bin/ryu-manager
TS=$(date +%Y%m%d_%H%M%S)
OUT=$ROOT/results/regression/$TS
mkdir -p "$OUT"
SUM=$OUT/summary.txt

if [ "$(id -u)" != "0" ]; then echo "run with sudo"; exit 1; fi
if ss -ltn | grep -qE '127.0.0.1:(6653|8080) '; then echo "ABORT: a controller is already listening on 6653/8080"; exit 2; fi
if [ -n "$(ovs-vsctl list-br)" ]; then echo "ABORT: OVS bridges exist (run: sudo /usr/local/bin/mn -c)"; exit 2; fi

# Storage preflight (refuses below the configured safe minimum; never deletes anything)
if ! $PY -B - <<EOF
import sys; sys.path.insert(0, '$ROOT/telemetry')
from storage_monitor import StorageMonitor, InsufficientStorage
try:
    StorageMonitor('$ROOT', None).preflight('regression suites')
except InsufficientStorage:
    sys.exit(1)
EOF
then echo "ABORT: insufficient storage (see results/storage_monitor.log)" | tee -a "$SUM"; exit 3; fi

start_ryu() {   # $1 = suite name
  SDWAN_POLICY_FILE=$OUT/policy_state_$1.json setsid $PY $RYU --ofp-listen-host 127.0.0.1 --ofp-tcp-listen-port 6653 \
    --wsapi-host 127.0.0.1 --wsapi-port 8080 $ROOT/controller/sdwan_controller.py > "$OUT/ryu_$1.log" 2>&1 < /dev/null &
  RYU_PID=$!
  for i in $(seq 1 40); do curl -s http://127.0.0.1:8080/sdwan/state > /dev/null && return 0; sleep 0.5; done
  echo "Ryu did not start for $1" | tee -a "$SUM"; return 1
}
stop_ryu() { kill "$RYU_PID" 2>/dev/null; wait "$RYU_PID" 2>/dev/null; sleep 1; }

run_suite() {   # $1 name, $2 script, $3 needs external ryu (1/0)
  echo "=== $1 ($(date +%T))" | tee -a "$SUM"
  if [ "$3" = "1" ]; then start_ryu "$1" || return; fi
  $PY -B "$2" > "$OUT/console_$1.log" 2>&1
  echo "exit=$?" >> "$SUM"
  grep -E "Overall|Report:|Results:" "$OUT/console_$1.log" | tee -a "$SUM"
  grep -E "\[FAIL" "$OUT/console_$1.log" | tee -a "$SUM"
  if [ "$3" = "1" ]; then stop_ryu; fi
  if [ -n "$(ovs-vsctl list-br)" ]; then echo "WARNING: bridges left after $1" | tee -a "$SUM"; fi
}

run_suite topology  $ROOT/topology/validate_topology.py        1
run_suite telemetry $ROOT/validation/telemetry_validation.py   1
run_suite resync    $ROOT/validation/resync_validation.py      0
run_suite rotation  $ROOT/validation/rotation_validation.py    1

echo "=== done ($(date +%T)); leftover processes:" | tee -a "$SUM"
pgrep -af 'ryu-manager|collector.py|probe.py|iperf3|mininet:' | grep -v pgrep | tee -a "$SUM" || echo "(none)" | tee -a "$SUM"
if [ -n "${SUDO_UID:-}" ]; then chown -R "$SUDO_UID:$SUDO_GID" "$ROOT/results"; fi
echo "Summary: $SUM"
