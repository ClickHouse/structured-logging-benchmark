#!/bin/bash
# Large run, steps 2 and 3: fill both benchmark tables from bench.logs_base, merge each into one part and check
# that every value equals the snapshot (runs/large/sql/02_unstructured.sql, 03_structured.sql).
#
# Each load is split into three time slices, one per replica; both tables are loaded at the same time. The final
# merges of the two tables run on two different replicas. Everything is written to runs/large/raw/load/.
#   bash runs/large/vm.sh run build_tables 'bash runs/large/build_tables.sh'
# Steps can be chosen: build_tables.sh load | settle | check   (default: all three, in this order)
set -u
cd "$(dirname "$0")/../.."
export BENCH_DATASET=large
U=runs/large/sql/02_unstructured.sql
S=runs/large/sql/03_structured.sql
OUT=runs/large/raw/load
ROWS="$(cd scripts && python3 -c 'from dataset import EXPECTED_ROWS; print(EXPECTED_ROWS)')"
STEPS="${*:-load settle check}"
sql() { python3 scripts/chsql.py BENCH "$1"; }
stamp() { date -u +"%Y-%m-%dT%H:%M:%SZ"; }
want() { case " $STEPS " in *" $1 "*) return 0;; *) return 1;; esac; }

read -r R1 R2 R3 <<< "$(python3 -c "
import sys; sys.path.insert(0, 'scripts')
from chsql import Client, cluster_probe
print(' '.join(sorted(r['replica'] for r in cluster_probe(Client('BENCH'))['replicas'])))")"
echo "$(stamp) replicas: $R1 $R2 $R3; expected rows $ROWS; steps: $STEPS"
[ -n "$R3" ] || { echo "three replicas expected"; exit 1; }

if want load; then
  [ "$(sql 'SELECT count() FROM bench.logs_base')" = "$ROWS" ] || { echo "bench.logs_base does not hold $ROWS rows"; exit 1; }
  python3 scripts/run_sql_file.py BENCH "$U" "$OUT" --replica "$R1" --only 01_create_logs_unstructured || exit 1
  python3 scripts/run_sql_file.py BENCH "$S" "$OUT" --replica "$R1" --only 01_create_logs_structured || exit 1
  for r in "$R1" "$R2" "$R3"; do      # both tables have to be known to every replica before it loads a slice
    for attempt in $(seq 1 30); do
      python3 scripts/run_sql_file.py BENCH <(printf -- '-- name: ready\nSELECT (SELECT count() FROM bench.logs_unstructured), (SELECT count() FROM bench.logs_structured)\n') /tmp/ready_tables_$r --replica "$r" > /dev/null 2>&1 && break
      sleep 2
    done
  done
  for t in logs_unstructured logs_structured; do
    have="$(sql "SELECT count() FROM bench.$t")"
    [ "$have" = "0" ] || { echo "bench.$t already holds $have rows; truncate it first"; exit 1; }
  done
  echo "$(stamp) loading both tables, three slices each"
  pids=()
  i=0
  for slice in "2025-09-23 00:00:00|2025-09-23 00:10:00" "2025-09-23 00:10:00|2025-09-23 00:20:00" "2025-09-23 00:20:00|2025-09-23 00:29:24"; do
    i=$((i + 1)); from="${slice%|*}"; to="${slice#*|}"
    case $i in 1) r="$R1";; 2) r="$R2";; 3) r="$R3";; esac
    python3 scripts/run_sql_file.py BENCH "$U" "$OUT" --replica "$r" --only 02_load_logs_unstructured --suffix "slice$i" --set "FROM=$from" --set "TO=$to" & pids+=($!)
    python3 scripts/run_sql_file.py BENCH "$S" "$OUT" --replica "$r" --only 02_load_logs_structured --suffix "slice$i" --set "FROM=$from" --set "TO=$to" & pids+=($!)
  done
  fail=0; for p in "${pids[@]}"; do wait "$p" || fail=1; done
  [ $fail = 0 ] || { echo "$(stamp) a slice failed"; exit 1; }
  for t in logs_unstructured logs_structured; do
    have="$(sql "SELECT count() FROM bench.$t")"
    echo "$(stamp) bench.$t: $have rows"
    [ "$have" = "$ROWS" ] || { echo "expected $ROWS rows"; exit 1; }
  done
fi

if want settle; then
  echo "$(stamp) merging each table into one part"
  python3 scripts/settle.py bench.logs_structured "$ROWS" --replica "$R1" --timeout 21600 & p1=$!
  python3 scripts/settle.py bench.logs_unstructured "$ROWS" --replica "$R2" --timeout 21600 & p2=$!
  fail=0; wait $p1 || fail=1; wait $p2 || fail=1
  [ $fail = 0 ] || { echo "$(stamp) settling failed"; exit 1; }
fi

if want check; then
  # CHECK_SUFFIX=<word> keeps the results of a repeated check next to the first ones (<name>.<word>.txt).
  SFX="${CHECK_SUFFIX:-}"; DOT="${SFX:+.$SFX}"
  echo "$(stamp) fingerprints${SFX:+ ($SFX)}"
  python3 scripts/run_sql_file.py BENCH "$S" "$OUT" --replica "$R1" --only 03_structured_fingerprint --suffix "$SFX" & p1=$!
  python3 scripts/run_sql_file.py BENCH "$U" "$OUT" --replica "$R2" --only 04_round_trip_check --suffix "$SFX" & p2=$!
  python3 scripts/run_sql_file.py BENCH "$U" "$OUT" --replica "$R3" --only 05_base_fingerprint_for_round_trip --suffix "$SFX" & p3=$!
  fail=0; wait $p1 || fail=1; wait $p2 || fail=1; wait $p3 || fail=1
  [ $fail = 0 ] || { echo "$(stamp) a fingerprint statement failed"; exit 1; }
  {
    echo "structured table against the snapshot:"
    python3 runs/large/compare_results.py "$OUT/03_structured_fingerprint$DOT.txt" "$OUT/05_base_fingerprint_for_round_trip$DOT.txt" || echo "RESULT: NOT EQUAL"
    echo "unstructured table, every line parsed back, against the snapshot:"
    python3 runs/large/compare_results.py "$OUT/04_round_trip_check$DOT.txt" "$OUT/05_base_fingerprint_for_round_trip$DOT.txt" || echo "RESULT: NOT EQUAL"
    grep -q '^unparsed_lines: *0$' "$OUT/04_round_trip_check$DOT.txt" || echo "RESULT: NOT EQUAL (unparsed lines are not 0)"
  } > "$OUT/tables_against_snapshot$DOT.txt" 2>&1
  cat "$OUT/tables_against_snapshot$DOT.txt"
  rc=0; grep -q "RESULT: NOT EQUAL\|DIFFER" "$OUT/tables_against_snapshot$DOT.txt" && rc=1
  echo "$(stamp) done, comparison exit code $rc"
  exit $rc
fi
