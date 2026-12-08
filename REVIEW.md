# Structured vs unstructured logs in ClickHouse Cloud: methodology for review

This describes what the benchmark tests and how: the two tables, the queries, what one measurement run looks
like, how "cold" and "hot" are defined, and how the resource comparison works. It is written for reviewing the
approach. Results are at the end, for context.

Status on 2026-12-05, 03:50 UTC: all three measurements are complete: the baseline, the resource comparison
and the ingestion measurement. A control for the table sizes was added afterwards. This is the second version
of the benchmark. In it the ingestion measurement was repeated with the records read from Native files, the
format in which a collector sends them, and the published dataset is now those files. The query results, the
resource comparison and the table sizes are the measurements of the first version and were not run again. A
test run of the same benchmark on a second dataset of one billion rows was added on 2026-12-04 and 2026-12-05.
It has its own section in this document. Its records were published as files on 2026-12-07. Since 2026-12-08
either benchmark can be repeated from the published files on a single ClickHouse server or on a ClickHouse
Cloud service; the last section says what such a repetition covers and what it cannot repeat. All services are
stopped and their data is kept.

## What is being tested

Logs can be stored in ClickHouse as they arrive, one string per record, or parsed into typed columns. The
benchmark asks three things about the second option:

1. How much faster are typical log queries, on a first (cold) execution and on repeated (hot) executions?
2. How much smaller can the service be for the structured table before it is slower than the unstructured
   table on the full-size service?
3. Does writing the structured table cost more CPU or memory at insert time?

Storage is deliberately not a question. The structured table keeps the complete message of every record, so
both tables hold the same content. The structured table still came out 42% smaller on disk, mostly because of
its sort order. That is reported at the end of the results as an observation, not as an answer the benchmark
was designed to give.

## The two tables

Both tables hold the same 68,049,604 records and live in the same service.

**Unstructured.** A timestamp column and one string per record. The string holds twelve values in fixed
positions, separated by spaces, followed by the original message. There are no field names in it: a query
finds a field by its position. A missing value is `-`.

```
severity service namespace node pod trace_id method status duration_ms bytes_sent url_path "user agent" <message>
```

```
error payment otel-demo gke-clickstack-demo-demo-pool-0280ddea-bl4r payment-6b86776f95-85lkx 0166f9b785be0578eef3271920f324ef - - - - - - Visa cache full: cannot add new item.
```

```sql
CREATE TABLE logs_unstructured
(
    Timestamp DateTime64(9, 'UTC'),
    Line String,
    INDEX idx_line Line TYPE text(tokenizer = splitByNonAlpha, preprocessor = lower(Line))
)
ORDER BY Timestamp
```

**Structured.** The same values as one typed column each, plus the message unchanged.

```sql
CREATE TABLE logs_structured
(
    Timestamp DateTime64(9, 'UTC') CODEC(Delta(8), ZSTD(1)),
    ServiceName LowCardinality(String),
    SeverityText LowCardinality(String),
    TraceId String,
    K8sNamespace LowCardinality(String),
    K8sNodeName LowCardinality(String),
    K8sPodName LowCardinality(String),
    UrlPath LowCardinality(String),
    UserAgent LowCardinality(String),
    HttpMethod LowCardinality(String),
    HttpStatusCode UInt16,
    DurationMs UInt32 CODEC(T64, ZSTD(1)),
    BytesSent UInt64 CODEC(T64, ZSTD(1)),
    Body String CODEC(ZSTD(6)),
    INDEX idx_body Body TYPE text(tokenizer = splitByNonAlpha, preprocessor = lower(Body)),
    INDEX idx_duration DurationMs TYPE minmax,
    INDEX idx_status HttpStatusCode TYPE minmax
)
ORDER BY (ServiceName, SeverityText, Timestamp)
```

Columns without a codec use the service default, ZSTD(1). Both tables are fully merged into one part and are
not partitioned.

The intent is a fair unstructured baseline and the best reasonable structured table:

- The unstructured table still has a typed timestamp and is sorted by it, because nobody stores logs without
  a time column. Time-range pruning is available to both sides.
- Both tables have a text index on their free text, with the same tokenizer.
- The structured sort key was chosen by building twelve candidate keys as full tables and timing all ten
  queries on each. Putting the service first cut the hot geometric-mean time by 41 to 45% against time-only
  ordering. The service-first candidates were within noise of each other; the one chosen puts the two
  low-cardinality columns that log queries filter on in front of the time.
- Three ways of indexing the trace id were built and measured (a bloom filter, a text index and a projection).
  None beat scanning the column, so none was added. The two minmax indexes are there by request; none of the
  ten queries filters on those columns.

## The data

Two days of logs from an OpenTelemetry demo shop under synthetic load: 19 services, five severities, and an
incident of about four hours with a burst of errors. One record in five is a proxy access-log line, from which
method, status, duration and bytes were parsed. About 1.2 million records are exact duplicates, so every query
that returns rows has a complete tie-breaking order. For scale: the tables are 6.5 GiB (unstructured) and
3.8 GiB (structured) on disk including their text indexes.

Both tables are derived from a single copy of the source. Row counts and content hashes match the source,
and every unstructured line was parsed back into its fourteen values and compared with the typed table.

## The queries

Ten queries modelled on what a log UI issues: time-series charts, top-N tables, a text search, a row listing
and a trace lookup. Time windows are fixed.

| Id | Question | Window | Filter |
|---|---|---|---|
| Q1 | Log volume per service, per 15 minutes | 47 h | none |
| Q2 | Severity mix, per 5 minutes | 24 h | none |
| Q3 | Error rate per service | 24 h | none |
| Q4 | Pods and nodes with the most errors and warnings during the incident | 5 h | namespace, severity |
| Q5 | Where and when "cache full" appears in messages, and how many traces it touches | 47 h | text search in the message |
| Q6 | Latest 100 error lines of one pod | 15 min | service, severity, pod |
| Q7 | Proxy status classes, per 5 minutes | 24 h | service |
| Q8 | Proxy latency percentiles per minute by method | 1 h | service, user agent |
| Q9 | Endpoints by failures, slowness and bytes sent | 47 h | service |
| Q10 | All lines of one trace | 24 h | trace id |

Each query exists in two forms that must return the identical result. That was checked row by row on the
full tables before measuring, and the result of every benchmark execution is hashed and compared again.

Q7 as an example:

```sql
-- structured
SELECT toStartOfFiveMinutes(Timestamp) AS bucket,
       concat(toString(intDiv(HttpStatusCode, 100)), 'xx') AS status_class,
       count() AS requests
FROM logs_structured
WHERE Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00'
  AND ServiceName = 'frontend-proxy'
GROUP BY bucket, status_class ORDER BY bucket, status_class

-- unstructured
SELECT toStartOfFiveMinutes(Timestamp) AS bucket,
       concat(toString(intDiv(toUInt16OrZero(extract(Line, '^(?:\\S+ ){7}(\\S+)')), 100)), 'xx') AS status_class,
       count() AS requests
FROM logs_unstructured
WHERE Timestamp >= '2026-12-03 00:00:00' AND Timestamp < '2026-12-04 00:00:00'
  AND hasAllTokens(Line, 'frontend proxy')
  AND match(Line, '^\\S+ frontend-proxy ')
GROUP BY bucket, status_class ORDER BY bucket, status_class
```

The unstructured queries were tuned as well, because a slow baseline would overstate the benefit of
structure. For each query several ways of getting the field out of the line were timed (a regular
expression, splitting on spaces, `position` with `substring`, each with and without a text-index prefilter)
and the fastest correct one is used. A prefilter is always a looser condition on the same line, so it cannot
change the result.

## The service

ClickHouse Cloud on AWS us-east-1, three replicas, tables on shared object storage with a local disk cache
on each replica. The baseline size is 32 GiB and 8 vCPU per replica; CPU follows memory at 1 vCPU per 4 GiB.
Memory is fixed by setting the minimum and maximum to the same value, with idle scaling off.

A query is executed by one replica. Parallel replicas are switched off for every statement
(`enable_parallel_replicas = 0`, `max_parallel_replicas = 1`). The default settings profile of this staging
service switches them on in an automatic mode (`enable_parallel_replicas = 1`,
`automatic_parallel_replicas_mode = 1`), and on this service executions that used them returned counts two or
three times too high. The replicas ran two server versions, which is consistent with that, but the cause was not
established. The equivalence check caught it on the final tables, before the benchmark was measured; the design
timings taken until then were discarded and repeated. So the other two replicas add availability here, not
speed.

## What one run looks like

A run is one query on one table. For each of the ten queries, and for each table (alternating which table
goes first):

1. **Restart.** Stop the service, wait until it is stopped, start it again.
2. **Wait until it is ready.** All three replicas answer, each reports the expected memory, nothing is merging,
   and the same replicas have been seen on four checks five seconds apart.
3. **Check the data.** Both tables must hold 68,049,604 rows, otherwise the run stops.
4. **Empty the caches** on the two replicas that will execute the query, recording their state before and
   after, then wait three seconds:
   - the local disk cache in front of object storage (`SYSTEM DROP FILESYSTEM CACHE`);
   - marks of columns and of indexes (`MARK CACHE`, `INDEX MARK CACHE`);
   - primary keys in memory (`PRIMARY INDEX CACHE`, `SYSTEM UNLOAD PRIMARY KEY`);
   - the text index caches (`TEXT INDEX CACHES`);
   - the query condition cache (`QUERY CONDITION CACHE`);
   - decompressed blocks (`UNCOMPRESSED CACHE`, `INDEX UNCOMPRESSED CACHE`);
   - the query result cache (`QUERY CACHE`), ClickHouse's own page cache and mapped files (`PAGE CACHE`,
     `MMAP CACHE`), and compiled expressions (`COMPILED EXPRESSION CACHE`).
5. **Execute the query five times** on one replica, over one connection, one after the other.
6. **Execute it once** on a second replica.
7. **Collect** the server's query-log record of each of the six executions.

What is reported:

- **Cold** is the first execution. **Hot** is the fastest of executions 2 to 5. The execution on the second
  replica is a second cold sample.
- Time is the duration the server reports for the query, not the client's.
- **Multiplier** = unstructured time divided by structured time, per query. Above 1 means the structured
  table was faster. The aggregate is the geometric mean of the ten multipliers, so every query counts equally.
- Next to the time, per execution: rows and bytes read, compressed bytes read, bytes fetched from object
  storage, granules selected, peak memory and CPU time.

Query settings, the same for both tables:

- The query result cache is off, so no execution returns a stored answer.
- The query condition cache is on, as it is by default on the service. It remembers which blocks had no
  matching row, and a repeated selective query skips them. It is emptied before the first execution, so it
  affects hot numbers only.
- Skip and text indexes are evaluated before reading (`use_skip_indexes_on_data_read = 0`). This is not the
  default. With the default, a text-index query does not benefit from the condition cache on repeats. The
  setting was better or equal for every query on both tables, with identical results.
- Everything else is the service default.

An execution is discarded if a different replica served it or if parallel replicas were used. The six results
of a run must be identical to each other and to the other table's. Errors and timeouts are reported as such
and never dropped; there were none.

## What "cold" means, and how it is checked

The first version of the protocol relied on the restart alone to empty a replica. Because a restarted replica
can come back on a node that was used before, this was examined and the explicit cache clear was added.

What was found:

- Straight after a restart a replica holds 0.1 to 0.3 GiB in its disk cache. That is the server's own log
  tables and one small statistics file per table part. It held no column data, marks or index files of the
  benchmark tables, also on a replica that kept its identity across the restart.
- The baseline was then measured twice in full: once with restarts only, once with restarts plus the cache
  clear. The first executions did the same work both times: 4,969 and 5,077 requests to object storage, and
  the same 246 mark files and 40 primary-index files loaded. Repeats made no request to object storage in
  either session.

So a restart alone already gives a cold replica on this service. The explicit clear is kept because it makes
the state something that is recorded and checked instead of assumed. The check applied to every run is on the
execution's own counters: a cold execution must fetch from object storage and load its mark files and primary
index itself; a hot execution must do none of that.

Two things to be aware of:

- The clear does not leave the disk cache literally empty. Seconds later it holds up to about 50 MiB on
  replicas created during the day and 48 to 146 MiB on the one replica that lived all day. A probe that mapped
  every cached file to its table showed that what survives the clear belongs to the server's own log tables,
  which it writes and merges continuously; no file of the benchmark tables was left. Executions on a replica
  with such a remainder made as many requests to object storage as the same queries elsewhere.
- The operating system's page cache cannot be dropped on a managed service. It can only hold pages of the
  disk cache's files, and those files are deleted by the clear.

## The resource comparison

The unstructured table is measured once, at 32 GiB and 8 vCPU per replica. The structured table is measured
again, with exactly the same run protocol, at 24, 16, 12 and 8 GiB per replica (6, 4, 3 and 2 vCPU), three
replicas each. 8 GiB is the smallest size the service offers. The service is resized while stopped.

For each size and each query: structured time at that size divided by unstructured time at 32 GiB. The
geometric mean of the ten ratios is computed for cold and for hot separately. A size counts as equivalent or
better when that mean is at most 1.10. Queries whose own ratio is above 1 are listed individually, whatever
the mean says.

The result is reported as what was tested: the smallest size that met the criterion, and the next size down
if it did not. If every size meets it, the statement is "still equivalent at 8 GiB, the smallest size
available", not a crossover point.

Memory and CPU reductions are reported as measured. Money appears only as those sizes converted at the public
list price for the region, stated as such. The benchmark ran on a staging environment that is not billed at
those rates.

## The ingestion measurement

The question is whether structuring moves cost from query time to insert time. All records are inserted in
time order into a new, empty table of each kind, by one replica at 32 GiB and 8 vCPU, on the otherwise idle
service. The insert settings are the same for every case: one replica does the whole insert, with four insert
threads and blocks of about a million rows. Five cases:

- into the unstructured table;
- into the structured table from input that is already in typed columns;
- into the structured table with every field parsed out of the line during the insert, by one regular
  expression;
- into each table without its indexes, to separate the cost of building indexes from the cost of the
  representation.

The first three were run twice, the last two once. The records are read from files in ClickHouse's Native
format, compressed with zstd, which the inserting replica downloads from a public bucket: one set of files
with the typed columns and one with the lines, each holding the records in the order they arrived. Native is
the format in which a client such as a log collector sends blocks of rows to ClickHouse, so the insert starts
from what a collector would deliver. The cost of producing the input alone is measured separately: the
download, the decompression and the decoding, and for the third case the parsing.

Two controls ran in the same session, once each for the first two cases. In one the records are taken from
tables inside the service, which is how the first version of this benchmark measured ingestion. In the other
they are read from Parquet files that hold the same rows in the same order. Together they show whether the
source of the records changes the result, and how Native compares with Parquet as an input.

Recorded for each: insert duration, CPU time, peak memory, time spent sorting and building indexes, the
background merges until the table is one part, and CPU and memory of every replica per second throughout.
Every table built this way is checked against the benchmarked one: same row count, and for the structured
tables the same hash sums over all values.

## Results

Baseline, 32 GiB per replica, server-side milliseconds:

| Query | Cold unstructured | Cold structured | Multiplier | Hot unstructured | Hot structured | Multiplier |
|---|---|---|---|---|---|---|
| Q1 | 4,713 | 869 | 5.42 | 2,741 | 401 | 6.84 |
| Q2 | 2,409 | 693 | 3.48 | 1,356 | 239 | 5.67 |
| Q3 | 2,249 | 589 | 3.82 | 1,327 | 126 | 10.5 |
| Q4 | 920 | 549 | 1.68 | 300 | 22 | 13.6 |
| Q5 | 9,421 | 1,869 | 5.04 | 229 | 26 | 8.81 |
| Q6 | 1,257 | 671 | 1.87 | 28 | 7 | 4.00 |
| Q7 | 5,341 | 448 | 11.9 | 1,500 | 61 | 24.6 |
| Q8 | 1,347 | 534 | 2.52 | 94 | 17 | 5.53 |
| Q9 | 9,569 | 485 | 19.7 | 3,327 | 115 | 28.9 |
| Q10 | 872 | 895 | **0.97** | 10 | 15 | **0.67** |
| Geometric mean | | | 3.82 | | | 7.43 |

- All executions completed, with identical results across executions and tables.
- **Q10 is slower on the structured table.** A trace's lines are spread across services in the structured
  sort order, while the unstructured table finds them through its text index on the whole line.
- The earlier restart-only session gave 4.25 cold and 7.62 hot. Hot is stable between the two. Cold is not:
  structured cold executions were 11% slower in the second session with the same CPU time and the same
  requests, so the difference is time spent waiting for object storage.
- Running each query on intermediate versions of the structured table shows where the gain comes from. Typed
  columns alone make the aggregations (Q1, Q2, Q3, Q7, Q9) 6 to 12 times faster. The sort key adds 2 to 12
  times where the filter is on a service or severity, and is what costs the trace lookup. The text index
  matters for the message search only.

Resource comparison, structured at each size against unstructured at 32 GiB per replica (geometric mean of
the ten ratios; below 1 the structured table is faster):

| Structured service, per replica | Cold ratio | Hot ratio | Ten cold queries, total | Ten hot queries, total | Criterion (at most 1.10) |
|---|---|---|---|---|---|
| 32 GiB, 8 vCPU | 0.26 | 0.13 | 7.6 s | 1.03 s | met |
| 24 GiB, 6 vCPU | 0.27 | 0.15 | 8.0 s | 1.30 s | met |
| 16 GiB, 4 vCPU | 0.32 | 0.19 | 9.7 s | 1.83 s | met |
| 12 GiB, 3 vCPU | 0.35 | 0.21 | 11.1 s | 2.47 s | met |
| 8 GiB, 2 vCPU | 0.44 | 0.27 | 14.7 s | 3.53 s | met |
| Unstructured, 32 GiB, 8 vCPU | 1 | 1 | 38.1 s | 10.9 s | |

- Every size met the criterion, cold and hot. No crossover was found: on a quarter of the memory and CPU, the
  smallest size the service offers, the structured queries still took 0.44 times the unstructured time cold
  and 0.27 times hot. The finding is a bound (a quarter or less), not a crossover point.
- All 240 executions completed with the same results as the baseline. At every size the first executions
  fetched the same files as at 32 GiB and the repeats fetched nothing.
- What the smaller sizes give up is CPU. The ten hot structured queries used the same CPU time at every size
  (6.8 to 7.1 s); the five that read millions of rows took 3.3 to 3.9 times as long on 2 vCPU as on 8, and
  the five selective ones stayed within 1.3 times. No query used more than 231 MiB of memory at any size.
- Q10 is slower than the unstructured baseline at every size: 1.5 to 1.6 times hot, 1.03 to 3.19 times cold.
  Its cold execution scans the trace id column of the whole day, which takes longer on fewer cores.
- At list price, three replicas of 8 GiB cost 75% less than three of 32 GiB. That is the measured size
  reduction converted with a published price, not a billed amount.

Ingestion, all 68,049,604 records in one insert on a 32 GiB, 8 vCPU replica, the records read from Native
files compressed with zstd (means of the runs):

| | Unstructured | Structured | Structured, parsed during the insert | Unstructured, no text index | Structured, no indexes |
|---|---|---|---|---|---|
| Elapsed time of the insert | 71.7 s | 75.9 s | 106.9 s | 18.3 s | 43.4 s |
| CPU time of the insert | 322 s | 328 s | 733 s | 95 s | 194 s |
| of which producing the input | 25 s | 24 s | 418 s | 25 s | 23 s |
| Peak memory of the insert | 4.51 GiB | 4.66 GiB | 4.18 GiB | 3.98 GiB | 4.12 GiB |
| CPU time of the merges to one part | 625 s | 796 s | 910 s | 179 s | 484 s |
| CPU time, insert plus merges | 947 s | 1,124 s | 1,643 s | 274 s | 678 s |

- When the records arrive already parsed, the difference at insert is small: the structured insert used 1.9%
  more CPU, took 5.9% longer and peaked at 3.5% more memory. Between the two runs of a case CPU agrees within
  1.2% and elapsed time within 6.1%.
- When ClickHouse does the parsing during the insert, the insert needs 2.3 times the CPU of storing the line
  as it arrives and 49% more time. The extraction accounts for it: 5.8 CPU seconds per million rows. Memory is
  not higher.
- The near-equality of the first two is two opposite effects cancelling. Without indexes the structured insert
  needs 2.1 times the CPU of the unstructured one (more columns, a three-column sort key, stronger codecs).
  The text index costs more on the unstructured table, where it covers the whole line in time order, than on
  the structured table, where it covers the message only, in rows sorted by service and severity. That the
  totals meet is particular to these two table designs.
- The merges that follow cost more for the structured table: 603 to 647 s of CPU over 4 runs for the
  unstructured table, 786 to 1,032 s over 6 runs for the structured one, the runs with other sources included;
  the highest is a run whose merges rewrote the rows once more than the others. Insert and merges together
  need 19% more CPU for the structured table, and 73% more when ClickHouse also does the parsing.
- Memory does not follow the representation: 4.0 to 4.7 GiB in all five cases, and no merge needed more than
  490 MiB. It does follow the format the records arrive in (below).
- Consequence for the resource comparison: the structured table answers the queries on a quarter of the
  compute, but ingestion does not get cheaper with structure. Where a service is sized by its ingestion load,
  structuring does not make it smaller.

Does the source of the records change this? The same two inserts were repeated in the same session with the
same rows, in the same order, read from two other sources: Parquet files, and tables inside the service. The
first version of this benchmark measured from those tables; its figures are in the last line of each group.
The Native figures are means of two runs, the two controls ran once.

| | Records read from | Insert, elapsed | Insert, CPU | Reading alone, elapsed | Reading alone, CPU | Peak memory |
|---|---|---|---|---|---|---|
| Unstructured | Native files | 71.7 s | 322 s | 4.33 s | 24.8 s | 4.51 GiB |
|  | Parquet files | 73.8 s | 329 s | 9.20 s | 25.1 s | 6.76 GiB |
|  | Tables in the service | 71.8 s | 315 s | 1.97 s | 15.1 s | 4.36 GiB |
|  | Tables, first version | 71.1 s | 312 s | 5.20 s | 16.3 s | 4.41 GiB |
| Structured | Native files | 75.9 s | 328 s | 5.35 s | 23.6 s | 4.66 GiB |
|  | Parquet files | 77.6 s | 346 s | 7.36 s | 27.6 s | 6.23 GiB |
|  | Tables in the service | 74.9 s | 323 s | 2.35 s | 18.3 s | 4.40 GiB |
|  | Tables, first version | 74.8 s | 324 s | 5.26 s | 19.2 s | 4.39 GiB |

- Native against Parquet, time and CPU of the insert: Native is the lower in all four comparisons, by 1.9% to
  5.0%. The differences in elapsed time (2.8% and 2.1%) are within what the two Native runs of a case differ
  by (3.1%). The differences in CPU (1.9% and 5.0%) are larger than what the two Native runs of a case differ
  by (1.2%). All four are small. Peak memory is where the two differ: 6.76 GiB against 4.51 GiB (+50%) and
  6.23 GiB against 4.66 GiB (+34%). The Parquet files hold row groups of up to 1.1 million rows, the Native
  files blocks of at most 73,535 rows, which would explain it. Whether smaller row groups remove the
  difference was not tested, so this belongs to the file layout and not to the format as such.
- Files against tables in the service: the differences go both ways, from -0.2% to +2.3%. The differences in
  elapsed time (0.2% and 1.3%) are within what the two Native runs of a case differ by (3.1%). The differences
  in CPU (2.3% and 1.6%) are larger than what the two Native runs of a case differ by (1.2%). Reading the
  files costs 9.7 and 5.4 s more CPU than reading the tables, 3.0% and 1.6% of the CPU of the insert.
- Against the first version, on the same replica and the same server versions: in the three main cases elapsed
  time differs by -1.7% to +1.5% and CPU by +0.9% to +3.2%. Without indexes the insert does less work and the
  cost of reading files shows more: +8.5% elapsed and +12% CPU for the unstructured table, +3.0% and +3.8% for
  the structured one. The findings above are those of the first version.
- The network: the files come from a bucket in another cloud. Read alone they arrive and are decoded at 609
  and 487 MiB/s, and the insert takes them in at 37 and 34 MiB/s; reading alone is 6.0% and 7.0% of the
  insert's elapsed time. The download does not limit the insert.

Table sizes, an observation outside the three questions. The structured table takes 3.81 GiB on disk and the
unstructured table 6.52 GiB: 42% less, although both keep every message in full. To see where that comes from,
a third table was built afterwards with the structured design (same columns, codecs and indexes) but sorted by
time, as the unstructured table is. It holds the same records, checked by count and content hashes.

| | Sorted by | Column data | Text index | Total on disk |
|---|---|---|---|---|
| Unstructured | time | 2.72 GiB | 3.80 GiB | 6.52 GiB |
| Structured design, sorted by time | time | 2.36 GiB | 3.03 GiB | 5.40 GiB |
| Structured | service, severity, time | 2.12 GiB | 1.68 GiB | 3.81 GiB |

- The sort order accounts for 59% of the difference. Records of one service and severity carry similar
  messages. Stored next to each other, they make the text index 44% smaller and the message column 16%
  smaller.
- The text index covering the message instead of the whole line accounts for 28%, typed columns and their
  codecs for 13%. Typed columns alone, in the same order and with the same codec, changed the column data by
  3.5%.
- The order depends on the structure: a table can be sorted by service and severity only when those are
  columns.
- Not every column gains: the trace id column is 55% larger in the structured table's order.
- With the stronger codec of the message also applied to the line, the difference would be 39% instead of 42%.

## Limits of the approach, and where a second opinion helps

1. **The query mix.** Seven of the ten queries aggregate over extracted fields, where structure helps most;
   one is a text search; two return rows. The geometric mean depends on that mix, and the sort key was chosen
   on these same queries.
2. **The unstructured baseline.** Fixed positions and no escaping are close to the cheapest case for
   extracting fields from a line. Is this a reasonable stand-in for how unstructured logs are stored and
   queried, and are there faster correct ways to write the unstructured queries?
3. **Cold.** One cold execution per run. Between two full sessions a single structured cold time moved by
   between -19% and +44% with no change in the work done. Should cold be repeated more often, and is
   anything still warm that the clear does not reach?
4. **Hot.** The fastest of four repeats on one replica with the condition cache on, not an average. The
   repeated text search (Q5) depends on that cache.
5. **The non-default index setting.** It is applied to both tables. Should results with the default be shown
   next to it?
6. **One replica per query, one query at a time.** No concurrency, no inserts or merges during measurement,
   and both tables fully merged. What parallel replicas would change for either table is not measured.
7. **Data size.** The tables are a few GiB and small next to a replica's local cache. The resource comparison
   says how these ten queries behave on this dataset, not how a production log volume scales.
8. **The resource criterion.** The structured table starts 3.8 times ahead cold and 7.4 times ahead hot, and
   the criterion held down to the smallest available size, so the comparison gives a bound and no crossover.
   The unstructured table was measured at one size only. Memory and CPU shrink together on this service; the
   measurements point to CPU as the constraint, since no query came near a memory limit on this dataset.
9. **The ingestion measurement.** It is one bulk insert from files, in blocks of about a million rows: a
   like-for-like comparison of what the server spends writing each representation, not a stream of small
   inserts arriving while queries run. The Native files stand in for what a collector sends; no collector was
   involved, and the bucket is in another cloud than the service. What a collector would spend parsing was
   not measured, and the parsing inside ClickHouse was done one way, with a regular expression that fits this
   fixed format.
   The tables were merged down to one part, which is more merging than a production table sees per row, and
   merge CPU varied between runs of the same table (786 to 1,032 s): the highest is a run whose merges rewrote
   the rows once more than the others. Two runs per case, one for the cases without indexes and for each of
   the two other sources, at one service size.
10. **Table sizes.** One dataset, and how much the order saves depends on how alike the messages of one
    service are. Why the text index shrinks with the order was not measured directly; the likely reason is
    that it stores, for each token, the rows that contain it, and adjacent rows take less space than scattered
    ones. The split follows one path, structure first and then order: an unstructured table sorted by fields
    computed from the line was not built.
11. **Environment.** Staging. Every three-replica service there has two replicas on 26.4.1 and one on 26.6.1;
    only the 26.4.1 replicas are measured. The control plane replaced replicas several times during the runs,
    which changes which machine measures but not the protocol.

The dataset is published as files in ClickHouse's Native format, compressed with zstd, and the query
measurement can be repeated from them on another ClickHouse server (last section). The first version published
the same records as Parquet; those files remain available.

## A second dataset: one billion rows

The benchmark was repeated on a second dataset of 999,979,001 records, fifteen times the first, to see whether
the findings hold when the tables are as large as a replica's memory or larger: the unstructured table takes
59 GiB and the structured one 25 GiB, on replicas of 32 GiB. It is a test run. Its records are published as
files since 2026-12-07, and its query measurement can be repeated from them in the same way as that of the
first dataset (last section). Each dataset compares its own two tables. Absolute times of the two datasets must not be compared with each other,
for the reasons under "What differs".

### The data

- Log records in the OpenTelemetry data model from a second, much denser capture; by every sign the same demo
  shop under synthetic load, which is an inference from the data. The dataset is the first 29 minutes and 24
  seconds of it, complete and unsampled. The cut is the last whole second before the count passes one billion.
- About 570,000 records per second, against about 400 in the first dataset. The density has a cause a reviewer
  should know: the source lays the same half hour of eleven days over one another on one date.
- 17 service names, one of them empty; five services hold 90% of the rows. 12.3% of the rows are errors (0.29%
  in the first dataset), because the half hour lies entirely inside an incident.
- Messages are shorter: about 90 bytes on average against about 290. A line is about 206 bytes, of which about
  116 are the twelve fields. Exact duplicates are about 0.001% of the rows (1.7% in the first dataset).
- **Generated card numbers were replaced.** 0.98% of the messages are payment requests of the demo shop, and
  each held a card number with its verification code. The numbers are made up by the shop's load generator,
  but they are well-formed: they pass the check digit test of card numbers. That is why they were replaced.
  Before any table was built, every number that passes the test was replaced digit for digit, with digits
  derived from a hash of the record's timestamp and trace id, and every verification code by another of the
  same length. No message changed its length, and no query reads the digits that changed. 9.83 million numbers
  passed the check digit test before the rewrite and none after it.

### What is kept from the first benchmark

The three questions and the criterion of the resource comparison. The unstructured table: a timestamp, one
line with twelve values in fixed positions followed by the message, a text index on the line, sorted by time.
The structured table's sort key, codecs and text index. The shapes of the ten queries. Six executions per run,
the definitions of multiplier and ratio, and the checks: same records by hash sums over every value, every
line parsed back, identical results for every pair and every execution.

The design was carried over, not derived again. The experiments that chose the sort key, the codecs and the
way each unstructured query extracts its fields were not repeated on this data.

### What differs

1. **Six fields.** This data has no proxy access log. The six HTTP fields are replaced by six fields it has in
   volume: the gRPC status code of frontend errors; card type, loyalty level and amount of payments; product
   and quantity of cart operations. They take the positions of the fields they replace in the line. They are
   sparse: each is present on 0.15% to 5.5% of the rows.
2. **Three queries.** Q7 to Q9 keep their shape (a count over time by a code, exact percentiles over time by a
   category, a top list with counts, a mean and a sum) and read the new fields. Each also requires its field
   to be present, because otherwise one group that stands for "no value" dominates the result. Q1 to Q6 and
   Q10 are unchanged apart from windows and literals.
3. **Time.** Windows and buckets are a hundred times shorter, so that each window covers the same share of the
   data as in the first benchmark (96%, 50%, 10%, 2% and 0.5%). The longest window is 1,692 seconds, the
   shortest 9 seconds, the shortest bucket 600 milliseconds.
4. **The text search matches far more.** Q5 searches for the same phrase. It is in 6.14% of the rows of its
   window here, against 0.21% there.
5. **One more index on the structured table: a bloom filter on the trace id.** Three candidates were built on
   the full table and timed before measuring (two bloom filters and a text index). The rule set beforehand
   asked for a gain on first and on repeated executions. No index can give the second, because the query
   condition cache already reduces a repeated execution to the same seven granules, so the rule was revised on
   the figures of the test and the bloom filter was kept: it made a first execution of Q10 faster (3.3 to 4.3
   s against 5.2 to 7.6 s) and left repeated ones as they were. The text index was faster still on a first
   execution (1.7 to 1.9 s) but slower on repeats and fifteen times the size, and was not chosen. The two
   minmax indexes were tested too and kept: each reduces the granules its query reads, neither made its query
   faster.
6. **The service.** AWS us-east-2, a newer server version (26.8.1 on all three replicas), and a client machine
   in the region of the service. Three replicas of 32 GiB and 8 vCPU at the baseline, as before.
7. **How the service reads table data**, which changes what "cold" can mean. See the next section.
8. **Ingestion on a second service.** The ingestion measurement ran on a second service of the same
   configuration, so that it did not share a replica's memory with the query measurements. See the results.

### What "cold" means on this service

This service keeps no cache of table data on a replica's disk. A replica reads table files through a page
cache in its own memory. What is not there comes from cache servers that are shared by the services of the
region, and those fetch from object storage what they do not hold.

- A restart empties the replica's page cache. Nothing a client may do empties the cache servers: they are
  shared with other services, so they were never cleared. On the service's own read path, a first execution
  after a restart is therefore served by the cache servers wherever they hold the data. It is cold for the
  replica but not a read from object storage, and what the cache servers hold is outside the control of the
  benchmark.
- **Cold is the first execution, made to read from object storage itself.** After the restart and the clearing
  of the replica's caches, the first execution is sent with a setting that bypasses both the page cache and
  the cache servers (`force_read_through_distributed_cache = 0`). This is the one state that can be repeated
  without touching anything outside the service.
- **How it is checked.** On the execution's own counters: the bytes must come from object storage, and nothing
  from the cache servers except one small statistics file per table part, which the server loads on its own
  path whatever a query sets (13,002 bytes for the structured table and 4,611 bytes for the unstructured one,
  the same in every cold execution). The allowance is stated by size: at most one block of the page cache and
  one MiB per part. It was first written with a number of network packets as well. One cold execution received
  its 13,002 bytes in three packets instead of one or two and failed on that alone; every other counter of it
  equals those of the other cold executions of that table. The packet count was dropped as a criterion and the
  stored records were evaluated again; the measurement was not repeated.
- **Cold in this sense is not what a user of this service sees after a restart.** That is the second
  execution, and the execution on the second replica: the first on the service's own read path, on a replica
  whose page cache holds nothing of the query. They are reported separately as "first execution through the
  regional cache", with what the cache servers had and what they fetched from object storage at that moment.
- **Hot** is the fastest of executions 2 to 5, as before. The page cache is bounded by the replica's memory
  and gives way to query memory, so a repeated query that reads more than fits there receives the rest from
  the cache servers again.

Everything else in a run is as in the first benchmark: restart, wait until ready, check the row counts, empty
the caches of the two measuring replicas, five executions on one replica and one on a second, result cache
off, condition cache on, indexes evaluated before reading, one replica per query.

### Results of the second dataset

Baseline, 32 GiB per replica, server-side milliseconds:

| Query | Cold unstructured | Cold structured | Multiplier | Hot unstructured | Hot structured | Multiplier |
|---|---|---|---|---|---|---|
| Q1 | 48,669 | 12,911 | 3.77 | 42,827 | 4,559 | 9.39 |
| Q2 | 25,186 | 7,841 | 3.21 | 13,745 | 2,753 | 4.99 |
| Q3 | 26,069 | 6,491 | 4.02 | 14,653 | 1,352 | 10.8 |
| Q4 | 15,764 | 2,020 | 7.80 | 4,090 | 204 | 20.0 |
| Q5 | 136,787 | 10,289 | 13.3 | 55,177 | 2,929 | 18.8 |
| Q6 | 1,702 | 775 | 2.20 | 122 | 8 | 15.3 |
| Q7 | 73,292 | 1,498 | 48.9 | 18,574 | 262 | 70.9 |
| Q8 | 3,384 | 977 | 3.46 | 450 | 11 | 40.9 |
| Q9 | 145,423 | 4,392 | 33.1 | 68,862 | 708 | 97.3 |
| Q10 | 926 | 5,566 | **0.17** | 22 | 11 | 2.00 |
| Geometric mean | | | 5.03 | | | 16.7 |

- All 120 executions completed, with identical results across executions and tables, and every cold execution
  passed the check above. The ten queries together took 477 s cold and 219 s hot on the unstructured table,
  52.8 s and 12.8 s on the structured one.
- **Q10 is slower on the structured table on every first execution**: 5.6 s against 0.9 s cold, 3.0 s against
  0.08 s on the first execution through the regional cache, 5.6 s against 0.5 s on the second replica.
  Repeated, it is faster (11 against 22 ms). A first execution has to evaluate the bloom filter for the 60,843
  granules of the window before it reads a row, and then reads the 317 granules the filter leaves; cold, it
  fetched 472 MiB from object storage. The unstructured table finds the trace through its text index on the
  line, reads 11 granules and fetched 17 MiB.
- **First execution through the regional cache.** The geometric mean of the multipliers is 6.01 for the second
  execution and 4.70 for the execution on the second replica. These executions did not all meet the same
  state: in 11 of the 40 the cache servers held less than a fifth of what the replica received, in 12 more
  than four fifths.
- **How a cold execution asks object storage for its data depends on the query.** The unstructured queries
  that read the line without a filter on it (Q1 to Q3) fetch it in requests of 8.6 MiB: 2,692 requests and
  48.7 s for the 22.7 GiB of Q1. Those that filter on the line (Q4, Q5, Q7, Q8, Q9) fetch in requests of 0.66
  to 0.68 MiB: 35,093 requests and 136.8 s for the 23.0 GiB of Q5, during which the query kept 2.4 of the
  replica's 8 vCPU busy. The cold multipliers of Q5, Q7 and Q9 include that wait.
- **Repeated executions were served from the replica's memory, with one exception.** Of the 60 executions 3 to
  5, 56 found everything in the page cache. The unstructured Q5 received 3.2 to 6.5 GiB again from the cache
  servers in each of its three: the line and the text index it reads do not fit into the page cache of a 32
  GiB replica together.

Threads, a default of this server version that the baseline met:

- Server version 26.8 gives a query at most one thread per GiB of memory that is free when its plan is built
  (`max_threads_min_free_memory_per_thread`, default 1 GiB). On this service the page cache counts as used
  memory.
- Q1, Q5 and Q9 read 22.7 GiB of the line on the unstructured table. After the first execution on the
  service's own read path that data fills the page cache of a 32 GiB replica, 4.4 to 5.9 GiB stay free, and
  executions 3 to 5 got four or five threads instead of eight. The server's log names the reduction for each
  of them. No structured query reads more than 1.9 GiB, and no other execution of the baseline or of the
  resource comparison was affected.
- The baseline is reported as measured, because this is what the service does by default with a query whose
  data nearly fills a replica's memory. The three hot values are marked wherever they appear.
- A control session measured the three queries again on both tables, under the same protocol, with the limit
  switched off. Every execution then got eight threads. Hot, server-side milliseconds:

| Query | Unstructured, baseline | Unstructured, control | Structured, baseline | Structured, control | Multiplier, baseline | Multiplier, control |
|---|---|---|---|---|---|---|
| Q1 | 42,827 | 31,472 | 4,559 | 5,295 | 9.39 | 5.94 |
| Q5 | 55,177 | 40,000 | 2,929 | 3,194 | 18.8 | 12.5 |
| Q9 | 68,862 | 46,005 | 708 | 820 | 97.3 | 56.1 |

- With the control's values for these three queries the hot geometric mean over the ten queries is 14.5
  instead of 16.7.
- The control ran five to six hours after the baseline and on another replica, because the service had
  replaced the one that measured these three queries in the baseline. The structured queries, which the limit
  does not touch, took 9 to 16% longer on it. The multipliers of the control compare both tables on one
  replica; a control time set against a baseline time also contains the difference between the two replicas.
  That replica slows the structured queries more than the unstructured ones, so on the replica of the baseline
  the hot geometric mean with the limit off would probably lie between 14.5 and 15.0, the figure that results
  when only the unstructured times are taken from the control. That is an inference.
- The cold executions of the control are a second cold sample of the three queries on both tables. The six
  times differ from the baseline's by -0.4% to +12%, and the cold multipliers are 4.00, 13.0 and 31.6 against
  3.77, 13.3 and 33.1.
- With the limit off the page cache is still too small for Q5 on the unstructured table: its repeated
  executions received 12.9 to 13.7 GiB again from the cache servers each time.

Resource comparison, structured at each size against unstructured at 32 GiB per replica (geometric mean of the
ten ratios; below 1 the structured table is faster):

| Structured service, per replica | Cold ratio | Hot ratio | Ten cold queries, total | Ten hot queries, total | Criterion (at most 1.10) |
|---|---|---|---|---|---|
| 32 GiB, 8 vCPU | 0.20 | 0.060 | 52.8 s | 12.8 s | met |
| 24 GiB, 6 vCPU | 0.24 | 0.076 | 67.1 s | 17.0 s | met |
| 16 GiB, 4 vCPU | 0.31 | 0.097 | 95.6 s | 25.6 s | met |
| 12 GiB, 3 vCPU | 0.38 | 0.12 | 127.6 s | 37.2 s | met |
| 8 GiB, 2 vCPU | 0.50 | 0.17 | 181.5 s | 55.7 s | met |
| Unstructured, 32 GiB, 8 vCPU | 1 | 1 | 477.2 s | 218.5 s | |

- Every size met the criterion, cold and hot. No crossover was found: on a quarter of the memory and CPU, the
  smallest size the service offers, the structured queries still took 0.50 times the unstructured time cold
  and 0.17 times hot. The finding is a bound (a quarter or less), not a crossover point, as in the first
  dataset.
- All 240 executions completed with the same results as the baseline. At every size the first executions
  fetched the same data from object storage as at 32 GiB, and the repeats found everything in the replica's
  page cache, at 8 GiB too: no structured query reads more than 1.9 GiB of compressed data.
- What the smaller sizes give up is CPU. The ten hot structured queries used about the same CPU time at every
  size (99 to 106 s). The seven that read 14 million rows or more took 2.8 to 4.9 times as long on 2 vCPU as
  on 8, and the three selective ones stayed within 1.45 times. No structured query used more than 1.25 GiB of
  memory at any size.
- Single queries above 1: Q10 cold at every size (6.0 to 13.1), and Q1 and Q2 cold at 8 GiB (1.09 and 1.10).
  On 2 vCPU the first execution of the two widest aggregations takes as long on the structured table as on the
  unstructured table with 8 vCPU.
- No execution of the sweep got fewer threads than its replica has vCPU for lack of memory. With the control's
  hot times as the reference for Q1, Q5 and Q9, the hot ratios are 0.067 at 32 GiB and 0.18 at 8 GiB instead
  of 0.060 and 0.17.
- The replicas are not equally fast. One replica needed more CPU time than the others for the same work, at
  every size: 5 to 31% more for a repeated structured query (Q3: 12.6 against 10.4 CPU-seconds). Why is not
  known. The multipliers of the baseline are not affected, because both tables of a query ran on the same
  replica. The service replaced two of the three replicas during the sweep, so at 12 and 8 GiB every query ran
  on another replica than in the baseline, and a single ratio can be off by about a fifth in either direction.
  No verdict is that close.
- At list price, three replicas of 8 GiB cost 75% less than three of 32 GiB. That is the measured size
  reduction converted with a published price, not a billed amount.

Ingestion, all 999,979,001 records in one insert on a 32 GiB, 8 vCPU replica of the second service, the
records read from Native files compressed with zstd (means of two runs; the two cases without indexes ran
once):

| | Unstructured | Structured | Structured, parsed during the insert | Unstructured, no text index | Structured, no indexes |
|---|---|---|---|---|---|
| Elapsed time of the insert | 531.6 s | 420.0 s | 902.5 s | 191.7 s | 276.4 s |
| CPU time of the insert | 2,369 s | 1,737 s | 5,873 s | 870 s | 1,144 s |
| of which producing the input | 211 s | 136 s | 4,165 s | 204 s | 134 s |
| Peak memory of the insert | 3.83 GiB | 2.58 GiB | 2.49 GiB | 3.41 GiB | 2.34 GiB |
| CPU time of the merges to one part | 4,825 s | 5,289 s | 5,317 s | 2,263 s | 4,088 s |
| CPU time, insert plus merges | 7,194 s | 7,026 s | 11,190 s | 3,133 s | 5,232 s |

- When the records arrive already parsed, the structured insert is the cheaper one on this dataset: it used
  27% less CPU, took 21% less time and peaked at 33% less memory. Between the two runs of a case CPU agrees
  within 2.3% and elapsed time within 4.3%. In the first dataset the two inserts were within 2% of each other
  in CPU.
- When ClickHouse does the parsing during the insert, the insert needs 2.5 times the CPU of storing the line
  as it arrives (3.4 times that of the structured insert) and 70% more time. The extraction accounts for it:
  4.0 CPU seconds per million rows. Memory is not higher.
- The indexes decide which insert is cheaper. Without indexes the structured insert needs 1.3 times the CPU of
  the unstructured one (more columns, a three-column sort key, stronger codecs; 2.1 times in the first
  dataset). The text index costs more on the unstructured table, where it covers the whole line: 1,100 s of
  thread time against 390 s for all indexes of the structured table, whose text index covers the message only.
  Indexes account for 63% of the unstructured insert's CPU and 34% of the structured insert's. A message of
  this dataset is about 90 bytes of a line of about 206, so more than half of what the line's index has to
  cover is the twelve fields. In the first dataset a message is about 290 bytes of a line of about 415. That
  is the likely reason why the two datasets differ; it was not tested.
- The merges that follow cost more for the structured table: 4,797 to 4,853 s of CPU over 2 runs for the
  unstructured table, 5,282 to 5,330 s over 4 runs for the structured one, the parsed case included. Insert
  and merges together need 2.3% less CPU for the structured table, and 56% more when ClickHouse also does the
  parsing. No merge needed more than 2.24 GiB of memory.
- Both statements of each of the 8 runs had eight threads, and every insert wrote through four insert threads.
  That had to be made so. Server version 26.8 lowers both numbers when little memory is free, and the page
  cache counts as used memory, so for this measurement the two limits were switched off for every statement
  and the page cache of the replicas was emptied before each (the inserting replica then tracked 0.88 to 0.95
  GiB of memory, of it less than 0.01 GiB of page cache). A first attempt under the service's defaults was
  discarded: the unstructured insert, which ran first, had four insert threads, and the two cases after it had
  one, because the page cache had filled by then. Its figures compared the order of the cases, not the tables.
- Consequence for the resource comparison: the structured table answers the queries on a quarter of the
  compute, and on this dataset it was not dearer to write. Ingestion was measured at 32 GiB per replica only,
  so how small a service can be that is sized by its ingestion load was not measured for either table.

Table sizes, an observation outside the three questions. The unstructured table takes 59.1 GiB on disk, of
which its text index is 29.7 GiB. The structured table takes 25.3 GiB, of which its text index is 8.3 GiB and
the bloom filter 0.2 GiB: 57% less. Both keep every message in full. Of these sizes, 5.7 GiB and 4.3 GiB are
two columns that the service adds to every part and that no query reads (the block a row was inserted with and
its position in it). How much they take depends on how a table was filled: the tables that the ingestion
measurement built from the files, with the same rows and definitions, take 53.0 and 21.1 GiB, 60% less for the
structured one. Where the difference between the two tables comes from was not separated for this dataset: the
control for that, a copy of the structured table sorted by time, was not built at this size.

### What was not repeated for the second dataset

- The design experiments: the choice of sort key and codecs, and the way each unstructured query extracts its
  fields. The design of the first dataset was carried over, and two points were tested (the index on the trace
  id and the two minmax indexes).
- The intermediate tables that show where the gain comes from, and the control for the table sizes.
- A second complete baseline session. Cold is one sample per query and table, apart from the second sample of
  three queries in the control session.
- The ingestion controls with other sources (Parquet files, tables inside the service).

### Limits of the second dataset, and where a second opinion helps

The limits of the first benchmark apply here too (the query mix, the regular line format, one query at a time
on one replica, hot as the fastest of four). What is particular to this run:

1. **Cold on this read path.** Cold is made to read from object storage. That can be repeated, but it is not
   what a user sees after a restart. What a user sees goes through cache servers that are shared in the
   region, and what they held varied from one execution to the next. Is the forced read the right definition
   of cold here, and should the first execution through the regional cache carry the headline instead?
2. **The thread limit.** The baseline is reported as the service behaves by default, with the three affected
   hot values marked and a control next to them. With the limit switched off the hot geometric mean is 14.5
   instead of 16.7, and the hot multipliers of the three queries are 34 to 42% lower. Which of the two should
   carry the headline is a judgment. The limit is not particular to the unstructured table: it applies to any
   query whose data nearly fills a replica's memory, and the structured table of this run is too small to meet
   it.
3. **How cold executions fetch.** The unstructured queries that filter on the line fetch it from object
   storage in requests of 0.7 MiB, and their cold times are mostly waiting (Q5: 137 s with 2.4 of 8 vCPU
   busy). That is the server's behaviour on this read path for this kind of query, not a property of the
   representation as such. With other read settings the cold multipliers of Q5, Q7 and Q9 could be lower. This
   was observed, not investigated.
4. **Q10 and the index on the trace id.** The structured table is slower on every first execution of the trace
   lookup, with the bloom filter that was chosen. A text index on the trace id was about twice as fast on a
   first execution in the design test, slower on repeats, and fifteen times the size. The choice can be
   reversed; either way the unstructured table's text index on the whole line is the better tool for a first
   lookup by trace id.
5. **The design was carried over.** Sort key and codecs were chosen on the first dataset. Whether another sort
   key would serve this data better was not tested: errors are 12.3% of the rows here, and three of the
   queries read fields that did not exist there.
6. **The replacement fields are sparse.** Q7 to Q9 read fields that are present on 0.15% to 5.5% of the rows
   and require them to be present. The structured table reads sparse columns that compress to almost nothing;
   the unstructured table reads the whole line of every row in the window. Their hot multipliers (41 to 97)
   are the largest of the run and depend on that sparsity.
7. **The data.** 29 minutes of one deployment under synthetic load, all of it inside an incident, and the same
   half hour of eleven days laid over one another. Windows are seconds long. Generated card numbers were
   replaced.
8. **The resource comparison.** A bound and no crossover, as in the first dataset, and the unstructured table
   measured at one size only. For the structured table the smaller sizes give up CPU and nothing else. The
   unstructured table already fills the page cache of a 32 GiB replica with its largest queries, so on a
   smaller replica it would lose more than CPU; that was not measured. The replicas are not equally fast and
   two of the three were replaced during the sweep.
9. **The ingestion measurement.** It ran on a second service, with both limits on threads switched off and the
   page cache emptied before each statement. That makes the two tables comparable, and it is not what the
   service does by default: under the defaults the threads of an insert depend on what the replica read
   before, as the discarded first attempt showed. It is one bulk insert from files, in blocks of about a
   million rows, at one service size; the files are in a private bucket of another cloud provider. Two runs
   per case and one for each case without indexes. That the structured insert is the cheaper one rests on the
   indexes: the unstructured table has to index the whole line, and without indexes the structured insert is
   the dearer one. The controls with other sources (Parquet files, tables inside the service) were not
   repeated. As in the first dataset, no collector was involved, the parsing inside ClickHouse was done one
   way, and the tables were merged down to one part, which is more merging than a production table sees per
   row.
10. **Environment.** Staging, one server version (26.8.1) on all replicas, one session per measurement. Cold
    is one sample per query and table, with a second sample for three queries.

The records of this run are published since 2026-12-07 as files in ClickHouse's Native format, compressed with
zstd, in both forms, next to the files of the first dataset. They are the records of the snapshot from which
both tables were built, so they carry the replaced card numbers, and they are the files the ingestion
measurement read. The requester decided this on 2026-12-06 and 2026-12-07: the data is generated, the e-mail
addresses included, and only these records were to become public. The source files are not published: they
hold the generated card numbers in their original, well-formed state, which the tables no longer carry.
Besides, the published records carry what their messages and fields carry: generated e-mail addresses, a small
part of them at real mail providers, postal addresses and user ids of the demo shop, network addresses inside
the source cluster, the node, pod and namespace names of that cluster, and the logs of the cluster's own
system services. Addresses at real mail providers and the names of the source environment were published with
the first dataset as well.

## Repeating a benchmark on another server

Both datasets are published as files, in both forms: what the structured table holds as typed columns, and
what the unstructured table holds as a timestamp and a line. From these files the query measurement of either
benchmark can be repeated on a single ClickHouse server of version 26.4 or later, or on a ClickHouse Cloud
service. It needs the address and the credentials of that server and nothing else: no access to the source, to
the services of the published runs or to a control plane.

What a repetition does, in this order:

- **It builds the tables.** The two tables are created with the published definitions, every codec written out,
  the files are loaded and each table is merged into one part.
- **It checks the data.** The row count and two content fingerprints of each table must equal the published
  values. For the unstructured table the fingerprints are computed from the fields parsed back out of every
  line, so the check also shows that no line fails to parse.
- **It checks the queries.** Each of the ten pairs must return the identical result from both tables, and that
  result is compared with the result of the published run. Where a server writes the same timestamps with
  another number of decimal places, the values are compared, and the result is marked.
- **It measures.** For every query and table the caches of the server are emptied with the statements of the
  published runs, then the query runs five times on one connection. The first run counts as cold and the
  fastest of the others as hot. Every figure is read from the server's query log.
- **It reports.** The size of every column and index is read, and a report page of the published format is
  written from the results of the repetition.

What it does not repeat, and what that means for a comparison:

- **The restart.** The published cold figure is the first run after the service was stopped and started and
  its caches were then emptied and read back as empty. A repetition restarts nothing. On a server with local
  disks the operating system keeps the table files in memory, and no statement of ClickHouse empties that.
  Cold figures of a repetition are therefore warmer than the published ones and are not comparable with them.
- **The read path of the second dataset.** Its published cold runs were read from object storage past the
  regional cache, through a setting of that service. A repetition reads the way its server reads.
- **The resource comparison, the control session and the ingestion measurement.** They need a control plane
  that resizes a service, or a second service. They are documented as measurements of the published runs.
- **The design experiments,** and the building of the tables from the source.
- **The hardware, the storage and the server version.** Absolute times differ. What carries over is the
  comparison of the two tables on one server.

So a repetition can confirm three things: that the published files hold the measured records, that both tables
answer every query identically, with the published results where the server computes time buckets as the
published runs did (see the tests below), and that the structured table is faster on another server by a factor
of the same order. It cannot confirm the cold figures after a restart, the resource comparison or the ingestion
result.

### How the repetition was tested

Before publication the repetition was run on single servers of versions 26.6.1, 26.11.9 and 26.12.1, on macOS
and on Linux, and on two ClickHouse Cloud services with three replicas each (26.4.1 with 26.6.1 on one replica,
and 26.8.1). In every run both tables held exactly the published records, and all ten pairs returned the
identical result from both tables.

- **First dataset.** Eight complete runs. Every result was the published one on every version. The hot
  geometric mean was between 6.30 and 8.86, where the published run has 7.43, and the cold one between 3.66 and
  5.14, where it has 3.82.
- **Second dataset.** Two complete runs, on a single server (26.6.1) and on a service (26.8.1). The hot
  geometric mean was 10.8 and 17.2, where the published run has 16.7, and the cold one 4.65 and 6.11, where it
  has 5.03. On the service every result was the published one. On the single server nine were, and the tenth
  showed that one result of this dataset depends on the server version.
- **The result that depends on the version.** Five queries of the second dataset put their rows into time
  buckets, one of them into buckets of 600 milliseconds. Versions 26.4 to 26.6 round a timestamp to the
  millisecond before they look for its bucket: 6 of the 7,185 records that query counts are then counted in
  the next bucket, and 10 of its 106 rows differ from the published result by one. Versions 26.7 to 26.10
  return the published result. Versions from 26.11 on return the same buckets written with more decimal
  places, which the comparison treats as the published result and marks. Both tables agree with each other on
  every version, so the comparison of the two tables does not depend on this. The queries were not changed:
  they are the queries that were measured.
- **What else the tests found.** A load needs several times the space of the finished tables, because parts
  are merged repeatedly, merged parts stay on disk for some minutes, and a merge starts only when free space is
  more than twice the parts it merges; the storage asked for was raised to 50 and 300 GiB. On a service, a
  content check that ran for 19 minutes lost its connection without an error on either side; the repetition
  now keeps such connections alive. The tables of the second dataset come out smaller in a repetition (53 and
  21 GiB) than in the published run (59 and 25 GiB), because two columns that a service keeps for every row
  compress to almost nothing when a table is filled from the files in time order. On a service of version
  26.8.1 the later runs of the three largest queries on the unstructured table got fewer threads than the
  first run, as in the published run, and the report of a repetition marks such values.

These runs were tests of the repetition. Most ran on one workstation, often several at a time, so their times
and multipliers are not benchmark results.
