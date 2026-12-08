#!/usr/bin/env python3
"""Which cache-clearing statements does this service accept, and what do they leave behind?

The ClickHouse documentation (SYSTEM statements) lists one statement per cache. This script runs each of them on
every replica of the measured server version, pinned to that replica, and records for each replica:
  - the cache state before (same query as the benchmark harness uses before run 1);
  - for every statement: accepted or the error, in the DROP spelling and, if that is rejected, the CLEAR spelling;
  - the cache state after all of them.
Nothing else may be running. Output: raw/results/cache_clear_lab.json.

Not run: SYSTEM DROP DISTRIBUTED CACHE (a cache service shared beyond this service; whether it is in use is
recorded instead), DNS / schema / connection caches (not part of a query's read path).

Usage: cache_clear_lab.py [--label text]
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench  # noqa: E402  (CACHE_STATE_SQL, CLEAR_CACHES)
from chsql import Client, QueryError, cluster_probe  # noqa: E402

from dataset import MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py

EXTRA = {
    "distributed_cache_settings": "SELECT name, value, changed FROM system.settings WHERE name ILIKE '%distributed_cache%' ORDER BY name",
    "filesystem_cache_settings": "SELECT * FROM system.filesystem_cache_settings",
    "cache_related_query_settings": "SELECT name, value, changed FROM system.settings WHERE name IN ('enable_filesystem_cache', "
                                    "'read_from_filesystem_cache_if_exists_otherwise_bypass_cache', 'enable_filesystem_cache_on_write_operations', "
                                    "'use_query_condition_cache', 'use_uncompressed_cache', 'use_page_cache_for_disks_without_file_cache', "
                                    "'use_page_cache_with_distributed_cache', 'use_query_cache', 'use_primary_key_cache', 'prewarm_primary_key_cache', "
                                    "'prewarm_mark_cache', 'use_text_index_header_cache', 'use_text_index_postings_cache', 'use_text_index_tokens_cache') ORDER BY name",
    "merge_tree_prewarm_settings": "SELECT name, value, changed FROM system.merge_tree_settings WHERE name ILIKE '%prewarm%' OR name ILIKE '%primary_key_cache%' ORDER BY name",
    "disks": "SELECT name, type, object_storage_type, is_remote, cache_path FROM system.disks",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="")
    args = ap.parse_args()
    base = Client("BENCH")
    replicas = sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))
    out = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "label": args.label, "replicas": {}}
    for rep in replicas:
        client = base.pin(rep)
        rec = {"before": client.rows(bench.CACHE_STATE_SQL.format(db="bench"))[0], "statements": [], "extra": {}}
        for name, sql in EXTRA.items():
            try:
                rec["extra"][name] = client.rows(sql)
            except QueryError as exc:
                rec["extra"][name] = {"error": str(exc)[:300]}
        rec["statements"] = bench.clear_caches(client)
        time.sleep(2)
        rec["after"] = client.rows(bench.CACHE_STATE_SQL.format(db="bench"))[0]
        out["replicas"][rep] = rec
        show = lambda s: {k: s.get(k) for k in ("uptime_s", "fs_cache_bytes", "fs_cache_segments", "mark_cache_bytes", "index_mark_cache_bytes",
                                                 "primary_index_cache_bytes", "query_condition_cache_entries", "text_index_cache_bytes",
                                                 "uncompressed_cache_bytes", "primary_key_bytes_in_memory")
                          + (("page_cache_bytes",) if "page_cache_bytes" in s else ())}
        print(rep, "before", show(rec["before"]), flush=True)
        for s in rec["statements"]:
            print("   ", "ok  " if s["ok"] else "FAIL", s["statement"], "" if s["ok"] else "-> " + s.get("error", "")[:140], flush=True)
        print(rep, "after ", show(rec["after"]), flush=True)
    path = os.path.join(ROOT, "raw", "results", "cache_clear_lab.json")
    with open(path, "w") as fh:
        json.dump(out, fh, indent=1)
    print("wrote", path)


if __name__ == "__main__":
    main()
