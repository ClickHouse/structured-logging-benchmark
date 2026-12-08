#!/usr/bin/env python3
"""Ingestion cost: CPU and memory needed to insert the same records into each representation.

Every case inserts all rows of the benchmark dataset, in arrival (time) order, into a fresh empty table with
the final table's DDL, on one replica, with identical insert settings. The service must be otherwise idle.

Input (--input)
  native     the published Native files compressed with zstd (reproduce/manifest.json), read with url(). Native is
             the format in which a collector hands records to ClickHouse. This is the measurement of version 2.
  tables     bench.lines_base and bench.logs_base inside the service: the input of version 1, kept as a control.
  parquet    the same rows in the same order and slices as Parquet under a temporary prefix
             (scripts/export_native.py --set parquet_control): a control for Native against Parquet.

Cases
  unstructured            (Timestamp, Line)            -> unstructured table (text index on Line)
  structured              14 typed columns             -> structured table (codecs, skip indexes, text index on Body)
  structured_parse        (Timestamp, Line), each field extracted from the line with a regular expression at insert
                                                       -> structured table. What "structure it inside ClickHouse" costs.
  unstructured_noindex    as unstructured, table without the text index
  structured_noindex      as structured, table without any skip or text index
The two *_noindex cases separate the cost of index building from the cost of the representation itself.

For each case and repetition the script records
  - the INSERT's query_log row: duration, peak memory, CPU time (user, system), rows and bytes written, time spent
    sorting blocks, building skip indexes and writing;
  - the cost of reading the input alone (the same SELECT with FORMAT Null), so it can be subtracted;
  - background merges until the table is one part (part_log: count, duration, peak memory, CPU);
  - per-second server CPU and memory on every replica for the whole window (system.metric_log).

Usage: ingest_test.py run [--input native] [--cases a,b] [--reps 2] [--first-rep 1]        ingest_test.py summary

A dataset under runs/ describes what differs in its dataset.json (block `ingest`, and the fields of the line):
  - its files may be in a private bucket (ingest.access = "private"); they are then read with gcs() through a
    named collection on the service, and the manifest of the files is ingest/manifest.json;
  - the measurement may run on a service of its own (ingest.separate_service, BENCH_ENV_FILE=<dataset>/ingest/.env)
    while the dataset's service is busy with the query benchmark. That service holds no data; `ingest_test.py
    definitions` copies the definitions of the two benchmark tables to it as empty tables, and every case
    takes the definition of its table from there, as it does from the benchmark tables on the default dataset;
  - `--set NAME` reads another set of files (a rehearsal on a sample) and writes to raw/ingest_<NAME>/.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_settings import BASE_SETTINGS, QUERY_SETTINGS  # noqa: E402
from chcloud import load_env  # noqa: E402
from chsql import Client, QueryError, cluster_probe, run_long, short_host  # noqa: E402
import line_format  # noqa: E402

from dataset import EXPECTED_ROWS, MEASURE_VERSION_PREFIX, REPO, ROOT, setting  # noqa: E402,F401  see dataset.py
OUT = os.path.join(ROOT, "raw", "ingest")
DB = "bench_ingest"

ING = setting("ingest", {}) or {}
PRIVATE = ING.get("access") == "private"             # files in a private bucket, read through a named collection
COLLECTION = ING.get("named_collection", "bench_gcs")
SEPARATE = bool(ING.get("separate_service"))         # the measurement runs on a service that does not hold the benchmark tables
LONG = bool(ING.get("long_statements"))              # statements run for many minutes: keep their connection alive
PROGRESS = {"send_progress_in_http_headers": 1, "http_headers_progress_interval_ms": 10000}
FILESET = "native"                                   # --set: the set of files that is read
DEFINITIONS = os.path.join(ROOT, "ingest", "table_definitions.json")

# What a dataset sends with every statement that is measured, the read-alone statement and the insert alike
# (ingest.thread_settings). The large run switches off the two limits by which this server lowers max_threads and
# max_insert_threads when little memory is free: with them, what ran before a case decided how many threads it got.
THREAD_SETTINGS = dict(ING.get("thread_settings", {}))
# Identical for every case. One replica does the insert (parallel_distributed_insert_select = 0).
INSERT_SETTINGS = {"parallel_distributed_insert_select": 0, "max_insert_threads": 4, "max_threads": 8,
                   "min_insert_block_size_rows": 1048576, "min_insert_block_size_bytes": 268435456,
                   **ING.get("insert_settings", {}), **THREAD_SETTINGS}
READ_SETTINGS = {**BASE_SETTINGS, "max_threads": INSERT_SETTINGS["max_threads"], **THREAD_SETTINGS}   # the read-alone statement
PREPARE = bool(ING.get("drop_page_cache"))     # empty the page cache of every replica before each measured statement
THREAD_CHECK = ING.get("thread_check") or {}   # what a statement must have got; a case that did not get it fails
REPLICAS = {}                                  # replica name to a client pinned to it (set by cmd_run when PREPARE)

TYPED_COLS = [c["name"] for c in setting("structured_columns", [])] or \
             ["Timestamp", "ServiceName", "SeverityText", "TraceId", "K8sNamespace", "K8sNodeName", "K8sPodName",
              "UrlPath", "UserAgent", "HttpMethod", "HttpStatusCode", "DurationMs", "BytesSent", "Body"]

# Parse a line back into the typed columns (inverse of scripts/line_format.py). The datasets need no un-escaping
# of the bare tokens (the check of the header fields in sql/01_base_snapshot.sql of the dataset counts none), so
# each token is taken as is; '-' means absent. The statement is written from the fields of the dataset's line.
def _parse_select():
    out = []
    for col in TYPED_COLS:
        i = line_format.FIELDS.index(col) + 1 if col in line_format.FIELDS else 0
        if col == "Timestamp":
            out.append("Timestamp")
        elif col == "Body":
            out.append("g[13] AS Body")
        elif col in line_format.NUMERIC:
            out.append(f"to{line_format.TYPES[col]}OrZero(g[{i}]) AS {col}")
        elif col in line_format.QUOTED:
            out.append(f"if(g[{i}] = '-', '', replaceAll(replaceAll(substring(g[{i}], 2, length(g[{i}]) - 2), "
                       f"'\\\\\"', '\"'), '\\\\\\\\', '\\\\')) AS {col}")
        else:
            out.append(f"if(g[{i}] = '-', '', g[{i}]) AS {col}")
    return (f"\nWITH extractGroups(Line, {line_format.PARSE_ALL}) AS g\nSELECT\n    " + ",\n    ".join(out)
            + "\nFROM bench.lines_base\n")


PARSE_SELECT = _parse_select()

INPUTS = ("native", "tables", "parquet")
MAIN_INPUT = "native"


def manifest():
    """The description of the files that are read: reproduce/manifest.json of the published dataset, or the
    manifest a dataset names (ingest.manifest), or ingest/manifest_<set>.json for another set of its files."""
    path = os.path.join(ROOT, ING.get("manifest", "reproduce/manifest.json")) if FILESET == "native" \
        else os.path.join(ROOT, "ingest", f"manifest_{FILESET}.json")
    with open(path) as fh:
        return json.load(fh)


def expected():
    """Rows and fingerprints a table filled by an insert must have: the known values of the default dataset, or
    those the manifest of a private set carries (taken from the tables when the files were written)."""
    if not PRIVATE:
        return {"rows": EXPECTED_ROWS, "structured": EXPECTED_FINGERPRINT, "lines": EXPECTED_LINE_FINGERPRINT}
    m = manifest()
    if FILESET == "native" and int(m["rows"]) != EXPECTED_ROWS:
        raise SystemExit(f"the manifest describes {m['rows']} rows, the dataset has {EXPECTED_ROWS}")
    return {"rows": int(m["rows"]), "lines": str(m["line_fingerprint_sum"]),
            "structured": (str(m["fingerprints"]["row_fingerprint_sum"]), str(m["fingerprints"]["other_fields_fingerprint_sum"]))}


def sources(kind):
    """The two inputs, (Timestamp, Line) and the 14 typed columns, as FROM expressions. The files are read
    without a key through their public URL, and each format is read as it describes itself (no structure given)."""
    if kind == "tables":
        return {"lines": "bench.lines_base", "typed": "bench.logs_base"}
    m = manifest()
    if PRIVATE:
        # a private bucket: the named collection on the service holds the bucket and the key, the statement only the path
        if kind != "native" or m.get("format") != "Native":
            raise SystemExit("this dataset has Native files only")
        pat = m["prefix"] + "/{v}/logs_{v}_{{00..{last:02d}}}.native.zst"
        return {k: f"gcs({COLLECTION}, filename = '{pat.format(v=v, last=len(m['files'][v]) - 1)}', format = 'Native')"
                for k, v in (("lines", "unstructured"), ("typed", "structured"))}
    base = m["base_url"].rstrip("/")
    n = {v: len(m["files"][v]) for v in ("structured", "unstructured")}
    if m.get("format") != "Native":
        raise SystemExit("reproduce/manifest.json does not describe the Native files")
    if kind == "native":
        fmt, pat = "Native", base + "/native/{v}/logs_{v}_{{00..{last:02d}}}.native.zst"
    else:
        fmt, pat = "Parquet", base + "/tmp/parquet_arrival_order/{v}/logs_{v}_{{00..{last:02d}}}.parquet"
    return {"lines": f"url('{pat.format(v='unstructured', last=n['unstructured'] - 1)}', '{fmt}')",
            "typed": f"url('{pat.format(v='structured', last=n['structured'] - 1)}', '{fmt}')"}


def selects(kind):
    src = sources(kind)
    return {
        "lines": "SELECT Timestamp, Line FROM " + src["lines"],
        "typed": "SELECT " + ", ".join(TYPED_COLS) + " FROM " + src["typed"],
        "parse": PARSE_SELECT.strip().replace("FROM bench.lines_base", "FROM " + src["lines"]),
    }


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def append(name, rec):
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, name), "a") as fh:
        fh.write(json.dumps(rec) + "\n")


def table_ddl(client, source_table, target, strip_indexes):
    """The final table's column list (types, codecs, indexes) and sort key, as the server stores them, for a new
    table; optionally without the INDEX lines. The engine clause is written as plain MergeTree: the service turns
    it into its replicated engine, as it did for the final tables."""
    import re
    ddl = client.scalar(f"SHOW CREATE TABLE {source_table}")          # TSVRaw: real newlines, nothing escaped
    body = ddl[ddl.index("("):ddl.index("\nENGINE")]
    lines = body.split("\n")
    if strip_indexes:
        lines = [l for l in lines if not l.strip().startswith("INDEX ")]
    body = re.sub(r",\s*\n\)", "\n)", "\n".join(lines))
    db, name = source_table.split(".")
    key = client.scalar(f"SELECT sorting_key FROM system.tables WHERE database = '{db}' AND name = '{name}'")
    return f"CREATE TABLE {target}\n{body}\nENGINE = MergeTree\nORDER BY ({key})"


CASES = {
    "unstructured":         {"final": "bench.logs_unstructured", "select": "lines", "strip": False},
    "structured":           {"final": "bench.logs_structured",   "select": "typed", "strip": False},
    "structured_parse":     {"final": "bench.logs_structured",   "select": "parse", "strip": False},
    "unstructured_noindex": {"final": "bench.logs_unstructured", "select": "lines", "strip": True},
    "structured_noindex":   {"final": "bench.logs_structured",   "select": "typed", "strip": True},
}

QLOG = """
SELECT query_id, hostName() AS host, toString(type) AS type, toString(query_start_time_microseconds) AS started_at,
       toString(event_time_microseconds) AS finished_at, query_duration_ms, read_rows, read_bytes,
       written_rows, written_bytes, memory_usage, peak_threads_usage, ProfileEvents AS profile_events, exception
FROM clusterAllReplicas('default', system.query_log)
WHERE event_date >= today() - 1 AND query_id = '{qid}' AND type != 'QueryStart'
"""

MERGES = """
SELECT hostName() AS host, toString(event_type) AS event_type, count() AS events, sum(rows) AS rows,
       sum(duration_ms) AS duration_ms, max(peak_memory_usage) AS peak_memory_usage,
       sum(ProfileEvents['OSCPUVirtualTimeMicroseconds']) AS cpu_us,
       sum(ProfileEvents['UserTimeMicroseconds']) AS user_us, sum(ProfileEvents['SystemTimeMicroseconds']) AS system_us,
       sum(size_in_bytes) AS bytes_written, toString(min(event_time)) AS first_event, toString(max(event_time)) AS last_event
FROM clusterAllReplicas('default', system.part_log)
WHERE database = '{db}' AND table = '{table}' AND event_type IN ('NewPart', 'MergeParts') AND event_time >= toDateTime('{since}', 'UTC')
GROUP BY host, event_type ORDER BY host, event_type
"""

SERIES = """
SELECT hostName() AS host, toUnixTimestamp(event_time) AS t,
       ProfileEvent_OSCPUVirtualTimeMicroseconds / 1e6 AS cpu_cores,
       CurrentMetric_MemoryTracking AS memory_tracked_bytes,
       CurrentMetric_Merge AS merges, CurrentMetric_Query AS queries
FROM clusterAllReplicas('default', system.metric_log)
WHERE event_time >= toDateTime('{t0}', 'UTC') AND event_time <= toDateTime('{t1}', 'UTC')
ORDER BY host, t
"""


# The nine fields that are not in the row fingerprint, in the order of the log line (scripts/line_format.py).
_OTHER = line_format._wrap(["toString(UrlPath)" if c == "UrlPath" else c for c in line_format.OTHER_FIELDS], 95, " " * 22)
FINGERPRINT = f"""
SELECT count() AS rows,
       sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body)) AS row_fingerprint_sum,
       sum(cityHash64({_OTHER})) AS other_fields_fingerprint_sum
FROM {{table}}
"""
EXPECTED_FINGERPRINT = ("2253142784097013366", "5274597358233123081")   # raw/load/03_structured_fingerprint.txt
LINE_FINGERPRINT = "SELECT count() AS rows, sum(cityHash64(Timestamp, Line)) AS line_fingerprint_sum FROM {table}"
EXPECTED_LINE_FINGERPRINT = "897006547912413107"                        # bench.logs_unstructured, raw/publish


def utc(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ts))


def wait_quiet(client, timeout=3600):
    started = time.time()
    while time.time() - started < timeout:
        if int(client.scalar("SELECT count() FROM clusterAllReplicas('default', system.merges)")) == 0:
            return
        time.sleep(5)
    raise TimeoutError("merges still running")


def wait_single_part(client, table, timeout=7200):
    db, name = table.split(".")
    started = time.time()
    while time.time() - started < timeout:
        parts = int(client.scalar(f"SELECT count() FROM system.parts WHERE database = '{db}' AND table = '{name}' AND active"))
        merges = int(client.scalar(f"SELECT count() FROM clusterAllReplicas('default', system.merges) WHERE database = '{db}' AND table = '{name}'"))
        if parts == 1 and merges == 0:
            return
        if merges == 0 and parts > 1:
            try:
                client.query(f"OPTIMIZE TABLE {table} FINAL", timeout=600)
            except QueryError:
                pass
        time.sleep(5)
    raise TimeoutError(f"{table} did not reach one part")


def fetch_log(client, qid):
    for _ in range(8):
        client.query("SYSTEM FLUSH LOGS ON CLUSTER default")
        rows = client.rows(QLOG.format(qid=qid))
        if rows:
            rows[0]["replica"] = short_host(rows[0].pop("host"))
            return rows[0]
        time.sleep(3)
    return None


STATE = ("SELECT metric, toString(value) AS value FROM system.metrics "
         "WHERE metric IN ('MemoryTracking', 'PageCacheBytes', 'PageCacheCells', 'Merge', 'Query') "
         "UNION ALL SELECT name, value FROM system.server_settings WHERE name = 'max_server_memory_usage'")

NEW_PARTS = """
SELECT toUnixTimestamp64Milli(event_time_microseconds) AS end_ms, duration_ms
FROM clusterAllReplicas('default', system.part_log)
WHERE event_date >= today() - 1 AND database = '{db}' AND table = '{table}' AND event_type = 'NewPart'
  AND event_time >= toDateTime('{since}', 'UTC')
ORDER BY end_ms
"""


def prepare(step):
    """Before a statement that is measured: empty the userspace page cache of every replica, then record what each
    replica holds. The memory the server tracks includes that cache, and what is left of the server's memory limit
    is the free memory by which the server would lower the threads of a statement (see THREAD_SETTINGS)."""
    out = {"step": step, "at": utc(time.time()), "replicas": {}}
    for name, c in sorted(REPLICAS.items()):
        sent, err = None, ""
        for verb in ("DROP", "CLEAR"):      # the spelling differs between server versions
            try:
                c.query(f"SYSTEM {verb} PAGE CACHE", timeout=300)
                sent = f"SYSTEM {verb} PAGE CACHE"
                break
            except QueryError as exc:
                err = str(exc)[:200]
        if sent is None:
            raise RuntimeError(f"the page cache of {name} could not be emptied: {err}")
        out["replicas"][name] = {"statement": sent}
    time.sleep(3)
    for name, c in sorted(REPLICAS.items()):
        m = {r["metric"]: int(float(r["value"])) for r in c.rows(STATE)}
        out["replicas"][name].update({"memory_tracked_bytes": m.get("MemoryTracking"), "page_cache_bytes": m.get("PageCacheBytes"),
                                      "page_cache_cells": m.get("PageCacheCells"), "merges": m.get("Merge"),
                                      "memory_limit_bytes": m.get("max_server_memory_usage"),
                                      "free_of_the_memory_limit_bytes": m.get("max_server_memory_usage", 0) - m.get("MemoryTracking", 0)})
    return out


def pipeline_of(client, statement, settings):
    """The pipeline the server builds for a statement, without running it (EXPLAIN PIPELINE): the streams that read
    the files and, for an insert, the sinks that write parts."""
    import re
    text = client.query("EXPLAIN PIPELINE " + statement, settings=settings, fmt="TSVRaw", timeout=300)["text"]
    if text.lstrip().startswith("digraph"):          # an insert: one node per processor
        labels = re.findall(r'label="([^"]+)"', text)
        return {"source_streams": sum(1 for l in labels if l.startswith("ReadFromObjectStorage")),
                "sinks": sum(1 for l in labels if "MergeTreeSink" in l)}
    m = re.search(r"^\s*ReadFromObjectStorage(?: × (\d+))?", text, re.M)      # a select: processors with their number
    return {"source_streams": int(m.group(1) or 1) if m else 0}


def expected_streams():
    """Streams that read the files: for a file pattern the server builds one source per thread, whatever the number
    of files that match (it lists them only when the statement runs), so this is max_threads."""
    return INSERT_SETTINGS["max_threads"]


def expected_threads():
    """Threads a finished statement must have got: one per file that can be read at a time, at most max_threads."""
    return min(INSERT_SETTINGS["max_threads"], min(len(v) for v in manifest()["files"].values()))


def check_pipeline(target, what, pipe):
    """Stop before a statement is run if the server would not give it the threads the measurement states."""
    problems = []
    if pipe["source_streams"] != expected_streams():
        problems.append(f"{pipe['source_streams']} streams read the files, expected {expected_streams()}")
    if "sinks" in pipe and pipe["sinks"] != INSERT_SETTINGS["max_insert_threads"]:
        problems.append(f"{pipe['sinks']} sinks write parts, expected {INSERT_SETTINGS['max_insert_threads']}")
    if problems:
        raise RuntimeError(f"{target}, {what}: the server builds another pipeline than the measurement states: " + "; ".join(problems))


def threads_of(q):
    """The threads a finished statement got, as the server counted them: one without a slot, the others with one."""
    pe = (q or {}).get("profile_events", {})
    got = int(pe.get("ConcurrencyControlSlotsAcquired", 0))
    return {"concurrency_control_slots_acquired": got, "threads_got": got + 1,
            "peak_threads_usage": int((q or {}).get("peak_threads_usage") or 0)}


def parts_at_a_time(events, elapsed_ms):
    """How many parts the insert wrote at the same time, from the NewPart events of the part log: each event ends
    at its time and began duration_ms earlier. mean is the sum of the durations over the elapsed time of the insert."""
    spans = [(int(e["end_ms"]) - int(e["duration_ms"]), int(e["end_ms"])) for e in events]
    points = sorted([(a, 1) for a, _ in spans] + [(b, -1) for _, b in spans])     # at one instant, ends before starts
    cur, peak, last, held = 0, 0, (points[0][0] if points else 0), {}
    for t, d in points:
        held[cur] = held.get(cur, 0) + (t - last)
        last, cur = t, cur + d
        peak = max(peak, cur)
    total = sum(b - a for a, b in spans)
    return {"new_parts": len(spans), "sum_of_durations_s": round(total / 1000, 1), "insert_elapsed_s": round(elapsed_ms / 1000, 1),
            "mean": round(total / max(1, elapsed_ms), 2), "peak": peak,
            "seconds_with_k_parts_in_writing": {str(k): round(v / 1000, 1) for k, v in sorted(held.items()) if k > 0}}


def check_threads(rec, case):
    """What the finished statements of a case got, against what the measurement states. Returns the problems."""
    problems, least_threads = [], expected_threads()
    for step, label in (("read_only", "the read-alone statement"), ("insert", "the insert")):
        got = rec["threads"][step]["threads_got"]
        if got < least_threads:
            problems.append(f"{label} got {got} threads, expected at least {least_threads}")
    parts = rec["threads"]["insert"]["parts_at_a_time"]
    least = float(THREAD_CHECK.get("mean_parts_at_a_time_at_least", 0))
    if case not in THREAD_CHECK.get("parts_check_not_for", []) and parts["mean"] < least:
        problems.append(f"the insert wrote {parts['mean']} parts at a time on average, expected at least {least}")
    return problems


def run_case(client, replica, case, rep, kind=MAIN_INPUT):
    spec = CASES[case]
    name = f"{case}_r{rep}" if kind == MAIN_INPUT else f"{case}_{kind}_r{rep}"
    target = f"{DB}.{name}"
    select = selects(kind)[spec["select"]]
    exp = expected()
    check_settings = {**BASE_SETTINGS, **(PROGRESS if LONG else {})}
    stamp = int(time.time())
    client.query(f"DROP TABLE IF EXISTS {target} SYNC")
    create = table_ddl(client, spec["final"], target, spec["strip"])
    client.query(create)
    wait_quiet(client)
    state = [prepare("before the read-alone statement")] if PREPARE else None
    time.sleep(10)   # a quiet margin before the window, visible in the per-second series
    rec = {"case": case, "rep": rep, "input": kind, "replica": replica, "target": target, "create_table": create,
           "insert_settings": INSERT_SETTINGS, "select": select}
    pipes = {}
    if PREPARE:
        rec["read_settings"], rec["state"] = READ_SETTINGS, state
    if THREAD_CHECK:
        pipes["read_only"] = pipeline_of(client, select, READ_SETTINGS)
        check_pipeline(target, "the read-alone statement", pipes["read_only"])

    # 1. cost of producing the input alone
    qid = f"ingest-{kind}-{case}-r{rep}-{stamp}-read"
    if LONG:
        run_long(client, select + "\nFORMAT Null", qid, settings=READ_SETTINGS, timeout=14400, log=log)
    else:
        client.query(select + "\nFORMAT Null", settings=READ_SETTINGS, query_id=qid, timeout=7200)
    rec["read_only"] = fetch_log(client, qid)
    time.sleep(5)

    # 2. the insert
    if PREPARE:
        rec["state"].append(prepare("before the insert"))
    if THREAD_CHECK:
        pipes["insert"] = pipeline_of(client, f"INSERT INTO {target}\n{select}", INSERT_SETTINGS)
        check_pipeline(target, "the insert", pipes["insert"])
    qid = f"ingest-{kind}-{case}-r{rep}-{stamp}-insert"
    t0 = time.time()
    run_long(client, f"INSERT INTO {target}\n{select}", qid, settings=INSERT_SETTINGS, timeout=14400, log=log)
    t1 = time.time()
    rec["insert"] = fetch_log(client, qid)
    rec["insert_window_utc"] = [utc(t0), utc(t1)]
    rec["parts_after_insert"] = int(client.scalar(f"SELECT count() FROM system.parts WHERE database = '{DB}' AND table = '{name}' AND active"))
    if THREAD_CHECK:
        # the threads both statements got, and the parts the insert wrote at the same time; a case that did not get
        # what the measurement states stops here, before the merges, and is kept in failed.jsonl
        events = client.rows(NEW_PARTS.format(db=DB, table=name, since=utc(t0 - 5)))
        rec["threads"] = {"read_only": {**threads_of(rec["read_only"]), "pipeline": pipes["read_only"]},
                          "insert": {**threads_of(rec["insert"]), "pipeline": pipes["insert"],
                                     "parts_at_a_time": parts_at_a_time(events, int((rec["insert"] or {}).get("query_duration_ms", 0)))}}
        problems = check_threads(rec, case)
        if problems:
            rec["failed"] = problems
            append("failed.jsonl", rec)
            raise RuntimeError(f"{target}: " + "; ".join(problems))

    # 3. merges down to one part
    wait_single_part(client, target, timeout=int(ING.get("merge_timeout_s", 7200)))
    t2 = time.time()
    rows = int(client.scalar(f"SELECT count() FROM {target}"))
    if rows != exp["rows"]:
        raise RuntimeError(f"{target}: {rows} rows, expected {exp['rows']}")
    rec["rows"] = rows
    if spec["final"] == "bench.logs_structured":
        # the table built by this insert must hold the same values as the benchmarked table
        fp = client.rows(FINGERPRINT.format(table=target), settings=check_settings)[0]
        rec["fingerprint"] = fp
        if (str(fp["row_fingerprint_sum"]), str(fp["other_fields_fingerprint_sum"])) != exp["structured"]:
            raise RuntimeError(f"{target}: content differs from bench.logs_structured: {fp}")
    else:
        # likewise for the lines: the same hash over (Timestamp, Line) as the benchmarked unstructured table
        fp = client.rows(LINE_FINGERPRINT.format(table=target), settings=check_settings)[0]
        rec["fingerprint"] = fp
        if str(fp["line_fingerprint_sum"]) != exp["lines"]:
            raise RuntimeError(f"{target}: content differs from bench.logs_unstructured: {fp}")
    rec["merge_window_utc"] = [utc(t1), utc(t2)]
    time.sleep(8)
    client.query("SYSTEM FLUSH LOGS ON CLUSTER default")
    merges = client.rows(MERGES.format(db=DB, table=name, since=utc(t0 - 5)))
    for m in merges:
        m["replica"] = short_host(m.pop("host"))
    rec["part_log"] = merges
    rec["final_bytes_on_disk"] = int(client.scalar(f"SELECT sum(bytes_on_disk) FROM system.parts WHERE database = '{DB}' AND table = '{name}' AND active"))
    series = client.rows(SERIES.format(t0=utc(t0 - 10), t1=utc(t2 + 5)))
    for s in series:
        s["replica"] = short_host(s.pop("host"))
    append("series.jsonl", {"case": case, "rep": rep, "input": kind, "insert_replica": replica, "t_insert_start": int(t0), "t_insert_end": int(t1),
                            "t_merged": int(t2), "series": series})
    append("ingest.jsonl", rec)
    ins = rec["insert"] or {}
    pe = ins.get("profile_events", {})
    ro = rec["read_only"] or {}
    log(f"{kind} {case} r{rep}: input alone {int(ro.get('query_duration_ms', 0)) / 1000:.1f}s, insert {int(ins.get('query_duration_ms', 0)) / 1000:.1f}s, "
        f"cpu {int(pe.get('OSCPUVirtualTimeMicroseconds', 0)) / 1e6:.0f}s, "
        f"peak mem {int(ins.get('memory_usage', 0)) / 2**30:.2f} GiB, merges to one part {t2 - t1:.0f}s"
        + (f", threads {rec['threads']['read_only']['threads_got']} and {rec['threads']['insert']['threads_got']}, "
           f"{rec['threads']['insert']['pipeline']['sinks']} sinks, {rec['threads']['insert']['parts_at_a_time']['mean']} parts at a time"
           if THREAD_CHECK else ""))
    client.query(f"DROP TABLE IF EXISTS {target} SYNC")


BENCH_TABLES = ("bench.logs_unstructured", "bench.logs_structured")
# Where the dataset's SQL files create the two tables (file under the dataset's sql/, name of the statement).
CREATE_STATEMENTS = {"bench.logs_unstructured": ("02_unstructured.sql", "01_create_logs_unstructured"),
                     "bench.logs_structured": ("03_structured.sql", "01_create_logs_structured")}


def _bare(key):
    """The server reports the key of `ORDER BY (a)` as "(a)" and that of `ORDER BY a` as "a": the same key."""
    if key.startswith("(") and key.endswith(")"):
        depth = 0
        for i, ch in enumerate(key):
            depth += (ch == "(") - (ch == ")")
            if depth == 0 and i < len(key) - 1:
                return key
        return key[1:-1]
    return key


def definition_of(client, table):
    """What a case copies from a benchmark table: the column list with types, codecs and indexes, and the sort key."""
    ddl = client.scalar(f"SHOW CREATE TABLE {table}")
    db, name = table.split(".")
    key = client.scalar(f"SELECT sorting_key FROM system.tables WHERE database = '{db}' AND name = '{name}'")
    return {"columns_and_indexes": ddl[ddl.index("("):ddl.index("\nENGINE")], "sorting_key": _bare(key)}


def cmd_definitions(args):
    """For a measurement on a service of its own: read the definitions of the two benchmark tables from the
    dataset's service and create them, empty, on the ingestion service. ingest/table_definitions.json keeps what
    was read, and every run checks the ingestion service against it. The benchmark table is what is measured, so
    its definition is the one that counts. The statement that creates the table in the dataset's SQL files is
    run on the ingestion service as well, under another name, and what it gives is compared: a difference (an
    index that a later statement of the SQL files added or dropped) is recorded and printed."""
    from run_sql_file import parse
    if not SEPARATE:
        raise SystemExit("this dataset measures ingestion on its own service: nothing to copy")
    main = Client("BENCH", env=load_env(os.path.join(ROOT, ".env")))
    ingest = Client("BENCH", env=load_env(os.path.join(ROOT, "ingest", ".env")))
    if main.url == ingest.url:
        raise SystemExit("ingest/.env names the dataset's own service")
    replicas = len(cluster_probe(ingest)["replicas"])
    out = {"taken_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "taken_from": "the benchmark tables on the dataset's service",
           "server_version_of_the_source": main.scalar("SELECT version()"), "tables": {}}
    ingest.query("CREATE DATABASE IF NOT EXISTS bench")
    for table in BENCH_TABLES:
        db, name = table.split(".")
        pending = int(main.scalar(f"SELECT count() FROM system.mutations WHERE database = '{db}' AND table = '{name}' AND NOT is_done"))
        if pending:
            raise SystemExit(f"{table}: {pending} mutation(s) not finished on the dataset's service; the definition is copied when the table is final")
        d = definition_of(main, table)
        d["mutations_not_finished_on_the_source"] = pending
        d["rows_in_the_source_table"] = int(main.scalar(f"SELECT sum(rows) FROM system.parts WHERE database = '{db}' AND table = '{name}' AND active"))
        held = ingest.scalar(f"SELECT sum(rows) FROM clusterAllReplicas('default', system.parts) WHERE database = '{db}' AND table = '{name}' AND active")
        if held not in ("", "0", "\\N"):
            raise SystemExit(f"{table} on the ingestion service holds rows ({held}); it is not a definition and is left alone")
        ingest.query(f"DROP TABLE IF EXISTS {table} SYNC")
        order = d["sorting_key"] if "," not in d["sorting_key"] else f"({d['sorting_key']})"
        ingest.query(f"CREATE TABLE {table}\n{d['columns_and_indexes']}\nENGINE = MergeTree\nORDER BY {order}")
        for _ in range(60):      # every replica has to know the table before a case asks one of them for it
            known = int(ingest.scalar(f"SELECT count() FROM clusterAllReplicas('default', system.tables) WHERE database = '{db}' AND name = '{name}'"))
            if known == replicas:
                break
            time.sleep(2)
        else:
            raise SystemExit(f"{table}: only {known} of {replicas} replicas of the ingestion service know the table")
        got = definition_of(ingest, table)
        d["identical_on_the_ingestion_service"] = got == {k: d[k] for k in got}
        # the statement of the SQL file, run under another name on the ingestion service
        sql_file, statement = CREATE_STATEMENTS[table]
        text = dict(parse(os.path.join(ROOT, "sql", sql_file)))[statement]
        scratch = f"{DB}.definition_from_{name}_sql"
        ingest.query(f"CREATE DATABASE IF NOT EXISTS {DB}")
        ingest.query(f"DROP TABLE IF EXISTS {scratch} SYNC")
        ingest.query(text.replace(table, scratch, 1))
        for _ in range(30):
            if int(ingest.scalar(f"SELECT count() FROM clusterAllReplicas('default', system.tables) WHERE database = '{DB}' AND name = '{scratch.split('.')[1]}'")) == replicas:
                break
            time.sleep(2)
        from_file = definition_of(ingest, scratch)
        ingest.query(f"DROP TABLE IF EXISTS {scratch} SYNC")
        d["statement_in_the_sql_files"] = f"sql/{sql_file}, {statement}"
        d["statement_in_the_sql_files_gives_the_same_definition"] = from_file == {k: d[k] for k in from_file}
        if not d["statement_in_the_sql_files_gives_the_same_definition"]:
            a, b = ([l.strip().rstrip(",") for l in x["columns_and_indexes"].split("\n")] for x in (d, from_file))
            d["differences_from_that_statement"] = {"only_in_the_benchmark_table": [l for l in a if l not in b],
                                                    "only_in_the_statement": [l for l in b if l not in a],
                                                    "sorting_key_of_the_statement": from_file["sorting_key"]}
        out["tables"][table] = d
        log(f"{table}: definition copied ({d['rows_in_the_source_table']:,} rows in the source table); "
            f"{'identical' if d['identical_on_the_ingestion_service'] else 'DIFFERENT'} as the ingestion service reports it; "
            f"sql/{sql_file} gives {'the same definition' if d['statement_in_the_sql_files_gives_the_same_definition'] else 'A DIFFERENT DEFINITION'}")
    with open(DEFINITIONS, "w") as fh:
        json.dump(out, fh, indent=1)
    if not all(d["identical_on_the_ingestion_service"] for d in out["tables"].values()):
        raise SystemExit("the ingestion service reports another definition than the one it was given")
    for table, d in out["tables"].items():
        if not d["statement_in_the_sql_files_gives_the_same_definition"]:
            log(f"{table} differs from its CREATE statement in {d['statement_in_the_sql_files']} (later statements changed the table); "
                f"the definition of the benchmark table was copied: {json.dumps(d['differences_from_that_statement'])}")


def check_definitions(client):
    """On a service of its own: the two definition tables must be there, empty, and as recorded."""
    with open(DEFINITIONS) as fh:
        want = json.load(fh)["tables"]
    for table in BENCH_TABLES:
        db, name = table.split(".")
        got = definition_of(client, table)
        if got != {k: want[table][k] for k in got}:
            raise SystemExit(f"{table}: the definition on this service is not the one in ingest/table_definitions.json; run `ingest_test.py definitions`")
        held = client.scalar(f"SELECT sum(rows) FROM system.parts WHERE database = '{db}' AND table = '{name}' AND active")
        if held not in ("", "0", "\\N"):
            raise SystemExit(f"{table} holds rows on this service; expected an empty definition")
    return want


def cmd_run(args):
    base = Client("BENCH")
    probe = cluster_probe(base)["replicas"]
    replica = sorted(r["replica"] for r in probe if r["version"].startswith(MEASURE_VERSION_PREFIX))[0]
    client = base.pin(replica)
    client.query(f"CREATE DATABASE IF NOT EXISTS {DB}")
    known = {}
    if THREAD_SETTINGS:
        # the server must know every setting that is sent; what it would use by default belongs in the record
        names = ", ".join(f"'{n}'" for n in THREAD_SETTINGS)
        known = {r["name"]: {"value_on_the_service": r["value"], "default": r["default"], "sent": THREAD_SETTINGS[r["name"]]}
                 for r in client.rows(f"SELECT name, value, `default` FROM system.settings WHERE name IN ({names})")}
        missing = sorted(set(THREAD_SETTINGS) - set(known))
        if missing:
            raise SystemExit(f"this server does not know the setting(s) {missing}")
    if PREPARE:
        REPLICAS.update({r["replica"]: base.pin(r["replica"]) for r in probe})
    if SEPARATE:
        if args.input != MAIN_INPUT:
            raise SystemExit("on a service of its own the measurement reads the files only")
        definitions = check_definitions(client)
    # the benchmark tables must be complete before anything is measured against their definitions
    for table in () if SEPARATE else ("bench.logs_structured", "bench.logs_unstructured"):
        db, name = table.split(".")
        got = int(client.scalar(f"SELECT sum(rows) FROM system.parts WHERE database = '{db}' AND table = '{name}' AND active"))
        if got != EXPECTED_ROWS:
            raise SystemExit(f"{table}: {got} rows, expected {EXPECTED_ROWS}")
    if args.input == "tables":
        for src in ("bench.lines_base", "bench.logs_base"):
            got = int(client.scalar(f"SELECT count() FROM {src}"))
            if got != EXPECTED_ROWS:
                raise SystemExit(f"{src}: {got} rows, expected {EXPECTED_ROWS}")
    session = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "replicas": probe, "insert_replica": replica,
               "input": args.input, "sources": sources(args.input), "cases": args.cases, "reps": args.reps,
               "first_rep": args.first_rep, "insert_settings": INSERT_SETTINGS}
    if PRIVATE:
        session.update({"file_set": FILESET, "expected": expected(), "files_access": "private bucket, through the named collection " + COLLECTION})
    if SEPARATE:
        session.update({"service": "ingestion service (a second service of the dataset's configuration)",
                        "table_definitions_taken_at": json.load(open(DEFINITIONS))["taken_at"],
                        "source_tables_rows": {t: d["rows_in_the_source_table"] for t, d in definitions.items()}})
    if THREAD_SETTINGS or PREPARE or THREAD_CHECK:
        session.update({"thread_settings": known, "read_settings": READ_SETTINGS,
                        "page_cache_emptied_before_each_statement": PREPARE, "thread_check": THREAD_CHECK})
    append("sessions.jsonl", session)
    cases = args.cases.split(",")
    for rep in range(args.first_rep, args.first_rep + args.reps):
        for case in cases:
            run_case(client, replica, case, rep, args.input)


LABELS = {
    "unstructured":         ("Unstructured", "Timestamp and Line into the unstructured table, text index on Line", 2, "Unstructured"),
    "structured":           ("Structured", "14 typed columns into the structured table: sort by (service, severity, time), codecs, text index on Body", 1, "Structured"),
    "structured_parse":     ("Structured, parsed from lines in ClickHouse", "reads (Timestamp, Line) and extracts every field with one regular expression during the insert", 1, "Parsed at insert"),
    "unstructured_noindex": ("Unstructured, no text index", "as Unstructured, on a table created without the text index", 2, "Unstr., no index"),
    "structured_noindex":   ("Structured, no indexes", "as Structured, on a table created without the text and minmax indexes", 1, "Struct., no index"),
}
# A dataset whose tables differ in what the notes say (another set of indexes) gives its own wording: ingest.labels,
# case name to {"label", "note", "short"}.
for _case, _over in (ING.get("labels") or {}).items():
    _l = list(LABELS[_case])
    for _k, _pos in (("label", 0), ("note", 1), ("short", 3)):
        if _k in _over:
            _l[_pos] = _over[_k]
    LABELS[_case] = tuple(_l)


INPUT_LABELS = {
    "native": ("Native files, zstd", "the published Native files compressed with zstd, downloaded by the inserting replica from the public bucket"),
    "tables": ("Tables in the service", "two tables inside the service that hold the records in arrival order: the input of version 1"),
    "parquet": ("Parquet files, zstd", "Parquet files with the same rows in the same order and slices, downloaded from the same bucket"),
}
MEAN_KEYS = ("rows", "duration_ms", "cpu_ms", "read_only_cpu_ms", "read_only_duration_ms", "peak_memory_bytes", "sort_ms", "index_ms", "avg_cores",
             "peak_replica_memory_bytes", "merge_cpu_ms", "merge_peak_memory_bytes", "parts_written", "final_bytes_on_disk", "downloaded_bytes")


def threads_summary(r):
    """What the record of a case says about the threads its statements got (a dataset that checks them)."""
    if "threads" not in r:
        return {}
    t = r["threads"]
    out = {"threads_read_only": t["read_only"]["threads_got"], "threads_insert": t["insert"]["threads_got"],
           "source_streams": t["insert"]["pipeline"]["source_streams"], "insert_sinks": t["insert"]["pipeline"]["sinks"],
           "parts_at_a_time": t["insert"]["parts_at_a_time"]["mean"]}
    if r.get("state"):
        last = r["state"][-1]["replicas"]
        out["memory_tracked_before_the_insert_bytes"] = {n: s["memory_tracked_bytes"] for n, s in last.items()}
        out["page_cache_before_the_insert_bytes"] = {n: s["page_cache_bytes"] for n, s in last.items()}
    return out


def cmd_summary(args):
    """Print a table and write raw/ingest/summary.json (read by scripts/build_report.py). `cases` are the runs
    with the main input (the Native files); `controls` are the runs of the same cases with the other inputs."""
    rows = [json.loads(l) for l in open(os.path.join(OUT, "ingest.jsonl"))]
    series = {(r.get("input", MAIN_INPUT), r["case"], r["rep"]): r for r in (json.loads(l) for l in open(os.path.join(OUT, "series.jsonl")))}
    sessions = [json.loads(l) for l in open(os.path.join(OUT, "sessions.jsonl"))]
    by_case = {}
    for r in rows:
        kind = r.get("input", MAIN_INPUT)
        ins, pe, ro = r["insert"], r["insert"]["profile_events"], r["read_only"]["profile_events"]
        merges = [m for m in r["part_log"] if m["event_type"] == "MergeParts"]
        newparts = [m for m in r["part_log"] if m["event_type"] == "NewPart"]
        sr = series.get((kind, r["case"], r["rep"]))
        cores, mem = None, None
        if sr:
            win = [x for x in sr["series"] if x["replica"] == sr["insert_replica"] and sr["t_insert_start"] <= int(x["t"]) <= sr["t_insert_end"]]
            if win:
                cores = sum(float(x["cpu_cores"]) for x in win) / len(win)
                mem = max(int(x["memory_tracked_bytes"]) for x in win)
        by_case.setdefault((kind, r["case"]), []).append({
            "rep": r["rep"], "rows": r["rows"], "duration_ms": int(ins["query_duration_ms"]),
            "cpu_ms": int(pe.get("OSCPUVirtualTimeMicroseconds", 0)) / 1000,
            "read_only_cpu_ms": int(ro.get("OSCPUVirtualTimeMicroseconds", 0)) / 1000,
            "read_only_duration_ms": int(r["read_only"]["query_duration_ms"]),
            "peak_memory_bytes": int(ins["memory_usage"]),
            "sort_ms": int(pe.get("MergeTreeDataWriterSortingBlocksMicroseconds", 0)) / 1000,
            "index_ms": int(pe.get("MergeTreeDataWriterSkipIndicesCalculationMicroseconds", 0)) / 1000,
            "avg_cores": cores, "peak_replica_memory_bytes": mem,
            "merge_cpu_ms": sum(int(m["cpu_us"]) for m in merges) / 1000,
            "merge_peak_memory_bytes": max([int(m["peak_memory_usage"]) for m in merges] or [0]),
            "merge_events": sum(int(m["events"]) for m in merges),
            "parts_written": sum(int(m["events"]) for m in newparts),
            # bytes the insert fetched over HTTP: the size of the files it read (0 when the input is a table).
            # Files of a private bucket are read with gcs(), which counts them as object storage reads.
            "downloaded_bytes": int(pe.get("ReadBufferFromS3Bytes" if PRIVATE else "ReadWriteBufferFromHTTPBytes", 0)),
            "parts_written_by": sorted({m["replica"] for m in newparts}),
            "final_bytes_on_disk": r["final_bytes_on_disk"], "replica": r["replica"],
            "insert_started_utc": r["insert_window_utc"][0], **threads_summary(r)})
    mean = lambda xs: (sum(xs) / len(xs)) if xs and all(x is not None for x in xs) else None

    def case_block(kind, case, reps):
        label, note, series_no, short = LABELS[case]
        c = {"case": case, "input": kind, "label": label, "short": short, "series": series_no, "runs": len(reps), "reps": reps,
             "note": note + (f". Mean of {len(reps)} runs (elapsed " + " and ".join(f"{x['duration_ms'] / 1000:.1f} s" for x in reps) + ")" if len(reps) > 1 else ". One run")}
        for k in MEAN_KEYS:
            c[k] = mean([x[k] for x in reps])
        c["peak_memory_bytes"] = max(x["peak_memory_bytes"] for x in reps)
        return c

    print(f"{'input':<9}{'case':<22}{'runs':>5}{'input s':>9}{'insert s':>10}{'cpu s':>8}{'read cpu s':>12}{'peak GiB':>10}{'sort s':>8}{'index s':>9}{'cores':>7}{'merge cpu s':>13}{'merge peak GiB':>16}")
    blocks = {}
    for kind in INPUTS:
        for case in LABELS:
            reps = by_case.get((kind, case))
            if not reps:
                continue
            c = case_block(kind, case, sorted(reps, key=lambda x: x["rep"]))
            blocks.setdefault(kind, []).append(c)
            print(f"{kind:<9}{case:<22}{len(reps):>5}{c['read_only_duration_ms'] / 1000:>9.1f}{c['duration_ms'] / 1000:>10.1f}{c['cpu_ms'] / 1000:>8.0f}{c['read_only_cpu_ms'] / 1000:>12.0f}{c['peak_memory_bytes'] / 2**30:>10.2f}"
                  f"{c['sort_ms'] / 1000:>8.0f}{c['index_ms'] / 1000:>9.0f}{(c['avg_cores'] or 0):>7.2f}{c['merge_cpu_ms'] / 1000:>13.0f}{c['merge_peak_memory_bytes'] / 2**30:>16.2f}")
    cases = blocks.get(MAIN_INPUT, [])
    last = sessions[-1]
    rep0 = next(r for r in last["replicas"] if r["replica"] == last["insert_replica"])
    m = manifest()
    files = {"native": {v: {"files": len(m["files"][v]), "bytes": m["total_bytes"][v]} for v in ("structured", "unstructured")}}
    control_listing = os.path.join(ROOT, "raw", "publish", "parquet_control", "objects.json")
    if os.path.exists(control_listing):
        files["parquet"] = {}
        for o in json.load(open(control_listing)):
            v = files["parquet"].setdefault(o["name"].split("/")[2], {"files": 0, "bytes": 0})
            v["files"] += 1
            v["bytes"] += int(o["size"])
    out = {"input": MAIN_INPUT, "input_label": INPUT_LABELS[MAIN_INPUT][0], "input_note": ING.get("input_note", INPUT_LABELS[MAIN_INPUT][1]),
           "cases": cases, "chart_cases": [c for c in ("unstructured", "structured", "structured_parse") if (MAIN_INPUT, c) in by_case],
           "controls": [{"input": kind, "label": INPUT_LABELS[kind][0], "note": INPUT_LABELS[kind][1], "cases": blocks[kind]}
                        for kind in INPUTS if kind != MAIN_INPUT and kind in blocks],
           "files": files,
           "insert_settings": INSERT_SETTINGS, "insert_replica": last["insert_replica"],
           "replicas": [{"replica": r["replica"], "version": r["version"]} for r in last["replicas"]],
           "sessions": [{"started": s["started"], "input": s.get("input", MAIN_INPUT), "cases": s["cases"]} for s in sessions],
           "replica_mem_gib": int(rep0["cgroup_mem_bytes"]) // 2**30, "replica_cpu": rep0.get("cgroup_cpu"), "rows": expected()["rows"]}
    if PRIVATE:
        out.update({"file_set": FILESET, "files_access": "private", "separate_service": SEPARATE})
    if THREAD_SETTINGS or PREPARE or THREAD_CHECK:
        out["protocol"] = {"thread_settings": THREAD_SETTINGS, "read_settings": READ_SETTINGS,
                           "page_cache_emptied_before_each_statement": PREPARE, "thread_check": THREAD_CHECK}
    with open(os.path.join(OUT, "summary.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    print("wrote", os.path.join(OUT, "summary.json"))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--input", choices=INPUTS, default=MAIN_INPUT)
    r.add_argument("--cases", default="unstructured,structured,structured_parse,unstructured_noindex,structured_noindex")
    r.add_argument("--reps", type=int, default=2)
    r.add_argument("--first-rep", type=int, default=1, help="number of the first repetition (to add a later one)")
    s = sub.add_parser("summary")
    sub.add_parser("definitions")
    for p in (r, s):
        p.add_argument("--set", default="native", help="the set of files to read (a dataset with several sets; see dataset.json)")
    args = ap.parse_args()
    if getattr(args, "set", "native") != "native":
        global OUT, FILESET
        if args.set not in (ING.get("sets") or {}):
            raise SystemExit(f"this dataset has no set of files called {args.set}")
        FILESET, OUT = args.set, os.path.join(ROOT, "raw", "ingest_" + args.set)
    {"run": cmd_run, "summary": cmd_summary, "definitions": cmd_definitions}[args.cmd](args)


if __name__ == "__main__":
    main()
