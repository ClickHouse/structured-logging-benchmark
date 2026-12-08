<!-- The text of runs/large/README.md. scripts/build_report.py fills every {{placeholder}} from the result files
     (scripts/findings.py lists the blocks) and writes the README. Comments like this one do not go into it. -->
# Structured vs unstructured logs in ClickHouse: 1 billion rows

The second benchmark of this repository, a test run: the design of the
[68-million-row benchmark](../small/README.md), repeated on one billion rows of another, much denser log dataset.

The same {{rows}} OpenTelemetry log records ({{time_from}} to {{time_to}} UTC, the first 29 minutes and 24
seconds of a deployment under synthetic load) were stored twice in one ClickHouse Cloud service ({{region}},
{{replicas}} replicas of {{base_gib}} GiB and {{base_vcpu}} vCPU):

- **unstructured**: a timestamp column and the whole log line as one string. Fields are found by position at
  query time.
- **structured**: one typed column per field, sorted by service, severity and time.

Both tables have a text index on their free text. Ten query pairs that must return identical results were run
against both. A multiplier is always unstructured ÷ structured: above 1 means the structured table was faster or
needed less.

The absolute times of this benchmark cannot be compared with those of the 68-million-row benchmark: the service is
in another region, runs a newer server version, reads table data through another path, and three of the ten
queries use other fields ([what differs](#what-differs-from-the-68-million-row-benchmark)). Each benchmark compares
its own two tables, and that comparison is what the two have in common.

| | |
|---|---|
| Results, as tables and charts | [The report](https://clickhouse.github.io/structured-logging-benchmark/#large), tab "1 billion rows". It is [`index.html`](../../index.html) at the top of the repository, one self-contained file. |
| How to repeat the measurement | [Reproduce this benchmark](#reproduce-this-benchmark) below, and [`reproduce/README.md`](../../reproduce/README.md) |
| Principles and assumptions of the benchmark | [`README.md`](../../README.md) at the top of the repository |
| The complete record of the work | [`methodology.md`](methodology.md): every step in order, every decision with its reason, what went wrong |

Every figure under "Headline results" to "Ingestion cost" below is computed from the result files under
[`raw/`](raw/) by the script that builds the report. None is typed by hand.

## Headline results

{{headline_table}}

## Findings

{{summary_items}}

## Results by query

Server-side time of each query on each table at the baseline size ({{base_gib}} GiB and {{base_vcpu}} vCPU per
replica). Cold is run 1 after the service was stopped and started and the caches of the replica were emptied,
read from object storage by the replica itself. "Regional cache" is run 2, the first run on the service's own
read path: its data comes from cache servers shared in the region. Hot is the fastest of runs 2 to 5 on the same
replica. × is unstructured ÷ structured.

{{query_table}}

The three queries whose hot value is marked were measured again on both tables in a control session, with the
thread limit switched off (see [Threads](#threads-a-default-of-this-server-version-that-the-baseline-met)):

{{control_table}}

The report shows, for every query, both SQL statements, the index use and every single run with the data it read
and where that data came from.

## Resource savings: how small can the structured service be?

The unstructured table stays on the baseline service. The structured table is measured again on smaller
services, with the same restart protocol. A ratio is the structured time at the smaller size ÷ the unstructured
time at the baseline size, per query: below 1 the smaller structured service is still faster. A size counts as
"equivalent or better" when the geometric mean of the {{queries}} ratios is at most {{threshold}}, judged
separately for cold and hot. The last ratio column divides by the unstructured hot times of the control session
for the three queries it measured.

{{sweep_table}}

Crossover, as tested:

{{crossover}}

What limits the smaller sizes:

{{sweep_items}}

The report converts these sizes into list prices and shows the ratio of every query at every size.

## Ingestion cost

Does structuring move cost from query time to insert time? Every case inserts all {{ingest_rows}} records with
one `INSERT ... SELECT`, executed by one replica of a second service of the same configuration, otherwise idle,
into an empty table with the benchmark table's definition. The records are read from Native files compressed with
zstd, the format in which a client such as a log collector sends blocks of rows to ClickHouse. CPU time and peak
memory are those of the INSERT statement as the server recorded them. The merges that follow run in the
background and are counted separately.

{{ingest_table}}

{{ingest_items}}

## Method

### What is compared

- **Same records.** One base snapshot was filled once from the source table, and both tables were built from it.
  Hash sums over every value of every row agree between the snapshot, the structured table and the fields parsed
  back out of every log line, and no line failed to parse. The snapshot in turn agrees with the source once the
  rewrite of card data, described below, is applied to the source in the same way.
- **Same questions.** Each of the ten queries exists in two forms that must return the identical result set.
  That was checked on the full tables before measuring, and again for every single run of the benchmark by
  hashing the result.
- **Same service and settings.** Both tables live in the same service and are queried with the same settings, by
  the same replica for a given query.
- **Query performance and the compute it needs, not storage.** The structured table keeps the complete message of
  every record, so both tables hold the same content. The table sizes are listed in the report for reference.
- **The design is carried over, not derived again.** The sort key, the codecs and the text index of the
  structured table, and the whole unstructured table, are those the 68-million-row benchmark chose by experiment
  on its own data. Two points were tested on the full structured table of this run before measuring: an index on
  the trace id for Q10, and whether each of the two minmax indexes reduces what its query reads. The tests and the
  decision are in the [methodology record](methodology.md) (decision LD7); the indexes that were measured are listed with the table
  sizes in the report.
- **One index was added: a bloom filter on the trace id.** The table of the other benchmark has none. In the
  tests it made the first run of Q10 faster (3.3 to 4.3 s against 5.2 to 7.6 s, read from object storage) and left
  repeated runs as they were (10 ms against 9 ms); it takes 235 MiB. The rule set before the tests asked for a
  gain in repeated runs as well. No index can give that, because the query condition cache already reduces a
  repeated run to the same seven granules, so the rule was revised on the figures of the test. A text index on the
  trace id made the first run faster still (1.7 to 1.9 s) and repeated runs slower (15 to 21 ms) at 3.46 GiB; it
  was not chosen. Both minmax indexes were kept: each reduces the granules its query reads on a first run, by 64%
  and by 39%, and neither made its query faster.

### What differs from the 68-million-row benchmark

- **The data.** This dataset is much denser, about 570,000 records per second, so one billion rows are its first
  29 minutes and 24 seconds, where the other benchmark covers 48 hours. Every record of that span is included,
  unsampled. The time windows and time buckets of the queries are a hundred times shorter to match: the longest
  window is 1,692 seconds, the shortest 9 seconds, the shortest bucket 600 milliseconds.
- **Six fields and three queries.** This data has no proxy access log. The six HTTP fields of the other benchmark
  are replaced by six fields this data has in volume: the gRPC status code of frontend errors; card type, loyalty
  level and amount of payments; product and quantity of cart operations. Q7 to Q9 keep their shape (a count over
  time by a code, exact percentiles over time by a category, a top list with counts, a mean and a sum) and read
  these fields. Each of the three also requires its field to be present, because otherwise one group that stands
  for "no value" dominates the result.
- **The full-text search matches far more.** Q5 searches for the same phrase, `cache full`. It is in 6.14% of the
  rows of its window here, against 0.21% there, because this half hour lies entirely inside the incident.
- **Far more errors.** 12.3% of the rows are errors, against 0.29% there.
- **Card data was rewritten.** 0.98% of the bodies are payment requests of the demo shop that held a full card
  number with its verification code. The numbers are made up by the demo's load generator, but they are
  well-formed. So when the snapshot was filled, every number that passes the check digit test of card numbers was
  replaced digit for digit and every verification code by another of the same length. No body holds such a
  number any more, no body changed its length, and no query reads the digits that changed.
- **The service.** Another region (AWS us-east-2), a newer server version (26.8.1) on all three replicas, a
  client machine in the region of the service, and another read path, described below.

### Protocol

- For every query and representation (a "group"): stop the service through the Cloud API and wait until it is
  stopped; start it; wait until it is ready. Ready means the API reports running, all three replicas answer, each
  reports the expected memory limit and the same server version, and nothing is merging or mutating.
- Check the row counts of both tables on the replica about to be measured.
- Empty every cache on the two replicas that will run the query with `SYSTEM DROP ... CACHE` statements, and
  record the cache state before and after.
- Run the query five times back to back on one replica, each with its own query id, then once on a second
  replica. Requests are held on one replica with a kept-alive connection.
- Run 1 is sent with `force_read_through_distributed_cache = 0` and reads from object storage; runs 2 to 6 use the
  service's own read path. The next section says why.
- Fixed order Q1 to Q10. Odd-numbered queries run the structured form first, even-numbered the unstructured form
  first. The measuring replica alternates from query to query; both forms of a query use the same one.
- **Cold** is run 1. **Hot** is the fastest of runs 2 to 5. Run 2, and run 6 on the second replica, are each a
  **first run through the regional cache** and are reported separately.
- Times are the server's own (`query_duration_ms` in `system.query_log`); the client-side time of every run is
  kept alongside. Data read, memory, CPU and where the bytes of a run came from are taken from the same log row.
- Nothing is retried. A query that fails or exceeds 30 minutes is recorded as an error or a timeout, shown as
  such, and left out of the aggregates, which state how many queries they cover.

### What "cold" and "hot" mean here: the read path

- **No cache on the replica's disk.** This service reads table files through the server's page cache, which is
  memory of the replica. What is not there comes from cache servers that are shared in the region, and they fetch
  from object storage what they do not hold.
- **A restart empties the page cache. Nothing a client may do empties the cache servers.** They are shared with
  other services, so `SYSTEM DROP DISTRIBUTED CACHE` was never run. On the service's own read path the first run
  after a restart is served by the cache servers wherever they have the data: cold for the replica, but not a read
  from object storage.
- **Cold is run 1, read from object storage by the replica itself.** Sent with
  `force_read_through_distributed_cache = 0` after the restart and the clearing of the caches, a query uses
  neither the page cache nor the cache servers. The harness proves that for every cold run from the counters of
  the run. A run 1 that did not read from object storage alone is marked invalid and gives no cold figure. One
  small file per table part, its column statistics, is loaded on the service's own path whatever a query sets;
  that much is accepted and recorded with the run.
- **Cold in this sense is not what a user of this service sees after a restart.** It is the state in which
  nothing is cached anywhere, and the one state that can be repeated without touching anything outside the
  service. What a user sees is the next item.
- **The first run through the regional cache** is run 2 on the measuring replica and run 6 on the second replica:
  the first run on the service's own read path on a replica whose page cache holds nothing of the query. Its data
  comes from the cache servers. What they read out of their own cache for it, and what they fetched from object
  storage at that moment, is recorded for every run and shown with every query in the report; the two can add up
  to more than the replica received, because the cache servers fetch more than was asked for. What the cache
  servers hold is outside the control of the benchmark.
- **Hot** is the fastest of runs 2 to 5, as in the other benchmark. The page cache is limited by the replica's
  memory and gives way to query memory, so a repeated query that reads more than fits there receives the rest from
  the cache servers again.
- **Query result cache: off** for every query (`use_query_cache = 0`). **Query condition cache: on**, the service
  default; it is emptied before run 1, applies to both representations, and is part of what the hot numbers
  measure.
- Skip and text indexes are evaluated before reading (`use_skip_indexes_on_data_read = 0`), for both
  representations.

### What the records of the baseline show about the read path

- **Every cold run read from object storage and from nowhere else.** After a restart the measuring replica held
  126 to 194 MiB in its page cache, which the server had read for itself. After the caches were emptied it held
  between nothing and 17.6 MiB, and no cold run used any of it. The twenty cold runs read 113.8 GiB from object
  storage. From the cache servers each received the column statistics of its table part, 13,002 bytes for the
  structured table and 4,611 bytes for the unstructured one, and nothing else. All twenty passed the check.
- **The first runs through the regional cache did not all meet the same state.** The twenty second runs received
  113.2 GiB from the cache servers, which held 61.7 GiB of what they delivered and fetched 52.4 GiB from object
  storage while the query ran. For the twenty runs on the second replica the figures are 113.9, 71.3 and 47.3 GiB.
  In 11 of these 40 runs the cache servers held less than a fifth of what the replica received, in 12 more than
  four fifths. Which case a run met depends on the zone its replica came up in after the restart and on what had
  been read there before. These times are therefore not times of one state, and one of them can be longer than the
  cold run of the same query (Q2 on the unstructured table: 27.5 against 25.2 seconds).
- **Repeated runs were served from the replica's memory, with one exception.** Of the 60 runs 3 to 5, 56 found
  everything in the page cache and one missed a single block. The unstructured Q5 received 3.2 to 6.5 GiB again
  from the cache servers in each of its three: the line column and the text index it reads, 23.0 GiB, do not fit
  into the page cache of a 32 GiB replica together.
- **How a cold run asks object storage for its data depends on the query, and the cold time follows it.** The
  unstructured queries that aggregate without a filter on the line (Q1 to Q3) read it in requests of 8.6 MiB:
  2,692 requests and 48.7 seconds for the 22.7 GiB of Q1. Those that filter on the line (Q4, Q5, Q7, Q8, Q9) read
  in requests of 0.66 to 0.68 MiB: 35,093 requests and 136.8 seconds for the 23.0 GiB of Q5, during which the
  query kept 2.4 of the replica's 8 vCPU busy and waited for object storage the rest of the time. The structured
  queries read in requests of 0.1 to 2.2 MiB. The cold multipliers of Q5, Q7 and Q9 (13.3, 48.9 and 33.1) include
  that wait.

### Threads: a default of this server version that the baseline met

- **The server lowers the number of threads of a query when little memory is free.** Version 26.8 gives a query
  at most one thread per GiB of memory that is free when its plan is built (setting
  `max_threads_min_free_memory_per_thread`, default 1 GiB). On this service the page cache counts as used memory,
  and on a 32 GiB replica it may grow to 27.0 GiB of the 28.8 GiB the server may use.
- **Three unstructured queries met it.** Q1, Q5 and Q9 read 22.7 GiB of the line column. After their first run on
  the service's own read path that data fills the page cache, 4.4 to 5.9 GiB stay free, and their runs 3 to 5 got
  four or five threads instead of eight. The server's log names the reduction for each of these nine runs. No
  structured query reads more than 1.9 GiB, and no other run of the baseline and no run of the resource sweep was
  lowered.
- **The baseline is reported as measured.** This is what the service does by default with a query whose data
  nearly fills a replica's memory. The affected hot values are marked, and a control session measured the three
  queries again on both tables with the limit switched off (`max_threads_min_free_memory_per_thread = 0` sent with
  every run), under the same protocol.
- **What the control shows.** With the limit off every run got eight threads. The three unstructured queries took
  31.5, 40.0 and 46.0 seconds hot, against 42.8, 55.2 and 68.9 in the baseline. Their hot multipliers are 5.94,
  12.5 and 56.1 in the control against 9.39, 18.8 and 97.3 in the baseline, and the hot geometric mean over the
  ten queries is 14.5 with the control's values for these three queries, against 16.7 as measured.
- **The control ran on another replica.** The service had replaced the replica that measured these three queries
  in the baseline. On the replica of the control the structured queries, which the limit does not touch, took 9 to
  16% longer hot than in the baseline, with as much more CPU time. A control time set against a baseline time
  therefore also contains the difference between two replicas. The multipliers of the control compare the two
  tables on one replica. That replica slows the structured queries more than the unstructured ones, so on the
  replica of the baseline the hot geometric mean with the limit off would probably lie between 14.5 and 15.0, the
  figure that results when only the unstructured times are taken from the control. That is an inference, not a
  measurement.
- **With the limit off the page cache is still too small for Q5.** Its repeated runs on the unstructured table
  received 12.9 to 13.7 GiB again from the cache servers each time, against 3.2 to 6.5 GiB in the baseline.
- **The limit is not particular to the unstructured table.** It applies to any query whose data nearly fills the
  memory of a replica. The structured table of this run is too small to meet it.

## Limitations

- **Not comparable with the other benchmark in absolute times.** Region, server version, read path, client
  location and three of the ten queries differ.
- **Half an hour of one incident.** 29 minutes of one deployment under synthetic load, all of it inside an
  incident. Other log mixes will give other numbers.
- **The design was tuned on the other dataset.** Sort key, codecs and the text index were chosen there and carried
  over. The ten query shapes were chosen there too, and the sort key favours queries that filter on a service or a
  severity.
- **A regular line format.** The log line has twelve fields in fixed positions, and no value in this dataset
  needed un-escaping. Extraction by position is close to the cheapest case for unstructured data.
- **One query at a time, on an idle service.** No concurrent queries, no inserts or merges during measurement.
  Both tables are fully merged into one part each, which production tables rarely are.
- **One replica executes a query,** as in the other benchmark, so that a run measures one replica.
- **Staging environment.** The service ran in the staging environment of ClickHouse Cloud. Latency on production
  hardware may differ.
- **Few samples for cold.** Each group has one cold run. A second cold sample exists for Q1, Q5 and Q9 on both
  tables, taken five to six hours later on another replica (the control session): the six times differ from the
  first by -0.4% to +12%. Hot is the best of four runs, not an average.
- **Hot values of three unstructured queries were measured with fewer threads.** See "Threads" above. With the
  values of the control session the hot geometric mean is 14.5 instead of 16.7.
- **The check of a cold run was restated once.** A cold run may receive one thing on the service's own path: the
  column statistics of its table part. The check first also limited the number of network packets in which that
  file arrives. One cold run of the sweep (Q8 at 12 GiB) received its 13,002 bytes in three packets instead of one
  or two and failed on that alone; every other counter of it equals those of the other cold runs of that table.
  The check now goes by size only, the stored records were evaluated again, and nothing was measured again.
- **The resource sweep gives a bound, not a crossover.** Every size down to 8 GiB and 2 vCPU per replica, the
  smallest the service accepts, met the limit. How much less than a quarter of the compute would still be enough
  was not measured. The unstructured table was measured at 32 GiB only.
- **Memory and CPU shrink together** in the sweep, because the service ties 1 vCPU to 4 GiB. For the structured
  table the measurements point to CPU as what the smaller sizes give up: its queries used about the same CPU time
  at every size, none came near a memory limit, and what a repeated query reads, at most 1.9 GiB compressed,
  stayed in the page cache of an 8 GiB replica. The unstructured table is another matter. Its largest queries
  already fill the page cache of a 32 GiB replica, so on a smaller replica it would lose more than CPU. That was
  not measured.
- **The sweep is not a sizing recommendation.** It compares query latency per unit of compute for single queries.
  A service also has to carry concurrent queries, ingestion and merges, and a 2 vCPU replica has little room for
  them. The ingestion measurement of this run found the insert cheaper for the structured table (27% less CPU) and
  the merges that follow dearer (9.6% more CPU), 2.3% less CPU together; without indexes the structured table was
  the dearer one to write. It ran at 32 GiB per replica only: how small a service can be that is sized by its
  ingestion load was not measured.
- **Ingestion was measured on a second service, as one bulk insert,** read from Native files compressed with zstd
  in a private bucket of another cloud provider and inserted in blocks of about a million rows, on one replica at
  32 GiB. That
  compares the two representations like for like. It is not a stream of small inserts arriving while queries run,
  and the cost of parsing in a collector was not measured. The files stand in for what a collector sends; no
  collector was involved. Two runs per case, one for each case without indexes. The controls of the other
  benchmark with other sources (Parquet files, tables inside the service) were not repeated.
- **The ingestion figures are not those of the service's defaults.** Every statement of the ingestion measurement
  was sent with `max_threads_min_free_memory_per_thread = 0` and
  `max_insert_threads_min_free_memory_per_thread = 0`, and the page cache of the replicas was emptied before each.
  Under the defaults the server gives an insert one insert thread per 4 GiB of memory that is free, and on this
  service the page cache counts as used. A first attempt under the defaults was discarded: the unstructured
  insert, which ran first, had four insert threads and the two cases after it had one, so its figures compared the
  order of the cases, not the tables. With the limits off both tables are written with the same threads; what a
  service under its defaults does depends on what its replicas read before the insert.
- **The replicas are not equally fast, and the service replaced them during the run.** One replica needed more CPU
  time than the others for the same work, at every size: 5 to 31% more for the repeated run of a structured query
  (Q3: 12.6 against 10.4 CPU-seconds) and 2 to 11% more for the same statement on the unstructured table. Why is
  not known. The multipliers of the baseline are not affected, because both tables of a query ran on the same
  replica. Two of the three replicas of the baseline were replaced during the sweep, so at 12 and 8 GiB every
  query was measured on another replica than in the baseline: a single ratio of the sweep can be off by about a
  fifth in either direction. No verdict is that close.
- **Codec choice differs by decision.** The structured message column uses ZSTD(6), the unstructured line the
  service default, ZSTD(1). The effect of the stronger codec on the queries was not measured on this data.
- **Money** is a conversion of the measured sizes at published list prices, not a bill.
- **The source files are not public.** The records of the snapshot, from which both tables were built, are public
  as files; the three source files, which hold the card numbers of the demo's payment requests as its load
  generator made them up, are not. A reader can repeat everything
  from the snapshot on, not the building of the snapshot.

## Reproduce this benchmark

Everything needed is public or in this repository. The script needs the address and the credentials of one
ClickHouse server (version 26.4 or later, doing nothing else during the run) and Python 3.9 or later, nothing
else: no ClickHouse Cloud API access, no package to install.

```bash
git clone https://github.com/ClickHouse/structured-logging-benchmark.git
cd structured-logging-benchmark

# a self-managed (open source) ClickHouse server: HTTP interface, port 8123; without a password, leave CLICKHOUSE_PASSWORD unset
python3 reproduce/run.py --dataset large --host localhost all

# a ClickHouse Cloud service: HTTPS, port 8443
export CLICKHOUSE_PASSWORD='the password of the user default'
python3 reproduce/run.py --dataset large --host <id>.<region>.<provider>.clickhouse.cloud --secure all
```

The script creates the two tables with the definitions of this benchmark in a database of its own
(`bench_repro_large`), loads the published files, checks row counts and content fingerprints against the published
values, checks that all ten query pairs return the same result from both tables, compares it with the result
published here, runs each query five times per table with the settings and the order used here, and writes the report page for your server
(`reproduce/results/large-<name>/index.html`). It needs 300 GiB of free storage on the server and downloads
35.4 GiB. [`reproduce/README.md`](../../reproduce/README.md) walks through the whole run: how to get a server if
you have none (the single ClickHouse binary, the Docker image, a ClickHouse Cloud service), a check of the setup
(`--files 2`), what to expect while it runs, how to tell whether your result agrees with this one, how to clean
up, what to do when a step fails, every option and what was tested.

One result of this benchmark depends on the server version. Five of its queries put their rows into time buckets
with `toStartOfInterval`. Servers of version 26.4 to 26.6 round a timestamp to the millisecond before they look
for its bucket, so Q8, the query with buckets of 600 ms, counts 6 of its 7,185 records in the next bucket there,
and 10 of its 106 rows differ from the published result by one. Servers from 26.11 on return the same buckets
with nine decimal places. Both tables agree with each other on every version, and the script says which case it
found. The table of versions is in
[`reproduce/README.md`](../../reproduce/README.md#5-does-your-result-agree-with-the-published-one).

### The data

The dataset is published as files in ClickHouse's Native format, compressed with zstd, written by ClickHouse on
the benchmark service and readable by anyone without credentials:

```
https://storage.googleapis.com/clickhouse-structured-logs-benchmark/1b/native/structured/logs_structured_NN.native.zst
https://storage.googleapis.com/clickhouse-structured-logs-benchmark/1b/native/unstructured/logs_unstructured_NN.native.zst
```

`NN` is `00` to `29`, one file per minute of `Timestamp` (the last holds 24 seconds); 60 files, 35.4 GiB in total
(15.1 GiB structured, 20.3 GiB unstructured), 999,979,001 rows in each form. The structured files hold the 14
typed columns; the unstructured files hold `Timestamp` and `Line`. The rows of every file are in time order. They
are the records of the snapshot from which both tables were built, with the generated card numbers as the snapshot
rewrote them.
[`reproduce/manifest.json`](reproduce/manifest.json) lists every file with its row count, time range, size and
checksum.

These are the files of the ingestion measurement of this run, which loaded them into tables with the definitions
of both benchmark tables: 999,979,001 rows in every load, and for the structured files the content fingerprints of
the benchmark tables. The measurement read them from a private bucket. The public files are copies of those, equal
in size and checksum file by file, and each was requested through its public URL without credentials
([`raw/publish/public_copy.json`](raw/publish/public_copy.json)).

### What a reproduction cannot repeat

The complete list is in [`reproduce/README.md`](../../reproduce/README.md#what-is-different-and-why-it-matters).
For this benchmark the main points are:

- **The restart and the read from object storage.** Cold here means run 1 after the service was stopped and
  started and the replica's caches were emptied, read from object storage by the replica itself. The script does
  not restart your server and sends no setting that changes the read path; it empties the server's caches with
  the same statements only, and says so in its report. There is no separate figure for a first run through a
  regional cache, and no sixth run on a second replica.
- **The resource sweep, the control session and the ingestion measurement.** Your server is measured at the size
  it has, under its defaults. The sweep reported here was driven through the ClickHouse Cloud API by
  `scripts/sweep.sh`, which runs `scripts/bench.py` at each size, the ingestion measurement by
  `scripts/ingest_test.py`; both need the credentials of a ClickHouse Cloud organisation (`.env.example` at the
  top of the repository names them).
- **The building of the snapshot.** The source files are not public.
- **The hardware.** Absolute times will differ. The comparison between the two tables on one server is what
  carries over.

## What is in this folder

| Path | What it holds |
|---|---|
| [`queries/`](queries/) | The ten query pairs and their catalogue (titles, time windows, the fields each query reads) |
| [`sql/`](sql/) | The table definitions and the statements that built and checked the snapshot and both tables |
| [`dataset.json`](dataset.json) | The constants of the run: the cut, the row count, the time windows, the fields of the log line, the server version and the read path the harness works with |
| [`raw/`](raw/) | Every raw record behind every number: each execution with its query id, configuration snapshots, table sizes, the ingestion measurement, the design tests, the checks |
| [`report/`](report/) | `run.json`, the facts of the run that are in no result file, and `findings.md`, the text of this README before its figures are filled in |
| [`reproduce/`](reproduce/) | What `reproduce/run.py` needs for this dataset: table definitions, the manifest of the published files, the check statements |
| [`ingest/`](ingest/) | The manifests and table definitions of the ingestion measurement |
| [`methodology.md`](methodology.md) | The complete record of what was done, in order, and every decision with its reason |
| `*.sh`, `*.py` | The scripts that are particular to this run: loading the source, building the snapshot and the tables, the design tests, the tests of the harness. The harness and the report builder are under [`scripts/`](../../scripts/) at the top of the repository, the same code for both benchmarks; `BENCH_DATASET=large` makes them work on this folder. |
