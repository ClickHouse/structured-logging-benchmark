#!/bin/bash
# Large run, decision LD7: the design tests on the full structured table, in the order in which they ran.
# The statements are in runs/large/sql/04_design_tests.sql, the timing is done by runs/large/design_tests.py.
#   bash runs/large/vm.sh run design_add  'bash runs/large/design_tests.sh <replica> add'
#   bash runs/large/vm.sh run design_time 'bash runs/large/design_tests.sh <replica> time'
#   bash runs/large/vm.sh run design_drop 'bash runs/large/design_tests.sh <replica> drop <statement names>'
#   bash runs/large/vm.sh run design_keep 'bash runs/large/design_tests.sh <replica> keep'
# WAIT_FOR="<job> <job>" in front of the command makes the step start only when those detached jobs of vm.sh
# have ended with exit code 0 (the timing must not run next to a merge or a check of the table build).
set -u
cd "$(dirname "$0")/../.."
export BENCH_DATASET=large
D=runs/large/sql/04_design_tests.sql
OUT=runs/large/raw/design
R="${1:?replica (short pod id)}"
STEP="${2:?add, time, drop or keep}"
ROWS="$(cd scripts && python3 -c 'from dataset import EXPECTED_ROWS; print(EXPECTED_ROWS)')"
T="database = 'bench' AND table = 'logs_structured'"
sql() { python3 scripts/chsql.py BENCH "$1"; }
stamp() { date -u +"%Y-%m-%dT%H:%M:%SZ"; }
run() { python3 scripts/run_sql_file.py BENCH "$D" "$OUT" --replica "$R" "$@"; }

wait_for_mutations() {   # an ALTER returns at once; the part is rewritten in the background
  for i in $(seq 1 1080); do
    sleep 10
    left="$(sql "SELECT countIf(NOT is_done) FROM clusterAllReplicas('default', system.mutations) WHERE $T")"
    failed="$(sql "SELECT countIf(NOT is_done AND latest_fail_reason != '') FROM clusterAllReplicas('default', system.mutations) WHERE $T")"
    if [ "$failed" != "0" ]; then echo "$(stamp) a mutation reports a failure"; run --only 04_mutations --suffix failed; return 1; fi
    if [ "$left" = "0" ]; then echo "$(stamp) no mutation left"; return 0; fi
  done
  echo "$(stamp) a mutation is still running after three hours"; return 1
}

state() {   # what the table looks like now; fails unless it is one part with all rows on every replica
  sql "SYSTEM FLUSH LOGS ON CLUSTER default" > /dev/null
  run --only 04_mutations,05_index_sizes,06_parts,07_mutation_times --suffix "$1" || return 1
  have="$(sql "SELECT count() FROM bench.logs_structured")"
  parts="$(sql "SELECT max(c) FROM (SELECT hostName() AS h, count() AS c FROM clusterAllReplicas('default', system.parts) WHERE $T AND active GROUP BY h)")"
  echo "$(stamp) bench.logs_structured: $have rows, $parts active part(s) on the replica that lists most"
  [ "$have" = "$ROWS" ] && [ "$parts" = "1" ]
}

for job in ${WAIT_FOR:-}; do
  until [ -f "runs/large/raw/logs/$job.exit" ]; do sleep 5; done
  [ "$(cat "runs/large/raw/logs/$job.exit")" = "0" ] || { echo "$(stamp) the job $job ended with an error"; exit 1; }
  echo "$(stamp) the job $job has ended"
done
busy() { sql "SELECT count() FROM clusterAllReplicas('default', system.merges) WHERE database IN ('bench', 'otel')"; }
load() { sql "SELECT arrayStringConcat(groupArray(concat(splitByChar('-', h)[-2], ' ', toString(round(value, 1)))), ', ') FROM (SELECT hostName() AS h, value FROM clusterAllReplicas('default', system.asynchronous_metrics) WHERE metric = 'LoadAverage1' ORDER BY h)"; }

case "$STEP" in
  add)
    state before || exit 1
    echo "$(stamp) adding the three candidates for the trace lookup"
    run --only 01_add_trace_indexes || exit 1
    echo "$(stamp) building the two bloom filters"
    run --only 02_materialize_trace_bloom_filters || exit 1
    wait_for_mutations || exit 1
    echo "$(stamp) building the text index"
    run --only 03_materialize_trace_text_index || exit 1
    wait_for_mutations || exit 1
    state after_add || exit 1
    ;;
  time)
    for i in $(seq 1 360); do [ "$(busy)" = "0" ] && break; sleep 10; done
    echo "$(stamp) before the timing: $(busy) merges or mutations running on the tables of the run; load average of the replicas: $(load)"
    ALL=idx_trace_bloom,idx_trace_bloom3,idx_trace_text
    python3 runs/large/design_tests.py --replica "$R" --rounds 3 --label ld7 \
      --case "q10_no_index|q10|ignore_data_skipping_indices=$ALL" \
      --case "q10_bloom_1_in_100|q10|ignore_data_skipping_indices=idx_trace_bloom3,idx_trace_text" \
      --case "q10_bloom_1_in_1000|q10|ignore_data_skipping_indices=idx_trace_bloom,idx_trace_text" \
      --case "q10_text|q10|ignore_data_skipping_indices=idx_trace_bloom,idx_trace_bloom3" \
      --case "q07_with_minmax|q07|" \
      --case "q07_without_minmax|q07|ignore_data_skipping_indices=idx_status" \
      --case "q08_with_minmax|q08|" \
      --case "q08_without_minmax|q08|ignore_data_skipping_indices=idx_amount" || exit 1
    echo "$(stamp) after the timing: $(busy) merges or mutations running on the tables of the run; load average of the replicas: $(load)"
    # The trace lookup once more with run 1 on the default read path: what a replica does that has not seen the query.
    python3 runs/large/design_tests.py --replica "$R" --rounds 3 --label ld7_default_path --first-run default_path \
      --case "q10_no_index|q10|ignore_data_skipping_indices=$ALL" \
      --case "q10_bloom_1_in_100|q10|ignore_data_skipping_indices=idx_trace_bloom3,idx_trace_text" \
      --case "q10_bloom_1_in_1000|q10|ignore_data_skipping_indices=idx_trace_bloom,idx_trace_text" \
      --case "q10_text|q10|ignore_data_skipping_indices=idx_trace_bloom,idx_trace_bloom3" || exit 1
    ;;
  drop)
    NAMES="${3:?names of the statements that drop what is not kept}"
    echo "$(stamp) dropping what is not kept: $NAMES"
    run --only "$NAMES" || exit 1
    wait_for_mutations || exit 1
    state final || exit 1
    ;;
  keep)
    # The revised decision LD7 (a): the bloom filter on the trace id stays. Add it, build it, and check the table.
    state before_keep || exit 1
    echo "$(stamp) adding and building idx_trace_id"
    run --only 09_add_trace_index || exit 1
    run --only 10_materialize_trace_index || exit 1
    wait_for_mutations || exit 1
    state kept || exit 1
    echo "$(stamp) the fingerprints of the table against those of the snapshot"
    python3 scripts/run_sql_file.py BENCH runs/large/sql/03_structured.sql runs/large/raw/load --replica "$R" \
      --only 03_structured_fingerprint --suffix kept || exit 1
    python3 runs/large/compare_results.py runs/large/raw/load/03_structured_fingerprint.kept.txt \
      runs/large/raw/load/05_base_fingerprint_for_round_trip.after_merge.txt | tee runs/large/raw/load/structured_kept_against_snapshot.txt
    grep -q ", 0 differ" runs/large/raw/load/structured_kept_against_snapshot.txt || exit 1
    echo "$(stamp) the Q10 pair"
    python3 scripts/validate_equivalence.py --label q10_with_trace_index --queries q10 --replica "$R" || exit 1
    ;;
  *) echo "unknown step $STEP"; exit 1;;
esac
echo "$(stamp) step $STEP done"
