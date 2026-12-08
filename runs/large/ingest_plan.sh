#!/bin/bash
# Large run: the ingestion measurement, in the order it is run. It runs on the ingestion service (a second
# service with the configuration of the benchmark service, runs/large/ingest/.env) and is started on the client
# VM: bash runs/large/vm.sh run ingest_plan 'bash runs/large/ingest_plan.sh'
#
#   runs/large/ingest_plan.sh [SET] [FIRST_STEP] [ROUNDS]
#
#   SET         the set of files to read (dataset.json, ingest.sets): native, the whole dataset (default), or a
#               rehearsal set. Results in runs/large/raw/ingest/ or runs/large/raw/ingest_<SET>/.
#   FIRST_STEP  0 by default; a higher number starts at that step (after an interruption).
#   ROUNDS      2 by default: the main cases twice. 1 leaves out step 2 (a rehearsal).
#
#   0  the files as the ingestion service reads them: rows and time order of every file, the fingerprints of all
#      files of a form against those taken when the files were written and those recorded for the tables, and the
#      lines parsed back. Not repeated when raw/publish/<SET>/verify.json already says that this check passed.
#      Then the rows per block of the first file of each form.
#   1  unstructured, structured, structured parsed from lines in ClickHouse: first run
#   2  the same three cases: second run
#   3  the two cases without indexes: one run
#   then the summary
#
# The order is the one of the small run (scripts/ingest_plan.sh) without its two controls, which need tables
# inside the service. What has to exist before this plan starts is described in methodology.md (section
# "Ingestion measurement"): the definitions of the two benchmark tables on the ingestion service, the files, and
# their manifest.
set -u
cd "$(dirname "$0")/../.."
export BENCH_DATASET=large
export BENCH_ENV_FILE="$PWD/runs/large/ingest/.env"
SET="${1:-native}"
FIRST="${2:-0}"
ROUNDS="${3:-2}"
OUT="runs/large/raw/ingest"
[ "$SET" = native ] || OUT="runs/large/raw/ingest_${SET}"
mkdir -p "$OUT"
step() {   # a step that has to succeed
  local name="$1"; shift
  "$@" > "$OUT/run_${name}.log" 2>&1
  local rc=$?
  echo "INGEST-EXIT ${name} ${rc}" >> "$OUT/run_${name}.log"
  [ $rc -eq 0 ] || exit $rc
}
note() {   # a step that is a record only: its failure does not stop the measurement
  local name="$1"; shift
  "$@" > "$OUT/run_${name}.log" 2>&1
  echo "INGEST-EXIT ${name} $?" >> "$OUT/run_${name}.log"
}
run() { python3 scripts/ingest_test.py run --set "$SET" --reps 1 "$@"; }
verified() { python3 -c "import json, sys; sys.exit(0 if json.load(open('runs/large/raw/publish/$SET/verify.json')).get('ok') is True else 1)" 2>/dev/null; }
if [ "$FIRST" -le 0 ]; then
  if verified; then
    echo "the files were checked on the ingestion service before this plan started: runs/large/raw/publish/$SET/verify.json" > "$OUT/run_0_files.log"
  else
    step 0_files  python3 scripts/export_native.py verify --set "$SET"
  fi
  note 0_layout   python3 scripts/export_native.py layout --set "$SET"
fi
[ "$FIRST" -le 1 ] && step 1_main_r1  run --cases unstructured,structured,structured_parse --first-rep 1
[ "$FIRST" -le 2 ] && [ "$ROUNDS" -ge 2 ] && step 2_main_r2  run --cases unstructured,structured,structured_parse --first-rep 2
[ "$FIRST" -le 3 ] && step 3_noindex  run --cases unstructured_noindex,structured_noindex  --first-rep 1
python3 scripts/ingest_test.py summary --set "$SET" > "$OUT/summary.log" 2>&1
