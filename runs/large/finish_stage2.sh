#!/bin/bash
# Large run, end of stage 2: the checks on the final design of the tables and the state in which the service is
# left. Runs after the design tests (runs/large/design_tests.sh), when the structured table has its final indexes.
#   bash runs/large/vm.sh run finish 'bash runs/large/finish_stage2.sh'
# Steps can be chosen: finish_stage2.sh settle_others check validate record functions state   (default: all)
#   settle_others  merges the base snapshot and the source table into one part each. Nothing reads them faster for
#                  it; the readiness check of the measurement harness counts the merges of every table of the
#                  service, so no table is left with parts that a background merge could pick up during a group.
#                  Runs in the background of the next two steps, which only read. The fingerprints of the
#                  snapshot are taken once more when it is one part.
#   check          the fingerprints of both tables against the snapshot once more (results under the suffix final)
#   validate       the ten query pairs on the final tables, and their answers against the answers on the source
#                  (the second part only where the results of stage 1 are, that is on the workstation after a pull)
#   record         index usage from the plans, sizes per table and column, example rows
#   functions      drops the SQL functions of the card data rewrite
#   state          sql/05_final_state.sql: counts, parts on every replica, merges, mutations, definitions
set -u
cd "$(dirname "$0")/../.."
export BENCH_DATASET=large
OUT=runs/large/raw/load
ROWS="$(cd scripts && python3 -c 'from dataset import EXPECTED_ROWS; print(EXPECTED_ROWS)')"
SOURCE_ROWS="$(cd scripts && python3 -c 'from dataset import setting; print(setting("source.rows"))')"
STEPS="${*:-settle_others check validate record functions state}"
stamp() { date -u +"%Y-%m-%dT%H:%M:%SZ"; }
want() { case " $STEPS " in *" $1 "*) return 0;; *) return 1;; esac; }

read -r R1 R2 R3 <<< "$(python3 -c "
import sys; sys.path.insert(0, 'scripts')
from chsql import Client, cluster_probe
print(' '.join(sorted(r['replica'] for r in cluster_probe(Client('BENCH'))['replicas'])))")"
echo "$(stamp) replicas: $R1 $R2 $R3; steps: $STEPS"
[ -n "$R3" ] || { echo "three replicas expected"; exit 1; }

settle_pids=()
if want settle_others; then
  echo "$(stamp) merging bench.logs_base and otel.otel_logs into one part each"
  python3 scripts/settle.py bench.logs_base "$ROWS" --replica "$R2" --timeout 21600 & settle_pids+=($!)
  python3 scripts/settle.py otel.otel_logs "$SOURCE_ROWS" --replica "$R3" --timeout 21600 & settle_pids+=($!)
fi

fail=0
if want check; then
  CHECK_SUFFIX=final bash runs/large/build_tables.sh check || { echo "$(stamp) the tables do not equal the snapshot"; fail=1; }
fi

if want validate && [ $fail = 0 ]; then
  echo "$(stamp) the ten query pairs"
  python3 scripts/validate_equivalence.py --label full --replica "$R1" || fail=1
  # The answers on the source are results of stage 1, which ran from the workstation; results are never pushed,
  # so on the client VM this comparison is made after the pull, on the workstation.
  if [ -f runs/large/raw/proposal_checks/q01.txt ]; then
    python3 runs/large/compare_with_source.py --label full || fail=1
  else
    echo "$(stamp) the answers on the source are not on this machine: run python3 runs/large/compare_with_source.py --label full where runs/large/raw/proposal_checks/ is"
  fi
fi

if [ ${#settle_pids[@]} -gt 0 ]; then
  for p in "${settle_pids[@]}"; do wait "$p" || { echo "$(stamp) a merge into one part did not finish"; fail=1; }; done
  echo "$(stamp) merges of the other tables ended"
  # The snapshot once more, now that it is one part: its fingerprints against those of the structured table.
  python3 scripts/run_sql_file.py BENCH runs/large/sql/02_unstructured.sql "$OUT" --replica "$R2" \
    --only 05_base_fingerprint_for_round_trip --suffix after_merge || fail=1
  python3 runs/large/compare_results.py "$OUT/05_base_fingerprint_for_round_trip.after_merge.txt" \
    "$OUT/03_structured_fingerprint.final.txt" > "$OUT/base_after_merge_against_structured.txt" || fail=1
  cat "$OUT/base_after_merge_against_structured.txt"
fi

if want record && [ $fail = 0 ]; then
  echo "$(stamp) plans, sizes, example rows"
  python3 scripts/explain.py --replica "$R1" || fail=1
  python3 scripts/table_sizes.py || fail=1
  python3 scripts/example_rows.py || fail=1
fi

if want functions && [ $fail = 0 ]; then
  echo "$(stamp) dropping the functions of the card data rewrite"
  python3 scripts/run_sql_file.py BENCH runs/large/sql/01_base_snapshot.sql "$OUT" --replica "$R1" \
    --only 15_drop_function_rewrite_card_data,16_drop_function_rewrite_numbers,17_drop_function_surrogate_number,18_drop_function_surrogate_digits,19_drop_function_digit_pool,20_drop_function_check_digit_ok,21_drop_function_luhn_sum || fail=1
fi

if want state; then
  echo "$(stamp) final state"
  python3 scripts/chsql.py BENCH "SYSTEM FLUSH LOGS ON CLUSTER default" > /dev/null
  python3 scripts/run_sql_file.py BENCH runs/large/sql/05_final_state.sql "$OUT/final_state" --replica "$R1" || fail=1
  cat "$OUT/final_state/01_row_counts.txt" "$OUT/final_state/03_merges_and_mutations.txt" "$OUT/final_state/04_sql_functions.txt" | grep -v '^--'
fi
echo "$(stamp) finished with exit code $fail"
exit $fail
