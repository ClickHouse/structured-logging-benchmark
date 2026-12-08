#!/usr/bin/env python3
"""Record the benchmark service's actual configuration: what the control plane says
and what the server itself reports. Writes raw/config/<label>.json.

Every replica is asked separately (requests pinned to that replica), so figures are PER REPLICA and the
whole-service figures are their sum. One query runs on one replica (parallel replicas are off), so the
resources a single query can use are the per-replica figures.

Usage: snapshot_config.py <label>
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chcloud import Cloud, load_env, redact  # noqa: E402
from chsql import Client, cluster_probe, probe, short_host  # noqa: E402

from dataset import REPO, ROOT, setting  # noqa: E402,F401  dataset folder and repository top, see dataset.py

ASYNC_METRICS = ("CGroupMaxCPU", "CGroupMemoryTotal", "CGroupMemoryUsed", "OSMemoryTotal", "FilesystemCacheBytes",
                 "FilesystemCacheCapacity", "MarkCacheBytes", "MarkCacheFiles", "UncompressedCacheBytes",
                 "PrimaryIndexCacheBytes", "QueryCacheBytes", "QueryConditionCacheBytes", "OSMemoryCached",
                 "FilesystemMainPathTotalBytes", "NumberOfCPUCores", "NumberOfPhysicalCores")
SERVER_SETTINGS = ("max_server_memory_usage", "max_server_memory_usage_to_ram_ratio", "mark_cache_size",
                   "index_mark_cache_size", "uncompressed_cache_size", "primary_index_cache_size", "page_cache_max_size",
                   "query_cache.max_size_in_bytes", "query_condition_cache_size", "max_thread_pool_size",
                   "background_pool_size", "max_concurrent_queries")
QUERY_SETTINGS = ("max_threads", "max_memory_usage", "max_execution_time", "use_query_cache", "use_query_condition_cache",
                  "enable_filesystem_cache", "use_uncompressed_cache", "enable_parallel_replicas", "compile_expressions",
                  "min_count_to_compile_expression", "optimize_read_in_order", "optimize_aggregation_in_order",
                  "max_bytes_before_external_group_by", "max_bytes_ratio_before_external_group_by",
                  "load_marks_asynchronously", "remote_filesystem_read_prefetch",
                  "allow_prefetched_read_pool_for_remote_filesystem", "query_plan_optimize_lazy_materialization",
                  "use_skip_indexes", "optimize_use_projections", "max_insert_threads")

# A service that reads through the page cache and the region's cache servers (dataset.json, protocol.read_path =
# "distributed_cache"; the default dataset's service reads through a cache on the replica's disk): what describes
# that read path is recorded in addition. With the default read path the snapshot is what it always was.
DISTRIBUTED = setting("protocol.read_path", "local_disk_cache") == "distributed_cache"
if DISTRIBUTED:
    SERVER_SETTINGS += ("enable_read_through_distributed_cache", "enable_write_through_distributed_cache",
                        "page_cache_min_size", "page_cache_free_memory_ratio", "page_cache_policy",
                        "temporary_data_in_distributed_cache", "text_index_header_cache_size",
                        "text_index_tokens_cache_size", "text_index_postings_cache_size")
    QUERY_SETTINGS += ("force_read_through_distributed_cache", "force_write_through_distributed_cache",
                       "use_page_cache_with_distributed_cache", "use_page_cache_for_disks_without_file_cache",
                       "distributed_cache_read_only_from_current_az", "read_from_distributed_cache_if_exists_otherwise_bypass_cache",
                       "page_cache_block_size", "page_cache_lookahead_blocks", "enable_filesystem_cache_on_write_operations",
                       "automatic_parallel_replicas_mode", "max_parallel_replicas", "parallel_distributed_insert_select",
                       "async_insert", "use_skip_indexes_on_data_read", "query_plan_direct_read_from_text_index")
READ_PATH_METRICS = ("PageCacheBytes", "PageCacheCells", "FilesystemCacheSize", "FilesystemCacheSizeLimit",
                     "DistrCacheRegisteredServers", "DistrCacheRegisteredServersCurrentAZ", "DistrCacheOpenedConnections")


def in_list(names):
    return ", ".join("'" + n + "'" for n in names)


def replica_view(client):
    server = probe(client)
    if "host" in server:
        server["host"] = short_host(server["host"])
    return {
        "server": server,
        "async_metrics": {r["metric"]: r["value"] for r in client.rows(
            f"SELECT metric, value FROM system.asynchronous_metrics WHERE metric IN ({in_list(ASYNC_METRICS)}) ORDER BY metric")},
        "server_settings": {r["name"]: r["value"] for r in client.rows(
            f"SELECT name, value FROM system.server_settings WHERE name IN ({in_list(SERVER_SETTINGS)}) ORDER BY name")},
        "query_settings": {r["name"]: {"value": r["value"], "changed_from_upstream_default": r["changed"]} for r in client.rows(
            f"SELECT name, value, changed FROM system.settings WHERE name IN ({in_list(QUERY_SETTINGS)}) ORDER BY name")},
        "filesystem_cache": client.rows(
            "SELECT cache_name, max_size, current_size, cache_on_write_operations FROM system.filesystem_cache_settings"),
        **({"read_path_metrics": {r["metric"]: r["value"] for r in client.rows(
            f"SELECT metric, value FROM system.metrics WHERE metric IN ({in_list(READ_PATH_METRICS)}) ORDER BY metric")}}
           if DISTRIBUTED else {}),
    }


def snapshot(label, env=None, prefix="BENCH"):
    env = env or load_env()
    cloud, base = Cloud(env), Client(prefix, env)
    svc = cloud.get(env[f"{prefix}_SERVICE_ID"], audit=True)
    api = {k: svc.get(k) for k in ("id", "name", "state", "provider", "region", "tier", "profile", "clickhouseVersion",
                                   "releaseChannel", "autoscalingMode", "minReplicaMemoryGb", "maxReplicaMemoryGb",
                                   "replicaMemoryGb", "numReplicas", "minReplicas", "maxReplicas", "minTotalMemoryGb",
                                   "maxTotalMemoryGb", "idleScaling", "idleTimeoutMinutes", "currentScaling",
                                   "isPrimary", "isReadonly", "createdAt")}
    names = [r["replica"] for r in cluster_probe(base)["replicas"]]
    replicas = {name: replica_view(base.pin(name)) for name in names}
    snap = {
        "label": label,
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "api": redact(api),
        "api_note": "minTotalMemoryGb/maxTotalMemoryGb are deprecated three-replica-equivalent figures; "
                    "use min/maxReplicaMemoryGb x numReplicas.",
        "replicas": replicas,
    }
    per = []
    for name, view in replicas.items():
        sv = view["server"]
        if "cgroup_mem_bytes" in sv:
            per.append({"replica": name, "memory_gib": int(sv["cgroup_mem_bytes"]) / 2**30, "vcpu": float(sv["cgroup_cpu"]),
                        "max_threads": int(sv["max_threads"]), "clickhouse_version": sv["version"], "uptime_s": int(sv["uptime_s"])})
    snap["summary"] = {
        "replicas": len(per),
        "per_replica": per,
        "memory_gib_whole_service": sum(p["memory_gib"] for p in per),
        "vcpu_whole_service": sum(p["vcpu"] for p in per),
        "versions": sorted({p["clickhouse_version"] for p in per}),
    }
    out = os.path.join(ROOT, "raw", "config", f"{label}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as fh:
        json.dump(snap, fh, indent=2)
    return snap


if __name__ == "__main__":
    s = snapshot(sys.argv[1])
    print(json.dumps(s["summary"], indent=2))
