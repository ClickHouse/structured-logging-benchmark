<!-- The text of README.md at the top of the repository. scripts/build_report.py fills every {{dataset.block}}
     from the result files of that dataset (scripts/findings.py lists the blocks) and writes README.md.
     Comments like this one do not go into it. -->
# Structured vs unstructured logs in ClickHouse: a benchmark

What does parsing log lines into typed columns buy in ClickHouse? This repository measures three things:

1. **Query time.** How much faster are log-analysis queries on typed columns than on raw log lines?
2. **Compute.** How much smaller can a service be and still answer the same queries as fast?
3. **Insert cost.** Does structuring move the cost from query time to insert time?

The short answers of the 68-million-row benchmark: repeated queries ran {{small.hot}} faster on the structured
table and first runs {{small.cold}} faster (geometric means over ten queries); a structured service with
{{small.smallest_gib}} GiB per replica kept up with the unstructured one at {{small.base_gib}} GiB; and the
insert of records that are already parsed cost {{small.ingest_cpu}} CPU for structured. The table below has both
benchmarks, and each has its own findings.

The same log records are stored twice in one ClickHouse Cloud service: **unstructured**, as a timestamp plus the
whole log line in one string column, and **structured**, as one typed column per field. Ten log-analysis queries
exist in two forms, one for each table, that must return the identical result. Both forms are measured under the
same protocol.

Everything is here: the queries, the table definitions, the scripts, every raw result, the complete record of the
work, and a script that repeats the comparison on your own ClickHouse server or ClickHouse Cloud service.

## The two benchmarks

The repository holds one framework and two datasets. Each benchmark compares its own two tables.

| | [68 million rows](runs/small/README.md) | [1 billion rows](runs/large/README.md) |
|---|---|---|
| Role | The default benchmark | A test run of the same design on a second, much denser dataset |
| Records | {{small.rows}} OpenTelemetry log records, two days | {{large.rows}} OpenTelemetry log records, 29 minutes |
| Service | ClickHouse Cloud, {{small.region}}, {{small.replicas}} replicas of {{small.base_gib}} GiB, server 26.4.1 | ClickHouse Cloud, {{large.region}}, {{large.replicas}} replicas of {{large.base_gib}} GiB, server 26.8.1 |
| Repeated queries (hot), geometric mean | **{{small.hot}}** faster structured ({{small.hot_range}}; faster on {{small.hot_faster}} queries) | **{{large.hot}}** faster structured as measured ({{large.hot_range}}; faster on {{large.hot_faster}} queries). {{large.hot_control}} when {{large.control_queries}} are taken from a second measurement with the server's thread limit switched off (the findings explain why) |
| First run (cold), geometric mean | **{{small.cold}}** faster structured ({{small.cold_range}}; faster on {{small.cold_faster}}) | **{{large.cold}}** faster structured ({{large.cold_range}}; faster on {{large.cold_faster}}) |
| Compressed data read per query (hot) | {{small.data_read}} less | {{large.data_read}} less |
| Smallest structured service that kept up with unstructured at {{small.base_gib}} GiB | {{small.smallest_gib}} GiB per replica, {{small.smallest_less}} less memory and CPU (the smallest size the service accepts) | {{large.smallest_gib}} GiB per replica, {{large.smallest_less}} less memory and CPU (the smallest size the service accepts) |
| CPU of the insert, records already parsed | {{small.ingest_cpu}} for structured | {{large.ingest_cpu}} for structured |
| CPU of insert and merges together | {{small.ingest_total_cpu}} for structured | {{large.ingest_total_cpu}} for structured |
| CPU of the insert when ClickHouse parses the line | {{small.ingest_parse_cpu}} times the unparsed insert | {{large.ingest_parse_cpu}} times the unparsed insert |
| Findings, method, limitations | [`runs/small/README.md`](runs/small/README.md) | [`runs/large/README.md`](runs/large/README.md) |

A multiplier is always unstructured ÷ structured: above 1 means the structured table was faster or needed less.
These figures are computed from the result files when the report is built. Read them with the findings of each
benchmark, which say what each figure covers and what limits it: which queries go the other way, which values are
marked and why, and how many samples a figure rests on.

Absolute times of the two benchmarks cannot be compared with each other. The services differ in region, server
version and the way they read table data, and three of the ten queries use other fields in the second dataset.

## Where to look

| If you want | Open |
|---|---|
| The results as tables and charts | The report: <https://clickhouse.github.io/structured-logging-benchmark/>. It is [`index.html`](index.html) of this repository, one self-contained file, which also opens in a browser from a clone. Two tabs at the top choose the benchmark. |
| What the results mean, with method and limitations | [`runs/small/README.md`](runs/small/README.md) and [`runs/large/README.md`](runs/large/README.md) |
| To repeat a benchmark on your own server or service | [`reproduce/README.md`](reproduce/README.md), and the quick start below |
| The method, written for review | [`REVIEW.md`](REVIEW.md) |
| The complete record: every step, every decision with its reason, what went wrong | [`runs/small/methodology.md`](runs/small/methodology.md) and [`runs/large/methodology.md`](runs/large/methodology.md) |
| The queries | [`runs/small/queries/`](runs/small/queries/) and [`runs/large/queries/`](runs/large/queries/) |

## Reproduce a benchmark

One script repeats the comparison of the two tables on a single self-managed (open source) ClickHouse server of
version 26.4 or later, or on a ClickHouse Cloud service. It needs the address and the credentials of one server
and Python 3.9 or later. It uses the Python standard library only, needs no ClickHouse Cloud API access, resizes
and restarts nothing, and creates tables only in a database of its own. Use a server that does nothing else
during the run: the script empties the server's caches before every measurement.

```bash
git clone https://github.com/ClickHouse/structured-logging-benchmark.git
cd structured-logging-benchmark

# a self-managed ClickHouse server (HTTP interface, port 8123); without a password, leave CLICKHOUSE_PASSWORD unset
python3 reproduce/run.py --dataset small --host localhost all

# a ClickHouse Cloud service (HTTPS, port 8443)
export CLICKHOUSE_PASSWORD='the password of the user default'
python3 reproduce/run.py --dataset small --host <id>.<region>.<provider>.clickhouse.cloud --secure all
```

`--dataset small` is the 68-million-row benchmark (5.1 GiB to download, 50 GiB of free storage);
`--dataset large` is the 1-billion-row benchmark (35.4 GiB to download, 300 GiB of free storage). The script
creates both tables, loads the published files, checks row counts and content fingerprints against the published
values, checks that the ten query pairs return the same result from both tables, compares it with the published
result, measures every query on both tables and writes the report page for your server. A run ends with its
headline figures next to the published ones.

No server at hand? [`reproduce/README.md`](reproduce/README.md) walks through three ways to get one (the single
ClickHouse binary, the Docker image, a ClickHouse Cloud service) and through the whole run: a check of the setup
that takes a few minutes, what to expect while it runs, how to tell whether your result agrees with the published
one, how to clean up, and what to do when a step fails. It also lists what was tested and everything a
reproduction does not repeat (the restart of a managed service, the resource sweep and the ingestion measurement
among them).

## Principles

The rules the benchmark was run under. Each was decided before the measurement it governs, and the record of
every decision is in the methodology file of the dataset.

- **Same records.** Both tables are built from one snapshot that was copied once and never changed. Hash sums over
  every value of every row agree between the snapshot, the structured table and the fields parsed back out of
  every log line.
- **Same questions.** Each query exists in two forms that must return the identical result set. That is checked
  on the full tables before any measurement, and again for every single measured run by hashing its result.
- **Same conditions.** Both tables live in the same service and are queried with the same settings, and the two
  forms of a query are measured on the same replica.
- **Both sides at their best.** The sort key, codecs and indexes of the structured table were chosen by
  experiment. The unstructured queries were tuned too: each uses the fastest correct way of extracting its fields,
  and the unstructured table has a text index over the whole line. (The experiments were made on the
  68-million-row benchmark; the 1-billion-row benchmark carries the design over, as its findings describe.)
- **Cold is proven, not assumed.** Before every query and table the service is stopped and started, the caches of
  the measuring replicas are emptied explicitly, and the cache state is recorded before and after.
- **No stored results.** The query result cache is off for every query. The query condition cache, a default of
  the service, stays on for both tables and is emptied before the first run.
- **Row counts first.** The row counts of both tables are verified before any query is measured.
- **Server-side times, every run kept.** Times are the server's own. Every execution is stored with its query id,
  what it read, its memory and its CPU time. Nothing is retried: a failure or a timeout is recorded, shown as such
  and left out of the aggregates, which state how many queries they cover.
- **Every number comes from a raw file.** The report page and the findings are generated from the raw result
  files by one script, and a second script recomputes the numbers from the same files with code of its own and
  compares.
- **Reproducible by anyone.** The datasets are published as files, and one script repeats the comparison on a
  single ClickHouse server of version 26.4 or later or on a ClickHouse Cloud service.
- **Limits are stated next to the results.** Every finding says how many queries it covers; what was not measured
  is listed under the limitations of each benchmark.
- **The source was only read, and no secret is in the repository.** The cluster the records were copied from was
  never written to. Credentials live in private `.env` files that git ignores; the ids and addresses of
  accounts, services and machines are kept out of every file.

## Assumptions

What the benchmark takes as given. Where one of these does not hold for you, the numbers will differ.

- **The log line is regular.** Twelve fields in fixed positions, and no value needs un-escaping. Extraction by
  position is close to the cheapest case for unstructured data; irregular formats cost more or cannot be handled
  this way. This favours the unstructured table.
- **The structured table keeps the complete message.** Both tables hold the same content, so storage is not a
  question this benchmark set out to answer. Table sizes are reported for reference.
- **The workload is ten queries, chosen up front.** They cover aggregations over time, filters on service,
  severity and pod, a full-text search, percentiles, a top list and a lookup by trace id. The design of the
  structured table was tuned on them (on the 68-million-row benchmark), and its sort key favours queries that
  filter on a service or a severity.
- **One query at a time, on an idle service.** No concurrent queries and no inserts or merges during a
  measurement. Both tables are fully merged into one part.
- **One replica executes a query.** The other replicas add availability, not speed, in this benchmark.
- **The aggregate is a geometric mean over the ten queries.** Every query counts the same, whatever its absolute
  time. The findings also give the range and name the queries that go the other way.
- **Cold and hot are two ends.** Cold is the first run with nothing cached, hot the fastest of four repeated runs.
  Real workloads sit between the two.
- **"Equivalent or better" has a fixed limit.** A smaller structured service counts as keeping up when the
  geometric mean of its times is at most 1.10 times the unstructured times at the baseline size, judged separately
  for cold and hot.
- **Memory and CPU shrink together.** ClickHouse Cloud ties 1 vCPU to 4 GiB, so the resource sweep cannot separate
  the two.
- **Ingestion is one bulk insert.** The records are read from Native files and inserted in blocks of about a
  million rows, on one replica. That compares the two tables like for like. It is not a stream of small inserts
  from collectors, and the cost of parsing in a collector was not measured.
- **Money is a conversion.** Sizes are converted at published list prices. That is not a bill.
- **The services ran in the staging environment of ClickHouse Cloud.** Latency on production hardware may differ.

## Definitions

| Term | Meaning |
|---|---|
| group | One query on one table: a restart, an explicit clearing of the caches, then six runs |
| cold | Server-side time of run 1, the first execution after the restart and the clearing of the caches |
| hot | The fastest server-side time of runs 2 to 5 on the same replica |
| second replica | Run 6, on another replica: a second post-restart sample |
| multiplier | Unstructured time ÷ structured time. Above 1 the structured table is faster |
| resource sweep | The structured table measured again with the service resized to 24, 16, 12 and 8 GiB per replica, against the unstructured table at 32 GiB |
| ratio (resource sweep) | Structured time at a smaller size ÷ unstructured time at the baseline size. At most 1.10 on the geometric mean counts as "equivalent or better" |
| first run through the regional cache | 1-billion-row benchmark only: run 2, the first run on the service's own read path. Cold there is run 1 read from object storage by the replica itself |

## How the report is generated

Nothing in the report is written by hand.

```bash
python3 scripts/build_report.py      # writes index.html, README.md, runs/small/README.md and runs/large/README.md
python3 scripts/verify_report.py     # recomputes the numbers from the raw files; must end with "0 problems"
```

- `scripts/build_report.py` reads the raw result files of every dataset (`runs/<dataset>/raw/`) and embeds the
  computed data in the page template (`report/template.html`). The page draws its tables and charts from that
  data in the browser. It needs no network access and no credentials.
- The same data fills the findings of each benchmark: `runs/<dataset>/report/findings.md` is the text, with a
  placeholder for every computed sentence and table, and `scripts/findings.py` computes them. This README is
  generated the same way from `report/readme.md`.
- `scripts/verify_report.py` recomputes every headline number from the raw files with code of its own, checks
  the conditions the method relies on run by run, and checks that the READMEs in the repository are what the
  current result files give.
- A reproduction run builds the same page from its own results.
- GitHub Pages serves the files of the branch `main` as they are, so the report at
  <https://clickhouse.github.io/structured-logging-benchmark/> is the committed `index.html`. The empty file
  `.nojekyll` tells Pages to publish the files without building a site from them.

## Layout

| Path | Content |
|---|---|
| [`index.html`](index.html) | The report: results of both benchmarks as tables and charts, generated. Served at <https://clickhouse.github.io/structured-logging-benchmark/> |
| [`runs/small/`](runs/small/) | The 68-million-row benchmark, the default: findings (`README.md`), queries, table definitions, raw results, the complete record (`methodology.md`), version 1 |
| [`runs/large/`](runs/large/) | The 1-billion-row benchmark, with the same layout |
| [`reproduce/`](reproduce/) | The reproduction script (`run.py`), its instructions, a configuration for a local server (`server/config.xml`) and the logs of the runs it was tested with (`tests/`) |
| [`scripts/`](scripts/) | The framework, shared by both datasets: service management, the benchmark harness, design experiments, table-size and ingestion measurements, report builder and verifier |
| [`report/`](report/) | The page template (`template.html`) and the text of this README (`readme.md`) |
| [`REVIEW.md`](REVIEW.md) | The method and approach, written for review |
| [`.env.example`](.env.example) | The variables the measurement scripts expect, without values |

Every script under `scripts/` works on one dataset, named by the environment variable `BENCH_DATASET`
(`small` by default, or `large`). A further dataset is a further folder under `runs/` with the same layout.

## Running the original measurement

The reproduction script covers the comparison of the two tables on one server. The published runs did more:
they stopped, started and resized a ClickHouse Cloud service through its API before every query, and measured
ingestion. `scripts/bench.py` (the harness), `scripts/sweep.sh` (the resource sweep, which runs the harness at each size) and `scripts/ingest_test.py`
(the ingestion measurement) do that. They need a ClickHouse Cloud organisation and an API key, in a private
`.env` file as [`.env.example`](.env.example) describes, and they stop and resize the service they are pointed
at. The methodology file of each dataset records how each step was run.

## Credentials and data

No credential is stored in this repository. The measurement scripts read private `.env` files, which git
ignores; the reproduction script reads its password from the environment variable `CLICKHOUSE_PASSWORD`.
The ids and addresses of accounts, services and machines are kept out of every file, and replicas appear under
short names.

The datasets are synthetic. The 68-million-row dataset holds logs of the OpenTelemetry demo application under
generated load. The 1-billion-row dataset comes from a second deployment under synthetic load; by its content it
is the same application, which is an inference from the data. Names, e-mail addresses and postal addresses in
them are generated test data. In the 1-billion-row dataset the card numbers and verification codes that the
demo's payment requests carry, which its load generator makes up, were replaced digit for digit before anything
was measured or published.

## Licence

[Apache License 2.0](LICENSE).
