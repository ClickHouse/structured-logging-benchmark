#!/usr/bin/env python3
"""Design experiment: what do skip indexes and index-related settings do to a query's first and repeated runs?

For each (table, query, settings) case, twice:
    drop the pinned replica's caches (filesystem, mark, index mark, primary index, text index, query condition,
    uncompressed), run the query four times.
"cold-like" = the first of the four; "hot" = the fastest of the other three. Dropping caches approximates a
restarted replica and is used only to choose a design; the benchmark's cold numbers come from real restarts.

The result of every run is hashed, so a setting that changed a result would be reported as such.
Every run must have ProfileEvents['ParallelReplicasUsedCount'] = 0 (bench_settings.py).

Usage:
  index_lab.py structured --tables bench_exp.f_codecs,bench_exp.f_idx_bloom01 --queries q05,q10 --settings default,indexes_before_read
  index_lab.py unstructured --queries q05,q07 --settings default,indexes_before_read
  index_lab.py summary
Output: raw/experiments/index_lab.jsonl (one record per case and repetition), or the file given with --out.

The same procedure, run over the intermediate tables of the design (typed columns in time order, plus the sort key,
plus codecs, plus indexes), gives the decomposition shown in the report:
  index_lab.py structured --tables bench_exp.k_ts,bench_exp.k_svc_sev_ts,bench_exp.f_codecs,bench.logs_structured \
                          --settings indexes_before_read --repeat 1 --out raw/decomposition/runs.jsonl
  index_lab.py unstructured --settings indexes_before_read --repeat 1 --out raw/decomposition/runs.jsonl
"""
import argparse
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_settings import BASE_SETTINGS  # noqa: E402
from chsql import Client, QueryError, cluster_probe  # noqa: E402

from dataset import MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py
OUT = os.path.join(ROOT, "raw", "experiments", "index_lab.jsonl")
DROP_CACHES = ["SYSTEM DROP FILESYSTEM CACHE", "SYSTEM DROP MARK CACHE", "SYSTEM DROP INDEX MARK CACHE",
               "SYSTEM DROP PRIMARY INDEX CACHE", "SYSTEM DROP TEXT INDEX CACHES", "SYSTEM DROP QUERY CONDITION CACHE",
               "SYSTEM DROP UNCOMPRESSED CACHE"]
SETTINGS = {
    "default": {},
    "indexes_before_read": {"use_skip_indexes_on_data_read": 0},
    "no_direct_text_read": {"query_plan_direct_read_from_text_index": 0},
    "no_condition_cache": {"use_query_condition_cache": 0},
    "indexes_before_read_no_condition_cache": {"use_skip_indexes_on_data_read": 0, "use_query_condition_cache": 0},
}
QLOG = """
SELECT query_id, query_duration_ms AS ms, ProfileEvents['SelectedMarks'] AS marks,
       ProfileEvents['ReadCompressedBytes'] AS read_compressed_bytes,
       ProfileEvents['CachedReadBufferReadFromSourceBytes'] AS from_object_storage_bytes,
       ProfileEvents['OSCPUVirtualTimeMicroseconds'] AS cpu_us, memory_usage, read_rows, read_bytes,
       ProfileEvents['ParallelReplicasUsedCount'] AS parallel_replicas_used
FROM system.query_log
WHERE event_date >= today() - 1 AND type = 'QueryFinish' AND query_id IN ({ids})
"""


def one_case(client, sql, label):
    for stmt in DROP_CACHES:
        client.query(stmt)
    time.sleep(1)
    ids, hashes = [], []
    for i in range(4):
        qid = f"ixlab-{label}-{int(time.time() * 1000)}-{i}"
        out = client.query(sql + "\nFORMAT JSONCompact", settings={**BASE_SETTINGS, **SETTINGS[label.split('|')[-1]], "max_execution_time": 900},
                           query_id=qid, timeout=1000)
        data = json.loads(out["text"])["data"]
        hashes.append(hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
        ids.append(qid)
    client.query("SYSTEM FLUSH LOGS")
    by = {}
    for _ in range(5):
        by = {r["query_id"]: r for r in client.rows(QLOG.format(ids=", ".join("'" + i + "'" for i in ids)))}
        if len(by) == len(ids):
            break
        time.sleep(2)
        client.query("SYSTEM FLUSH LOGS")
    runs = [{k: int(v) for k, v in by[i].items() if k != "query_id"} for i in ids if i in by]
    if any(r["parallel_replicas_used"] for r in runs):
        raise SystemExit(f"{label}: more than one replica took part; this measurement is not valid")
    return {"runs": runs, "query_ids": ids, "result_sha256": sorted(set(hashes)),
            "cold_like_ms": runs[0]["ms"], "hot_ms": min(r["ms"] for r in runs[1:]),
            "marks_first_run": runs[0]["marks"], "marks_last_run": runs[-1]["marks"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["structured", "unstructured", "summary"])
    ap.add_argument("--tables", default="bench.logs_structured")
    ap.add_argument("--queries", default="q01,q02,q03,q04,q05,q06,q07,q08,q09,q10")
    ap.add_argument("--settings", default="default,indexes_before_read")
    ap.add_argument("--replica")
    ap.add_argument("--repeat", type=int, default=2)
    ap.add_argument("--out", default=OUT, help="output file (default raw/experiments/index_lab.jsonl)")
    args = ap.parse_args()
    out_path = args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    if args.kind == "summary":
        return summary(out_path)
    base = Client("BENCH")
    replica = args.replica or sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))[-1]
    client = base.pin(replica)
    tables = args.tables.split(",") if args.kind == "structured" else ["bench.logs_unstructured"]
    for q in args.queries.split(","):
        sql0 = open(os.path.join(ROOT, "queries", f"{q}_{args.kind}.sql")).read().strip().rstrip(";")
        for table in tables:
            sql = sql0.replace("bench.logs_structured", table) if args.kind == "structured" else sql0
            for name in args.settings.split(","):
                for rep in range(1, args.repeat + 1):
                    rec = {"kind": args.kind, "table": table, "query": q, "settings_label": name, "settings": SETTINGS[name],
                           "repetition": rep, "replica": replica, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
                    try:
                        rec.update(one_case(client, sql, f"{q}-{table.split('.')[-1]}|{name}"))
                    except QueryError as exc:
                        rec["error"] = str(exc)[:400]
                    with open(out_path, "a") as fh:
                        fh.write(json.dumps(rec) + "\n")
                    print(f"{q} {table:<28} {name:<40} rep {rep}: cold-like {rec.get('cold_like_ms')} ms, hot {rec.get('hot_ms')} ms, "
                          f"marks {rec.get('marks_first_run')}/{rec.get('marks_last_run')}"
                          + (f"  ERROR {rec['error'][:150]}" if "error" in rec else "")
                          + ("  RESULT VARIES BETWEEN RUNS" if len(rec.get("result_sha256", [])) > 1 else ""), flush=True)


def summary(path=OUT):
    recs = [json.loads(l) for l in open(path)]
    best = {}
    for r in recs:
        if "error" in r:
            continue
        key = (r["kind"], r["table"], r["query"], r["settings_label"])
        b = best.setdefault(key, {"cold_like_ms": [], "hot_ms": [], "marks": None, "hashes": set()})
        b["cold_like_ms"].append(r["cold_like_ms"])
        b["hot_ms"].append(r["hot_ms"])
        b["marks"] = (r["marks_first_run"], r["marks_last_run"])
        b["hashes"].update(r["result_sha256"])
    results = {}
    for (kind, table, q, _), b in best.items():
        results.setdefault((kind, table.split(".")[0] == "bench", q), set()).update(b["hashes"])
    for key in sorted(best):
        b = best[key]
        print(f"{key[0]:<13}{key[1]:<28}{key[2]:<5}{key[3]:<40} cold-like {'/'.join(map(str, b['cold_like_ms'])):<14} hot {'/'.join(map(str, b['hot_ms'])):<12}"
              f" marks {b['marks'][0]}/{b['marks'][1]}  results {len(b['hashes'])}")


if __name__ == "__main__":
    main()
