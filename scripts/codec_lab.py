#!/usr/bin/env python3
"""Codec lab: store the same column several times, each copy with a different codec (or type), in ONE table
sorted like the chosen structured key, merge to one part, and read each copy's compressed size.

One build compares every codec candidate on identical data in identical order. For the large columns the
script also times a full scan of each copy (hash of every value, hot, fastest of 3) to see what a stronger
codec costs at read time.

Writes raw/experiments/codec_lab.json.   Usage: codec_lab.py build | measure | drop
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_settings import BASE_SETTINGS, QUERY_SETTINGS  # noqa: E402
from chsql import Client, cluster_probe  # noqa: E402
from settle import settle  # noqa: E402

from dataset import EXPECTED_ROWS, MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py
TABLE = "bench_exp.codec_lab"
ORDER_BY = "(ServiceName, SeverityText, Timestamp)"
ROWS = EXPECTED_ROWS

# (column name in the lab, type, codec or None for the service default, source expression, group)
LAB = [
    ("ServiceName", "LowCardinality(String)", None, "ServiceName", "key"),
    ("SeverityText", "LowCardinality(String)", None, "SeverityText", "key"),
    ("Timestamp", "DateTime64(9, 'UTC')", None, "Timestamp", "Timestamp"),
    ("Ts_zstd3", "DateTime64(9, 'UTC')", "ZSTD(3)", "Timestamp", "Timestamp"),
    ("Ts_delta_zstd1", "DateTime64(9, 'UTC')", "Delta(8), ZSTD(1)", "Timestamp", "Timestamp"),
    ("Ts_delta_zstd3", "DateTime64(9, 'UTC')", "Delta(8), ZSTD(3)", "Timestamp", "Timestamp"),
    ("Ts_delta_lz4", "DateTime64(9, 'UTC')", "Delta(8), LZ4", "Timestamp", "Timestamp"),
    ("Ts_doubledelta_zstd1", "DateTime64(9, 'UTC')", "DoubleDelta, ZSTD(1)", "Timestamp", "Timestamp"),
    ("Ts_t64_zstd1", "DateTime64(9, 'UTC')", "T64, ZSTD(1)", "Timestamp", "Timestamp"),
    ("Body_zstd1", "String", "ZSTD(1)", "Body", "Body"),
    ("Body_zstd3", "String", "ZSTD(3)", "Body", "Body"),
    ("Body_zstd6", "String", "ZSTD(6)", "Body", "Body"),
    ("Body_zstd9", "String", "ZSTD(9)", "Body", "Body"),
    ("Body_zstd12", "String", "ZSTD(12)", "Body", "Body"),
    ("Body_lz4", "String", "LZ4", "Body", "Body"),
    ("Trace_zstd1", "String", "ZSTD(1)", "TraceId", "TraceId"),
    ("Trace_zstd3", "String", "ZSTD(3)", "TraceId", "TraceId"),
    ("Trace_zstd6", "String", "ZSTD(6)", "TraceId", "TraceId"),
    ("Trace_zstd9", "String", "ZSTD(9)", "TraceId", "TraceId"),
    ("Trace_fixed32_zstd1", "FixedString(32)", "ZSTD(1)", "TraceId", "TraceId"),
    ("Trace_bin16_zstd1", "FixedString(16)", "ZSTD(1)", "unhex(TraceId)", "TraceId"),
    ("Path_zstd1", "String", "ZSTD(1)", "UrlPath", "UrlPath"),
    ("Path_zstd3", "String", "ZSTD(3)", "UrlPath", "UrlPath"),
    ("Path_zstd6", "String", "ZSTD(6)", "UrlPath", "UrlPath"),
    ("Path_lowcard", "LowCardinality(String)", "ZSTD(1)", "UrlPath", "UrlPath"),
    ("Dur_zstd1", "UInt32", "ZSTD(1)", "DurationMs", "DurationMs"),
    ("Dur_zstd3", "UInt32", "ZSTD(3)", "DurationMs", "DurationMs"),
    ("Dur_t64_zstd1", "UInt32", "T64, ZSTD(1)", "DurationMs", "DurationMs"),
    ("Dur_t64_lz4", "UInt32", "T64, LZ4", "DurationMs", "DurationMs"),
    ("Bytes_zstd1", "UInt64", "ZSTD(1)", "BytesSent", "BytesSent"),
    ("Bytes_zstd3", "UInt64", "ZSTD(3)", "BytesSent", "BytesSent"),
    ("Bytes_t64_zstd1", "UInt64", "T64, ZSTD(1)", "BytesSent", "BytesSent"),
    ("Status_zstd1", "UInt16", "ZSTD(1)", "HttpStatusCode", "HttpStatusCode"),
    ("Status_t64_zstd1", "UInt16", "T64, ZSTD(1)", "HttpStatusCode", "HttpStatusCode"),
    ("Pod_zstd1", "LowCardinality(String)", "ZSTD(1)", "K8sPodName", "K8sPodName"),
    ("Pod_zstd3", "LowCardinality(String)", "ZSTD(3)", "K8sPodName", "K8sPodName"),
]
SCAN_GROUPS = ("Body", "TraceId", "Timestamp")


def client():
    base = Client("BENCH")
    return base.pin(sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))[0])


def build():
    c = client()
    cols = ",\n".join(f"    `{n}` {t}" + (f" CODEC({codec})" if codec else "") for n, t, codec, _, _ in LAB)
    ddl = f"CREATE TABLE {TABLE}\n(\n{cols}\n)\nENGINE = MergeTree\nORDER BY {ORDER_BY}"
    c.query(f"DROP TABLE IF EXISTS {TABLE} SYNC")
    c.query(ddl)
    sel = ", ".join(f"{expr} AS `{n}`" for n, _, _, expr, _ in LAB)
    t0 = time.time()
    c.query(f"INSERT INTO {TABLE} SELECT {sel} FROM bench.logs_base", timeout=7200,
            settings={"parallel_distributed_insert_select": 0, "max_insert_threads": 4, "send_progress_in_http_headers": 1})
    print(f"inserted in {time.time() - t0:.0f}s", flush=True)
    rec = settle(c, TABLE, ROWS)
    print(f"one part after {rec['waited_s']}s", flush=True)
    os.makedirs(os.path.join(ROOT, "raw", "experiments"), exist_ok=True)
    with open(os.path.join(ROOT, "raw", "experiments", "codec_lab_build.json"), "w") as fh:
        json.dump({"ddl": ddl, "order_by": ORDER_BY, "settle": rec}, fh, indent=1)


def measure():
    c = client()
    sizes = {r["column"]: r for r in c.rows(
        "SELECT column, any(type) AS type, sum(column_data_compressed_bytes) AS compressed, sum(column_data_uncompressed_bytes) AS uncompressed "
        "FROM system.parts_columns WHERE database = 'bench_exp' AND table = 'codec_lab' AND active GROUP BY column")}
    out = {"table": TABLE, "order_by": ORDER_BY, "rows": ROWS, "measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "columns": []}
    for n, t, codec, expr, group in LAB:
        s = sizes[n]
        rec = {"lab_column": n, "source": expr, "group": group, "type": t, "codec": codec or "service default",
               "compressed_bytes": int(s["compressed"]), "uncompressed_bytes": int(s["uncompressed"])}
        if group in SCAN_GROUPS:
            best = None
            for _ in range(3):
                res = c.query(f"SELECT sum(cityHash64(`{n}`)) FROM {TABLE} FORMAT Null", settings={**BASE_SETTINGS, "max_threads": 8})
                best = res["elapsed_s"] if best is None else min(best, res["elapsed_s"])
            rec["full_scan_hot_s"] = round(best, 3)
        out["columns"].append(rec)
    with open(os.path.join(ROOT, "raw", "experiments", "codec_lab.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    last = None
    for rec in out["columns"]:
        if rec["group"] != last:
            print(f"\n{rec['group']}")
            last = rec["group"]
            ref = rec["compressed_bytes"]
        print(f"  {rec['lab_column']:<22}{rec['type']:<26}{rec['codec']:<22}{rec['compressed_bytes'] / 2**20:>9.1f} MiB"
              f"{rec['compressed_bytes'] / ref:>7.2f}x" + (f"   scan {rec['full_scan_hot_s']}s" if "full_scan_hot_s" in rec else ""))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "measure"
    if cmd == "build":
        build()
    elif cmd == "drop":
        client().query(f"DROP TABLE IF EXISTS {TABLE} SYNC")
    else:
        measure()
