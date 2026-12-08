#!/usr/bin/env python3
"""Check that every structured / unstructured query pair returns the same answer.

Both queries of a pair are run on the same replica with the benchmark settings. Results are compared
row by row, in the order returned (every query has a total ORDER BY, so order is part of the answer):
  - integers, strings, dates and timestamps must be identical;
  - floating-point values must agree within REL_TOL relative or ABS_TOL absolute;
  - arrays are compared element by element with the same rules.
Column names must match. A type difference that does not change values (LowCardinality(String) vs String)
is reported but accepted.

Writes raw/validation/<label>.json and the two result sets under raw/validation/<label>/.
Usage: validate_equivalence.py [--database bench] [--label full] [--replica <pod id>] [--queries q01,q05]
"""
import argparse
import glob
import hashlib
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_settings import BASE_SETTINGS, QUERY_SETTINGS  # noqa: E402
from chsql import Client, QueryError  # noqa: E402

from dataset import REPO, ROOT  # noqa: E402,F401  dataset folder and repository top, see dataset.py
REL_TOL, ABS_TOL = 1e-9, 1e-9
SETTINGS = QUERY_SETTINGS   # the same settings as the benchmark harness


def base_type(t):
    while t.startswith("LowCardinality(") or t.startswith("Nullable("):
        t = t[t.index("(") + 1:-1]
    return t


def is_float(t):
    t = base_type(t)
    return t.startswith("Float") or t.startswith("Decimal")


def cells_equal(a, b, t):
    t = base_type(t)
    if t.startswith("Array("):
        inner = t[6:-1]
        return isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and all(cells_equal(x, y, inner) for x, y in zip(a, b))
    if is_float(t):
        try:
            return math.isclose(float(a), float(b), rel_tol=REL_TOL, abs_tol=ABS_TOL)
        except (TypeError, ValueError):
            return a == b
    return a == b


def compare(s, u):
    out = {"rows_structured": len(s["data"]), "rows_unstructured": len(u["data"]), "problems": [], "type_notes": []}
    sn, un = [m["name"] for m in s["meta"]], [m["name"] for m in u["meta"]]
    if sn != un:
        out["problems"].append(f"column names differ: {sn} vs {un}")
        return out
    for ms, mu in zip(s["meta"], u["meta"]):
        if ms["type"] != mu["type"]:
            if base_type(ms["type"]) == base_type(mu["type"]):
                out["type_notes"].append(f"{ms['name']}: {ms['type']} vs {mu['type']} (same values)")
            else:
                out["problems"].append(f"column {ms['name']} type differs: {ms['type']} vs {mu['type']}")
    if len(s["data"]) != len(u["data"]):
        out["problems"].append(f"row counts differ: {len(s['data'])} vs {len(u['data'])}")
    mismatched, first = 0, None
    for i, (rs, ru) in enumerate(zip(s["data"], u["data"])):
        for j, m in enumerate(s["meta"]):
            if not cells_equal(rs[j], ru[j], m["type"]):
                mismatched += 1
                if first is None:
                    first = {"row": i, "column": m["name"], "structured": rs[j], "unstructured": ru[j]}
    if mismatched:
        out["problems"].append(f"{mismatched} cells differ; first: {json.dumps(first)[:400]}")
    out["float_columns"] = [m["name"] for m in s["meta"] if is_float(m["type"]) or "Float" in m["type"]]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--database", default="bench")
    ap.add_argument("--label", default="full")
    ap.add_argument("--replica")
    ap.add_argument("--queries")
    args = ap.parse_args()
    client = Client("BENCH")
    if args.replica:
        client = client.pin(args.replica)
    ids = sorted({os.path.basename(p)[:3] for p in glob.glob(os.path.join(ROOT, "queries", "q*_structured.sql"))})
    if args.queries:
        ids = [i for i in ids if i in args.queries.split(",")]
    outdir = os.path.join(ROOT, "raw", "validation", args.label)
    os.makedirs(outdir, exist_ok=True)
    report = {"label": args.label, "database": args.database, "replica": args.replica, "rel_tol": REL_TOL, "abs_tol": ABS_TOL,
              "run_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "settings": SETTINGS, "queries": {}}
    bad = 0
    for qid in ids:
        res = {}
        entry = {}
        for rep in ("structured", "unstructured"):
            sql = open(os.path.join(ROOT, "queries", f"{qid}_{rep}.sql")).read().strip().rstrip(";")
            sql = sql.replace("bench.logs_", f"{args.database}.logs_")
            try:
                out = client.query(sql + "\nFORMAT JSONCompact", settings=SETTINGS, timeout=2000)
                res[rep] = json.loads(out["text"])
                with open(os.path.join(outdir, f"{qid}_{rep}.json"), "w") as fh:
                    json.dump({"meta": res[rep]["meta"], "data": res[rep]["data"]}, fh)
                canon = json.dumps(res[rep]["data"], sort_keys=True, separators=(",", ":"))
                entry[rep] = {"rows": len(res[rep]["data"]), "elapsed_s": round(out["elapsed_s"], 3),
                              "sha256": hashlib.sha256(canon.encode()).hexdigest(),
                              "read_rows": out["summary"].get("read_rows"), "read_bytes": out["summary"].get("read_bytes")}
            except QueryError as exc:
                entry[rep] = {"error": str(exc)[:800]}
        if "structured" in res and "unstructured" in res:
            entry["comparison"] = compare(res["structured"], res["unstructured"])
            ok = not entry["comparison"]["problems"]
            entry["byte_identical"] = entry["structured"]["sha256"] == entry["unstructured"]["sha256"]
        else:
            ok = False
        entry["equivalent"] = ok
        bad += 0 if ok else 1
        report["queries"][qid] = entry
        detail = ""
        if not ok:
            detail = " | " + "; ".join(entry.get("comparison", {}).get("problems", [])
                                       or [str(entry.get(r, {}).get("error", ""))[:300] for r in ("structured", "unstructured") if "error" in entry.get(r, {})])
        rows = entry.get("structured", {}).get("rows")
        print(f"{qid}: {'EQUIVALENT' if ok else 'MISMATCH'} rows={rows} "
              f"identical_bytes={entry.get('byte_identical')} "
              f"s={entry.get('structured', {}).get('elapsed_s')}s u={entry.get('unstructured', {}).get('elapsed_s')}s{detail}", flush=True)
    with open(os.path.join(ROOT, "raw", "validation", args.label + ".json"), "w") as fh:
        json.dump(report, fh, indent=1)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
