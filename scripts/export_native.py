#!/usr/bin/env python3
"""Publish the benchmark dataset as Native files compressed with zstd, written by ClickHouse itself.

Native is the format in which a collector hands records to ClickHouse, so these files serve two purposes: they
are the published dataset (reproduce/) and the input of the ingestion measurement (scripts/ingest_test.py).
Both forms are exported in arrival (time) order from the two arrival-order tables of the service, in 3-hour
slices of `Timestamp`:

    native/structured/logs_structured_NN.native.zst        the 14 typed columns of bench.logs_base
    native/unstructured/logs_unstructured_NN.native.zst    Timestamp and Line of bench.lines_base

A second set, `parquet_control`, holds the same rows in the same order and slices as Parquet under a temporary
prefix. It exists only so that the ingestion measurement can compare Native with Parquet like for like, and is
removed again afterwards (the Parquet files of version 1, under structured/ and unstructured/, are in table
sort order and are left alone).

The files are written with the `gcs` table function, which needs an HMAC key (scripts/gcs_write_key.py puts a
temporary one into .env). The key is never printed and is removed from any server error text before that text
is shown. Reading the published files needs no key.

    export_native.py export [--set native|parquet_control]    write the files (resumable)
    export_native.py verify [--set native|parquet_control]    read every file back through its public https URL:
                                                              row counts and content fingerprints must equal
                                                              those of the tables and the known values
    export_native.py manifest                                 write reproduce/manifest.json for the Native set
                                                              (needs verify, and raw/publish/native/objects.json)
    export_native.py layout [--set native|parquet_control]    rows per Native block or Parquet row group, read
                                                              with `clickhouse local` from the public URLs

A dataset whose files are not public (dataset.json: ingest.access = "private") differs in four ways. Its sets
and their time slices are named in dataset.json (ingest.sets). The files go to a private bucket and are written
and read through a named collection on the service (scripts/gcs_write_key.py collection), so that no statement
carries the key. The slices are written by several replicas at once. And the files are checked on the service
that will read them, against the fingerprints of the tables taken at export time (tables.json), because that
service does not hold the tables.

With ingest.lines_source = "base_snapshot" the lines are not read from the unstructured table: they are built
from the typed columns of the base snapshot with the expression that filled that table, so that the export
reads no table that is benchmarked. `verify` then also parses every line of the files back into its 13 values
with the statement of the dataset's sql/02_unstructured.sql (04_round_trip_check) and compares the fingerprints
with those dataset.json records for the tables (fingerprints.tables):

    export_native.py export   [--set NAME]    write the files and tables.json           (service of the dataset)
    export_native.py verify   [--set NAME]    rows, time order and fingerprints of the files against tables.json
                                              (the service of BENCH_ENV_FILE, normally the ingestion service)
    export_native.py manifest [--set NAME]    ingest/manifest.json (set native) or ingest/manifest_<set>.json, with
                                              the size of every object as gcloud lists it (workstation)
    export_native.py layout   [--set NAME]    rows per Native block, of the first file of each form, on the service
    export_native.py remove   --set NAME      delete the objects of a rehearsal set from the bucket (workstation)
"""
import argparse
import datetime as dt
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chcloud import load_env  # noqa: E402
from chsql import Client, QueryError, cluster_probe  # noqa: E402
import line_format  # noqa: E402

from dataset import EXPECTED_ROWS, MEASURE_VERSION_PREFIX, REPO, ROOT, setting  # noqa: E402,F401  see dataset.py

ING = setting("ingest", {}) or {}
PRIVATE = ING.get("access") == "private"            # the files are in a private bucket, reached through a named collection
COLLECTION = ING.get("named_collection", "bench_gcs")
PROGRESS = {"send_progress_in_http_headers": 1, "http_headers_progress_interval_ms": 10000}   # keeps a long statement's connection alive

SLICE_HOURS = 3
FIRST, LAST = dt.datetime(2026, 12, 2, 0), dt.datetime(2026, 12, 4, 3)      # covers the whole dataset (see methodology.md)
ROWS = EXPECTED_ROWS
EXPECTED = {   # known since the load (raw/load/03_structured_fingerprint.txt) and the first publication (versions/v1)
    "structured": {"rows": ROWS, "row_fingerprint_sum": 2253142784097013366, "other_fields_fingerprint_sum": 5274597358233123081},
    "unstructured": {"rows": ROWS, "line_fingerprint_sum": 897006547912413107},
}
if PRIVATE:    # the fingerprints of the dataset's tables as dataset.json records them; the one of the lines is taken at export time
    _fp = setting("fingerprints", {}) or {}
    EXPECTED = {"structured": {"rows": ROWS, **{k: int(_fp[k]) for k in ("row_fingerprint_sum", "other_fields_fingerprint_sum") if k in _fp}},
                "unstructured": {"rows": ROWS}}

STRUCTURED_COLS = [c["name"] for c in setting("structured_columns", [])] or \
                  ["Timestamp", "ServiceName", "SeverityText", "TraceId", "K8sNamespace", "K8sNodeName", "K8sPodName", "UrlPath",
                   "UserAgent", "HttpMethod", "HttpStatusCode", "DurationMs", "BytesSent", "Body"]
# Arrival order: by time. The further columns only make the order of rows with equal timestamps stable.
VARIANTS = {
    "structured": {"table": "bench.logs_base", "select": ", ".join(STRUCTURED_COLS),
                   "order": "Timestamp, ServiceName, SeverityText, TraceId, Body"},
    "unstructured": {"table": ING.get("lines_table", "bench.lines_base"), "select": "Timestamp, Line", "order": "Timestamp, Line"},
}
if ING.get("lines_source") == "base_snapshot":
    # The lines are built from the typed columns of the base snapshot with the expression that filled the
    # unstructured table (scripts/line_format.py writes it into the dataset's sql/02_unstructured.sql), so the
    # export reads no table that is benchmarked.
    VARIANTS["unstructured"] = {"table": "bench.logs_base", "select": f"Timestamp, {line_format.line_expr(indent='    ')} AS Line",
                                "order": "Timestamp, Line", "built": "the expression of sql/02_unstructured.sql (scripts/line_format.py)"}
COMMON = {"s3_truncate_on_insert": 1, "max_threads": 8, "max_execution_time": 3600}
SETS = {
    "native": {"prefix": "native", "ext": "native.zst", "format": "Native", "out": "native",
               # zstd is chosen by the .zst extension; level 3 is the server default, written out so it is on record
               "settings": {**COMMON, "output_format_compression_level": 3}},
    "parquet_control": {"prefix": "tmp/parquet_arrival_order", "ext": "parquet", "format": "Parquet", "out": "parquet_control",
                        "settings": {**COMMON, "output_format_parquet_compression_method": "zstd", "output_format_parquet_string_as_string": 1}},
}
if PRIVATE:    # the sets of this dataset, each with its own time range and slice length
    SETS = {name: {"prefix": s["prefix"], "ext": "native.zst", "format": "Native", "out": name, "settings": SETS["native"]["settings"],
                   "first": s["first"], "last": s["last"], "slice_seconds": int(s["slice_seconds"]),
                   "workers": int(s.get("workers", 1)), "rehearsal": bool(s.get("rehearsal")),
                   # a rehearsal set that is the first files of another set: read, never written or removed
                   "subset_of": s.get("subset_of")}
            for name, s in ING["sets"].items()}

# The nine fields that are not in the row fingerprint, in the order of the log line (scripts/line_format.py).
_OTHER = ", ".join("toString(UrlPath)" if c == "UrlPath" else c for c in line_format.OTHER_FIELDS)
FINGERPRINT = {
    "structured": f"""SELECT count() AS rows,
           sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body)) AS row_fingerprint_sum,
           sum(cityHash64({_OTHER})) AS other_fields_fingerprint_sum
    FROM {{src}}""",
    # the lines themselves: order-independent hash over (Timestamp, Line)
    "unstructured": "SELECT count() AS rows, sum(cityHash64(Timestamp, Line)) AS line_fingerprint_sum FROM {src}",
}


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def slices(spec=None):
    """(number, from, to) of every slice of a set. The default dataset: 3-hour slices over its two days. A set
    with its own range (dataset.json): slices of slice_seconds, the last one ending at the end of the range."""
    if spec and spec.get("slice_seconds"):
        first, last = (dt.datetime.strptime(spec[k], "%Y-%m-%d %H:%M:%S") for k in ("first", "last"))
        step, out, t, i = dt.timedelta(seconds=spec["slice_seconds"]), [], first, 0
        while t < last:
            out.append((i, t, min(t + step, last)))
            t += step
            i += 1
        return out
    out, t, i = [], FIRST, 0
    while t < LAST:
        out.append((i, t, t + dt.timedelta(hours=SLICE_HOURS)))
        t += dt.timedelta(hours=SLICE_HOURS)
        i += 1
    return out


def window(a, b):
    return f"Timestamp >= toDateTime64('{a:%Y-%m-%d %H:%M:%S}', 9, 'UTC') AND Timestamp < toDateTime64('{b:%Y-%m-%d %H:%M:%S}', 9, 'UTC')"


def path_of(spec, variant, i):
    return f"{spec['prefix']}/{variant}/logs_{variant}_{i:02d}.{spec['ext']}"


def glob_of(spec, variant, n):
    return f"{spec['prefix']}/{variant}/logs_{variant}_{{00..{n - 1:02d}}}.{spec['ext']}"


def base_url(env):
    return f"https://storage.googleapis.com/{env['GCS_BUCKET']}"


def scrub(text, env):
    for k in ("GCS_HMAC_SECRET", "GCS_HMAC_KEY"):
        if env.get(k):
            text = text.replace(env[k], "***")
    return text


def pinned():
    base = Client("BENCH")
    return base.pin(sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))[0])


def pinned_clients(n):
    """One client per replica, for up to n replicas on the measured version."""
    base = Client("BENCH")
    replicas = sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))
    return [base.pin(r) for r in replicas[:max(1, n)]]


def table_source(variant, where=""):
    """The rows of a form as a FROM expression: the table, or the statement that builds the lines from it."""
    v = VARIANTS[variant]
    return f"(SELECT {v['select']} FROM {v['table']}{where})" if v.get("built") else v["table"] + where


def stored(spec, path):
    """A file of a private set as a table function: the named collection holds the bucket and the key."""
    return f"gcs({COLLECTION}, filename = '{path}', format = '{spec['format']}')"


def in_threads(clients, jobs, work):
    """Run work(client, job) for every job, the jobs dealt out over the clients, one thread per client.
    Returns the results in the order of the jobs; the first error stops the rest and is raised."""
    results, errors = [None] * len(jobs), []

    def loop(k):
        for n in range(k, len(jobs), len(clients)):
            if errors:
                return
            try:
                results[n] = work(clients[k], jobs[n])
            except Exception as exc:   # noqa: BLE001  reported below, with the key removed by the caller
                errors.append(exc)
                return
    threads = [threading.Thread(target=loop, args=(k,)) for k in range(len(clients))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        raise errors[0]
    return results


def out_dir(spec):
    return os.path.join(ROOT, "raw", "publish", spec["out"])


def done_files(spec):
    path = os.path.join(out_dir(spec), "export.jsonl")
    if not os.path.exists(path):
        return {}
    return {r["path"]: r for r in map(json.loads, open(path))}


def set_window(spec):
    """The time range of a rehearsal set as a WHERE clause; the full set is the whole table."""
    if not spec.get("rehearsal"):
        return ""
    s = slices(spec)
    return " WHERE " + window(s[0][1], s[-1][2])


def export_private(env, spec):
    """Write the slices of a private set, several replicas at once, then take the fingerprints of the tables
    over the same rows (tables.json): the service that reads the files later does not hold the tables."""
    if spec.get("subset_of"):
        raise SystemExit(f"the set {spec['out']} is the first files of the set {spec['subset_of']}: it is not written on its own")
    os.makedirs(out_dir(spec), exist_ok=True)
    if VARIANTS["unstructured"].get("built"):
        with open(os.path.join(ROOT, "sql", "02_unstructured.sql")) as fh:
            if fh.read() != line_format.render():
                raise SystemExit("sql/02_unstructured.sql is not what scripts/line_format.py writes now: the expression of the lines is not certain")
    done = done_files(spec)
    clients = pinned_clients(spec["workers"])
    lock = threading.Lock()
    jobs = [(variant, i, a, b) for i, a, b in slices(spec) for variant in VARIANTS if path_of(spec, variant, i) not in done]
    print(f"{now()} {len(jobs)} files to write on {len(clients)} replica(s); {len(done)} already written", flush=True)

    def write(client, job):
        variant, i, a, b = job
        v, path, where = VARIANTS[variant], path_of(spec, variant, i), window(a, b)
        rows = int(client.scalar(f"SELECT count() FROM {v['table']} WHERE {where}"))
        if rows == 0:
            return None
        t0 = time.time()
        res = client.query(f"INSERT INTO FUNCTION {stored(spec, path)} SELECT {v['select']} FROM {v['table']} WHERE {where} ORDER BY {v['order']}",
                           settings={**spec["settings"], **PROGRESS}, query_id=f"export-{spec['out']}-{variant}-{i:02d}-{int(t0)}", timeout=3700)
        written = int(res["summary"].get("written_rows", rows))
        if written != rows:
            raise RuntimeError(f"{path}: {written} rows written, {rows} in the table")
        rec = {"path": path, "variant": variant, "rows": rows, "from": f"{a:%Y-%m-%d %H:%M:%S}", "to": f"{b:%Y-%m-%d %H:%M:%S}",
               "seconds": round(time.time() - t0, 1), "written_at": now(), "replica": client._target}
        with lock:
            with open(os.path.join(out_dir(spec), "export.jsonl"), "a") as fh:
                fh.write(json.dumps(rec) + "\n")
            print(f"{path}: {rows:,} rows in {rec['seconds']}s on {rec['replica']}", flush=True)
        return rec

    try:
        in_threads(clients, jobs, write)
    except (QueryError, RuntimeError) as exc:
        raise SystemExit("export failed: " + scrub(str(exc), env)[:600]) from None
    done, where = done_files(spec), set_window(spec)
    tables = {"computed_at": now(), "set": spec["out"], "rows_of_the_tables": "all" if not where else where.strip(), "variants": {}}

    def fingerprint(client, variant):
        v = VARIANTS[variant]
        return client.rows(FINGERPRINT[variant].format(src=table_source(variant, where)), settings={"max_execution_time": 3600, "max_threads": 8, **PROGRESS})[0]
    for variant, fp in zip(VARIANTS, in_threads(clients[:2], list(VARIANTS), fingerprint)):
        total = sum(r["rows"] for r in done.values() if r["variant"] == variant)
        tables["variants"][variant] = {"table": VARIANTS[variant]["table"], **fp}
        if VARIANTS[variant].get("built"):
            tables["variants"][variant]["lines_built_with"] = VARIANTS[variant]["built"]
        print(f"{variant}: {total:,} rows exported in {sum(1 for r in done.values() if r['variant'] == variant)} files; table {fp}", flush=True)
        if total != int(fp["rows"]) or (not where and total != ROWS):
            raise SystemExit("row total does not match the table")
        if not where and any(int(fp[k]) != want for k, want in EXPECTED[variant].items()):
            raise SystemExit(f"{variant}: the table's fingerprint is not the one dataset.json records: {EXPECTED[variant]}")
    with open(os.path.join(out_dir(spec), "tables.json"), "w") as fh:
        json.dump(tables, fh, indent=1)
    print(f"{now()} export complete; fingerprints of the tables in tables.json", flush=True)


def cmd_export(env, spec):
    if PRIVATE:
        return export_private(env, spec)
    if not env.get("GCS_HMAC_KEY") or not env.get("GCS_HMAC_SECRET"):
        raise SystemExit("no write key in .env; run scripts/gcs_write_key.py create first")
    client = pinned()
    os.makedirs(out_dir(spec), exist_ok=True)
    done = done_files(spec)
    for variant, v in VARIANTS.items():
        total = 0
        for i, a, b in slices():
            path = path_of(spec, variant, i)
            where = f"Timestamp >= toDateTime64('{a:%Y-%m-%d %H:%M:%S}', 9, 'UTC') AND Timestamp < toDateTime64('{b:%Y-%m-%d %H:%M:%S}', 9, 'UTC')"
            if path in done:
                total += done[path]["rows"]
                continue
            rows = int(client.scalar(f"SELECT count() FROM {v['table']} WHERE {where}"))
            if rows == 0:
                continue
            sql = (f"INSERT INTO FUNCTION gcs('{base_url(env)}/{path}', '{env['GCS_HMAC_KEY']}', '{env['GCS_HMAC_SECRET']}', '{spec['format']}') "
                   f"SELECT {v['select']} FROM {v['table']} WHERE {where} ORDER BY {v['order']}")
            t0 = time.time()
            try:
                client.query(sql, settings=spec["settings"], query_id=f"export-{spec['out']}-{variant}-{i:02d}-{int(t0)}", timeout=3700)
            except QueryError as exc:
                raise SystemExit("export failed for " + path + ": " + scrub(str(exc), env)[:600]) from None
            rec = {"path": path, "variant": variant, "rows": rows, "from": f"{a:%Y-%m-%d %H:%M:%S}", "to": f"{b:%Y-%m-%d %H:%M:%S}",
                   "seconds": round(time.time() - t0, 1), "written_at": now()}
            with open(os.path.join(out_dir(spec), "export.jsonl"), "a") as fh:
                fh.write(json.dumps(rec) + "\n")
            total += rows
            print(f"{path}: {rows:,} rows in {rec['seconds']}s", flush=True)
        print(f"{variant}: {total:,} rows exported" + ("" if total == ROWS else f"  (EXPECTED {ROWS:,})"), flush=True)
        if total != ROWS:
            raise SystemExit("row total does not match the table")


ORDER_CHECK = """SELECT count() AS rows, countIf(Timestamp < prev) AS out_of_order,
       toString(min(Timestamp)) AS first, toString(max(Timestamp)) AS last
FROM (SELECT Timestamp, lagInFrame(Timestamp, 1, Timestamp) OVER (ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS prev FROM {src})"""


def glob_groups(spec, variant, n, k):
    """The n files of a form as up to k globs of neighbouring files, for reading them on k replicas at once."""
    size = -(-n // max(1, k))
    return [f"{spec['prefix']}/{variant}/logs_{variant}_{{{a:02d}..{min(a + size, n) - 1:02d}}}.{spec['ext']}" for a in range(0, n, size)]


def round_trip_statement():
    """The statement of the dataset's SQL files that parses every line back into its 13 values and sums the two
    fingerprints over them, with a place for the source of the lines."""
    import re
    from run_sql_file import parse
    text = dict(parse(os.path.join(ROOT, "sql", "02_unstructured.sql")))["04_round_trip_check"]
    if text.count("FROM bench.logs_unstructured") != 1:
        raise SystemExit("sql/02_unstructured.sql, 04_round_trip_check: the statement does not read bench.logs_unstructured once")
    return re.sub(r"\s*FORMAT\s+\w+\s*$", "", text.strip()).replace("FROM bench.logs_unstructured", "FROM @SRC@")


def parse_lines_back(spec, done, settings):
    """Every line of the line files parsed back into its 13 values, on all replicas at once (each reads a group
    of neighbouring files; the sums of the groups add up modulo 2^64, as sum() over UInt64 does)."""
    statement = round_trip_statement()
    clients = pinned_clients(spec["workers"])
    n = sum(1 for r in done.values() if r["variant"] == "unstructured")
    parts = in_threads(clients, glob_groups(spec, "unstructured", n, len(clients)),
                       lambda c, g: c.rows(statement.replace("@SRC@", stored(spec, g)), settings=settings)[0])
    return {"rows": sum(int(p["rows"]) for p in parts), "unparsed_lines": sum(int(p["unparsed_lines"]) for p in parts),
            "row_fingerprint_sum": sum(int(p["row_fingerprint_sum"]) for p in parts) % 2**64,
            "other_fields_fingerprint_sum": sum(int(p["other_fields_fingerprint_sum"]) for p in parts) % 2**64,
            "statement": "sql/02_unstructured.sql, 04_round_trip_check, over the files", "read_in_groups": len(parts)}


def subset_private(env, spec):
    """A rehearsal set that is the first files of another set: nothing is written to the bucket. The files are read
    on the service this runs against. Their rows must be what the manifest of the whole set says for these files;
    their fingerprints, which nothing recorded before, become the expected values of the rehearsal
    (ingest/manifest_<set>.json). The whole set was verified against the tables; this only makes its first files a set."""
    parent = SETS[spec["subset_of"]]
    with open(manifest_path(parent)) as fh:
        full = json.load(fh)
    mine = [(a, b) for _, a, b in slices(spec)]
    n = len(mine)
    if mine != [(a, b) for _, a, b in slices(parent)][:n]:
        raise SystemExit(f"the slices of the set {spec['out']} are not the first slices of the set {spec['subset_of']}")
    s = {"max_execution_time": 3600, "max_threads": 8, **PROGRESS}
    try:
        sums = in_threads(pinned_clients(2), list(VARIANTS), lambda c, variant: c.rows(
            FINGERPRINT[variant].format(src=stored(spec, glob_of(spec, variant, n))), settings=s)[0])
    except QueryError as exc:
        raise SystemExit("the files could not be read: " + scrub(str(exc), env)[:600]) from None
    files, ok = {}, True
    for variant, got in zip(VARIANTS, sums):
        files[variant] = full["files"][variant][:n]
        want = sum(f["rows"] for f in files[variant])
        same = [f["path"] for f in files[variant]] == [path_of(spec, variant, i) for i in range(n)] and int(got["rows"]) == want
        ok = ok and same
        print(f"{variant}: the first {n} files of the set {spec['subset_of']}: {int(got['rows']):,} rows "
              f"{'==' if same else '!='} {want:,} in its manifest", flush=True)
    st, un = sums
    ok = ok and int(st["rows"]) == int(un["rows"])
    os.makedirs(out_dir(spec), exist_ok=True)
    report = {"verified_at": now(), "set": spec["out"], "subset_of": spec["subset_of"], "files_per_form": n,
              "variants": {v: {"files": [f["path"] for f in files[v]], "published": got} for v, got in zip(VARIANTS, sums)}, "ok": ok}
    with open(os.path.join(out_dir(spec), "verify.json"), "w") as fh:
        json.dump(report, fh, indent=1)
    if not ok:
        raise SystemExit("the first files of the set are not what its manifest describes")
    manifest = {
        "description": f"A rehearsal set: the first {n} files of each form of the set {spec['subset_of']}. Nothing was written for it. "
                       "Rows and fingerprints were taken from the files themselves, on the service of the measurement.",
        "set": spec["out"], "rehearsal": True, "subset_of": spec["subset_of"], "format": full["format"], "compression": full["compression"],
        "access": "private", "bucket": env["GCS_BUCKET"], "prefix": spec["prefix"], "named_collection": COLLECTION,
        "rows": int(st["rows"]), "time_range_utc": [files["structured"][0]["from"], files["structured"][-1]["to"]],
        "fingerprints": {"rows": str(st["rows"]), "row_fingerprint_sum": str(st["row_fingerprint_sum"]),
                         "other_fields_fingerprint_sum": str(st["other_fields_fingerprint_sum"])},
        "line_fingerprint_sum": str(un["line_fingerprint_sum"]),
        "fingerprints_taken_from": "the files, read on the service of the measurement", "fingerprints_taken_at": report["verified_at"],
        "files": files, "total_bytes": {v: sum(f["bytes"] for f in files[v]) for v in files},
        "verified_at": report["verified_at"], "written_at": now(),
    }
    with open(manifest_path(spec), "w") as fh:
        json.dump(manifest, fh, indent=1)
    print(os.path.relpath(manifest_path(spec), REPO), "written:", {v: (len(files[v]), manifest["total_bytes"][v]) for v in files},
          "rows", manifest["rows"])
    print("the files hold exactly the rows the manifest of the whole set gives them")


def verify_private(env, spec):
    """The files of a private set, read through the named collection on the service this runs against: every
    file's row count and time order, and the fingerprints of all files of a form against those of the tables
    taken at export time (tables.json) and, for the full set, against the values dataset.json records."""
    if spec.get("subset_of"):
        return subset_private(env, spec)
    done = done_files(spec)
    with open(os.path.join(out_dir(spec), "tables.json")) as fh:
        tables = json.load(fh)
    clients = pinned_clients(spec["workers"])
    s = {"max_execution_time": 3600, "max_threads": 8, **PROGRESS}
    report = {"verified_at": now(), "bucket": env["GCS_BUCKET"], "access": "private, through the named collection " + COLLECTION,
              "set": spec["out"], "format": spec["format"], "write_settings": spec["settings"],
              "read_on_replicas": [c._target for c in clients], "variants": {}}
    ok = True
    files = sorted(done)
    parsed, parse_error = {}, []
    if VARIANTS["unstructured"].get("built"):
        def parse_back():     # runs next to the checks below: it is the longest of them
            try:
                parsed.update(parse_lines_back(spec, done, s))
            except Exception as exc:   # noqa: BLE001  reported below with the key removed
                parse_error.append(exc)
        parser = threading.Thread(target=parse_back)
        parser.start()
    try:
        # one stream per file, so the rows arrive in file order (see cmd_verify)
        checks = in_threads(clients, files, lambda c, p: c.rows(ORDER_CHECK.format(src=stored(spec, p)), settings={**s, "max_threads": 1})[0])
        sums = in_threads(clients[:2], list(VARIANTS), lambda c, variant: c.rows(FINGERPRINT[variant].format(
            src=stored(spec, glob_of(spec, variant, sum(1 for r in done.values() if r["variant"] == variant)))), settings=s)[0])
        schemas = [clients[0].rows(f"DESCRIBE TABLE {stored(spec, path_of(spec, variant, 0))}") for variant in VARIANTS]
    except QueryError as exc:
        raise SystemExit("verification could not read the files: " + scrub(str(exc), env)[:600]) from None
    by_file = dict(zip(files, checks))
    for variant, published, schema in zip(VARIANTS, sums, schemas):
        per_file, time_order, last_seen = {}, {}, None
        for p in [f for f in files if done[f]["variant"] == variant]:
            r = by_file[p]
            per_file[p] = int(r["rows"])
            time_order[p] = {"first": r["first"], "last": r["last"], "rows_before_their_predecessor": int(r["out_of_order"])}
            if per_file[p] != done[p]["rows"]:
                ok = False
                print(f"ROW COUNT MISMATCH {p}: file {per_file[p]:,}, expected {done[p]['rows']:,}")
            if int(r["out_of_order"]) or (last_seen is not None and r["first"] < last_seen):
                ok = False
                print(f"TIME ORDER BROKEN {p}: {r}")
            last_seen = r["last"]
        table = {k: v for k, v in tables["variants"][variant].items() if k not in ("table", "lines_built_with")}
        expected = {} if spec.get("rehearsal") else EXPECTED[variant]
        same = {k: int(v) for k, v in published.items()} == {k: int(v) for k, v in table.items()} \
            and all(int(published[k]) == int(want) for k, want in expected.items())
        ok = ok and same
        report["variants"][variant] = {"files": len(per_file), "rows_per_file": per_file, "time_order": time_order, "published": published,
                                       "table": table, "table_fingerprints_taken_at": tables["computed_at"], "expected": expected, "identical": same,
                                       "schema_as_read_by_clickhouse": [{"name": c["name"], "type": c["type"]} for c in schema]}
        print(f"{variant}: {len(per_file)} files in time order, files {published} {'==' if same else '!='} table {table}", flush=True)
    if VARIANTS["unstructured"].get("built"):
        parser.join()
        if parse_error:
            raise SystemExit("the lines could not be parsed back: " + scrub(str(parse_error[0]), env)[:600])
        # the lines must hold the records of the typed files, and for the whole dataset those stage 2 recorded for the tables
        typed = report["variants"]["structured"]["published"]
        want = {k: int(typed[k]) for k in ("rows", "row_fingerprint_sum", "other_fields_fingerprint_sum")}
        recorded = {} if spec.get("rehearsal") else (setting("fingerprints.tables", {}) or {}).get("bench.logs_unstructured", {})
        same = parsed["unparsed_lines"] == 0 and all(parsed[k] == v for k, v in want.items()) \
            and all(parsed[k] == int(recorded[k]) for k in want if k in recorded)
        ok = ok and same
        report["variants"]["unstructured"]["lines_parsed_back"] = {**parsed, "typed_files": want, "identical": same,
                                                                   "recorded_for_bench.logs_unstructured": recorded}
        print(f"unstructured: lines parsed back {({k: parsed[k] for k in ('rows', 'unparsed_lines', 'row_fingerprint_sum', 'other_fields_fingerprint_sum')})} "
              f"{'==' if same else '!='} typed files {want}" + (f" and the fingerprints recorded for the tables" if recorded else ""), flush=True)
    report["ok"] = ok
    with open(os.path.join(out_dir(spec), "verify.json"), "w") as fh:
        json.dump(report, fh, indent=1)
    if not ok:
        raise SystemExit("verification FAILED")
    print("the files hold exactly the rows of the tables")


def manifest_path(spec):
    if spec["out"] == "native":
        return os.path.join(ROOT, ING.get("manifest", "ingest/manifest.json"))
    return os.path.join(ROOT, "ingest", f"manifest_{spec['out']}.json")


def gcloud_json(*args):
    import subprocess
    res = subprocess.run(["gcloud", *args, "--format=json"], capture_output=True, text=True)
    if res.returncode != 0:
        raise SystemExit(f"gcloud {' '.join(args[:3])} failed: {res.stderr.strip()[:300]}")
    return json.loads(res.stdout or "[]")


def manifest_private(env, spec):
    """What the ingestion measurement needs to know about a private set: the files with their rows and sizes
    (sizes as gcloud lists the objects), the row total and the fingerprints of the tables. It is written outside
    raw/, so that it travels to the client VM with the code."""
    if spec.get("subset_of"):
        raise SystemExit(f"the manifest of the set {spec['out']} is written by verify: it is the first files of the set {spec['subset_of']}")
    done = done_files(spec)
    with open(os.path.join(out_dir(spec), "tables.json")) as fh:
        tables = json.load(fh)
    listing = [{"name": o["name"], "size": int(o["size"]), "md5_hash": o.get("md5_hash"), "crc32c_hash": o.get("crc32c_hash"),
                "creation_time": o.get("creation_time")}
               for o in gcloud_json("storage", "objects", "list", f"gs://{env['GCS_BUCKET']}/{spec['prefix']}/**")]
    with open(os.path.join(out_dir(spec), "objects.json"), "w") as fh:
        json.dump(listing, fh, indent=1)
    sizes = {o["name"]: {"bytes": o["size"], "md5_base64": o["md5_hash"], "crc32c_base64": o["crc32c_hash"]} for o in listing}
    files = {}
    for variant in VARIANTS:
        files[variant] = [{"path": p, "rows": r["rows"], "from": r["from"], "to": r["to"], **sizes.get(p, {})}
                          for p, r in sorted(done.items()) if r["variant"] == variant]
        if any("bytes" not in f for f in files[variant]):
            raise SystemExit(f"{variant}: an exported file is missing from the object listing")
    extra = sorted(set(sizes) - set(done))
    if extra:
        raise SystemExit(f"objects under {spec['prefix']}/ that the export did not write: {extra[:5]}")
    ver_path, ver = os.path.join(out_dir(spec), "verify.json"), None
    if os.path.exists(ver_path):
        ver = json.load(open(ver_path))
        if not ver.get("ok"):
            raise SystemExit("verify has failed for this set")
    st, un = tables["variants"]["structured"], tables["variants"]["unstructured"]
    sl = slices(spec)
    manifest = {
        "description": "Files of the ingestion measurement: the records as typed columns (structured/) and as one log line per record plus "
                       "its timestamp (unstructured/), written by ClickHouse in the Native format, compressed with zstd, rows in time "
                       f"order, in slices of {spec['slice_seconds']} seconds of Timestamp (UTC). "
                       "Written to the private bucket that the ingestion measurement reads: these copies are not public.",
        "set": spec["out"], "rehearsal": spec["rehearsal"],
        "format": "Native", "compression": "zstd", "access": "private",
        "bucket": env["GCS_BUCKET"], "prefix": spec["prefix"], "named_collection": COLLECTION,
        "rows": int(st["rows"]),
        "time_range_utc": [f"{sl[0][1]:%Y-%m-%d %H:%M:%S}", f"{sl[-1][2]:%Y-%m-%d %H:%M:%S}"],
        "fingerprints": {"rows": str(st["rows"]), "row_fingerprint_sum": str(st["row_fingerprint_sum"]),
                         "other_fields_fingerprint_sum": str(st["other_fields_fingerprint_sum"])},
        "line_fingerprint_sum": str(un["line_fingerprint_sum"]),
        "fingerprints_taken_from": {v: tables["variants"][v]["table"] for v in VARIANTS}, "fingerprints_taken_at": tables["computed_at"],
        "files": files,
        "total_bytes": {v: sum(f["bytes"] for f in files[v]) for v in files},
        "verified_at": ver["verified_at"] if ver else None,
        "written_at": now(),
    }
    if un.get("lines_built_with"):      # the lines were built from the typed columns, and checked by parsing them back
        manifest["lines_built_with"] = un["lines_built_with"]
        back = (ver or {}).get("variants", {}).get("unstructured", {}).get("lines_parsed_back")
        if back:
            manifest["lines_parsed_back"] = {k: str(back[k]) for k in ("rows", "unparsed_lines", "row_fingerprint_sum", "other_fields_fingerprint_sum")}
            manifest["lines_parsed_back"]["identical_to_the_typed_files_and_to_the_recorded_fingerprints"] = back["identical"]
    if int(un["rows"]) != manifest["rows"]:
        raise SystemExit("the two forms do not hold the same number of rows")
    with open(manifest_path(spec), "w") as fh:
        json.dump(manifest, fh, indent=1)
    print(os.path.relpath(manifest_path(spec), REPO), "written:", {v: (len(files[v]), manifest["total_bytes"][v]) for v in files}, "rows", manifest["rows"])


def layout_private(env, spec):
    """Rows per Native block, of the first file of each form, read on the service with one thread (the blocks
    then pass one counter in the order they are stored)."""
    client = pinned()
    out = {"read_at": now(), "read_with": "the service, one thread, through the named collection", "set": spec["out"], "format": spec["format"],
           "unit": "block", "scope": "the first file of each form", "variants": {}}
    for variant, v in VARIANTS.items():
        columns = "Timestamp, Line" if v.get("built") else v["select"]     # what the file holds, not what it was built from
        sql = (f"SELECT sum(r) AS total_rows, count() AS units, min(r) AS min_rows_per_unit, max(r) AS max_rows_per_unit, "
               f"max(b) AS max_unit_uncompressed_bytes FROM (SELECT blockNumber() AS n, count() AS r, sum(byteSize({columns})) AS b "
               f"FROM {stored(spec, path_of(spec, variant, 0))} GROUP BY n)")
        row = {k: int(x) for k, x in client.rows(sql, settings={"max_threads": 1, "max_execution_time": 3600, **PROGRESS})[0].items()}
        row["statement"] = sql
        out["variants"][variant] = row
        print(f"{variant}: {row['total_rows']:,} rows in {row['units']:,} blocks of {row['min_rows_per_unit']:,} to {row['max_rows_per_unit']:,} rows; "
              f"largest {row['max_unit_uncompressed_bytes'] / 2**20:.0f} MiB uncompressed", flush=True)
    with open(os.path.join(out_dir(spec), "layout.json"), "w") as fh:
        json.dump(out, fh, indent=1)


def remove_private(env, spec):
    """Delete the objects of a rehearsal set from the bucket (gcloud, workstation). The full set is never removed here."""
    import subprocess
    if not spec.get("rehearsal"):
        raise SystemExit("only a rehearsal set can be removed")
    if spec.get("subset_of") or any(s["prefix"] == spec["prefix"] and not s["rehearsal"] for s in SETS.values()):
        raise SystemExit(f"the set {spec['out']} shares its objects with a set that is not a rehearsal: nothing is removed")
    before = gcloud_json("storage", "objects", "list", f"gs://{env['GCS_BUCKET']}/{spec['prefix']}/**")
    if before:
        res = subprocess.run(["gcloud", "storage", "rm", "--recursive", f"gs://{env['GCS_BUCKET']}/{spec['prefix']}/"], capture_output=True, text=True)
        if res.returncode != 0:
            raise SystemExit("gcloud storage rm failed: " + res.stderr.strip()[:300])
    res = subprocess.run(["gcloud", "storage", "ls", f"gs://{env['GCS_BUCKET']}/{spec['prefix']}/"], capture_output=True, text=True)
    left = [l for l in res.stdout.splitlines() if l.strip()]
    rec = {"removed_at": now(), "set": spec["out"], "objects_before": len(before), "bytes_before": sum(int(o["size"]) for o in before), "objects_left": len(left)}
    with open(os.path.join(out_dir(spec), "removed.json"), "w") as fh:
        json.dump(rec, fh, indent=1)
    print(rec)


def cmd_verify(env, spec):
    """Read the files anonymously (url(), no key) and compare with the tables and with the known values."""
    if PRIVATE:
        return verify_private(env, spec)
    client = pinned()
    done = done_files(spec)
    report = {"verified_at": now(), "base_url": base_url(env), "set": spec["out"], "format": spec["format"],
              "write_settings": spec["settings"], "variants": {}}
    ok = True
    s = {"max_execution_time": 3600, "max_threads": 8}
    for variant, v in VARIANTS.items():
        files = sorted(p for p, r in done.items() if r["variant"] == variant)
        n = len(files)
        per_file, time_order, last_seen = {}, {}, None
        for p in files:
            # One stream reads one file from start to end, so the rows arrive in file order: count the rows whose
            # timestamp is lower than that of the row before, and keep the first and last timestamp of the file.
            # (The Parquet reader hands out row groups in any order unless told to preserve it; Native has no such setting.)
            r = client.rows(f"""SELECT count() AS rows, countIf(Timestamp < prev) AS out_of_order,
                                       toString(min(Timestamp)) AS first, toString(max(Timestamp)) AS last
                                FROM (SELECT Timestamp, lagInFrame(Timestamp, 1, Timestamp) OVER (ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS prev
                                      FROM url('{base_url(env)}/{p}', '{spec['format']}'))""",
                            settings={**s, "max_threads": 1, "input_format_parquet_preserve_order": 1})[0]
            per_file[p] = int(r["rows"])
            time_order[p] = {"first": r["first"], "last": r["last"], "rows_before_their_predecessor": int(r["out_of_order"])}
            if per_file[p] != done[p]["rows"]:
                ok = False
                print(f"ROW COUNT MISMATCH {p}: file {per_file[p]:,}, expected {done[p]['rows']:,}")
            if int(r["out_of_order"]) or (last_seen is not None and r["first"] < last_seen):
                ok = False
                print(f"TIME ORDER BROKEN {p}: {r}")
            last_seen = r["last"]
        src = f"url('{base_url(env)}/{glob_of(spec, variant, n)}', '{spec['format']}')"
        published = client.rows(FINGERPRINT[variant].format(src=src), settings=s)[0]
        table = client.rows(FINGERPRINT[variant].format(src=v["table"]), settings=s)[0]
        schema = client.rows(f"DESCRIBE TABLE url('{base_url(env)}/{files[0]}', '{spec['format']}')")
        same = published == table and all(int(published[k]) == int(want) for k, want in EXPECTED[variant].items())
        ok = ok and same
        report["variants"][variant] = {"files": n, "rows_per_file": per_file, "time_order": time_order, "published": published, "table": table,
                                       "expected": EXPECTED[variant], "identical": same,
                                       "schema_as_read_by_clickhouse": [{"name": c["name"], "type": c["type"]} for c in schema]}
        print(f"{variant}: {n} files in time order, published {published} {'==' if same else '!='} table {table}", flush=True)
    report["ok"] = ok
    with open(os.path.join(out_dir(spec), "verify.json"), "w") as fh:
        json.dump(report, fh, indent=1)
    if not ok:
        raise SystemExit("verification FAILED")
    print("the files hold exactly the rows of the tables")


def cmd_manifest(env, spec):
    if PRIVATE:
        return manifest_private(env, spec)
    if spec["out"] != "native":
        raise SystemExit("the manifest describes the Native set only")
    ver = json.load(open(os.path.join(out_dir(spec), "verify.json")))
    if not ver.get("ok"):
        raise SystemExit("verify has not passed")
    done = done_files(spec)
    sizes = {}
    listing = os.path.join(out_dir(spec), "objects.json")     # gcloud storage objects list gs://<bucket>/native/** --format=json
    if not os.path.exists(listing):
        raise SystemExit(f"{listing} is missing")
    for o in json.load(open(listing)):
        sizes[o["name"]] = {"bytes": int(o["size"]), "md5_base64": o.get("md5_hash"), "crc32c_base64": o.get("crc32c_hash")}
    files = {}
    for variant in VARIANTS:
        files[variant] = [{"path": p, "rows": r["rows"], "from": r["from"], "to": r["to"], **sizes.get(p, {})}
                          for p, r in sorted(done.items()) if r["variant"] == variant]
        if any("bytes" not in f for f in files[variant]):
            raise SystemExit(f"{variant}: an exported file is missing from the object listing")
    s = ver["variants"]["structured"]["table"]
    manifest = {
        "description": "Dataset of the structured vs unstructured log benchmark: the same 68,049,604 log records as typed columns "
                       "(native/structured/) and as one log line per record plus its timestamp (native/unstructured/). Written by "
                       "ClickHouse in the Native format, compressed with zstd, rows in time order, in 3-hour slices of Timestamp (UTC).",
        "format": "Native",
        "compression": "zstd",
        "base_url": ver["base_url"],
        "rows": ROWS,
        "time_range_utc": ["2026-12-02 02:30:32.000000000", "2026-12-04 02:30:32.972675328"],
        "fingerprints": {"rows": str(s["rows"]), "row_fingerprint_sum": str(s["row_fingerprint_sum"]),
                         "other_fields_fingerprint_sum": str(s["other_fields_fingerprint_sum"])},
        "line_fingerprint_sum": str(ver["variants"]["unstructured"]["table"]["line_fingerprint_sum"]),
        "files": files,
        "total_bytes": {v: sum(f["bytes"] for f in files[v]) for v in files},
        "schema_as_read_by_clickhouse": {v: ver["variants"][v]["schema_as_read_by_clickhouse"] for v in files},
        "verified_at": ver["verified_at"],
        "previous_version": "The Parquet files of version 1 remain under structured/ and unstructured/ of the same bucket; "
                            "versions/v1/reproduce/manifest.json describes them.",
    }
    with open(os.path.join(ROOT, "reproduce", "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=1)
    print("reproduce/manifest.json written:", {v: (len(files[v]), manifest["total_bytes"][v]) for v in files})


def cmd_layout(env, spec):
    """How the files of a set are divided into units a reader has to hold whole: blocks of a Native file, row
    groups of a Parquet file. Read through the public URLs with `clickhouse local` on this machine, so the
    benchmark service is not involved and anyone can repeat it. Result: raw/publish/<set>/layout.json."""
    if PRIVATE:
        return layout_private(env, spec)
    import shutil
    import subprocess
    binary = shutil.which("clickhouse")
    if not binary:
        raise SystemExit("this step runs `clickhouse local`: the clickhouse binary must be on the PATH")

    def local(sql):
        # one thread: the blocks of a file then pass through one counter, in the order they are stored
        res = subprocess.run([binary, "local", "--max_threads", "1", "--query", sql], capture_output=True, text=True)
        if res.returncode:
            raise SystemExit(res.stderr.strip()[-800:])
        return res.stdout.strip()

    out = {"read_at": now(), "read_with": "clickhouse local " + local("SELECT version()"), "base_url": base_url(env),
           "set": spec["out"], "format": spec["format"], "unit": "row group" if spec["format"] == "Parquet" else "block", "variants": {}}
    for variant, v in VARIANTS.items():
        src = f"{base_url(env)}/{glob_of(spec, variant, len(slices()))}"
        if spec["format"] == "Parquet":      # from the footers only
            sql = (f"SELECT count() AS files, sum(num_rows) AS total_rows, sum(num_row_groups) AS units, "
                   f"min(arrayMin(arrayMap(x -> x.num_rows, row_groups))) AS min_rows_per_unit, "
                   f"max(arrayMax(arrayMap(x -> x.num_rows, row_groups))) AS max_rows_per_unit, "
                   f"max(arrayMax(arrayMap(x -> x.total_uncompressed_size, row_groups))) AS max_unit_uncompressed_bytes "
                   f"FROM url('{src}', 'ParquetMetadata')")
        else:                                # the whole set is read: the Native format has no directory of its blocks
            sql = (f"SELECT uniqExact(f) AS files, sum(r) AS total_rows, count() AS units, min(r) AS min_rows_per_unit, "
                   f"max(r) AS max_rows_per_unit, max(b) AS max_unit_uncompressed_bytes "
                   f"FROM (SELECT _file AS f, blockNumber() AS n, count() AS r, sum(byteSize({v['select']})) AS b "
                   f"FROM url('{src}', '{spec['format']}') GROUP BY f, n)")
        row = {k: int(x) for k, x in json.loads(local(sql + " FORMAT JSONEachRow")).items()}
        row["statement"] = sql
        out["variants"][variant] = row
        print(f"{variant}: {row['files']} files, {row['total_rows']:,} rows in {row['units']:,} {out['unit']}s of {row['min_rows_per_unit']:,} to "
              f"{row['max_rows_per_unit']:,} rows; largest {row['max_unit_uncompressed_bytes'] / 2**20:.0f} MiB uncompressed", flush=True)
        if row["total_rows"] != ROWS or row["files"] != len(slices()):
            raise SystemExit(f"{variant}: {row['total_rows']} rows in {row['files']} files, expected {ROWS} in {len(slices())}")
    with open(os.path.join(out_dir(spec), "layout.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    print("written", os.path.join("raw", "publish", spec["out"], "layout.json"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["export", "verify", "manifest", "layout"] + (["remove"] if PRIVATE else []))
    ap.add_argument("--set", choices=list(SETS), default="native")
    args = ap.parse_args()
    env = load_env()
    if PRIVATE:   # the bucket (and the key to scrub from error texts) are in the dataset's own .env, whichever service is addressed
        env = {**env, **{k: v for k, v in load_env(os.path.join(ROOT, ".env")).items() if k.startswith("GCS_")}}
    if "GCS_BUCKET" not in env:
        raise SystemExit("GCS_BUCKET is not set in .env")
    {"export": cmd_export, "verify": cmd_verify, "manifest": cmd_manifest, "layout": cmd_layout,
     "remove": remove_private if PRIVATE else None}[args.cmd](env, SETS[args.set])
