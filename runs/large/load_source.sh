#!/bin/bash
# Large run, step 0: insert the source files, unchanged, into otel.otel_logs on the benchmark service.
#
# Runs on the client VM, where the files were fetched with time-limited links (the bucket is private, and the
# service is given no credentials for it). Each compressed file is streamed as the body of one HTTP INSERT; the
# server decompresses it (Content-Encoding: zstd) and reads it as Native. input() makes the statement an
# INSERT ... SELECT, so the parts are written by several threads.
#
# The password comes from a curl config file (mode 600) holding one line, user = "name:password", and the host
# from BENCH_HOST. Neither is written in this file or in its output.
#   BENCH_HOST=<host> CURL_CFG=~/.bench_curl ./load_source.sh <file.native.zst> [...]
# One line per file is appended to load_source.log: file, query id, HTTP status, seconds, bytes sent.
set -u
STRUCTURE="Timestamp DateTime64(9), TimestampTime DateTime, TraceId String, SpanId String, TraceFlags UInt8, SeverityText LowCardinality(String), SeverityNumber UInt8, ServiceName LowCardinality(String), Body String, ResourceSchemaUrl LowCardinality(String), ResourceAttributes Map(LowCardinality(String), String), ScopeSchemaUrl LowCardinality(String), ScopeName String, ScopeVersion LowCardinality(String), ScopeAttributes Map(LowCardinality(String), String), LogAttributes Map(LowCardinality(String), String)"
TABLE="${TABLE:-otel.otel_logs}"
QUERY="INSERT INTO $TABLE SELECT * FROM input('$STRUCTURE') FORMAT Native"
ENCODED=$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' "$QUERY")
SETTINGS="insert_deduplicate=0&parallel_distributed_insert_select=0&max_insert_threads=${INSERT_THREADS:-8}&max_threads=8&min_insert_block_size_rows=1048576&min_insert_block_size_bytes=268435456"
pids=()
for f in "$@"; do
  (
    id="load-source-$(basename "$f" .native.zst)-$(date +%s)"
    res=$(curl -sS -K "$CURL_CFG" -X POST -H 'Content-Encoding: zstd' -H 'Expect:' -T "$f" \
          -o "/tmp/$id.response" -w '%{http_code} %{time_total} %{size_upload}' \
          "https://$BENCH_HOST:8443/?query=$ENCODED&$SETTINGS&query_id=$id" 2>"/tmp/$id.stderr")
    echo "$(date -u +%FT%TZ) $(basename "$f") $id $res $(head -c 300 "/tmp/$id.response" | tr '\n' ' ')" >> load_source.log
  ) &
  pids+=($!)
done
rc=0
for p in "${pids[@]}"; do wait "$p" || rc=1; done
tail -n "$#" load_source.log
exit $rc
