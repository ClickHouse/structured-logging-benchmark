#!/usr/bin/env python3
"""Publish the benchmark dataset as Parquet files in a Google Cloud Storage bucket, written by ClickHouse itself.

This is the exporter of version 1. The current dataset is published as Native files by scripts/export_native.py;
the Parquet files written by this script stay in the bucket, and their records are kept under raw/publish/parquet/
(export.jsonl, verify.json, objects.json, and manifest.json, which is what reproduce/manifest.json was in version 1).

Both representations are exported from the benchmarked tables, in 3-hour slices of `Timestamp`:

    structured/logs_structured_NN.parquet        the 14 typed columns of bench.logs_structured
    unstructured/logs_unstructured_NN.parquet    Timestamp and Line of bench.logs_unstructured

The files are written with the `gcs` table function, which needs an HMAC key of an account that may write to the
bucket. The key is read from .env (GCS_BUCKET, GCS_HMAC_KEY, GCS_HMAC_SECRET), is never printed, and is removed
from any server error text before that text is shown. Reading the published files needs no key.

    export_parquet.py export      write the files (resumable: finished files are listed in raw/publish/parquet/export.jsonl)
    export_parquet.py verify      read every file back through its public https URL; row counts and content
                                  fingerprints must equal those of the benchmarked tables
    export_parquet.py manifest    write raw/publish/parquet/manifest.json (needs `verify` to have passed)
"""
import datetime as dt
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chcloud import load_env  # noqa: E402
from chsql import Client, QueryError, cluster_probe  # noqa: E402

from dataset import EXPECTED_ROWS, MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py
OUT = os.path.join(ROOT, "raw", "publish", "parquet")
SLICE_HOURS = 3
FIRST, LAST = dt.datetime(2026, 12, 2, 0), dt.datetime(2026, 12, 4, 3)      # covers the whole dataset (see methodology.md)
ROWS = EXPECTED_ROWS

STRUCTURED_COLS = ["Timestamp", "ServiceName", "SeverityText", "TraceId", "K8sNamespace", "K8sNodeName", "K8sPodName", "UrlPath",
                   "UserAgent", "HttpMethod", "HttpStatusCode", "DurationMs", "BytesSent", "Body"]
VARIANTS = {
    "structured": {"table": "bench.logs_structured", "select": ", ".join(STRUCTURED_COLS),
                   # the table's sort key first (similar rows next to each other compress better), then enough to make the order stable
                   "order": "ServiceName, SeverityText, Timestamp, TraceId, Body"},
    "unstructured": {"table": "bench.logs_unstructured", "select": "Timestamp, Line", "order": "Timestamp, Line"},
}
PARQUET_SETTINGS = {"output_format_parquet_compression_method": "zstd", "output_format_parquet_string_as_string": 1,
                    "s3_truncate_on_insert": 1, "max_threads": 8, "max_execution_time": 3600}

FINGERPRINT = {
    "structured": """SELECT count() AS rows,
           sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body)) AS row_fingerprint_sum,
           sum(cityHash64(K8sNamespace, K8sNodeName, K8sPodName, HttpMethod, HttpStatusCode, DurationMs, BytesSent,
                          toString(UrlPath), UserAgent)) AS other_fields_fingerprint_sum
    FROM {src}""",
    # the lines themselves: order-independent hash over (Timestamp, Line), compared with the same hash over the table
    "unstructured": "SELECT count() AS rows, sum(cityHash64(Timestamp, Line)) AS line_fingerprint_sum FROM {src}",
}


def slices():
    out, t, i = [], FIRST, 0
    while t < LAST:
        out.append((i, t, t + dt.timedelta(hours=SLICE_HOURS)))
        t += dt.timedelta(hours=SLICE_HOURS)
        i += 1
    return out


def path_of(variant, i):
    return f"{variant}/logs_{variant}_{i:02d}.parquet"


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


def done_files():
    path = os.path.join(OUT, "export.jsonl")
    if not os.path.exists(path):
        return {}
    return {r["path"]: r for r in map(json.loads, open(path))}


def cmd_export(env):
    client = pinned()
    os.makedirs(OUT, exist_ok=True)
    done = done_files()
    for variant, v in VARIANTS.items():
        total = 0
        for i, a, b in slices():
            path = path_of(variant, i)
            where = f"Timestamp >= toDateTime64('{a:%Y-%m-%d %H:%M:%S}', 9, 'UTC') AND Timestamp < toDateTime64('{b:%Y-%m-%d %H:%M:%S}', 9, 'UTC')"
            if path in done:
                total += done[path]["rows"]
                continue
            rows = int(client.scalar(f"SELECT count() FROM {v['table']} WHERE {where}"))
            if rows == 0:
                continue
            sql = (f"INSERT INTO FUNCTION gcs('{base_url(env)}/{path}', '{env['GCS_HMAC_KEY']}', '{env['GCS_HMAC_SECRET']}', 'Parquet') "
                   f"SELECT {v['select']} FROM {v['table']} WHERE {where} ORDER BY {v['order']}")
            t0 = time.time()
            try:
                client.query(sql, settings=PARQUET_SETTINGS, query_id=f"export-{variant}-{i:02d}-{int(t0)}", timeout=3700)
            except QueryError as exc:
                raise SystemExit("export failed for " + path + ": " + scrub(str(exc), env)[:600]) from None
            rec = {"path": path, "variant": variant, "rows": rows, "from": f"{a:%Y-%m-%d %H:%M:%S}", "to": f"{b:%Y-%m-%d %H:%M:%S}",
                   "seconds": round(time.time() - t0, 1), "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            with open(os.path.join(OUT, "export.jsonl"), "a") as fh:
                fh.write(json.dumps(rec) + "\n")
            total += rows
            print(f"{path}: {rows:,} rows in {rec['seconds']}s", flush=True)
        print(f"{variant}: {total:,} rows exported" + ("" if total == ROWS else f"  (EXPECTED {ROWS:,})"), flush=True)
        if total != ROWS:
            raise SystemExit("row total does not match the table")


def cmd_verify(env):
    """Read the published files anonymously (url(), no key) and compare with the tables."""
    client = pinned()
    done = done_files()
    report = {"verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "base_url": base_url(env), "variants": {}}
    ok = True
    for variant, v in VARIANTS.items():
        files = sorted(p for p, r in done.items() if r["variant"] == variant)
        n = len(files)
        glob = f"{base_url(env)}/{variant}/logs_{variant}_{{00..{n - 1:02d}}}.parquet"
        per_file = {}
        for p in files:
            per_file[p] = int(client.scalar(f"SELECT count() FROM url('{base_url(env)}/{p}', 'Parquet')"))
            if per_file[p] != done[p]["rows"]:
                ok = False
                print(f"ROW COUNT MISMATCH {p}: file {per_file[p]:,}, expected {done[p]['rows']:,}")
        s = {"max_execution_time": 3600, "max_threads": 8}
        published = client.rows(FINGERPRINT[variant].format(src=f"url('{glob}', 'Parquet')"), settings=s)[0]
        table = client.rows(FINGERPRINT[variant].format(src=v["table"]), settings=s)[0]
        schema = client.rows(f"DESCRIBE TABLE url('{base_url(env)}/{files[0]}', 'Parquet')")
        same = published == table
        ok = ok and same
        report["variants"][variant] = {"files": n, "rows_per_file": per_file, "published": published, "table": table, "identical": same,
                                       "parquet_schema_as_read_by_clickhouse": [{"name": c["name"], "type": c["type"]} for c in schema]}
        print(f"{variant}: {n} files, published {published} {'==' if same else '!='} table {table}", flush=True)
    report["ok"] = ok
    with open(os.path.join(OUT, "verify.json"), "w") as fh:
        json.dump(report, fh, indent=1)
    if not ok:
        raise SystemExit("verification FAILED")
    print("published files hold exactly the rows of the benchmarked tables")


def cmd_manifest(env):
    ver = json.load(open(os.path.join(OUT, "verify.json")))
    if not ver.get("ok"):
        raise SystemExit("verify has not passed")
    done = done_files()
    sizes = {}
    listing = os.path.join(OUT, "objects.json")     # written by: gcloud storage objects list gs://<bucket>/** --format=json
    if os.path.exists(listing):
        for o in json.load(open(listing)):
            sizes[o["name"]] = {"bytes": int(o["size"]), "md5_base64": o.get("md5_hash"), "crc32c_base64": o.get("crc32c_hash")}
    files = {}
    for variant in VARIANTS:
        files[variant] = [{"path": p, "rows": r["rows"], "from": r["from"], "to": r["to"], **sizes.get(p, {})}
                          for p, r in sorted(done.items()) if r["variant"] == variant]
    s = ver["variants"]["structured"]["table"]
    manifest = {
        "description": "Dataset of the structured vs unstructured log benchmark: the same 68,049,604 log records as typed columns "
                       "(structured/) and as one log line per record plus its timestamp (unstructured/). Written by ClickHouse as "
                       "Parquet (zstd), in 3-hour slices of Timestamp (UTC).",
        "base_url": ver["base_url"],
        "rows": ROWS,
        "time_range_utc": ["2026-12-02 02:30:32.000000000", "2026-12-04 02:30:32.972675328"],
        "fingerprints": {"rows": str(s["rows"]), "row_fingerprint_sum": str(s["row_fingerprint_sum"]),
                         "other_fields_fingerprint_sum": str(s["other_fields_fingerprint_sum"])},
        "line_fingerprint_sum": str(ver["variants"]["unstructured"]["table"]["line_fingerprint_sum"]),
        "files": files,
        "total_bytes": {v: sum(f.get("bytes", 0) for f in files[v]) for v in files},
        "parquet_schema_as_read_by_clickhouse": {v: ver["variants"][v]["parquet_schema_as_read_by_clickhouse"] for v in files},
        "verified_at": ver["verified_at"],
    }
    with open(os.path.join(OUT, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=1)
    print("raw/publish/parquet/manifest.json written:", {v: (len(files[v]), manifest["total_bytes"][v]) for v in files})


if __name__ == "__main__":
    from dataset import setting  # noqa: E402
    if setting("ingest.access") == "private":
        # this exporter writes the Parquet files of version 1 of the default dataset, through public URLs
        raise SystemExit("this dataset has no Parquet files; its files are written by scripts/export_native.py")
    env = load_env()
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if "GCS_BUCKET" not in env:
        raise SystemExit("GCS_BUCKET is not set in .env")
    {"export": cmd_export, "verify": cmd_verify, "manifest": cmd_manifest}.get(cmd, lambda e: sys.exit(__doc__))(env)
