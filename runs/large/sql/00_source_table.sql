-- Large run, step 0: the source table on the benchmark service of the large run.
-- The source files are ClickHouse Native, compressed with zstd, one per ten minutes of 2025-09-23 (UTC), in a
-- private bucket. The first three (00:00 to 00:30) are inserted unchanged into this table: same columns, same
-- types, nothing derived. Every benchmark table is derived from this table inside the service, never from the
-- files again. The table is not sorted (ORDER BY tuple()): it is only ever read in full or by a time filter.
-- Run with: BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/00_source_table.sql runs/large/raw/load

-- name: 01_create_database
CREATE DATABASE IF NOT EXISTS otel

-- name: 02_create_otel_logs
CREATE TABLE IF NOT EXISTS otel.otel_logs
(
    `Timestamp`          DateTime64(9)                        CODEC(Delta(8), ZSTD(1)),
    `TimestampTime`      DateTime                             CODEC(Delta(4), ZSTD(1)),
    `TraceId`            String                               CODEC(ZSTD(1)),
    `SpanId`             String                               CODEC(ZSTD(1)),
    `TraceFlags`         UInt8                                CODEC(ZSTD(1)),
    `SeverityText`       LowCardinality(String)               CODEC(ZSTD(1)),
    `SeverityNumber`     UInt8                                CODEC(ZSTD(1)),
    `ServiceName`        LowCardinality(String)               CODEC(ZSTD(1)),
    `Body`               String                               CODEC(ZSTD(1)),
    `ResourceSchemaUrl`  LowCardinality(String)               CODEC(ZSTD(1)),
    `ResourceAttributes` Map(LowCardinality(String), String)  CODEC(ZSTD(1)),
    `ScopeSchemaUrl`     LowCardinality(String)               CODEC(ZSTD(1)),
    `ScopeName`          String                               CODEC(ZSTD(1)),
    `ScopeVersion`       LowCardinality(String)               CODEC(ZSTD(1)),
    `ScopeAttributes`    Map(LowCardinality(String), String)  CODEC(ZSTD(1)),
    `LogAttributes`      Map(LowCardinality(String), String)  CODEC(ZSTD(1))
)
ENGINE = MergeTree
ORDER BY tuple()
