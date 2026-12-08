-- Large run, Phase 2: does this server version accept the proposed tables, and do the proposed query pairs agree?
-- A scratch database with the two proposed table definitions is filled with twelve seconds of the dataset (the 9 second
-- window 00:13:30 to 00:13:39 and three seconds around the trace of Q10), every query pair is run on both tables and
-- the results are compared, then the scratch database is dropped. These are not the benchmark tables and nothing is
-- timed. GENERATED from runs/large/dataset.json, runs/large/queries/ and the token rules of scripts/line_format.py.
-- The definitions are those of the proposal of stage 1 (2026-12-04, 14:22 UTC). The structured table as it is measured
-- has one index more, idx_trace_id (bloom filter on TraceId, added at 17:10 UTC by the revised decision LD7 (a);
-- runs/large/sql/03_structured.sql). This file predates that and is kept as it ran.
-- Run with: BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/00_scratch_acceptance.sql runs/large/raw/proposal_checks/scratch --replica <pod id>

-- name: 01_create_database
CREATE DATABASE IF NOT EXISTS scratch_stage1

-- name: 02_create_structured
CREATE TABLE scratch_stage1.logs_structured
(
    `Timestamp`      DateTime64(9, 'UTC')   CODEC(Delta(8), ZSTD(1)),
    `ServiceName`    LowCardinality(String) CODEC(ZSTD(1)),
    `SeverityText`   LowCardinality(String) CODEC(ZSTD(1)),
    `TraceId`        String                 CODEC(ZSTD(1)),
    `K8sNamespace`   LowCardinality(String) CODEC(ZSTD(1)),
    `K8sNodeName`    LowCardinality(String) CODEC(ZSTD(1)),
    `K8sPodName`     LowCardinality(String) CODEC(ZSTD(1)),
    `ProductId`      LowCardinality(String) CODEC(ZSTD(1)),
    `LoyaltyLevel`   LowCardinality(String) CODEC(ZSTD(1)),
    `CardType`       LowCardinality(String) CODEC(ZSTD(1)),
    `GrpcStatusCode` UInt16                 CODEC(ZSTD(1)),
    `AmountCents`    UInt32                 CODEC(T64, ZSTD(1)),
    `Quantity`       UInt64                 CODEC(T64, ZSTD(1)),
    `Body`           String                 CODEC(ZSTD(6)),
    INDEX idx_body Body TYPE text(tokenizer = splitByNonAlpha, preprocessor = lower(Body)),
    INDEX idx_amount AmountCents TYPE minmax GRANULARITY 1,
    INDEX idx_status GrpcStatusCode TYPE minmax GRANULARITY 1
)
ENGINE = MergeTree
ORDER BY (ServiceName, SeverityText, Timestamp)

-- name: 03_create_unstructured
CREATE TABLE scratch_stage1.logs_unstructured
(
    `Timestamp` DateTime64(9, 'UTC'),
    `Line`      String,
    INDEX idx_line Line TYPE text(tokenizer = splitByNonAlpha, preprocessor = lower(Line))
)
ENGINE = MergeTree
ORDER BY Timestamp

-- name: 04_load_structured
INSERT INTO scratch_stage1.logs_structured
SELECT
    Timestamp,
    ServiceName,
    SeverityText,
    TraceId,
    ResourceAttributes['k8s.namespace.name'] AS K8sNamespace,
    ResourceAttributes['k8s.node.name'] AS K8sNodeName,
    ResourceAttributes['k8s.pod.name'] AS K8sPodName,
    LogAttributes['productId'] AS ProductId,
    LogAttributes['loyalty_level'] AS LoyaltyLevel,
    LogAttributes['cardType'] AS CardType,
    toUInt16OrZero(if(LogAttributes['code'] != '', LogAttributes['code'], LogAttributes['error.code'])) AS GrpcStatusCode,
    toUInt32(100 * toUInt64OrZero(LogAttributes['amount.units.low']) + intDiv(toUInt64OrZero(LogAttributes['amount.nanos']) + 5000000, 10000000)) AS AmountCents,
    toUInt64OrZero(LogAttributes['quantity']) AS Quantity,
    Body
FROM otel.otel_logs
WHERE (Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:13:39')
   OR (Timestamp >= '2025-09-23 00:20:07' AND Timestamp < '2025-09-23 00:20:10')
SETTINGS parallel_distributed_insert_select = 0, max_insert_threads = 8

-- name: 05_load_unstructured
INSERT INTO scratch_stage1.logs_unstructured
SELECT
    Timestamp,
    concat(
            if(SeverityText = '', '-', if(SeverityText = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(SeverityText, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(ServiceName = '', '-', if(ServiceName = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(ServiceName, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(K8sNamespace = '', '-', if(K8sNamespace = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(K8sNamespace, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(K8sNodeName = '', '-', if(K8sNodeName = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(K8sNodeName, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(K8sPodName = '', '-', if(K8sPodName = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(K8sPodName, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(TraceId = '', '-', if(TraceId = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(TraceId, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(CardType = '', '-', if(CardType = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(CardType, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(GrpcStatusCode = 0, '-', toString(GrpcStatusCode)), ' ',
            if(AmountCents = 0, '-', toString(AmountCents)), ' ',
            if(Quantity = 0, '-', toString(Quantity)), ' ',
            if(ProductId = '', '-', if(ProductId = '-', '\\-', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(ProductId, '\\', '\\\\'), ' ', '\\s'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'))), ' ',
            if(LoyaltyLevel = '', '-', concat('"', replaceAll(replaceAll(replaceAll(replaceAll(replaceAll(LoyaltyLevel, '\\', '\\\\'), '"', '\\"'), '\t', '\\t'), '\n', '\\n'), '\r', '\\r'), '"')), ' ',
            Body) AS Line
FROM scratch_stage1.logs_structured
SETTINGS parallel_distributed_insert_select = 0, max_insert_threads = 8

-- name: 06_rows_and_parts
SELECT table, sum(rows) AS rows, count() AS parts, sum(data_compressed_bytes) AS compressed_bytes,
       sum(secondary_indices_compressed_bytes) AS index_bytes, groupUniqArray(part_type) AS part_types
FROM system.parts WHERE database = 'scratch_stage1' AND active GROUP BY table ORDER BY table
FORMAT TSVWithNames

-- name: 07_show_create_structured
SHOW CREATE TABLE scratch_stage1.logs_structured FORMAT TSVRaw

-- name: 08_text_index_is_used_structured
EXPLAIN indexes = 1
SELECT count() FROM scratch_stage1.logs_structured WHERE hasAllTokens(Body, 'cache full')
SETTINGS use_skip_indexes_on_data_read = 0

-- name: 09_text_index_is_used_unstructured
EXPLAIN indexes = 1
SELECT count() FROM scratch_stage1.logs_unstructured WHERE hasToken(Line, '00480495dbe6561dc1e5474c155811a6')
SETTINGS use_skip_indexes_on_data_read = 0

-- name: pair_q01
SELECT 'q01' AS query, s.1 AS structured_rows, u.1 AS unstructured_rows, s = u AS identical
FROM
(
    SELECT (count(), sum(cityHash64(*))) AS s FROM
    (
        SELECT
            toStartOfInterval(Timestamp, INTERVAL 9 SECOND) AS bucket,
            ServiceName AS service,
            count() AS logs
        FROM scratch_stage1.logs_structured
        WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
        GROUP BY bucket, service
        ORDER BY bucket, service
    )
) AS a,
(
    SELECT (count(), sum(cityHash64(*))) AS u FROM
    (
        WITH splitByChar(' ', Line, 3)[2] AS f_service
        SELECT
            toStartOfInterval(Timestamp, INTERVAL 9 SECOND) AS bucket,
            if(f_service = '-', '', f_service) AS service,
            count() AS logs
        FROM scratch_stage1.logs_unstructured
        WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
        GROUP BY bucket, service
        ORDER BY bucket, service
    )
) AS b
SETTINGS use_skip_indexes_on_data_read = 0, use_query_cache = 0
FORMAT TSVWithNames

-- name: pair_q02
SELECT 'q02' AS query, s.1 AS structured_rows, u.1 AS unstructured_rows, s = u AS identical
FROM
(
    SELECT (count(), sum(cityHash64(*))) AS s FROM
    (
        SELECT
            toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
            SeverityText AS severity,
            count() AS logs
        FROM scratch_stage1.logs_structured
        WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
        GROUP BY bucket, severity
        ORDER BY bucket, severity
    )
) AS a,
(
    SELECT (count(), sum(cityHash64(*))) AS u FROM
    (
        WITH substring(Line, 1, position(Line, ' ') - 1) AS f_severity
        SELECT
            toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
            if(f_severity = '-', '', f_severity) AS severity,
            count() AS logs
        FROM scratch_stage1.logs_unstructured
        WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
        GROUP BY bucket, severity
        ORDER BY bucket, severity
    )
) AS b
SETTINGS use_skip_indexes_on_data_read = 0, use_query_cache = 0
FORMAT TSVWithNames

-- name: pair_q03
SELECT 'q03' AS query, s.1 AS structured_rows, u.1 AS unstructured_rows, s = u AS identical
FROM
(
    SELECT (count(), sum(cityHash64(*))) AS s FROM
    (
        SELECT
            ServiceName AS service,
            count() AS logs,
            countIf(SeverityText = 'error') AS errors,
            countIf(SeverityText = 'warn') AS warnings,
            round(100 * errors / logs, 4) AS error_rate_pct
        FROM scratch_stage1.logs_structured
        WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
        GROUP BY service
        ORDER BY error_rate_pct DESC, service
    )
) AS a,
(
    SELECT (count(), sum(cityHash64(*))) AS u FROM
    (
        WITH splitByChar(' ', Line, 3) AS f
        SELECT
            if(f[2] = '-', '', f[2]) AS service,
            count() AS logs,
            countIf(f[1] = 'error') AS errors,
            countIf(f[1] = 'warn') AS warnings,
            round(100 * errors / logs, 4) AS error_rate_pct
        FROM scratch_stage1.logs_unstructured
        WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
        GROUP BY service
        ORDER BY error_rate_pct DESC, service
    )
) AS b
SETTINGS use_skip_indexes_on_data_read = 0, use_query_cache = 0
FORMAT TSVWithNames

-- name: pair_q04
SELECT 'q04' AS query, s.1 AS structured_rows, u.1 AS unstructured_rows, s = u AS identical
FROM
(
    SELECT (count(), sum(cityHash64(*))) AS s FROM
    (
        SELECT
            K8sNodeName AS node,
            K8sPodName AS pod,
            ServiceName AS service,
            countIf(SeverityText = 'error') AS errors,
            countIf(SeverityText = 'warn') AS warnings
        FROM scratch_stage1.logs_structured
        WHERE Timestamp >= '2025-09-23 00:12:18' AND Timestamp < '2025-09-23 00:15:18'
          AND K8sNamespace = 'otel-demo'
          AND SeverityText IN ('error', 'warn')
        GROUP BY node, pod, service
        ORDER BY errors + warnings DESC, node, pod, service
        LIMIT 20
    )
) AS a,
(
    SELECT (count(), sum(cityHash64(*))) AS u FROM
    (
        WITH extractGroups(Line, '^(\\S+) (\\S+) \\S+ (\\S+) (\\S+) ') AS f
        SELECT
            if(f[3] = '-', '', f[3]) AS node,
            if(f[4] = '-', '', f[4]) AS pod,
            if(f[2] = '-', '', f[2]) AS service,
            countIf(f[1] = 'error') AS errors,
            countIf(f[1] = 'warn') AS warnings
        FROM scratch_stage1.logs_unstructured
        WHERE Timestamp >= '2025-09-23 00:12:18' AND Timestamp < '2025-09-23 00:15:18'
          AND match(Line, '^(?:error|warn) \\S+ otel-demo ')
        GROUP BY node, pod, service
        ORDER BY errors + warnings DESC, node, pod, service
        LIMIT 20
    )
) AS b
SETTINGS use_skip_indexes_on_data_read = 0, use_query_cache = 0
FORMAT TSVWithNames

-- name: pair_q05
SELECT 'q05' AS query, s.1 AS structured_rows, u.1 AS unstructured_rows, s = u AS identical
FROM
(
    SELECT (count(), sum(cityHash64(*))) AS s FROM
    (
        SELECT
            toStartOfInterval(Timestamp, INTERVAL 6 SECOND) AS bucket,
            ServiceName AS service,
            count() AS matches,
            uniqExact(TraceId) AS traces
        FROM scratch_stage1.logs_structured
        WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
          AND hasAllTokens(Body, 'cache full')
          AND positionCaseInsensitive(Body, 'cache full') > 0
        GROUP BY bucket, service
        ORDER BY bucket, service
    )
) AS a,
(
    SELECT (count(), sum(cityHash64(*))) AS u FROM
    (
        WITH
            extract(Line, '(?s)^(?:\\S+ ){11}(?:-|"(?:[^"\\\\]|\\\\.)*") (.*)$') AS f_body,
            extractGroups(Line, '^\\S+ (\\S+) \\S+ \\S+ \\S+ (\\S+) ') AS f
        SELECT
            toStartOfInterval(Timestamp, INTERVAL 6 SECOND) AS bucket,
            if(f[1] = '-', '', f[1]) AS service,
            count() AS matches,
            uniqExact(if(f[2] = '-', '', f[2])) AS traces
        FROM scratch_stage1.logs_unstructured
        WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
          AND hasAllTokens(Line, 'cache full')
          AND hasAllTokens(lower(f_body), 'cache full')
          AND positionCaseInsensitive(f_body, 'cache full') > 0
        GROUP BY bucket, service
        ORDER BY bucket, service
    )
) AS b
SETTINGS use_skip_indexes_on_data_read = 0, use_query_cache = 0
FORMAT TSVWithNames

-- name: pair_q06
SELECT 'q06' AS query, s.1 AS structured_rows, u.1 AS unstructured_rows, s = u AS identical
FROM
(
    SELECT (count(), sum(cityHash64(*))) AS s FROM
    (
        SELECT
            Timestamp,
            TraceId AS trace_id,
            Body AS body
        FROM scratch_stage1.logs_structured
        WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:13:39'
          AND ServiceName = 'payment'
          AND SeverityText = 'error'
          AND K8sPodName = 'payment-86748d5c74-llx8w'
        ORDER BY Timestamp DESC, trace_id DESC, body DESC
        LIMIT 100
    )
) AS a,
(
    SELECT (count(), sum(cityHash64(*))) AS u FROM
    (
        WITH extract(Line, '^(?:\\S+ ){5}(\\S+)') AS f_trace
        SELECT
            Timestamp,
            if(f_trace = '-', '', f_trace) AS trace_id,
            extract(Line, '(?s)^(?:\\S+ ){11}(?:-|"(?:[^"\\\\]|\\\\.)*") (.*)$') AS body
        FROM scratch_stage1.logs_unstructured
        WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:13:39'
          AND match(Line, '^error payment \\S+ \\S+ payment-86748d5c74-llx8w ')
        ORDER BY Timestamp DESC, trace_id DESC, body DESC
        LIMIT 100
    )
) AS b
SETTINGS use_skip_indexes_on_data_read = 0, use_query_cache = 0
FORMAT TSVWithNames

-- name: pair_q07
SELECT 'q07' AS query, s.1 AS structured_rows, u.1 AS unstructured_rows, s = u AS identical
FROM
(
    SELECT (count(), sum(cityHash64(*))) AS s FROM
    (
        SELECT
            toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
            GrpcStatusCode AS status_code,
            count() AS logs
        FROM scratch_stage1.logs_structured
        WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
          AND ServiceName = 'frontend'
          AND GrpcStatusCode != 0
        GROUP BY bucket, status_code
        ORDER BY bucket, status_code
    )
) AS a,
(
    SELECT (count(), sum(cityHash64(*))) AS u FROM
    (
        SELECT
            toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
            toUInt16OrZero(extract(Line, '^(?:\\S+ ){7}(\\S+)')) AS status_code,
            count() AS logs
        FROM scratch_stage1.logs_unstructured
        WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
          AND hasAllTokens(Line, 'frontend')
          AND match(Line, '^\\S+ frontend (?:\\S+ ){5}\\d+ ')
        GROUP BY bucket, status_code
        ORDER BY bucket, status_code
    )
) AS b
SETTINGS use_skip_indexes_on_data_read = 0, use_query_cache = 0
FORMAT TSVWithNames

-- name: pair_q08
SELECT 'q08' AS query, s.1 AS structured_rows, u.1 AS unstructured_rows, s = u AS identical
FROM
(
    SELECT (count(), sum(cityHash64(*))) AS s FROM
    (
        SELECT
            toStartOfInterval(Timestamp, INTERVAL 600 MILLISECOND) AS bucket,
            CardType AS card_type,
            count() AS payments,
            quantilesExact(0.5, 0.95, 0.99)(AmountCents) AS p50_p95_p99_cents
        FROM scratch_stage1.logs_structured
        WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:14:06'
          AND ServiceName = 'payment'
          AND LoyaltyLevel = 'gold'
          AND AmountCents > 0
        GROUP BY bucket, card_type
        ORDER BY bucket, card_type
    )
) AS a,
(
    SELECT (count(), sum(cityHash64(*))) AS u FROM
    (
        WITH extractGroups(Line, '^\\S+ payment (?:\\S+ ){4}(\\S+) \\S+ (\\d+) \\S+ \\S+ "gold" ') AS f
        SELECT
            toStartOfInterval(Timestamp, INTERVAL 600 MILLISECOND) AS bucket,
            if(f[1] = '-', '', f[1]) AS card_type,
            count() AS payments,
            quantilesExact(0.5, 0.95, 0.99)(toUInt32OrZero(f[2])) AS p50_p95_p99_cents
        FROM scratch_stage1.logs_unstructured
        WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:14:06'
          AND match(Line, '^\\S+ payment (?:\\S+ ){6}\\d+ \\S+ \\S+ "gold" ')
        GROUP BY bucket, card_type
        ORDER BY bucket, card_type
    )
) AS b
SETTINGS use_skip_indexes_on_data_read = 0, use_query_cache = 0
FORMAT TSVWithNames

-- name: pair_q09
SELECT 'q09' AS query, s.1 AS structured_rows, u.1 AS unstructured_rows, s = u AS identical
FROM
(
    SELECT (count(), sum(cityHash64(*))) AS s FROM
    (
        SELECT
            ProductId AS product,
            count() AS additions,
            countIf(Quantity >= 5) AS quantity_5_or_more,
            countIf(Quantity >= 10) AS quantity_10_or_more,
            round(avg(Quantity), 2) AS avg_quantity,
            sum(Quantity) AS items
        FROM scratch_stage1.logs_structured
        WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
          AND ServiceName = 'cart'
          AND ProductId != ''
        GROUP BY product
        ORDER BY quantity_5_or_more DESC, additions DESC, product
        LIMIT 15
    )
) AS a,
(
    SELECT (count(), sum(cityHash64(*))) AS u FROM
    (
        WITH extractGroups(Line, '^\\S+ cart (?:\\S+ ){7}(\\S+) (\\S+) ') AS f
        SELECT
            f[2] AS product,
            count() AS additions,
            countIf(toUInt64OrZero(f[1]) >= 5) AS quantity_5_or_more,
            countIf(toUInt64OrZero(f[1]) >= 10) AS quantity_10_or_more,
            round(avg(toUInt64OrZero(f[1])), 2) AS avg_quantity,
            sum(toUInt64OrZero(f[1])) AS items
        FROM scratch_stage1.logs_unstructured
        WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
          AND hasAllTokens(Line, 'cart')
          AND match(Line, '^\\S+ cart (?:\\S+ ){8}(?:[^-\\s]|-\\S)')
        GROUP BY product
        ORDER BY quantity_5_or_more DESC, additions DESC, product
        LIMIT 15
    )
) AS b
SETTINGS use_skip_indexes_on_data_read = 0, use_query_cache = 0
FORMAT TSVWithNames

-- name: pair_q10
SELECT 'q10' AS query, s.1 AS structured_rows, u.1 AS unstructured_rows, s = u AS identical
FROM
(
    SELECT (count(), sum(cityHash64(*))) AS s FROM
    (
        SELECT
            Timestamp,
            ServiceName AS service,
            SeverityText AS severity,
            Body AS body
        FROM scratch_stage1.logs_structured
        WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
          AND TraceId = '00480495dbe6561dc1e5474c155811a6'
        ORDER BY Timestamp, service, body
    )
) AS a,
(
    SELECT (count(), sum(cityHash64(*))) AS u FROM
    (
        WITH extractGroups(Line, '^(\\S+) (\\S+) ') AS f
        SELECT
            Timestamp,
            if(f[2] = '-', '', f[2]) AS service,
            if(f[1] = '-', '', f[1]) AS severity,
            extract(Line, '(?s)^(?:\\S+ ){11}(?:-|"(?:[^"\\\\]|\\\\.)*") (.*)$') AS body
        FROM scratch_stage1.logs_unstructured
        WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
          AND hasToken(Line, '00480495dbe6561dc1e5474c155811a6')
          AND match(Line, '^(?:\\S+ ){5}00480495dbe6561dc1e5474c155811a6 ')
        ORDER BY Timestamp, service, body
    )
) AS b
SETTINGS use_skip_indexes_on_data_read = 0, use_query_cache = 0
FORMAT TSVWithNames

-- name: 99_drop_scratch_database
DROP DATABASE IF EXISTS scratch_stage1 SYNC
