-- Large run: the record of how otel.otel_logs was loaded, read back from the service's own query log.
-- The three files were sent by runs/large/load_source.sh from the client VM, one INSERT ... SELECT ... FROM input() each.
-- Run with: BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/00_source_load_record.sql runs/large/raw/load

-- name: 03_source_inserts_in_query_log
SELECT query_id, toString(type) AS type, event_time, round(query_duration_ms / 1000, 1) AS seconds,
       written_rows, written_bytes, read_rows, formatReadableSize(memory_usage) AS peak_memory,
       arrayElement(splitByChar('-', splitByChar('.', hostName())[1]), -2) AS replica,
       Settings['max_insert_threads'] AS max_insert_threads, Settings['parallel_distributed_insert_select'] AS parallel_distributed_insert_select,
       Settings['insert_deduplicate'] AS insert_deduplicate,
       round(ProfileEvents['OSCPUVirtualTimeMicroseconds'] / 1e6, 1) AS cpu_seconds, exception_code
FROM clusterAllReplicas('default', system.query_log)
WHERE event_date >= '2026-12-04' AND query_id LIKE 'load-source-%' AND type != 'QueryStart'
ORDER BY event_time
FORMAT TSVWithNames

-- name: 04_source_table_after_load
SELECT count() AS rows, countIf(Timestamp < '2025-09-23 00:29:24') AS rows_below_T,
       min(Timestamp) AS first_timestamp, max(Timestamp) AS last_timestamp
FROM otel.otel_logs
FORMAT Vertical

-- name: 05_parts_of_the_source_table
SELECT name, rows, formatReadableSize(bytes_on_disk) AS size, part_type, level, modification_time
FROM system.parts WHERE active AND database = 'otel' AND table = 'otel_logs' ORDER BY modification_time
FORMAT TSVWithNames

-- name: 06_writes_and_merges_through_the_cache_servers
-- Which path inserts and merges of the source table took, from the part log of every replica: bytes written to object
-- storage through the cache servers, and, for what merges read through the cache servers, how much those servers had
-- in their cache and how much they had to fetch from object storage.
SELECT arrayElement(splitByChar('-', splitByChar('.', hostName())[1]), -2) AS replica, toString(event_type) AS event,
       count() AS events, sum(rows) AS rows, formatReadableSize(sum(size_in_bytes)) AS size,
       sum(ProfileEvents['DistrCacheObjectStorageWriteBytes']) AS written_through_cache_servers_bytes,
       sum(ProfileEvents['DistrCacheReceivedDataPacketsBytes']) AS read_through_cache_servers_bytes,
       sum(ProfileEvents['DistrCacheServerCachedReadBufferCacheReadBytes']) AS of_which_from_their_cache_bytes,
       sum(ProfileEvents['DistrCacheServerCachedReadBufferObjectStorageReadBytes']) AS of_which_fetched_from_object_storage_bytes,
       sum(ProfileEvents['ReadBufferFromS3Bytes']) AS read_from_object_storage_directly_bytes,
       sum(ProfileEvents['PageCacheReadBytes']) AS read_through_page_cache_bytes
FROM clusterAllReplicas('default', system.part_log)
WHERE event_date >= '2026-12-04' AND database = 'otel' AND table = 'otel_logs' AND event_type IN ('NewPart', 'MergeParts')
GROUP BY replica, event ORDER BY event DESC, replica
FORMAT TSVWithNames

-- name: 07_largest_merges
SELECT arrayElement(splitByChar('-', splitByChar('.', hostName())[1]), -2) AS replica, event_time, round(duration_ms / 1000) AS seconds,
       rows, formatReadableSize(size_in_bytes) AS size, part_name, length(merged_from) AS source_parts,
       ProfileEvents['DistrCacheObjectStorageWriteBytes'] AS written_through_cache_servers_bytes,
       ProfileEvents['DistrCacheReceivedDataPacketsBytes'] AS read_through_cache_servers_bytes,
       ProfileEvents['ReadBufferFromS3Bytes'] AS read_from_object_storage_directly_bytes,
       ProfileEvents['PageCacheReadBytes'] AS read_through_page_cache_bytes,
       formatReadableSize(peak_memory_usage) AS peak_memory
FROM clusterAllReplicas('default', system.part_log)
WHERE event_date >= '2026-12-04' AND database = 'otel' AND table = 'otel_logs' AND event_type = 'MergeParts' AND size_in_bytes > 2e9
ORDER BY event_time
FORMAT TSVWithNames
