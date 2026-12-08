# Reproduce the benchmark on your own ClickHouse server

`run.py` loads the published dataset into a ClickHouse server you point it at, checks that the data is the same
as in the published run, runs the ten query pairs against both tables and writes a report in the same format as
the published one.

It needs credentials for one ClickHouse server and nothing else. It does not use the ClickHouse Cloud API, does
not resize or restart anything, and does not write outside the database you name.

## Requirements

- A ClickHouse server, version 26.4 or later (the published run used 26.4.1). The tables use the `text` index
  with a tokenizer and a preprocessor; older versions reject the `CREATE TABLE`.
- A user that may create a database and tables, insert, run `OPTIMIZE`, run `SYSTEM FLUSH LOGS`, read
  `system.query_log`, and (optional) run `SYSTEM DROP ... CACHE`.
- The server's query log must be on (it is in the default configuration). Every number in the report comes from
  `system.query_log`; the script checks this before it does anything else and stops if the log is missing.
- Outbound HTTPS from the server to `storage.googleapis.com` (the server downloads the Parquet files itself).
- About 25 GiB of free storage: the two tables take 6.5 and 3.8 GiB once merged, and merging needs headroom.
- Python 3.9 or later on the machine that runs the script. Standard library only, nothing to install.

## Run it

```bash
export CLICKHOUSE_PASSWORD='...'          # read from the environment, never written anywhere
python3 reproduce/run.py --host <host> --secure all
```

Options: `--port`, `--user` (default `default`), `--secure` (HTTPS, port 8443; without it HTTP, port 8123),
`--database` (default `bench_repro`), `--runs` (default 5), `--cold drop-caches|none`, `--name` (results folder).

`all` runs these steps in order. Each can be run on its own, and `load` skips a table that is already complete.

| Step | What it does |
|---|---|
| `create` | Creates the database and the two empty tables from `reproduce/sql/create_tables.sql` |
| `load` | `INSERT ... SELECT FROM url(...)` for every Parquet file, then merges each table to one part |
| `verify` | Row counts and content fingerprints of both tables must equal `reproduce/manifest.json` |
| `validate` | Each of the ten query pairs must return the identical result from both tables |
| `bench` | Per query and table: drop the server's caches, run the query 5 times, keep the server-side statistics of every run |
| `storage` | Compressed and uncompressed size of every column and index |
| `report` | Writes `reproduce/results/<name>/index.html` |

Results, including every raw record, are written to `reproduce/results/<name>/`.

## What is the same as the published run

- The data: `verify` fails unless both tables hold exactly the published records.
- The table definitions, with every codec written out (so a self-managed server, whose default codec is LZ4, builds
  the same tables as ClickHouse Cloud, whose default is ZSTD(1)).
- The ten query pairs (`queries/`), the query settings (`scripts/bench_settings.py`), five runs per query, the
  order of queries and of the two tables within a query.
- The definitions: "cold" is the first run, "hot" the fastest of the later runs; times are the server's
  `query_duration_ms`; the multiplier is unstructured time divided by structured time.

## What is different, and why it matters

- **Cold is not a restart.** The published cold number is the first run after the service was stopped and started
  and every cache of the measuring replica was then emptied with `SYSTEM DROP ...` statements. The script cannot
  restart your server. It runs
  `SYSTEM DROP FILESYSTEM CACHE`, `MARK CACHE`, `INDEX MARK CACHE`, `PRIMARY INDEX CACHE`, `TEXT INDEX CACHES`,
  `QUERY CONDITION CACHE` and `UNCOMPRESSED CACHE` before each group and calls the first run after that "cold".
  Statements your server or user does not accept are skipped and listed in the raw records. On a server with local
  disks the operating system's page cache is not cleared by any of this, so cold numbers there are warmer than the
  published ones. `--cold none` skips the drops.
- **No resource sweep.** The server is measured at the size it has.
- **One server.** If `--host` is a load balancer in front of several replicas, runs may land on different replicas.
  The published run pinned each query to one replica.
- **Hardware, storage and version** are yours. Expect different absolute times. The comparison between the two
  tables on the same server is what carries over.

## The data

Public, no credentials needed, 68,049,604 log records from an OpenTelemetry demo application
(synthetic shop traffic produced by load generators), 48 hours, in two forms (34 files, 5.6 GiB in total:
2.6 GiB structured, 2.9 GiB unstructured):

```
https://storage.googleapis.com/clickhouse-structured-logs-benchmark/structured/logs_structured_NN.parquet
https://storage.googleapis.com/clickhouse-structured-logs-benchmark/unstructured/logs_unstructured_NN.parquet
```

`NN` runs from `00` to `16`: one file per 3 hours of `Timestamp` (UTC). `reproduce/manifest.json` lists every
file with its row count, size and checksum, and the fingerprints `verify` compares against.

- `structured/`: 14 columns (`Timestamp`, `ServiceName`, `SeverityText`, `TraceId`, `K8sNamespace`, `K8sNodeName`,
  `K8sPodName`, `UrlPath`, `UserAgent`, `HttpMethod`, `HttpStatusCode`, `DurationMs`, `BytesSent`, `Body`).
- `unstructured/`: `Timestamp` and `Line`. A line holds the same thirteen values as the other columns of the
  structured file, as values only, in a fixed order, separated by spaces, with the message last. The exact rules
  are in `scripts/line_format.py` and in the report.

Both sets were written by ClickHouse from the benchmarked tables and read back before publication: row counts and
content hashes equal the tables' (`raw/publish/verify.json`).

To look at the data without loading it:

```sql
SELECT * FROM url('https://storage.googleapis.com/clickhouse-structured-logs-benchmark/structured/logs_structured_08.parquet', 'Parquet') LIMIT 5;
SELECT * FROM url('https://storage.googleapis.com/clickhouse-structured-logs-benchmark/unstructured/logs_unstructured_08.parquet', 'Parquet') LIMIT 5;
```

## How long it takes

Loading and merging dominate and depend on the server and on its network path to the bucket. The benchmark step
itself is 100 query executions; the slowest takes a few seconds on the published hardware.

## Rebuilding the published run itself

The published numbers come from `scripts/bench.py`, which also stops, starts and resizes a ClickHouse Cloud service
through the Cloud API (`scripts/chcloud.py`) and needs API keys in a private `.env` file that is not part of this
repository. `methodology.md` records every step and decision. The tables are created by `sql/02_unstructured.sql`
and `sql/03_structured.sql`.
