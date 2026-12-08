# Structured vs unstructured logs on ClickHouse Cloud: methodology record

Running record of what was done, in order, so the benchmark can be reproduced.
Credentials live only in `.env` (mode 600) and are never written to scripts, SQL, logs or reports.

## Environment

| Item | Value |
|---|---|
| Source cluster (read-only) | ClickHouse Cloud staging, GCP us-central1, server 26.11.1.1102, table `otel.otel_logs` |
| Benchmark service | `structured-logs-bench`, AWS us-east-1 (its id is in `.env` only) |
| Control plane | ClickHouse Cloud staging API (`/v1`), OpenAPI spec saved to `raw/api/openapi.json` |
| Client | macOS workstation, Python 3 stdlib over HTTPS (port 8443), one query at a time |
| Limits | No spend, runtime or data-volume limits were set |

## Files

`REVIEW.md` describes the method and the approach for reviewers, without the implementation. `reproduce/README.md` explains how to repeat the benchmark
on another server.

| Path | Purpose |
|---|---|
| `queries/qNN_structured.sql`, `queries/qNN_unstructured.sql`, `queries/catalog.json` | The ten query pairs and their descriptions |
| `sql/00_source_inspection.sql` | Read-only source inspection queries; results in `raw/source_inspection/` |
| `sql/01_base_snapshot.sql`, `02_unstructured.sql`, `03_structured.sql` | Snapshot of the source, and the two benchmark tables derived from it; results in `raw/load/` |
| `sql/04_ingest_sources.sql` | Input tables of the ingestion test |
| `scripts/chcloud.py` | Control-plane client: create, get, start, stop, scale, delete, wait. Audits every call to `raw/api/calls.jsonl` with secrets redacted |
| `scripts/chsql.py` | SQL-over-HTTPS client, replica pinning and the server-side readiness probe |
| `scripts/bench_settings.py` | The query settings sent with every timed or validated query, defined once |
| `scripts/line_format.py` | The single definition of the unstructured line format |
| `scripts/lifecycle_probe.py` | Phase 1 measurements of stop, start, resize, delete and restart cache behaviour |
| `scripts/snapshot_config.py` | Records API-reported and server-reported configuration to `raw/config/` |
| `scripts/setup_source_collection.py` | Creates the named collection through which the benchmark service reads the source |
| `scripts/run_sql_file.py` | Runs a file of named statements and stores each result |
| `scripts/settle.py` | Merges a table to one part, waits until nothing is merging, checks the row count |
| `scripts/experiments.py`, `codec_lab.py`, `line_codec_lab.py`, `index_lab.py`, `unstructured_forms.py` | Design experiments (ordering key, codecs, indexes and index settings, unstructured query forms); results in `raw/experiments/` and `raw/decomposition/` |
| `scripts/design_tables.py` | Generates the design-experiment tables of this file from the raw results |
| `scripts/validate_equivalence.py` | Compares the two results of every query pair row by row; results in `raw/validation/` |
| `scripts/explain.py` | Records which indexes each query uses and how much they prune; results in `raw/explain/` |
| `scripts/compression.py` | Storage footprint from the system tables; result in `raw/compression/` |
| `scripts/order_size_lab.py` | Control for the table sizes: the structured table sorted by time (2026-12-04); results in `raw/experiments/order_size_lab*.json` |
| `scripts/bench.py` | The benchmark harness: resize, restart, readiness, cache clearing, runs, query-log capture; results in `raw/results/` |
| `scripts/sweep.sh` | The resource sweep: `bench.py resize` and `bench.py run` for each size |
| `scripts/cache_clear_lab.py`, `restart_cache_probe.py` | What a restarted replica holds, and which statements empty the caches |
| `scripts/compare_protocols.py` | Compares the restart-only session with the restart-and-clear session |
| `scripts/ingest_test.py` | Ingestion test; results in `raw/ingest/` |
| `scripts/results_tables.py` | Generates the result tables of this file from `raw/results/` |
| `scripts/publish_scan.py`, `export_parquet.py` | Content scan before publication; Parquet export, read-back verification and manifest; results in `raw/publish/` |
| `scripts/example_rows.py` | Fetches the example records shown in the report |
| `scripts/build_report.py`, `report/` | Builds the self-contained `index.html` from the raw files |
| `scripts/verify_report.py` | Recomputes the report's figures from the raw records with independent code |
| `reproduce/run.py`, `reproduce/sql/`, `reproduce/manifest.json` | Reproduction on any ClickHouse server |
| `raw/repro_test/` | Raw output and report of the test of the reproduction path on a local server |
| `raw/api/` | API audit log, lifecycle samples and logs. Excluded by `.gitignore`: it contains organisation and service identifiers |

## Phase 1: service management

Audit log of every control-plane call: `raw/api/calls.jsonl`. Lifecycle samples: `raw/api/lifecycle_scratch.jsonl`,
`raw/api/lifecycle_bench.jsonl`, `raw/api/scratch_lifecycle.log`. Configuration snapshot: `raw/config/baseline_32gib_initial.json`.

### API operations (all verified against live services)

| Operation | Call | Verified on |
|---|---|---|
| Create | `POST /organizations/{org}/services` with `provider`, `region`, `minReplicaMemoryGb`, `maxReplicaMemoryGb`, `numReplicas`, `idleScaling`, `ipAccessList`. The response carries the generated `default` password | both services |
| Inspect | `GET /organizations/{org}/services/{id}` | both |
| Stop / start | `PATCH .../state` with `{"command": "stop"}` or `{"command": "start"}` | both |
| Resize | `PATCH .../replicaScaling` with `minReplicaMemoryGb` = `maxReplicaMemoryGb` | scratch 8 to 12 GiB while running; benchmark 32 to 16 to 32 GiB while stopped |
| Delete | `DELETE .../services/{id}`; the service must be stopped first | scratch only |

### Pinning a fixed allocation

Set `minReplicaMemoryGb` equal to `maxReplicaMemoryGb`, a fixed `numReplicas`, and `idleScaling: false`.
Memory per replica must be a multiple of 4 GiB, minimum 8. CPU cannot be set separately: the server reported
2 vCPU at 8 GiB, 3 at 12, 4 at 16 and 8 at 32, i.e. 1 vCPU per 4 GiB, and `max_threads` equals the vCPU count.

### Baseline configuration (benchmark service)

| Item | Value | Scope |
|---|---|---|
| Memory | 32 GiB cgroup limit (`CGroupMemoryTotal`) | per replica, and whole service because there is 1 replica |
| CPU | 8 vCPU (`CGroupMaxCPU`), `max_threads` 8 | per replica = whole service |
| Replicas | 1 (`numReplicas` 1; `system.clusters` lists 1 host) | service |
| Region | AWS us-east-1 | service |
| ClickHouse | 26.4.1.2509 (API reports "26.4"), release channel `default`, profile `v1-default` | service |
| Scaling | vertical, min = max = 32 GiB per replica, idle scaling off | service |
| Server memory cap | `max_server_memory_usage` 28.8 GiB (0.9 of the limit) | per replica |
| Caches | filesystem cache 439 GiB on local disk with cache-on-write; mark cache 16 GiB; uncompressed cache off for queries; query cache off by default; query condition cache on by default | per replica |

The API also returns `minTotalMemoryGb` / `maxTotalMemoryGb` = 96 for this service. Those fields are deprecated
three-replica-equivalent figures and do not describe a 1-replica service.

### Detecting completion

| Transition | API states seen | Measured | What "complete" needs |
|---|---|---|---|
| Create | `provisioning` then `running` | about 1.5 min to `running` | API `running` is not enough. For about 7.5 minutes after creation the scratch service answered from two pods, and the benchmark service briefly listed a pod that refused connections |
| Stop | `stopping` then `stopped` | 144 to 148 s (four stops, 8, 12, 16 and 32 GiB) | API `stopped` |
| Start | `starting` then `running` | 37 s at 16 GiB, 64 s at 8 GiB | SQL answered about 5 s before the API reported `running`; same pod name, uptime reset to zero |
| Resize while running | stays `running` throughout | 455 s | API state never changes. A new pod at the new size joins, both sizes serve queries alternately, then the old pod leaves |
| Resize while stopped | stays `stopped` | immediate | The next start came up directly at the new size (16 GiB, 4 vCPU, `max_threads` 4), one pod |
| Delete | 200, then `GET` returns 404 | immediate | 404 and absent from the service list |

Readiness rule used by the harness (`wait_ready` in `scripts/bench.py`): API state `running`, and the SQL probe
answers from the same host on four consecutive probes five seconds apart, and the server reports the expected
cgroup memory, and `system.clusters` lists exactly one replica, and no merges or mutations are running.
Sizes in the sweep are applied while the service is stopped.

Because each pod keeps its own `system.query_log`, statistics are read with
`clusterAllReplicas('default', system.query_log)` after `SYSTEM FLUSH LOGS ON CLUSTER default`.

### What a restart clears (preliminary, measured on the scratch service with a 60M-row probe table)

| Moment | Data bytes from object storage | Data bytes from local cache | Mark cache | Server time |
|---|---|---|---|---|
| Straight after load, run 1 | 0 | 91 MB | 86 hits, 0 misses | 3,406 ms |
| Straight after load, run 2 | 0 | 91 MB | 86 hits, 0 misses | 1,040 ms |
| After stop/start, run 1 | 91 MB | 49 MB | 84 hits, 2 misses | 1,261 ms |
| After stop/start, run 2 | 0 | 91 MB | 86 hits, 0 misses | 1,028 ms |
| After resize (new pod), run 1 | 91 MB | 47 MB | 86 hits, 2 misses | 942 ms |
| After resize (new pod), run 2 | 0 | 91 MB | 88 hits, 0 misses | 682 ms |

- Freshly written data is already in the local filesystem cache (cache-on-write), so a query straight after loading is not cold.
- Stop/start empties the cached column data: the first query fetched it from object storage.
- Marks were served from the mark cache on the first query after a restart, so the server warms marks at startup. The first run after a restart is therefore a post-restart measurement, not a fully cold one.
- This probe read only 91 MB. The check is repeated on the real benchmark tables before the baseline run.

### Other

- The benchmark service reads the source through a named collection (`src_otel`) with `remoteSecure`, so recorded SQL contains no credentials; the service's own query log shows the values as `[HIDDEN]`.
- The scratch service (`structured-bench-scratch`) existed only for these lifecycle tests and was deleted.
- Compute is billed per compute unit (8 GiB, 2 vCPU) per hour. Public list prices will be re-verified before any cost figure is reported.

## Phase 2: source data

Inspection SQL: `sql/00_source_inspection.sql`. Results: `raw/source_inspection/`.

- 68,049,604 rows, 21 active parts in 3 daily partitions, 9.03 GiB compressed / 87.49 GiB uncompressed (all source columns).
- `Timestamp` spans 2026-12-02 02:30:32.000000000 to 2026-12-04 02:30:32.972675328 UTC, exactly 48 hours, nanosecond precision.
- The table is static: the newest part was written 2026-12-02 23:41. Timestamps run ahead of the wall clock, i.e. this is a time-shifted OpenTelemetry demo capture, not live ingestion.
- 19 services. Four make up 70% of rows: `product-catalog` 21.6%, `frontend-proxy` 20.8%, `load-generator` 16.8%, `cart` 10.5%.
- Severity: `info` 59.07M, `information` 7.83M, `warn` 0.95M, `error` 195,531, `trace` 3,910. Raw values are kept as they are.
- Incident: from about 23:30 on 2026-12-02 to 03:30 on 2026-12-03, `payment` logs "Visa cache full: cannot add new item." and `frontend` logs "Failed to place order"; errors rise from tens per hour to about 48,000 per hour. The proxy returns HTTP 500 on `POST /api/checkout` in the same period.
- `frontend-proxy` bodies are Envoy access-log lines. A single regular expression parses all 14,146,078 of them into method, path, status, response flags, bytes and duration.
- `Body` needs escaping to be embedded in one line: 14.15M bodies contain a newline, 36.20M a double quote, 2.16M a backslash, 7,102 a tab. No carriage returns, no invalid UTF-8. Longest body 1,686 bytes, mean 284.
- `url.path`, `user_agent.original` and `k8s.pod.name` contain no quotes, backslashes or (for path and pod) whitespace.
- About 1.18M rows are exact duplicates on (Timestamp, ServiceName, Body, TraceId), so result ordering needs explicit tie-breakers.
- Not available in this data: more than one deployed version per service, or more than one real environment. No version or environment comparison is proposed.

## Phase 2: design as first proposed (superseded where the decision log below says so)

### Dataset

The whole source table as of the load: 68,049,604 rows, `Timestamp` in [2026-12-02 02:30:32, 2026-12-04 02:30:33) UTC.
The load selects from the source once into the structured table; every other table is derived from that
table inside the benchmark service, so all representations hold the same records.

### Structured columns: `Body` plus 13

| # | Column | Type | Comes from | Missing value |
|---|---|---|---|---|
| 1 | `Timestamp` | DateTime64(9) | source column | never missing |
| 2 | `ServiceName` | LowCardinality(String) | source column | `''` |
| 3 | `SeverityText` | LowCardinality(String) | source column, raw values | `''` |
| 4 | `TraceId` | String | source column | `''` (54% of rows) |
| 5 | `K8sNamespace` | LowCardinality(String) | `ResourceAttributes['k8s.namespace.name']` | `''` |
| 6 | `K8sNodeName` | LowCardinality(String) | `ResourceAttributes['k8s.node.name']` | `''` |
| 7 | `K8sPodName` | LowCardinality(String) | `ResourceAttributes['k8s.pod.name']` | `''` |
| 8 | `UrlPath` | String | `LogAttributes['url.path']` | `''` |
| 9 | `UserAgent` | LowCardinality(String) | `LogAttributes['user_agent.original']` | `''` |
| 10 | `HttpMethod` | LowCardinality(String) | parsed from `Body` (proxy access log) | `''` |
| 11 | `HttpStatusCode` | UInt16 | parsed from `Body` | `0` |
| 12 | `DurationMs` | UInt32 | parsed from `Body` | `0` |
| 13 | `BytesSent` | UInt64 | parsed from `Body` | `0` |
| 14 | `Body` | String | source column, unchanged | `''` |

Columns 8 to 13 are populated for `frontend-proxy` rows (20.8% of rows); columns 5 to 7 for 79% of rows.
No Nullable columns: a missing value is stored as the type default, and the unstructured line omits the key.

### Fixed time windows (UTC, half-open)

| Name | From | To | Rows |
|---|---|---|---|
| W47 | 2026-12-02 03:00:00 | 2026-12-04 02:00:00 | 66,629,616 |
| W24 | 2026-12-03 00:00:00 | 2026-12-04 00:00:00 | 33,293,230 |
| W5 (incident) | 2026-12-02 23:00:00 | 2026-12-03 04:00:00 | 6,564,273 |
| W1 | 2026-12-03 01:00:00 | 2026-12-03 02:00:00 | 1,284,435 |
| W15m | 2026-12-03 01:00:00 | 2026-12-03 01:15:00 | 319,932 |

### Ten queries

| Id | Question | Result | Window | Filters | Fields |
|---|---|---|---|---|---|
| Q1 | How much does each service log over time? | Stacked bars: count per 15 minutes per service | W47 | none | Timestamp, ServiceName |
| Q2 | How does the severity mix change over time? | Stacked bars: count per 5 minutes per severity | W24 | none | Timestamp, SeverityText |
| Q3 | Which services have the highest error rate? | Table per service: total, errors, warnings, error rate; sorted by error rate | W24 | none | Timestamp, ServiceName, SeverityText |
| Q4 | Which pods and nodes produced the errors and warnings during the incident? | Top 20 table: node, pod, service, errors, warnings | W5 | K8sNamespace = `otel-demo`; SeverityText in (`error`, `warn`) | Timestamp, K8sNamespace, K8sNodeName, K8sPodName, ServiceName, SeverityText |
| Q5 | Where and when does "cache full" appear in log bodies, and how many traces does it touch? | Bars: matches per 10 minutes per service, plus distinct traces | W47 | Body contains `cache full`, case-insensitive | Body, Timestamp, ServiceName, TraceId |
| Q6 | Show the latest error lines from one payment pod | List: newest 100 rows with timestamp, trace id, body | W15m | ServiceName = `payment`; SeverityText = `error`; K8sPodName = `payment-6b86776f95-85lkx` | Timestamp, ServiceName, SeverityText, K8sPodName, TraceId, Body |
| Q7 | How do proxy response status classes change over time? | Stacked area: count per 5 minutes per class (2xx to 5xx) | W24 | ServiceName = `frontend-proxy` | Timestamp, ServiceName, HttpStatusCode |
| Q8 | What are p50, p95 and p99 proxy latency per minute, by method, for load-test traffic? | Lines: exact percentiles per minute per method | W1 | ServiceName = `frontend-proxy`; UserAgent = `python-requests/2.32.3` | Timestamp, ServiceName, UserAgent, HttpMethod, DurationMs |
| Q9 | Which endpoints fail most, are slowest and send the most bytes? | Top 15 table per path without query string: requests, 5xx, requests of 1 s or more, mean duration, bytes sent | W47 | ServiceName = `frontend-proxy` | Timestamp, ServiceName, UrlPath, HttpStatusCode, DurationMs, BytesSent |
| Q10 | Show every log line of one trace across services | List: 14 rows in time order with service, severity, body | W24 | TraceId = `098974345ceafb50c15ba18381e09dc2` | TraceId, Timestamp, ServiceName, SeverityText, Body |

### Field-to-query mapping

| Field | Q1 | Q2 | Q3 | Q4 | Q5 | Q6 | Q7 | Q8 | Q9 | Q10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Body | | | | | filter | output | | | | output |
| Timestamp | filter, group | filter, group | filter | filter | filter, group | filter, order, output | filter, group | filter, group | filter | filter, order, output |
| ServiceName | group | | group | group | group | filter | filter | filter | filter | output |
| SeverityText | | group | aggregate | filter, aggregate | | filter | | | | output |
| TraceId | | | | | aggregate | output | | | | filter |
| K8sNamespace | | | | filter | | | | | | |
| K8sNodeName | | | | group | | | | | | |
| K8sPodName | | | | group | | filter | | | | |
| UrlPath | | | | | | | | | group | |
| UserAgent | | | | | | | | filter | | |
| HttpMethod | | | | | | | | group | | |
| HttpStatusCode | | | | | | | group | | aggregate | |
| DurationMs | | | | | | | | aggregate | aggregate | |
| BytesSent | | | | | | | | | aggregate | |

## Decision log (design changes made at the approval gate, 2026-12-03)

The proposal above was reviewed and changed. Where this log and the proposal disagree, this log wins.
The structured columns, the five time windows and the ten questions were approved as proposed.

| # | Decision | Decided by | Replaces | Reason given |
|---|---|---|---|---|
| D1 | The service runs **three replicas**, every size in the sweep | requester | 1 replica | A production-shaped service |
| D2 | Each query runs **five times** per group. Run 1 is the post-restart measurement. "Hot" is the fastest run that landed on a replica which had already executed that query in the group | requester | 3 runs, hot = faster of runs 2 and 3 | Requests are spread over three replicas, so a second run is not guaranteed to hit a warm replica; with five runs over three replicas at least one must |
| D3 | The unstructured table keeps `Timestamp` as a typed column and is sorted by it: `(Timestamp DateTime64(9), Line String) ORDER BY Timestamp` | requester | one String column, no sort key | Nobody stores logs without a time column; time-range pruning is available to both sides |
| D4 | Both tables get a **text index** on their free-text column (`Line` unstructured, `Body` structured), same tokenizer (`splitByNonAlpha`) and lower-casing preprocessor | requester | no indexes on either side | Full-text search is a normal log workload; both sides get the same tool |
| D5 | The structured table gets **appropriate skip indexes** (for example minmax on `DurationMs`) and **appropriate codecs**; the unstructured table keeps defaults | requester | default codecs, no skip indexes | The structured table is to be shown at its best: tuned as someone who adopts structured logging would tune it |
| D6 | The structured **ordering key is chosen by experiment** across several candidates, on compressed size and on query time, including ClickHouse's own row-ordering heuristic | requester | `ORDER BY (ServiceName, Timestamp)` fixed up front | Find the lowest size that does not cost query time |
| D7 | The **query result cache is off** (`use_query_cache = 0`). The **query condition cache stays on** at the service default (`use_query_condition_cache = 1`) | requester | both off | The condition cache is part of how the service is normally run; the result cache would return stored answers |
| D8 | The log line holds **values only, by position**, with no field names. Queries extract a field from its known position | requester | `key="value"` pairs | The unstructured side should not carry column names |
| D9 | **Ingestion cost is measured too**: CPU and memory while inserting the same records into each representation | requester | not measured | Structuring might move cost from query time to insert time |
| D10 | The benchmark must be **reproducible by anyone**: both datasets published as Parquet in a public bucket, plus a script that loads them into any ClickHouse the user has credentials for, runs both sets of queries and writes a report. The script does not resize anything | requester | not planned | "That's the most important thing" |
| D11 | Nothing secret in this folder: credentials only in `.env` and `creds.md`, both ignored by git | requester | | The folder may be checked in |

### Scope change after the baseline (2026-12-03, about 20:45 UTC)

| # | Decision | Decided by | Replaces | Reason given |
|---|---|---|---|---|
| D18 | **Storage and compression are not a question of this benchmark.** The sizes that were measured stay in this record and in the report as reference figures; they are not presented as a finding, and no document treats "how much smaller is the structured table" as something the benchmark answers. The measurement itself is left as it is (`scripts/compression.py`, the `storage` step of `reproduce/run.py`) | requester | Phase 4 of the brief as a result in its own right; the storage tile and section of the report | The structured table keeps the body, so it holds the same content as the unstructured table and cannot be smaller unless the body were rebuilt from the structured fields, which is not going to be done |

What the measurements say about that reasoning: it holds for typed columns on their own and not for the table as
designed. Storing the fields as typed columns changed the column data by 3.5% (2,684 against 2,780 MiB, both
sorted by time with default codecs), and the message and the trace id are 88% of the structured column data.
The structured table is nevertheless 42% smaller on disk (3.81 against 6.52 GiB). On 2026-12-04 the requester
noticed this and asked whether it is a result of the ordering. A control table answered it (Phase 4 record,
"Control: the structured table sorted by time"): 59% of the difference comes from the sort order, 28% from the
text index covering the message only instead of the whole line, and 13% from typed columns and codecs.

Correction: until 2026-12-04 this paragraph ended "They are not an effect of structuring". That was too strong.
The sort order by service and severity exists only because those fields are columns, and a text index over the
message alone is enough only because the other fields can be filtered as columns.

D18 stands as decided: storage is not a question the benchmark set out to answer. At the requester's request
the report states the size difference and its causes in the table sizes section, as an observation.

Where this changes the reading of earlier entries: D5 and D6 asked for codecs and for an ordering key chosen
"on compressed size and on query time". Those experiments were run and are recorded below as they happened. The
size criterion no longer matters for the results; the chosen key and codecs are unchanged.

### Consequences worked out from those decisions

- **Three replicas, one query at a time.** Parallel replicas are off (service default), so one query runs on one replica
  and uses that replica's 8 vCPU / 32 GiB at the baseline. Per-replica and whole-service figures are both reported.
  Storage is shared (SharedMergeTree on object storage): three replicas read one copy of the data, so compressed sizes
  do not multiply by three. Each replica has its own local filesystem cache, mark cache and query condition cache.
- **Which replica served a run** is recorded for every execution (from `system.query_log`), with how many earlier runs
  of the same query that replica had already served in the group.
- **Readiness** before a group now requires: API state `running`; exactly three replicas answering; all at the expected
  memory; all on the same server version; no merges or mutations; stable across consecutive probes.
- **`INSERT ... SELECT` writes rows three times on this service unless told otherwise.** The Cloud default
  `parallel_distributed_insert_select = 2` runs a local-to-local `INSERT ... SELECT` on every replica. Found on the
  10-minute sample (649,611 rows instead of 216,537). Every load statement sets `parallel_distributed_insert_select = 0`
  and every load is followed by a row-count check.
- **Line format** (D8), defined once in `scripts/line_format.py`: twelve space-separated fields then the body,
  `severity service namespace node pod trace_id method status duration_ms bytes_sent url_path "user agent" <body>`.
  Absent values are `-`. The body is the verbatim tail. A round-trip check parses every line back and compares hashes
  of all fourteen values with the typed table.

## Phase 3 record (in the order things happened, 2026-12-03)

### Mixed server versions on every three-replica service (limitation L1)

- After the benchmark service was scaled from 1 to 3 replicas (while stopped), the replicas reported different builds:
  `zq4czmt` and `vb0c1tk` on 26.4.1.2509, `1yshddl` on 26.6.1.2292. The API reports "26.4". All three run with
  `compatibility = 26.4`.
- A stop/start did not change it. A brand-new service created with three replicas (`structured-logs-bench-3r`,
  id `<service-id>`, created 12:38, deleted 12:50 UTC, never held data) came up the same way: two replicas on
  26.4.1.2509, one on 26.6.1.2292. So on this staging environment a three-replica service always carries one
  replica on a newer build. No API call changes that (no upgrade window is configured; the settings API is not
  enabled for the organisation).
- Consequence for the method: **every measured query runs on a replica that reports 26.4.1.2509**. The harness
  checks the versions before every group and stops if the set of 26.4 replicas changes. The 26.6 replica is part of
  the service (three replicas, as decided) but serves no measured query.
- How a replica is chosen: the Cloud load balancer keeps an HTTP keep-alive connection on one replica (verified:
  8 requests on one connection always reached the same pod; 24 fresh connections were spread 9 / 8 / 7).
  `Client.pin(replica)` in `scripts/chsql.py` reconnects until `hostName()` is the wanted pod and then reuses that
  connection. No service routing setting was changed.
- Side effects seen with mixed versions: a cluster-wide system query that selects a column literally named `table`
  through `clusterAllReplicas` fails with `NOT_FOUND_COLUMN_IN_BLOCK` when the initiator and a remote differ in
  version. Harness queries avoid selecting that column across the cluster.
- Text-index MergeTree settings (`text_index_serialization_version = v0_initial`, ...) exist only on the 26.6
  replica and are set to the initial format, i.e. the newer replica writes the format the older ones read.
- `SYSTEM STOP MERGES` on the 26.6 replica did not keep it from merging (SharedMergeTree assigns merges to any
  replica). Which replica wrote the final part of each benchmark table is recorded in `raw/load/settle_*.json`.

### Snapshot

- `sql/01_base_snapshot.sql`, run pinned to `zq4czmt`: one `INSERT ... SELECT` from the source through the named
  collection, 56 s. Results in `raw/load/`.
- Verified against the source: 68,049,604 rows on both sides, identical `sum(cityHash64(Timestamp, ServiceName,
  SeverityText, TraceId, Body))` = 2253142784097013366, identical total body bytes (19,307,518,603), same first and
  last timestamp. Rows with HTTP fields 14,146,078; with a pod name 53,800,741; with a trace id 33,093,517.
- Check 06: no header value in this dataset contains whitespace or a backslash, or is a literal `-`; no user agent
  contains a quote or backslash. So on the query side a field can be compared as the raw token, without un-escaping.
- Cardinalities: 19 services, 5 severities, 4 namespaces, 4 nodes, 22 pods, 55,314 URL paths (38 without the query
  string), 3 user agents, 3 methods, 6 status codes, 13.9M trace ids, 37.8M distinct bodies.

### `OPTIMIZE ... FINAL` on SharedMergeTree is asynchronous

It returns in about 2 s after scheduling the merge; the merge then runs in the background (130 s for the base
table, 226 s for the unstructured table). A second `OPTIMIZE` while it runs fails. `scripts/settle.py` issues it,
polls until the table has one active part and no merge is running anywhere, checks the row count and records the
replica that wrote the final part. Every benchmark table is measured as exactly one part.

### Parallel replicas returned wrong results; every query runs on one replica (limitation L2, decision D17)

Found at 14:39 UTC, when the equivalence check on the final tables failed for Q1 to Q4: some counts returned by the
unstructured queries were exactly 2 or 3 times the structured ones. All tables held the right number of rows
(68,049,604, one part each).

- **Cause.** The service's default settings profile contains `enable_parallel_replicas = 1`,
  `automatic_parallel_replicas_mode = 1`, `cluster_for_parallel_replicas = default`, `max_parallel_replicas = 100`.
  In automatic mode the server collects statistics the first time it sees a query and may split the read across the
  replicas from the second execution on. Such executions have `ProfileEvents['ParallelReplicasUsedCount'] = 1` in
  the query log.
- **On this service those executions are not reliable.** The same statement,
  `SELECT count(), sum(cityHash64(<text column>) % 7) FROM <table> WHERE <24-hour window>`, five times in a row with
  service defaults (true count 33,293,230; 68,049,604 without the WHERE). The first execution of each ran on one
  replica; the other four used parallel replicas:

  | Table | Run 1 | Run 2 | Run 3 | Run 4 | Run 5 |
  |---|---|---|---|---|---|
  | `bench.logs_unstructured` (text index) | correct | 2x | 2x | correct | 2x |
  | `bench.lines_base` (same lines, no index) | correct | correct | 2x | correct | 3x |
  | `bench.logs_base` (typed, time-ordered) | correct | correct | 2x | 3x | 3x |
  | `bench.logs_structured` | correct | correct | correct | 2x | 2x |
  | `bench.logs_unstructured`, no WHERE | correct | correct | 3x | 3x | 3x |
  | `bench.lines_base`, no WHERE | correct | correct | 2x | 2x | 3x |

  A variant of the statement (`sum(length(Line))`) failed instead: `NOT_FOUND_COLUMN_IN_BLOCK: Not found column
  sum(__table1.Line.size) in block ... While executing Remote`. Both symptoms are consistent with the replicas
  running different server versions (L1), but that was not proven: a three-replica service on one version cannot be
  obtained in this environment.
- **What can be changed.** `automatic_parallel_replicas_mode` cannot be set by a client here ("Changes to
  EXPERIMENTAL settings are disabled in the server config"). `enable_parallel_replicas = 0` can; with it, 0 of 17
  test executions used parallel replicas and all 17 results were correct.
- **Decision D17.** Every statement the scripts send to the benchmark service carries
  `enable_parallel_replicas = 0, max_parallel_replicas = 1` (`scripts/bench_settings.py`, applied to all requests
  by `scripts/chsql.py`). For every measured run the harness stores `ParallelReplicasUsedCount` and marks the run
  invalid if it is not 0; it also hashes the result of every run and flags a group whose runs returned different
  results.
- **What this means for the results.** A query is executed by one replica: 8 vCPU and 32 GiB at the baseline size.
  The other two replicas provide availability, not speed. What parallel replicas would add for either
  representation is not measured.
- **What it invalidated.** Every design-experiment timing taken between 12:49 and 14:40 UTC (in the 13:00 hour, 557
  of 1,339 SELECTs on benchmark tables used parallel replicas). Those files are kept in
  `raw/experiments/superseded_parallel_replicas/` and are not used. All of those experiments were run again with
  parallel replicas off; the tables below are from the new runs. Table sizes do not depend on how a query is
  executed and are unchanged. The fingerprint and round-trip checks were also run again with parallel replicas off
  and returned the same values (`raw/load/`).
- **Correction.** An earlier version of this record attributed `query_log.read_rows` being 2 to 3 times the rows in
  the queried range to PREWHERE. That was wrong: it was the sum over the replicas of a parallel-replica execution.
  With parallel replicas off, `read_rows` is the number of rows in the selected granules (33,300,480 for 4,065
  granules in the example above). The report uses `read_rows`, `read_bytes`, and the physical counters
  `ReadCompressedBytes`, `CompressedReadBufferBytes` and `SelectedMarks` from `ProfileEvents`.

### Design experiments: what was tried and what was chosen (D5, D6, D12 to D17)

Scripts: `scripts/experiments.py` (table variants), `scripts/codec_lab.py`, `scripts/line_codec_lab.py`,
`scripts/index_lab.py` (index and setting tests), `scripts/unstructured_forms.py`. Raw results: `raw/experiments/`.
The tables in this section are generated from those files by `scripts/design_tables.py --update`.

How these numbers were taken:

- Every variant is a full copy of the snapshot (68,049,604 rows) merged to one part, in database `bench_exp`.
- One replica (`zq4czmt`, 8 vCPU, 32 GiB), parallel replicas off, result cache off.
- "Hot" = fastest of the repeated runs (five runs for the table variants, three for the index and form tests),
  server-side `query_duration_ms`.
- "Cold-like" = the first run after dropping that replica's filesystem, mark, index-mark, primary-index,
  text-index, query-condition and uncompressed caches. It approximates a restarted replica and is used only to
  choose a design. The benchmark's cold numbers come from real restarts.
- These timings choose a design; they are not benchmark results.
- Compare numbers within one table, not across tables. The table-variant timings (`experiments.py`: ordering keys,
  size variants) discard the query result (`FORMAT Null`); the index, form and decomposition timings fetch it, as the
  benchmark does, and the same query on the same table is 10 to 15% slower measured that way.
- Rows of the two index tables below were measured while the second replica was running other test queries
  ("measured alongside"). That adds noise: one table variant measured that way showed a hot time of 368 ms that was
  209 ms when re-measured alone. In those tables the two settings of a comparison were measured interleaved under the
  same conditions, and the conclusions drawn are differences of several times or "no difference". Everything that
  decides between close alternatives (ordering keys, size variants, unstructured query forms) was measured alone.

<!-- design-tables:begin (generated by scripts/design_tables.py) -->

#### Ordering key (default codecs, no skip indexes)

| Variant | ORDER BY | Data MiB | vs time-only | Body MiB | TraceId MiB | Timestamp MiB | Geo-mean hot time vs time-only | Sum of 10 hot times (ms) | Q1 | Q2 | Q3 | Q4 | Q5 | Q6 | Q7 | Q8 | Q9 | Q10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `k_ts` | `Timestamp` | 2689 | 1.00 | 2031 | 260 | 199 | 1.00 | 2018 | 405 | 188 | 108 | 40 | 564 | 24 | 137 | 17 | 529 | 6 |
| `k_svc_ts` | `(ServiceName, Timestamp)` | 2398 | 0.89 | 1692 | 400 | 214 | 0.55 | 1073 | 395 | 203 | 118 | 22 | 39 | 6 | 62 | 13 | 204 | 11 |
| `k_svc_sev_ts` | `(ServiceName, SeverityText, Timestamp)` | 2397 | 0.89 | 1690 | 401 | 214 | 0.56 | 1081 | 395 | 200 | 116 | 17 | 52 | 5 | 64 | 14 | 205 | 13 |
| `k_svc_pod_ts` | `(ServiceName, K8sPodName, Timestamp)` | 2397 | 0.89 | 1691 | 401 | 215 | 0.58 | 1101 | 395 | 206 | 119 | 17 | 63 | 6 | 63 | 14 | 206 | 12 |
| `k_svc_sev_pod_ts` | `(ServiceName, SeverityText, K8sPodName, Timestamp)` | 2396 | 0.89 | 1690 | 402 | 215 | 0.55 | 1095 | 400 | 197 | 119 | 18 | 65 | 5 | 60 | 14 | 208 | 9 |
| `k_hour_svc_ts` | `(toStartOfHour(Timestamp), ServiceName, Timestamp)` | 2400 | 0.89 | 1692 | 402 | 214 | 0.59 | 1106 | 383 | 189 | 111 | 23 | 68 | 5 | 79 | 13 | 224 | 11 |
| `k_svc_hour_sev_ts` | `(ServiceName, toStartOfHour(Timestamp), SeverityText, Timestamp)` | 2397 | 0.89 | 1690 | 402 | 214 | 0.55 | 1081 | 398 | 205 | 118 | 17 | 41 | 5 | 63 | 14 | 207 | 13 |
| `k_svc_http_ts` | `(ServiceName, HttpMethod, HttpStatusCode, substringIndex(UrlPath, '?', 1), Timestamp)` | 2351 | 0.87 | 1670 | 405 | 227 | 0.56 | 1105 | 406 | 205 | 120 | 22 | 38 | 5 | 76 | 16 | 207 | 10 |
| `k_svc_sev_body24` | `(ServiceName, SeverityText, K8sPodName, left(Body, 24), Timestamp)` | 2450 | 0.91 | 1643 | 472 | 237 | 0.58 | 1145 | 402 | 224 | 138 | 17 | 66 | 6 | 63 | 12 | 207 | 10 |
| `k_ror` | `tuple()` + `optimize_row_order = 1` | 2385 | 0.89 | 1628 | 392 | 345 | 0.61 | 1163 | 366 | 242 | 169 | 22 | 68 | 4 | 75 | 21 | 187 | 9 |
| `k_svc_ror` | `ServiceName` + `optimize_row_order = 1` | 2457 | 0.91 | 1643 | 474 | 320 | 0.58 | 1150 | 375 | 241 | 168 | 21 | 36 | 4 | 82 | 20 | 194 | 9 |
| `k_svc_hour_ror` | `(ServiceName, toStartOfHour(Timestamp))` + `optimize_row_order = 1` | 2442 | 0.91 | 1639 | 470 | 309 | 0.47 | 969 | 372 | 187 | 108 | 16 | 36 | 5 | 55 | 11 | 171 | 8 |

#### Codecs and types (the same column stored several times in one table sorted by the chosen key)

| Column | Type | Codec | Compressed MiB | vs first row of the group | Full-scan time (s) |
|---|---|---|---|---|---|
| Timestamp | DateTime64(9, 'UTC') | service default | 214.3 | 1.00 | 0.232 |
| Timestamp | DateTime64(9, 'UTC') | ZSTD(3) | 204.4 | 0.95 | 0.233 |
| Timestamp | DateTime64(9, 'UTC') | Delta(8), ZSTD(1) | 198.2 | 0.92 | 0.246 |
| Timestamp | DateTime64(9, 'UTC') | Delta(8), ZSTD(3) | 201.3 | 0.94 | 0.248 |
| Timestamp | DateTime64(9, 'UTC') | Delta(8), LZ4 | 285.5 | 1.33 | 0.199 |
| Timestamp | DateTime64(9, 'UTC') | DoubleDelta, ZSTD(1) | 250.6 | 1.17 | 0.28 |
| Timestamp | DateTime64(9, 'UTC') | T64, ZSTD(1) | 221.8 | 1.04 | 0.22 |
| Body | String | ZSTD(1) | 1692.1 | 1.00 | 1.621 |
| Body | String | ZSTD(3) | 1732.7 | 1.02 | 1.591 |
| Body | String | ZSTD(6) | 1517.3 | 0.90 | 1.397 |
| Body | String | ZSTD(9) | 1432.9 | 0.85 | 1.32 |
| Body | String | ZSTD(12) | 1370.4 | 0.81 | 1.317 |
| Body | String | LZ4 | 3088.1 | 1.83 | 1.154 |
| TraceId | String | ZSTD(1) | 401.8 | 1.00 | 0.351 |
| TraceId | String | ZSTD(3) | 439.7 | 1.09 | 0.363 |
| TraceId | String | ZSTD(6) | 398.9 | 0.99 | 0.316 |
| TraceId | String | ZSTD(9) | 433.6 | 1.08 | 0.374 |
| TraceId | FixedString(32) | ZSTD(1) | 393.9 | 0.98 | 0.292 |
| unhex(TraceId) | FixedString(16) | ZSTD(1) | 392.3 | 0.98 | 0.182 |
| UrlPath | String | ZSTD(1) | 39.8 | 1.00 |  |
| UrlPath | String | ZSTD(3) | 38.9 | 0.98 |  |
| UrlPath | String | ZSTD(6) | 33.7 | 0.85 |  |
| UrlPath | LowCardinality(String) | ZSTD(1) | 11.4 | 0.29 |  |
| DurationMs | UInt32 | ZSTD(1) | 21.0 | 1.00 |  |
| DurationMs | UInt32 | ZSTD(3) | 20.8 | 0.99 |  |
| DurationMs | UInt32 | T64, ZSTD(1) | 17.1 | 0.82 |  |
| DurationMs | UInt32 | T64, LZ4 | 19.7 | 0.94 |  |
| BytesSent | UInt64 | ZSTD(1) | 18.7 | 1.00 |  |
| BytesSent | UInt64 | ZSTD(3) | 20.4 | 1.09 |  |
| BytesSent | UInt64 | T64, ZSTD(1) | 17.2 | 0.92 |  |
| HttpStatusCode | UInt16 | ZSTD(1) | 2.0 | 1.00 |  |
| HttpStatusCode | UInt16 | T64, ZSTD(1) | 3.1 | 1.55 |  |
| K8sPodName | LowCardinality(String) | ZSTD(1) | 1.4 | 1.00 |  |
| K8sPodName | LowCardinality(String) | ZSTD(3) | 1.4 | 1.04 |  |

Control for the unstructured table (`scripts/line_codec_lab.py`, sorted by Timestamp): `Line` is 2581 MiB at ZSTD(1), 2571 at ZSTD(3), 2317 at ZSTD(6) (10% smaller) and 2215 at ZSTD(9). `Timestamp` is 199 MiB with the default codec and 211 with Delta.

#### Skip-index variants: size

| Variant | What it adds | Data MiB | Index MiB | On disk MiB |
|---|---|---|---|---|
| `f_codecs` | nothing (chosen key, codecs and types) | 2173 | 0 | 2174 |
| `f_idx_bloom01` | text(Body), bloom_filter(0.01) on TraceId, minmax on DurationMs and HttpStatusCode | 2173 | 1751 | 3925 |
| `f_idx_bloom001` | the same with bloom_filter(0.001) | 2173 | 1765 | 3939 |
| `f_body_zstd9` | nothing; Body at ZSTD(9) | 2091 | 0 | 2092 |
| `t_trace_text` | text index on TraceId | 2173 | 537 | 2711 |
| `t_trace_proj` | projection `(TraceId, _part_offset) ORDER BY TraceId` | 2173 | 0 | 2660 |

#### Skip-index variants and index settings: first and repeated runs

| Query | Table | Index settings | Cold-like ms (2 repetitions) | Hot ms (2 repetitions) | Granules read, first / last run |
|---|---|---|---|---|---|
| Q5 | no skip index (`f_codecs`) | service default | 9274 / 8599 | 52 / 52 | 8,165 / 26 |
| Q5 | no skip index (`f_codecs`) | `use_skip_indexes_on_data_read = 0` | 8439 / 8287 | 52 / 52 | 8,165 / 26 |
| Q5 | no skip index (`f_codecs`) | `use_query_condition_cache = 0` | 8243 / 8394 | 6560 / 6556 | 8,165 / 8,165 |
| Q5 | no skip index (`f_codecs`) | `query_plan_direct_read_from_text_index = 0` | 8222 / 8261 | 51 / 52 | 8,165 / 26 |
| Q10 | no skip index (`f_codecs`) | service default | 950 / 792 | 14 / 15 | 4,102 / 8 |
| Q10 | no skip index (`f_codecs`) | `use_skip_indexes_on_data_read = 0` | 692 / 739 | 14 / 15 | 4,102 / 8 |
| Q10 | text index on Body; bloom_filter(0.001) on TraceId (`f_idx_bloom001`) | service default | 1319 / 1145 | 56 / 56 | 8 / 8 |
| Q10 | text index on Body; bloom_filter(0.001) on TraceId (`f_idx_bloom001`) | `use_skip_indexes_on_data_read = 0` | 3195 / 3006 | 16 / 16 | 8 / 8 |
| Q5 | text index on Body; bloom_filter(0.01) on TraceId (`f_idx_bloom01`) | service default | 1639 / 1256 | 176 / 178 | 5,890 / 5,890 |
| Q5 | text index on Body; bloom_filter(0.01) on TraceId (`f_idx_bloom01`) | `use_skip_indexes_on_data_read = 0` | 1333 / 1246 | 30 / 29 | 5,890 / 26 |
| Q5 | text index on Body; bloom_filter(0.01) on TraceId (`f_idx_bloom01`) | `use_query_condition_cache = 0` | 1479 / 1379 | 176 / 176 | 5,890 / 5,890 |
| Q5 | text index on Body; bloom_filter(0.01) on TraceId (`f_idx_bloom01`) | `query_plan_direct_read_from_text_index = 0` | 7876 / 7798 | 5354 / 5320 | 5,890 / 5,890 |
| Q10 | text index on Body; bloom_filter(0.01) on TraceId (`f_idx_bloom01`) | service default | 1004 / 933 | 46 / 45 | 30 / 30 |
| Q10 | text index on Body; bloom_filter(0.01) on TraceId (`f_idx_bloom01`) | `use_skip_indexes_on_data_read = 0` | 1392 / 1366 | 16 / 16 | 30 / 8 |
| Q10 | projection ordered by TraceId (`t_trace_proj`) | service default | 861 / 663 | 18 / 18 | 4,102 / 4,102 |
| Q10 | projection ordered by TraceId (`t_trace_proj`) | `use_skip_indexes_on_data_read = 0` | 808 / 612 | 18 / 18 | 4,102 / 4,102 |
| Q10 | text index on TraceId (`t_trace_text`) | service default | 1104 / 927 | 19 / 19 | 8 / 8 |
| Q10 | text index on TraceId (`t_trace_text`) | `use_skip_indexes_on_data_read = 0` | 3029 / 3118 | 16 / 16 | 8 / 8 |

#### Index evaluation before reading (D12), all ten queries on the final tables

| Query | Representation | Cold-like ms, default | Cold-like ms, indexes before read | Hot ms, default | Hot ms, indexes before read | Granules last run, default / before read | Same result |
|---|---|---|---|---|---|---|---|
| Q1 | structured | 601 | 570 | 445 | 453 | 8,164 / 8,164 | yes |
| Q1 | unstructured | 4380 | 4133 | 2759 | 2744 | 8,135 / 8,135 | yes |
| Q2 | structured | 398 | 433 | 238 | 240 | 4,102 / 4,102 | yes |
| Q2 | unstructured | 1858 | 1884 | 1314 | 1312 | 4,065 / 4,065 | yes |
| Q3 | structured | 319 | 299 | 146 | 147 | 4,102 / 4,102 | yes |
| Q3 | unstructured | 1943 | 1836 | 1340 | 1345 | 4,065 / 4,065 | yes |
| Q4 | structured | 377 | 240 | 21 | 21 | 51 / 51 | yes |
| Q4 | unstructured | 656 | 628 | 321 | 323 | 802 / 802 | yes |
| Q5 | structured | 1284 | 1291 | 177 | 31 | 5,890 / 26 | yes |
| Q5 | unstructured | 6899 | 6698 | 1890 | 253 | 8,135 / 621 | yes |
| Q6 | structured | 357 | 378 | 7 | 6 | 1 / 1 | yes |
| Q6 | unstructured | 753 | 752 | 29 | 28 | 40 / 40 | yes |
| Q7 | structured | 309 | 302 | 70 | 70 | 853 / 853 | yes |
| Q7 | unstructured | 4173 | 4186 | 1507 | 1501 | 4,065 / 4,065 | yes |
| Q8 | structured | 270 | 252 | 18 | 18 | 37 / 37 | yes |
| Q8 | unstructured | 789 | 780 | 95 | 93 | 158 / 158 | yes |
| Q9 | structured | 269 | 238 | 136 | 132 | 1,693 / 1,693 | yes |
| Q9 | unstructured | 8633 | 8624 | 3326 | 3323 | 8,135 / 8,135 | yes |
| Q10 | structured | 737 | 704 | 15 | 15 | 8 / 8 | yes |
| Q10 | unstructured | 445 | 435 | 15 | 10 | 2 / 2 | yes |

#### Unstructured query forms (D14)

| Query | Form | Cold-like ms | Hot ms | Granules read, first / last run | Same result as structured | Used |
|---|---|---|---|---|---|---|
| Q1 | regular expression | 5091 | 3414 | 8,135 / 8,135 | yes |  |
| Q1 | `splitByChar(' ', Line, n)` | 4516 | 3009 | 8,135 / 8,135 | yes | yes |
| Q1 | `position` + `substring` | 4703 | 3046 | 8,135 / 8,135 | yes |  |
| Q2 | regular expression | 2093 | 1480 | 4,065 / 4,065 | yes |  |
| Q2 | `splitByChar(' ', Line, n)` | 2127 | 1426 | 4,065 / 4,065 | yes |  |
| Q2 | `position` + `substring` | 2063 | 1361 | 4,065 / 4,065 | yes | yes |
| Q3 | regular expression | 2362 | 1718 | 4,065 / 4,065 | yes |  |
| Q3 | `splitByChar(' ', Line, n)` | 2219 | 1461 | 4,065 / 4,065 | yes | yes |
| Q3 | `position` + `substring` | 2197 | 1517 | 4,065 / 4,065 | yes |  |
| Q4 | regular expression | 657 | 298 | 802 / 802 | yes | yes |
| Q4 | text-index prefilter + regular expression | 1552 | 258 | 802 / 802 | yes |  |
| Q4 | text-index prefilter + split | 1370 | 354 | 802 / 802 | yes |  |
| Q4 | `splitByChar(' ', Line, n)` | 641 | 346 | 802 / 802 | yes |  |
| Q5 | text index on the line, then tokens and phrase on the body tail | 7127 | 246 | 8,135 / 621 | yes | yes |
| Q5 | tokens and phrase on the body tail, no index | 23830 | 1528 | 8,135 / 621 | yes |  |
| Q5 | text index and phrase on the line, then tokens and phrase on the body tail | 7190 | 267 | 8,135 / 621 | yes |  |
| Q6 | regular expression | 832 | 29 | 40 / 40 | yes | yes |
| Q6 | text-index prefilter + regular expression | 1321 | 33 | 40 / 40 | yes |  |
| Q6 | `startsWith` + regular expression | 1126 | 30 | 40 / 40 | yes |  |
| Q7 | regular expression | 4018 | 1700 | 4,065 / 4,065 | yes |  |
| Q7 | text-index prefilter + regular expression | 4194 | 1591 | 4,065 / 4,065 | yes | yes |
| Q7 | text-index prefilter + split | 4489 | 1950 | 4,065 / 4,065 | yes |  |
| Q7 | `splitByChar(' ', Line, n)` | 3720 | 1893 | 4,065 / 4,065 | yes |  |
| Q8 | regular expression | 951 | 97 | 158 / 158 | yes | yes |
| Q8 | text-index prefilter + regular expression | 1559 | 106 | 158 / 158 | yes |  |
| Q9 | regular expression | 8241 | 3744 | 8,135 / 8,135 | yes |  |
| Q9 | text-index prefilter + regular expression | 8515 | 3513 | 8,135 / 8,135 | yes | yes |
| Q9 | text-index prefilter + split | 9195 | 4450 | 8,135 / 8,135 | yes |  |
| Q10 | `hasToken` on the trace id + regular expression | 481 | 10 | 2 / 2 | yes | yes |
| Q10 | regular expression | 2329 | 10 | 4,065 / 2 | yes |  |

<!-- design-tables:end -->

#### What the tables say, and what was decided

**Ordering key.** Putting `ServiceName` first makes the column data 11% smaller than time-only ordering (Body 2,031 to
about 1,690 MiB) and cuts the geometric-mean hot time by 41 to 45%. `TraceId` gets larger (260 to about 400 MiB)
because the rows of one trace are no longer adjacent, and the trace lookup (Q10) gets slower (6 to 13 ms hot).
Among the service-first keys the sizes are within 2% and the times within a few percent.

"ClickHouse inferring the ordering key": the server has no setting that picks an `ORDER BY`. The closest feature is
the MergeTree setting `optimize_row_order`, which reorders rows inside equal sort-key ranges by column cardinality
at insert time. Three variants use it. `k_svc_hour_ror` was the fastest variant (geometric mean 0.47 against 0.56,
sum of hot times 969 against 1,081 ms) and 2% larger than the chosen key. It was not chosen: its row order
depends on how the data was split into insert blocks (it needed 4M-row blocks; 8M-row blocks ran the replica out of
memory next to other builds), so two loads of the same data do not give the same table, which conflicts with D10;
and the gain is a few milliseconds per query.

**Chosen (D13): `ORDER BY (ServiceName, SeverityText, Timestamp)`.** The choice is among near-ties. The seven
deterministic service-first keys are within about 4% of each other in size (2,351 to 2,450 MiB) and between 0.55
and 0.58 on the geometric-mean hot time, which is inside the run-to-run noise of these measurements. The chosen key
is not the single best on either measure: `k_svc_http_ts` is 1.9% smaller (2,351 against 2,397 MiB) at the same
geometric mean (0.56) and a higher sum of hot times (1,105 against 1,081 ms), and `(ServiceName, Timestamp)` is
1 MiB larger with a sum of hot times 8 ms lower. `(ServiceName, SeverityText, Timestamp)` was taken because it
puts the two low-cardinality columns that log queries filter on in front of the time, it is among the keys with the lowest
Q4 time (service and severity filter: 17 ms, against 22 ms for `(ServiceName, Timestamp)` and `k_svc_http_ts`),
and it is not built around one service's fields as `k_svc_http_ts` is. A reviewer who weighs size above all would pick `k_svc_http_ts` and gain 46 MiB. Since decision D18 size is not
a question of the benchmark, so this difference has no bearing on the results.

Correction (2026-12-03, 19:10 UTC): an earlier version of this paragraph said the chosen key had the "smallest
column data among the deterministic keys together with three others" and the "second-lowest hot time". The table
above does not support that wording; it was replaced by the paragraph above. The key itself is unchanged.

**Codecs and types (D13).** `Timestamp CODEC(Delta(8), ZSTD(1))` (7.5% smaller; the full scan is 6% slower, and the
two queries that scan 24 hours of timestamps are 5 to 8% slower with it: kept, following the guidance in
https://clickhouse.com/blog/log-compression-170x, for a saving of 16 MiB). `Body CODEC(ZSTD(6))` (10% smaller and
14% faster to scan). `DurationMs` and `BytesSent CODEC(T64, ZSTD(1))` (18% and 8% smaller).
`UrlPath LowCardinality(String)` (71% smaller, and Q9 goes from 205 to 116 ms hot; 55,314 distinct values; a change
from the approved `String` type, values identical). `ZSTD(1)` everywhere else. `TraceId` did not respond to any
codec or to a fixed-width or binary type. `ZSTD(9)` and `ZSTD(12)` on Body save a further 5 and 9 points for more
compression CPU; ZSTD(6) is the level used in the blog post.

The stronger codec is worth the same 10% to the unstructured `Line`. The unstructured table is benchmarked as
decided (defaults, D5); the control is shown next to the storage results in the report.

**Skip indexes (D13).**

- The text index on `Body` makes the first search about 6 times faster (Q5 cold-like 8.6 to 9.3 s without, 1.3 to
  1.6 s with). With the service's default settings it makes repeated searches slower (177 against 52 ms), because
  the index is evaluated while reading and the query condition cache then has nothing to skip.
- No index on `TraceId` beat scanning the column. `bloom_filter`, a text index and a projection were each built and
  measured: cold-like 0.9 to 1.3 s with any of them against 0.7 to 0.95 s without, hot 16 to 56 ms against 14 to
  15 ms. A trace's rows are spread over services in this sort order, and fetching a few scattered granules of several
  columns from object storage costs more round trips than reading the `TraceId` column sequentially.
  **No TraceId index was added.** The unstructured table answers the same lookup through its text index on the line
  in 0.44 to 0.48 s cold-like and 10 ms hot, so this is a query where the structured table is expected to lose.
- `minmax` on `DurationMs` and `HttpStatusCode` were added as requested (a few KiB). None of the ten queries filters
  on those columns, so no query uses them.

**Index evaluation before reading (D12).** `use_skip_indexes_on_data_read = 0` keeps the cold gain of the text
index and lets the condition cache work on repeats: structured Q5 hot 177 to 31 ms, unstructured Q5 hot 1,890 to
253 ms, unstructured Q10 hot 15 to 10 ms. No query got slower beyond noise, and every result was identical under
both settings. The setting is sent with every benchmark query, both representations.

**Unstructured query forms (D14).** A slow baseline would overstate the benefit of structure, so for each query
several ways of getting the field out of the line were timed: a regular expression, splitting on spaces,
`position` + `substring`, and each of those behind a text-index prefilter. Rule: the form with the lowest geometric
mean of cold-like and hot time is used. Every form returned exactly the structured query's result on the full
dataset. Where a text-index prefilter is used (Q5, Q7, Q9, Q10) it is a superset filter on the same line (for
example `hasAllTokens(Line, 'frontend proxy')` before `match(Line, '^\\S+ frontend-proxy ')`), so it cannot change
the result.

#### Decisions added during Phase 3

| # | Decision | Decided by | Basis |
|---|---|---|---|
| D12 | `use_skip_indexes_on_data_read = 0` is sent with **every** benchmark query, both representations | engineer | Better or equal on every query, identical results. One uniform setting instead of per-query tuning |
| D13 | Structured key `(ServiceName, SeverityText, Timestamp)`; codecs and `UrlPath` type as above; text index on Body; minmax on DurationMs and HttpStatusCode; no TraceId index | engineer, under D5/D6 | Tables above |
| D14 | The unstructured queries are tuned too: per query, the fastest correct form among those tried | engineer | A slow baseline would overstate the benefit of structure |
| D15 | All measured queries are pinned to replicas on 26.4.1.2509; five runs on one replica plus one run on a second replica. Both representations of a query use the same primary replica | engineer, refining D2 | Mixed versions (L1). Pinning makes "the replica has already run this query" certain rather than likely, and replica-to-replica differences cancel in each query's ratio |
| D16 | Both tables are merged to exactly one part before measuring; neither is partitioned | engineer | A fixed, comparable physical state for both |
| D17 | Parallel replicas are off for every statement (`enable_parallel_replicas = 0`, `max_parallel_replicas = 1`) | engineer | They returned wrong results on this service (L2) |

Housekeeping note: `raw/config/baseline_32gib_initial.json` (the Phase 1 snapshot of the then single-replica
service) was overwritten when the snapshot script was rewritten for three replicas and cannot be restored. Its
figures are the ones in the Phase 1 table above. Per-replica snapshots `raw/config/<tag>_<size>g.json` are written
by the harness at the start of each session.

## Phase 4 record: storage footprint (2026-12-03)

Since decision D18 this section is a record of table sizes for reference, not a result of the benchmark: both
tables keep the complete message, and storage is not a question the benchmark set out to answer. The structured
table did come out 42% smaller on disk; the control at the end of this section shows where that comes from.

Script: `scripts/compression.py`. Output: `raw/compression/compression.json`. Read from `system.parts`,
`system.parts_columns` and `system.data_skipping_indices` on a measured replica, active parts only, after both
tables were merged to one part each (D16). Row counts were checked first: 68,049,604 in both.

| | Unstructured | Structured | Unstructured / structured |
|---|---|---|---|
| Rows | 68,049,604 | 68,049,604 | |
| Active parts | 1 | 1 | |
| Column data, uncompressed (bytes) | 28,915,081,075 | 23,558,024,525 | |
| Column data, compressed (bytes) | 2,915,541,732 | 2,272,963,282 | 1.28 |
| Compression ratio of the column data | 9.92 | 10.36 | |
| Compressed column bytes per row | 42.84 | 33.40 | 1.28 |
| Text and skip indexes on disk (bytes) | 4,080,046,549 | 1,806,822,044 | 2.26 |
| Total on disk (bytes) | 7,001,486,739 | 4,086,421,453 | 1.71 |
| On-disk bytes per row | 102.89 | 60.05 | 1.71 |

Definitions and notes:

- **Column data** is the sum over the table's own columns of `column_data_compressed_bytes` and
  `column_data_uncompressed_bytes`. The two bookkeeping columns that SharedMergeTree adds to every table
  (`_block_number`, `_block_offset`, 5 MiB compressed in each table) are not counted as column data and are
  included in the on-disk total.
- **Total on disk** is `bytes_on_disk` of the active part: column data, the bookkeeping columns, marks, the primary
  index, and the skip and text indexes. It is reported separately because 58% of the unstructured table and 44% of
  the structured table is the text index.
- **The raw log** (every line, a newline and an 8-byte timestamp per row) is 28,438,733,847 bytes, 418 bytes per
  record. Against that, the column data is 9.75 times smaller unstructured and 12.51 times smaller structured; the
  on-disk totals are 4.06 and 6.96 times smaller.
- **Replicas.** The service has three replicas and one copy of the data. SharedMergeTree keeps table data in
  object storage shared by all replicas; every replica reports the same single part (same name, same bytes) for
  each table. The figures above are that one copy and are not multiplied by three. Each replica additionally
  keeps a local cache of the parts of the data it has read, which is not durable storage and is not billed as
  storage.
- **Where the saving comes from.** Per column, structured: `Body` 1,515.5 MiB (70% of the column data), `TraceId`
  401.5, `Timestamp` 198.4, and the remaining eleven columns 52.3 MiB together. The eleven typed fields that the
  unstructured table carries inside every line cost almost nothing as columns. What bounds the saving is the
  message text and the trace id, which are high-entropy in both representations.
- **Steps** (full copies of the same rows, built by the design experiments; the table's own columns only, without
  the two bookkeeping columns, which is why these are about 5 MiB below the "Data MiB" of the design tables):
  unstructured 2,780 MiB; typed columns still sorted by time 2,684 MiB (3.5% smaller: typing alone does little
  for size); sorted by `(ServiceName, SeverityText, Timestamp)` 2,392 MiB; with codecs and
  `LowCardinality(UrlPath)` 2,168 MiB; the final table 2,168 MiB.
- **Codec control.** The structured `Body` uses ZSTD(6); the unstructured `Line` uses the default ZSTD(1), as
  decided (D5). With ZSTD(6) the `Line` column would be 2,317 MiB instead of 2,582 MiB
  (`raw/experiments/line_codec_lab.json`), and the unstructured column data about 2,516 MiB. Against that control
  the structured table is 14% smaller instead of 22%.
- **The text index is larger than the data it indexes** in both tables (3,891 MiB on a 2,582 MiB `Line` column;
  1,723 MiB on a 1,516 MiB `Body` column). The line index is 2.26 times the body index. Correction of
  2026-12-04: this record first put that down to the eleven additional fields of the line. The control below
  shows that most of it is the sort order: in the same order as the line, the body index is 3,101 MiB, and the
  line index is 1.25 times that.

### Control: the structured table sorted by time (2026-12-04, 10:22 to 10:36 UTC)

Question from the requester on 2026-12-04: the structured table is smaller than the unstructured one although
it keeps the whole message. Is that so, and is it a result of the ordering?

It is so (3.81 against 6.52 GiB on disk, 42% smaller). The records up to then could not say how much of it the
ordering explains, because no table combined the structured design with the unstructured table's order. One
was built.

What was done (`scripts/order_size_lab.py`; build record `raw/experiments/order_size_lab_build.json`; sizes
`raw/experiments/order_size_lab.json`):

- The stopped service was started: requested 10:22:12 UTC, ready at 10:23:19 with three replicas at 32 GiB.
  The row counts of both benchmark tables were checked from part metadata: 68,049,604 each.
- `bench_exp.o_structured_by_time` was created with the statement of `sql/03_structured.sql` and one change:
  `ORDER BY Timestamp`, the order of the unstructured table. Columns, types, codecs and the three indexes are
  those of `bench.logs_structured`.
- It was loaded from `bench.logs_base` with the statement and insert settings of the structured table
  (`parallel_distributed_insert_select = 0`, `max_insert_threads = 8`; 60 s) and merged to one part. The final
  merge took 299 s on replica yogc21c, server 26.4.1.2509, the server version that also wrote the final part of
  `bench.logs_structured`.
- Checks: 68,049,604 rows, one part, and both content hashes equal to those of the snapshot
  (2253142784097013366 and 5274597358233123081).
- The sizes of the three tables were read in the same session with `scripts/compression.py`. The two benchmark
  tables reported exactly the bytes recorded on 2026-12-03.
- The service was stopped again: requested 10:33:34, `stopped` at 10:36:01 UTC. No query measurement was run.

Result (MiB, active parts, one part each):

| Table | Sorted by | Column data | Text and skip indexes | Total on disk | vs unstructured |
|---|---|---|---|---|---|
| Unstructured, as benchmarked | `Timestamp` | 2,780.5 | 3,891.0 | 6,677.1 | |
| Structured, sorted by time (control) | `Timestamp` | 2,421.3 | 3,101.4 | 5,528.8 | -17.2% |
| Structured, as benchmarked | `ServiceName, SeverityText, Timestamp` | 2,167.7 | 1,723.1 | 3,897.1 | -41.6% |

The 2,780.0 MiB between the first and the last row divide as follows:

| Cause | MiB | Share of the difference |
|---|---|---|
| Sort order (control to benchmarked) | 1,631.7 | 58.7% |
| of which the text index | 1,378.3 | 49.6% |
| of which column data | 253.6 | 9.1% |
| Text index over the message instead of the whole line (unstructured to control, indexes) | 789.7 | 28.4% |
| Typed columns and their codecs (unstructured to control, column data) | 359.2 | 12.9% |

(The three main rows add up to 2,780.5 MiB; marks and primary index account for the remaining -0.5 MiB.)

Per column, control to benchmarked: `Body` 1,793.7 to 1,515.5 MiB (-15.5%); the text index on `Body` 3,101.3 to
1,723.1 MiB (-44.4%); `Timestamp` 210.9 to 198.4 MiB; the eleven small columns together 157.0 to 52.3 MiB;
`TraceId` 259.6 to 401.5 MiB (+54.6%).

What this says:

- **The requester's presumption is right.** The sort order is the largest single cause, and inside it the text
  index: half of the whole difference is the text index on the message shrinking by 44% when the rows are
  sorted by service and severity.
- **The message column itself is smaller too.** The same message text takes 2,030.9 MiB sorted by time with the
  default codec (`bench.logs_base`), 1,691.7 MiB sorted by service and severity with the default codec
  (`bench_exp.k_svc_sev_ts`), and 1,515.5 MiB in the benchmarked table with ZSTD(6): 25% smaller in total, of
  which the order gives 17% and the codec a further 10%.
- **Not every column gains.** The trace id is 55% larger in the benchmarked order.
- **The order depends on the structure.** A table can be sorted by service and severity only when those are
  columns, or when the sort key computes them from the line, which is structuring the line.

What this does not say:

- **The reasons were not measured directly.** The likely ones: a text index stores, for each token, the rows
  that contain it, and a run of adjacent rows takes less space than scattered ones; records of one service and
  severity carry similar messages, which compress better next to each other; the records of one trace are
  close together in time order and spread over several services otherwise.
- **The split follows one path:** structure first, then order. An unstructured table sorted by a key computed
  from the line was not built, so how much the line index would shrink in that order is not known, and the
  shares above are not the only way to divide the difference.
- **Codecs differ by decision** (D5): with ZSTD(6) on the line, the unstructured table would be 265 MiB smaller
  and the structured table 39.2% smaller than it instead of 41.6%.
- **One dataset.** How much the order saves depends on how alike the messages of one service are.

The sizes of the two benchmark tables also reproduce outside Cloud: the reproduction test on a single local
server gave 3.80 and 6.52 GiB, with both text indexes within 0.001% of the sizes above.

## Decomposition: which part of the structured design buys what (2026-12-03)

The brief asks to tell the benefit of typed columns apart from the benefit of sorting, pruning and indexes. The
design experiments had left full copies of the same rows at each design step, so every query was run on each of
them: `scripts/index_lab.py` with `--settings indexes_before_read --repeat 1`, output
`raw/decomposition/runs.jsonl`. One replica (zq4czmt), service otherwise idle, caches dropped before each case,
four runs per case: "cold-like" is the first run after the cache drop, "hot" the fastest later run. All 50 cases
returned the same result per query (compared by hash).

Server-side milliseconds, hot:

| Step | Q1 | Q2 | Q3 | Q4 | Q5 | Q6 | Q7 | Q8 | Q9 | Q10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Unstructured (final table) | 3005 | 1382 | 1469 | 297 | 248 | 29 | 1585 | 97 | 3512 | 10 |
| Typed columns, sorted by time, default codecs, no index (`k_ts`) | 442 | 209 | 124 | 46 | 570 | 26 | 153 | 20 | 609 | 7 |
| + sort key (`k_svc_sev_ts`) | 440 | 223 | 131 | 21 | 49 | 6 | 67 | 17 | 233 | 14 |
| + codecs and types (`f_codecs`) | 450 | 241 | 147 | 22 | 51 | 6 | 69 | 16 | 137 | 15 |
| + indexes (final structured table) | 448 | 244 | 144 | 23 | 32 | 6 | 70 | 19 | 133 | 15 |

Cold-like:

| Step | Q1 | Q2 | Q3 | Q4 | Q5 | Q6 | Q7 | Q8 | Q9 | Q10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Unstructured (final table) | 4733 | 2002 | 2121 | 699 | 7330 | 3446 | 4389 | 1063 | 8850 | 602 |
| Typed columns, sorted by time (`k_ts`) | 810 | 460 | 444 | 286 | 11706 | 884 | 411 | 281 | 1406 | 919 |
| + sort key (`k_svc_sev_ts`) | 928 | 442 | 430 | 446 | 9873 | 744 | 381 | 298 | 502 | 889 |
| + codecs and types (`f_codecs`) | 670 | 558 | 429 | 389 | 9529 | 495 | 319 | 356 | 312 | 863 |
| + indexes (final structured table) | 621 | 484 | 389 | 350 | 1507 | 473 | 320 | 333 | 382 | 747 |

What it shows:

- **Typed columns are most of the gain for aggregations.** Q1, Q2, Q3, Q7 and Q9 are 6 to 12 times faster hot on
  typed columns before any sorting or index is added: the query reads two or three small columns instead of
  parsing every line.
- **The sort key** helps where the filter is on a service or severity (Q4, Q5, Q6, Q7, Q9: 2 to 12 times on top of
  typing) and costs the trace lookup (Q10: 7 to 14 ms), because one trace's rows are no longer adjacent.
- **Codecs and types** change size more than speed. The exception is Q9, where `LowCardinality(UrlPath)` takes the
  group-by from 233 to 137 ms. The scans of 24 hours of timestamps (Q2, Q3) are 8 to 12% slower with Delta.
- **Indexes** matter for one query: the text index takes the first execution of the message search (Q5) from
  about 9.5 s to 1.5 s, and its repeat from 51 to 32 ms. The minmax indexes are used by no query.
- **Unstructured wins or ties where typing cannot help**: for the message search without a text index
  (Q5 on the first three typed steps, cold-like, is slower than the unstructured table, which has its own text
  index), and for the trace lookup (Q10), which the unstructured table answers through its text index on the line.
- These are single measurements taken with a slightly different method than the benchmark (result fetched as
  JSON, cache drop instead of restart), so they are used for the direction and rough size of each step, not as
  benchmark results. Cold-like numbers vary by tens of percent between repetitions (for example unstructured Q6
  was 832 ms in the query-forms experiment and 3,446 ms here).

## Phase 5 record: baseline benchmark (2026-12-03)

The baseline was measured twice, in two complete sessions of 20 groups (ten queries, two tables) and 120
executions each:

| Session | When (UTC) | "Cold" protocol | Command | Raw output |
|---|---|---|---|---|
| First | 16:01 to 17:51 | stop and start before every group | `scripts/bench.py run --size 32 --tag baseline` | `raw/results/restart_only/` |
| Final | 18:15 to 19:57 | stop and start, then every cache of the measuring replicas emptied (next section) | `scripts/bench.py run --size 32 --tag baseline --clear-caches` | `raw/results/` |

The final session is the one the report and the sweep use. The first is kept unchanged as a second sample; the
two are compared query by query in the next section. In both sessions every execution completed, every run was
served by the replica it was pinned to, none used parallel replicas, and the six results of each group were
identical to each other and to the other table's.

Files in each folder: `runs.jsonl` (one record per execution with its `system.query_log` row), `groups.jsonl`
(one record per query and table with the restart timings and the cache state of the measuring replica before
run 1 and after run 5), `sessions.jsonl`, `events.jsonl` (replica replacements), `outputs/` (the result rows of
run 1 of every group), `logs/` (the harness log). Per-replica configuration at the start of a session:
`raw/config/baseline_32g.json`.

### Protocol as executed (first session; the final session adds the cache clear between steps 3 and 4)

For each of the ten queries, in the order Q1 to Q10, and for each representation (odd-numbered queries structured
first, even-numbered unstructured first):

1. Stop the service through the API and wait for `stopped`. Start it and wait for `running`. Then wait until
   exactly three replicas answer, each reports a 32 GiB memory limit, no replica has a merge or mutation running,
   and the same replica set has been seen on four consecutive probes five seconds apart.
2. Row counts of both tables from `system.parts` on the replica about to be measured (no table file is opened):
   68,049,604 each, or the run stops.
3. Cache state of that replica (`system.filesystem_cache`, `system.metrics`): recorded, not altered.
4. Five executions on that replica over one kept-alive connection, each with its own `query_id`
   (`bench-<tag>-<size>g-<query>-<representation>-<timestamp>-r<n>`), result fetched as `JSONCompact` and hashed.
5. One execution on a second replica (its first since the restart).
6. `SYSTEM FLUSH LOGS` on all replicas, then the `query_log` row of each execution is stored with the run.

Settings sent with each query (`scripts/bench_settings.py`): `use_query_cache = 0`, `enable_parallel_replicas = 0`,
`max_parallel_replicas = 1`, `use_skip_indexes_on_data_read = 0`, `max_execution_time = 1800`. Everything else is
the service default; in particular `use_query_condition_cache = 1` and `max_threads` = number of vCPU.

A run is marked invalid, and left out of every aggregate, if its `query_log` row shows that a different replica
served it or that parallel replicas were used. The result hash of all six runs of a group must be equal, and equal
to the other representation's.

Definitions: **cold** = run 1; **hot** = the fastest of runs 2 to 5; **second** = run 6. Time =
`query_duration_ms` of the server.

### What a restart does on this service (measured by the harness, every group)

The cache state recorded before run 1 of each group shows what "after a restart" means here: the replica's
uptime, the size of its local disk cache, mark cache, primary-index cache, query condition cache and text-index
caches. These are in `groups.jsonl` and shown per query in the report.

### Control-plane events during the two sessions

- **First restart, 15:39 UTC: the control plane replaced replicas.** The stop took 160 s as usual, but the start
  took 690 s instead of about one minute. During it the service ran four and then five pods: a new pod on
  26.4.1.2509 (`9lirg3f`) and a new pod on 26.6.1.2292 (`8xqnnzy`) appeared next to the three existing ones; then
  `1yshddl` (26.6.1) was removed, the API reported `running` with four replicas, and two minutes later `vb0c1tk`
  (26.4.1) was removed. Final set: `8xqnnzy` (26.6.1.2292), `9lirg3f` and `zq4czmt` (26.4.1.2509). The service's
  configuration did not change (three replicas, 32 GiB each) and the version mix is the same as before (two
  replicas on 26.4.1, one on 26.6.1). Nothing in the benchmark requested this; the API does not expose a reason.
- The harness at that point required the two measured replicas to keep their names, so it stopped before
  measuring anything (`raw/results/logs/baseline_32g_attempt1_aborted.log`; its session entry is the first line
  of `sessions.jsonl`). No query had run. The harness was changed: after each restart it measures on two replicas
  that report the declared version (26.4.x), whatever their names, and records a replica change in
  `raw/results/events.jsonl`. The reasoning at the time was that every replica starts a group with empty local
  caches, whichever pod it is; that assumption was tested afterwards and replaced by an explicit cache clear
  (see "Emptying the caches" below). The session was then started again from Q1.
- Consequence for readiness: "API state `running`" was true while four replicas were up. The harness's own
  condition (exactly three replicas, stable for 20 s) is what delayed the first measurement until the replacement
  was over.
- **It kept happening.** Replacements of a measured replica recorded in `events.jsonl`, each during the start
  before the group named:

  | Session | Logged (UTC) | Before the group | Measured replicas before and after | Extra wait |
  |---|---|---|---|---|
  | First | 16:35 | Q3 unstructured | `9lirg3f`, `zq4czmt` to `ochs2jx`, `zq4czmt` | start took 682 s instead of about 56 s |
  | First | 17:04 | Q6 unstructured | `ochs2jx`, `zq4czmt` to `ey7u8q4`, `zq4czmt` | 468 s from API `running` to ready instead of 18 s |
  | First | 17:51 | Q10 structured | `ey7u8q4`, `zq4czmt` to `iaq5jp0`, `zq4czmt` | 474 s |
  | Final | 18:26 | Q1 unstructured | `b41xhbg`, `zq4czmt` to `zdyet3t`, `zq4czmt` | 462 s |
  | Final | 19:10 | Q5 unstructured | `zdyet3t`, `zq4czmt` to `wqrxh4a`, `zq4czmt` | 456 s |

  Another replacement happened during the restart for the cache investigation between the sessions (`iaq5jp0` to
  `b41xhbg`, 17:53 to 18:03). `zq4czmt` kept its name through all of them. The version mix never changed: two
  replicas on 26.4.1.2509, one on 26.6.1.2292.
- Effect on those five groups: the measuring replica had been up for about 490 s before run 1 instead of 40 to
  60 s, because readiness waits for the replacement to finish. Nothing was run on it in that time. In the final
  session its caches were emptied after that wait, as in every group.
- Restart cost without a replacement, both sessions: stop 143 to 210 s (median 155), start 40 to 84 s, ready
  18 s later.

### Results (final session)

<!-- results-tables:begin (generated by scripts/results_tables.py) -->

#### Baseline, 32 GiB per replica: server-side query time in milliseconds

Multiplier = unstructured / structured. Cold = run 1 after the restart; hot = fastest of runs 2 to 5 on the same replica; second = run 6, the first run on a second replica.

| Query | Cold unstr. | Cold struct. | Cold mult. | Hot unstr. | Hot struct. | Hot mult. | Second unstr. | Second struct. | Second mult. | Same result |
|---|---|---|---|---|---|---|---|---|---|---|
| Q1 Log volume by service | 4,713 | 869 | 5.42 | 2,741 | 401 | 6.84 | 4,965 | 721 | 6.89 | yes |
| Q2 Severity mix over time | 2,409 | 693 | 3.48 | 1,356 | 239 | 5.67 | 2,382 | 681 | 3.50 | yes |
| Q3 Error rate by service | 2,249 | 589 | 3.82 | 1,327 | 126 | 10.5 | 2,339 | 502 | 4.66 | yes |
| Q4 Noisiest pods during the incident | 920 | 549 | 1.68 | 300 | 22 | 13.6 | 918 | 519 | 1.77 | yes |
| Q5 Full-text search: "cache full" | 9,421 | 1,869 | 5.04 | 229 | 26 | 8.81 | 7,307 | 1,402 | 5.21 | yes |
| Q6 Latest errors from one pod | 1,257 | 671 | 1.87 | 28 | 7 | 4.00 | 1,006 | 578 | 1.74 | yes |
| Q7 Proxy status classes over time | 5,341 | 448 | 11.9 | 1,500 | 61 | 24.6 | 4,638 | 504 | 9.20 | yes |
| Q8 Latency percentiles for load-test traffic | 1,347 | 534 | 2.52 | 94 | 17 | 5.53 | 1,019 | 412 | 2.47 | yes |
| Q9 Worst endpoints | 9,569 | 485 | 19.7 | 3,327 | 115 | 28.9 | 8,810 | 413 | 21.3 | yes |
| Q10 All logs of one trace | 872 | 895 | 0.97 | 10 | 15 | 0.67 | 558 | 874 | 0.64 | yes |
| **Geometric mean of the multipliers** | | | **3.82** (n=10) | | | **7.43** (n=10) | | | **3.76** (n=10) | |
| Sum of the times (ms) | 38,098 | 7,602 | 5.01 | 10,912 | 1,029 | 10.6 | 33,942 | 6,606 | 5.14 | |

#### Baseline: what each query read and used (hot run)

| Query | Rows read unstr. | Rows read struct. | Compressed MiB read unstr. | struct. | Uncompressed GiB read unstr. | struct. | Granules unstr. | struct. | Peak memory MiB unstr. | struct. | CPU ms unstr. | struct. |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Q1 | 66,641,920 | 66,878,148 | 2,723 | 195 | 26.12 | 0.56 | 8,135 | 8,164 | 385 | 179 | 21,446 | 3,049 |
| Q2 | 33,300,480 | 33,602,244 | 1,356 | 98 | 13.02 | 0.28 | 4,065 | 4,102 | 249 | 116 | 10,645 | 1,695 |
| Q3 | 33,300,480 | 33,602,244 | 1,356 | 98 | 13.02 | 0.31 | 4,065 | 4,102 | 286 | 91 | 10,390 | 895 |
| Q4 | 6,569,984 | 417,792 | 255 | 1 | 2.49 | 0.00 | 802 | 51 | 375 | 67 | 2,258 | 72 |
| Q5 | 5,087,232 | 212,992 | 195 | 2 | 1.91 | 0.03 | 621 | 26 | 292 | 47 | 1,653 | 52 |
| Q6 | 327,680 | 8,192 | 13 | 0 | 0.12 | 0.00 | 40 | 1 | 59 | 8 | 111 | 7 |
| Q7 | 33,300,480 | 6,987,776 | 1,358 | 20 | 13.06 | 0.07 | 4,065 | 853 | 310 | 120 | 11,679 | 430 |
| Q8 | 1,294,336 | 303,104 | 50 | 1 | 0.48 | 0.00 | 158 | 37 | 141 | 35 | 685 | 43 |
| Q9 | 66,641,920 | 13,869,056 | 2,723 | 87 | 26.18 | 0.32 | 8,135 | 1,693 | 354 | 216 | 25,958 | 857 |
| Q10 | 16,384 | 65,536 | 1 | 1 | 0.01 | 0.00 | 2 | 8 | 13 | 17 | 11 | 18 |

#### Baseline: the cold run (run 1 after the restart)

| Query | Read from object storage MiB unstr. | struct. | Compressed MiB read unstr. | struct. | Peak memory MiB unstr. | struct. | CPU ms unstr. | struct. |
|---|---|---|---|---|---|---|---|---|
| Q1 | 2,718 | 199 | 2,723 | 196 | 393 | 166 | 26,516 | 3,662 |
| Q2 | 1,362 | 155 | 1,356 | 99 | 246 | 87 | 12,669 | 2,070 |
| Q3 | 1,362 | 184 | 1,356 | 99 | 286 | 76 | 12,842 | 1,379 |
| Q4 | 260 | 55 | 256 | 2 | 362 | 60 | 3,015 | 233 |
| Q5 | 1,311 | 307 | 2,546 | 138 | 284 | 226 | 18,806 | 1,826 |
| Q6 | 34 | 18 | 14 | 1 | 55 | 8 | 198 | 87 |
| Q7 | 772 | 43 | 1,361 | 21 | 268 | 77 | 13,518 | 566 |
| Q8 | 77 | 34 | 53 | 2 | 139 | 35 | 916 | 158 |
| Q9 | 1,372 | 90 | 2,725 | 88 | 315 | 209 | 29,117 | 1,183 |
| Q10 | 16 | 600 | 4 | 201 | 16 | 220 | 73 | 2,518 |

#### Resource sweep: structured at each size against unstructured at 32 GiB

Ratio = structured time at the size / unstructured time at 32 GiB. Criterion: geometric mean of the ten ratios <= 1.10.

| Structured service, per replica | Cold geo-mean ratio | Cold verdict | Hot geo-mean ratio | Hot verdict | Slowdown vs structured at 32 GiB, cold | hot | Queries with ratio > 1 |
|---|---|---|---|---|---|---|---|
| 32 GiB, 8 vCPU | 0.262 | meets | 0.135 | meets | 1.00 | 1.00 | Q10 cold, Q10 hot |
| 24 GiB, 6 vCPU | 0.269 | meets | 0.153 | meets | 1.03 | 1.14 | Q10 cold, Q10 hot |
| 16 GiB, 4 vCPU | 0.318 | meets | 0.187 | meets | 1.21 | 1.39 | Q10 cold, Q10 hot |
| 12 GiB, 3 vCPU | 0.350 | meets | 0.211 | meets | 1.34 | 1.57 | Q10 cold, Q10 hot |
| 8 GiB, 2 vCPU | 0.438 | meets | 0.275 | meets | 1.67 | 2.04 | Q10 cold, Q10 hot |

Per query, cold: structured milliseconds at each size (ratio to unstructured at 32 GiB)

| Query | Unstructured at 32 GiB | Structured at 32 GiB | Structured at 24 GiB | Structured at 16 GiB | Structured at 12 GiB | Structured at 8 GiB |
|---|---|---|---|---|---|---|
| Q1 | 4,713 | 869 (0.18) | 869 (0.18) | 1,144 (0.24) | 1,852 (0.39) | 2,980 (0.63) |
| Q2 | 2,409 | 693 (0.29) | 684 (0.28) | 886 (0.37) | 1,058 (0.44) | 1,465 (0.61) |
| Q3 | 2,249 | 589 (0.26) | 514 (0.23) | 779 (0.35) | 818 (0.36) | 1,108 (0.49) |
| Q4 | 920 | 549 (0.60) | 616 (0.67) | 646 (0.70) | 486 (0.53) | 571 (0.62) |
| Q5 | 9,421 | 1,869 (0.20) | 1,729 (0.18) | 2,649 (0.28) | 2,284 (0.24) | 3,030 (0.32) |
| Q6 | 1,257 | 671 (0.53) | 677 (0.54) | 686 (0.55) | 707 (0.56) | 598 (0.48) |
| Q7 | 5,341 | 448 (0.08) | 384 (0.07) | 506 (0.09) | 484 (0.09) | 683 (0.13) |
| Q8 | 1,347 | 534 (0.40) | 470 (0.35) | 436 (0.32) | 467 (0.35) | 458 (0.34) |
| Q9 | 9,569 | 485 (0.05) | 541 (0.06) | 626 (0.07) | 744 (0.08) | 996 (0.10) |
| Q10 | 872 | 895 (1.03) | 1,533 (1.76) | 1,367 (1.57) | 2,202 (2.53) | 2,778 (3.19) |

Per query, hot: structured milliseconds at each size (ratio to unstructured at 32 GiB)

| Query | Unstructured at 32 GiB | Structured at 32 GiB | Structured at 24 GiB | Structured at 16 GiB | Structured at 12 GiB | Structured at 8 GiB |
|---|---|---|---|---|---|---|
| Q1 | 2,741 | 401 (0.15) | 526 (0.19) | 757 (0.28) | 1,059 (0.39) | 1,484 (0.54) |
| Q2 | 1,356 | 239 (0.18) | 292 (0.22) | 426 (0.31) | 568 (0.42) | 854 (0.63) |
| Q3 | 1,327 | 126 (0.09) | 163 (0.12) | 235 (0.18) | 318 (0.24) | 439 (0.33) |
| Q4 | 300 | 22 (0.07) | 25 (0.08) | 27 (0.09) | 23 (0.08) | 27 (0.09) |
| Q5 | 229 | 26 (0.11) | 28 (0.12) | 25 (0.11) | 22 (0.10) | 34 (0.15) |
| Q6 | 28 | 7 (0.25) | 6 (0.21) | 7 (0.25) | 7 (0.25) | 7 (0.25) |
| Q7 | 1,500 | 61 (0.04) | 75 (0.05) | 104 (0.07) | 146 (0.10) | 204 (0.14) |
| Q8 | 94 | 17 (0.18) | 17 (0.18) | 19 (0.20) | 18 (0.19) | 21 (0.22) |
| Q9 | 3,327 | 115 (0.03) | 147 (0.04) | 216 (0.06) | 294 (0.09) | 446 (0.13) |
| Q10 | 10 | 15 (1.50) | 16 (1.60) | 15 (1.50) | 15 (1.50) | 16 (1.60) |

<!-- results-tables:end -->

## Emptying the caches: what a restarted replica holds, and the final "cold" protocol (2026-12-03)

Question raised during the first baseline session: replicas (and the nodes under them) may be reused across a
stop and start, so does a restart really leave nothing behind, and is there a way to empty the caches
explicitly? Both were investigated right after that session, on the benchmark service.

### What the documentation offers

The SYSTEM statement reference (https://clickhouse.com/docs/sql-reference/statements/system) lists one statement
per cache, spelled `SYSTEM CLEAR ...` in the current text with `DROP` as the older alias. The ClickHouse Cloud
knowledge base (https://clickhouse.com/docs/resources/support-center/knowledge-base/cloud-services/execute-system-queries-in-cloud)
shows `SYSTEM DROP FILESYSTEM CACHE ON CLUSTER default` as its example of a statement to run on all replicas.
The caches overview (https://clickhouse.com/docs/concepts/features/performance/caches/caches) names the caches
and notes that the operating system's page cache is used indirectly; no statement clears that one.

### What a replica holds after a restart

`scripts/restart_cache_probe.py`, run at 18:03 UTC straight after a stop and start with nothing else executed
(`raw/results/restart_cache_probe.json`, `raw/results/restart_cache_probe_tables.json`). Two replicas on the
measured version: `b41xhbg`, a pod created during that very restart, and `zq4czmt`, the one pod that kept its
name all day and had run Q10 on both tables fifteen minutes earlier.

| | `b41xhbg` (new pod) | `zq4czmt` (reused pod) |
|---|---|---|
| Local disk cache in front of object storage | 97 MiB in 1,103 segments | 297 MiB in 1,280 segments |
| of which the server's own log tables (`system.metric_log`, `query_log`, `trace_log`, ...) | about two thirds | about nine tenths |
| of which `statistics.packed` of each table's part (column statistics, read when a part is loaded) | 0.74 MiB for `bench.logs_structured`, 0.37 MiB for `bench.logs_unstructured`, about 20 MiB for the 20 experiment tables | the same |
| of which three small development tables (`bench_dev`), whole parts | 12 MiB | 12 MiB |
| Column data, marks, primary index or index files of the two benchmark tables | none (22 KiB of mark data of `logs_unstructured`) | none |
| Query condition cache | 316 entries, 20 KiB | 506 entries, 36 KiB |
| Mark cache, index mark cache | 0.2 MiB, 12 KiB | 1.0 MiB, 45 KiB |
| Primary index in memory, uncompressed cache, text index caches | 0 | 0 |

- **A stop and start does empty the local copy of table data, also on a reused pod.** `zq4czmt` held none of the
  column data it had read before the restart. What is in the disk cache a few minutes after a start is what the
  server itself writes and reads: its log tables (written through the cache) and one small statistics file per
  part.
- The condition-cache entries belong to the service's own statements: the query log of the first minutes after
  the start shows only the users `observability-internal`, `operator-internal` and `prometheus-certauth-internal`
  scraping system tables. In the first baseline session run 1 of every group had `QueryConditionCacheHits = 0`.
- **A correction to the harness.** `system.filesystem_cache` lists every cached segment once per disk definition
  that uses the cache, and three disk definitions share one cache directory on this service. The harness summed
  the table as it is, so the disk-cache sizes it recorded in the first session are three times the real ones
  (0.3 to 1.0 GiB recorded, 0.1 to 0.35 GiB real). Segments are now counted by their file path. The per-table
  figures above come from joining the cache keys (a hash of the object path) with `system.remote_data_paths`; each
  object appears there under two disk names, so the bytes in `restart_cache_probe_tables.json` are twice the real
  ones and are halved here. The probe script was corrected for both.
- **A counter that cannot be used to prove coldness.** For some queries the cold run's own reads from object
  storage (`CachedReadBufferReadFromSourceBytes`) are only about half of the compressed bytes the query needs
  (Q9 unstructured: 1,398 MiB of 2,725 MiB), although nothing of it was local before. The rest is fetched by the
  cache's background download threads (`FilesystemCacheBackgroundDownloadQueuePush` is in the hundreds for these
  runs, single digits for a sequential scan like Q1) and is then read from the cache by the query. So "bytes
  read from object storage by the query" understates what a cold run costs, and the state of the cache before
  run 1 is the thing to check.

### Statements that empty the caches, tested on the service

`scripts/cache_clear_lab.py` (`raw/results/cache_clear_lab.json`), each statement sent to one replica at a time:

| Statement | Accepted | Empties |
|---|---|---|
| `SYSTEM DROP FILESYSTEM CACHE` | yes | the local disk cache in front of object storage |
| `SYSTEM DROP MARK CACHE`, `SYSTEM DROP INDEX MARK CACHE` | yes | marks of columns and of skip/text indexes |
| `SYSTEM DROP PRIMARY INDEX CACHE`, `SYSTEM UNLOAD PRIMARY KEY` | yes | primary keys held in memory |
| `SYSTEM DROP UNCOMPRESSED CACHE`, `SYSTEM DROP INDEX UNCOMPRESSED CACHE` | yes | decompressed blocks (not enabled on this service) |
| `SYSTEM DROP TEXT INDEX CACHES` | yes | text index header, tokens and postings caches |
| `SYSTEM DROP QUERY CONDITION CACHE` | yes | the query condition cache |
| `SYSTEM DROP QUERY CACHE` | yes | the result cache (never used here) |
| `SYSTEM DROP PAGE CACHE`, `SYSTEM DROP MMAP CACHE`, `SYSTEM DROP COMPILED EXPRESSION CACHE` | yes | ClickHouse's userspace page cache, mapped files, compiled expressions |

Effect, measured two seconds after the last statement: disk cache 98 MiB to 0.75 MiB on `b41xhbg` and 304 MiB to
0.46 MiB on `zq4czmt` (what the log tables wrote in those seconds); mark caches to 0; condition cache 322 to 14
entries and 577 to 0 (the service's scrapes add entries again at once).

Not used: `SYSTEM DROP DISTRIBUTED CACHE` (a cache service outside the replicas; reads on this service go through
the local disk cache, `distributed_cache_file_cache_name` is empty) and the DNS, schema and connection caches,
which are not on a query's read path. Not possible on a managed service: dropping the operating system's page
cache. It can only hold pages of the disk cache's files, and those files are deleted by the first statement.

### Final protocol

`scripts/bench.py run --clear-caches`, used for the baseline and for every sweep point:

1. Stop and start, wait until ready, check the row counts (as before).
2. Record the cache state of the measuring replica as the restart left it (`cache_state_after_restart`).
3. Run all thirteen statements on the replica that will run the query five times and on the replica that will
   run it once (`caches_cleared` lists each statement and whether it was accepted).
4. Wait three seconds, record the cache state again (`cache_state_before_run1`), then run.

Cold therefore means: the first run on a restarted replica whose caches were emptied explicitly, with the state of
the caches recorded before the run and the run's own counters showing that it fetched its files from object
storage (GET requests, mark files and the primary index all loaded by the run). The disk cache is not literally
empty at that moment; what it holds is discussed under the comparison below.

The first baseline session, run with restarts only, is kept unchanged in `raw/results/restart_only/` as a second
complete sample. `scripts/compare_protocols.py` compares the two sessions query by query.

<!-- protocol-comparison:begin -->

Server-side milliseconds. Ratio = (restart + caches emptied) / (restart only).

| Query | Table | Cold, restart only | Cold, restart + caches emptied | Ratio | Hot, restart only | Hot, emptied | Ratio | Second replica, restart only | Second replica, emptied | Ratio | Disk cache before run 1, restart only | emptied | Measuring replica, restart only | emptied | GET requests to object storage in run 1, restart only | emptied | Mark files loaded in run 1, restart only | emptied |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Q1 | structured | 674 | 869 | 1.29 | 405 | 401 | 0.99 | 791 | 721 | 0.91 | 115.8 MiB | 3.9 MiB | `9lirg3f` | `b41xhbg` | 51 | 50 | 3 | 3 |
| Q1 | unstructured | 4,779 | 4,713 | 0.99 | 2,746 | 2,741 | 1.00 | 4,760 | 4,965 | 1.04 | 125.8 MiB | 3.2 MiB | `9lirg3f` | `zdyet3t` | 165 | 169 | 3 | 3 |
| Q2 | structured | 535 | 693 | 1.30 | 237 | 239 | 1.01 | 787 | 681 | 0.87 | 197.5 MiB | 108.5 MiB | `zq4czmt` | `zq4czmt` | 34 | 34 | 3 | 3 |
| Q2 | unstructured | 2,264 | 2,409 | 1.06 | 1,372 | 1,356 | 0.99 | 2,077 | 2,382 | 1.15 | 215.7 MiB | 52.9 MiB | `zq4czmt` | `zq4czmt` | 86 | 90 | 3 | 3 |
| Q3 | structured | 409 | 589 | 1.44 | 127 | 126 | 0.99 | 634 | 502 | 0.79 | 116.4 MiB | 3.4 MiB | `9lirg3f` | `zdyet3t` | 38 | 39 | 5 | 5 |
| Q3 | unstructured | 2,276 | 2,249 | 0.99 | 1,334 | 1,327 | 0.99 | 2,114 | 2,339 | 1.11 | 150.4 MiB | 8.1 MiB | `ochs2jx` | `zdyet3t` | 86 | 88 | 3 | 3 |
| Q4 | structured | 438 | 549 | 1.25 | 21 | 22 | 1.05 | 310 | 519 | 1.67 | 254.4 MiB | 47.7 MiB | `zq4czmt` | `zq4czmt` | 29 | 30 | 11 | 11 |
| Q4 | unstructured | 1,010 | 920 | 0.91 | 304 | 300 | 0.99 | 728 | 918 | 1.26 | 345.5 MiB | 93.4 MiB | `zq4czmt` | `zq4czmt` | 61 | 61 | 6 | 6 |
| Q5 | structured | 1,469 | 1,869 | 1.27 | 26 | 26 | 1.00 | 1,310 | 1,402 | 1.07 | 107.1 MiB | 14.9 MiB | `ochs2jx` | `zdyet3t` | 81 | 85 | 10 | 10 |
| Q5 | unstructured | 8,397 | 9,421 | 1.12 | 230 | 229 | 1.00 | 6,843 | 7,307 | 1.07 | 105.9 MiB | 6.5 MiB | `ochs2jx` | `wqrxh4a` | 635 | 634 | 6 | 6 |
| Q6 | structured | 644 | 671 | 1.04 | 7 | 7 | 1.00 | 597 | 578 | 0.97 | 336.7 MiB | 132.1 MiB | `zq4czmt` | `zq4czmt` | 22 | 24 | 11 | 11 |
| Q6 | unstructured | 1,232 | 1,257 | 1.02 | 30 | 28 | 0.93 | 945 | 1,006 | 1.06 | 326.5 MiB | 115.6 MiB | `zq4czmt` | `zq4czmt` | 16 | 18 | 6 | 6 |
| Q7 | structured | 409 | 448 | 1.10 | 60 | 61 | 1.02 | 427 | 504 | 1.18 | 112.5 MiB | 8.5 MiB | `ey7u8q4` | `wqrxh4a` | 12 | 14 | 4 | 4 |
| Q7 | unstructured | 5,482 | 5,341 | 0.97 | 1,490 | 1,500 | 1.01 | 4,617 | 4,638 | 1.00 | 99.6 MiB | 9.8 MiB | `ey7u8q4` | `wqrxh4a` | 317 | 335 | 6 | 6 |
| Q8 | structured | 606 | 534 | 0.88 | 17 | 17 | 1.00 | 298 | 412 | 1.38 | 238.6 MiB | 109.9 MiB | `zq4czmt` | `zq4czmt` | 21 | 22 | 8 | 8 |
| Q8 | unstructured | 1,279 | 1,347 | 1.05 | 96 | 94 | 0.98 | 906 | 1,019 | 1.12 | 227.6 MiB | 127.5 MiB | `zq4czmt` | `zq4czmt` | 23 | 26 | 6 | 6 |
| Q9 | structured | 517 | 485 | 0.94 | 116 | 115 | 0.99 | 369 | 413 | 1.12 | 113.2 MiB | 9.5 MiB | `ey7u8q4` | `wqrxh4a` | 33 | 36 | 8 | 8 |
| Q9 | unstructured | 10,247 | 9,569 | 0.93 | 3,311 | 3,327 | 1.00 | 11,641 | 8,810 | 0.76 | 119.9 MiB | 13.5 MiB | `ey7u8q4` | `wqrxh4a` | 662 | 673 | 6 | 6 |
| Q10 | structured | 1,102 | 895 | 0.81 | 15 | 15 | 1.00 | 819 | 874 | 1.07 | 343.5 MiB | 106.8 MiB | `zq4czmt` | `zq4czmt` | 105 | 106 | 9 | 9 |
| Q10 | unstructured | 900 | 872 | 0.97 | 11 | 10 | 0.91 | 784 | 558 | 0.71 | 246.7 MiB | 125.6 MiB | `zq4czmt` | `zq4czmt` | 12 | 14 | 6 | 6 |

Geometric mean of (restart + caches emptied) / (restart only) over 20 groups: cold 1.056, hot 0.992, second 1.046.
Over the 40 first runs of a replica (run 1 and run 6 of each group): 4,969 GET requests to object storage, 246 mark files and 40 primary-index files loaded with restart only; 5,077, 246 and 40 with the caches emptied. Over the 80 repeats (runs 2 to 5): 0 GET requests and 0 mark files with restart only, 0 and 0 with the caches emptied.

Multipliers (unstructured time / structured time) each session gives on its own:

| Query | Cold, restart only | Cold, emptied | Hot, restart only | Hot, emptied | Second replica, restart only | Second replica, emptied |
|---|---|---|---|---|---|---|
| Q1 | 7.09 | 5.42 | 6.78 | 6.84 | 6.02 | 6.89 |
| Q2 | 4.23 | 3.48 | 5.79 | 5.67 | 2.64 | 3.50 |
| Q3 | 5.56 | 3.82 | 10.50 | 10.53 | 3.33 | 4.66 |
| Q4 | 2.31 | 1.68 | 14.48 | 13.64 | 2.35 | 1.77 |
| Q5 | 5.72 | 5.04 | 8.85 | 8.81 | 5.22 | 5.21 |
| Q6 | 1.91 | 1.87 | 4.29 | 4.00 | 1.58 | 1.74 |
| Q7 | 13.40 | 11.92 | 24.83 | 24.59 | 10.81 | 9.20 |
| Q8 | 2.11 | 2.52 | 5.65 | 5.53 | 3.04 | 2.47 |
| Q9 | 19.82 | 19.73 | 28.54 | 28.93 | 31.55 | 21.33 |
| Q10 | 0.82 | 0.97 | 0.73 | 0.67 | 0.96 | 0.64 |

Geometric mean multiplier, restart only: cold 4.25x (n=10), hot 7.62x (n=10), second 3.99x (n=10).

Geometric mean multiplier, restart + caches emptied: cold 3.82x (n=10), hot 7.43x (n=10), second 3.76x (n=10).

<!-- protocol-comparison:end -->

What the comparison shows:

- **The first runs did the same work in both sessions.** Run 1 and run 6 of every group fetched the same files:
  246 mark files and 40 primary-index files in both sessions, and 4,969 against 5,077 GET requests to object
  storage (2% more with the caches emptied). Runs 2 to 5 made no request and loaded no file in either session.
  So on this service a stop and start leaves a replica as cold for these tables as the explicit clear does. The
  first session's cold numbers are valid cold numbers, and the explicit clear changes what is recorded and
  checked, not what a cold run has to do.
- **Hot times are the same**: ratio 0.99 over the 20 groups, largest difference 16 ms.
- **Cold times differ between the sessions by 5.6% on the geometric mean, and the difference is in waiting, not
  in work.** The unstructured cold runs are equal (geometric mean 1.00, 0.91 to 1.12 per query). The structured
  cold runs were 11% slower in the final session on the geometric mean, between 19% faster and 44% slower per
  query. Their CPU time is the same in both sessions (within 0.1 s per query); the counters that differ are waits
  on remote reads (`DiskS3ReadMicroseconds`, `AsynchronousRemoteReadWaitMicroseconds`,
  `WaitMarksLoadMicroseconds`). A structured cold run takes 0.4 to 1.9 s and is mostly round trips to object
  storage, so it moves with their latency; an unstructured cold run is mostly CPU spent parsing lines. The five
  structured groups measured between 18:15 and 19:00 UTC were 25 to 44% slower than in the first session, the
  three measured after 19:35 were 6 to 19% faster. Whether the clear itself adds waiting (for example because
  the server fetches its own log-table files again at the same moment) or object storage simply answered more
  slowly in that hour was not determined.
- **One cold execution is one sample.** Per query and table there is one run 1 per session. The two sessions
  give the size of the uncertainty: a single structured cold time can be off by tens of percent, and the cold
  geometric-mean multiplier was 4.25 in the first session and 3.82 in the final one. The hot multiplier (7.62
  and 7.43) is stable.
- **The clear did not empty the disk cache of the long-lived replica.** Three seconds after the clear the disk
  cache held 3 to 15 MiB on the replicas created during the session, and 48 to 132 MiB on `zq4czmt`, the one pod
  that kept its name all day (in a test several minutes after a start the same statements had left 0.5 MiB on
  it). They are not files the queries read: in the ten groups measured on `zq4czmt` with 32 MiB or more left,
  run 1 made as many GET requests as the same query made in the first session (for example Q2 structured 34 and
  34, Q10 structured 105 and 106, lowest ratio 1.00), and loaded the same mark and primary-index files.
  `scripts/verify_report.py` checks this for every group.
- **What the clear leaves behind was identified after the sweep: the server's own log tables.** On 2026-12-04 at
  00:12 UTC, straight after a stop and start at 32 GiB with nothing else executed,
  `scripts/restart_cache_probe.py --clear` listed the disk cache of both measuring replicas, ran the harness's
  13 statements and listed it again three seconds later (`raw/results/restart_cache_probe_after_clear.json`,
  log in `raw/results/logs/cache_probe_after_clear.log`). Every cached object was mapped to the table file it
  belongs to through `system.remote_data_paths`.

  | | `yogc21c` (pod created by this restart) | `zq4czmt` (the long-lived pod) |
  |---|---|---|
  | Disk cache as found, 48 and 60 s after the start | 105 MiB in 821 segments | 175 MiB in 964 segments |
  | of which the server's own log tables (`system.*`) | 72 MiB | 141 MiB |
  | of which the experiment and development tables (`bench_exp`, `bench_dev`): statistics files and three small parts | 31 MiB | 31 MiB |
  | of which the two benchmark tables | 1.1 MiB: one `statistics.packed` and one 22 KiB mark segment per table | the same |
  | Disk cache three seconds after the clear | 1.1 MiB in 9 segments | 16 MiB in 19 segments |
  | of which the server's own log tables | all of it apart from one or two unmapped segments of under 0.1 MiB | all of it |
  | of which the two benchmark tables, or any other user table | nothing | nothing |
  | Query condition cache as found, after the clear | 14 entries, 0 | 5 entries, 9 (written by the service's own statements within those three seconds) |

  What is left are parts of `system.part_log`, `system.blob_storage_log`, `system.metric_log`, `system.query_log`
  and similar tables: the server writes them every few seconds and merges them in the background, so new files
  enter the cache while and after the statement runs. The long-lived pod has a day of such logs in large parts
  (one merged part of `system.part_log` alone was 7 MiB), a new pod has a few minutes of them, which is why the
  residue is larger on `zq4czmt`. The list changes between two statements of the probe itself (16 MiB in the
  total, 19 MiB a moment later in the breakdown). In this probe 16 MiB were left on `zq4czmt`; during the
  sessions it was 48 to 146 MiB. The probe shows what kind of file survives the clear, not that the larger
  amounts seen earlier were made of the same files; for those groups the evidence is the per-run counters. So
  "the disk cache is empty" cannot be asserted on a running
  service, and does not need to be: no file of a benchmark table is left, which the per-run counters confirm
  independently. The probe also confirms the per-table figures of the earlier probe (0.74 MiB and 0.37 MiB of
  statistics for the structured and the unstructured table after a restart).

## Phase 6 record: resource sweep (2026-12-03 20:01 to 2026-12-04 00:07 UTC)

Question: with the unstructured table left on the baseline service, how small can the service holding the
structured table be before its queries stop being at least as fast?

### What was done

- **Unstructured side: fixed.** The times of the final baseline session at 32 GiB and 8 vCPU per replica. The
  unstructured table was not measured again at any other size.
- **Structured side: four smaller sizes**, 16, 8, 12 and 24 GiB per replica, in that order (the midpoint first,
  then the smallest size the service accepts, then the two in between). CPU follows memory on this service, 1
  vCPU per 4 GiB, so the sizes are 4, 2, 3 and 6 vCPU per replica. Three replicas at every size (D1).
- **Each size:** the service is stopped, the size is set through the API with minimum and maximum replica memory
  equal, the service is started and the harness waits until three replicas report the new memory limit. Then
  the ten structured queries are measured with exactly the protocol of the final baseline session: stop and
  start before every query, row counts checked, caches of the two measuring replicas emptied, five executions
  on one replica and one on a second. Ten groups and 60 executions per size.
- **Comparison:** per query, ratio = structured time at the size / unstructured time at 32 GiB (the inverse
  direction of the multiplier). A size is "equivalent or better" when the geometric mean of the ten ratios is
  at most 1.10. Cold (run 1) and hot (fastest of runs 2 to 5) are judged separately.

Commands: `scripts/sweep.sh 16 8 12 24`, which runs `scripts/bench.py resize --size N` and
`scripts/bench.py run --size N --tag sweep --reps structured --clear-caches` for each size. Raw output: the
`sweep` records in `raw/results/runs.jsonl`, `groups.jsonl`, `events.jsonl`; `raw/results/resizes.jsonl`;
`raw/results/logs/sweep_<size>g.log`.

| Size per replica | Measured (UTC) | Replicas that measured | Replica replacements during the size | Executions | Failed, invalid |
|---|---|---|---|---|---|
| 16 GiB, 4 vCPU | 2026-12-03 20:07 to 20:50 | `wqrxh4a`, `zq4czmt` | none | 60 | 0 |
| 8 GiB, 2 vCPU | 21:02 to 22:07 | `wqrxh4a`, `pxeqq76`, `ncttluw`, `zq4czmt` | 21:19 (before Q3), 21:41 (before Q5) | 60 | 0 |
| 12 GiB, 3 vCPU | 22:16 to 22:57 | `ncttluw`, `zq4czmt` | none | 60 | 0 |
| 24 GiB, 6 vCPU | 23:06 to 00:07 | `ncttluw`, `jh0fdfd`, `yogc21c`, `zq4czmt` | 23:29 (before Q3), 23:58 (before Q8) | 60 | 0 |

A replacement means the control plane brought the service back with a new pod in place of one of the two
measuring replicas; the start then took up to 692 s instead of about 70 s and the harness measured on the new
pod. All measuring replicas ran 26.4.1.2509; the third replica of the service, on 26.6.1, was never measured
(limitation L1).

### Checks on the 240 executions

- Every execution completed, was served by the replica it was pinned to and did not use parallel replicas.
- Every result is identical (by hash) to the result of the same query in the baseline, on both tables.
- Row counts of both tables were 68,049,604 before every group.
- **The first runs were cold and the repeats were not, at every size.** Summed over the ten queries, run 1 made
  446, 445, 448 and 453 GET requests to object storage at 24, 16, 12 and 8 GiB (440 at 32 GiB in the baseline),
  missed 72 mark files and loaded 10 primary-index files at every size; runs 2 to 5 made no request, missed no
  mark file and loaded no primary index at any size. `scripts/verify_report.py` checks this per run.
- The disk-cache residue that the clear leaves on the long-lived replica `zq4czmt` (previous section) was 50 to
  146 MiB during the sweep, 0.2 to 52 MiB on the other replicas. As in the baseline it had no effect on what
  run 1 fetched: the lowest ratio of run 1's GET requests to the same query's in the restart-only session is
  0.96 over all 60 groups of the final baseline and the sweep.
- **A verifier check that was wrong, and what replaced it.** The verifier required the mark cache of the
  measuring replica to hold less than 1 MiB three seconds after the clear. Three sweep groups on `zq4czmt` had
  1.1 to 1.3 MB (12 GiB Q2 and Q4, 24 GiB Q6; median over all groups 0.2 MB). The mark cache is shared with the
  server's own log tables, whose merges and internal queries load marks again within those seconds. In all
  three groups run 1 missed exactly as many mark files as the same query did in the baseline (3, 11 and 11) and
  made the same number of GET requests (34, 29 against 30, 24). The size threshold was removed; the verifier now
  requires, for every group of the baseline and the sweep, that run 1 loads at least as many mark files and
  makes at least 0.9 times as many GET requests as the same query in the reference session. Result: 6,255
  checks, no problem (6,320 after the ingestion measurement and 6,337 after the size control of 2026-12-04,
  whose figures the verifier also recomputes from the
  raw records).

### Result

The tables are in "Results (final session)" above, generated from the raw files.

| Structured service, per replica | Whole service | Cold ratio | Hot ratio | First run on a second replica | Sum of ten cold times | Sum of ten hot times | Criterion (1.10) |
|---|---|---|---|---|---|---|---|
| 32 GiB, 8 vCPU (baseline) | 96 GiB, 24 vCPU | 0.26 | 0.13 | 0.27 | 7.6 s | 1.03 s | met, cold and hot |
| 24 GiB, 6 vCPU | 72 GiB, 18 vCPU | 0.27 | 0.15 | 0.27 | 8.0 s | 1.30 s | met, cold and hot |
| 16 GiB, 4 vCPU | 48 GiB, 12 vCPU | 0.32 | 0.19 | 0.31 | 9.7 s | 1.83 s | met, cold and hot |
| 12 GiB, 3 vCPU | 36 GiB, 9 vCPU | 0.35 | 0.21 | 0.36 | 11.1 s | 2.47 s | met, cold and hot |
| 8 GiB, 2 vCPU | 24 GiB, 6 vCPU | 0.44 | 0.27 | 0.48 | 14.7 s | 3.53 s | met, cold and hot |

The unstructured table at 32 GiB took 38.1 s (cold) and 10.9 s (hot) for the same ten queries.

- **Every tested size met the criterion, cold and hot.** On a quarter of the memory and CPU the structured
  queries took 0.44 times the unstructured time cold and 0.27 times hot, on the geometric mean.
- **The crossover was not reached.** It lies below 8 GiB and 2 vCPU per replica. That is the smallest size the
  control plane accepts for this service (Phase 1), so the crossover cannot be located by shrinking the service
  further. Stated as a bound: structured needs at most a quarter of the compute of unstructured for
  equivalent-or-better latency on these ten queries; how much less than a quarter was not measured.
- **Regression at every size: Q10, the trace lookup.** It is slower than unstructured at 32 GiB already (ratio
  1.03 cold, 1.50 hot) and stays slower: hot 1.5 to 1.6 at every size (15 to 16 ms against 10 ms), cold 1.57 to
  3.19 (1.4 to 2.8 s against 0.87 s). The cold run reads the `TraceId` column of the whole day window (4,102
  granules, 201 MiB compressed, 2.4 s of CPU), because the structured table has no index on the trace id; with
  fewer cores that scan takes longer. The unstructured table finds the trace through its text index on the line
  (16 MiB fetched, 0.07 s of CPU). A workload made mostly of trace lookups would not be served better by this
  structured table at any size.
- No other query had a ratio above 1 at any size, cold or hot.

### What the smaller sizes give up

- **CPU, not memory.** The ten hot structured queries used the same CPU time at every size: 7.1 s at 32 GiB,
  7.0, 6.9, 6.9 and 6.8 s at 24, 16, 12 and 8 GiB. The work is the same; fewer cores do it more slowly. The
  five queries that read 7 to 67 million rows (Q1, Q2, Q3, Q7, Q9) took 3.3 to 3.9 times as long at 2 vCPU as
  at 8 vCPU. The five selective queries (Q4, Q5, Q6, Q8, Q10) stayed within 1.3 times.
- **No query was near a memory limit.** The highest peak memory of a structured query at any size was 231 MiB.
  The 75% memory reduction is a consequence of the fixed memory-to-CPU ratio of the service, not a separate
  finding.
- **Cold runs slow down less than hot runs** (1.67 times at 8 GiB against 2.04 times), because part of a cold
  run is waiting for object storage, which does not depend on the size.

### Converting the sizes to money

At the list prices verified on 2026-12-03 (next section), compute only, 730 hours a month, three replicas:
unstructured baseline USD 2,615 (Scale) or 3,419 (Enterprise) per month; structured at 8 GiB USD 654 or 855,
that is 75% less. The intermediate sizes are in the report. Memory and vCPU reductions are measured sizes; the
money is those sizes multiplied by a list price, not a billed amount.

### What the sweep does not show

- **One query at a time.** Nothing here measures concurrency. A service has to carry its peak concurrent load,
  ingestion and merges, and a 2 vCPU replica has little room for them. The result is a statement about query
  latency per unit of compute, not a sizing recommendation.
- **The unstructured table was not shrunk.** Its times come from one size. The comparison is "structured on
  less against unstructured on 32 GiB", as the brief asks; how the unstructured queries degrade on fewer cores
  was not measured (their CPU time per query is 12 times higher on the geometric mean, so they would be expected
  to degrade at least as much).
- **The dataset is small.** The structured table is 3.8 GiB on disk and fits in the local disk cache and in
  memory of even the smallest replica once read. With data many times larger than a replica's memory, hot runs
  on a small replica would no longer be served from local caches to the same degree, and memory could become a
  limit that it was not here.
- **Replica count was not varied.** Each query ran on one replica (D17), so its latency depends on the size of
  a replica, not on how many there are. The cost figures assume three replicas on both sides.
- **One cold sample per query and size.** The two baseline sessions differ by up to tens of percent on single
  structured cold times; the per-query cold ratios of the sweep carry the same uncertainty. The hot ratios and
  the trend across sizes do not depend on it.
- **The baseline and the sweep were measured hours apart** (18:15 to 19:57 against 20:07 to 00:07 UTC), on a
  service whose replicas were replaced several times. The structured baseline at 32 GiB and the 24 GiB point
  (same queries, four to six hours apart, 1.03 times cold) give an idea of how little that moved the result.

## Ingestion record: CPU and memory at insert (2026-12-04, 00:13 to 01:18 UTC)

Question (D9): does it take appreciably more CPU or memory to insert the records into the structured table than
into the unstructured one?

### What was done

- After the sweep the service was set back to 32 GiB and 8 vCPU per replica (00:08 to 00:12 UTC) and was
  otherwise idle. Replicas: `yogc21c` and `zq4czmt` on 26.4.1, `vdhvqhf` on 26.6.1. Every insert ran on
  `yogc21c`, the first 26.4.1 replica by name.
- Inputs (`sql/04_ingest_sources.sql`): `bench.logs_base`, the typed snapshot, and `bench.lines_base`, the same
  records as `(Timestamp, Line)`. Both are sorted by time (arrival order), use default codecs and have no
  indexes, so reading them costs little and the same every time.
- Five cases (`scripts/ingest_test.py`), each inserting all 68,049,604 records with one `INSERT ... SELECT` into a
  new, empty table that has the benchmark table's definition as the server stores it:

  | Case | Input | Target table | Runs |
  |---|---|---|---|
  | Unstructured | `Timestamp`, `Line` | definition of `bench.logs_unstructured` (text index on `Line`) | 2 |
  | Structured | 14 typed columns | definition of `bench.logs_structured` (sort key, codecs, minmax and text indexes) | 2 |
  | Structured, parsed in ClickHouse | `Timestamp`, `Line`; every field extracted during the insert with one regular expression (`extractGroups`) | as Structured | 2 |
  | Unstructured, no text index | as Unstructured | as Unstructured without the `INDEX` line | 1 |
  | Structured, no indexes | as Structured | as Structured without the `INDEX` lines | 1 |

  The third case is the one to compare when the alternative to "store the line as it arrives" is "parse it on the
  way in, inside ClickHouse". The last two separate the cost of building indexes from the cost of the
  representation.
- Insert settings, identical for every case: `parallel_distributed_insert_select = 0` (one replica does the
  whole insert), `max_insert_threads = 4`, `max_threads = 8`, `min_insert_block_size_rows = 1048576`,
  `min_insert_block_size_bytes = 268435456`.
- Sequence for one case: create the empty table; wait until no merge runs anywhere and ten more seconds; run the
  `SELECT` alone with `FORMAT Null` (the cost of producing the input, which also leaves the input in the
  replica's local cache for the insert that follows); run the insert; wait until the table is one part
  (`OPTIMIZE ... FINAL` is issued whenever no merge is running and more than one part is left); check the row
  count and, for the structured targets, that the two fingerprints equal those of `bench.logs_structured`; read
  the insert's `system.query_log` row, the table's `system.part_log` rows from all replicas and the per-second
  `system.metric_log` rows of all replicas for the whole window; drop the table.
- Order: Unstructured, Structured, Structured parsed, then the same three again (00:13 to 01:10 UTC), then the
  two cases without indexes (01:10 to 01:18 UTC). The replicas were not restarted in between.
- Raw output: `raw/ingest/ingest.jsonl` (one record per run with both `query_log` rows, the table definition, the
  `part_log` summary per replica and the checks), `raw/ingest/series.jsonl` (per-second CPU and tracked memory of
  every replica), `raw/ingest/sessions.jsonl`, `raw/ingest/summary.json` (what the report reads).

### Checks

- All eight inserts finished (`QueryFinish`, no exception) and every table held 68,049,604 rows. The five
  structured targets returned the fingerprints of the benchmarked table (2253142784097013366 and
  5274597358233123081), the parsed ones included: parsing the lines inside ClickHouse reproduces the typed
  columns exactly.
- Merged to one part, the tables were the size of the benchmarked ones: 7,001,487,183 and 7,001,487,079 bytes
  against 7,001,486,739 (unstructured), and between 4,086,050,161 and 4,086,431,211 bytes against 4,086,421,453
  (structured).
- Each insert wrote one part per block: 108 parts for the unstructured targets, 88 for the structured ones.
- The scratch tables were dropped after each case. The scratch database, then empty, was dropped at 01:19 UTC,
  and both benchmark tables were counted again afterwards (68,049,604 rows each).

### Result

Means of the runs; peak memory is the highest of the runs.

| Measure | Unstructured | Structured | Structured, parsed in ClickHouse | Unstructured, no text index | Structured, no indexes |
|---|---|---|---|---|---|
| Elapsed time of the insert | 71.1 s | 74.8 s | 108.7 s | 16.8 s | 42.2 s |
| Rows per second | 957,070 | 909,967 | 625,859 | 4,041,670 | 1,614,424 |
| CPU time of the insert | 312 s | 324 s | 726 s | 84 s | 187 s |
| of which producing the input | 16 s | 19 s | 409 s | 15 s | 18 s |
| Building indexes, thread time | 167 s | 99 s | 124 s | none | none |
| Sorting blocks, thread time | 1.6 s | 6.9 s | 7.7 s | 1.8 s | 7.3 s |
| Peak memory of the insert | 4.41 GiB | 4.39 GiB | 3.89 GiB | 3.83 GiB | 3.85 GiB |
| Cores busy on the inserting replica, average | 5.6 | 5.2 | 7.6 | 5.8 | 5.3 |
| Peak tracked memory of the inserting replica | 8.1 GiB | 8.2 GiB | 7.5 GiB | 9.7 GiB | 8.1 GiB |
| CPU time of the merges to one part | 628 s | 801 s | 908 s | 192 s | 487 s |
| Peak memory of a merge | 435 MiB | 515 MiB | 509 MiB | 260 MiB | 319 MiB |
| CPU time, insert plus merges | 940 s | 1,125 s | 1,634 s | 276 s | 674 s |

Single runs: insert time 70.8 and 71.4 s (unstructured), 74.7 and 74.9 s (structured), 108.7 and 108.7 s
(parsed); insert CPU 310 and 314 s, 323 and 325 s, 726 and 725 s; merge CPU 604 and 651 s, 816 and 785 s, 785 and
1,031 s.

- **Records that arrive already parsed: no appreciable difference at insert.** The structured insert used 3.7%
  more CPU, took 5.2% longer and peaked at the same memory. Both differences are larger than the spread between
  the two runs of a case (about 1%), so they are real, and small.
- **Parsing inside ClickHouse costs 2.3 times the CPU** of inserting the unparsed line (726 against 312 s) and
  53% more time. The extraction accounts for it: producing the input takes 409 s of CPU instead of 16 s, which is
  5.8 CPU seconds per million rows. Memory is not higher. When a collector does the parsing before the records
  reach ClickHouse, that cost is paid in the collector; it was not measured.
- **The near-equality is two opposite effects cancelling.** Without any index the structured insert needs 2.2
  times the CPU of the unstructured one (187 against 84 s) and 2.5 times the time: fourteen columns, a
  three-column sort key and stronger codecs against one string column in arrival order. The text index costs more
  on the unstructured table, where it covers the whole line in time order (167 s of thread time, and an index
  of 3.80 GiB) than on the structured table, where it covers the message only, in rows sorted by service and
  severity (99 s, 1.68 GiB). The size control of 2026-12-04 (Phase 4 record) showed that most of the size
  difference between the two indexes comes from the sort order; how the CPU cost divides between the amount of
  text and the order was not measured. Indexes are 73% of the
  unstructured insert's CPU and 42% of the structured insert's. That the totals meet within 4% is particular to
  these two table designs: an unstructured table without a text index would be 3.8 times cheaper to insert into
  than the structured table as benchmarked, and could not answer the search queries the way it did.
- **Merges cost more for the structured table.** Merging to one part took 604 and 651 s of CPU for the
  unstructured table, and 785, 785, 816 and 1,031 s for the structured table (the parsed case builds the same
  table, so there are four runs of it). Insert and merges together: 940 s unstructured, 1,125 s structured (20%
  more), 1,634 s with the parsing in ClickHouse (74% more). No merge needed more than 515 MiB of memory.
- **Memory follows the insert settings, not the representation.** The insert peaked between 3.83 and 4.41 GiB
  in all five cases; the replica's tracked memory peaked between 7.5 and 9.7 GiB of 32.
- **Consequence for the resource sweep.** The sweep shows that the structured table answers the ten queries on
  a quarter of the compute. Ingestion does not get cheaper with structure: the insert needs about the same CPU
  and the merges somewhat more. Where a service is sized by its ingestion load, structuring the data does not
  make it smaller.

### What this measurement does not show

- **It is one bulk insert, not a stream.** One `INSERT ... SELECT` of the whole dataset in blocks of about a
  million rows, read from a table in the same service. A production pipeline sends many small inserts from
  collectors while queries run; it writes more and smaller parts and merges more. The comparison between the
  representations is like for like; the absolute rates are not what a pipeline would see.
- **One way of parsing.** A single regular expression per line, which fits this fixed line format. Other formats
  and other extraction methods cost differently, and parsing in a collector was not measured at all.
- **Few runs.** Two per main case, one per case without indexes. Insert figures repeated within about 1%; merge
  CPU did not (785 to 1,031 s for the same table).
- **Merges were driven to one part,** by the background pool and, when it stopped, by `OPTIMIZE ... FINAL`. How
  much merge work a row costs in production depends on the insert pattern. Merges ran on all three replicas, the
  26.6.1 one included (the service assigns them); their CPU is summed over the replicas.
- **"Cores busy" is the whole replica,** sampled once a second during the insert, so it includes merges that
  started on that replica before the insert ended. The CPU time of the insert alone corresponds to 4.4
  (unstructured), 4.3 (structured) and 6.7 (parsed) cores on average. Single samples above the replica's 8 vCPU
  occur in the series (up to 17.6) because the samples are not exactly one second apart; only averages are used.
- **One size.** Inserts were measured on a 32 GiB, 8 vCPU replica only, not on the smaller sizes of the sweep.

## Pricing used for the monetary conversion (verified 2026-12-03)

File: `raw/pricing/pricing_2026-12-03.json`. Sources read on that day: https://clickhouse.com/pricing and
https://clickhouse.com/docs/cloud/manage/billing/overview.

- One compute unit is 8 GiB of memory and 2 vCPU. Compute is metered per minute and priced per compute-unit-hour.
- AWS us-east-1 list price per compute-unit-hour: Scale USD 0.29846, Enterprise USD 0.39030 (Basic USD 0.21811).
- Formula as published: compute per month = (memory in GiB / 8) x active hours x unit price x replicas.
- Storage: USD 25.30 per TB-month on compressed size, the same in every tier.
- The Basic tier is limited to a single replica of 8 to 12 GiB, so it cannot run the three-replica services of
  this benchmark and is left out of the cost table.
- The benchmark ran on the staging environment, which is not billed at these rates. No invoice or usage record
  was read. The report therefore states memory and CPU reductions as measured facts, and money only as "the same
  sizes at list price, running 730 hours a month, compute only".
- Storage cost is immaterial at this data size: 6.5 GiB and 3.8 GiB on disk are USD 0.18 and USD 0.10 per month
  at the list price.

## Publishing the dataset for reproduction

### Check of the content before publication (2026-12-03)

Publishing makes every value of the dataset world-readable, so the structured table was scanned first
(`scripts/publish_scan.py`, output `raw/publish/scan.json`; samples are stored with digits and long tokens
masked).

| Looked for (regular expression over all 68,049,604 message bodies) | Rows matching | Assessment |
|---|---|---|
| PEM private keys, AWS access key ids, GitHub, Slack and Google API tokens, JSON web tokens | 0 | none |
| `Authorization: Bearer/Basic ...` values | 0 | none |
| `password=`, `secret=`, `api_key=`, `token=` and similar followed by a value | 0 | none |
| URLs with `user:password@` | 0 | none |
| Host names under `.internal`, `.local`, `.svc`, cloud-provider or ClickHouse domains | 0 | none |
| Phone-number shapes | 0 | none |
| E-mail addresses | 1,404,405 (services `checkout`, `email`) | Synthetic. 2,097,632 occurrences are in the reserved domains `example.org`, `example.net`, `example.com` (1,000 distinct addresses). 9,238 occurrences are generated names at `hotmail.com`, `gmail.com`, `yahoo.com` (about 3,050 distinct, shapes like `Firstname42`, `First_Last7`, each appearing three times, once per order step): output of the demo's load generator, not customer data. A generated address can coincide with a real mailbox by chance |
| 13 to 19 digit groups (payment-card shape) | 236,171 (services `checkout`, `product-catalog`) | Not card numbers: decimals of `app.payment.risk_score` and numeric request ids. Card data in the logs is limited to "credit card (ending NNNN) expired" messages of the demo's fake cards |
| IPv4 addresses outside private ranges | 14,146,483 (services `frontend-proxy`, `checkout`, `frontend`) | Four distinct addresses, all in `34.118.x.x`, the range Google Kubernetes Engine uses for in-cluster service addresses. Not client addresses |

Column values that identify the environment the logs came from: three Kubernetes node names
(`gke-clickstack-demo-demo-pool-...`), four namespaces (`otel-demo`, `odigos-system`, `default`, empty), 22 pod
names, 19 service names, three user agents (`python-requests`, headless Chrome, empty), and session ids in the
query strings of 91,071 URL paths (`/api/cart?sessionId=...`, generated by the load generators).

Conclusion: the data is the output of the OpenTelemetry demo shop under synthetic load. No credential-shaped
string was found. What a reader could object to is the 3,050 generated free-mail addresses and the cluster's node
names; both are published unchanged, because altering them would make the published data differ from the
benchmarked data. This is flagged in the hand-over summary so that the bucket can be withdrawn if that is
not acceptable.

### Export (2026-12-03, 18:05 to 18:09 UTC)

`scripts/export_parquet.py export`, on the benchmark service at 32 GiB per replica, pinned to one replica on
26.4.1, straight after the first baseline session and before the final one.

- Statement per file: `INSERT INTO FUNCTION gcs('https://storage.googleapis.com/<bucket>/<path>', <key>, <secret>, 'Parquet')
  SELECT <columns> FROM <table> WHERE Timestamp in a 3-hour slice ORDER BY <order>` with
  `output_format_parquet_compression_method = 'zstd'`, `output_format_parquet_string_as_string = 1`,
  `s3_truncate_on_insert = 1`. Structured files are ordered by the table's sort key (`ServiceName, SeverityText,
  Timestamp`, then `TraceId, Body` to make the order stable); unstructured files by `Timestamp, Line`.
- Slices: 17 per variant, `2026-12-02 00:00` to `2026-12-04 03:00` UTC. File `00` holds the first half hour of
  data (703,437 rows), the others 3.5 to 4.4 million rows each.
- Result: 34 objects, 5.56 GiB (structured 2.64 GiB, unstructured 2.91 GiB). The export took 70 s for the
  structured files and 123 s for the unstructured ones. Per-file rows and timings: `raw/publish/export.jsonl`;
  object sizes and checksums: `raw/publish/objects.json`.
- Bucket: `gs://clickhouse-structured-logs-benchmark`, multi-region US, uniform bucket-level access,
  `allUsers` has `roles/storage.objectViewer` (anyone can list and read, nobody outside the project can write).
  Public base URL: `https://storage.googleapis.com/clickhouse-structured-logs-benchmark`.
- Write access for the export: a service account created for this purpose with `roles/storage.objectAdmin` on
  this bucket only, and one HMAC key for it. The key existed for less than ten minutes, was held only in the private
  `.env`, was never printed, and was deactivated and deleted together with the service account right after the
  export. ClickHouse masks the secret argument of `gcs()` in its query log.

### Verification of what was published

`scripts/export_parquet.py verify` (`raw/publish/verify.json`): the service read every file back through its
public https URL with the `url()` table function, without any key.

| | Rows | Fingerprint 1 | Fingerprint 2 |
|---|---|---|---|
| `bench.logs_structured` | 68,049,604 | 2253142784097013366 | 5274597358233123081 |
| the 17 structured files | 68,049,604 | 2253142784097013366 | 5274597358233123081 |
| `bench.logs_unstructured` | 68,049,604 | 897006547912413107 | |
| the 17 unstructured files | 68,049,604 | 897006547912413107 | |

Structured fingerprints are the two order-independent sums used since the load (`sql/03_structured.sql`):
`sum(cityHash64(Timestamp, ServiceName, SeverityText, TraceId, Body))` and the same over the other nine columns.
The unstructured one is `sum(cityHash64(Timestamp, Line))`. Row counts were also compared file by file.
`reproduce/manifest.json` carries these values, and `reproduce/run.py verify` compares a reproduction's tables
against them.

## Test of the reproduction path (2026-12-03, 18:11 to 18:32 UTC)

`python3 reproduce/run.py --host 127.0.0.1 --port 18123 all`, against a ClickHouse 26.6.1.141 server started for
this test on a laptop (macOS, 18 cores, 64 GiB, local SSD). That is a different server version, different
hardware and local storage instead of object storage, with no Cloud API involved: the case the script is for.

| Step | Outcome |
|---|---|
| `create` | both tables created from `reproduce/sql/create_tables.sql` |
| `load` | 17 + 17 Parquet files read from the public bucket by the server: structured 139 s plus 186 s to merge to one part, unstructured about 150 s plus 168 s |
| `verify` | both tables hold the published data: 68,049,604 rows and the two fingerprints of `reproduce/manifest.json`. For the unstructured table the fingerprints are computed over the thirteen fields parsed back out of every line, so this also re-checks the line format |
| `validate` | all ten query pairs return identical results (3,572, 1,369, 19, 9, 48, 100, 864, 120, 15 and 14 rows, as on the service) |
| `bench` | 100 executions, all completed |
| `storage` | column data 2,168 MiB structured and 2,781 MiB unstructured, identical to the published tables (2,272,963,282 and 2,915,541,732 bytes); on disk 3,892 and 6,672 MiB (published: 3,897 and 6,677 MiB) |
| `report` | written in the same format as the published one |

The raw output of this run (every execution with its `query_log` row, table sizes, validation) and its report
are kept in `raw/repro_test/`; the name of the test machine in those files was replaced by `local-test-server`.
The test server and its data were deleted afterwards.

Whole run: 16 minutes. Server-side times in milliseconds, cold = first run after `SYSTEM DROP ... CACHE`, hot =
fastest of runs 2 to 5:

| Query | Unstructured cold | Structured cold | Multiplier | Unstructured hot | Structured hot | Multiplier |
|---|---|---|---|---|---|---|
| Q1 | 2,536 | 552 | 4.59 | 2,220 | 421 | 5.27 |
| Q2 | 1,641 | 454 | 3.61 | 1,198 | 193 | 6.21 |
| Q3 | 2,111 | 126 | 16.8 | 1,330 | 134 | 9.93 |
| Q4 | 169 | 24 | 7.04 | 176 | 9 | 19.6 |
| Q5 | 1,994 | 135 | 14.8 | 174 | 20 | 8.70 |
| Q6 | 27 | 10 | 2.70 | 12 | 3 | 4.00 |
| Q7 | 851 | 57 | 14.9 | 970 | 50 | 19.4 |
| Q8 | 77 | 16 | 4.81 | 61 | 10 | 6.10 |
| Q9 | 2,818 | 170 | 16.6 | 2,584 | 130 | 19.9 |
| Q10 | 142 | 140 | 1.01 | 13 | 8 | 1.62 |
| **Geometric mean** | | | **6.27** | | | **7.81** |

- The hot multiplier on this unrelated server (7.81) is close to the service's. Cold is not comparable: local
  disk, and caches dropped instead of a restart.
- **Q10 did not regress here.** On the service the trace lookup is slower on the structured table; on this
  server it was not (1.62 hot, 1.01 cold). Version (26.6 against 26.4) and storage both differ; which of them
  matters was not investigated.

What the test found and what was changed:

- A server started without a configuration file keeps no query log. The first attempt ran through with client
  times only and no statistics. `run.py` now checks before anything else that a query it runs appears in
  `system.query_log`, and stops with an explanation if not. The requirement is in `reproduce/README.md`.
- On macOS the server reports neither memory nor core count through its operating-system metrics, and no CPU
  time per query. The script now falls back to the server's memory limit and `max_threads` for the size shown,
  and the report says that CPU time is not available instead of printing an empty ratio.
- The report no longer mentions service-managed columns when the tables have none.

What the script writes under `reproduce/results/` names the machine it ran on, so that directory is in
`.gitignore`; the copy kept in `raw/repro_test/` has the name replaced, as described above.

## Phase 8 record: final state (2026-12-04, 01:19 to 01:30 UTC)

- **Report verified.** `scripts/verify_report.py` recomputes every figure of `index.html` from the raw records
  with separate code and checks the integrity conditions of the method: 6,320 checks, no problem. The page was
  rendered in a browser in the light and the dark theme; no section failed to render.
- **Benchmark service stopped, not deleted.** After the last insert the row counts of both benchmark tables
  were checked once more (68,049,604 each), the stop was requested at 01:19:37 UTC and the API reported
  `stopped` at 01:22:06 UTC (147 s). The API still reported `stopped` at 01:29 UTC. The service is configured at
  32 GiB per replica, three replicas, and will come up at that size when started. A stopped service is not
  charged for compute; its stored data is.
- **Data kept on the service** (about 86 GiB in active parts):

  | Database | Tables | Size | What it is |
  |---|---|---|---|
  | `bench` | `logs_structured`, `logs_unstructured` | 3.81 and 6.52 GiB | The two benchmarked tables |
  | `bench` | `logs_base`, `lines_base` | 2.84 and 2.72 GiB | The snapshot of the source, and the input of the ingestion measurement |
  | `bench_exp` | 20 tables | 70 GiB | Full copies built for the design experiments and the decomposition (sort keys, codecs, indexes) |
  | `bench_dev` | 3 tables | 41 MiB | A 216,537-row sample used to develop the queries |

  Nothing was deleted except the eight tables of the ingestion measurement, each dropped after its run, and the
  empty database that had held them. `bench_exp` is four fifths of the stored data and is needed only to repeat
  the decomposition; it was kept because the brief asks to preserve the benchmark data.
- **Left on the service: the named collection `src_otel`,** through which the snapshot was copied from the
  source. It holds read access to the source and is not needed any more. It can be removed with
  `DROP NAMED COLLECTION src_otel` the next time the service runs; the service was not started again for that.
- **The source cluster** was only read: the inspection queries of Phase 2 and the one snapshot copy.
- **Identifiers in the folder.** No credential is stored outside `.env` and `creds.md`; a scan of every file
  for every value of those two files found none (the verifier repeats the check for the report). Three kinds of
  internal identifier were masked in the kept records, because they say nothing about the measurement: the
  service id in the configuration snapshots (`<service-id>`), the cell part of pod host names in the
  design-experiment records and of internal table names in the cache probe (`<cell>`), and the name of the
  machine in the reproduction test output. The service and organisation ids remain in `.env` and in `raw/api/`,
  both excluded by `.gitignore`. Replica names (the seven-character pod ids) are kept: the method refers to
  them. The dataset's own content (Kubernetes node and pod names of the demo cluster, its addresses, generated
  e-mail addresses) is in the example rows, in the stored query outputs and in the public bucket; it was
  reviewed before publication (see "Publishing the dataset for reproduction").
- **Other services:** the scratch service of Phase 1 was deleted on the day it was created. No other service
  was created, changed or stopped.
- **Published dataset:** the Parquet files in the public bucket stay in place; the reproduction script reads
  them.

### Addendum: size control (2026-12-04, 10:22 to 10:36 UTC)

After the final state above was recorded, the requester asked whether the smaller size of the structured table
is a result of its ordering. Answering it needed one more table, so the service ran once more, for 14 minutes
(Phase 4 record, "Control: the structured table sorted by time").

- **Service:** started at 10:22:12 UTC, stopped again on request at 10:33:34, reported `stopped` at 10:36:01
  and again at 10:36:09 UTC. Configured as before: 32 GiB per replica, three replicas. Not deleted.
- **Data:** one table was added, `bench_exp.o_structured_by_time` (5.40 GiB). `bench_exp` now holds 21 tables
  and about 75 GiB; the service about 91 GiB. Nothing was dropped or changed, and no benchmark table was
  written to.
- **Named collection `src_otel`:** still on the service. It was not removed during this run because no
  instruction to remove it had been given.
- **Report:** rebuilt with the size control in the table sizes section and verified again: 6,337 checks, no
  problem.
