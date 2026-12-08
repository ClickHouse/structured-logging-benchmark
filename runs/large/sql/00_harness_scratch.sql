-- Large run, harness test: a scratch copy of the two proposed tables, to exercise the measurement harness
-- (scripts/bench.py) on this service's read path while the benchmark tables are being built. Twelve seconds of the
-- dataset (the 9 second window and three seconds around the trace of Q10), the table definitions and expressions of
-- runs/large/sql/00_scratch_acceptance.sql, with two differences that make the files look like those of the benchmark
-- tables: parts are written in the wide format whatever their size (min_bytes_for_wide_part = 0; a benchmark table is
-- one wide part, a part below 1 GiB would otherwise be compact and keep all marks in one file), and each table is
-- merged into one part. Not a benchmark table; nothing measured on it is a result.
-- The definitions are those of the proposal as it stood on 2026-12-04 at 15:17 UTC, when the test ran. The structured
-- table as it is measured has one index more, idx_trace_id (bloom filter on TraceId, added at 17:10 UTC by the
-- revised decision LD7 (a); runs/large/sql/03_structured.sql). This file predates that and is kept as it ran.
-- Build:  BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/00_harness_scratch.sql runs/large/raw/harness_test/scratch --replica <pod id> --only 01_create_database,02_create_structured,03_create_unstructured,04_load_structured,05_load_unstructured,06_optimize_structured,07_optimize_unstructured
-- Check:  ... --only 08_rows_and_parts        (repeat until each table has one part: OPTIMIZE is asynchronous here)
-- Drop:   ... --only 99_drop_scratch_database

-- name: 01_create_database
CREATE DATABASE IF NOT EXISTS harness_scratch

-- name: 02_create_structured
CREATE TABLE harness_scratch.logs_structured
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
SETTINGS min_bytes_for_wide_part = 0

-- name: 03_create_unstructured
CREATE TABLE harness_scratch.logs_unstructured
(
    `Timestamp` DateTime64(9, 'UTC'),
    `Line`      String,
    INDEX idx_line Line TYPE text(tokenizer = splitByNonAlpha, preprocessor = lower(Line))
)
ENGINE = MergeTree
ORDER BY Timestamp
SETTINGS min_bytes_for_wide_part = 0

-- name: 04_load_structured
INSERT INTO harness_scratch.logs_structured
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
INSERT INTO harness_scratch.logs_unstructured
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
FROM harness_scratch.logs_structured
SETTINGS parallel_distributed_insert_select = 0, max_insert_threads = 8

-- name: 06_optimize_structured
OPTIMIZE TABLE harness_scratch.logs_structured FINAL

-- name: 07_optimize_unstructured
OPTIMIZE TABLE harness_scratch.logs_unstructured FINAL

-- name: 08_rows_and_parts
SELECT table, sum(rows) AS rows, count() AS parts, sum(data_compressed_bytes) AS compressed_bytes,
       sum(secondary_indices_compressed_bytes) AS index_bytes, groupUniqArray(part_type) AS part_types,
       (SELECT count() FROM system.merges WHERE database = 'harness_scratch') AS running_merges
FROM system.parts WHERE database = 'harness_scratch' AND active GROUP BY table ORDER BY table
FORMAT TSVWithNames

-- name: 99_drop_scratch_database
DROP DATABASE IF EXISTS harness_scratch SYNC
