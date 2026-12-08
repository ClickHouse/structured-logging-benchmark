"""Query settings shared by every script that times or validates a query. One definition, so that the
benchmark, the equivalence check, the plans and the design experiments all run under the same conditions.

SINGLE_REPLICA
    The service's default profile sets automatic_parallel_replicas_mode = 1: from the second execution of a query
    the server may split the read across all replicas. On this service (replicas on two different server versions)
    that returned wrong results: the same count came back 1x, 2x or 3x the true value, on every table tested, and
    one query failed with NOT_FOUND_COLUMN_IN_BLOCK (methodology.md, "Parallel replicas"). It also makes a
    query's latency depend on three replicas' caches instead of one. Every query is therefore executed by the one
    replica it is sent to. automatic_parallel_replicas_mode itself cannot be changed by a client on this service
    (experimental-tier setting), enable_parallel_replicas = 0 can; max_parallel_replicas = 1 is a second guard.
    The harness also reads ProfileEvents['ParallelReplicasUsedCount'] for every run and rejects a run where it is not 0.

use_query_cache = 0
    Never return a stored result (decision D4). The query condition cache is left at its default (on).

use_skip_indexes_on_data_read = 0
    Evaluate skip and text indexes before reading, not while reading (decision D12), for both representations.

max_execution_time
    A query that runs longer than 30 minutes is recorded as a timeout.
"""

SINGLE_REPLICA = {"enable_parallel_replicas": 0, "max_parallel_replicas": 1}

# Used for design experiments, where index settings are the thing being varied.
BASE_SETTINGS = {"use_query_cache": 0, **SINGLE_REPLICA}

# Sent with every benchmark query, every equivalence check and every EXPLAIN.
QUERY_SETTINGS = {**BASE_SETTINGS, "use_skip_indexes_on_data_read": 0, "max_execution_time": 1800}
