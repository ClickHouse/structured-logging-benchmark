#!/usr/bin/env python3
"""Reproduce the structured vs unstructured log benchmark on a ClickHouse server of your own: a self-managed
(open source) server or a ClickHouse Cloud service.

Python 3.9+, standard library only. The script needs the address and the credentials of one server and nothing
else. It does not use the ClickHouse Cloud API, does not resize or restart anything, and writes only into the
database you name. It does empty the caches of the whole server before every measurement: use a server that does
nothing else during the run.

    python3 reproduce/run.py --dataset small --host localhost all              # self-managed, HTTP port 8123
    export CLICKHOUSE_PASSWORD='...'                                           # only if the user has a password
    python3 reproduce/run.py --dataset small --host <host> --secure all        # ClickHouse Cloud, HTTPS port 8443

Datasets (each is a folder under runs/ with its own queries, table definitions and file manifest):
    small      68,049,604 rows, 5.1 GiB of files to download, 50 GiB of free storage
    large      999,979,001 rows, 35.4 GiB of files to download, 300 GiB of free storage

Steps (run `all`, or any of them in this order):
    create     create the database and the two empty tables (runs/<dataset>/reproduce/create_tables.sql)
    load       insert both forms of the dataset from the public files (Native, compressed with zstd), then merge
               each table to one part. A load that was interrupted between two files continues with the next file.
    verify     row counts and content fingerprints must equal the published values (runs/<dataset>/reproduce/manifest.json)
    validate   each of the ten query pairs must return the same result from both tables, and that result is
               compared with the published one (runs/<dataset>/raw/validation/full.json)
    bench      for every query and table: empty the server's caches, run the query N times on one connection,
               store the server-side statistics of every run
    storage    compressed and uncompressed size of every column and index
    report     write index.html for this run: the same page as the published report, built from your results

    drop       not part of `all`: remove the two tables again, and the database if nothing else is in it

--files N loads only N consecutive files of each form, beginning with the one that holds the shortest query window.
That is a check that the server accepts the tables, the load and the queries, not the benchmark: with it only
create, load, verify and validate run.

What differs from the published runs, by necessity (the full list is in reproduce/README.md):
  - No restart. The published cold figure is the first run after the service was stopped and started and its caches
    were emptied. Here the script empties the caches with SYSTEM DROP ... CACHE statements before each query and table
    (--cold drop-caches, the default) and calls the first run after that cold. On a server with local disks the
    operating system's page cache is not emptied by this. --cold none skips the statements.
  - No resource sweep: the server is measured at the size it has.

Results go to reproduce/results/<dataset>-<name>/ (raw files in the layout of a dataset's raw/ folder). Without
--name, `all` starts a folder named after the time (UTC) and a single step goes on in the newest folder.
"""
import argparse
import base64
import hashlib
import http.client
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "scripts"))
from bench_settings import QUERY_SETTINGS  # noqa: E402  (the settings of the published runs)

# Sent with a long statement whose answer is waited for (Client.query(progress=True)): the server writes a progress
# header every ten seconds, so the connection never falls silent. These headers can exceed http.client's default
# limit of 100 response headers.
PROGRESS = {"send_progress_in_http_headers": 1, "http_headers_progress_interval_ms": 10000}
http.client._MAXHEADERS = 100000

# The caches the published runs empty before run 1 (scripts/bench.py). Each is tried as SYSTEM DROP ... and, if the
# server rejects that spelling, as SYSTEM CLEAR ...; what the server or the user does not accept is recorded and skipped.
CLEAR_CACHES = ["FILESYSTEM CACHE", "MARK CACHE", "INDEX MARK CACHE", "PRIMARY INDEX CACHE", "UNCOMPRESSED CACHE",
                "INDEX UNCOMPRESSED CACHE", "TEXT INDEX CACHES", "QUERY CONDITION CACHE", "QUERY CACHE", "PAGE CACHE",
                "MMAP CACHE", "COMPILED EXPRESSION CACHE"]
CLEAR_EXTRA = ["SYSTEM UNLOAD PRIMARY KEY"]
TABLES = {"structured": "logs_structured", "unstructured": "logs_unstructured"}
ALL_STEPS = ("create", "load", "verify", "validate", "bench", "storage", "report")
SMOKE_STEPS = ("create", "load", "verify", "validate")

QUERY_LOG_COLUMNS = """query_id, toString(type) AS type, hostName() AS host,
       toString(query_start_time_microseconds) AS started_at, query_duration_ms,
       read_rows, read_bytes, result_rows, result_bytes, memory_usage, peak_threads_usage,
       exception_code, substring(exception, 1, 500) AS exception,
       ProfileEvents AS profile_events, Settings AS settings_changed"""


class QueryError(Exception):
    def __init__(self, message, lost=False):
        super().__init__(message)
        self.lost = lost        # the connection ended before the server answered: the statement may still be running


def log(msg):
    print(f"[{time.strftime('%H:%M:%S', time.gmtime())}] {msg}", flush=True)       # UTC, like the names of the results folders


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def keep_alive(sock):
    """TCP keepalive: an idle connection sends a probe every minute, so that a load balancer or a firewall between
    the script and the server does not drop it while a statement runs, and a connection that is dead is noticed
    within minutes. Best effort: an option the platform does not have is left out."""
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for name, value in (("TCP_KEEPIDLE", 60), ("TCP_KEEPALIVE", 60), ("TCP_KEEPINTVL", 60), ("TCP_KEEPCNT", 5)):
            if hasattr(socket, name):
                sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
    except OSError:
        pass


class Client:
    """One HTTP(S) request per statement. By default every statement opens its own connection. A measurement keeps
    one connection open for all runs of a query on a table (pinned()): a ClickHouse Cloud service keeps a connection
    on one replica, so every run of the group is executed by the same replica."""

    def __init__(self, args):
        self.host, self.secure = args.host, args.secure
        self.port = args.port or (8443 if args.secure else 8123)
        password = os.environ.get("CLICKHOUSE_PASSWORD", "")
        self.auth = "Basic " + base64.b64encode(f"{args.user}:{password}".encode()).decode()
        self.ctx = ssl.create_default_context() if args.secure else None
        if args.secure and args.insecure_skip_verify:
            self.ctx.check_hostname, self.ctx.verify_mode = False, ssl.CERT_NONE
        self.known = None        # settings this server version knows; others are not sent
        self.cluster = None      # set when the server is one of several replicas of a service (ClickHouse Cloud)
        self.replicas = []       # hostName() of every replica; one entry for a single server

    def connect(self, timeout=60):
        if self.secure:
            return http.client.HTTPSConnection(self.host, self.port, context=self.ctx, timeout=timeout)
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout)

    def query(self, sql, settings=None, query_id=None, timeout=3600, conn=None, progress=False):
        params = dict(settings or {})
        if progress:
            # The server sends a progress header every ten seconds while the statement runs. Without it a statement
            # that runs for minutes leaves the connection silent, and a load balancer in front of a managed service
            # drops a silent connection without telling either side.
            params.update(PROGRESS)
        if self.known is not None:
            params = {k: v for k, v in params.items() if k in self.known}
        params["wait_end_of_query"] = 1     # the whole answer is buffered by the server, so an error cannot follow a 200
        if query_id:
            params["query_id"] = query_id
        own = conn is None
        c = self.connect(timeout) if own else conn
        started = time.perf_counter()
        try:
            if c.sock is None:
                c.timeout = timeout
                c.connect()
                keep_alive(c.sock)
            c.sock.settimeout(timeout)
            c.request("POST", "/?" + urllib.parse.urlencode(params), body=sql.encode(), headers={"Authorization": self.auth})
            resp = c.getresponse()
            body, status, headers = resp.read(), resp.status, resp.headers
        except Exception as exc:
            try:
                c.close()
            except Exception:
                pass
            raise QueryError(f"{type(exc).__name__}: {exc}", lost=True) from None
        finally:
            if own:
                try:
                    c.close()
                except Exception:
                    pass
        elapsed = time.perf_counter() - started
        if status != 200 or headers.get("X-ClickHouse-Exception-Code"):
            raise QueryError(body.decode(errors="replace").strip()[:2000])
        return {"text": body.decode(errors="replace"), "elapsed_s": elapsed}

    def rows(self, sql, **kw):
        return json.loads(self.query(sql.rstrip().rstrip(";") + " FORMAT JSON", **kw)["text"])["data"]

    def scalar(self, sql, **kw):
        return self.query(sql.rstrip().rstrip(";") + " FORMAT TSVRaw", **kw)["text"].rstrip("\n")

    def learn_settings(self, names):
        got = {r["name"] for r in self.rows("SELECT name FROM system.settings WHERE name IN (" + ", ".join(f"'{n}'" for n in names) + ")")}
        self.known = got | {"wait_end_of_query", "query_id"}
        return sorted(set(names) - got)

    def learn_topology(self):
        """A ClickHouse Cloud service is several replicas behind one address; its cluster `default` lists them and
        each can be asked through clusterAllReplicas. A single server is its own only replica."""
        me = self.scalar("SELECT hostName()")
        self.replicas = [me]
        try:
            n = int(self.scalar("SELECT count() FROM system.clusters WHERE cluster = 'default'"))
            if n > 1:
                hosts = sorted(r["h"] for r in self.rows("SELECT DISTINCT hostName() AS h FROM clusterAllReplicas('default', system.one)"))
                if len(hosts) > 1:
                    self.cluster, self.replicas = "default", hosts
        except QueryError:
            pass

    def system(self, table):
        """A system table of every replica."""
        return f"clusterAllReplicas('{self.cluster}', system.{table})" if self.cluster else f"system.{table}"

    def flush_logs(self):
        self.query("SYSTEM FLUSH LOGS" + (f" ON CLUSTER '{self.cluster}'" if self.cluster else ""), timeout=300)

    def pinned(self, target=None, attempts=60):
        """An open connection that ends on the replica `target`, and the replica's name. Connections are opened until
        one answers from that replica."""
        seen = set()
        for _ in range(attempts):
            conn = self.connect()
            try:
                host = self.scalar("SELECT hostName()", conn=conn, timeout=30)
            except QueryError as exc:
                host = f"error: {str(exc)[:80]}"
            else:
                if target is None or host == target:
                    return conn, host
                conn.close()
            seen.add(host)
        raise SystemExit(f"could not reach replica {target} in {attempts} connections (reached {sorted(seen)})")

    def long(self, sql, query_id, settings=None, timeout=21600, poll=15):
        """A statement that may run for a long time (an insert of one file). Progress headers keep the connection
        alive. If the connection is lost all the same, the statement goes on in the server: wait until it is no
        longer running and read its outcome from the query log. A statement is never sent twice."""
        started = time.time()
        try:
            self.query(sql, settings=settings, query_id=query_id, timeout=timeout, progress=True)
            return time.time() - started
        except QueryError as exc:
            if not exc.lost:
                raise
            log(f"  connection lost after {time.time() - started:.0f}s ({str(exc)[:80]}); waiting for {query_id} on the server")
        while time.time() - started < timeout:
            time.sleep(poll)
            try:
                if int(self.scalar(f"SELECT count() FROM {self.system('processes')} WHERE query_id = '{query_id}'")):
                    continue
                self.flush_logs()
                rows = self.rows(f"SELECT toString(type) AS type, exception FROM {self.system('query_log')} "
                                 f"WHERE query_id = '{query_id}' AND type != 'QueryStart' AND event_date >= today() - 1")
            except QueryError:
                continue
            if rows:
                if rows[0]["type"] == "QueryFinish":
                    return time.time() - started
                raise QueryError(rows[0]["exception"][:1500])
        raise QueryError(f"no outcome of {query_id} after {timeout}s")


# ---------------------------------------------------------------------------------------------------------
class Dataset:
    def __init__(self, name, manifest=None):
        self.name = name
        self.root = os.path.join(REPO, "runs", name)
        self.manifest_path = os.path.abspath(manifest) if manifest else os.path.join(self.root, "reproduce", "manifest.json")
        if not os.path.exists(self.manifest_path):
            raise SystemExit(f"dataset {name}: the manifest {os.path.relpath(self.manifest_path)} does not exist")

    def manifest(self):
        with open(self.manifest_path) as fh:
            m = json.load(fh)
        if "format" not in m:
            # The manifest of version 1 of the 68-million-row benchmark names no format: its files are Parquet.
            m["format"] = "Parquet" if m["files"]["structured"][0]["path"].endswith(".parquet") else "Native"
        return m

    def sql(self, fname, db):
        """Named statements of a .sql file ('-- name: <id>' headers); 'bench.' becomes the chosen database."""
        out, name, buf = [], None, []
        for line in open(os.path.join(self.root, "reproduce", fname)):
            if line.startswith("-- name:"):
                if name:
                    out.append((name, "".join(buf).strip().rstrip(";")))
                name, buf = line.split(":", 1)[1].strip(), []
            elif name is not None:
                buf.append(line)
        if name:
            out.append((name, "".join(buf).strip().rstrip(";")))
        return [(n, s.replace("bench.", db + ".")) for n, s in out if s]

    def catalog(self, db):
        with open(os.path.join(self.root, "queries", "catalog.json")) as fh:
            cat = json.load(fh)
        for q in cat["queries"]:
            q["sql_text"] = {rep: open(os.path.join(self.root, rel)).read().strip().rstrip(";").replace("bench.", db + ".")
                             for rep, rel in q["sql"].items()}
        return cat


def files_of(m, rep, args):
    """Every file of one form, or with --files N the N consecutive files that begin with the one holding the start
    of the shortest query window: every query window of a dataset contains that moment, so the queries have rows
    to compare."""
    files = m["files"][rep]
    if not args.files:
        return files
    start = next((i for i, f in enumerate(files) if f["from"] <= args.files_from < f["to"]), 0)
    start = max(0, min(start, len(files) - args.files))
    return files[start:start + args.files]


def expected_rows(m, rep, args):
    return sum(f["rows"] for f in files_of(m, rep, args)) if args.files else m["rows"]


# ---------------------------------------------------------------------------------------------------------
def step_create(c, ds, args, out):
    c.query(f"CREATE DATABASE IF NOT EXISTS {args.database}")
    for name, sql in ds.sql("create_tables.sql", args.database):
        c.query(sql, settings={"enable_full_text_index": 1, "allow_experimental_full_text_index": 1})
        log(f"create: {name}")
    engines = {r["name"]: r["engine"] for r in c.rows(f"SELECT name, engine FROM system.tables WHERE database = '{args.database}'")}
    if c.cluster and not all(e.startswith(("Shared", "Replicated")) for e in engines.values()):
        raise SystemExit(f"{args.host} answers for {len(c.replicas)} servers, but the tables were created with the engines {engines}: "
                         "they exist on one of the servers only. Point --host at one server, not at a balancer in front of several. "
                         "(On ClickHouse Cloud the tables become SharedMergeTree and every replica reads the same data.)")


def wait_one_part(c, db, table, timeout):
    """Merge the table to one part, as the published tables are. OPTIMIZE ... FINAL is asked for whenever nothing is
    merging; the request itself is not waited for, the parts are."""
    started, last_optimize, last_log, reason = time.time(), 0, 0, None
    where = f"database = '{db}' AND table = '{table}'"
    while time.time() - started < timeout:
        parts = int(c.scalar(f"SELECT count() FROM system.parts WHERE {where} AND active"))
        merges = c.rows(f"SELECT count() AS n, round(100 * max(progress)) AS pct FROM {c.system('merges')} WHERE {where}")[0]
        if parts == 1 and int(merges["n"]) == 0:
            return time.time() - started
        if int(merges["n"]) == 0 and time.time() - last_optimize > 30:
            try:
                c.query(f"OPTIMIZE TABLE {db}.{table} FINAL", settings={"optimize_throw_if_noop": 1}, timeout=60)
            except QueryError as exc:
                # Lost: the merge is running and the request timed out, the loop goes on. Otherwise the server says
                # why it starts no merge (too little free storage, for example); say it once.
                key = re.sub(r"\d+", "", str(exc))[:120]       # without numbers, so that the same reason is said once
                if not exc.lost and key != reason:
                    reason = key
                    log(f"load: {table}: the server started no merge and says: {str(exc)[:400]}")
            last_optimize = time.time()
        if time.time() - last_log > 300:
            log(f"load: {table}: {parts} parts, {merges['n']} merges running" + (f" (furthest at {merges['pct']}%)" if int(merges["n"]) else "")
                + f", merging for {time.time() - started:.0f}s")
            last_log = time.time()
        time.sleep(10)
    raise SystemExit(f"{db}.{table} did not reach one part in {timeout}s. Run the step load again to go on waiting, or raise --merge-timeout.")


def step_load(c, ds, args, out):
    m = ds.manifest()
    fmt = m.get("format", "Native")
    settings = {"max_insert_threads": args.insert_threads, "parallel_distributed_insert_select": 0, "enable_parallel_replicas": 0}
    if fmt == "Parquet":
        settings["input_format_parquet_allow_missing_columns"] = 0
    for rep, table in TABLES.items():
        files, want = files_of(m, rep, args), expected_rows(m, rep, args)
        have = int(c.scalar(f"SELECT count() FROM {args.database}.{table}"))
        if have:
            # Rows outside the time span of the files to load belong to something else: the other dataset, or other files.
            lo, hi = min(f["from"] for f in files), max(f["to"] for f in files)
            foreign = int(c.scalar(f"SELECT count() FROM {args.database}.{table} WHERE Timestamp < toDateTime64('{lo}', 9, 'UTC') "
                                   f"OR Timestamp >= toDateTime64('{hi}', 9, 'UTC')"))
            if foreign:
                raise SystemExit(f"{args.database}.{table} holds {foreign:,} rows that are not in the files to load: the database holds another "
                                 f"dataset, or a load with another --files. Use another --database for this run, or remove these tables "
                                 f"with the step drop and run again.")
        if have > want:
            raise SystemExit(f"{args.database}.{table} holds {have:,} rows, more than the {want:,} of the files to load. "
                             f"Remove the tables with the step drop and run create and load again.")
        t0, resumed = time.time(), have > 0
        for i, f in enumerate(files, 1):
            if have == want:
                break
            # One file holds one span of Timestamp, so in a table that already holds rows the rows of each file can
            # be counted: a file that is complete is skipped, the load goes on with the first that is missing.
            span = f"Timestamp >= toDateTime64('{f['from']}', 9, 'UTC') AND Timestamp < toDateTime64('{f['to']}', 9, 'UTC')"
            got = int(c.scalar(f"SELECT count() FROM {args.database}.{table} WHERE {span}")) if resumed else 0
            if got == f["rows"]:
                continue
            if got:
                raise SystemExit(f"{args.database}.{table} holds {got:,} of the {f['rows']:,} rows of {f['path']}: an insert of that file was "
                                 f"interrupted. Remove the tables with the step drop and run create and load again.")
            url = m["base_url"].rstrip("/") + "/" + f["path"]
            # The server downloads the file itself. zstd is recognised by the file name; a Native file carries its
            # column names and types, which are converted to the table's on insert where they differ.
            qid = f"repro-load-{table}-{i:02d}-{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}"
            c.long(f"INSERT INTO {args.database}.{table} SELECT * FROM url('{url}', '{fmt}')", qid, settings=settings)
            have += f["rows"]
            log(f"load: {table} file {i}/{len(files)} ({f['rows']:,} rows) done, {time.time() - t0:.0f}s elapsed")
        have = int(c.scalar(f"SELECT count() FROM {args.database}.{table}"))
        if have != want:
            raise SystemExit(f"{args.database}.{table} holds {have:,} rows after the load, expected {want:,}")
        secs = wait_one_part(c, args.database, table, args.merge_timeout)
        log(f"load: {table} holds {have:,} rows in one part" + (f" (merged after a further {secs:.0f}s)" if secs > 15 else ""))


def step_verify(c, ds, args, out):
    m = ds.manifest()
    got = {}
    log("verify: reading every row of both tables; in the unstructured table every line is parsed back into its fields, which takes "
        "the longest (in our tests about a minute or less for 68 million rows, and 5 to 20 minutes for 1 billion)")
    for name, sql in ds.sql("verify.sql", args.database):
        try:
            got[name] = c.rows(sql, settings={"enable_parallel_replicas": 0, "max_parallel_replicas": 1}, timeout=14400, progress=True)[0]
        except QueryError as exc:
            if exc.lost:
                raise SystemExit(f"verify: the connection ended before the server answered {name} ({str(exc)[:160]}). "
                                 "Nothing was changed; run the step verify again.")
            raise
    keys = ("rows", "row_fingerprint_sum", "other_fields_fingerprint_sum")
    if args.files:
        # Part of the dataset: there is no published fingerprint for it. The row count must be that of the files
        # loaded, and the typed columns and the fields parsed back out of every line must give the same sums.
        ok = True
        for name, row in got.items():
            rep = "structured" if "structured_fingerprint" in name else "unstructured"
            want = expected_rows(m, rep, args)
            good = int(row["rows"]) == want
            log(f"verify: {name}: " + (f"OK {want:,} rows" if good else f"MISMATCH {row['rows']} rows, the files loaded hold {want:,}"))
            ok = ok and good
        a, b = list(got.values())
        same = all(str(a[k]) == str(b[k]) for k in keys) and str(b.get("unparsed_lines", "0")) == "0"
        log("verify: both tables hold the same records: " + ("OK " + json.dumps({k: a[k] for k in keys}) if same else f"MISMATCH {a} against {b}"))
        if not (ok and same):
            raise SystemExit("verification failed")
        return
    ok = True
    for name, row in got.items():
        want = m["fingerprints"]
        bad = {k: (row.get(k), str(want[k])) for k in want if str(row.get(k)) != str(want[k])}
        if str(row.get("unparsed_lines", "0")) != "0":
            bad["unparsed_lines"] = (row["unparsed_lines"], "0")
        log(f"verify: {name}: " + ("OK " + json.dumps(row) if not bad else f"MISMATCH {bad}"))
        ok = ok and not bad
    if not ok:
        raise SystemExit("verification failed: the tables do not hold the published data")


def result_hash(text):
    data = json.loads(text).get("data")
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest(), len(data or [])


TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+")


def same_decimals(value):
    """A result with every timestamp written without the zeros at its end. Server versions differ in the number of decimal
    places they return for the same bucket of a sub-second interval: 00:13:30.600 in one, 00:13:30.600000000 in another."""
    if isinstance(value, str) and TIMESTAMP.fullmatch(value):
        return value.rstrip("0").rstrip(".")
    if isinstance(value, list):
        return [same_decimals(v) for v in value]
    if isinstance(value, dict):
        return {k: same_decimals(v) for k, v in value.items()}
    return value


def values_hash(text):
    """The hash of a result's values, whatever the number of decimal places of its timestamps."""
    data = same_decimals(json.loads(text).get("data"))
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def published_results(ds):
    """Hash and row count of every query's result in the published run (the same hash as result_hash)."""
    try:
        with open(os.path.join(ds.root, "raw", "validation", "full.json")) as fh:
            return {q: (v["structured"]["sha256"], v["structured"]["rows"]) for q, v in json.load(fh)["queries"].items()}
    except (OSError, KeyError, ValueError):
        return {}


def published_values_hash(ds, query):
    """The hash of the values of a published result, from its stored rows; None if they are not there."""
    try:
        with open(os.path.join(ds.root, "raw", "validation", "full", f"{query}_structured.json")) as fh:
            return values_hash(fh.read())
    except (OSError, ValueError):
        return None


def step_validate(c, ds, args, out):
    cat = ds.catalog(args.database)
    published = {} if args.files else published_results(ds)     # part of the dataset has no published result
    bad, other, decimals, rows, equal = [], [], [], {}, {}
    for q in cat["queries"]:
        h, text = {}, {}
        for rep in TABLES:
            text[rep] = c.query(q["sql_text"][rep] + "\nFORMAT JSONCompact", settings=QUERY_SETTINGS, timeout=2100, progress=True)["text"]
            h[rep] = result_hash(text[rep])
        same = h["structured"][0] == h["unstructured"][0]
        rows[q["id"]] = h["structured"][1]
        note = ""
        if args.files and same and not h["structured"][1]:
            note = " (no rows: with --files the records this query selects can be in files that were not loaded)"
        elif same and q["id"] in published:
            equal[q["id"]] = h["structured"][0] == published[q["id"]][0]
            if equal[q["id"]]:
                note = ", equal to the published result"
            elif values_hash(text["structured"]) == published_values_hash(ds, q["id"]):
                # The same values in every row; this server returns its timestamps with another number of decimal places.
                equal[q["id"]] = True
                decimals.append(q["id"])
                note = ", equal to the published result (this server writes the timestamps with another number of decimal places)"
            else:
                note = f", NOT the published result ({published[q['id']][1]} rows there)"
                other.append(q["id"])
        log(f"validate: {q['id']} {'EQUIVALENT' if same else 'DIFFERENT'} rows={h['structured'][1]}{note}")
        if not same:
            bad.append(q["id"])
    with open(os.path.join(out, "raw", "validation", "full.json"), "w") as fh:
        json.dump({"run_at": utc_now(), "settings": QUERY_SETTINGS, "files_loaded": args.files or "all",
                   "queries": {q["id"]: {"equivalent": q["id"] not in bad, "structured": {"rows": rows[q["id"]]},
                                         **({"equal_to_published": equal[q["id"]]} if q["id"] in equal else {}),
                                         **({"other_decimal_places": True} if q["id"] in decimals else {})} for q in cat["queries"]}}, fh, indent=1)
    if bad:
        raise SystemExit(f"query pairs returned different results: {bad}. This is not expected on any server: both tables hold the same "
                         "records (verify) and the two forms of a query ask the same question. Please report it with the server version.")
    if other:
        log(f"validate: {len(other)} of {len(cat['queries'])} results differ from the published ones although both tables agree with each "
            f"other ({', '.join(other)}): this server computes them differently. See reproduce/README.md, \"Does your result agree?\"")
    elif equal:
        log(f"validate: all {len(equal)} results are equal to the published ones"
            + (f" ({', '.join(decimals)} with another number of decimal places in the timestamps)" if decimals else ""))


def fetch_query_log(c, ids):
    found = {}
    sql = (f"SELECT {QUERY_LOG_COLUMNS} FROM {c.system('query_log')} WHERE event_date >= today() - 1 AND query_id IN ("
           + ", ".join("'" + i + "'" for i in ids) + ") AND type IN ('QueryFinish', 'ExceptionWhileProcessing', 'ExceptionBeforeStart')")
    for _ in range(6):
        try:
            c.flush_logs()
            found = {r["query_id"]: r for r in c.rows(sql)}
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
            c.flush_logs()
            if int(c.scalar(f"SELECT count() FROM {c.system('query_log')} WHERE query_id = '{qid}' AND type = 'QueryFinish'")):
                return
        except QueryError as exc:
            err = str(exc)[:300]
        time.sleep(1)
    raise SystemExit("this server does not record queries in system.query_log, or this user may not read it or run SYSTEM FLUSH LOGS.\n"
                     "The benchmark takes every number from that table. The query log is on in ClickHouse's default configuration;\n"
                     "a server started without a configuration file has none. Enable <query_log> in the server configuration and run again.\n"
                     + (f"Server said: {err}" if err else ""))


def server_facts(c):
    """What every replica says about itself: version, memory and CPU. The container limit if there is one, else the
    machine's. Where the operating system metrics are not available (macOS), memory is derived from the server's own
    limit and cores from max_threads."""
    metrics = {}
    for r in c.rows(f"SELECT hostName() AS host, metric, value FROM {c.system('asynchronous_metrics')} "
                    "WHERE metric IN ('OSMemoryTotal', 'CGroupMemoryTotal', 'CGroupMaxCPU', 'OSProcessorCount')"):
        metrics.setdefault(r["host"], {})[r["metric"]] = float(r["value"])
    out = []
    for r in c.rows("SELECT hostName() AS host, version() AS version, getSetting('max_threads') AS max_threads, "
                    "(SELECT toFloat64OrZero(value) FROM system.server_settings WHERE name = 'max_server_memory_usage') AS max_server_memory_usage, "
                    "(SELECT toFloat64OrZero(value) FROM system.server_settings WHERE name = 'max_server_memory_usage_to_ram_ratio') AS memory_to_ram_ratio "
                    f"FROM {c.system('one')}"):
        mt = metrics.get(r["host"], {})
        mem = mt.get("CGroupMemoryTotal") or mt.get("OSMemoryTotal") or 0
        if not mem and float(r["max_server_memory_usage"] or 0) and float(r["memory_to_ram_ratio"] or 0):
            mem = float(r["max_server_memory_usage"]) / float(r["memory_to_ram_ratio"])
        cpu = mt.get("CGroupMaxCPU") or mt.get("OSProcessorCount") or float(r["max_threads"] or 0)
        out.append({"replica": r["host"], "version": r["version"], "cgroup_mem_bytes": mem, "cgroup_cpu": cpu, "max_threads": r["max_threads"]})
    return sorted(out, key=lambda x: x["replica"])


def clear_caches(c, conn):
    done = []
    for what in CLEAR_CACHES:
        rec = None
        for verb in ("DROP", "CLEAR"):
            stmt = f"SYSTEM {verb} {what}"
            try:
                c.query(stmt, conn=conn, timeout=300)
                rec = {"statement": stmt, "ok": True}
                break
            except QueryError as exc:
                if exc.lost:
                    raise SystemExit(f"connection lost while emptying the caches: {exc}")
                rec = {"statement": stmt, "ok": False, "error": str(exc)[:200]}
        done.append(rec)
    for stmt in CLEAR_EXTRA:
        try:
            c.query(stmt, conn=conn, timeout=300)
            done.append({"statement": stmt, "ok": True})
        except QueryError as exc:
            if exc.lost:
                raise SystemExit(f"connection lost while emptying the caches: {exc}")
            done.append({"statement": stmt, "ok": False, "error": str(exc)[:200]})
    return done


def step_bench(c, ds, args, out):
    cat = ds.catalog(args.database)
    m = ds.manifest()
    # Always check the row counts of both tables before any query is measured.
    for rep, table in TABLES.items():
        have = int(c.scalar(f"SELECT sum(rows) FROM system.parts WHERE database = '{args.database}' AND table = '{table}' AND active"))
        if have != m["rows"]:
            raise SystemExit(f"row count check failed before query testing: {table} has {have:,} rows, expected {m['rows']:,}")
        parts = int(c.scalar(f"SELECT count() FROM system.parts WHERE database = '{args.database}' AND table = '{table}' AND active"))
        if parts != 1:
            raise SystemExit(f"{args.database}.{table} is in {parts} parts; the published tables are merged to one part, and the queries "
                             "are measured on that. Run the step load again: it loads nothing twice and waits for the merge.")
    log(f"bench: row counts verified ({m['rows']:,} in both tables, each in one part)")
    replicas = server_facts(c)
    names = [r["replica"] for r in replicas]
    size = int(round(max(r["cgroup_mem_bytes"] for r in replicas) / 2**30)) or 1
    results = os.path.join(out, "raw", "results")
    # One results folder holds one measurement. An earlier one under the same --name is kept, but moved out of the way.
    earlier = [n for n in ("sessions.jsonl", "runs.jsonl", "groups.jsonl") if os.path.exists(os.path.join(results, n))]
    if earlier:
        keep = os.path.join(results, "earlier-" + time.strftime("%Y%m%dT%H%M%S", time.gmtime()))
        os.makedirs(keep)
        for n in earlier:
            os.rename(os.path.join(results, n), os.path.join(keep, n))
        log(f"bench: {os.path.relpath(out)} holds an earlier measurement; its files were moved to {os.path.relpath(keep)}")
    meta = {"tag": "repro", "size_gib": size, "restart": False, "cold_method": args.cold}
    with open(os.path.join(results, "sessions.jsonl"), "a") as fh:
        fh.write(json.dumps({**meta, "started": utc_now(), "dataset": ds.name, "reps": list(TABLES),
                             "queries": [q["id"] for q in cat["queries"]], "runs_per_group": args.runs, "query_settings": QUERY_SETTINGS,
                             "measured_replicas": names, "replicas": replicas}) + "\n")
    if len(names) > 1:
        log(f"bench: {len(names)} replicas; both forms of a query run on the same replica, and the replica changes from query to query")
    for q in cat["queries"]:
        n = int(q["id"][1:])
        order = list(TABLES) if n % 2 == 1 else list(reversed(list(TABLES)))   # same alternation as the published runs
        target = names[(n - 1) % len(names)]
        for rep in order:
            conn, host = c.pinned(target)
            cleared = clear_caches(c, conn) if args.cold == "drop-caches" else []
            if cleared:
                time.sleep(1)
            stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
            runs, ids = [], []
            for i in range(1, args.runs + 1):
                qid = f"repro-{q['id']}-{rep}-{stamp}-r{i}"
                rec = {"query_id": qid, "run": i, "role": "primary", "pinned_replica": host, "nth_on_replica": i}
                try:
                    res = c.query(q["sql_text"][rep] + "\nFORMAT JSONCompact", settings=QUERY_SETTINGS, query_id=qid, timeout=2100, conn=conn)
                    sha, nrows = result_hash(res["text"])
                    rec.update(status="ok", client_elapsed_s=round(res["elapsed_s"], 4), result_rows_client=nrows, result_sha256=sha)
                except QueryError as exc:
                    text = str(exc)
                    rec.update(status="timeout" if "TIMEOUT_EXCEEDED" in text or "timed out" in text.lower() else "error", error=text[:600])
                    if exc.lost:        # the connection is gone: the remaining runs of the group need a new one on the same replica
                        conn, host = c.pinned(target)
                runs.append(rec)
                ids.append(qid)
            try:
                conn.close()
            except Exception:
                pass
            logged = fetch_query_log(c, ids)
            with open(os.path.join(results, "runs.jsonl"), "a") as fh:
                for rec in runs:
                    row = logged.get(rec["query_id"])
                    if row:
                        row["replica"] = row.pop("host")
                        rec["served_by"] = row["replica"]
                        rec["served_by_expected_replica"] = row["replica"] == rec["pinned_replica"]
                        rec["parallel_replicas_used"] = int((row.get("profile_events") or {}).get("ParallelReplicasUsedCount", 0))
                        if rec["parallel_replicas_used"]:
                            rec["invalid"] = "more than one replica took part"
                    else:
                        rec["query_log_missing"] = True
                    rec["query_log"] = row
                    fh.write(json.dumps({**meta, "query": q["id"], "representation": rep, **rec}) + "\n")
            with open(os.path.join(results, "groups.jsonl"), "a") as fh:
                fh.write(json.dumps({**meta, "query": q["id"], "representation": rep, "query_ids": ids, "primary_replica": host,
                                     "caches_cleared": cleared}) + "\n")
            ms = [int(r["query_log"]["query_duration_ms"]) if r.get("query_log") else round(1000 * r.get("client_elapsed_s", 0)) for r in runs if r["status"] == "ok"]
            log(f"bench: {q['id']} {rep:<13} " + (f"first {ms[0]} ms, fastest later {min(ms[1:]) if len(ms) > 1 else 'n/a'} ms" if ms else "no successful run")
                + (f" (cache statements accepted: {sum(1 for x in cleared if x['ok'])}/{len(cleared)})" if cleared else ""))


def step_storage(c, ds, args, out):
    report = {"measured_at": utc_now(), "tables": {}}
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


def page_data(path, dataset=None):
    """The data a report page draws its tables from (the JSON block the build embeds), for one dataset."""
    try:
        page = open(path).read()
        data = json.JSONDecoder().raw_decode(page, page.index("const ALL = ") + len("const ALL = "))[0]
    except (OSError, ValueError):
        return None
    return data["datasets"].get(dataset) if "datasets" in data else data


def step_report(c, ds, args, out):
    sessions = [json.loads(line) for line in open(os.path.join(out, "raw", "results", "sessions.jsonl"))]
    size = sessions[-1]["size_gib"]
    cmd = [sys.executable, os.path.join(REPO, "scripts", "build_report.py"), "--raw", os.path.join(out, "raw"), "--out", os.path.join(out, "index.html"),
           "--baseline-tag", "repro", "--baseline-size", str(size), "--context", "repro"]
    built = subprocess.run(cmd, env={**os.environ, "BENCH_DATASET": ds.name}, capture_output=True, text=True)
    if built.returncode:
        raise SystemExit(f"the report could not be built:\n{built.stdout}{built.stderr}")
    mine, published = page_data(os.path.join(out, "index.html")), page_data(os.path.join(REPO, "index.html"), ds.name)
    cold_is = "first run after the caches were emptied" if sessions[-1].get("cold_method") == "drop-caches" else "first run"
    n = sessions[-1].get("runs_per_group") or 5
    for mode, what in (("hot", f"fastest of runs 2 to {n}" if n > 2 else "run 2"), ("cold", cold_is)):
        a = ((mine or {}).get("baseline") or {}).get("aggregate", {}).get(mode)
        if not a or not a.get("n"):
            continue
        line = (f"result: {mode} ({what}): the structured table is {a['geo_mean']:.2f}x faster, geometric mean over {a['n']} queries, "
                f"range {a['min']:.2f}x to {a['max']:.2f}x")
        b = ((published or {}).get("baseline") or {}).get("aggregate", {}).get(mode)
        if b and b.get("n"):
            line += f". Published run: {b['geo_mean']:.2f}x"
        log(line)
    if published:
        log("result: the published cold figure is the first run after a restart of the service; yours is not (see reproduce/README.md)")
    log(f"report: open {os.path.join(out, 'index.html')}")


def step_drop(c, ds, args, out):
    """Remove what the script created: the two tables, and the database if nothing else is in it."""
    db = args.database
    if not int(c.scalar(f"SELECT count() FROM system.databases WHERE name = '{db}'")):
        log(f"drop: there is no database {db} on this server")
        return
    for table in TABLES.values():
        if not int(c.scalar(f"SELECT count() FROM system.tables WHERE database = '{db}' AND name = '{table}'")):
            continue
        try:        # a server refuses to drop a table above max_table_size_to_drop (50 GB by default) unless the limit is lifted
            c.query(f"DROP TABLE IF EXISTS {db}.{table} SYNC", settings={"max_table_size_to_drop": 0}, timeout=1800)
        except QueryError as exc:
            if exc.lost or "max_table_size_to_drop" not in str(exc):
                raise
            c.query(f"DROP TABLE IF EXISTS {db}.{table} SYNC", timeout=1800)
        log(f"drop: table {db}.{table} dropped")
    left = [r["name"] for r in c.rows(f"SELECT name FROM system.tables WHERE database = '{db}'")]
    if left:
        log(f"drop: the database {db} is kept: it holds tables this script did not create ({', '.join(left[:5])})")
    else:
        c.query(f"DROP DATABASE IF EXISTS {db} SYNC", timeout=600)
        log(f"drop: database {db} dropped")


STEPS = {"create": step_create, "load": step_load, "verify": step_verify, "validate": step_validate, "bench": step_bench,
         "storage": step_storage, "report": step_report, "drop": step_drop}


def newest_file(folder):
    times = [os.path.getmtime(os.path.join(root, f)) for root, _, files in os.walk(folder) for f in files]
    return max(times) if times else os.path.getmtime(folder)


def results_folder(ds, args, steps):
    """reproduce/results/<dataset>-<name>. Without --name a command that creates the tables (all, create) starts a
    folder named after the time; any other command goes on in the newest folder of that dataset, so that steps run
    one at a time write into one place. A folder of a --files check is not continued by a full run, or the reverse."""
    base = os.path.join(HERE, "results")
    if args.name:
        return os.path.join(base, f"{ds.name}-{args.name}"), ""
    if "create" not in steps and os.path.isdir(base):
        mine = []
        for n in os.listdir(base):
            d = os.path.join(base, n)
            if not n.startswith(ds.name + "-") or not os.path.isdir(os.path.join(d, "raw")):
                continue
            try:
                with open(os.path.join(d, "raw", "run.json")) as fh:
                    check = json.load(fh).get("files", "all") != "all"
            except (OSError, ValueError):
                check = False
            if check == bool(args.files) and (steps != ["report"] or os.path.exists(os.path.join(d, "raw", "results", "sessions.jsonl"))):
                mine.append(d)
        if mine:
            return max(mine, key=newest_file), " (the newest folder of this dataset; --name chooses another)"
    return os.path.join(base, f"{ds.name}-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}"), ""


def cannot_connect(args, c, exc):
    """Why the first statement failed, in words a reader can act on."""
    text, where = str(exc), f"{args.host}:{c.port}"
    have_pw = bool(os.environ.get("CLICKHOUSE_PASSWORD"))
    if "Code: 516" in text or "AUTHENTICATION_FAILED" in text or "Code: 194" in text or "Code: 193" in text:
        return (f"the ClickHouse server at {where} answered, and refused the user {args.user!r} or the password "
                f"({text.splitlines()[0][:200]}).\n"
                + ("CLICKHOUSE_PASSWORD is set: check that it is the password of that user. A server without a password "
                   "(the single binary of reproduce/README.md) needs the variable unset: unset CLICKHOUSE_PASSWORD"
                   if have_pw else "CLICKHOUSE_PASSWORD is not set: export it with the password of that user."))
    if "ConnectionRefusedError" in text:
        hint = ("Nothing listens there: the server is not running yet (wait until curl http://HOST:8123/ping answers Ok.), "
                "or the port is another. HTTP is 8123; HTTPS is 8443 and needs --secure.")
    elif "CERTIFICATE_VERIFY_FAILED" in text:
        hint = ("The TLS certificate could not be verified. For a self-signed certificate add --insecure-skip-verify. If this is "
                "ClickHouse Cloud, this Python has no root certificates (python.org builds on macOS: run \"Install Certificates.command\").")
    elif "gaierror" in text or "Name or service not known" in text or "nodename nor servname" in text:
        hint = "The host name does not resolve: check --host (the name only, without https:// and without a port)."
    elif "ConnectionResetError" in text or "RemoteDisconnected" in text or "reset by peer" in text or "BadStatusLine" in text or "WRONG_VERSION_NUMBER" in text:
        hint = ("The other side closed the connection. On ClickHouse Cloud: the address of this machine is not on the service's IP "
                "access list, or --secure is missing. On a self-managed server: the port speaks another protocol (HTTP 8123, HTTPS 8443).")
    elif "plain HTTP request" in text or "HTTPS port" in text:
        hint = "This port expects HTTPS: add --secure."
    elif "timed out" in text.lower() or "TimeoutError" in text:
        hint = ("No answer in time. A ClickHouse Cloud service that is stopped or idle needs a minute or more to start: check in the "
                "console that it is running, then run the command again. Otherwise a firewall drops the connection.")
    else:
        hint = "See \"If a step fails\" in reproduce/README.md."
    return f"cannot reach a ClickHouse server at {where}: {text[:600]}\n{hint}"


def step_failed(step, exc, version):
    """The server's answer to the statement that failed, and what usually causes it."""
    text = str(exc)
    hints = []
    old = (lambda v: v and v < (26, 4))(version_pair(version))
    if step == "create":
        hints.append("The table definitions use the text index" + (f"; this server reports {version}, and they need 26.4 or later." if old else
                     " (ClickHouse 26.4 or later). If the server is newer, the user may not have the right to create a database or a table."))
    if step == "load":
        if re.search(r"Code: 241|MEMORY_LIMIT_EXCEEDED", text):
            hints.append("The server ran out of memory during an insert: run the same command again with --insert-threads 1.")
        elif re.search(r"Code: 243|NOT_ENOUGH_SPACE|No space left", text):
            hints.append("The server has too little free storage: see \"What you need\" in reproduce/README.md.")
        elif re.search(r"storage\.googleapis\.com|Poco::|DNS|Cannot resolve|Timeout|timed out|Connection refused|CANNOT_CONNECT|Code: 1000|Code: 198|Code: 86", text):
            hints.append("The server downloads the files itself from https://storage.googleapis.com: it needs outbound HTTPS, "
                         "which a firewall or a proxy may block. From the server's machine try: curl -I " + "https://storage.googleapis.com/")
        hints.append("Running the same command again is safe: create keeps existing tables and load skips the files that are complete.")
    if re.search(r"Code: 497|ACCESS_DENIED|Not enough privileges", text):
        hints.append("The user lacks a right the script needs: see \"What you need\" in reproduce/README.md (the user default has them all).")
    if exc.lost:
        hints.append("The connection to the server was lost. Check that the server is still running, then run the same command again.")
    hints.append("More under \"If a step fails\" in reproduce/README.md.")
    return f"step {step} stopped. The server answered:\n  {text[:1500]}\n" + "\n".join(hints)


def version_pair(version):
    try:
        a, b = version.split(".")[:2]
        return int(a), int(b)
    except (ValueError, AttributeError):
        return None


def main():
    datasets = sorted(n for n in os.listdir(os.path.join(REPO, "runs"))
                      if os.path.exists(os.path.join(REPO, "runs", n, "reproduce", "manifest.json")))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("steps", nargs="+", help="all, or any of: " + ", ".join(ALL_STEPS) + "; drop removes the tables again")
    ap.add_argument("--dataset", choices=datasets, default="small", help="which benchmark: small (68 million rows, the default) or large (1 billion rows)")
    ap.add_argument("--host", help="address of the server or service, the name only (not needed for the step report alone)")
    ap.add_argument("--port", type=int, help="HTTP(S) port (default 8123, or 8443 with --secure)")
    ap.add_argument("--user", default="default", help="user (default: default); the password is read from the environment variable CLICKHOUSE_PASSWORD")
    ap.add_argument("--secure", action="store_true", help="HTTPS (default port 8443); otherwise HTTP (8123)")
    ap.add_argument("--insecure-skip-verify", action="store_true", help="do not verify the TLS certificate")
    ap.add_argument("--database", help="database for the two tables; created if missing (default: bench_repro for small, bench_repro_large for large)")
    ap.add_argument("--runs", type=int, default=5, help="executions per query and table (default 5)")
    ap.add_argument("--cold", choices=["drop-caches", "none"], default="drop-caches",
                    help="drop-caches (default): empty the server's caches before the first run of every query and table; none: leave them")
    ap.add_argument("--insert-threads", type=int, default=4, help="max_insert_threads of the load (default 4, as in the published measurement); lower it on a small server")
    ap.add_argument("--files", type=int, default=0, help="load only N files of each form: a check of the setup, not the benchmark")
    ap.add_argument("--merge-timeout", type=int, default=21600, help="seconds to wait for a table to be merged to one part (default 21600)")
    ap.add_argument("--manifest", help="load the files of another manifest of the dataset instead of runs/<dataset>/reproduce/manifest.json: "
                                       "runs/small/raw/publish/parquet/manifest.json lists the Parquet files of version 1 of the 68-million-row benchmark")
    ap.add_argument("--name", help="name of the results folder reproduce/results/<dataset>-<name> (default: the UTC time for all or create, "
                                   "else the newest folder of the dataset)")
    args = ap.parse_args()
    steps = list(ALL_STEPS) if args.steps == ["all"] else args.steps
    for s in steps:
        if s not in STEPS:
            ap.error(f"unknown step {s}: use all, or any of {', '.join(STEPS)}")
    offline = steps == ["report"]       # the page of a finished run is built from its files, without the server
    if args.runs < 2:
        ap.error("--runs must be at least 2: the first run gives the cold figure and the later ones the hot figure")
    if not offline and not args.host:
        ap.error("--host is required")
    if args.host and ("/" in args.host or re.fullmatch(r"[^:]+:\d+", args.host)):
        ap.error("--host takes the name or address only, without https:// and without a port (use --secure and --port)")
    args.database = args.database or ("bench_repro" if args.dataset == "small" else f"bench_repro_{args.dataset}")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.database):
        ap.error("--database must be a plain name: letters, digits and underscores")
    if args.name and not re.fullmatch(r"[A-Za-z0-9._-]+", args.name):
        ap.error("--name must be a plain name: letters, digits, dots, hyphens and underscores")
    if args.files:
        if args.steps == ["all"]:
            steps = list(SMOKE_STEPS)
        left = [s for s in steps if s not in SMOKE_STEPS + ("drop",)]
        if left:
            raise SystemExit(f"--files loads part of the dataset: only {', '.join(SMOKE_STEPS)} (and drop) can run with it, not {', '.join(left)}")
    ds = Dataset(args.dataset, args.manifest)
    if args.files:
        windows = ds.catalog(args.database)["windows"].values()
        span = lambda w: time.mktime(time.strptime(w["to"], "%Y-%m-%d %H:%M:%S")) - time.mktime(time.strptime(w["from"], "%Y-%m-%d %H:%M:%S"))
        args.files_from = min(windows, key=span)["from"]
    out, how = results_folder(ds, args, steps)
    if offline:
        if not os.path.exists(os.path.join(out, "raw", "results", "sessions.jsonl")):
            raise SystemExit(f"{os.path.relpath(out)} holds no finished measurement: give the --dataset and the --name of a run whose bench step has ended")
        log(f"dataset {ds.name}; the page is built from the files in {os.path.relpath(out)}{how}")
        step_report(None, ds, args, out)
        return
    if "CLICKHOUSE_PASSWORD" not in os.environ:
        print("note: CLICKHOUSE_PASSWORD is not set; connecting without a password", file=sys.stderr)
    c = Client(args)
    try:
        version = c.scalar("SELECT version()")
    except QueryError as exc:
        raise SystemExit(cannot_connect(args, c, exc))
    missing = c.learn_settings(list(QUERY_SETTINGS) + ["enable_full_text_index", "allow_experimental_full_text_index", "max_insert_threads",
                                                        "parallel_distributed_insert_select", "input_format_parquet_allow_missing_columns",
                                                        "send_progress_in_http_headers", "http_headers_progress_interval_ms",
                                                        "optimize_throw_if_noop", "max_table_size_to_drop"])
    c.learn_topology()
    needs_folder = steps != ["drop"]
    log(f"dataset {ds.name}" + (f", files of {os.path.relpath(ds.manifest_path)}" if args.manifest else "")
        + f"; database {args.database}; server {version}" + (f", {len(c.replicas)} replicas" if c.cluster else "")
        + (f"; results in {os.path.relpath(out)}{how}" if needs_folder else "") + "; times are UTC")
    if (version_pair(version) or (99, 0)) < (26, 4):
        log(f"note: the benchmark was run on ClickHouse 26.4 and later; this server reports {version} and may reject the table definitions (text index)")
    if missing:
        log(f"settings unknown to this server version and therefore not sent: {missing}")
    if needs_folder:
        for sub in ("results", "compression", "validation"):
            os.makedirs(os.path.join(out, "raw", sub), exist_ok=True)
        marker = os.path.join(out, "raw", "run.json")
        if not os.path.exists(marker):
            with open(marker, "w") as fh:       # no host name in it: the folder may be passed on
                json.dump({"dataset": ds.name, "database": args.database, "files": args.files or "all", "started": utc_now()}, fh, indent=1)
    if args.files:
        log(f"--files {args.files}: part of the dataset. This checks the setup; it is not the benchmark.")
    if "bench" in steps or (args.files and steps != ["drop"]):
        preflight_query_log(c)
    for s in steps:
        try:
            STEPS[s](c, ds, args, out)
        except QueryError as exc:
            raise SystemExit(step_failed(s, exc, version))
    if args.files and steps != ["drop"]:
        if args.cold == "drop-caches":      # the full run sends these before every measurement: see now whether this user may
            conn, _ = c.pinned()
            cleared = clear_caches(c, conn)
            conn.close()
            refused = [x["statement"] for x in cleared if not x["ok"]]
            log(f"check: the server keeps a query log; cache statements accepted: {len(cleared) - len(refused)}/{len(cleared)}"
                + (f" (not accepted: {'; '.join(refused)})" if refused else ""))
        log(f"the setup works with this server. The tables in {args.database} hold part of the dataset: remove them with the step drop "
            "(same options) when you no longer need them, and use another --database for the full run, or the default.")


if __name__ == "__main__":
    main()
