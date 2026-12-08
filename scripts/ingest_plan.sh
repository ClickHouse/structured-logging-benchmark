#!/bin/bash
# The ingestion measurement of version 2, in the order it was run. Each step is one call of ingest_test.py; the
# service must be running at the baseline size and otherwise idle. Logs: raw/ingest/run_<step>.log.
#
#   1  Native files, first run of the three main cases
#   2  control: the same two inserts from the tables inside the service (the input of version 1)
#   3  control: the same two inserts from Parquet files with the same rows, order and slices
#   4  Native files, second run of the three main cases
#   5  Native files, the two cases without indexes
#
# The controls sit between the two Native runs, so a drift of the service during the session would show up as a
# difference between run 1 and run 2 of the same case.
set -u
cd "$(dirname "$0")/.."
mkdir -p raw/ingest
step() {
  local name="$1"; shift
  python3 scripts/ingest_test.py run "$@" > "raw/ingest/run_${name}.log" 2>&1
  local rc=$?
  echo "INGEST-EXIT ${name} ${rc}" >> "raw/ingest/run_${name}.log"
  [ $rc -eq 0 ] || exit $rc
}
step 1_native_r1        --input native  --cases unstructured,structured,structured_parse --reps 1 --first-rep 1
step 2_control_tables   --input tables  --cases unstructured,structured                  --reps 1 --first-rep 1
step 3_control_parquet  --input parquet --cases unstructured,structured                  --reps 1 --first-rep 1
step 4_native_r2        --input native  --cases unstructured,structured,structured_parse --reps 1 --first-rep 2
step 5_native_noindex   --input native  --cases unstructured_noindex,structured_noindex  --reps 1 --first-rep 1
python3 scripts/ingest_test.py summary > raw/ingest/summary.log 2>&1
