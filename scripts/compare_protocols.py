#!/usr/bin/env python3
"""Compare two complete baseline sessions run under different "cold" protocols.

  raw/results/restart_only/   stop and start before every group; caches not touched (the first baseline session)
  raw/results/                stop and start, then every cache emptied explicitly on the measuring replicas

Prints a Markdown table per query and representation: cold (run 1), hot (fastest of runs 2 to 5) and second-replica
(run 6) server times of both sessions, and the state of the measuring replica's caches before run 1. Writes
raw/results/protocol_comparison.json.

The restart-only session recorded the disk-cache size three times too large (system.filesystem_cache lists a
segment once per disk definition, three share one cache directory); those values are divided by three here.

Usage: compare_protocols.py [--tag baseline] [--size 32] [--update]     (--update writes the tables into methodology.md)
"""
import argparse
import json
import math
import os

from dataset import REPO, ROOT  # noqa: E402,F401  dataset folder and repository top, see dataset.py


def load(folder, tag, size):
    runs, groups = {}, {}
    rp, gp = os.path.join(folder, "runs.jsonl"), os.path.join(folder, "groups.jsonl")
    if not (os.path.exists(rp) and os.path.exists(gp)):
        return runs, groups
    for line in open(rp):
        r = json.loads(line)
        if r["tag"] == tag and r["size_gib"] == size and r.get("restart") and r["status"] == "ok" and r.get("query_log") and not r.get("invalid"):
            stamp = r["query_id"].rsplit("-", 2)[-2]
            runs.setdefault((r["query"], r["representation"]), {}).setdefault(stamp, {})[r["run"]] = r
    for k in runs:                                   # latest attempt of each group
        runs[k] = runs[k][max(runs[k])]
    for line in open(gp):
        g = json.loads(line)
        if g["tag"] == tag and g["size_gib"] == size and g.get("restart"):
            groups[(g["query"], g["representation"])] = g
    return runs, groups


def times(rr):
    ms = lambda i: int(rr[i]["query_log"]["query_duration_ms"]) if i in rr else None
    hot = [ms(i) for i in range(2, 6) if i in rr]
    return {"cold": ms(1), "hot": min(hot) if hot else None, "second": ms(6)}


def work(rr, i=1):
    """What run i had to fetch: object-storage GET requests, mark files and primary-index files loaded."""
    pe = (rr[i]["query_log"].get("profile_events") or {}) if i in rr else {}
    return {"gets": int(pe.get("S3GetObject", 0)), "mark_files": int(pe.get("MarkCacheMisses", 0)),
            "primary_index_files": int(pe.get("LoadedPrimaryIndexFiles", 0))}


def geo(xs):
    xs = [x for x in xs if x]
    return math.exp(sum(math.log(x) for x in xs) / len(xs)) if xs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="baseline")
    ap.add_argument("--size", type=int, default=32)
    ap.add_argument("--update", action="store_true")
    args = ap.parse_args()
    lines = []
    say = lines.append
    a_runs, a_groups = load(os.path.join(ROOT, "raw", "results", "restart_only"), args.tag, args.size)
    b_runs, b_groups = load(os.path.join(ROOT, "raw", "results"), args.tag, args.size)
    keys = sorted(set(a_runs) & set(b_runs))
    out = {"tag": args.tag, "size_gib": args.size, "groups": []}
    say("Server-side milliseconds. Ratio = (restart + caches emptied) / (restart only).")
    say("")
    say("| Query | Table | Cold, restart only | Cold, restart + caches emptied | Ratio | Hot, restart only | Hot, emptied | Ratio | "
        "Second replica, restart only | Second replica, emptied | Ratio | Disk cache before run 1, restart only | emptied | "
        "Measuring replica, restart only | emptied | GET requests to object storage in run 1, restart only | emptied | "
        "Mark files loaded in run 1, restart only | emptied |")
    say("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    ratios = {"cold": [], "hot": [], "second": []}
    for k in keys:
        ta, tb = times(a_runs[k]), times(b_runs[k])
        fa = int(a_groups[k]["cache_state_before_run1"].get("fs_cache_bytes") or 0) // 3 if k in a_groups else None   # recorded 3x, see docstring
        fb = int(b_groups[k]["cache_state_before_run1"].get("fs_cache_bytes") or 0) if k in b_groups else None
        r = {m: (tb[m] / ta[m] if ta[m] and tb[m] else None) for m in ta}
        for m in ratios:
            if r[m]:
                ratios[m].append(r[m])
        out["groups"].append({"query": k[0], "representation": k[1], "restart_only_ms": ta, "restart_and_clear_ms": tb, "ratio": r,
                              "fs_cache_bytes_before_run1": {"restart_only": fa, "restart_and_clear": fb}})
        f = lambda x: "" if x is None else f"{x:,}"
        mib = lambda x: "" if x is None else f"{x / 2**20:,.1f} MiB"
        rr = lambda x: "" if x is None else f"{x:.2f}"
        say(f"| Q{int(k[0][1:])} | {k[1]} | {f(ta['cold'])} | {f(tb['cold'])} | {rr(r['cold'])} | {f(ta['hot'])} | {f(tb['hot'])} | {rr(r['hot'])} | "
            f"{f(ta['second'])} | {f(tb['second'])} | {rr(r['second'])} | {mib(fa)} | {mib(fb)} | "
            f"`{a_groups[k].get('primary_replica', '')}` | `{b_groups[k].get('primary_replica', '')}` | "
            f"{work(a_runs[k])['gets']} | {work(b_runs[k])['gets']} | {work(a_runs[k])['mark_files']} | {work(b_runs[k])['mark_files']} |")
        out["groups"][-1]["run1_work"] = {"restart_only": work(a_runs[k]), "restart_and_clear": work(b_runs[k])}
        out["groups"][-1]["primary_replica"] = {"restart_only": a_groups[k].get("primary_replica"), "restart_and_clear": b_groups[k].get("primary_replica")}
    out["geo_mean_ratio_clear_over_restart_only"] = {m: geo(v) for m, v in ratios.items()}
    out["n"] = len(keys)
    say("")
    say(f"Geometric mean of (restart + caches emptied) / (restart only) over {len(keys)} groups: "
        + ", ".join(f"{m} {geo(v):.3f}" for m, v in ratios.items() if v) + ".")
    # the same work in both sessions? requests and files fetched by the first runs, and by the repeats
    def totals(runs):
        t = {"first_gets": 0, "first_marks": 0, "first_pk": 0, "hot_gets": 0, "hot_marks": 0}
        for rr in runs.values():
            for i in (1, 6):
                w = work(rr, i)
                t["first_gets"] += w["gets"]; t["first_marks"] += w["mark_files"]; t["first_pk"] += w["primary_index_files"]
            for i in range(2, 6):
                w = work(rr, i)
                t["hot_gets"] += w["gets"]; t["hot_marks"] += w["mark_files"]
        return t
    ta_, tb_ = totals({k: a_runs[k] for k in keys}), totals({k: b_runs[k] for k in keys})
    out["work_totals"] = {"restart_only": ta_, "restart_and_clear": tb_}
    say(f"Over the {2 * len(keys)} first runs of a replica (run 1 and run 6 of each group): {ta_['first_gets']:,} GET requests to object storage, "
        f"{ta_['first_marks']} mark files and {ta_['first_pk']} primary-index files loaded with restart only; "
        f"{tb_['first_gets']:,}, {tb_['first_marks']} and {tb_['first_pk']} with the caches emptied. "
        f"Over the {4 * len(keys)} repeats (runs 2 to 5): {ta_['hot_gets']} GET requests and {ta_['hot_marks']} mark files with restart only, "
        f"{tb_['hot_gets']} and {tb_['hot_marks']} with the caches emptied.")
    say("")
    say("Multipliers (unstructured time / structured time) each session gives on its own:")
    say("")
    say("| Query | Cold, restart only | Cold, emptied | Hot, restart only | Hot, emptied | Second replica, restart only | Second replica, emptied |")
    say("|---|---|---|---|---|---|---|")
    for q in sorted({k[0] for k in keys}):
        cells = []
        for m in ("cold", "hot", "second"):
            for runs in (a_runs, b_runs):
                u, st = runs.get((q, "unstructured")), runs.get((q, "structured"))
                cells.append(f"{times(u)[m] / max(times(st)[m], 1):.2f}" if u and st and times(u)[m] and times(st)[m] else "")
        say(f"| Q{int(q[1:])} | " + " | ".join(cells) + " |")
    # the multipliers each session gives on its own
    for name, runs in (("restart only", a_runs), ("restart + caches emptied", b_runs)):
        line = []
        for m in ("cold", "hot", "second"):
            mult = []
            for q in sorted({k[0] for k in runs}):
                u, s = runs.get((q, "unstructured")), runs.get((q, "structured"))
                if u and s and times(u)[m] and times(s)[m]:
                    mult.append(times(u)[m] / max(times(s)[m], 1))
            if mult:
                line.append(f"{m} {geo(mult):.2f}x (n={len(mult)})")
                out.setdefault("geo_mean_multiplier", {}).setdefault(name, {})[m] = {"value": geo(mult), "n": len(mult)}
        say("")
        say(f"Geometric mean multiplier, {name}: " + ", ".join(line) + ".")
    with open(os.path.join(ROOT, "raw", "results", "protocol_comparison.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    text = "\n".join(lines)
    print(text)
    if args.update:
        path = os.path.join(ROOT, "methodology.md")
        doc = open(path).read()
        begin, end = "<!-- protocol-comparison:begin -->", "<!-- protocol-comparison:end -->"
        i, j = doc.index(begin) + len(begin), doc.index(end)
        open(path, "w").write(doc[:i] + "\n\n" + text + "\n\n" + doc[j:])
        print("\nmethodology.md updated")


if __name__ == "__main__":
    main()
