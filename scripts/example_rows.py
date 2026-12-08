#!/usr/bin/env python3
"""Fetch a few records in both representations, for the report's "how a record becomes a log line" section.

For each chosen kind of record (an HTTP access log, an application error, a line without a trace) the script reads
one row from the structured table together with the line that the line format builds from its values, checks that
the unstructured table holds exactly that line at the same timestamp, and checks that the line parses back to
the structured values. (Timestamp, service and body alone do not identify a record where many records share a
timestamp, so the line is not looked up by them.)

Output: raw/load/example_rows.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chsql import Client, cluster_probe  # noqa: E402
import line_format  # noqa: E402

from dataset import MEASURE_VERSION_PREFIX, REPO, ROOT, setting  # noqa: E402,F401  see dataset.py

# The values below are those of the default dataset. A dataset under runs/ gives its own in dataset.json:
# structured_columns (the column names) and example_rows (window, picks with caption and condition, meanings).
_EX = setting("example_rows", {})
COLS = [c["name"] for c in setting("structured_columns", [])] or [
    "Timestamp", "ServiceName", "SeverityText", "TraceId", "K8sNamespace", "K8sNodeName", "K8sPodName", "UrlPath",
    "UserAgent", "HttpMethod", "HttpStatusCode", "DurationMs", "BytesSent", "Body"]
W = _EX.get("window", "Timestamp >= '2026-12-03 01:00:00' AND Timestamp < '2026-12-03 01:05:00'")
PICKS = [(p["caption"], f"{W} AND {p['where']}") for p in _EX["picks"]] if _EX.get("picks") else [
    ("an HTTP access log: every field is present", f"{W} AND HttpStatusCode = 200 AND UrlPath != '' AND TraceId != '' AND length(Body) < 400"),
    ("an application error with a trace id and no HTTP fields", f"{W} AND SeverityText = 'error' AND HttpStatusCode = 0 AND TraceId != '' AND length(Body) < 300"),
    ("a record without a trace id: absent values are written as -", f"{W} AND TraceId = '' AND HttpStatusCode = 0 AND length(Body) < 200"),
]
MEANING = {"SeverityText": "severity", "ServiceName": "service name", "K8sNamespace": "Kubernetes namespace", "K8sNodeName": "Kubernetes node",
           "K8sPodName": "Kubernetes pod", "TraceId": "trace id", "HttpMethod": "HTTP method", "HttpStatusCode": "HTTP status code",
           "DurationMs": "request duration in milliseconds", "BytesSent": "response size in bytes", "UrlPath": "URL path with query string",
           "UserAgent": "user agent", **_EX.get("meanings", {})}
P_SEVERITY, P_SERVICE, P_TRACE = (line_format.FIELDS.index(c) + 1 for c in ("SeverityText", "ServiceName", "TraceId"))


def main():
    base = Client("BENCH")
    client = base.pin(sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))[0])
    types = {r["name"]: r["type"] for r in client.rows("SELECT name, type FROM system.columns WHERE database = 'bench' AND table = 'logs_structured'")}
    fields = []
    for i, col in enumerate(line_format.FIELDS, 1):
        enc = ("number in decimal; <code>-</code> when 0" if col in line_format.NUMERIC
               else "double-quoted, <code>\\\"</code> and <code>\\\\</code> escaped; <code>-</code> when empty" if col in line_format.QUOTED
               else "bare token; <code>-</code> when empty; whitespace and backslash escaped")
        fields.append({"position": i, "column": col, "type": types[col], "meaning": MEANING[col], "encoding": enc})
    fields.append({"position": 13, "column": "Body", "type": types["Body"], "meaning": "the log message",
                   "encoding": "the rest of the line, verbatim (may contain spaces, quotes and newlines)"})
    rows = []
    for caption, where in PICKS:
        # The first row in a total order: the three leading keys as before, then every other column, so that the
        # pick does not depend on chance where records share timestamp, service and body.
        order = ", ".join(["Timestamp", "ServiceName", "Body"] + [c for c in COLS if c not in ("Timestamp", "ServiceName", "Body")])
        got = client.rows("SELECT " + ", ".join(f"toString({c}) AS {c}" for c in COLS) + ", expected_line" +
                          f" FROM (SELECT *, {line_format.line_expr(indent=' ')} AS expected_line"
                          f" FROM bench.logs_structured WHERE {where} ORDER BY {order} LIMIT 1)")
        if not got:
            continue
        s = got[0]
        expected = s.pop("expected_line")
        esc = lambda v: v.replace("\\", "\\\\").replace("'", "\\'")
        line = client.rows(f"SELECT Line FROM bench.logs_unstructured WHERE Timestamp = toDateTime64('{s['Timestamp']}', 9, 'UTC') "
                           f"AND Line = '{esc(expected)}' LIMIT 1")
        if not line:
            raise SystemExit(f"the unstructured table does not hold the line of: {caption}")
        parsed = client.rows(f"WITH extractGroups('{esc(line[0]['Line'])}', {line_format.PARSE_ALL}) AS g "
                             f"SELECT g[{P_SEVERITY}] AS sev, g[{P_SERVICE}] AS svc, g[{P_TRACE}] AS trace, g[13] AS body")[0]
        ok = (parsed["sev"] == (s["SeverityText"] or "-") and parsed["svc"] == (s["ServiceName"] or "-")
              and parsed["trace"] == (s["TraceId"] or "-") and parsed["body"] == s["Body"])
        if not ok:
            raise SystemExit(f"line does not parse back to the structured row: {caption}")
        rows.append({"caption": caption, "timestamp": s["Timestamp"], "line": line[0]["Line"], "structured": s})
    out = {"intro": "The unstructured table stores a timestamp column and one string per record. The string holds twelve values separated by "
                    "single spaces, always in the same order, followed by the message. No field names are written: a query finds a field by "
                    "its position. The structured table stores the same values as one typed column each.",
           "fields": fields, "rows": rows}
    path = os.path.join(ROOT, "raw", "load", "example_rows.json")
    with open(path, "w") as fh:
        json.dump(out, fh, indent=1)
    print(f"wrote {path}: {len(rows)} examples")
    for r in rows:
        print("  ", r["line"][:160])


if __name__ == "__main__":
    main()
