-- Large run, Phase 3: two design questions tested on the full structured table (decision LD7).
-- The table is loaded and merged into one part with the design of runs/large/sql/03_structured.sql. This file
-- holds the statements that add what is tested, show its size, and remove what is not kept. The timings between
-- them are taken by runs/large/design_tests.py, which switches single indexes off per statement with
-- ignore_data_skipping_indices, so every case reads the same table. runs/large/design_tests.sh holds the order
-- in which everything ran:
--   bash runs/large/design_tests.sh <pod id> add     statements 01 to 03, then 04 to 07 (results under the suffix after_add)
--   bash runs/large/design_tests.sh <pod id> time    the timings
--   bash runs/large/design_tests.sh <pod id> drop 08_drop_trace_indexes    then 04 to 07 (suffix final)
--   bash runs/large/design_tests.sh <pod id> keep    statements 09 and 10, then 04 to 07 (suffix kept) and the checks
-- Outcome: under the rule as first written no index on TraceId was kept (statement 08). The engineer running the
-- benchmark then revised the decision on the figures of the test: the bloom filter with a false positive rate of
-- 1 in 100 is kept, under the name idx_trace_id (statements 09 and 10). Both minmax indexes stay. The table that
-- is measured is the one of 03_structured.sql, which names all four indexes.

-- name: 01_add_trace_indexes
-- (a) Three candidates for the trace lookup of Q10: a bloom filter per granule with a false positive rate of
-- 1 in 100 (the one LD7 names), the same with 1 in 1000 (fewer granules read for nothing, a larger index), and a
-- text index that takes each trace id as one token (tokenizer = array: no splitting).
ALTER TABLE bench.logs_structured
    ADD INDEX idx_trace_bloom TraceId TYPE bloom_filter(0.01) GRANULARITY 1,
    ADD INDEX idx_trace_bloom3 TraceId TYPE bloom_filter(0.001) GRANULARITY 1,
    ADD INDEX idx_trace_text TraceId TYPE text(tokenizer = array)

-- name: 02_materialize_trace_bloom_filters
-- Builds the index files for the existing part. The statement returns at once; the part is rewritten in the
-- background (a mutation), and runs/large/design_tests.sh waits until system.mutations reports it done.
ALTER TABLE bench.logs_structured
    MATERIALIZE INDEX idx_trace_bloom, MATERIALIZE INDEX idx_trace_bloom3

-- name: 03_materialize_trace_text_index
-- A mutation of its own, so that a failure of this build would leave the bloom filters in place.
ALTER TABLE bench.logs_structured MATERIALIZE INDEX idx_trace_text

-- name: 04_mutations
SELECT mutation_id, command, create_time, is_done, parts_to_do, latest_fail_reason
FROM system.mutations WHERE database = 'bench' AND table = 'logs_structured'
ORDER BY create_time
FORMAT Vertical

-- name: 05_index_sizes
SELECT name, type_full, expr, granularity, data_compressed_bytes, data_uncompressed_bytes, marks_bytes,
       formatReadableSize(data_compressed_bytes + marks_bytes) AS on_disk
FROM system.data_skipping_indices WHERE database = 'bench' AND table = 'logs_structured'
ORDER BY name
FORMAT Vertical

-- name: 06_parts
SELECT count() AS active_parts, sum(rows) AS rows, groupArray(name) AS names, sum(bytes_on_disk) AS bytes_on_disk,
       sum(data_compressed_bytes) AS data_compressed_bytes, sum(secondary_indices_compressed_bytes) AS index_compressed_bytes
FROM system.parts WHERE database = 'bench' AND table = 'logs_structured' AND active
FORMAT Vertical

-- name: 07_mutation_times
-- How long each rewrite of the part took and what it read and wrote, from the part log of every replica.
SELECT splitByChar('-', hostName())[-2] AS replica, event_time, part_name, merged_from, duration_ms, rows, size_in_bytes,
       peak_memory_usage, read_rows, read_bytes
FROM clusterAllReplicas('default', system.part_log)
WHERE database = 'bench' AND table = 'logs_structured' AND event_type = 'MutatePart' AND event_date >= today() - 1
ORDER BY event_time
FORMAT Vertical

-- name: 08_drop_trace_indexes
-- Outcome of (a): no candidate is kept (runs/large/methodology.md, "The two design points of LD7"). Removes the
-- three indexes from the definition of the table and their files from the part; the part is rewritten in the
-- background once more, and the columns are not touched.
ALTER TABLE bench.logs_structured
    DROP INDEX idx_trace_bloom, DROP INDEX idx_trace_bloom3, DROP INDEX idx_trace_text

-- name: 09_add_trace_index
-- The revised decision LD7 (a): the first of the three candidates is kept. It is added again under the name the
-- table keeps, idx_trace_id.
ALTER TABLE bench.logs_structured
    ADD INDEX idx_trace_id TraceId TYPE bloom_filter(0.01) GRANULARITY 1

-- name: 10_materialize_trace_index
-- Builds the index for the existing part, in the background; runs/large/design_tests.sh waits for it.
ALTER TABLE bench.logs_structured MATERIALIZE INDEX idx_trace_id
