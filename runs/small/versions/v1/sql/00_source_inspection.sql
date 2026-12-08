-- Phase 2: read-only inspection of the source table otel.otel_logs.
-- Run with: python3 scripts/run_sql_file.py SRC sql/00_source_inspection.sql raw/source_inspection
-- (the SRC prefix forces readonly=1; nothing here writes to the source cluster)

-- name: 01_show_create
SHOW CREATE TABLE otel.otel_logs FORMAT TSVRaw

-- name: 02_parts_summary
SELECT count() AS parts, sum(rows) AS rows,
       sum(data_compressed_bytes) AS compressed_bytes, sum(data_uncompressed_bytes) AS uncompressed_bytes,
       min(min_time) AS min_time, max(max_time) AS max_time, uniqExact(partition) AS partitions,
       max(modification_time) AS last_part_modification
FROM system.parts WHERE database = 'otel' AND table = 'otel_logs' AND active
FORMAT Vertical

-- name: 03_time_range
SELECT now() AS server_now, min(Timestamp) AS min_ts, max(Timestamp) AS max_ts, count() AS rows,
       countIf(toUnixTimestamp64Nano(Timestamp) % 1000000 != 0) AS rows_with_sub_millisecond_precision
FROM otel.otel_logs
FORMAT Vertical

-- name: 04_rows_per_hour
SELECT toStartOfHour(TimestampTime) AS hour, count() AS rows,
       countIf(SeverityText = 'error') AS errors, countIf(SeverityText = 'warn') AS warns,
       countIf(SeverityText = 'error' AND ServiceName = 'frontend') AS errors_frontend,
       countIf(SeverityText = 'error' AND ServiceName = 'payment') AS errors_payment
FROM otel.otel_logs GROUP BY hour ORDER BY hour
FORMAT TSVWithNames

-- name: 05_services
SELECT ServiceName, count() AS rows, round(100 * count() / (SELECT count() FROM otel.otel_logs), 2) AS pct,
       uniqExact(SeverityText) AS severities, round(avg(length(Body))) AS avg_body_bytes,
       countIf(TraceId != '') AS rows_with_trace_id, uniqExact(ScopeName) AS scopes
FROM otel.otel_logs GROUP BY ServiceName ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 06_severity
SELECT SeverityText, SeverityNumber, count() AS rows
FROM otel.otel_logs GROUP BY SeverityText, SeverityNumber ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 07_resource_attribute_keys
SELECT k AS key, count() AS rows_with_key, uniqExact(v) AS distinct_values, round(avg(length(v)), 1) AS avg_value_bytes,
       anyHeavy(v) AS common_value
FROM otel.otel_logs ARRAY JOIN mapKeys(ResourceAttributes) AS k, mapValues(ResourceAttributes) AS v
WHERE TimestampTime >= '2026-12-03 00:00:00' AND TimestampTime < '2026-12-03 06:00:00'
GROUP BY k ORDER BY rows_with_key DESC
FORMAT TSVWithNames

-- name: 08_log_attribute_keys_by_service
SELECT ServiceName, k AS key, count() AS rows_with_key, uniqExact(v) AS distinct_values,
       round(avg(length(v))) AS avg_value_bytes,
       replaceRegexpAll(substring(anyHeavy(v), 1, 60), '[\n\t]', ' ') AS example
FROM otel.otel_logs ARRAY JOIN mapKeys(LogAttributes) AS k, mapValues(LogAttributes) AS v
WHERE TimestampTime >= '2026-12-03 00:00:00' AND TimestampTime < '2026-12-03 06:00:00'
GROUP BY ServiceName, k ORDER BY ServiceName, rows_with_key DESC
FORMAT TSVWithNames

-- name: 09_body_examples
SELECT ServiceName, SeverityText, ScopeName, count() AS rows,
       replaceRegexpAll(substring(any(Body), 1, 400), '[\n\t]', ' ') AS example_body
FROM otel.otel_logs
WHERE TimestampTime >= '2026-12-03 00:00:00' AND TimestampTime < '2026-12-03 02:00:00'
GROUP BY ServiceName, SeverityText, ScopeName ORDER BY ServiceName, rows DESC
FORMAT Vertical

-- name: 10_resource_dimensions
SELECT ServiceName, ResourceAttributes['k8s.namespace.name'] AS k8s_namespace,
       ResourceAttributes['k8s.node.name'] AS k8s_node, ResourceAttributes['k8s.pod.name'] AS k8s_pod,
       ResourceAttributes['service.version'] AS service_version,
       ResourceAttributes['telemetry.sdk.language'] AS sdk_language, count() AS rows,
       countIf(SeverityText = 'error') AS errors
FROM otel.otel_logs GROUP BY 1, 2, 3, 4, 5, 6 ORDER BY ServiceName, rows DESC
FORMAT TSVWithNames

-- name: 11_proxy_access_log_parse
WITH extractGroups(Body, '^\\[[^\\]]+\\] "(\\S+) (\\S+) ([^"]+)" (\\d+) (\\S+) (\\S+) (\\S+) "[^"]*" (\\d+) (\\d+) (\\d+) (\\S+) ') AS g
SELECT g[1] AS method, g[4] AS status, g[5] AS response_flags, count() AS rows,
       round(avg(toUInt32OrZero(g[10])), 1) AS avg_duration_ms,
       quantileExact(0.99)(toUInt32OrZero(g[10])) AS p99_duration_ms, max(toUInt32OrZero(g[10])) AS max_duration_ms,
       round(avg(toUInt32OrZero(g[9]))) AS avg_bytes_sent
FROM otel.otel_logs WHERE ServiceName = 'frontend-proxy'
GROUP BY method, status, response_flags ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 12_proxy_paths_and_clients
SELECT cutQueryString(LogAttributes['url.path']) AS path_without_query, LogAttributes['user_agent.original'] AS user_agent,
       count() AS rows, uniqExact(LogAttributes['url.path']) AS distinct_full_paths
FROM otel.otel_logs WHERE ServiceName = 'frontend-proxy'
GROUP BY 1, 2 ORDER BY rows DESC LIMIT 60
FORMAT TSVWithNames

-- name: 13_characters_needing_escape
SELECT count() AS rows,
       countIf(position(Body, '\n') > 0) AS body_with_newline, countIf(position(Body, '"') > 0) AS body_with_quote,
       countIf(position(Body, '\\') > 0) AS body_with_backslash, countIf(position(Body, '\t') > 0) AS body_with_tab,
       countIf(position(Body, '\r') > 0) AS body_with_cr, countIf(NOT isValidUTF8(Body)) AS body_invalid_utf8,
       countIf(match(LogAttributes['url.path'], '["\\\\\\s]')) AS url_path_with_special,
       countIf(match(LogAttributes['user_agent.original'], '["\\\\]')) AS user_agent_with_special,
       countIf(match(ResourceAttributes['k8s.pod.name'], '["\\\\\\s]')) AS pod_with_special,
       max(length(Body)) AS max_body_bytes, round(avg(length(Body))) AS avg_body_bytes
FROM otel.otel_logs
FORMAT Vertical

-- name: 14_window_row_counts
SELECT countIf(Timestamp >= '2026-12-02 03:00:00' AND Timestamp < '2026-12-04 02:00:00') AS window_47h,
       countIf(Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00') AS window_24h,
       countIf(Timestamp >= '2026-12-02 23:00:00' AND Timestamp < '2026-12-03 04:00:00') AS window_5h_incident,
       countIf(Timestamp >= '2026-12-03 01:00:00' AND Timestamp < '2026-12-03 02:00:00') AS window_1h,
       countIf(Timestamp >= '2026-12-03 01:00:00' AND Timestamp < '2026-12-03 01:15:00') AS window_15m,
       count() AS all_rows
FROM otel.otel_logs
FORMAT Vertical

-- name: 15_term_cache_full
SELECT ServiceName, SeverityText, count() AS rows, uniqExact(TraceId) AS traces
FROM otel.otel_logs WHERE positionCaseInsensitive(Body, 'cache full') > 0
GROUP BY ServiceName, SeverityText ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 16_trace_candidates
SELECT TraceId, count() AS lines, uniqExact(ServiceName) AS services, arraySort(groupUniqArray(ServiceName)) AS service_list,
       min(Timestamp) AS first_ts, countIf(SeverityText = 'error') AS errors
FROM otel.otel_logs
WHERE TimestampTime >= '2026-12-03 01:30:00' AND TimestampTime < '2026-12-03 01:31:00' AND TraceId != ''
GROUP BY TraceId HAVING errors > 0 ORDER BY services DESC, lines DESC, TraceId LIMIT 5
FORMAT TSVWithNames

-- name: 17_source_column_sizes
SELECT name, type, data_compressed_bytes, data_uncompressed_bytes,
       round(data_uncompressed_bytes / data_compressed_bytes, 2) AS ratio
FROM system.columns WHERE database = 'otel' AND table = 'otel_logs' ORDER BY data_compressed_bytes DESC
FORMAT TSVWithNames
