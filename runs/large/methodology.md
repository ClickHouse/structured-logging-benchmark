# Large run (1 billion rows): methodology and record

The same benchmark as the default dataset of this repository (the same log records stored structured and
unstructured, the same ten questions asked of both), repeated on one billion rows of a second, much denser dataset.
This file is the complete record of the large run. It follows the layout of `runs/small/methodology.md`, which
records the default dataset ("the small run" below), and it does not repeat what is unchanged:
every decision of the small run (D1 to D19 there) applies here unless this file says otherwise.

**Status on 2026-12-05, 03:50 UTC.** The run is complete. The dataset and the two benchmark tables were built
and checked (stages 1 and 2, "Phase 3"). On the first service the baseline at 32 GiB (120 executions), the
sweep of the structured table at 24, 16, 12 and 8 GiB (240 executions) and a control session for three query
pairs (36 executions) were measured under the protocol of LD6. The ingestion measurement ran on a second
service (LD8): five cases and eight inserts of the whole dataset. A first attempt under the server's default
limits on threads is recorded and not reported. Both services are stopped and keep their data. The first one
holds the source table `otel.otel_logs` with the generated card data as the source has it, the base snapshot and the two benchmark
tables; the second one holds no table. The client VM is shut down. The temporary key and the service account
that read the bucket are deleted, the bucket is private, and nothing of this dataset has been made public. The
report of this run is `runs/large/index.html`, and the run is the second dataset of the report at the top of
the repository. The last two sections of this file record the repository and the final state.

**Since then (2026-12-06).** The state `stopped` of the client VM was confirmed through the AWS API and the VM
is kept, stopped, to be used again. The requester has allowed the dataset to be made public; that had not been
done when this was written. The switch between the two datasets in the report is now a row of two tabs. The
section "After the run: the requester's decisions of 2026-12-06" records all three.

**Since then (2026-12-07).** The records of this dataset are public as files. The requester decided that the
whole dataset is not to be made public and that the files of the one billion rows go into a subfolder that is
public. The 60 files of the ingestion measurement were copied into the folder `1b/` of the bucket that holds
the published default dataset, compared with their originals and requested without credentials. The bucket
that the measurement read was not opened and keeps its files. The page and the documents no longer say that
the dataset is not public. There is no one-command reproduction for this run. The section "The dataset as
public files (2026-12-07)" records it.

**Since then (2026-12-07 and 2026-12-08).** The repository was prepared for publication outside the company
and pushed to `github.com/ClickHouse/structured-logging-benchmark`. For this dataset that means three things.
The reproduction script covers it: `reproduce/run.py --dataset large` was run from start to end on a single
server and on a ClickHouse Cloud service, which supersedes the sentence above about a one-command
reproduction. The findings are the generated `runs/large/README.md`. And identifiers in raw files were masked.
Nothing was measured again and no figure changed. The tests found that one result of this dataset depends on
the server version (the time buckets of Q8). The section "The repository as it is published" at the end of
this file records all of it.

## Environment

| | Large run | Small run, for comparison |
|---|---|---|
| Benchmark service | ClickHouse Cloud (staging), AWS us-east-2, service `structured-logs-bench-large`, created 2026-12-04 13:30:10 UTC | AWS us-east-1 |
| Size | 3 replicas, 32 GiB and 8 vCPU each (96 GiB, 24 vCPU), fixed: minimum = maximum, idle scaling off | the same at the baseline |
| Server version | 26.8.1.969 on all three replicas | 26.4.1.2509 on the measured replicas, a newer build on the third (limitation L1 there) |
| Client | a virtual machine in the region of the service: EC2 m7i.2xlarge (8 vCPU, 32 GiB), Ubuntu 24.04.5, Python 3.12.3, `clickhouse local` 26.12.1 | the requester's workstation |
| Source of the records | ClickHouse Native files compressed with zstd, in a private bucket in us-east-2 | a table on another cluster, read with `remoteSecure` |

- The region is us-east-2 because the source files are there (request: compute in the region of the bucket).
- Credentials. The service of this run is named only in `runs/large/.env` (ignored by git). The control-plane keys
  come from the repository's `.env`; the service and the source of the small run (`BENCH_*`, `SRC_*`, `DIAG_*`
  there) are never inherited, so a script started with `BENCH_DATASET=large` cannot reach the small run's service
  (`scripts/chcloud.py`, `load_env`). The client VM holds a copy of the control-plane keys and of
  `runs/large/.env`, both readable by its user only. Host names, addresses and ids of the service and of the VM
  are not written in this file or in any result file; replicas are named by their short pod id. The
  configuration snapshots are the one place where a shared script writes such a value, the id of the service;
  `runs/large/mask_identifiers.py` replaces it with `<service-id>`, as the small run did for its records, and
  has to be run after every step that takes a snapshot, on the machine that took it.
- The client VM has an encrypted 100 GB volume, accepts SSH from the workstation's address only and has no
  instance role: it holds no cloud credentials. Its address and key are in `runs/large/.env` (`ORCH_*`).
- Nothing in this stage used the AWS credentials. The bucket was read once, before this stage, to fetch the three
  files (see "Step 0").

## Files of the large run

| Path | Content |
|---|---|
| `runs/large/methodology.md` | this record |
| `runs/large/dataset.json` | constants of the run: cut, row count, time range, windows, bucket sizes, literals, the 14 columns with their sources, the line fields, the server version |
| `runs/large/vm.sh` | working with the client VM (next section) |
| `runs/large/load_source.sh` | step 0, sends the source files to the service |
| `runs/large/mask_identifiers.py` | replaces internal identifiers (id and host of the service, id of the organisation, addresses of the client VM and the workstation) in the kept result files |
| `runs/large/read_path_probe.py`, `runs/large/sql/00_read_path_record.sql` | Phase 1, where a query reads table data from: a probe, and the counters of every statement of this stage |
| `runs/large/sql/00_source_table.sql`, `00_source_load_record.sql` | the source table and the record of its load |
| `runs/large/sql/00_source_inspection.sql` | Phase 2 inspection, 30 statements |
| `runs/large/sql/00_proposal_checks.sql` | the ten proposed queries, written against the source table |
| `runs/large/sql/00_line_format_check.sql` | the proposed log line, built and parsed back |
| `runs/large/sql/00_scratch_acceptance.sql` | the proposed table definitions and query pairs on twelve seconds of data |
| `runs/large/sql/00_publication_concerns.sql` | what a publication of this dataset would expose |
| `runs/large/sql/01_base_snapshot.sql` | Phase 3, step 1: the base snapshot, with the functions of the card data rewrite (LD3), the load, the fingerprints of snapshot and source and the census of the numbers that are rewritten |
| `runs/large/sql/02_unstructured.sql` | Phase 3, step 2: the unstructured table, its load and the check that parses every line back; generated by `scripts/line_format.py --write` |
| `runs/large/sql/03_structured.sql` | Phase 3, step 3: the structured table as it is measured, with the index on `TraceId` that LD7 keeps, its load and its fingerprint |
| `runs/large/sql/04_design_tests.sql`, `runs/large/design_tests.sh`, `runs/large/design_tests.py` | Phase 3: the two design points of LD7, tested on the full structured table: the statements, their order, the timing, and the two statements that added the index that stays |
| `runs/large/sql/05_final_state.sql` | Phase 3: the state in which stage 2 left the service (counts, parts on every replica, merges, mutations, definitions) |
| `runs/large/build_base.sh`, `runs/large/build_tables.sh`, `runs/large/finish_stage2.sh` | the order of the statements of Phase 3 and the time slices of the loads; the last one holds the checks on the final tables |
| `runs/large/compare_results.py` | compares two stored results field by field (the fingerprints of a table and of the table it was filled from) |
| `runs/large/compare_with_source.py` | compares the answers of the ten queries on the benchmark tables with the answers stage 1 got from the source |
| `runs/large/queries/` | the query pairs (`q01` to `q10`, structured and unstructured) and `catalog.json`; proposed by stage 1, final since LD4 and LD5 |
| `runs/large/raw/` | results: `config/`, `load/`, `source_inspection/`, `proposal_checks/`, `publication/`, `logs/`, and `api/` (control-plane calls, ignored by git) |

Shared code (`scripts/`, `report/`, `reproduce/`) is the framework of both datasets. `BENCH_DATASET=large` makes
every script work on `runs/large/` (`scripts/dataset.py`). Stage 1 changed no shared file. What the later
stages changed is listed in their sections ("Shared scripts: what changed, for both datasets" for stage 2).

A path inside a dated section of this record is the path of that date. Until 2026-12-07 the files of the small
run lay at the top of the repository (`methodology.md`, `version.json`, `versions/v1/`, `reproduce/manifest.json`,
`queries/`, `sql/`, `raw/`); they are now in `runs/small/`.

## Working on the client VM

Long runs of the later stages are started on the client VM, so that they do not depend on a workstation staying
connected and so that the client is in the region of the service. `runs/large/vm.sh` is the whole procedure:

| Command | What it does |
|---|---|
| `bash runs/large/vm.sh push` | Copies the repository to the VM (`rsync --delete`), without `versions/`, without the small run's `raw/`, `.env`, `creds.md` and `index.html`, and without any `raw/` of a run. Results are never pushed |
| `bash runs/large/vm.sh run <name> '<command>'` | Starts the command on the VM in the repository folder with `BENCH_DATASET=large`, detached; output goes to `runs/large/raw/logs/<name>.log`, the exit code to `<name>.exit` |
| `bash runs/large/vm.sh status <name> [lines]` | Says whether that run has finished and prints the end of its log |
| `bash runs/large/vm.sh sh '<command>'` | Runs a short command on the VM in the same environment and waits for it |
| `bash runs/large/vm.sh pull` | Copies `runs/large/raw/` from the VM back to the workstation (the VM's control-plane log arrives as `raw/api/calls_vm.jsonl`) |

- The workstation is the source of code, SQL, queries and documents; the VM is the source of the raw results of
  what it runs. One side works at a time: push, run on the VM, pull.
- The VM's `.env` at the top of its copy holds only the four control-plane keys. `runs/large/.env` travels with
  `push`. Neither file is under version control.
- Checked on 2026-12-04: all scripts compile under Python 3.12.3; `scripts/chsql.py`, `scripts/run_sql_file.py`
  and `scripts/snapshot_config.py` work unchanged against the new service from the VM
  (`raw/config/phase1_from_vm.json`), which also shows that the control plane is reachable from there.
- Short statements of this stage were sent from the workstation; nothing in stage 1 was timed, so the client's
  location did not matter.

## Phase 1: the service

### Configuration as reported (`raw/config/phase1_initial.json`, 13:47 UTC; `phase1_from_vm.json`, 13:55 UTC)

| | Control plane | Each replica, asked separately |
|---|---|---|
| Replicas | 3, minimum = maximum | `4fh94bn`, `mxke3jv`, `uj212n6`, started 13:30:21 and 13:30:22 UTC |
| Memory | 32 GiB per replica (96 GiB) | cgroup limit 32.0 GiB; `max_server_memory_usage` 28.8 GiB (ratio 0.9) |
| CPU | | cgroup limit 8, `max_threads` 8 |
| Version | 26.8, release channel default | 26.8.1.969 on every replica |
| Scaling | vertical autoscaling mode with both bounds at 32 GiB, idle scaling off | |

- **One version on every replica.** The small run's service always had one replica on a newer build, and its
  harness measured only replicas on 26.4. Here every replica qualifies. The shared scripts still select replicas
  by the prefix `26.4.`; this has to become a constant of the dataset (`dataset.json` carries
  `server.measure_version_prefix = "26.8."`).
- **Six pods, then three.** About five minutes after creation a probe listed six pods in two groups of three
  that had started about a minute apart. By 13:47 UTC only the three pods above answered, and the three source
  inserts (13:38 to 13:43) had run on exactly these three. The other three had the longer uptime, which puts
  their start before the creation of the service. Every statement of this stage ran on the three pods above.

### Settings that matter

The service's own defaults, read over a connection that sends no settings
(`raw/config/service_default_settings.txt`), next to what the benchmark sends.

| Setting | Service default | Sent by the benchmark | Why it matters |
|---|---|---|---|
| `parallel_distributed_insert_select` | 2 | 0 on every `INSERT ... SELECT` | With 2 and three replicas, an `INSERT ... SELECT` between local tables runs once per replica and writes every row three times (found in the small run) |
| `enable_parallel_replicas`, `max_parallel_replicas` | 0, 100 | 0, 1 on every statement | One query runs on one replica (D17). The harness also rejects a run that the replica asked did not execute alone |
| `use_query_cache` | 0 | 0 | No stored results (D7) |
| `use_query_condition_cache` | 1 | not sent | The condition cache stays on (D7); 102 MiB per replica |
| `use_skip_indexes_on_data_read` | 1 | 0 | Indexes are evaluated before reading, for both representations (D12) |
| `query_plan_direct_read_from_text_index` | 1 | not sent | A count over a text-index condition is answered from the index alone on this version (seen in the plan of the scratch check) |
| `max_threads`, `max_insert_threads` | 8, 4 | loads set `max_insert_threads = 8` | |
| `max_memory_usage` | 0 (no per-query limit) | not sent | Aggregation spills to disk above 16 GiB (`max_bytes_before_external_group_by`) |
| `async_insert` | 1 | to be set explicitly by the ingestion test | An `INSERT` with data is buffered by the server unless the statement says otherwise |
| `enable_filesystem_cache`, `enable_filesystem_cache_on_write_operations` | 0, 0 | not sent | The cache on the replica's local disk is not used (next section) |
| `compatibility` | 26.8 | not sent | |
| MergeTree: `index_granularity`, `min_bytes_for_wide_part`, `max_bytes_to_merge_at_max_space_in_pool` | 8,192; 1 GiB; 150 GiB | | Parts below 1 GiB are compact parts; a table of some tens of GiB can be merged into one part |

### Read path: distributed cache and userspace page cache (differs from the small run)

The service of the small run read table data through a cache on each replica's local disk (439 GiB, filled on
write), and "cold" there means that this cache and every in-memory cache were emptied after a restart.
**This service does not use the local disk cache.** Its profile sets `enable_filesystem_cache = 0`; the server
settings `enable_read_through_distributed_cache = 1` and `enable_write_through_distributed_cache = 1` send reads
and writes through the region's distributed cache, and `use_page_cache_with_distributed_cache = 1` puts the
server's userspace page cache (memory of the replica, at most 27 GiB of the 32, shrinking when queries need the
memory) in front of it. After the load of 42 GB the local disk cache held 1 MiB.

- The distributed cache is a fleet outside the service: the replica that answered knows a set of cache servers
  in each availability zone and reads only from those of its own zone
  (`distributed_cache_read_only_from_current_az = 1`). The fleet is shared with other services.
- No statement of this stage made a request to object storage itself: table data reached the replica from the
  cache servers or from its own page cache (`sql/00_read_path_record.sql`,
  `raw/config/read_path_of_stage1_statements.txt`). The cache servers, in turn, had only about half of it. Of the
  114.2 GB that the inspection statements received from them, they fetched 57.3 GB from object storage at that
  moment. The three heaviest statements each received 16.5 to 17.4 GB, of which the cache servers fetched 11.3 to
  14.3 GB from object storage; they ran at 13:58, 14:14 and 14:16 UTC, each a few minutes after merges had
  rewritten most of the table (13:44 to 13:50 and 14:11). One statement of the same weight in between (14:00)
  received 11.4 GB, all of it out of the fleet's cache.

**Probe** (`runs/large/read_path_probe.py`; result `raw/config/read_path_probe.json`; 14:34 UTC, replica
`4fh94bn`, no other query on the service). One statement that reads one whole column of the source table,
`SELECT sum(cityHash64(SpanId)) FROM otel.otel_logs` (1,020,462,846 rows, 2.19 GB compressed), run six times:

| Step | Page cache before | Wall time | Page cache hits / misses | Received from cache servers | Requests to object storage by the replica |
|---|---|---|---|---|---|
| 1. The replica as found | 20.1 GiB | 4.47 s | 343 / 2,094 | 2.19 GB; the cache servers had 1.84 GB of it and fetched 0.44 GB from object storage | 0 |
| 2. The same again | 22.2 GiB | 2.73 s | 2,183 / 0 | 0 | 0 |
| 3. After `SYSTEM DROP PAGE CACHE` | empty | 2.31 s | 120 / 2,093 | 2.19 GB, all of it out of their cache | 0 |
| 4. The same again | 2.0 GiB | 1.78 s | 2,207 / 0 | 0 | 0 |
| 5. After `SYSTEM DROP PAGE CACHE`, with `force_read_through_distributed_cache = 0` | empty | 7.38 s | 0 / 0 | 0 | 2,117 GET, 2.19 GB |
| 6. The same again | 8 MiB | 5.95 s | 0 / 0 | 0 | 2,117 GET, 2.19 GB |

What the probe shows:

- Table data has three sources on this service: the replica's page cache, the cache fleet, and object storage.
  For this statement, which needs 13 to 17 CPU seconds on 8 threads whatever the source, they cost 1.8 to 2.7 s,
  2.3 s and 5.9 to 7.4 s of wall time.
- `SYSTEM DROP PAGE CACHE` is accepted and empties the page cache. The next read fills it again from the fleet.
- With `force_read_through_distributed_cache = 0` the replica reads from object storage itself. The page cache is
  neither used nor filled, so a repetition reads everything from object storage again. No restart and no drop is
  needed to make such a read "not cached".
- The fleet does not necessarily hold what the service wrote. In step 1 a fifth of the column had to be fetched
  from object storage by the cache servers, fifty minutes after the load and 23 minutes after the last merge of the
  table. The part log says the same about writing (`raw/load/06_writes_and_merges_through_the_cache_servers.txt`):
  inserts and merges write to object storage through the cache servers (40.2 GB by the inserts, 156.8 GB by the
  merges), yet when merges read parts through the fleet, most of them parts written seconds before, the cache
  servers had 36% of the bytes and fetched 64% from object storage. Reading puts data into the fleet; writing
  does so only in part. The state of the fleet is outside the control of the benchmark and has to be recorded
  for every run instead.

Consequences for the later stages (to be decided there, not decided here):

- A restart empties the page cache, because it is memory of the server process, and `SYSTEM DROP PAGE CACHE` is
  among the statements the harness already runs. Neither touches the fleet. The first run after a restart is
  therefore served by the fleet where the fleet has the data and by object storage through the fleet where it
  has not. That is "cold for the replica", not the cold of the small run (everything fetched from object
  storage), and for a statement like the one of the probe it is close to hot (2.3 s against 1.8 s).
- `SYSTEM DROP DISTRIBUTED CACHE` exists, but the fleet is shared, and the small run deliberately did not use the
  statement. It was not run here and should not be without the requester's agreement.
- `force_read_through_distributed_cache = 0` on the measured statement is the one state found here that is both
  "nothing cached" in the sense of the small run and repeatable without touching anything outside the service.
  It is also a read path this service does not take by default, so its times describe object storage and not
  what a user of this service sees after a restart.
- Proposal: run 1 of every query is measured after a restart and the clearing of the caches, as in the small
  run, with `force_read_through_distributed_cache = 0`, and is reported as cold; runs 2 to 5 use the service's
  default read path, and hot is defined as in the small run. One further run on the default path directly after
  a restart ("cold for the replica") would show what the fleet changes; it is optional and would be reported
  separately. For every run the harness records the bytes read through the page cache, out of the fleet's
  cache, by the fleet from object storage and by the replica from object storage.
- The page cache is smaller than the tables are likely to be (scratch sample, extrapolated: about 22 GB for the
  structured table and about 47 GB for the unstructured one, text indexes included), and it gives way to query
  memory. A hot run of a query that reads most of the unstructured table cannot be served from memory alone; the
  rest comes from the fleet. That is what hot means on this service.
- The harness's record of the cache state before a run reads `system.filesystem_cache`, and its check that a cold
  run fetched from object storage reads the counters of the local disk cache. Both need the counterparts of this
  read path (`PageCacheBytes`, `PageCacheHits`, `PageCacheMisses`, `PageCacheReadBytes`,
  `DistrCacheReceivedDataPacketsBytes`, `DistrCacheServerCachedReadBufferCacheReadBytes`,
  `DistrCacheServerCachedReadBufferObjectStorageReadBytes`, `ReadBufferFromS3Bytes`, `S3GetObject`).

## Step 0: the source table (2026-12-04, 13:36 to 13:43 UTC, before this stage)

- The source is a set of ClickHouse Native files compressed with zstd, one per ten minutes of 2025-09-23 (UTC),
  with the 16 columns of the OpenTelemetry collector's log table. The first three files were used:

  | File | Time covered | Bytes | Rows |
  |---|---|---|---|
  | `1758585600.native.zst` | 00:00 to 00:10 | 9,723,392,740 | 329,081,043 |
  | `1758586200.native.zst` | 00:10 to 00:20 | 10,187,579,160 | 349,153,910 |
  | `1758586800.native.zst` | 00:20 to 00:30 | 10,051,622,137 | 342,227,893 |

- The bucket is private. The files were fetched to the client VM with time-limited links, so neither the service
  nor the VM was given credentials for the bucket. They stay on the VM until the run is finished.
- `runs/large/load_source.sh` sent each file as the body of one HTTP `INSERT INTO otel.otel_logs SELECT * FROM
  input(...) FORMAT Native` with `Content-Encoding: zstd`: same columns, same types, nothing derived
  (`sql/00_source_table.sql`; the table is not sorted, `ORDER BY tuple()`). The three statements ran at the same
  time, one on each replica, with `parallel_distributed_insert_select = 0`, `insert_deduplicate = 0` and
  `max_insert_threads = 8`.
- Record from the service's query log (`raw/load/03_source_inserts_in_query_log.txt`, `raw/load/load_source.log`):
  283 s, 302 s and 292 s; 3.6 GiB peak memory and 658 to 708 CPU seconds each; 708.6 GB of uncompressed Native
  data written in total.
- After the load: 1,020,462,846 rows, the sum of the three files; 42.26 GB compressed and 724.99 GB
  uncompressed. `ResourceAttributes` is 39% of the compressed size and 54% of the uncompressed size (16.5 GB,
  393.9 GB); `LogAttributes` 9.8 GB, `Body` 6.9 GB (`raw/source_inspection/08_source_column_sizes.txt`).
- Parts (`raw/load/05_parts_of_the_source_table.txt`, `07_largest_merges.txt`): 14 at 13:52 UTC, five since
  14:11 UTC: one of 31.0 GiB with 830.0 million rows, one of 8.3 GiB with 189.5 million rows and three of about
  20 MiB. The merge that produced the largest part ran for 25 minutes on one replica with 1.0 GiB of memory.
  That is the order of time a final merge of a benchmark table will take.
- Every benchmark table will be derived from this table inside the service, never from the files again.

## Phase 2: the source data

Inspection SQL: `runs/large/sql/00_source_inspection.sql`. Results: `runs/large/raw/source_inspection/`. All
figures below are for the dataset, that is the records with `Timestamp` below the cut T, unless they say "sample
minute" (00:13:00 to 00:14:00, 34.4 million rows).

**Size and cut**

- The table spans 2025-09-23 00:00:00.000000000 to 00:29:59.999999721 UTC: 329.1, 349.2 and 342.2 million rows
  in its three ten-minute blocks. 92.5% of the timestamps carry sub-millisecond digits and 89.8% sub-microsecond
  digits, so the nanosecond precision of the column is used.
- Rows per second: minimum 460,735, median 564,445, maximum 718,711, mean 566,882. There is no quiet second.
- **T = 2025-09-23 00:29:24 UTC.** It is the last whole second at which the count from the start stays under
  one billion: **999,979,001 rows** have `Timestamp < T`; one second more would give 1,000,569,130. The last
  timestamp of the dataset is 00:29:23.999998226. The dataset covers 1,764 seconds; 20,483,845 rows of the table
  are after the cut and are not used.

**Where the volume comes from**

- The `checkout` service writes its own clock into every record. In one sample minute those clocks show eleven
  different dates, 2025-09-19 to 2025-09-29, all at 00:13 (`30_original_dates`). The source dataset is therefore
  the same half hour of eleven original days laid over one another on one date. That explains the density
  (the small run has 394 rows per second, this one 566,882) and why the timestamps in message bodies do not match
  the `Timestamp` column.
- 17 values of `ServiceName` (one of them empty). Five services hold 89.7% of the rows: `cart` 42.9%, `frontend`
  29.2%, `email` 8.9%, `recommendation` 5.1%, `payment` 3.7%. The services that dominated the small run
  (`product-catalog`, `frontend-proxy`, `load-generator`) are marginal or absent here: **there is no
  `frontend-proxy`**, `load-generator` has 261 rows.
- The empty service name (651,765 rows) is the cluster's own logging: system pods of six namespaces and the
  observability stack that collected the data.

**Severity, traces, Kubernetes**

- `SeverityText`: `info` 676,835,153, `information` 140,694,804, `error` 122,844,306, `trace` 58,330,313, `warn`
  1,264,704, `fatal` 9,721. Never empty. Raw values are kept as they are. 12.3% of the rows are errors (0.29% in
  the small run).
- `TraceId` is present on 270,435,817 rows (27.0%), always 32 hexadecimal characters; about 117.5 million distinct
  values (estimate). Nine of the 17 services never carry one, among them `email`, `shipping` and `checkout`.
- Namespace: `otel-demo` on 97.29% of the rows; empty on 27,053,506 rows (2.71%), all of them `frontend` errors
  that arrive without Kubernetes attributes; five system namespaces share 21,209 rows. 28 distinct node values
  and 1,056 distinct pod values, the empty value included. Pod names have up to 60 characters.

**The incident is everywhere**

- Errors per minute stay between 3.1 and 5.8 million in every one of the 29 minutes, and between 1.96 and 2.24
  million bodies per minute contain "cache full" (`09_rows_per_minute`). There is no period before or after the
  incident in this half hour, so no window can be placed on its onset.
- "cache full" (case-insensitive) is in 61,267,445 bodies, 6.13% of the dataset: `frontend` errors 54,409,334
  (7,771,181 traces; 38,866,985 of the rows have no trace id) and `payment` errors 6,858,111 (as many traces).
  Every row that has both tokens also has the phrase. In the small run the phrase is in 0.21% of the rows.
- Other failure messages of the same checkout path, for comparison (sample minute): "convert price" 3.1% of the
  rows, "reading from server" 2.3%, "connection refused" 0.22% (21,742 rows with a trace id, 10,872 traces).

**Message bodies and the positional fields**

- Bodies: no newline, no carriage return, no NUL byte and no invalid UTF-8 in any of the 999,979,001 bodies.
  150,346,328 contain a double quote (15.0%), 84,583,882 a tab (8.5%), 32,122,842 a backslash (3.2%).
  318,324,722 start with a space (31.8%, console output of `cart` and stack traces), none ends with one;
  141,584 are empty. Longest 1,826 bytes, mean 83.2, median 59, 99th percentile 347. Bodies are much shorter than
  in the small run (mean 284).
- No value of `ServiceName`, `SeverityText`, `TraceId`, namespace, node or pod contains whitespace, a double
  quote or a backslash, and none is the single character `-`. The same holds for every value of the six
  attributes proposed below (`19_candidate_field_values` lists all of them).
- Exact duplicates on (Timestamp, ServiceName, Body, TraceId): 341, 361 and 321 rows in three sample minutes,
  about 0.001% (the small run: 1.7%). They are console lines printed twice in the same nanosecond. An exact count
  over a billion rows does not fit in the memory of one replica and was not attempted.

**What is not in this data**

- The six HTTP fields of the small run came from the access log of `frontend-proxy`, 20.8% of its rows. Here
  an HTTP request line is in 15,051,062 bodies, **1.51% of the dataset**, and they show three combinations in
  all: `quote` `POST /getquote` 200 (12,984,663), `email` `POST /send_order_confirmation` 500 (1,262,390) and
  200 (804,009) (`17_http_access_lines`). A user agent exists only as an attribute of 15,202 health-check records
  of the observability stack, with one value. There is no `url.path` and no `user_agent.original` attribute.
- As in the small run: one deployed version per service that matters and one real environment, so no version or
  environment comparison is proposed.

**Attributes that this data has in volume** (`18_candidate_fields_by_service`, `19_candidate_field_values`,
`20_payment_amounts`)

| Attribute | Service | Rows | Share of the service | Share of the dataset | Values |
|---|---|---|---|---|---|
| `code`, or `error.code` where `code` is absent (never both) | `frontend` | 54,918,372 | 18.79% | 5.49% | 13: 54,802,348; 14: 73,578; 8: 38,222; 1: 4,138; 2: 86 |
| `cardType` | `payment` | 3,892,466 | 10.45% | 0.39% | mastercard 3,707,084; visa 185,382 |
| `loyalty_level` | `payment` | 3,892,466 (the same rows) | 10.45% | 0.39% | bronze 974,664; platinum 973,614; silver 972,844; gold 971,344 |
| `amount.units.low`, `amount.nanos` | `payment` | 1,496,372 | 38.4% of the rows with a card type | 0.15% | 40.99 to 120,377.40 dollars, median about 1,250 |
| `productId` | `cart` | 48,804,044 | 11.39% | 4.88% | ten products, 4.88 million rows each |
| `quantity` | `cart` | 48,804,044 (the same rows) | 11.39% | 4.88% | 1, 2, 3, 4, 5 and 10: 8.13 million each; 6 to 9: about 4,600 each |

- The rows with a card type are the "Transaction complete." records of `payment`. Each payment is logged twice,
  once as a console line and once as an OpenTelemetry record with a trace id; 61.6% of these records have no
  amount (the amount of the request was not a number).
- 107,614,882 rows (10.76%) carry at least one of the six attributes. No row carries attributes of two services.

## Decisions for this run

Two kinds of decision are kept apart: those the requester made, and those the engineer running the benchmark
made and reported to the requester. Any of the second kind can be reversed by the requester; what each would
change is said with the decision.

| Decision | Made by | Where it is recorded |
|---|---|---|
| LD1. Q7 to Q9 use equivalent fields of this data | the requester | below |
| LD2. The dataset is the first 29 minutes of the data, complete | the requester | below |
| LD3. Card data is rewritten when the base snapshot is filled | the engineer | below |
| LD4. The presence predicates of Q7 to Q9 | the engineer | below |
| LD5. Q5 keeps the phrase `cache full` | the engineer | below |
| LD6. What "cold" means on this service | the engineer | below |
| LD7. The design is carried over, two points are tested; revised: a bloom filter on the trace id stays | the engineer | below, and "The two design points of LD7" |
| LD8. The ingestion measurement runs on a second service; amended: the two thread limits are switched off for its statements | the engineer | "Ingestion measurement", "The decision (LD8)" and "The protocol of the second attempt" |
| The check of run 1 is stated by size, without the number of packets; one stored record evaluated again, nothing measured again | the engineer | "The check of run 1, restated after the 12 GiB session" |
| The baseline stays as measured under the defaults of the service; a control session measures three queries with the thread limit switched off | the engineer | "Threads: what the server gave each run" |

### Decisions of the requester (LD1 and LD2)

Both were made by the requester on 2026-12-04, on the numbers of Phase 2, before anything was built.

**LD1. Q7 to Q9 use equivalent fields of this data, not the HTTP fields ("Equivalent fields").**

- Why a decision was needed. Six of the 14 columns of the small run, and its queries Q7 to Q9, come from the
  access log of a proxy. This data has no proxy access log: an HTTP method, path and status can be read from
  1.51% of the rows, in three combinations, and no application record carries a user agent (Phase 2, "What is
  not in this data"). The request for this run asks to be told when queries have to change because their
  columns are not present.
- Decision. The six HTTP columns are replaced by six fields that this data has in volume: the gRPC status code
  of `frontend` errors; card type, loyalty level and amount of `payment` records; product and quantity of `cart`
  operations. The three query shapes are kept: a count over time by a code (Q7), exact percentiles of a number
  over time by a category under an equality filter (Q8), and a top list by a string with counts, thresholds, a
  mean and a sum (Q9).
- Offered and not chosen: keeping the six HTTP columns and filling them from the 15.1 million bodies that
  contain a request line. The columns would be empty on 98.5% of the rows, Q7 would count two status values of
  two services, Q9 would rank two paths, and Q8 would have no user agent to filter on, because the only user
  agent in this data belongs to 15,202 health checks of the observability stack. It was not worked out further.

**LD2. The dataset is the first 29 minutes of the data, complete ("First 29 minutes").**

- Why a decision was needed. The request limits the run to one billion rows. This data has about 570,000
  records per second (mean 566,882), so one billion rows are 29 minutes and 24 seconds of it, where the small
  run covers 48 hours.
- Decision. Every record from 00:00:00 up to T, contiguous and unsampled, with the windows and time buckets of
  the queries scaled down to seconds. T = 2025-09-23 00:29:24 UTC; 999,979,001 rows (Phase 2, "Size and cut").

### Decisions of the engineer running the benchmark (LD3 to LD7; LD8 is with the ingestion measurement)

Stage 1 ended with open points ("Open points" below) and one question that had to be answered before any table
was built ("Publication concerns"). LD3 to LD7 answer them. Each was decided by the engineer running the
benchmark and reported to the requester on 2026-12-04; none of them is a decision of the requester. They were
made before stage 2 built anything, and what stage 2 did with them is in "Phase 3" below.

**LD3. Card data is rewritten when the base snapshot is filled.**
Decided by: the engineer running the benchmark, reported to the requester on 2026-12-04.

- Why a decision was needed. 9.8 million bodies of `payment` ("Charge request received.") hold a full card
  number with verification code and expiry date. Every number passes the check digit test of real card numbers,
  and there are of the order of ten million distinct ones, so some of them must be assumed to be numbers that
  exist ("Publication concerns"). The benchmark tables keep the body, and so would everything exported from
  them: the files of the ingestion test and a dataset for reproduction. The tables have to be derived from data
  that can be passed on, so this had to be settled before they were built.
  *Added 2026-12-08: the numbers are made up by the load generator of the demo shop, and on 2026-12-06 the
  requester stated that none of the data is real. A made-up number that is well-formed can still be equal to a
  number that exists. That is all "numbers that exist" means here, and it is why the numbers were replaced.*
- Decision. The rewrite is part of the statement that fills the base snapshot (`sql/01_base_snapshot.sql`), so
  every table of the run has it:
  1. A number that the publication scan's pattern for card numbers finds in a body, and that passes the check
     digit test, is replaced digit for digit. The new digits come from a hash of the row's `Timestamp` and
     `TraceId` and of the position of the number in the body. Nothing of the old number goes into them. The
     number of digits and the separators stay, and the last digit is set so that the new number fails the check
     digit test.
  2. The verification code of a payment request is replaced by a number with the same number of digits, from
     a hash of the same two values.
  3. The expiry date stays: a month and a year say nothing without the number.
- Why this form. Lengths are kept and digits stay digits of the same randomness, so the size of the body column
  and what a query reads are not shifted in favour of either table. The new digits do not depend on the old
  ones, so they carry no information about them. The expression is deterministic: whoever rebuilds the snapshot
  from the source with this file gets the same bytes.
- What it does not change. The number of rows, the length of every body, the 13 other columns, and every body
  without such a number. No result of the ten queries reads the digits that change.
- Offered by stage 1 and not chosen: keeping the card data, as the small dataset was published with its bodies
  verbatim; leaving the records out, which changes the row count or moves the cut.
- What stays as it is. The source table and the source files still hold the card data, in bodies and in
  attributes; a publication of the source is a separate question. The last four digits of the card that
  "Transaction complete." records name, the e-mail addresses and the names of the source environment are not
  touched: the small dataset was published with all three.

**LD4. The presence predicates of Q7 to Q9 are adopted as proposed.**
Decided by: the engineer running the benchmark, reported to the requester on 2026-12-04.

- Q7 counts the `frontend` records that have a status code, Q8 the `gold` payments that have an amount, Q9 the
  `cart` records that have a product. Without the predicate each query is dominated by one group that stands for
  "no value" ("The ten queries" below has both variants and their result sizes). It is a change to the logic of
  three queries beyond LD1, which is why it is listed as a decision.

**LD5. Q5 keeps the phrase `cache full`.**
Decided by: the engineer running the benchmark, reported to the requester on 2026-12-04.

- It is the phrase of the small run and the incident both datasets contain. Here it matches 6.14% of the rows
  of its window where the small run matches 0.21%; the difference is stated with the result, not hidden by
  choosing a rarer phrase.

**LD6. What "cold" means on this service.**
Decided by: the engineer running the benchmark, reported to the requester on 2026-12-04.

- Six runs per group, as in the small run. Run 1 follows a restart and the clearing of the caches and is sent
  with `force_read_through_distributed_cache = 0`, so that table data comes from object storage and nothing is
  cached: this run is "cold". Runs 2 to 5 use the service's default read path; "hot" is the fastest of them, as
  in the small run. Run 2 and run 6 are each the first run on the default read path on a replica whose page
  cache is empty; they are reported separately, because they show what the regional cache fleet changes.
- `SYSTEM DROP DISTRIBUTED CACHE` is never run: the fleet is shared with other services.
- The reasons are in Phase 1, "Read path". The harness is adapted in a later stage; this stage timed nothing
  under this protocol.

**LD7. The design of the structured table is carried over, and two points are tested on the full table.**
Decided by: the engineer running the benchmark, reported to the requester on 2026-12-04.

- Sort key, codecs and the text index on the body are those the small run chose by experiment on its own data.
  They are carried over to this data and reported as carried over, not as derived again. The unstructured table
  is the small run's design unchanged.
- Two points are tested on the full structured table, because only the best structured table is to be shown
  (D5 of the small run): (a) an index on `TraceId` for Q10, kept only if Q10 is clearly faster hot and
  cold-like; (b) whether each of the two `minmax` indexes reduces the granules or the time of its query, and
  one that does nothing is dropped. The tests have a time box of one hour.
- Both tables are measured as one part each, as in the small run.
- Outcome of the tests (stage 2, "The two design points of LD7"): under the rule as written no index on
  `TraceId` was kept, because no candidate made Q10 faster in the hot runs, and both `minmax` indexes are
  kept, because each reduces the granules of its query.
- **LD7 (a) revised: the structured table keeps a bloom filter on the trace id**,
  `INDEX idx_trace_id TraceId TYPE bloom_filter(0.01) GRANULARITY 1`. Decided by: the engineer running the
  benchmark, 2026-12-04, on the figures of the test, replacing the rule as first written. Reason: the rule
  asked for a gain hot and cold-like, and hot cannot gain, because the query condition cache already reduces
  every hot run of Q10 to the same 7 granules with or without an index. The intent of the rule is the best
  structured table. The bloom filter halves the first run (cold-like 3.3 to 4.3 s against 5.2 to 7.6 s, first
  run on the default path about 750 ms against about 1,500 ms), costs nothing hot (10 ms against 9 ms) and
  takes 235 MiB. The text index with the array tokenizer is faster still on the first run (1.7 to 1.9 s) but
  slower hot in all three rounds (15 to 21 ms against 9 ms) and fifteen times the size (3.46 GiB), so it is not
  chosen: the chosen design must not be slower than the table without an index on either measure.
  `bloom_filter(0.001)` gave the same times at a larger size. A bloom filter is also the conventional index
  for trace lookups in log schemas.
- The design that is measured is therefore the carried-over one plus this index.

## Proposal of stage 1

What stage 2 would build and run. It applies LD1 and LD2 and copies the small run in everything else. Every
query below was run against the source table, and both table definitions and all ten query pairs were run on a
scratch copy of twelve seconds of the data, which was dropped afterwards ("Checks made"). Nothing here has been
built. The constants are in `runs/large/dataset.json`, the query pairs in `runs/large/queries/`. What still needs
a decision is collected under "Open points".

### Dataset and scaling

- **Rows.** Every record of `otel.otel_logs` with `Timestamp < '2025-09-23 00:29:24'`: 999,979,001 rows from
  00:00:00.000000000 to 00:29:23.999998226 UTC, 1,764 seconds. The 20,483,845 later rows stay in the source
  table, so every statement that reads it carries this filter.
- **Base snapshot.** `bench.logs_base`, the 14 typed columns below, `ORDER BY Timestamp`, filled once from the
  source table and compared with it by row count and fingerprint, as in the small run. Both benchmark tables are
  derived from it and never from the source table.
- **Scaling rule: every duration of the small run divided by 100.** The small run covers 172,800 seconds, this
  one 1,764, a ratio of 97.96. Windows of 47 hours, 24 hours, 5 hours, 1 hour and 15 minutes become 1,692, 864,
  180, 36 and 9 seconds; buckets of 15, 5, 10, 5 and 1 minutes become 9, 3, 6 and 3 seconds and 600
  milliseconds. The windows keep their positions: the offset of each from the beginning of the dataset is the
  small run's divided by 100, moved to the next whole second that is also a bucket boundary. Only the longest is
  placed differently, in the middle of the dataset with 36 seconds on either side. A query therefore reads about
  the same share of the dataset and returns the same number of time buckets as in the small run (188, 288, 282,
  288 and 60 for Q1, Q2, Q5, Q7 and Q8).
- Buckets are written `toStartOfInterval(Timestamp, INTERVAL 9 SECOND)` and so on. Intervals of seconds return
  `DateTime`, the one of 600 milliseconds returns `DateTime64(3)`; all are aligned to midnight, and every window
  starts and ends on a bucket boundary.

### The structured table: 14 columns

| # | Column | Type, codec | Source | In the place of | Rows with a value |
|---|---|---|---|---|---|
| 1 | `Timestamp` | `DateTime64(9, 'UTC')`, `Delta(8), ZSTD(1)` | column | | all |
| 2 | `ServiceName` | `LowCardinality(String)`, `ZSTD(1)` | column | | 999,327,236 (99.93%) |
| 3 | `SeverityText` | `LowCardinality(String)`, `ZSTD(1)` | column, raw values | | all |
| 4 | `TraceId` | `String`, `ZSTD(1)` | column | | 270,435,817 (27.04%) |
| 5 | `K8sNamespace` | `LowCardinality(String)`, `ZSTD(1)` | `ResourceAttributes['k8s.namespace.name']` | | 972,925,495 (97.29%) |
| 6 | `K8sNodeName` | `LowCardinality(String)`, `ZSTD(1)` | `ResourceAttributes['k8s.node.name']` | | 972,923,183 (97.29%) |
| 7 | `K8sPodName` | `LowCardinality(String)`, `ZSTD(1)` | `ResourceAttributes['k8s.pod.name']` | | 972,923,183 (97.29%) |
| 8 | `ProductId` | `LowCardinality(String)`, `ZSTD(1)` | `LogAttributes['productId']` | `UrlPath` | 48,804,044 (4.88%), all `cart` |
| 9 | `LoyaltyLevel` | `LowCardinality(String)`, `ZSTD(1)` | `LogAttributes['loyalty_level']` | `UserAgent` | 3,892,466 (0.39%), all `payment` |
| 10 | `CardType` | `LowCardinality(String)`, `ZSTD(1)` | `LogAttributes['cardType']` | `HttpMethod` | 3,892,466 (0.39%), the same rows |
| 11 | `GrpcStatusCode` | `UInt16`, `ZSTD(1)` | `LogAttributes['code']`, or `LogAttributes['error.code']` where `code` is absent | `HttpStatusCode` | 54,918,372 (5.49%), all `frontend` |
| 12 | `AmountCents` | `UInt32`, `T64, ZSTD(1)` | `LogAttributes['amount.units.low']` (dollars) and `LogAttributes['amount.nanos']`, as whole cents | `DurationMs` | 1,496,372 (0.15%), all `payment` |
| 13 | `Quantity` | `UInt64`, `T64, ZSTD(1)` | `LogAttributes['quantity']` | `BytesSent` | 48,804,044 (4.88%), the rows with a product |
| 14 | `Body` | `String`, `ZSTD(6)` | column, unchanged | | 999,837,417 (99.99%) |

- The exact expressions are in `dataset.json` (`structured_columns`). The three numbers are
  `toUInt16OrZero(if(LogAttributes['code'] != '', LogAttributes['code'], LogAttributes['error.code']))`,
  `toUInt32(100 * toUInt64OrZero(LogAttributes['amount.units.low']) + intDiv(toUInt64OrZero(LogAttributes['amount.nanos']) + 5000000, 10000000))`
  and `toUInt64OrZero(LogAttributes['quantity'])`.
- As in the small run, the empty string and 0 mean "absent". No value collides with that: the status codes are
  1, 2, 8, 13 and 14, the amounts start at 40.99 dollars, the quantities are 1 to 10.
- Each replacement keeps the type and the role of the column it stands for: a string to group by (`UrlPath`,
  `ProductId`), a string with few values to filter on (`UserAgent`, `LoyaltyLevel`), a small category to group by
  (`HttpMethod`, `CardType`), a status code (`UInt16`), a measure for percentiles (`UInt32`) and a counter to sum
  (`UInt64`).
- Sort key, codecs and indexes are those the small run arrived at by experiment, carried over as the starting
  point: `ORDER BY (ServiceName, SeverityText, Timestamp)`; a text index on `Body`,
  `text(tokenizer = splitByNonAlpha, preprocessor = lower(Body))`; `minmax` indexes on `AmountCents` and
  `GrpcStatusCode`, where the small run has them on `DurationMs` and `HttpStatusCode`. Whether they are also the
  best choice for this data is an open point.
- The unstructured table is the small run's: `Timestamp DateTime64(9, 'UTC')`, `Line String`, a text index on
  `Line` with the same tokenizer and preprocessor, `ORDER BY Timestamp`.

### The log line

```
severity service namespace node pod trace_id card_type grpc_status amount_cents quantity product_id "loyalty level" <body>
```

- The grammar of the small run, unchanged: twelve fields identified by position only, an absent value written
  `-`, bare tokens escaped so that they never contain whitespace, the twelfth field in double quotes, then the
  body verbatim. Fields 7 to 12 are the six replacement fields in the positions of the fields they replace.
  The loyalty level keeps the quoted position of the user agent although its values contain no space, so that
  the regular expressions of the small run's queries carry over unchanged.
- Examples (`raw/proposal_checks/line_examples.txt`; node names shortened here):

  ```
  information cart otel-demo <node> cart-55c98466b-2cj7d 163479f6bce94977ba7fb78cda3cdbac - - - 1 OLJCESPC7Z - AddItemAsync called with userId={userId}, productId={productId}, quantity={quantity}
  info payment otel-demo <node> payment-86748d5c74-llx8w c65b9cf77f1ada05418fb1d5c9cdda0d mastercard - 45541 - - "bronze" Transaction complete.
  info payment otel-demo <node> payment-599bb59877-5sjzf f0224a462d84c82afe87cb959d3bf036 mastercard - - - - "gold" Transaction complete.
  error frontend - - - 1f0f44773bcd7d8f16cabf4c76a5a7d4 - 13 - - - - <body>
  ```

- The line is longer than its body. In the 9 second window the mean line has 200.3 bytes, of which 116.4 are the
  twelve fields (node name, pod name and trace id are most of it); the longest line has 1,537 bytes. The mean
  body of this dataset has 83 bytes, that of the small run 284.

### The five windows (UTC, half-open, all on 2025-09-23)

| Name | From | To | Rows | Share of the dataset | Window of the small run, its share |
|---|---|---|---|---|---|
| W1692s | 00:00:36 | 00:28:48 | 957,918,756 | 95.79% | W47, 97.91% |
| W864s | 00:12:54 | 00:27:18 | 497,946,811 | 49.80% | W24, 48.92% |
| W180s | 00:12:18 | 00:15:18 | 104,832,868 | 10.48% | W5, 9.65% |
| W36s | 00:13:30 | 00:14:06 | 20,576,099 | 2.06% | W1, 1.89% |
| W9s | 00:13:30 | 00:13:39 | 4,999,935 | 0.50% | W15m, 0.47% |

Row counts: `raw/source_inspection/25_window_row_counts.txt`. In the small run W5 is the incident. Here the
incident fills the whole half hour, so W180s is simply the same position.

### The ten queries

Result sizes are those of the proposed query run on the source table (`sql/00_proposal_checks.sql`,
`raw/proposal_checks/`). The last column is the result size of the small run's query.

| | Question | Window, bucket | Filters and literals | Result on the source table | Small run |
|---|---|---|---|---|---|
| Q1 | How much does each service log over time? | W1692s, 9 s | none | 3,068 rows: 188 buckets, 17 services | 3,572 |
| Q2 | How does the severity mix change over time? | W864s, 3 s | none | 1,468 rows: 288 buckets, five severities in each and `fatal` in 28 | 1,369 |
| Q3 | Which services have the highest error rate? | W864s | none | 17 rows; `payment` 39.10%, `frontend` 36.22%, `email` 2.85% | 19 |
| Q4 | Which pods and nodes produced the errors and warnings in three minutes of the incident? | W180s | namespace `otel-demo`; severity `error` or `warn` | the top 20 of 545 groups (18 `frontend` pods, 2 `payment` pods; 129,950 to 259,920 errors each); 11,111,956 rows match | 9 |
| Q5 | Where and when does "cache full" appear in log bodies, and how many traces does it touch? | W1692s, 6 s | phrase `cache full`, case-insensitive | 564 rows: 282 buckets for `frontend` and for `payment`; 58,851,592 rows match, 6.14% of the window | 48 |
| Q6 | Show the latest error lines from one payment pod | W9s | service `payment`; severity `error`; pod `payment-86748d5c74-llx8w` | the newest 100 of 8,726 rows, 48 of them with a trace id | 100 |
| Q7 | How do the gRPC status codes of failed frontend calls change over time? | W864s, 3 s | service `frontend`; a status code is present | 599 rows: codes 13 and 14 in all 288 buckets, 8 in 17, 1 in 6; 27,891,998 rows match | 864 |
| Q8 | What are the p50, p95 and p99 payment amounts per 600 milliseconds, by card type, for gold members? | W36s, 600 ms | service `payment`; loyalty level `gold`; an amount is present | 106 rows: `mastercard` in all 60 buckets (75 to 155 payments each), `visa` in 46 (1 to 22 each); 7,185 rows match | 120 |
| Q9 | Which products are added to carts most often in bulk, and how many items in total? | W1692s | service `cart`; a product is present | 10 rows, one per product, 4.68 to 4.69 million additions each; 46,842,184 rows match; 195,232,808 items | 15 |
| Q10 | Show every log line of one trace across services | W864s | trace id `00480495dbe6561dc1e5474c155811a6` | 13 rows of `frontend`, `cart`, `currency`, `quote` and `payment` within 250 milliseconds | 14 |

- **Q1 to Q6 and Q10** are the small run's statements with the new windows, buckets and literals. The literals
  were chosen from the data: the pod of Q6 is the `payment` pod with the most error rows in its window, about
  half of them with a trace id (`29_payment_error_pods`); the trace of Q10 is the first, in the order of the
  ids, of the traces with errors that span five services in ten seconds of the window (`28_trace_candidates`).
  Its id also occurs in
  the body of four records that do not belong to it (17 records mention it, 13 have it as their trace id), so a
  search for the token alone would return the wrong rows (`q10_trace_id_elsewhere`).
- **Q7 to Q9** keep their shape and change their service, fields and one more thing: each has a predicate that
  the field is present. In the small run every record of `frontend-proxy` is an access log line, so
  `ServiceName = 'frontend-proxy'` selects exactly the records that carry the fields. Here the fields are on a
  part of their service: a status code on 18.79% of the `frontend` rows, a product on 11.39% of the `cart` rows,
  an amount on 38.4% of the completed payments. Without the predicate the records without the field enter the
  result and dominate it (`q07_every_frontend_record`, `q08_every_gold_record`, `q09_every_cart_record`):

  | | With the predicate (proposed) | Without it |
  |---|---|---|
  | Q7 | 599 rows over 27,891,998 records | 887 rows; a group "status 0" in every bucket, 119,550,086 records in all |
  | Q8 | 106 rows over 7,185 records | 111 rows over 19,082 records; the median is 0 in 68 of them, among them all 60 of `mastercard` |
  | Q9 | 10 rows over 46,842,184 records | 11 rows; a group without product of 364,451,364 records, all its figures 0 |

- The three pairs, as proposed:

  Q7

  ```sql
  -- structured
  SELECT
      toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
      GrpcStatusCode AS status_code,
      count() AS logs
  FROM bench.logs_structured
  WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
    AND ServiceName = 'frontend'
    AND GrpcStatusCode != 0
  GROUP BY bucket, status_code
  ORDER BY bucket, status_code

  -- unstructured
  SELECT
      toStartOfInterval(Timestamp, INTERVAL 3 SECOND) AS bucket,
      toUInt16OrZero(extract(Line, '^(?:\\S+ ){7}(\\S+)')) AS status_code,
      count() AS logs
  FROM bench.logs_unstructured
  WHERE Timestamp >= '2025-09-23 00:12:54' AND Timestamp < '2025-09-23 00:27:18'
    AND hasAllTokens(Line, 'frontend')
    AND match(Line, '^\\S+ frontend (?:\\S+ ){5}\\d+ ')
  GROUP BY bucket, status_code
  ORDER BY bucket, status_code
  ```

  Q8

  ```sql
  -- structured
  SELECT
      toStartOfInterval(Timestamp, INTERVAL 600 MILLISECOND) AS bucket,
      CardType AS card_type,
      count() AS payments,
      quantilesExact(0.5, 0.95, 0.99)(AmountCents) AS p50_p95_p99_cents
  FROM bench.logs_structured
  WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:14:06'
    AND ServiceName = 'payment'
    AND LoyaltyLevel = 'gold'
    AND AmountCents > 0
  GROUP BY bucket, card_type
  ORDER BY bucket, card_type

  -- unstructured
  WITH extractGroups(Line, '^\\S+ payment (?:\\S+ ){4}(\\S+) \\S+ (\\d+) \\S+ \\S+ "gold" ') AS f
  SELECT
      toStartOfInterval(Timestamp, INTERVAL 600 MILLISECOND) AS bucket,
      if(f[1] = '-', '', f[1]) AS card_type,
      count() AS payments,
      quantilesExact(0.5, 0.95, 0.99)(toUInt32OrZero(f[2])) AS p50_p95_p99_cents
  FROM bench.logs_unstructured
  WHERE Timestamp >= '2025-09-23 00:13:30' AND Timestamp < '2025-09-23 00:14:06'
    AND match(Line, '^\\S+ payment (?:\\S+ ){6}\\d+ \\S+ \\S+ "gold" ')
  GROUP BY bucket, card_type
  ORDER BY bucket, card_type
  ```

  Q9

  ```sql
  -- structured
  SELECT
      ProductId AS product,
      count() AS additions,
      countIf(Quantity >= 5) AS quantity_5_or_more,
      countIf(Quantity >= 10) AS quantity_10_or_more,
      round(avg(Quantity), 2) AS avg_quantity,
      sum(Quantity) AS items
  FROM bench.logs_structured
  WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
    AND ServiceName = 'cart'
    AND ProductId != ''
  GROUP BY product
  ORDER BY quantity_5_or_more DESC, additions DESC, product
  LIMIT 15

  -- unstructured
  WITH extractGroups(Line, '^\\S+ cart (?:\\S+ ){7}(\\S+) (\\S+) ') AS f
  SELECT
      f[2] AS product,
      count() AS additions,
      countIf(toUInt64OrZero(f[1]) >= 5) AS quantity_5_or_more,
      countIf(toUInt64OrZero(f[1]) >= 10) AS quantity_10_or_more,
      round(avg(toUInt64OrZero(f[1])), 2) AS avg_quantity,
      sum(toUInt64OrZero(f[1])) AS items
  FROM bench.logs_unstructured
  WHERE Timestamp >= '2025-09-23 00:00:36' AND Timestamp < '2025-09-23 00:28:48'
    AND hasAllTokens(Line, 'cart')
    AND match(Line, '^\\S+ cart (?:\\S+ ){8}(?:[^-\\s]|-\\S)')
  GROUP BY product
  ORDER BY quantity_5_or_more DESC, additions DESC, product
  LIMIT 15
  ```

- Each of the six fields is read by exactly one query: `GrpcStatusCode` by Q7; `LoyaltyLevel`, `CardType` and
  `AmountCents` by Q8; `ProductId` and `Quantity` by Q9.

### Checks made

- **Queries on the source table.** All ten, with the fields computed inline, plus the variants of Q7 to Q9
  without the presence predicate, the number of groups before the limit of Q4 and the occurrences of the trace
  id of Q10 outside the trace id column. Every result is non-empty and has the structure the panel needs; the
  sizes are in the table above.
- **The line can be parsed back** (`sql/00_line_format_check.sql`, `raw/proposal_checks/line_round_trip.txt`).
  On the 4,999,935 rows of W9s the line was built with the token rules of `scripts/line_format.py` and parsed
  back with one regular expression: no line failed to parse, and the fingerprints of the 13 values before and
  after are equal. Phase 2 established for the whole dataset what this depends on: no positional value contains
  whitespace, a quote or a backslash, and no body contains a newline.
- **The server accepts the tables, and the pairs agree** (`sql/00_scratch_acceptance.sql`,
  `raw/proposal_checks/scratch/`). A scratch database on replica `4fh94bn` received both tables as proposed and
  twelve seconds of the dataset (W9s and three seconds around the trace of Q10; 6,659,746 rows per table).
  Version 26.8.1.969 accepted both definitions as written, text indexes included, and its plans use the text
  index of either table. All ten pairs, unchanged, returned identical results on the two tables (32, 26, 16, 20,
  6, 100, 11, 30, 10 and 13 rows; compared by row count and by the sum of a hash over all result columns). The
  scratch database was dropped. It was not a benchmark table, nothing was timed, and it does not replace the
  equivalence check on the full tables.
- **Size, as an order of magnitude only.** The scratch tables held 90.1 MB of data and 59.6 MB of indexes
  (structured) and 145.0 MB and 165.7 MB (unstructured) for 6.66 million rows in small unmerged parts. Scaled to
  the dataset that is about 22 GB and 47 GB. Storage is not a question of this benchmark; the figure matters for
  the page cache (Phase 1).

### What differs from the small run

- Six columns and the three queries that read them (LD1), and the presence predicates in those queries.
- Windows and buckets are 100 times shorter (LD2). The shortest bucket is 600 milliseconds, the shortest window 9
  seconds.
- **Selectivity of the full-text search.** "cache full" is in 6.14% of the rows of Q5's window, against 0.21% in
  the small run, because this half hour lies entirely inside the incident. Q5 here has 29 times more matching
  rows in relative terms and counts distinct traces over 58.9 million rows.
- **Q9 reads less.** It aggregates one number per row where the small run's Q9 aggregates three (status,
  duration, bytes), because no record of this data carries more than the fields of one service. It returns ten
  rows, so its `LIMIT 15` does not cut anything; the ten products are used almost equally (4.68 to 4.69 million
  additions each), so its ranking is decided by small differences.
- **Thin groups in Q8.** A `visa` group holds 1 to 22 payments per bucket, a `mastercard` group 75 to 155.
- **Error share.** 12.3% of the rows are errors (0.29% in the small run); in the window of Q3, 98% of them come
  from `frontend` and `payment`. Q4 aggregates 11.1 million rows, 10.6% of its window.
- **Line composition.** The twelve fields are 58% of the mean line; the body is short.
- **Service.** Another region, a newer server version (26.8.1.969 against 26.4.1.2509), one version on all
  replicas, and another read path (Phase 1). Times of the two runs are not comparable with each other; each run
  compares its own two tables.

### Open points

Decided after stage 1: points 1 to 3 by LD4, LD5 and LD6, points 4 and 5 by LD7, and the question about card
data at the end of "Publication concerns" by LD3 ("Decisions of the engineer running the benchmark" above).
Points 6 to 8 were taken up by stage 2 ("Phase 3" below). The text of the points is kept as stage 1 wrote it.

For the requester, because they change a query or what a figure means:

1. **Presence predicates in Q7 to Q9.** Proposed as above, because the queries are degenerate without them. It
   is a change to the logic of three queries beyond LD1 and needs confirmation. The alternative is the strict
   copy of the small run's filters, whose results are in the table of the previous section.
2. **The phrase of Q5.** Proposed: keep `cache full`, the question of the small run, and report the different
   selectivity. Alternative with the small run's selectivity: `connection refused`, in 0.22% of the rows of the
   sample minute (21,742 of them with a trace id, 10,872 traces), a failure of the same checkout path.
3. **What cold means on this service** (Phase 1, "Consequences"). Proposed: run 1 with
   `force_read_through_distributed_cache = 0` after a restart and the clearing of the caches; hot as in the
   small run. `SYSTEM DROP DISTRIBUTED CACHE` is not proposed.

For stage 2:

4. **Design experiments.** The small run chose sort key, codecs and indexes of the structured table by
   experiment on its own data and reports only the best structured table. The proposal carries its outcome over
   untested. Worth repeating at this size: the sort key (errors are 12.3% of the rows here, and Q4, Q6 and Q7
   filter on them); an index on `TraceId` for Q10 (in the small run nothing beat scanning the column, which was
   a finding about 68 million rows); the two `minmax` indexes (the one on `AmountCents` is expected to skip
   little, because payments with an amount are spread over the whole `payment` range of the table).
5. **One part per table.** The small run measures tables merged into one part. Here a final merge of a table of
   some tens of GB takes on the order of half an hour per table (Step 0), and here it includes a text index.
6. **Loading.** `parallel_distributed_insert_select = 0` on every `INSERT ... SELECT`, as in the small run. The
   scratch loads took 17 seconds (structured) and 13 seconds (unstructured) for 6.66 million rows on one
   replica, which includes finding those rows in the unsorted source table; that is not a forecast for a
   billion rows. A load can be split into time slices that run on the three replicas at once. The ingestion
   test has to send `async_insert = 0` explicitly (the service default is 1).
7. **Shared scripts are written for the small run.** Stage 1 did not change them. What stage 2 needs from them:
   - the replicas to measure are selected by the version prefix `26.4.` in 18 scripts, among them `bench.py`,
     `experiments.py`, `settle.py`, `explain.py`, `ingest_test.py` and both export scripts; `dataset.json`
     carries `26.8.`. `bench.py` asks for two replicas on that version, and here three qualify;
   - the row count 68,049,604 is a constant in eight scripts (export, ingestion, the lab scripts and
     `verify_report.py`);
   - the field names, the line format and the generated table SQL are those of the small run
     (`line_format.py`, `design_tables.py`, `ingest_test.py`, the export scripts, `build_report.py`,
     `publish_scan.py`, `reproduce/`); the token rules of `line_format.py` are generic and were used unchanged
     for the checks above;
   - the harness reads the state of the local disk cache and proves a cold run with its counters
     (`bench.py`); this service needs the page cache and distributed cache counters instead;
   - `validate_equivalence.py` takes a database and can be used with the catalog of this run.
8. **The source table** is unsorted and still holds the 20.5 million rows after the cut. It stays as the origin
   of the base snapshot; nothing else should read it.

## Phase 3: the dataset and the two tables (stage 2, 2026-12-04)

Stage 2 built the base snapshot and both benchmark tables on the service, proved that the three hold the same
records, ran the ten query pairs on the full tables and tested the two design points of LD7. Nothing in this
section is a benchmark result: no statement was run under the protocol of LD6, and the times given here are
those of loads, merges and checks.

The statements are in `sql/01_base_snapshot.sql`, `sql/02_unstructured.sql`, `sql/03_structured.sql`,
`sql/04_design_tests.sql` and `sql/05_final_state.sql`. The order in which they ran and the time slices of the
loads are in `build_base.sh`, `build_tables.sh`, `design_tests.sh` and `finish_stage2.sh`, all started on the
client VM with `vm.sh run`. Results are in `raw/load/`, `raw/validation/`, `raw/explain/`, `raw/compression/`
and `raw/design/`.

### Shared scripts: what changed, for both datasets

The shared scripts were written for the small run (open point 7 of stage 1). Those that this stage needed now
take what differs between the datasets from `dataset.json`, with the values of the small run as defaults, so
the small run needs no `dataset.json` and behaves as before.

| Script | Change |
|---|---|
| `scripts/dataset.py` | Made before this stage by the engineer running the benchmark: `EXPECTED_ROWS`, `MEASURE_VERSION_PREFIX` and `setting("dotted.path", default)`, read from the dataset's `dataset.json`. The scripts that held the row count 68,049,604 or the version prefix `26.4.` as literals take them from here |
| `scripts/run_sql_file.py` | `--set NAME=value` replaces the placeholder `@NAME@` in the statements, so that one load statement can be run for several time slices; `--suffix` is appended to the names of the result files. A statement that still holds a placeholder is refused. Without these options nothing changes |
| `scripts/line_format.py` | The twelve fields of the line, which of them are numbers, which one is quoted, and the types for reading numbers back come from `dataset.json` (`line_fields`, `line_numeric_fields`, `line_quoted_fields`, `structured_columns`). The check that parses every line back is generated from the same lists. For the small run the generated file is identical, byte for byte, to its `sql/02_unstructured.sql` (compared) |
| `scripts/settle.py` | `--timeout`, because a merge of a billion rows takes longer than the two hours that were built in |
| `scripts/example_rows.py` | The columns, the window, the records to pick and the meaning of each field come from `dataset.json` (`example_rows`). The line of a chosen record is now found as the line that the line format builds from the record's values, which the unstructured table must hold at the same timestamp. Before, it was looked up by timestamp, service and body, which is not enough here: with half a million records per second, several records share all three, and the first trial returned the line of another payment. The record itself is now the first in a total order (the three keys as before, then every other column). For a table in which the three keys identify a record, the result is the same |

`scripts/validate_equivalence.py`, `scripts/explain.py` and `scripts/compression.py` (since renamed to
`scripts/table_sizes.py`) were used as they are.
`scripts/design_tables.py`, `scripts/index_lab.py`, `scripts/experiments.py` and `scripts/publish_scan.py` are
the design experiments and the publication check of the small run; this run does not repeat them (LD7), and
they were neither used nor changed. New files of this run: `build_base.sh`, `build_tables.sh`,
`design_tests.sh`, `finish_stage2.sh`, `compare_results.py` (compares two stored results field by field),
`compare_with_source.py`, `design_tests.py` and the five SQL files `sql/01` to `sql/05`.

### Step 1: the base snapshot `bench.logs_base`

- The table has the 14 columns of the run (`dataset.json`, `structured_columns`), is sorted by `Timestamp` and
  has no codecs and no indexes, like the snapshot of the small run. Every other table of the run is filled from
  it and none from the source.
- It was filled from `otel.otel_logs` in three time slices at the same time, one per replica, with
  `parallel_distributed_insert_select = 0`, from 15:18:44 to 15:23:20 UTC:

  | Slice (2025-09-23, UTC) | Replica | Rows | Time |
  |---|---|---|---|
  | 00:00:00 to 00:10:00 | `4fh94bn` | 329,081,043 | 122 s |
  | 00:10:00 to 00:20:00 | `mxke3jv` | 349,153,910 | 149 s |
  | 00:20:00 to 00:29:24 | `uj212n6` | 321,744,048 | 275 s |

- It holds 999,979,001 rows from 00:00:00.000000000 to 00:29:23.999998226, the numbers of Phase 2. The number
  of rows that carry each field is also that of Phase 2: 54,918,372 with a status code, 1,496,372 with an
  amount, 48,804,044 with a product, 3,892,466 with a loyalty level, 972,923,183 with a pod name and
  270,435,817 with a trace id (`raw/load/11_snapshot_fingerprint.txt`).
- What the log line depends on holds for the whole snapshot: no value of a positional field contains
  whitespace or a backslash or is a single hyphen, the loyalty level never needs an escape inside its quotes,
  and no body contains a line break (`raw/load/14_header_fields_needing_escape.txt`, all zeros).

**The snapshot against the source** (`raw/load/snapshot_against_source.txt`). The same sums were taken over the
snapshot (`11_snapshot_fingerprint`, 111 s) and over the source with the rewrite of LD3 applied to it the way
the load applies it (`12_source_fingerprint`, 343 s). A fingerprint is the sum, over the rows, of a 64 bit hash:
the row fingerprint covers `Timestamp`, `ServiceName`, `SeverityText`, `TraceId` and `Body`, the second one the
nine other values. All 17 values that both statements return are equal:

| Value | Snapshot and source |
|---|---|
| Rows | 999,979,001 |
| Row fingerprint | 1501959136985030123 |
| Fingerprint of the nine other fields | 3017837530971038992 |
| Bytes of all bodies | 83,199,109,180 |
| Rows that the rewrite cannot touch | 990,114,394, row fingerprint 14954352974267273689, other fields 8716514251727873531 |
| Rows that the rewrite can touch | 9,864,607, row fingerprint 4994350236427308050, other fields 12748067352952717077, 3,487,236,367 bytes of bodies |
| Numbers that pass the check digit test | 0 in 0 bodies |

"Rows that the rewrite can touch" are the rows whose body holds a number that the card pattern finds, or a
verification code; a rewritten body still is such a row, so the two groups can be told apart in the snapshot
and in the source alike. The equality of the first group says that 99.01% of the rows are the source's rows in
every one of the 14 values. The equality of the second group says that the remaining rows are the source's rows
with the rewrite applied and nothing else. The row fingerprint of the source without the rewrite is
10785703688397089665.

### The card data rewrite in numbers (LD3)

*Added 2026-12-08: the numbers are made up by the load generator of the demo shop (see the note at LD3).*

The rewrite is seven SQL functions that `sql/01_base_snapshot.sql` creates (statements 02 to 08) and the load
calls for every body; they were dropped from the service when the stage ended. What it changed, counted over
the source (`raw/load/12_source_fingerprint.txt`, `raw/load/13_card_number_census_of_the_source.txt`):

| | |
|---|---|
| Bodies rewritten | 9,831,695 of 999,979,001 (0.98%) |
| of which payment requests with a card number field | 9,828,246, all of `payment`; every one held a number that passed the check digit test, 16 digits in four groups, and a verification code of three digits written as a JSON number |
| of which other bodies | 3,449 |
| Numbers that passed the check digit test before | 9,832,212 in 9,831,695 bodies (517 bodies held two) |
| Numbers that pass it after | 0 |
| Verification codes replaced | 9,828,246 |
| Bytes of the rewritten bodies, before and after | 3,478,856,130 and 3,478,856,130 |
| Bodies whose length changed | 0 |
| Bodies that differ from the source in anything but digits | 0 |
| Rewritten bodies that are not rows "that the rewrite can touch" | 0 |

- **What the 3,966 other numbers are.** The card pattern of the publication scan also finds 15 or 16 digits in a
  row, and a span id of 16 hexadecimal characters consists of decimal digits only about once in two thousand
  times. The pattern finds 41,704 numbers in the dataset outside a card number field, every one of them
  directly behind `"span_id":"` or `span_id=`, and one in ten of them passes the check digit test by chance:
  3,966 numbers (1,601 in `frontend`, 1,281 in `recommendation`, 1,039 in `payment`, 29 in `fraud-detection`,
  16 in `ad`).
  They are not card data. LD3 says that every number that passes the test is treated the same way, so that the
  statement "no body holds a number that passes the check digit test" is true of the whole dataset the way a
  scanner would test it, and so they were replaced too: 3,449 bodies outside the payment requests, and 517
  payment requests in which the span id passed as well as the card number. The span id written in those bodies
  is therefore no longer the span id of the source. No column of the benchmark holds a span id, and no query
  reads one. The trace id is never touched: it has 32 characters, which the pattern does not match.
- **Verification codes that are the same as before.** The new code does not depend on the old one, so it is
  equal to it by coincidence about once in 900 times: 10,833 of the 9,828,246 codes (0.11%). A new code says
  nothing about the old one whether or not the two are equal.
- **A consequence inside the data.** "Transaction complete." records name the last four digits of the card.
  They are those of the number in the source and no longer those of the rewritten number in the request of the
  same trace.
- **What the rewrite does not cover.** The source table `otel.otel_logs` on the service and the source files
  hold the card data unchanged, in bodies and in attributes.
- **No answer of the benchmark changed.** Stage 1 had run the ten queries against the source table, before the
  snapshot and the rewrite existed (`raw/proposal_checks/`). The answers of the benchmark tables are equal to
  them in every cell: see "The ten query pairs on the full tables".

### Steps 2 and 3: the two benchmark tables

Both tables were created with the statements of `sql/02_unstructured.sql` and `sql/03_structured.sql` and
filled from the base snapshot, never from the source. The unstructured table holds `Timestamp` and one string
per record: the twelve positional fields of `dataset.json` (`line_fields`) and the body, written by the
expression that `scripts/line_format.py` generates. The structured table holds the 14 typed columns.

The structured table was created without `idx_trace_id`. The index was added to the merged part at 17:10 UTC
by the revised decision on LD7 (a), and `sql/03_structured.sql` has held it since. The statement as it ran is
in `raw/load/01_create_logs_structured.txt`.

**Loads.** Each table was filled in the three time slices of the snapshot load, one slice per replica, both
tables at the same time, with `parallel_distributed_insert_select = 0` and `max_insert_threads = 8`, from
15:25:07 to 15:38:49 UTC. Six statements ran at once, two on every replica:

| Slice (2025-09-23, UTC) | Replica | Structured | Unstructured |
|---|---|---|---|
| 00:00:00 to 00:10:00 | `4fh94bn` | 553 s | 631 s |
| 00:10:00 to 00:20:00 | `mxke3jv` | 729 s | 822 s |
| 00:20:00 to 00:29:24 | `uj212n6` | 566 s | 721 s |

Both tables held 999,979,001 rows when the loads had ended, in 12 parts (structured, 22.66 GiB) and 11 parts
(unstructured, 54.24 GiB).

**Merges into one part** (`scripts/settle.py`, `raw/load/settle_bench_logs_structured.json` and
`settle_bench_logs_unstructured.json`). One `OPTIMIZE TABLE ... FINAL` per table, the two tables on two
different replicas at the same time, started at 15:38:49 UTC:

| Table | Replica that merged | Parts merged | Time of the final merge | Peak memory | One part since | Size of the part |
|---|---|---|---|---|---|---|
| `bench.logs_structured` | `4fh94bn` | 12 | 1,707 s | 2.35 GB | 16:08:47 UTC | 26,892,178,620 bytes |
| `bench.logs_unstructured` | `mxke3jv` | 11 | 1,848 s | 2.50 GB | 16:14:49 UTC | 63,498,539,872 bytes |

- `system.merges` showed all rows read and written after about 1,370 s (structured) and 970 s (unstructured);
  the merges then ran on for about 340 s and 880 s. What they did in that time was not examined; the text index
  of the part (on `Body` and on `Line`) is the likely content.
- Merging a billion rows into one part was practicable: half an hour per table. The built-in limit of two hours
  in `scripts/settle.py` was not needed, the script now takes `--timeout`.

**The tables against the snapshot** (`raw/load/tables_against_snapshot.txt`). The fingerprints of the snapshot
were taken over each table once more, as the small run did:

| | Rows | Row fingerprint | Fingerprint of the nine other fields | Time |
|---|---|---|---|---|
| Base snapshot (`05_base_fingerprint_for_round_trip`) | 999,979,001 | 1501959136985030123 | 3017837530971038992 | 49 s |
| Structured table, typed columns (`03_structured_fingerprint`) | 999,979,001 | 1501959136985030123 | 3017837530971038992 | 26 s |
| Unstructured table, every line parsed back into its 13 values (`04_round_trip_check`) | 999,979,001 | 1501959136985030123 | 3017837530971038992 | 670 s |

- Lines that do not parse into 13 values: 0.
- The three statements ran on the merged tables, on three replicas at the same time (16:14:52 to 16:26:03 UTC).
  The same check was repeated at the end of the stage on the final design: see "State of the service at the
  end of stage 2".
- With the equality of snapshot and source shown in step 1, both benchmark tables hold the records of the
  source up to the cut, with the rewrite of LD3 and nothing else changed, in every one of the 14 values.

### The two design points of LD7 (16:09 to 16:31 UTC; the index that stays, 17:10 UTC)

The tests ran on the merged structured table, on replica `4fh94bn` (`design_tests.sh`, `design_tests.py`,
`sql/04_design_tests.sql`; results in `raw/design/`). They chose the design. None of their times is a benchmark
result.

**How a case was timed.** A case is one query of the structured table sent with
`ignore_data_skipping_indices`, which switches named indexes off for one statement, so every case reads the
same table. Three rounds over all cases, every second round in reverse order. Per round and case the caches of
the replica were cleared with the statements the measurement harness uses (the list is in every first record of
`raw/design/ld7.jsonl`), then the query ran four times. Run 1 was sent with
`force_read_through_distributed_cache = 0` and read from object storage alone: "cold-like", the cold run of LD6
without the restart. Runs 2 to 4 used the default read path; hot is the fastest of them. No merge or mutation
ran on a table of the run during the timing, and every run of a query returned the same result (hash compared).

**(a) An index on `TraceId` for Q10.** Three candidates were added with `ALTER TABLE ... ADD INDEX` and built
for the existing part with `MATERIALIZE INDEX`:

| Candidate | Definition | Size | Built in |
|---|---|---|---|
| `idx_trace_bloom` | `bloom_filter(0.01) GRANULARITY 1`, the one LD7 names | 234.6 MiB | 70 s for both bloom filters, one rewrite of the part |
| `idx_trace_bloom3` | `bloom_filter(0.001) GRANULARITY 1`: fewer granules read for nothing, a larger index | 346.7 MiB | |
| `idx_trace_text` | `text(tokenizer = array)`: every trace id is one token | 3.46 GiB | 340 s, peak memory 1.69 GB |

For comparison, the 14 columns of the table take 12.48 GiB and its text index on `Body` 8.29 GiB. Q10 without an
index on `TraceId` and with each candidate, times in milliseconds for the three rounds:

| | Granules read in run 1, of the 60,843 that the primary key leaves | Compressed bytes read in run 1 | Run 1 from object storage (cold-like) | Run 1 on the default path, caches of the replica empty | Hot |
|---|---|---|---|---|---|
| No index on `TraceId` | 60,843 | 1,792 MB | 7,642, 6,112, 5,220 | 1,486, 1,518, 1,504 | 9, 9, 9 |
| `idx_trace_bloom` | 317 | 147 MB | 3,523, 4,318, 3,260 | 691, 795, 748 | 10, 10, 10 |
| `idx_trace_bloom3` | 45 | 187 MB | 3,634, 4,399, 4,007 | 771, 762, 757 | 10, 11, 10 |
| `idx_trace_text` | 7 | 6.7 MB | 1,805, 1,897, 1,662 | 263, 260, 242 | 19, 16, 15 |

The fifth column is a second timing of the same cases in which run 1 was sent on the default read path
(`design_tests.py --first-run default_path`, `raw/design/ld7_default_path.jsonl`): the caches of the replica
are empty and table data comes through the cache servers, which is what a replica does that has not seen the
query, like the second replica of the harness. Its hot times were 9 to 10 ms without an index and with a bloom
filter, and 20 to 21 ms with the text index.

- **Hot, no index makes Q10 faster.** From the second run on, every case reads the same 7 granules (57,344
  rows). The query condition cache, which the benchmark uses, remembers after the first run which granules hold
  the trace, with or without an index. The lookup in the text index then costs more than it saves: 15 to 21 ms
  against 9 ms.
- **Cold-like, every candidate is faster:** the bloom filters by a factor of 1.5 to 1.7 (medians 3.5 s and 4.0 s
  against 6.1 s), the text index by a factor of 3.4 (1.8 s). A first run on the default path shows the same
  order: 1.5 s without an index, 0.75 s and 0.76 s with a bloom filter, 0.26 s with the text index.
- **Outcome under the rule of LD7 as first written** ("kept only if Q10 is clearly faster hot and cold-like"):
  no candidate is kept, because none is faster hot. All three were dropped again (`08_drop_trace_indexes`); the
  part then had the size it had before the tests, 26,892,178,620 bytes.
- **Revised decision, carried out at 17:10 UTC.** On these figures the engineer running the benchmark revised
  LD7 (a): the bloom filter with a false positive rate of 1 in 100 stays (the reason is recorded under LD7 in
  the decisions). It was added again under the name the table keeps, `idx_trace_id`, and built for the merged
  part (`09_add_trace_index`, `10_materialize_trace_index`, run by `design_tests.sh keep`): one rewrite of the
  part, 44 s on `uj212n6`, done at 17:11:36 UTC. The index takes 245,795,294 bytes and 218,549 bytes of marks
  (234.6 MiB), exactly what the candidate took. The plan of Q10 uses it and leaves 317 of the 60,843 granules.
- **What this means for the results.** Without an index the cold run of Q10 on the structured table, and the
  run on the second replica, would read the `TraceId` column of half the table (498 million rows, 1.79 GB
  compressed). With `idx_trace_id` they read the bloom filter and 317 granules (147 MB in the test). The hot
  runs are the same either way. The text index would have made the first run faster still, at 3.46 GiB (more
  than a quarter of the size of the 14 columns) and about 10 ms in every hot run; the revised decision excludes
  it because the chosen design must not be slower than the table without an index on either measure.
- Not tested: a projection sorted by trace id, other granularities of the bloom filter, and Q10 with another
  trace id than the one of the catalog.

**(b) The two minmax indexes.**

| | Granules read in run 1 | Rows read in run 1 | Compressed bytes read in run 1 | Run 1 from object storage (cold-like) | Hot |
|---|---|---|---|---|---|
| Q7 with `idx_status` | 6,522 of the 18,005 that the primary key leaves | 53,428,224 | 95.0 MB | 1,376, 1,174, 1,137 | 264, 265, 262 |
| Q7 without it | 18,005 | 147,496,960 | 95.5 MB | 1,091, 1,043, 1,078 | 270, 262, 261 |
| Q8 with `idx_amount` | 60 of 98 | 491,520 | 4.0 MB | 708, 441, 528 | 11, 11, 11 |
| Q8 without it | 98 | 802,816 | 3.9 MB | 493, 552, 587 | 12, 12, 12 |

- Both indexes reduce the granules and the rows that the first run reads, `idx_status` by 64% and `idx_amount`
  by 39%. Neither reduces the bytes read by more than 1%, and neither makes its query faster. A likely reason:
  the granules they skip hold only zeros in the tested column, and the first run without the index reads
  little more of them than that column, which compresses to almost nothing.
- From the second run on, the query condition cache gives both variants of a query the same granules (6,522 for
  Q7, 59 or 60 for Q8), so the hot times are equal.
- The first run of Q7 was slower with the index in each of the three rounds, by 59 to 285 ms. Three rounds do
  not settle whether that is the read of the index from object storage or chance.
- **Outcome under the rule of LD7** ("one that does nothing is dropped"): each index reduces the granules of
  its query, so both are kept.

**The design that is measured** is therefore the design of the small run plus one index: sort key
`(ServiceName, SeverityText, Timestamp)`, the codecs, the text index on `Body`, the minmax indexes on
`AmountCents` and `GrpcStatusCode`, and the bloom filter `idx_trace_id` on `TraceId`. `sql/03_structured.sql`
holds the definition with all four indexes, so a rebuild gives the measured table. What the server reports is
in `raw/load/final_state/07_definition_of_logs_structured.txt`.

- The part that is measured, `all_0_956_4_960`, is the merged part after four rewrites: two that built the
  candidates, one that removed them and one that built the index that stays. Such a rewrite leaves the columns
  and the other indexes as they are: the columns take 17,991,560,683 bytes before and after, the part without
  the candidates had its size of before the tests to the byte, and the fingerprints were taken again after the
  last rewrite ("State of the service at the end of stage 2").
- The tests took 21 minutes of the hour that LD7 allows (16:09:39 to 16:30:36 UTC), ten of them a wait for the
  check of the table build to end, so that nothing else ran during the timing.
- During the two timings the query log of the replica shows, besides the statements of the script, only the
  short monitoring statements of the service itself, and the part log shows no merge, mutation or new part on
  any table that is not a system table.

### The ten query pairs on the full tables

`scripts/validate_equivalence.py`, unchanged, ran both queries of every pair with the settings of the harness
and compared the results row by row, in the order returned. It ran on every state of the tables:

| Label | When | Tables | Replica | Result |
|---|---|---|---|---|
| `full_unmerged` | 15:39 UTC | loaded, before the merges into one part (12 and 11 parts) | `uj212n6` | all ten pairs equivalent, the two results of every pair identical byte for byte |
| `full_without_trace_index` | 16:42 UTC | one part each, the structured table without an index on `TraceId` | `4fh94bn` | all ten pairs equivalent, the two results of every pair identical byte for byte |
| `q10_with_trace_index` | 17:12 UTC | the tables as they are measured, Q10 alone, right after `idx_trace_id` was built | `4fh94bn` | equivalent, the two results identical byte for byte |
| `full` | 17:12:55 to 17:18:11 UTC | the tables as they are measured: one part each, the structured table with `idx_trace_id` | `4fh94bn` | all ten pairs equivalent, the two results of every pair identical byte for byte |

Rows returned, in every run and by both tables (`raw/validation/full.json`, results in `raw/validation/full/`):

| Q1 | Q2 | Q3 | Q4 | Q5 | Q6 | Q7 | Q8 | Q9 | Q10 |
|---|---|---|---|---|---|---|---|---|---|
| 3,068 | 1,468 | 17 | 20 | 564 | 100 | 599 | 106 | 10 | 13 |

- These are the result sizes that stage 1 found on the source. More than that: every answer is equal, cell by
  cell, to the answer stage 1 got from the source table before the snapshot and the rewrite of LD3 existed
  (`runs/large/compare_with_source.py`, `raw/validation/full_against_source.txt`: 18,682 cells compared, none
  differs; the run without the trace index gave the same, `full_without_trace_index_against_source.txt`). The
  cut, the rewrite, the load, the line format and the index on `TraceId` changed no answer.
- The only differences the check reports are of type and not of value: a column that is
  `LowCardinality(String)` in the structured result is `String` in the unstructured one.
- The times that the check stores are single runs with whatever the caches held, taken while two merges ran on
  the other replicas (16:42) or while the export for the ingestion measurement read the service (17:12
  onwards). They are not results. One thing in them is still worth knowing before the measurement: in both
  full runs on the merged tables Q10 is the only pair in which the structured query was the slower one.
  Without an index on `TraceId` it took 2.2 s against 0.03 s. With `idx_trace_id` it took 2.7 s against 0.03 s
  in its first run after the index was built (2,596,864 rows read, the 317 granules of the plan) and 0.13 s
  against 0.03 s in the last run (57,344 rows read: the query condition cache held the seven granules of the
  trace by then). The unstructured query finds the trace in the text index on `Line` (11 of 60,785 granules).
  See the outcome of (a) above.

### The tables as they are measured: index use and sizes

**Index use** (`scripts/explain.py`, unchanged; the plans are in `raw/explain/`, the numbers in
`raw/explain/index_usage.json`; taken at 17:12 UTC on the final tables, replica `4fh94bn`). Each table has
122,068 granules in its one part. Granules that are left after each index, as the plan states them:

| Query | Structured table | Unstructured table |
|---|---|---|
| Q1 | primary key 116,984 | primary key 116,934 |
| Q2 | primary key 60,843 | primary key 60,785 |
| Q3 | primary key 60,843 | primary key 60,785 |
| Q4 | primary key 1,756 | primary key 12,798; text index on `Line` 12,798 |
| Q5 | primary key 116,984; text index on `Body` 101,858 | primary key 116,934; text index on `Line` 116,934 |
| Q6 | primary key 10 | primary key 611; text index on `Line` 611 |
| Q7 | primary key 18,005; `idx_status` 6,522 | primary key 60,785; text index on `Line` 60,785 |
| Q8 | primary key 98; `idx_amount` 60 | primary key 2,512; text index on `Line` 2,512 |
| Q9 | primary key 50,211 | primary key 116,934; text index on `Line` 116,934 |
| Q10 | primary key 60,843; `idx_trace_id` 317 | primary key 60,785; text index on `Line` 11 |

- The primary key of the unstructured table is the timestamp alone, so it removes what lies outside the window
  of the query and nothing else. The primary key of the structured table also uses the service or the severity
  where a query filters on them (Q4, Q6, Q7, Q8, Q9).
- The plan names the text index on `Line` for six queries in which it removes no granule (Q4 to Q9): the tokens
  those queries look for occur in every granule of the window. It removes granules in Q10 alone. The text index
  on `Body` removes 13% of the granules of Q5.
- The plans say what the indexes remove before anything is read. What the query condition cache adds from the
  second run on is in the section on LD7.

**Sizes** (`scripts/compression.py`, unchanged, since renamed to `scripts/table_sizes.py`; `raw/compression/compression.json`, 17:12 UTC). An
observation: storage is not a question of this benchmark. Bytes, active parts only, the same on every replica:

| | Structured | Unstructured | Base snapshot |
|---|---|---|---|
| Rows | 999,979,001 | 999,979,001 | 999,979,001 |
| Active parts | 1, `all_0_956_4_960` | 1, `all_0_956_4` | 1, `all_0_955_4` |
| On disk | 27,138,192,463 (25.27 GiB) | 63,498,539,872 (59.14 GiB) | 25,658,741,487 (23.90 GiB) |
| Columns of the table, compressed | 13,400,291,117 | 25,442,647,720 | 18,883,326,891 |
| Columns of the table, uncompressed | 125,499,128,120 | 215,499,836,789 | 125,504,592,801 |
| Ratio | 9.37 | 8.47 | 6.65 |
| `_block_number` and `_block_offset`, which the service adds to every table | 4,591,269,566 | 6,115,506,797 | 6,770,302,013 |
| Skip indexes | 9,142,787,677 | 31,938,277,154 | 0 |
| Marks; primary key | 3,321,124; 508,769 | 1,610,122; 492,909 | 4,605,667; 492,909 |

Columns of the structured table, compressed: `Body` 6,297,120,356; `TraceId` 3,601,700,736; `Timestamp`
2,097,084,442; `K8sPodName` 776,282,358; `K8sNodeName` 485,822,225; `ProductId` 50,185,054; `Quantity`
43,080,039; `K8sNamespace` 15,342,168; `GrpcStatusCode` 11,676,694; `LoyaltyLevel` 6,486,239; `CardType`
5,511,580; `AmountCents` 5,103,892; `ServiceName` 2,447,813; `SeverityText` 2,447,521. Its indexes: `idx_body`
8,896,556,318; `idx_trace_id` 245,795,294; `idx_amount` 9,708 and `idx_status` 4,560, each with about 100,000
bytes of marks.

Columns of the unstructured table, compressed: `Line` 23,484,282,012; `Timestamp` 1,958,365,708. Its index
`idx_line`: 31,938,277,004, more than the column it indexes.

### Example rows for the report

`scripts/example_rows.py` wrote four records in both forms to `raw/load/example_rows.json` (the picks are in
`dataset.json`, `example_rows`): a payment with card type, amount and loyalty level; an item added to a cart
with product and quantity; a failed call of the frontend with its gRPC status code; a record without a trace
id, in which absent values are written as a hyphen. For each the script checked that the unstructured table
holds exactly the line that the line format builds from the record, and that the line parses back to the
values of the record.

- The picks exclude bodies with an e-mail address, with a card number or verification code field, with the last
  four digits of a card and with a network address. The four records and their lines were checked again after
  the script had written them: none holds an `@`, a number that the card pattern finds, a card field or a
  network address.
- The records carry names of nodes and pods of the cluster the logs come from. That is a point of the
  publication concerns, not of this stage.

### State of the service at the end of stage 2 (17:18 UTC)

`finish_stage2.sh` ran the last checks on the final tables, and `sql/05_final_state.sql` recorded the state. The
record that stands was taken after `idx_trace_id` was built and after the last check had ended
(`raw/load/final_state/`, 17:18:37 UTC):

| Table | Rows | Active parts, on every replica | The part | On disk |
|---|---|---|---|---|
| `otel.otel_logs`, the source, kept | 1,020,462,846 | 1 | `all_0_2629_5` | 42,310,798,905 bytes |
| `bench.logs_base` | 999,979,001 | 1 | `all_0_955_4` | 25,658,741,487 bytes |
| `bench.logs_structured` | 999,979,001 | 1 | `all_0_956_4_960` | 27,138,192,463 bytes |
| `bench.logs_unstructured` | 999,979,001 | 1 | `all_0_956_4` | 63,498,539,872 bytes |

- These four are all the tables of the service outside the system database. None has more than one active
  part on any replica, and every replica lists the same part.
- No merge and no mutation was running on them and none was waiting (`03_merges_and_mutations.txt`). The
  nine mutations that the structured table lists are those of the design tests and the two that added and
  built `idx_trace_id`, all done. One merge of a
  table of the system database was running at that moment: the server writes and merges its own logs all the
  time, and nothing a client does ends that.
- **The base snapshot and the source table were merged into one part as well.** The engineer running the
  benchmark asked for it during the stage: the readiness check of the harness counts the merges of every table
  of the service, and a background merge of one of these two could otherwise start inside a measurement group.
  `bench.logs_base`: 13 parts into one in 1,097 s on `mxke3jv`, done at 16:49:35 UTC. `otel.otel_logs`: 5 parts
  into one in 1,801 s on `uj212n6`, done at 17:01:19 UTC (`raw/load/settle_bench_logs_base.json`,
  `settle_otel_otel_logs.json`). Both merges were started after the timings of LD7.
- **Fingerprints on the final tables** (`raw/load/tables_against_snapshot.final.txt`, 16:31 to 16:43 UTC, after
  the design tests): the structured table, the unstructured table with every line parsed back, and the
  snapshot each give 999,979,001 rows, 1501959136985030123 and 3017837530971038992; lines that do not parse: 0.
  The snapshot gave the same three values once more when it was one part
  (`raw/load/base_after_merge_against_structured.txt`, 17:02 UTC), and so did the structured table after
  `idx_trace_id` was built (`raw/load/structured_kept_against_snapshot.txt`, 17:12 UTC).
- The seven SQL functions of the card data rewrite are dropped (`04_sql_functions.txt`: none left). Whoever
  rebuilds the snapshot creates them again with statements 02 to 08 of `sql/01_base_snapshot.sql`. The scratch
  database in which the trace index candidates were first tried on 3.3 million rows was dropped again during
  the stage. This stage left nothing else on the service.
- `dataset.json` holds the fingerprints of the three tables, their parts, their indexes and the outcome of the
  design tests (`fingerprints`, `tables_as_measured`).
- The service is running. This stage restarted nothing and took no configuration snapshot. The structured
  table has not changed since 17:11:36 UTC, when the rewrite that built `idx_trace_id` ended. The record of
  17:18:37 UTC was taken after the last statement of this stage. The export for the ingestion measurement,
  which reads `bench.logs_base`, was running on the service at that time; it is not part of this stage.
  A last look at 17:23 UTC (`*.last_look.txt` in the same folder) showed the same counts, one part per table,
  the four indexes of the structured table, no merge and no unfinished mutation.

### Deviations of stage 2 from its brief, and what the next stage has to know

**Deviations.**

1. **A result file of stage 1 was overwritten and restored.** The first statement of `sql/01_base_snapshot.sql`
   was named `01_create_database`, as a statement of stage 1 was, and its result replaced
   `raw/load/01_create_database.txt` of stage 1 (the creation of the database `otel`). The statement of this
   stage is now `01_create_database_bench`, and the file of stage 1 was written again from the query log of the
   service (query id, time, replica and duration of the original statement); its first line says that it was
   restored.
2. **The loads of the two tables started before the checks of the snapshot had ended** (15:25:07 against
   15:29:02 UTC), to use the time. The checks passed. Had one failed, both tables would have been emptied.
3. **LD3 was applied to 3,966 numbers that are not card data** (span ids that consist of digits and pass the
   check digit test by chance), because LD3 asks for every number that passes the test to be treated alike.
   See "The card data rewrite in numbers".
4. **LD7 (a), more than was asked.** A second bloom filter (1 in 1,000) was tested next to the one LD7 names,
   and the trace lookup was timed a second time with a first run on the default read path. Neither changes the
   outcome.
5. **LD7 (a) was applied as first written, and the decision was then revised.** The rule kept an index only if
   Q10 was clearly faster hot and cold-like. Hot, nothing can be faster, because the query condition cache
   already gives the hot runs the seven granules of the trace. The rule was applied as written, no index was
   kept, and the point was put to the engineer running the benchmark with the numbers. The engineer revised the
   decision (LD7 in the decisions): the table keeps the bloom filter `idx_trace_id`. The index was therefore
   built for the merged part, an hour after the merge, and not with the load. `sql/03_structured.sql` now
   creates the table with it; the statement as it ran at 15:25 UTC, without the index, is in
   `raw/load/01_create_logs_structured.txt`.
6. **`scripts/example_rows.py` changed in what it does**, not only in where it takes its values from: it finds
   the line of a record in another way (table in "Shared scripts").
7. **The first run of `finish_stage2.sh` ended with exit code 1.** Its comparison with the answers on the
   source needs the results of stage 1, which are on the workstation and not on the client VM. The comparison
   was made on the workstation after the pull, the steps the script had skipped for that reason (`record`,
   `functions`, `state`) were run by two more calls, and the script now makes that comparison only where the
   results are. No check failed.
8. **The merges of the base snapshot and of the source table** were not in the brief; the engineer running the
   benchmark added them while the stage ran (previous section).

**For the next stage.**

- The tables are ready to be measured as they are: one part each, counts and fingerprints verified at the end,
  all ten pairs equivalent on them, nothing merging.
- Q10 on the structured table uses `idx_trace_id`. In the single runs of the equivalence check it was still the
  one query that was slower on the structured table than on the unstructured one. The unstructured query was
  not timed cold-like in this stage, so how the cold runs and the runs on the second replica compare is for
  the measurement to show.
- With the query condition cache on, the two minmax indexes change only the first run of Q7 and Q8, and its
  rows read more than its time.
- The parts were written by merges and, for the structured table, by four later rewrites, the last one at
  17:11 UTC. Nothing was restarted since; the caches of the replicas hold what the checks of this stage left
  in them.
- Whoever copies the structured table to another service takes statement `01_create_logs_structured` of
  `sql/03_structured.sql`: it lists the four indexes that the server reports for the measured table
  (`raw/load/final_state/07_definition_of_logs_structured.txt`).
- `bench.logs_base` has to stay: the export for the ingestion measurement reads it and the unstructured table.
  `otel.otel_logs` stays as the origin of the snapshot. It still holds the card data unchanged.
- The times in `raw/validation/` and `raw/design/` are not benchmark results and must not be reported as such.

## Publication concerns

*Since stage 2 the benchmark tables no longer carry what this section says about card numbers: see LD3 and
"The card data rewrite in numbers" above. The section is kept as stage 1 wrote it; it still describes the
source table and the source files.*

*Added 2026-12-08: the card numbers of this dataset are made up by the load generator of the demo shop, and on
2026-12-06 the requester stated that none of the data is real, the e-mail addresses included. The questions
this section asks were answered on 2026-12-06 and 2026-12-07: see "After the run: the requester's decisions of
2026-12-06" and "The dataset as public files (2026-12-07)". The first sentence below was true on 2026-12-04; the records of the
snapshot are public as files since 2026-12-07.*

Nothing of this dataset has been published, and the request says not to for now. This section records what a
publication would expose, so that the decision can be made on facts. `sql/00_publication_concerns.sql` applies
the patterns of `scripts/publish_scan.py` (the check made before the small dataset was published) to every body
of the dataset; results are in `raw/publication/`. Samples are stored with digits, long identifiers, e-mail
names and addresses replaced, and no value of the kinds listed here is written in this file.

By every sign this is, like the small dataset, the output of the OpenTelemetry demo shop under synthetic load
(namespace `otel-demo`, the same service names and product ids, e-mail addresses at `example.com`), so persons,
cards and addresses are generated values. That is an inference from the data, not a statement by its owner, and
the points below do not depend on it. **One thing is new against the small dataset, which is published: full
card numbers.** The card data of the small dataset is limited to messages that name the last four digits.

| What | Where | How much |
|---|---|---|
| Card numbers with verification code and expiry date | `payment`, "Charge request received.": in the body of the console copy and in attributes of the OpenTelemetry copy | Dataset: 9,833,637 `payment` bodies with a card number, 9,828,246 naming the verification code (0.98% of the rows). Sample minute: 614,032 records with the three attributes, 327,448 distinct numbers, **every one passes the check digit test** of real card numbers, all of one length, first digits 4, 5 and 2 |
| Last four digits of the card | `payment`, "Transaction complete.": attribute and body | 125,488 records in the sample minute |
| E-mail addresses | bodies of `checkout` and `email`; attribute `email` of `frontend` | 2,870,680 bodies. 99.84% of the occurrences are at `example.com`, `example.org` and `example.net` (997 distinct addresses). **4,592 occurrences are at three real mail providers, 2,615 distinct addresses** |
| Postal addresses | `accounting`, order details: body and attributes | 10,760 records in the sample minute, a third of that service's records |
| User ids, random identifiers in the form of a UUID | bodies of `cart` and `checkout`; attribute `userId` of `cart` and `frontend` | Sample minute: a value in 3.98 million bodies of `cart` (1.13 million distinct) and 0.56 million of `checkout`; 1.09 million distinct values in the attribute of `cart`, 0.52 million in that of `frontend` (`10_user_ids`) |
| Names of the source environment | node names (a cluster and node pool name with a suffix), pod names, namespaces; all three are fields of the proposed tables | 28 nodes, 1,056 pod values, six namespaces |
| Network addresses of the source cluster | bodies of `frontend`, `email` and others | 21,474,692 bodies with an IPv4 address; 19,333,402 with one outside the private ranges. In the sample minute all of those are five addresses in the range the platform uses for services inside a cluster, not addresses of clients |
| Logs of the cluster itself | empty service name: system namespaces and the observability stack that collected the data (a database, a collector, an alerting task) | 651,765 rows, with connection addresses, connection ids and internal service names |

- **Not found** in any body of the dataset: private key blocks, AWS access key ids, Google API keys, GitHub
  tokens, Slack tokens, JSON web tokens, bearer or basic authorization headers, URLs with credentials, phone
  numbers. The pattern for password assignments matched two bodies, both the same operator message about a
  missing configuration object, with no credential in it (`08_password_assignments`). The pattern for internal
  host names matched 13,734 bodies; in the sample minute what it matched were class names in stack traces and in
  exporter warnings, not host names. Those exporter warnings do name the address of the collector inside the
  cluster.
- The card numbers are the main point. Whether or not they are generated, they are well-formed numbers with
  code and expiry date, and a published copy will be flagged by any scanner for payment data. There are of the
  order of ten million distinct numbers (9.8 million bodies carry one, and in the sample minute nearly every
  request has its own; not counted over the dataset). With that many well-formed numbers it has to be assumed
  that some coincide with numbers that exist.
- The addresses at real mail providers are the second point: generated names at real domains can be real
  mailboxes.
- **What the benchmark tables would carry.** The proposed tables keep the body, so they carry everything above
  that is in a body: the card data of the console copy, the e-mail addresses, the postal addresses, the user ids
  in bodies, the network addresses, and the node, pod and namespace names as fields. They do not carry the
  attributes. The source files carry everything.
- **What the repository already carries.** Result files of this stage contain values of the dataset: node and
  pod names and trace ids in query results and line examples, bodies in the results of Q6 and Q10 and in
  examples. A scan of `runs/large/` finds no card number, no e-mail address and, outside the line examples,
  no network address in them; the examples of the inspection are stored with such values replaced
  (`13_log_attribute_keys_by_service`, `14_body_examples`). Publishing the repository with these results is
  part of the same decision as publishing the dataset. [Decided since: see "The dataset as public files (2026-12-07)".]
- **A decision that has to come before stage 2 builds the tables,** if the card data is not to be published:
  the benchmark tables must be derived from the data that will be published, so that the published data and the
  measured data are the same (the rule the small run followed when it published its data unchanged). The
  options, none of them applied:
  1. Keep everything, as the small dataset was published: bodies verbatim, free-mail addresses and node names
     included, here also the card data.
  2. Rewrite the digits of card number, verification code and expiry date in the 9.8 million "Charge request
     received." bodies when the base snapshot is filled. The row count stays, and no result of the ten queries
     changes: none of them reads the content of these bodies. The body of these rows, 0.98% of the dataset, is
     then no longer the source's.
  3. Leave these records out. The dataset then has about 990 million rows, or T moves.
  The addresses at real mail providers and the names of the source environment were published unchanged with
  the small dataset; the same question applies here and can be answered the same way or together with the
  card data.

## Ingestion measurement (2026-12-04 15:43 UTC to 2026-12-05 03:25 UTC, on a service of its own)

**Status on 2026-12-05, 03:25 UTC: finished.** The files of the whole dataset are written and verified, and
they stay in the private bucket. The first service has been free of this work since 2026-12-04 17:26:33 UTC.
A first attempt of the measurement (17:31:55 to 20:42:36 UTC) was stopped and is not a measurement: the server
had lowered the threads of every case after the first. The second attempt, under a corrected protocol that was
rehearsed first, ran on the ingestion service from 21:21:38 to 02:54:46 UTC and passed every check; its
figures are the result (`raw/ingest/summary.json`). The key, its service account and the named collections
are deleted, and the ingestion service holds nothing of this work and was left running and idle. The section
records the decision, what exists, what changed in the scripts, what the rehearsals showed, how the files of
the whole dataset were written and checked, the first attempt, the protocol of the second, the runs of the
measurement, where the bytes of its tables are, and the end of the measurement.

### The decision (LD8)

**LD8. Ingestion is measured as in version 2 of the small run, with its runs, on a service of its own.**
Decided by: the engineer running the benchmark. It is not a decision of the requester. The first text of this
decision (16:20 UTC, then labelled LD-ING) had each case once and took the lines from the unstructured table;
the engineer changed both points when stage 2 had finished (shortly after 17:00 UTC), before the files were
written, and the text below is the decision as it was carried out.

- What is measured is unchanged from version 2 of the small run ("Version 2: ingestion from Native files" in
  the top-level `methodology.md`). The same records are read from Native files compressed with zstd, rows in
  arrival (time) order, by one `INSERT ... SELECT` on one replica of an otherwise idle service of three replicas
  with 32 GiB and 8 vCPU each, into an empty table that has the definition of the benchmark table. Per case the
  record holds CPU time, peak memory and elapsed time of the insert, the cost of reading the input alone, and
  the background merges until the table is one part.
- The cases are the five of the small run: unstructured; structured; structured, parsed from the lines inside
  ClickHouse; and the two cases on tables without indexes.
- The runs are those of the small run: the three main cases twice, the two cases without indexes once, in its
  order (the main cases, the main cases again, the cases without indexes). The measurement has the time for it,
  because the query benchmark on the first service takes 7 to 9 hours.
- It runs on a second service with the configuration of the benchmark service, created for it, while the query
  benchmark and the resource sweep use the first one. Each of the two needs a service that does nothing else
  for hours.
- The files are written once, from the first service, after stage 2 has finished and before the query benchmark
  starts. Both forms come from the base snapshot `bench.logs_base`: the typed columns as they are, the lines
  built with the expression that filled the unstructured table (`sql/02_unstructured.sql`, written by
  `scripts/line_format.py`). The export does not read a benchmark table: reading one of the two in full through
  the default read path just before the query benchmark would warm the regional cache for that representation
  only.
- The files are verified against the fingerprints stage 2 recorded for the tables (`dataset.json`,
  `fingerprints`), without reading the benchmark tables again: the typed files give the two sums directly, and
  every line of the line files is parsed back into its 13 values with the statement stage 2 used for the
  unstructured table (`sql/02_unstructured.sql`, `04_round_trip_check`).
- What follows from this and differs from the small run:
  1. The files are in a private bucket (the requester: this dataset is not published for now). [A copy of
     these files is public since 2026-12-07: see "The dataset as public files (2026-12-07)".] They are
     written and read with the `gcs` table function through a named collection on the service, where the small
     run read its public files with `url`.
  2. The ingestion service does not hold the benchmark tables. The definitions of the two tables are copied to
     it as empty tables, and what a filled table must contain (row count and fingerprints) comes from the
     manifest of the files, which takes it from the tables at the time the files are written.
  3. The two controls of the small run (the same inserts from tables inside the service and from Parquet files)
     are not repeated: the ingestion service holds no tables, and the inputs were compared there.
  4. `async_insert = 0` is sent with every insert. The service default is 1. It applies to an insert that
     carries its data, not to `INSERT ... SELECT`, and is sent so that the statement itself says how it ran. The
     other insert settings are those of the small run, `parallel_distributed_insert_select = 0` among them.
  5. Added on 2026-12-04, about 20:30 UTC, after a first attempt that was not comparable: every measured
     statement is sent with the two limits on threads by free memory at 0, and the page cache of the three
     replicas is emptied before it. The reason, the evidence and the checks that go with it are in "The first
     attempt" and "The protocol of the second attempt" below.

### The ingestion service

| | |
|---|---|
| Service | ClickHouse Cloud (staging), AWS us-east-2, `structured-logs-bench-large-ingest`, created 2026-12-04 15:43:51 UTC |
| Size | 3 replicas, 32 GiB and 8 vCPU each, fixed: minimum = maximum, idle scaling off |
| Server version | 26.8.1.969 on all three replicas, the version of the benchmark service |
| Reachable from | the workstation and the client VM |
| Record | `raw/config/ingest_service_initial.json` (16:05 UTC); the id of the service is replaced by `<ingest-service-id>` |
| Credentials | `runs/large/ingest/.env` (ignored by git, readable by its user only). A script addresses this service when `BENCH_ENV_FILE` names that file (`scripts/chcloud.py`) |

- In the first minutes after its creation the service answered with six replica names, three of them with
  16 GiB: the transient the first service showed too. At 15:59 UTC, before anything was run on it, it had three
  replicas of 32 GiB.
- Its defaults for the settings that matter to an insert are those of the first service: `async_insert = 1`,
  `parallel_distributed_insert_select = 2`, `max_insert_threads = 4`, `max_threads = 8`.
- It holds no data: the two empty definition tables in `bench`, and the database `bench_ingest`, in which each
  case creates its table and drops it again. Both databases were dropped when the measurement was over ("The
  end of the measurement").
- `runs/large/mask_identifiers.py` now also replaces the id and the host name of this service
  (`<ingest-service-id>`, `<ingest-service-host>`), and takes the first service's values from
  `runs/large/.env` whatever `BENCH_ENV_FILE` names.

### The bucket and the key

- The files go to the bucket `clickhouse-structured-logs-benchmark-1b` (Google Cloud Storage, region US-EAST5,
  created 2026-12-04 15:46:55 UTC, uniform bucket-level access, public access prevention enforced). The bucket
  of the small dataset is public. Nothing of this dataset is written there, and `load_env` does not hand the
  small dataset's bucket to a script that runs with `BENCH_DATASET=large`.
- That the bucket refuses requests without credentials was checked twice. After its creation, with a probe
  object: the object by path, the object with the bucket as host name, the object through the JSON API and a
  listing were answered with HTTP 403, 403, 401 and 403, where the same request for an object of the small
  dataset's public bucket is answered with the data. At 16:07 UTC, with a file of the rehearsal in the bucket
  (`scripts/gcs_write_key.py privacy`, `raw/publish/privacy_checks.jsonl`): five requests, 403, 403, 401, 403
  and 401, and the policy of the bucket names no member that means everyone. The check is repeated when the
  full files are there.
- The services reach the bucket with a temporary key (`scripts/gcs_write_key.py`, `raw/publish/access_key.log`):
  a service account `structured-logs-bench-large` (15:59:46 UTC), `roles/storage.objectAdmin` on this one bucket
  (15:59:49), one HMAC key (15:59:52). The key is in `runs/large/.env`, in the copy of that file on the client
  VM, and in a named collection `bench_gcs` on each of the two services (created 16:00:13 and 16:00:57 UTC).
- Every statement names the collection and a path, for example
  `gcs(bench_gcs, filename = 'native/structured/logs_structured_{00..29}.native.zst', format = 'Native')`. A
  statement, and therefore a record of one, cannot hold the key. The one statement that carries it is
  `CREATE NAMED COLLECTION`; the server keeps that statement in its query log with the secret replaced, and
  the script reads the logged text back and checks it each time it creates the collection.
- After the export the key can only read. At 17:26:30 UTC, when the export had ended, the role on the bucket
  was replaced by `roles/storage.objectViewer` (`restrict`), and the collection on the first service was
  dropped (`collection main --drop`; no replica lists it any more). The scan that followed at 17:26:31
  (`scan main`) read 180 logged statements of the first service and 1,088 files, none with the key, and at
  17:26:33 no statement was running on the first service. Nothing of the ingestion measurement has touched
  the first service since.
- `scripts/gcs_write_key.py scan` looks for the key id and the secret where they must not be: in what both
  services logged of every statement that touches object storage or a named collection, and in every file of
  the repository copy except the files named `.env`. The texts are fetched and compared on the machine that
  runs the script; the key is not sent anywhere. After the rehearsal (16:17:54 UTC on the workstation, 16:18:02
  on the client VM): 26 and 60 logged statements read on the two services from the workstation, 32 and 66 from
  the VM, none with the key; 928 files read on the workstation and 221 on the VM, none with the key.
- The key existed from 2026-12-04 15:59:52 to 2026-12-05 03:21:58 UTC, and could write for the first 87
  minutes of that time. When the measurement was over, after a last scan, the named collection on the
  ingestion service, the key, the role on the bucket and the service account were removed ("The end of the
  measurement"). The 60 files stay in the bucket, which still refuses every request without credentials.
  Reading them with a service again needs a new key: `gcs_write_key.py create`, `restrict`, and
  `collection ingest` for the service that reads.

### What changed in the scripts

The scripts of the small run's export and ingestion measurement now serve both datasets. What a dataset differs
in is read from its `dataset.json`: the block `ingest`, and the fields of the line and the columns that stage 2
recorded there.

| File | Change |
|---|---|
| `scripts/export_native.py` | A dataset with `ingest.access = "private"` takes its sets of files and their time slices from `dataset.json`, writes and reads through the named collection, and writes the slices on the three replicas at once. It stores the fingerprints of what it read at export time (`tables.json`). With `ingest.lines_source = "base_snapshot"` both forms are read from the base snapshot: the lines are built with the expression of `sql/02_unstructured.sql`, and the export stops if that file is not what `scripts/line_format.py` writes. `verify` runs on the service that will read the files: rows and time order of every file, the fingerprints of all files of a form against `tables.json` and, for the whole dataset, against the fingerprints stage 2 recorded in `dataset.json`, and every line of the line files parsed back into its 13 values with the statement `04_round_trip_check` of `sql/02_unstructured.sql`, compared with the typed files and with the fingerprints recorded for the unstructured table. `manifest` writes outside `raw/`, so that the manifest travels to the client VM, with the size and checksums of every object as `gcloud` lists them. `layout` reads the first file of each form on the service. `remove` deletes the objects of a rehearsal set, and refuses a set that shares its folder with the whole dataset. A set can be the first files of another set (`subset_of`): `verify` then reads those files on the service of the measurement, compares their rows with the manifest of the whole set, takes the fingerprints from the files themselves and writes the manifest of the subset; `export` and `manifest` refuse such a set |
| `scripts/ingest_test.py` | The typed columns and the statement that parses a line are written from the fields of the dataset's line (`scripts/line_format.py`). With private files the sources are `gcs` through the named collection, and the expected row count and fingerprints come from the manifest. `definitions` copies the definitions of the two benchmark tables to the ingestion service and refuses while a mutation of one of them is unfinished; every run checks that the service still has exactly these definitions, empty. `--set` reads another set of files and writes to `raw/ingest_<set>/`. Long statements keep their connection alive, and the wait for one part ends after 6 hours. The summary takes the downloaded bytes from the counter of object storage reads when the files are read with `gcs`. A dataset can give its own wording for the notes of the cases (`ingest.labels`). For the second attempt, each switched on by a key of `ingest` that the default dataset does not have: `thread_settings` are sent with every measured statement after a check that the server knows them; with `drop_page_cache` the page cache of every replica is emptied before the read-alone statement and before the insert, and the state of each replica recorded; with `thread_check` the pipeline of a statement is read before it runs, and the threads both statements got and the parts the insert wrote at a time are checked before the merges. The record of a case gains `read_settings`, `state` and `threads`, a case that fails goes to `failed.jsonl`, and the summary gains these figures per run and a block `protocol` |
| `scripts/gcs_write_key.py` | The account is named per dataset. New commands: `restrict`, `collection`, `scan` (`scan main`, `scan ingest` and `scan files` read one service or only the files), `privacy`. `status` also reports the roles on the bucket and whether its policy names everyone |
| `scripts/export_parquet.py` | Refuses a dataset whose files are private: it is the exporter of version 1 of the small run |
| `runs/large/mask_identifiers.py` | Also replaces the id and host name of the ingestion service |
| `runs/large/ingest_plan.sh` | New: the steps of the measurement on the ingestion service, in the order of the small run (the main cases, the main cases again, the cases without indexes, the summary). Its arguments name the set of files, the step to start at, and the number of runs of the main cases (1 for a rehearsal) |
| `runs/large/ingest_diagnose.py` | New: read-only statements about a running or finished attempt on the ingestion service (settings, state of the replicas, running statements, the query log of the plan, the pipelines with and without the limits, the memory before each statement), each recorded with its time, replica and result in `raw/ingest_diagnosis/` |
| `runs/large/ingest_sizes.py` | New: `build` fills the tables of the measurement once more from a set of files, outside the measurement, with its statement and settings, waits for one part, checks rows and fingerprints, reads where the bytes are with the function that read the benchmark tables (`table_report` of `scripts/table_sizes.py`) and drops the table; `compare` needs no service and puts these figures per row next to those of the benchmark tables and of the whole tables of the measurement. It addresses the ingestion service only, whatever the environment names |
| `runs/large/ingest_cleanup.py` | New: shows what the ingestion service holds and does on every replica; with `--drop` it drops the tables of the cases, the two empty definition tables and the two databases, and refuses if a table of `bench` holds rows. It addresses the ingestion service only, whatever the environment names |
| `runs/large/dataset.json` | New block `ingest`: private access, the named collection, the sets of files, the source of the lines, the insert setting, the time limits, the wording of the notes of the cases; for the second attempt `thread_settings`, `drop_page_cache`, `thread_check`, and the rehearsal set `native_first4` |
| `runs/large/ingest/` | New: `.env` (private), `table_definitions.json`, `manifest_native_sample.json`, and `manifest.json` once the files are written |

For the default dataset nothing changes. Three checks: the statements, settings, labels and expected values that
`ingest_test.py` builds for it are identical, character for character, to those of the script before the change
(both modules were loaded side by side); its summary, written again from the kept raw files into a copy, is
identical to `raw/ingest/summary.json`; and `python3 scripts/verify_report.py` reports `6496 checks, 0 problems`.

The definitions are taken from the benchmark tables themselves and not from a copy of their text, because the
table is what the query benchmark measures. `definitions` also runs the `CREATE` statement of
`sql/02_unstructured.sql` and `sql/03_structured.sql` on the ingestion service under another name and records
how the table differs from it (`ingest/table_definitions.json`). At 16:17 UTC the structured table differed by
three indexes on `TraceId`: the candidates of the design test of LD7, added by `sql/04_design_tests.sql` and not
yet reduced to what is kept. `definitions` therefore had to run again when stage 2 had finished, and it now
refuses to copy a table while one of its mutations is unfinished.

The definitions the measurement uses were taken at 17:15:01 UTC (`ingest/table_definitions.json`), when the
structured table carried the one index on `TraceId` that LD7 kept (`idx_trace_id`, a bloom filter) and no
mutation was unfinished on either table. Both tables then held 999,979,001 rows, both copies on the ingestion
service are identical to their originals, and both are also what the `CREATE` statements of
`sql/02_unstructured.sql` and `sql/03_structured.sql` give. The structured table of the measurement therefore
has the sort key (service, severity, time), the codecs, the text index on `Body`, the two minmax indexes on
`AmountCents` and `GrpcStatusCode`, and the bloom filter on `TraceId`; the case without indexes is that table
without any of the four, and the notes of the cases say so (`ingest.labels` in `dataset.json`).

### Rehearsal on one minute of the data (16:04 to 16:18 UTC)

The set `native_sample` holds the records of 00:13:00 to 00:14:00: 34,393,916 rows, 3.4% of the dataset, in
three slices of 20 seconds per form. The rows come from `bench.logs_base` and `bench.logs_unstructured`, which
hold the rewritten card numbers (LD3). Every step was started on the client VM, as the full run was.

1. Export from the first service (16:04:29 to 16:04:53). Six files, each written by one replica in 8 to 13
   seconds with 0.27 to 0.33 GiB of memory: the rows are read in the order of the table's key and nothing is
   sorted in memory. The typed columns take 551,644,151 bytes, the lines 742,140,775 bytes.
2. The files as the ingestion service reads them (`raw/publish/native_sample/verify.json`): every file holds
   the rows the export counted, in time order, and the fingerprints of the files equal those of the two tables
   over the same minute.
3. The five cases, one run each (`raw/ingest_native_sample/`):

   | Case | Input alone | Insert | CPU of the insert | Peak memory of the insert | Merges to one part | CPU of the merges |
   |---|---:|---:|---:|---:|---:|---:|
   | Unstructured | 5.3 s | 18.1 s | 79 s | 3.73 GiB | 72 s | 81 s |
   | Structured | 3.6 s | 14.0 s | 58 s | 2.51 GiB | 72 s | 93 s |
   | Structured, parsed from lines in ClickHouse | 48.6 s | 51.2 s | 198 s | 1.51 GiB | 67 s | 92 s |
   | Unstructured, no text index | 3.9 s | 6.4 s | 31 s | 3.38 GiB | 36 s | 40 s |
   | Structured, no indexes | 3.7 s | 9.7 s | 39 s | 2.28 GiB | 46 s | 74 s |

   These are not results. The sample has three files per form, so an insert reads three streams where the whole
   set gives it thirty, and 34 million rows are merged into one part in two steps where a billion need more.
4. Every table built by an insert had the row count and the fingerprints of the manifest. The case that parses
   the lines produced the fingerprints of the typed columns, which also shows that the two forms of the files
   hold the same records.
5. The bytes an insert counted as read from object storage equal the size of the files it read (742,140,775
   and 551,644,151), so the summary's downloaded bytes are right for `gcs`.
6. The summary was written (`raw/ingest_native_sample/summary.json`), in the form of the small run's
   `raw/ingest/summary.json` with three more entries (`file_set`, `files_access`, `separate_service`).
7. The rows per block of the first file of each form (`raw/publish/native_sample/layout.json`): 184 blocks of
   at most 65,433 rows; the largest block is 18 MiB uncompressed for the typed columns and 14 MiB for the lines.
8. The objects of the sample were deleted from the bucket at 16:18:28 UTC (6 objects, none left).

What broke and what was changed:

- The server reports the key of `ORDER BY Timestamp` as `Timestamp` and that of `ORDER BY (Timestamp)` as
  `(Timestamp)`. The definition tables are now created with the key written as the benchmark table has it, and
  the comparison ignores one pair of outer parentheses.
- The structured table's definition changed between two copies (the test indexes of LD7, see above). The
  rehearsal used the copy of 16:04 UTC, which was the definition of `sql/03_structured.sql`.
- Nothing else failed: the named collection works for writing and reading with `gcs` on 26.8.1.969, statements
  of the plan survived on the VM without the workstation, and the masking found nothing to replace in what the
  rehearsal wrote.

### The files of the whole dataset (17:13 to 17:31 UTC)

Stage 2 finished shortly after 17:00 UTC: one part per table, and the fingerprints of the three tables in
`dataset.json`. The files were written and checked in these steps. The commands are given as they were run,
each script with `BENCH_DATASET=large`.

1. **Export**, `bash runs/large/vm.sh run ingest_export 'python3 scripts/export_native.py export'`, 17:13:47
   to 17:23:50 UTC. 30 files per form, one per 60 seconds of `Timestamp` (the last one holds 24 seconds), three
   statements at a time, each on one replica of the first service. A statement is
   `INSERT INTO FUNCTION gcs(bench_gcs, filename = '<path>', format = 'Native') SELECT ... FROM bench.logs_base
   WHERE <the slice> ORDER BY Timestamp, ...`, with `output_format_compression_level = 3` and `max_threads = 8`.
   The typed files select the 14 columns. The line files select `Timestamp` and the line, built with the
   expression of `sql/02_unstructured.sql`. Before each file the rows of its slice are counted, and the count
   must equal what the insert reports as written.
   - The files were written between 17:14:04 and 17:20:46: 7.8 to 20.1 seconds per typed file, 10.2 to 27.2
     seconds per line file, 14,317,163 to 38,242,251 rows per file, 999,979,001 rows per form.
   - The typed columns take 16,212,978,127 bytes (15.10 GiB), the lines 21,753,462,551 bytes (20.26 GiB).
   - Then the fingerprints of what was read, over all rows of `bench.logs_base` (17:20:46 to 17:23:50,
     `raw/publish/native/tables.json`): 999,979,001 rows, `row_fingerprint_sum` 1501959136985030123,
     `other_fields_fingerprint_sum` 3017837530971038992, both as `dataset.json` records them, and for the lines
     as built `line_fingerprint_sum` 6184578356803196046. The export stops if the row total or one of the two
     recorded sums differs.
   - The export read `bench.logs_base` and nothing else. No statement of it read `bench.logs_structured` or
     `bench.logs_unstructured`.
2. **A last test of the changed scripts**, next to the export, on 21 seconds of the data (set `native_check`,
   00:20:00 to 00:20:21, 11,457,330 rows, written 17:14:45 to 17:14:49). The first verification of this set
   stopped with an error of the script, not of the data: `tables.json` had gained an entry of text
   (`lines_built_with`), and the comparison tried to read it as a number. The entry is now left out of the
   comparison. The second verification (17:15:36 to 17:15:54) passed: the fingerprint of the lines in the files
   is the one computed from the base snapshot, and the lines parsed back give the fingerprints of the typed
   files, with no line unparsed. The six objects were deleted at 17:18:10.
3. **Verification on the ingestion service**, `python3 scripts/export_native.py verify` with
   `BENCH_ENV_FILE` naming `runs/large/ingest/.env`, started on the client VM the moment the export had
   ended: 17:23:51 to 17:29:49 UTC, on the three replicas of the ingestion service
   (`raw/publish/native/verify.json`).
   - Every file holds the rows the export counted. No row comes before its predecessor in time (0 of
     999,979,001 in either form), and no file begins before the one before it ends.
   - The typed files together give 999,979,001 rows and the two sums `dataset.json` records.
   - The line files together give `line_fingerprint_sum` 6184578356803196046, the value computed from the base
     snapshot.
   - All lines were parsed back into their 13 values with the statement stage 2 used for the unstructured
     table (`sql/02_unstructured.sql`, `04_round_trip_check`), the 30 files in three groups on the three
     replicas: 999,979,001 rows, 0 lines unparsed, and the two sums are those recorded for
     `bench.logs_unstructured` and those of the typed files. The line files therefore hold what the
     unstructured table holds, although the table was not read.
4. **The first service was released** at 17:26:33 UTC: key reduced to reading and collection dropped at
   17:26:30, scan at 17:26:31, no statement running at 17:26:33 (see "The bucket and the key"). The engineer
   was told when the verification had passed, and started the query benchmark on that message.
5. **Manifest and privacy**, on the workstation: `bash runs/large/vm.sh pull`,
   `python3 scripts/export_native.py manifest` (17:31:21, `ingest/manifest.json`: every file with its rows,
   time range, size and CRC32C as the bucket lists it, the totals, the fingerprints, the result of the
   verification), `python3 scripts/gcs_write_key.py privacy` (17:31:33: the five requests without credentials
   were answered with 403, 403, 401, 403 and 401, and the policy names no member that means everyone),
   `bash runs/large/vm.sh push`.

The records are `raw/publish/native/` (`export.jsonl`, `tables.json`, `verify.json`, `objects.json`) and
`raw/logs/ingest_export.log` and `ingest_verify.log`.

### The measurement on the whole dataset: runs and expected duration

The measurement is one job of the client VM that does not need the workstation,
`bash runs/large/vm.sh run ingest_plan 'bash runs/large/ingest_plan.sh'`, started at 17:31:55 UTC. Its steps,
in the order of the small run: the block layout of the first file of each form; the three main cases; the
three main cases again; the two cases without indexes; the summary. The plan does not check the files again:
it finds the verification that passed at 17:29:49. Every case creates its table in `bench_ingest`, measures
the reading of its input alone, inserts, waits until the background merges have made one part, compares the
row count and the fingerprints of the table with the manifest, and drops the table.

Estimates made before the start, from the rehearsal (rows times 29) and from what stage 2 measured on the first
service, where the last merge of a table into one part took 1,707 s for the structured table and 1,848 s for
the unstructured one. The export and the check of the files had been estimated at 12 to 15 and 6 to 10 minutes
and took 10 and 6.

| Case | Estimate for one run |
|---|---|
| Unstructured | 50 to 60 minutes: about 10 for the insert, the rest for the merges |
| Structured | 40 to 50 minutes |
| Structured, parsed from lines in ClickHouse | 55 to 75 minutes: the parsing alone is about 70 minutes of CPU time |
| Unstructured, no text index | 25 to 35 minutes |
| Structured, no indexes | 30 to 40 minutes |
| The whole plan: the main cases twice, the cases without indexes once | 5.75 to 7.4 hours |

The plan was started twice. The start of 17:31:55 UTC is the first attempt, described next: it was stopped, and
it is not a measurement. The results come from the second start, under the protocol that follows it:
`bash runs/large/vm.sh run ingest_plan2 'bash runs/large/ingest_plan.sh'`, at 21:21:38 UTC, with the records
in `raw/ingest/`. The records of the first attempt were moved to `raw/ingest_attempt1/` before it.

The second attempt took 5 hours and 33 minutes. A run took 48 minutes (unstructured), 38 to 39 (structured),
54 to 56 (parsed), 21 (unstructured, no text index) and 28 (structured, no indexes), each at or below the
lower end of its estimate.

### The first attempt (17:31:55 to 20:42:36 UTC): evidence for a limit on threads, not a measurement

The engineer read the records of the first two cases while the third was running, and found that the
structured insert had used one core where the unstructured insert had used four. The plan was stopped at
20:30:29 UTC. Its three finished cases are kept in `raw/ingest_attempt1/` with the diagnosis in
`raw/ingest_diagnosis/`. They are evidence for what follows. None of their figures is a result, and none is in
`raw/ingest/summary.json`.

**The mechanism.** Two session settings of this server version lower the threads of a statement when the
server has little memory free. Both had their defaults on the service, and the plan did not send them.

| Setting | Value on the service (its default) | Effect |
|---|---|---|
| `max_threads_min_free_memory_per_thread` | 1073741824 (1 GiB) | `max_threads` of a statement is lowered until this much memory is free for each thread, to 1 at the least. It applies to the reading side of an `INSERT ... SELECT` too |
| `max_insert_threads_min_free_memory_per_thread` | 4294967296 (4 GiB) | the same for `max_insert_threads` |

Free memory is the limit of the server (`max_server_memory_usage`, 30,923,764,531 bytes or 28.80 GiB on a
replica of 32 GiB) minus the memory the server tracks at the moment the statement is planned. On this service
the userspace page cache counts as tracked memory (`page_cache_max_size` 28,991,029,248 bytes), and it is
filled by whatever read files or parts before: the check of the files, the read-alone statement of a case, the
merges of the case before. The threads of a statement therefore depended on what had run before it. With the
value 0 a limit is off.

**What each statement got.** Memory is that of the inserting replica in the second before the statement
began, from `system.metric_log` (`raw/ingest_diagnosis/attempt1_memory.jsonl`). The threads allowed are the
whole GiB of free memory, at most 8, and for the insert threads a quarter of that, at most 4. The threads a
statement got are its `ConcurrencyControlSlotsAcquired` plus one. Parts at a time is the sum of the durations
of the `NewPart` events of the insert over its elapsed time.

| Case and statement | Began (UTC) | Memory tracked | Of it page cache | Free of the limit | Threads allowed | Threads it got | Insert threads allowed | Parts written at a time | Elapsed | Cores used |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Unstructured, input alone | 17:32:14 | 9.58 GiB | 8.87 GiB | 19.22 GiB | 8 | 8 | | | 35.7 s | 5.58 |
| Unstructured, insert | 17:32:56 | 9.60 GiB | 8.88 GiB | 19.20 GiB | 8 | 8 | 4 | 3.86 | 512.1 s | 4.44 |
| Structured, input alone | 18:14:10 | 24.27 GiB | 23.41 GiB | 4.53 GiB | 4 | 4 | | | 60.2 s | 2.12 |
| Structured, insert | 18:15:17 | 23.45 GiB | 22.60 GiB | 5.35 GiB | 5 | 5 | 1 | 0.95 | 1,574.5 s | 1.10 |
| Structured parsed from lines, input alone | 19:09:33 | 23.47 GiB | 22.61 GiB | 5.33 GiB | 5 | 5 | | | 863.7 s | 4.81 |
| Structured parsed from lines, insert | 19:24:03 | 23.60 GiB | 22.74 GiB | 5.20 GiB | 5 | 5 | 1 | 0.64 | 2,373.6 s | 2.48 |

Every statement got exactly the threads its free memory allowed. Only the first case, which began with 19 GiB
free, got the eight threads and four insert threads that the measurement states; the two cases after it began
with the page cache full and got four or five threads and one insert thread. The structured insert used less
CPU time than the unstructured one (1,737 s against 2,276 s, for 938 and 934 parts) and took three times as
long, because it wrote one part at a time. The merges to one part took 1,912 s, 1,621 s and 2,304 s.

**The pipelines the server builds.** After the stop, `EXPLAIN PIPELINE` of the statements of the plan was read
on each replica with the settings of the plan, and again with both limits at 0 (20:30:30 to 20:30:46 UTC,
`raw/ingest_diagnosis/attempt1_stopped.jsonl`). The result was the same for all three inserts and for both
read-alone statements of a replica.

| Replica | Memory tracked | Free of the limit | Streams reading the files | Sinks writing parts | With both limits at 0 |
|---|---:|---:|---:|---:|---|
| `elo1s62` | 25,149,566,427 bytes | 5.38 GiB | 5 | 1 | 8 streams, 4 sinks |
| `fbc4lho` | 24,670,832,799 bytes | 5.82 GiB | 5 | 1 | 8 streams, 4 sinks |
| `oc7ybzs` | 25,925,049,869 bytes | 4.65 GiB | 4 | 1 | 8 streams, 4 sinks |

**Why it is not a measurement.** The settings sent were the same for every case, so the statements did not
differ. The state of the replica did, and the order of the cases decided it: the case that ran first was the
only one with its threads. A comparison of these figures would compare a first case with later cases, not one
representation with the other.

**What was done on the service while the third case was in its merges** (20:03:36 to 20:42:01 UTC). Its
figures are disturbed by these statements as well:

| Time (UTC) | What |
|---|---|
| 20:29:34 to 20:29:38 | Read-only statements of the diagnosis: settings, metrics, running statements, the query log of the plan (`raw/ingest_diagnosis/attempt1_running.jsonl`) |
| 20:30:29 | The plan was stopped. The stop ended the shell of the plan and not the process of the running case, which waited for its merges, wrote its record at 20:42:36 and ended. No other case was started |
| 20:30:30 to 20:30:46 | State and `EXPLAIN PIPELINE` on the three replicas (above) |
| 20:32:12 | One statement over `system.part_log`: parts written at a time, per table |
| 20:40:23 to 20:40:38 | The first four files of each form read on two replicas, for the rehearsal set of the corrected protocol |
| 20:41:37 to 20:41:47 | The page cache emptied on all three replicas, and the pipelines read again, as a test of the corrected protocol |

### The protocol of the second attempt (LD8 amended on 2026-12-04, about 20:30 UTC)

Decided by the engineer running the benchmark when the mechanism was known. The cases, their order and their
runs are unchanged. Three things are new, and they are the same for every case.

1. **Both limits are off.** Every read-alone statement and every insert is sent with
   `max_threads_min_free_memory_per_thread = 0` and `max_insert_threads_min_free_memory_per_thread = 0`, next to
   the settings it had (`dataset.json`, `ingest.thread_settings`). This is a deviation from the defaults of the
   service. It restores what the measurement states, eight threads and four insert threads, whatever ran
   before. A run first checks that the server knows both settings and records their values on the service
   (`sessions.jsonl`, `thread_settings`).
2. **The page cache is emptied before every measured statement** (`ingest.drop_page_cache`). Before the
   read-alone statement of a case and again before its insert, `SYSTEM DROP PAGE CACHE` is sent to each of the
   three replicas. Three seconds later the record takes from each replica the memory tracked, the size of the
   page cache, the merges running and what is free of the limit (`ingest.jsonl`, `state`). Once per case would
   not be enough: the read-alone statement fills the cache with up to the size of the files before the insert
   starts. Every measured statement therefore downloads its input, and starts from the same state of memory.
3. **A check in three parts**, so that a statement without its threads cannot pass unnoticed again
   (`ingest.thread_check`):
   - Before a statement is run, its `EXPLAIN PIPELINE` must show eight streams that read the files and, for an
     insert, four sinks that write parts. Otherwise the case stops before the statement.
   - When the insert has ended, both statements must have got their threads: `ConcurrencyControlSlotsAcquired`
     plus one must be at least eight. A rehearsal set with fewer than eight files per form asks for one thread
     per file.
   - The insert must have written at least 3.0 parts at a time on average: the sum of the durations of its
     `NewPart` events over its elapsed time. A case that fails the second or third part stops before its merges
     and is kept in `failed.jsonl`.
   - The third part is not applied to the case that parses the lines during the insert. There the four sinks
     wait for the parser, which is the bottleneck, so fewer parts are in writing at a time although the insert
     has its threads. What was measured for that case is given with the results below.

The summary gives for every run the threads both statements got, the streams and sinks of the insert, the
parts written at a time, and the memory tracked and the page cache of the inserting replica before the insert.

### Rehearsal of the protocol on the first four files (20:45 to 21:21 UTC)

The protocol was run once on a part of the data before the whole dataset, with the plan of the measurement
(`bash runs/large/vm.sh run ingest_rehearsal3 'bash runs/large/ingest_plan.sh native_first4 1 1'`; the
arguments are the set, the first step and one run of the main cases). Records: `raw/ingest_native_first4/`.

- **The set.** `native_first4` is the first four files of each form of the whole set, the records of
  00:00:00 to 00:04:00: 130,274,702 rows, 13.0% of the dataset, 2,120,328,347 bytes of typed columns and
  2,844,590,467 bytes of lines. Nothing was written to the bucket for it. Its rows per file were compared with
  the manifest of the whole set. Its fingerprints were taken from the files themselves, read on the ingestion
  service (20:40:23 to 20:40:38 UTC, `raw/publish/native_first4/verify.json`,
  `ingest/manifest_native_first4.json`). A table of the rehearsal that has these fingerprints therefore holds
  what its four files hold; that the files hold the dataset was shown for the whole set.
- **A first start stopped itself** (20:45:04 UTC). The file check passed and the block layout was read: 502
  blocks of 883 to 65,590 rows in the first file of each form, the largest 18 MiB uncompressed for the typed
  columns and 14 MiB for the lines. Then the first part of the check stopped the first case before any
  statement of it ran, because the check was wrong: it expected one stream per file, four here, and the server
  builds eight sources for a file pattern whatever the number of files that match. The check now asks for
  eight streams before a statement, and for at least one thread per file after it. The log of the stopped
  start is kept (`run_1_main_r1.stopped_by_the_pipeline_check_2045.log`). The second start ran from 20:50:46
  to 21:20:55 UTC.
- **Every case passed.** Each statement had eight streams and, for an insert, four sinks, and got eight
  threads. Before every statement the inserting replica tracked 0.87 to 0.90 GiB of memory with at most
  0.01 GiB of page cache, and had at least 27.90 GiB free of its limit; the two other replicas tracked 0.70
  to 3.00 GiB. Every table had the row count and the fingerprints of the set.

  | Case | Input alone | Insert | CPU of the insert | Peak memory of the insert | Parts written at a time | Merges to one part |
  |---|---:|---:|---:|---:|---:|---:|
  | Unstructured | 9.5 s | 69.1 s | 302 s | 3.53 GiB | 3.65 | 293 s |
  | Structured | 6.3 s | 52.8 s | 225 s | 2.40 GiB | 3.78 | 258 s |
  | Structured, parsed from lines in ClickHouse | 136.8 s | 141.9 s | 757 s | 1.65 GiB | 1.39 | 252 s |
  | Unstructured, no text index | 11.2 s | 23.3 s | 114 s | 3.25 GiB | 3.62 | 132 s |
  | Structured, no indexes | 10.1 s | 34.0 s | 147 s | 2.18 GiB | 3.71 | 187 s |

  These are not results: four files give a statement four streams with work where the whole set gives it
  eight, and 130 million rows need fewer merges than a billion.
- **Why the parsing case is exempt from the third part of the check.** With its eight threads and four sinks
  it wrote 1.39 parts at a time: of the 141.9 s of the insert, one part was in writing for 76.4 s, two for
  57.2 s, and four or five for 1.6 s. The insert took as long as reading and parsing its input alone (136.8 s),
  so the parser sets the pace and the sinks wait for it. The rehearsal of 16:04 UTC shows the same under the
  defaults of the service, when its page cache had not yet filled: 0.98 parts at a time for this case (insert
  51.2 s, input alone 48.6 s) against 3.63, 3.58, 3.32 and 3.40 for the four other cases, every statement
  with eight threads.

### The second attempt on the whole dataset (2026-12-04 21:21:38 to 2026-12-05 02:54:46 UTC)

The plan ran as one job of the client VM and ended with exit code 0 after 5 hours and 33 minutes: the block
layout, the three main cases (to 23:45:00), the three main cases again (to 02:05:42), the two cases without
indexes (to 02:54:42), the summary. No case failed a check, so there is no `failed.jsonl`. Between its start
and its end this work sent no statement to the ingestion service other than those of the plan. Records:
`raw/ingest/` (`ingest.jsonl`, `series.jsonl`, `sessions.jsonl`, the logs of the steps, `summary.json`,
`summary.log`).

**Every run.** Times are UTC: the first four inserts began on 2026-12-04, the other four on 2026-12-05. CPU
of the insert is the CPU time of the statement; the cores are that time over its elapsed time. The merges to
one part are the merge window of the record, in whole seconds.

| Case | Run | Insert began | Input alone | Insert | CPU of the insert | Cores used by the insert | Peak memory of the insert | Parts written | Parts written at a time | Threads: input alone, insert | Merges to one part | CPU of the merges | Size on disk as one part |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| Unstructured | 1 | 21:22:58 | 44.9 s | 527.7 s | 2,343 s | 4.44 | 3.83 GiB | 934 | 3.86 | 8, 8 | 2,263 s | 4,797 s | 53.04 GiB |
| Structured | 1 | 22:11:19 | 34.8 s | 418.2 s | 1,744 s | 4.17 | 2.58 GiB | 934 | 3.84 | 8, 8 | 1,802 s | 5,282 s | 21.06 GiB |
| Structured, parsed from lines in ClickHouse | 1 | 22:59:31 | 595.7 s | 921.6 s | 5,902 s | 6.40 | 2.39 GiB | 934 | 2.35 | 8, 8 | 1,751 s | 5,330 s | 21.04 GiB |
| Unstructured | 2 | 23:46:07 | 39.6 s | 535.6 s | 2,396 s | 4.47 | 3.80 GiB | 934 | 3.86 | 8, 8 | 2,229 s | 4,853 s | 53.04 GiB |
| Structured | 2 | 00:33:53 | 31.8 s | 421.9 s | 1,730 s | 4.10 | 2.58 GiB | 933 | 3.83 | 8, 8 | 1,781 s | 5,295 s | 21.06 GiB |
| Structured, parsed from lines in ClickHouse | 2 | 01:21:36 | 591.2 s | 883.4 s | 5,844 s | 6.62 | 2.49 GiB | 935 | 2.31 | 8, 8 | 1,725 s | 5,303 s | 21.04 GiB |
| Unstructured, no text index | 1 | 02:06:55 | 45.7 s | 191.7 s | 870 s | 4.54 | 3.41 GiB | 934 | 3.65 | 8, 8 | 937 s | 2,263 s | 23.62 GiB |
| Structured, no indexes | 1 | 02:27:38 | 32.2 s | 276.4 s | 1,144 s | 4.14 | 2.34 GiB | 933 | 3.75 | 8, 8 | 1,293 s | 4,088 s | 12.54 GiB |

**Per case, as `summary.json` gives it.** The mean of the runs; for the peak memory the larger of the two.

| Case | Runs | Insert | CPU of the insert | CPU of reading the input alone | Peak memory of the insert | CPU of the merges | Peak memory of a merge | Downloaded |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Unstructured | 2 | 531.6 s | 2,369 s | 211 s | 3.83 GiB | 4,825 s | 2.17 GiB | 20.26 GiB |
| Structured | 2 | 420.0 s | 1,737 s | 136 s | 2.58 GiB | 5,289 s | 2.24 GiB | 15.10 GiB |
| Structured, parsed from lines in ClickHouse | 2 | 902.5 s | 5,873 s | 4,165 s | 2.49 GiB | 5,317 s | 2.23 GiB | 20.26 GiB |
| Unstructured, no text index | 1 | 191.7 s | 870 s | 204 s | 3.41 GiB | 2,263 s | 0.32 GiB | 20.26 GiB |
| Structured, no indexes | 1 | 276.4 s | 1,144 s | 134 s | 2.34 GiB | 4,088 s | 0.50 GiB | 15.10 GiB |

**How far the two runs of a case differ**, as the difference over the mean:

| Case | Insert | CPU of the insert | Merges to one part | CPU of the merges |
|---|---:|---:|---:|---:|
| Unstructured | 1.5% | 2.2% | 1.5% | 1.2% |
| Structured | 0.9% | 0.8% | 1.2% | 0.2% |
| Structured, parsed from lines in ClickHouse | 4.2% | 1.0% | 1.5% | 0.5% |

What the records show besides the figures:

- **Threads.** Every statement had eight streams and every insert four sinks before it ran, and every
  statement got eight threads (`ConcurrencyControlSlotsAcquired` 7).
- **State.** Before every statement the inserting replica tracked 0.88 to 0.95 GiB of memory with at most
  0.003 GiB of page cache, and had at least 27.8 GiB free of its limit. The two other replicas tracked 0.71
  to 4.94 GiB.
- **Content.** Every one of the eight tables held 999,979,001 rows and the fingerprints of the manifest: the
  line fingerprint 6184578356803196046 for the tables of lines, the sums 1501959136985030123 and
  3017837530971038992 for the typed tables, those parsed from the lines included.
- **Parts at a time.** 3.65 to 3.86 in the six runs that do not parse. The parsing case wrote 2.35 and 2.31:
  one or two parts were in writing for 522 s of 922 s and for 536 s of 883 s, three for 346 s and 306 s. With
  eight streams the parser still sets the pace: the insert takes 1.5 times as long as reading and parsing its
  input alone.
- **Against the first attempt.** With its threads the structured insert takes 418.2 s and 421.9 s. In the
  first attempt, with one insert thread, the same statement took 1,574.5 s. The unstructured insert, which
  had its threads in both attempts, took 512.1 s then and 527.7 s and 535.6 s now.
- **Replicas.** Every measured statement of every run, the reading of the input alone and the insert, ran on
  the same replica (`elo1s62`), so a difference between replicas cannot enter the comparison of the cases or
  of the runs. Whether that replica is as fast as the two others was not tested: no statement of this
  measurement ran on more than one. The merges ran on all three. Per million rows merged (`cpu_us` over
  `rows` of the `MergeParts` entries of `part_log` in `ingest.jsonl`) the three replicas needed CPU time
  within 4% to 7% of each other in the six runs of the main cases, and within 11% and 12% in the two runs
  without indexes. These are merges of different parts, not the same work. `fbc4lho` needed the most in five
  runs, `elo1s62` in two, `oc7ybzs` in one. The CPU of all merges of a case differs by at most 1.2% between
  its two runs, although the shares of the replicas differ between the runs (`fbc4lho` merged 19% and 32% of
  the rows in the two unstructured runs).
- **Two figures of the summary that must be read with care.** `summary.json` also carries, per run, the mean
  cores and the peak tracked memory of the inserting replica during the insert (`avg_cores`,
  `peak_replica_memory_bytes`, from the per-second series). The cores (6.8 to 7.7 as means of a case) include
  the merges that run during the insert. The memory (14.8 to 24.8 GiB in the eight runs) includes the page
  cache of the replica, which fills again while the insert runs, so it does not say what an insert needs. The
  memory of the insert is `peak_memory_bytes`, the peak of the statement.

### Sizes: the tables of the measurement against the benchmark tables (2026-12-05, 02:55 to 03:20 UTC)

As one part, the tables of the measurement are smaller than the benchmark tables of the first service, which
hold the same rows under the same definitions: 53.04 against 59.14 GiB (unstructured) and 21.06 against
25.27 GiB (structured), 6,552,362,022 and 4,529,031,876 bytes less (6.10 and 4.22 GiB; 4.21 as the difference
of the rounded sizes). A case drops its table when its record is written. After the plan, the indexed and the
not indexed table of each kind were therefore built once more from the first four files (the set
`native_first4`, 130,274,702 rows, 13% of the dataset) with the statement and the settings of the measurement,
merged to one part by the background merges, checked against the fingerprints of the set, read with the
function that read the benchmark tables (`table_report` of `scripts/table_sizes.py`) and dropped
(`runs/large/ingest_sizes.py build`, 02:55:11 to 03:12:34 UTC, `raw/ingest/table_sizes_native_first4.jsonl`).
`ingest_sizes.py compare` puts them next to `raw/compression/compression.json` and next to the whole tables
of the measurement (`raw/ingest/table_sizes.json`). Measured, in bytes per row:

| | Unstructured: benchmark table | Four files | Four files, no text index | Structured: benchmark table | Four files | Four files, no indexes |
|---|---:|---:|---:|---:|---:|---:|
| Columns of the table | 25.443 | 25.374 | 25.374 | 13.401 | 13.502 | 13.502 |
| `_block_number` | 2.542 | 0.039 | 0.039 | 1.933 | 0.039 | 0.039 |
| `_block_offset` | 3.573 | 0.040 | 0.040 | 2.659 | 0.041 | 0.041 |
| Skip indexes | 31.939 | 31.352 | 0 | 9.143 | 9.242 | 0 |
| Marks and primary key | 0.002 | 0.002 | 0.002 | 0.004 | 0.004 | 0.004 |
| All | 63.500 | 56.806 | 25.454 | 27.139 | 22.829 | 13.587 |

- **The difference is the two columns the service adds to every part.** The parts of both services hold
  `_block_number` and `_block_offset`, with the same type and 8 bytes per row each before compression.
  Compressed they take 6.12 and 4.59 bytes per row in the benchmark tables and 0.08 in the tables filled from
  the files. Scaled to 999,979,001 rows that is 5.62 of the 6.10 GiB (92.1%) and 4.20 of the 4.22 GiB (99.6%).
  No query of the benchmark names these columns.
- **What is measured and what is scaled.** The figures per row are those of the four-file tables. The figure
  for the whole dataset is that figure times the rows of the dataset. The reason it may be scaled: per row,
  the whole tables of the measurement had 0.25% more bytes (unstructured) and 0.96% fewer (structured) than
  the four-file tables, and the two without indexes 0.37% and 0.88% fewer.
- **The indexes of the whole tables.** In the four-file tables the table without indexes is the indexed
  table less its indexes, to within 2,000 bytes. The whole tables of the measurement with and without
  indexes therefore give the size of their indexes as the difference of the two: 31,587,156,496 bytes for the
  text index on `Line` against 31,938,277,154 on the first service, 0.33 GiB of the 6.10 (5.4%); and
  9,142,888,076 bytes for the four indexes of the structured table against 9,142,787,677, no difference.
- **Not attributed:** 0.15 GiB of the 6.10 (2.5%) and 0.02 GiB of the 4.22 (0.4%). They are what is left of
  the difference between the whole tables without their indexes when the scaled block columns are taken
  away, so they hold the columns of the table, the marks, and the error of that scaling. The figures do not
  say more, and they do not say why the text index is 1.1% smaller here.
- **Why the two columns differ was not tested.** They record for each row the block it was inserted with and
  its position in that block, so their content follows from the order in which the rows arrived, and that
  order differed: files in time order through one statement here; the base snapshot, in three time slices on
  three replicas at once, on the first service (stage 2, "Steps 2 and 3"). The base snapshot holds them with
  6.77 bytes per row.
- **Settings and codec.** On the ingestion service the merge tree settings `enable_block_number_column` and
  `enable_block_offset_column` are 1, changed from the default 0 (`system.merge_tree_settings`; nothing in
  this work sets them), and `add_minmax_index_for_block_number_column` and
  `add_minmax_index_for_block_offset_column` are 0. The kept records of the first service hold its server
  settings and query settings, not its merge tree settings; its parts hold both columns. The parts of both
  services were written with the default codec `ZSTD(1)` (`raw/config/final_parts_default_codec.txt` for the
  first service).
- The tables parsed from the lines (21.04 GiB) are 0.02 GiB (0.1%) smaller than the structured ones of the
  measurement. They were not read by column.

### The end of the measurement (2026-12-05, 03:13 to 03:25 UTC)

| Time (UTC) | Step | Result |
|---|---|---|
| 03:13 | Identifiers masked on the client VM (`runs/large/mask_identifiers.py`), records pulled to the workstation (03:13:23) and checked there | nothing to replace on the VM, nothing found on the workstation |
| 03:21:21, 03:21:36 | `gcs_write_key.py scan ingest` on the workstation and on the client VM, the last scan while the key was known | 475 and 481 logged statements of the ingestion service read, none with the key; 1,274 and 558 files read, none with the key |
| 03:21:53 | `gcs_write_key.py collection ingest --drop` | no replica lists `bench_gcs` |
| 03:21:58 to 03:22:04 | `gcs_write_key.py delete` | HMAC key deleted (03:21:58), role on the bucket removed (03:22:02), service account deleted (03:22:04), the three entries removed from `runs/large/.env` |
| 03:22:08 | `gcs_write_key.py status` | no account, no role on the bucket, no key, no entry in `.env`, the bucket not readable by everyone |
| 03:22:29 | The same asked of `gcloud` directly, counts only | no service account of that name, no HMAC key of it in any state; the policy of the bucket has four bindings, the project's own roles, none for the account or for everyone; public access prevention enforced; 60 objects, all under `native/`, 37,966,440,678 bytes |
| 03:22:51 | `gcs_write_key.py privacy` | the five requests without credentials: 403, 403, 401, 403, 401 |
| 03:23:42 to 03:23:44 | `runs/large/ingest_cleanup.py --drop` | before: the two empty definition tables, no table in `bench_ingest`, no statement, no merge. Dropped: the two tables, `bench_ingest`, `bench` |
| 03:24:34 | `runs/large/vm.sh push` | the copy of `runs/large/.env` on the client VM holds no key entry (03:24:38) |
| 03:24:51 | `runs/large/ingest_cleanup.py` | on each of the three replicas the database `default` alone and no table; no statement, no merge; three replicas with 26.8.1.969 |

Records: `raw/publish/access_key.log`, `raw/publish/privacy_checks.jsonl`, `raw/ingest/cleanup.json`.

- **The ingestion service** was left running and idle, for the engineer to stop. This work did not stop,
  scale or delete a service. The three named collections it still lists (two named collections of the
  platform and `default_replicated_database`) are not of this work. The record writes the two as
  `<platform-collection-1>` and `<platform-collection-2>`.
- **The bucket** keeps its 60 files, 30 per form, and is private as before.
- **The summary** can be written again from the kept records: `ingest_test.py summary`, run on a copy of
  `ingest.jsonl`, `series.jsonl` and `sessions.jsonl` on the workstation, gives a file identical to
  `raw/ingest/summary.json`.
- **Last checks on the workstation (03:25 UTC).** `mask_identifiers.py --check` finds no identifier under
  `raw/`. No file other than the private env files holds the cloud project id or the address of a service
  account (`scripts/gcs_write_key.py` builds the address when it runs, from the name of the account and the
  project `gcloud` is set to). For the default dataset nothing has changed: what `ingest_test.py` builds for
  it is identical to what the script built before this work, the protocol of the second attempt is off for
  it, and its summary written again from the kept raw files is identical to `raw/ingest/summary.json`.
  `python3 scripts/verify_report.py` reports `8233 checks, 2 problems`; both are about the report page, which
  is another stage's work: its version note is not `version.json`, and it holds the small dataset alone.

## The measurement harness on this service (2026-12-04, prepared while stage 2 built the tables)

The harness of the small run (`scripts/bench.py` and its companions) now measures by LD6 on this service. The
work was done while stage 2 loaded and merged the tables, on a scratch copy of both tables and without a
restart. **Nothing in this section is a benchmark result. The baseline and the sweep have not been run.** What
only a restart can show is listed under "What a restart still has to prove"; the measurement therefore starts
with one trial group.

How a service reads table data is now a property of the dataset: the block `protocol` of `dataset.json`
(`read_path`, `cold_run_settings`, `clear_caches_extra`, `readiness_requires_one_version`,
`baseline_size_gib`). Without that block every script behaves as it did for the small run ("The default
dataset is unchanged" below).

### A group on this service

| Step | Replica | Sent with | What it is |
|---|---|---|---|
| Restart | | | The service is stopped and started through the control plane; the harness then waits until it is ready |
| Count check | primary | | Rows of both tables from part metadata against the 999,979,001 of `dataset.json`; no table file is opened. A session also starts with `SELECT count()` on both tables |
| State, caches emptied, state | both measuring replicas | | The state of the primary as it came back is recorded, every cache is emptied on both measuring replicas, and three seconds later the state of the primary is recorded again |
| Run 1 | primary | the query settings and `force_read_through_distributed_cache = 0` | **Cold.** The replica reads everything from object storage itself |
| Runs 2 to 5 | primary | the query settings | The service's default read path. **Hot** is the fastest of the four. Run 2 is at the same time the first run on the default path on this replica |
| Run 6 | second | the query settings | The first run on the second replica, on the default path |

- Unchanged from the small run: five runs on one replica and one on a second; the order (Q1 to Q10, the
  structured table first for odd queries, the unstructured first for even ones); the query settings
  (`use_query_cache = 0`, `enable_parallel_replicas = 0`, `max_parallel_replicas = 1`,
  `use_skip_indexes_on_data_read = 0`, `max_execution_time = 1800`) with the condition cache on; a run that
  was served by another replica than the one asked, or by more than one, is invalid; nothing is retried.
- Run 2 and run 6 are both a first run on the default path, but not the same thing. Run 1 leaves marks,
  primary index, text index and query conditions in memory on the primary and nothing in its page cache, so
  run 2 starts with those in memory and without table data. The second replica has nothing of the query in
  memory before run 6. Both receive their table data from the cache servers. The report code
  (`scripts/build_report.py`) shows run 2 as a figure of its own, "regional", next to cold, hot and second
  (run 6).
- The three replicas are in three availability zones (during the test `4fh94bn` in us-east-2a, `mxke3jv` in
  us-east-2c, `uj212n6` in us-east-2b), and a replica reads only from the cache servers of its own zone.
  Run 2 and run 6 of a group therefore go through different cache servers. The zone of each measuring replica
  is recorded with every group. The trial showed later that a restart places the replicas in the zones anew
  ("The trial" below).
- Replica roles. All three replicas are on the measured version, where the small run's service had two. The
  rule is the small run's: the measuring replicas are the first two by name among those on the measured
  version, here `4fh94bn` and `mxke3jv`; they alternate as primary from query to query (odd queries the first,
  even queries the second), and both tables of a query use the same primary. `uj212n6` answers no measured
  query and its caches are not emptied. The rule is applied again after every restart: if the control plane
  brings back other pods, the first two by name are taken and the change is written to
  `raw/results/events.jsonl`.

### Ready

A group starts when all of this holds: the control plane reports `running`; exactly three replicas answer;
each reports the memory of the session as its cgroup limit; all report one server version, on `26.8.`; no
merge and no mutation is running on any replica, in any table; and the same three replicas were seen on four
probes in a row, five seconds apart. The wait is limited to 30 minutes. The version condition is new
(`readiness_requires_one_version`): the small run's service never had one version. When it is the only
condition not met for ten minutes, the session stops and names the versions, because waiting does not change
a version.

### Caches emptied after the restart

On each of the two measuring replicas, in this order, and all accepted by 26.8.1.969 in the `DROP` spelling:
`SYSTEM DROP FILESYSTEM CACHE`, `MARK CACHE`, `INDEX MARK CACHE`, `PRIMARY INDEX CACHE`,
`UNCOMPRESSED CACHE`, `INDEX UNCOMPRESSED CACHE`, `TEXT INDEX CACHES`, `QUERY CONDITION CACHE`,
`QUERY CACHE`, `PAGE CACHE`, `MMAP CACHE`, `COMPILED EXPRESSION CACHE`,
`DISK METADATA CACHE s3WithKeeperDiskWithCache`, and then `SYSTEM UNLOAD PRIMARY KEY`.

- The first twelve and the last are the list of the small run. `PAGE CACHE` is the one that holds table data
  on this service. `FILESYSTEM CACHE` stays in the list although the local disk cache holds nothing here.
- `DISK METADATA CACHE <disk>` is added for this service (`clear_caches_extra`). The server keeps in memory
  which objects make up each file of a part; the statement emptied that (6,852 entries before, 1 after). The
  disk named is the one of the tables.
- Not run: `SYSTEM DROP DISTRIBUTED CACHE` (LD6). The parser of this version offers further cache statements,
  among them for connections, the S3 client, DNS and encryption headers; none of them is on the path of a
  read from a MergeTree table. No statement unloads the column statistics of a part (see below).

### What is recorded

- State of a replica, in `groups.jsonl`: the primary as it came back from the restart, before run 1 and after
  run 5; the second replica before run 6. The fields of the small run, and in addition the bytes and cells of
  the page cache, running mutations, and the cache servers the replica knows, in the region and in its zone.
  The local disk cache is still listed, to show that it holds nothing.
- Before each of runs 2 to 5 a short state is read on the primary (page cache, mark cache, condition cache
  entries, running merges, mutations and queries). It reads counters the server keeps in memory and no
  table, so it cannot change what the next run finds.
- Per run, in `runs.jsonl`, next to the query log row with all its counters as in the small run:
  `extra_settings` (what was sent on top of the query settings), `state_before`, `read_path_expected` (cold or
  default), `first_run_on_default_path`, `read_path_failed` (what does not hold; empty if the run is what it
  is meant to be), `read_path_note`, and `read_path`:

| Field of `read_path` | Counter of the query log | Meaning |
|---|---|---|
| `replica_read_from_object_storage_bytes`, `replica_object_storage_requests` | `ReadBufferFromS3Bytes`, `S3GetObject` | Read from object storage by the replica itself. The default path never does this |
| `page_cache_hits`, `page_cache_misses` | `PageCacheHits`, `PageCacheMisses` | Blocks found and not found in the page cache |
| `read_through_page_cache_bytes` | `PageCacheReadBytes` | Bytes read through the page cache, found there or not; bytes read twice count twice |
| `received_from_cache_servers_bytes`, `cache_server_data_packets` | `DistrCacheReceivedDataPacketsBytes`, `DistrCacheReceivedDataPackets` | Received from the cache servers |
| `cache_servers_had_bytes` | `DistrCacheServerCachedReadBufferCacheReadBytes` | What the cache servers read out of their own cache for it |
| `cache_servers_fetched_from_object_storage_bytes` | `DistrCacheServerCachedReadBufferObjectStorageReadBytes` | What they fetched from object storage at that moment |
| `local_disk_cache_bytes` | `CachedReadBufferReadFromCacheBytes` + `CachedReadBufferReadFromSourceBytes` | Read through the local disk cache; expected to be 0 |
| `mark_cache_hits`, `mark_cache_misses`, `loaded_primary_index_files`, `query_condition_cache_hits` | the counters of the same names | What the run found in memory of marks, primary index and query conditions |
| `compressed_bytes_read`, `selected_parts`, `loaded_part_statistics` | `ReadCompressedBytes`, `SelectedParts`, `LoadedStatisticsMicroseconds` above 0 | |

- When the cache servers had everything, what they read out of their cache equals what the replica received.
  When they had to fetch, their two counters add up to more than was received (1.00 to 1.77 times in the
  tests): they fetch more than was asked for.
- The configuration snapshot of a session (`raw/config/<tag>_<size>g.json`) also holds the server and query
  settings of this read path and the page cache and cache server metrics of every replica.

### The checks on every run

- **Run 1 is cold only if its query log row shows it.** The replica read from object storage itself (bytes
  and requests above 0), it loaded mark files, there was no hit in the query condition cache, and neither the
  page cache nor the cache servers were used. One exception is accepted and noted on the run: the column
  statistics of the part (next section), within one block of the page cache, two packets and 1 MiB per part
  read. A run 1 that does not show this is marked invalid with the reason and gives no cold figure, like a
  failed cold proof in the small run; `cold_run_proven` in the group record says which it was.
- **A run on the default path made no request to object storage itself.** For runs 2 and 6 in addition: there
  was a page cache miss, that is, the page cache did not hold the data of the query. A run that fails this
  is not made invalid; it carries the reason.
- Any byte read through the local disk cache fails either check.

### What the forced setting does to marks, indexes and statistics

Checked on the scratch tables (one wide part each), with every cache emptied before:

- With `force_read_through_distributed_cache = 0` the replica reads column data, mark files, the primary index
  and the files of the text index (header, dictionary blocks, posting lists) from object storage itself. Such
  a run has no page cache event and no cache server event at all, while it loads mark files
  (`MarkCacheMisses`, `LoadedMarksFiles`), the primary index (`LoadedPrimaryIndexFiles`) and, where the query
  uses it, the text index (`TextIndexHeaderCacheMisses` and the reads that follow). This held in 18 of the 20
  groups of the final test.
- One file does not follow the setting: the column statistics of a part (`statistics.packed`; this service
  writes them for every column, `auto_statistics_types = basic, uniq_v2`). The server loads them on its
  default path whatever the query sets, the first time a query plans over the part on that replica, and keeps
  them in memory. No cache statement unloads them. A restart does, and a part that has just been written has
  none loaded. A run 1 that has to load them shows one read of that file through the page cache and the cache
  servers: 12,488 bytes for the structured table (14 columns) and 4,875 bytes for the unstructured one (2
  columns), in one packet, with one page cache miss followed by hits on the same block. In every test session
  this was the first run 1 on each table after its part had been written. After a restart it is to be
  expected in every run 1.
- `LoadedStatisticsMicroseconds` is not a reliable sign of this load: in one test the same read of 4,875 bytes
  came without it. The check therefore goes by size (the allowance above), not by that counter.
- Run 1 leaves the page cache empty, because a read that bypasses the cache servers does not fill it
  (`use_page_cache_for_disks_without_file_cache = 0`). That is why run 2 is a first run on the default path.
- A query that stops early can touch other blocks in a later run: Q6 on the unstructured table had 7 page
  cache misses in run 3 of the final test. Runs 3 to 5 of every other group found everything in the page
  cache.
- `system.remote_data_paths` cannot be used on this service: a filtered query on it ran for more than two
  minutes, and a lookup of one path did not answer within 20 seconds. `scripts/restart_cache_probe.py` no
  longer reads it on this read path. `system.blob_storage_log` held no rows for the scratch parts.

### Test on scratch tables (no restart)

- The scratch database `harness_scratch` held both proposed tables on twelve seconds of the dataset (the 9
  second window and three seconds around the trace of Q10), built from the source table with the expressions
  of the proposal (`sql/00_harness_scratch.sql`): 6,659,746 rows per table, each table one wide part
  (structured 118 MB of data and 63 MB of indexes, unstructured 207 MB and 214 MB). It was dropped at 16:02
  UTC and is gone on every replica.
- `runs/large/harness_test.py prepare` wrote a dataset folder outside the repository that points the ten
  query pairs at the scratch tables, and the harness ran on it with `--no-restart --clear-caches`. Readiness
  ignored merges for these sessions only (`test_allow_background_activity`, written into every record),
  because stage 2 was loading and merging on the same replicas. No statement stopped, started or scaled
  anything, and none cancelled or blocked a merge. The times of these sessions mean nothing.
- Final session, 15:45 to 15:59 UTC: all ten pairs, 20 groups, 120 runs (`raw/harness_test/scratch_session.txt`
  and `.json`: one line per run, then one line per group).

| Check | Holds in |
|---|---|
| Run 1 was logged by the server with `force_read_through_distributed_cache = 0`, runs 2 to 6 without it | 20 of 20 groups, 100 of 100 runs |
| Run 1 read from object storage itself, loaded mark files and the primary index, had no condition cache hit | 20 of 20 |
| Run 1 had no page cache event and no cache server event at all | 18 of 20; the other two read only the statistics file (Q1 on each table) |
| Run 1 accepted as cold by the harness | 20 of 20 |
| Runs 2 to 6 made no request to object storage | 100 of 100 |
| Runs 2 and 6 had page cache misses and received their table data from the cache servers | 40 of 40 |
| Run 2 loaded no mark file and no primary index; run 6 loaded both on the second replica | 20 of 20; 20 of 20 |
| Runs 3 to 5 had no page cache miss and received nothing from the cache servers | 59 of 60 (Q6 unstructured, run 3) |
| The fourteen cache statements were accepted on both measuring replicas | 20 of 20 groups |
| The six runs of a group returned the same result; both tables of a pair returned the same result | 20 of 20 groups; 10 of 10 pairs |

The pair of Q5 (full-text search: marks, primary index and text index are read in both tables), final session:

| Table | Run | Replica | Page cache hits / misses | Read through the page cache MiB | From the cache servers MiB (they had / they fetched) | From object storage by the replica MiB (requests) | Mark files loaded | Primary index loaded | Condition cache hits |
|---|---|---|---|---|---|---|---|---|---|
| structured | 1 | `4fh94bn` | 0 / 0 | 0 | 0 | 19.8 (112) | 10 | 1 | 0 |
| structured | 2 | `4fh94bn` | 63 / 26 | 21.9 | 23.4 (9.0 / 28.4) | 0 (0) | 0 | 0 | 2 |
| structured | 3 to 5 | `4fh94bn` | 83 to 101 / 0 | 21.9 | 0 | 0 (0) | 0 | 0 | 2 |
| structured | 6 | `mxke3jv` | 69 / 40 | 22.5 | 24.7 (10.0 / 34.7) | 0 (0) | 10 | 1 | 0 |
| unstructured | 1 | `4fh94bn` | 0 / 0 | 0 | 0 | 163.9 (252) | 6 | 1 | 0 |
| unstructured | 2 | `4fh94bn` | 30 / 168 | 169.3 | 166.2 (162.2 / 9.0) | 0 (0) | 0 | 0 | 1 |
| unstructured | 3 to 5 | `4fh94bn` | 189 / 0 | 165.4 | 0 | 0 (0) | 0 | 0 | 1 |
| unstructured | 6 | `mxke3jv` | 21 / 178 | 166.3 | 168.3 (162.2 / 19.0) | 0 (0) | 6 | 1 | 0 |

- Earlier sessions of the same afternoon (15:19 to 15:44 UTC) are what showed the statistics file: the first
  version of the check accepted nothing on the default path in run 1 and rejected the runs that loaded
  statistics. A last pair (Q6, 16:00 to 16:02 UTC, `raw/harness_test/scratch_zone_check.txt`) exercised the
  record of the zones.
- A group without a restart took 40 seconds, of which 27 to 31 pass before run 1 (readiness probes, count
  check, states, the fourteen statements on two replicas).

### The default dataset is unchanged

- `runs/large/harness_dryrun.py` runs the harness for the default dataset without connecting to anything: the
  HTTP layer and the control-plane call are replaced by recorders with canned answers, and a resize, a sweep
  session, a baseline session, a hot session and the count check are played through. The scripts as they were
  before the change and the scripts as they are now give the same output, byte for byte: 590 calls (477
  statements with their settings and the replica each is sent to, 107 control-plane calls), 17 files written,
  105 lines printed. The output of the old scripts is kept as `raw/harness_test/default_dataset_dry_run.json`
  (SHA-256 `c03b42c6ddf30524c4cec8279e7e9b043295758843fcaa75d85b6cce487faef7`), so the comparison can be
  repeated at any time.
- With the `protocol` block of this run switched on, the same dry run shows what changes: the cold setting on
  run 1 of the groups that empty the caches and on no other statement, a short state before runs 2 to 5, the
  state of the second replica before run 6 and the lookup of the zones.
- On the client VM (Python 3.12.3) all changed scripts compile and both dry runs give the same output as on
  the workstation. This was done in a folder of its own on the VM, which was removed afterwards; the VM's copy
  of the repository was not touched while stage 2 was using it.
- `scripts/results_tables.py` still prints the tables of the small run exactly as they stand in its
  `methodology.md` (6,712 characters, compared).
- `runs/large/harness_readiness_test.py` plays the readiness wait against scripted answers, with a counter in
  place of the clock: ready after four probes with one version; an error after ten minutes with two versions
  or with one version that is not the measured one; waiting on while a merge runs or the memory is not the
  expected one.

### What changed in which file

| File | Change |
|---|---|
| `scripts/bench.py` | The read path as a property of the dataset. On this one: run 1 sent with the cold-run settings; the state with page cache, mutations and cache servers; a short state before every run; the `read_path` record and the checks; run 1 invalid when not proven cold; readiness with one version; cache statements of the dataset added to the list; the zone of the cache servers per group. For both datasets: a catalog whose row count is not the dataset's is refused. A switch for tests lets readiness ignore merges |
| `scripts/snapshot_config.py` | On this read path the snapshot also holds its server and query settings and the page cache and cache server metrics |
| `scripts/results_tables.py` | Baseline size from `dataset.json`; one group of columns per figure of the report code; on this read path the wording, the object storage column of the cold table from the replica's own reads, and a table of where the bytes of runs 1, 2, 6 and of the hot run came from |
| `scripts/sweep.sh` | The logs go to the dataset's folder (`raw/results/logs/`) |
| `scripts/restart_cache_probe.py`, `scripts/cache_clear_lab.py` | Usable on this read path: no `system.remote_data_paths`, the caches in memory in place of the disk cache. Not needed so far |
| `runs/large/dataset.json` | The block `protocol` |
| `runs/large/harness_test.py`, `runs/large/sql/00_harness_scratch.sql` | The test on scratch tables. `summary` also reads the trial group and any session of the measurement |
| `runs/large/harness_dryrun.py`, `runs/large/harness_readiness_test.py` | The two checks that connect to nothing |
| `runs/large/raw/harness_test/` | Outputs of the scratch statements, the summaries of the test sessions, the kept dry run |

`scripts/chsql.py`, `scripts/bench_settings.py`, `scripts/compare_protocols.py` and
`scripts/lifecycle_probe.py` were not changed.

### What a restart still has to prove: the trial group

The test above skipped the restart. The first group of the measurement is therefore a trial: the Q5 pair under
the tag `trial` (two groups, two restarts), read with `harness_test.py summary`. Q5 reads marks, primary index
and text index in both tables, and its unstructured query reads the line column of the largest window, so it
is also one of the heaviest groups. The trial has to show:

1. Stop and start through the control plane work for this service from the client VM, the service comes back
   as three replicas of 32 GiB on one version, and how long stop, start and readiness take here.
2. Which pods come back. The harness handles the same names and new ones alike; `4fh94bn` and `mxke3jv` are
   expected to measure.
3. What a replica holds when it comes back: an uptime of seconds, an empty page cache, no marks, no primary
   key and no condition cache entry (`cache_state_after_restart`), and the same on the second replica before
   run 6.
4. Every cache statement is accepted on a restarted replica, `DISK METADATA CACHE` with the name of the disk
   included.
5. Run 1 on the real one-part tables passes the check after a restart. Open in particular: how large the
   statistics file of a part of a billion rows is (the allowance is `DEFAULT_PATH_ALLOWANCE` in
   `scripts/bench.py`), whether the server's own refresh of statistics loads it before run 1, and whether a
   restarted server reads anything else of a part on its default path inside the first query. A run 1 that
   fails carries the numbers.
6. Run 2 has page cache misses and receives its data from the cache servers without a request to object
   storage; run 6 the same, and it loads marks and the primary index on the second replica.
7. The service is quiet after a restart: no merge and no mutation in any table, so that readiness is reached
   in seconds (open point 3 below).

The first resize of the sweep has to show that 24, 16, 12 and 8 GiB per replica are accepted for this service,
that every replica then reports exactly that memory, and what the limit of the page cache is at each size (in
the configuration snapshot of each session).

### Time

- A restart on the small run's service took 250 seconds at the median and 308 on average (stop 154, start 72,
  ready 18 at the median; one in ten took 11 minutes or more), a resize 4 to 5.5 minutes and once 12. This
  service is assumed to be similar until the trial says otherwise.
- After the restart a group needs about 20 seconds for the count check, the states and the cache statements,
  then its six runs.
- The six runs, extrapolated from the scratch session by the rows in the window of each query: the
  unstructured queries over the largest window (Q1, Q5, Q9) read about 23 GiB each and should need 4 to 7
  minutes per group, those over the 864 second window (Q2, Q3, Q7) about 12 GiB and 2 to 3 minutes, the
  others less than a minute; the structured queries read at most about 3 GiB and should need less than a
  minute per group at 32 GiB. Run 1 reads from object storage at roughly 0.3 to 0.4 GB per second on 8
  threads (probe of Phase 1).
- Baseline (20 groups): about 100 minutes of restarts, 25 to 30 of unstructured runs, 5 of structured runs, 10
  of overhead: **2 to 3 hours**.
- Sweep (four sizes, ten structured groups each, a resize before each size): 60 to 80 minutes per size,
  **4 to 5.5 hours**. The small run needed 47 to 71 minutes per size.
- With the trial (15 minutes) and the resize back to 32 GiB: **7 to 9 hours**, of which five to six are
  restarts. The limit of 30 minutes per query is far away.

### Starting the measurement

When stage 2 has finished and both tables are one part each:

```
bash runs/large/vm.sh push
bash runs/large/vm.sh run trial 'python3 scripts/bench.py run --size 32 --tag trial --clear-caches --queries q05'
bash runs/large/vm.sh status trial
bash runs/large/vm.sh sh 'python3 runs/large/harness_test.py summary runs/large trial trial'
bash runs/large/vm.sh run baseline 'python3 scripts/bench.py run --size 32 --tag baseline --clear-caches'
bash runs/large/vm.sh run sweep 'bash scripts/sweep.sh 24 16 12 8 && python3 scripts/bench.py resize --size 32'
bash runs/large/vm.sh sh 'python3 runs/large/mask_identifiers.py'
bash runs/large/vm.sh pull
BENCH_DATASET=large python3 scripts/results_tables.py
```

- Every session verifies the row counts of both tables before its first query and stops if they are not
  999,979,001; every group verifies them again from part metadata after its restart.
- One session at a time, and nothing else on the service meanwhile: a session restarts the service. The
  baseline has to be complete before the sweep starts.
- The logs on the VM are `raw/logs/trial.log`, `raw/logs/baseline.log` and `raw/logs/sweep.log`, and for the
  sweep one log per size in `raw/results/logs/`. A session that stopped can be started again with the same
  command: groups already recorded are skipped. One group again: `--queries q0N --reps <table> --force`; the
  latest attempt of a group is the one that counts.
- In the summary a run 1 that is not proven cold reads `NOT cold` with the reason and `INVALID`, and the last
  column of each group line says whether run 1 is proven cold. The same command with `baseline baseline` in
  place of `trial trial` lists the 120 runs of the baseline.
- `results_tables.py` prints the tables; `--update` writes them into this file between the two marker lines
  that the small run's `methodology.md` has, and which are not in this file yet.

### Open points, and how they were decided

Three points were left open when the harness was ready. Decided by: the engineer running the benchmark,
2026-12-04 17:30 UTC, before the trial.

1. **The allowance for the statistics file in run 1 stands.** A run 1 whose only read through the default path
   is the column statistics file of the part stays valid, with the bytes noted on the run. The alternative, to
   reject every run 1 that touches the default path at all, may reject every run 1 after a restart. The trial
   shows the size of that file for a part of a billion rows; if it were above 1 MiB per part and replica, the
   measurement would stop before the baseline.
2. **`SYSTEM DROP DISK METADATA CACHE` stays in the list of this run.** It is a difference from the list of the
   small run.
3. **Readiness stays strict.** It counts merges in every table of the service. At 15:48 UTC the source table
   `otel.otel_logs` had 5 parts and the base snapshot `bench.logs_base` 13, and a merge of either would have
   held up a group or run next to it. By 17:30 UTC all four user tables were one part each, so no merge of a
   user table can start. Merges of the server's own log tables count as in the small run; should they hold
   readiness up for long, the `system` database is left out of the check for this run and that is recorded.

Two points remain as they are:

4. The largest unstructured queries read about 23 GiB; the page cache holds at most 27 GiB and gives way to
   query memory. Their hot runs may still receive part of their data from the cache servers. The record of
   every run shows how much, and the table of bytes prints it for the hot run.
5. Readiness stops a session after ten minutes when the replicas are not on one version of 26.8.

## The measurement on this service: trial, baseline and sweep (2026-12-04, from 17:33 UTC)

The first large service was handed to the measurement at 17:30 UTC, after stage 2 and the export of the
ingestion measurement had ended on it. From then on nothing else ran on it. The decisions on the three open
points of the harness are recorded under "Open points, and how they were decided" above.

State before the first query, 17:33 to 17:34 UTC:

- `SELECT count()` on both tables: 999,979,001 rows each, the number of `dataset.json`.
- Control plane `running`; three replicas on 26.8.1.969 with 32 GiB and 8 vCPU each; no merge, no mutation, no
  query. All four user tables one wide part each. The structured table carried its four indexes (text on
  `Body`, minmax on `AmountCents` and `GrpcStatusCode`, bloom filter on `TraceId`).
- The copy of the code on the client VM was identical to the workstation's (dry run of the push).

### The trial (17:34 to 17:52 UTC)

The Q5 pair under the tag `trial`: two groups, two restarts, twelve runs, every run valid, the same result in
all twelve. The summary is kept as `raw/harness_test/trial.txt` and `.json`; the records carry the tag `trial`
and are no part of the baseline, which measures the pair again. Against the seven points of "What a restart
still has to prove":

1. **Restart.** Stop 158.4 and 158.2 seconds, start until `running` 77.3 and 41.0, ready 20.9 and 20.8 later:
   257 and 220 seconds. Three replicas of 32 GiB on 26.8.1.969 both times.
2. **Pods and zones.** The same three pods came back, and `4fh94bn` and `mxke3jv` measured. Their zones did
   not stay: `4fh94bn` was in us-east-2a during the test of the afternoon, in us-east-2c after the first
   restart and in us-east-2a after the second; `mxke3jv` in us-east-2c during the test and in us-east-2b after
   both restarts. A start places the replicas in the zones anew, so the cache servers a replica reads from
   change from group to group. What the cache servers of a zone hold of a query therefore depends on what was
   read in that zone before; every run records how much they held and how much they fetched.
3. **What a replica holds when it comes back** (uptime 37 and 35 seconds): 120 and 163 MiB in the page cache
   (618 and 731 blocks), 116 and 677 KB of marks, 8 and 4 entries in the condition cache, 762 KB in the local
   disk cache, no primary key in memory. The harness had read no table by then (readiness and the count check
   read no table file), so this is what the server reads for itself after a start. The fourteen statements
   emptied it: three seconds later the page cache held 16 KB and 6.6 MiB, the condition cache nothing. The
   server goes on reading for itself; run 1 found none of it (point 5). The second replica, emptied at the
   same moment and idle until run 6, held 39 and 121 MiB in its page cache by then (64 and 450 seconds after
   its start) and no primary key; run 6 found nothing of the query there (point 6).
4. **Statements.** All fourteen were accepted on both measuring replicas after both restarts.
5. **Run 1 is cold.** Both passed the check. The replica read 1,610 MiB (structured) and 23,524 MiB
   (unstructured) from object storage itself, loaded the mark files and the primary index, and had no hit in
   the condition cache. On the default path came only the statistics file: 13,002 bytes for the structured
   part and 4,611 bytes for the unstructured one, one packet each, with one page cache miss and then one hit
   per further column that has statistics (13 and 1). That is kilobytes, as on the scratch tables (12,488 and
   4,875 bytes), and far below the 1 MiB per part and replica at which the measurement would have stopped.
   `LoadedStatisticsMicroseconds` was 0 in both runs.
6. **Runs 2 and 6** made no request to object storage, missed the page cache for all their table data and
   received it from the cache servers; run 6 loaded the mark files and the primary index, run 2 neither.
7. **Quiet.** No merge and no mutation before any run; ready 21 seconds after `running`.

| Table | Run | Replica, zone | Time ms | Page cache hits / misses | From the cache servers MiB (they held / they fetched) | From object storage by the replica MiB (requests) | Mark files loaded | Rows read |
|---|---|---|---|---|---|---|---|---|
| structured | 1 | `4fh94bn`, us-east-2c | 10,459 | 13 / 1 | 0.01 (0.01 / 0) | 1,609.7 (2,197) | 10 | 834,420,736 |
| structured | 2 | `4fh94bn`, us-east-2c | 4,955 | 179 / 1,589 | 1,588.0 (108.0 / 1,604.0) | 0 (0) | 0 | 114,688,000 |
| structured | 3 to 5 | `4fh94bn`, us-east-2c | 2,872 to 2,896 | 1,714 to 1,719 / 0 | 0 | 0 (0) | 0 | 114,688,000 |
| structured | 6 | `mxke3jv`, us-east-2b | 6,936 | 1,654 / 1,618 | 1,612.7 (256.8 / 1,593.9) | 0 (0) | 10 | 834,420,736 |
| unstructured | 1 | `4fh94bn`, us-east-2a | 137,715 | 1 / 1 | 0.004 (0.004 / 0) | 23,524.3 (35,110) | 6 | 957,923,328 |
| unstructured | 2 | `4fh94bn`, us-east-2a | 108,176 | 298 / 23,513 | 23,516.0 (142.0 / 23,477.0) | 0 (0) | 0 | 957,923,328 |
| unstructured | 3 to 5 | `4fh94bn`, us-east-2a | 55,081 to 55,378 | 19,328 to 20,660 / 3,115 to 4,438 | 3,119.0 to 4,438.0 (all held) | 0 (0) | 0 | 957,923,328 |
| unstructured | 6 | `mxke3jv`, us-east-2b | 108,423 | 267 / 23,535 | 23,527.4 (132.3 / 23,503.1) | 0 (0) | 6 | 957,923,328 |

Three things the trial showed beyond the list. None of them changes the protocol; all three are in the records
of every run.

- **In the first runs on the default path the cache servers did not hold the data.** In runs 2 and 6 of both
  groups they held 1 to 16 percent of what the replica received and fetched the rest from object storage while
  they served the query. "First run through the regional cache" is in these groups a run in which the regional
  cache had to fetch. It was still faster than run 1 (4,955 against 10,459 ms, 108,176 against 137,715 ms):
  the cache servers of a zone fetch faster than one replica does. With the zones changing at every restart,
  later groups can meet cache servers that hold their data and others that do not; the share held is printed
  with the figures of runs 2 and 6 (`harness_test.py figures`).
- **The hot runs of the largest unstructured queries are not served from memory alone** (point 4 of the open
  points). The query reads 22.7 GiB of compressed data; the page cache of a 32 GiB replica levelled at about 22
  GiB, and each of runs 3 to 5 missed 13 to 19 percent of its blocks and received 3.0 to 4.3 GiB again from the
  cache servers, which held all of it. The three runs took 55.1 to 55.4 seconds. This is the hot state this
  service reaches for that query at 32 GiB.
- **The condition cache changes what the structured Q5 reads after run 1**: 834 million rows in runs 1 and 6,
  115 million in runs 2 to 5. The unstructured query reads 958 million rows in every run.

Times: the structured group took 4.9 minutes, the unstructured one 12.4, of which 8.7 were its six runs. The
estimate for the baseline stays at 2 to 3 hours.

### The baseline at 32 GiB (17:55 to 19:47 UTC)

All ten pairs on both tables under the tag `baseline`: 20 groups, 20 restarts, 120 runs, in 111 minutes. The
session verified both row counts with `SELECT count()` before its first query (999,979,001 each) and every
group verified them again from part metadata after its restart. Its configuration snapshot is
`raw/config/baseline_32g.json`; one line per run and per group is kept as `raw/harness_test/baseline.txt` and
`.json`. No group failed a check, so none was repeated: every group has one attempt.

| Check | Holds in |
|---|---|
| The run returned its result; no time limit, no memory limit, no error | 120 of 120 runs |
| Run 1 accepted as cold: read from object storage by the replica itself, mark files and primary index loaded, no condition cache hit, and on the default path the statistics file alone (13,002 bytes structured, 4,611 bytes unstructured) | 20 of 20 groups |
| Runs 2 to 6 made no request to object storage | 100 of 100 |
| Runs 2 and 6 missed the page cache and received their table data from the cache servers | 40 of 40 |
| Run 2 loaded no mark file and no primary index; run 6 loaded both | 20 of 20; 20 of 20 |
| Runs 3 to 5 had no page cache miss | 56 of 60 (Q5 unstructured, runs 3 to 5: 3,307 to 6,663 blocks; Q6 unstructured, run 3: 1 block) |
| Served by the replica asked and by no other, nothing read through the local disk cache | 120 of 120 |
| The fourteen cache statements were accepted on both measuring replicas | 20 of 20 groups |
| The six runs of a group returned the same result; both tables of a pair returned the same result | 20 of 20 groups; 10 of 10 pairs |
| No merge and no mutation running when the state before the run was read | 118 of 120 (Q2 unstructured run 4: two merges; Q9 unstructured run 4: one). The four user tables are one part each, so these were merges of the server's own log tables |

- **Restarts.** Stop 148 to 168 seconds (median 158), start 41 to 62 (median 54), ready 15.6 to 51.7 (median
  15.8; three times between 31 and 52): 215 to 261 seconds per restart, median 230, together 77 of the 111
  minutes. The same three pods came back every time, on 26.8.1.969, and `4fh94bn` and `mxke3jv` measured in
  every group. Readiness never waited long, so the `system` database stayed in the check.
- **What the replicas held.** After a restart (uptime 28 to 66 seconds) the primary held 126 to 194 MiB in its
  page cache and 4 to 27 condition cache entries, and no primary key. Three seconds after the statements it
  held 0 to 17.6 MiB, no primary key, and no condition cache entry in 16 groups (1, 5, 9 and 16 in the other
  four, from what the server reads for itself). No run 1 used any of it: the page cache events of every run 1
  are the one read of the statistics file, and no run 1 had a condition cache hit. The second replica held 0
  to 120 MiB before run 6 and no primary key.
- **Zones.** Over the 20 restarts `4fh94bn` was 9 times in us-east-2a, 3 times in us-east-2b and 8 times in
  us-east-2c; `mxke3jv` 7, 10 and 3 times.

The figures of the baseline are in the generated tables under "Result tables" below. What the records show
beyond the figures:

1. **The largest unstructured queries run their hot runs on four or five threads instead of eight.** Q1, Q5
   and Q9 read 22.7 GiB of compressed data from the unstructured table. After run 2 that data fills the page
   cache (21.2 to 22.9 GiB before runs 3 to 5), and the server then finds 4.4 to 5.9 GiB of memory available
   and lowers the number of threads of the next query to one per GiB, rounded down: its log says "Lower number of threads for
   query to 5 (8 requested)" or "to 4" for all nine of these runs, and "Reading approx. 957923328 rows with 5
   streams" or "4 streams". The runs then use 5.0 or 4.0 cores, where the other hot runs of the baseline that
   take a second or more use 7.2 to 7.9. No other run of the baseline was lowered. The effect on the hot
   figures: Q5 55.2 seconds with five threads (69.1 and 68.8 with four), Q9 68.9 with five (85.0 and 85.4 with
   four), Q1 44.1 to 44.2 with five. For Q1 the fastest of runs 2 to 5 is run 2 (42.8 seconds), which read
   everything through the cache servers with eight threads: its hot figure and its figure for the first run on
   the default path are the same run. The three runs of the trial that were lowered are listed with these nine
   in `raw/harness_test/baseline_threads_text_log.tsv`. This is what a 32 GiB replica does with a query whose
   data nearly fills its memory; the structured queries read at most 1.9 GiB and are not affected.
2. **The page cache does not hold all of Q5 on the unstructured table.** Besides the 22.7 GiB of the line
   column the query reads the text index, and runs 3 to 5 received 3.2 to 6.5 GiB again from the cache servers,
   which held all of it. Q1 and Q9 found everything in the page cache.
3. **What the cache servers held in runs 2 and 6 varies from group to group.** Of the 40 first runs on the
   default path, the cache servers held less than a fifth of what the replica received in 11, between a fifth
   and four fifths in 17, and more than four fifths in 12; what they did not hold they fetched from object
   storage during the run. Which case a run met depends on the zone its replica came up in and on what had
   been read there before (validation, trial, earlier groups). The figures for run 2 and run 6 are therefore
   not all figures of one state. Examples: Q3 structured, run 2 with everything held, 1,698 ms; run 6 with 4
   percent held, 4,436 ms. Q2 unstructured, run 2 with nothing held, 27,468 ms, which is longer than its cold
   run (25,186 ms). `harness_test.py figures` prints the share and the zone for every one of these runs.
4. **The cold time of a query follows how the replica asks object storage for the data.** The unstructured
   queries that aggregate without a filter on the line (Q1, Q2, Q3) read in requests of 8.6 MiB: 2,692 requests
   and 48.7 seconds for 22.7 GiB. Those that filter on the line (Q4, Q5, Q7, Q8, Q9) read in requests of 0.66
   to 0.68 MiB at 220 to 260 requests per second: 35,093 requests and 136.8 seconds for the same 22.7 GiB in
   Q5. The structured queries read in requests of 0.1 to 2.2 MiB, at up to 237 per second. The limit of the service
   (`s3_max_get_rps = 800`) was never reached and no request waited for it.
5. **Q10 is slower on the structured table in every first run.** Cold 5,566 against 926 ms, run 2 2,995
   against 75 ms, run 6 5,590 against 475 ms; hot 11 against 22 ms. The first run on a replica has to evaluate
   the bloom filter on `TraceId` for the 60,843 granules of the window before it reads a row, and then reads
   the 317 granules that the filter leaves (`raw/explain/index_usage.json`). For that it fetched 471.5 MiB from
   object storage in run 1, index and data together (it follows the forced setting; nothing of it came through
   the default path), and 0.51 GiB from the cache servers in run 6. The unstructured table finds the trace
   through its text index on the line, reads 11 granules and fetched 17.1 MiB in run 1. In run 2 the condition
   cache has narrowed the structured read to 7 granules, and the time goes into 52 blocks that the cache
   servers fetch.

None of this makes the sweep pointless or wrong: the structured table is 5.0 times faster cold and 16.7 times
faster hot in the geometric mean, every run is valid, and the two figures of the criterion (run 1, and the
fastest of runs 2 to 5) are measured as LD6 defines them. Point 1 has to be read with the hot figures of Q1, Q5
and Q9. A control session measured these three pairs again with the limit on threads switched off ("The control
session" below); the figures of the baseline stay those measured here, under the defaults of the service.

### The sweep: the structured table at 24, 16, 12 and 8 GiB (19:55 to 23:42 UTC)

One session per size under the tag `sweep`. A session stops the service, sets the three replicas to the size,
starts it, waits until it is ready, verifies both row counts with `SELECT count()` (999,979,001 each, in all
four sessions) and runs the ten structured groups with the protocol of the baseline: restart and emptying of
the caches per group, run 1 forced to object storage, runs 2 to 5 on the default path, run 6 on the second
replica. The unstructured side of every ratio is the baseline at 32 GiB. Each session has its configuration
snapshot (`raw/config/sweep_<size>g.json`), its log (`raw/results/logs/sweep_<size>g.log`) and its summary
(`raw/harness_test/sweep_<size>g.txt` and `.json`). The figures of all sizes are kept as
`raw/harness_test/figures.txt` and are in the generated tables under "Result tables".

| Size per replica | vCPU per replica | Resize: stop, scale, start, ready | Session | Restart per group: range, median | Geometric mean of the ten ratios, cold | hot | Limit of 1.10 |
|---|---|---|---|---|---|---|---|
| 24 GiB | 6 | 226 s | 19:58 to 20:42 | 215 to 266 s, 233 s | 0.239 | 0.076 | met, cold and hot |
| 16 GiB | 4 | 683 s | 20:54 to 21:45 | 210 to 697 s, 230 s | 0.311 | 0.097 | met, cold and hot |
| 12 GiB | 3 | 215 s | 21:53 to 22:38 | 210 to 251 s, 227 s | 0.381 | 0.123 | met, cold and hot |
| 8 GiB | 2 | 220 s | 22:46 to 23:42 | 220 to 685 s, 236 s | 0.502 | 0.166 | met, cold and hot |

Every size met the limit, cold and hot. The smallest size of the sweep, 8 GiB and 2 vCPU per replica, is
therefore the smallest that met it; the sweep found no size that fails. At 8 GiB the cold ratios of three
queries are above 1 or close to it: Q10 13.1 (12,094 against 926 ms; the bloom filter index, as in the
baseline), Q2 1.10 (27,594 against 25,186 ms) and Q1 1.09 (53,242 against 48,669 ms); Q3 is at 0.99. The
largest hot ratio at 8 GiB is 0.69 (Q2). At 24, 16 and 12 GiB the only ratio above 1 is the cold one of Q10
(6.26, 8.22 and 9.40).

The checks, per session:

| Check | 24 GiB | 16 GiB | 12 GiB | 8 GiB |
|---|---|---|---|---|
| The run returned its result and is valid | 60 of 60 | 60 of 60 | 60 of 60, run 1 of Q8 by the check as restated (next section) | 60 of 60 |
| Run 1 accepted as cold; on the default path the statistics file alone (13,002 bytes, 13 page cache hits, 1 miss) | 10 of 10 | 10 of 10 | 10 of 10, Q8 as above | 10 of 10 |
| The fourteen cache statements were accepted on both measuring replicas | 10 of 10 | 10 of 10 | 10 of 10 | 10 of 10 |
| Row counts right after each restart (from part metadata) | 10 of 10 | 10 of 10 | 10 of 10 | 10 of 10 |
| Runs 2 to 6 made no request to object storage | 50 of 50 | 50 of 50 | 50 of 50 | 50 of 50 |
| Runs 2 and 6 missed the page cache and received their table data from the cache servers | 20 of 20 | 20 of 20 | 20 of 20 | 20 of 20 |
| Run 2 loaded no mark file and no primary index; run 6 loaded both | 10 and 10 of 10 | 10 and 10 of 10 | 10 and 10 of 10 | 10 and 10 of 10 |
| Runs 3 to 5 had no page cache miss | 30 of 30 | 30 of 30 | 30 of 30 | 30 of 30 |
| Served by the replica asked and by no other, nothing through the local disk cache | 60 of 60 | 60 of 60 | 60 of 60 | 60 of 60 |
| The six runs of a group returned the same result, and it is the baseline's | 10 of 10 | 10 of 10 | 10 of 10 | 10 of 10 |
| No merge and no mutation running when the state before the run was read | 53 of 60 | 60 of 60 | 60 of 60 | 59 of 60 |

No group was run again in the sweep: every group has one attempt.

- **Replicas replaced by the control plane.** Three starts brought a new pod in place of one of the three, and
  each of them took about eight minutes longer than the others. The resize to 16 GiB (683 seconds, against 215
  to 226 for the other three) came back with `qba61e6` in place of `uj212n6`, which had never measured. The
  restart of the Q9 group at 16 GiB (ready 473 seconds after `running`, against 16 to 21 otherwise) came back
  with `z3ho31f` in place of `4fh94bn`, which had measured since the trial; the harness takes the first two
  replicas by name, so from that group on `mxke3jv` and `qba61e6` measured (`raw/results/events.jsonl`). The
  restart of the Q3 group at 8 GiB (ready 461 seconds) came back with `cemdkhl` in place of `z3ho31f`, which
  never measured. Each time the group ran once the service was ready, on replicas of the session's size and of
  26.8.1.969, the caches were emptied as usual (the replicas were then up for about eight minutes instead of
  half a minute and held 11 and 298 MiB in the page cache before the statements), and every check held. A
  replaced pod takes its text log with it (see "Threads" below).
- **Merges of the server's own log tables.** Seven state readings at 24 GiB saw one or three merges (Q2 run 2,
  Q8 runs 2 to 5, Q9 run 4, Q10 run 2), one at 8 GiB saw three (Q7 run 3). The four user tables are one part
  each. Readiness, which waits for a moment without a merge on any replica, was reached 15.6 to 20.9 seconds
  after `running` in every restart except the two replacements, so the `system` database stayed in the check
  in every session.
- **What the replicas held.** After a restart the primary held 110 to 332 MiB in its page cache (11 MiB after
  the replacement at 16 GiB) and no primary key; three seconds after the statements 0 to 18 MiB. No run 1 used
  any of it. The page cache held at most 2.1 GiB before a run 3 to 5, at every size.
- **What the cache servers held in runs 2 and 6.** Less than a fifth, a fifth to four fifths, more than four
  fifths of what the replica received: 3, 8 and 9 of 20 runs at 24 GiB; 0, 2 and 18 at 16 GiB; 0, 4 and 16 at
  12 GiB; 0, 0 and 20 at 8 GiB. By the time of the smaller sizes the cache servers of all three zones held what
  the structured queries read, because the earlier sessions had read it there. The figures of runs 2 and 6 at
  16 GiB and below are those of a regional cache that holds the data; at 24 GiB and in the baseline they are
  mixed. Neither run enters the criterion.
- **Zones.** As in the baseline the measuring replicas came up in another zone from group to group (`mxke3jv`
  over the four sessions: 17 times us-east-2a, 11 times us-east-2b, 12 times us-east-2c).
- **Which replica ran which query.** Runs 1 to 5 of a group run on one replica. At 24 GiB every query ran on
  the replica it had in the baseline: the odd queries on `4fh94bn`, the even ones on `mxke3jv`. At 16 GiB Q1 to
  Q8 did; Q9 ran on `mxke3jv` and Q10 on `qba61e6`. At 12 and 8 GiB the odd queries ran on `mxke3jv` and the even
  ones on `qba61e6`. The replicas are not equally fast: "One replica needs more CPU time for the same work"
  below says what that does to single ratios, and why it changes no verdict.

### The check of run 1, restated after the 12 GiB session

Run 1 of Q8 at 12 GiB (22:30 UTC, replica `qba61e6`, 1,261 ms) failed the check of the harness and was recorded
as invalid. It had read 19.2 MiB from object storage in 64 requests, loaded its mark files and the primary
index, had no hit in the condition cache, and had received on the default path the 13,002 bytes of the
statistics file with 13 page cache hits and one miss, like every other run 1 on the structured table. It failed
on one number: the 13,002 bytes had arrived in 3 packets. The allowance for the statistics file (decision 1
under "Open points, and how they were decided") had been written into the harness as at most one page cache
miss, at most 1 MiB and at most 2 packets per part read.

What every run 1 of the measurement received on the default path (62 runs: the trial, the baseline and the four
sweep sessions):

| Table | Bytes from the cache servers | Page cache hits | Page cache misses | Bytes read through the page cache | Packets | Runs |
|---|---|---|---|---|---|---|
| structured | 13,002 | 13 | 1 | 92,642 | 1 | 47 |
| structured | 13,002 | 13 | 1 | 92,642 | 2 | 3 |
| structured | 13,002 | 13 | 1 | 92,642 | 3 | 1 |
| unstructured | 4,611 | 1 | 1 | 6,780 | 1 | 10 |
| unstructured | 4,611 | 1 | 1 | 6,780 | 2 | 1 |

The bytes and the page cache events are the same in every run of a table. Only the number of packets differs,
and it says how the cache server sent the file, not what the run received.

Decided by: the engineer running the benchmark, 2026-12-04, after the 12 GiB session and before the 8 GiB
session started. The run received exactly the statistics file and is cold in the sense of LD6. The group was
not run again and nothing was measured again: the cold figure of Q8 at 12 GiB is that of this run. The rule is
restated as what it means: per part read, at most one page cache miss and at most 1 MiB from the cache servers.
The number of packets stays in the note of the run and is no criterion.

How it was carried out:

- The 8 GiB session ran with the harness as it was. None of its ten run 1 received the file in more than one
  packet.
- After it, the packet criterion was taken out of `DEFAULT_PATH_ALLOWANCE` in `scripts/bench.py`, and a command
  `bench.py recheck` was added. It re-evaluates the stored records with the check as it is now, from the
  counters each record holds: for every run it recomputes what failed, the note and whether the run is invalid,
  and for every group whether run 1 is proven cold. A record whose values change keeps the old ones under
  `check_before_restatement`, with the time and the reason.
- It was applied once, at 23:43:54 UTC, over all sessions recorded by then: 62 runs sent as cold runs, 310 runs
  on the default path, 62 groups. One run record and one group record changed, those of Q8 at 12 GiB. The other
  371 run records and 61 group records are byte for byte what they were, and a second pass changes nothing.
  The output with the SHA-256 of both files before and after is kept as
  `raw/harness_test/check_restatement.txt`; the summary of the 12 GiB session shows the earlier verdict next
  to the present one.
- The control session (below) ran with the restated rule. Its six run 1 received the statistics file in one
  packet each. `bench.py recheck` without `--apply` after it (00:53 UTC, and on the workstation's copy after the
  pull) re-evaluated all 68 groups and changes nothing. Over all 68 runs sent as cold runs the table above reads
  50, 3 and 1 runs for the structured table and 13 and 1 for the unstructured one.

### Threads: what the server gave each run

Found by the engineer running the benchmark in the records of the baseline, after it had ended. Point 1 of the
baseline above describes the same runs from the text log. This section adds the mechanism and a check that
every session now carries; the control session has its own section below. The figures of the baseline are
those measured under the defaults of the service; nothing in this section changes them.

**The mechanism.** Server 26.8 lowers the number of threads of a query when little memory is free. The setting
is `max_threads_min_free_memory_per_thread`. Every replica of this service reports it as 1,073,741,824 bytes
(1 GiB), its default, not changed (`raw/config/thread_control_settings.txt`, read on every replica at 23:47
UTC, before the control session). The server describes the setting itself (`system.settings`, kept as
`raw/config/thread_setting_description.txt`): free memory is `max_server_memory_usage` less the memory tracked
by the global memory tracker; if it is less than `max_threads` times the value, `max_threads` becomes the
largest N for which N times the value is at most the free memory, and at least 1; the value 0 switches the
limit off. The documentation of the setting, as read by the engineer running the benchmark, adds that the free
memory is taken once, when the plan of the query is built. On this service the page cache is memory the server
tracks. `max_server_memory_usage` is 28.8 GiB on a replica of 32 GiB (0.9 of its memory) and the page cache may
hold up to 27.0 GiB, so a query whose data fills the page cache finds little free memory at its next run. The
server writes it into its text log: "Lower number of threads for query to 5 (8
requested)", and the read step of that query then names 5 streams. That line exists for twelve runs, nine of
the baseline and three of the trial. Before each of them the page cache held 21.2 to 22.9 GiB, the server named
4.4 to 5.9 GiB of available memory in the same query, and the number of threads is that figure rounded down, in
all twelve.

**The check.** A query that runs on all threads of its replica acquires as many CPU slots as the replica has
vCPU, less one (`ConcurrencyControlSlotsAcquired` in the query log record of the run). The summary of every
session lists the runs that acquired fewer. `harness_test.py threads` adds the reason from the text log of the
service: the line that lowers the threads, the line in which the read step names its streams, and for a read
in the order of the table's key one line per stream. A replica that the control plane replaces takes its text
log with it, so the lines were read after the baseline, after the 12 GiB and the 8 GiB session and after the
control session, and are kept (`raw/harness_test/threads_text_log.tsv`); the table is
`raw/harness_test/threads.txt`, every run is in `threads.tsv`. Of the 408 runs of all sessions 347 have a line;
the other 61 ran on `4fh94bn` or `qba61e6`, which were replaced before the lines of those runs had been read.
Where no line exists, the number of marks the run selected stands in. The slots are in the record of every
run.

| Session | vCPU per replica | Runs | All slots (vCPU less one) | Fewer: threads lowered for lack of free memory | Fewer: a read with one stream |
|---|---|---|---|---|---|
| Trial, 32 GiB | 8 | 12 | 9 | 3 | 0 |
| Baseline, 32 GiB | 8 | 120 | 95 | 9 | 16 |
| Sweep, 24 GiB | 6 | 60 | 50 | 0 | 10 |
| Sweep, 16 GiB | 4 | 60 | 50 | 0 | 10 |
| Sweep, 12 GiB | 3 | 60 | 50 | 0 | 10 |
| Sweep, 8 GiB | 2 | 60 | 50 | 0 | 10 |
| Control, 32 GiB, limit switched off | 8 | 36 | 36 | 0 | 0 |

The runs that acquired fewer:

- **Lowered for lack of free memory**, all of them repeated runs on the unstructured table at 32 GiB: Q1 runs 3
  to 5 (4 slots, five threads); Q5 runs 3 and 5 (3 slots, four threads) and run 4 (4 slots); Q9 runs 3 and 5 (3
  slots) and run 4 (4 slots); in the trial Q5 runs 3 to 5 (4 slots each).
- **A read with one stream**, which acquires no slot, the same runs at every size: Q6 on the structured table,
  all six runs (10 marks in one range, read in the order of the key by one stream); Q10 on the structured
  table, runs 2 to 5 (7 marks once the condition cache has narrowed the read; runs 1 and 6 read 317 marks on
  all threads); and in the baseline Q10 on the unstructured table, all six runs (11 marks in five ranges). The
  text log names the one stream for each of these runs whose replica still existed when the log was read. For
  four runs on the replaced `4fh94bn` (run 6 of Q6 structured at 32, 24 and 16 GiB, run 6 of Q10 unstructured)
  the marks stand in. Every run that acquired all its slots selected at least 59 marks.

**No structured run at a reduced size was given fewer threads than its replica has vCPU**, apart from the
reads with one stream, which have one thread at 32 GiB as well. The structured queries keep at most 2.1 GiB in
the page cache. The smallest free memory the server named for a structured run was 20.0 GiB at 24 GiB (6
vCPU), 12.7 GiB at 16 GiB (4 vCPU), 7.4 GiB at 12 GiB (3 vCPU) and 4.2 GiB at 8 GiB (2 vCPU), each well above
one GiB per vCPU. (At 24 and 16 GiB the server's figure exists for the 30 and 36 runs whose replica was not
replaced; the slots are in the record of every run.) On this read path the smaller sizes give up nothing to
this limit.

### The control session: Q1, Q5 and Q9 without the limit on threads (2026-12-04 23:48 to 2026-12-05 00:47 UTC)

Asked for by the engineer running the benchmark, to put a number on what the limit of the last section does to
the hot figures of the three largest unstructured queries. The baseline stays as measured: its figures are
those under the defaults of the service, and they are the figures of the result tables. The control has its own
tag, `thread_control`, and is in no table of the baseline or the sweep.

**What ran.** After the last session of the sweep the service was set back to 32 GiB per replica ("The closing
steps" below). The session ran Q1, Q5 and Q9 on both tables with the protocol of the baseline, unchanged: six
groups, a restart and the emptying of the caches per group, run 1 forced to object storage, runs 2 to 5 on the
default path, run 6 on the second replica. One setting was added to every run, run 1 and run 6 included:
`max_threads_min_free_memory_per_thread = 0`. It is in the session record, in every group and in
`extra_settings` of all 36 runs, and the query log of the server names it among the settings of these 36 runs
and of no other run of the measurement. Before the session every replica reported the setting as 1,073,741,824
with its default unchanged, `max_server_memory_usage` 30,923,764,531, `max_server_memory_usage_to_ram_ratio`
0.9, `page_cache_max_size` 28,991,029,248 and `page_cache_min_size` 104,857,600, and a query sent with the
setting 0 saw 0 (`raw/config/thread_control_settings.txt`, 23:47:33 UTC). Kept: the configuration snapshot
`raw/config/thread_control_32g.json`, the log `raw/logs/thread_control.log`, the summary
`raw/harness_test/thread_control.txt` and `.json`, and the comparison with the baseline
`raw/harness_test/thread_control_against_baseline.txt` (`harness_test.py control`).

| Check | Holds in |
|---|---|
| The run returned its result and is valid | 36 of 36 runs |
| Run 1 accepted as cold; on the default path the statistics file alone (13,002 and 4,611 bytes, one packet each) | 6 of 6 groups |
| The fourteen cache statements were accepted on both measuring replicas | 6 of 6 groups |
| Both row counts by `SELECT count()` before the first query; from part metadata after each restart | 999,979,001 each; 6 of 6 |
| Runs 2 to 6 made no request to object storage | 30 of 30 |
| Runs 2 and 6 missed the page cache and received their table data from the cache servers | 12 of 12 |
| Run 2 loaded no mark file and no primary index; run 6 loaded both | 6 of 6; 6 of 6 |
| Runs 3 to 5 had no page cache miss | 13 of 18 (Q5 unstructured, runs 3 to 5: 13,189 to 14,052 blocks; Q9 unstructured, run 3: 66 blocks, run 5: 1,363) |
| Served by the replica asked and by no other, nothing read through the local disk cache | 36 of 36 |
| The six runs of a group returned the same result, and it is the baseline's | 6 of 6 groups |
| No merge and no mutation running when the state before the run was read | 33 of 36 (Q5 structured run 2, Q9 structured runs 3 and 6: one merge each, of the server's own log tables) |
| The run acquired all CPU slots of its replica (7: eight threads) | 36 of 36 |

No group failed a check, so none was run again.

**Replicas and restarts.** The session started on `cemdkhl`, `mxke3jv` and `qba61e6`. The restart of its first
group came back with `zwl21lh` in place of `cemdkhl` (ready 458 seconds after `running`), so `cemdkhl`, which
the session had chosen together with `mxke3jv`, never measured. The restart of the Q9 structured group came
back with `ypz2jiv` in place of `qba61e6` (ready 463 seconds). Runs 1 to 5 of all six groups ran on `mxke3jv`;
run 6 ran on `qba61e6` in the groups of Q1 and Q5 and on `ypz2jiv` in those of Q9 (`raw/results/events.jsonl`).
In the baseline runs 1 to 5 of these three queries ran on `4fh94bn`, which the control plane replaced during
the 16 GiB session, and run 6 on `mxke3jv`. Restarts: stop 148 to 168 seconds, start 56 to 77, ready 15.6 to
15.7 in four groups and 458 and 463 in the two with a new pod: 220 to 677 seconds, median 245, together 38 of
the 59 minutes. In runs 2 and 6 the cache servers held less than a fifth of what the replica received in 4 of
12 runs, between a fifth and four fifths in 6, more in 2.

Times of runs 1 to 6 in milliseconds, with the threads in brackets where the run had fewer than eight:

| Query | Table | Session | Run 1 | Run 2 | Run 3 | Run 4 | Run 5 | Run 6 |
|---|---|---|---|---|---|---|---|---|
| Q1 | unstructured | baseline | 48,669 | 42,827 | 44,141 (5) | 44,196 (5) | 44,229 (5) | 45,028 |
| Q1 | unstructured | control | 54,632 | 54,914 | 31,643 | 31,547 | 31,472 | 50,706 |
| Q1 | structured | baseline | 12,911 | 8,720 | 4,559 | 4,651 | 4,697 | 8,884 |
| Q1 | structured | control | 13,672 | 5,887 | 5,362 | 5,295 | 5,416 | 5,265 |
| Q5 | unstructured | baseline | 136,787 | 73,719 | 69,131 (4) | 55,177 (5) | 68,770 (4) | 88,971 |
| Q5 | unstructured | control | 138,722 | 72,788 | 40,339 | 40,310 | 40,000 | 100,572 |
| Q5 | structured | baseline | 10,289 | 4,948 | 2,983 | 2,929 | 3,078 | 6,775 |
| Q5 | structured | control | 10,690 | 4,865 | 3,228 | 3,194 | 3,222 | 6,973 |
| Q9 | unstructured | baseline | 145,423 | 79,931 | 85,031 (4) | 68,862 (5) | 85,352 (4) | 94,688 |
| Q9 | unstructured | control | 144,911 | 77,672 | 46,197 | 46,005 | 46,554 | 75,992 |
| Q9 | structured | baseline | 4,392 | 1,381 | 708 | 741 | 710 | 2,148 |
| Q9 | structured | control | 4,584 | 1,509 | 820 | 850 | 836 | 2,124 |

What the control shows:

1. **With the limit off the repeated runs of the three unstructured queries ran on eight threads.** Before
   them the page cache held 22.0 to 23.0 GiB and the server named 4.5 to 5.9 GiB of available memory, as in the
   baseline, where it then lowered the threads to four or five. They used 7.7 to 7.8 cores (4.0 to 5.1 in the
   baseline). The hot time of Q1 is 31.5 seconds (baseline 42.8, and 44.1 to 44.2 in its runs on five threads),
   that of Q5 40.0 (55.2), that of Q9 46.0 (68.9): shorter by 26.5, 27.5 and 33.2 percent.
2. **No query came near a memory limit with eight threads.** The peak memory of the three unstructured queries
   is what it was in the baseline: Q1 41 to 107 MiB (baseline 29 to 105), Q5 1,397 to 1,408 MiB (1,355 to
   1,403), Q9 171 to 193 MiB (153 to 217).
3. **The hot state of Q5 on the unstructured table is further from "everything in memory".** Each of its runs
   3 to 5 received 12.9 to 13.7 GiB again from the cache servers (3.2 to 6.5 GiB in the baseline), with about
   22 GiB in the page cache before the run in both sessions, and was faster all the same. Q9 received 0.06 and
   1.33 GiB again in runs 3 and 5 (nothing in the baseline), Q1 nothing.
4. **The structured table gained nothing, and could not:** its runs had all eight threads in the baseline. Its
   hot times are longer in the control (Q1 5,295 against 4,559 ms, Q5 3,194 against 2,929, Q9 820 against 708:
   16.1, 9.0 and 15.8 percent) on the same threads and the same cores used (7.4 to 7.9). The difference is the
   replica: the control ran on `mxke3jv`, the baseline on `4fh94bn`, and `mxke3jv` needs more CPU time for the
   same work (next section). The two sessions therefore differ by the setting and by the replica.
5. **The first runs are not touched by the setting.** Runs 1, 2 and 6 had eight threads in both sessions. They
   differ between the sessions by what differs between any two sessions: the replica, the zone and what the
   cache servers held (Q1 unstructured, run 2: 54.9 against 42.8 seconds with 18 against 53 percent held; Q1
   structured, run 2: 5.9 against 8.7 seconds with everything against 2 percent held).

Hot times and multipliers with and without the limit:

| Query | Hot, unstructured ms: baseline, defaults | control, limit off | Hot, structured ms: baseline | control | Hot multiplier: baseline, defaults | control, both tables | control unstructured over baseline structured |
|---|---|---|---|---|---|---|---|
| Q1 | 42,827 | 31,472 | 4,559 | 5,295 | 9.39 | 5.94 | 6.90 |
| Q5 | 55,177 | 40,000 | 2,929 | 3,194 | 18.8 | 12.5 | 13.7 |
| Q9 | 68,862 | 46,005 | 708 | 820 | 97.3 | 56.1 | 65.0 |

| Geometric mean of the ten multipliers | Baseline, defaults | With the control's three multipliers in place (both tables from the control) | With the control's unstructured times over the baseline's structured times |
|---|---|---|---|
| Hot | 16.665 | 14.464 | 15.029 |
| Cold | 5.029 | 5.023 | 5.093 |
| Regional (run 2) | 6.009 | 6.335 | 6.135 |
| Second (run 6) | 4.704 | 4.959 | 4.714 |

**What it changes.** Under the defaults of the service the hot multipliers of Q1, Q5 and Q9 are 9.39, 18.8 and
97.3 and the hot geometric mean over the ten queries is 16.7. These are the figures of the baseline: the limit
is what the service does with these queries when nobody changes a setting. With the limit switched off for the
query the three multipliers are 5.94, 12.5 and 56.1 where both tables are taken from the control, which ran
both on `mxke3jv`, and the hot geometric mean with these three in place is 14.5. Taking only the unstructured
times from the control and keeping the structured times of the baseline gives 6.90, 13.7 and 65.0 and a
geometric mean of 15.0; that pairing sets a run on the slower replica against a run on the faster one.
`mxke3jv` slows the structured table more than the unstructured one (next section), so by its CPU seconds the
figure that a session on `4fh94bn` with the limit off would have given lies between the two columns. That is
an inference, not a measurement. The cold geometric mean is 5.03 in the baseline and 5.02 with the control's
three pairs in place.

The verdicts of the sweep do not depend on it. The criterion divides by the unstructured times of the baseline.
With the control's unstructured hot times of Q1, Q5 and Q9 in the denominator, the hot geometric means at 24,
16, 12 and 8 GiB would be 0.085, 0.107, 0.136 and 0.184 in place of 0.076, 0.097, 0.123 and 0.166, and the
largest single hot ratio at 8 GiB 0.70 (Q1). With its cold times the cold geometric means would be 0.236,
0.307, 0.377 and 0.495 in place of 0.239, 0.311, 0.381 and 0.502. These are derived, not figures of the sweep.

Not measured: the other seven pairs with the limit off. None of their runs was lowered in the baseline, so the
setting would not have changed their threads. The control is one session with one attempt per group.

### One replica needs more CPU time for the same work

Found when the control was read against the baseline, from the records alone (`harness_test.py replica_cpu`,
kept as `raw/harness_test/cpu_seconds_per_replica.txt`). It changes no verdict. It has to be known wherever
single times of different sessions are set side by side.

Run 2 and run 6 of a group are the same statement on two replicas, both on the default read path. In 33 groups
of the measurement the two runs read the same rows and used at least one CPU second each; in the other 35 the
condition cache makes run 2 read fewer rows, or the query takes milliseconds. In all 33 the replica `mxke3jv`
used more CPU seconds than the other replica, whichever of the two runs it served:

| `mxke3jv` against | Sessions | Groups | CPU seconds of `mxke3jv` over those of the other replica: smallest, median, largest | `mxke3jv` used more in |
|---|---|---|---|---|
| `4fh94bn` | trial, baseline, 24 and 16 GiB | 20 | 1.04, 1.15, 1.23 | 20 of 20 |
| `qba61e6` | 12 and 8 GiB, control | 12 | 1.02, 1.15, 1.29 | 12 of 12 |
| `ypz2jiv` | control | 1 | 1.04 | 1 of 1 |

On the structured table `mxke3jv` used 9 to 29 percent more (22 groups, median 16), on the unstructured table 2
to 11 percent more (11 groups, median 6). The hot runs show the same. The hot run of a structured query uses
the same CPU seconds at every size as long as it runs on the same replica, and more on `mxke3jv`:

| Query, structured, hot run | CPU seconds on the other replica (which, sessions) | CPU seconds on `mxke3jv` (sessions) | `mxke3jv` more by |
|---|---|---|---|
| Q1 | 35.77 to 35.95 (`4fh94bn`: 32, 24, 16 GiB) | 40.97 to 41.84 (12, 8 GiB, control) | 14.0 to 17.0 percent |
| Q2 | 18.17 to 18.32 (`qba61e6`: 12, 8 GiB) | 21.26 to 21.58 (32, 24, 16 GiB) | 16.0 to 18.8 percent |
| Q3 | 10.38 to 10.43 (`4fh94bn`: 32, 24, 16 GiB) | 12.53 to 12.62 (12, 8 GiB) | 20.1 to 21.6 percent |
| Q4 | 1.11 to 1.16 (`qba61e6`: 12, 8 GiB) | 1.37 to 1.45 (32, 24, 16 GiB) | 18.1 to 30.6 percent |
| Q5 | 21.76 to 22.44 (`4fh94bn`: trial, 32, 24, 16 GiB) | 23.59 to 24.49 (12, 8 GiB, control) | 5.1 to 12.5 percent |
| Q7 | 1.97 (`4fh94bn`: 32, 24, 16 GiB) | 2.32 to 2.34 (12, 8 GiB) | 17.8 to 18.8 percent |
| Q9 | 5.44 to 5.70 (`4fh94bn`: 32, 24 GiB) | 6.26 to 6.31 (16, 12, 8 GiB, control) | 9.8 to 16.0 percent |

The hot runs of Q6, Q8 and Q10 use hundredths of a CPU second.

What it means for the figures:

- **Baseline.** Runs 1 to 5 of both tables of a pair ran on the same replica, and run 6 of both on the other,
  so every multiplier sets two runs on one replica against each other. The odd queries ran on `4fh94bn`, the
  even ones on `mxke3jv`: the times of Q2, Q4, Q6, Q8 and Q10 are those of the slower replica, on both tables.
- **Sweep.** A ratio sets the structured table at a size against the unstructured table of the baseline. At 24
  GiB both ran on the same replica for every query, at 16 GiB for Q1 to Q8. At 12 and 8 GiB the structured
  times of the odd queries come from `mxke3jv` against unstructured times from `4fh94bn`, and those of the even
  queries from `qba61e6` against unstructured times from `mxke3jv`. Where the run is bound by CPU, the ratios of
  the odd queries at 12 and 8 GiB are therefore higher by the percentages of the table than on the baseline's
  replica, and those of Q2 and Q4 lower by about as much. Over the ten queries the two largely cancel in the
  geometric mean, and the distance to the limit (0.50 cold and 0.17 hot at 8 GiB against 1.10) is many times
  what a fifth on single ratios could move. The column "Slowdown vs structured at 32 GiB" of the sweep table
  contains the same effect.
- **Control.** See points 4 and 5 there.

What the records do not say is why. Every replica reports the same limits for its size, the same server
version and settings, and a host with the same memory (247 GiB); the configuration snapshots hold no CPU
model. `mxke3jv` is the one replica that the control plane never replaced, and over the restarts it came up in
all three zones. The difference is there from the trial to the control, at every size. It was found after the
service had been stopped and was not examined further.

### The closing steps (2026-12-04 23:43 to 2026-12-05 00:58 UTC)

| UTC | Step | Result | Kept as |
|---|---|---|---|
| 23:43 to 23:47 | `bench.py resize --size 32`: stop, scale, start, wait until ready | 235.9 seconds; `cemdkhl`, `mxke3jv` and `qba61e6` with 32 GiB and 8 vCPU on 26.8.1.969; both counts 999,979,001 by `SELECT count()` | `raw/results/resizes.jsonl`, `raw/logs/resize_32.log` |
| 23:43 | `bench.py recheck --apply` over all sessions recorded by then, while the service was being resized (it reads the stored records and asks no service) | one run record and one group record changed ("The check of run 1, restated") | `raw/harness_test/check_restatement.txt` |
| 23:47 | The thread settings as every replica reports them | see "The control session" | `raw/config/thread_control_settings.txt` |
| 23:48 to 00:47 | The control session | see "The control session" | tag `thread_control` in `raw/results/` |
| 00:49 | The text log read for the runs of the control | 36 of 36 runs on all slots | `raw/harness_test/threads.txt`, `threads.tsv`, `threads_text_log.tsv` |
| 00:53 | The server's description of the thread setting; `bench.py recheck` without `--apply` | no record changes | `raw/config/thread_setting_description.txt` |
| 00:53 | Both counts by `SELECT count()` | 999,979,001 each, the number of `dataset.json` | `raw/logs/closing_checks.log` |
| 00:53 | Final configuration snapshot, masked on the client VM right after it was written | `mxke3jv`, `ypz2jiv` and `zwl21lh` with 32 GiB and 8 vCPU on 26.8.1.969 | `raw/config/final_32g.json` |
| 00:53 | Default compression codec of the measured parts, asked on `mxke3jv` | `ZSTD(1)` for the one active part of each table: `logs_structured` `all_0_956_4_960`, `logs_unstructured` `all_0_956_4`, `logs_base` `all_0_955_4`, 999,979,001 rows each. These are the parts of `tables_as_measured` in `dataset.json`: the tables are as stage 2 left them | `raw/config/final_parts_default_codec.txt` |
| 00:54 to 00:56 | `bench.py stop`: the service stopped through the control plane | `stopped` after 157.9 seconds, at 00:56:51 | `raw/logs/closing_stop.log` |
| 00:57 | The state read again from the control plane | `stopped`; 32 GiB per replica, three replicas, idle scaling off. The service is not deleted and keeps its data | `raw/logs/closing_state.log` |
| 00:57 to 00:58 | Identifiers masked on the client VM, `raw/` pulled to the workstation, the workstation's copy checked | nothing left to mask on the VM; no identifier in the workstation's copy | |

After the stop nothing was sent to the service. What was written later comes from the stored records: the
comparison of the control with the baseline (`raw/harness_test/thread_control_against_baseline.txt`, written
again with one more column), `raw/harness_test/cpu_seconds_per_replica.txt` and the result tables below. The
two files were written on the client VM and on the workstation from the same records and are identical in both
places (SHA-256), as are `runs.jsonl` and `groups.jsonl`.

### What was added to the harness during the measurement

The protocol did not change between the trial and the control session: what a session sends, with which
settings and in which order, is what "A group on this service" describes. Added were ways to read the records,
one option for the control session, and the restated check.

| File | Added |
|---|---|
| `scripts/bench.py` | `run --setting NAME=VALUE` (repeatable): a query setting sent with every run of a session on top of the query settings of the protocol, run 1 and run 6 included. It is written into the session record, into every group and into `extra_settings` of every run; a name that the protocol sets itself is refused. Only the control session used it. `recheck`: the stored records re-evaluated with the read path check as it is now ("The check of run 1, restated"). `DEFAULT_PATH_ALLOWANCE` without the packet criterion |
| `runs/large/harness_test.py` | `summary`: per run the CPU slots acquired, the vCPU of the replica and the cores used; the runs with fewer slots; the records whose verdict changed when the check was restated. `figures`: for every first run on the default path the share the cache servers held, with replica and zone. `threads`: the reason for fewer slots from the text log, kept across calls. `control`: the control session against the baseline. `replica_cpu`: the CPU seconds of the same work on different replicas. `parts_codec`, `thread_settings`, `thread_setting_description`: read-only statements saved with their results under `raw/config/` |
| `scripts/results_tables.py` | For the hot run of every baseline group: threads, cores used and what the page cache held before it |
| `runs/large/harness_dryrun.py` | `DRY_SESSION_SETTING=name=value` adds a session started with `--setting` to the dry run |
| `runs/large/sql/00_harness_scratch.sql` | A note that it predates the final design of the structured table: it has no `idx_trace_id` |

Three copies of `scripts/bench.py` ran on the client VM:

| Copy, SHA-256 | Against the copy before | Ran |
|---|---|---|
| `35fe4f829c2e5bd16b4541677b843b16e8d78cdd05b900d43054222ae9410e22` | the copy tested before the trial | The trial, the baseline, the 24 GiB session, the resize to 16 GiB |
| `dd26882c4a73a6acf989ccecd51539e73f2298ea28ad04125c74050b0094cae6` | `--setting` added | The sessions at 16, 12 and 8 GiB, none of which used the option |
| `c873c5a132aa9aa94fc7fc7d88a089949fbfda51ff43d628f4331cef1332e5ca` | allowance restated, `recheck` added | The resize back to 32 GiB, the control session, the closing steps |

The second copy was meant to stay on the workstation until the sweep had ended. A push of the whole tree from
the workstation by another task took it to the client VM at 20:44:52 UTC, after the resize to 16 GiB had
started and before the session at that size did. For a session that does not use the option the three copies
send the same statements with the same settings and write the same records. The dry run for the default
dataset is identical to the kept one with all three (SHA-256 `c03b42c6...`), and the dry run with the protocol
block of this run has one SHA-256 with all three (`2d836f11...`); the last two also agree on the dry run of a
session with a setting (`1801f9f7...`). The dry runs of the last two copies were repeated on the client VM with
the files as they lay there.

Two further things did not go as planned and changed no figure:

- Shortly before 20:29 UTC a pull of `runs/large/raw` by another task brought the configuration snapshots of
  the trial, the baseline and the 24 GiB session to the workstation before they were masked; each held the id
  of the service once. Both copies were masked at 20:29 UTC. From then on the snapshot of a session was masked on
  the client VM by a job started with the session (for the 8 GiB session and the control within seconds of
  being written), and the workstation's copy was checked again before and after the final pull (no identifier
  found, 00:58 UTC on 2026-12-05).
- The first reading of the text log (19:54 UTC, kept as `raw/harness_test/baseline_threads_text_log.tsv`) wrote
  the full names of the pods. They were reduced to the short ids used everywhere else at 21:51 UTC, on the
  client VM and in the copy that the pull above had brought to the workstation.

### Result tables

Generated from `raw/results/` by `scripts/results_tables.py --update`. The baseline is the session with the tag
`baseline`; the sizes of the sweep are the sessions with the tag `sweep`. The trial and the control session
have their own tags and are in none of these tables.

<!-- results-tables:begin (generated by scripts/results_tables.py) -->

#### Baseline, 32 GiB per replica: server-side query time in milliseconds

Multiplier = unstructured / structured. Cold = run 1 after the restart and the emptying of the caches, read from object storage by the replica itself; regional = run 2, the first run on the service's default read path on the same replica, whose page cache holds nothing of the query while marks, indexes and the query condition cache are in memory; hot = fastest of runs 2 to 5 on the same replica, on the default read path; second = run 6, the first run on a second replica, on the default read path, with nothing of the query in any of its caches.

| Query | Cold unstr. | Cold struct. | Cold mult. | Regional unstr. | Regional struct. | Regional mult. | Hot unstr. | Hot struct. | Hot mult. | Second unstr. | Second struct. | Second mult. | Same result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Q1 Log volume by service | 48,669 | 12,911 | 3.77 | 42,827 | 8,720 | 4.91 | 42,827 | 4,559 | 9.39 | 45,028 | 8,884 | 5.07 | yes |
| Q2 Severity mix over time | 25,186 | 7,841 | 3.21 | 27,468 | 5,163 | 5.32 | 13,745 | 2,753 | 4.99 | 19,667 | 3,719 | 5.29 | yes |
| Q3 Error rate by service | 26,069 | 6,491 | 4.02 | 17,517 | 1,698 | 10.3 | 14,653 | 1,352 | 10.8 | 19,198 | 4,436 | 4.33 | yes |
| Q4 Noisiest pods during the incident | 15,764 | 2,020 | 7.80 | 6,464 | 903 | 7.16 | 4,090 | 204 | 20.0 | 6,269 | 823 | 7.62 | yes |
| Q5 Full-text search: "cache full" | 136,787 | 10,289 | 13.3 | 73,719 | 4,948 | 14.9 | 55,177 | 2,929 | 18.8 | 88,971 | 6,775 | 13.1 | yes |
| Q6 Latest errors from one pod | 1,702 | 775 | 2.20 | 172 | 18 | 9.56 | 122 | 8 | 15.2 | 683 | 365 | 1.87 | yes |
| Q7 Frontend gRPC status codes over time | 73,292 | 1,498 | 48.9 | 26,543 | 359 | 73.9 | 18,574 | 262 | 70.9 | 40,448 | 909 | 44.5 | yes |
| Q8 Payment amount percentiles for gold members | 3,384 | 977 | 3.46 | 544 | 261 | 2.08 | 450 | 11 | 40.9 | 717 | 489 | 1.47 | yes |
| Q9 Products added to carts | 145,423 | 4,392 | 33.1 | 79,931 | 1,381 | 57.9 | 68,862 | 708 | 97.3 | 94,688 | 2,148 | 44.1 | yes |
| Q10 All logs of one trace | 926 | 5,566 | 0.17 | 75 | 2,995 | 0.03 | 22 | 11 | 2.00 | 475 | 5,590 | 0.08 | yes |
| **Geometric mean of the multipliers** | | | **5.03** (n=10) | | | **6.01** (n=10) | | | **16.7** (n=10) | | | **4.70** (n=10) | |
| Sum of the times (ms) | 477,202 | 52,760 | 9.04 | 275,260 | 26,446 | 10.4 | 218,522 | 12,797 | 17.1 | 316,144 | 34,138 | 9.26 | |

#### Baseline: what each query read and used (hot run)

| Query | Rows read unstr. | Rows read struct. | Compressed MiB read unstr. | struct. | Uncompressed GiB read unstr. | struct. | Granules unstr. | struct. | Peak memory MiB unstr. | struct. | CPU ms unstr. | struct. |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Q1 | 957,923,328 | 958,330,873 | 23,255 | 1,920 | 187.82 | 8.03 | 116,934 | 116,984 | 55 | 47 | 255,545 | 35,949 |
| Q2 | 497,950,720 | 498,423,801 | 12,069 | 996 | 97.67 | 4.18 | 60,785 | 60,843 | 34 | 44 | 107,884 | 21,584 |
| Q3 | 497,950,720 | 498,423,801 | 12,069 | 998 | 97.67 | 4.64 | 60,785 | 60,843 | 39 | 8 | 113,989 | 10,426 |
| Q4 | 104,841,216 | 14,368,768 | 2,524 | 46 | 20.60 | 0.19 | 12,798 | 1,754 | 10 | 122 | 31,838 | 1,449 |
| Q5 | 957,923,328 | 114,688,000 | 23,255 | 1,540 | 188.72 | 20.69 | 116,934 | 14,000 | 1,383 | 1,250 | 279,296 | 22,442 |
| Q6 | 4,472,832 | 81,920 | 117 | 0 | 0.88 | 0.00 | 611 | 10 | 17 | 7 | 876 | 9 |
| Q7 | 497,950,720 | 53,428,224 | 12,069 | 89 | 98.13 | 0.58 | 60,785 | 6,522 | 104 | 12 | 145,678 | 1,974 |
| Q8 | 16,113,664 | 491,520 | 390 | 3 | 3.15 | 0.01 | 1,967 | 60 | 10 | 8 | 3,469 | 39 |
| Q9 | 957,923,328 | 134,758,400 | 23,255 | 327 | 188.72 | 1.73 | 116,934 | 16,450 | 156 | 12 | 344,479 | 5,443 |
| Q10 | 90,112 | 57,344 | 2 | 1 | 0.02 | 0.00 | 11 | 7 | 13 | 7 | 24 | 12 |

#### Baseline: the cold run (run 1 after the restart)

| Query | Read from object storage MiB unstr. | struct. | Compressed MiB read unstr. | struct. | Peak memory MiB unstr. | struct. | CPU ms unstr. | struct. |
|---|---|---|---|---|---|---|---|---|
| Q1 | 23,265 | 1,968 | 23,257 | 1,921 | 105 | 78 | 251,545 | 40,214 |
| Q2 | 12,071 | 1,059 | 12,071 | 997 | 101 | 69 | 126,847 | 24,217 |
| Q3 | 12,071 | 1,061 | 12,071 | 998 | 101 | 27 | 133,344 | 13,601 |
| Q4 | 2,541 | 106 | 2,538 | 47 | 47 | 107 | 38,720 | 1,933 |
| Q5 | 23,542 | 1,608 | 23,269 | 1,549 | 1,403 | 1,275 | 331,008 | 28,430 |
| Q6 | 137 | 2 | 128 | 2 | 44 | 8 | 1,697 | 209 |
| Q7 | 12,199 | 95 | 12,083 | 91 | 117 | 34 | 177,397 | 2,418 |
| Q8 | 512 | 20 | 503 | 4 | 40 | 10 | 5,672 | 349 |
| Q9 | 23,454 | 342 | 23,269 | 332 | 177 | 31 | 400,438 | 7,585 |
| Q10 | 17 | 472 | 16 | 140 | 40 | 27 | 112 | 1,677 |

#### Baseline: where the bytes of each run came from

Compressed MiB of table files. Run 1: read from object storage by the replica itself; "other" is what still came through the default path (the column statistics of the part). Runs 2 and 6, the first runs on the default path on each replica: received from the cache servers of the replica's zone, what those read out of their own cache and what they fetched from object storage at that moment (they fetch more than is asked for, so the two can add up to more than was received). Hot run: read through the page cache, and what of that was not in it and came from the cache servers.

| Query | Table | Run 1: object storage MiB | GET requests | other, bytes | Run 2: from cache servers MiB | they had | they fetched | Hot run: through the page cache MiB | page cache misses | from cache servers MiB | Run 6: from cache servers MiB | they had | they fetched |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Q1 | unstructured | 23,265 | 2,692 | 4,611 | 23,269 | 12,257 | 11,031 | 23,335 | 23,259 | 23,269 | 23,260 | 13,804 | 9,461 |
| Q1 | structured | 1,968 | 1,938 | 13,002 | 1,958 | 35 | 1,975 | 1,951 | 0 | 0 | 1,959 | 252 | 1,774 |
| Q2 | unstructured | 12,071 | 1,396 | 4,611 | 12,072 | 46 | 12,071 | 12,069 | 0 | 0 | 12,073 | 7,108 | 5,141 |
| Q2 | structured | 1,059 | 1,029 | 13,002 | 1,059 | 34 | 1,104 | 1,046 | 0 | 0 | 1,065 | 561 | 542 |
| Q3 | unstructured | 12,071 | 1,396 | 4,611 | 12,072 | 11,644 | 428 | 12,069 | 0 | 0 | 12,073 | 11,505 | 568 |
| Q3 | structured | 1,061 | 1,536 | 13,002 | 1,064 | 1,062 | 2 | 1,045 | 0 | 0 | 1,063 | 42 | 1,104 |
| Q4 | unstructured | 2,541 | 3,850 | 4,611 | 2,530 | 1,849 | 806 | 2,533 | 0 | 0 | 2,549 | 2,160 | 500 |
| Q4 | structured | 106 | 195 | 13,002 | 119 | 59 | 108 | 97 | 0 | 0 | 121 | 58 | 108 |
| Q5 | unstructured | 23,542 | 35,093 | 4,611 | 23,519 | 11,644 | 11,927 | 23,524 | 3,483 | 3,483 | 23,559 | 14,980 | 10,314 |
| Q5 | structured | 1,608 | 2,194 | 13,002 | 1,588 | 184 | 1,515 | 1,611 | 0 | 0 | 1,614 | 378 | 1,479 |
| Q6 | unstructured | 137 | 280 | 4,611 | 124 | 124 | 0 | 246 | 0 | 0 | 139 | 124 | 20 |
| Q6 | structured | 2 | 29 | 13,002 | 8 | 8 | 0 | 0 | 0 | 0 | 10 | 0 | 21 |
| Q7 | unstructured | 12,199 | 18,227 | 4,611 | 12,138 | 10,587 | 1,575 | 12,368 | 0 | 0 | 12,160 | 7,194 | 5,284 |
| Q7 | structured | 95 | 251 | 13,002 | 97 | 92 | 11 | 93 | 0 | 0 | 98 | 14 | 105 |
| Q8 | unstructured | 512 | 753 | 4,611 | 500 | 500 | 0 | 485 | 0 | 0 | 514 | 514 | 0 |
| Q8 | structured | 20 | 103 | 13,002 | 18 | 7 | 24 | 8 | 0 | 0 | 19 | 7 | 27 |
| Q9 | unstructured | 23,454 | 35,068 | 4,611 | 23,375 | 12,981 | 10,650 | 23,446 | 0 | 0 | 23,494 | 14,143 | 10,777 |
| Q9 | structured | 342 | 985 | 13,002 | 335 | 45 | 336 | 331 | 0 | 0 | 336 | 89 | 332 |
| Q10 | unstructured | 17 | 13 | 4,611 | 9 | 8 | 3 | 4 | 0 | 0 | 23 | 8 | 17 |
| Q10 | structured | 472 | 212 | 13,002 | 49 | 4 | 108 | 23 | 0 | 0 | 519 | 19 | 874 |

#### Baseline: threads and cores of the hot run

Threads = CPU slots the query acquired + 1; a query with a single stream acquires none. Cores used = CPU time / elapsed time. Page cache = what the replica's page cache held before the run. The server lowers the number of threads of a query when little memory is available ("The baseline at 32 GiB", point 1).

| Query | Table | Hot run | Time ms | Threads | Cores used | CPU seconds | Page cache GiB before the run |
|---|---|---|---|---|---|---|---|
| Q1 | unstructured | 2 | 42,827 | 8 | 6.0 | 255.5 | 0.08 |
| Q1 | structured | 3 | 4,559 | 8 | 7.9 | 35.9 | 1.94 |
| Q2 | unstructured | 5 | 13,745 | 8 | 7.8 | 107.9 | 11.82 |
| Q2 | structured | 5 | 2,753 | 8 | 7.8 | 21.6 | 1.04 |
| Q3 | unstructured | 4 | 14,653 | 8 | 7.8 | 114.0 | 11.83 |
| Q3 | structured | 5 | 1,352 | 8 | 7.7 | 10.4 | 1.04 |
| Q4 | unstructured | 4 | 4,090 | 8 | 7.8 | 31.8 | 2.52 |
| Q4 | structured | 3 | 204 | 8 | 7.1 | 1.4 | 0.13 |
| Q5 | unstructured | 4 | 55,177 | 5 | 5.1 | 279.3 | 21.17 |
| Q5 | structured | 4 | 2,929 | 8 | 7.7 | 22.4 | 1.59 |
| Q6 | unstructured | 4 | 122 | 8 | 7.2 | 0.9 | 0.13 |
| Q6 | structured | 4 | 8 | 1 | 1.1 | 0.0 | 0.01 |
| Q7 | unstructured | 3 | 18,574 | 8 | 7.8 | 145.7 | 11.93 |
| Q7 | structured | 4 | 262 | 8 | 7.5 | 2.0 | 0.11 |
| Q8 | unstructured | 5 | 450 | 8 | 7.7 | 3.5 | 0.51 |
| Q8 | structured | 4 | 11 | 8 | 3.5 | 0.0 | 0.02 |
| Q9 | unstructured | 4 | 68,862 | 5 | 5.0 | 344.5 | 22.92 |
| Q9 | structured | 3 | 708 | 8 | 7.7 | 5.4 | 0.36 |
| Q10 | unstructured | 4 | 22 | 1 | 1.1 | 0.0 | 0.01 |
| Q10 | structured | 4 | 11 | 1 | 1.1 | 0.0 | 0.06 |

#### Resource sweep: structured at each size against unstructured at 32 GiB

Ratio = structured time at the size / unstructured time at 32 GiB. Criterion: geometric mean of the ten ratios <= 1.10.

| Structured service, per replica | Cold geo-mean ratio | Cold verdict | Hot geo-mean ratio | Hot verdict | Slowdown vs structured at 32 GiB, cold | hot | Queries with ratio > 1 |
|---|---|---|---|---|---|---|---|
| 32 GiB, 8 vCPU | 0.199 | meets | 0.060 | meets | 1.00 | 1.00 | Q10 cold |
| 24 GiB, 6 vCPU | 0.239 | meets | 0.076 | meets | 1.20 | 1.27 | Q10 cold |
| 16 GiB, 4 vCPU | 0.311 | meets | 0.097 | meets | 1.56 | 1.61 | Q10 cold |
| 12 GiB, 3 vCPU | 0.381 | meets | 0.123 | meets | 1.92 | 2.05 | Q10 cold |
| 8 GiB, 2 vCPU | 0.502 | meets | 0.166 | meets | 2.52 | 2.77 | Q1 cold, Q2 cold, Q10 cold |

Per query, cold: structured milliseconds at each size (ratio to unstructured at 32 GiB)

| Query | Unstructured at 32 GiB | Structured at 32 GiB | Structured at 24 GiB | Structured at 16 GiB | Structured at 12 GiB | Structured at 8 GiB |
|---|---|---|---|---|---|---|
| Q1 | 48,669 | 12,911 (0.27) | 17,131 (0.35) | 25,859 (0.53) | 36,216 (0.74) | 53,242 (1.09) |
| Q2 | 25,186 | 7,841 (0.31) | 10,197 (0.40) | 15,014 (0.60) | 19,504 (0.77) | 27,594 (1.10) |
| Q3 | 26,069 | 6,491 (0.25) | 8,808 (0.34) | 13,181 (0.51) | 17,905 (0.69) | 25,908 (0.99) |
| Q4 | 15,764 | 2,020 (0.13) | 2,615 (0.17) | 2,825 (0.18) | 2,919 (0.19) | 3,946 (0.25) |
| Q5 | 136,787 | 10,289 (0.08) | 13,179 (0.10) | 18,418 (0.13) | 26,245 (0.19) | 36,194 (0.26) |
| Q6 | 1,702 | 775 (0.46) | 768 (0.45) | 694 (0.41) | 679 (0.40) | 726 (0.43) |
| Q7 | 73,292 | 1,498 (0.02) | 1,895 (0.03) | 2,312 (0.03) | 3,207 (0.04) | 4,346 (0.06) |
| Q8 | 3,384 | 977 (0.29) | 930 (0.27) | 1,201 (0.35) | 1,261 (0.37) | 1,172 (0.35) |
| Q9 | 145,423 | 4,392 (0.03) | 5,815 (0.04) | 8,466 (0.06) | 10,997 (0.08) | 16,292 (0.11) |
| Q10 | 926 | 5,566 (6.01) | 5,797 (6.26) | 7,612 (8.22) | 8,704 (9.40) | 12,094 (13.06) |

Per query, hot: structured milliseconds at each size (ratio to unstructured at 32 GiB)

| Query | Unstructured at 32 GiB | Structured at 32 GiB | Structured at 24 GiB | Structured at 16 GiB | Structured at 12 GiB | Structured at 8 GiB |
|---|---|---|---|---|---|---|
| Q1 | 42,827 | 4,559 (0.11) | 6,055 (0.14) | 9,331 (0.22) | 14,895 (0.35) | 22,148 (0.52) |
| Q2 | 13,745 | 2,753 (0.20) | 3,627 (0.26) | 5,428 (0.39) | 6,339 (0.46) | 9,468 (0.69) |
| Q3 | 14,653 | 1,352 (0.09) | 1,769 (0.12) | 2,654 (0.18) | 4,415 (0.30) | 6,470 (0.44) |
| Q4 | 4,090 | 204 (0.05) | 254 (0.06) | 366 (0.09) | 424 (0.10) | 571 (0.14) |
| Q5 | 55,177 | 2,929 (0.05) | 3,851 (0.07) | 5,618 (0.10) | 8,121 (0.15) | 12,522 (0.23) |
| Q6 | 122 | 8 (0.07) | 8 (0.07) | 7 (0.06) | 7 (0.06) | 7 (0.06) |
| Q7 | 18,574 | 262 (0.01) | 349 (0.02) | 524 (0.03) | 825 (0.04) | 1,234 (0.07) |
| Q8 | 450 | 11 (0.02) | 17 (0.04) | 13 (0.03) | 13 (0.03) | 16 (0.04) |
| Q9 | 68,862 | 708 (0.01) | 1,021 (0.01) | 1,617 (0.02) | 2,167 (0.03) | 3,295 (0.05) |
| Q10 | 22 | 11 (0.50) | 11 (0.50) | 10 (0.45) | 10 (0.45) | 11 (0.50) |

<!-- results-tables:end -->

## Prices used for the conversion (read and verified on 2026-12-04)

The report converts the measured sizes into money at published list prices. The claim is the reduction in
memory and CPU, which was measured; the money is a conversion, and it is stated as such wherever it appears.

- **Source.** The price page of ClickHouse Cloud (`https://clickhouse.com/pricing`, the table of compute and
  storage rates by region) and the billing overview of the documentation
  (`https://clickhouse.com/docs/cloud/manage/billing/overview`). The record with the quoted rows is
  `raw/pricing/pricing_2026-12-04.json`.
- **Rates of AWS us-east-2, the region of this run.** USD per compute-unit-hour: 0.21811 (basic), 0.29846
  (scale), 0.39030 (enterprise). One compute unit is 8 GiB and 2 vCPU. Storage: 25.30 USD per TB-month. The
  rates are those of the row for us-east-2 in the page's own table; they equal the rates of us-east-1, the
  region of the default benchmark. Nothing was inferred from another region.
- **Verified twice.** The page was read a second time on the same day by a separate fetch, independent of the
  first, and gave the same figures for every tier and for storage.
- **The month.** The page's formula counts a full month as 732 hours (30.5 days). The reports state their own
  assumption of 730 hours a month next to every monetary figure.
- **What the conversion gives**, compute only, three replicas, 730 hours:

  | Service | Compute units | Scale tier, USD per month | Enterprise tier, USD per month |
  |---|---|---|---|
  | Unstructured baseline, 32 GiB per replica | 12 | 2,615 | 3,419 |
  | Structured, 24 GiB per replica | 9 | 1,961 | 2,564 |
  | Structured, 16 GiB per replica | 6 | 1,307 | 1,710 |
  | Structured, 12 GiB per replica | 4.5 | 980 | 1,282 |
  | Structured, 8 GiB per replica | 3 | 654 | 855 |

  The basic tier is not listed: it is limited to one replica of 8 to 12 GiB and cannot run these services.
- **Storage** at 25.30 USD per TB-month: about 1.61 USD a month for the unstructured table (63.50 GB) and 0.69
  USD for the structured one (27.14 GB). Storage is not a question of the benchmark (D18 of the small run).
- **Caveats.** These are list prices for standard compute on production ClickHouse Cloud. This run was executed
  on the staging environment, which is not billed at these rates. The figures compare compute sizes that gave
  equivalent or better latency for ten queries run one at a time; they say nothing about concurrency,
  ingestion or merges at the smaller size. The page recommends its calculator for a quotable figure; the
  calculator was not used.

## One repository, two datasets: the framework and the report (2026-12-04 to 2026-12-05)

The request was to keep the first benchmark as the default, to add this run as a test run, to arrange the
repository so that it can be contributed to a public one, and to show both runs in one report with a switch
for the dataset size. What was arranged, and where:

- **One framework.** `scripts/`, `report/template.html` and `reproduce/` are shared by every dataset. A script
  works on one dataset, named by the environment variable `BENCH_DATASET` (`scripts/dataset.py`). Without it
  the default dataset is used, whose files are at the top of the repository. `BENCH_DATASET=large` makes the
  same script work on `runs/large/`, which has the same layout: `queries/`, `sql/`, `raw/`, `report/`,
  `methodology.md`. What differs between the datasets as a constant (row count, fingerprints, time windows,
  literals, server version, read path, protocol) is in `runs/large/dataset.json`. A script takes the constant
  of the default dataset when the key is absent, so the default dataset needs no such file.
- **The default benchmark was not measured again.** Its raw files, queries and SQL are where they were. The
  harness was changed for this run (the read path, the proof of a cold run, the record of threads); every
  change is behind a constant of `dataset.json`, and a dry run of the changed harness on the default dataset
  printed what the old scripts printed (section "The measurement harness on this service").
- **Version 1 stays frozen** under `versions/v1/`. Nothing of this run was written there.
- **Credentials per dataset.** Each dataset has a private `.env` in its own folder, ignored by git. The
  control-plane keys are taken from the file at the top of the repository; the service, the source and the
  bucket of the default dataset are never inherited (`scripts/chcloud.py`, `load_env`), so a script started
  with `BENCH_DATASET=large` cannot reach the default dataset's service or write to its public bucket. A
  measurement on a second service names its own file with `BENCH_ENV_FILE`; the ingestion measurement of this
  run uses `runs/large/ingest/.env`. `.env.example` lists the variables.
- **One page template, facts per dataset.** `report/template.html` is the same for every dataset. What a page
  says about a run that is in no result file is in the dataset's own `report/` folder: `run.json` (the label
  of the dataset, region and pricing region, what was left out and why, the sentences that interpret
  results), `method.html` (method and limitations) and `repro.html` (the section on reproduction). The
  builder takes every number from the dataset's raw files; a sentence that states a finding is either
  computed or written in `run.json` next to the figures it rests on.
- **Two pages.** `BENCH_DATASET=large python3 scripts/build_report.py` writes `runs/large/index.html`, the
  report of this run alone. `python3 scripts/build_report.py` writes `index.html` at the top of the
  repository: the default dataset, and after it every other dataset whose baseline is complete, with a
  switcher at the top ("68 million rows", "1 billion rows"). The page opens on the default benchmark, and
  `index.html#large` opens this run. Each dataset is drawn from its own block of data by the same code. The
  page is one self-contained file and loads nothing from the network.
- **The check.** `scripts/verify_report.py` recomputes the numbers of a page from the raw files with code of
  its own, and for the page at the top of the repository it does so for every dataset in it. It reports as a
  problem every point that a dataset's `report/` folder still marks as open, so a page with an unwritten
  statement does not pass.
- **A script was renamed.** `scripts/compression.py`, which reads the table sizes, is now
  `scripts/table_sizes.py`: from Python 3.14 on the old name hides the standard library package `compression`
  from every script started in that folder. The copy under `versions/v1/` keeps its name.
- **What a contribution to a public repository still needs** is under "Publication concerns" and in the final
  state below: this run's dataset is not public, and its record names things that the owner of the data may
  want replaced first. [Superseded on 2026-12-07: see "The dataset as public files (2026-12-07)".]

## Final state (2026-12-05, 03:25 to 03:50 UTC)

Written by the engineer running the benchmark, after the last stage had reported. Nothing was deleted: no
service, no machine, no bucket.

- **The three services are stopped.** The ingestion service was stopped through the control plane: stop
  requested at 03:32:18 UTC, `stopped` reported at 03:34:57 (159 seconds). The control plane then listed
  `structured-logs-bench` (the default dataset, AWS us-east-1), `structured-logs-bench-large` and
  `structured-logs-bench-large-ingest` (both AWS us-east-2) as `stopped`, each with three replicas of 32 GiB
  and idle scaling off. The first service of this run has been stopped since 00:56:51 UTC ("The closing
  steps") and the default dataset's service since 15:22:38 UTC on 2026-12-04. The last stop was requested
  with the control-plane client of the repository (`scripts/chcloud.py`), after a check that the service of
  `runs/large/ingest/.env` is the one named `structured-logs-bench-large-ingest`.
- **What the services keep.** The first service of this run keeps the source table `otel.otel_logs`, the base
  snapshot and the two benchmark tables. The source table holds the generated card data as the source files have it;
  LD3 rewrote it in the base snapshot and so in everything built from the snapshot. The ingestion service
  keeps no table ("The end of the measurement").
- **The bucket, the key and the service account,** read again with `gcloud` at 03:36:31 UTC: no service
  account whose name begins with `structured-logs-bench`, no HMAC key of such an account in any state. The
  bucket is in US-EAST5 with public access prevention enforced and uniform bucket-level access. Its policy
  has four bindings, all of them roles of the project's owners, editors and viewers, none for a service
  account and none for everyone. It holds 60 objects, all under `native/`, 37,966,440,678 bytes. Two requests
  without credentials were answered 403 and 401. `runs/large/.env` has no key entry any more.
- **The records.** The last `runs/large/vm.sh pull` (03:36:03 UTC) changed no file; a dry run before it listed
  none. `mask_identifiers.py --check` found none of the eight identifiers it looks for under `runs/large/raw/`.
  The figures of the ingestion measurement were computed a second time from `raw/ingest/ingest.jsonl` with code
  that shares nothing with `scripts/ingest_test.py`: eight runs in five cases, every value of
  `raw/ingest/summary.json` reproduced.
- **The client VM is shut down, and its credentials were removed first.** At 03:37:15 UTC the copies of the
  credentials were deleted on the VM: its three env files (the control-plane keys and the passwords of the two
  services) and a curl configuration of step 0 that held the password of the first service. A search of the
  home folder and the temporary folders of the VM for the three secret values then found no file, and the VM
  has no shell history file. At 03:37:37 UTC the VM was shut down from inside (`sudo shutdown -h now`); from
  03:38 it no longer answered.
  - Why from inside: the two AWS sessions of the workstation had expired during the night, so the instance
    could not be stopped through the AWS API, and for the same reason its state could not be read there
    afterwards. The instance was launched without a setting for what a shutdown from inside does, and the
    default of EC2 is to stop the instance and keep its volume. **To confirm after the next login:** the
    instance is in the state `stopped`.
  - What its volume keeps (100 GB, encrypted): the VM's copy of the repository with the raw results (28 MB)
    and, under `~/src`, the three source files (28 GiB), which hold the generated card data as the source has it.
  - To use it again: start the instance, write its new public address into `ORCH_HOST` of `runs/large/.env`
    (the address changes with a stop), run `runs/large/vm.sh push`, which brings back the two env files of this
    run, and copy the control-plane keys by hand.
  - Created for the VM in AWS us-east-2 and still there: the instance with its volume, a security group that
    admits SSH from the workstation's address only, and a key pair, both named
    `structured-logs-bench-orchestrator`. The private key is on the workstation, outside this folder.
- **The reports.** `runs/large/index.html` and the page at the top of the repository were built from the
  final records. `scripts/verify_report.py`: 11,706 checks and 0 problems for this run's page,
  19,947 checks and 0 problems for the page with both datasets (8,232 of them for the
  default dataset). Both views of the combined page and the page of this run alone were rendered in a
  headless browser with every switch of the page pressed: no section failed. Every file of the folder that
  can be checked in was scanned for the values of the private env files, for key patterns, for identifiers
  of the services, the organisation and the machines, for card numbers and e-mail addresses: none found.
- **Left for the requester to decide.**
  - Whether to delete the ingestion service (it holds nothing), the client VM with its volume, security
    group and key pair, and the private bucket (its 60 files can be written again from the first service with
    `scripts/export_native.py`, as long as that service exists).
  - What has to happen before this run is contributed to a public repository. The dataset is not public, so
    the run cannot be repeated by a reader. "Publication concerns" lists what the data exposes; the source
    table and the source files still carry the full generated card numbers, and the tables that were measured carry the
    rewritten ones. Independent of the data, the files of this run name things of the source environment
    and of the run: node and pod names in example rows and query results, and the name of the private bucket
    in the manifests under `runs/large/ingest/`, in `raw/publish/` and once in this record, from where it also
    reaches the report. [Superseded on 2026-12-07: see "The dataset as public files (2026-12-07)".]

## After the run: the requester's decisions of 2026-12-06

Written by the engineer running the benchmark. The requester read the summary of the run and decided the
points that the final state had left open. Nothing was measured, and no service or machine was started.

- **The client VM stays, stopped, to be used again.** The AWS session of the workstation was renewed, and what
  the final state left to be confirmed is confirmed: read through the AWS API at 10:55 UTC, the instance is
  `stopped`, with the reason "instance initiated shutdown". Its shutdown behaviour is `stop`. It has no fixed
  address, so it gets a new one with every start. Its one volume (100 GB, encrypted) is attached and would be
  deleted with the instance, so the instance is not to be terminated. While it is stopped only the volume is
  billed. How to start it again, what has to be renewed after a start (its address in `runs/large/.env`, the
  SSH rule, the access lists of the services, the credentials) and what its volume keeps is written for
  whoever picks the work up in a working note that is kept outside the repository, together with the rules of
  the benchmark and the state of the other resources.
- **The three services are still stopped** (control plane, 10:53 UTC), each with three replicas of 32 GiB. The
  requester has not asked for a service or a bucket to be deleted, and none was.
- **The dataset may be made public.** The requester states that the data is not real, the e-mail addresses
  included, and that it is safe to put into a public bucket. That ends the "not for now" of the request and
  answers "Publication concerns". **It was not yet done when this was written.** The `gcloud` session of the
  workstation had expired, and only the requester can renew it. At 10:55 UTC a request without credentials for
  a file of the bucket was answered with 403 and one for a listing with 401. What is to be opened is the
  bucket with the 60 Native files that the ingestion measurement read ("The files of the whole dataset"): the
  records of the base snapshot in both forms, which are the records that were measured, with the card data as
  LD3 rewrote it. The three source files, which carry the generated card data as delivered, are not part of it. When the
  bucket is open, a request without credentials has to return the data, the page and the documents have to
  stop saying that the dataset is not public, and the reproduction script has to be extended to this dataset.
  Until then every such statement in the page and the documents stands. [What followed on 2026-12-07 is
  in "The dataset as public files (2026-12-07)".]
- **One report with two tabs.** The requester asked for the two benchmark sizes as two tabs at the top of the
  one report. The switch between the datasets, until now a small control in a bar at the top, is a row of two
  tabs, "68 million rows" and "1 billion rows", each with a line that says what the run is.
  `report/template.html` is the only file of the page that changed. The page of this run alone has no tabs, as
  before. No figure of either dataset changed.
- **Checks.** `scripts/verify_report.py`: 11,706 checks and 0 problems for this run's page, 19,947 checks and
  0 problems for the page with both datasets (8,232 of them for the default dataset), the same counts as on
  2026-12-05. Both tabs of the page with both datasets and the page of this run alone were rendered in a
  headless browser with every switch of the page pressed: no section failed. The scan of every file that can
  be checked in, and of the working note kept outside the repository, found none of the values of the private
  env files, no key pattern, no identifier of a service, the organisation or a machine, no card number and no
  e-mail address.

## The dataset as public files (2026-12-07)

Written by the engineer running the benchmark. Nothing was measured, and no service or machine was started.
All times are UTC, on 2026-12-07.

- **The decision.** On 2026-12-06 the requester had allowed the dataset to be made public, and the section
  before this one planned to open the bucket of the ingestion measurement once the `gcloud` session of the
  workstation was renewed. On 2026-12-07, with the session renewed, the requester decided otherwise: the whole
  dataset is not to be made public; the files of the one billion rows are to be moved into a subfolder that is
  public, so that only a subset is public.
- **How it was read.** This is the reading of the engineer running the benchmark, and it was told to the
  requester as such. The subset is the 60 files of "The files of the whole dataset" above: the records of the
  base snapshot in both forms, which are the records that were measured, with the card data as LD3 rewrote it.
  ("Whole" in that heading sets the half hour of this run against its rehearsal sets.) What stays closed is
  everything else: the source of the dataset in its bucket, which this benchmark only reads; the three source
  files, which carry the generated card data as delivered; and the bucket of the ingestion measurement. The public
  subfolder is a new folder, `1b/`, of the bucket `clickhouse-structured-logs-benchmark`, which has been
  readable by everyone since the default dataset was published. So no bucket was opened, and no policy and no
  setting of any bucket was changed.
- **What was done.**
  - 11:16:52: the settings of both buckets were read. `clickhouse-structured-logs-benchmark`: multi-region US,
    uniform bucket-level access, public access prevention inherited; its policy gives
    `roles/storage.objectViewer` to `allUsers`. `clickhouse-structured-logs-benchmark-1b`: region US-EAST5,
    uniform bucket-level access, public access prevention enforced.
  - 11:19:54: the 60 objects of the private bucket were listed: 37,966,440,678 bytes. Size and CRC32C of every
    object equal `ingest/manifest.json`, and the rows of the typed files add up to 999,979,001.
  - 11:20:18 to 11:20:46: `gcloud storage rsync -r gs://clickhouse-structured-logs-benchmark-1b/native
    gs://clickhouse-structured-logs-benchmark/1b/native`. The copy ran inside Google Cloud Storage; no file
    passed through the workstation, and nothing was changed or deleted in the private bucket.
  - 11:20:55: the folder `1b/` was listed: 60 objects, 37,966,440,678 bytes, created between 11:20:31 and
    11:20:45, each with the size and CRC32C of its original, and nothing else.
  - 11:21:17 to 11:21:32, without credentials: each of the 60 public URLs answered with HTTP 200 and the size
    and CRC32C of the manifest, and a listing of the folder through the JSON API returned the same 60 objects.
    In the same pass the private bucket answered five requests (the object by path, with the bucket as host
    name and through the JSON API, a listing through the JSON API and by path) with 403, 403, 401, 401 and
    403.
  - 11:21:46 to 11:22:05: ClickHouse local 26.6.1.141 on the workstation read the last file of each form
    through its public URL with the `url` function, without credentials: 14,317,163 rows in each, as the
    manifest says, from 00:29:00 to 00:29:23.999998226; the 14 typed columns in one, `Timestamp` and `Line` in
    the other.
  - 11:24:28: the policies were read again. That of the private bucket names no member that means everyone.
  - 11:27:39 to 11:27:45: the 34 published files of the default dataset, which are in the same bucket,
    answered without credentials with the size, MD5 and CRC32C of `reproduce/manifest.json`. The bucket holds
    what it held (34 Native and 34 Parquet objects) and the 60 new ones.
  - Kept in `raw/publish/public_copy.json`: both listings, the comparison file by file and the answers to the
    requests without credentials.
- **A copy, not a move.** The requester's word was "move". The 60 originals are still in the private bucket.
  The scripts of the ingestion measurement read this dataset from that bucket, in the region next to the
  service, through a named collection and a temporary key (`dataset.json`, block `ingest`; "The bucket and the
  key"), and the request of the benchmark is to delete nothing that the requester has not named. The same
  bytes therefore exist twice, 35.4 GiB each. Whether the originals are removed is put to the requester. If
  they go, a run of the ingestion measurement has to copy them back first or read the public copies, which no
  script does today.
- **What is public, and what is not.** Public are
  `https://storage.googleapis.com/clickhouse-structured-logs-benchmark/1b/native/structured/logs_structured_NN.native.zst`
  and `.../1b/native/unstructured/logs_unstructured_NN.native.zst`, `NN` from `00` to `29`: 30 files and
  16,212,978,127 bytes of typed columns, 30 files and 21,753,462,551 bytes of lines, 999,979,001 rows in each
  form. They carry what "Publication concerns" lists for the bodies and the fields of the benchmark tables,
  with the card numbers and verification codes as LD3 rewrote them. Among it: e-mail addresses in bodies
  (99.84% of the occurrences at the three example domains; 4,592 occurrences and 2,615 distinct addresses at
  three real mail providers), postal addresses in order details, user ids, network addresses inside the source
  cluster, the node, pod and namespace names of that cluster as fields, and the 651,765 rows of the cluster's
  own system services. The requester's statement of 2026-12-06 covers them: the data is not real, the e-mail
  addresses included, and safe to put into a public bucket. Not public: the source files and their bucket, the
  bucket of the ingestion measurement, and the tables on the stopped services.
- **What changed in the repository.** `report/run.json` of this run: the note of the tab is "Test run on a
  larger dataset", the note at the top of the page no longer says "not public", and the description of the
  source says which part is public. `report/repro.html` names the files and says what was checked.
  `report/method.html` words the first limitation as "A test run without a one-command reproduction".
  `dataset.json` has a block `published`, and the note of its block `ingest` says that the measurement reads
  the private bucket. `README.md` has a section "The files of the test run". `version.json` and `REVIEW.md`
  say that the records are published as files. The working note for whoever picks the work up, which is kept
  outside the repository, has the new state of both buckets. `ingest/manifest.json` is unchanged: it describes the files the measurement read, and the
  public files have the same paths under `1b/`.
- **Not done.** The reproduction script was not extended to this dataset. The section before this one names
  that as a step that follows the publication. The requester has not asked for it, and it cannot be tested
  without a server that holds a billion rows. The page says so: there is no one-command reproduction for this
  run. No script of the repository reads the public copies.
- **State of the resources.** The three services are stopped (control plane, 11:28:05). The state of the
  client VM could not be read on this day, because the AWS session of the workstation had expired again. It
  was read as `stopped` on 2026-12-06 at 11:17, and nothing has been asked of it since.
- **Checks.** `scripts/verify_report.py`: 11,706 checks and 0 problems for this run's page, 19,947 checks and
  0 problems for the page with both datasets (8,232 of them for the default dataset), the same counts as on
  2026-12-06. Both tabs of the page with both datasets and the page of this run alone were rendered in a
  headless browser with every switch of the page pressed: no section failed. Compared as text with the page of
  2026-12-06, the view of this run differs in the note of its tab, the note at the top, the description of the
  source, the first limitation, the section "Reproduce", the time of generation and the sections of this
  record that the page shows. No figure differs. The scan of every file that can be checked in found none of
  the values of the private env files, no key pattern, no identifier of a service, the organisation or a
  machine, no card number and no e-mail address.

## The repository as it is published (2026-12-07 and 2026-12-08)

Written by the engineer running the benchmark. Nothing of this run was measured again: its numbers are those
of the sections above. All times are UTC. The section of the same name in `runs/small/methodology.md` records
what the publication changed for the repository as a whole: the request and how it was read, the layout, the
page, the generated documents, the reproduction script, the three reviews and the checks before the push.
This section records what it changed for this dataset.

### Layout and documents

- **How to read the paths of older entries.** The default dataset moved from the top of the repository into
  `runs/small/`. Where an entry above names `methodology.md` "at the top of the repository", or a path of the
  default dataset that begins with `raw/`, `sql/`, `queries/` or `versions/`, the file is under `runs/small/`
  today. The paths of this dataset did not change. Two files of this dataset are gone:
  `runs/large/report/method.html` and `runs/large/report/repro.html`, whose content is in
  `runs/large/report/findings.md`. `runs/large/index.html`, the page of this dataset alone, is no longer kept
  in the repository; `BENCH_DATASET=large python3 scripts/build_report.py` writes it.
- **The findings are a README.** `runs/large/README.md` is generated from `runs/large/report/findings.md` and
  the result files of this run (`scripts/findings.py`; `runs/small/methodology.md` records how the generated
  sentences were compared with the page). The page keeps the results, the tables and the notes a reader needs
  next to a number. One cross-reference in `report/run.json` was reworded, because the note it pointed at is
  now the section "Threads" of the README.
- **Files that the table "Files of the large run" does not list,** because they came after stage 1:

  | Path | Content |
  |---|---|
  | `runs/large/README.md` | the findings of this benchmark, generated |
  | `runs/large/report/findings.md`, `runs/large/report/run.json` | the text of the findings with a placeholder for every computed sentence and table, and the facts of the run that are in no result file |
  | `runs/large/reproduce/` | what the reproduction script needs for this dataset: `manifest.json` (the 60 public files with rows, sizes, checksums and the fingerprints), `create_tables.sql` and `verify.sql` |
  | `runs/large/make_reproduce_manifest.py` | derives that manifest from `ingest/manifest.json` and the record of the public copy (`raw/publish/public_copy.json`) |
  | `runs/large/ingest/` | the manifests of the files that the ingestion measurement read, and the table definitions of that measurement |
  | `runs/large/ingest_plan.sh`, `ingest_sizes.py`, `ingest_diagnose.py`, `ingest_cleanup.py` | the ingestion measurement on its own service: the order in which it is run, where the bytes of its tables are, the diagnosis of the first attempt, and the cleanup |
  | `runs/large/harness_test.py`, `harness_dryrun.py`, `harness_readiness_test.py` | tests of the measurement harness: on scratch tables of this service, as a dry run for the default dataset without a connection, and of its readiness wait |
  | `runs/large/raw/` | besides the folders of stage 1: `design/`, `validation/`, `explain/`, `results/`, `compression/`, `harness_test/`, `ingest*/`, `publish/`, `pricing/` |

### The reproduction covers this dataset

- **What is superseded.** The entry of 2026-12-07 above says that the reproduction script was not extended to
  this dataset and that it could not be tested without a server that holds a billion rows. Both are
  superseded. `reproduce/run.py --dataset large` loads the 60 public files, compares both tables with the
  fingerprints of `reproduce/manifest.json`, checks the ten query pairs, compares their results with the
  results of this run and measures them.
- **The files it needs** are in `runs/large/reproduce/`: the two table definitions as the benchmark service
  has them, with every codec written out, the statements of the content check, and the manifest.
- **The limitations of the findings changed with it.** "A test run without a one-command reproduction" is
  gone, and one was added: the source files of this dataset are not public, so a reader can check the
  published files against the fingerprints, not against the source.
- **What a reproduction of this dataset cannot repeat.** The published cold figure of this run is run 1, read
  from object storage by the replica itself through a setting of this service, after a restart; run 2, the
  first through the regional cache, is reported on its own. The script sends no such setting and restarts
  nothing: it reports the first run after the caches were emptied, and the fastest later run. The sweep, the
  control session and the ingestion measurement are not part of it.

### What was masked or reworded before publication

Two reviewers that had not seen the work read every file that was to be published, one of them the record and
the raw files of this dataset. No credential, no id of an account, an organisation or a service, no host name
and no public address of a real machine was found. What was found, and what was done on 2026-12-08, with no
figure and no result changed:

- **Example values in two inspection outputs** (values of source attributes that the benchmark tables do not
  carry). `raw/source_inspection/12_resource_attribute_keys.txt`: 6 values, the UUID of a pod, the time of a
  restart, a container id, a service instance id and two hashes of a configuration.
  `raw/source_inspection/13_log_attribute_keys_by_service.txt`: 19 values, the UUID of the pod in 16 log file
  paths, two UUIDs in the log of the cluster's own database and the name of a collection at the end of one
  error message. A masked value says what it was and when it was masked.
- **Settings of the service profile that have nothing to do with the benchmark** were taken out of the list of
  changed settings of every run record: the three settings that concern AI functions. That is 1,224 entries
  on the 408 lines of `raw/results/runs.jsonl` and 48 entries on the one line of
  `raw/ingest_diagnosis/attempt1_running.jsonl`. Every line is equal to the old line without these keys; a
  record now lists 92 to 94 changed settings where it listed 95 to 97. No script reads these keys. The other
  settings of the profile stayed, the limits on object storage requests, the fault injection and the trace
  sampling included.
- **Two named collections of the platform** are no longer written by name (`raw/ingest/cleanup.json`, 18
  places, and one sentence of this record).
- **The cache servers.** This record keeps the mechanism (a set of cache servers in each availability zone, a
  replica reads only from those of its own zone, the fleet is shared with other services) and no longer
  states the size, the capacity or the fill level of the fleet. In `raw/config/service_default_settings.txt`
  the capacity is masked in three rows.
- **Card numbers.** They are made up by the load generator of the demo shop, and the requester stated on
  2026-12-06 that none of the data is real. The dated reasoning above was not rewritten: three notes marked
  "Added 2026-12-08" say so where the reasoning stands, and the word "generated" was put in front of "card
  data" or "card numbers" in six places where the words stood alone.
- **Statements that were true when written and are superseded** got a pointer in square brackets to "The
  dataset as public files (2026-12-07)", in five places.
- **Notes in four JSON files.** The descriptions of the three manifests under `ingest/` and the note of the
  block `ingest` of `dataset.json` now say that "not public" describes the copies in the private bucket that
  the ingestion measurement read, and that the public copies are listed in `reproduce/manifest.json`. The
  field `access`, which the scripts read, is as it was.
- **Kept as they are, by decision:** the names of the benchmark's own services, buckets, key pair and service
  account, the description of the access arrangements, the observations about the staging environment
  (replaced replicas, unequal replicas, shared cache servers, the memory of the hosts) and node and pod names,
  which are values of the published dataset.

### Tests of the reproduction of this dataset (2026-12-07, 23:23, to 2026-12-08, 02:36)

| Server | ClickHouse | What ran | Time | Checks | Hot (range) | Cold (range) | Log |
|---|---|---|---|---|---|---|---|
| Self-managed: the single binary on macOS 26.7 (Apple M5 Max, 18 cores, 64 GiB), local disk | 26.6.1.141 | setup check | 7 min (load and merge 7 min) | 70,200,596 rows per table; both tables hold the same records; 10 of 10 query pairs identical | not measured | not measured | [`large-single-binary-macos-check.log`](../../reproduce/tests/large-single-binary-macos-check.log) |
| The same server | 26.6.1.141 | all steps (other tests shared the machine and its connection during the load) | 2 h 06 min (load and merge 1 h 50 min) | 999,979,001 rows per table; content as published; 10 of 10 query pairs identical; 90 of 100 measured results as published (the ten runs of Q8 differ: this server version puts a record of the last half millisecond before a boundary into the next 600 ms bucket, see [section 5](../../reproduce/README.md#5-does-your-result-agree-with-the-published-one)) | 10.8× (3.67× to 33.5×) | 4.65× (0.31× to 25.0×) | [`large-single-binary-macos.log`](../../reproduce/tests/large-single-binary-macos.log) |
| ClickHouse Cloud: three replicas of 32 GiB and 8 vCPU, AWS us-east-2 | 26.8.1.969 on three replicas | all steps, in two parts (the log says why), then `validate` again and `drop` | 2 h 32 min of work (load and merge 1 h 41 min); 26 min more passed between the two parts | 999,979,001 rows per table; content as published; 10 of 10 query pairs identical; all 100 measured results as published | 17.2× (2.10× to 94.2×) | 6.11× (0.13× to 56.5×) | [`large-cloud.log`](../../reproduce/tests/large-cloud.log) |

- **What both full runs showed.** Both tables held exactly the published records: 999,979,001 rows and the
  fingerprints 1501959136985030123 and 3017837530971038992, with no line that fails to parse. All ten query
  pairs returned the identical result from both tables. The page of each run drew without a failed section.
- **A content check that ran for 19 minutes lost its connection.** On the service the check of the
  unstructured table reads a billion lines and parses each back into its fields. It ran for 1,146 seconds,
  and the script waited for the answer on a connection that carried nothing in that time. The connection was
  dropped on the way without an error on either side: the query log of the service shows the statement
  finished at 01:25:05, the service ran no query after that, and the script was still waiting when it was
  stopped by hand shortly before 01:31. Nothing was wrong with the data. The script was changed: the
  statements of `verify` and `validate` ask the server for progress headers every ten seconds, every
  connection uses TCP keepalive, a line announces the long check, and a connection that is lost in `verify`
  ends the step with a message that nothing was changed and that the step can be run again. The run was
  continued at 01:31:06 from `verify`, in the same results folder, with the changed script: the two checks
  took 21 minutes and answered. The measured queries are sent as in the published harness, without progress
  headers; the longest of them ran for 74 seconds in this test and none lost its connection.
- **The times of the two runs.** Self-managed: 2 h 06 min in all, of which the load and the merge took 1 h 50
  min (inserts 46 and 37 minutes, final merges 13 and 14 minutes), `verify` 5 minutes, `validate` 2 minutes and
  the measurement 10 minutes. On the service: 2 h 32 min of work, of which the load and the merge took 1 h 41
  min (inserts 9 and 33 minutes, merges 28 and 31 minutes), `verify` 21 minutes, `validate` 6 minutes and the
  measurement 23 minutes; 26 minutes more passed between the two parts of that run.
- **The sizes of the tables, and why they are smaller than the published ones.** 21.0 GiB structured and
  53.0 GiB unstructured on the self-managed server (26.6.1), 21.1 and 53.0 GiB on the service (26.8.1), where
  the benchmark tables of this run take 25.27 and 59.14 GiB. The columns of the table take the same in both
  tests (12,760 and 12,761 MiB structured, 24,107 MiB unstructured). The difference to the benchmark tables
  is the one the ingestion measurement found and the section "Ingestion measurement" records: the two columns
  that the service keeps for every row, `_block_number` and `_block_offset`, take 4.27 and 5.70 GiB in the
  benchmark tables and almost nothing in tables that are filled from the files in time order. The
  instructions give 53 and 21 GiB as the sizes to expect and say where the difference comes from.
- **Storage needed for the load.** From the part log of the self-managed test: the inserts wrote 75.3 GiB in
  1,940 parts, up to 140.8 GiB of finished parts were on disk at once, and the last merge of the unstructured
  table (52.9 GiB of parts) could start only with twice that free, which makes 246.7 GiB in all. The folder of
  the server was sampled at 176.7 GiB at its largest; it also held the 10.3 GiB of the 68-million-row test.
  The rule for the free space of a merge was tested on a small disk (`runs/small/methodology.md`). The
  instructions ask for 300 GiB.
- **The limit on dropping a table.** A plain `DROP TABLE` of the unstructured table was refused by the
  self-managed server: "Size (56.87 GB) is greater than max_[table/partition]_size_to_drop (50.00 GB)". The
  step `drop` of the script lifts that limit for its own statement and removed both tables and the database.
  On the service the step removed both tables as well, the unstructured one with 53 GiB (02:30).
- **One result depends on the server version: the time buckets.** The self-managed test (26.6.1) returned the
  published result for nine queries and another one for Q8, in all ten measured runs and from both tables
  alike: 106 rows as published, 10 of them with one payment more or less. The cause is `toStartOfInterval`
  with an interval of 600 milliseconds on the `DateTime64(9)` column `Timestamp`. Version 26.6.1 rounds the
  timestamp to the millisecond before it looks for the bucket, so `00:13:30.599811267` is counted in the
  bucket that begins at `00:13:30.600`; `00:13:30.599499999` stays in the bucket before. Of the 7,185 records
  that Q8 counts, 6 lie in the last half millisecond before a boundary. The service of the published run
  (26.8.1) does not round. The expression was then evaluated on the release images 26.4 to 26.11 and on the
  26.12.1 binary: 26.4.5, 26.5.7 and 26.6.8 round; 26.7.38, 26.8.58, 26.9.49 and 26.10.24 return what the
  published run returned; 26.11.9, 26.11.13 and 26.12.1 do not round either, and they return the bucket as
  `DateTime64(9)`, also for an interval in seconds, where the earlier versions return `DateTime64(3)` and
  `DateTime`. On those versions the results of Q1, Q2, Q5, Q7 and Q8 therefore hold the published values
  written with nine decimal places, and the hash of their text is another one. Three checks of that: Q8 was
  run by 26.11.9 in both forms on the 36 seconds of records it reads, and its result differs from the
  published one in the decimal places only; the first two files of the dataset (70,200,596 rows per table,
  the same fingerprints on both servers) were loaded into a 26.6.1 and a 26.11.9 server and all ten pairs
  compared (Q3, Q4, Q6 and Q9 the same text, Q1, Q2, Q5 and Q7 the same values with other decimal places, Q8
  different as described, Q10 without a record in these files); and on empty tables of 26.11.9 the result
  columns of all twenty queries have the types of the published results except the bucket of these five.
- **What was done about it.** The queries were not changed: they are the queries that were measured, and both
  tables agree with each other on every version. The comparison of the script was changed: when the hash of
  a result is not the published one, the values are compared with every timestamp written without the zeros
  at its end, and a result that is equal then counts as the published result and is marked, in the output
  and on the page. The change was tested on the stored Q8 results of the three kinds of version and by
  running `validate` again on the service (all ten equal) and on the 68-million-row tables of a self-managed
  server. The instructions carry the table of versions and recommend 26.7 or later for this dataset;
  `reproduce/tests/README.md` says how each row of the table was established.
- **The multipliers of the two tests.** Self-managed: hot 10.8× (3.67× to 33.5×), cold 4.65× (0.31× to 25.0×).
  On the service: hot 17.2× (2.10× to 94.2×), cold 6.11× (0.13× to 56.5×). The published run has 16.7× (2.00×
  to 97.3×) and 5.03× (0.17× to 48.9×). The cold figures of a reproduction are not the published ones:
  nothing is restarted, and no read path is chosen.
- **Threads, again.** On the service, runs 2 to 5 of the unstructured form of Q1, Q5 and Q9 got 5, 4 and 5
  threads and were slower than their first run (43.6 against 32.3 seconds, 73.2 against 42.2, 67.8 against
  48.7). That is the effect the control session of this run measured, on the same three queries. The page of
  the reproduction marks the three hot values and explains the mark.

### Services and machines used for the tests

- **The ingestion service of this dataset** (`structured-logs-bench-large-ingest`: three replicas of 32 GiB and
  8 vCPU, AWS us-east-2, server 26.8.1) held no table before the test. It was started on 2026-12-07 at 23:10,
  and the entry of the workstation on its access list was replaced at 23:22 (`runs/small/methodology.md`).
  The test ran in the database `bench_repro` from 23:23:47 to 02:21:30. `validate` ran once more from 02:22 to
  02:26, the setup check of the 68-million-row dataset ran in `bench_repro_check` from 02:26 to 02:30, and the
  step `drop` removed both databases at 02:30. The service then listed no table and no database but its
  `default`. Its stop was requested at 02:30:33, and the state `stopped` was read at 02:33:12.
- **The benchmark service of this dataset** (`structured-logs-bench-large`) was not started. Its tables are as
  they were. At 02:33:34 the control plane reported all three services of the benchmark as stopped.
- **The self-managed test** ran on the workstation with the single binary 26.6.1 and its data on the local
  disk: the setup check from 23:34 to 23:41, the run from 23:42:44 to 01:49:12, the step `drop` at 01:49:25.
  For the comparison of versions, a second server of version 26.6.1 on the workstation held the first two
  files from 01:51 to 02:17, and a server of version 26.11.9 from the Docker image held them from 02:09 to
  02:17. All three servers were removed with their data.
- **The public files** were read by the servers of the tests. Nothing was written to a bucket, and the
  private bucket and the source were not used. The client VM was not used; its state was not read again,
  because the workstation had no valid AWS session, and it was last confirmed as stopped on 2026-12-06.

### After the first push: what the helper for the client VM copies (2026-12-08)

- **What was found.** `runs/large/vm.sh push` copies the repository to the client VM and leaves out what the VM
  does not need. Its filter was written for the layout in which the default dataset lay at the top of the
  repository. With the default dataset under `runs/small/`, the filter no longer left out that dataset's
  `versions/`, and it no longer left out its env file, which holds the credentials of the first service. The
  head of the script and the description of the command in "Working on the client VM" say that the VM gets
  neither. The filter did not leave out the folder of git either, which exists since the repository was
  created for the publication. A dry run of the filter into an empty local folder showed it: 1,676 entries,
  among them the env file of the default dataset, 342 entries of `runs/small/versions/` and 1,144 of the git
  folder.
- **Nothing was copied.** The VM was shut down on 2026-12-05, before the restructuring, and has been stopped
  since. No push ran with the new layout.
- **What was changed.** The filter now leaves out `runs/small/.env`, `runs/small/versions/`, the git folder and
  the working notes that are kept outside the repository (`.claude/`), besides what it left out before. Its
  entries for the two folders that lay at the top stay: the copy on the VM still has the old layout, and a
  push deletes nothing in a folder that the filter leaves out. The same dry run then lists 185 entries: code,
  SQL, queries and documents, and the two env files of this run, which travel with a push as before. No other
  file that git does not publish is among them. The usage text of the script was corrected with it. The
  change was not tried against the VM, because the workstation had no valid AWS session; the rules of the
  filter are what the dry run tests.

### After the first push: two decisions of the requester, and the passages on decision D17 (2026-12-08)

- **The originals stay.** The requester decided on 2026-12-08 that the 60 files in the private bucket
  `clickhouse-structured-logs-benchmark-1b` are kept. They are the files that the ingestion measurement read.
  Their copies under `1b/` of the public bucket are the ones the repository points readers at, and nothing
  else of this dataset is public.
- **The ingestion service stays stopped** and is not deleted (decision of the requester of the same day). It
  holds no table. The three services of the two benchmarks were read as stopped on 2026-12-08 at 08:51 UTC.
- **The passages on decision D17 were shortened** at the requester's request, here and in the other
  documents of the repository; what was done is in the last section of `runs/small/methodology.md`. In this
  record it is one row less in the table "Settings that matter" and the wording of one other row of that
  table, of one sentence and of three rows in the tables of checks. No figure changed.
