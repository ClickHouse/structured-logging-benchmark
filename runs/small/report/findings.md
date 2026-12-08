<!-- The text of runs/small/README.md. scripts/build_report.py fills every {{placeholder}} from the result files
     (scripts/findings.py lists the blocks) and writes the README. Comments like this one do not go into it. -->
# Structured vs unstructured logs in ClickHouse: 68 million rows

The default benchmark of this repository. Does parsing log lines into typed columns pay off?

The same {{rows}} OpenTelemetry log records ({{time_from}} to {{time_to}} UTC, two days of a demo application
with 19 services) were stored twice in one ClickHouse Cloud service ({{region}}, {{replicas}} replicas of
{{base_gib}} GiB and {{base_vcpu}} vCPU):

- **unstructured**: a timestamp column and the whole log line as one string. Fields are found by position at
  query time.
- **structured**: one typed column per field, sorted by service, severity and time.

Both tables have a text index on their free text. Ten query pairs that must return identical results were run
against both. A multiplier is always unstructured ÷ structured: above 1 means the structured table was faster or
needed less.

| | |
|---|---|
| Results, as tables and charts | [`index.html`](../../index.html) at the top of the repository, tab "68 million rows". One self-contained file: open it in a browser. |
| How to repeat the measurement | [Reproduce this benchmark](#reproduce-this-benchmark) below, and [`reproduce/README.md`](../../reproduce/README.md) |
| Principles and assumptions of the benchmark | [`README.md`](../../README.md) at the top of the repository |
| The complete record of the work | [`methodology.md`](methodology.md): every step in order, every decision with its reason, what went wrong |

Every figure under "Headline results" to "What causes the difference" below is computed from the result files
under [`raw/`](raw/) by the script that builds the report. None is typed by hand.

## Headline results

{{headline_table}}

## Findings

{{summary_items}}

## Results by query

Server-side time of each query on each table at the baseline size ({{base_gib}} GiB and {{base_vcpu}} vCPU per
replica). Cold is the first run after the service was stopped and started and the caches of the replica were
emptied. Hot is the fastest of runs 2 to 5 on the same replica. × is unstructured ÷ structured.

{{query_table}}

The report shows, for every query, both SQL statements, the index use and every single run with the data it read.

## Resource savings: how small can the structured service be?

The unstructured table stays on the baseline service. The structured table is measured again on smaller
services, with the same restart protocol. A ratio is the structured time at the smaller size ÷ the unstructured
time at the baseline size, per query: below 1 the smaller structured service is still faster. A size counts as
"equivalent or better" when the geometric mean of the {{queries}} ratios is at most {{threshold}}, judged
separately for cold and hot.

{{sweep_table}}

Crossover, as tested:

{{crossover}}

What limits the smaller sizes:

{{sweep_items}}

The report converts these sizes into list prices and shows the ratio of every query at every size.

## Ingestion cost

Does structuring move cost from query time to insert time? Every case inserts all {{ingest_rows}} records with
one `INSERT ... SELECT`, executed by one replica of the otherwise idle service, into an empty table with the
benchmark table's definition. The records are read from Native files compressed with zstd, the format in which a
client such as a log collector sends blocks of rows to ClickHouse. CPU time and peak memory are those of the
INSERT statement as the server recorded them. The merges that follow run in the background and are counted
separately.

{{ingest_table}}

{{ingest_items}}

### Does the source of the records change the result?

The same inserts with the records taken from somewhere else: Parquet files and tables inside the service, as
controls in the same session, and the figures of version 1 of this benchmark, which read tables.

{{ingest_source_table}}

{{ingest_source_items}}

## What causes the difference: typed columns, sort order, codecs, indexes

The two benchmarked tables differ in several ways at once. To separate them, the ten structured queries were also
run on the intermediate tables built during the design work, each a full copy of the same records in one part.
This is a side measurement outside the restart protocol: a first run is the first execution after the caches of
the replica were dropped, a repeated run is the fastest of the next three. Speed-ups are geometric means over the
ten queries.

{{decomposition_table}}

## Method

### What is compared

- **Same records.** One snapshot of the source table was copied once. Both tables were built from it, and hash
  sums over every value of every row agree between the snapshot, the structured table and the fields parsed back
  out of every log line.
- **Same questions.** Each of the ten queries exists in two forms that must return the identical result set.
  That was checked on the full tables before measuring, and again for every single run of the benchmark by
  hashing the result.
- **Same service and settings.** Both tables live in the same service and are queried with the same settings, by
  the same replica for a given query.
- **Query performance and the compute it needs, not storage.** The structured table keeps the complete message of
  every record, so both tables hold the same content and storage was not a question this benchmark set out to
  answer. The table sizes are listed in the report for reference. The structured table still came out 42% smaller
  on disk, mostly because of its sort order; the report shows where the difference comes from.
- **Both sides tuned.** The structured table's sort key, codecs and indexes were chosen by experiment. The
  unstructured queries were tuned too: for each one the fastest correct way of extracting the field was used, and
  the unstructured table has a text index over the whole line.

### Protocol

- For every query and representation (a "group"): stop the service through the Cloud API and wait until it is
  stopped; start it; wait until it is ready. Ready means the API reports running, all three replicas answer, each
  reports the expected memory limit, nothing is merging or mutating, and the same set of replicas is seen on four
  consecutive probes.
- Check the row counts of both tables from part metadata on the replica about to be measured.
- Empty every cache on the two replicas that will run the query, with the thirteen statements listed
  below (twelve `SYSTEM DROP ... CACHE` statements and `SYSTEM UNLOAD PRIMARY KEY`), and record the cache state
  before and after. A stop and start already removes a
  replica's local copy of table data; the statements make that explicit and checkable instead of assumed, whether
  or not a node is reused.
- Run the query five times back to back on one replica, each with its own query id, then once on a second
  replica. Requests are held on one replica with a kept-alive connection, so "this replica has already run this
  query" is certain for runs 2 to 5.
- Fixed order Q1 to Q10. Odd-numbered queries run the structured form first, even-numbered the unstructured form
  first. The measuring replica alternates from query to query; both forms of a query use the same one.
- **Cold** is run 1. **Hot** is the fastest of runs 2 to 5. Run 6, on the second replica, is a second
  post-restart sample.
- Times are the server's own (`query_duration_ms` in `system.query_log`); the client-side time of every run is
  kept alongside. Data read, memory and CPU come from the same log row.
- Only replicas that report the service's declared server version (26.4.1) are measured. Several times a session
  the service replaced the machine of a replica on its own during a start (a new pod name, the start taking about ten minutes
  instead of one). The harness waits until exactly three replicas are stable, then measures on two replicas of the
  declared version, whatever their names; every such event is recorded.
- Nothing is retried. A query that fails or exceeds 30 minutes is recorded as an error or a timeout, shown as
  such, and left out of the aggregates, which state how many queries they cover.

### What "cold" and "hot" mean here: cache behaviour

- **Query result cache: off** for every query (`use_query_cache = 0`). No run returns a stored result.
- **Query condition cache: on**, the service default. It remembers, per replica and in memory, which granules had
  no row matching a filter. A repeated selective query skips those granules. It is emptied before run 1, applies
  to both representations, and is part of what the hot numbers measure.
- **Local caches of a replica are emptied explicitly before run 1**: the disk cache in front of object storage
  (`SYSTEM DROP FILESYSTEM CACHE`), marks (`MARK CACHE`, `INDEX MARK CACHE`), primary keys (`PRIMARY INDEX CACHE`,
  `SYSTEM UNLOAD PRIMARY KEY`), `TEXT INDEX CACHES`, `QUERY CONDITION CACHE`, `UNCOMPRESSED CACHE`,
  `INDEX UNCOMPRESSED CACHE`, `QUERY CACHE`, `PAGE CACHE`, `MMAP CACHE` and `COMPILED EXPRESSION CACHE`. All are
  accepted by the service. The report shows, for each query, what the measuring replica's disk cache held before
  run 1 (about a megabyte: what the server's own log tables wrote in the seconds since) and after run 5.
- **What a restart alone leaves behind** was measured: 0.1 to 0.3 GiB in the disk cache a few minutes after a
  start, almost all of it the server's own log tables, plus one small statistics file per table part. No column
  data, marks or index of the benchmark tables, also on a pod that kept its identity across the restart.
- **The baseline was measured twice**, first with restarts only and then with the explicit clear (the session
  reported here). The first runs of both sessions fetched the same files: 4,969 against 5,077 requests to object
  storage, 246 mark files and 40 primary-index files in each, and no request at all on any repeat. Hot times were
  the same (ratio 0.99). Cold times were the same for the unstructured table and 11% slower for the structured
  table in the session reported, with identical CPU time: the difference is time spent waiting for object storage.
  The geometric-mean cold multiplier was 4.25 in the first session and 3.82 in this one. `methodology.md` compares
  the two query by query.
- **The clear does not leave the disk cache literally empty.** Seconds later it holds 0.2 to 52 MiB on replicas
  created during the day, and 48 to 146 MiB on the one replica that kept its identity all day. A separate probe
  after the sweep mapped every cached file to its table: after the clear everything left belonged to the server's
  own log tables (`system.part_log`, `system.metric_log`, `system.query_log` and similar), which the server writes
  and merges continuously, and nothing to the benchmark tables. The runs measured on a replica with such a
  remainder made as many requests to object storage as the same queries elsewhere. The verifier checks this for
  every group.
- So a **cold** run reads everything it needs from object storage for the first time, and a **hot** run finds its
  data in the replica's local caches and benefits from the condition cache. Real workloads sit between the two.
- **Not controllable on a managed service:** the operating system's page cache. It can only hold pages of the disk
  cache's own files, and those files are deleted by the first statement above.
- Skip and text indexes are evaluated before reading (`use_skip_indexes_on_data_read = 0`), for both
  representations. With the default, a text-index query does not benefit from the condition cache on repeats; the
  setting was better or equal for every query on both tables.

## Limitations

- **One dataset.** Two days of logs from one demo application, 19 services, 68 million rows. Other log mixes will
  give other numbers.
- **Ten queries, chosen up front, and the design was tuned on them.** The sort key favours queries that filter on
  a service or a severity: four of the ten filter on a service (Q6 to Q9) and one on severity (Q4), and the message
  search (Q5) gains too because its matches sit in one service. A workload dominated by other access paths (the
  trace lookup is the example here) would benefit less.
- **A regular line format.** The log line has twelve fields in fixed positions, and no value in this dataset
  needed un-escaping. Extraction by position is close to the cheapest case for unstructured data; irregular formats
  cost more or cannot be handled this way.
- **One query at a time, on an idle service.** No concurrent queries, no inserts or merges during measurement.
  Both tables are fully merged into one part, which production tables rarely are.
- **One replica executes a query.** Parallel replicas are switched off for every statement
  (`enable_parallel_replicas = 0`, `max_parallel_replicas = 1`). The default settings profile of this staging
  service switches them on in an automatic mode, and on this service executions that used them returned counts
  two or three times too high. The replicas ran two server versions, which is consistent with that, but the cause
  was not established. The equivalence check caught it on the final tables, before the benchmark was measured.
  The other two replicas add availability, not speed, in this benchmark.
- **Staging environment, mixed server versions.** The service ran in the staging environment of ClickHouse Cloud,
  where every three-replica service runs two replicas on 26.4.1 and one on 26.6.1. Only the 26.4.1 replicas were
  measured. Latency on production hardware may differ.
- **Few samples for cold.** Each group has one cold run on the measuring replica and one on a second replica. Cold
  times depend on object-storage latency at that moment: between the two baseline sessions a single structured cold
  time moved by between -19% and +44% with no change in the work done. Treat differences of a few tens of percent
  between cold numbers as noise. Hot is the best of four runs, not an average.
- **The resource sweep gives a bound, not a crossover.** Every size down to 8 GiB and 2 vCPU per replica, the
  smallest the service accepts, met the limit. How much less than a quarter of the compute would still be enough
  was not measured. The unstructured table was measured at 32 GiB only.
- **Memory and CPU shrink together** in the sweep, because the service ties 1 vCPU to 4 GiB. The measurements
  point to CPU as what the smaller sizes give up: the structured queries used the same CPU time at every size and
  none came near a memory limit. That holds for a table of a few GiB that fits in a small replica's local cache
  and memory; with data many times larger than a replica's memory, a small replica would lose more.
- **The sweep is not a sizing recommendation.** It compares query latency per unit of compute for single queries.
  A service also has to carry concurrent queries, ingestion and merges, and a 2 vCPU replica has little room for
  them. The ingestion measurement found that inserting needs about the same CPU for both tables and merging
  somewhat more for the structured one, so the saving applies to query load, not to ingestion load.
- **Ingestion was measured as one bulk insert,** read from Native files and inserted in blocks of about a million rows,
  compressed with zstd in a public bucket, on one replica at 32 GiB. That compares the two representations like for
  like. It is not a stream of small inserts arriving while queries run, and the cost of parsing in a collector was
  not measured. The files stand in for what a collector sends; no collector was involved. Two runs per case, one
  for the cases without indexes and for the controls with other sources; merge CPU varied between runs of the same
  table.
- **Codec choice differs by decision.** The structured message column uses ZSTD(6), the unstructured line the
  default ZSTD(1). On the structured table the stronger codec made a full scan of the message 14% faster; its
  effect on the unstructured queries was not measured.
- **Money** is a conversion of the measured sizes at published list prices, not a bill.

## Reproduce this benchmark

Everything needed is public or in this repository. The script needs the address and the credentials of one
ClickHouse server (version 26.4 or later, doing nothing else during the run) and Python 3.9 or later, nothing
else: no ClickHouse Cloud API access, no package to install.

```bash
git clone https://github.com/ClickHouse/structured-logging-benchmark.git
cd structured-logging-benchmark

# a self-managed (open source) ClickHouse server: HTTP interface, port 8123; without a password, leave CLICKHOUSE_PASSWORD unset
python3 reproduce/run.py --dataset small --host localhost all

# a ClickHouse Cloud service: HTTPS, port 8443
export CLICKHOUSE_PASSWORD='the password of the user default'
python3 reproduce/run.py --dataset small --host <id>.<region>.<provider>.clickhouse.cloud --secure all
```

The script creates the two tables with the definitions of this benchmark in a database of its own
(`bench_repro`), loads the published files, checks row counts and content fingerprints against the published
values, checks that all ten query pairs return the same result from both tables, compares it with the result
published here, runs each query five times per table with the settings and the order used here, and writes the report page for your server
(`reproduce/results/small-<name>/index.html`). It needs 50 GiB of free storage on the server and downloads
5.1 GiB. [`reproduce/README.md`](../../reproduce/README.md) walks through the whole run: how to get a server if
you have none (the single ClickHouse binary, the Docker image, a ClickHouse Cloud service), a check of the setup
(`--files 2`), what to expect while it runs, how to tell whether your result agrees with this one, how to clean
up, what to do when a step fails, every option and what was tested.

### The data

The dataset is published as files in ClickHouse's Native format, compressed with zstd, written by ClickHouse on
the benchmark service and readable by anyone without credentials:

```
https://storage.googleapis.com/clickhouse-structured-logs-benchmark/native/structured/logs_structured_NN.native.zst
https://storage.googleapis.com/clickhouse-structured-logs-benchmark/native/unstructured/logs_unstructured_NN.native.zst
```

`NN` is `00` to `16`, one file per three hours of `Timestamp`; 34 files, 5.1 GiB in total (2.55 GiB structured,
2.57 GiB unstructured). The structured files hold the 14 typed columns; the unstructured files hold `Timestamp`
and `Line`. The rows of every file are in time order, the order in which the records arrived; the same files are
the input of the ingestion measurement. Before publication every file was read back through its public URL: row
counts and content hashes equal those of the benchmarked tables. [`reproduce/manifest.json`](reproduce/manifest.json)
lists every file with its row count, size and checksum. Version 1 published the same records as Parquet; those
files are still in the bucket.

### What a reproduction cannot repeat

The complete list is in [`reproduce/README.md`](../../reproduce/README.md#what-is-different-and-why-it-matters).
For this benchmark the main points are:

- **The restart.** Cold here means "first run after the service was stopped and started and the replica's caches
  were then emptied". The script does not restart your server; it empties the server's caches with the same
  statements only, and says so in its report. It also has no sixth run on a second replica.
- **The resource sweep and the ingestion measurement.** Your server is measured at the size it has. The sweep
  reported here was driven through the ClickHouse Cloud API by `scripts/sweep.sh`, which runs `scripts/bench.py`
  at each size, the ingestion measurement by `scripts/ingest_test.py`; both need the credentials of a ClickHouse
  Cloud organisation (`.env.example` at the top of the repository names them).
- **The design experiments.** The choice of the sort key, the codecs and the form of each unstructured query is
  recorded above and in the methodology; the script uses the result.
- **The hardware.** Absolute times will differ. The comparison between the two tables on one server is what
  carries over.

## Versions

This is version {{version}} of the benchmark ({{version_date}}). Changed since version {{previous_version}}:

{{version_changes}}

Version {{previous_version}} is kept under [`{{previous_version_path}}`]({{previous_version_link}}); the `README.md` there says what was masked in it before the repository was published.

## What is in this folder

| Path | What it holds |
|---|---|
| [`queries/`](queries/) | The ten query pairs and their catalogue (titles, time windows, the fields each query reads) |
| [`sql/`](sql/) | The table definitions and the statements that built and checked the snapshot and both tables |
| [`raw/`](raw/) | Every raw record behind every number: each execution with its query id, configuration snapshots, table sizes, the ingestion measurement, the design experiments, the checks |
| [`report/`](report/) | `run.json`, the facts of the run that are in no result file, and `findings.md`, the text of this README before its figures are filled in |
| [`reproduce/`](reproduce/) | What `reproduce/run.py` needs for this dataset: table definitions, the manifest of the published files, the check statements |
| [`methodology.md`](methodology.md) | The complete record of what was done, in order, and every decision with its reason |
| [`version.json`](version.json) | The version of the benchmark and what changed since the one before |
| [`versions/v1/`](versions/v1/) | Version 1 of the benchmark. Its `README.md` says what was masked in it before the repository was published |
