-- Large run, Phase 2: inspection of the source table otel.otel_logs on the benchmark service of the large run.
-- The table holds the first three source files unchanged (runs/large/sql/00_source_table.sql). Nothing here writes.
-- "The dataset" is every record with Timestamp below T = 2025-09-23 00:29:24 UTC (statements 05 and 06 show
-- how T was found). Statements that say "sample minute" read 00:13:00 to 00:14:00.
-- Run with: BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/00_source_inspection.sql runs/large/raw/source_inspection

-- name: 01_show_create
SHOW CREATE TABLE otel.otel_logs FORMAT TSVRaw

-- name: 02_parts_summary
SELECT count() AS parts, sum(rows) AS rows,
       sum(data_compressed_bytes) AS compressed_bytes, sum(data_uncompressed_bytes) AS uncompressed_bytes,
       sum(bytes_on_disk) AS bytes_on_disk, max(modification_time) AS last_part_modification
FROM system.parts WHERE database = 'otel' AND table = 'otel_logs' AND active
FORMAT Vertical

-- name: 03_time_range
SELECT now() AS server_now, min(Timestamp) AS min_ts, max(Timestamp) AS max_ts, count() AS rows,
       countIf(toUnixTimestamp64Nano(Timestamp) % 1000000 != 0) AS rows_with_sub_millisecond_precision,
       countIf(toUnixTimestamp64Nano(Timestamp) % 1000 != 0) AS rows_with_sub_microsecond_precision,
       countIf(toDateTime(Timestamp) != TimestampTime) AS rows_where_timestamptime_differs
FROM otel.otel_logs
FORMAT Vertical

-- name: 04_rows_per_ten_minutes
SELECT toStartOfTenMinutes(Timestamp) AS ten_minutes, count() AS rows, min(Timestamp) AS min_ts, max(Timestamp) AS max_ts
FROM otel.otel_logs GROUP BY ten_minutes ORDER BY ten_minutes
FORMAT TSVWithNames

-- name: 05_rows_per_second_around_cut
SELECT second, rows, rows_up_to_and_including_this_second, rows_up_to_and_including_this_second <= 1000000000 AS within_one_billion
FROM
(
    SELECT second, rows, sum(rows) OVER (ORDER BY second ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS rows_up_to_and_including_this_second
    FROM (SELECT toStartOfSecond(Timestamp) AS second, count() AS rows FROM otel.otel_logs GROUP BY second)
)
WHERE second >= '2025-09-23 00:29:15' AND second < '2025-09-23 00:29:35'
ORDER BY second
FORMAT TSVWithNames

-- name: 06_cut
SELECT countIf(Timestamp < '2025-09-23 00:29:24') AS rows_below_T,
       countIf(Timestamp < '2025-09-23 00:29:25') AS rows_below_T_plus_one_second,
       minIf(Timestamp, Timestamp < '2025-09-23 00:29:24') AS first_ts, maxIf(Timestamp, Timestamp < '2025-09-23 00:29:24') AS last_ts,
       count() AS rows_in_source_table
FROM otel.otel_logs
FORMAT Vertical

-- name: 07_rows_per_second_statistics
SELECT count() AS seconds, min(rows) AS min_rows, quantileExact(0.5)(rows) AS median_rows, max(rows) AS max_rows, round(avg(rows)) AS mean_rows
FROM (SELECT toStartOfSecond(Timestamp) AS second, count() AS rows FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24' GROUP BY second)
FORMAT Vertical

-- name: 08_source_column_sizes
SELECT name, type, data_compressed_bytes, data_uncompressed_bytes,
       round(data_uncompressed_bytes / data_compressed_bytes, 2) AS ratio
FROM system.columns WHERE database = 'otel' AND table = 'otel_logs' ORDER BY data_compressed_bytes DESC
FORMAT TSVWithNames

-- name: 09_rows_per_minute
SELECT toStartOfMinute(Timestamp) AS minute, count() AS rows,
       countIf(SeverityText = 'error') AS errors, countIf(SeverityText = 'warn') AS warns, countIf(SeverityText = 'fatal') AS fatals,
       countIf(SeverityText = 'error' AND ServiceName = 'frontend') AS errors_frontend,
       countIf(SeverityText = 'error' AND ServiceName = 'payment') AS errors_payment,
       countIf(SeverityText = 'error' AND ServiceName = 'email') AS errors_email,
       countIf(positionCaseInsensitive(Body, 'cache full') > 0) AS bodies_with_cache_full
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24' GROUP BY minute ORDER BY minute
FORMAT TSVWithNames

-- name: 10_services
SELECT ServiceName, count() AS rows, round(100 * count() / (SELECT count() FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24'), 2) AS pct,
       uniqExact(SeverityText) AS severities, round(avg(length(Body))) AS avg_body_bytes,
       countIf(TraceId != '') AS rows_with_trace_id, uniqExact(ScopeName) AS scopes
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24' GROUP BY ServiceName ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 11_severity
SELECT SeverityText, SeverityNumber, count() AS rows
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24' GROUP BY SeverityText, SeverityNumber ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 12_resource_attribute_keys
SELECT k AS key, count() AS rows_with_key, uniqExact(v) AS distinct_values, round(avg(length(v)), 1) AS avg_value_bytes,
       replaceRegexpAll(substring(anyHeavy(v), 1, 80), '[\n\t]', ' ') AS common_value
FROM otel.otel_logs ARRAY JOIN mapKeys(ResourceAttributes) AS k, mapValues(ResourceAttributes) AS v
WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00'
GROUP BY k ORDER BY rows_with_key DESC
FORMAT TSVWithNames

-- name: 13_log_attribute_keys_by_service
SELECT ServiceName, k AS key, count() AS rows_with_key, uniqExact(v) AS distinct_values,
       round(avg(length(v))) AS avg_value_bytes,
       -- Examples are stored without values that look personal: nothing for keys that name cards, e-mail, addresses,
       -- users, clients or hosts; elsewhere card-like digit runs, e-mail names and IPv4 addresses are replaced.
       if(match(k, '(?i)creditcard|lastfourdigits|email|address|userid|remote|client|host|orderresult'), '<not stored>',
          replaceRegexpAll(replaceRegexpAll(replaceRegexpAll(replaceRegexpAll(substring(anyHeavy(v), 1, 60), '[\n\t]', ' '),
              '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{13,19}\\b', '<digits>'),
              '[A-Za-z0-9._%+-]+@', '<name>@'), '\\b(?:\\d{1,3}\\.){3}\\d{1,3}\\b', '<ip>')) AS example
FROM otel.otel_logs ARRAY JOIN mapKeys(LogAttributes) AS k, mapValues(LogAttributes) AS v
WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00'
GROUP BY ServiceName, k ORDER BY ServiceName, rows_with_key DESC
FORMAT TSVWithNames

-- name: 14_body_examples
SELECT ServiceName, SeverityText, ScopeName, count() AS rows,
       -- Examples are stored without values that look personal: card fields, card-like digit runs, postal address
       -- fields, e-mail names and IPv4 addresses are replaced.
       replaceRegexpAll(replaceRegexpAll(replaceRegexpAll(replaceRegexpAll(replaceRegexpAll(replaceRegexpAll(
           substring(any(Body), 1, 400), '[\n\t]', ' '),
           '(?i)((?:creditCard[A-Za-z]*|lastFourDigits)"?\\s*[:=]\\s*"?)[0-9][0-9 -]*', '\\1<digits>'),
           '\\b(?:\\d{4}[- ]){3}\\d{1,7}\\b|\\b\\d{13,19}\\b', '<digits>'),
           '(?i)((?:street_?address|zip_?code|city|state)"?\\s*[:=]\\s*"?)[^",}]*', '\\1<not stored>'),
           '[A-Za-z0-9._%+-]+@', '<name>@'), '\\b(?:\\d{1,3}\\.){3}\\d{1,3}\\b', '<ip>') AS example_body
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00'
GROUP BY ServiceName, SeverityText, ScopeName ORDER BY ServiceName, rows DESC
FORMAT Vertical

-- name: 15_resource_dimensions_by_service
SELECT ServiceName, count() AS rows,
       countIf(ResourceAttributes['k8s.namespace.name'] != '') AS rows_with_namespace,
       countIf(ResourceAttributes['k8s.node.name'] != '') AS rows_with_node,
       countIf(ResourceAttributes['k8s.pod.name'] != '') AS rows_with_pod,
       arraySort(groupUniqArray(ResourceAttributes['k8s.namespace.name'])) AS namespaces,
       uniqExact(ResourceAttributes['k8s.node.name']) AS nodes, uniqExact(ResourceAttributes['k8s.pod.name']) AS pods,
       uniqExact(ResourceAttributes['service.version']) AS service_versions,
       arraySort(groupUniqArray(ResourceAttributes['telemetry.sdk.language'])) AS sdk_languages
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24' GROUP BY ServiceName ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 16_namespaces_and_nodes
SELECT ResourceAttributes['k8s.namespace.name'] AS k8s_namespace, count() AS rows, uniqExact(ServiceName) AS services,
       uniqExact(ResourceAttributes['k8s.pod.name']) AS pods, uniqExact(ResourceAttributes['k8s.node.name']) AS nodes,
       countIf(SeverityText = 'error') AS errors, countIf(SeverityText = 'warn') AS warns,
       max(length(ResourceAttributes['k8s.pod.name'])) AS longest_pod_name, max(length(ResourceAttributes['k8s.node.name'])) AS longest_node_name
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24' GROUP BY k8s_namespace WITH TOTALS ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 17_http_access_lines
-- Evidence for the alternative that was offered and not chosen (keep the six HTTP columns of the small run):
-- which records carry an HTTP request line in the body.
WITH extractGroups(Body, '"(GET|POST|PUT|DELETE|HEAD|PATCH|OPTIONS) (\\S+) HTTP/[0-9.]+" (\\d{3})') AS g
SELECT ServiceName, g[1] AS method, cutQueryString(g[2]) AS path, g[3] AS status, count() AS rows,
       round(100 * rows / 999979001, 3) AS pct_of_dataset
FROM otel.otel_logs
WHERE Timestamp < '2025-09-23 00:29:24' AND match(Body, '"(GET|POST|PUT|DELETE|HEAD|PATCH|OPTIONS) \\S+ HTTP/[0-9.]+" \\d{3}')
GROUP BY ServiceName, method, path, status ORDER BY rows DESC LIMIT 40
FORMAT TSVWithNames

-- name: 18_candidate_fields_by_service
-- Coverage of the attributes behind the six proposed fields, over the whole dataset, and of HTTP request attributes.
SELECT ServiceName, count() AS rows,
       countIf(LogAttributes['code'] != '') AS with_code,
       countIf(LogAttributes['error.code'] != '') AS with_error_code,
       countIf(LogAttributes['code'] != '' AND LogAttributes['error.code'] != '') AS with_both_codes,
       countIf(LogAttributes['cardType'] != '') AS with_card_type,
       countIf(LogAttributes['loyalty_level'] != '') AS with_loyalty_level,
       countIf(LogAttributes['cardType'] != '' AND LogAttributes['loyalty_level'] = '') AS card_type_without_loyalty_level,
       countIf(toUInt64OrZero(LogAttributes['amount.units.low']) > 0 OR toUInt64OrZero(LogAttributes['amount.nanos']) > 0) AS with_amount,
       countIf(toUInt64OrZero(LogAttributes['request.amount.units.low']) > 0 OR toUInt64OrZero(LogAttributes['request.amount.nanos']) > 0) AS with_request_amount,
       countIf(LogAttributes['productId'] != '') AS with_product_id,
       countIf(LogAttributes['quantity'] != '') AS with_quantity,
       countIf(LogAttributes['productId'] != '' AND LogAttributes['quantity'] = '') AS product_without_quantity,
       countIf(LogAttributes['userId'] != '') AS with_user_id,
       countIf(LogAttributes['meta.req.method'] != '') AS with_http_request_attributes,
       countIf(LogAttributes['meta.req.headers.user-agent'] != '') AS with_user_agent_attribute
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24'
GROUP BY ServiceName WITH TOTALS ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 19_candidate_field_values
-- Every value of the six attributes with its row count; `special` marks a value holding whitespace, a double quote
-- or a backslash (it would need escaping as a positional token).
SELECT kv.1 AS attribute, ServiceName, kv.2 AS value, count() AS rows, match(value, '[\\s"\\\\]') OR value = '-' AS special
FROM otel.otel_logs
ARRAY JOIN arrayFilter(x -> x.2 != '', [('code', LogAttributes['code']), ('error.code', LogAttributes['error.code']),
    ('cardType', LogAttributes['cardType']), ('loyalty_level', LogAttributes['loyalty_level']),
    ('productId', LogAttributes['productId']), ('quantity', LogAttributes['quantity'])]) AS kv
WHERE Timestamp < '2025-09-23 00:29:24'
  AND (LogAttributes['code'] != '' OR LogAttributes['error.code'] != '' OR LogAttributes['cardType'] != ''
       OR LogAttributes['loyalty_level'] != '' OR LogAttributes['productId'] != '' OR LogAttributes['quantity'] != '')
GROUP BY attribute, ServiceName, value ORDER BY attribute, ServiceName, rows DESC
FORMAT TSVWithNames

-- name: 20_payment_amounts
-- Records of the payment service by kind: which carry a card type, a loyalty level and an amount, and the amounts in
-- cents computed as 100 * units + nanos / 10^7, rounded, in integer arithmetic.
WITH LogAttributes['amount.units.low'] AS u, LogAttributes['amount.nanos'] AS n,
     LogAttributes['request.amount.units.low'] AS ru, LogAttributes['request.amount.nanos'] AS rn,
     100 * toUInt64OrZero(u) + intDiv(toUInt64OrZero(n) + 5000000, 10000000) AS cents,
     100 * toUInt64OrZero(ru) + intDiv(toUInt64OrZero(rn) + 5000000, 10000000) AS request_cents
SELECT multiIf(position(Body, 'Transaction complete.') > 0, 'Transaction complete.',
               position(Body, 'Charge request received.') > 0, 'Charge request received.',
               position(Body, 'cache full') > 0, 'cache full', 'other') AS record,
       TraceId != '' AS with_trace_id, SeverityText, count() AS rows,
       countIf(LogAttributes['cardType'] != '') AS with_card_type, countIf(LogAttributes['loyalty_level'] != '') AS with_loyalty_level,
       countIf(u != '') AS with_units, countIf(n != '') AS with_nanos_key, countIf(toUInt64OrZero(n) > 0) AS with_nanos_above_zero,
       countIf(u = '' AND toUInt64OrZero(n) > 0) AS nanos_without_units,
       countIf(cents > 0) AS with_amount, minIf(cents, cents > 0) AS min_cents, quantileExactIf(0.5)(cents, cents > 0) AS median_cents,
       quantileExactIf(0.99)(cents, cents > 0) AS p99_cents, maxIf(cents, cents > 0) AS max_cents,
       countIf(u != '' AND toUInt64OrNull(u) IS NULL) AS units_not_a_number, countIf(n != '' AND toUInt64OrNull(n) IS NULL) AS nanos_not_a_number,
       countIf(request_cents > 0) AS with_request_amount, maxIf(request_cents, request_cents > 0) AS max_request_cents,
       countIf(ru != '' AND toUInt64OrNull(ru) IS NULL) AS request_units_not_a_number,
       countIf(LogAttributes['app.payment.amount'] = 'NaN') AS otlp_amount_nan,
       countIf(LogAttributes['app.payment.amount'] NOT IN ('', 'NaN')) AS otlp_amount_number
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24' AND ServiceName = 'payment'
GROUP BY record, with_trace_id, SeverityText ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 21_positional_field_characters
-- Characters that would need escaping in a positional token (whitespace, double quote, backslash) and values that are
-- exactly `-`, the marker of an absent value, in the eight fields that are not attributes of single services.
SELECT count() AS rows,
       countIf(match(ServiceName, '[\\s"\\\\]')) AS service_special, countIf(ServiceName = '-') AS service_is_dash,
       countIf(ServiceName = '') AS service_empty,
       countIf(match(SeverityText, '[\\s"\\\\]')) AS severity_special, countIf(SeverityText IN ('', '-')) AS severity_empty_or_dash,
       countIf(TraceId = '') AS trace_id_empty, countIf(TraceId != '' AND NOT match(TraceId, '^[0-9a-f]{32}$')) AS trace_id_not_32_hex,
       uniqCombined64(TraceId) AS trace_ids_approx,
       countIf(match(ResourceAttributes['k8s.namespace.name'], '[\\s"\\\\]')) AS namespace_special,
       countIf(match(ResourceAttributes['k8s.node.name'], '[\\s"\\\\]')) AS node_special,
       countIf(match(ResourceAttributes['k8s.pod.name'], '[\\s"\\\\]')) AS pod_special,
       countIf(ResourceAttributes['k8s.namespace.name'] = '-' OR ResourceAttributes['k8s.node.name'] = '-'
               OR ResourceAttributes['k8s.pod.name'] = '-') AS k8s_value_is_dash,
       countIf(ResourceAttributes['k8s.pod.name'] = '') AS pod_empty
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24'
FORMAT Vertical

-- name: 22_body_characters
-- The Body is the tail of the line and is written as it is; these are the properties a reader of the line meets.
SELECT count() AS rows,
       countIf(position(Body, '\n') > 0) AS body_with_newline, countIf(position(Body, '"') > 0) AS body_with_quote,
       countIf(position(Body, '\\') > 0) AS body_with_backslash, countIf(position(Body, '\t') > 0) AS body_with_tab,
       countIf(position(Body, '\r') > 0) AS body_with_cr, countIf(position(Body, '\0') > 0) AS body_with_nul,
       countIf(NOT isValidUTF8(Body)) AS body_invalid_utf8,
       countIf(Body = '') AS body_empty, countIf(startsWith(Body, ' ')) AS body_starting_with_space,
       countIf(endsWith(Body, ' ')) AS body_ending_with_space, countIf(endsWith(Body, '\n')) AS body_ending_with_newline,
       max(length(Body)) AS max_body_bytes, round(avg(length(Body)), 1) AS avg_body_bytes,
       quantilesExact(0.5, 0.99, 0.9999)(length(Body)) AS body_bytes_p50_p99_p9999, sum(length(Body)) AS body_bytes
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24'
FORMAT Vertical

-- name: 23_exact_duplicates
-- Rows that repeat another row in (Timestamp, ServiceName, Body, TraceId), in three sample minutes (a tenth of the
-- dataset; the exact count over a billion rows does not fit in the memory of one replica).
SELECT toStartOfMinute(Timestamp) AS minute, count() AS rows,
       rows - uniqExact(Timestamp, ServiceName, Body, TraceId) AS duplicate_rows
FROM otel.otel_logs
WHERE (Timestamp >= '2025-09-23 00:03:00' AND Timestamp < '2025-09-23 00:04:00')
   OR (Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00')
   OR (Timestamp >= '2025-09-23 00:23:00' AND Timestamp < '2025-09-23 00:24:00')
GROUP BY minute ORDER BY minute
FORMAT TSVWithNames

-- name: 24_duplicates_by_service
SELECT ServiceName, SeverityText, sum(c - 1) AS duplicate_rows, max(c) AS most_copies,
       replaceRegexpAll(substring(any(b), 1, 80), '[\n\t]', ' ') AS example_body
FROM (SELECT ServiceName, SeverityText, Timestamp, TraceId, Body AS b, count() AS c
      FROM otel.otel_logs WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00'
      GROUP BY ServiceName, SeverityText, Timestamp, TraceId, b HAVING c > 1)
GROUP BY ServiceName, SeverityText ORDER BY duplicate_rows DESC
FORMAT TSVWithNames

-- name: 25_window_row_counts
SELECT countIf(Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48') AS window_1692s,
       countIf(Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18') AS window_864s,
       countIf(Timestamp >= '2025-09-23 00:12:18' AND Timestamp < '2025-09-23 00:15:18') AS window_180s,
       countIf(Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:14:06') AS window_36s,
       countIf(Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:13:39') AS window_9s,
       count() AS all_rows
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24'
FORMAT Vertical

-- name: 26_term_cache_full
SELECT ServiceName, SeverityText, count() AS rows, uniqExact(TraceId) AS traces, countIf(TraceId = '') AS rows_without_trace_id
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24' AND positionCaseInsensitive(Body, 'cache full') > 0
GROUP BY ServiceName, SeverityText WITH TOTALS ORDER BY rows DESC
FORMAT TSVWithNames

-- name: 27_tokens_cache_and_full
-- The text index answers "both tokens are in the row"; the phrase is the stricter condition the queries add.
SELECT count() AS rows_with_both_tokens, countIf(positionCaseInsensitive(Body, 'cache full') > 0) AS rows_with_phrase
FROM otel.otel_logs WHERE Timestamp < '2025-09-23 00:29:24' AND hasAllTokens(lower(Body), 'cache full')
FORMAT Vertical

-- name: 28_trace_candidates
SELECT TraceId, count() AS lines, uniqExact(ServiceName) AS services, arraySort(groupUniqArray(ServiceName)) AS service_list,
       min(Timestamp) AS first_ts, max(Timestamp) AS last_ts, countIf(SeverityText = 'error') AS errors
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:20:00' AND Timestamp < '2025-09-23 00:20:10' AND TraceId != ''
GROUP BY TraceId HAVING errors > 0 ORDER BY services DESC, lines DESC, TraceId LIMIT 10
FORMAT TSVWithNames

-- name: 29_payment_error_pods
SELECT ResourceAttributes['k8s.pod.name'] AS pod, count() AS error_rows, uniqExact(TraceId) AS traces,
       countIf(TraceId = '') AS rows_without_trace_id
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:13:39' AND ServiceName = 'payment' AND SeverityText = 'error'
GROUP BY pod ORDER BY error_rows DESC, pod LIMIT 60
FORMAT TSVWithNames

-- name: 30_original_dates
-- The checkout service writes its own clock into every record. Its date shows which original day a record comes from.
SELECT substring(LogAttributes['timestamp'], 1, 10) AS date_in_record, count() AS rows,
       min(substring(LogAttributes['timestamp'], 12, 8)) AS earliest_time_in_record, max(substring(LogAttributes['timestamp'], 12, 8)) AS latest_time_in_record
FROM otel.otel_logs
WHERE Timestamp >= '2025-09-23 00:13:00' AND Timestamp < '2025-09-23 00:14:00' AND ServiceName = 'checkout' AND LogAttributes['timestamp'] != ''
GROUP BY date_in_record ORDER BY date_in_record
FORMAT TSVWithNames
