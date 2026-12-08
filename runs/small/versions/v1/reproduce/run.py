#!/usr/bin/env python3
"""Reproduce the structured vs unstructured log benchmark on any ClickHouse server you have credentials for.

Python 3.9+, standard library only. Nothing here talks to the ClickHouse Cloud API: the server is used as it is.

    export CLICKHOUSE_PASSWORD='...'
    python3 reproduce/run.py --host my-server.example.com --secure all

Steps (run `all`, or any of them in this order):
    create     create the database and the two empty tables (reproduce/sql/*.sql)
    load       insert both datasets from the public Parquet files, merge each table to one part
    verify     row counts and content fingerprints must equal the published values (reproduce/manifest.json)
    validate   each of the ten query pairs must return the same result from both tables
    bench      for every query and representation: optionally drop the server's caches, run the query N times,
               store the server-side statistics of every run
    storage    compressed and uncompressed size of every column and index
    report     write index.html for this run (the same page as the published report, minus the Cloud-only sections)

What differs from the published run, by necessity:
  - No restart. The published "cold" number is the first run after a full stop and start of the service. Here the
    script issues SYSTEM DROP ... CACHE statements before each group (--cold drop-caches, the default) and calls the
    first run after that "cold". The operating system's page cache is not cleared by this. Use --cold none to skip it.
  - No resource sweep: the server's size is whatever you run it on.
  - One server executes every query. If --host is a load balancer in front of several replicas, the statistics of
    a run may live on a different replica than the one asked; such runs are kept with their client-side time only.

Results go to reproduce/results/<name>/ (raw files in the same layout as the published run's raw/ directory).
"""
import argparse
import base64
import hashlib
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from bench_settings import QUERY_SETTINGS  # noqa: E402  (the settings of the published run)

DROP_CACHES = ["SYSTEM DROP FILESYSTEM CACHE", "SYSTEM DROP MARK CACHE", "SYSTEM DROP INDEX MARK CACHE",
               "SYSTEM DROP PRIMARY INDEX CACHE", "SYSTEM DROP TEXT INDEX CACHES", "SYSTEM DROP QUERY CONDITION CACHE",
               "SYSTEM DROP UNCOMPRESSED CACHE"]
TABLES = {"structured": "logs_structured", "unstructured": "logs_unstructured"}

QUERY_LOG_SQL = """
SELECT query_id, toString(type) AS type, hostName() AS host,
       toString(query_start_time_microseconds) AS started_at, query_duration_ms,
       read_rows, read_bytes, result_rows, result_bytes, memory_usage, peak_threads_usage,
       exception_code, substring(exception, 1, 500) AS exception,
       ProfileEvents AS profile_events, Settings AS settings_changed
FROM system.query_log
WHERE event_date >= today() - 1 AND query_id IN ({ids})
  AND type IN ('QueryFinish', 'ExceptionWhileProcessing', 'ExceptionBeforeStart')
"""


class QueryError(Exception):
    pass


class Client:
    def __init__(self, args):
        scheme = "https" if args.secure else "http"
        port = args.port or (8443 if args.secure else 8123)
        self.url = f"{scheme}://{args.host}:{port}/"
        password = os.environ.get("CLICKHOUSE_PASSWORD", "")
        self.auth = "Basic " + base64.b64encode(f"{args.user}:{password}".encode()).decode()
        self.ctx = ssl.create_default_context() if args.secure else None
        if args.secure and args.insecure_skip_verify:
            self.ctx.check_hostname, self.ctx.verify_mode = False, ssl.CERT_NONE
        self.known = None

    def query(self, sql, settings=None, query_id=None, timeout=7200):
        params = dict(settings or {})
        if self.known is not None:                      # only send settings this server version knows
            params = {k: v for k, v in params.items() if k in self.known}
        params["wait_end_of_query"] = 1
        if query_id:
            params["query_id"] = query_id
        req = urllib.request.Request(self.url + "?" + urllib.parse.urlencode(params), data=sql.encode(), method="POST")
        req.add_header("Authorization", self.auth)
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=self.ctx) as resp:
                body = resp.read()
        except urllib.error.HTTPError as err:
            raise QueryError(err.read().decode(errors="replace").strip()[:2000]) from None
        except Exception as exc:
            raise QueryError(f"{type(exc).__name__}: {exc}") from None
        return {"text": body.decode(errors="replace"), "elapsed_s": time.perf_counter() - started}

    def rows(self, sql, **kw):
        return json.loads(self.query(sql.rstrip().rstrip(";") + " FORMAT JSON", **kw)["text"])["data"]

    def scalar(self, sql, **kw):
        return self.query(sql.rstrip().rstrip(";") + " FORMAT TSVRaw", **kw)["text"].rstrip("\n")

    def learn_settings(self, names):
        got = {r["name"] for r in self.rows("SELECT name FROM system.settings WHERE name IN (" + ", ".join(f"'{n}'" for n in names) + ")")}
        self.known = got | {"wait_end_of_query", "query_id"}
        return sorted(set(names) - got)


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def statements(path, db):
    """Named statements of a .sql file ('-- name: <id>' headers); 'bench.' becomes the chosen database."""
    out, name, buf = [], None, []
    for line in open(path):
        if line.startswith("-- name:"):
            if name:
                out.append((name, "".join(buf).strip().rstrip(";")))
            name, buf = line.split(":", 1)[1].strip(), []
        elif name is not None:
            buf.append(line)
    if name:
        out.append((name, "".join(buf).strip().rstrip(";")))
    return [(n, s.replace("bench.", db + ".")) for n, s in out if s]


def manifest():
    with open(os.path.join(HERE, "manifest.json")) as fh:
        return json.load(fh)


def catalog(db):
    with open(os.path.join(ROOT, "queries", "catalog.json")) as fh:
        cat = json.load(fh)
    for q in cat["queries"]:
        q["sql_text"] = {rep: open(os.path.join(ROOT, rel)).read().strip().rstrip(";").replace("bench.", db + ".") for rep, rel in q["sql"].items()}
    return cat


# ---------------------------------------------------------------------------------------------------------
def step_create(c, args, out):
    c.query(f"CREATE DATABASE IF NOT EXISTS {args.database}")
    for name, sql in statements(os.path.join(HERE, "sql", "create_tables.sql"), args.database):
        c.query(sql, settings={"enable_full_text_index": 1, "allow_experimental_full_text_index": 1})
        log(f"create: {name}")


def wait_one_part(c, db, table, timeout=7200):
    started = time.time()
    last_optimize = 0
    while time.time() - started < timeout:
        parts = int(c.scalar(f"SELECT count() FROM system.parts WHERE database = '{db}' AND table = '{table}' AND active"))
        merges = int(c.scalar(f"SELECT count() FROM system.merges WHERE database = '{db}' AND table = '{table}'"))
        if parts == 1 and merges == 0:
            return time.time() - started
        if merges == 0 and time.time() - last_optimize > 30:
            try:
                c.query(f"OPTIMIZE TABLE {db}.{table} FINAL", timeout=7200)
            except QueryError:
                pass
            last_optimize = time.time()
        time.sleep(5)
    raise TimeoutError(f"{db}.{table} did not reach one part in {timeout}s")


def step_load(c, args, out):
    m = manifest()
    for rep, table in TABLES.items():
        have = int(c.scalar(f"SELECT count() FROM {args.database}.{table}"))
        if have == m["rows"]:
            log(f"load: {table} already holds {have:,} rows, skipping")
            continue
        if have:
            raise SystemExit(f"{args.database}.{table} holds {have:,} rows; expected 0 or {m['rows']:,}. Drop it and run create again.")
        files = m["files"][rep]
        t0 = time.time()
        for i, f in enumerate(files, 1):
            url = m["base_url"].rstrip("/") + "/" + f["path"]
            c.query(f"INSERT INTO {args.database}.{table} SELECT * FROM url('{url}', 'Parquet')",
                    settings={"max_insert_threads": args.insert_threads, "parallel_distributed_insert_select": 0,
                              "enable_parallel_replicas": 0, "input_format_parquet_allow_missing_columns": 0})
            log(f"load: {table} file {i}/{len(files)} ({f['rows']:,} rows) done, {time.time() - t0:.0f}s elapsed")
        secs = wait_one_part(c, args.database, table)
        log(f"load: {table} merged to one part after a further {secs:.0f}s")


def step_verify(c, args, out):
    m = manifest()
    ok = True
    for name, sql in statements(os.path.join(HERE, "sql", "verify.sql"), args.database):
        got = c.rows(sql, settings={"enable_parallel_replicas": 0, "max_parallel_replicas": 1})[0]
        want = m["fingerprints"]
        bad = {k: (got.get(k), str(want[k])) for k in want if str(got.get(k)) != str(want[k])}
        log(f"verify: {name}: " + ("OK " + json.dumps(got) if not bad else f"MISMATCH {bad}"))
        ok = ok and not bad
    if not ok:
        raise SystemExit("verification failed: the tables do not hold the published data")


def result_hash(text):
    data = json.loads(text).get("data")
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest(), len(data or [])


def step_validate(c, args, out):
    cat = catalog(args.database)
    bad = []
    for q in cat["queries"]:
        h = {}
        for rep in TABLES:
            h[rep] = result_hash(c.query(q["sql_text"][rep] + "\nFORMAT JSONCompact", settings=QUERY_SETTINGS)["text"])
        same = h["structured"][0] == h["unstructured"][0]
        log(f"validate: {q['id']} {'EQUIVALENT' if same else 'DIFFERENT'} rows={h['structured'][1]}")
        if not same:
            bad.append(q["id"])
    with open(os.path.join(out, "raw", "validation", "full.json"), "w") as fh:
        json.dump({"run_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "settings": QUERY_SETTINGS,
                   "queries": {q["id"]: {"equivalent": q["id"] not in bad} for q in cat["queries"]}}, fh, indent=1)
    if bad:
        raise SystemExit(f"query pairs returned different results: {bad}")


def fetch_query_log(c, ids):
    found = {}
    for _ in range(6):
        try:
            c.query("SYSTEM FLUSH LOGS")
            found = {r["query_id"]: r for r in c.rows(QUERY_LOG_SQL.format(ids=", ".join("'" + i + "'" for i in ids)))}
        except QueryError:
            pass
        if all(i in found for i in ids):
            break
        time.sleep(2)
    return found


def preflight_query_log(c):
    """The benchmark's numbers are the server's own: time, rows and bytes read, memory and CPU of every execution
    come from system.query_log. Stop before doing any work if this server does not keep one."""
    qid = f"repro-preflight-{int(time.time())}"
    err = ""
    try:
        c.query("SELECT 1 FORMAT Null", query_id=qid)
    except QueryError as exc:
        raise SystemExit(f"cannot run a query on this server: {exc}")
    for _ in range(6):
        try:
            c.query("SYSTEM FLUSH LOGS")
            if int(c.scalar(f"SELECT count() FROM system.query_log WHERE query_id = '{qid}' AND type = 'QueryFinish'")):
                return
        except QueryError as exc:
            err = str(exc)[:300]
        time.sleep(1)
    raise SystemExit("this server does not record queries in system.query_log, or this user may not read it or run SYSTEM FLUSH LOGS.\n"
                     "The benchmark takes every number from that table. The query log is on in ClickHouse's default configuration;\n"
                     "a server started without a configuration file has none. Enable <query_log> in the server configuration and run again.\n"
                     + (f"Server said: {err}" if err else ""))


def step_bench(c, args, out):
    cat = catalog(args.database)
    m = manifest()
    for rep, table in TABLES.items():
        have = int(c.scalar(f"SELECT sum(rows) FROM system.parts WHERE database = '{args.database}' AND table = '{table}' AND active"))
        if have != m["rows"]:
            raise SystemExit(f"row count check failed before query testing: {table} has {have:,} rows, expected {m['rows']:,}")
    log(f"bench: row counts verified ({m['rows']:,} in both tables)")
    server = c.rows("SELECT version() AS version, hostName() AS host, "
                    "(SELECT value FROM system.asynchronous_metrics WHERE metric = 'OSMemoryTotal') AS os_memory_total, "
                    "(SELECT value FROM system.asynchronous_metrics WHERE metric = 'CGroupMemoryTotal') AS cgroup_memory_total, "
                    "(SELECT value FROM system.asynchronous_metrics WHERE metric = 'CGroupMaxCPU') AS cgroup_cpu, "
                    "(SELECT value FROM system.asynchronous_metrics WHERE metric = 'OSProcessorCount') AS os_cores, "
                    "(SELECT value FROM system.settings WHERE name = 'max_threads') AS max_threads, "
                    "getSetting('max_threads') AS max_threads_effective, "
                    "(SELECT toFloat64OrZero(value) FROM system.server_settings WHERE name = 'max_server_memory_usage') AS max_server_memory_usage, "
                    "(SELECT toFloat64OrZero(value) FROM system.server_settings WHERE name = 'max_server_memory_usage_to_ram_ratio') AS memory_to_ram_ratio")[0]
    # Memory and cores of the server: the container limit if there is one, else the machine's. Where the operating
    # system metrics are not available (macOS), derive memory from the server's own limit and cores from max_threads.
    mem = float(server.get("cgroup_memory_total") or 0) or float(server.get("os_memory_total") or 0)
    if not mem and float(server.get("max_server_memory_usage") or 0) and float(server.get("memory_to_ram_ratio") or 0):
        mem = float(server["max_server_memory_usage"]) / float(server["memory_to_ram_ratio"])
    size = int(round(mem / 2**30)) or 1
    cpu = float(server.get("cgroup_cpu") or 0) or float(server.get("os_cores") or 0) or float(server.get("max_threads_effective") or 0)
    results = os.path.join(out, "raw", "results")
    meta = {"tag": "repro", "size_gib": size, "restart": False, "cold_method": args.cold}
    with open(os.path.join(results, "sessions.jsonl"), "a") as fh:
        fh.write(json.dumps({**meta, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "reps": list(TABLES),
                             "queries": [q["id"] for q in cat["queries"]], "runs_per_group": args.runs, "query_settings": QUERY_SETTINGS,
                             "measured_replicas": [server["host"]], "server": server,
                             "replicas": [{"replica": server["host"], "version": server["version"], "cgroup_mem_bytes": mem, "cgroup_cpu": cpu}]}) + "\n")
    drop_ok = args.cold == "drop-caches"
    for q in cat["queries"]:
        n = int(q["id"][1:])
        order = list(TABLES) if n % 2 == 1 else list(reversed(list(TABLES)))   # same alternation as the published run
        for rep in order:
            dropped = []
            if drop_ok:
                for stmt in DROP_CACHES:
                    try:
                        c.query(stmt)
                        dropped.append(stmt)
                    except QueryError:
                        pass
                time.sleep(1)
            stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
            runs, ids = [], []
            for i in range(1, args.runs + 1):
                qid = f"repro-{q['id']}-{rep}-{stamp}-r{i}"
                rec = {"query_id": qid, "run": i, "role": "primary", "pinned_replica": server["host"], "nth_on_replica": i}
                try:
                    res = c.query(q["sql_text"][rep] + "\nFORMAT JSONCompact", settings=QUERY_SETTINGS, query_id=qid, timeout=2100)
                    sha, nrows = result_hash(res["text"])
                    rec.update(status="ok", client_elapsed_s=round(res["elapsed_s"], 4), result_rows_client=nrows, result_sha256=sha)
                except QueryError as exc:
                    text = str(exc)
                    rec.update(status="timeout" if "TIMEOUT_EXCEEDED" in text or "timed out" in text.lower() else "error", error=text[:600])
                runs.append(rec)
                ids.append(qid)
            logged = fetch_query_log(c, ids)
            with open(os.path.join(results, "runs.jsonl"), "a") as fh:
                for rec in runs:
                    row = logged.get(rec["query_id"])
                    if row:
                        row["replica"] = row.pop("host")
                        rec["served_by"] = row["replica"]
                        rec["served_by_expected_replica"] = True
                        rec["parallel_replicas_used"] = int((row.get("profile_events") or {}).get("ParallelReplicasUsedCount", 0))
                        if rec["parallel_replicas_used"]:
                            rec["invalid"] = "more than one replica took part"
                    else:
                        rec["query_log_missing"] = True
                    rec["query_log"] = row
                    fh.write(json.dumps({**meta, "query": q["id"], "representation": rep, **rec}) + "\n")
            with open(os.path.join(results, "groups.jsonl"), "a") as fh:
                fh.write(json.dumps({**meta, "query": q["id"], "representation": rep, "query_ids": ids, "caches_dropped": dropped}) + "\n")
            ms = [int(r["query_log"]["query_duration_ms"]) if r.get("query_log") else round(1000 * r.get("client_elapsed_s", 0)) for r in runs if r["status"] == "ok"]
            log(f"bench: {q['id']} {rep:<13} " + (f"first {ms[0]} ms, fastest later {min(ms[1:]) if len(ms) > 1 else 'n/a'} ms" if ms else "no successful run")
                + ("" if not drop_ok else f" (caches dropped: {len(dropped)}/{len(DROP_CACHES)})"))


def step_storage(c, args, out):
    report = {"measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tables": {}}
    db = args.database
    raw = c.rows(f"SELECT count() AS rows, sum(length(Line)) AS line_bytes FROM {db}.logs_unstructured", settings={"enable_parallel_replicas": 0})[0]
    report["raw_log"] = {"rows": int(raw["rows"]), "line_bytes": int(raw["line_bytes"]), "raw_bytes": int(raw["line_bytes"]) + 9 * int(raw["rows"]),
                         "definition": "bytes of every log line, plus one newline and an 8-byte timestamp per row"}
    for rep, table in TABLES.items():
        where = f"database = '{db}' AND table = '{table}' AND active"
        part = c.rows(f"""SELECT count() AS active_parts, sum(rows) AS rows, sum(bytes_on_disk) AS bytes_on_disk,
                   sum(data_compressed_bytes) AS data_compressed_bytes, sum(data_uncompressed_bytes) AS data_uncompressed_bytes,
                   sum(marks_bytes) AS marks_bytes, sum(secondary_indices_compressed_bytes) AS skip_index_compressed_bytes,
                   sum(secondary_indices_uncompressed_bytes) AS skip_index_uncompressed_bytes,
                   sum(secondary_indices_marks_bytes) AS skip_index_marks_bytes FROM system.parts WHERE {where}""")[0]
        cols = c.rows(f"""SELECT pc.column AS column, any(pc.type) AS type, any(c.compression_codec) AS codec,
                   sum(pc.column_data_compressed_bytes) AS compressed_bytes, sum(pc.column_data_uncompressed_bytes) AS uncompressed_bytes,
                   sum(pc.column_marks_bytes) AS marks_bytes
                   FROM system.parts_columns AS pc LEFT JOIN system.columns AS c ON c.database = pc.database AND c.table = pc.table AND c.name = pc.column
                   WHERE pc.database = '{db}' AND pc.table = '{table}' AND pc.active GROUP BY column ORDER BY compressed_bytes DESC""")
        declared = {r["name"] for r in c.rows(f"SELECT name FROM system.columns WHERE database = '{db}' AND table = '{table}'")}
        for col in cols:
            col["system_column"] = col["column"] not in declared
        idx = c.rows(f"""SELECT name, type_full AS type, expr, granularity, data_compressed_bytes AS compressed_bytes,
                   data_uncompressed_bytes AS uncompressed_bytes, marks_bytes FROM system.data_skipping_indices WHERE database = '{db}' AND table = '{table}'""")
        meta = c.rows(f"SELECT engine, sorting_key, primary_key, partition_key FROM system.tables WHERE database = '{db}' AND name = '{table}'")[0]
        user = [x for x in cols if not x["system_column"]]
        tot = lambda k: sum(int(x[k]) for x in user)
        rows = int(part["rows"])
        d = {"user_columns_compressed_bytes": tot("compressed_bytes"), "user_columns_uncompressed_bytes": tot("uncompressed_bytes"),
             "system_columns_compressed_bytes": sum(int(x["compressed_bytes"]) for x in cols if x["system_column"]),
             "skip_index_bytes_on_disk": int(part["skip_index_compressed_bytes"]) + int(part["skip_index_marks_bytes"])}
        d["user_columns_ratio"] = d["user_columns_uncompressed_bytes"] / max(d["user_columns_compressed_bytes"], 1)
        d["user_columns_compressed_bytes_per_row"] = d["user_columns_compressed_bytes"] / max(rows, 1)
        d["bytes_on_disk_per_row"] = int(part["bytes_on_disk"]) / max(rows, 1)
        d["raw_log_bytes_over_user_columns_compressed"] = report["raw_log"]["raw_bytes"] / max(d["user_columns_compressed_bytes"], 1)
        d["raw_log_bytes_over_bytes_on_disk"] = report["raw_log"]["raw_bytes"] / max(int(part["bytes_on_disk"]), 1)
        report["tables"]["bench." + table] = {"table": f"{db}.{table}", **meta, "create_table": c.scalar(f"SHOW CREATE TABLE {db}.{table}"),
                                              "part": part, "columns": cols, "indexes": idx, "derived": d, "per_replica": []}
        log(f"storage: {table}: columns {d['user_columns_compressed_bytes'] / 2**20:,.0f} MiB, on disk {int(part['bytes_on_disk']) / 2**20:,.0f} MiB")
    with open(os.path.join(out, "raw", "compression", "compression.json"), "w") as fh:
        json.dump(report, fh, indent=1)


def step_report(c, args, out):
    import subprocess
    sessions = [json.loads(l) for l in open(os.path.join(out, "raw", "results", "sessions.jsonl"))]
    size = sessions[-1]["size_gib"]
    cmd = [sys.executable, os.path.join(ROOT, "scripts", "build_report.py"), "--raw", os.path.join(out, "raw"), "--out", os.path.join(out, "index.html"),
           "--baseline-tag", "repro", "--baseline-size", str(size), "--context", "repro"]
    subprocess.run(cmd, check=True)
    log(f"report: open {os.path.join(out, 'index.html')}")


STEPS = {"create": step_create, "load": step_load, "verify": step_verify, "validate": step_validate, "bench": step_bench,
         "storage": step_storage, "report": step_report}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("steps", nargs="+", help="all, or any of: " + ", ".join(STEPS))
    ap.add_argument("--host", required=True)
    ap.add_argument("--port", type=int)
    ap.add_argument("--user", default="default")
    ap.add_argument("--secure", action="store_true", help="HTTPS (default port 8443); otherwise HTTP (8123)")
    ap.add_argument("--insecure-skip-verify", action="store_true", help="do not verify the TLS certificate")
    ap.add_argument("--database", default="bench_repro")
    ap.add_argument("--runs", type=int, default=5, help="executions per query and representation (default 5)")
    ap.add_argument("--cold", choices=["drop-caches", "none"], default="drop-caches")
    ap.add_argument("--insert-threads", type=int, default=4)
    ap.add_argument("--name", default=time.strftime("%Y%m%d-%H%M%S", time.gmtime()), help="results directory name")
    args = ap.parse_args()
    if "CLICKHOUSE_PASSWORD" not in os.environ:
        print("note: CLICKHOUSE_PASSWORD is not set; connecting with an empty password", file=sys.stderr)
    steps = list(STEPS) if args.steps == ["all"] else args.steps
    for s in steps:
        if s not in STEPS:
            raise SystemExit(f"unknown step {s}")
    out = os.path.join(HERE, "results", args.name)
    for sub in ("results", "compression", "validation"):
        os.makedirs(os.path.join(out, "raw", sub), exist_ok=True)
    c = Client(args)
    log(f"server {c.scalar('SELECT version()')} at {args.host}; results in {out}")
    missing = c.learn_settings(list(QUERY_SETTINGS) + ["enable_full_text_index", "allow_experimental_full_text_index", "max_insert_threads",
                                                        "parallel_distributed_insert_select", "input_format_parquet_allow_missing_columns"])
    if missing:
        log(f"settings unknown to this server version and therefore not sent: {missing}")
    if "bench" in steps:
        preflight_query_log(c)
    for s in steps:
        STEPS[s](c, args, out)


if __name__ == "__main__":
    main()
