#!/usr/bin/env python3
"""Phase 1: measure how ClickHouse Cloud service lifecycle operations behave.

For each operation (stop, start, resize, delete) this polls BOTH the control-plane
state and a SQL probe on the service, so we learn (a) which API states appear,
(b) whether API 'running' is enough to call the service ready, and (c) how a
resize becomes visible. Samples are written to raw/api/lifecycle_<prefix>.jsonl.

Usage: lifecycle_probe.py <ENV_PREFIX> <step> [args]
  steps: stop | start | scale <memGb> | delete | cachetest-load | cachetest-read <label>
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chcloud import Cloud, load_env  # noqa: E402
from chsql import Client, QueryError, probe  # noqa: E402

from dataset import REPO, ROOT  # noqa: E402,F401  dataset folder and repository top, see dataset.py


def log(prefix, record):
    path = os.path.join(ROOT, "raw", "api", f"lifecycle_{prefix.lower()}.jsonl")
    with open(path, "a") as fh:
        fh.write(json.dumps(record) + "\n")


def watch(prefix, cloud, client, service_id, step, done, timeout=1800, settle=60, poll=4):
    """Poll API state + SQL probe until done(sample) holds for `settle` seconds."""
    started, last_key, ok_since = time.time(), None, None
    while True:
        try:
            svc = cloud.get(service_id)
            api = {"state": svc["state"], "mem": svc.get("minReplicaMemoryGb"), "replicas": svc.get("numReplicas")}
        except Exception as exc:
            api = {"state": f"<{str(exc)[:60]}>"}
        sql = probe(client) if api["state"] not in ("stopped", "terminated") else {"error": "not probed (stopped)"}
        t = round(time.time() - started, 1)
        sample = {"step": step, "t": t, "wall": time.strftime("%H:%M:%S"), "api": api, "sql": sql}
        key = (api.get("state"), sql.get("host"), sql.get("cgroup_mem_bytes"), sql.get("cgroup_cpu"),
               bool(sql.get("error")), sql.get("replicas_in_cluster"))
        if key != last_key:
            shown = (f"host={sql['host'][-12:]} uptime={sql['uptime_s']}s mem={int(sql['cgroup_mem_bytes']) / 2**30:.0f}GiB "
                     f"cpu={sql['cgroup_cpu']} max_threads={sql['max_threads']} replicas={sql['replicas_in_cluster']}"
                     if "host" in sql else f"sql: {sql['error'][:70]}")
            print(f"  +{t:7.1f}s api={api.get('state'):<14} {shown}", flush=True)
            log(prefix, sample)
            last_key = key
        if done(sample):
            ok_since = ok_since or time.time()
            if time.time() - ok_since >= settle:
                log(prefix, {**sample, "note": f"condition held for {settle}s"})
                return sample, time.time() - started - settle
        else:
            ok_since = None
        if time.time() - started > timeout:
            raise TimeoutError(f"{step}: condition not reached in {timeout}s")
        time.sleep(poll)


def main():
    prefix, step = sys.argv[1], sys.argv[2]
    env = load_env()
    cloud, client = Cloud(env), Client(prefix, env)
    sid = env[f"{prefix}_SERVICE_ID"]

    if step == "stop":
        print(f"[{prefix}] PATCH state stop")
        cloud.set_state(sid, "stop")
        _, secs = watch(prefix, cloud, client, sid, "stop", lambda s: s["api"]["state"] == "stopped", settle=0)
        print(f"  -> API reported 'stopped' after {secs:.0f}s")
    elif step == "start":
        print(f"[{prefix}] PATCH state start")
        cloud.set_state(sid, "start")
        _, secs = watch(prefix, cloud, client, sid, "start",
                        lambda s: s["api"]["state"] == "running" and "host" in s["sql"]
                        and int(s["sql"].get("replicas_in_cluster", 0)) == 1, settle=90)
        print(f"  -> API 'running', SQL probe answering, 1 replica listed (then stable for 90s) after {secs:.0f}s")
    elif step == "scale":
        mem = int(sys.argv[3])
        print(f"[{prefix}] PATCH replicaScaling min=max={mem} GiB")
        cloud.scale(sid, mem)
        want = mem * 2**30
        _, secs = watch(prefix, cloud, client, sid, f"scale->{mem}",
                        lambda s: s["api"]["state"] == "running" and int(s["sql"].get("cgroup_mem_bytes", 0)) == want
                        and int(s["sql"].get("replicas_in_cluster", 0)) == 1, settle=90)
        print(f"  -> server reports {mem} GiB cgroup limit and 1 replica (then stable for 90s) after {secs:.0f}s")
    elif step == "delete":
        print(f"[{prefix}] DELETE service")
        status, payload = cloud.call("DELETE", cloud.svc_path(sid))
        print(f"  DELETE -> HTTP {status} {json.dumps(payload)[:200]}")
        started = time.time()
        while time.time() - started < 900:
            code, body = cloud.call("GET", cloud.svc_path(sid), audit=False)
            state = body.get("result", {}).get("state") if code == 200 else None
            print(f"  +{time.time() - started:6.1f}s GET -> HTTP {code} state={state}", flush=True)
            log(prefix, {"step": "delete", "t": round(time.time() - started, 1), "http": code, "state": state})
            if code == 404:
                break
            time.sleep(10)
        _, listing = cloud.call("GET", cloud.svc_path(), audit=False)
        print(f"  still listed in organization: {any(s['id'] == sid for s in listing.get('result', []))}")
    elif step == "cachetest-load":
        client.query("CREATE TABLE IF NOT EXISTS default.cache_probe (id UInt64, s String) ENGINE = MergeTree ORDER BY id")
        client.query("TRUNCATE TABLE default.cache_probe")
        client.query("INSERT INTO default.cache_probe SELECT number, toString(cityHash64(number)) || toString(sipHash64(number)) "
                     "FROM numbers(60000000)", timeout=1800)
        client.query("OPTIMIZE TABLE default.cache_probe FINAL", timeout=1800)
        print(client.query("SELECT count() AS parts, sum(rows) AS rows, formatReadableSize(sum(bytes_on_disk)) AS on_disk "
                           "FROM system.parts WHERE table = 'cache_probe' AND active FORMAT Vertical")["text"])
    elif step == "cachetest-read":
        label = sys.argv[3]
        state_sql = ("SELECT hostName() AS host, uptime() AS uptime_s, "
                     "(SELECT sum(size) FROM system.filesystem_cache) AS fs_cache_bytes, "
                     "(SELECT count() FROM system.filesystem_cache) AS fs_cache_segments, "
                     "(SELECT value FROM system.asynchronous_metrics WHERE metric = 'MarkCacheBytes') AS mark_cache_bytes, "
                     "(SELECT value FROM system.asynchronous_metrics WHERE metric = 'OSMemoryCached') AS os_cached_bytes, "
                     "(SELECT value FROM system.asynchronous_metrics WHERE metric = 'CGroupMemoryUsed') AS cgroup_used_bytes")
        before = client.rows(state_sql)[0]
        print(f"  [{label}] before query: {json.dumps(before)}")
        result = {"label": label, "before": before, "runs": []}
        for i in (1, 2, 3):
            qid = f"cacheprobe-{label}-{int(time.time())}-{i}"
            out = client.query("SELECT sum(length(s)), max(id) FROM default.cache_probe FORMAT Null",
                               settings={"use_query_cache": 0, "use_query_condition_cache": 0}, query_id=qid)
            client.query("SYSTEM FLUSH LOGS ON CLUSTER default")
            row = client.rows(f"""
                SELECT hostname AS ran_on, query_duration_ms AS ms, read_rows, read_bytes,
                       ProfileEvents['CachedReadBufferReadFromCacheBytes'] AS from_fs_cache_bytes,
                       ProfileEvents['CachedReadBufferReadFromSourceBytes'] AS from_object_storage_bytes,
                       ProfileEvents['ReadBufferFromS3Bytes'] AS s3_bytes,
                       ProfileEvents['MarkCacheMisses'] AS mark_cache_misses,
                       ProfileEvents['MarkCacheHits'] AS mark_cache_hits,
                       ProfileEvents['OSReadBytes'] AS os_read_bytes,
                       ProfileEvents['OSReadChars'] AS os_read_chars
                FROM clusterAllReplicas('default', system.query_log) WHERE query_id = '{qid}' AND type = 'QueryFinish' AND event_date >= yesterday()""")
            row = row[0] if row else {"missing": True}
            row["client_s"] = round(out["elapsed_s"], 3)
            result["runs"].append(row)
            print(f"  [{label}] run {i}: {json.dumps(row)}")
        result["after"] = client.rows(state_sql)[0]
        print(f"  [{label}] after queries: {json.dumps(result['after'])}")
        log(prefix, {"step": "cachetest", **result})
    else:
        sys.exit(f"unknown step {step}")


if __name__ == "__main__":
    try:
        main()
    except QueryError as exc:
        sys.exit(f"QUERY ERROR: {exc}")
