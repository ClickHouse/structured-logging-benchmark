#!/usr/bin/env python3
"""Run a file of named SQL statements and save each result next to the raw data.

Statements are separated by lines of the form `-- name: <identifier>`. Each result is written to
<outdir>/<identifier>.txt together with the statement that produced it, the replica that ran it and its query id.

Usage: run_sql_file.py <ENV_PREFIX: SRC|BENCH> <file.sql> <outdir> [--only name1,name2] [--replica <pod id>]
                       [--set NAME=value ...] [--suffix text]
The SRC prefix always runs with readonly=1. --replica sends every statement to one named replica.
--set replaces the placeholder @NAME@ in every statement, so that one statement can be run for several slices
of a table (a load split over the replicas); a statement that still holds a placeholder is refused. --suffix is
appended to the name of the result files, so that the runs of several slices do not overwrite each other.
"""
import argparse
import os
import re
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chsql import Client, QueryError  # noqa: E402


def parse(path):
    name, buf, out = None, [], []
    for line in open(path):
        m = re.match(r"^--\s*name:\s*(\S+)", line)
        if m:
            if name and "".join(buf).strip():
                out.append((name, "".join(buf).strip()))
            name, buf = m.group(1), []
        elif name is not None:
            buf.append(line)
    if name and "".join(buf).strip():
        out.append((name, "".join(buf).strip()))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("prefix"); ap.add_argument("path"); ap.add_argument("outdir")
    ap.add_argument("--only"); ap.add_argument("--replica")
    ap.add_argument("--set", action="append", default=[], metavar="NAME=value")
    ap.add_argument("--suffix", default="")
    args = ap.parse_args()
    only = set(args.only.split(",")) if args.only else None
    subst = dict(item.split("=", 1) for item in args.set)
    os.makedirs(args.outdir, exist_ok=True)
    client = Client(args.prefix)
    if args.replica:
        client = client.pin(args.replica)
    settings = {"readonly": 1} if args.prefix == "SRC" else {}
    # Keep the connection alive through the load balancer on long statements.
    settings.update({"send_progress_in_http_headers": 1, "http_headers_progress_interval_ms": 10000})
    failures = 0
    for name, sql in parse(args.path):
        if only and name not in only:
            continue
        for key, value in subst.items():
            sql = sql.replace(f"@{key}@", value)
        left = re.findall(r"@[A-Z][A-Z0-9_]*@", sql)
        if left:
            sys.exit(f"{name}: placeholder {left[0]} has no value; pass --set {left[0].strip('@')}=...")
        started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        qid = f"sqlfile-{os.path.splitext(os.path.basename(args.path))[0]}-{name}{args.suffix and '-' + args.suffix}-{uuid.uuid4().hex[:8]}"
        try:
            res = client.query(sql, settings=settings, query_id=qid, timeout=14400)
            body, status = res["text"], f"ok in {res['elapsed_s']:.2f}s"
        except QueryError as exc:
            body, status, failures = f"ERROR: {exc}\n", "error", failures + 1
        with open(os.path.join(args.outdir, name + (args.suffix and "." + args.suffix) + ".txt"), "w") as fh:
            fh.write(f"-- {name} | {args.prefix} | replica {args.replica or 'any'} | query_id {qid} | run at {started} | {status}\n")
            fh.write("\n".join("-- " + l for l in sql.splitlines()) + "\n\n")
            fh.write(body)
        print(f"{name:<38} {status:<18} {len(body.splitlines()):>6} lines", flush=True)
        if status == "error":
            print("   " + body.splitlines()[0][:300], flush=True)
            break   # later statements depend on earlier ones
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
