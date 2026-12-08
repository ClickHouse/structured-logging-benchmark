-- Phase 3, step 3: the structured representation of the large run.
-- Run with: BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/03_structured.sql runs/large/raw/load --only 02_load_logs_structured --suffix <slice> --set "FROM=<from>" --set "TO=<to>" --replica <pod id>
--           BENCH_DATASET=large python3 scripts/settle.py bench.logs_structured 999979001 --replica <pod id>
-- (runs/large/build_tables.sh holds the slices that were used and the order of the statements.)
--
-- The design is the one the small run arrived at by experiment, carried over to this data and not derived again
-- (decision LD7); the six fields that differ are those of decision LD1, in the positions of the fields they
-- replace.
-- Sort key   (ServiceName, SeverityText, Timestamp)
-- Codecs     Delta on the timestamp, T64 on the two wide integers, ZSTD(6) on the body, ZSTD(1) elsewhere
--            (ZSTD(1) is what ClickHouse Cloud applies by default; it is written out so the table is the same anywhere)
-- Indexes    text index on Body (same tokenizer and preprocessor as the unstructured line index),
--            minmax on AmountCents and GrpcStatusCode, where the small run has them on DurationMs and HttpStatusCode,
--            and a bloom filter on TraceId, which the small run does not have (decision LD7, revised)
-- This is the final definition: a rebuild with this file gives the table that is measured. Two questions were
-- tested on the full, merged table (an index on TraceId for Q10, and whether each minmax index does anything;
-- runs/large/sql/04_design_tests.sql). Both minmax indexes stay, and the bloom filter on TraceId is kept.
-- The table on the service was loaded and merged without idx_trace_id; the index was added to the merged part
-- afterwards with ALTER TABLE ... ADD INDEX and MATERIALIZE INDEX (statements 09 and 10 of that file). The
-- columns were not touched by it (runs/large/methodology.md, "The two design points of LD7").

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
    `ProductId`      LowCardinality(String) CODEC(ZSTD(1)),
    `LoyaltyLevel`   LowCardinality(String) CODEC(ZSTD(1)),
    `CardType`       LowCardinality(String) CODEC(ZSTD(1)),
    `GrpcStatusCode` UInt16                 CODEC(ZSTD(1)),
    `AmountCents`    UInt32                 CODEC(T64, ZSTD(1)),
    `Quantity`       UInt64                 CODEC(T64, ZSTD(1)),
    `Body`           String                 CODEC(ZSTD(6)),
    INDEX idx_body Body TYPE text(tokenizer = splitByNonAlpha, preprocessor = lower(Body)),
    INDEX idx_amount AmountCents TYPE minmax GRANULARITY 1,
    INDEX idx_status GrpcStatusCode TYPE minmax GRANULARITY 1,
    INDEX idx_trace_id TraceId TYPE bloom_filter(0.01) GRANULARITY 1
)
ENGINE = MergeTree
ORDER BY (ServiceName, SeverityText, Timestamp)

-- name: 02_load_logs_structured
-- parallel_distributed_insert_select = 0: see runs/large/sql/02_unstructured.sql.
INSERT INTO bench.logs_structured
SELECT Timestamp, ServiceName, SeverityText, TraceId, K8sNamespace, K8sNodeName, K8sPodName, ProductId, LoyaltyLevel,
       CardType, GrpcStatusCode, AmountCents, Quantity, Body
FROM bench.logs_base
WHERE Timestamp >= toDateTime64('@FROM@', 9, 'UTC')
  AND Timestamp <  toDateTime64('@TO@', 9, 'UTC')
SETTINGS parallel_distributed_insert_select = 0, max_insert_threads = 8

-- name: 03_structured_fingerprint
-- Same two hashes as runs/large/sql/02_unstructured.sql (04 and 05): every value of every row equals the snapshot.
SELECT
    count() AS rows,
    sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body)) AS row_fingerprint_sum,
    sum(cityHash64(K8sNamespace, K8sNodeName, K8sPodName, CardType, GrpcStatusCode, AmountCents, Quantity,
                   ProductId, LoyaltyLevel)) AS other_fields_fingerprint_sum
FROM bench.logs_structured
FORMAT Vertical
