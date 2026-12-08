#!/usr/bin/env python3
"""Phase 8: check the generated report against the raw records, with code of its own: every number is recomputed
here from the raw files, not taken from the builder. (One module is shared with the builder, scripts/findings.py,
and only to compare the READMEs in the repository with what their texts give for the data of the page.)

One run checks one dataset, the one BENCH_DATASET names (default: small). It reads that dataset's raw records
directly (raw/results/runs.jsonl and groups.jsonl and the other files under its raw/ folder), recomputes every
headline number and compares it with the dataset's data embedded in the page. It checks the integrity conditions
the method relies on; these depend on how the dataset's service reads table data (dataset.json, protocol.read_path).
It checks that what the page says about the run is what the files in the dataset's report/ folder say, that every
section has data or a line that says why it is left out, and that nothing in those files is still marked as open.
It checks the findings of the dataset, runs/<dataset>/README.md: that the file is what its text (report/findings.md)
gives with the data block of the page, that its headline figures are the ones recomputed here from the raw records,
and that every file it links to exists.

A page holds one dataset or several. The top-level index.html holds the default dataset and every other dataset
whose baseline is complete, one tab per dataset. For that page the run for the default dataset also
checks that the page holds exactly those datasets, and runs this script once more for each of the others, so
that every dataset's part of the page is checked against that dataset's own raw files.

Threads. The threads a run got are in its query log row (ConcurrencyControlSlotsAcquired plus one). The script
recomputes them, the runs that got fewer threads than they could have used (fewer than the replica has vCPU and
fewer than another run of the same query on the same table that read no more rows) and the values marked for it
(a hot value when any of runs 2 to 5 of its group is such a run), and compares all of it with the page. A page of
a dataset without such a run must say nothing about threads. A control session (--control-tag) repeats some
queries with a setting sent with every run: its records are held to the baseline's protocol plus that setting,
and its table, both hot geometric means and the second reading of the sweep's hot ratio are recomputed.

Exits non-zero if anything is wrong.

Usage: verify_report.py [--html index.html] [--baseline-tag baseline] [--baseline-size 32] [--sweep-tag sweep]
                        [--control-tag thread_control]
       BENCH_DATASET=large verify_report.py        the page of the large run alone, runs/large/index.html
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys

from dataset import DATASET, DEFAULT_DATASET, EXPECTED_ROWS, MEASURE_VERSION_PREFIX, REPO, REPO_URL, ROOT, setting  # noqa: E402,F401  see dataset.py
import findings  # noqa: E402  the README of a dataset is its findings text filled from the data block (README checks below)

# How the dataset's service reads table data (dataset.json, protocol.read_path): through a cache on the replica's
# disk (the default dataset), or through the page cache in the replica's memory and cache servers shared in the
# region (runs/large). It decides what proves that a run was cold.
READ_PATH = setting("protocol.read_path", "local_disk_cache")
DISTRIBUTED = READ_PATH == "distributed_cache"
COLD_SETTINGS = dict(setting("protocol.cold_run_settings", {}) or {})    # sent with run 1 on the distributed read path
# What a cold run on the distributed read path may still take from the page cache and the cache servers: the column
# statistics of a part, which the server loads on its own path whatever a query sets (methodology of the large run).
THREAD_EVENT = "ConcurrencyControlSlotsAcquired"    # CPU slots a query acquired beyond the one it always has (query log)
# The allowance goes by size: one block of the page cache per part read. The number of packets the cache servers used
# to deliver it is not a criterion (the same 13,002 bytes arrived in one, two or three packets in the large run).
STATISTICS_ALLOWANCE = {"page_cache_misses": 1, "bytes": 2 ** 20}     # per part read

problems, checks = [], 0


def check(ok, what):
    global checks
    checks += 1
    if not ok:
        problems.append(what)
    return ok


def close(a, b, rel=1e-9):
    return a is not None and b is not None and abs(a - b) <= rel * max(abs(a), abs(b), 1e-12)


def geo(vals):
    # as in build_report.py: exactly rounded sum, independent of the Python version
    return math.exp(math.fsum(math.log(v) for v in vals) / len(vals)) if vals else None


def jl(path):
    if not os.path.exists(path):
        return []
    with open(path) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def jf(path):
    if not os.path.exists(path):
        return None
    with open(path) as fh:
        return json.load(fh)


def squeeze(text):
    """Text with every run of whitespace as one space: two texts are compared by what they say, not by their layout."""
    return " ".join((text or "").split())


rel = lambda path: os.path.relpath(path, REPO).replace(os.sep, "/")   # a path as a reader of the repository names it


def findings_text():
    path = os.path.join(ROOT, "report", "findings.md")
    return open(path).read() if os.path.exists(path) else ""


FINDINGS_TEXT = findings_text()


def local_links(text, folder):
    """Relative links of a Markdown text that point nowhere: [(link, why)]. Links to the web and to mail are left alone."""
    bad = []
    slugs = lambda t: {re.sub(r"[^a-z0-9 \-]", "", h.lower()).strip().replace(" ", "-") for h in re.findall(r"(?m)^#+\s+(.*)$", t)}
    heads = slugs(text)
    for link in re.findall(r"\]\(([^)\s]+)\)", text):
        if re.match(r"[a-z]+:", link):
            continue
        target, _, anchor = link.partition("#")
        if not target:
            if anchor not in heads:
                bad.append((link, "no heading of that name in the document"))
            continue
        path = os.path.normpath(os.path.join(folder, target))
        if not os.path.exists(path):
            bad.append((link, "no such file"))
        elif anchor and path.endswith(".md") and anchor not in slugs(open(path).read()):
            bad.append((link, "no heading of that name in the file it points to"))
    return bad


def readme_checks(D):
    """The findings of the dataset, runs/<dataset>/README.md: current, complete, and consistent with this script's own
    figures. The sentences are computed by scripts/findings.py from the data block, which the checks above compare
    with the raw records; here the file in the repository is compared with what that gives now."""
    text_path, readme_path = os.path.join(ROOT, "report", "findings.md"), os.path.join(ROOT, "README.md")
    if not check(os.path.exists(text_path), f"{rel(text_path)} is missing: the text of the dataset's README"):
        return
    for point in re.findall(r"(?s)<!--\s*OPEN:\s*(.*?)-->", FINDINGS_TEXT):
        check(False, f"open point in {rel(text_path)}: {squeeze(point)}")
    if not check(os.path.exists(readme_path), f"{rel(readme_path)} is missing: build it with scripts/build_report.py"):
        return
    readme = open(readme_path).read()
    try:
        now = findings.readme(DATASET, FINDINGS_TEXT, D)
    except SystemExit as exc:
        check(False, f"{rel(readme_path)} cannot be generated: {exc}")
        return
    check(readme == now, f"{rel(readme_path)} is not what {rel(text_path)} gives with the data of the page: build it again with scripts/build_report.py")
    check("{{" not in readme and "<!-- OPEN" not in readme, f"{rel(readme_path)} has an unfilled placeholder or an open point")
    for link, why in local_links(readme, ROOT):
        check(False, f"{rel(readme_path)} links to {link}: {why}")
    # the headline figures, formatted from this script's own recomputation of the baseline (HEADLINE is filled by block_checks)
    for name, value in HEADLINE.items():
        check(f"| {value} |" in readme or f"**{value}**" in readme, f"{rel(readme_path)} does not carry the {name} this script computes from the raw records ({value})")
    print(f"findings: {rel(readme_path)} is current ({len(readme):,} characters), its links resolve, headline figures {HEADLINE}")


HEADLINE = {}


def latest_groups(root):
    """{(tag, size, query, representation): runs of the latest attempt, by run number}; restart-per-group records."""
    latest = {}
    for r in jl(os.path.join(root, "raw", "results", "runs.jsonl")):
        if not r.get("restart"):
            continue
        key = (r["tag"], r["size_gib"], r["query"], r["representation"])
        stamp = r["query_id"].rsplit("-", 2)[-2]
        if key not in latest or stamp > latest[key][0]:
            latest[key] = (stamp, [])
        if stamp == latest[key][0]:
            latest[key][1].append(r)
    return {k: sorted(v[1], key=lambda r: r["run"]) for k, v in latest.items()}


def usable(r):
    return r["status"] == "ok" and r.get("query_log") and not r.get("invalid") and r.get("served_by_expected_replica", True)


def baseline_complete(root, tag):
    """Whether a dataset has results to show: a repeated run on record for both tables of every query at the
    dataset's baseline size, with its time or with the error or timeout that took its place (a failed query is a
    result, and every run that is not ok is reported as a problem further down). Computed from the dataset's raw
    records and its catalogue, not from a page."""
    cat = jf(os.path.join(root, "queries", "catalog.json")) or {}
    size = int((((jf(os.path.join(root, "dataset.json")) or {}).get("protocol") or {}).get("baseline_size_gib")) or 32)
    groups = latest_groups(root)
    ids = [q["id"] for q in cat.get("queries", [])]
    have = sum(1 for q in ids if all(any(2 <= r["run"] <= 5 for r in groups.get((tag, size, q, rep), []))
                                     for rep in ("structured", "unstructured")))
    return bool(ids) and have == len(ids), have, len(ids)


# ---------------------------------------------------------------------------------------------------------------------
# the page as a whole: which datasets it holds
# ---------------------------------------------------------------------------------------------------------------------
def page_checks(ALL, args):
    """The top-level page: the default dataset, and every dataset under runs/ whose baseline is complete. Returns the
    names of the other datasets in the page."""
    held = list(ALL["datasets"]) if "datasets" in ALL else [(ALL.get("run") or {}).get("name")]
    want = [DEFAULT_DATASET]
    base = os.path.join(REPO, "runs")
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        root = os.path.join(base, name)
        if name == DEFAULT_DATASET or not os.path.exists(os.path.join(root, "raw", "results", "runs.jsonl")):
            continue
        complete, have, n = baseline_complete(root, args.baseline_tag)
        print(f"dataset {name}: {have} of {n} queries have a repeated run for both tables at its baseline size: "
              + ("belongs in the page" if complete else "does not belong in the page yet"))
        if complete:
            want.append(name)
    check(sorted(held, key=str) == sorted(want), f"the page holds the datasets {held}; the raw records call for {want}")
    if "datasets" in ALL:
        order = ALL.get("order") or []
        check(order[:1] == [DEFAULT_DATASET] and sorted(order) == sorted(held) and len(set(order)) == len(order),
              f"the tabs list {order}; the page holds {held} and the default dataset comes first")
        for name in held:
            run = jf(os.path.join(REPO, "runs", name, "report", "run.json")) or {}
            check((ALL.get("labels") or {}).get(name) == run.get("label") and bool(run.get("label")),
                  f"tab label of {name}: {(ALL.get('labels') or {}).get(name)!r} in the page, {run.get('label')!r} in its report/run.json")
            check((ALL.get("notes") or {}).get(name) == (run.get("note") or ""),
                  f"tab note of {name}: {(ALL.get('notes') or {}).get(name)!r} in the page, {run.get('note')!r} in its report/run.json")
            check(((ALL["datasets"][name].get("run") or {}).get("name")) == name, f"the block {name} of the page says it is dataset {(ALL['datasets'][name].get('run') or {}).get('name')}")
    return [n for n in held if n and n != DEFAULT_DATASET]


def document_checks(ALL):
    """The documents at the top of the repository: README.md is what its text (report/readme.md) gives with the data
    of the page, and no document links to a file that is not there or goes out with a placeholder in it."""
    text_path, readme_path = os.path.join(REPO, "report", "readme.md"), os.path.join(REPO, "README.md")
    blocks = ALL["datasets"] if "datasets" in ALL else {DATASET: ALL}
    if check(os.path.exists(text_path) and os.path.exists(readme_path), "README.md or its text report/readme.md is missing"):
        try:
            now = findings.top_readme(open(text_path).read(), blocks)
            check(open(readme_path).read() == now, "README.md is not what report/readme.md gives with the data of the page: build it again with scripts/build_report.py")
        except SystemExit as exc:
            check(False, f"README.md cannot be generated: {exc}")
    for name in ("README.md", "REVIEW.md", os.path.join("reproduce", "README.md"), os.path.join("reproduce", "tests", "README.md")):
        path = os.path.join(REPO, name)
        if not check(os.path.exists(path), f"{name} is missing"):
            continue
        text = open(path).read()
        check("{{" not in text, f"{name} has an unfilled placeholder")
        for link, why in local_links(text, os.path.dirname(path)):
            check(False, f"{name} links to {link}: {why}")
    check(os.path.exists(os.path.join(REPO, "LICENSE")), "LICENSE is missing")
    # The instructions show the last lines of a run as an example. The published figures in it are those of the page.
    example = os.path.join(REPO, "reproduce", "README.md")
    if os.path.exists(example) and "small" in blocks:
        agg = blocks["small"]["baseline"]["aggregate"]
        for mode, shown in re.findall(r"result: (hot|cold) \([^)]*\):[^\n]*Published run: ([0-9.]+)x", open(example).read()):
            check(shown == f"{agg[mode]['geo_mean']:.2f}", f"reproduce/README.md shows {shown}x as the published {mode} figure of the default "
                                                           f"dataset in its example, the page has {agg[mode]['geo_mean']:.2f}x")
    print("documents: README.md is current; the links of README.md, REVIEW.md and reproduce/README.md resolve")


def other_dataset(name, args):
    """This script again, for another dataset of the same page: its own constants, its own raw files."""
    cmd = [sys.executable, os.path.abspath(__file__), "--html", os.path.abspath(args.html), "--baseline-tag", args.baseline_tag, "--sweep-tag", args.sweep_tag]
    if args.control_tag:
        cmd += ["--control-tag", args.control_tag]
    done = subprocess.run(cmd, env={**os.environ, "BENCH_DATASET": name}, capture_output=True, text=True)
    out = done.stdout + done.stderr
    print(f"\n---- dataset {name} " + "-" * 60)
    for line in out.splitlines():
        if line.strip():
            print(f"  [{name}] {line}")
    m = re.search(r"(\d+) checks, (\d+) problems", out)
    global checks
    if not check(bool(m), f"dataset {name}: its part of the page could not be checked (exit code {done.returncode})"):
        return
    checks += int(m.group(1))
    listed = [line.split("PROBLEM:", 1)[1].strip() for line in out.splitlines() if "PROBLEM:" in line]
    for p in listed:
        problems.append(f"[{name}] {p}")
    if int(m.group(2)) > len(listed):
        problems.append(f"[{name}] and {int(m.group(2)) - len(listed)} more problems, see the output above")
    print(f"---- dataset {name}: {m.group(1)} checks, {m.group(2)} problems " + "-" * 30)


# ---------------------------------------------------------------------------------------------------------------------
# one dataset
# ---------------------------------------------------------------------------------------------------------------------
def distributed_run_checks(name, r, pe, sc, noted, sess):
    """The distributed read path, run by run, from the counters of the run's own query log row. sess: the settings
    the run's session sends with every run on top of the query settings (a control session; empty otherwise)."""
    g = lambda k: int(pe.get(k, 0) or 0)
    run, parts = r["run"], max(int(pe.get("SelectedParts", 0) or 0), 1)
    check(g("CachedReadBufferReadFromCacheBytes") + g("CachedReadBufferReadFromSourceBytes") == 0,
          f"{name} run {run}: bytes were read through the local disk cache, which this read path does not use")
    if run == 1:
        # cold: sent with the cold-run settings, read from object storage by the replica itself, and neither the page
        # cache nor the cache servers used beyond the column statistics of the parts read
        for k, v in COLD_SETTINGS.items():
            check(str(sc.get(k)) == str(v), f"{name} run 1: {k} is {sc.get(k)} in query_log, a cold run is sent with {v}")
        check((r.get("extra_settings") or {}) == {**sess, **COLD_SETTINGS} and r.get("read_path_expected") == "cold", f"{name} run 1: the harness did not send it as the cold run ({r.get('extra_settings')}, {r.get('read_path_expected')})")
        check(g("ReadBufferFromS3Bytes") > 0 and g("S3GetObject") > 0, f"{name} run 1: the replica read nothing from object storage itself")
        a = STATISTICS_ALLOWANCE
        within = (g("PageCacheMisses") <= a["page_cache_misses"] * parts
                  and g("DistrCacheReceivedDataPacketsBytes") <= a["bytes"] * parts and g("PageCacheReadBytes") <= a["bytes"] * parts)
        check(within, f"{name} run 1: the page cache or the cache servers were used beyond the statistics of {parts} part(s): "
                      f"{g('PageCacheMisses')} page cache misses, {g('PageCacheReadBytes')} bytes through the page cache, "
                      f"{g('DistrCacheReceivedDataPacketsBytes')} bytes in {g('DistrCacheReceivedDataPackets')} packets from the cache servers")
        if within and g("DistrCacheReceivedDataPacketsBytes"):
            noted.append(g("DistrCacheReceivedDataPacketsBytes"))
        check(g("QueryConditionCacheHits") == 0, f"{name} run 1: query condition cache hit on a first run")
        check(g("MarkCacheMisses") > 0, f"{name} run 1: no mark file loaded on a first run")
        check(g("LoadedPrimaryIndexFiles") >= 1, f"{name} run 1: primary index not loaded by a first run")
    else:
        # the service's own path: the replica makes no request to object storage
        for k, v in COLD_SETTINGS.items():
            check(sc.get(k) is None or str(sc.get(k)) != str(v), f"{name} run {run}: {k} is {sc.get(k)} in query_log, only run 1 is sent with it")
        check((r.get("extra_settings") or {}) == sess and r.get("read_path_expected") == "default", f"{name} run {run}: not sent on the service's own read path ({r.get('extra_settings')}, {r.get('read_path_expected')})")
        check(g("ReadBufferFromS3Bytes") == 0 and g("S3GetObject") == 0, f"{name} run {run}: the replica read {g('ReadBufferFromS3Bytes')} bytes from object storage itself on the service's own read path")
        if run in (2, 6):
            # first run on that path on a replica whose page cache holds nothing of the query: the data came from the cache servers
            check(bool(r.get("first_run_on_default_path")), f"{name} run {run}: not recorded as the first run on the service's own read path")
            check(g("PageCacheMisses") > 0 and g("DistrCacheReceivedDataPacketsBytes") > 0, f"{name} run {run}: nothing was received from the cache servers by a first run on the service's own read path")
        else:
            check(not r.get("first_run_on_default_path"), f"{name} run {run}: recorded as a first run on the service's own read path")
        if run == 6:
            check(g("QueryConditionCacheHits") == 0, f"{name} run 6: query condition cache hit on a first run")
            check(g("MarkCacheMisses") > 0, f"{name} run 6: no mark file loaded on a first run")
            check(g("LoadedPrimaryIndexFiles") >= 1, f"{name} run 6: primary index not loaded by a first run")
        else:
            check(g("MarkCacheMisses") == 0 and g("LoadedPrimaryIndexFiles") == 0, f"{name} run {run}: a repeated run loaded marks or a primary index")
    # what the harness concluded, and that its record of the read path is the query log's
    check(not r.get("read_path_failed"), f"{name} run {run}: the harness found the read path not as intended: {r.get('read_path_failed')}")
    rp = r.get("read_path") or {}
    fields = (("page_cache_hits", "PageCacheHits"), ("page_cache_misses", "PageCacheMisses"), ("read_through_page_cache_bytes", "PageCacheReadBytes"),
              ("received_from_cache_servers_bytes", "DistrCacheReceivedDataPacketsBytes"), ("cache_servers_had_bytes", "DistrCacheServerCachedReadBufferCacheReadBytes"),
              ("cache_servers_fetched_from_object_storage_bytes", "DistrCacheServerCachedReadBufferObjectStorageReadBytes"),
              ("replica_read_from_object_storage_bytes", "ReadBufferFromS3Bytes"), ("replica_object_storage_requests", "S3GetObject"))
    check(all(rp.get(f) is not None and int(rp[f]) == g(c) for f, c in fields), f"{name} run {run}: the harness's record of the read path differs from the counters of the query log row")


def block_checks(D, page, args):
    raw = os.path.join(ROOT, "raw")
    rel = lambda p: os.path.relpath(p, REPO).replace(os.sep, "/")
    kinds = ("cold", "regional", "hot", "second") if DISTRIBUTED else ("cold", "hot", "second")

    # ---- raw records, latest attempt of each group --------------------------------------------------------
    groups = latest_groups(ROOT)
    queries = [q["id"] for q in D["queries"]]
    ctag = args.control_tag or setting("protocol.control_tag", "thread_control")
    whole = lambda v: int(v) if float(v) == int(v) else float(v)

    # Settings a session sent with every run on top of the query settings (bench.py run --setting), and the vCPU its
    # replicas reported: from the session records. Only a control session has settings of its own.
    session_settings, vcpu = {}, {}
    for srec in jl(os.path.join(raw, "results", "sessions.jsonl")):
        if str(srec.get("tag", "")).startswith("dev"):
            continue
        k = (srec.get("tag"), srec.get("size_gib"))
        own = dict(srec.get("session_settings") or {})
        check(session_settings.get(k, own) == own, f"session records of {k[0]} at {k[1]} GiB name different settings sent with every run: {session_settings.get(k)} and {own}")
        session_settings[k] = own
        for rp in srec.get("replicas", []):
            if rp.get("cgroup_cpu"):
                vcpu[(k[0], k[1], rp["replica"])] = vcpu[k] = vcpu[int(round(round(float(rp["cgroup_mem_bytes"]) / 2 ** 30, 1)))] = float(rp["cgroup_cpu"])

    def t(key, kind):
        g = groups.get(key)
        if not g:
            return None
        ok = [r for r in g if usable(r)]
        if kind == "cold":
            x = [r for r in ok if r["run"] == 1]
        elif kind == "second":
            x = [r for r in ok if r["run"] == 6]
        elif kind == "regional":
            # run 2: the first run on the service's own read path, when the harness found that path as intended
            x = [r for r in ok if r["run"] == 2 and r.get("first_run_on_default_path") and not r.get("read_path_failed")]
        else:
            x = [r for r in ok if 2 <= r["run"] <= 5]
        return min(int(r["query_log"]["query_duration_ms"]) for r in x) if x else None

    # ---- the dataset and its queries: the catalogue and the SQL files of the dataset's folder -----------------
    cat = jf(os.path.join(ROOT, "queries", "catalog.json")) or {}
    check(queries == [q["id"] for q in cat.get("queries", [])], f"the queries in the page are not those of {rel(os.path.join(ROOT, 'queries', 'catalog.json'))}")
    check(int((D.get("dataset") or {}).get("rows") or 0) == EXPECTED_ROWS, f"rows of the dataset: {(D.get('dataset') or {}).get('rows')} in the page, {EXPECTED_ROWS} expected")
    shown_sql = {q["id"]: q.get("sql") or {} for q in D["queries"]}
    for q in cat.get("queries", []):
        for rep, path in q["sql"].items():
            full = os.path.join(ROOT, path)
            check(os.path.exists(full) and open(full).read().strip() == shown_sql.get(q["id"], {}).get(rep), f"{q['id']} {rep}: the SQL in the page is not {rel(full)}")

    # ---- integrity of every measured group ----------------------------------------------------------------
    cold_fetch = {}
    first_gets, first_marks, residue, mark_cache, noted = {}, {}, {}, [], []
    for key, g in sorted(groups.items()):
        name = "/".join(map(str, key))
        check(len(g) == 6, f"{name}: {len(g)} runs recorded, expected 6")
        sess = session_settings.get((key[0], key[1]), {})
        if key[0] in (args.baseline_tag, args.sweep_tag):
            check(not sess, f"{name}: the session sent {sess} with every run; the baseline and the sweep are measured with the query settings alone")
        if key[0] == ctag:
            check(bool(sess), f"{name}: a group of the control session, whose session record names no setting sent with every run")
        for r in g:
            ql = r.get("query_log") or {}
            check(r["status"] == "ok", f"{name} run {r['run']}: status {r['status']}")
            check(not r.get("invalid"), f"{name} run {r['run']}: marked invalid: {r.get('invalid')}")
            check(bool(ql), f"{name} run {r['run']}: no query_log row")
            if not ql:
                continue
            check(ql.get("type") == "QueryFinish", f"{name} run {r['run']}: query_log type {ql.get('type')}")
            check(r.get("served_by") == r.get("pinned_replica"), f"{name} run {r['run']}: served by {r.get('served_by')}, asked {r.get('pinned_replica')}")
            check(int((ql.get("profile_events") or {}).get("ParallelReplicasUsedCount", 0)) == 0, f"{name} run {r['run']}: more than one replica took part")
            check(ql.get("query_cache_usage") in ("None", None), f"{name} run {r['run']}: query cache usage {ql.get('query_cache_usage')}")
            # system.query_log.Settings lists only settings that differ from the server's defaults, under their
            # canonical names: use_query_cache = 0 is the default and so is absent; enable_parallel_replicas is
            # recorded under its older name.
            sc = ql.get("settings_changed") or {}
            check(str(sc.get("use_query_cache", "0")) == "0", f"{name} run {r['run']}: use_query_cache is {sc.get('use_query_cache')} in query_log")
            pr = sc.get("enable_parallel_replicas", sc.get("allow_experimental_parallel_reading_from_replicas"))
            check(str(pr) == "0", f"{name} run {r['run']}: enable_parallel_replicas is {pr} in query_log")
            check(str(sc.get("max_parallel_replicas")) == "1", f"{name} run {r['run']}: max_parallel_replicas is {sc.get('max_parallel_replicas')}")
            check(str(sc.get("use_skip_indexes_on_data_read")) == "0", f"{name} run {r['run']}: use_skip_indexes_on_data_read not 0")
            check(str(r.get("replica_versions", {}).get(r.get("served_by"), "")).startswith(MEASURE_VERSION_PREFIX), f"{name} run {r['run']}: replica not on {MEASURE_VERSION_PREFIX}*")
            # the session's own settings reached the server with this run, and the harness recorded them on the run
            for k, v in sess.items():
                check(str(sc.get(k)) == str(v), f"{name} run {r['run']}: {k} is {sc.get(k)} in query_log, the session sends {v} with every run")
            if not DISTRIBUTED:
                check((r.get("extra_settings") or {}) == sess, f"{name} run {r['run']}: sent with {r.get('extra_settings')}, the session record says {sess}")
        cc = g[0].get("counts_check") or {}
        check(cc.get("found") == {"structured": EXPECTED_ROWS, "unstructured": EXPECTED_ROWS}, f"{name}: row-count check {cc.get('found')}")
        check(len({r.get("result_sha256") for r in g}) == 1, f"{name}: result differs between runs")
        check(g[0]["size_gib"] == key[1], f"{name}: size mismatch")
        if DISTRIBUTED:
            for r in g:
                ql = r.get("query_log") or {}
                if ql:
                    distributed_run_checks(name, r, ql.get("profile_events") or {}, ql.get("settings_changed") or {}, noted, sess)
            continue
        # the two first runs (run 1, and run 6 on the second replica) really were cold for this query: nothing of
        # the query was in the query condition cache, and the data came from object storage
        for r in g:
            pe = (r.get("query_log") or {}).get("profile_events") or {}
            if r["run"] in (1, 6) and pe:
                check(int(pe.get("QueryConditionCacheHits", 0)) == 0, f"{name} run {r['run']}: query condition cache hit on a first run")
                check(int(pe.get("CachedReadBufferReadFromSourceBytes", 0)) > 0, f"{name} run {r['run']}: nothing read from object storage on a first run")
                # a first run on a replica has to fetch its files: requests to object storage, mark files and the
                # part's primary index are all loaded by the query itself
                check(int(pe.get("S3GetObject", 0)) > 0, f"{name} run {r['run']}: no GET request to object storage on a first run")
                check(int(pe.get("MarkCacheMisses", 0)) > 0, f"{name} run {r['run']}: no mark file loaded on a first run")
                check(int(pe.get("LoadedPrimaryIndexFiles", 0)) >= 1, f"{name} run {r['run']}: primary index not loaded by a first run")
            if 2 <= r["run"] <= 5 and pe:
                check(int(pe.get("CachedReadBufferReadFromSourceBytes", 0)) == 0, f"{name} run {r['run']}: a hot run read {pe.get('CachedReadBufferReadFromSourceBytes')} bytes from object storage")
                check(int(pe.get("S3GetObject", 0)) == 0 and int(pe.get("MarkCacheMisses", 0)) == 0 and int(pe.get("LoadedPrimaryIndexFiles", 0)) == 0,
                      f"{name} run {r['run']}: a hot run fetched from object storage or loaded marks or a primary index")
        first_gets[key] = {r["run"]: int(((r.get("query_log") or {}).get("profile_events") or {}).get("S3GetObject", 0)) for r in g if r["run"] in (1, 6)}
        first_marks[key] = {r["run"]: int(((r.get("query_log") or {}).get("profile_events") or {}).get("MarkCacheMisses", 0)) for r in g if r["run"] in (1, 6)}
        # how much of what the query needs was already on the replica's disk before run 1: compare the bytes run 1
        # fetched from object storage with the bytes a hot run reads from the local disk cache
        pes = {r["run"]: ((r.get("query_log") or {}).get("profile_events") or {}) for r in g}
        hot_local = max([int(pes[i].get("CachedReadBufferReadFromCacheBytes", 0)) for i in range(2, 6) if i in pes] or [0])
        if hot_local and 1 in pes:
            # informational: part of a cold run's data is fetched by the cache's background download threads and is
            # not attributed to the query, so this ratio can be well below 1 on a replica whose cache was empty
            cold_fetch[key] = int(pes[1].get("CachedReadBufferReadFromSourceBytes", 0)) / hot_local

    # every group's restart really was a restart: the measuring replica was young and its caches of table data empty
    cleared_groups, page_cache_before, measured_groups = [], [], set()
    extra_statements = len(setting("protocol.clear_caches_extra", []) or [])
    for g in jl(os.path.join(raw, "results", "groups.jsonl")):
        if not g.get("restart"):
            continue
        b = g.get("cache_state_before_run1") or {}
        name = f"{g['tag']}/{g['size_gib']}/{g['query']}/{g['representation']}"
        measured_groups.add((g["tag"], g["size_gib"], g["query"], g["representation"]))
        check(float(b.get("uptime_s", 1e9)) < 1800, f"{name}: replica uptime {b.get('uptime_s')} s before run 1")
        if g.get("clear_caches"):
            cleared = g.get("caches_cleared") or {}
            check(set(cleared) == {g.get("primary_replica"), g.get("secondary_replica")} - {None}, f"{name}: caches cleared on {sorted(cleared)}, measured on {g.get('primary_replica')}, {g.get('secondary_replica')}")
            for rep, stmts in cleared.items():
                bad = [c["statement"] for c in stmts if not c.get("ok")]
                check(not bad and len(stmts) >= 13 + extra_statements, f"{name}: cache-clear statements not accepted on {rep}: {bad or len(stmts)}")
            # The disk cache is not required to be empty: a few seconds after the clear it holds what the server's own
            # log tables wrote, and on a long-lived replica the clear left 50 to 150 MiB behind (methodology.md).
            # What is required is that it held nothing the query reads: run 1 must make as many GET requests as the
            # same query made on a replica whose cache was seen empty (checked below against a reference group).
            residue[(g["tag"], g["size_gib"], g["query"], g["representation"])] = (float(b.get("fs_cache_bytes") or 0), g.get("primary_replica"))
            # The mark cache is shared with the server's own log tables, whose merges and internal queries load
            # marks again within the three seconds between the clear and this record (up to 1.3 MB seen). That it
            # held no mark of the measured table is checked per run below: run 1 must miss as many mark files as
            # the same query did in the reference session. The caches only table data can fill must be empty.
            mark_cache.append(float(b.get("mark_cache_bytes") or 0))
            check(float(b.get("primary_index_cache_bytes") or 0) == 0
                  and float(b.get("uncompressed_cache_bytes") or 0) == 0 and float(b.get("text_index_cache_bytes") or 0) == 0
                  and float(b.get("primary_key_bytes_in_memory") or 0) == 0, f"{name}: an in-memory cache is not empty before run 1: {b}")
            cleared_groups.append(float(b.get("fs_cache_bytes") or 0))
        elif g["tag"] in (args.baseline_tag, args.sweep_tag, ctag):
            check(False, f"{name}: group was run without the cache clear")
        check(dict(g.get("session_settings") or {}) == session_settings.get((g["tag"], g["size_gib"]), {}),
              f"{name}: the group record names {g.get('session_settings')} as sent with every run, the session record {session_settings.get((g['tag'], g['size_gib']))}")
        # The query condition cache can hold a few entries of other statements (the harness's own checks, the
        # service's background queries) seconds after a start. That it held nothing of the measured query is
        # checked per run above (QueryConditionCacheHits = 0 on run 1); here only that it is next to empty.
        check(float(b.get("query_condition_cache_bytes") or 0) < 65536, f"{name}: query condition cache holds {b.get('query_condition_cache_bytes')} bytes before run 1")
        check(float(b.get("query_result_cache_entries") or 0) == 0, f"{name}: query result cache not empty before run 1")
        check(float(b.get("text_index_cache_bytes") or 0) == 0, f"{name}: text index caches not empty before run 1")
        if DISTRIBUTED:
            # The group was run with this read path's protocol, and its run 1 was proven to be read from object storage
            # alone. The page cache is not required to be empty before run 1: run 1 does not read through it (checked
            # per run above), and what it holds of other tables is the server's own business.
            check(g.get("read_path") == READ_PATH and (g.get("cold_run_settings") or {}) == COLD_SETTINGS, f"{name}: recorded with read path {g.get('read_path')} and cold-run settings {g.get('cold_run_settings')}")
            check(g.get("cold_run_proven") is True, f"{name}: run 1 was not proven to be read from object storage alone")
            page_cache_before.append(float(b.get("page_cache_bytes") or 0))
    check(measured_groups >= set(groups), f"runs without a group record: {sorted(set(groups) - measured_groups)[:5]}")

    # reference for "run 1 fetched everything": the same query and table in the first baseline session (restart only,
    # kept in raw/results/restart_only/), where the probe showed no file of the benchmark tables in the cache
    ref, ref_marks = {}, {}
    ref_path = os.path.join(raw, "results", "restart_only", "runs.jsonl")
    if os.path.exists(ref_path):
        for line in open(ref_path):
            r = json.loads(line)
            if r.get("restart") and r["status"] == "ok" and r.get("query_log") and r["run"] == 1 and r["tag"] == args.baseline_tag:
                ref[(r["query"], r["representation"])] = int((r["query_log"].get("profile_events") or {}).get("S3GetObject", 0))
                ref_marks[(r["query"], r["representation"])] = int((r["query_log"].get("profile_events") or {}).get("MarkCacheMisses", 0))
    low = []
    for (tag, size, q, rep), (bytes_left, replica) in sorted(residue.items()):
        gets = (first_gets.get((tag, size, q, rep)) or {}).get(1)
        want = ref.get((q, rep))
        if gets is None or not want:
            continue
        ratio = gets / want
        # baseline and every sweep size: run 1 fetched as much as the same query did in the reference session,
        # and loaded as many mark files itself (the number of mark files a query needs does not depend on the size)
        check(ratio >= 0.9, f"{tag}/{size}/{q}/{rep}: run 1 made {gets} GET requests, the restart-only session {want}; "
                            f"{bytes_left / 2**20:.0f} MiB were in the disk cache of {replica} before run 1")
        marks, want_marks = (first_marks.get((tag, size, q, rep)) or {}).get(1), ref_marks.get((q, rep))
        check(marks is not None and want_marks is not None and marks >= want_marks,
              f"{tag}/{size}/{q}/{rep}: run 1 loaded {marks} mark files, the restart-only session {want_marks}")
        low.append((ratio, f"{tag}/{size}/{q}/{rep}", gets, want, bytes_left / 2**20, replica))
    if low:
        worst = min(low)
        print(f"run 1 GET requests / the same query's in the restart-only baseline session: min {worst[0]:.2f} ({worst[1]}: {worst[2]} against {worst[3]}, "
              f"{worst[4]:.0f} MiB in the disk cache of {worst[5]} before run 1), n={len(low)}")
        big = [x for x in low if x[4] >= 32]
        if big:
            print(f"groups with 32 MiB or more left in the disk cache after the clear: {len(big)} of {len(low)}, replicas {sorted({x[5] for x in big})}, "
                  f"max {max(x[4] for x in big):.0f} MiB; their GET ratio: min {min(x[0] for x in big):.2f}")
    if mark_cache:
        print(f"mark cache of the measuring replica before run 1, after the explicit clear: max {max(mark_cache) / 1e6:.2f} MB, "
              f"median {sorted(mark_cache)[len(mark_cache) // 2] / 1e6:.2f} MB, n={len(mark_cache)} (marks of the server's own tables; "
              + ("run 1 of every group loaded mark files itself)" if DISTRIBUTED else "run 1 of every group loaded as many mark files as in the reference session)"))
    if cleared_groups and not DISTRIBUTED:
        print(f"disk cache of the measuring replica before run 1, after the explicit clear: max {max(cleared_groups) / 2**20:.2f} MiB, "
              f"median {sorted(cleared_groups)[len(cleared_groups) // 2] / 2**20:.2f} MiB, n={len(cleared_groups)}")
    if cold_fetch:
        lo = min(cold_fetch, key=cold_fetch.get)
        print(f"run 1 fetched from object storage / hot run read from local disk: min {cold_fetch[lo]:.3f} ({'/'.join(map(str, lo))}), "
              f"median {sorted(cold_fetch.values())[len(cold_fetch) // 2]:.3f}, n={len(cold_fetch)}")
    if page_cache_before:
        print(f"page cache of the measuring replica before run 1, after the restart and the explicit clear: max {max(page_cache_before) / 2**20:.2f} MiB, "
              f"median {sorted(page_cache_before)[len(page_cache_before) // 2] / 2**20:.2f} MiB, n={len(page_cache_before)} (run 1 does not read through it)")
    if DISTRIBUTED and groups:
        print(f"cold runs that loaded the column statistics of a part from the cache servers, within the allowance: {len(noted)} of {len(groups)}"
              + (f", at most {max(noted)} bytes" if noted else ""))

    # ---- result equality across representations and sizes ---------------------------------------------------
    for q in queries:
        # groups in which no run returned a result have nothing to compare; their runs are reported above as not ok
        hashes = {k: next((r["result_sha256"] for r in g if r.get("status") == "ok" and r.get("result_sha256")), None) for k, g in groups.items() if k[2] == q}
        hashes = {k: v for k, v in hashes.items() if v}
        if not hashes:
            continue
        check(len(set(hashes.values())) == 1, f"{q}: results differ across representations or sizes: { {'/'.join(map(str, k)): v[:10] for k, v in hashes.items()} }")

    # ---- threads ------------------------------------------------------------------------------------------------
    # Recomputed here from the raw records. The threads of a run: the CPU slots its query acquired, plus the one it
    # always has. A run got fewer threads than it could have used when it got fewer than its replica has vCPU (session
    # records) and fewer than another run of the same query on the same table that read no more rows, in any session.
    # A value taken from one run is marked when that run is such a run; a hot value (the fastest of runs 2 to 5) when
    # any of runs 2 to 5 of its group is. The page reports threads only when the dataset has such a run.
    def threads_of(r):
        ql = r.get("query_log") or {}
        pe = ql.get("profile_events") or {}
        if r.get("status") != "ok" or not ql or not (THREAD_EVENT in pe or "ConcurrencyControlSlotsGranted" in pe):
            return None
        return int(pe.get(THREAD_EVENT, 0) or 0) + 1

    def hot_run(key):
        x = [r for r in groups.get(key, []) if usable(r) and 2 <= r["run"] <= 5]
        return min(x, key=lambda r: (int(r["query_log"]["query_duration_ms"]), r["run"])) if x else None

    group_vcpu = lambda key: vcpu.get((key[0], key[1]), vcpu.get(key[1]))
    seen = {}
    for key, g in groups.items():
        for r in g:
            if threads_of(r) is not None:
                seen.setdefault((key[2], key[3]), []).append((int(r["query_log"]["read_rows"]), threads_of(r)))
    low = {}
    for key, g in sorted(groups.items()):
        for r in g:
            n, v = threads_of(r), vcpu.get((key[0], key[1], r.get("served_by") or r.get("pinned_replica")), group_vcpu(key))
            if n is None or not v:
                continue
            others = max(got for rows, got in seen[(key[2], key[3])] if rows <= int(r["query_log"]["read_rows"]))
            if n < v and n < others:
                low[(key, r["run"])] = {"tag": key[0], "size_gib": key[1], "query": key[2], "representation": key[3], "run": r["run"],
                                        "threads": n, "vcpu": whole(v), "threads_of_a_run_with_no_more_rows": others}
    repeated = lambda key: [{"run": r["run"], "threads": low[(key, r["run"])]["threads"]} for r in groups.get(key, [])
                            if 2 <= r["run"] <= 5 and r.get("role") != "second_replica_first_run" and (key, r["run"]) in low]
    hot_marked = []
    for key in sorted(groups):
        if repeated(key):
            hr = hot_run(key)
            hot_marked.append({"tag": key[0], "size_gib": key[1], "query": key[2], "representation": key[3], "vcpu": whole(group_vcpu(key)) if group_vcpu(key) else None,
                               "runs": repeated(key), "hot_run": hr["run"] if hr else None, "hot_threads": threads_of(hr) if hr else None})
    TL = D.get("thread_limit")
    check(bool(TL) == bool(low), f"threads: {len(low)} runs of the raw records got fewer threads than they could have used; the page " + ("reports threads" if TL else "does not report threads"))
    order = lambda xs: sorted(xs, key=lambda x: (x["tag"], x["size_gib"], x["query"], x["representation"], x.get("run", 0)))
    if TL:
        check(TL.get("event") == THREAD_EVENT, f"threads: the page counts them from {TL.get('event')}")
        check(order(TL.get("capped_runs") or []) == order(low.values()), f"threads: the runs with fewer threads in the page are not those of the raw records ({len(TL.get('capped_runs') or [])} against {len(low)})")
        check(order(TL.get("hot_marked") or []) == order(hot_marked), f"threads: the marked hot values in the page are not those of the raw records ({len(TL.get('hot_marked') or [])} against {len(hot_marked)})")
    with_threads = sum(1 for g in groups.values() for r in g if threads_of(r) is not None)
    print(f"threads: {with_threads} of {sum(len(g) for g in groups.values())} runs have the count in their query log row; {len(low)} got fewer threads than they could have used"
          + (", so the page reports no threads" if not low else ""))
    for x in hot_marked:
        print(f"  marked hot value: {x['tag']} {x['size_gib']} GiB {x['query']} {x['representation']}: "
              + ", ".join(f"run {y['run']} got {y['threads']}" for y in x["runs"]) + f" of {x['vcpu']} vCPU; hot value from run {x['hot_run']} with {x['hot_threads']} threads")
    for x in low.values():
        if not (2 <= x["run"] <= 5):
            print(f"  run with fewer threads outside runs 2 to 5: {x['tag']} {x['size_gib']} GiB {x['query']} {x['representation']} run {x['run']}: {x['threads']} of {x['vcpu']}")

    # ---- every run as the page lists it -----------------------------------------------------------------------
    shown_groups = D.get("groups") or {}
    check(set(shown_groups) == {"|".join(map(str, k)) for k in groups}, "the groups in the page are not the measured groups of the raw records")
    for key, g in sorted(groups.items()):
        shown_group = shown_groups.get("|".join(map(str, key))) or {}
        shown = {x["run"]: x for x in shown_group.get("runs", [])}
        # threads, as far as the page reports them: of the group (vCPU of its replicas, such runs among runs 2 to 5) ...
        want_group = {"vcpu": whole(group_vcpu(key)) if low and group_vcpu(key) else None, "capped_runs": (repeated(key) or None) if low else None}
        check({k: shown_group.get(k) for k in want_group} == want_group, "/".join(map(str, key)) + f": the page says {({k: shown_group.get(k) for k in want_group})} about threads, the raw records {want_group}")
        for r in g:
            x, ql = shown.get(r["run"]) or {}, r.get("query_log") or {}
            pe = ql.get("profile_events") or {}
            n = lambda k: int(pe.get(k, 0) or 0)
            name = "/".join(map(str, key)) + f" run {r['run']}"
            # ... and of the run: its threads, whether they were fewer than it could have used, the page cache before it
            mine, pc = low.get((key, r["run"])), (r.get("state_before") or {}).get("page_cache_bytes")
            want_run = {"qthreads": threads_of(r) if low else None, "capped": True if mine else None, "vcpu": mine["vcpu"] if mine else None,
                        "pc_before": int(float(pc)) if low and ql and pc is not None else None}
            check({k: x.get(k) for k in want_run} == want_run, f"{name}: the page says {({k: x.get(k) for k in want_run})} about threads, the raw record {want_run}")
            if not ql:
                check(x.get("ms") is None, f"{name}: the page shows a time for a run without a query_log row")
                continue
            want = {"ms": int(ql["query_duration_ms"]), "rows": int(ql["read_rows"]), "bytes": int(ql["read_bytes"]), "mem": int(ql["memory_usage"]),
                    "cbytes": n("ReadCompressedBytes"), "marks": n("SelectedMarks"), "replica": r.get("served_by") or r.get("pinned_replica"),
                    "hash": (r.get("result_sha256") or "")[:12], "qid": r.get("query_id")}
            if DISTRIBUTED:
                want.update({"s3": n("ReadBufferFromS3Bytes"), "s3_requests": n("S3GetObject"), "pc": n("PageCacheReadBytes"), "cs": n("DistrCacheReceivedDataPacketsBytes"),
                             "cs_had": n("DistrCacheServerCachedReadBufferCacheReadBytes"), "cs_s3": n("DistrCacheServerCachedReadBufferObjectStorageReadBytes")})
            else:
                want.update({"s3": n("CachedReadBufferReadFromSourceBytes"), "cache": n("CachedReadBufferReadFromCacheBytes")})
            differ = sorted(k for k, v in want.items() if x.get(k) != v)
            cpu_ok = x.get("cpu_ms") is not None and abs(x["cpu_ms"] - n("OSCPUVirtualTimeMicroseconds") / 1000) <= 0.5
            check(not differ and cpu_ok, f"{name}: the page differs from the raw record in {differ or ['cpu_ms']}")
            if DISTRIBUTED:
                check(bool(x.get("first_default")) == bool(r.get("first_run_on_default_path")) and (x.get("rp_failed") or []) == (r.get("read_path_failed") or [])
                      and (x.get("rp_note") or None) == (r.get("read_path_note") or None), f"{name}: the page's remarks on the read path are not those of the raw record")

    # ---- baseline numbers -----------------------------------------------------------------------------------
    bt, bs = args.baseline_tag, args.baseline_size
    check((D["baseline"].get("tag"), D["baseline"].get("size_gib")) == (bt, bs), f"baseline of the page: {D['baseline'].get('tag')} at {D['baseline'].get('size_gib')} GiB, expected {bt} at {bs} GiB")
    B = {r["id"]: r for r in D["baseline"]["rows"]}
    check(sorted(D["baseline"]["aggregate"]) == sorted(kinds), f"the page aggregates {sorted(D['baseline']['aggregate'])}, this read path has {sorted(kinds)}")
    for kind in kinds:
        mults, su, ss = [], 0, 0
        for q in queries:
            u, s = t((bt, bs, q, "unstructured"), kind), t((bt, bs, q, "structured"), kind)
            ru = ((B[q]["unstructured"] or {}).get(kind) or {}).get("ms")
            rs = ((B[q]["structured"] or {}).get(kind) or {}).get("ms")
            check(u == ru, f"baseline {kind} {q} unstructured: raw {u} ms, report {ru} ms")
            check(s == rs, f"baseline {kind} {q} structured: raw {s} ms, report {rs} ms")
            if u is not None and s is not None:
                mults.append(u / max(s, 1))
                su += u
                ss += s
                check(close(u / max(s, 1), B[q]["mult"][kind]), f"baseline {kind} {q}: multiplier {u / max(s, 1)} vs report {B[q]['mult'][kind]}")
        a = D["baseline"]["aggregate"].get(kind)
        if not check(a is not None, f"baseline {kind}: no aggregate in the page"):
            continue
        check(a["n"] == len(mults), f"baseline {kind}: n {len(mults)} vs report {a['n']}")
        check(close(geo(mults), a["geo_mean"]) if mults else a["geo_mean"] is None, f"baseline {kind}: geometric mean {geo(mults)} vs report {a['geo_mean']}")
        check(su == a["sum_unstructured_ms"] and ss == a["sum_structured_ms"], f"baseline {kind}: sums {su}/{ss} vs report {a['sum_unstructured_ms']}/{a['sum_structured_ms']}")
        if mults:
            print(f"baseline {kind:<8} n={len(mults):>2}  geometric mean multiplier {geo(mults):.3f}  min {min(mults):.3f}  max {max(mults):.3f}  sums {su} ms / {ss} ms")
            if kind in ("cold", "hot"):   # what the README of the dataset has to carry, in the page's format
                HEADLINE[f"{kind} geometric mean"] = findings.fmt_x(geo(mults))

    # ---- sweep numbers --------------------------------------------------------------------------------------
    sizes_measured = {(k[0], k[1]) for k in groups if k[3] == "structured" and (k[0] == args.sweep_tag or (k[0], k[1]) == (bt, bs))}
    check({(p["tag"], p["size_gib"]) for p in D["sweep"]["points"]} >= sizes_measured, f"sizes measured but not in the page's sweep: {sorted(sizes_measured - {(p['tag'], p['size_gib']) for p in D['sweep']['points']})}")
    for p in D["sweep"]["points"]:
        tag, size = p["tag"], p["size_gib"]
        for kind in ("cold", "hot"):
            ratios = []
            for q in queries:
                s, u = t((tag, size, q, "structured"), kind), t((bt, bs, q, "unstructured"), kind)
                cell = p["per_query"][q][kind]
                check(s == cell["ms"], f"sweep {size} GiB {kind} {q}: raw {s} ms, report {cell['ms']} ms")
                if s is not None and u is not None:
                    ratios.append(max(s, 1) / max(u, 1))
                    check(close(ratios[-1], cell["ratio"]), f"sweep {size} GiB {kind} {q}: ratio {ratios[-1]} vs report {cell['ratio']}")
            a = p["aggregate"][kind]
            check(a["n"] == len(ratios), f"sweep {size} GiB {kind}: n {len(ratios)} vs report {a['n']}")
            if ratios:
                check(close(geo(ratios), a["geo_mean"]), f"sweep {size} GiB {kind}: geometric mean {geo(ratios)} vs report {a['geo_mean']}")
                meets = (geo(ratios) <= D["threshold"]) if len(ratios) == len(queries) else None
                check(meets == a["meets"], f"sweep {size} GiB {kind}: verdict {meets} vs report {a['meets']}")
                print(f"sweep {tag:<8} {size:>2} GiB {kind:<4} n={len(ratios):>2}  geometric mean ratio {geo(ratios):.3f}  meets<= {D['threshold']}: {meets}  "
                      f"ratios>1: {[q for q in queries if p['per_query'][q][kind]['ratio'] and p['per_query'][q][kind]['ratio'] > 1]}")

    # ---- control session ---------------------------------------------------------------------------------------
    # Some queries measured again at the baseline size with the baseline's protocol and a setting sent with every run.
    # Recomputed here: the value of each table in both sessions with its run, threads and mark; both multipliers; the
    # hot geometric mean as measured and with the control's values in place of the baseline's; and the hot ratio of
    # every sweep size with the control's unstructured hot time as the reference of the controlled queries.
    C = D.get("control")
    csizes = sorted({k[1] for k in groups if k[0] == ctag})
    check(bool(C) == bool(csizes), f"control session {ctag}: " + ("runs on record, but the page has no control block" if csizes else "the page has a control block, the raw records have no run with that tag"))
    if C and csizes:
        csize = bs if bs in csizes else csizes[-1]
        check(csizes == [bs], f"control session {ctag}: measured at {csizes} GiB, the baseline at {bs} GiB")
        check((C.get("tag"), C.get("size_gib")) == (ctag, csize), f"control of the page: {C.get('tag')} at {C.get('size_gib')} GiB, the raw records have {ctag} at {csize} GiB")
        own_set = session_settings.get((ctag, csize), {})
        check(bool(own_set) and C.get("settings") == own_set, f"control: the page says {C.get('settings')} was sent with every run, the session record {own_set}")

        def value(key, kind):
            g = groups.get(key) or []
            if kind == "hot":
                r, marks = hot_run(key), repeated(key)
            else:
                r = next((x for x in g if usable(x) and x["run"] == 1), None)
                marks = [{"run": 1, "threads": low[(key, 1)]["threads"]}] if r and (key, 1) in low else []
            if not r:
                return None
            out = {"ms": int(r["query_log"]["query_duration_ms"]), "run": r["run"]}
            if low and threads_of(r) is not None:
                out["qthreads"] = threads_of(r)
            if DISTRIBUTED and r.get("first_run_on_default_path"):
                out["first_default"] = True
            if marks:
                out["fewer_threads"], out["vcpu"] = marks, whole(group_vcpu(key)) if group_vcpu(key) else None
            return out

        controlled = [q for q in queries if any((ctag, csize, q, rep) in groups for rep in ("unstructured", "structured"))]
        shown_rows = {r["id"]: r for r in C.get("rows") or []}
        check(list(shown_rows) == controlled, f"control: the page lists {list(shown_rows)}, the raw records have {controlled}")
        mult_of = lambda u, s: u["ms"] / max(s["ms"], 1) if u and s else None
        for q in controlled:
            check(all((ctag, csize, q, rep) in groups for rep in ("unstructured", "structured")), f"control {q}: not measured on both tables")
            for kind in ("hot", "cold"):
                for name, tag, size in (("baseline", bt, bs), ("control", ctag, csize)):
                    u, s2 = value((tag, size, q, "unstructured"), kind), value((tag, size, q, "structured"), kind)
                    cell = ((shown_rows.get(q) or {}).get(kind) or {}).get(name) or {}
                    check(cell.get("unstructured") == u and cell.get("structured") == s2, f"control {q} {kind} {name}: the page says {cell.get('unstructured')} and {cell.get('structured')}, the raw records {u} and {s2}")
                    m = mult_of(u, s2)
                    check(close(m, cell.get("mult")) if m is not None else cell.get("mult") is None, f"control {q} {kind} {name}: multiplier {m} vs report {cell.get('mult')}")
        measured, substituted, used, ref = [], [], [], {}
        for q in queries:
            u, s2 = t((bt, bs, q, "unstructured"), "hot"), t((bt, bs, q, "structured"), "hot")
            cu, cs = t((ctag, csize, q, "unstructured"), "hot"), t((ctag, csize, q, "structured"), "hot")
            m0 = u / max(s2, 1) if u is not None and s2 is not None else None
            mc = cu / max(cs, 1) if cu is not None and cs is not None else None
            if cu is not None:
                ref[q] = cu
            if m0 is not None:
                measured.append(m0)
            if mc is not None:
                substituted.append(mc)
                used.append(q)
            elif m0 is not None:
                substituted.append(m0)
        h = C.get("hot") or {}
        check(h.get("n") == len(measured) and (close(geo(measured), h.get("measured")) if measured else h.get("measured") is None), f"control: hot geometric mean as measured {geo(measured)} (n={len(measured)}) vs report {h.get('measured')} (n={h.get('n')})")
        check(h.get("n_substituted") == len(substituted) and (close(geo(substituted), h.get("substituted")) if substituted else h.get("substituted") is None) and h.get("queries") == used,
              f"control: hot geometric mean with the control's values {geo(substituted)} (n={len(substituted)}, for {used}) vs report {h.get('substituted')} (n={h.get('n_substituted')}, for {h.get('queries')})")
        check(C.get("reference_queries") == sorted(ref), f"control: the page uses the control as reference for {C.get('reference_queries')}, the raw records give {sorted(ref)}")
        print(f"control {ctag} {csize} GiB, sent with {own_set}: {', '.join(controlled)}; hot geometric mean multiplier {geo(measured):.3f} as measured, "
              f"{geo(substituted):.3f} with the control's values for {', '.join(used) or 'no query'}" if measured and substituted else f"control {ctag} {csize} GiB: no hot value")
        for q in controlled:
            b, c = t((bt, bs, q, "unstructured"), "hot"), ref.get(q)
            hb, hc = hot_run((bt, bs, q, "unstructured")), hot_run((ctag, csize, q, "unstructured"))
            print(f"  {q} unstructured hot: baseline {b} ms (run {hb['run'] if hb else None}, {threads_of(hb) if hb else None} threads), control {c} ms (run {hc['run'] if hc else None}, {threads_of(hc) if hc else None} threads)")
        shown_points = {(x["tag"], x["size_gib"]): x for x in C.get("sweep") or []}
        check(set(shown_points) == {(p["tag"], p["size_gib"]) for p in D["sweep"]["points"]}, "control: the sizes with a second reading of the hot ratio are not the sizes of the sweep")
        for p in D["sweep"]["points"]:
            ratios = []
            for q in queries:
                s2, u = t((p["tag"], p["size_gib"], q, "structured"), "hot"), ref.get(q, t((bt, bs, q, "unstructured"), "hot"))
                if s2 is not None and u is not None:
                    ratios.append(max(s2, 1) / max(u, 1))
            x = shown_points.get((p["tag"], p["size_gib"])) or {}
            meets = (geo(ratios) <= D["threshold"]) if ratios and len(ratios) == len(queries) else None
            check(x.get("n") == len(ratios) and (close(geo(ratios), x.get("geo_mean")) if ratios else x.get("geo_mean") is None) and x.get("meets") == meets,
                  f"control, sweep {p['size_gib']} GiB hot: geometric mean ratio {geo(ratios)} (n={len(ratios)}, meets {meets}) vs report {x.get('geo_mean')} (n={x.get('n')}, meets {x.get('meets')})")
            if ratios:
                print(f"  sweep {p['tag']:<8} {p['size_gib']:>2} GiB hot with the control as reference: n={len(ratios):>2}  geometric mean ratio {geo(ratios):.3f}  meets<= {D['threshold']}: {meets}"
                      f"  (as measured {p['aggregate']['hot']['geo_mean']:.3f}, {p['aggregate']['hot']['meets']})")

    # ---- the first baseline session (restart only), as quoted in the summary and the method notes -------------
    fs = D.get("first_session")
    fs_path = os.path.join(raw, "results", "restart_only", "runs.jsonl")
    if fs and os.path.exists(fs_path):
        old = {}
        for line in open(fs_path):
            r = json.loads(line)
            if r.get("restart") and r["tag"] == args.baseline_tag and r["size_gib"] == args.baseline_size and r["status"] == "ok" and r.get("query_log") and not r.get("invalid"):
                old.setdefault((r["query"], r["representation"]), {}).setdefault(r["query_id"].rsplit("-", 2)[-2], {})[r["run"]] = r
        old = {k: v[max(v)] for k, v in old.items()}
        ms = lambda rr, kind: (int(rr[1]["query_log"]["query_duration_ms"]) if kind == "cold" and 1 in rr else
                               min([int(rr[i]["query_log"]["query_duration_ms"]) for i in range(2, 6) if i in rr] or [None]) if kind == "hot" else None)
        for kind in ("cold", "hot"):
            mults = [ms(old[(q, "unstructured")], kind) / max(ms(old[(q, "structured")], kind), 1) for q in queries
                     if (q, "unstructured") in old and (q, "structured") in old and ms(old[(q, "unstructured")], kind) and ms(old[(q, "structured")], kind)]
            quoted = ((fs.get("geo_mean_multiplier") or {}).get("restart only") or {}).get(kind) or {}
            check(len(mults) == quoted.get("n") and close(geo(mults), quoted.get("value")), f"first session {kind}: geometric mean {geo(mults)} (n={len(mults)}) vs report {quoted}")
            print(f"first session (restart only) {kind:<4} n={len(mults):>2}  geometric mean multiplier {geo(mults):.3f}")
        pe = lambda r, c: int(((r.get("query_log") or {}).get("profile_events") or {}).get(c, 0))
        gets_old = sum(pe(rr[i], "S3GetObject") for rr in old.values() for i in (1, 6) if i in rr)
        gets_new = sum(pe(r, "S3GetObject") for k, g in groups.items() if k[0] == args.baseline_tag and k[1] == args.baseline_size for r in g if r["run"] in (1, 6))
        w = fs.get("work_totals") or {}
        check(gets_old == (w.get("restart_only") or {}).get("first_gets") and gets_new == (w.get("restart_and_clear") or {}).get("first_gets"),
              f"first-run GET requests: raw {gets_old} and {gets_new} vs report {w}")
        # the same figures are written out in the method notes
        notes = FINDINGS_TEXT
        for want in (f"{gets_old:,}", f"{gets_new:,}"):
            check(want in notes, f"the method notes of the findings do not carry the first-run GET count {want}")
    else:
        check(not fs, "the report compares with a first baseline session but raw/results/restart_only/runs.jsonl is missing")

    # ---- sizes of the service at each sweep point: what every replica reported -------------------------------
    raw_sessions = [s for s in jl(os.path.join(raw, "results", "sessions.jsonl")) if not str(s.get("tag", "")).startswith("dev")]
    check(sorted((s["tag"], s["size_gib"], s["started"]) for s in D["sessions"]) == sorted((s["tag"], s["size_gib"], s["started"]) for s in raw_sessions),
          "the sessions in the page are not those of raw/results/sessions.jsonl")
    for s in D["sessions"]:
        check(dict(s.get("session_settings") or {}) == session_settings.get((s["tag"], s["size_gib"]), {}),
              f"session {s['tag']} {s['size_gib']} GiB: the page says {s.get('session_settings')} was sent with every run, the session record {session_settings.get((s['tag'], s['size_gib']))}")
        for r in s["replicas"]:
            check(abs(r["mem_gib"] - s["size_gib"]) < 0.01, f"session {s['tag']} {s['size_gib']} GiB: replica {r['replica']} reported {r['mem_gib']} GiB")
        check(len(s["replicas"]) == D.get("replicas_per_service"), f"session {s['tag']} {s['size_gib']} GiB: {len(s['replicas'])} replicas, the page says the service has {D.get('replicas_per_service')}")
        if setting("protocol.readiness_requires_one_version", False):
            check(all(str(r.get("version", "")).startswith(MEASURE_VERSION_PREFIX) for r in s["replicas"]), f"session {s['tag']} {s['size_gib']} GiB: a replica is not on {MEASURE_VERSION_PREFIX}*")
        if DISTRIBUTED:
            p = s.get("protocol") or {}
            check(p.get("read_path") == READ_PATH and (p.get("cold_run_settings") or {}) == COLD_SETTINGS, f"session {s['tag']} {s['size_gib']} GiB: recorded protocol {p.get('read_path')}, {p.get('cold_run_settings')}")
    # the configuration snapshots in the page are those of the measured sessions
    snaps = {f"{s['tag']}_{s['size_gib']}g" for s in raw_sessions if os.path.exists(os.path.join(raw, "config", f"{s['tag']}_{s['size_gib']}g.json"))}
    check(set(D.get("config") or {}) == snaps, f"configuration snapshots in the page {sorted(D.get('config') or {})}, of the measured sessions {sorted(snaps)}")

    # ---- storage ----------------------------------------------------------------------------------------------
    C = jf(os.path.join(raw, "compression", "compression.json"))
    check(bool(C) == bool(D.get("compression")), "table sizes: the page and raw/compression/compression.json do not both exist")
    if C and D.get("compression"):
        for name in ("bench.logs_unstructured", "bench.logs_structured"):
            tr, td = C["tables"][name], D["compression"]["tables"][name]
            user = sum(int(c["compressed_bytes"]) for c in tr["columns"] if not c["system_column"])
            check(user == td["derived"]["user_columns_compressed_bytes"], f"{name}: column bytes {user} vs report")
            check(int(tr["part"]["rows"]) == EXPECTED_ROWS and int(tr["part"]["active_parts"]) == 1, f"{name}: rows/parts {tr['part']['rows']}/{tr['part']['active_parts']}")
            check(int(tr["part"]["bytes_on_disk"]) == int(td["part"]["bytes_on_disk"]), f"{name}: bytes on disk differ from report")
        # What the page says about the two table designs in its own words, in every dataset: the structured table is
        # sorted by service, severity and time, the unstructured one by time, and both have a text index on their free text.
        u_t, s_t = C["tables"]["bench.logs_unstructured"], C["tables"]["bench.logs_structured"]
        has_text = lambda t, col: any(str(i["type"]).startswith("text") and i["expr"] == col for i in t.get("indexes", []))
        check(squeeze(s_t.get("sorting_key")) == "ServiceName, SeverityText, Timestamp" and squeeze(u_t.get("sorting_key")) == "Timestamp",
              f"sort keys {s_t.get('sorting_key')!r} and {u_t.get('sorting_key')!r}: the page describes the structured table as sorted by service, severity and time and the unstructured one by time")
        check(has_text(s_t, "Body") and has_text(u_t, "Line"), "the page says both tables have a text index on their free text; the storage record does not show one on Body and one on Line")
        check([c["column"] for c in u_t["columns"] if not c["system_column"]] in (["Timestamp", "Line"], ["Line", "Timestamp"]),
              "the page describes the unstructured table as a timestamp column and one string; the storage record shows other columns")

    # ---- control for the table sizes: the structured table sorted by time ---------------------------------------
    lab_path = os.path.join(raw, "experiments", "order_size_lab.json")
    if D.get("order_lab") and os.path.exists(lab_path):
        L = json.load(open(lab_path))
        Bd = json.load(open(os.path.join(raw, "experiments", "order_size_lab_build.json")))
        O = D["order_lab"]
        # the two benchmark tables were read again in the same session and must be the parts measured before
        for name in ("bench.logs_unstructured", "bench.logs_structured"):
            for path in (("part", "bytes_on_disk"), ("derived", "user_columns_compressed_bytes"), ("derived", "skip_index_bytes_on_disk")):
                a, b = L["tables"][name][path[0]][path[1]], C["tables"][name][path[0]][path[1]]
                check(int(a) == int(b), f"size control: {name} {path[1]} {a} differs from the storage record {b}")
        ctl, ref_t = L["tables"]["bench_exp.o_structured_by_time"], L["tables"]["bench.logs_structured"]
        check(int(ctl["part"]["rows"]) == EXPECTED_ROWS and int(ctl["part"]["active_parts"]) == 1, "size control: rows or parts of the control table")
        check(ctl["sorting_key"] == "Timestamp" and L["tables"]["bench.logs_unstructured"]["sorting_key"] == "Timestamp", "size control: the control is not sorted like the unstructured table")
        shape = lambda t: sorted((c["column"], c["type"], c["codec"]) for c in t["columns"] if not c["system_column"])
        check(shape(ctl) == shape(ref_t), "size control: columns, types or codecs differ from the structured table")
        idx = lambda t: sorted((i["name"], i["type"], i["expr"], str(i["granularity"])) for i in t["indexes"])
        check(idx(ctl) == idx(ref_t), "size control: indexes differ from the structured table")
        fp = Bd["fingerprint"]
        # the content hashes of the dataset: dataset.json of the dataset, or those of the default dataset
        want_fp = (str(setting("fingerprints.row_fingerprint_sum", "2253142784097013366")), str(setting("fingerprints.other_fields_fingerprint_sum", "5274597358233123081")))
        check(int(fp["rows"]) == EXPECTED_ROWS and (str(fp["row_fingerprint_sum"]), str(fp["other_fields_fingerprint_sum"])) == want_fp,
              "size control: content hashes differ from the snapshot")
        writer = json.load(open(os.path.join(raw, "load", "settle_bench_logs_structured.json")))["final_part_written_by"][0]
        check(Bd["settle"]["final_part_written_by"][0]["server_version"] == writer["server_version"], "size control: final part written by another server version than the structured table's")
        for key, name in (("unstructured", "bench.logs_unstructured"), ("by_time", "bench_exp.o_structured_by_time"), ("structured", "bench.logs_structured")):
            tt, o = L["tables"][name], O[key]
            cols = {c["column"]: int(c["compressed_bytes"]) for c in tt["columns"]}
            check(o["bytes_on_disk"] == int(tt["part"]["bytes_on_disk"]) and o["column_bytes"] == sum(v for c, v in cols.items() if not c.startswith("_"))
                  and o["index_bytes"] == int(tt["part"]["skip_index_compressed_bytes"]) + int(tt["part"]["skip_index_marks_bytes"])
                  and o["message_bytes"] == cols.get("Body", cols.get("Line")), f"size control: report figures for {name} differ from the raw record")
        # the share of the saving that the report attributes to the sort order, and the figure quoted in the method notes
        u_b, t_b, s_b = (O[k]["bytes_on_disk"] for k in ("unstructured", "by_time", "structured"))
        check(u_b > t_b > s_b, "size control: the three sizes are not in the order the report describes")
        check(f"{round((1 - s_b / u_b) * 100)}% smaller on disk" in squeeze(FINDINGS_TEXT), "the method notes of the findings do not carry the measured size difference")
        print(f"size control: unstructured {u_b / 2**30:.2f} GiB, structured sorted by time {t_b / 2**30:.2f} GiB, structured {s_b / 2**30:.2f} GiB; "
              f"sort order {(t_b - s_b) / (u_b - s_b):.1%} of the difference")
    else:
        check(not D.get("order_lab"), "the report shows the size control but raw/experiments/order_size_lab.json is missing")

    # ---- ingestion --------------------------------------------------------------------------------------------
    ing_path = os.path.join(raw, "ingest", "ingest.jsonl")
    check(bool(D.get("ingest")) == os.path.exists(os.path.join(raw, "ingest", "summary.json")), "ingestion: the page and raw/ingest/summary.json do not both exist")
    if D.get("ingest") and os.path.exists(ing_path):
        I = D["ingest"]
        # Where a run took its records from. The main cases use the report's input; the controls name theirs.
        # Records written before the input was recorded read the tables inside the service.
        main_input = I.get("input", "tables")
        raw_ing = {}
        for line in open(ing_path):
            r = json.loads(line)
            raw_ing.setdefault((r.get("input", "tables"), r["case"]), []).append(r)
        mean = lambda xs: sum(xs) / len(xs)
        # The rows every insert wrote: the whole dataset. A dataset other than the default may measure a part of
        # its rows; the page then says how many of how many.
        want_rows = int(I.get("rows") or EXPECTED_ROWS)
        check(want_rows == EXPECTED_ROWS if DATASET == DEFAULT_DATASET else 0 < want_rows <= EXPECTED_ROWS, f"ingestion: {want_rows} rows per insert, the dataset has {EXPECTED_ROWS}")
        # files in a private bucket are read through a named collection and counted as reads from object storage;
        # public files are fetched over HTTP
        download = "ReadBufferFromS3Bytes" if I.get("files_access") == "private" else "ReadWriteBufferFromHTTPBytes"

        def figures(reps):
            """What the page shows for one case, recomputed from the raw records of its runs."""
            pe = lambda r, k: int(r["insert"]["profile_events"].get(k, 0))
            merge_cpu = lambda r: sum(int(m["cpu_us"]) for m in r["part_log"] if m["event_type"] == "MergeParts") / 1000
            return {
                "duration_ms": mean([int(r["insert"]["query_duration_ms"]) for r in reps]),
                "cpu_ms": mean([pe(r, "OSCPUVirtualTimeMicroseconds") / 1000 for r in reps]),
                "read_only_cpu_ms": mean([int(r["read_only"]["profile_events"].get("OSCPUVirtualTimeMicroseconds", 0)) / 1000 for r in reps]),
                "read_only_duration_ms": mean([int(r["read_only"]["query_duration_ms"]) for r in reps]),
                "downloaded_bytes": mean([pe(r, download) for r in reps]),
                "index_ms": mean([pe(r, "MergeTreeDataWriterSkipIndicesCalculationMicroseconds") / 1000 for r in reps]),
                "sort_ms": mean([pe(r, "MergeTreeDataWriterSortingBlocksMicroseconds") / 1000 for r in reps]),
                "peak_memory_bytes": max(int(r["insert"]["memory_usage"]) for r in reps),
                "merge_cpu_ms": mean([merge_cpu(r) for r in reps]),
            }

        # how the SELECT of a run names its source, and the size of the files it has to fetch
        source_marks = {"native": r"\.native\.zst'\s*,\s*(format\s*=\s*)?'Native'\)", "parquet": r"\.parquet'\s*,\s*(format\s*=\s*)?'Parquet'\)", "tables": r"bench\.lines_base|bench\.logs_base"}
        file_sets = I.get("files") or {}
        # the description of the files that were read: the published dataset's, or the one the dataset names
        manifest_path = os.path.join(ROOT, setting("ingest.manifest", "reproduce/manifest.json"))
        published = json.load(open(manifest_path)) if os.path.exists(manifest_path) else {}
        fingerprints, line_fingerprints, n_runs, n_cases = set(), set(), 0, 0
        n_threads_checked = [0]
        for kind, shown in [(main_input, I["cases"])] + [(g["input"], g["cases"]) for g in I.get("controls") or []]:
            for c in shown:
                name = f"ingestion {kind} {c['case']}"
                reps = raw_ing.get((kind, c["case"]), [])
                n_runs, n_cases = n_runs + len(reps), n_cases + 1
                check(len(reps) == c["runs"], f"{name}: {len(reps)} raw runs, report says {c['runs']}")
                typed_input = c["case"] in ("structured", "structured_noindex")
                for r in reps:
                    ins = r["insert"]
                    check(ins["type"] == "QueryFinish" and not ins["exception"], f"{name} r{r['rep']}: insert did not finish cleanly")
                    check(int(r["rows"]) == want_rows and int(ins["written_rows"]) == want_rows, f"{name} r{r['rep']}: rows {r['rows']}")
                    check(r["insert_settings"] == I["insert_settings"], f"{name} r{r['rep']}: insert settings differ from the report's")
                    check(kind not in source_marks or bool(re.search(source_marks[kind], r["select"])),
                          f"{name} r{r['rep']}: the SELECT does not read from the source the report names")
                    # one replica did the whole insert, the one the report names
                    writers = {m["replica"] for m in r["part_log"] if m["event_type"] == "NewPart"}
                    check(writers == {r["replica"]} and r["replica"] == I.get("insert_replica", r["replica"]),
                          f"{name} r{r['rep']}: parts were written by {sorted(writers)}, the insert ran on {r['replica']}")
                    # the insert fetched the whole file set, or nothing when it read a table
                    fetched = int(ins["profile_events"].get(download, 0))
                    size = ((file_sets.get(kind) or {}).get("structured" if typed_input else "unstructured") or {}).get("bytes")
                    if kind == "tables":
                        check(int(ins["profile_events"].get("ReadWriteBufferFromHTTPBytes", 0)) == 0, f"{name} r{r['rep']}: bytes fetched over HTTP by an insert that reads a table")
                    elif size and kind == "parquet":
                        # a Parquet reader leaves out the parts of a file it does not need (indexes, statistics)
                        check(0.85 <= fetched / size <= 1.01, f"{name} r{r['rep']}: {fetched} bytes fetched, the files are {size} bytes")
                    elif size:
                        check(abs(fetched / size - 1) < 0.01, f"{name} r{r['rep']}: {fetched} bytes fetched, the files are {size} bytes")
                    fp = r.get("fingerprint") or {}
                    if c["case"].startswith("structured"):
                        fingerprints.add((str(fp.get("row_fingerprint_sum")), str(fp.get("other_fields_fingerprint_sum"))))
                    elif fp.get("line_fingerprint_sum") is not None:
                        line_fingerprints.add(str(fp["line_fingerprint_sum"]))
                if not reps:
                    continue
                for k, v in figures(reps).items():
                    if k in c:
                        check(close(v, c[k], 1e-6), f"{name} {k}: {v} from the raw records, {c[k]} in the report")
                # Threads, where the page states them: what each statement got is its ConcurrencyControlSlotsAcquired
                # plus one in the query log row, and the sinks are those of the pipeline the server built.
                for shown_rep in c.get("reps") or []:
                    if shown_rep.get("threads_insert") is None:
                        continue
                    r = next((x for x in reps if x["rep"] == shown_rep["rep"]), None)
                    if not check(r is not None and "threads" in r, f"{name} r{shown_rep['rep']}: the page states threads, the raw record has none"):
                        continue
                    slots = lambda part: int(r[part]["profile_events"].get("ConcurrencyControlSlotsAcquired", 0)) + 1
                    check(shown_rep["threads_insert"] == slots("insert") and shown_rep["threads_read_only"] == slots("read_only"),
                          f"{name} r{r['rep']}: threads in the page {shown_rep['threads_read_only']} and {shown_rep['threads_insert']}, "
                          f"the query log rows give {slots('read_only')} and {slots('insert')}")
                    check(shown_rep.get("insert_sinks") == r["threads"]["insert"]["pipeline"].get("sinks"),
                          f"{name} r{r['rep']}: sinks in the page {shown_rep.get('insert_sinks')}, the recorded pipeline has {r['threads']['insert']['pipeline'].get('sinks')}")
                    n_threads_checked[0] += 1
        check(len(fingerprints) == 1, f"ingestion: structured targets do not all hold the same content: {fingerprints}")
        # every target holds the published records, whatever the source
        if published.get("fingerprints"):
            want = (str(published["fingerprints"]["row_fingerprint_sum"]), str(published["fingerprints"]["other_fields_fingerprint_sum"]))
            check(fingerprints == {want}, f"ingestion: structured targets hold {fingerprints}, the files described in {rel(manifest_path)} are {want}")
        if published.get("line_fingerprint_sum") and line_fingerprints:
            check(line_fingerprints == {str(published["line_fingerprint_sum"])},
                  f"ingestion: unstructured targets hold {line_fingerprints}, the files described in {rel(manifest_path)} are {published['line_fingerprint_sum']}")
        if main_input == "native" and published:
            check(published.get("format") == "Native" and all((file_sets.get("native") or {}).get(v, {}).get("bytes") == published["total_bytes"][v]
                                                               for v in ("structured", "unstructured")),
                  f"ingestion: the size of the Native files in the report is not the size in {rel(manifest_path)}")
        if main_input == "native":
            check(bool(published), f"ingestion: the report reads Native files but their description {rel(manifest_path)} is missing")
        if want_rows == EXPECTED_ROWS and setting("fingerprints.row_fingerprint_sum"):
            # inserts of the whole dataset hold the content the dataset's constants name
            check(fingerprints == {(str(setting("fingerprints.row_fingerprint_sum")), str(setting("fingerprints.other_fields_fingerprint_sum")))},
                  f"ingestion: structured targets hold {fingerprints}, dataset.json names other content hashes")
        # server versions and inserting replica, as recorded at the start of every session
        sess_path = os.path.join(raw, "ingest", "sessions.jsonl")
        if I.get("replicas") and os.path.exists(sess_path):
            want = sorted((r["replica"], r["version"]) for r in I["replicas"])
            for s in (json.loads(l) for l in open(sess_path) if l.strip()):
                check(sorted((r["replica"], r["version"]) for r in s["replicas"]) == want and s["insert_replica"] == I["insert_replica"],
                      f"ingestion session {s['started']}: replicas, versions or inserting replica differ from the report's")
        # the description of how the input files are divided covers the rows that were inserted
        for kind, lay in (D.get("ingest_layout") or {}).items():
            # A record with a scope describes a part of the files (the large run read the first file of each form):
            # it holds fewer rows than were inserted and does not count the files.
            partial = bool(lay.get("scope"))
            for variant, row in lay["variants"].items():
                rows_ok = 0 < row["total_rows"] <= want_rows if partial else row["total_rows"] == want_rows
                check(rows_ok and row["units"] >= row.get("files", 1) and row["min_rows_per_unit"] <= row["max_rows_per_unit"],
                      f"ingestion input layout {kind} {variant}: {row['total_rows']} rows in {row['units']} units"
                      + (f" of {row['files']} files" if "files" in row else f" ({lay.get('scope')})"))
        print(f"ingestion: {n_runs} runs in {n_cases} cases checked against the raw records "
              f"(input {main_input}; controls: {', '.join(g['input'] for g in I.get('controls') or []) or 'none'}"
              + (f"; threads of {n_threads_checked[0]} runs checked against their query log rows" if n_threads_checked[0] else "") + ")")

        # the figures of the previous version shown next to these, against that version's own raw records
        V1 = D.get("ingest_v1")
        if V1:
            v1_dir = os.path.join(ROOT, "versions", "v1", "raw", "ingest")
            if check(os.path.exists(os.path.join(v1_dir, "ingest.jsonl")), "the report compares with version 1 but versions/v1/raw/ingest/ingest.jsonl is missing"):
                v1_raw = {}
                for line in open(os.path.join(v1_dir, "ingest.jsonl")):
                    r = json.loads(line)
                    v1_raw.setdefault(r["case"], []).append(r)
                download = "ReadWriteBufferFromHTTPBytes"        # version 1 read tables inside the service
                for c in V1["cases"]:
                    reps = v1_raw.get(c["case"], [])
                    check(len(reps) == c["runs"], f"version 1 ingestion {c['case']}: {len(reps)} raw runs, report says {c['runs']}")
                    for k, v in (figures(reps) if reps else {}).items():
                        if k in c:
                            check(close(v, c[k], 1e-6), f"version 1 ingestion {c['case']} {k}: {v} from the raw records, {c[k]} in the report")
                v1_sessions = [json.loads(l) for l in open(os.path.join(v1_dir, "sessions.jsonl")) if l.strip()]
                check(sorted({(r["replica"], r["version"]) for s in v1_sessions for r in s["replicas"]}) == sorted(tuple(x) for x in V1.get("replicas") or []),
                      "version 1 ingestion: replica versions in the report differ from that version's session records")
                print(f"ingestion: version 1 figures of {len(V1['cases'])} cases checked against versions/v1/raw/ingest")
    else:
        check(not D.get("ingest"), "the report shows ingestion figures but raw/ingest/ingest.jsonl is missing")

    # ---- version note -----------------------------------------------------------------------------------------
    version_path = os.path.join(ROOT, "version.json")
    if D.get("version"):
        check(os.path.exists(version_path) and json.load(open(version_path)) == D["version"], "the version note in the report is not version.json")
        check(os.path.exists(os.path.join(REPO, D["version"]["previous"]["path"], "index.html")), "the previous version named in the report is not in the repository")
    else:
        check(not os.path.exists(version_path), "version.json exists but the report carries no version note")

    # ---- what the page says about the run: the dataset's report/ folder ------------------------------------------
    run_path = os.path.join(ROOT, "report", "run.json")
    facts = jf(run_path)
    R = D.get("run") or {}
    if check(facts is not None, f"{rel(run_path)} is missing: the facts of the run that the page states"):
        computed = {"name": DATASET, "read_path": READ_PATH, "cold_run_settings": COLD_SETTINGS,
                    "paths": {"raw": rel(raw) + "/"},
                    "links": {"findings": f"{REPO_URL}/blob/main/runs/{DATASET}/README.md", "reproduce": f"{REPO_URL}/blob/main/reproduce/README.md", "repository": REPO_URL}}
        check({k: v for k, v in R.items() if k not in computed} == {k: v for k, v in facts.items() if k != "open"}, f"the facts of the run in the page are not those of {rel(run_path)}")
        check({k: R.get(k) for k in computed} == computed, f"dataset, read path, paths or links in the page: { {k: R.get(k) for k in computed} }, expected {computed}")
        # the documents the page links to are files of this repository
        for url in computed["links"].values():
            target = url[len(REPO_URL):].replace("/blob/main/", "", 1).strip("/")
            check(not target or os.path.exists(os.path.join(REPO, target)), f"the page links to {url}, but {target} is not in the repository")
        for k in ("label", "environment", "region", "source_html"):
            check(bool(facts.get(k)), f"{rel(run_path)}: {k} is empty")
        check(D.get("replicas_per_service") == facts.get("replicas_per_service") and D.get("min_replica_gib") == facts.get("min_replica_gib"),
              f"replicas per service or smallest replica size in the page differ from {rel(run_path)}")
        # against the constants of the dataset, where it has them
        check(setting("server.replicas", facts.get("replicas_per_service")) == facts.get("replicas_per_service"), f"{rel(run_path)}: {facts.get('replicas_per_service')} replicas, dataset.json says {setting('server.replicas')}")
        check(str(setting("server.region", "")) in str(facts.get("region")), f"{rel(run_path)}: region {facts.get('region')!r}, dataset.json says {setting('server.region')!r}")
        # a dataset other than the default says at the top of its page what it is and that its times stand alone
        check(DATASET == DEFAULT_DATASET or bool(facts.get("top_note_html")), f"{rel(run_path)}: top_note_html is empty; the page of a further dataset says at the top how it relates to the default benchmark")
        for point in facts.get("open") or []:
            check(False, f"open point in {rel(run_path)}: {point}")
    # prices: the latest record of the dataset, with the region the run names
    pricing = sorted(f for f in (os.listdir(os.path.join(raw, "pricing")) if os.path.isdir(os.path.join(raw, "pricing")) else []) if f.startswith("pricing_") and f.endswith(".json"))
    check((jf(os.path.join(raw, "pricing", pricing[-1])) if pricing else None) == D.get("pricing"), "the prices in the page are not the latest record under raw/pricing/")
    if D.get("pricing"):
        check((str(R.get("pricing_region")) + "_usd_per_compute_unit_hour") in D["pricing"], f"the price record has no prices for {R.get('pricing_region')}, the region the run names")
    # nothing of the documents is carried in the page any more: the page shows results and links to the findings
    for key in ("method_html", "repro_html", "methodology"):
        check(key not in D, f"the page still carries {key}; findings, method and the way to reproduce are documents of the repository")
    readme_checks(D)
    # every section has data, or a line that says why the dataset has none; never both
    left = R.get("left_out") or {}
    swept = [p for p in D["sweep"]["points"] if p["aggregate"]["cold"]["n"] or p["aggregate"]["hot"]["n"]]
    done = lambda g: bool(g) and g.get("hot_status", "missing") != "missing"
    have = {"results": bool(queries) and all(done((B.get(q) or {}).get(rep)) for q in queries for rep in ("structured", "unstructured")), "sweep": len(swept) > 1,
            "ingest": bool(D.get("ingest")), "decomp": bool(D.get("decomposition")), "example": bool(D.get("example")), "validation": bool(D.get("validation")),
            "storage": bool(D.get("compression")), "size_control": bool(D.get("order_lab")), "config": bool(D.get("sessions"))}
    for key, ok in have.items():
        check(ok or bool(left.get(key)), f"section {key}: no data and no line in left_out of {rel(run_path)} that says why")
        check(not (ok and left.get(key)), f"section {key}: has data, and a line in left_out of {rel(run_path)} that says it has none")
    check(set(left) <= set(have), f"left_out of {rel(run_path)} names sections the page does not have: {sorted(set(left) - set(have))}")
    for key, path in (("validation", os.path.join(raw, "validation", "full.json")), ("example", os.path.join(raw, "load", "example_rows.json"))):
        check(bool(D.get(key)) == os.path.exists(path), f"{key}: the page and {rel(path)} do not both exist")
    if D.get("validation"):
        V = jf(os.path.join(raw, "validation", "full.json")) or {}
        same = {q: r.get("equivalent", r.get("status") == "EQUIVALENT") for q, r in (V.get("queries") or {}).items()}
        check(sorted(same) == sorted(queries) and all(same.values()) and {q: v.get("equivalent") for q, v in D["validation"]["queries"].items()} == same,
              "equivalence of the query pairs on the full tables: the page and raw/validation/full.json differ, or a pair is not equivalent")
    # Both tables hold the records of the snapshot they were built from: the same content hashes computed over the
    # snapshot, over the structured table and over the unstructured table with every line parsed back (raw/load).
    # The page states that outcome, so the three results are read here on their own and compared with the dataset's
    # constants.
    trip = {}
    for key, fname in (("snapshot", "05_base_fingerprint_for_round_trip.txt"), ("structured", "03_structured_fingerprint.txt"),
                       ("lines_parsed_back", "04_round_trip_check.txt")):
        path = os.path.join(raw, "load", fname)
        trip[key] = dict(re.findall(r"(?m)^([a-z_]+):\s+(\d+)", open(path).read())) if os.path.exists(path) else None
    if D.get("validation"):
        check(all(trip.values()), "the page reports the equivalence of the two tables, but raw/load holds no complete record that both hold the "
                                  "snapshot's records (03_structured_fingerprint, 04_round_trip_check, 05_base_fingerprint_for_round_trip)")
    if all(trip.values()):
        check(D.get("round_trip") == trip, "the comparison of the two tables with the snapshot: the page and raw/load differ")
        content = {"rows": str(EXPECTED_ROWS), "row_fingerprint_sum": str(setting("fingerprints.row_fingerprint_sum", "2253142784097013366")),
                   "other_fields_fingerprint_sum": str(setting("fingerprints.other_fields_fingerprint_sum", "5274597358233123081"))}
        for key, got in trip.items():
            check({k: got.get(k) for k in content} == content,
                  f"comparison with the snapshot, {key}: {({k: got.get(k) for k in content})}, the dataset's row count and content hashes are {content}")
        check(trip["lines_parsed_back"].get("unparsed_lines") == "0", f"comparison with the snapshot: {trip['lines_parsed_back'].get('unparsed_lines')} lines could not be parsed back")
        print(f"records: snapshot, structured table and parsed lines agree in {EXPECTED_ROWS:,} rows and both content hashes; 0 lines unparsed")
    else:
        check(not D.get("round_trip"), "the page holds a comparison with the snapshot that raw/load does not")

    # ---- nothing secret in the page ---------------------------------------------------------------------------
    # Every .env of the repository: the one at the top (control-plane keys), and those of the datasets and of their
    # ingestion services. Names of users and regions are not secret and occur in the page; the bucket of the default
    # dataset is public and named in the page on purpose.
    env_files = [os.path.join(REPO, ".env")]
    base = os.path.join(REPO, "runs")
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        env_files += [os.path.join(base, name, ".env"), os.path.join(base, name, "ingest", ".env")]
    public_bucket_envs = {os.path.join(REPO, ".env"), os.path.join(base, DEFAULT_DATASET, ".env")}
    for env_path in env_files:
        if not os.path.exists(env_path):
            continue
        public = {"BENCH_USER", "SRC_USER", "ORCH_USER", "ORCH_REGION"} | ({"GCS_BUCKET"} if env_path in public_bucket_envs else set())
        for line in open(env_path):
            if "=" not in line or line.startswith("#"):
                continue
            k, v = line.rstrip("\n").split("=", 1)
            v = v.strip("'\"")
            if k in public or len(v) < 6:
                continue
            if k == "GCS_BUCKET":
                # the bucket of a dataset that is not public: not a credential, so reported and not counted as a problem
                if v in page:
                    print(f"note: the name of the bucket in {rel(env_path)} (GCS_BUCKET) occurs {page.count(v)} times in the page")
                continue
            check(v not in page, f"the value of {k} from {rel(env_path)} appears in the report")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", default=os.path.join(REPO if DATASET == DEFAULT_DATASET else ROOT, "index.html"))
    ap.add_argument("--baseline-tag", default="baseline")
    ap.add_argument("--baseline-size", type=int, default=int(setting("protocol.baseline_size_gib", 32)))
    ap.add_argument("--sweep-tag", default="sweep")
    ap.add_argument("--control-tag", default=None, help="tag of a control session (default: protocol.control_tag of the dataset, or thread_control)")
    args = ap.parse_args()

    if not os.path.exists(args.html):
        sys.exit(f"{args.html} does not exist: build the page of dataset {DATASET} first with scripts/build_report.py")
    page = open(args.html).read()
    m = re.search(r"const ALL = (\{.*?\});\n", page, re.S)
    if not m:
        sys.exit(f"{args.html}: no data found in the page (it was not built by scripts/build_report.py of this version)")
    ALL = json.loads(m.group(1).replace("<\\/", "</"))
    several = "datasets" in ALL
    D = ALL["datasets"].get(DATASET) if several else ALL
    print(f"dataset {DATASET}: {os.path.relpath(args.html)}" + (f", a page of {len(ALL['datasets'])} datasets" if several else ""))
    if D is None or ((D.get("run") or {}).get("name") or DATASET) != DATASET:
        sys.exit(f"{args.html} does not hold dataset {DATASET}: it holds {list(ALL['datasets']) if several else (ALL.get('run') or {}).get('name')}")

    block_checks(D, page, args)
    own = (checks, len(problems))
    # The top-level page: which datasets belong in it, and the other datasets' parts of it.
    if DATASET == DEFAULT_DATASET and os.path.abspath(args.html) == os.path.join(REPO, "index.html"):
        others = page_checks(ALL, args)
        document_checks(ALL)
        if several:
            print(f"\ndataset {DATASET}: {own[0]} checks, {own[1]} problems")
            for name in others:
                other_dataset(name, args)

    print(f"\n{checks} checks, {len(problems)} problems")
    for p in problems[:60]:
        print("  PROBLEM:", p)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
