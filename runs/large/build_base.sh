#!/bin/bash
# Large run, step 1: fill bench.logs_base from the source table and check it (runs/large/sql/01_base_snapshot.sql).
#
# The load is split into three time slices that run at the same time, one on each replica. The checks compare
# the snapshot with the source, with the card data rewrite applied to the source the way the load applies it.
# Everything is written to runs/large/raw/load/. Start it on the client VM:
#   bash runs/large/vm.sh run build_base 'bash runs/large/build_base.sh'
set -u
cd "$(dirname "$0")/../.."
export BENCH_DATASET=large
SQL=runs/large/sql/01_base_snapshot.sql
OUT=runs/large/raw/load
ROWS=999979001
FROM="2025-09-23 00:00:00"
TO="2025-09-23 00:29:24"
run() { python3 scripts/run_sql_file.py BENCH "$SQL" "$OUT" "$@"; }
sql() { python3 scripts/chsql.py BENCH "$1"; }
stamp() { date -u +"%Y-%m-%dT%H:%M:%SZ"; }

read -r R1 R2 R3 <<< "$(python3 -c "
import sys; sys.path.insert(0, 'scripts')
from chsql import Client, cluster_probe
print(' '.join(sorted(r['replica'] for r in cluster_probe(Client('BENCH'))['replicas'])))")"
echo "$(stamp) replicas: $R1 $R2 $R3"
[ -n "$R3" ] || { echo "three replicas expected"; exit 1; }

run --replica "$R1" --only 01_create_database_bench,02_function_luhn_sum,03_function_check_digit_ok,04_function_digit_pool,05_function_surrogate_digits,06_function_surrogate_number,07_function_rewrite_numbers,08_function_rewrite_card_data,09_create_logs_base || exit 1
# the functions and the table have to be known to every replica before it loads a slice
for r in "$R1" "$R2" "$R3"; do
  for attempt in $(seq 1 30); do
    python3 scripts/run_sql_file.py BENCH <(printf -- '-- name: ready\nSELECT bench_rewrite_card_data(%s, now64(9), %s), count() FROM bench.logs_base\n' "'x'" "'t'") /tmp/ready_$r --replica "$r" > /dev/null 2>&1 && break
    sleep 2
  done
done
have="$(sql 'SELECT count() FROM bench.logs_base')"
[ "$have" = "0" ] || { echo "bench.logs_base already holds $have rows; truncate it first"; exit 1; }

echo "$(stamp) loading three slices"
run --replica "$R1" --only 10_load_logs_base --suffix slice1 --set "FROM=2025-09-23 00:00:00" --set "TO=2025-09-23 00:10:00" & p1=$!
run --replica "$R2" --only 10_load_logs_base --suffix slice2 --set "FROM=2025-09-23 00:10:00" --set "TO=2025-09-23 00:20:00" & p2=$!
run --replica "$R3" --only 10_load_logs_base --suffix slice3 --set "FROM=2025-09-23 00:20:00" --set "TO=$TO" & p3=$!
fail=0; wait $p1 || fail=1; wait $p2 || fail=1; wait $p3 || fail=1
[ $fail = 0 ] || { echo "$(stamp) a slice failed"; exit 1; }
have="$(sql 'SELECT count() FROM bench.logs_base')"
echo "$(stamp) loaded: $have rows"
[ "$have" = "$ROWS" ] || { echo "expected $ROWS rows"; exit 1; }

echo "$(stamp) checks"
run --replica "$R1" --only 11_snapshot_fingerprint,14_header_fields_needing_escape & p1=$!
run --replica "$R2" --only 12_source_fingerprint --set "FROM=$FROM" --set "TO=$TO" & p2=$!
run --replica "$R3" --only 13_card_number_census_of_the_source --set "FROM=$FROM" --set "TO=$TO" & p3=$!
fail=0; wait $p1 || fail=1; wait $p2 || fail=1; wait $p3 || fail=1
[ $fail = 0 ] || { echo "$(stamp) a check failed to run"; exit 1; }
python3 runs/large/compare_results.py "$OUT/11_snapshot_fingerprint.txt" "$OUT/12_source_fingerprint.txt" | tee "$OUT/snapshot_against_source.txt"
rc=${PIPESTATUS[0]}
echo "$(stamp) done, comparison exit code $rc"
exit $rc
