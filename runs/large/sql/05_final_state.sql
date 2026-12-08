-- Large run, Phase 3: the state in which stage 2 leaves the service. Every statement only reads.
-- Run with: BENCH_DATASET=large python3 scripts/run_sql_file.py BENCH runs/large/sql/05_final_state.sql runs/large/raw/load/final_state --replica <pod id>

-- name: 01_row_counts
SELECT
    (SELECT count() FROM otel.otel_logs) AS otel_logs,
    (SELECT count() FROM bench.logs_base) AS logs_base,
    (SELECT count() FROM bench.logs_structured) AS logs_structured,
    (SELECT count() FROM bench.logs_unstructured) AS logs_unstructured
FORMAT Vertical

-- name: 02_active_parts_as_every_replica_sees_them
-- Storage is shared: every replica has to list the same parts. A replica is named by its short pod id.
SELECT splitByChar('-', hostName())[-2] AS replica, database, table, count() AS active_parts, sum(rows) AS rows,
       sum(bytes_on_disk) AS bytes_on_disk, max(level) AS highest_merge_level,
       if(count() = 1, any(name), '') AS the_one_part
FROM clusterAllReplicas('default', system.parts)
WHERE active AND database NOT IN ('system', 'INFORMATION_SCHEMA', 'information_schema')
GROUP BY replica, database, table
ORDER BY database, table, replica
FORMAT Vertical

-- name: 03_merges_and_mutations
-- Tables of the system database (the logs of the server) are counted apart: the server writes and merges them
-- all the time, and nothing a client does ends that.
SELECT
    (SELECT max(c) FROM (SELECT count() AS c FROM clusterAllReplicas('default', system.parts)
                         WHERE active AND database NOT IN ('system', 'INFORMATION_SCHEMA', 'information_schema')
                         GROUP BY hostName(), database, table)) AS most_active_parts_of_any_table,
    (SELECT count() FROM clusterAllReplicas('default', system.merges) WHERE database != 'system') AS merges_and_mutations_running,
    (SELECT count() FROM clusterAllReplicas('default', system.mutations) WHERE database != 'system' AND NOT is_done) AS mutations_not_done,
    (SELECT count() FROM system.mutations WHERE database != 'system') AS mutations_recorded,
    (SELECT count() FROM clusterAllReplicas('default', system.merges) WHERE database = 'system') AS merges_of_system_tables_running
FORMAT Vertical

-- name: 04_sql_functions
-- The functions of the card data rewrite are dropped when the stage ends (01_base_snapshot.sql, statements 15 to 21).
SELECT count() AS sql_functions, groupArray(name) AS names
FROM system.functions
WHERE origin = 'SQLUserDefined'
FORMAT Vertical

-- name: 05_tables
SELECT database, name, engine, total_rows, total_bytes
FROM system.tables
WHERE database NOT IN ('system', 'INFORMATION_SCHEMA', 'information_schema')
ORDER BY database, name
FORMAT Vertical

-- name: 06_skip_indexes
SELECT table, name, type_full, expr, granularity, data_compressed_bytes, data_uncompressed_bytes, marks_bytes
FROM system.data_skipping_indices
WHERE database = 'bench'
ORDER BY table, name
FORMAT Vertical

-- name: 07_definition_of_logs_structured
SELECT create_table_query FROM system.tables WHERE database = 'bench' AND name = 'logs_structured' FORMAT TSVRaw

-- name: 08_definition_of_logs_unstructured
SELECT create_table_query FROM system.tables WHERE database = 'bench' AND name = 'logs_unstructured' FORMAT TSVRaw

-- name: 09_definition_of_logs_base
SELECT create_table_query FROM system.tables WHERE database = 'bench' AND name = 'logs_base' FORMAT TSVRaw
