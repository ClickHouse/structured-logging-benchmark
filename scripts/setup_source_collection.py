#!/usr/bin/env python3
"""Create the named collection `src_otel` on the benchmark service.

The collection holds the source cluster's host and read-only credentials (taken from .env), so that the load
SQL can say `remoteSecure(src_otel, database = 'otel', table = 'otel_logs')` and no SQL file, query log or
result file ever contains a credential. Nothing secret is printed.

Usage: setup_source_collection.py
"""
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chcloud import load_env  # noqa: E402
from chsql import Client  # noqa: E402


def sql_quote(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def main():
    env = load_env()
    host = urllib.parse.urlparse(env["SRC_URL"]).hostname
    client = Client("BENCH", env)
    client.query("DROP NAMED COLLECTION IF EXISTS src_otel")
    client.query(
        "CREATE NAMED COLLECTION src_otel AS "
        f"host = {sql_quote(host)}, port = 9440, user = {sql_quote(env['SRC_USER'])}, password = {sql_quote(env['SRC_PASSWORD'])}",
        settings={"log_queries": 0})
    rows = client.scalar("SELECT count() FROM remoteSecure(src_otel, database = 'otel', table = 'otel_logs') "
                         "WHERE Timestamp < toDateTime64('2026-12-02 02:31:00', 9, 'UTC')")
    print(f"named collection src_otel created; test read through it returned {rows} rows")


if __name__ == "__main__":
    main()
