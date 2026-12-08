-- Large run, Phase 1: where the statements of stage 1 read table data from, out of the query log of every replica.
-- Companion of runs/large/read_path_probe.py. One row per SQL file of this stage, plus the heaviest single statement.
-- Run with: BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/00_read_path_record.sql runs/large/raw/config

-- name: read_path_of_stage1_statements
SELECT splitByString('-', query_id)[2] AS sql_file, count() AS statements,
       sum(read_rows) AS read_rows,
       sum(ProfileEvents['PageCacheHits']) AS page_cache_hits, sum(ProfileEvents['PageCacheMisses']) AS page_cache_misses,
       sum(ProfileEvents['PageCacheReadBytes']) AS read_through_page_cache_bytes,
       sum(ProfileEvents['DistrCacheReceivedDataPacketsBytes']) AS received_from_cache_servers_bytes,
       sum(ProfileEvents['DistrCacheServerCachedReadBufferCacheReadBytes']) AS of_which_out_of_their_cache_bytes,
       sum(ProfileEvents['DistrCacheServerCachedReadBufferObjectStorageReadBytes']) AS of_which_fetched_from_object_storage_bytes,
       sum(ProfileEvents['S3GetObject']) AS object_storage_requests_by_the_replica,
       sum(ProfileEvents['ReadBufferFromS3Bytes']) AS read_from_object_storage_by_the_replica_bytes
FROM clusterAllReplicas('default', system.query_log)
WHERE event_date >= '2026-12-04' AND type = 'QueryFinish' AND query_id LIKE 'sqlfile-%' AND query_kind = 'Select'
GROUP BY sql_file ORDER BY sql_file
FORMAT TSVWithNames

-- name: heaviest_statements_by_bytes_from_cache_servers
SELECT substring(query_id, 9, 70) AS statement, event_time, round(query_duration_ms / 1000, 1) AS seconds, read_rows,
       ProfileEvents['PageCacheHits'] AS page_cache_hits, ProfileEvents['PageCacheMisses'] AS page_cache_misses,
       ProfileEvents['PageCacheReadBytes'] AS read_through_page_cache_bytes,
       ProfileEvents['DistrCacheReceivedDataPacketsBytes'] AS received_from_cache_servers_bytes,
       ProfileEvents['DistrCacheServerCachedReadBufferCacheReadBytes'] AS of_which_out_of_their_cache_bytes,
       ProfileEvents['DistrCacheServerCachedReadBufferObjectStorageReadBytes'] AS of_which_fetched_from_object_storage_bytes,
       ProfileEvents['S3GetObject'] AS object_storage_requests_by_the_replica
FROM clusterAllReplicas('default', system.query_log)
WHERE event_date >= '2026-12-04' AND type = 'QueryFinish' AND query_id LIKE 'sqlfile-%' AND query_kind = 'Select'
ORDER BY received_from_cache_servers_bytes DESC LIMIT 8
FORMAT TSVWithNames
