#!/usr/bin/env python3
"""Large run, Phase 1: where does a query on this service read table data from?

The service of the small run read through a cache on the replica's local disk. This service reports
enable_filesystem_cache = 0 and reads through the regional distributed cache with the server's userspace
page cache (memory of the replica) in front of it. This probe shows what each layer does, on one replica,
with one statement that reads one whole column of the source table (SpanId, 2.2 GB compressed):

  1 as_found                  the replica as it is
  2 repeat                    the same statement again
  3 after_page_cache_drop     after SYSTEM DROP PAGE CACHE on that replica
  4 repeat_after_drop         the same statement again
  5 cache_bypassed            after SYSTEM DROP PAGE CACHE, with force_read_through_distributed_cache = 0
  6 cache_bypassed_repeat     the same again

For every run: wall time, rows and bytes read, and the counters of the page cache, the distributed cache and
object storage from the replica's query log. Nothing else may be running. It changes no data.

Usage: BENCH_DATASET=large python3 runs/large/read_path_probe.py [--replica <pod id>]
Output: runs/large/raw/config/read_path_probe.json
"""
import argparse
import json
import os
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
from chsql import Client, QueryError, cluster_probe  # noqa: E402
from dataset import ROOT  # noqa: E402

SQL = "SELECT sum(cityHash64(SpanId)) FROM otel.otel_logs"
EVENT_FILTER = ("k LIKE 'PageCache%' OR k LIKE 'DistrCacheServer%' OR k LIKE 'DistrCacheReceived%' OR k LIKE 'S3Get%' "
                "OR k LIKE 'ReadBufferFromS3%' OR k LIKE 'S3ReadRequests%' OR k LIKE 'CachedReadBuffer%' "
                "OR k LIKE 'RemoteFSPrefetchedBytes' OR k IN ('NetworkReceiveBytes', 'OSCPUVirtualTimeMicroseconds', "
                "'MarkCacheHits', 'MarkCacheMisses', 'RemoteFSUnprefetchedBytes', 'DistrCacheReadMicroseconds')")
STATE_SQL = """
SELECT (SELECT value FROM system.metrics WHERE metric = 'PageCacheBytes') AS page_cache_bytes,
       (SELECT value FROM system.asynchronous_metrics WHERE metric = 'CGroupMemoryUsed') AS cgroup_memory_used_bytes,
       (SELECT value FROM system.metrics WHERE metric = 'FilesystemCacheSize') AS filesystem_cache_bytes,
       (SELECT value FROM system.metrics WHERE metric = 'Merge') AS running_merges,
       (SELECT count() FROM system.processes WHERE query NOT LIKE '%system.processes%') AS other_running_queries
"""


def run(client, label, settings=None):
    state = client.rows(STATE_SQL)[0]
    qid = f"read-path-{label}-{uuid.uuid4().hex[:8]}"
    out = client.query(SQL, settings={"use_query_cache": 0, **(settings or {})}, query_id=qid, timeout=1800)
    client.query("SYSTEM FLUSH LOGS")
    log = client.rows(f"""
        SELECT query_duration_ms, read_rows, read_bytes, memory_usage,
               mapFilter((k, v) -> ({EVENT_FILTER}), ProfileEvents) AS events
        FROM system.query_log WHERE event_date >= today() - 1 AND query_id = '{qid}' AND type = 'QueryFinish'""")
    rec = {"step": label, "settings": settings or {}, "state_before": state, "wall_s": round(out["elapsed_s"], 3),
           "result": out["text"].strip(), "query_log": log[0] if log else None}
    ev = (log[0]["events"] if log else {})
    print(f"{label:24s} {out['elapsed_s']:7.2f}s  page cache before {int(state['page_cache_bytes']) / 2**30:6.2f} GiB  "
          f"hits {ev.get('PageCacheHits', 0)} misses {ev.get('PageCacheMisses', 0)}  "
          f"from cache servers {int(ev.get('DistrCacheReceivedDataPacketsBytes', 0)) / 2**30:5.2f} GiB  "
          f"S3 GET {ev.get('S3GetObject', 0)}", flush=True)
    return rec


def drop_page_cache(client):
    for verb in ("DROP", "CLEAR"):
        try:
            client.query(f"SYSTEM {verb} PAGE CACHE", timeout=300)
            return f"SYSTEM {verb} PAGE CACHE"
        except QueryError as exc:
            err = str(exc)[:200]
    return f"rejected: {err}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--replica")
    args = ap.parse_args()
    base = Client("BENCH")
    replicas = sorted(r["replica"] for r in cluster_probe(base)["replicas"])
    replica = args.replica or replicas[0]
    client = base.pin(replica)
    steps = [{"replica": replica, "replicas": replicas, "statement": SQL,
              "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}]
    steps.append(run(client, "as_found"))
    steps.append(run(client, "repeat"))
    steps.append({"statement": drop_page_cache(client)})
    time.sleep(2)
    steps.append(run(client, "after_page_cache_drop"))
    steps.append(run(client, "repeat_after_drop"))
    steps.append({"statement": drop_page_cache(client)})
    time.sleep(2)
    bypass = {"force_read_through_distributed_cache": 0}
    try:
        steps.append(run(client, "cache_bypassed", bypass))
        steps.append(run(client, "cache_bypassed_repeat", bypass))
    except QueryError as exc:
        steps.append({"step": "cache_bypassed", "settings": bypass, "error": str(exc)[:600]})
        print("cache_bypassed: rejected:", str(exc)[:300])
    out = os.path.join(ROOT, "raw", "config", "read_path_probe.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as fh:
        json.dump(steps, fh, indent=1)
    print("wrote", out)


if __name__ == "__main__":
    main()
