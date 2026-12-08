-- Phase 3, step 1: take ONE fixed snapshot of the source into bench.logs_base.
-- Every benchmark table is derived from this table, never from the source again.
-- Run with: python3 scripts/run_sql_file.py BENCH sql/01_base_snapshot.sql raw/load --replica <pod id>
--
-- `src_otel` is a named collection on the benchmark service holding the source host and read-only
-- credentials (created out of band, see methodology.md), so this file contains no secrets.
-- The whole SELECT is a single-level query over one remote, so the source evaluates it and ships
-- only the 14 selected values per row.

-- name: 01_create_database
CREATE DATABASE IF NOT EXISTS bench

-- name: 02_create_logs_base
CREATE TABLE IF NOT EXISTS bench.logs_base
(
    `Timestamp`      DateTime64(9, 'UTC'),
    `ServiceName`    LowCardinality(String),
    `SeverityText`   LowCardinality(String),
    `TraceId`        String,
    `K8sNamespace`   LowCardinality(String),
    `K8sNodeName`    LowCardinality(String),
    `K8sPodName`     LowCardinality(String),
    `UrlPath`        String,
    `UserAgent`      LowCardinality(String),
    `HttpMethod`     LowCardinality(String),
    `HttpStatusCode` UInt16,
    `DurationMs`     UInt32,
    `BytesSent`      UInt64,
    `Body`           String
)
ENGINE = MergeTree
ORDER BY Timestamp

-- name: 03_load_logs_base
INSERT INTO bench.logs_base
WITH
    -- Envoy access log: [start] "METHOD path PROTOCOL" status flags details term "failure" bytes_received bytes_sent duration ...
    if(ServiceName = 'frontend-proxy',
       extractGroups(Body, '^\\[[^\\]]+\\] "(\\S+) \\S+ [^"]+" (\\d+) \\S+ \\S+ \\S+ "[^"]*" \\d+ (\\d+) (\\d+) '),
       emptyArrayString()) AS access
SELECT
    Timestamp,
    ServiceName,
    SeverityText,
    TraceId,
    ResourceAttributes['k8s.namespace.name'] AS K8sNamespace,
    ResourceAttributes['k8s.node.name']      AS K8sNodeName,
    ResourceAttributes['k8s.pod.name']       AS K8sPodName,
    LogAttributes['url.path']                AS UrlPath,
    LogAttributes['user_agent.original']     AS UserAgent,
    access[1]                                AS HttpMethod,
    toUInt16OrZero(access[2])                AS HttpStatusCode,
    toUInt32OrZero(access[4])                AS DurationMs,
    toUInt64OrZero(access[3])                AS BytesSent,
    Body
FROM remoteSecure(src_otel, database = 'otel', table = 'otel_logs')
WHERE Timestamp >= toDateTime64('2026-12-02 02:30:32', 9, 'UTC')
  AND Timestamp <  toDateTime64('2026-12-04 02:30:33', 9, 'UTC')
SETTINGS max_insert_threads = 8, min_insert_block_size_rows = 1048576, parallel_distributed_insert_select = 0

-- name: 04_snapshot_fingerprint
SELECT count() AS rows, min(Timestamp) AS min_ts, max(Timestamp) AS max_ts,
       sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body)) AS row_fingerprint_sum,
       sum(length(Body)) AS body_bytes, countIf(HttpMethod != '') AS rows_with_http_fields,
       countIf(K8sPodName != '') AS rows_with_pod, countIf(TraceId != '') AS rows_with_trace_id
FROM bench.logs_base
FORMAT Vertical

-- name: 05_source_fingerprint
SELECT count() AS rows, min(Timestamp) AS min_ts, max(Timestamp) AS max_ts,
       sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body)) AS row_fingerprint_sum,
       sum(length(Body)) AS body_bytes
FROM remoteSecure(src_otel, database = 'otel', table = 'otel_logs')
WHERE Timestamp >= toDateTime64('2026-12-02 02:30:32', 9, 'UTC')
  AND Timestamp <  toDateTime64('2026-12-04 02:30:33', 9, 'UTC')
FORMAT Vertical

-- name: 06_header_fields_needing_escape
-- The positional log line stores these fields as bare space-delimited tokens. Count the rows where a
-- token would need escaping (whitespace, backslash, or a literal '-'). Expected: all zeros.
SELECT countIf(match(ServiceName, '[\\s\\\\]') OR ServiceName = '-')   AS service,
       countIf(match(SeverityText, '[\\s\\\\]') OR SeverityText = '-') AS severity,
       countIf(match(TraceId, '[\\s\\\\]') OR TraceId = '-')           AS trace_id,
       countIf(match(K8sNamespace, '[\\s\\\\]') OR K8sNamespace = '-') AS namespace,
       countIf(match(K8sNodeName, '[\\s\\\\]') OR K8sNodeName = '-')   AS node,
       countIf(match(K8sPodName, '[\\s\\\\]') OR K8sPodName = '-')     AS pod,
       countIf(match(HttpMethod, '[\\s\\\\]') OR HttpMethod = '-')     AS method,
       countIf(match(UrlPath, '[\\s\\\\]') OR UrlPath = '-')           AS url_path,
       countIf(match(UserAgent, '["\\\\\\n\\r\\t]'))                   AS user_agent_needing_quote_escape
FROM bench.logs_base
FORMAT Vertical
