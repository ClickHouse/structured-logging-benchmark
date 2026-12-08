#!/usr/bin/env python3
"""Control for the storage comparison: what the unstructured table would gain from the codecs given to the
structured table. Stores the log line and the timestamp several times in one table sorted by Timestamp
(the unstructured sort order), each copy with a different codec, merges to one part and reads the sizes.

Writes raw/experiments/line_codec_lab.json.   Usage: line_codec_lab.py build | measure | drop
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chsql import Client, cluster_probe  # noqa: E402
from settle import settle  # noqa: E402

from dataset import EXPECTED_ROWS, MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py
TABLE = "bench_exp.line_codec_lab"
ROWS = EXPECTED_ROWS
LAB = [
    ("Timestamp", "DateTime64(9, 'UTC')", None, "Timestamp"),
    ("Ts_delta_zstd1", "DateTime64(9, 'UTC')", "Delta(8), ZSTD(1)", "Timestamp"),
    ("Line_zstd1", "String", "ZSTD(1)", "Line"),
    ("Line_zstd3", "String", "ZSTD(3)", "Line"),
    ("Line_zstd6", "String", "ZSTD(6)", "Line"),
    ("Line_zstd9", "String", "ZSTD(9)", "Line"),
]


def client():
    base = Client("BENCH")
    return base.pin(sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))[0])


def build():
    c = client()
    cols = ",\n".join(f"    `{n}` {t}" + (f" CODEC({codec})" if codec else "") for n, t, codec, _ in LAB)
    c.query(f"DROP TABLE IF EXISTS {TABLE} SYNC")
    c.query(f"CREATE TABLE {TABLE}\n(\n{cols}\n)\nENGINE = MergeTree\nORDER BY Timestamp")
    sel = ", ".join(f"{expr} AS `{n}`" for n, _, _, expr in LAB)
    c.query(f"INSERT INTO {TABLE} SELECT {sel} FROM bench.lines_base", timeout=7200,
            settings={"parallel_distributed_insert_select": 0, "max_insert_threads": 4, "send_progress_in_http_headers": 1})
    rec = settle(c, TABLE, ROWS)
    print(f"one part after {rec['waited_s']}s", flush=True)


def measure():
    c = client()
    sizes = {r["column"]: r for r in c.rows(
        "SELECT column, sum(column_data_compressed_bytes) AS compressed, sum(column_data_uncompressed_bytes) AS uncompressed "
        "FROM system.parts_columns WHERE database = 'bench_exp' AND table = 'line_codec_lab' AND active GROUP BY column")}
    out = {"table": TABLE, "order_by": "Timestamp", "rows": ROWS, "measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "columns": [{"lab_column": n, "source": expr, "type": t, "codec": codec or "service default",
                        "compressed_bytes": int(sizes[n]["compressed"]), "uncompressed_bytes": int(sizes[n]["uncompressed"])}
                       for n, t, codec, expr in LAB]}
    with open(os.path.join(ROOT, "raw", "experiments", "line_codec_lab.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    for r in out["columns"]:
        print(f"  {r['lab_column']:<18}{r['codec']:<22}{r['compressed_bytes'] / 2**20:>9.1f} MiB")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "measure"
    {"build": build, "measure": measure, "drop": lambda: client().query(f"DROP TABLE IF EXISTS {TABLE} SYNC")}[cmd]()
