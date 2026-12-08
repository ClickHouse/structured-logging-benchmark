#!/usr/bin/env python3
"""ClickHouse Cloud control-plane helper for the structured-vs-unstructured benchmark.

Reads credentials from ../.env (never printed, never written to the audit log).
Every API call is appended to raw/api/calls.jsonl with secrets redacted, so the
service-management steps of the benchmark can be audited and reproduced.

Usage:
  chcloud.py list
  chcloud.py get <serviceId>
  chcloud.py create <name> <memGbPerReplica> <numReplicas> [--provider aws] [--region us-east-1] [--env-prefix BENCH]
  chcloud.py stop|start <serviceId> [--wait]
  chcloud.py scale <serviceId> <memGbPerReplica> [--replicas N] [--wait]
  chcloud.py wait <serviceId> <state> [--timeout 1800]
  chcloud.py delete <serviceId>
"""
import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

from dataset import REPO, ROOT  # noqa: E402,F401  dataset folder and repository top, see dataset.py
# The private env file of the dataset. BENCH_ENV_FILE names another one, for a run that uses a second service
# next to the dataset's own (the large run measures ingestion on a service of its own); it must also be called
# .env so that the ignore rules cover it.
ENV_PATH = os.environ.get("BENCH_ENV_FILE") or os.path.join(ROOT, ".env")
if os.path.basename(ENV_PATH) != ".env":
    raise SystemExit("BENCH_ENV_FILE must be a file named .env")
AUDIT_PATH = os.path.join(ROOT, "raw", "api", "calls.jsonl")
SECRET_KEYS = {"password", "keySecret", "secret", "ipAccessList"}


def _read_env(path):
    env = {}
    with open(path) as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if len(value) >= 2 and value[0] == value[-1] == "'":
                value = value[1:-1]
            env[key] = value
    return env


def load_env(path=ENV_PATH):
    """The private env file of the dataset. For a dataset under runs/, the repository's .env is read first for
    the control-plane keys and the client IP, and the dataset's own .env is laid over it. The service of the
    default dataset (BENCH_*), its source (SRC_*) and its bucket (GCS_*) are never inherited: a run under runs/
    can only reach a service named in its own .env, and can only write to a bucket named there. The bucket of
    the default dataset is public; data of a run that is not published must never reach it."""
    env = {}
    repo_env = os.path.join(REPO, ".env")
    if os.path.abspath(path) != repo_env and os.path.exists(repo_env):
        env.update({k: v for k, v in _read_env(repo_env).items()
                    if not k.startswith(("BENCH_", "SRC_", "DIAG_", "GCS_"))})
    if os.path.exists(path):
        env.update(_read_env(path))
    return env


def set_env(key, value, path=ENV_PATH):
    """Insert or replace KEY=value in the private env file."""
    lines = []
    if os.path.exists(path):
        with open(path) as fh:
            lines = [l.rstrip("\n") for l in fh]
    rendered = f"{key}='{value}'" if any(c in value for c in " !$&;#") else f"{key}={value}"
    lines = [l for l in lines if not l.startswith(key + "=")] + [rendered]
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write("\n".join(lines) + "\n")


def redact(obj):
    if isinstance(obj, dict):
        return {k: ("<redacted>" if k in SECRET_KEYS else redact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


class Cloud:
    def __init__(self, env=None):
        self.env = env or load_env()
        self.base = self.env["CHC_API"].rstrip("/")
        self.org = self.env.get("CHC_ORG_ID")
        token = f"{self.env['CHC_KEY_ID']}:{self.env['CHC_KEY_SECRET']}".encode()
        self._auth = "Basic " + base64.b64encode(token).decode()

    def call(self, method, path, body=None, audit=True, timeout=120):
        url = self.base + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", self._auth)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        started = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as err:
            status, raw = err.code, err.read()
        try:
            payload = json.loads(raw.decode() or "{}")
        except ValueError:
            payload = {"raw": raw.decode(errors="replace")[:2000]}
        if audit:
            os.makedirs(os.path.dirname(AUDIT_PATH), exist_ok=True)
            with open(AUDIT_PATH, "a") as fh:
                fh.write(json.dumps({
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
                    "elapsed_s": round(time.time() - started, 3),
                    "method": method,
                    "path": path,
                    "request": redact(body),
                    "http_status": status,
                    "response": redact(payload),
                }) + "\n")
        return status, payload

    def svc_path(self, service_id=""):
        return f"/organizations/{self.org}/services" + (f"/{service_id}" if service_id else "")

    def get(self, service_id, audit=False):
        status, payload = self.call("GET", self.svc_path(service_id), audit=audit)
        if status != 200:
            raise RuntimeError(f"GET service -> HTTP {status}: {json.dumps(redact(payload))[:400]}")
        return payload["result"]

    def state(self, service_id):
        return self.get(service_id)["state"]

    def wait_for(self, service_id, wanted, timeout=1800, poll=5, quiet=False):
        """Poll until the service reports one of `wanted`. Returns (state, seconds, transitions)."""
        wanted = {wanted} if isinstance(wanted, str) else set(wanted)
        started, last, transitions = time.time(), None, []
        while True:
            try:
                current = self.state(service_id)
            except Exception as exc:  # transient control-plane errors
                current = f"<api-error: {type(exc).__name__}>"
            if current != last:
                transitions.append((round(time.time() - started, 1), current))
                if not quiet:
                    print(f"  [{time.strftime('%H:%M:%S')}] +{time.time() - started:6.1f}s state={current}", flush=True)
                last = current
            if current in wanted:
                return current, time.time() - started, transitions
            if current == "failed" and "failed" not in wanted:
                raise RuntimeError("service entered state 'failed'")
            if time.time() - started > timeout:
                raise TimeoutError(f"timed out after {timeout}s waiting for {wanted}; last state {current}")
            time.sleep(poll)

    def set_state(self, service_id, command):
        status, payload = self.call("PATCH", self.svc_path(service_id) + "/state", {"command": command})
        if status != 200:
            raise RuntimeError(f"state {command} -> HTTP {status}: {json.dumps(redact(payload))[:400]}")
        return payload["result"]

    def scale(self, service_id, mem_gb, replicas=None):
        body = {"minReplicaMemoryGb": mem_gb, "maxReplicaMemoryGb": mem_gb, "idleScaling": False}
        if replicas is not None:
            body["numReplicas"] = replicas
        status, payload = self.call("PATCH", self.svc_path(service_id) + "/replicaScaling", body)
        if status != 200:
            raise RuntimeError(f"scale -> HTTP {status}: {json.dumps(redact(payload))[:400]}")
        return payload["result"]


def summary(svc):
    keys = ["id", "name", "state", "provider", "region", "tier", "profile", "clickhouseVersion", "releaseChannel",
            "autoscalingMode", "minReplicaMemoryGb", "maxReplicaMemoryGb", "replicaMemoryGb", "numReplicas",
            "minTotalMemoryGb", "maxTotalMemoryGb", "idleScaling", "idleTimeoutMinutes", "currentScaling"]
    return {k: svc.get(k) for k in keys if k in svc}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("get"); p.add_argument("service_id")
    p = sub.add_parser("create")
    p.add_argument("name"); p.add_argument("mem_gb", type=int); p.add_argument("replicas", type=int)
    p.add_argument("--provider", default="aws"); p.add_argument("--region", default="us-east-1")
    p.add_argument("--env-prefix", default="BENCH")
    for name in ("stop", "start"):
        p = sub.add_parser(name); p.add_argument("service_id"); p.add_argument("--wait", action="store_true")
    p = sub.add_parser("scale")
    p.add_argument("service_id"); p.add_argument("mem_gb", type=int)
    p.add_argument("--replicas", type=int); p.add_argument("--wait", action="store_true")
    p = sub.add_parser("wait")
    p.add_argument("service_id"); p.add_argument("state"); p.add_argument("--timeout", type=int, default=1800)
    p = sub.add_parser("delete"); p.add_argument("service_id")
    args = ap.parse_args()

    cloud = Cloud()
    if args.cmd == "list":
        _, payload = cloud.call("GET", cloud.svc_path(), audit=False)
        for svc in payload["result"]:
            print(json.dumps(summary(svc)))
    elif args.cmd == "get":
        print(json.dumps(summary(cloud.get(args.service_id, audit=True)), indent=2))
    elif args.cmd == "create":
        body = {
            "name": args.name, "provider": args.provider, "region": args.region,
            "minReplicaMemoryGb": args.mem_gb, "maxReplicaMemoryGb": args.mem_gb,
            "numReplicas": args.replicas, "idleScaling": False,
            "ipAccessList": [{"source": cloud.env["CLIENT_IP"] + "/32", "description": "benchmark client"}],
        }
        status, payload = cloud.call("POST", cloud.svc_path(), body)
        if status != 200:
            sys.exit(f"create -> HTTP {status}: {json.dumps(redact(payload))[:600]}")
        svc = payload["result"]["service"]
        host = next((e["host"] for e in svc.get("endpoints", []) if e.get("protocol") == "https"), "")
        set_env(f"{args.env_prefix}_SERVICE_ID", svc["id"])
        set_env(f"{args.env_prefix}_HOST", host)
        set_env(f"{args.env_prefix}_USER", "default")
        set_env(f"{args.env_prefix}_PASSWORD", payload["result"]["password"])
        print(json.dumps(summary(svc), indent=2))
        print(f"https endpoint host recorded: {'yes' if host else 'no'}; password stored in .env (not shown)")
    elif args.cmd in ("stop", "start"):
        result = cloud.set_state(args.service_id, args.cmd)
        print(f"{args.cmd} accepted; state now {result.get('state')}")
        if args.wait:
            target = "stopped" if args.cmd == "stop" else "running"
            state, secs, _ = cloud.wait_for(args.service_id, target)
            print(f"reached {state} after {secs:.0f}s")
    elif args.cmd == "scale":
        result = cloud.scale(args.service_id, args.mem_gb, args.replicas)
        print(json.dumps(summary(result), indent=2))
        if args.wait:
            state, secs, _ = cloud.wait_for(args.service_id, "running")
            print(f"reached {state} after {secs:.0f}s")
    elif args.cmd == "wait":
        state, secs, _ = cloud.wait_for(args.service_id, args.state.split(","), timeout=args.timeout)
        print(f"reached {state} after {secs:.0f}s")
    elif args.cmd == "delete":
        status, payload = cloud.call("DELETE", cloud.svc_path(args.service_id))
        print(f"delete -> HTTP {status}: {json.dumps(redact(payload))[:300]}")


if __name__ == "__main__":
    main()
