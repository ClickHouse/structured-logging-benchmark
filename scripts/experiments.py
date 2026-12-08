#!/usr/bin/env python3
"""Structured-table design experiments: ordering key, codecs, skip indexes.

Every variant is a full copy of bench.logs_base (all 68,049,604 rows) in database bench_exp, merged to a
single part, so sizes are directly comparable. For each variant the script records
  - the DDL, the insert cost and which replica merged the final part,
  - per-column compressed / uncompressed bytes, index sizes and total bytes on disk (active parts only),
  - hot timings of the ten structured queries (3 runs each on one pinned replica, fastest kept), with rows
    and bytes read and marks selected.

Nothing here is a benchmark result: these runs only choose the structured table design. The chosen design is
then built as bench.logs_structured and measured by scripts/bench.py under the full restart protocol.

Usage:
  experiments.py build   <round> [--only v1,v2] [--parallel 2]
  experiments.py sizes   <round> [--only v1,v2]
  experiments.py measure <round> [--only v1,v2] [--runs 3]
  experiments.py summary <round>
  experiments.py drop    <round>
Rounds and their variants are defined in ROUNDS below.
"""
import argparse
import concurrent.futures
import glob
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_settings import BASE_SETTINGS, QUERY_SETTINGS  # noqa: E402
from chsql import Client, QueryError, cluster_probe  # noqa: E402

from dataset import EXPECTED_ROWS, MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py
OUT = os.path.join(ROOT, "raw", "experiments")
DB = "bench_exp"

COLUMNS = [
    ("Timestamp", "DateTime64(9, 'UTC')"),
    ("ServiceName", "LowCardinality(String)"),
    ("SeverityText", "LowCardinality(String)"),
    ("TraceId", "String"),
    ("K8sNamespace", "LowCardinality(String)"),
    ("K8sNodeName", "LowCardinality(String)"),
    ("K8sPodName", "LowCardinality(String)"),
    ("UrlPath", "String"),
    ("UserAgent", "LowCardinality(String)"),
    ("HttpMethod", "LowCardinality(String)"),
    ("HttpStatusCode", "UInt16"),
    ("DurationMs", "UInt32"),
    ("BytesSent", "UInt64"),
    ("Body", "String"),
]

TEXT_BODY = "INDEX idx_body Body TYPE text(tokenizer = splitByNonAlpha, preprocessor = lower(Body))"
BLOOM_TRACE = "INDEX idx_trace_id TraceId TYPE bloom_filter(0.001) GRANULARITY 1"
MM_DURATION = "INDEX idx_duration DurationMs TYPE minmax GRANULARITY 1"
MM_STATUS = "INDEX idx_status HttpStatusCode TYPE minmax GRANULARITY 1"
MM_TS = "INDEX idx_ts Timestamp TYPE minmax GRANULARITY 1"
SET_SEV = "INDEX idx_severity SeverityText TYPE set(8) GRANULARITY 1"
SET_POD = "INDEX idx_pod K8sPodName TYPE set(32) GRANULARITY 1"

# Row-order optimisation works per inserted block, so these variants insert in large blocks (4M rows).
# 8M-row blocks on 4 threads ran out of memory (28.8 GiB server limit) when built alongside other variants.
BIG_BLOCKS = {"min_insert_block_size_rows": 4194304, "min_insert_block_size_bytes": 4294967296, "max_insert_threads": 2}

# ---- round 1: ordering key. Default codecs, no skip indexes, so only the sort order differs. ------------------
KEYS = {
    "k_ts":              {"order_by": "Timestamp"},
    "k_svc_ts":          {"order_by": "(ServiceName, Timestamp)"},
    "k_svc_sev_ts":      {"order_by": "(ServiceName, SeverityText, Timestamp)"},
    "k_svc_pod_ts":      {"order_by": "(ServiceName, K8sPodName, Timestamp)"},
    "k_svc_sev_pod_ts":  {"order_by": "(ServiceName, SeverityText, K8sPodName, Timestamp)"},
    "k_hour_svc_ts":     {"order_by": "(toStartOfHour(Timestamp), ServiceName, Timestamp)"},
    "k_svc_hour_sev_ts": {"order_by": "(ServiceName, toStartOfHour(Timestamp), SeverityText, Timestamp)"},
    "k_svc_http_ts":     {"order_by": "(ServiceName, HttpMethod, HttpStatusCode, substringIndex(UrlPath, '?', 1), Timestamp)"},
    "k_svc_sev_body24":  {"order_by": "(ServiceName, SeverityText, K8sPodName, left(Body, 24), Timestamp)"},
    # ClickHouse's own heuristic: within equal sort-key values, order rows by ascending column cardinality at insert.
    "k_ror":             {"order_by": "tuple()", "settings": {"optimize_row_order": 1}, "insert_settings": BIG_BLOCKS},
    "k_svc_ror":         {"order_by": "ServiceName", "settings": {"optimize_row_order": 1}, "insert_settings": BIG_BLOCKS},
    "k_svc_hour_ror":    {"order_by": "(ServiceName, toStartOfHour(Timestamp))", "settings": {"optimize_row_order": 1},
                          "insert_settings": BIG_BLOCKS},
}

# ---- round 2: codecs and skip indexes on the chosen key (ServiceName, SeverityText, Timestamp). -----------------
# Codecs come from the codec lab (scripts/codec_lab.py, raw/experiments/codec_lab.json).
CHOSEN_KEY = "(ServiceName, SeverityText, Timestamp)"
CODECS = {"Timestamp": "Delta(8), ZSTD(1)", "DurationMs": "T64, ZSTD(1)", "BytesSent": "T64, ZSTD(1)", "Body": "ZSTD(6)"}
TYPES = {"UrlPath": "LowCardinality(String)"}
BLOOM_TRACE_01 = "INDEX idx_trace_id TraceId TYPE bloom_filter(0.01) GRANULARITY 1"
FINAL = {
    "f_default":       {"order_by": CHOSEN_KEY},                                        # same as k_svc_sev_ts: key only
    "f_codecs":        {"order_by": CHOSEN_KEY, "codecs": CODECS, "types": TYPES},      # + codecs and LowCardinality path
    "f_idx_bloom01":   {"order_by": CHOSEN_KEY, "codecs": CODECS, "types": TYPES,
                        "indexes": [TEXT_BODY, BLOOM_TRACE_01, MM_DURATION, MM_STATUS]},
    "f_idx_bloom001":  {"order_by": CHOSEN_KEY, "codecs": CODECS, "types": TYPES,
                        "indexes": [TEXT_BODY, BLOOM_TRACE, MM_DURATION, MM_STATUS]},
    "f_body_zstd9":    {"order_by": CHOSEN_KEY, "codecs": {**CODECS, "Body": "ZSTD(9)"}, "types": TYPES},
}

# ---- round 3: how to serve a lookup by TraceId (Q10). Body text index left out to keep builds short. -----------
TRACE = {
    "t_none":       {"order_by": CHOSEN_KEY, "codecs": CODECS, "types": TYPES},    # = f_codecs
    "t_trace_text": {"order_by": CHOSEN_KEY, "codecs": CODECS, "types": TYPES,
                     "indexes": ["INDEX idx_trace_id TraceId TYPE text(tokenizer = splitByNonAlpha)"]},
    "t_trace_proj": {"order_by": CHOSEN_KEY, "codecs": CODECS, "types": TYPES,
                     "indexes": ["PROJECTION prj_trace_id (SELECT TraceId, _part_offset ORDER BY TraceId)"]},
}

ROUNDS = {"keys": KEYS, "final": FINAL, "trace": TRACE}


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def append(name, rec):
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, name), "a") as fh:
        fh.write(json.dumps(rec) + "\n")


def ddl(table, spec):
    types, codecs = spec.get("types", {}), spec.get("codecs", {})
    cols = []
    for name, typ in COLUMNS:
        line = f"    `{name}` {types.get(name, typ)}"
        if name in codecs:
            line += f" CODEC({codecs[name]})"
        cols.append(line)
    cols += ["    " + i for i in spec.get("indexes", [])]
    sql = f"CREATE TABLE {table}\n(\n" + ",\n".join(cols) + "\n)\nENGINE = MergeTree\n"
    if spec.get("primary_key"):
        sql += f"PRIMARY KEY {spec['primary_key']}\n"
    sql += f"ORDER BY {spec['order_by']}"
    if spec.get("settings"):
        sql += "\nSETTINGS " + ", ".join(f"{k} = {v}" for k, v in spec["settings"].items())
    return sql


def measure_replicas(client):
    reps = cluster_probe(client)["replicas"]
    return sorted(r["replica"] for r in reps if r["version"].startswith(MEASURE_VERSION_PREFIX))


def wait_single_part(client, table, timeout=3600):
    db, name = table.split(".")
    started = time.time()
    while time.time() - started < timeout:
        parts = int(client.scalar(f"SELECT count() FROM system.parts WHERE database = '{db}' AND table = '{name}' AND active"))
        merges = int(client.scalar(f"SELECT count() FROM clusterAllReplicas('default', system.merges) WHERE database = '{db}' AND table = '{name}'"))
        if parts == 1 and merges == 0:
            return round(time.time() - started, 1)
        if merges == 0 and parts > 1:
            try:   # OPTIMIZE on SharedMergeTree only schedules the merge; it runs in the background on this replica
                client.query(f"OPTIMIZE TABLE {table} FINAL", timeout=600)
            except QueryError:
                pass
        time.sleep(5)
    raise TimeoutError(f"{table} did not reach one part in {timeout}s")


def build_one(round_name, name, spec, replica):
    client = Client("BENCH").pin(replica)
    table = f"{DB}.{name}"
    create = ddl(table, spec)
    client.query(f"DROP TABLE IF EXISTS {table} SYNC")
    client.query(create)
    ins = {"parallel_distributed_insert_select": 0, "max_insert_threads": 8}
    ins.update(spec.get("insert_settings", {}))
    qid = f"exp-{round_name}-{name}-insert-{int(time.time())}"
    cols = ", ".join(c for c, _ in COLUMNS)
    t0 = time.time()
    client.query(f"INSERT INTO {table} SELECT {cols} FROM bench.logs_base", query_id=qid, timeout=7200,
                 settings={**ins, "send_progress_in_http_headers": 1, "http_headers_progress_interval_ms": 10000})
    t1 = time.time()
    merge_wait = wait_single_part(client, table)
    rows = int(client.scalar(f"SELECT count() FROM {table}"))
    if rows != EXPECTED_ROWS:
        raise RuntimeError(f"{table}: {rows} rows, expected {EXPECTED_ROWS}")
    rec = {"round": round_name, "variant": name, "spec": spec, "ddl": create, "insert_query_id": qid, "insert_replica": replica,
           "insert_settings": ins, "insert_client_s": round(t1 - t0, 1), "merge_wait_s": merge_wait, "rows": rows,
           "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    append(f"{round_name}_build.jsonl", rec)
    log(f"built {name} on {replica}: insert {rec['insert_client_s']}s, merge wait {merge_wait}s, rows ok")
    return rec


def sizes(client, name):
    db = DB
    part = client.rows(f"""
        SELECT count() AS parts, sum(rows) AS rows, sum(bytes_on_disk) AS bytes_on_disk,
               sum(data_compressed_bytes) AS data_compressed_bytes, sum(data_uncompressed_bytes) AS data_uncompressed_bytes,
               sum(marks_bytes) AS marks_bytes, sum(primary_key_size) AS primary_key_bytes_on_disk,
               sum(secondary_indices_compressed_bytes) AS secondary_indices_compressed_bytes,
               sum(secondary_indices_uncompressed_bytes) AS secondary_indices_uncompressed_bytes,
               sum(secondary_indices_marks_bytes) AS secondary_indices_marks_bytes
        FROM system.parts WHERE database = '{db}' AND table = '{name}' AND active""")[0]
    cols = client.rows(f"""
        SELECT column, any(type) AS type, sum(column_data_compressed_bytes) AS compressed,
               sum(column_data_uncompressed_bytes) AS uncompressed, sum(column_marks_bytes) AS marks
        FROM system.parts_columns WHERE database = '{db}' AND table = '{name}' AND active
        GROUP BY column ORDER BY compressed DESC""")
    idx = client.rows(f"""
        SELECT name, type_full AS type, data_compressed_bytes AS compressed, data_uncompressed_bytes AS uncompressed, marks_bytes AS marks
        FROM system.data_skipping_indices WHERE database = '{db}' AND table = '{name}'""")
    writer = client.rows(f"""
        SELECT hostName() AS host, part_name, event_type, duration_ms, peak_memory_usage
        FROM clusterAllReplicas('default', system.part_log)
        WHERE database = '{db}' AND table = '{name}' AND event_type IN ('MergeParts', 'NewPart')
          AND part_name IN (SELECT name FROM system.parts WHERE database = '{db}' AND table = '{name}' AND active)
        ORDER BY event_time DESC LIMIT 1""")
    return {"variant": name, "part": part, "columns": cols, "indexes": idx, "final_part_written_by": writer}


def cmd_build(args):
    variants = ROUNDS[args.round]
    names = [n for n in variants if not args.only or n in args.only.split(",")]
    client = Client("BENCH")
    client.query(f"CREATE DATABASE IF NOT EXISTS {DB}")
    reps = measure_replicas(client)
    log(f"building {len(names)} variants on replicas {reps}, {args.parallel} at a time per replica")
    workers = len(reps) * args.parallel
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(build_one, args.round, n, variants[n], reps[i % len(reps)]): n for i, n in enumerate(names)}
        for fut in concurrent.futures.as_completed(futs):
            try:
                fut.result()
            except Exception as exc:
                log(f"BUILD FAILED {futs[fut]}: {str(exc)[:400]}")
                append(f"{args.round}_build.jsonl", {"round": args.round, "variant": futs[fut], "error": str(exc)[:1000]})
    cmd_sizes(args)


def cmd_sizes(args):
    """Cluster-wide system queries are started from a replica on the declared version: started from the newer
    replica, some distributed system queries fail with NOT_FOUND_COLUMN_IN_BLOCK."""
    variants = ROUNDS[args.round]
    names = [n for n in variants if not args.only or n in args.only.split(",")]
    base = Client("BENCH")
    client = base.pin(measure_replicas(base)[0])
    client.query("SYSTEM FLUSH LOGS ON CLUSTER default")
    for n in names:
        try:
            s = sizes(client, n)
            append(f"{args.round}_sizes.jsonl", {"round": args.round, **s})
            log(f"sizes {n}: {int(s['part']['bytes_on_disk']) / 2**20:.0f} MiB on disk, {s['part']['parts']} part(s)")
        except QueryError as exc:
            log(f"sizes failed for {n}: {str(exc)[:200]}")


QLOG = """
SELECT query_id, hostName() AS host, query_duration_ms, read_rows, read_bytes, memory_usage, result_rows,
       ProfileEvents['SelectedMarks'] AS selected_marks, ProfileEvents['SelectedParts'] AS selected_parts,
       ProfileEvents['ParallelReplicasUsedCount'] AS parallel_replicas_used,
       ProfileEvents['OSCPUVirtualTimeMicroseconds'] AS cpu_us,
       ProfileEvents['ReadCompressedBytes'] AS read_compressed_bytes,
       ProfileEvents['CachedReadBufferReadFromSourceBytes'] AS from_object_storage_bytes,
       ProfileEvents['CachedReadBufferReadFromCacheBytes'] AS from_local_cache_bytes
FROM clusterAllReplicas('default', system.query_log)
WHERE event_date >= today() - 1 AND type = 'QueryFinish' AND query_id IN ({ids})
"""


def cmd_measure(args):
    variants = ROUNDS[args.round]
    names = [n for n in variants if not args.only or n in args.only.split(",")]
    unpinned = Client("BENCH")
    replica = measure_replicas(unpinned)[0]
    client = unpinned.pin(replica)
    base = client   # all bookkeeping also goes through the pinned replica
    busy = int(base.scalar("SELECT count() FROM clusterAllReplicas('default', system.merges)"))
    if busy:
        raise SystemExit(f"{busy} merges running; measure when the service is quiet")
    qfiles = sorted(glob.glob(os.path.join(ROOT, "queries", "q*_structured.sql")))
    stamp = int(time.time())
    for n in names:
        rows = int(client.scalar(f"SELECT count() FROM {DB}.{n}"))
        if rows != EXPECTED_ROWS:
            raise SystemExit(f"{n}: {rows} rows, expected {EXPECTED_ROWS}")
        ids, recs = [], []
        for path in qfiles:
            qid = os.path.basename(path)[:3]
            sql = open(path).read().strip().rstrip(";").replace("bench.logs_structured", f"{DB}.{n}")
            for run in range(1, args.runs + 1):
                query_id = f"exp-{args.round}-{n}-{qid}-{stamp}-r{run}"
                rec = {"round": args.round, "variant": n, "query": qid, "run": run, "query_id": query_id, "replica": replica}
                try:
                    out = client.query(sql + "\nFORMAT Null", settings={**BASE_SETTINGS, "max_execution_time": 600},
                                       query_id=query_id, timeout=700)
                    rec["client_s"] = round(out["elapsed_s"], 4)
                    ids.append(query_id)
                except QueryError as exc:
                    rec["error"] = str(exc)[:400]
                recs.append(rec)
        base.query("SYSTEM FLUSH LOGS ON CLUSTER default")
        logged = {}
        for _ in range(5):
            got = base.rows(QLOG.format(ids=", ".join("'" + i + "'" for i in ids)))
            logged = {r["query_id"]: r for r in got}
            if len(logged) == len(ids):
                break
            time.sleep(2)
            base.query("SYSTEM FLUSH LOGS ON CLUSTER default")
        hot = {}
        for rec in recs:
            rec["query_log"] = logged.get(rec["query_id"])
            append(f"{args.round}_queries.jsonl", rec)
            if rec["query_log"]:
                if int(rec["query_log"]["parallel_replicas_used"]):
                    raise SystemExit(f"{rec['query_id']}: more than one replica took part; this measurement is not valid")
                ms = int(rec["query_log"]["query_duration_ms"])
                hot[rec["query"]] = min(hot.get(rec["query"], 10**9), ms)
        log(f"{n}: " + " ".join(f"{q}={ms}" for q, ms in sorted(hot.items())))


def load(name):
    path = os.path.join(OUT, name)
    return [json.loads(l) for l in open(path)] if os.path.exists(path) else []


def cmd_summary(args):
    size = {}
    for r in load(f"{args.round}_sizes.jsonl"):
        size[r["variant"]] = r          # last record wins
    hot, reads = {}, {}
    for r in load(f"{args.round}_queries.jsonl"):
        ql = r.get("query_log")
        if not ql:
            continue
        key = (r["variant"], r["query"])
        ms = int(ql["query_duration_ms"])
        if key not in hot or ms < hot[key]:
            hot[key] = ms
            reads[key] = (int(ql["read_rows"]), int(ql["read_bytes"]), int(ql["selected_marks"]))
    names = [n for n in ROUNDS[args.round] if n in size]
    queries = sorted({q for _, q in hot})
    ref = names[0]
    out = {"round": args.round, "reference": ref, "variants": {}}
    print(f"{'variant':<22}{'data MiB':>9}{'idx MiB':>8}{'disk MiB':>9}{'vs ref':>7}{'Body':>8}{'TraceId':>8}{'Ts':>7} | " +
          " ".join(f"{q:>5}" for q in queries) + " | geo-mean hot vs ref, sum ms, sum read GB")
    for n in names:
        p = size[n]["part"]
        col = {c["column"]: int(c["compressed"]) for c in size[n]["columns"]}
        data, disk = int(p["data_compressed_bytes"]), int(p["bytes_on_disk"])
        idx = int(p["secondary_indices_compressed_bytes"]) + int(p["secondary_indices_marks_bytes"])
        times = [hot.get((n, q)) for q in queries]
        ratios = [max(hot[(n, q)], 1) / max(hot[(ref, q)], 1) for q in queries if (n, q) in hot and (ref, q) in hot]
        geo = (lambda xs: (__import__("math").exp(sum(__import__("math").log(x) for x in xs) / len(xs))) if xs else None)(ratios)
        rb = sum(reads[(n, q)][1] for q in queries if (n, q) in reads)
        out["variants"][n] = {"order_by": ROUNDS[args.round][n].get("order_by"), "data_compressed_bytes": data, "bytes_on_disk": disk,
                              "index_bytes": idx, "column_compressed": col, "hot_ms": dict(zip(queries, times)),
                              "geo_mean_hot_vs_reference": geo, "sum_read_bytes": rb,
                              "final_part_written_by": [w["host"].split("-server-")[-1].split("-")[0] for w in size[n]["final_part_written_by"]]}
        print(f"{n:<22}{data / 2**20:>9.0f}{idx / 2**20:>8.0f}{disk / 2**20:>9.0f}{disk / int(size[ref]['part']['bytes_on_disk']):>7.2f}"
              f"{col.get('Body', 0) / 2**20:>8.0f}{col.get('TraceId', 0) / 2**20:>8.0f}{col.get('Timestamp', 0) / 2**20:>7.0f} | " +
              " ".join(f"{(t if t is not None else -1):>5}" for t in times) +
              f" | {geo if geo is None else round(geo, 2)}  {sum(t for t in times if t)}  {rb / 1e9:.1f}")
    with open(os.path.join(OUT, f"{args.round}_summary.json"), "w") as fh:
        json.dump(out, fh, indent=1)


def cmd_drop(args):
    client = Client("BENCH")
    for n in ROUNDS[args.round]:
        client.query(f"DROP TABLE IF EXISTS {DB}.{n} SYNC")
        log(f"dropped {DB}.{n}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("build", "sizes", "measure", "summary", "drop"):
        p = sub.add_parser(name)
        p.add_argument("round")
        p.add_argument("--only")
        p.add_argument("--parallel", type=int, default=2)
        p.add_argument("--runs", type=int, default=3)
    args = ap.parse_args()
    {"build": cmd_build, "sizes": cmd_sizes, "measure": cmd_measure, "summary": cmd_summary, "drop": cmd_drop}[args.cmd](args)


if __name__ == "__main__":
    main()
