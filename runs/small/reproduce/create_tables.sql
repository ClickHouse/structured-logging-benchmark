-- The two tables of the 68-million-row benchmark, as measured in the published run.
-- `bench.` is replaced by the database given to reproduce/run.py (--database).
-- Codecs are written out in full. ClickHouse Cloud compresses with ZSTD(1) when no codec is given, a
-- self-managed server with LZ4; naming the codec makes the tables the same everywhere.

-- name: create_logs_unstructured
-- One typed column (the timestamp, which is also the sort key) and the whole record as one log line.
CREATE TABLE IF NOT EXISTS bench.logs_unstructured
(
    `Timestamp` DateTime64(9, 'UTC') CODEC(ZSTD(1)),
    `Line`      String               CODEC(ZSTD(1)),
    INDEX idx_line Line TYPE text(tokenizer = splitByNonAlpha, preprocessor = lower(Line))
)
ENGINE = MergeTree
ORDER BY Timestamp

-- name: create_logs_structured
-- One typed column per field. Sort key, codecs and indexes as chosen by the design experiments (runs/small/methodology.md).
CREATE TABLE IF NOT EXISTS bench.logs_structured
(
    `Timestamp`      DateTime64(9, 'UTC')   CODEC(Delta(8), ZSTD(1)),
    `ServiceName`    LowCardinality(String) CODEC(ZSTD(1)),
    `SeverityText`   LowCardinality(String) CODEC(ZSTD(1)),
    `TraceId`        String                 CODEC(ZSTD(1)),
    `K8sNamespace`   LowCardinality(String) CODEC(ZSTD(1)),
    `K8sNodeName`    LowCardinality(String) CODEC(ZSTD(1)),
    `K8sPodName`     LowCardinality(String) CODEC(ZSTD(1)),
    `UrlPath`        LowCardinality(String) CODEC(ZSTD(1)),
    `UserAgent`      LowCardinality(String) CODEC(ZSTD(1)),
    `HttpMethod`     LowCardinality(String) CODEC(ZSTD(1)),
    `HttpStatusCode` UInt16                 CODEC(ZSTD(1)),
    `DurationMs`     UInt32                 CODEC(T64, ZSTD(1)),
    `BytesSent`      UInt64                 CODEC(T64, ZSTD(1)),
    `Body`           String                 CODEC(ZSTD(6)),
    INDEX idx_body Body TYPE text(tokenizer = splitByNonAlpha, preprocessor = lower(Body)),
    INDEX idx_duration DurationMs TYPE minmax GRANULARITY 1,
    INDEX idx_status HttpStatusCode TYPE minmax GRANULARITY 1
)
ENGINE = MergeTree
ORDER BY (ServiceName, SeverityText, Timestamp)
