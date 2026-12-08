#!/usr/bin/env python3
"""Record, for every benchmark query, which indexes ClickHouse uses and how much they prune.

Runs `EXPLAIN indexes = 1` (text, kept verbatim) and `EXPLAIN json = 1, indexes = 1` (parsed) for both
representations of each query and writes
  raw/explain/<query>_<representation>.txt   the plan as printed by the server
  raw/explain/index_usage.json               per query: every index step with parts and granules before / after

Usage: explain.py [--replica <pod id>]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_settings import BASE_SETTINGS, QUERY_SETTINGS  # noqa: E402
from chsql import Client, QueryError, cluster_probe  # noqa: E402

from dataset import MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py
OUT = os.path.join(ROOT, "raw", "explain")
SETTINGS = {k: v for k, v in QUERY_SETTINGS.items() if k != "max_execution_time"}   # as the benchmark harness


def walk(node, found):
    if isinstance(node, dict):
        if "Indexes" in node and isinstance(node["Indexes"], list):
            found.append({"node": node.get("Node Type"), "description": node.get("Description"),
                          "read_type": node.get("Read Type"), "parts": node.get("Parts"), "granules": node.get("Granules"),
                          "indexes": node["Indexes"]})
        for v in node.values():
            walk(v, found)
    elif isinstance(node, list):
        for v in node:
            walk(v, found)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--replica")
    args = ap.parse_args()
    base = Client("BENCH")
    replica = args.replica or sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))[0]
    client = base.pin(replica)
    cat = json.load(open(os.path.join(ROOT, "queries", "catalog.json")))
    os.makedirs(OUT, exist_ok=True)
    usage = {"replica": replica, "queries": {}}
    for q in cat["queries"]:
        usage["queries"][q["id"]] = {}
        for rep, rel in q["sql"].items():
            sql = open(os.path.join(ROOT, rel)).read().strip().rstrip(";")
            entry = {}
            try:
                text = client.query("EXPLAIN indexes = 1\n" + sql, settings=SETTINGS)["text"]
                with open(os.path.join(OUT, f"{q['id']}_{rep}.txt"), "w") as fh:
                    fh.write(text)
                raw = client.query("EXPLAIN json = 1, indexes = 1\n" + sql + "\nFORMAT TSVRaw", settings=SETTINGS)["text"]
                found = []
                walk(json.loads(raw), found)
                steps = []
                for f in found:
                    for ix in f["indexes"]:
                        steps.append({"type": ix.get("Type"), "name": ix.get("Name"), "keys": ix.get("Keys"),
                                      "condition": ix.get("Condition"), "description": ix.get("Description"),
                                      "parts_selected": ix.get("Selected Parts"), "parts_initial": ix.get("Initial Parts"),
                                      "granules_selected": ix.get("Selected Granules"), "granules_initial": ix.get("Initial Granules")})
                entry["index_steps"] = steps
                last = steps[-1] if steps else {}
                first = steps[0] if steps else {}
                entry["granules_total"] = first.get("granules_initial")
                entry["granules_read"] = last.get("granules_selected")
            except QueryError as exc:
                entry["error"] = str(exc)[:500]
            usage["queries"][q["id"]][rep] = entry
            desc = "; ".join(f"{s['type']}{'(' + s['name'] + ')' if s.get('name') else ''} {s['granules_selected']}/{s['granules_initial']}"
                             for s in entry.get("index_steps", []))
            print(f"{q['id']} {rep:<13} {desc or entry.get('error', 'no index steps')}")
    with open(os.path.join(OUT, "index_usage.json"), "w") as fh:
        json.dump(usage, fh, indent=1)


if __name__ == "__main__":
    main()
