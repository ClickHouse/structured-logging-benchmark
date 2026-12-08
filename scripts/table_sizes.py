#!/usr/bin/env python3
"""Phase 4: storage footprint of each representation, active parts only.

For every table given, records
  - rows and active part count,
  - per column: type, codec, compressed bytes, uncompressed bytes, marks bytes,
  - per skip index: type, compressed, uncompressed and marks bytes,
  - totals: column data (compressed / uncompressed), marks, primary index, skip indexes, and total bytes on disk,
  - bytes per row and compression ratios,
  - what each replica reports for the same table (storage is shared, so every replica lists the same parts).

Usage: table_sizes.py [--tables bench.logs_unstructured,bench.logs_structured,...] [--out raw/compression/compression.json]

This script was named compression.py until 2026-12-05. On Python 3.14 and newer that name hides the standard library's
package of the same name from every script in this folder, so it was renamed. Its output file keeps its name.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chsql import Client, cluster_probe, short_host  # noqa: E402

from dataset import MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py
DEFAULT_TABLES = "bench.logs_unstructured,bench.logs_structured,bench.logs_base"


def table_report(client, full_name):
    db, table = full_name.split(".")
    where = f"database = '{db}' AND table = '{table}' AND active"
    part = client.rows(f"""
        SELECT count() AS active_parts, sum(rows) AS rows,
               sum(bytes_on_disk) AS bytes_on_disk,
               sum(data_compressed_bytes) AS data_compressed_bytes,
               sum(data_uncompressed_bytes) AS data_uncompressed_bytes,
               sum(marks_bytes) AS marks_bytes,
               sum(primary_key_size) AS primary_key_bytes_on_disk,
               sum(secondary_indices_compressed_bytes) AS skip_index_compressed_bytes,
               sum(secondary_indices_uncompressed_bytes) AS skip_index_uncompressed_bytes,
               sum(secondary_indices_marks_bytes) AS skip_index_marks_bytes,
               groupUniqArray(part_type) AS part_types, max(level) AS max_level,
               groupUniqArray(disk_name) AS disks
        FROM system.parts WHERE {where}""")[0]
    columns = client.rows(f"""
        SELECT pc.column AS column, any(pc.type) AS type, any(c.compression_codec) AS codec,
               sum(pc.column_data_compressed_bytes) AS compressed_bytes,
               sum(pc.column_data_uncompressed_bytes) AS uncompressed_bytes,
               sum(pc.column_marks_bytes) AS marks_bytes,
               any(c.default_kind) AS default_kind
        FROM system.parts_columns AS pc
        LEFT JOIN system.columns AS c ON c.database = pc.database AND c.table = pc.table AND c.name = pc.column
        WHERE pc.database = '{db}' AND pc.table = '{table}' AND pc.active
        GROUP BY column ORDER BY compressed_bytes DESC""")
    declared = {r["name"] for r in client.rows(f"SELECT name FROM system.columns WHERE database = '{db}' AND table = '{table}'")}
    for c in columns:
        c["system_column"] = c["column"] not in declared   # _block_number / _block_offset, written by the service for every table
    indexes = client.rows(f"""
        SELECT name, type_full AS type, expr, granularity, data_compressed_bytes AS compressed_bytes,
               data_uncompressed_bytes AS uncompressed_bytes, marks_bytes
        FROM system.data_skipping_indices WHERE database = '{db}' AND table = '{table}'""")
    ddl = client.scalar(f"SHOW CREATE TABLE {full_name}")
    meta = client.rows(f"SELECT engine, sorting_key, primary_key, partition_key FROM system.tables WHERE database = '{db}' AND name = '{table}'")[0]
    per_replica = client.rows(f"""
        SELECT hostName() AS host, count() AS active_parts, sum(rows) AS rows, sum(bytes_on_disk) AS bytes_on_disk,
               arraySort(groupArray(name)) AS part_names
        FROM clusterAllReplicas('default', system.parts) WHERE {where} GROUP BY host ORDER BY host""")
    for r in per_replica:
        r["replica"] = short_host(r.pop("host"))
    rows = int(part["rows"])
    user_cols = [c for c in columns if not c["system_column"]]
    sys_cols = [c for c in columns if c["system_column"]]
    tot = lambda cs, k: sum(int(c[k]) for c in cs)
    derived = {
        "user_columns_compressed_bytes": tot(user_cols, "compressed_bytes"),
        "user_columns_uncompressed_bytes": tot(user_cols, "uncompressed_bytes"),
        "system_columns_compressed_bytes": tot(sys_cols, "compressed_bytes"),
        "system_columns_uncompressed_bytes": tot(sys_cols, "uncompressed_bytes"),
        "skip_index_bytes_on_disk": int(part["skip_index_compressed_bytes"]) + int(part["skip_index_marks_bytes"]),
    }
    derived["user_columns_ratio"] = derived["user_columns_uncompressed_bytes"] / max(derived["user_columns_compressed_bytes"], 1)
    derived["user_columns_compressed_bytes_per_row"] = derived["user_columns_compressed_bytes"] / max(rows, 1)
    derived["bytes_on_disk_per_row"] = int(part["bytes_on_disk"]) / max(rows, 1)
    return {"table": full_name, "engine": meta["engine"], "sorting_key": meta["sorting_key"], "primary_key": meta["primary_key"],
            "partition_key": meta["partition_key"], "create_table": ddl, "part": part, "columns": columns, "indexes": indexes,
            "derived": derived, "per_replica": per_replica}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables", default=DEFAULT_TABLES)
    ap.add_argument("--out", default=os.path.join(ROOT, "raw", "compression", "compression.json"))
    args = ap.parse_args()
    base = Client("BENCH")
    probe = cluster_probe(base)["replicas"]
    client = base.pin(sorted(r["replica"] for r in probe if r["version"].startswith(MEASURE_VERSION_PREFIX))[0])
    out = {"measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "replicas": probe,
           "merges_running": int(client.scalar("SELECT count() FROM clusterAllReplicas('default', system.merges)")),
           "storage": client.rows("SELECT name, type, object_storage_type, is_remote FROM system.disks"),
           "tables": {}}
    # The same information content for both representations: the bytes of the log line plus an 8-byte timestamp per row.
    if "bench.logs_unstructured" in args.tables:
        raw = client.rows("SELECT count() AS rows, sum(length(Line)) AS line_bytes FROM bench.logs_unstructured")[0]
        out["raw_log"] = {"rows": int(raw["rows"]), "line_bytes": int(raw["line_bytes"]),
                          "raw_bytes": int(raw["line_bytes"]) + 9 * int(raw["rows"]),
                          "definition": "bytes of every log line, plus one newline and an 8-byte timestamp per row"}
    for name in args.tables.split(","):
        rep = table_report(client, name)
        if "raw_log" in out:
            rep["derived"]["raw_log_bytes_over_user_columns_compressed"] = out["raw_log"]["raw_bytes"] / max(rep["derived"]["user_columns_compressed_bytes"], 1)
            rep["derived"]["raw_log_bytes_over_bytes_on_disk"] = out["raw_log"]["raw_bytes"] / max(int(rep["part"]["bytes_on_disk"]), 1)
        out["tables"][name] = rep
        d, p = rep["derived"], rep["part"]
        print(f"{name}: rows {p['rows']}, parts {p['active_parts']}, columns {d['user_columns_compressed_bytes'] / 2**20:.1f} MiB "
              f"(ratio {d['user_columns_ratio']:.2f}), system cols {d['system_columns_compressed_bytes'] / 2**20:.1f} MiB, "
              f"skip indexes {d['skip_index_bytes_on_disk'] / 2**20:.1f} MiB, on disk {int(p['bytes_on_disk']) / 2**20:.1f} MiB "
              f"({d['bytes_on_disk_per_row']:.2f} B/row)")
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as fh:
        json.dump(out, fh, indent=1)
    print("wrote", args.out)


if __name__ == "__main__":
    main()
