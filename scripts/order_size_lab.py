#!/usr/bin/env python3
"""Control for the table sizes: how much of the size difference between the two tables comes from the sort order.

Builds the structured table exactly as designed (same columns, types, codecs and indexes) but sorted by Timestamp,
which is the order of the unstructured table. It is loaded from the same snapshot with the same insert settings as
bench.logs_structured, merged to one part, and checked to hold the same rows (count and the two fingerprints).
The sizes are then read with table_sizes.py, in the same session, next to the two benchmark tables:

  order_size_lab.py start      start the stopped service, wait until it is ready, check the benchmark tables' rows
  order_size_lab.py build      create, load, merge and check bench_exp.o_structured_by_time
  table_sizes.py --tables bench.logs_unstructured,bench.logs_structured,bench_exp.o_structured_by_time \
                 --out raw/experiments/order_size_lab.json
  order_size_lab.py stop       stop the service again and wait until it is stopped

Writes raw/experiments/order_size_lab_build.json.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chcloud import Cloud, load_env  # noqa: E402
from chsql import Client, cluster_probe  # noqa: E402
from settle import settle  # noqa: E402

from dataset import EXPECTED_ROWS, MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py
TABLE = "bench_exp.o_structured_by_time"
ROWS = EXPECTED_ROWS
MEM_GIB = 32
EXPECTED_FINGERPRINT = ("2253142784097013366", "5274597358233123081")   # raw/load/03_structured_fingerprint.txt
INSERT_SETTINGS = {"parallel_distributed_insert_select": 0, "max_insert_threads": 8}

# sql/03_structured.sql, with one change: the last line.
DDL = f"""CREATE TABLE {TABLE}
(
    `Timestamp`      DateTime64(9, 'UTC')   CODEC(Delta(8), ZSTD(1)),
    `ServiceName`    LowCardinality(String) CODEC(ZSTD(1)),
    `SeverityText`   LowCardinality(String) CODEC(ZSTD(1)),
    `TraceId`        String                 CODEC(ZSTD(1)),
    `K8sNamespace`   LowCardinality(String) CODEC(ZSTD(1)),
    `K8sNodeName`    LowCardinality(String) CODEC(ZSTD(1)),
    `K8sPodName`     LowCardinality(String) CODEC(ZSTD(1)),
    `UrlPath`        LowCardinality(String) CODEC(ZSTD(1)),
    `UserAgent`      LowCardinality(String) CODEC(ZSTD(1)),
    `HttpMethod`     LowCardinality(String) CODEC(ZSTD(1)),
    `HttpStatusCode` UInt16                 CODEC(ZSTD(1)),
    `DurationMs`     UInt32                 CODEC(T64, ZSTD(1)),
    `BytesSent`      UInt64                 CODEC(T64, ZSTD(1)),
    `Body`           String                 CODEC(ZSTD(6)),
    INDEX idx_body Body TYPE text(tokenizer = splitByNonAlpha, preprocessor = lower(Body)),
    INDEX idx_duration DurationMs TYPE minmax GRANULARITY 1,
    INDEX idx_status HttpStatusCode TYPE minmax GRANULARITY 1
)
ENGINE = MergeTree
ORDER BY Timestamp"""

LOAD = f"""INSERT INTO {TABLE}
SELECT Timestamp, ServiceName, SeverityText, TraceId, K8sNamespace, K8sNodeName, K8sPodName, UrlPath, UserAgent,
       HttpMethod, HttpStatusCode, DurationMs, BytesSent, Body
FROM bench.logs_base"""

FINGERPRINT = f"""
SELECT count() AS rows,
       sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body)) AS row_fingerprint_sum,
       sum(cityHash64(K8sNamespace, K8sNodeName, K8sPodName, HttpMethod, HttpStatusCode, DurationMs, BytesSent,
                      toString(UrlPath), UserAgent)) AS other_fields_fingerprint_sum
FROM {TABLE}"""


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def pinned():
    base = Client("BENCH")
    return base.pin(sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))[0])


def start():
    from bench import wait_ready
    cloud, sid, client = Cloud(), load_env()["BENCH_SERVICE_ID"], Client("BENCH")
    state = cloud.state(sid)
    print(f"{now()} state {state}", flush=True)
    if state == "stopped":
        cloud.set_state(sid, "start")
        print(f"{now()} start requested", flush=True)
    cloud.wait_for(sid, "running", timeout=1800, quiet=True)
    replicas, waited = wait_ready(cloud, client, sid, MEM_GIB)
    print(f"{now()} ready: {[(r['replica'], r['version']) for r in replicas]}", flush=True)
    c = pinned()
    for table in ("bench.logs_structured", "bench.logs_unstructured"):
        db, name = table.split(".")
        n = int(c.scalar(f"SELECT sum(rows) FROM system.parts WHERE database = '{db}' AND table = '{name}' AND active"))
        print(f"  {table}: {n} rows {'ok' if n == ROWS else 'MISMATCH'}", flush=True)
        if n != ROWS:
            raise SystemExit(1)


def build():
    c = pinned()
    rec = {"table": TABLE, "ddl": DDL, "load": LOAD, "insert_settings": INSERT_SETTINGS, "started_at": now(), "replica": c._target}
    c.query(f"DROP TABLE IF EXISTS {TABLE} SYNC")
    c.query(DDL)
    qid = f"order-size-lab-insert-{int(time.time())}"
    t0 = time.time()
    c.query(LOAD, settings={**INSERT_SETTINGS, "send_progress_in_http_headers": 1, "http_headers_progress_interval_ms": 10000},
            query_id=qid, timeout=7200)
    rec["insert_query_id"], rec["insert_client_s"] = qid, round(time.time() - t0, 1)
    print(f"{now()} inserted in {rec['insert_client_s']}s", flush=True)
    rec["settle"] = settle(c, TABLE, ROWS)
    print(f"{now()} one part after {rec['settle']['waited_s']}s", flush=True)
    fp = c.rows(FINGERPRINT)[0]
    rec["fingerprint"] = fp
    rec["fingerprint_matches_snapshot"] = (str(fp["row_fingerprint_sum"]), str(fp["other_fields_fingerprint_sum"])) == EXPECTED_FINGERPRINT
    rec["finished_at"] = now()
    with open(os.path.join(ROOT, "raw", "experiments", "order_size_lab_build.json"), "w") as fh:
        json.dump(rec, fh, indent=1)
    print(f"rows {fp['rows']}, fingerprint matches the snapshot: {rec['fingerprint_matches_snapshot']}", flush=True)
    if int(fp["rows"]) != ROWS or not rec["fingerprint_matches_snapshot"]:
        raise SystemExit(1)


def stop():
    cloud, sid = Cloud(), load_env()["BENCH_SERVICE_ID"]
    print(f"{now()} state {cloud.state(sid)}", flush=True)
    cloud.set_state(sid, "stop")
    print(f"{now()} stop requested", flush=True)
    state, secs, _ = cloud.wait_for(sid, "stopped", timeout=1800, quiet=True)
    print(f"{now()} {state} after {secs:.0f}s", flush=True)


def drop():
    pinned().query(f"DROP TABLE IF EXISTS {TABLE} SYNC")
    print("dropped", TABLE)


if __name__ == "__main__":
    {"start": start, "build": build, "stop": stop, "drop": drop}[sys.argv[1]]()
