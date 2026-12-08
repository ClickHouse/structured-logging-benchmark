#!/usr/bin/env python3
"""Large run: remove what the ingestion measurement created on the ingestion service, and record its state.

    python3 runs/large/ingest_cleanup.py            show what is there, change nothing
    python3 runs/large/ingest_cleanup.py --drop     drop it, then show what is left

What is dropped: every table of the database bench_ingest (the tables of the cases), that database, the two
empty copies of the benchmark tables' definitions in bench, and the database bench. A table of bench that holds
rows is never dropped: on this service the two tables are empty definitions, and a table with rows would mean
that this is not the ingestion service. The named collection is dropped by scripts/gcs_write_key.py.

The record (raw/ingest/cleanup.json) holds the databases and tables before and after, the named collections,
the statements that are running and the merges, on every replica. A look that follows a drop is added to the
record of that drop (looks_after) and does not replace it. The service itself is left running.

This script addresses the ingestion service only (runs/large/ingest/.env), whatever the environment says.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["BENCH_DATASET"] = "large"
os.environ["BENCH_ENV_FILE"] = os.path.join(HERE, "ingest", ".env")     # never the first service
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
from chsql import Client, cluster_probe, short_host  # noqa: E402
from dataset import ROOT  # noqa: E402

OUT = os.path.join(ROOT, "raw", "ingest", "cleanup.json")
MEASUREMENT_DB, DEFINITIONS_DB = "bench_ingest", "bench"
DEFINITION_TABLES = ("logs_unstructured", "logs_structured")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def state(client):
    """What the service holds and does, as every replica reports it."""
    tables = client.rows("""
        SELECT t.database AS database, t.name AS name, t.engine AS engine, p.active_parts AS active_parts, p.rows AS rows
        FROM system.tables AS t
        LEFT JOIN (SELECT database, table, count() AS active_parts, sum(rows) AS rows FROM system.parts WHERE active GROUP BY database, table) AS p
               ON p.database = t.database AND p.table = t.name
        WHERE t.database NOT IN ('system', 'INFORMATION_SCHEMA', 'information_schema') ORDER BY database, name""")
    databases = [r["name"] for r in client.rows("SELECT name FROM system.databases WHERE name NOT IN ('system', 'INFORMATION_SCHEMA', 'information_schema') ORDER BY name")]
    collections = client.rows("SELECT hostName() AS host, name FROM clusterAllReplicas('default', system.named_collections) ORDER BY host, name")
    # The statement that lists them is left out. Its text is given another name than the column, because a filter on
    # `query` would otherwise test the shortened text.
    running = client.rows("SELECT hostName() AS host, query_id, elapsed, substring(query, 1, 120) AS statement "
                          "FROM clusterAllReplicas('default', system.processes) WHERE query NOT LIKE '%system.processes%' ORDER BY host")
    merges = client.rows("SELECT hostName() AS host, database, table, count() AS merges FROM clusterAllReplicas('default', system.merges) "
                         "GROUP BY host, database, table ORDER BY host, database, table")
    skip = "('system', 'INFORMATION_SCHEMA', 'information_schema')"
    dbs_all = client.rows(f"SELECT hostName() AS host, name FROM clusterAllReplicas('default', system.databases) WHERE name NOT IN {skip} ORDER BY host, name")
    tables_all = client.rows("SELECT hostName() AS host, database, name FROM clusterAllReplicas('default', system.tables) "
                             f"WHERE database NOT IN {skip} ORDER BY host, database, name")
    for rows in (collections, running, merges, dbs_all, tables_all):
        for r in rows:
            r["replica"] = short_host(r.pop("host"))
    per_replica = {}
    for r in dbs_all:
        per_replica.setdefault(r["replica"], {"databases": [], "tables": []})["databases"].append(r["name"])
    for r in tables_all:
        per_replica.setdefault(r["replica"], {"databases": [], "tables": []})["tables"].append(f"{r['database']}.{r['name']}")
    return {"at": now(), "databases": databases, "tables": tables, "named_collections": collections,
            "statements_running": running, "merges_running": merges, "per_replica": per_replica}


def main():
    drop = "--drop" in sys.argv[1:]
    base = Client("BENCH")
    probe = cluster_probe(base)["replicas"]
    client = base.pin(sorted(r["replica"] for r in probe)[0])
    record = {"replicas": [{k: r[k] for k in ("replica", "version", "uptime_s")} for r in probe], "before": state(client), "dropped": []}
    if drop:
        for t in record["before"]["tables"]:
            if t["database"] == DEFINITIONS_DB and (t["name"] not in DEFINITION_TABLES or int(t["rows"] or 0) != 0):
                raise SystemExit(f"{t['database']}.{t['name']} is not an empty definition table ({t['rows']} rows): nothing was dropped")
        for t in record["before"]["tables"]:
            if t["database"] in (MEASUREMENT_DB, DEFINITIONS_DB):
                statement = f"DROP TABLE IF EXISTS {t['database']}.{t['name']} SYNC"
                client.query(statement)
                record["dropped"].append({"at": now(), "statement": statement, "rows_it_held": int(t["rows"] or 0)})
        for db in (MEASUREMENT_DB, DEFINITIONS_DB):
            if db in record["before"]["databases"]:
                statement = f"DROP DATABASE IF EXISTS {db} SYNC"
                client.query(statement)
                record["dropped"].append({"at": now(), "statement": statement})
        time.sleep(3)
        record["after"] = state(client)
    last = record.get("after", record["before"])
    if not drop and os.path.exists(OUT):
        kept = json.load(open(OUT))
        if kept.get("dropped"):                                           # a look after the drop is added to its record
            kept.setdefault("looks_after", []).append({**record["before"], "replicas": record["replicas"]})
            record = kept
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(record, fh, indent=1)
    print(f"{last['at']} databases {last['databases']}; tables {[t['database'] + '.' + t['name'] + ' (' + str(t['rows'] or 0) + ' rows)' for t in last['tables']]}; "
          f"named collections {sorted({c['name'] for c in last['named_collections']})}; statements running {len(last['statements_running'])}; "
          f"merges running {[(m['replica'], m['database'] + '.' + m['table'], m['merges']) for m in last['merges_running']]}; "
          f"per replica {last.get('per_replica')}; dropped {len(record['dropped'])}")


if __name__ == "__main__":
    main()
