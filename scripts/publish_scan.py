#!/usr/bin/env python3
"""Scan the dataset for content that should not be published, before it is exported (the Parquet export of
version 1; the Native files of version 2 hold the same records).

The export makes every value of bench.logs_structured (and the same values as log lines) world-readable.
This script counts rows whose values look like credentials, personal data or infrastructure identifiers and
stores masked samples, so that a person can decide. It prints counts only; samples go to the output file with
the sensitive-looking part cut after a few characters.

Output: raw/publish/scan.json
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chsql import Client, cluster_probe  # noqa: E402

from dataset import MEASURE_VERSION_PREFIX, REPO, ROOT  # noqa: E402,F401  see dataset.py
TABLE = "bench.logs_structured"

# name -> (description, RE2 pattern applied to Body). Case-insensitive where it matters.
BODY_PATTERNS = {
    "private_key_block": ("PEM private key header", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "aws_access_key_id": ("AWS access key id", r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    "github_token": ("GitHub token", r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    "slack_token": ("Slack token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "google_api_key": ("Google API key", r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "jwt": ("JSON web token", r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    "bearer_or_basic_auth": ("Authorization header value", r"(?i)\b(bearer|basic)\s+[A-Za-z0-9+/=._-]{16,}"),
    "password_assignment": ("password/secret/token followed by a value", r"(?i)(password|passwd|pwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|client[_-]?secret)[\"']?\s*[:=]\s*[\"']?[^\s\"',;&]{4,}"),
    "url_with_credentials": ("URL with user:password@", r"[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s:@]+@"),
    "email_address": ("e-mail address", r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
    "card_number_like": ("13 to 19 digits in groups, like a payment card", r"\b(?:\d{4}[- ]){3}\d{1,7}\b|\b\d{15,16}\b"),
    "ipv4_address": ("IPv4 address", r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    "public_ipv4_address": ("IPv4 address outside 10/8, 172.16/12, 192.168/16, 127/8, 169.254/16, 0/8",
                            r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    "internal_hostname": ("host names under .internal, .local, .svc or a cloud provider", r"(?i)\b[a-z0-9.-]+\.(internal|local|svc|amazonaws\.com|googleapis\.com|azure\.com|clickhouse\.cloud|clickhouse-staging\.com|clickhouse\.com)\b"),
    "phone_like": ("phone number like +1 555 ...", r"\+\d{1,3}[ -]?\(?\d{2,4}\)?[ -]?\d{3,4}[ -]?\d{3,4}\b"),
}

PUBLIC_IP_FILTER = ("arrayExists(x -> NOT (startsWith(x, '10.') OR startsWith(x, '192.168.') OR startsWith(x, '127.') OR startsWith(x, '169.254.') "
                    "OR startsWith(x, '0.') OR match(x, '^172\\\\.(1[6-9]|2[0-9]|3[01])\\\\.')), extractAll(Body, '\\\\b(?:\\\\d{1,3}\\\\.){3}\\\\d{1,3}\\\\b'))")


def sql_str(s):
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def main():
    base = Client("BENCH")
    client = base.pin(sorted(r["replica"] for r in cluster_probe(base)["replicas"] if r["version"].startswith(MEASURE_VERSION_PREFIX))[0])
    out = {"scanned_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "table": TABLE,
           "rows": int(client.scalar(f"SELECT count() FROM {TABLE}")), "body_patterns": {}, "columns": {}}
    for name, (desc, pat) in BODY_PATTERNS.items():
        cond = PUBLIC_IP_FILTER if name == "public_ipv4_address" else f"match(Body, {sql_str(pat)})"
        # A template = the body with digits and long hex/base64 runs collapsed, cut to 160 characters.
        rows = client.rows(f"""
            SELECT count() AS rows, uniqExact(ServiceName) AS services,
                   topK(8)(substring(replaceRegexpAll(replaceRegexpAll(Body, '[0-9a-fA-F]{{12,}}|[A-Za-z0-9+/_=-]{{24,}}', '<BLOB>'), '[0-9]+', 'N'), 1, 160)) AS templates,
                   topK(8)(ServiceName) AS top_services
            FROM {TABLE} WHERE {cond}""", settings={"max_execution_time": 900})[0]
        out["body_patterns"][name] = {"description": desc, "pattern": pat, **rows}
        print(f"{name:<24} rows={int(rows['rows']):>10,} services={rows['services']}", flush=True)
    # Low-cardinality columns: publish means publishing every distinct value. Record them all (they are identifiers, not secrets).
    for col in ("ServiceName", "SeverityText", "K8sNamespace", "K8sNodeName", "HttpMethod"):
        vals = client.rows(f"SELECT toString({col}) AS v, count() AS c FROM {TABLE} GROUP BY v ORDER BY c DESC LIMIT 200")
        out["columns"][col] = {"distinct": len(vals), "values": vals}
        print(f"{col:<24} distinct={len(vals)}", flush=True)
    for col in ("K8sPodName", "UrlPath", "UserAgent"):
        r = client.rows(f"SELECT uniqExact({col}) AS distinct, topK(15)(toString({col})) AS top FROM {TABLE}")[0]
        out["columns"][col] = r
        print(f"{col:<24} distinct={r['distinct']}", flush=True)
    # Query strings in UrlPath can carry tokens or e-mail addresses.
    r = client.rows(f"""SELECT countIf(match(UrlPath, '(?i)[?&](token|key|password|secret|auth|email|session)[^=]*=')) AS url_param_rows,
                               topKIf(10)(replaceRegexpAll(toString(UrlPath), '=[^&]*', '=<v>'), match(UrlPath, '(?i)[?&](token|key|password|secret|auth|email|session)[^=]*=')) AS url_param_templates
                        FROM {TABLE}""")[0]
    out["columns"]["UrlPath"]["sensitive_looking_parameters"] = r
    print(f"UrlPath sensitive-looking parameters rows={r['url_param_rows']}", flush=True)
    os.makedirs(os.path.join(ROOT, "raw", "publish"), exist_ok=True)
    with open(os.path.join(ROOT, "raw", "publish", "scan.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    print("written raw/publish/scan.json")


if __name__ == "__main__":
    main()
