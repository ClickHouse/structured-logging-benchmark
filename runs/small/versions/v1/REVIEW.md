# Structured vs unstructured logs in ClickHouse Cloud: methodology for review

This describes what the benchmark tests and how: the two tables, the queries, what one measurement run looks
like, how "cold" and "hot" are defined, and how the resource comparison works. It is written for reviewing the
approach. Results are at the end, for context.

Status on 2026-12-04, 10:40 UTC: all three measurements are complete: the baseline, the resource comparison
and the ingestion measurement. A control for the table sizes was added afterwards. The benchmark service is
stopped and its data is kept.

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

A query is executed by one replica. Parallel replicas are switched off for every query: with the service's
default they returned wrong results (counts two or three times too high), which the equivalence check caught.
So the other two replicas add availability here, not speed.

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

The first three were run twice, the last two once. The input is read from a table in the same service that is
sorted by time and has no indexes; the cost of producing the input alone is measured separately, and for the
third case it contains the parsing.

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

Ingestion, all 68,049,604 records in one insert on a 32 GiB, 8 vCPU replica (means of the runs):

| | Unstructured | Structured | Structured, parsed during the insert | Unstructured, no text index | Structured, no indexes |
|---|---|---|---|---|---|
| Elapsed time of the insert | 71.1 s | 74.8 s | 108.7 s | 16.8 s | 42.2 s |
| CPU time of the insert | 312 s | 324 s | 726 s | 84 s | 187 s |
| of which producing the input | 16 s | 19 s | 409 s | 15 s | 18 s |
| Peak memory of the insert | 4.41 GiB | 4.39 GiB | 3.89 GiB | 3.83 GiB | 3.85 GiB |
| CPU time of the merges to one part | 628 s | 801 s | 908 s | 192 s | 487 s |
| CPU time, insert plus merges | 940 s | 1,125 s | 1,634 s | 276 s | 674 s |

- When the records arrive already parsed, there is no appreciable difference at insert: the structured insert
  used 3.7% more CPU, took 5.2% longer and peaked at the same memory. The two runs of a case agree within
  about 1%.
- When ClickHouse does the parsing during the insert, the insert needs 2.3 times the CPU of storing the line
  as it arrives and 53% more time. The extraction accounts for it: 5.8 CPU seconds per million rows. Memory
  is not higher.
- The near-equality of the first two is two opposite effects cancelling. Without indexes the structured
  insert needs 2.2 times the CPU of the unstructured one (more columns, a three-column sort key, stronger
  codecs). The text index costs more on the unstructured table, where it covers the whole line in time order,
  than on the structured table, where it covers the message only, in rows sorted by service and severity. That
  the totals meet is particular to these two table designs.
- The merges that follow cost more for the structured table: 604 and 651 s of CPU for the unstructured table,
  785 to 1,031 s over four runs for the structured one. Insert and merges together need 20% more CPU for the
  structured table, and 74% more when ClickHouse also does the parsing.
- Memory follows the insert settings, not the representation: 3.8 to 4.4 GiB in all five cases, and no merge
  needed more than 515 MiB.
- Consequence for the resource comparison: the structured table answers the queries on a quarter of the
  compute, but ingestion does not get cheaper with structure. Where a service is sized by its ingestion load,
  structuring does not make it smaller.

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
9. **The ingestion measurement.** It is one bulk insert from a table inside the service, in blocks of about a
   million rows: a like-for-like comparison of what the server spends writing each representation, not a
   stream of small inserts arriving while queries run. What a collector would spend parsing was not measured,
   and the parsing inside ClickHouse was done one way, with a regular expression that fits this fixed format.
   The tables were merged down to one part, which is more merging than a production table sees per row, and
   merge CPU varied between runs of the same table (785 to 1,031 s). Two runs per case, one for the cases
   without indexes, at one service size.
10. **Table sizes.** One dataset, and how much the order saves depends on how alike the messages of one
    service are. Why the text index shrinks with the order was not measured directly; the likely reason is
    that it stores, for each token, the rows that contain it, and adjacent rows take less space than scattered
    ones. The split follows one path, structure first and then order: an unstructured table sorted by fields
    computed from the line was not built.
11. **Environment.** Staging. Every three-replica service there has two replicas on 26.4.1 and one on 26.6.1;
    only the 26.4.1 replicas are measured. The control plane replaced replicas several times during the runs,
    which changes which machine measures but not the protocol.

The dataset is published as Parquet, and the whole benchmark can be repeated on any ClickHouse server from
the repository.
