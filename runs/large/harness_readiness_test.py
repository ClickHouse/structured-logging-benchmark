#!/usr/bin/env python3
"""Offline test of the readiness wait of the harness (bench.wait_ready) with the large run's protocol block.

No connection is made: the probe of the replicas is replaced by scripted answers and the clock by a counter.
Shows that the wait ends when three replicas report one server version on the measured prefix, that it stops
with an error after ten minutes when the version is the only condition not met, and that it goes on waiting
(up to its limit of 30 minutes) while a merge runs or a replica reports another memory size.

Usage, from the top of the repository: python3 runs/large/harness_readiness_test.py scripts
"""
import json, os, sys, tempfile
scripts = sys.argv[1]
sys.path.insert(0, os.path.abspath(scripts))
os.environ.pop("BENCH_DATASET", None)
tmp = tempfile.mkdtemp(prefix="waitready_")
os.makedirs(os.path.join(tmp, "queries"))
json.dump({"server": {"measure_version_prefix": "26.8."},
           "protocol": {"read_path": "distributed_cache", "readiness_requires_one_version": True}}, open(os.path.join(tmp, "dataset.json"), "w"))
import dataset
dataset.ROOT = dataset.REPO = tmp
dataset._CONFIG = None
dataset.MEASURE_VERSION_PREFIX = dataset.setting("server.measure_version_prefix", "26.4.")
import time
CLOCK = [1000.0]
time.time = lambda: CLOCK[0]
def fake_sleep(s): CLOCK[0] += s
time.sleep = fake_sleep
import bench
assert bench.ONE_VERSION and bench.DISTRIBUTED and bench.MEASURE_VERSION_PREFIX == "26.8.", (bench.ONE_VERSION, bench.MEASURE_VERSION_PREFIX)

class Cloud:
    def state(self, sid): return "running"

def reps(versions, merges=(0, 0, 0), mem=32):
    return {"replicas": [{"replica": n, "version": v, "cgroup_mem_bytes": mem * 2**30, "cgroup_cpu": 8, "merges": m, "mutations": 0, "uptime_s": 50}
                         for n, v, m in zip(("a", "b", "c"), versions, merges)]}

def run(script):
    """script: list of probe answers, the last one repeats."""
    calls = [0]
    def probe(client):
        i = min(calls[0], len(script) - 1); calls[0] += 1
        return script[i]
    bench.cluster_probe = probe
    CLOCK[0] = 1000.0
    try:
        got, secs = bench.wait_ready(Cloud(), None, "sid", 32)
        return f"ready after {secs:.0f}s, {calls[0]} probes, replicas {[r['replica'] for r in got]}"
    except Exception as exc:
        return f"{type(exc).__name__} after {CLOCK[0] - 1000:.0f}s, {calls[0]} probes: {str(exc)[:150]}"

same = reps(("26.8.1.969",) * 3)
mixed = reps(("26.8.1.969", "26.8.1.969", "26.9.1.100"))
other = reps(("26.4.1.2509",) * 3)
merging = reps(("26.8.1.969", "26.8.1.969", "26.9.1.100"), merges=(1, 0, 0))
print("1 one version on the prefix      :", run([same]))
print("2 two versions                   :", run([mixed]))
print("3 one version, not on the prefix :", run([other]))
print("4 two versions for 5 minutes, then one:", run([mixed] * 60 + [same]))
print("5 merging and two versions       :", run([merging]))
print("6 merging for a while, then two versions:", run([merging] * 100 + [mixed]))
print("7 wrong memory                   :", run([reps(('26.8.1.969',) * 3, mem=16)]))
