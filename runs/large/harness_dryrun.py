#!/usr/bin/env python3
"""Dry run of the measurement harness for the DEFAULT dataset, without connecting to anything.

The harness (scripts/bench.py, scripts/snapshot_config.py) was changed for the large run, whose service reads
table data another way (runs/large/methodology.md). For the default dataset it must do exactly what it did. This
script shows what the harness would send: it imports bench.py and its companions from a scripts folder, replaces
the HTTP layer of chsql.Client and the control-plane call of chcloud.Cloud by recorders with canned answers, and
runs
  - bench.py resize --size 16
  - bench.py run --size 16 --tag sweep --reps structured --clear-caches --queries q01,q02
  - bench.py resize --size 32
  - bench.py run --size 32 --tag baseline --clear-caches --queries q01,q02,q05
  - bench.py run --size 32 --tag hot --no-restart --queries q03
  - bench.py counts
in a temporary dataset root (a copy of the default dataset's queries/ and an invented .env). The output holds
every statement with its settings and the replica it is sent to, every control-plane call, everything printed and
every file written, with times and time stamps normalised. Two versions of the scripts do the same for the
default dataset if their outputs are equal.

runs/large/raw/harness_test/default_dataset_dry_run.json is the output of the scripts as they were before the
change (2026-12-04). To check the scripts as they are now, from the top of the repository:

    python3 runs/large/harness_dryrun.py scripts . /tmp/dry_run.json runs/large/raw/harness_test/default_dataset_dry_run.json

It prints IDENTICAL or DIFFERENT (exit code 1). DRY_PROTOCOL=distributed adds the protocol block of the large
run to the temporary dataset, to see what changes when it is switched on (not comparable with the kept file).
DRY_SESSION_SETTING=name=value adds one more session at the end, started with --setting name=value
(bench.py run --size 32 --tag control --clear-caches --queries q01 --setting name=value), to see what such a
session sends and records; everything before it is the dry run without the variable.

Usage: harness_dryrun.py <scripts dir> <repository top, for queries/> <out.json> [<expected.json>]
"""
import io
import json
import os
import re
import shutil
import sys
import tempfile
from contextlib import redirect_stdout

if len(sys.argv) < 4:
    sys.exit(__doc__)
scripts, repo, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
expected = sys.argv[4] if len(sys.argv) > 4 else None
sys.path.insert(0, os.path.abspath(scripts))
os.environ.pop("BENCH_DATASET", None)

tmp = tempfile.mkdtemp(prefix="dryrun_")
shutil.copytree(os.path.join(repo, "queries"), os.path.join(tmp, "queries"))
with open(os.path.join(tmp, ".env"), "w") as fh:
    fh.write("CHC_API=https://control.invalid/v1\nCHC_KEY_ID=k\nCHC_KEY_SECRET=s\nCHC_ORG_ID=org\nCLIENT_IP=192.0.2.1\n"
             "BENCH_SERVICE_ID=svc\nBENCH_HOST=bench.invalid\nBENCH_USER=default\nBENCH_PASSWORD=p\n")

if os.environ.get("DRY_PROTOCOL") == "distributed":      # sensitivity check: the same dry run with the large run's protocol block
    with open(os.path.join(tmp, "dataset.json"), "w") as fh:
        json.dump({"protocol": {"read_path": "distributed_cache", "cold_run_settings": {"force_read_through_distributed_cache": 0},
                                "readiness_requires_one_version": False}}, fh)
import dataset  # noqa: E402
dataset.ROOT = tmp
dataset.REPO = tmp
dataset._CONFIG = None        # dataset.json is looked up again, in the temporary root
import time  # noqa: E402
time.sleep = lambda s: None
import chcloud  # noqa: E402
chcloud.ENV_PATH = os.path.join(tmp, ".env")
chcloud.AUDIT_PATH = os.path.join(tmp, "raw", "api", "calls.jsonl")
import chsql  # noqa: E402

CALLS = []
STATE = {"svc": "running", "mem": 32, "ran_on": {}}
REPLICAS = [("b41xhbg", "26.4.1.2509"), ("zq4czmt", "26.4.1.2509"), ("vb0c1tk", "26.6.1.512")]


def host(rep):
    return f"c-fake-xx-00-server-{rep}-0.c-fake-xx-00-server-headless.ns-fake.svc.cluster.local"


def jrows(rows):
    return "".join(json.dumps(r) + "\n" for r in rows)


def fake_query(self, sql, settings=None, query_id=None, timeout=3600, fmt=None):
    params = {**self._defaults, **(settings or {})}
    CALLS.append({"kind": "sql", "target": self._target, "sql": sql, "settings": {k: params[k] for k in sorted(params)},
                  "query_id": re.sub(r"\d{8}T\d{6}", "STAMP", query_id) if query_id else None, "fmt": fmt, "timeout": timeout})
    text = ""
    if "system.one" in sql and "clusterAllReplicas" in sql:
        text = jrows([{"host": host(r), "uptime_s": 40, "version": v, "cgroup_mem_bytes": STATE["mem"] * 2**30, "cgroup_cpu": STATE["mem"] / 4,
                       "merges": 0, "mutations": 0} for r, v in REPLICAS])
    elif "FROM clusterAllReplicas('default', system.query_log)" in sql:
        ids = re.findall(r"'(bench-[^']+)'", sql)
        text = jrows([{"query_id": i, "type": "QueryFinish", "host": host(STATE["ran_on"].get(i, "?")), "started_at": "x", "query_duration_ms": 12,
                       "read_rows": 1, "read_bytes": 2, "result_rows": 1, "result_bytes": 3, "memory_usage": 4, "peak_threads_usage": 5,
                       "exception_code": 0, "exception": "", "query_cache_usage": "None", "columns": [], "tables": [], "used_functions": [],
                       "profile_events": {"ReadCompressedBytes": 7, "S3GetObject": 1}, "settings_changed": {"max_parallel_replicas": "1"}} for i in ids])
    elif sql.rstrip().endswith("FORMAT JSONCompact"):
        STATE["ran_on"][query_id] = self._target
        text = json.dumps({"meta": [{"name": "c", "type": "UInt64"}], "data": [[1]]})
    elif "system.filesystem_cache GROUP BY cache_path" in sql or "system.metrics" in sql and "mapFromArrays" in sql:
        text = jrows([{"host": host(self._target or "b41xhbg"), "uptime_s": 41, "fs_cache_bytes": 1048576, "fs_cache_segments": 2, "mark_cache_bytes": 0,
                       "index_mark_cache_bytes": 0, "primary_index_cache_bytes": 0, "query_condition_cache_bytes": 0, "query_condition_cache_entries": 0,
                       "text_index_cache_bytes": 0, "uncompressed_cache_bytes": 0, "query_result_cache_entries": 0, "cgroup_memory_used_bytes": 9,
                       "primary_key_bytes_in_memory": 0, "running_merges": 0, "running_queries": 1, "page_cache_bytes": 0, "page_cache_cells": 0,
                       "running_mutations": 0, "cache_servers_registered": 0, "cache_servers_in_zone": 0}])
    elif "system.distributed_cache_registry" in sql:
        text = jrows([{"zone": "zone-" + (self._target or "x")[:1]}])
    elif sql.startswith("SELECT count() FROM "):
        text = "68049604\n"
    elif "SELECT sum(rows) FROM system.parts" in sql:
        text = "68049604\n"
    elif "SELECT name, value FROM system.settings" in sql:
        text = jrows([{"name": "max_threads", "value": "8"}])
    elif "getSetting('max_threads')" in sql:
        text = jrows([{"host": host(self._target or "b41xhbg"), "uptime_s": 40, "version": dict(REPLICAS).get(self._target, "26.4.1.2509"), "max_threads": 8,
                       "cgroup_mem_bytes": STATE["mem"] * 2**30, "cgroup_cpu": STATE["mem"] / 4, "replicas_in_cluster": 3}])
    elif "FROM system.asynchronous_metrics WHERE metric IN" in sql or "FROM system.metrics WHERE metric IN" in sql:
        text = jrows([{"metric": "CGroupMaxCPU", "value": 8}])
    elif "FROM system.server_settings" in sql:
        text = jrows([{"name": "mark_cache_size", "value": "1"}])
    elif "SELECT name, value, changed FROM system.settings" in sql:
        text = jrows([{"name": "max_threads", "value": "8", "changed": 0}])
    elif "system.filesystem_cache_settings" in sql:
        text = jrows([{"cache_name": "c", "max_size": 1, "current_size": 0, "cache_on_write_operations": 1}])
    elif sql.startswith("SYSTEM "):
        if sql.startswith("SYSTEM DROP MMAP"):      # one statement the fake server rejects in its DROP spelling
            raise chsql.QueryError("Code: 62. Syntax error (fake)", 400, 0.01)
        text = ""
    else:
        raise RuntimeError("dry run: no canned answer for: " + sql[:200])
    return {"text": text, "elapsed_s": 0.5, "summary": {}, "query_id": query_id}


chsql.Client.query = fake_query


def fake_call(self, method, path, body=None, audit=True, timeout=120):
    CALLS.append({"kind": "api", "method": method, "path": path, "body": body, "audit": audit})
    if method == "PATCH" and path.endswith("/state"):
        STATE["svc"] = "stopped" if body["command"] == "stop" else "running"
        return 200, {"result": {"state": STATE["svc"]}}
    if method == "PATCH" and path.endswith("/replicaScaling"):
        STATE["mem"] = body["minReplicaMemoryGb"]
        return 200, {"result": {"minReplicaMemoryGb": STATE["mem"], "maxReplicaMemoryGb": STATE["mem"], "numReplicas": 3, "idleScaling": False}}
    return 200, {"result": {"id": "svc", "name": "fake", "state": STATE["svc"], "provider": "aws", "region": "us-east-1",
                            "minReplicaMemoryGb": STATE["mem"], "maxReplicaMemoryGb": STATE["mem"], "numReplicas": 3}}


chcloud.Cloud.call = fake_call

import bench  # noqa: E402

buf = io.StringIO()
COMMANDS = [["resize", "--size", "16"],
            ["run", "--size", "16", "--tag", "sweep", "--reps", "structured", "--clear-caches", "--queries", "q01,q02"],
            ["resize", "--size", "32"],
            ["run", "--size", "32", "--tag", "baseline", "--clear-caches", "--queries", "q01,q02,q05"],
            ["run", "--size", "32", "--tag", "hot", "--no-restart", "--queries", "q03"],
            ["counts"]]
if os.environ.get("DRY_SESSION_SETTING"):
    COMMANDS.append(["run", "--size", "32", "--tag", "control", "--clear-caches", "--queries", "q01",
                     "--setting", os.environ["DRY_SESSION_SETTING"]])
with redirect_stdout(buf):
    for argv in COMMANDS:
        CALLS.append({"kind": "command", "argv": argv})
        sys.argv = ["bench.py"] + argv
        bench.main()


def norm(text):
    text = re.sub(r"\d{8}T\d{6}", "STAMP", text)
    text = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", "TIME", text)
    text = re.sub(r"\[\d{2}:\d{2}:\d{2}\]", "[CLOCK]", text)
    text = re.sub(r'("(?:stop_s|start_to_api_running_s|api_running_to_ready_s|total_s|elapsed_s)": )[0-9.]+', r"\g<1>0", text)
    text = re.sub(r"(stop |start |ready \+|in )[0-9.]+s", r"\g<1>0s", text)
    return text.replace(tmp, "<root>")


files = {}
for base, _, names in os.walk(tmp):
    for n in sorted(names):
        p = os.path.join(base, n)
        rel = os.path.relpath(p, tmp)
        if rel.startswith("queries") or rel == ".env":
            continue
        files[rel] = norm(open(p).read())
result = {"calls": json.loads(norm(json.dumps(CALLS))), "stdout": norm(buf.getvalue()), "files": dict(sorted(files.items()))}
with open(out_path, "w") as fh:
    json.dump(result, fh, indent=1, sort_keys=True)
shutil.rmtree(tmp)
print(f"{len(CALLS)} calls ({sum(1 for c in CALLS if c['kind'] == 'sql')} statements, {sum(1 for c in CALLS if c['kind'] == 'api')} control-plane calls), "
      f"{len(files)} files written, {len(buf.getvalue().splitlines())} lines printed")
if expected:
    same = open(out_path).read() == open(expected).read()
    print("IDENTICAL to" if same else "DIFFERENT from", expected)
    sys.exit(0 if same else 1)
