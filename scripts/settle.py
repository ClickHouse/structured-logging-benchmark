#!/usr/bin/env python3
"""Merge a table down to one active part and wait until nothing is merging, then verify the row count.

On SharedMergeTree `OPTIMIZE TABLE ... FINAL` only schedules the merge and returns; the merge then runs in the
background on the replica that received the statement. This script issues it on one named replica, polls until
the table has exactly one active part and no merge is running, checks the row count, and records which replica
(and server version) wrote the final part in raw/load/settle_<table>.json.

Usage: settle.py <database.table> <expected_rows> [--replica <pod id>] [--timeout <seconds>]
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chsql import Client, QueryError, cluster_probe, short_host  # noqa: E402

from dataset import MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py


def settle(client, full_name, expected_rows, timeout=7200, log=print):
    db, table = full_name.split(".")
    started, issued = time.time(), 0
    while True:
        parts = int(client.scalar(f"SELECT count() FROM system.parts WHERE database = '{db}' AND table = '{table}' AND active"))
        merges = int(client.scalar(f"SELECT count() FROM clusterAllReplicas('default', system.merges) WHERE database = '{db}' AND table = '{table}'"))
        if parts == 1 and merges == 0:
            break
        if merges == 0:
            try:
                client.query(f"OPTIMIZE TABLE {full_name} FINAL", timeout=600)
                issued += 1
            except QueryError as exc:
                log(f"  optimize: {str(exc)[:120]}")
        if time.time() - started > timeout:
            raise TimeoutError(f"{full_name}: still {parts} parts after {timeout}s")
        time.sleep(5)
    rows = int(client.scalar(f"SELECT count() FROM {full_name}"))
    if rows != expected_rows:
        raise RuntimeError(f"{full_name}: {rows} rows, expected {expected_rows}")
    client.query("SYSTEM FLUSH LOGS ON CLUSTER default")
    writer = client.rows(f"""
        SELECT hostName() AS host, part_name, toString(event_type) AS event_type, toString(event_time) AS event_time,
               duration_ms, peak_memory_usage, rows, size_in_bytes
        FROM clusterAllReplicas('default', system.part_log)
        WHERE database = '{db}' AND table = '{table}' AND event_type IN ('MergeParts', 'NewPart')
          AND part_name IN (SELECT name FROM system.parts WHERE database = '{db}' AND table = '{table}' AND active)
        ORDER BY event_time DESC LIMIT 1""")
    versions = {r["replica"]: r["version"] for r in cluster_probe(client)["replicas"]}
    for w in writer:
        w["replica"] = short_host(w.pop("host"))
        w["server_version"] = versions.get(w["replica"])
    return {"table": full_name, "rows": rows, "active_parts": 1, "optimize_statements": issued,
            "waited_s": round(time.time() - started, 1), "final_part_written_by": writer,
            "settled_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("table")
    ap.add_argument("expected_rows", type=int)
    ap.add_argument("--replica")
    ap.add_argument("--timeout", type=int, default=7200, help="seconds to wait for one part (default 7200)")
    args = ap.parse_args()
    base = Client("BENCH")
    replica = args.replica or sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))[0]
    rec = settle(base.pin(replica), args.table, args.expected_rows, timeout=args.timeout)
    rec["optimize_issued_on"] = replica
    out = os.path.join(ROOT, "raw", "load", f"settle_{args.table.replace('.', '_')}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as fh:
        json.dump(rec, fh, indent=1)
    w = rec["final_part_written_by"][0] if rec["final_part_written_by"] else {}
    print(f"{args.table}: one part, {rec['rows']} rows, after {rec['waited_s']}s; final part written by "
          f"{w.get('replica')} ({w.get('server_version')}) in {int(w.get('duration_ms', 0)) / 1000:.0f}s")


if __name__ == "__main__":
    main()
