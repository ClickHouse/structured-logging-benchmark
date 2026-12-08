#!/usr/bin/env python3
"""Build the report from the raw result files: the page (index.html) and the findings of each benchmark
(runs/<dataset>/README.md). No network access, no credentials.

The page is one self-contained file. It shows results: tables and charts, which the browser draws from the data
block this script embeds in report/template.html. What the results mean is not on the page. It is written as
Markdown, in the README of each dataset folder, from the same data block (scripts/findings.py), and the page
links to it.

Inputs of a dataset, relative to its folder runs/<dataset>/ (all optional except the catalog; a missing input
leaves its section saying so):
  queries/catalog.json, queries/*.sql      the ten query pairs
  raw/results/runs.jsonl, groups.jsonl, sessions.jsonl, resizes.jsonl
  raw/config/<tag>_<size>g.json            what every replica reported about itself, one file per measured session
                                           (other snapshots in that folder are not part of the page)
  raw/compression/compression.json         storage footprint
  raw/explain/index_usage.json             index use per query
  raw/ingest/summary.json                  ingestion cost (written by scripts/ingest_test.py from raw/ingest/ingest.jsonl)
  versions/v1/raw/ingest/summary.json      the ingestion figures of version 1, shown next to the current ones
  raw/publish/*/layout.json                how the input files of the ingestion measurement are divided into blocks
  version.json                             which version of the benchmark this is and what changed since the last
  raw/validation/full.json                 query-pair equivalence on the full tables
  raw/load/03_*.txt, 04_*.txt, 05_*.txt    content hashes of the structured table, of the lines parsed back and of
                                           the snapshot: the two tables hold the same records
  raw/load/example_rows.json               the line layout and example records
  raw/pricing/pricing_*.json               published list prices
  raw/experiments/*                        design experiments
  report/run.json                          facts of the run that are in no result file: label of the dataset, region,
                                           pricing region, what is left out and why, sentences that interpret the results
  report/findings.md                       the text of the dataset's README, with {{placeholders}} for every sentence
                                           and table that is computed (scripts/findings.py lists them)
  report/template.html (top of the repository)   page template, the same for every dataset

Datasets (scripts/dataset.py). A dataset is a folder under runs/; BENCH_DATASET chooses one (default: small). A
dataset's data is built from its own files only.
  build_report.py                          writes index.html at the top of the repository and the README of every
                                           dataset in it. The page carries the default dataset and every other dataset
                                           whose baseline is complete, one tab per dataset at the top; with no such
                                           dataset it is the page of the default dataset alone.
  BENCH_DATASET=large build_report.py      writes runs/large/index.html, the page of that dataset alone, and its README.
  --single                                 the default dataset alone, whatever other datasets hold.
  --context repro                          the page of a reproduction run (reproduce/run.py): one server, no restart,
                                           no sweep and no ingestion; no README is written.

Definitions used everywhere (also printed in the report):
  cold    server-side duration of the first execution on a replica after a service restart (run 1)
  hot     fastest server-side duration among executions 2 to 5 on the same replica
  second  first execution on a second replica (run 6): a second post-restart sample
  multiplier (baseline) = unstructured time / structured time    (> 1: structured is faster)
  ratio (resource sweep) = structured time at the reduced size / unstructured time at the baseline size
                           (<= 1.10 on the geometric mean: "equivalent or better")

On a service that reads table data through the page cache and regional cache servers (dataset.json, protocol.read_path
= distributed_cache; scripts/bench.py describes it) there is a fourth figure:
  regional  run 2, the first execution on the service's own read path on a replica whose page cache holds nothing
            of the query ("first run through the regional cache"); cold there is run 1 read from object storage

Threads. The number of threads a run got is in its query log row (ConcurrencyControlSlotsAcquired plus one). The
page reports it, per run, when the dataset has a run that got fewer threads than its replica has vCPU and fewer than
another run of the same query on the same table that read no more rows (thread_limit_block). A control session
(--control-tag, default thread_control) repeats some queries with a setting sent with every run; the page then shows
the controlled queries in both sessions and the aggregates with the control's values in place of the baseline's.

Usage: build_report.py [--out index.html] [--baseline-tag baseline] [--baseline-size 32] [--sweep-tag sweep]
                       [--control-tag thread_control] [--single]
"""
import argparse
import glob
import html
import json
import math
import os
import re
import subprocess
import sys
import time

from dataset import DATASET, DEFAULT_DATASET, REPO, REPO_URL, ROOT, setting  # noqa: E402,F401  dataset folder and repository top, see dataset.py
import findings
RAW = os.path.join(ROOT, "raw")
THRESHOLD = 1.10
# How the dataset's service reads table data (dataset.json, protocol.read_path; scripts/bench.py). It decides what a
# cold run is and which counters say where the bytes of a run came from. The default is the default dataset's service.
READ_PATH = setting("protocol.read_path", "local_disk_cache")
DISTRIBUTED = READ_PATH == "distributed_cache"


def jl(path):
    if not os.path.exists(path):
        return []
    with open(path) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def jf(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path) as fh:
        return json.load(fh)


def geo(values):
    # math.fsum is exactly rounded, so the result does not depend on the Python version (the built-in sum
    # of floats changed its algorithm in Python 3.12)
    values = [v for v in values if v is not None and v > 0]
    return math.exp(math.fsum(math.log(v) for v in values) / len(values)) if values else None


# ---------------------------------------------------------------------------------------------------------
# runs
# ---------------------------------------------------------------------------------------------------------
# CPU slots a query acquired beyond the one it always has (system.query_log, ProfileEvents). A query that asks for
# no further thread has no such event in its row.
THREAD_EVENT = "ConcurrencyControlSlotsAcquired"


def compact_run(r):
    ql = r.get("query_log") or {}
    pe = ql.get("profile_events") or {}
    g = lambda k: int(pe.get(k, 0) or 0)
    out = {
        "run": r["run"], "role": "second" if r.get("role") == "second_replica_first_run" else "primary",
        "replica": r.get("served_by") or r.get("pinned_replica"), "status": r.get("status"),
        "qid": r.get("query_id"), "hash": (r.get("result_sha256") or "")[:12],
        "client_ms": round(1000 * r["client_elapsed_s"]) if r.get("client_elapsed_s") is not None else None,
    }
    if r.get("invalid"):
        out["status"] = "invalid"
        out["note"] = r["invalid"]
    if r.get("error"):
        out["note"] = r["error"][:300]
    if r.get("query_log_missing"):
        out["note"] = (out.get("note", "") + " query_log row not found").strip()
    if ql:
        out.update({
            "ms": int(ql["query_duration_ms"]), "rows": int(ql["read_rows"]), "bytes": int(ql["read_bytes"]),
            "mem": int(ql["memory_usage"]), "threads": int(ql.get("peak_threads_usage") or 0),
            "result_rows": int(ql.get("result_rows") or 0),
            "cbytes": g("ReadCompressedBytes"), "ubytes": g("CompressedReadBufferBytes"),
            "marks": g("SelectedMarks"), "parts": g("SelectedParts"), "ranges": g("SelectedRanges"),
            "cpu_ms": round(g("OSCPUVirtualTimeMicroseconds") / 1000),
            "s3": g("CachedReadBufferReadFromSourceBytes"), "cache": g("CachedReadBufferReadFromCacheBytes"),
            "s3_requests": g("S3GetObject") + g("DiskS3GetObject"),
            "qcc_hits": g("QueryConditionCacheHits"), "qcc_misses": g("QueryConditionCacheMisses"),
            "pr": g("ParallelReplicasUsedCount"),
        })
        # Threads the server gave the query's pipeline: the CPU slots it acquired, plus the one every query has
        # without asking. Kept aside here; thread_limit_block decides whether the page reports them.
        if r.get("status") == "ok" and (THREAD_EVENT in pe or "ConcurrencyControlSlotsGranted" in pe):
            out["_qthreads"] = g(THREAD_EVENT) + 1
        if (r.get("state_before") or {}).get("page_cache_bytes") is not None:
            out["_pc_before"] = int(float(r["state_before"]["page_cache_bytes"]))     # what the replica's page cache held before the run
        if DISTRIBUTED:
            # Where the bytes of the run came from on this read path, from the same query_log row. "s3" keeps its
            # meaning, bytes read from object storage by the replica: here only a cold run does that. pc: read
            # through the page cache, found there or not; cs: received from the cache servers; cs_had and cs_s3:
            # what the cache servers held of it and what they fetched from object storage at that moment.
            out.update({"s3": g("ReadBufferFromS3Bytes"), "s3_requests": g("S3GetObject"),
                        "pc": g("PageCacheReadBytes"), "pc_hits": g("PageCacheHits"), "pc_misses": g("PageCacheMisses"),
                        "cs": g("DistrCacheReceivedDataPacketsBytes"), "cs_had": g("DistrCacheServerCachedReadBufferCacheReadBytes"),
                        "cs_s3": g("DistrCacheServerCachedReadBufferObjectStorageReadBytes")})
            # what the harness concluded about the run: first run on the default path, and whether the path was the intended one
            if r.get("first_run_on_default_path"):
                out["first_default"] = True
            if r.get("read_path_failed"):
                out["rp_failed"] = r["read_path_failed"]
            if r.get("read_path_note"):
                out["rp_note"] = r["read_path_note"]
        if not r.get("served_by_expected_replica", True):
            out["status"] = "invalid"
            out["note"] = "served by a different replica than the one requested"
    return out


def load_groups():
    """{(tag, size, query, representation): group}; restart-per-group records only; the latest attempt wins."""
    groups = {}
    attempts = {}
    for r in jl(os.path.join(RAW, "results", "runs.jsonl")):
        if not (r.get("restart") or r.get("cold_method")):    # restart-per-group runs, or a reproduction run
            continue
        key = (r["tag"], int(r["size_gib"]), r["query"], r["representation"])
        stamp = r["query_id"].rsplit("-", 2)[-2]          # ...-<stamp>-r<n>
        attempts.setdefault(key, {}).setdefault(stamp, []).append(r)
    for key, by_stamp in attempts.items():
        stamp = max(by_stamp)
        runs = sorted((compact_run(r) for r in by_stamp[stamp]), key=lambda x: x["run"])
        first = by_stamp[stamp][0]
        g = {"runs": runs, "attempts": len(by_stamp), "replica_versions": first.get("replica_versions"),
             "counts_check": first.get("counts_check")}
        primary = [x for x in runs if x["role"] == "primary"]
        ok = lambda x: x["status"] == "ok" and x.get("ms") is not None
        run1 = next((x for x in primary if x["run"] == 1), None)
        g["cold"] = run1 if run1 and ok(run1) else None
        g["cold_status"] = run1["status"] if run1 else "missing"
        later = [x for x in primary if x["run"] > 1 and ok(x)]
        g["hot"] = min(later, key=lambda x: x["ms"]) if later else None
        g["hot_status"] = "ok" if later else ("missing" if len(primary) < 2 else next((x["status"] for x in primary if x["run"] > 1), "missing"))
        sec = next((x for x in runs if x["role"] == "second"), None)
        g["second"] = sec if sec and ok(sec) else None
        g["second_status"] = sec["status"] if sec else "missing"
        if DISTRIBUTED:
            # Run 2: the first run on the service's own read path on a replica whose page cache holds nothing of the
            # query, because run 1 reads from object storage and fills no cache. It counts only when the harness
            # found the path of the run to be the intended one.
            run2 = next((x for x in primary if x["run"] == 2), None)
            good = bool(run2 and ok(run2) and run2.get("first_default") and not run2.get("rp_failed"))
            g["regional"] = run2 if good else None
            g["regional_status"] = "ok" if good else "missing" if not run2 else run2["status"] if not ok(run2) else "invalid"
        hashes = {x["hash"] for x in runs if x["status"] == "ok"}
        g["result_hash"] = sorted(hashes)[0] if len(hashes) == 1 else None
        g["results_differ"] = len(hashes) > 1
        groups[key] = g
    return groups


def restart_info():
    out = {}
    for g in jl(os.path.join(RAW, "results", "groups.jsonl")):
        if not (g.get("restart") or g.get("cold_method")):
            continue
        key = (g["tag"], int(g["size_gib"]), g["query"], g["representation"])
        ri = g.get("restart_info") or {}
        out[key] = {"stop_s": ri.get("stop_s"), "start_s": ri.get("start_to_api_running_s"), "ready_s": ri.get("api_running_to_ready_s"),
                    "primary": g.get("primary_replica"), "secondary": g.get("secondary_replica"),
                    "before": g.get("cache_state_before_run1"), "after": g.get("cache_state_after_primary_runs")}
        if g.get("clear_caches"):
            # the final protocol: every cache emptied explicitly on the measuring replicas after the restart
            cleared = g.get("caches_cleared") or {}
            out[key]["after_restart"] = g.get("cache_state_after_restart")
            out[key]["cleared"] = {"replicas": sorted(cleared), "accepted": min([sum(1 for c in v if c.get("ok")) for v in cleared.values()] or [0]),
                                   "statements": max([len(v) for v in cleared.values()] or [0])}
        if DISTRIBUTED:
            # the second replica's caches before its run, and whether run 1 was proven to have read from object storage alone
            out[key]["second_before"] = g.get("cache_state_second_replica_before_its_run")
            out[key]["cold_proven"] = g.get("cold_run_proven")
    return out


MODES = ("cold", "regional", "hot", "second") if DISTRIBUTED else ("cold", "hot", "second")


def baseline_block(groups, queries, tag, size):
    rows, mult = [], {m: {} for m in MODES}
    for q in queries:
        s = groups.get((tag, size, q["id"], "structured"))
        u = groups.get((tag, size, q["id"], "unstructured"))
        row = {"id": q["id"], "structured": s, "unstructured": u, "mult": {}}
        for m in MODES:
            a, b = (u or {}).get(m), (s or {}).get(m)
            row["mult"][m] = (a["ms"] / max(b["ms"], 1)) if a and b else None
            mult[m][q["id"]] = row["mult"][m]
        row["same_result"] = bool(s and u and s.get("result_hash") and s["result_hash"] == u.get("result_hash"))
        rows.append(row)
    agg = {}
    for m in MODES:
        vals = [v for v in mult[m].values() if v]
        st = [r["structured"][m]["ms"] for r in rows if r["structured"] and r["structured"].get(m) and r["unstructured"] and r["unstructured"].get(m)]
        ut = [r["unstructured"][m]["ms"] for r in rows if r["structured"] and r["structured"].get(m) and r["unstructured"] and r["unstructured"].get(m)]
        agg[m] = {"n": len(vals), "geo_mean": geo(vals), "min": min(vals) if vals else None, "max": max(vals) if vals else None,
                  "median": sorted(vals)[len(vals) // 2] if len(vals) % 2 else (sum(sorted(vals)[len(vals) // 2 - 1:len(vals) // 2 + 1]) / 2 if vals else None),
                  "sum_structured_ms": sum(st), "sum_unstructured_ms": sum(ut),
                  "structured_faster": sum(1 for v in vals if v > 1), "unstructured_faster": sum(1 for v in vals if v < 1)}
    return {"tag": tag, "size_gib": size, "rows": rows, "aggregate": agg}


def thread_limit_block(groups, sessions, cpu_by_size):
    """Runs that got fewer threads than they could have used, and the values that are marked for it.

    The threads of a run are the CPU slots its query acquired plus one (THREAD_EVENT). A query takes as many as its
    replica has vCPU unless it reads too little to use them, so a low number alone says nothing: a small query runs
    on one thread on any replica. A run counts here when it got fewer threads than its replica has vCPU AND fewer
    than another run of the same query on the same table that read no more rows than it did, in any session. That
    second run shows that the query can use more threads for this much work, so something other than the query
    held the first one back.

    A value taken from one run (cold, the first run through the regional cache, the second replica) is marked when
    that run is such a run. A hot value is the fastest of runs 2 to 5 and is marked when ANY of runs 2 to 5 of its
    group is such a run, whichever run gave the value: the fastest run can be one that got all its threads only
    because the others were held back.

    When the dataset has such a run: every run gets its number of threads ("qthreads") and what the page cache of
    its replica held before it ("pc_before", where recorded); such a run is marked ("capped", with the vCPU of its
    replica); every group gets the vCPU of its replicas and the list of such runs among its runs 2 to 5
    ("capped_runs"); and the block for the page is returned. When the dataset has none, nothing is added and the
    page says nothing about threads."""
    whole = lambda v: int(v) if float(v).is_integer() else v
    cpu = {}
    for s in sessions:
        for r in s["replicas"]:
            if r.get("cpu"):
                cpu[(s["tag"], int(s["size_gib"]), r["replica"])] = cpu[(s["tag"], int(s["size_gib"]))] = float(r["cpu"])
    vcpu_of_run = lambda key, x: cpu.get((key[0], key[1], x["replica"]), cpu.get((key[0], key[1]), cpu_by_size.get(key[1])))
    counted = lambda x: x.get("_qthreads") is not None and x.get("rows") is not None
    by_query = {}
    for key, g in groups.items():
        for x in g["runs"]:
            if counted(x):
                by_query.setdefault((key[2], key[3]), []).append((x["rows"], x["_qthreads"]))
    capped = []
    for key, g in sorted(groups.items()):
        for x in g["runs"]:
            v = vcpu_of_run(key, x)
            if not counted(x) or not v:
                continue
            most = max(n for rows, n in by_query[(key[2], key[3])] if rows <= x["rows"])
            if x["_qthreads"] < min(v, most):
                x["_capped"] = whole(v)
                capped.append({"tag": key[0], "size_gib": key[1], "query": key[2], "representation": key[3], "run": x["run"],
                               "threads": x["_qthreads"], "vcpu": x["_capped"], "threads_of_a_run_with_no_more_rows": most})
    hot_marked = []
    for key, g in sorted(groups.items()):
        for x in g["runs"]:
            n, v, pc = x.pop("_qthreads", None), x.pop("_capped", None), x.pop("_pc_before", None)
            if capped and n is not None:
                x["qthreads"] = n
            if capped and pc is not None:
                x["pc_before"] = pc
            if v is not None:
                x["capped"], x["vcpu"] = True, v
        if not capped:
            continue
        v = cpu.get((key[0], key[1]), cpu_by_size.get(key[1]))
        if v:
            g["vcpu"] = whole(v)
        low = [{"run": x["run"], "threads": x["qthreads"]} for x in g["runs"] if x.get("capped") and x["role"] == "primary" and 2 <= x["run"] <= 5]
        if low:
            g["capped_runs"] = low
            hot = g.get("hot") or {}
            hot_marked.append({"tag": key[0], "size_gib": key[1], "query": key[2], "representation": key[3], "vcpu": g.get("vcpu"),
                               "runs": low, "hot_run": hot.get("run"), "hot_threads": hot.get("qthreads")})
    return {"event": THREAD_EVENT, "capped_runs": capped, "hot_marked": hot_marked} if capped else None


def control_block(groups, queries, base_tag, base_size, control_tag, sweep):
    """A control session: some queries measured again at the baseline size with the baseline's protocol and one or
    more settings sent with every run (the session has its own tag). Per controlled query the hot and the cold value
    of each table in the baseline and in the control, with the run that gave it, its threads and whether the value is
    marked for fewer threads; the hot geometric mean of all queries as measured and with the control's values in
    place of the baseline's for the controlled queries; and the hot ratio of every size of the resource sweep with
    the control's unstructured hot time as the reference of the controlled queries. None when no run has the
    control's tag."""
    sizes = sorted({k[1] for k in groups if k[0] == control_tag})
    if not sizes:
        return None
    size = base_size if base_size in sizes else sizes[-1]
    ids = [q["id"] for q in queries]

    def cell(g, m):
        x = (g or {}).get(m)
        if not x:
            return None
        out = {"ms": x["ms"], "run": x["run"]}
        if x.get("qthreads") is not None:
            out["qthreads"] = x["qthreads"]
        if x.get("first_default"):
            out["first_default"] = True
        # the runs that make the value a marked one: for a hot value any of runs 2 to 5, otherwise the run itself
        low = g.get("capped_runs") if m == "hot" else ([{"run": x["run"], "threads": x["qthreads"]}] if x.get("capped") else None)
        if low:
            out["fewer_threads"], out["vcpu"] = low, g.get("vcpu")
        return out

    rows = []
    for q in ids:
        c = {rep: groups.get((control_tag, size, q, rep)) for rep in ("unstructured", "structured")}
        if not any(c.values()):
            continue
        b = {rep: groups.get((base_tag, base_size, q, rep)) for rep in ("unstructured", "structured")}
        row = {"id": q}
        for m in ("hot", "cold"):
            row[m] = {}
            for name, src in (("baseline", b), ("control", c)):
                u, st = cell(src["unstructured"], m), cell(src["structured"], m)
                row[m][name] = {"unstructured": u, "structured": st, "mult": (u["ms"] / max(st["ms"], 1)) if u and st else None}
        rows.append(row)
    by_id = {r["id"]: r for r in rows}

    # hot geometric mean of the multipliers over all queries: as measured in the baseline, and with the control's
    # multiplier (both tables from the control) for every query the control measured on both tables
    measured, substituted, used = [], [], []
    for q in ids:
        u, st = (groups.get((base_tag, base_size, q, "unstructured")) or {}).get("hot"), (groups.get((base_tag, base_size, q, "structured")) or {}).get("hot")
        m0 = (u["ms"] / max(st["ms"], 1)) if u and st else None
        mc = by_id[q]["hot"]["control"]["mult"] if q in by_id else None
        if m0 is not None:
            measured.append(m0)
        if mc is not None or m0 is not None:
            substituted.append(mc if mc is not None else m0)
        if mc is not None:
            used.append(q)
    hot = {"n": len(measured), "measured": geo(measured), "n_substituted": len(substituted), "substituted": geo(substituted), "queries": used}

    # resource sweep: structured time at each size as measured, divided by the control's unstructured hot time for
    # the queries the control measured and by the baseline's for the others
    ref = {q: by_id[q]["hot"]["control"]["unstructured"]["ms"] for q in by_id if by_id[q]["hot"]["control"]["unstructured"]}
    points = []
    for p in sweep["points"]:
        ratios = []
        for q in ids:
            c = p["per_query"][q]["hot"]
            base_ms = ref.get(q, c["base_ms"])
            if c["ms"] is not None and base_ms is not None:
                ratios.append(max(c["ms"], 1) / max(base_ms, 1))
        points.append({"tag": p["tag"], "size_gib": p["size_gib"], "n": len(ratios), "geo_mean": geo(ratios),
                       "meets": (geo(ratios) <= THRESHOLD) if len(ratios) == len(ids) else None})

    # the settings sent with every run of the control (run 1 has the cold-run settings in addition)
    sent = [r.get("extra_settings") or {} for r in jl(os.path.join(RAW, "results", "runs.jsonl"))
            if r.get("tag") == control_tag and int(r.get("size_gib") or 0) == size and (r.get("restart") or r.get("cold_method"))]
    every = {k: v for k, v in (sent[0] if sent else {}).items() if all(k in e and e[k] == v for e in sent)}
    return {"tag": control_tag, "size_gib": size, "settings": every, "rows": rows, "hot": hot,
            "reference_queries": sorted(ref), "sweep": points}


def sweep_block(groups, queries, base_tag, base_size, sweep_tag, vcpu_of):
    sizes = sorted({k[1] for k in groups if k[0] == sweep_tag and k[3] == "structured"}, reverse=True)
    points = []
    all_sizes = [(base_tag, base_size)] + [(sweep_tag, s) for s in sizes if s != base_size or sweep_tag != base_tag]
    for tag, size in all_sizes:
        per = {}
        for q in queries:
            s = groups.get((tag, size, q["id"], "structured"))
            u = groups.get((base_tag, base_size, q["id"], "unstructured"))
            s0 = groups.get((base_tag, base_size, q["id"], "structured"))
            cell = {"status": {m: (s or {}).get(m + "_status", "missing") for m in MODES}}
            for m in ("cold", "hot"):
                a, b, c = (s or {}).get(m), (u or {}).get(m), (s0 or {}).get(m)
                cell[m] = {"ms": a["ms"] if a else None, "base_ms": b["ms"] if b else None,
                           "ratio": (max(a["ms"], 1) / max(b["ms"], 1)) if a and b else None,
                           "vs_structured_base": (max(a["ms"], 1) / max(c["ms"], 1)) if a and c else None,
                           "mem": a.get("mem") if a else None}
            cell["same_result"] = bool(s and u and s.get("result_hash") and s["result_hash"] == u.get("result_hash"))
            per[q["id"]] = cell
        point = {"tag": tag, "size_gib": size, "vcpu": vcpu_of(size), "per_query": per, "aggregate": {}}
        for m in ("cold", "hot"):
            ratios = [c[m]["ratio"] for c in per.values() if c[m]["ratio"]]
            point["aggregate"][m] = {"n": len(ratios), "geo_mean": geo(ratios),
                                     "meets": (geo(ratios) <= THRESHOLD) if len(ratios) == len(queries) else None,
                                     "regressions": sorted(q for q, c in per.items() if c[m]["ratio"] and c[m]["ratio"] > 1.0),
                                     "above_threshold": sorted(q for q, c in per.items() if c[m]["ratio"] and c[m]["ratio"] > THRESHOLD),
                                     "geo_mean_vs_structured_base": geo([c[m]["vs_structured_base"] for c in per.values() if c[m]["vs_structured_base"]])}
        points.append(point)
    return {"threshold": THRESHOLD, "baseline": {"tag": base_tag, "size_gib": base_size, "vcpu": vcpu_of(base_size)}, "points": points}


# ---------------------------------------------------------------------------------------------------------
# small Markdown renderer (headings, paragraphs, lists, pipe tables, fenced code, inline code / bold / links)
# ---------------------------------------------------------------------------------------------------------
def md_inline(text):
    parts = re.split(r"(`[^`]*`)", text)
    out = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) >= 2:
            out.append("<code>" + html.escape(p[1:-1]) + "</code>")
            continue
        p = html.escape(p, quote=False)
        p = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', p)
        p = re.sub(r"(?<![\"=>])(https?://[^\s<)]+[^\s<).,;:])", r'<a href="\1">\1</a>', p)
        p = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", p)
        out.append(p)
    return "".join(out)


def ladder_block(compression):
    """Column-data size of each design step (full copies of the same records, built by the design experiments)."""
    ks = jf(os.path.join(RAW, "experiments", "keys_summary.json"))
    fs = jf(os.path.join(RAW, "experiments", "final_summary.json"))
    ll = jf(os.path.join(RAW, "experiments", "line_codec_lab.json"))
    if not (compression and ks and fs):
        return None
    user = lambda v: sum(b for c, b in v["column_compressed"].items() if not c.startswith("_"))
    u = compression["tables"]["bench.logs_unstructured"]["derived"]["user_columns_compressed_bytes"]
    s = compression["tables"]["bench.logs_structured"]
    kts, key = ks["variants"]["k_ts"], ks["variants"]["k_svc_sev_ts"]
    fc = fs["variants"]["f_codecs"]
    steps = [
        {"label": "Unstructured, as benchmarked", "bytes": u, "note": "Timestamp and Line, sorted by Timestamp, ZSTD(1)"},
        {"label": "Typed columns, sorted by time", "bytes": user(kts), "note": "The same values as 14 typed columns, still sorted by Timestamp, ZSTD(1) everywhere. Typing alone"},
        {"label": "+ sort key", "bytes": user(key), "note": "Sorted by (ServiceName, SeverityText, Timestamp): similar messages end up next to each other"},
        {"label": "+ codecs and types", "bytes": user(fc) if "column_compressed" in fc else fc["data_compressed_bytes"],
         "note": "Delta on Timestamp, T64 on the two wide integers, ZSTD(6) on Body, UrlPath as LowCardinality"},
        {"label": "Structured, as benchmarked", "bytes": s["derived"]["user_columns_compressed_bytes"],
         "note": "The same design as the previous row, rebuilt as the final table. Its text index adds "
                 f"{s['derived']['skip_index_bytes_on_disk'] / 2**20:,.0f} MiB on disk"},
    ]
    if ll:
        lc = {r["lab_column"]: r["compressed_bytes"] for r in ll["columns"]}
        steps.append({"label": "Control: unstructured with Line at ZSTD(6)", "bytes": lc["Line_zstd6"] + lc["Timestamp"],
                      "note": "Not benchmarked. Shows what the stronger codec alone would give the unstructured table"})
    return steps


def order_lab_block(compression):
    """Control for the table sizes: the structured table as designed, but sorted by time (scripts/order_size_lab.py).
    The three steps (unstructured, then structured sorted by time, then structured as benchmarked) split the size
    difference into what the structure gives and what the sort order gives."""
    lab = jf(os.path.join(RAW, "experiments", "order_size_lab.json"))
    build = jf(os.path.join(RAW, "experiments", "order_size_lab_build.json"))
    if not (compression and lab and build):
        return None

    def sizes(t):
        cols = {c["column"]: int(c["compressed_bytes"]) for c in t["columns"]}
        text = [i for i in t["indexes"] if i["type"].startswith("text")]
        return {"sorting_key": t["sorting_key"], "rows": int(t["part"]["rows"]), "active_parts": int(t["part"]["active_parts"]),
                "bytes_on_disk": int(t["part"]["bytes_on_disk"]),
                "column_bytes": t["derived"]["user_columns_compressed_bytes"],
                "index_bytes": t["derived"]["skip_index_bytes_on_disk"],
                "text_index_bytes": sum(int(i["compressed_bytes"]) + int(i["marks_bytes"]) for i in text),
                "message_bytes": cols.get("Body", cols.get("Line")), "trace_id_bytes": cols.get("TraceId"),
                "timestamp_bytes": cols.get("Timestamp")}

    ll = jf(os.path.join(RAW, "experiments", "line_codec_lab.json"))
    line_zstd6 = next((r["compressed_bytes"] for r in ll["columns"] if r["lab_column"] == "Line_zstd6"), None) if ll else None
    return {"measured_at": lab["measured_at"], "built_at": build["finished_at"],
            "fingerprint_matches_snapshot": build["fingerprint_matches_snapshot"],
            # control from scripts/line_codec_lab.py: the Line column with the codec the structured message has
            "unstructured_line_zstd6_bytes": line_zstd6,
            "unstructured": sizes(lab["tables"]["bench.logs_unstructured"]),
            "by_time": sizes(lab["tables"]["bench_exp.o_structured_by_time"]),
            "structured": sizes(lab["tables"]["bench.logs_structured"])}


DECOMP_STEPS = [
    ("unstructured", "bench.logs_unstructured", "Unstructured", "Timestamp and one log line per row, sorted by time, text index on the line. Fields are extracted at query time."),
    ("structured", "bench_exp.k_ts", "Typed columns, time order", "The same values in 14 typed columns, still sorted by time only, default codecs, no skip index. Isolates the effect of typed columns: a query reads only the columns it needs and compares values without parsing."),
    ("structured", "bench_exp.k_svc_sev_ts", "+ sort key", "Sorted by (ServiceName, SeverityText, Timestamp). Adds pruning by the primary index for queries that filter on service or severity."),
    ("structured", "bench_exp.f_codecs", "+ codecs and types", "Per-column codecs and LowCardinality(UrlPath). Changes how much is read and decompressed."),
    ("structured", "bench.logs_structured", "+ indexes (final table)", "Text index on Body and minmax indexes: the structured table as benchmarked."),
]


def decomposition_block(queries):
    recs = jl(os.path.join(RAW, "decomposition", "runs.jsonl"))
    if not recs:
        return None
    best = {}
    for r in recs:
        if "error" in r:
            continue
        key = (r["kind"], r["table"], r["query"])
        b = best.setdefault(key, {"hot": [], "cold": [], "hashes": set()})
        b["hot"].append(r["hot_ms"])
        b["cold"].append(r["cold_like_ms"])
        b["hashes"].update(r["result_sha256"])
    steps = []
    for kind, table, label, what in DECOMP_STEPS:
        st = {"label": label, "what": what, "table": table, "hot_ms": {}, "cold_ms": {}}
        for q in queries:
            b = best.get((kind, table, q["id"]))
            if b:
                st["hot_ms"][q["id"]] = min(b["hot"])
                st["cold_ms"][q["id"]] = min(b["cold"])
        if st["hot_ms"]:
            steps.append(st)
    if len(steps) < 2:
        return None
    for i, st in enumerate(steps):
        for m in ("hot", "cold"):
            d, first, prev = st[m + "_ms"], steps[0][m + "_ms"], steps[i - 1][m + "_ms"] if i else None
            st[m + "_speedup_vs_first"] = geo([first[q] / max(d[q], 1) for q in d if q in first])
            st[m + "_time_vs_previous"] = geo([max(d[q], 1) / max(prev[q], 1) for q in d if q in prev]) if prev else None
    same = all(len({h for (k, t, q2), b in best.items() if q2 == q["id"] for h in b["hashes"]}) == 1 for q in queries)
    replica = recs[0].get("replica")
    return {"steps": steps, "all_results_identical": same, "replica": replica, "measured_at": recs[0].get("at"),
            "n_cases": len(best)}


# ---------------------------------------------------------------------------------------------------------
# other inputs
# ---------------------------------------------------------------------------------------------------------
def config_block(sessions):
    """The configuration snapshots of the measured sessions: raw/config/<tag>_<size>g.json. Other snapshots kept in
    the same folder (development sessions, probes, another service) are not part of the page."""
    wanted = {f"{s['tag']}_{s['size_gib']}g" for s in sessions}
    out = {}
    for path in sorted(glob.glob(os.path.join(RAW, "config", "*.json"))):
        label = os.path.basename(path)[:-5]
        if label.startswith("dev") or label not in wanted:
            continue
        c = jf(path)
        if not isinstance(c, dict) or not isinstance(c.get("replicas"), dict):
            continue        # not a snapshot of scripts/snapshot_config.py (a probe or another record kept in the same folder)
        reps = {}
        for name, r in (c.get("replicas") or {}).items():
            am, sv, qs = r.get("async_metrics", {}), r.get("server", {}), r.get("query_settings", {})
            reps[name] = {"version": sv.get("version"), "cgroup_mem_bytes": am.get("CGroupMemoryTotal") or am.get("CGroupMemoryLimit"),
                          "cgroup_cpu": am.get("CGroupMaxCPU"), "os_cores": am.get("OSProcessorCount") or am.get("NumberOfCPUCores"),
                          "max_threads": qs.get("max_threads"), "max_memory_usage": qs.get("max_memory_usage"),
                          "max_server_memory_usage": (r.get("server_settings") or {}).get("max_server_memory_usage"),
                          "mark_cache_size": (r.get("server_settings") or {}).get("mark_cache_size"),
                          "filesystem_cache": r.get("filesystem_cache"),
                          "query_settings": qs, "server_settings": r.get("server_settings")}
        out[label] = {"captured_at": c.get("captured_at") or c.get("at"), "summary": c.get("summary"), "replicas": reps}
    return out


def sessions_block():
    out = []
    for s in jl(os.path.join(RAW, "results", "sessions.jsonl")):
        if str(s.get("tag", "")).startswith("dev"):
            continue
        out.append({"tag": s["tag"], "size_gib": s["size_gib"], "started": s.get("started"), "reps": s.get("reps"),
                    "queries": s.get("queries"), "measured_replicas": s.get("measured_replicas"),
                    "replicas": [{"replica": r["replica"], "version": r["version"], "mem_gib": round(float(r["cgroup_mem_bytes"]) / 2**30, 1),
                                  "cpu": r.get("cgroup_cpu")} for r in s.get("replicas", [])],
                    "cold_method": s.get("cold_method", "restart, then every cache emptied" if s.get("clear_caches_per_group") else "restart"),
                    "query_settings": s.get("query_settings"), "runs_per_group": s.get("runs_per_group"),
                    "server_settings_per_replica": s.get("server_settings_per_replica")})
        if s.get("protocol"):
            out[-1]["protocol"] = s["protocol"]     # read path and cold-run settings of the session (scripts/bench.py)
        if s.get("session_settings"):
            out[-1]["session_settings"] = s["session_settings"]     # sent with every run of the session (a control session)
    return out


def example_block():
    return jf(os.path.join(RAW, "load", "example_rows.json"))


def vertical_values(path):
    """The numbers of a one-row result as scripts/run_sql_file.py saves it (ClickHouse's Vertical format: one
    "name: value" line per column). Kept as text: a content hash does not fit a JavaScript number."""
    if not os.path.exists(path):
        return None
    found = dict(re.findall(r"(?m)^([a-z_]+):\s+(\d+)", open(path).read()))
    return found or None


def round_trip_block():
    """Whether both tables hold the records of the snapshot they were built from: the row count and the content
    hashes of the snapshot, of the structured table, and of the unstructured table with every line parsed back
    into its fields (the statements are in sql/02_unstructured.sql and sql/03_structured.sql). The page states
    the outcome only when all three results are there."""
    files = {"snapshot": "05_base_fingerprint_for_round_trip.txt", "structured": "03_structured_fingerprint.txt",
             "lines_parsed_back": "04_round_trip_check.txt"}
    block = {k: vertical_values(os.path.join(RAW, "load", f)) for k, f in files.items()}
    return block if all(block.values()) else None


# ---------------------------------------------------------------------------------------------------------
# what differs between datasets and is in no result file
# ---------------------------------------------------------------------------------------------------------
def strip_comments(text):
    """The notes may carry HTML comments: remarks for whoever edits them, and open points. None goes into the page."""
    return re.sub(r"<!--.*?-->[ \t]*\n?", "", text, flags=re.S)


def open_points(text):
    """Comments that start with OPEN: name something still to be written or confirmed."""
    return [" ".join(m.split()) for m in re.findall(r"<!--\s*OPEN:(.*?)-->", text, re.S)]


def run_block(context):
    """report/run.json of the dataset: the label of the dataset, region, pricing region, what is left out and why,
    and the sentences that interpret this run's results. The builder adds what it knows itself. Returns the block
    for the page and the open points of the file (its list "open"), which do not go into the page."""
    path = os.path.join(ROOT, "report", "run.json")
    run = jf(path)
    if run is None:
        raise SystemExit(f"{path} is missing: every dataset states its run facts there (see report/run.json of the default dataset)")
    run = dict(run)
    opens = list(run.pop("open", []) or [])
    rel = lambda p: os.path.relpath(p, REPO).replace(os.sep, "/")
    run.update({"name": DATASET, "read_path": READ_PATH,
                "cold_run_settings": {} if context == "repro" else dict(setting("protocol.cold_run_settings", {}) or {}),
                # as a reader of the repository finds them; a reproduction run writes its own raw/ next to its page
                "paths": {"raw": ("raw" if context == "repro" else rel(os.path.join(ROOT, "raw"))) + "/"},
                # the documents the page points to, in the published repository
                "links": {"findings": f"{REPO_URL}/blob/main/runs/{DATASET}/README.md",
                          "reproduce": f"{REPO_URL}/blob/main/reproduce/README.md", "repository": REPO_URL}})
    return run, opens


def measured(data):
    """Number of queries whose baseline has a repeated run on record for both tables: its time, or the error or
    timeout that took its place. A query that failed is a result too, and the page shows it as such."""
    done = lambda g: bool(g) and g.get("hot_status", "missing") != "missing"
    return sum(1 for r in data["baseline"]["rows"] if done(r["structured"]) and done(r["unstructured"]))


def has_results(data):
    """A dataset has results to show when its baseline is complete: every query was measured on both tables."""
    rows = data["baseline"]["rows"]
    return bool(rows) and measured(data) == len(rows)


def sections_without_data(data):
    """Parts of the page that have neither data nor a line in run.json (left_out) that says why they are left out.
    The page shows an in-progress placeholder for each of them; a finished page has none."""
    left = (data.get("run") or {}).get("left_out") or {}
    swept = [p for p in data["sweep"]["points"] if p["aggregate"]["cold"]["n"] or p["aggregate"]["hot"]["n"]]
    have = {"results": has_results(data), "sweep": len(swept) > 1, "ingest": bool(data.get("ingest")),
            "decomp": bool(data.get("decomposition")), "example": bool(data.get("example")),
            "validation": bool(data.get("validation")), "storage": bool(data.get("compression")),
            "size_control": bool(data.get("order_lab")), "config": bool(data.get("sessions"))}
    return [k for k, ok in have.items() if not ok and not left.get(k)]


def findings_text(name):
    """The text of a dataset's README with its placeholders, or None when the dataset has none yet."""
    path = os.path.join(REPO, "runs", name, "report", "findings.md")
    return open(path).read() if os.path.exists(path) else None


def readme_of(name, block):
    """The README of a dataset: its findings text with every placeholder filled from the block, or None without a text."""
    text = findings_text(name)
    return None if text is None else findings.readme(name, text, block)


def other_datasets():
    """Names of the datasets under runs/ that can be reported: they have their constants and their run facts."""
    base = os.path.join(REPO, "runs")
    names = [n for n in (sorted(os.listdir(base)) if os.path.isdir(base) else [])
             if n != DATASET and os.path.exists(os.path.join(base, n, "dataset.json")) and os.path.exists(os.path.join(base, n, "report", "run.json"))]
    rows = lambda n: int((jf(os.path.join(base, n, "dataset.json")).get("dataset") or {}).get("rows") or 0)
    return sorted(names, key=lambda n: (rows(n), n))


def data_of(name):
    """The data block of another dataset, built by this script running for that dataset: its own files, its own
    constants (scripts/dataset.py reads BENCH_DATASET once, when it is imported)."""
    # The data comes back on the standard output and no file is written, not a temporary one either.
    done = subprocess.run([sys.executable, os.path.abspath(__file__), "--data-out", "-"],
                          env={**os.environ, "BENCH_DATASET": name}, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"dataset {name}: its data could not be built\n{done.stderr}")
    return json.loads(done.stdout), done.stderr.splitlines()


def main():
    global RAW
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="default: index.html at the top of the repository for the default dataset (the page of every "
                                  "dataset), runs/<name>/index.html for another dataset (the page of that dataset alone)")
    ap.add_argument("--baseline-tag", default="baseline")
    ap.add_argument("--baseline-size", type=int, default=int(setting("protocol.baseline_size_gib", 32)))
    ap.add_argument("--sweep-tag", default="sweep")
    ap.add_argument("--control-tag", default=setting("protocol.control_tag", "thread_control"),
                    help="tag of a control session: some queries measured again with a setting sent with every run")
    ap.add_argument("--raw", default=RAW, help="directory holding the raw result files (default raw/)")
    ap.add_argument("--context", choices=["cloud", "repro"], default="cloud",
                    help="cloud: the published run (restart per group, resource sweep); repro: a run of reproduce/run.py")
    ap.add_argument("--single", action="store_true", help="write the page of this dataset alone, whatever other datasets hold")
    ap.add_argument("--data-out", help="write the data of this dataset as JSON to this file, or to the standard output with -, "
                                       "and no page (how the page of several datasets is put together)")
    args = ap.parse_args()
    if not args.out:
        args.out = os.path.join(REPO if DATASET == DEFAULT_DATASET else ROOT, "index.html")
    if args.context == "repro":
        # A reproduction runs on a server of the reader's, not on the service of the published run: whatever read path
        # the dataset's own service has (dataset.json, protocol), its run 1 is the first run after the caches were
        # emptied and nothing else is known or claimed about where its bytes came from.
        global READ_PATH, DISTRIBUTED, MODES
        READ_PATH, DISTRIBUTED, MODES = "server", False, ("cold", "hot", "second")
    default_raw = os.path.abspath(args.raw) == os.path.abspath(RAW)
    RAW = os.path.abspath(args.raw)

    cat = jf(os.path.join(ROOT, "queries", "catalog.json"))
    explain = (jf(os.path.join(RAW, "explain", "index_usage.json")) or {}).get("queries", {})
    queries = []
    for q in cat["queries"]:
        item = {k: q[k] for k in ("id", "title", "question", "panel", "window", "filters", "fields")}
        item["sql"] = {rep: open(os.path.join(ROOT, rel)).read().strip() for rep, rel in q["sql"].items()}
        item["explain"] = explain.get(q["id"], {})
        item["explain_text"] = {}
        for rep in q["sql"]:
            p = os.path.join(RAW, "explain", f"{q['id']}_{rep}.txt")
            if os.path.exists(p):
                item["explain_text"][rep] = open(p).read().rstrip()
        queries.append(item)

    groups = load_groups()
    rinfo = restart_info()
    for key, g in groups.items():
        g["restart"] = rinfo.get(key)
    sessions = sessions_block()
    cpu_by_size = {}
    for s in sessions:
        for r in s["replicas"]:
            if r.get("cpu"):
                cpu_by_size[int(round(r["mem_gib"]))] = float(r["cpu"])
    vcpu_of = lambda size: cpu_by_size.get(size, size / 4)
    # threads per run, and the runs that got fewer than they could have used; before any block is made from the groups
    thread_limit = thread_limit_block(groups, sessions, cpu_by_size)

    pricing_files = sorted(glob.glob(os.path.join(RAW, "pricing", "pricing_*.json")))
    run, opens = run_block(args.context)
    data = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "threshold": THRESHOLD,
        "dataset": cat["dataset"], "windows": cat["windows"], "queries": queries,
        "baseline": baseline_block(groups, queries, args.baseline_tag, args.baseline_size),
        "sweep": sweep_block(groups, queries, args.baseline_tag, args.baseline_size, args.sweep_tag, vcpu_of),
        "groups": {"|".join(map(str, k)): v for k, v in groups.items()},
        "sessions": sessions, "config": config_block(sessions),
        "resizes": jl(os.path.join(RAW, "results", "resizes.jsonl")),
        "compression": jf(os.path.join(RAW, "compression", "compression.json")),
        "ingest": jf(os.path.join(RAW, "ingest", "summary.json")),
        # the first baseline session (restart only) against this one; written by scripts/compare_protocols.py
        "first_session": jf(os.path.join(RAW, "results", "protocol_comparison.json")),
        "validation": jf(os.path.join(RAW, "validation", "full.json")),
        "pricing": jf(pricing_files[-1]) if pricing_files else None,
        "example": example_block(),
        "round_trip": round_trip_block(),
        "replicas_per_service": int(run.get("replicas_per_service") or 3),
        # smallest memory per replica the control plane accepted for this service (methodology.md, Phase 1); none
        # when that was not established for the dataset's service
        "min_replica_gib": run.get("min_replica_gib"),
        "context": args.context,
    }
    if args.context == "cloud":
        # Version of the published benchmark, and the previous version's ingestion figures for comparison.
        # Neither applies to a reproduction run, which has no ingestion measurement.
        data["version"] = jf(os.path.join(ROOT, "version.json"))
        v1 = jf(os.path.join(ROOT, "versions", "v1", "raw", "ingest", "summary.json"))
        for c in (v1 or {}).get("cases", []):
            # version 1's summary has the elapsed time of the read-alone step per run only; the page shows the mean
            alone = [r["read_only_duration_ms"] for r in c.get("reps", []) if r.get("read_only_duration_ms") is not None]
            if alone and c.get("read_only_duration_ms") is None:
                c["read_only_duration_ms"] = sum(alone) / len(alone)
        # how the input files of the ingestion measurement are divided (Native blocks, Parquet row groups); scripts/export_native.py layout
        layouts = {kind: jf(os.path.join(ROOT, "raw", "publish", folder, "layout.json")) for kind, folder in (("native", "native"), ("parquet", "parquet_control"))}
        data["ingest_layout"] = {k: v for k, v in layouts.items() if v} if data["ingest"] else None
        v1_sessions = jl(os.path.join(ROOT, "versions", "v1", "raw", "ingest", "sessions.jsonl")) or []
        data["ingest_v1"] = {"cases": v1["cases"], "insert_replica": v1.get("insert_replica"),
                             # server version of every replica in version 1's sessions, to say whether they are the same now
                             "replicas": sorted({(r["replica"], r["version"]) for s in v1_sessions for r in s["replicas"]}),
                             "sessions": [s["started"] for s in v1_sessions]} if v1 and data["ingest"] else None
    # Present only when the dataset has them, so that a dataset without such runs or without a control session has
    # the data block it had before these were reported.
    if thread_limit:
        data["thread_limit"] = thread_limit
    control = control_block(groups, queries, args.baseline_tag, args.baseline_size, args.control_tag, data["sweep"])
    if control:
        data["control"] = control
    data["ladder"] = ladder_block(data["compression"])
    data["order_lab"] = order_lab_block(data["compression"])
    data["decomposition"] = decomposition_block(queries)
    # unfinished work noted in the text of the dataset's README
    opens += [f"report/findings.md: {p}" for p in open_points(findings_text(DATASET) or "")]
    data["run"] = run
    v = data["validation"]
    if v:
        data["validation"] = {"run_at": v.get("run_at"), "replica": v.get("replica"), "settings": v.get("settings"),
                              "queries": {q: {"equivalent": r.get("equivalent", r.get("status") == "EQUIVALENT"), "rows": (r.get("structured") or {}).get("rows"),
                                              "identical_bytes": r.get("identical_bytes"), "differences": r.get("n_differences", r.get("cells_differ")),
                                              **({"equal_to_published": r["equal_to_published"]} if "equal_to_published" in r else {}),
                                              **({"other_decimal_places": True} if r.get("other_decimal_places") else {})}
                                          for q, r in v.get("queries", {}).items()}}

    if args.data_out:
        text = json.dumps(data, separators=(",", ":"), default=str)
        if args.data_out == "-":
            sys.stdout.write(text)
        else:
            with open(args.data_out, "w") as fh:
                fh.write(text)
        print(f"data of dataset {DATASET}: {len(groups)} groups, {measured(data)} of {len(queries)} queries measured on both tables", file=sys.stderr)
        for p in opens:
            print(f"open point: {p}", file=sys.stderr)
        return

    # One page for every dataset that has results to show. The default dataset is always in it; another dataset
    # joins once its baseline is complete. A page with one dataset has no tabs.
    blocks = {DATASET: data}
    if DATASET == DEFAULT_DATASET and args.context == "cloud" and default_raw and not args.single:
        for name in other_datasets():
            other, log = data_of(name)
            if has_results(other):
                blocks[name] = other
                for line in log:           # what the build of that dataset reported, its open points included
                    print(f"  [{name}] {line}")
            else:
                print(f"dataset {name}: not in the page, its baseline is not complete "
                      f"({measured(other)} of {len(other['baseline']['rows'])} queries are measured on both tables)")
    content = data if len(blocks) == 1 else {
        "datasets": blocks, "order": list(blocks),
        "labels": {n: b["run"]["label"] for n, b in blocks.items()},
        "notes": {n: b["run"].get("note") or "" for n, b in blocks.items()}}

    template = open(os.path.join(REPO, "report", "template.html")).read()
    payload = json.dumps(content, separators=(",", ":"), default=str).replace("</", "<\\/")
    page = template.replace("/*__DATA__*/null", payload)
    with open(args.out, "w") as fh:
        fh.write(page)
    b = data["baseline"]["aggregate"]
    print(f"wrote {args.out} ({len(page) / 1024:.0f} KiB); groups: {len(groups)}"
          + (f"; datasets in the page: {', '.join(blocks)}" if len(blocks) > 1 else ""))
    # The findings of every dataset in the page, as the README of its folder. A reproduction run writes none:
    # its page shows what it measured, and the findings are those of the published benchmark.
    if args.context == "cloud" and default_raw:
        for name, block in blocks.items():
            text = readme_of(name, block)
            path = os.path.join(REPO, "runs", name, "README.md")
            if text is None:
                print(f"dataset {name}: no report/findings.md, so no README was written")
                continue
            with open(path, "w") as fh:
                fh.write(text)
            print(f"wrote {os.path.relpath(path, REPO)} ({len(text) / 1024:.0f} KiB)")
        # README.md at the top of the repository names figures of every dataset, so it is written with the page of all of them
        top = os.path.join(REPO, "report", "readme.md")
        if DATASET == DEFAULT_DATASET and not args.single and os.path.exists(top):
            with open(os.path.join(REPO, "README.md"), "w") as fh:
                fh.write(findings.top_readme(open(top).read(), blocks))
            print("wrote README.md")
    if args.context == "cloud":
        for name, block in blocks.items():
            missing = sections_without_data(block)
            if missing:
                print(f"dataset {name}: no data and no left_out line for: {', '.join(missing)} (the page shows a placeholder there)")
        for p in opens:
            print(f"open point: {p}")
    for m in MODES:
        a = b[m]
        if a["n"]:
            print(f"  baseline {m:<6} n={a['n']} geo-mean multiplier {a['geo_mean']:.2f}x (min {a['min']:.2f}, max {a['max']:.2f}); "
                  f"sum {a['sum_unstructured_ms']} ms vs {a['sum_structured_ms']} ms")
    for p in data["sweep"]["points"]:
        a = p["aggregate"]
        if not any(a[m]["geo_mean"] for m in ("cold", "hot")):
            continue
        print(f"  sweep {p['tag']} {p['size_gib']} GiB: " + ", ".join(
            f"{m} geo-mean ratio {a[m]['geo_mean']:.3f} (n={a[m]['n']}, meets={a[m]['meets']}, >1.0: {a[m]['regressions']})" for m in ("cold", "hot") if a[m]["geo_mean"]))


if __name__ == "__main__":
    main()
