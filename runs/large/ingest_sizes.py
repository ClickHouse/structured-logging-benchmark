#!/usr/bin/env python3
"""Large run: where the bytes of the tables of the ingestion measurement are.

A reader will compare the size of a table the ingestion measurement built with the size of the benchmark table
that holds the same rows on the first service. The measurement drops the table of a case when its record is
written, so this script builds tables again, outside the measurement, and reads their sizes:

    python3 runs/large/ingest_sizes.py build [--set native_first4] [--cases a,b,...]
        For each case: the table of the measurement (same definition), filled by the statement and with the
        settings of the measurement from the files of the set, merged to one part by the background merges,
        checked against the row count and the fingerprints of the set, then read: the part, every column
        (the two block columns the service may add, _block_number and _block_offset, are named even when the
        part does not hold them), every index, the codec the part was written with. The reads are the function
        that measured the benchmark tables (scripts/table_sizes.py, table_report), so the form is the same.
        Also the merge tree settings of the service that add the block columns. The table is dropped again.
        Appends to raw/ingest/table_sizes_<set>.jsonl.

    python3 runs/large/ingest_sizes.py compare [--set native_first4]
        No service. Puts the figures per row next to those of the benchmark tables of the first service
        (raw/compression/compression.json), scales the difference per row to the whole dataset and compares it
        with the difference between the benchmark tables and the whole tables the measurement built
        (raw/ingest/ingest.jsonl). The whole tables of the measurement with and without indexes also give the
        size of the indexes of a whole table, as the difference of the two. Writes raw/ingest/table_sizes.json.

This script addresses the ingestion service only (runs/large/ingest/.env), whatever the environment says.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["BENCH_DATASET"] = "large"
os.environ["BENCH_ENV_FILE"] = os.path.join(HERE, "ingest", ".env")     # never the first service
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
from chsql import Client, cluster_probe, run_long  # noqa: E402
from dataset import MEASURE_VERSION_PREFIX, ROOT  # noqa: E402
import ingest_test as it  # noqa: E402     the statements, settings, waits and expected values of the measurement

OUT = os.path.join(ROOT, "raw", "ingest")
BLOCK_COLUMNS = ("_block_number", "_block_offset")
KINDS = {"unstructured": ("bench.logs_unstructured", "unstructured", "unstructured_noindex"),
         "structured": ("bench.logs_structured", "structured", "structured_noindex")}
G = 2 ** 30


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def cmd_build(args):
    from table_sizes import table_report
    it.FILESET = args.set
    exp = it.expected()
    base = Client("BENCH")
    probe = cluster_probe(base)["replicas"]
    replica = sorted(r["replica"] for r in probe if r["version"].startswith(MEASURE_VERSION_PREFIX))[0]
    client = base.pin(replica)
    it.check_definitions(client)
    client.query(f"CREATE DATABASE IF NOT EXISTS {it.DB}")
    block_settings = client.rows("SELECT * EXCEPT (description) FROM system.merge_tree_settings "
                                 "WHERE name LIKE '%block_number%' OR name LIKE '%block_offset%' ORDER BY name")
    path = os.path.join(OUT, f"table_sizes_{args.set}.jsonl")
    os.makedirs(OUT, exist_ok=True)
    for case in args.cases.split(","):
        spec = it.CASES[case]
        name = f"{case}_sizes"
        target = f"{it.DB}.{name}"
        select = it.selects(it.MAIN_INPUT)[spec["select"]]
        client.query(f"DROP TABLE IF EXISTS {target} SYNC")
        create = it.table_ddl(client, spec["final"], target, spec["strip"])
        client.query(create)
        it.wait_quiet(client)
        qid = f"ingest-sizes-{args.set}-{case}-{int(time.time())}"
        t0 = time.time()
        run_long(client, f"INSERT INTO {target}\n{select}", qid, settings=it.INSERT_SETTINGS, timeout=14400, log=it.log)
        t1 = time.time()
        it.wait_single_part(client, target, timeout=7200)
        t2 = time.time()
        # the table must hold what the files of the set hold, as every table of the measurement was checked
        check_settings = {**it.BASE_SETTINGS, **(it.PROGRESS if it.LONG else {})}
        if spec["final"] == "bench.logs_structured":
            fp = client.rows(it.FINGERPRINT.format(table=target), settings=check_settings)[0]
            same = (str(fp["row_fingerprint_sum"]), str(fp["other_fields_fingerprint_sum"])) == tuple(exp["structured"])
        else:
            fp = client.rows(it.LINE_FINGERPRINT.format(table=target), settings=check_settings)[0]
            same = str(fp["line_fingerprint_sum"]) == exp["lines"]
        if int(fp["rows"]) != exp["rows"] or not same:
            raise SystemExit(f"{target}: rows or fingerprints differ from the set {args.set}: {fp}")
        rec = {"case": case, "file_set": args.set, "target": target, "replica": replica, "read_at": now(),
               "built": {"insert_window_utc": [it.utc(t0), it.utc(t1)], "one_part_at_utc": it.utc(t2),
                         "insert_settings": it.INSERT_SETTINGS, "select": select, "create_table_statement": create},
               "fingerprint": fp, "merge_tree_settings_of_the_service": block_settings}
        rec.update(table_report(client, target))
        db = it.DB
        rec["parts"] = client.rows("SELECT name, part_type, level, rows, bytes_on_disk, default_compression_codec FROM system.parts "
                                   f"WHERE database = '{db}' AND table = '{name}' AND active")
        in_part = {c["column"] for c in rec["columns"]}
        rec["block_columns_in_the_part"] = {c: c in in_part for c in BLOCK_COLUMNS}
        with open(path, "a") as fh:
            fh.write(json.dumps(rec) + "\n")
        d, p = rec["derived"], rec["part"]
        it.log(f"{args.set} {case}: {int(p['rows']):,} rows, {int(p['active_parts'])} part, on disk {int(p['bytes_on_disk']):,} bytes "
               f"({d['bytes_on_disk_per_row']:.3f} per row), declared columns {d['user_columns_compressed_bytes']:,}, "
               f"block columns {d['system_columns_compressed_bytes']:,} ({', '.join(c for c in BLOCK_COLUMNS if c in in_part) or 'none in the part'}), "
               f"indexes {d['skip_index_bytes_on_disk']:,}; insert {t1 - t0:.0f}s, one part after {t2 - t1:.0f}s")
        client.query(f"DROP TABLE IF EXISTS {target} SYNC")
    left = client.rows(f"SELECT name FROM system.tables WHERE database = '{it.DB}'")
    it.log(f"tables left in {it.DB}: {[r['name'] for r in left]}")


def per_row(rep):
    """A table report as bytes per row, by what the bytes are."""
    part, rows = rep["part"], int(rep["part"]["rows"])
    cols = {c["column"]: int(c["compressed_bytes"]) for c in rep["columns"]}
    declared = {k: v for k, v in cols.items() if k not in BLOCK_COLUMNS}
    block = {c: cols.get(c) for c in BLOCK_COLUMNS}                       # None: the part does not hold the column
    indexes = {i["name"]: int(i["compressed_bytes"]) + int(i["marks_bytes"]) for i in rep["indexes"]}
    marks, pk = int(part["marks_bytes"]), int(part["primary_key_bytes_on_disk"])
    total = int(part["bytes_on_disk"])
    known = sum(cols.values()) + sum(indexes.values()) + marks + pk
    out = {"rows": rows, "bytes_on_disk": total,
           "bytes": {"declared_columns": sum(declared.values()), "block_columns": sum(v or 0 for v in block.values()),
                     "indexes": sum(indexes.values()), "marks_and_primary_key": marks + pk, "other_files": total - known},
           "declared_columns_bytes": declared, "block_columns_bytes": block, "indexes_bytes": indexes}
    out["per_row"] = {k: v / rows for k, v in out["bytes"].items()}
    out["per_row"]["all"] = total / rows
    out["block_columns_per_row"] = {c: (None if v is None else v / rows) for c, v in block.items()}
    out["indexes_per_row"] = {k: v / rows for k, v in indexes.items()}
    out["declared_columns_per_row"] = {k: v / rows for k, v in declared.items()}
    return out


def cmd_compare(args):
    first = json.load(open(os.path.join(ROOT, "raw", "compression", "compression.json")))
    sized = {}
    for l in open(os.path.join(OUT, f"table_sizes_{args.set}.jsonl")):
        r = json.loads(l)
        sized[r["case"]] = r                                              # the last read of a case stands
    whole = {}
    for l in open(os.path.join(OUT, "ingest.jsonl")):
        r = json.loads(l)
        whole.setdefault(r["case"], []).append({"run": r["rep"], "rows": r["rows"], "bytes_on_disk": r["final_bytes_on_disk"],
                                                "per_row": r["final_bytes_on_disk"] / r["rows"]})
    rehearsal = {}
    reh_path = os.path.join(ROOT, "raw", f"ingest_{args.set}", "ingest.jsonl")
    if os.path.exists(reh_path):
        for l in open(reh_path):
            r = json.loads(l)
            rehearsal[r["case"]] = {"rows": r["rows"], "bytes_on_disk": r["final_bytes_on_disk"], "per_row": r["final_bytes_on_disk"] / r["rows"]}
    codec_note = os.path.join(ROOT, "raw", "config", "final_parts_default_codec.txt")
    out = {"written_at": now(),
           "what": "Sizes of tables built by the ingestion statements from the files of the set, next to the benchmark tables of the first "
                   "service, per row. Measured: the tables of the set. Scaled: their bytes per row times the rows of the whole dataset.",
           "file_set": args.set,
           "first_service": {"source": "raw/compression/compression.json", "measured_at": first["measured_at"],
                             "default_codec_of_its_parts": "ZSTD(1), raw/config/final_parts_default_codec.txt" if os.path.exists(codec_note) else None,
                             "merge_tree_settings_for_the_block_columns": "not in the kept records; its tables hold both columns"},
           "ingestion_service": {"merge_tree_settings_for_the_block_columns": next(iter(sized.values()))["merge_tree_settings_of_the_service"],
                                 "default_codec_of_the_parts": sorted({p["default_compression_codec"] for r in sized.values() for p in r["parts"]}),
                                 "block_columns_in_the_part": {c: r["block_columns_in_the_part"] for c, r in sized.items()}},
           "tables": {}, "comparison": {}}
    for kind, (bench, indexed, plain) in KINDS.items():
        b = per_row(first["tables"][bench])
        block = {"first_service": b}
        for label, case in (("ingestion_indexed", indexed), ("ingestion_not_indexed", plain)):
            if case in sized:
                block[label] = {**per_row(sized[case]), "read_at": sized[case]["read_at"], "file_set": sized[case]["file_set"]}
        out["tables"][kind] = block
        if "ingestion_indexed" not in block:
            continue
        m = block["ingestion_indexed"]
        rows_whole = b["rows"]
        diff_row = {k: b["per_row"][k] - m["per_row"][k] for k in b["per_row"]}
        scaled = {k: v * rows_whole for k, v in diff_row.items()}
        runs = whole.get(indexed, [])
        mean_whole = sum(r["bytes_on_disk"] for r in runs) / len(runs) if runs else None
        comp = {"rows_of_the_whole_dataset": rows_whole,
                "per_row_first_service": b["per_row"], "per_row_ingestion_table_of_the_set": m["per_row"],
                "difference_per_row": diff_row,
                "difference_scaled_to_the_whole_dataset_bytes": scaled,
                "columns_per_row": {c: {"first_service": b["declared_columns_per_row"].get(c), "ingestion": m["declared_columns_per_row"].get(c)}
                                    for c in b["declared_columns_per_row"]},
                "block_columns_per_row": {c: {"first_service": b["block_columns_per_row"][c], "ingestion": m["block_columns_per_row"][c]} for c in BLOCK_COLUMNS},
                "indexes_per_row": {i: {"first_service": b["indexes_per_row"].get(i), "ingestion": m["indexes_per_row"].get(i)} for i in b["indexes_per_row"]},
                "whole_tables_of_the_measurement": runs}
        if runs:
            actual = b["bytes_on_disk"] - mean_whole
            comp.update({"whole_table_difference_bytes": {"first_service": b["bytes_on_disk"], "measurement_mean_of_its_runs": mean_whole, "difference": actual},
                         "of_it_scaled_from_the_set": {k: v for k, v in scaled.items() if k != "all"},
                         "not_accounted_for_bytes": actual - scaled["all"],
                         "bytes_per_row_whole_table_over_table_of_the_set": (mean_whole / rows_whole) / m["per_row"]["all"]})
        if indexed in rehearsal and runs:
            comp["bytes_per_row_whole_table_over_rehearsal_table"] = (mean_whole / rows_whole) / rehearsal[indexed]["per_row"]
        plain_runs = whole.get(plain, [])
        if runs and plain_runs and "ingestion_not_indexed" in block:
            # The measurement built whole tables with and without indexes. In the tables of the set the one without
            # indexes is the indexed one minus its indexes (how closely is recorded), so the difference of the two
            # whole tables is the size of the indexes of a whole table, and the table without indexes is the rest.
            p = block["ingestion_not_indexed"]
            mean_plain = sum(r["bytes_on_disk"] for r in plain_runs) / len(plain_runs)
            idx_whole = mean_whole - mean_plain
            rest_first = b["bytes_on_disk"] - b["bytes"]["indexes"]
            rest_diff = rest_first - mean_plain
            comp["whole_tables_with_and_without_indexes"] = {
                "tables_of_the_set_indexed_minus_its_indexes_minus_not_indexed_bytes":
                    (m["bytes_on_disk"] - m["bytes"]["indexes"]) - p["bytes_on_disk"],
                "measurement_without_indexes": plain_runs,
                "bytes_per_row_whole_table_over_table_of_the_set_without_indexes": (mean_plain / rows_whole) / p["per_row"]["all"],
                "indexes_bytes": {"first_service": b["bytes"]["indexes"], "measurement_indexed_minus_not_indexed": idx_whole,
                                  "difference": b["bytes"]["indexes"] - idx_whole},
                "everything_but_the_indexes_bytes": {"first_service": rest_first, "measurement_table_without_indexes": mean_plain,
                                                     "difference": rest_diff,
                                                     "of_it_block_columns_scaled_from_the_set": scaled["block_columns"],
                                                     "not_attributed": rest_diff - scaled["block_columns"]},
                "share_of_the_whole_difference": {"block_columns_scaled_from_the_set": scaled["block_columns"] / actual,
                                                  "indexes": (b["bytes"]["indexes"] - idx_whole) / actual,
                                                  "not_attributed": (rest_diff - scaled["block_columns"]) / actual}}
        out["comparison"][kind] = comp
    with open(os.path.join(OUT, "table_sizes.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    for kind, comp in out["comparison"].items():
        print(f"== {kind}: bytes per row, first service | ingestion table of {args.set} | difference | difference scaled to {comp['rows_of_the_whole_dataset']:,} rows")
        for k in ("declared_columns", "block_columns", "indexes", "marks_and_primary_key", "other_files", "all"):
            print(f"   {k:<22} {comp['per_row_first_service'][k]:>9.4f} {comp['per_row_ingestion_table_of_the_set'][k]:>9.4f} {comp['difference_per_row'][k]:>9.4f} "
                  f"{comp['difference_scaled_to_the_whole_dataset_bytes'][k]:>16,.0f} bytes  {comp['difference_scaled_to_the_whole_dataset_bytes'][k] / G:>7.3f} GiB")
        for c, v in comp["block_columns_per_row"].items():
            print(f"   {c:<22} {v['first_service']:>9.4f} {('not in the part' if v['ingestion'] is None else format(v['ingestion'], '9.4f'))}")
        for c, v in comp["columns_per_row"].items():
            print(f"   column {c:<15} {v['first_service']:>9.4f} {(v['ingestion'] if v['ingestion'] is not None else float('nan')):>9.4f}")
        for c, v in comp["indexes_per_row"].items():
            print(f"   index {c:<16} {v['first_service']:>9.4f} {(v['ingestion'] if v['ingestion'] is not None else float('nan')):>9.4f}")
        if "whole_table_difference_bytes" in comp:
            w = comp["whole_table_difference_bytes"]
            print(f"   whole tables: first service {w['first_service']:,}, measurement (mean of {len(comp['whole_tables_of_the_measurement'])} runs) {w['measurement_mean_of_its_runs']:,.0f}, "
                  f"difference {w['difference']:,.0f} bytes ({w['difference'] / G:.3f} GiB); not accounted for by the scaled figures {comp['not_accounted_for_bytes']:,.0f} bytes "
                  f"({comp['not_accounted_for_bytes'] / G:.3f} GiB); bytes per row whole over set {comp['bytes_per_row_whole_table_over_table_of_the_set']:.5f}")
        if "whole_tables_with_and_without_indexes" in comp:
            w = comp["whole_tables_with_and_without_indexes"]
            i, r, sh = w["indexes_bytes"], w["everything_but_the_indexes_bytes"], w["share_of_the_whole_difference"]
            print(f"   whole tables with and without indexes: indexes {i['first_service']:,} against {i['measurement_indexed_minus_not_indexed']:,.0f}, "
                  f"difference {i['difference']:,.0f} bytes ({i['difference'] / G:.3f} GiB, {100 * sh['indexes']:.1f}%); the rest {r['first_service']:,} against "
                  f"{r['measurement_table_without_indexes']:,.0f}, difference {r['difference']:,.0f} bytes ({r['difference'] / G:.3f} GiB), of it block columns scaled "
                  f"from the set {r['of_it_block_columns_scaled_from_the_set']:,.0f} ({r['of_it_block_columns_scaled_from_the_set'] / G:.3f} GiB, "
                  f"{100 * sh['block_columns_scaled_from_the_set']:.1f}%), not attributed {r['not_attributed']:,.0f} ({r['not_attributed'] / G:.3f} GiB, "
                  f"{100 * sh['not_attributed']:.1f}%); set: indexed minus its indexes minus not indexed "
                  f"{w['tables_of_the_set_indexed_minus_its_indexes_minus_not_indexed_bytes']:,} bytes; whole over set without indexes "
                  f"{w['bytes_per_row_whole_table_over_table_of_the_set_without_indexes']:.5f}")
    print("wrote", os.path.join(OUT, "table_sizes.json"))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--cases", default="unstructured_noindex,structured_noindex,structured,unstructured")
    c = sub.add_parser("compare")
    for p in (b, c):
        p.add_argument("--set", default="native_first4")
    args = ap.parse_args()
    if args.set != "native" and args.set not in (it.ING.get("sets") or {}):
        raise SystemExit(f"this dataset has no set of files called {args.set}")
    {"build": cmd_build, "compare": cmd_compare}[args.cmd](args)


if __name__ == "__main__":
    main()
