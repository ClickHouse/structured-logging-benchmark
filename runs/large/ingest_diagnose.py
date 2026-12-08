#!/usr/bin/env python3
"""Large run, ingestion measurement: a read-only look at how the statements of the measurement ran.

Why it exists. In the first attempt of the measurement (2026-12-04) the structured insert wrote one part at a
time where the unstructured insert wrote four. This script collects what tells the possible causes apart: the
state of the replicas, the threads and settings of the finished and the running statements, what the server
logged for them, the pipeline the server builds for each statement (EXPLAIN PIPELINE, nothing is executed),
the settings that can limit the threads of an insert, and the CPU samples of the statements.

Every statement reads system tables or explains a statement without running it. Each one is recorded with its
time, the replica it was sent to and how long it took (raw/ingest_diagnosis/<name>.jsonl), so that the series of
a case that was running at that time can be read with it in mind. Statements go to a replica that is not
inserting; the logs of the inserting replica are read through clusterAllReplicas.

Usage: BENCH_DATASET=large BENCH_ENV_FILE=<dataset>/ingest/.env python3 runs/large/ingest_diagnose.py <name> [part ...]
       parts: state processes querylog settings explain textlog trace (default: all)
       EXPLAIN_ON=<replica,replica>   replicas for the explain part (default: those that are not inserting)
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
from chcloud import load_env  # noqa: E402
from chsql import Client, QueryError, cluster_probe, short_host  # noqa: E402
from dataset import ROOT  # noqa: E402
import ingest_test  # noqa: E402

OUT = os.path.join(ROOT, "raw", "ingest_diagnosis")
SECRETS = [v for k, v in load_env(os.path.join(ROOT, ".env")).items() if k in ("GCS_HMAC_KEY", "GCS_HMAC_SECRET") and len(v) >= 8]
IDS = "query_id LIKE 'ingest-native-%'"
SINCE = "event_date >= today() - 1"


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def scrub(text):
    for s in SECRETS:
        if s in text:
            print("!!! THE KEY APPEARED IN AN ANSWER OF THE SERVER; it is removed from the record", flush=True)
            text = text.replace(s, "***")
    return text


class Recorder:
    def __init__(self, name):
        os.makedirs(OUT, exist_ok=True)
        self.path = os.path.join(OUT, name + ".jsonl")

    def run(self, client, label, sql, settings=None, raw=False):
        """One statement. Returns its rows (or its text when raw), None on an error; either way it is recorded."""
        rec = {"at": now(), "replica": client._target, "label": label, "statement": sql, "settings": settings or {}}
        t0 = time.time()
        try:
            if raw:
                out = scrub(client.query(sql, settings=settings, fmt="TSVRaw", timeout=120)["text"])
                rec["text"] = out
            else:
                out = json.loads(scrub(json.dumps(client.rows(sql, settings=settings, timeout=120))))
                for r in out:
                    if "host" in r:
                        r["replica"] = short_host(r.pop("host"))
                rec["rows"] = out
        except QueryError as exc:
            out = None
            rec["error"] = scrub(str(exc))[:1500]
            print(f"  {label}: ERROR {rec['error'][:300]}", flush=True)
        rec["seconds"] = round(time.time() - t0, 3)
        with open(self.path, "a") as fh:
            fh.write(json.dumps(rec) + "\n")
        return out


def part_state(rec, obs):
    rows = rec.run(obs, "state: metrics", """
SELECT hostName() AS host, metric, value FROM clusterAllReplicas('default', system.metrics)
WHERE metric IN ('MemoryTracking', 'Query', 'Merge', 'QueryThread', 'QueryPipelineExecutorThreadsActive', 'BackgroundMergesAndMutationsPoolTask')
   OR metric ILIKE '%PageCache%' OR metric ILIKE 'ConcurrencyControl%'
ORDER BY host, metric""") or []
    rows += rec.run(obs, "state: asynchronous metrics", """
SELECT hostName() AS host, metric, value FROM clusterAllReplicas('default', system.asynchronous_metrics)
WHERE metric IN ('MemoryResident', 'CGroupMemoryUsed', 'CGroupMemoryTotal', 'CGroupMaxCPU', 'OSMemoryAvailable', 'OSMemoryCached',
                 'OSMemoryFreeWithoutCached', 'LoadAverage1', 'jemalloc.allocated', 'jemalloc.resident')
   OR metric ILIKE '%PageCache%'
ORDER BY host, metric""") or []
    by = {}
    for r in rows:
        by.setdefault(r["replica"], {})[r["metric"]] = float(r["value"])
    for replica, m in sorted(by.items()):
        gib = {k: round(v / 2**30, 2) for k, v in m.items() if v >= 2**20 and ("Memory" in k or "Bytes" in k or "jemalloc" in k or "PageCache" in k)}
        other = {k: round(v, 1) for k, v in m.items() if k not in gib}
        print(f"  {replica}: GiB {gib}\n      {other}", flush=True)


def part_processes(rec, obs):
    rows = rec.run(obs, "processes: statements of the measurement that are running", """
SELECT * FROM clusterAllReplicas('default', system.processes) WHERE query_id LIKE 'ingest-%'""") or []
    for r in rows:
        pe = r.get("ProfileEvents", {})
        print(f"  {r['query_id']} on {short_host(r.get('hostName()', '') or r.get('replica', ''))}: {float(r['elapsed']):.0f} s, read {int(r['read_rows']):,}, "
              f"written {int(r['written_rows']):,}, memory {int(r['memory_usage']) / 2**30:.2f} GiB, threads listed {len(r.get('thread_ids', []))}, "
              f"peak threads {r.get('peak_threads_usage')}, cpu {int(pe.get('OSCPUVirtualTimeMicroseconds', 0)) / 1e6:.0f} s, "
              f"blocks written {pe.get('MergeTreeDataWriterBlocks')}, slots acquired {pe.get('ConcurrencyControlSlotsAcquired')}", flush=True)
    return rows


def part_querylog(rec, obs):
    rows = rec.run(obs, "query_log: the statements of the measurement", f"""
SELECT hostName() AS host, query_id, toString(type) AS type, toString(query_start_time) AS started, query_duration_ms,
       length(thread_ids) AS threads_total, peak_threads_usage, memory_usage, read_rows, written_rows,
       ProfileEvents['OSCPUVirtualTimeMicroseconds'] AS cpu_us, ProfileEvents['OSCPUWaitMicroseconds'] AS cpu_wait_us,
       ProfileEvents['RealTimeMicroseconds'] AS real_us, ProfileEvents['MergeTreeDataWriterBlocks'] AS blocks_written,
       mapFilter((k, v) -> k LIKE 'ConcurrencyControl%', ProfileEvents) AS concurrency_control,
       Settings AS settings
FROM clusterAllReplicas('default', system.query_log)
WHERE {SINCE} AND {IDS} AND type != 'QueryStart'
ORDER BY query_start_time""") or []
    for r in rows:
        d = max(1, int(r["query_duration_ms"])) / 1000
        print(f"  {r['query_id']} [{r['type']}] {d:.1f} s, cores {int(r['cpu_us']) / 1e6 / d:.2f}, threads in all {r['threads_total']}, "
              f"peak threads {r['peak_threads_usage']}, cpu wait {int(r['cpu_wait_us']) / 1e6:.0f} s, blocks {r['blocks_written']}, "
              f"{r['concurrency_control']}", flush=True)
    sets = {json.dumps(r["settings"], sort_keys=True) for r in rows}
    print(f"  distinct settings maps among them: {len(sets)}", flush=True)
    for r in rows:
        print(f"    {r['query_id']}: {r['settings']}", flush=True)
    return rows


def part_settings(rec, obs):
    names = ("max_threads", "max_insert_threads", "use_concurrency_control", "max_insert_delayed_streams_for_parallel_write",
             "max_download_threads", "max_download_buffer_size", "max_parsing_threads", "input_format_parallel_parsing",
             "max_streams_to_max_threads_ratio", "max_block_size", "min_insert_block_size_rows", "min_insert_block_size_bytes",
             "parallel_distributed_insert_select", "optimize_trivial_insert_select", "max_memory_usage", "max_memory_usage_for_user",
             "memory_overcommit_ratio_denominator", "enable_parallel_blocks_marshalling", "parallel_view_processing")
    quoted = ", ".join(f"'{n}'" for n in names)
    for label, sql in (
        ("settings: the two limits of threads by free memory", "SELECT name, value, changed, `default` FROM system.settings WHERE name LIKE '%min_free_memory_per_thread%' ORDER BY name"),
        ("settings: session values", f"SELECT name, value, changed, `default` FROM system.settings WHERE name IN ({quoted}) OR name ILIKE '%insert_threads%' "
                                     "OR name ILIKE '%page_cache%' OR name ILIKE '%concurrency_control%' ORDER BY name"),
        ("settings: server", "SELECT name, value, changed, `default` FROM system.server_settings WHERE name ILIKE '%concurrent_threads%' OR name ILIKE '%page_cache%' "
                             "OR name ILIKE '%max_server_memory%' OR name ILIKE '%cgroup%' OR name ILIKE '%cpu_slot%' OR name ILIKE '%concurrency%' ORDER BY name"),
        ("settings: descriptions that tie threads or streams to memory",
         "SELECT 'settings' AS source, name, value, left(description, 400) AS description FROM system.settings "
         "WHERE (description ILIKE '%memory%' AND (description ILIKE '%insert thread%' OR description ILIKE '%insert stream%' OR description ILIKE '%number of threads%' "
         "OR description ILIKE '%number of streams%' OR description ILIKE '%parallelism%')) OR description ILIKE '%available memory%' OR description ILIKE '%free memory%' "
         "UNION ALL SELECT 'merge_tree_settings', name, value, left(description, 400) FROM system.merge_tree_settings "
         "WHERE description ILIKE '%available memory%' OR description ILIKE '%free memory%' OR (description ILIKE '%memory%' AND description ILIKE '%insert%') "
         "UNION ALL SELECT 'server_settings', name, value, left(description, 400) FROM system.server_settings "
         "WHERE description ILIKE '%available memory%' OR description ILIKE '%free memory%' OR (description ILIKE '%memory%' AND description ILIKE '%insert%')"),
    ):
        rows = rec.run(obs, label, sql) or []
        print(f"  {label}: {len(rows)}", flush=True)
        for r in rows:
            if "description" in r:
                print(f"    [{r['source']}] {r['name']} = {r['value']}: {' '.join(r['description'].split())[:330]}", flush=True)
            else:
                print(f"    {r['name']} = {r['value']}" + ("" if str(r["value"]) == str(r["default"]) else f"   (default {r['default']})"), flush=True)


def part_explain(rec, base, replicas):
    sel = ingest_test.selects(ingest_test.MAIN_INPUT)
    read_settings = {**ingest_test.BASE_SETTINGS, "max_threads": ingest_test.INSERT_SETTINGS["max_threads"]}
    jobs = [("insert, unstructured", f"EXPLAIN PIPELINE INSERT INTO bench.logs_unstructured\n{sel['lines']}", ingest_test.INSERT_SETTINGS),
            ("insert, structured", f"EXPLAIN PIPELINE INSERT INTO bench.logs_structured\n{sel['typed']}", ingest_test.INSERT_SETTINGS),
            ("insert, structured parsed from lines", f"EXPLAIN PIPELINE INSERT INTO bench.logs_structured\n{sel['parse']}", ingest_test.INSERT_SETTINGS),
            ("input alone, lines", f"EXPLAIN PIPELINE {sel['lines']}", read_settings),
            ("input alone, typed", f"EXPLAIN PIPELINE {sel['typed']}", read_settings)]
    # the same statements with the two limits of threads by free memory switched off
    off = {"max_threads_min_free_memory_per_thread": 0, "max_insert_threads_min_free_memory_per_thread": 0}
    jobs += [(label + ", both limits off", sql, {**settings, **off}) for label, sql, settings in jobs
             if not all(k in settings for k in off)]
    for replica in replicas:
        c = base.pin(replica)
        mem = rec.run(c, "explain: memory tracked on this replica",
                      "SELECT (SELECT value FROM system.metrics WHERE metric = 'MemoryTracking') AS memory_tracking, "
                      "(SELECT sum(value) FROM system.metrics WHERE metric ILIKE '%PageCache%Bytes%') AS page_cache_metrics_sum")
        print(f"  replica {replica}: {mem}", flush=True)
        for label, sql, settings in jobs:
            text = rec.run(c, f"explain: {label}", sql, settings=settings, raw=True)
            if text is None:
                continue
            lines = [l for l in text.splitlines() if l.strip()]
            print(f"  --- {label} on {replica}: {len(lines)} lines", flush=True)
            for l in lines:
                print("      " + l[:150], flush=True)
        left = rec.run(c, "explain: the definition tables are still empty",
                       "SELECT count() AS active_parts FROM system.parts WHERE database = 'bench' AND active")
        print(f"  parts in the definition tables afterwards: {left}", flush=True)


def part_textlog(rec, obs, logged):
    for r in logged:
        if r["type"] != "QueryFinish":
            continue
        rows = rec.run(obs, f"text_log: first 20 s of {r['query_id']}", f"""
SELECT hostName() AS host, toString(level) AS level, logger_name, message_format_string AS format, count() AS n, any(message) AS example
FROM clusterAllReplicas('default', system.text_log)
WHERE {SINCE} AND event_time >= toDateTime('{r['started']}', 'UTC') AND event_time <= toDateTime('{r['started']}', 'UTC') + 20
  AND query_id = '{r['query_id']}'
GROUP BY ALL ORDER BY n DESC LIMIT 80""") or []
        print(f"  {r['query_id']}: {len(rows)} kinds of message in its first 20 s", flush=True)
        for m in rows:
            text = " ".join(m["example"].split())
            if any(w in text.lower() for w in ("thread", "stream", "memory", "parallel", "limit", "reduc", "pipeline")):
                print(f"    {m['n']:>5} [{m['level']}] {m['logger_name'][:40]}: {text[:260]}", flush=True)


def part_trace(rec, obs):
    where = f"{SINCE} AND {IDS}"
    rows = rec.run(obs, "trace_log: samples per statement", f"""
SELECT hostName() AS host, query_id, toString(trace_type) AS trace_type, count() AS samples, uniqExact(thread_id) AS threads,
       toString(min(event_time)) AS first, toString(max(event_time)) AS last
FROM clusterAllReplicas('default', system.trace_log) WHERE {where}
GROUP BY ALL ORDER BY query_id, trace_type""") or []
    for r in rows:
        print(f"  {r['query_id']} {r['trace_type']}: {r['samples']} samples on {r['threads']} threads, {r['first']} to {r['last']}", flush=True)
    rows = rec.run(obs, "trace_log: CPU samples per minute of the inserts", f"""
SELECT query_id, toString(toStartOfInterval(event_time, INTERVAL 60 SECOND)) AS minute, count() AS cpu_samples, uniqExact(thread_id) AS threads
FROM clusterAllReplicas('default', system.trace_log) WHERE {where} AND trace_type = 'CPU' AND query_id LIKE '%-insert'
GROUP BY ALL ORDER BY query_id, minute""") or []
    by = {}
    for r in rows:
        by.setdefault(r["query_id"], []).append(f"{r['cpu_samples']}/{r['threads']}")
    for q, v in by.items():
        print(f"  {q}: CPU samples / threads per minute: {' '.join(v)}", flush=True)
    rows = rec.run(obs, "trace_log: CPU samples by innermost frames", f"""
SELECT query_id, arrayStringConcat(arrayMap(x -> demangle(addressToSymbol(x)), arraySlice(trace, 1, 10)), ' < ') AS stack, sum(n) AS samples
FROM (SELECT query_id, trace, count() AS n FROM clusterAllReplicas('default', system.trace_log)
      WHERE {where} AND trace_type = 'CPU' AND query_id LIKE '%-insert' GROUP BY query_id, trace ORDER BY n DESC LIMIT 600)
GROUP BY ALL ORDER BY query_id, samples DESC LIMIT 90""", settings={"allow_introspection_functions": 1}) or []
    for r in rows[:90]:
        print(f"  {r['query_id'][-28:]} {r['samples']:>6} {r['stack'][:420]}", flush=True)


def part_memory(rec, obs):
    """For every finished statement in the records of an attempt (ATTEMPT=<folder under raw/>): the memory the
    inserting replica tracked in the second before the statement began, what was free of the server's limit, the
    threads the two default limits allow with that much free, and the threads the statement got."""
    folder = os.environ.get("ATTEMPT", "ingest")
    cases = [json.loads(l) for l in open(os.path.join(ROOT, "raw", folder, "ingest.jsonl"))]
    limit = int(float((rec.run(obs, "memory: the server's limit", "SELECT value FROM system.server_settings WHERE name = 'max_server_memory_usage'") or [{"value": 0}])[0]["value"]))
    asked = {s["name"]: int(s["value"]) for s in rec.run(obs, "memory: the two limits by free memory, values of the service",
             "SELECT name, value FROM system.settings WHERE name LIKE '%min_free_memory_per_thread%'") or []}
    per_thread, per_insert_thread = asked.get("max_threads_min_free_memory_per_thread", 0), asked.get("max_insert_threads_min_free_memory_per_thread", 0)
    for c in cases:
        for step in ("read_only", "insert"):
            q = c[step]
            start = q["started_at"][:19]
            rows = rec.run(obs, f"memory: second before {q['query_id']}", f"""
SELECT hostName() AS host, toString(event_time) AS at, CurrentMetric_MemoryTracking AS tracked, CurrentMetric_PageCacheBytes AS page_cache
FROM clusterAllReplicas('default', system.metric_log)
WHERE event_date >= today() - 1 AND event_time = toDateTime('{start}', 'UTC') - 1""") or []
            mine = [r for r in rows if r["replica"] == c["replica"]]
            if not mine:
                print(f"  {q['query_id']}: no metric_log row", flush=True)
                continue
            tracked, cache = int(mine[0]["tracked"]), int(mine[0]["page_cache"])
            free = limit - tracked
            allowed = max(1, min(c["insert_settings"]["max_threads"], free // per_thread)) if per_thread else c["insert_settings"]["max_threads"]
            allowed_insert = max(1, min(c["insert_settings"]["max_insert_threads"], free // per_insert_thread)) if per_insert_thread else c["insert_settings"]["max_insert_threads"]
            got = int(q["profile_events"].get("ConcurrencyControlSlotsAcquired", 0)) + 1
            line = (f"  {c['case']:<17} {step:<9} began {q['started_at'][11:19]}  tracked {tracked / 2**30:5.2f} GiB (page cache {cache / 2**30:5.2f})  "
                    f"free {free / 2**30:5.2f} GiB  threads allowed {allowed}, got {got}")
            if step == "insert":
                new = [m for m in c["part_log"] if m["event_type"] == "NewPart"]
                mean = sum(int(m["duration_ms"]) for m in new) / max(1, int(q["query_duration_ms"]))
                line += f"  insert threads allowed {allowed_insert}, parts at a time {mean:.2f}"
            print(line + f"  cores {int(q['profile_events'].get('OSCPUVirtualTimeMicroseconds', 0)) / 1000 / max(1, int(q['query_duration_ms'])):.2f}", flush=True)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    name, parts = sys.argv[1], sys.argv[2:] or ["state", "processes", "querylog", "settings", "explain", "textlog", "trace"]
    rec = Recorder(name)
    base = Client("BENCH")
    replicas = sorted(r["replica"] for r in cluster_probe(base)["replicas"])
    busy = base.rows("SELECT DISTINCT hostName() AS host FROM clusterAllReplicas('default', system.processes) WHERE query_id LIKE 'ingest-%'")
    inserting = sorted({short_host(r["host"]) for r in busy})
    idle = [r for r in replicas if r not in inserting]
    obs = base.pin(idle[0] if idle else replicas[0])
    print(f"{now()} replicas {replicas}; running a statement of the measurement: {inserting or 'none'}; statements are sent to {obs._target}", flush=True)
    logged = []
    for part in parts:
        print(f"== {part} ({now()})", flush=True)
        if part == "state":
            part_state(rec, obs)
        elif part == "processes":
            part_processes(rec, obs)
        elif part == "querylog":
            logged = part_querylog(rec, obs)
        elif part == "settings":
            part_settings(rec, obs)
        elif part == "explain":
            chosen = [r for r in os.environ.get("EXPLAIN_ON", "").split(",") if r] or idle
            part_explain(rec, base, chosen)
        elif part == "textlog":
            part_textlog(rec, obs, logged or part_querylog(rec, obs))
        elif part == "trace":
            part_trace(rec, obs)
        elif part == "memory":
            part_memory(rec, obs)
    print(f"{now()} recorded in {os.path.relpath(rec.path, ROOT)}", flush=True)


if __name__ == "__main__":
    main()
