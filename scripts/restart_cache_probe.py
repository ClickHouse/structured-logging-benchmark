#!/usr/bin/env python3
"""What does a replica hold in its local caches right after a restart, before any benchmark query?

Run immediately after the service has been started (e.g. after `bench.py resize`), with nothing else running.
For each replica on the measured server version it records, pinned to that replica:
  - uptime;
  - the local disk cache in front of object storage (system.filesystem_cache): size, segments, and, where the
    server can map a cached object back to a file of a table (system.remote_data_paths), which tables and which
    kinds of file the cached bytes belong to;
  - the query condition cache (system.query_condition_cache): number and size of its entries (the table does not
    say which table an entry belongs to), and the statements the replica ran in its first minutes.

With --clear the probe is taken twice on each replica: as found, and again three seconds after the harness's
cache-clearing statements (scripts/bench.py, clear_caches) have run there. The second probe shows what those
statements leave behind, and what it belongs to.

Output: raw/results/restart_cache_probe.json (restart_cache_probe_after_clear.json with --clear). Statements a server does not accept are recorded with their error.

Usage: restart_cache_probe.py [--label text] [--clear]
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chsql import Client, QueryError, cluster_probe  # noqa: E402

from dataset import MEASURE_VERSION_PREFIX, REPO, ROOT, setting  # noqa: E402,F401  see dataset.py

PROBES = {
    "uptime": "SELECT uptime() AS uptime_s, version() AS version",
    # system.filesystem_cache lists a segment once per disk definition that uses the cache (three share one cache
    # directory on this service), so segments are counted by their file path.
    "fs_cache_total": "SELECT count() AS segments, sum(size) AS bytes, uniqExact(key) AS objects, (SELECT count() FROM system.filesystem_cache) AS rows_in_system_table "
                      "FROM (SELECT cache_path, any(key) AS key, any(size) AS size FROM system.filesystem_cache GROUP BY cache_path)",
    "fs_cache_columns": "SELECT name, type FROM system.columns WHERE database = 'system' AND table = 'filesystem_cache'",
    "fs_cache_by_cache_name": "SELECT cache_name, count() AS rows, sum(size) AS bytes FROM system.filesystem_cache GROUP BY cache_name ORDER BY cache_name",
    # Which files are these? The cache key is a hash of the object's path in object storage (sipHash128, shown
    # byte-reversed); system.remote_data_paths maps that path to the file of a table part. An object can be listed
    # there under several disk definitions, so paths are reduced to one row per object first.
    "fs_cache_by_table_and_file": """
        WITH paths AS (SELECT lower(hex(reverse(sipHash128(remote_path)))) AS k, any(local_path) AS local_path FROM system.remote_data_paths GROUP BY remote_path),
             tabs AS (SELECT toString(uuid) AS u, database, name FROM system.tables WHERE uuid != toUUID('00000000-0000-0000-0000-000000000000')),
             segs AS (SELECT cache_path, any(key) AS key, any(size) AS size FROM system.filesystem_cache GROUP BY cache_path)
        SELECT if(p.local_path = '', 'not mapped', if(t.name = '', 'no table: ' || substring(p.local_path, 1, 50), t.database || '.' || t.name)) AS tbl,
               multiIf(p.local_path = '', '-', p.local_path LIKE '%statistics.packed%', 'statistics.packed (column statistics of a part)',
                       p.local_path LIKE '%data.packed%', 'data.packed (a whole small part in one file)',
                       p.local_path LIKE '%skp_idx%', 'skip or text index', p.local_path LIKE '%.cmrk%' OR p.local_path LIKE '%.mrk%', 'marks',
                       p.local_path LIKE '%primary%', 'primary index', p.local_path LIKE '%.bin', 'column data',
                       p.local_path LIKE '%.txt' OR p.local_path LIKE '%.json' OR p.local_path LIKE '%.dat', 'part metadata', 'other') AS file_kind,
               count() AS segments, uniqExact(c.key) AS objects, sum(c.size) AS bytes, any(p.local_path) AS example
        FROM segs AS c
        LEFT JOIN paths AS p ON lower(toString(c.key)) = p.k
        LEFT JOIN tabs AS t ON t.u = extract(p.local_path, '([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})')
        GROUP BY tbl, file_kind ORDER BY bytes DESC LIMIT 200""",
    "fs_cache_by_owner": """
        WITH paths AS (SELECT lower(hex(reverse(sipHash128(remote_path)))) AS k, any(local_path) AS local_path FROM system.remote_data_paths GROUP BY remote_path),
             tabs AS (SELECT toString(uuid) AS u, database, name FROM system.tables WHERE uuid != toUUID('00000000-0000-0000-0000-000000000000')),
             segs AS (SELECT cache_path, any(key) AS key, any(size) AS size FROM system.filesystem_cache GROUP BY cache_path)
        SELECT multiIf(p.local_path = '', 'not mapped', t.database = 'system', 'the server''s own log tables (system.*)',
                       t.database = 'bench' AND t.name IN ('logs_structured', 'logs_unstructured') AND p.local_path LIKE '%statistics.packed%', 'benchmark tables: statistics.packed',
                       t.database = 'bench' AND t.name IN ('logs_structured', 'logs_unstructured'), 'benchmark tables: any other file',
                       p.local_path LIKE '%statistics.packed%', 'other tables: statistics.packed', 'other tables: other files') AS owner,
               count() AS segments, sum(c.size) AS bytes
        FROM segs AS c
        LEFT JOIN paths AS p ON lower(toString(c.key)) = p.k
        LEFT JOIN tabs AS t ON t.u = extract(p.local_path, '([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})')
        GROUP BY owner ORDER BY bytes DESC""",
    "condition_cache_total": "SELECT count() AS entries, sum(entry_size) AS bytes FROM system.query_condition_cache",
    "condition_cache_sample": "SELECT * FROM system.query_condition_cache LIMIT 5",
    "tables_and_parts": "SELECT database, count() AS active_parts, uniqExact(table) AS tables, sum(bytes_on_disk) AS bytes_on_disk "
                        "FROM system.parts WHERE active GROUP BY database ORDER BY bytes_on_disk DESC",
    # who ran statements on this replica since it started (no statement text: the service's internal users run these)
    "recent_queries_on_this_replica": "SELECT if(user = '', '(internal, no user)', user) AS user, query_kind, count() AS statements "
                                      "FROM system.query_log WHERE event_time >= now() - INTERVAL 3 MINUTE AND type = 'QueryFinish' AND is_initial_query "
                                      "GROUP BY user, query_kind ORDER BY statements DESC LIMIT 40",
}


# A service that reads through the page cache and the region's cache servers (dataset.json, protocol.read_path =
# "distributed_cache"): what a restarted replica holds of the tables is in its page cache, not on its disk. The two
# probes that map the disk cache to tables are left out there (they read system.remote_data_paths, which lists
# every object of the service and did not answer within minutes on the large run's service), and the in-memory
# caches are probed instead.
if setting("protocol.read_path", "local_disk_cache") == "distributed_cache":
    PROBES = {k: v for k, v in PROBES.items() if k not in ("fs_cache_by_table_and_file", "fs_cache_by_owner")}
    PROBES["memory_caches"] = ("SELECT metric, value FROM system.metrics WHERE metric IN ('PageCacheBytes', 'PageCacheCells', "
                               "'MarkCacheBytes', 'MarkCacheFiles', 'IndexMarkCacheBytes', 'PrimaryIndexCacheBytes', "
                               "'QueryConditionCacheEntries', 'TextIndexHeaderCacheBytes', 'TextIndexTokensCacheBytes', "
                               "'TextIndexPostingsCacheBytes', 'UncompressedCacheBytes', 'MetadataFromKeeperCacheObjects', "
                               "'FilesystemCacheSize', 'DistrCacheRegisteredServers', 'DistrCacheRegisteredServersCurrentAZ') ORDER BY metric")
    PROBES["primary_keys_in_memory"] = ("SELECT database, table, sum(primary_key_bytes_in_memory) AS bytes, count() AS active_parts "
                                        "FROM system.parts WHERE active AND database NOT IN ('system') GROUP BY database, table ORDER BY database, table")


def probe(client):
    got = {}
    for name, sql in PROBES.items():
        try:
            got[name] = client.rows(sql, settings={"enable_parallel_replicas": 0, "max_parallel_replicas": 1, "use_query_cache": 0})
        except QueryError as exc:
            got[name] = {"error": str(exc)[:400]}
    return got


def show(rep, when, got):
    tot = got.get("fs_cache_total")
    print(rep, when, "uptime", got["uptime"][0]["uptime_s"] if isinstance(got.get("uptime"), list) else "?",
          "disk cache", tot[0] if isinstance(tot, list) else tot, flush=True)
    mem = got.get("memory_caches")
    if isinstance(mem, list):
        print("   ", ", ".join(f"{m['metric']} {m['value']}" for m in mem), flush=True)
    owners = got.get("fs_cache_by_owner")
    if isinstance(owners, list):
        for o in owners:
            print("   ", o["owner"], o["segments"], "segments", round(int(o["bytes"]) / 2**20, 1), "MiB", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="")
    ap.add_argument("--clear", action="store_true", help="probe, run the harness's cache-clearing statements, wait 3 s, probe again")
    args = ap.parse_args()
    base = Client("BENCH")
    replicas = sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))
    out = {"probed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "label": args.label, "replicas": {}}
    for rep in replicas:
        client = base.pin(rep)
        got = probe(client)
        show(rep, "as found", got)
        if args.clear:
            from bench import clear_caches
            got = {"as_found": got, "clear_statements": clear_caches(client)}
            time.sleep(3)
            got["after_clear"] = probe(client)
            show(rep, "after clear", got["after_clear"])
        out["replicas"][rep] = got
    path = os.path.join(ROOT, "raw", "results", "restart_cache_probe_after_clear.json" if args.clear else "restart_cache_probe.json")
    with open(path, "w") as fh:
        json.dump(out, fh, indent=1)
    print("wrote", path)


if __name__ == "__main__":
    main()
