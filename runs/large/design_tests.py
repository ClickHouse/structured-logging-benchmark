#!/usr/bin/env python3
"""Large run: tests of single design questions on the full structured table (decision LD7).

The design of the structured table is carried over from the small run. Two questions are tested on the full
table of this run, because only the best structured table is to be shown:
  (a) does an index on TraceId make the trace lookup (Q10) faster than scanning the column;
  (b) does each of the two minmax indexes reduce what its query (Q7, Q8) reads.

A case is one benchmark query of the structured table run under extra settings, normally
ignore_data_skipping_indices, which switches named indexes off for one statement, so that the same table is
measured with and without an index. For every case, per round:
    clear the caches of the pinned replica, the same ones the measurement harness clears before a cold run;
    run 1 with force_read_through_distributed_cache = 0: table data comes from object storage, nothing cached
    ("cold-like", the cold of decision LD6 without the restart);
    runs 2 to 4 on the default read path; "hot" is the fastest of them.
With --first-run default_path, run 1 is sent on the default read path as well: the caches of the replica are
empty, table data comes through the cache servers. That is what a replica does that has not seen the query, like
the second replica of the measurement harness (its run 6). The summary then holds the times of run 1 under the
same key, cold_like_ms, and says which kind of run 1 it was (run_1).
The rounds run one after the other over all cases, every second round in reverse order, so that the cases of a
comparison are interleaved and none is always the first. The result of every run is hashed; a case whose result
differs from the others of the same query is reported. These timings choose a design; they are not benchmark
results.

Usage: BENCH_DATASET=large python3 runs/large/design_tests.py --replica <pod id> [--rounds 2] [--label name]
           [--first-run object_storage|default_path]
           --case "<label>|<query id>|<setting>=<value>;<setting>=<value>" [--case ...]
Output: runs/large/raw/design/<label>.jsonl (one record per run), <label>_explain_<case>.txt, <label>_summary.json
"""
import argparse
import hashlib
import json
import os
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
from bench_settings import QUERY_SETTINGS  # noqa: E402
from chsql import Client, QueryError, cluster_probe  # noqa: E402
from dataset import ROOT, setting  # noqa: E402

# The caches that the measurement harness empties before a cold run (scripts/bench.py, CLEAR_CACHES), and the
# ones that the dataset adds to them (dataset.json, protocol.clear_caches_extra).
CACHES = ["FILESYSTEM CACHE", "MARK CACHE", "INDEX MARK CACHE", "PRIMARY INDEX CACHE", "UNCOMPRESSED CACHE",
          "INDEX UNCOMPRESSED CACHE", "TEXT INDEX CACHES", "QUERY CONDITION CACHE", "QUERY CACHE", "PAGE CACHE",
          "MMAP CACHE", "COMPILED EXPRESSION CACHE"] + list(setting("protocol.clear_caches_extra", []) or [])
COLD_LIKE = {"force_read_through_distributed_cache": 0}
QLOG = """
SELECT query_id, query_duration_ms AS ms, read_rows, read_bytes, memory_usage,
       ProfileEvents['SelectedParts'] AS selected_parts, ProfileEvents['SelectedMarks'] AS selected_marks,
       ProfileEvents['SelectedRows'] AS selected_rows,
       ProfileEvents['ReadCompressedBytes'] AS read_compressed_bytes,
       ProfileEvents['OSCPUVirtualTimeMicroseconds'] AS cpu_us,
       ProfileEvents['PageCacheHits'] AS page_cache_hits, ProfileEvents['PageCacheMisses'] AS page_cache_misses,
       ProfileEvents['DistrCacheReceivedDataPacketsBytes'] AS from_cache_servers_bytes,
       ProfileEvents['DistrCacheServerCachedReadBufferObjectStorageReadBytes'] AS cache_servers_from_object_storage_bytes,
       ProfileEvents['ReadBufferFromS3Bytes'] AS replica_from_object_storage_bytes,
       ProfileEvents['S3GetObject'] AS replica_object_storage_requests,
       ProfileEvents['ParallelReplicasUsedCount'] AS parallel_replicas_used
FROM system.query_log
WHERE event_date >= today() - 1 AND type = 'QueryFinish' AND query_id IN ({ids})
"""


def clear_caches(client):
    done = []
    for cache in CACHES:
        err = None
        for verb in ("DROP", "CLEAR"):
            try:
                client.query(f"SYSTEM {verb} {cache}", timeout=300)
                done.append(f"SYSTEM {verb} {cache}")
                err = None
                break
            except QueryError as exc:
                err = str(exc).splitlines()[0][:120]
        if err:
            done.append(f"rejected: {cache}: {err}")
    try:   # primary keys held in memory outside the cache, as the harness does
        client.query("SYSTEM UNLOAD PRIMARY KEY", timeout=300)
        done.append("SYSTEM UNLOAD PRIMARY KEY")
    except QueryError as exc:
        done.append("rejected: SYSTEM UNLOAD PRIMARY KEY: " + str(exc).splitlines()[0][:120])
    return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--replica", required=True)
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--label", default="design_tests")
    ap.add_argument("--first-run", choices=("object_storage", "default_path"), default="object_storage",
                    help="run 1 after the caches are cleared: read from object storage (cold-like, the default) or on the "
                         "default read path, as a replica does that has not seen the query (run 6 of the harness)")
    ap.add_argument("--case", action="append", required=True)
    args = ap.parse_args()
    cases = []
    for spec in args.case:
        label, qid, rest = (spec.split("|") + ["", ""])[:3]
        settings = dict(item.split("=", 1) for item in rest.split(";") if item)
        cases.append({"case": label, "query": qid, "settings": settings,
                      "sql": open(os.path.join(ROOT, "queries", f"{qid}_structured.sql")).read().strip().rstrip(";")})
    first_settings = COLD_LIKE if args.first_run == "object_storage" else {}
    first_name = "cold-like" if args.first_run == "object_storage" else "first run on the default path"
    client = Client("BENCH").pin(args.replica)
    outdir = os.path.join(ROOT, "raw", "design")
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, args.label + ".jsonl")
    probe = cluster_probe(client)
    records = []
    for c in cases:
        try:
            plan = client.query("EXPLAIN indexes = 1\n" + c["sql"], settings={**{k: v for k, v in QUERY_SETTINGS.items() if k != "max_execution_time"}, **c["settings"]})["text"]
        except QueryError as exc:
            plan = "ERROR: " + str(exc)[:1000]
        with open(os.path.join(outdir, f"{args.label}_explain_{c['case']}.txt"), "w") as fh:
            fh.write(f"-- {c['case']}: {c['query']} with {json.dumps(c['settings'])}\n" + plan)
    with open(path, "a") as fh:
        for rnd in range(1, args.rounds + 1):
            for c in (cases if rnd % 2 else cases[::-1]):   # every second round in reverse order
                cleared = clear_caches(client)
                time.sleep(1)
                ids = []
                for run in range(1, 5):
                    qid = f"design-{args.label}-{c['case']}-r{rnd}-{run}-{uuid.uuid4().hex[:8]}"
                    settings = {**QUERY_SETTINGS, **c["settings"], **(first_settings if run == 1 else {})}
                    rec = {"label": args.label, "case": c["case"], "query": c["query"], "round": rnd, "run": run, "query_id": qid,
                           "replica": args.replica, "settings": {**c["settings"], **(first_settings if run == 1 else {})},
                           "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
                    if run == 1:
                        rec["cache_statements"] = cleared
                    try:
                        out = client.query(c["sql"] + "\nFORMAT JSONCompact", settings=settings, query_id=qid, timeout=2000)
                        data = json.loads(out["text"])["data"]
                        rec.update({"wall_s": round(out["elapsed_s"], 4), "rows": len(data),
                                    "result_sha256": hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()})
                        ids.append(qid)
                    except QueryError as exc:
                        rec["error"] = str(exc)[:600]
                    records.append(rec)
                client.query("SYSTEM FLUSH LOGS", timeout=300)
                log = {r["query_id"]: r for r in client.rows(QLOG.format(ids=", ".join(f"'{i}'" for i in ids)))} if ids else {}
                for rec in records[-4:]:
                    rec["query_log"] = log.get(rec["query_id"])
                    fh.write(json.dumps(rec) + "\n")
                fh.flush()
                ms = [int(r["query_log"]["ms"]) if r.get("query_log") else None for r in records[-4:]]
                print(f"round {rnd} {c['case']:<28} {first_name} {ms[0]} ms, then {ms[1:]} ms", flush=True)
    summary = {"label": args.label, "replica": args.replica, "replicas": probe.get("replicas"), "rounds": args.rounds,
               "run_1": first_name, "run_1_settings": first_settings, "cases": {}}
    for c in cases:
        mine = [r for r in records if r["case"] == c["case"] and r.get("query_log")]
        cold = [int(r["query_log"]["ms"]) for r in mine if r["run"] == 1]
        hot = [min(int(r["query_log"]["ms"]) for r in mine if r["round"] == rnd and r["run"] > 1) for rnd in sorted({r["round"] for r in mine}) if any(r["round"] == rnd and r["run"] > 1 for r in mine)]
        first = next((r for r in mine if r["run"] == 1), None)
        summary["cases"][c["case"]] = {
            "query": c["query"], "settings": c["settings"], "cold_like_ms": cold, "hot_ms": hot,
            "rows": first and first.get("rows"), "result_sha256": sorted({r.get("result_sha256") for r in mine}),
            "selected_marks": first and int(first["query_log"]["selected_marks"]),
            "read_rows": first and int(first["query_log"]["read_rows"]),
            "read_bytes": first and int(first["query_log"]["read_bytes"]),
            "read_compressed_bytes_cold_like": first and int(first["query_log"]["read_compressed_bytes"]),
            "parallel_replicas_used": sorted({int(r["query_log"]["parallel_replicas_used"]) for r in mine}),
            "errors": [r["error"][:200] for r in records if r["case"] == c["case"] and r.get("error")]}
    by_query = {}
    for name, s in summary["cases"].items():
        by_query.setdefault(s["query"], set()).update(s["result_sha256"])
    summary["one_result_per_query"] = {q: len(h) == 1 for q, h in by_query.items()}
    with open(os.path.join(outdir, args.label + "_summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1)
    for name, s in summary["cases"].items():
        print(f"{name:<28} {first_name} {s['cold_like_ms']} ms  hot {s['hot_ms']} ms  marks {s['selected_marks']}  read rows {s['read_rows']}  "
              f"compressed bytes read in run 1 {s['read_compressed_bytes_cold_like']}  rows {s['rows']}")
    print("one result per query:", summary["one_result_per_query"])


if __name__ == "__main__":
    main()
