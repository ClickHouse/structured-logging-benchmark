#!/usr/bin/env python3
"""Choose how each unstructured query is written.

The unstructured table can answer each question in several equivalent ways: fields can be cut out of the
line with a regular expression or by splitting on spaces, and a selective filter can be preceded by a
text-index lookup on the same line. This script runs every candidate form of every query, checks that it
returns exactly the result of the structured query, and times it

  - "cold-like": once, straight after dropping this replica's filesystem, mark, index, text-index and
    query-condition caches (an approximation used only to choose a form; reported cold numbers come from
    real restarts in scripts/bench.py);
  - hot: fastest of three further runs.

The fastest correct form of each query is then written to queries/qNN_unstructured.sql by hand and recorded
in methodology.md. Results: raw/experiments/unstructured_forms.json.

Usage: unstructured_forms.py [--structured-table bench.logs_structured] [--queries q01,q07]
       unstructured_forms.py --write
"""
import argparse
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_settings import BASE_SETTINGS, QUERY_SETTINGS  # noqa: E402
from index_lab import one_case  # noqa: E402
from chsql import Client, QueryError, cluster_probe  # noqa: E402
import line_format  # noqa: E402

from dataset import MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py
T = "bench.logs_unstructured"
W47 = "Timestamp >= '2026-12-02 03:00:00' AND Timestamp < '2026-12-04 02:00:00'"
W24 = "Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00'"
W5 = "Timestamp >= '2026-12-02 23:00:00' AND Timestamp < '2026-12-03 04:00:00'"
W1 = "Timestamp >= '2026-12-03 01:00:00' AND Timestamp < '2026-12-03 02:00:00'"
W15 = "Timestamp >= '2026-12-03 01:00:00' AND Timestamp < '2026-12-03 01:15:00'"
BODY = f"extract(Line, {line_format.BODY_TAIL})"
TRACE = "098974345ceafb50c15ba18381e09dc2"

F = {}

F["q01"] = {
 "regex": rf"""WITH extract(Line, '^\\S+ (\\S+)') AS f_service
SELECT
    toStartOfFifteenMinutes(Timestamp) AS bucket,
    if(f_service = '-', '', f_service) AS service,
    count() AS logs
FROM {T}
WHERE {W47}
GROUP BY bucket, service
ORDER BY bucket, service""",
 "split": f"""WITH splitByChar(' ', Line, 3)[2] AS f_service
SELECT
    toStartOfFifteenMinutes(Timestamp) AS bucket,
    if(f_service = '-', '', f_service) AS service,
    count() AS logs
FROM {T}
WHERE {W47}
GROUP BY bucket, service
ORDER BY bucket, service""",
}

F["q02"] = {
 "regex": rf"""WITH extract(Line, '^(\\S+)') AS f_severity
SELECT
    toStartOfFiveMinutes(Timestamp) AS bucket,
    if(f_severity = '-', '', f_severity) AS severity,
    count() AS logs
FROM {T}
WHERE {W24}
GROUP BY bucket, severity
ORDER BY bucket, severity""",
 "split": f"""WITH splitByChar(' ', Line, 2)[1] AS f_severity
SELECT
    toStartOfFiveMinutes(Timestamp) AS bucket,
    if(f_severity = '-', '', f_severity) AS severity,
    count() AS logs
FROM {T}
WHERE {W24}
GROUP BY bucket, severity
ORDER BY bucket, severity""",
 "position": f"""WITH substring(Line, 1, position(Line, ' ') - 1) AS f_severity
SELECT
    toStartOfFiveMinutes(Timestamp) AS bucket,
    if(f_severity = '-', '', f_severity) AS severity,
    count() AS logs
FROM {T}
WHERE {W24}
GROUP BY bucket, severity
ORDER BY bucket, severity""",
}

F["q03"] = {
 "regex": rf"""WITH extractGroups(Line, '^(\\S+) (\\S+)') AS f
SELECT
    if(f[2] = '-', '', f[2]) AS service,
    count() AS logs,
    countIf(f[1] = 'error') AS errors,
    countIf(f[1] = 'warn') AS warnings,
    round(100 * errors / logs, 4) AS error_rate_pct
FROM {T}
WHERE {W24}
GROUP BY service
ORDER BY error_rate_pct DESC, service""",
 "split": f"""WITH splitByChar(' ', Line, 3) AS f
SELECT
    if(f[2] = '-', '', f[2]) AS service,
    count() AS logs,
    countIf(f[1] = 'error') AS errors,
    countIf(f[1] = 'warn') AS warnings,
    round(100 * errors / logs, 4) AS error_rate_pct
FROM {T}
WHERE {W24}
GROUP BY service
ORDER BY error_rate_pct DESC, service""",
}

_q04_tail = """GROUP BY node, pod, service
ORDER BY errors + warnings DESC, node, pod, service
LIMIT 20"""
F["q04"] = {
 "regex": rf"""WITH extractGroups(Line, '^(\\S+) (\\S+) \\S+ (\\S+) (\\S+) ') AS f
SELECT
    if(f[3] = '-', '', f[3]) AS node,
    if(f[4] = '-', '', f[4]) AS pod,
    if(f[2] = '-', '', f[2]) AS service,
    countIf(f[1] = 'error') AS errors,
    countIf(f[1] = 'warn') AS warnings
FROM {T}
WHERE {W5}
  AND match(Line, '^(?:error|warn) \\S+ otel-demo ')
{_q04_tail}""",
 "tokens_regex": rf"""WITH extractGroups(Line, '^(\\S+) (\\S+) \\S+ (\\S+) (\\S+) ') AS f
SELECT
    if(f[3] = '-', '', f[3]) AS node,
    if(f[4] = '-', '', f[4]) AS pod,
    if(f[2] = '-', '', f[2]) AS service,
    countIf(f[1] = 'error') AS errors,
    countIf(f[1] = 'warn') AS warnings
FROM {T}
WHERE {W5}
  AND hasAnyTokens(Line, 'error warn')
  AND match(Line, '^(?:error|warn) \\S+ otel-demo ')
{_q04_tail}""",
 "tokens_split": f"""WITH splitByChar(' ', Line, 6) AS f
SELECT
    if(f[4] = '-', '', f[4]) AS node,
    if(f[5] = '-', '', f[5]) AS pod,
    if(f[2] = '-', '', f[2]) AS service,
    countIf(f[1] = 'error') AS errors,
    countIf(f[1] = 'warn') AS warnings
FROM {T}
WHERE {W5}
  AND hasAnyTokens(Line, 'error warn')
  AND f[1] IN ('error', 'warn')
  AND f[3] = 'otel-demo'
{_q04_tail}""",
 "split": f"""WITH splitByChar(' ', Line, 6) AS f
SELECT
    if(f[4] = '-', '', f[4]) AS node,
    if(f[5] = '-', '', f[5]) AS pod,
    if(f[2] = '-', '', f[2]) AS service,
    countIf(f[1] = 'error') AS errors,
    countIf(f[1] = 'warn') AS warnings
FROM {T}
WHERE {W5}
  AND f[1] IN ('error', 'warn')
  AND f[3] = 'otel-demo'
{_q04_tail}""",
}

_q05_head = rf"""WITH
    {BODY} AS f_body,
    extractGroups(Line, '^\\S+ (\\S+) \\S+ \\S+ \\S+ (\\S+) ') AS f
SELECT
    toStartOfTenMinutes(Timestamp) AS bucket,
    if(f[1] = '-', '', f[1]) AS service,
    count() AS matches,
    uniqExact(if(f[2] = '-', '', f[2])) AS traces
FROM {T}
WHERE {W47}"""
_q05_tail = """GROUP BY bucket, service
ORDER BY bucket, service"""
F["q05"] = {
 "tokens_body": f"""{_q05_head}
  AND hasAllTokens(Line, 'cache full')
  AND hasAllTokens(lower(f_body), 'cache full')
  AND positionCaseInsensitive(f_body, 'cache full') > 0
{_q05_tail}""",
 "body_only": f"""{_q05_head}
  AND hasAllTokens(lower(f_body), 'cache full')
  AND positionCaseInsensitive(f_body, 'cache full') > 0
{_q05_tail}""",
 "tokens_line_pos_body": f"""{_q05_head}
  AND hasAllTokens(Line, 'cache full')
  AND positionCaseInsensitive(Line, 'cache full') > 0
  AND hasAllTokens(lower(f_body), 'cache full')
  AND positionCaseInsensitive(f_body, 'cache full') > 0
{_q05_tail}""",
}

_q06_head = rf"""WITH extract(Line, '^(?:\\S+ ){{5}}(\\S+)') AS f_trace
SELECT
    Timestamp,
    if(f_trace = '-', '', f_trace) AS trace_id,
    {BODY} AS body
FROM {T}
WHERE {W15}"""
_q06_tail = """ORDER BY Timestamp DESC, trace_id DESC, body DESC
LIMIT 100"""
F["q06"] = {
 "regex": rf"""{_q06_head}
  AND match(Line, '^error payment \\S+ \\S+ payment-6b86776f95-85lkx ')
{_q06_tail}""",
 "tokens_regex": rf"""{_q06_head}
  AND hasAllTokens(Line, 'error payment 6b86776f95 85lkx')
  AND match(Line, '^error payment \\S+ \\S+ payment-6b86776f95-85lkx ')
{_q06_tail}""",
 "startswith_regex": rf"""{_q06_head}
  AND startsWith(Line, 'error payment ')
  AND match(Line, '^error payment \\S+ \\S+ payment-6b86776f95-85lkx ')
{_q06_tail}""",
}

_q07_tail = """GROUP BY bucket, status_class
ORDER BY bucket, status_class"""
F["q07"] = {
 "regex": rf"""SELECT
    toStartOfFiveMinutes(Timestamp) AS bucket,
    concat(toString(intDiv(toUInt16OrZero(extract(Line, '^(?:\\S+ ){{7}}(\\S+)')), 100)), 'xx') AS status_class,
    count() AS requests
FROM {T}
WHERE {W24}
  AND match(Line, '^\\S+ frontend-proxy ')
{_q07_tail}""",
 "tokens_regex": rf"""SELECT
    toStartOfFiveMinutes(Timestamp) AS bucket,
    concat(toString(intDiv(toUInt16OrZero(extract(Line, '^(?:\\S+ ){{7}}(\\S+)')), 100)), 'xx') AS status_class,
    count() AS requests
FROM {T}
WHERE {W24}
  AND hasAllTokens(Line, 'frontend proxy')
  AND match(Line, '^\\S+ frontend-proxy ')
{_q07_tail}""",
 "tokens_split": f"""WITH splitByChar(' ', Line, 9) AS f
SELECT
    toStartOfFiveMinutes(Timestamp) AS bucket,
    concat(toString(intDiv(toUInt16OrZero(f[8]), 100)), 'xx') AS status_class,
    count() AS requests
FROM {T}
WHERE {W24}
  AND hasAllTokens(Line, 'frontend proxy')
  AND f[2] = 'frontend-proxy'
{_q07_tail}""",
 "split": f"""WITH splitByChar(' ', Line, 9) AS f
SELECT
    toStartOfFiveMinutes(Timestamp) AS bucket,
    concat(toString(intDiv(toUInt16OrZero(f[8]), 100)), 'xx') AS status_class,
    count() AS requests
FROM {T}
WHERE {W24}
  AND f[2] = 'frontend-proxy'
{_q07_tail}""",
}

_q08_head = rf"""WITH extractGroups(Line, '^\\S+ frontend-proxy (?:\\S+ ){{4}}(\\S+) \\S+ (\\S+) \\S+ \\S+ "python-requests/2\\.32\\.3" ') AS f
SELECT
    toStartOfMinute(Timestamp) AS minute,
    if(f[1] = '-', '', f[1]) AS method,
    count() AS requests,
    quantilesExact(0.5, 0.95, 0.99)(toUInt32OrZero(f[2])) AS p50_p95_p99_ms
FROM {T}
WHERE {W1}"""
_q08_tail = """GROUP BY minute, method
ORDER BY minute, method"""
F["q08"] = {
 "regex": rf"""{_q08_head}
  AND match(Line, '^\\S+ frontend-proxy (?:\\S+ ){{9}}"python-requests/2\\.32\\.3" ')
{_q08_tail}""",
 "tokens_regex": rf"""{_q08_head}
  AND hasAllTokens(Line, 'frontend proxy python requests')
  AND match(Line, '^\\S+ frontend-proxy (?:\\S+ ){{9}}"python-requests/2\\.32\\.3" ')
{_q08_tail}""",
}

_q09_head = rf"""WITH extractGroups(Line, '^\\S+ frontend-proxy (?:\\S+ ){{5}}(\\S+) (\\S+) (\\S+) ([^ ?]*)') AS f
SELECT
    if(f[4] = '-', '', f[4]) AS path,
    count() AS requests,
    countIf(toUInt16OrZero(f[1]) >= 500) AS errors_5xx,
    countIf(toUInt32OrZero(f[2]) >= 1000) AS slow_1s,
    round(avg(toUInt32OrZero(f[2])), 2) AS avg_duration_ms,
    sum(toUInt64OrZero(f[3])) AS bytes_sent
FROM {T}
WHERE {W47}"""
_q09_tail = """GROUP BY path
ORDER BY errors_5xx DESC, requests DESC, path
LIMIT 15"""
F["q09"] = {
 "regex": rf"""{_q09_head}
  AND match(Line, '^\\S+ frontend-proxy ')
{_q09_tail}""",
 "tokens_regex": rf"""{_q09_head}
  AND hasAllTokens(Line, 'frontend proxy')
  AND match(Line, '^\\S+ frontend-proxy ')
{_q09_tail}""",
 "tokens_split": f"""WITH
    splitByChar(' ', Line, 12) AS f,
    substringIndex(f[11], '?', 1) AS f_path
SELECT
    if(f_path = '-', '', f_path) AS path,
    count() AS requests,
    countIf(toUInt16OrZero(f[8]) >= 500) AS errors_5xx,
    countIf(toUInt32OrZero(f[9]) >= 1000) AS slow_1s,
    round(avg(toUInt32OrZero(f[9])), 2) AS avg_duration_ms,
    sum(toUInt64OrZero(f[10])) AS bytes_sent
FROM {T}
WHERE {W47}
  AND hasAllTokens(Line, 'frontend proxy')
  AND f[2] = 'frontend-proxy'
{_q09_tail}""",
}

_q10_head = rf"""WITH extractGroups(Line, '^(\\S+) (\\S+) ') AS f
SELECT
    Timestamp,
    if(f[2] = '-', '', f[2]) AS service,
    if(f[1] = '-', '', f[1]) AS severity,
    {BODY} AS body
FROM {T}
WHERE {W24}"""
F["q10"] = {
 "token_regex": rf"""{_q10_head}
  AND hasToken(Line, '{TRACE}')
  AND match(Line, '^(?:\\S+ ){{5}}{TRACE} ')
ORDER BY Timestamp, service, body""",
 "regex": rf"""{_q10_head}
  AND match(Line, '^(?:\\S+ ){{5}}{TRACE} ')
ORDER BY Timestamp, service, body""",
}

# Second-field variants of the `position` idiom (the first two fields are found with two position() calls instead
# of building an array), derived from the split forms so the rest of the statement cannot drift.
_P = "position(Line, ' ') AS p1, substring(Line, p1 + 1, position(Line, ' ', p1 + 1) - p1 - 1)"
F["q01"]["position"] = F["q01"]["split"].replace("WITH splitByChar(' ', Line, 3)[2] AS f_service", f"WITH {_P} AS f_service")
F["q03"]["position"] = (F["q03"]["split"]
                        .replace("WITH splitByChar(' ', Line, 3) AS f", f"WITH {_P} AS f_service, substring(Line, 1, p1 - 1) AS f_severity")
                        .replace("if(f[2] = '-', '', f[2]) AS service", "if(f_service = '-', '', f_service) AS service")
                        .replace("countIf(f[1] = 'error')", "countIf(f_severity = 'error')")
                        .replace("countIf(f[1] = 'warn')", "countIf(f_severity = 'warn')"))
assert "p1" in F["q01"]["position"] and "f[" not in F["q03"]["position"]

# The form used by the benchmark for each query: the one with the lowest geometric mean of its cold-like and hot
# time in raw/experiments/unstructured_forms.json (measured alone on one replica, benchmark settings). `--write` copies these into queries/qNN_unstructured.sql.
CHOSEN = {"q01": "split", "q02": "position", "q03": "split", "q04": "regex", "q05": "tokens_body",
          "q06": "regex", "q07": "tokens_regex", "q08": "regex", "q09": "tokens_regex", "q10": "token_regex"}

def structured_hash(client, sql):
    out = client.query(sql + "\nFORMAT JSONCompact", settings=QUERY_SETTINGS, timeout=1000)
    data = json.loads(out["text"])["data"]
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest(), len(data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--structured-table", default="bench.logs_structured")
    ap.add_argument("--queries")
    ap.add_argument("--replica")
    ap.add_argument("--repeat", type=int, default=2)
    ap.add_argument("--write", action="store_true", help="write the chosen forms to queries/ and exit")
    args = ap.parse_args()
    if args.write:
        for qid, name in CHOSEN.items():
            with open(os.path.join(ROOT, "queries", f"{qid}_unstructured.sql"), "w") as fh:
                fh.write(F[qid][name] + "\n")
            print(f"{qid}: {name}")
        return
    base = Client("BENCH")
    replica = args.replica or sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))[-1]
    client = base.pin(replica)
    out_path = os.path.join(ROOT, "raw", "experiments", "unstructured_forms.json")
    results = json.load(open(out_path)) if os.path.exists(out_path) else {}
    for qid, forms in F.items():
        if args.queries and qid not in args.queries.split(","):
            continue
        ssql = open(os.path.join(ROOT, "queries", f"{qid}_structured.sql")).read().strip().rstrip(";")
        ssql = ssql.replace("bench.logs_structured", args.structured_table)
        want, rows = structured_hash(client, ssql)
        results[qid] = {"structured_table": args.structured_table, "structured_sha256": want, "rows": rows, "replica": replica,
                        "settings": "benchmark settings (scripts/bench_settings.py)", "forms": {}}
        for name, sql in forms.items():
            rec = {"sql": sql}
            try:
                # same procedure as scripts/index_lab.py: drop the replica's caches, run four times, server-side durations
                got = [one_case(client, sql, f"{qid}-{name}|indexes_before_read") for _ in range(args.repeat)]
                hashes = sorted({h for g in got for h in g["result_sha256"]})
                rec.update(cold_like_ms=[g["cold_like_ms"] for g in got], hot_ms=[g["hot_ms"] for g in got],
                           marks_first_run=got[0]["marks_first_run"], marks_last_run=got[0]["marks_last_run"],
                           same_result_as_structured=(hashes == [want]))
            except QueryError as exc:
                rec["error"] = str(exc)[:400]
            results[qid]["forms"][name] = rec
            print(f"{qid} {name:<22} cold-like {rec.get('cold_like_ms')} ms  hot {rec.get('hot_ms')} ms  same result: {rec.get('same_result_as_structured')}"
                  + (f"  ERROR {rec['error'][:200]}" if "error" in rec else ""), flush=True)
        with open(out_path, "w") as fh:
            json.dump(results, fh, indent=1)


if __name__ == "__main__":
    main()
