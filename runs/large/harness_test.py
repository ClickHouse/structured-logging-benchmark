#!/usr/bin/env python3
"""Large run: test of the measurement harness on this service's read path, on scratch tables.

The harness (scripts/bench.py) was written for a service that reads through a cache on the replica's disk. This
service reads through the page cache and the region's cache servers. Before the benchmark tables exist, the
harness is exercised on a scratch copy of the two tables (runs/large/sql/00_harness_scratch.sql), without a
restart, so that what it records and what it checks can be seen on real runs. Nothing here is a result.

  prepare <dir>      Write a throwaway dataset folder at <dir>, outside the repository: dataset.json of the large
                     run with the row count of the scratch tables and protocol.test_allow_background_activity
                     (readiness then ignores merges, because the benchmark tables are being built at the same
                     time), queries/ with the ten pairs pointed at the scratch database, and .env as a link to
                     runs/large/.env. Then:
                       BENCH_DATASET=<dir> python3 scripts/bench.py run --size 32 --tag harness-test --no-restart --clear-caches
  summary <dir> <name> [tag] [size]
                     One line per recorded run of the dataset folder <dir> (of one tag, if given): where its bytes
                     came from, and what the harness concluded. Then one line per group: the restart, what the
                     replica held when it came back, the cache statements that were not accepted, and whether
                     run 1 is proven cold. Written to runs/large/raw/harness_test/<name>.txt and <name>.json.
                     Also the way to read the trial group of the measurement (a real restart):
                       BENCH_DATASET=large python3 runs/large/harness_test.py summary runs/large trial trial

  figures <dir> [baseline tag] [baseline size] [sweep tag]
                     The figures of a measurement straight from runs.jsonl, independent of the report code, as a
                     cross-check: per query and table the cold time (run 1, if valid), the regional time (run 2,
                     if it is a first run on the default path), the hot time (fastest valid run of 2 to 5) and the
                     second time (run 6); the multipliers and their geometric means; and for every size of the
                     sweep the ratio of the structured time to the unstructured time of the baseline. The latest
                     attempt of a group counts; earlier attempts are listed.

  threads <dir> <name> [tag|all] [offline]
                     How many threads the server gave each run, and why. The CPU slots a run acquired are set
                     against the vCPU of its replica minus one (a run on all threads acquires that many). For the
                     reason of fewer it reads from the text log of the service (read-only, on every replica) the
                     lines the server wrote for each recorded query: "Lower number of threads for query to N (M
                     requested)", "Reading approx. R rows with S streams", "Reading N ranges in (reverse) order
                     from part ..." (one line per stream of a read in key order) and the available memory it names.
                     A replica that the control plane replaces takes its text log with it, so every line read is
                     kept in runs/large/raw/harness_test/<name>_text_log.tsv and a later call adds to what the
                     files *text_log*.tsv of that folder hold; with `offline` the kept lines alone are used and
                     the service is not asked. Where no line exists, the marks the run selected (its own
                     record) stand in. Writes every run to <name>.tsv and the table per session with the runs
                     that got fewer to <name>.txt. Without `offline` it connects to the service: run it only
                     when no session is running. `summary` lists the runs with fewer slots without connecting.

  parts_codec [name] [replica]
                     The default compression codec of the measured parts: one statement on system.parts, sent to
                     one replica (the first by name unless one is given), saved with its result as
                     runs/large/raw/config/<name>.txt (default: final_parts_default_codec). Connects to the
                     service: run it only when no session is running.
  thread_settings [name]
                     What every replica reports for the setting that lowers the number of threads of a query when
                     little memory is free, and for the server settings it depends on; and what a query sees when
                     the client sends the setting as 0. Saved with the statements as runs/large/raw/config/<name>.txt
                     (default: thread_control_settings). Connects to the service: run it only when no session is
                     running.
  thread_setting_description [name]
                     The server's own description of that setting (system.settings), from one replica, saved with
                     the statement as runs/large/raw/config/<name>.txt (default: thread_setting_description).
                     Connects to the service: run it only when no session is running.
  control <dir> [control tag] [baseline tag] [size]
                     The control session (default tag thread_control) against the baseline, from runs.jsonl: per
                     run the time, the threads and the cores used; the four figures of both; and the geometric
                     means of the multipliers with the control's values in place of the baseline's.
  replica_cpu <dir> [name]
                     CPU seconds of the same work on different replicas, from runs.jsonl (no service is asked).
                     Run 2 and run 6 of a group are the same statement on two replicas; where both read the same
                     rows and each used at least one CPU second, their CPU seconds are set side by side, and the
                     ratio is summarised per pair of replicas. Then the hot run of every group with its replica
                     and its CPU seconds, so that the same query can be followed across the sessions. Written to
                     runs/large/raw/harness_test/<name>.txt (default: cpu_seconds_per_replica).

Usage: BENCH_DATASET=large python3 runs/large/harness_test.py
           prepare|summary|figures|threads|parts_codec|thread_settings|thread_setting_description|control|replica_cpu ...
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
SCRATCH_DB = "harness_scratch"
SENT = ("force_read_through_distributed_cache", "use_query_cache", "enable_parallel_replicas", "max_parallel_replicas",
        "use_skip_indexes_on_data_read", "max_execution_time", "max_threads_min_free_memory_per_thread")


def vcpu_by_query_id(groups):
    """{query id: {replica: vCPU}} from the replicas each group saw after its restart (their cgroup CPU limit)."""
    out = {}
    for g in groups:
        cpus = {x.get("replica"): x.get("cgroup_cpu") for x in ((g.get("restart_info") or {}).get("replicas") or [])}
        for qid in g.get("query_ids") or []:
            out[qid] = cpus
    return out


def cpu_of_run(r, vcpus):
    """(CPU slots the run acquired, vCPU of the replica that served it, cores it used = CPU time / elapsed time).
    A query runs on its slots + 1 threads; with all threads it acquires vCPU - 1 slots. Where a group has no restart
    record the vCPU is taken from max_threads as the server logged it for the run."""
    ql = r.get("query_log") or {}
    pe = ql.get("profile_events") or {}
    vcpu = (vcpus.get(r.get("query_id")) or {}).get(r.get("served_by"))
    if vcpu in (None, ""):
        vcpu = (ql.get("settings_changed") or {}).get("max_threads")
    vcpu = int(float(vcpu)) if vcpu not in (None, "") else None
    elapsed = int(ql.get("query_duration_ms") or 0)
    cpu_s = int(pe.get("OSCPUVirtualTimeMicroseconds", 0) or 0) / 1e6
    return int(pe.get("ConcurrencyControlSlotsAcquired", 0) or 0), vcpu, cpu_s / max(elapsed / 1000, 1e-3)


def prepare(target):
    from chsql import Client
    rows = Client("BENCH").rows(f"SELECT table, sum(rows) AS rows, count() AS parts FROM system.parts "
                                f"WHERE database = '{SCRATCH_DB}' AND active GROUP BY table ORDER BY table")
    counts = {r["table"]: int(r["rows"]) for r in rows}
    if set(counts) != {"logs_structured", "logs_unstructured"} or len(set(counts.values())) != 1:
        raise SystemExit(f"scratch tables not as expected: {rows}")
    n = counts["logs_structured"]
    os.makedirs(os.path.join(target, "queries"), exist_ok=True)
    with open(os.path.join(HERE, "dataset.json")) as fh:
        ds = json.load(fh)
    ds["name"], ds["title"] = "harness-test", "harness test on scratch tables"
    ds["dataset"]["database"], ds["dataset"]["rows"] = SCRATCH_DB, n
    ds["protocol"]["test_allow_background_activity"] = True
    with open(os.path.join(target, "dataset.json"), "w") as fh:
        json.dump(ds, fh, indent=1)
    with open(os.path.join(HERE, "queries", "catalog.json")) as fh:
        cat = json.load(fh)
    db = cat["dataset"]["database"]
    cat["dataset"]["database"], cat["dataset"]["rows"] = SCRATCH_DB, n
    with open(os.path.join(target, "queries", "catalog.json"), "w") as fh:
        json.dump(cat, fh, indent=1)
    for q in cat["queries"]:
        for rel in q["sql"].values():
            with open(os.path.join(HERE, rel)) as fh:
                sql = fh.read()
            if f"{db}.logs_" not in sql:
                raise SystemExit(f"{rel}: no table of database {db}")
            with open(os.path.join(target, rel), "w") as fh:
                fh.write(sql.replace(f"{db}.logs_", f"{SCRATCH_DB}.logs_"))
    link = os.path.join(target, ".env")
    if not os.path.lexists(link):
        os.symlink(os.path.join(HERE, ".env"), link)
    print(f"{target}: {n} rows per table, parts {[(r['table'], r['parts']) for r in rows]}, {len(cat['queries'])} query pairs")


def summary(target, name, tag=None, size=None):
    load = lambda f: [r for r in (json.loads(line) for line in open(os.path.join(target, "raw", "results", f)))
                      if tag in (None, r.get("tag")) and (size is None or int(r.get("size_gib")) == int(size))]
    runs, groups = load("runs.jsonl"), load("groups.jsonl")
    mib = lambda b: f"{int(b or 0) / 2**20:,.1f}"
    head = ("size", "query", "table", "run", "replica", "sent with", "ms", "compressed MiB read", "page cache MiB before",
            "page cache hits", "misses", "through page cache MiB", "from cache servers MiB", "they had MiB",
            "they fetched MiB", "replica from object storage MiB", "GET", "mark misses", "condition cache hits",
            "merges running before", "cpu slots acquired", "vCPU", "cores used", "verdict")
    lines, out, fewer, restated = ["\t".join(head)], [], [], []
    vcpus = vcpu_by_query_id(groups)
    for r in runs:
        rp, ql = r.get("read_path") or {}, r.get("query_log") or {}
        slots, vcpu, cores = cpu_of_run(r, vcpus)
        if ql and vcpu and slots < vcpu - 1:
            fewer.append((r.get("size_gib"), r["query"], r["representation"], r["run"], r.get("served_by"), slots, vcpu - 1,
                          ql.get("query_duration_ms"), f"{cores:.2f}"))
        verdict = ("ok: " + r.get("read_path_expected", "?") + (", first on the default path" if r.get("first_run_on_default_path") else "")
                   if not r.get("read_path_failed") else "NOT " + r.get("read_path_expected", "?") + ": " + "; ".join(r["read_path_failed"]))
        if r.get("status") != "ok":
            verdict = r.get("status", "?") + ": " + (r.get("error") or "")[:120]
        elif r.get("read_path_note"):
            verdict += " (" + r["read_path_note"] + ")"
        if r.get("invalid"):
            verdict += " INVALID: " + r["invalid"]
        if r.get("check_before_restatement"):       # bench.py recheck: the verdict above is that of the check as restated
            was = r["check_before_restatement"]
            restated.append((r.get("size_gib"), r["query"], r["representation"], f"run {r['run']}", was.get("at"),
                             was.get("invalid") or "; ".join(was.get("read_path_failed") or []) or "valid", was.get("reason")))
            verdict += f" [verdict of the check as restated on {was.get('at')}; before: " + (was.get("invalid") or "valid") + "]"
        row = (r.get("size_gib"), r["query"], r["representation"], r["run"], r.get("served_by"),
               ", ".join(f"{k} = {v}" for k, v in (r.get("extra_settings") or {}).items()) or "defaults",
               ql.get("query_duration_ms"), mib(rp.get("compressed_bytes_read")), mib((r.get("state_before") or {}).get("page_cache_bytes")),
               rp.get("page_cache_hits"), rp.get("page_cache_misses"), mib(rp.get("read_through_page_cache_bytes")),
               mib(rp.get("received_from_cache_servers_bytes")), mib(rp.get("cache_servers_had_bytes")),
               mib(rp.get("cache_servers_fetched_from_object_storage_bytes")), mib(rp.get("replica_read_from_object_storage_bytes")),
               rp.get("replica_object_storage_requests"), rp.get("mark_cache_misses"), rp.get("query_condition_cache_hits"),
               (r.get("state_before") or {}).get("running_merges"), slots if ql else "", vcpu if ql else "", f"{cores:.2f}" if ql else "", verdict)
        lines.append("\t".join(str(x) for x in row))
        out.append({**{k: r.get(k) for k in ("tag", "size_gib", "query", "representation", "run", "role", "served_by", "status", "invalid",
                                              "read_path_expected", "extra_settings", "state_before", "read_path",
                                              "first_run_on_default_path", "read_path_failed", "read_path_note", "result_sha256",
                                              "check_before_restatement")},
                    "query_duration_ms": ql.get("query_duration_ms"), "read_rows": ql.get("read_rows"),
                    "cpu_slots_acquired": slots if ql else None, "vcpu": vcpu, "cores_used": round(cores, 2) if ql else None,
                    # of the settings the server logged as changed for this execution: those the harness sends
                    "settings_sent": {k: v for k, v in (ql.get("settings_changed") or {}).items() if k in SENT}})
    lines += ["", "\t".join(("size", "query", "table", "restart", "stop s", "start s", "ready s", "primary", "second", "uptime s after restart",
                              "page cache MiB after restart", "page cache MiB before run 1", "primary keys in memory before run 1",
                              "second replica: uptime s", "page cache MiB before run 6", "statements not accepted", "run 1 proven cold"))]
    gout = []
    for g in groups:
        ri, a, b, s2 = (g.get("restart_info") or {}), (g.get("cache_state_after_restart") or {}), (g.get("cache_state_before_run1") or {}), \
            (g.get("cache_state_second_replica_before_its_run") or {})
        refused = sorted({c["statement"] for cs in (g.get("caches_cleared") or {}).values() for c in cs if not c["ok"]})
        accepted = sorted({c["statement"] for cs in (g.get("caches_cleared") or {}).values() for c in cs if c["ok"]})
        lines.append("\t".join(str(x) for x in (
            g.get("size_gib"), g["query"], g["representation"], g.get("restart"), ri.get("stop_s"), ri.get("start_to_api_running_s"), ri.get("api_running_to_ready_s"),
            g.get("primary_replica"), g.get("secondary_replica"), a.get("uptime_s"), mib(a.get("page_cache_bytes")), mib(b.get("page_cache_bytes")),
            b.get("primary_key_bytes_in_memory"), s2.get("uptime_s"), mib(s2.get("page_cache_bytes")), "; ".join(refused) or "none",
            str(g.get("cold_run_proven")) + (f" (before the check was restated: {g['check_before_restatement'].get('cold_run_proven')})"
                                             if g.get("check_before_restatement") else ""))))
        if g.get("check_before_restatement"):
            was = g["check_before_restatement"]
            restated.append((g.get("size_gib"), g["query"], g["representation"], "group", was.get("at"),
                             f"run 1 proven cold: {was.get('cold_run_proven')}", was.get("reason")))
        gout.append({**{k: g.get(k) for k in ("tag", "size_gib", "query", "representation", "restart", "clear_caches", "primary_replica", "secondary_replica",
                                               "replica_versions", "counts_check", "cold_run_settings", "cold_run_proven", "cache_servers_zone",
                                               "cache_state_after_restart",
                                               "cache_state_before_run1", "cache_state_second_replica_before_its_run",
                                               "cache_state_after_primary_runs", "check_before_restatement")},
                     "restart_seconds": {k: ri.get(k) for k in ("stop_s", "start_to_api_running_s", "api_running_to_ready_s")} if ri else None,
                     "statements_accepted": accepted, "statements_not_accepted": refused})
    # CPU slots against the vCPU of the replica: a run on all threads acquires vCPU - 1 slots. Fewer means fewer
    # threads: the plan has fewer streams (a small read), or the server lowered the number for lack of free memory
    # (`threads` reads the reason from the server's text log).
    lines += ["", f"runs that acquired fewer CPU slots than the vCPU of the replica minus one: {len(fewer)} of {sum(1 for r in runs if r.get('query_log'))}",
              "\t".join(("size", "query", "table", "run", "replica", "cpu slots acquired", "vCPU - 1", "ms", "cores used"))]
    lines += ["\t".join(str(x) for x in f) for f in fewer]
    # records that `bench.py recheck` re-evaluated to another verdict: they carry the verdict of the check as it is now
    # and keep the earlier one
    lines += ["", f"records whose verdict changed when the check was restated (bench.py recheck): {len(restated)}",
              "\t".join(("size", "query", "table", "record", "restated at", "before", "reason"))]
    lines += ["\t".join(str(x) for x in f) for f in restated]
    outdir = os.path.join(HERE, "raw", "harness_test")
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, name + ".txt"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(os.path.join(outdir, name + ".json"), "w") as fh:      # one record per line
        fh.write('{"runs": [\n' + ",\n".join(json.dumps(x) for x in out) + '\n],\n"groups": [\n' + ",\n".join(json.dumps(x) for x in gout) + "\n]}\n")
    print("\n".join(lines))


def figures(target, base_tag="baseline", base_size=32, sweep_tag="sweep"):
    import math
    runs = [json.loads(line) for line in open(os.path.join(target, "raw", "results", "runs.jsonl"))]
    attempts = {}
    for r in runs:
        if not r.get("restart"):
            continue
        key = (r["tag"], int(r["size_gib"]), r["query"], r["representation"])
        attempts.setdefault(key, {}).setdefault(r["query_id"].rsplit("-", 2)[-2], {})[r["run"]] = r
    valid = lambda r: bool(r) and r.get("status") == "ok" and r.get("query_log") and not r.get("invalid") and r.get("served_by_expected_replica", True)
    t = lambda r: int(r["query_log"]["query_duration_ms"])
    geo = lambda v: math.exp(sum(math.log(max(x, 1e-9)) for x in v) / len(v)) if v else None
    f = lambda x: "" if x is None else (f"{x:,}" if isinstance(x, int) else f"{x:.3f}")

    def group(key):
        a = attempts.get(key)
        if not a:
            return None
        g = a[max(a)]
        hot = [g[i] for i in (2, 3, 4, 5) if valid(g.get(i))]
        r2 = g.get(2)
        return {"cold": t(g[1]) if valid(g.get(1)) else None,
                "regional": t(r2) if valid(r2) and r2.get("first_run_on_default_path") and not r2.get("read_path_failed") else None,
                "hot": min(map(t, hot)) if hot else None, "second": t(g[6]) if valid(g.get(6)) else None,
                "hot_run": min(hot, key=t)["run"] if hot else None, "attempts": len(a),
                "problems": [f"run {i}: {g[i].get('invalid') or g[i].get('status')}" for i in sorted(g) if not valid(g[i])]
                            + [f"run {i} read path: {'; '.join(g[i]['read_path_failed'])}" for i in sorted(g) if valid(g[i]) and g[i].get("read_path_failed")],
                "hashes": {g[i].get("result_sha256") for i in g if g[i].get("status") == "ok"}}

    # Where the first runs on the default path (runs 2 and 6) got their bytes: the share of the received bytes that
    # the cache servers of the replica's zone already held, and the zone, which changes with every restart.
    zones = {}
    gpath = os.path.join(target, "raw", "results", "groups.jsonl")
    for g in (json.loads(line) for line in open(gpath)) if os.path.exists(gpath) else ():
        if g.get("query_ids"):
            zones[g["query_ids"][0].rsplit("-", 1)[0]] = g.get("cache_servers_zone") or {}

    def first_default(key, run):
        a = attempts.get(key)
        r = a[max(a)].get(run) if a else None
        rp = (r or {}).get("read_path") or {}
        got = rp.get("received_from_cache_servers_bytes")
        if not valid(r) or not got:
            return None
        return {"ms": t(r), "replica": r.get("served_by"), "zone": zones.get(r["query_id"].rsplit("-", 1)[0], {}).get(r.get("served_by")),
                "gib": got / 2**30, "had": min(1.0, rp.get("cache_servers_had_bytes", 0) / got)}

    def first_default_table(tag, size, reps):
        keys = sorted(k for k in attempts if k[0] == tag and k[1] == size and k[3] in reps)
        if not any(first_default(k, 2) or first_default(k, 6) for k in keys):
            return
        print(f"\nfirst runs on the default path: tag {tag}, {size} GiB. ms, GiB received from the cache servers, share of it they already held, replica and zone")
        print("\t".join(["query", "table", "run 2 ms", "GiB", "held", "replica", "zone", "run 6 ms", "GiB", "held", "replica", "zone"]))
        for k in keys:
            cells = [k[2], k[3]]
            for run in (2, 6):
                x = first_default(k, run)
                cells += [f(x["ms"]), f"{x['gib']:.2f}", f"{x['had']:.0%}", str(x["replica"]), str(x["zone"])] if x else ["", "", "", "", ""]
            print("\t".join(cells))

    modes = ("cold", "regional", "hot", "second")
    queries = sorted({k[2] for k in attempts if k[0] == base_tag})
    print(f"baseline: tag {base_tag}, {base_size} GiB. ms unstructured / structured, multiplier")
    print("\t".join(["query"] + [f"{m} unstr\t{m} struct\t{m} mult" for m in modes] + ["same result", "hot run u/s", "attempts u/s", "problems"]))
    mult = {m: [] for m in modes}
    base_u = {}
    for q in queries:
        u, s2 = group((base_tag, base_size, q, "unstructured")), group((base_tag, base_size, q, "structured"))
        base_u[q] = u
        cells = [q]
        for m in modes:
            a, b = (u or {}).get(m), (s2 or {}).get(m)
            x = a / max(b, 1) if a is not None and b is not None else None
            if x is not None:
                mult[m].append(x)
            cells += [f(a), f(b), f(x)]
        same = bool(u and s2 and len(u["hashes"]) == 1 and u["hashes"] == s2["hashes"])
        cells += ["yes" if same else "NO", f"{(u or {}).get('hot_run')}/{(s2 or {}).get('hot_run')}", f"{(u or {}).get('attempts')}/{(s2 or {}).get('attempts')}",
                  "; ".join([f"unstructured {p}" for p in (u or {}).get("problems", [])] + [f"structured {p}" for p in (s2 or {}).get("problems", [])]) or "none"]
        print("\t".join(cells))
    print("\t".join(["geometric mean"] + [f"\t\t{f(geo(mult[m]))} (n={len(mult[m])})" for m in modes]))
    first_default_table(base_tag, base_size, ("unstructured", "structured"))
    sizes = sorted({k[1] for k in attempts if k[0] == sweep_tag}, reverse=True)
    for size in sizes:
        print(f"\nsweep: tag {sweep_tag}, {size} GiB. structured ms at this size, ratio to unstructured at {base_size} GiB")
        print("\t".join(["query", "cold struct", "cold ratio", "hot struct", "hot ratio", "regional struct", "second struct", "attempts", "problems"]))
        ratios = {"cold": [], "hot": []}
        for q in queries:
            s2, u = group((sweep_tag, size, q, "structured")), base_u.get(q)
            cells = [q]
            for m in ("cold", "hot"):
                a, b = (s2 or {}).get(m), (u or {}).get(m)
                x = max(a, 1) / max(b, 1) if a is not None and b is not None else None
                if x is not None:
                    ratios[m].append(x)
                cells += [f(a), f(x)]
            cells += [f((s2 or {}).get("regional")), f((s2 or {}).get("second")), str((s2 or {}).get("attempts")), "; ".join((s2 or {}).get("problems", [])) or "none"]
            print("\t".join(cells))
        for m in ("cold", "hot"):
            g = geo(ratios[m])
            print(f"{m}: geometric mean of the ratios {f(g)} (n={len(ratios[m])} of {len(queries)}): "
                  + ("incomplete" if len(ratios[m]) < len(queries) else "meets the limit of 1.10" if g <= 1.10 else "does NOT meet the limit of 1.10"))
        first_default_table(sweep_tag, size, ("structured",))


def kept_text_log_lines(folder):
    """Lines of the text log kept by earlier readings (the files *text_log*.tsv of the folder): {query id: lines}.
    A replica that the control plane replaces takes its text log with it; what was read before it went stays here."""
    import csv
    import glob
    kept = {}
    for path in sorted(glob.glob(os.path.join(folder, "*text_log*.tsv"))):
        with open(path, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE):
                rec = {"replica": row.get("replica") or row.get("host") or "", "lowered": row.get("lowered") or "",
                       "reading": row.get("reading") or "", "memory": row.get("memory") or row.get("aggregation_memory") or "",
                       "in_order": row.get("in_order") or "", "in_order_lines": row.get("in_order_lines") or ""}
                old = kept.setdefault(row["query_id"], rec)
                for k, v in rec.items():
                    old[k] = old[k] or v
    return kept


def threads(target, name, tag=None, offline=False):
    import re
    load = lambda f: [json.loads(line) for line in open(os.path.join(target, "raw", "results", f))]
    vcpus = vcpu_by_query_id(load("groups.jsonl"))
    runs = [r for r in load("runs.jsonl") if tag in (None, r.get("tag")) and r.get("query_log")]
    out = os.path.join(HERE, "raw", "harness_test")
    os.makedirs(out, exist_ok=True)
    kept = kept_text_log_lines(out)
    before, available = len(kept), None
    if not offline:
        from chsql import Client, short_host
        client = Client("BENCH")
        days = sorted({r["query_id"].rsplit("-", 2)[-2][:8] for r in runs})
        prefixes = sorted({"bench-" + r["tag"] + "-" for r in runs})
        sql = f"""
            SELECT query_id, any(hostName()) AS host,
                   anyIf(message, logger_name = 'MemoryTrackerUtils') AS lowered,
                   anyIf(message, message LIKE 'Reading approx.%') AS reading,
                   anyIf(message, message LIKE 'Adjusting memory limit before external %') AS memory,
                   anyIf(message, message LIKE 'Reading % ranges in %order from part %') AS in_order,
                   countIf(message LIKE 'Reading % ranges in %order from part %') AS in_order_lines
            FROM clusterAllReplicas('default', system.text_log)
            WHERE event_date >= toDate(parseDateTimeBestEffort('{days[0]}')) AND event_date <= toDate(parseDateTimeBestEffort('{days[-1]}')) + 1
              AND ({' OR '.join(f"startsWith(query_id, '{x}')" for x in prefixes)})
              AND (logger_name = 'MemoryTrackerUtils' OR message LIKE 'Reading approx.%' OR message LIKE 'Adjusting memory limit before external %'
                   OR message LIKE 'Reading % ranges in %order from part %')
            GROUP BY query_id"""
        clean = lambda s: " ".join((s or "").split())
        for row in client.rows(sql, timeout=600):
            rec = {"replica": short_host(row["host"]), "lowered": clean(row["lowered"]), "reading": clean(row["reading"]), "memory": clean(row["memory"]),
                   "in_order": clean(row["in_order"]), "in_order_lines": str(row["in_order_lines"]) if int(row["in_order_lines"]) else ""}
            old = kept.setdefault(row["query_id"], rec)
            for k, v in rec.items():
                old[k] = v or old[k]
        available = client.rows("SELECT hostName() AS host, toString(min(event_time)) AS first_line, toString(max(event_time)) AS last_line, count() AS lines "
                                "FROM clusterAllReplicas('default', system.text_log) GROUP BY host ORDER BY host", timeout=600)
        available = [(short_host(a["host"]), a["first_line"], a["last_line"], a["lines"]) for a in available]
    with open(os.path.join(out, name + "_text_log.tsv"), "w", encoding="utf-8") as fh:
        fields = ("replica", "lowered", "reading", "memory", "in_order", "in_order_lines")
        fh.write("\t".join(("query_id",) + fields) + "\n")
        for qid in sorted(kept):
            fh.write("\t".join((qid,) + tuple(kept[qid].get(k, "") for k in fields)) + "\n")
    num = lambda pattern, text: (re.search(pattern, text or "") or [None, ""])[1]
    head = ("tag", "size", "query", "table", "run", "replica", "sent with", "ms", "cpu slots acquired", "vCPU - 1", "fewer", "reason",
            "cores used", "threads lowered to", "threads requested", "streams", "streams reading in key order", "marks selected",
            "ranges selected", "available memory GiB", "page cache GiB before")
    kinds = ("all slots", "fewer: lowered for lack of free memory", "fewer: the read step has fewer streams",
             "fewer: read in key order with fewer streams", "fewer: few marks selected, no line of the read step", "fewer: not explained")
    lines, listed, tally, marks_of = ["\t".join(head)], [], {}, {k: [] for k in kinds}
    for r in runs:
        ql, t = r["query_log"], kept.get(r["query_id"], {})
        pe = ql.get("profile_events") or {}
        slots, vcpu, cores = cpu_of_run(r, vcpus)
        to, streams = num(r"to (\d+) \(", t.get("lowered")), num(r"with (\d+) streams", t.get("reading"))
        ordered = t.get("in_order_lines") or ""      # one line per stream that reads the part in the order of its key
        marks, ranges = pe.get("SelectedMarks"), pe.get("SelectedRanges")
        fewer = bool(vcpu) and slots < vcpu - 1
        if not fewer:
            reason, kind = "", kinds[0]
        elif to:
            reason, kind = f"the server lowered the number of threads to {to} for lack of free memory (text log)", kinds[1]
        elif streams and int(streams) < vcpu:
            reason, kind = f"the read step has {streams} stream" + ("" if streams == "1" else "s") + f" for {marks} marks (text log)", kinds[2]
        elif ordered and int(ordered) < vcpu:
            reason, kind = (f"the part is read in the order of its key by {ordered} stream" + ("" if ordered == "1" else "s")
                            + f" for {marks} marks (text log)"), kinds[3]
        elif marks is not None and int(marks) <= FEW_MARKS:
            reason, kind = f"{marks} marks in {ranges} range" + ("" if str(ranges) == "1" else "s") + " selected (record of the run); the text log has no line of the read step", kinds[4]
        else:
            reason, kind = ("no line in the text log" if not t else "not explained by the text log"), kinds[5]
        counts = tally.setdefault((r["tag"], int(r["size_gib"])), {})
        counts[kind] = counts.get(kind, 0) + 1
        if marks is not None:
            marks_of[kind].append(int(marks))
        row = "\t".join(str(x) for x in (
            r["tag"], r["size_gib"], r["query"], r["representation"], r["run"], r.get("served_by"),
            ", ".join(f"{k} = {v}" for k, v in (r.get("extra_settings") or {}).items()) or "defaults", ql["query_duration_ms"],
            slots, "" if not vcpu else vcpu - 1, "yes" if fewer else "", reason, f"{cores:.2f}",
            to, num(r"\((\d+) requested", t.get("lowered")), streams, ordered, "" if marks is None else marks, "" if ranges is None else ranges,
            num(r"available system memory: ([0-9.]+) GiB", t.get("memory")),
            f"{(r.get('state_before') or {}).get('page_cache_bytes', 0) / 2**30:.2f}" if r.get("state_before") else ""))
        lines.append(row)
        if fewer:
            listed.append(row)
    table = ["\t".join(("tag", "size", "runs") + kinds)] + [
        "\t".join(str(x) for x in (k[0], k[1], sum(v.values())) + tuple(v.get(kind, 0) for kind in kinds)) for k, v in tally.items()]
    spread = ["marks selected by the runs of each kind (smallest to largest): " + "; ".join(
        f"{kind}: {min(v):,} to {max(v):,}" for kind, v in marks_of.items() if v)]
    with open(os.path.join(out, name + ".tsv"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    with_lines = len([r for r in runs if r["query_id"] in kept])
    source = [f"text log lines: {before} query ids kept from earlier readings, {len(kept)} after this one"
              + (" (offline: the service was not asked)" if offline else "") + f"; {with_lines} of the {len(runs)} runs listed have a line"]
    if available is not None:
        source += ["text log of the replicas at this reading (replica, first line, last line, lines): "
                   + "; ".join(f"{a[0]} {a[1]} to {a[2]}, {int(a[3]):,}" for a in available)]
    text = ["CPU slots acquired by each run against the vCPU of its replica minus one (runs.jsonl, groups.jsonl), with the",
            "reason for fewer: from the text log of the service where it has a line for the run, otherwise from the marks",
            f"the run selected. Every run: {name}.tsv; the text log lines: {name}_text_log.tsv", ""] + table + [""] + spread + source + [
            "", f"runs with fewer CPU slots than vCPU - 1: {len(listed)} of {len(runs)}", lines[0]] + listed
    with open(os.path.join(out, name + ".txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(text) + "\n")
    print("\n".join(text))


# a read of at most this many marks counts as too small for more than one stream when the text log has no line of the
# read step for it (a read in the order of the key logs none); 20 marks are 163,840 rows at 8,192 rows per mark
FEW_MARKS = 20
PARTS_CODEC_SQL = ("SELECT database, table, name, default_compression_codec, rows FROM system.parts "
                   "WHERE database = 'bench' AND active ORDER BY table")
THREAD_SETTING = "max_threads_min_free_memory_per_thread"
THREAD_SETTINGS_SQL = (
    ("SELECT name, value, default, changed FROM system.settings WHERE name LIKE '%min_free_memory_per_thread%'", None),
    ("SELECT name, value FROM system.server_settings WHERE name IN ('max_server_memory_usage', "
     "'max_server_memory_usage_to_ram_ratio', 'page_cache_max_size', 'page_cache_min_size')", None),
    # what a query sees when the client sends the setting with it, as the control session does with every run
    (f"SELECT getSetting('{THREAD_SETTING}') AS value_seen_by_a_query_sent_with_the_setting_0", {THREAD_SETTING: 0}),
    # beyond the two statements asked for: the settings that decide how many streams a read gets, and what the
    # server tracks as memory at this moment (the limit works on the server's memory limit minus this)
    ("SELECT name, value, changed FROM system.settings WHERE name IN ('max_threads', 'use_concurrency_control', "
     "'merge_tree_min_rows_for_concurrent_read', 'merge_tree_min_bytes_for_concurrent_read', "
     "'merge_tree_min_rows_for_concurrent_read_for_remote_filesystem', "
     "'merge_tree_min_bytes_for_concurrent_read_for_remote_filesystem') ORDER BY name", None),
    ("SELECT metric, value FROM system.metrics WHERE metric = 'MemoryTracking'", None),
)


# what the server itself says the setting does (the description column of system.settings)
THREAD_SETTING_DESCRIPTION_SQL = (
    ("SELECT name, type, default, description FROM system.settings WHERE name LIKE '%min_free_memory_per_thread%' "
     "FORMAT Vertical", None),
)


def record_statements(name, statements, every_replica=False, replica=None):
    """Send read-only statements to one replica (the first by name, or the one named) or to every replica, and save
    each statement with its result as runs/large/raw/config/<name>.txt. Replicas are named by their short id."""
    import time
    from chsql import Client, QueryError, cluster_probe, short_host
    base = Client("BENCH")
    names = sorted(r["replica"] for r in cluster_probe(base)["replicas"])
    names = names if every_replica else [replica or names[0]]
    text = [f"-- {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}; written by runs/large/harness_test.py"]
    for rep in names:
        client = base.pin(rep)
        who = client.rows("SELECT hostName() AS host, version() AS version, uptime() AS uptime_s")[0]
        text += ["", f"-- replica {short_host(who['host'])}, server {who['version']}, uptime {who['uptime_s']} s"]
        for sql, settings in statements:
            if settings:
                text.append("-- sent with " + ", ".join(f"{k} = {v}" for k, v in settings.items()))
            try:
                answer = client.query(sql, settings=settings, fmt="TabSeparatedWithNames")["text"].rstrip("\n")
            except QueryError as exc:       # an answer too: the statement stays in the record with what the server said
                answer = "-- the server refused the statement: " + (str(exc).splitlines() or ["error"])[0][:300]
            text += [sql, "", answer, ""]
    out = os.path.join(HERE, "raw", "config")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, name + ".txt"), "w") as fh:
        fh.write("\n".join(text) + "\n")
    print("\n".join(text))


def control(target, control_tag="thread_control", base_tag="baseline", size=32):
    """The control session against the baseline: the same groups with one more setting on every run."""
    import math
    load = lambda f: [json.loads(line) for line in open(os.path.join(target, "raw", "results", f))]
    vcpus = vcpu_by_query_id(load("groups.jsonl"))
    attempts = {}
    for r in load("runs.jsonl"):
        if r.get("restart") and int(r["size_gib"]) == int(size) and r["tag"] in (control_tag, base_tag):
            attempts.setdefault((r["tag"], r["query"], r["representation"]), {}).setdefault(r["query_id"].rsplit("-", 2)[-2], {})[r["run"]] = r
    valid = lambda r: bool(r) and r.get("status") == "ok" and r.get("query_log") and not r.get("invalid") and r.get("served_by_expected_replica", True)
    t = lambda r: int(r["query_log"]["query_duration_ms"])
    geo = lambda v: math.exp(sum(math.log(x) for x in v) / len(v))

    def group(tag, q, rep):
        a = attempts.get((tag, q, rep))
        if not a:
            return None
        g = a[max(a)]
        hot = [g[i] for i in (2, 3, 4, 5) if valid(g.get(i))]
        best = min(hot, key=t) if hot else None
        first = valid(g.get(2)) and g[2].get("first_run_on_default_path") and not g[2].get("read_path_failed")
        out = {"cold": t(g[1]) if valid(g.get(1)) else None, "regional": t(g[2]) if first else None,
               "hot": t(best) if best else None, "second": t(g[6]) if valid(g.get(6)) else None, "hot_run": best["run"] if best else None,
               "runs": {i: (t(g[i]),) + cpu_of_run(g[i], vcpus) for i in sorted(g) if g[i].get("query_log")},
               "sent": sorted({f"{k} = {v}" for i in g for k, v in (g[i].get("extra_settings") or {}).items()}),
               "problems": [f"run {i}: {g[i].get('invalid') or g[i].get('status')}" for i in sorted(g) if not valid(g[i])]}
        return out

    queries = sorted({k[1] for k in attempts if k[0] == base_tag})
    controlled = sorted({k[1] for k in attempts if k[0] == control_tag})
    modes = ("cold", "regional", "hot", "second")
    print(f"control session: tag {control_tag}, {size} GiB, queries {', '.join(controlled)}; baseline: tag {base_tag}")
    for q in controlled:
        for rep in ("unstructured", "structured"):
            for tag in (base_tag, control_tag):
                g = group(tag, q, rep)
                if not g:
                    continue
                print(f"{q} {rep} {tag}: sent with {'; '.join(g['sent']) or 'defaults'}; problems: {'; '.join(g['problems']) or 'none'}")
                print("   run: ms, threads (CPU slots + 1) of vCPU, cores used:  " + "   ".join(
                    f"{i}: {v[0]:,} ms, {v[1] + 1} of {v[2]}, {v[3]:.1f}" for i, v in g["runs"].items()))
    print("\nquery\tfigure\tbaseline unstr\tbaseline struct\tbaseline mult\tcontrol unstr\tcontrol struct\tcontrol mult\tunstr control / baseline\tstruct control / baseline"
          "\tcontrol unstr over baseline struct")
    mult = {tag: {m: {} for m in modes} for tag in (base_tag, control_tag)}
    mixed = {m: {} for m in modes}      # the control's unstructured time over the baseline's structured time
    for q in queries:
        for tag in (base_tag, control_tag):
            u, s2 = group(tag, q, "unstructured"), group(tag, q, "structured")
            for m in modes:
                if u and s2 and u[m] is not None and s2[m] is not None:
                    mult[tag][m][q] = u[m] / max(s2[m], 1)
        u, s2 = group(control_tag, q, "unstructured"), group(base_tag, q, "structured")
        for m in modes:
            if u and s2 and u[m] is not None and s2[m] is not None:
                mixed[m][q] = u[m] / max(s2[m], 1)
    for q in controlled:
        bu, bs, cu, cs = (group(tag, q, rep) or {} for tag in (base_tag, control_tag) for rep in ("unstructured", "structured"))
        for m in modes:
            cell = lambda g: "" if g.get(m) is None else f"{g[m]:,}"
            ratio = lambda c, b: "" if c.get(m) is None or b.get(m) is None else f"{c[m] / max(b[m], 1):.3f}"
            x = lambda tag: "" if q not in mult[tag][m] else f"{mult[tag][m][q]:.3f}"
            print("\t".join((q, m, cell(bu), cell(bs), x(base_tag), cell(cu), cell(cs), x(control_tag), ratio(cu, bu), ratio(cs, bs),
                             "" if q not in mixed[m] else f"{mixed[m][q]:.3f}")))
    print("\ngeometric mean of the multipliers over the queries of the baseline, and with the control's values in place of the baseline's for "
          + ", ".join(controlled))
    print("figure\tbaseline\twith the control substituted (both tables from the control)"
          "\twith the control's unstructured time over the baseline's structured time\tqueries\tsubstituted")
    for m in modes:
        base = mult[base_tag][m]
        sub = {**base, **{q: v for q, v in mult[control_tag][m].items() if q in base}}
        mix = {**base, **{q: v for q, v in mixed[m].items() if q in base}}
        if base:
            print(f"{m}\t{geo(list(base.values())):.3f}\t{geo(list(sub.values())):.3f}\t{geo(list(mix.values())):.3f}"
                  f"\t{len(base)}\t{len([q for q in mult[control_tag][m] if q in base])}")


def replica_cpu(target, name="cpu_seconds_per_replica"):
    """CPU seconds of the same work on different replicas (from the stored records; no service is asked).

    Run 2 and run 6 of a group are the same statement on two replicas, both on the default read path. A filter
    that the condition cache narrows makes run 2 read fewer rows than run 6, so only groups whose two runs read the
    same rows (within 0.1 percent) are compared, and only where each used at least one CPU second. Run 6 does a
    little more than run 2: it loads the mark files and the primary index."""
    import collections
    import statistics
    load = lambda f: [json.loads(line) for line in open(os.path.join(target, "raw", "results", f))]
    vcpus = vcpu_by_query_id(load("groups.jsonl"))
    attempts = {}
    for r in load("runs.jsonl"):
        if r.get("restart") and r.get("query_log"):
            attempts.setdefault((r["tag"], int(r["size_gib"]), r["query"], r["representation"]), {}).setdefault(
                r["query_id"].rsplit("-", 2)[-2], {})[r["run"]] = r
    groups = {k: a[max(a)] for k, a in attempts.items()}
    order = sorted(groups, key=lambda k: (min(g["query_log"]["started_at"] for g in groups[k].values()), k))
    ok = lambda r: bool(r) and r.get("status") == "ok" and not r.get("invalid")
    cpu = lambda r: int(r["query_log"]["profile_events"].get("OSCPUVirtualTimeMicroseconds", 0) or 0) / 1e6
    rows = lambda r: int(r["query_log"].get("read_rows") or 0)
    ms = lambda r: int(r["query_log"]["query_duration_ms"])
    text = ["CPU seconds of the same work on different replicas (runs.jsonl; OSCPUVirtualTimeMicroseconds of the run).",
            "Run 2 and run 6 of a group are the same statement on two replicas, on the default read path. Compared are the",
            "groups whose two runs read the same rows (within 0.1 percent) and used at least one CPU second each. Run 6",
            "also loads the mark files and the primary index, which run 2 has in memory.", "",
            "tag\tsize\tquery\ttable\trun 2 on\tCPU s\trun 6 on\tCPU s\trows read (run 2)\trun 2 / run 6"]
    pairs = collections.defaultdict(list)
    more = collections.Counter()
    compared = left_out = 0
    for k in order:
        g = groups[k]
        a, b = g.get(2), g.get(6)
        if not (ok(a) and ok(b)):
            continue
        if abs(rows(a) - rows(b)) > 0.001 * max(rows(a), rows(b), 1) or min(cpu(a), cpu(b)) < 1:
            left_out += 1
            continue
        compared += 1
        x = cpu(a) / cpu(b)
        text.append("\t".join((k[0], str(k[1]), k[2], k[3], a["served_by"], f"{cpu(a):.1f}", b["served_by"], f"{cpu(b):.1f}",
                               f"{rows(a):,}", f"{x:.3f}")))
        first, second = sorted((a["served_by"], b["served_by"]))
        pairs[(first, second)].append((x if a["served_by"] == first else 1 / x, "run 2" if a["served_by"] == first else "run 6"))
        more[(a["served_by"] if x > 1 else b["served_by"], "more")] += 1
        more[(b["served_by"] if x > 1 else a["served_by"], "less")] += 1
    text += ["", f"groups compared: {compared}; left out because run 2 read other rows than run 6 or a run used less than one CPU second: {left_out}",
             "", "replica A\treplica B\tgroups\tCPU seconds A / B: smallest\tmedian\tlargest\tgroups in which A used more\tB used more"
             "\tsmallest to largest with A as run 2\twith A as run 6"]
    for (a, b), v in sorted(pairs.items()):
        x = [y[0] for y in v]
        part = lambda which: (lambda z: f"{min(z):.3f} to {max(z):.3f} ({len(z)})" if z else "none")([y[0] for y in v if y[1] == which])
        text.append("\t".join((a, b, str(len(x)), f"{min(x):.3f}", f"{statistics.median(x):.3f}", f"{max(x):.3f}",
                               str(sum(1 for y in x if y > 1)), str(sum(1 for y in x if y < 1)), part("run 2"), part("run 6"))))
    text += ["", "replica\tgroups in which it used more CPU seconds than the other replica\tfewer"]
    for rep in sorted({r for r, _ in more}):
        text.append(f"{rep}\t{more[(rep, 'more')]}\t{more[(rep, 'less')]}")
    text += ["", "The hot run of every group (fastest valid run of 2 to 5), in the order the groups ran:",
             "tag\tsize\tquery\ttable\treplica\thot run\tms\tthreads (CPU slots + 1)\tvCPU\tcores used\tCPU s"]
    for k in order:
        g = groups[k]
        hot = [g[i] for i in (2, 3, 4, 5) if ok(g.get(i))]
        if not hot:
            continue
        best = min(hot, key=ms)
        slots, vcpu, cores = cpu_of_run(best, vcpus)
        text.append("\t".join((k[0], str(k[1]), k[2], k[3], best["served_by"], str(best["run"]), f"{ms(best):,}", str(slots + 1),
                               str(vcpu), f"{cores:.2f}", f"{cpu(best):.2f}")))
    out = os.path.join(target, "raw", "harness_test", name + ".txt")
    with open(out, "w") as fh:
        fh.write("\n".join(text) + "\n")
    print("\n".join(text))


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "parts_codec":
        record_statements(sys.argv[2] if len(sys.argv) > 2 else "final_parts_default_codec", ((PARTS_CODEC_SQL, None),),
                          replica=sys.argv[3] if len(sys.argv) > 3 else None)
    elif len(sys.argv) >= 2 and sys.argv[1] == "thread_settings":
        record_statements(sys.argv[2] if len(sys.argv) > 2 else "thread_control_settings", THREAD_SETTINGS_SQL, every_replica=True)
    elif len(sys.argv) >= 2 and sys.argv[1] == "thread_setting_description":
        record_statements(sys.argv[2] if len(sys.argv) > 2 else "thread_setting_description", THREAD_SETTING_DESCRIPTION_SQL)
    elif len(sys.argv) >= 3 and sys.argv[1] == "replica_cpu":
        replica_cpu(os.path.abspath(sys.argv[2]), *sys.argv[3:4])
    elif len(sys.argv) >= 3 and sys.argv[1] == "control":
        control(os.path.abspath(sys.argv[2]), *sys.argv[3:5], *([int(sys.argv[5])] if len(sys.argv) > 5 else []))
    elif len(sys.argv) >= 4 and sys.argv[1] == "threads":
        threads(os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] != "all" else None,
                offline="offline" in sys.argv[5:])
    elif len(sys.argv) >= 3 and sys.argv[1] == "prepare":
        prepare(os.path.abspath(sys.argv[2]))
    elif len(sys.argv) >= 4 and sys.argv[1] == "summary":
        summary(os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None, sys.argv[5] if len(sys.argv) > 5 else None)
    elif len(sys.argv) >= 3 and sys.argv[1] == "figures":
        figures(os.path.abspath(sys.argv[2]), *(sys.argv[3:4] or ["baseline"]), int(sys.argv[4]) if len(sys.argv) > 4 else 32,
                *(sys.argv[5:6] or ["sweep"]))
    else:
        sys.exit(__doc__)
