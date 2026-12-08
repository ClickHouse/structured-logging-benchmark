#!/usr/bin/env python3
"""Minimal ClickHouse HTTP client (stdlib only) used by the benchmark scripts.

Credentials come from ../.env via an env prefix (BENCH or SRC) and are never printed.
One request = one query; no session state, no retries unless asked. `Client.pin(replica)` sends
every request to one named replica (see the class docstring).
"""
import base64
import http.client
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_settings import SINGLE_REPLICA  # noqa: E402
from chcloud import load_env  # noqa: E402

# Progress headers on long statements can exceed http.client's default limit of 100 response headers.
http.client._MAXHEADERS = 100000


class QueryError(Exception):
    def __init__(self, message, http_status=None, elapsed=None):
        super().__init__(message)
        self.http_status = http_status
        self.elapsed = elapsed


class Client:
    """One HTTPS request per statement. By default every request opens a new connection, which the Cloud
    load balancer sends to any replica. `pin(replica)` returns a client whose requests all go to one named
    replica: it keeps a single HTTP keep-alive connection (the balancer keeps a connection on one replica)
    and reconnects until `hostName()` is the wanted pod."""

    def __init__(self, prefix="BENCH", env=None):
        env = env or load_env()
        if prefix == "SRC":
            self.url = env["SRC_URL"].rstrip("/") + "/"
            user, password = env["SRC_USER"], env["SRC_PASSWORD"]
        else:
            self.url = f"https://{env[prefix + '_HOST']}:8443/"
            user, password = env[prefix + "_USER"], env[prefix + "_PASSWORD"]
        self._auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        self._ctx = ssl.create_default_context()
        self._target = None   # short pod id when pinned
        self._conn = None
        # Every statement sent to the benchmark service is executed by one replica (bench_settings.py explains why).
        # The caller's settings are applied on top. Nothing is added to requests to the read-only source cluster.
        self._defaults = dict(SINGLE_REPLICA) if prefix != "SRC" else {}

    # ---- replica pinning -------------------------------------------------------------------------
    def pin(self, replica):
        other = Client.__new__(Client)
        other.url, other._auth, other._ctx = self.url, self._auth, self._ctx
        other._target, other._conn, other._defaults = replica, None, dict(self._defaults)
        return other

    def _open(self, timeout):
        parsed = urllib.parse.urlparse(self.url)
        return http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, context=self._ctx, timeout=timeout)

    def _raw(self, conn, sql, params, timeout):
        if conn.sock is not None:
            conn.sock.settimeout(timeout)
        else:
            conn.timeout = timeout
        conn.request("POST", "/?" + urllib.parse.urlencode(params), body=sql.encode(), headers={"Authorization": self._auth})
        resp = conn.getresponse()
        return resp.status, resp.read(), resp.headers

    def _pinned_conn(self, attempts=60):
        """A live connection that is known to end on the target replica."""
        if self._conn is not None:
            try:
                status, body, _ = self._raw(self._conn, "SELECT hostName()", {}, 20)
                if status == 200 and short_host(body.decode().strip()) == self._target:
                    return self._conn
            except Exception:
                pass
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
        seen = set()
        for _ in range(attempts):
            conn = self._open(20)
            try:
                status, body, _ = self._raw(conn, "SELECT hostName()", {}, 20)
                host = short_host(body.decode().strip()) if status == 200 else f"http {status}"
            except Exception as exc:
                host = type(exc).__name__
            if host == self._target:
                self._conn = conn
                return conn
            seen.add(host)
            conn.close()
        raise QueryError(f"could not reach replica {self._target} in {attempts} connections (saw {sorted(seen)})")

    # ---- queries ---------------------------------------------------------------------------------
    def query(self, sql, settings=None, query_id=None, timeout=3600, fmt=None):
        """Run one statement. Returns dict(text, elapsed_s, summary, query_id)."""
        params = {**self._defaults, **(settings or {})}
        if query_id:
            params["query_id"] = query_id
        if fmt:
            params["default_format"] = fmt
        # Buffer the whole response server-side so an error cannot arrive after a 200 status.
        params.setdefault("wait_end_of_query", 1)
        if self._target is not None:
            conn = self._pinned_conn()
            started = time.perf_counter()
            try:
                status, body, headers = self._raw(conn, sql, params, timeout)
            except Exception as exc:
                self._conn = None
                raise QueryError(f"{type(exc).__name__}: {exc}", None, time.perf_counter() - started) from None
            elapsed = time.perf_counter() - started
            if status != 200:
                raise QueryError(body.decode(errors="replace").strip()[:2000], status, elapsed)
        else:
            url = self.url + "?" + urllib.parse.urlencode(params)
            req = urllib.request.Request(url, data=sql.encode(), method="POST")
            req.add_header("Authorization", self._auth)
            started = time.perf_counter()
            try:
                with urllib.request.urlopen(req, timeout=timeout, context=self._ctx) as resp:
                    body = resp.read()
                    headers = resp.headers
            except urllib.error.HTTPError as err:
                detail = err.read().decode(errors="replace").strip()
                raise QueryError(detail[:2000], err.code, time.perf_counter() - started) from None
            except Exception as exc:  # network errors, timeouts
                raise QueryError(f"{type(exc).__name__}: {exc}", None, time.perf_counter() - started) from None
            elapsed = time.perf_counter() - started
        summary = {}
        if headers.get("X-ClickHouse-Summary"):
            try:
                summary = json.loads(headers["X-ClickHouse-Summary"])
            except ValueError:
                pass
        if headers.get("X-ClickHouse-Exception-Code"):
            raise QueryError(body.decode(errors="replace")[:2000], 200, elapsed)
        return {"text": body.decode(), "elapsed_s": elapsed, "summary": summary,
                "query_id": headers.get("X-ClickHouse-Query-Id", query_id)}

    def rows(self, sql, **kw):
        """Run a SELECT and return a list of dicts."""
        out = self.query(sql.rstrip().rstrip(";") + " FORMAT JSONEachRow", **kw)
        return [json.loads(line) for line in out["text"].splitlines() if line.strip()]

    def scalar(self, sql, **kw):
        out = self.query(sql.rstrip().rstrip(";") + " FORMAT TSVRaw", **kw)
        return out["text"].rstrip("\n")


PROBE_SQL = """
SELECT hostName() AS host, uptime() AS uptime_s, version() AS version,
       toUInt64(getSetting('max_threads')) AS max_threads,
       (SELECT toUInt64(value) FROM system.asynchronous_metrics WHERE metric = 'CGroupMemoryTotal') AS cgroup_mem_bytes,
       (SELECT value FROM system.asynchronous_metrics WHERE metric = 'CGroupMaxCPU') AS cgroup_cpu,
       (SELECT count() FROM system.clusters WHERE cluster = 'default') AS replicas_in_cluster
"""


def probe(client, timeout=15):
    """The answering server's own view of its identity and allocation, or {'error': ...}."""
    try:
        return client.rows(PROBE_SQL, timeout=timeout)[0]
    except QueryError as exc:
        return {"error": str(exc).splitlines()[0][:160] if str(exc) else "error"}


def short_host(host):
    """c-xxx-server-zq4czmt-0.c-xxx-headless... -> zq4czmt (stable per pod, no internal names in results)."""
    name = host.split(".")[0]
    parts = name.split("-")
    return parts[-2] if len(parts) >= 2 else name


CLUSTER_PROBE_SQL = """
SELECT host, uptime_s, version, cgroup_mem_bytes, cgroup_cpu, merges, mutations
FROM
(
    SELECT hostName() AS host, uptime() AS uptime_s, version() AS version
    FROM clusterAllReplicas('default', system.one)
) AS a
LEFT JOIN
(
    SELECT hostName() AS host, toUInt64(maxIf(value, metric = 'CGroupMemoryTotal')) AS cgroup_mem_bytes,
           maxIf(value, metric = 'CGroupMaxCPU') AS cgroup_cpu
    FROM clusterAllReplicas('default', system.asynchronous_metrics)
    WHERE metric IN ('CGroupMemoryTotal', 'CGroupMaxCPU') GROUP BY host
) AS b USING (host)
LEFT JOIN
(
    SELECT hostName() AS host, toUInt64(maxIf(value, metric = 'Merge')) AS merges,
           toUInt64(maxIf(value, metric = 'PartMutation')) AS mutations
    FROM clusterAllReplicas('default', system.metrics)
    WHERE metric IN ('Merge', 'PartMutation') GROUP BY host
) AS c USING (host)
ORDER BY host
"""


def cluster_probe(client, timeout=30):
    """Every replica's identity, allocation and background activity, measured on that replica.
    Returns {'replicas': [...]} or {'error': ...} (an error also covers 'a replica refused the connection')."""
    try:
        rows = client.rows(CLUSTER_PROBE_SQL, timeout=timeout)
    except QueryError as exc:
        return {"error": str(exc).splitlines()[0][:200] if str(exc) else "error"}
    for r in rows:
        r["replica"] = short_host(r["host"])
        del r["host"]
    return {"replicas": rows}


def run_long(client, sql, query_id, settings=None, timeout=14400, poll=15, log=print):
    """Run a long statement (load, OPTIMIZE). Progress headers keep the HTTP connection alive; if the
    connection still drops, poll the cluster until the query is gone and read its outcome from query_log."""
    params = {"send_progress_in_http_headers": 1, "http_headers_progress_interval_ms": 10000}
    params.update(settings or {})
    started = time.time()
    try:
        client.query(sql, settings=params, query_id=query_id, timeout=timeout)
        return {"status": "ok", "elapsed_s": round(time.time() - started, 1)}
    except QueryError as exc:
        if exc.http_status is not None:
            raise
        log(f"  connection lost after {time.time() - started:.0f}s ({str(exc)[:80]}); polling for {query_id}")
    while time.time() - started < timeout:
        time.sleep(poll)
        try:
            running = client.scalar(f"SELECT count() FROM clusterAllReplicas('default', system.processes) WHERE query_id = '{query_id}'")
            if int(running) > 0:
                continue
            client.query("SYSTEM FLUSH LOGS ON CLUSTER default")
            rows = client.rows(f"SELECT toString(type) AS type, exception FROM clusterAllReplicas('default', system.query_log) "
                               f"WHERE query_id = '{query_id}' AND type != 'QueryStart' AND event_date >= today() - 1")
        except QueryError:
            continue
        if rows:
            if rows[0]["type"] == "QueryFinish":
                return {"status": "ok", "elapsed_s": round(time.time() - started, 1), "recovered": True}
            raise QueryError(rows[0]["exception"][:1500], 500, time.time() - started)
    raise QueryError(f"timed out waiting for {query_id}", None, time.time() - started)


if __name__ == "__main__":
    prefix = sys.argv[1] if len(sys.argv) > 1 else "BENCH"
    sql = sys.argv[2] if len(sys.argv) > 2 else sys.stdin.read()
    try:
        sys.stdout.write(Client(prefix).query(sql)["text"])
    except QueryError as exc:
        sys.exit(f"QUERY ERROR (http {exc.http_status}): {exc}")
