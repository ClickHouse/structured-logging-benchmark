"""Query settings shared by every script that times or validates a query. One definition, so that the
benchmark, the equivalence check, the plans and the design experiments all run under the same conditions.

SINGLE_REPLICA
    Every query is executed by the one replica it is sent to (decision D17), so that its latency depends on that
    replica's memory, CPU and caches and on no other replica's. The harness also reads
    ProfileEvents['ParallelReplicasUsedCount'] for every run and rejects a run where it is not 0.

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
