#!/bin/bash
# Resource sweep: for each size given (GiB per replica), resize the stopped service, then measure the ten structured
# queries with the same protocol as the baseline (restart, then every cache emptied, then the runs). The unstructured baseline is not measured again.
#   scripts/sweep.sh 16 8 12 24
# Works on the dataset named by BENCH_DATASET (scripts/dataset.py; default: the 68-million-row run).
# Logs: raw/results/logs/sweep_<size>g.log in the dataset's folder. Stops at the first failure.
set -u
cd "$(dirname "$0")/.."
LOGS="$(python3 -c 'import sys; sys.path.insert(0, "scripts"); import dataset; print(dataset.ROOT)')/raw/results/logs" || exit 2
mkdir -p "$LOGS"
for size in "$@"; do
  {
    python3 scripts/bench.py resize --size "$size" &&
    python3 scripts/bench.py run --size "$size" --tag sweep --reps structured --clear-caches
  } > "$LOGS/sweep_${size}g.log" 2>&1
  rc=$?
  echo "SWEEP-EXIT $size $rc" >> "$LOGS/sweep_${size}g.log"
  [ $rc -eq 0 ] || exit $rc
done
