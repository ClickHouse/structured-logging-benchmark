-- The records in arrival (time) order, inside the service, for the ingestion-cost test (scripts/ingest_test.py).
-- Both tables hold the benchmark records in arrival order, with default codecs and no skip indexes:
--   bench.logs_base    the typed snapshot (created by sql/01_base_snapshot.sql)
--   bench.lines_base   the same records as (Timestamp, Line), created here from bench.logs_unstructured
-- Version 1 of the benchmark inserted straight from these two tables. Since version 2 they are
--   the source of the published Native files (scripts/export_native.py), which the ingestion test reads, and
--   the input of its control run "records taken from tables inside the service" (ingest_test.py --input tables).
-- Run with: python3 scripts/run_sql_file.py BENCH sql/04_ingest_sources.sql raw/load --replica <pod id>

-- name: 01_create_lines_base
CREATE TABLE IF NOT EXISTS bench.lines_base
(
    `Timestamp` DateTime64(9, 'UTC'),
    `Line`      String
)
ENGINE = MergeTree
ORDER BY Timestamp

-- name: 02_load_lines_base
INSERT INTO bench.lines_base
SELECT Timestamp, Line
FROM bench.logs_unstructured
SETTINGS parallel_distributed_insert_select = 0, max_insert_threads = 8

-- name: 03_lines_base_check
SELECT count() AS rows, sum(cityHash64(Timestamp, Line)) AS fingerprint,
       (SELECT sum(cityHash64(Timestamp, Line)) FROM bench.logs_unstructured) AS fingerprint_of_unstructured
FROM bench.lines_base
FORMAT Vertical
