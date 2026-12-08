#!/usr/bin/env python3
"""Benchmark runner: restart, verify, run each query five times on one replica, capture query-log statistics.

Protocol for every (query, representation) group at a given service size:
  1. stop the service, wait for 'stopped'; start it, wait until READY (see wait_ready)
  2. verify the server-reported allocation of every replica and the row counts of both tables
  3. record cache state on the measured replica before the first execution
  4. run the query RUNS (5) times back to back on ONE replica (the "primary"), one at a time, each with its own
     query_id. Requests are pinned with a keep-alive connection, so "the replica has already executed this
     query" is true by construction for runs 2 to 5.
  5. run the query once on a second replica that has not seen it since the restart (a second post-restart sample)
  6. flush logs on every replica and copy the query_log row of each execution into raw/results/runs.jsonl

Run 1 is the post-restart ("cold") measurement; "hot" is the fastest of runs 2 to 5.
Only replicas on the service's declared server version are measured (see methodology.md, "mixed versions").
Nothing is retried silently: errors and timeouts are stored as such.

Two read paths. What a service reads table data through decides what "cold" can mean, so it is a property of
the dataset's service, set in the block "protocol" of the dataset's dataset.json (scripts/dataset.py):

  local_disk_cache (the default, the 68-million-row run)
      Table data is read through a cache on the replica's local disk. Cold is run 1 after the restart and the
      emptying of every cache. Nothing in this file differs from what that run executed.
  distributed_cache (runs/large)
      Table data is read through the server's userspace page cache (memory) and, behind it, cache servers
      shared in the region; the local disk cache is not used. A restart and SYSTEM DROP PAGE CACHE empty the
      page cache, nothing a client may do empties the cache servers. Run 1 is therefore sent with the
      dataset's "cold_run_settings" (force_read_through_distributed_cache = 0): the replica reads from object
      storage itself and uses neither layer. Runs 2 to 6 use the service's default path. For every run the
      harness records where its bytes came from (page cache, cache servers out of their cache, cache servers
      from object storage, the replica from object storage) and checks it against what the run is meant to
      be; a run 1 that did not read from object storage alone is marked invalid and gives no cold figure.
      Runs 2 (primary) and 6 (second replica) are each the first run on the default path on a replica whose
      page cache holds nothing of the query.

Usage:
  bench.py run --size 32 [--tag baseline] [--reps structured,unstructured] [--queries q01,q02] [--no-restart] [--force]
  bench.py resize --size 16          stop, set every replica to 16 GiB while stopped, start, wait until ready
  bench.py counts
  bench.py stop
  bench.py recheck [--apply --reason TEXT]   re-evaluate the stored records with the read path check as it is now
"""
import argparse
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chcloud import Cloud, load_env  # noqa: E402
from bench_settings import BASE_SETTINGS, QUERY_SETTINGS  # noqa: E402
from chsql import Client, QueryError, cluster_probe, short_host  # noqa: E402
from snapshot_config import snapshot  # noqa: E402

from dataset import EXPECTED_ROWS, MEASURE_VERSION_PREFIX, REPO, ROOT, setting  # noqa: E402,F401  see dataset.py
RESULTS = os.path.join(ROOT, "raw", "results")
CATALOG = os.path.join(ROOT, "queries", "catalog.json")

RUNS = 5
REPLICAS = 3

# What differs between services: block "protocol" of the dataset's dataset.json. Every default below is the
# 68-million-row run, which has no dataset.json; with the defaults this file sends what it sent for that run.
READ_PATH = setting("protocol.read_path", "local_disk_cache")
if READ_PATH not in ("local_disk_cache", "distributed_cache"):
    raise SystemExit(f"dataset.json: protocol.read_path = {READ_PATH!r}; known: local_disk_cache, distributed_cache")
DISTRIBUTED = READ_PATH == "distributed_cache"
# Sent with run 1 only, on top of QUERY_SETTINGS, when the group empties the caches (restart or --clear-caches).
COLD_RUN_SETTINGS = dict(setting("protocol.cold_run_settings", {}) or {})
# Readiness additionally requires every replica to report one server version, on MEASURE_VERSION_PREFIX.
ONE_VERSION = bool(setting("protocol.readiness_requires_one_version", False))
# For tests of the harness on a service that is busy with something else: readiness ignores running merges
# and mutations, and every record says so. Never set for a measurement.
ALLOW_ACTIVITY = bool(setting("protocol.test_allow_background_activity", False))

# Settings sent with every benchmark query, identical for both representations: scripts/bench_settings.py.
# Everything else is the service default, including use_query_condition_cache = 1 (decision D7).
CLIENT_TIMEOUT_S = 2100

QUERY_LOG_SQL = """
SELECT query_id, toString(type) AS type, hostName() AS host,
       toString(query_start_time_microseconds) AS started_at, query_duration_ms,
       read_rows, read_bytes, result_rows, result_bytes, memory_usage, peak_threads_usage,
       exception_code, substring(exception, 1, 500) AS exception,
       toString(query_cache_usage) AS query_cache_usage,
       columns, tables, used_functions,
       ProfileEvents AS profile_events,
       Settings AS settings_changed
FROM clusterAllReplicas('default', system.query_log)
WHERE event_date >= today() - 1 AND query_id IN ({ids})
  AND type IN ('QueryFinish', 'ExceptionWhileProcessing', 'ExceptionBeforeStart')
"""

# Run on the measured replica itself (pinned), so the values describe that replica. Cache sizes are in system.metrics.
# system.filesystem_cache lists every cached segment once per disk that uses the cache; on this service three disk
# definitions share one physical cache directory, so segments are counted by their file path (cache_path).
CACHE_STATE_SQL_LOCAL = """
WITH (SELECT mapFromArrays(groupArray(metric), groupArray(value)) FROM system.metrics
      WHERE metric IN ('MarkCacheBytes', 'IndexMarkCacheBytes', 'PrimaryIndexCacheBytes', 'QueryConditionCacheBytes',
                       'QueryConditionCacheEntries', 'TextIndexHeaderCacheBytes', 'TextIndexTokensCacheBytes',
                       'TextIndexPostingsCacheBytes', 'UncompressedCacheBytes', 'QueryCacheEntries', 'Merge', 'Query')) AS m
SELECT hostName() AS host, uptime() AS uptime_s,
       (SELECT sum(s) FROM (SELECT any(size) AS s FROM system.filesystem_cache GROUP BY cache_path)) AS fs_cache_bytes,
       (SELECT uniqExact(cache_path) FROM system.filesystem_cache) AS fs_cache_segments,
       m['MarkCacheBytes'] AS mark_cache_bytes, m['IndexMarkCacheBytes'] AS index_mark_cache_bytes,
       m['PrimaryIndexCacheBytes'] AS primary_index_cache_bytes,
       m['QueryConditionCacheBytes'] AS query_condition_cache_bytes, m['QueryConditionCacheEntries'] AS query_condition_cache_entries,
       m['TextIndexHeaderCacheBytes'] + m['TextIndexTokensCacheBytes'] + m['TextIndexPostingsCacheBytes'] AS text_index_cache_bytes,
       m['UncompressedCacheBytes'] AS uncompressed_cache_bytes, m['QueryCacheEntries'] AS query_result_cache_entries,
       (SELECT value FROM system.asynchronous_metrics WHERE metric = 'CGroupMemoryUsed') AS cgroup_memory_used_bytes,
       (SELECT sum(primary_key_bytes_in_memory) FROM system.parts WHERE database = '{db}' AND active) AS primary_key_bytes_in_memory,
       m['Merge'] AS running_merges, m['Query'] AS running_queries
"""

# The same record for a service that reads through the page cache and the cache servers: the same fields (the
# local disk cache is listed too, to show that it holds nothing), plus the page cache, which takes the place of
# the disk cache as "what of the tables is on the replica", and the cache servers this replica knows.
CACHE_STATE_SQL_DISTRIBUTED = """
WITH (SELECT mapFromArrays(groupArray(metric), groupArray(value)) FROM system.metrics
      WHERE metric IN ('MarkCacheBytes', 'IndexMarkCacheBytes', 'PrimaryIndexCacheBytes', 'QueryConditionCacheBytes',
                       'QueryConditionCacheEntries', 'TextIndexHeaderCacheBytes', 'TextIndexTokensCacheBytes',
                       'TextIndexPostingsCacheBytes', 'UncompressedCacheBytes', 'QueryCacheEntries', 'Merge', 'Query',
                       'PartMutation', 'PageCacheBytes', 'PageCacheCells', 'DistrCacheRegisteredServers',
                       'DistrCacheRegisteredServersCurrentAZ')) AS m
SELECT hostName() AS host, uptime() AS uptime_s,
       m['PageCacheBytes'] AS page_cache_bytes, m['PageCacheCells'] AS page_cache_cells,
       (SELECT sum(s) FROM (SELECT any(size) AS s FROM system.filesystem_cache GROUP BY cache_path)) AS fs_cache_bytes,
       (SELECT uniqExact(cache_path) FROM system.filesystem_cache) AS fs_cache_segments,
       m['MarkCacheBytes'] AS mark_cache_bytes, m['IndexMarkCacheBytes'] AS index_mark_cache_bytes,
       m['PrimaryIndexCacheBytes'] AS primary_index_cache_bytes,
       m['QueryConditionCacheBytes'] AS query_condition_cache_bytes, m['QueryConditionCacheEntries'] AS query_condition_cache_entries,
       m['TextIndexHeaderCacheBytes'] + m['TextIndexTokensCacheBytes'] + m['TextIndexPostingsCacheBytes'] AS text_index_cache_bytes,
       m['UncompressedCacheBytes'] AS uncompressed_cache_bytes, m['QueryCacheEntries'] AS query_result_cache_entries,
       (SELECT value FROM system.asynchronous_metrics WHERE metric = 'CGroupMemoryUsed') AS cgroup_memory_used_bytes,
       (SELECT sum(primary_key_bytes_in_memory) FROM system.parts WHERE database = '{db}' AND active) AS primary_key_bytes_in_memory,
       m['Merge'] AS running_merges, m['PartMutation'] AS running_mutations, m['Query'] AS running_queries,
       m['DistrCacheRegisteredServers'] AS cache_servers_registered, m['DistrCacheRegisteredServersCurrentAZ'] AS cache_servers_in_zone
"""

CACHE_STATE_SQL = CACHE_STATE_SQL_DISTRIBUTED if DISTRIBUTED else CACHE_STATE_SQL_LOCAL

# Distributed-cache read path only: taken on the measuring replica between two runs. It reads counters the server
# keeps in memory and no table, so it cannot warm or evict anything the next run reads.
RUN_STATE_SQL = """
SELECT m['PageCacheBytes'] AS page_cache_bytes, m['PageCacheCells'] AS page_cache_cells, m['MarkCacheBytes'] AS mark_cache_bytes,
       m['QueryConditionCacheEntries'] AS query_condition_cache_entries,
       m['Merge'] AS running_merges, m['PartMutation'] AS running_mutations, m['Query'] AS running_queries
FROM (SELECT mapFromArrays(groupArray(metric), groupArray(value)) AS m FROM system.metrics
      WHERE metric IN ('PageCacheBytes', 'PageCacheCells', 'MarkCacheBytes', 'QueryConditionCacheEntries', 'Merge', 'PartMutation', 'Query'))
"""
RUN_STATE_FIELDS = ("page_cache_bytes", "page_cache_cells", "mark_cache_bytes", "query_condition_cache_entries",
                    "running_merges", "running_mutations", "running_queries")


def cache_servers_zone(client):
    """Distributed-cache read path: the availability zone whose cache servers this replica reads from. A replica
    reads only from the cache servers of its own zone, so two replicas in different zones are served by different
    cache servers. Asked after the runs of a group; None if the server does not say."""
    try:
        rows = client.rows("SELECT any(availability_zone) AS zone FROM system.distributed_cache_registry WHERE from_current_availability_zone")
        return (rows[0]["zone"] or None) if rows else None
    except QueryError:
        return None


# Emptied explicitly on each measuring replica after the restart and before run 1 (--clear-caches), so that "cold"
# does not depend on what a restarted or reused node happens to hold. One statement per cache, from the SYSTEM
# statement reference; each is tried as SYSTEM DROP ... and, if the server rejects that spelling, SYSTEM CLEAR ...
CLEAR_CACHES = ["FILESYSTEM CACHE",            # local disk cache in front of object storage
                "MARK CACHE", "INDEX MARK CACHE", "PRIMARY INDEX CACHE",
                "UNCOMPRESSED CACHE", "INDEX UNCOMPRESSED CACHE",
                "TEXT INDEX CACHES",           # text index header, tokens and postings caches
                "QUERY CONDITION CACHE",
                "QUERY CACHE",                 # the result cache: never used here (use_query_cache = 0), emptied anyway
                "PAGE CACHE",                  # ClickHouse's userspace page cache
                "MMAP CACHE", "COMPILED EXPRESSION CACHE"]
CLEAR_EXTRA = ["SYSTEM UNLOAD PRIMARY KEY"]   # primary keys of all tables held in memory outside the cache
# Caches that exist only on the dataset's service (dataset.json, protocol.clear_caches_extra), emptied after the
# ones above. The large run's service has a cache of file metadata (which objects make up a file of a part),
# emptied per disk: DISK METADATA CACHE <disk of the tables>.
CLEAR_CACHES = CLEAR_CACHES + list(setting("protocol.clear_caches_extra", []) or [])


def clear_caches(client):
    """Run every cache-clearing statement on the replica this client is pinned to. Returns what was accepted."""
    done = []
    for what in CLEAR_CACHES:
        rec = None
        for verb in ("DROP", "CLEAR"):
            stmt = f"SYSTEM {verb} {what}"
            try:
                client.query(stmt, timeout=300)
                rec = {"statement": stmt, "ok": True}
                break
            except QueryError as exc:
                rec = {"statement": stmt, "ok": False, "error": str(exc)[:300]}
        done.append(rec)
    for stmt in CLEAR_EXTRA:
        try:
            client.query(stmt, timeout=300)
            done.append({"statement": stmt, "ok": True})
        except QueryError as exc:
            done.append({"statement": stmt, "ok": False, "error": str(exc)[:300]})
    return done


SETTINGS_OF_INTEREST = ("max_threads", "use_query_cache", "use_query_condition_cache", "enable_parallel_replicas",
                        "compile_expressions", "min_count_to_compile_expression", "use_skip_indexes",
                        "query_plan_direct_read_from_text_index", "use_uncompressed_cache", "max_memory_usage",
                        "enable_filesystem_cache", "compatibility", "optimize_read_in_order", "max_bytes_before_external_group_by",
                        "max_bytes_ratio_before_external_group_by", "use_skip_indexes_on_data_read")
if DISTRIBUTED:
    SETTINGS_OF_INTEREST += ("force_read_through_distributed_cache", "use_page_cache_with_distributed_cache",
                             "use_page_cache_for_disks_without_file_cache", "distributed_cache_read_only_from_current_az",
                             "read_from_distributed_cache_if_exists_otherwise_bypass_cache", "page_cache_block_size",
                             "page_cache_lookahead_blocks", "load_marks_asynchronously", "remote_filesystem_read_prefetch",
                             "automatic_parallel_replicas_mode")


# ---- distributed-cache read path: where a run's bytes came from, and whether that is what the run is meant to be ----
def read_path_record(pe):
    """Out of the ProfileEvents of one execution. Bytes are compressed bytes of table files.
    read_through_page_cache_bytes counts every byte read through the page cache, found there or not; what was
    not found is received from the cache servers, which report how much of it they had and how much they
    fetched from object storage at that moment. The last two fields are the replica reading object storage
    itself, which the default path of this service never does."""
    g = lambda k: int(pe.get(k, 0) or 0)
    return {
        "page_cache_hits": g("PageCacheHits"), "page_cache_misses": g("PageCacheMisses"),
        "read_through_page_cache_bytes": g("PageCacheReadBytes"),
        "received_from_cache_servers_bytes": g("DistrCacheReceivedDataPacketsBytes"),
        "cache_servers_had_bytes": g("DistrCacheServerCachedReadBufferCacheReadBytes"),
        "cache_servers_fetched_from_object_storage_bytes": g("DistrCacheServerCachedReadBufferObjectStorageReadBytes"),
        "replica_read_from_object_storage_bytes": g("ReadBufferFromS3Bytes"),
        "replica_object_storage_requests": g("S3GetObject"),
        "local_disk_cache_bytes": g("CachedReadBufferReadFromCacheBytes") + g("CachedReadBufferReadFromSourceBytes"),
        "mark_cache_hits": g("MarkCacheHits"), "mark_cache_misses": g("MarkCacheMisses"),
        "loaded_primary_index_files": g("LoadedPrimaryIndexFiles"),
        "query_condition_cache_hits": g("QueryConditionCacheHits"),
        "compressed_bytes_read": g("ReadCompressedBytes"),
        "cache_server_data_packets": g("DistrCacheReceivedDataPackets"), "selected_parts": g("SelectedParts"),
        "loaded_part_statistics": g("LoadedStatisticsMicroseconds") > 0,
    }


# One file is read on the default path whatever a query sets: the column statistics of a part (statistics.packed,
# some kilobytes; this service writes them for every column, auto_statistics_types). The server loads them when a
# query first plans over the part, or in its periodic refresh, and keeps them in memory; no cache statement unloads
# them, a restart does. A cold run that had to load them shows one small request to the cache servers and one page
# cache miss per part, next to everything else coming from object storage. The server does not always count the
# load under LoadedStatisticsMicroseconds, so the check goes by size: per part read at most one page cache miss (one
# block of the page cache) and at most bytes_per_part from the cache servers. That much is accepted and recorded;
# anything beyond it fails the check. The number of packets in which the cache servers send the file is written
# into the note and is no criterion. Until 2026-12-04 it was one (at most 2 packets per part); a run 1 that
# received exactly the statistics file in 3 packets showed that the count says how the file was sent, not what was
# received (runs/large/methodology.md). `bench.py recheck` re-evaluates stored records with the rule as it is here.
DEFAULT_PATH_ALLOWANCE = {"page_cache_misses_per_part": 1, "bytes_per_part": 2**20}


def read_path_check(kind, rp, first_on_replica):
    """kind 'cold' (run 1, sent with COLD_RUN_SETTINGS): everything came from object storage, read by the replica
    itself; neither the page cache nor the cache servers were used (except for the part statistics, see above),
    and no cache of the server knew the query.
    kind 'default': the service's own path; the replica makes no request to object storage. first_on_replica
    (runs 2 and 6): the page cache held nothing of the query, so table data had to come from the cache servers.
    Returns (failed, note): the list of what does not hold, empty when the run is what it is meant to be, and a
    remark on what was accepted."""
    failed, note = [], None
    if kind == "cold":
        if not (rp["replica_read_from_object_storage_bytes"] > 0 and rp["replica_object_storage_requests"] > 0):
            failed.append("the replica read nothing from object storage itself")
        through_default_path = (rp["received_from_cache_servers_bytes"] or rp["cache_servers_had_bytes"]
                                or rp["cache_servers_fetched_from_object_storage_bytes"] or rp["page_cache_hits"]
                                or rp["page_cache_misses"] or rp["read_through_page_cache_bytes"])
        if through_default_path:
            parts = max(rp["selected_parts"], 1)
            allow = DEFAULT_PATH_ALLOWANCE
            if (rp["page_cache_misses"] <= allow["page_cache_misses_per_part"] * parts
                    and rp["received_from_cache_servers_bytes"] <= allow["bytes_per_part"] * parts):
                note = (f"{rp['received_from_cache_servers_bytes']} bytes in {rp['cache_server_data_packets']} packet(s) came from the cache "
                        f"servers: the part's column statistics, which the server loads on its default path"
                        + ("" if rp["loaded_part_statistics"] else " (not counted under LoadedStatisticsMicroseconds in this run)"))
            else:
                failed.append(f"{rp['received_from_cache_servers_bytes']} bytes in {rp['cache_server_data_packets']} packets were received "
                              f"from the cache servers and the page cache was used ({rp['page_cache_hits']} hits, {rp['page_cache_misses']} "
                              f"misses): more than the statistics of {parts} part(s)")
        if rp["query_condition_cache_hits"]:
            failed.append("query condition cache hit on run 1")
        if not rp["mark_cache_misses"]:
            failed.append("no mark file was loaded by run 1")
    else:
        if rp["replica_read_from_object_storage_bytes"] or rp["replica_object_storage_requests"]:
            failed.append(f"the replica read {rp['replica_read_from_object_storage_bytes']} bytes from object storage itself on the default path")
        if first_on_replica and not rp["page_cache_misses"]:
            failed.append("no page cache miss on the first run on the default path")
    if rp["local_disk_cache_bytes"]:
        failed.append(f"{rp['local_disk_cache_bytes']} bytes were read through the local disk cache")
    return failed, note


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def append(name, record):
    os.makedirs(RESULTS, exist_ok=True)
    with open(os.path.join(RESULTS, name), "a") as fh:
        fh.write(json.dumps(record) + "\n")


def load_catalog():
    with open(CATALOG) as fh:
        cat = json.load(fh)
    if int(cat["dataset"]["rows"]) != EXPECTED_ROWS:
        raise SystemExit(f"{CATALOG} says {cat['dataset']['rows']} rows, the dataset is defined with {EXPECTED_ROWS} (scripts/dataset.py)")
    for q in cat["queries"]:
        q["sql_text"] = {}
        for rep, rel in q["sql"].items():
            with open(os.path.join(ROOT, rel)) as fh:
                q["sql_text"][rep] = fh.read().strip().rstrip(";")
    return cat


def wait_ready(cloud, client, sid, expect_mem_gib, timeout=1800, stable_probes=4, gap=5):
    """READY = API state 'running' AND exactly three replicas answer AND every replica reports the expected
    cgroup memory AND nothing is merging or mutating anywhere AND the same replica set is seen on four
    consecutive probes five seconds apart. API 'running' alone is not enough (see methodology.md).
    With protocol.readiness_requires_one_version, every replica must also report the same server version, on
    MEASURE_VERSION_PREFIX; if that is the only condition not met for ten minutes, the wait ends with an error
    that says so, because waiting longer does not change a version."""
    started, streak, last = time.time(), 0, None
    probe = {}
    version_only_since = None
    while time.time() - started < timeout:
        try:
            state = cloud.state(sid)
        except Exception:
            state = "<api-error>"
        ok = False
        if state == "running":
            probe = cluster_probe(client)
            reps = probe.get("replicas")
            if reps:
                names = tuple(r["replica"] for r in reps)
                ok = (len(reps) == REPLICAS
                      and all(int(r["cgroup_mem_bytes"] or 0) == expect_mem_gib * 2**30 for r in reps)
                      and (ALLOW_ACTIVITY or all(int(r["merges"] or 0) == 0 and int(r["mutations"] or 0) == 0 for r in reps))
                      and (last is None or names == last))
                last = names
                if ONE_VERSION:
                    versions = sorted({r["version"] for r in reps})
                    one = len(versions) == 1 and versions[0].startswith(MEASURE_VERSION_PREFIX)
                    if ok and not one:      # everything else holds: the version is the only condition not met
                        version_only_since = version_only_since or time.time()
                        if time.time() - version_only_since > 600:
                            raise RuntimeError(f"replicas report versions {versions}; this dataset requires one version on "
                                               f"{MEASURE_VERSION_PREFIX}x (dataset.json, protocol.readiness_requires_one_version)")
                    else:
                        version_only_since = None
                    ok = ok and one
        streak = streak + 1 if ok else 0
        if streak >= stable_probes:
            return probe["replicas"], time.time() - started
        time.sleep(gap)
    raise TimeoutError(f"service not ready after {timeout}s; last probe {json.dumps(probe)[:300]}")


def measured_replicas(replicas):
    """Replicas on the declared server version, sorted by name."""
    return sorted(r["replica"] for r in replicas if r["version"].startswith(MEASURE_VERSION_PREFIX))


def restart(cloud, client, sid, mem_gib):
    t0 = time.time()
    cloud.set_state(sid, "stop")
    cloud.wait_for(sid, "stopped", timeout=1800, quiet=True)
    t1 = time.time()
    cloud.set_state(sid, "start")
    cloud.wait_for(sid, "running", timeout=1800, quiet=True)
    t2 = time.time()
    reps, _ = wait_ready(cloud, client, sid, mem_gib)
    t3 = time.time()
    return {"stop_s": round(t1 - t0, 1), "start_to_api_running_s": round(t2 - t1, 1),
            "api_running_to_ready_s": round(t3 - t2, 1), "replicas": reps}


def verify_counts(client, cat, via="count"):
    """Both tables must hold exactly the loaded row count. via='count' runs SELECT count() (answered from part
    metadata); via='parts' sums system.parts so no table file is opened after a restart."""
    db, exp = cat["dataset"]["database"], int(cat["dataset"]["rows"])
    got = {}
    for rep, table in cat["dataset"]["tables"].items():
        if via == "count":
            got[rep] = int(client.query(f"SELECT count() FROM {db}.{table} FORMAT TSV", settings=BASE_SETTINGS)["text"].strip())
        else:
            got[rep] = int(client.scalar(f"SELECT sum(rows) FROM system.parts WHERE database = '{db}' AND table = '{table}' AND active"))
    if any(v != exp for v in got.values()):
        raise RuntimeError(f"ROW COUNT CHECK FAILED ({via}): expected {exp}, got {got}")
    return {"method": via, "expected": exp, "found": got}


def fetch_query_log(client, ids, attempts=8):
    found = {}
    for _ in range(attempts):
        try:
            client.query("SYSTEM FLUSH LOGS ON CLUSTER default")
            rows = client.rows(QUERY_LOG_SQL.format(ids=", ".join("'" + i + "'" for i in ids)))
        except QueryError:
            time.sleep(3)
            continue
        found = {r["query_id"]: r for r in rows}
        if all(i in found for i in ids):
            return found
        time.sleep(3)
    return found


def execute(client, sql, qid, save_to=None, extra_settings=None):
    """extra_settings: sent on top of QUERY_SETTINGS for this execution only (the cold-run settings of run 1, and
    the settings of a session started with --setting)."""
    rec = {"query_id": qid, "client_started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        out = client.query(sql + "\nFORMAT JSONCompact", settings={**QUERY_SETTINGS, **extra_settings} if extra_settings else QUERY_SETTINGS,
                           query_id=qid, timeout=CLIENT_TIMEOUT_S)
        payload = json.loads(out["text"])
        canon = json.dumps(payload.get("data"), sort_keys=True, separators=(",", ":"))
        rec.update(status="ok", client_elapsed_s=round(out["elapsed_s"], 4), result_rows_client=len(payload.get("data", [])),
                   result_sha256=hashlib.sha256(canon.encode()).hexdigest())
        if save_to:
            os.makedirs(os.path.dirname(save_to), exist_ok=True)
            with open(save_to, "w") as fh:
                json.dump({"meta": payload.get("meta"), "data": payload.get("data")}, fh)
    except QueryError as exc:
        text = str(exc)
        status = "timeout" if ("TIMEOUT_EXCEEDED" in text or "timed out" in text.lower()) else "error"
        rec.update(status=status, client_elapsed_s=round(exc.elapsed or 0, 4), error=text[:600])
    return rec


def run_group(base, cat, q, rep, meta, primary, secondary):
    """RUNS executions on the primary replica, then one on the secondary replica."""
    db = cat["dataset"]["database"]
    sql = q["sql_text"][rep]
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    p_client = base.pin(primary)
    extra = {}
    if meta.get("clear_caches"):
        # what the replica held when it came back, then empty every cache on both replicas that will run the query
        state = p_client.rows(CACHE_STATE_SQL.format(db=db))[0]
        state["host"] = short_host(state["host"])
        extra["cache_state_after_restart"] = state
        extra["caches_cleared"] = {primary: clear_caches(p_client)}
        if secondary:
            extra["caches_cleared"][secondary] = clear_caches(base.pin(secondary))
        failed = sorted({c["statement"] for cs in extra["caches_cleared"].values() for c in cs if not c["ok"]})
        held = (f"page cache held {int(state['page_cache_bytes'] or 0) / 2**20:.0f} MiB before" if DISTRIBUTED
                else f"disk cache held {int(state['fs_cache_bytes'] or 0) / 2**20:.0f} MiB before")
        log(f"    caches cleared on {', '.join(extra['caches_cleared'])}: {held}"
            + (f"; NOT accepted: {failed}" if failed else ""))
        time.sleep(3)
    before = p_client.rows(CACHE_STATE_SQL.format(db=db))[0]
    before["host"] = short_host(before["host"])
    # Run 1 is a cold run when the group emptied the caches first; only then are the cold-run settings sent.
    cold_settings = COLD_RUN_SETTINGS if (meta.get("restart") or meta.get("clear_caches")) else {}
    # A session started with --setting sends those settings with every run, run 1 and run 6 included.
    session_settings = dict(meta.get("session_settings") or {})
    runs, ids = [], []
    outdir = os.path.join(RESULTS, "outputs", f"{meta['tag']}_{meta['size_gib']}g")
    for i in range(1, RUNS + 1):
        qid = f"bench-{meta['tag']}-{meta['size_gib']}g-{q['id']}-{rep}-{stamp}-r{i}"
        state_before = None
        if DISTRIBUTED:
            state_before = {k: before.get(k) for k in RUN_STATE_FIELDS} if i == 1 else p_client.rows(RUN_STATE_SQL)[0]
        sent = {**session_settings, **(cold_settings if i == 1 else {})}
        rec = execute(p_client, sql, qid, save_to=os.path.join(outdir, f"{q['id']}_{rep}.json") if i == 1 else None,
                      extra_settings=sent or None)
        rec.update(run=i, role="primary", pinned_replica=primary, nth_on_replica=i)
        if DISTRIBUTED:
            rec["read_path_expected"] = "cold" if (i == 1 and cold_settings) else "default"
            rec["extra_settings"] = sent
            rec["state_before"] = state_before
        elif session_settings:
            rec["extra_settings"] = sent
        runs.append(rec)
        ids.append(qid)
        log(f"    run {i} on {primary}: {rec['status']} client={rec.get('client_elapsed_s')}s")
    after = p_client.rows(CACHE_STATE_SQL.format(db=db))[0]
    after["host"] = short_host(after["host"])
    if secondary:
        s_client = base.pin(secondary)
        qid = f"bench-{meta['tag']}-{meta['size_gib']}g-{q['id']}-{rep}-{stamp}-r{RUNS + 1}"
        if DISTRIBUTED:
            s_before = s_client.rows(CACHE_STATE_SQL.format(db=db))[0]
            s_before["host"] = short_host(s_before["host"])
            extra["cache_state_second_replica_before_its_run"] = s_before
        rec = execute(s_client, sql, qid, extra_settings=session_settings or None)
        rec.update(run=RUNS + 1, role="second_replica_first_run", pinned_replica=secondary, nth_on_replica=1)
        if DISTRIBUTED:
            rec["read_path_expected"] = "default"
            rec["extra_settings"] = dict(session_settings)
            rec["state_before"] = {k: s_before.get(k) for k in RUN_STATE_FIELDS}
        elif session_settings:
            rec["extra_settings"] = dict(session_settings)
        runs.append(rec)
        ids.append(qid)
        log(f"    run {RUNS + 1} on {secondary} (first on that replica): {rec['status']} client={rec.get('client_elapsed_s')}s")
    logged = fetch_query_log(p_client, ids)   # started from a replica on the declared version
    for rec in runs:
        row = logged.get(rec["query_id"])
        if row:
            row["replica"] = short_host(row.pop("host"))
            rec["served_by"] = row["replica"]
            rec["served_by_expected_replica"] = row["replica"] == rec["pinned_replica"]
            # A run that the server spread over several replicas is not a measurement of one replica (bench_settings.py).
            rec["parallel_replicas_used"] = int((row.get("profile_events") or {}).get("ParallelReplicasUsedCount", 0))
            if rec["parallel_replicas_used"]:
                rec["invalid"] = "more than one replica took part"
                log(f"    INVALID run {rec['run']}: more than one replica took part")
            if DISTRIBUTED and rec.get("status") == "ok":
                # Where the bytes of this run came from, and whether that is what the run is meant to be. Runs 2
                # (primary, after a cold run 1 that leaves nothing in the page cache) and 6 (second replica) are
                # first runs on the default path.
                rec["read_path"] = read_path_record(row.get("profile_events") or {})
                first = rec["role"] == "second_replica_first_run" or (rec["run"] == 2 and bool(cold_settings))
                if rec["read_path_expected"] == "default" and first and (meta.get("restart") or meta.get("clear_caches")):
                    rec["first_run_on_default_path"] = True
                rec["read_path_failed"], note = read_path_check(rec["read_path_expected"], rec["read_path"], rec.get("first_run_on_default_path", False))
                if note:
                    rec["read_path_note"] = note
                if rec["read_path_failed"]:
                    log(f"    READ PATH of run {rec['run']} is not {rec['read_path_expected']}: {'; '.join(rec['read_path_failed'])}")
                    if rec["read_path_expected"] == "cold" and not rec.get("invalid"):
                        rec["invalid"] = "run 1 was not read from object storage alone: " + "; ".join(rec["read_path_failed"])
        else:
            rec["query_log_missing"] = True
        rec["query_log"] = row
    hashes = {r["result_sha256"] for r in runs if r.get("status") == "ok"}
    if len(hashes) > 1:
        log(f"    RESULT DIFFERS BETWEEN RUNS of {q['id']} {rep}: {len(hashes)} distinct results")
        for rec in runs:
            rec["result_differs_between_runs"] = True
    if DISTRIBUTED:
        extra["read_path"] = READ_PATH
        extra["cold_run_settings"] = cold_settings
        extra["cache_servers_zone"] = {primary: cache_servers_zone(p_client), **({secondary: cache_servers_zone(s_client)} if secondary else {})}
        cold = next((r for r in runs if r.get("read_path_expected") == "cold"), None)
        if cold is not None:
            extra["cold_run_proven"] = cold.get("status") == "ok" and "read_path" in cold and not cold.get("read_path_failed")
    for rec in runs:
        append("runs.jsonl", {**{k: v for k, v in meta.items() if k not in ("restart_info",)},
                              "query": q["id"], "representation": rep, **rec})
    append("groups.jsonl", {**meta, "query": q["id"], "representation": rep, "query_ids": ids,
                            "primary_replica": primary, "secondary_replica": secondary,
                            **extra, "cache_state_before_run1": before, "cache_state_after_primary_runs": after})
    return runs


def already_done(meta, qid, rep):
    path = os.path.join(RESULTS, "groups.jsonl")
    if not os.path.exists(path):
        return False
    for line in open(path):
        g = json.loads(line)
        if (g["tag"], g["size_gib"], g["query"], g["representation"], g["restart"]) == \
                (meta["tag"], meta["size_gib"], qid, rep, meta["restart"]):
            return True
    return False


def environment(base, replicas):
    names = ", ".join("'" + s + "'" for s in SETTINGS_OF_INTEREST)
    per = {}
    for r in replicas:
        c = base.pin(r["replica"])
        per[r["replica"]] = {row["name"]: row["value"] for row in c.rows(f"SELECT name, value FROM system.settings WHERE name IN ({names})")}
    return per


def cmd_run(args, env, cloud, base, sid, cat):
    reps = args.reps.split(",")
    # --setting name=value (repeatable): query settings sent with every run of this session on top of QUERY_SETTINGS.
    # They are recorded in the session, in every group and in every run. The harness itself sends none.
    session_settings = {}
    for item in args.setting:
        name, sep, value = item.partition("=")
        if not sep or not name.strip() or name.strip() in QUERY_SETTINGS or name.strip() in COLD_RUN_SETTINGS:
            raise SystemExit(f"--setting {item}: expected name=value, for a setting the protocol does not set itself")
        session_settings[name.strip()] = int(value) if value.strip().lstrip("-").isdigit() else value.strip()
    wanted = None if args.queries == "all" else set(args.queries.split(","))
    queries = [q for q in cat["queries"] if wanted is None or q["id"] in wanted]

    replicas, _ = wait_ready(cloud, base, sid, args.size)
    measured = measured_replicas(replicas)
    if args.measure:                       # a fixed pair, so that a session continued later uses the same replicas
        wanted_pair = args.measure.split(",")
        if not set(wanted_pair) <= set(measured):
            raise SystemExit(f"--measure {wanted_pair}: not all of them are replicas on {MEASURE_VERSION_PREFIX}x ({measured})")
        measured = wanted_pair
    measured = measured[:2]
    if len(measured) < 2:
        raise SystemExit(f"need two replicas on {MEASURE_VERSION_PREFIX}x, found {measured}")
    counts = verify_counts(base, cat, via="count")
    log(f"row counts verified before query testing: {counts['found']} (expected {counts['expected']})")
    log(f"replicas: " + ", ".join(f"{r['replica']}={r['version']}" for r in replicas) + f"; measured: {measured}")
    snapshot(f"{args.tag}_{args.size}g", env)   # raw/config/<tag>_<size>g.json: what every replica reports about itself
    session = {"tag": args.tag, "size_gib": args.size, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "replicas": replicas, "measured_replicas": measured, "counts": counts, "reps": reps,
               "queries": [q["id"] for q in queries], "restart_per_group": not args.no_restart,
               "clear_caches_per_group": bool(args.clear_caches),
               "runs_per_group": RUNS, "query_settings": QUERY_SETTINGS,
               "server_settings_per_replica": environment(base, replicas)}
    if DISTRIBUTED:
        session["protocol"] = {"read_path": READ_PATH, "cold_run_settings": COLD_RUN_SETTINGS,
                               "readiness_requires_one_version": ONE_VERSION,
                               "replicas_on_measured_version": measured_replicas(replicas)}
        log(f"read path: {READ_PATH}; run 1 of a group is sent with {COLD_RUN_SETTINGS or 'no extra settings'}")
    if ALLOW_ACTIVITY:
        session["background_activity_allowed"] = True
        log("TEST MODE: readiness ignores running merges and mutations (dataset.json, protocol.test_allow_background_activity)")
    if session_settings:
        session["session_settings"] = session_settings
        log(f"every run of this session is sent with {session_settings} on top of the query settings (--setting)")
    append("sessions.jsonl", session)

    # Fixed order: q01..q10. Within a query the two representations alternate which goes first (odd queries
    # structured first, even queries unstructured first). Both representations of a query use the same
    # primary replica; the primary alternates between the two measured replicas from query to query.
    for q in queries:
        n = int(q["id"][1:])
        order = reps if n % 2 == 1 else list(reversed(reps))
        for rep in order:
            if rep not in q["sql_text"]:
                continue
            meta = {"tag": args.tag, "size_gib": args.size, "restart": not args.no_restart}
            if args.clear_caches:
                meta["clear_caches"] = True
            if ALLOW_ACTIVITY:
                meta["background_activity_allowed"] = True
            if session_settings:
                meta["session_settings"] = session_settings
            if not args.force and already_done(meta, q["id"], rep):
                log(f"{q['id']} {rep}: already recorded, skipping")
                continue
            log(f"{q['id']} {rep} @ {args.size} GiB")
            if not args.no_restart:
                info = restart(cloud, base, sid, args.size)
                meta["restart_info"] = info
                replicas = info["replicas"]
                log(f"    restarted: stop {info['stop_s']}s, start {info['start_to_api_running_s']}s, ready +{info['api_running_to_ready_s']}s; "
                    + ", ".join(f"{r['replica']}={r['version']} up {r['uptime_s']}s" for r in replicas))
            else:
                replicas, _ = wait_ready(cloud, base, sid, args.size)
            now = measured_replicas(replicas)
            if not set(measured) <= set(now):
                # The control plane can replace replicas during a restart (new pod names). Any replica on the declared
                # version is as good as another after a restart: all of them start with empty local caches.
                if len(now) < 2:
                    raise SystemExit(f"fewer than two replicas on {MEASURE_VERSION_PREFIX}x after the restart: {now}")
                log(f"    measured replicas changed by the control plane: {measured} -> {now[:2]}")
                append("events.jsonl", {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tag": args.tag, "size_gib": args.size,
                                        "event": "measured replicas replaced", "before": measured, "after": now[:2],
                                        "replicas": {r["replica"]: r["version"] for r in replicas}, "group": [q["id"], rep]})
                measured = now[:2]
            primary, secondary = (measured[0], measured[1]) if n % 2 == 1 else (measured[1], measured[0])
            meta["counts_check"] = verify_counts(base.pin(primary), cat, via="parts")
            meta["replica_versions"] = {r["replica"]: r["version"] for r in replicas}
            run_group(base, cat, q, rep, meta, primary, None if args.no_second_replica else secondary)
    log("done")


def cmd_resize(args, env, cloud, base, sid):
    t0 = time.time()
    if cloud.state(sid) != "stopped":
        cloud.set_state(sid, "stop")
        cloud.wait_for(sid, "stopped", timeout=1800, quiet=True)
    result = cloud.scale(sid, args.size, REPLICAS)
    cloud.set_state(sid, "start")
    cloud.wait_for(sid, "running", timeout=1800, quiet=True)
    replicas, _ = wait_ready(cloud, base, sid, args.size)
    rec = {"size_gib": args.size, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "total_s": round(time.time() - t0, 1),
           "api_scaling": {k: result.get(k) for k in ("minReplicaMemoryGb", "maxReplicaMemoryGb", "numReplicas", "idleScaling")},
           "replicas": replicas}
    append("resizes.jsonl", rec)
    log(f"resized to {args.size} GiB per replica in {rec['total_s']}s: " +
        ", ".join(f"{r['replica']}={int(r['cgroup_mem_bytes']) // 2**30}GiB/{r['cgroup_cpu']}cpu {r['version']}" for r in replicas))


NOT_COLD = "run 1 was not read from object storage alone: "


def cmd_recheck(args):
    """Re-evaluate the stored records with read_path_check as it is now, from the counters each record holds.
    Nothing is sent to a service. For every run that has a read path record it recomputes read_path_failed, the
    note and invalid, and for every group cold_run_proven. Without --apply it only prints what would change. With
    --apply a record whose values change keeps the old ones under "check_before_restatement", with the time and
    the reason given; every other line of runs.jsonl and groups.jsonl stays byte for byte what it was."""
    paths = {name: os.path.join(RESULTS, name) for name in ("runs.jsonl", "groups.jsonl")}
    lines = {name: open(p, encoding="utf-8").read().splitlines() for name, p in paths.items()}
    sha = lambda name: hashlib.sha256(("\n".join(lines[name]) + "\n").encode()).hexdigest()
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out = {name: [] for name in paths}
    changed = {name: [] for name in paths}
    seen, proven, received = {"cold": 0, "default": 0}, {}, {}
    for line in lines["runs.jsonl"]:
        rec = json.loads(line)
        kind = rec.get("read_path_expected")
        if kind not in seen or "read_path" not in rec:
            if kind == "cold":
                proven[rec["query_id"]] = False          # no counters: the run did not finish; stays unproven
            out["runs.jsonl"].append(line)
            continue
        seen[kind] += 1
        failed, note = read_path_check(kind, rec["read_path"], rec.get("first_run_on_default_path", False))
        old = {k: rec.get(k) for k in ("read_path_failed", "read_path_note", "invalid")}
        if old["invalid"] and not old["invalid"].startswith(NOT_COLD):
            invalid = old["invalid"]                     # invalid for another reason: not a matter of this check
        else:
            invalid = NOT_COLD + "; ".join(failed) if (failed and kind == "cold") else None
        new = {"read_path_failed": failed, "read_path_note": note, "invalid": invalid}
        if kind == "cold":
            proven[rec["query_id"]] = rec.get("status") == "ok" and not failed
            rp = rec["read_path"]
            key = (rec["representation"], rp["received_from_cache_servers_bytes"], rp["page_cache_hits"], rp["page_cache_misses"],
                   rp["read_through_page_cache_bytes"], rp["cache_server_data_packets"])
            received[key] = received.get(key, 0) + 1
        if new == old:
            out["runs.jsonl"].append(line)
            continue
        rec["check_before_restatement"] = {"at": at, "reason": args.reason, **old,
                                           **({"earlier": rec["check_before_restatement"]} if "check_before_restatement" in rec else {})}
        rec["read_path_failed"] = failed
        for k in ("read_path_note", "invalid"):          # a record carries these two only when they say something
            if new[k] is None:
                rec.pop(k, None)
            else:
                rec[k] = new[k]
        out["runs.jsonl"].append(json.dumps(rec))
        changed["runs.jsonl"].append((rec, old, new))
    for line in lines["groups.jsonl"]:
        g = json.loads(line)
        cold = [qid for qid in g.get("query_ids") or [] if qid in proven]
        if "cold_run_proven" not in g or not cold or proven[cold[0]] == g["cold_run_proven"]:
            out["groups.jsonl"].append(line)
            continue
        old = {"cold_run_proven": g["cold_run_proven"]}
        g["check_before_restatement"] = {"at": at, "reason": args.reason, **old,
                                         **({"earlier": g["check_before_restatement"]} if "check_before_restatement" in g else {})}
        g["cold_run_proven"] = proven[cold[0]]
        out["groups.jsonl"].append(json.dumps(g))
        changed["groups.jsonl"].append((g, old, {"cold_run_proven": g["cold_run_proven"]}))

    print(f"allowance on the default path for a run 1: {DEFAULT_PATH_ALLOWANCE}")
    print("what every run 1 with a read path record received on the default path:")
    print("table\tbytes from the cache servers\tpage cache hits\tpage cache misses\tbytes through the page cache\tpackets\truns")
    for key in sorted(received):
        print("\t".join(str(x) for x in key + (received[key],)))
    print(f"re-evaluated: {seen['cold']} runs sent as cold runs, {seen['default']} runs on the default path; "
          f"{len(lines['groups.jsonl'])} group records")
    for rec, old, new in changed["runs.jsonl"]:
        print(f"run changes: {rec['tag']} {rec['size_gib']} GiB {rec['query']} {rec['representation']} run {rec['run']} ({rec['query_id']})")
        for k in old:
            if old[k] != new[k]:
                print(f"    {k}: {json.dumps(old[k])}\n        now: {json.dumps(new[k])}")
    for g, old, new in changed["groups.jsonl"]:
        print(f"group changes: {g['tag']} {g['size_gib']} GiB {g['query']} {g['representation']}: cold_run_proven "
              f"{json.dumps(old['cold_run_proven'])}, now {json.dumps(new['cold_run_proven'])}")
    print(f"records whose values change: {len(changed['runs.jsonl'])} runs, {len(changed['groups.jsonl'])} groups")
    if not args.apply:
        print("nothing written (without --apply)")
        return
    if not args.reason:
        raise SystemExit("--apply needs --reason: it is stored with the old values")
    if not any(changed.values()):
        print("nothing to write")
        return
    touched = ("read_path_failed", "read_path_note", "invalid", "cold_run_proven", "check_before_restatement")
    for name, path in paths.items():
        if not changed[name]:
            continue
        # every record must be what it was, apart from the fields of the check
        for before, after in zip(lines[name], out[name]):
            a, b = json.loads(before), json.loads(after)
            if {k: v for k, v in a.items() if k not in touched} != {k: v for k, v in b.items() if k not in touched}:
                raise SystemExit(f"{name}: a record would change outside the fields of the check; nothing written")
        if len(out[name]) != len(lines[name]):
            raise SystemExit(f"{name}: the number of records would change; nothing written")
        before_sha = sha(name)
        tmp = path + ".restated"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write("\n".join(out[name]) + "\n")
        os.replace(tmp, path)
        lines[name] = out[name]
        print(f"{name}: {len(changed[name])} of {len(out[name])} records rewritten, the others byte for byte as before; "
              f"SHA-256 before {before_sha}, after {sha(name)}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--size", type=int, required=True, help="expected GiB per replica (verified, not applied)")
    r.add_argument("--reps", default="structured,unstructured")
    r.add_argument("--queries", default="all")
    r.add_argument("--tag", default="main")
    r.add_argument("--no-restart", action="store_true", help="hot-only supplementary runs")
    r.add_argument("--no-second-replica", action="store_true")
    r.add_argument("--clear-caches", action="store_true",
                   help="after each restart, empty every cache on the measuring replicas with SYSTEM DROP ... statements before run 1")
    r.add_argument("--force", action="store_true")
    r.add_argument("--setting", action="append", default=[], metavar="NAME=VALUE",
                   help="a query setting sent with every run of the session on top of the query settings; recorded in the session, "
                        "in every group and in each run's extra_settings (repeatable)")
    r.add_argument("--measure", default="", help="two replica ids to measure on, e.g. vb0c1tk,zq4czmt (default: the first two on the declared version)")
    z = sub.add_parser("resize")
    z.add_argument("--size", type=int, required=True)
    sub.add_parser("counts")
    sub.add_parser("stop")
    c = sub.add_parser("recheck", help="re-evaluate the stored records with the read path check as it is now; no service is contacted")
    c.add_argument("--apply", action="store_true", help="rewrite the records whose values change, keeping the old values in them")
    c.add_argument("--reason", default="", help="why the check was restated; stored with the old values")
    args = ap.parse_args()

    if args.cmd == "recheck":        # works on the stored records alone: no service, no credentials
        return cmd_recheck(args)
    env = load_env()
    cloud, base = Cloud(env), Client("BENCH", env)
    sid = env["BENCH_SERVICE_ID"]

    if args.cmd == "counts":
        print(json.dumps(verify_counts(base, load_catalog()), indent=2))
    elif args.cmd == "stop":
        cloud.set_state(sid, "stop")
        state, secs, _ = cloud.wait_for(sid, "stopped", timeout=1800)
        log(f"service {state} after {secs:.0f}s")
    elif args.cmd == "resize":
        cmd_resize(args, env, cloud, base, sid)
    else:
        cmd_run(args, env, cloud, base, sid, load_catalog())


if __name__ == "__main__":
    main()
