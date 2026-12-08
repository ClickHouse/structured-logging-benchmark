-- Phase 3, step 3: the structured representation, as chosen by the design experiments
-- (scripts/experiments.py, scripts/codec_lab.py; reasoning in methodology.md).
-- Run with: python3 scripts/run_sql_file.py BENCH sql/03_structured.sql raw/load --replica <pod id>
--           python3 scripts/settle.py bench.logs_structured 68049604 --replica <pod id>
--
-- Sort key   (ServiceName, SeverityText, Timestamp)   chosen among 12 candidates
-- Codecs     Delta on the timestamp, T64 on the two wide integers, ZSTD(6) on the body, ZSTD(1) elsewhere
--            (ZSTD(1) is what ClickHouse Cloud applies by default; it is written out so the table is the same anywhere)
-- Types      as approved, except UrlPath: LowCardinality(String) (55,314 distinct values; 71% smaller than String)
-- Indexes    text index on Body (same tokenizer and preprocessor as the unstructured line index),
--            minmax on DurationMs and HttpStatusCode
-- Not added  a bloom filter, text index or projection on TraceId: each was built and measured, none made the
--            trace lookup faster than scanning the column, and each cost 28 to 537 MiB

-- name: 01_create_logs_structured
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

-- name: 02_load_logs_structured
-- parallel_distributed_insert_select = 0: see sql/02_unstructured.sql.
INSERT INTO bench.logs_structured
SELECT Timestamp, ServiceName, SeverityText, TraceId, K8sNamespace, K8sNodeName, K8sPodName, UrlPath, UserAgent,
       HttpMethod, HttpStatusCode, DurationMs, BytesSent, Body
FROM bench.logs_base
SETTINGS parallel_distributed_insert_select = 0, max_insert_threads = 8

-- name: 03_structured_fingerprint
-- Same two hashes as sql/02_unstructured.sql (04 and 05): every value of every row equals the snapshot.
SELECT
    count() AS rows,
    sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body)) AS row_fingerprint_sum,
    sum(cityHash64(K8sNamespace, K8sNodeName, K8sPodName, HttpMethod, HttpStatusCode, DurationMs, BytesSent,
                   toString(UrlPath), UserAgent)) AS other_fields_fingerprint_sum
FROM bench.logs_structured
FORMAT Vertical
