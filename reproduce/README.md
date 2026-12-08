# Reproduce a benchmark on your own ClickHouse server

`run.py` repeats the comparison of the two tables on a ClickHouse server you point it at: a self-managed (open
source) server or a ClickHouse Cloud service. It loads the published dataset, checks that the data is the same as
in the published run, checks that the ten query pairs return the same result from both tables, compares it with
the published result, measures every query on both tables and writes a report page in the format of the
published one.

It needs the address and the credentials of one server and nothing else. It does not use the ClickHouse Cloud
API, does not resize or restart anything, and creates tables only in the database you name.

**Use a server that does nothing else during the run.** Before every query and table the script empties the
server's caches and unloads the primary keys of all tables, not only its own. Other work on the same server
slows down, and it would distort the measurement.

| Benchmark | `--dataset` | Rows | Download | Free storage to plan for | Findings of the published run |
|---|---|---:|---:|---:|---|
| 68 million rows, the default | `small` | 68,049,604 | 5.1 GiB | 50 GiB | [`runs/small/README.md`](../runs/small/README.md) |
| 1 billion rows | `large` | 999,979,001 | 35.4 GiB | 300 GiB | [`runs/large/README.md`](../runs/large/README.md) |

The way through this page: [get a server](#1-get-a-server), [check the setup](#2-check-the-setup),
[run the benchmark](#3-run-the-benchmark), [read the result](#4-read-the-result),
[compare it with the published one](#5-does-your-result-agree-with-the-published-one) and
[clean up](#6-clean-up). If something stops, see [If a step fails](#if-a-step-fails).

## What you need

- **A ClickHouse server, version 26.4 or later**, that does nothing else during the run. The tables use the
  `text` index with a tokenizer and a preprocessor. The published runs used 26.4.1 (68 million rows) and 26.8.1
  (1 billion rows), and the script was tested on the versions listed under [What was tested](#what-was-tested).
  It was not tried on older versions. For the 1-billion-row benchmark take 26.7 or later if you can: on 26.4 to
  26.6 one of its ten results differs from the published one ([section 5](#5-does-your-result-agree-with-the-published-one)).
  The script runs against one server or one ClickHouse Cloud service, not against a self-managed cluster of
  several servers.
- **A user** that may create a database and tables, insert, read from a URL (the `url` table function), run
  `OPTIMIZE` and `SYSTEM FLUSH LOGS`, read the `system` tables and, on a service with several replicas, read them
  on every replica. The user `default` of a self-managed server and of a ClickHouse Cloud service can do all of
  that and is the simplest choice. `SYSTEM DROP ... CACHE` and `SYSTEM UNLOAD PRIMARY KEY` are used when the user
  may run them; a statement that is refused is skipped and listed in the results.
- **The server's query log must be on**, as it is in the default configuration of the packages, of the Docker
  image and of ClickHouse Cloud. Every time in the report is read from `system.query_log`. The script checks this
  before it does anything else and stops if the log is missing. The one case without a query log is the bare
  binary started without a configuration file, which is why this repository brings one (see below).
- **Outbound HTTPS from the server to `storage.googleapis.com`.** The server downloads the files itself; the
  machine that runs the script only sends statements.
- **Free storage on the server: 50 GiB for 68 million rows, 300 GiB for 1 billion rows.** Once merged, the two
  tables take 6.5 and 3.8 GiB (68 million rows) or 53 and 21 GiB (1 billion rows). The rest is room for the
  load. The parts that the inserts write are merged several times, and a merged part stays on disk for eight
  minutes after its merge. And ClickHouse starts a merge only when the free space is more than twice the size of
  the parts it merges. In our tests on a local disk the load held up to 32 GiB and the last merge asked for 40 GiB
  in all (68 million rows), and 141 GiB and 247 GiB (1 billion rows). On ClickHouse Cloud storage grows as needed.
- **Memory.** The load needs the most: in the published measurement an insert peaked at 4.7 GiB with the four
  insert threads the script uses. The tests ran on servers with 31 to 64 GiB. On a server with less than about
  8 GiB, lower `--insert-threads`; that was not tested.
- **On the machine that runs the script:** Python 3.9 or later (standard library only, nothing to install) and
  a copy of this repository. It can be the machine of the server.

```bash
git clone https://github.com/ClickHouse/structured-logging-benchmark.git
cd structured-logging-benchmark
```

All commands below are run from this folder.

## 1. Get a server

Use one of the three below, or a server you already have that meets the list above. Each of the three was
tested with this repository.

### The single binary (Linux, macOS)

No installation, no password, everything in one folder. Two terminals, both started in the folder of the clone.

```bash
# terminal 1
REPO=$(pwd)
mkdir -p ~/clickhouse-bench && cd ~/clickhouse-bench     # the data goes here: 50 GiB free (small), 300 GiB (large)
curl https://clickhouse.com/ | sh                         # downloads the newest ClickHouse as ./clickhouse
./clickhouse server --config-file="$REPO/reproduce/server/config.xml"
```

The server prints nothing more when it is ready; leave it running. In the second terminal:

```bash
# terminal 2
curl http://localhost:8123/ping                           # answers "Ok." when the server is ready
python3 reproduce/run.py --dataset small --host localhost --files 2 --database bench_repro_check all
```

- Do not set `CLICKHOUSE_PASSWORD`: this server has the user `default` without a password and listens on this
  machine only (HTTP port 8123).
- Start it with the configuration file. A server started from the bare binary without one keeps no query log,
  and the script then stops before it creates anything, with a message that says so.
- To stop the server press Ctrl-C in terminal 1. `rm -rf ~/clickhouse-bench` removes the binary and the data.

### Docker

The official image. Its default configuration keeps a query log.

```bash
export CLICKHOUSE_PASSWORD='choose-a-password'
docker run -d --name clickhouse-bench -p 127.0.0.1:8123:8123 -e CLICKHOUSE_PASSWORD="$CLICKHOUSE_PASSWORD" \
  --ulimit nofile=262144:262144 clickhouse/clickhouse-server:26.11.9.22
until curl -fsS http://localhost:8123/ping >/dev/null 2>&1; do sleep 1; done    # wait until the server answers
python3 reproduce/run.py --dataset small --host localhost --files 2 --database bench_repro_check all
```

- The image admits connections from outside the container only when a password is set. The script reads the
  same variable, so keep it set in the terminal you run the script in.
- The data is in a volume of the container, inside Docker's own storage: the free storage has to be there. On
  Docker Desktop that is the disk of its virtual machine, which is too small for the 1-billion-row benchmark
  unless you enlarge it. To keep the data in a folder of your choice instead, add
  `-v "$HOME/clickhouse-bench:/var/lib/clickhouse"` to the `docker run` line.
- `docker rm -f -v clickhouse-bench` stops the server and removes it with its data.

### ClickHouse Cloud

You need a ClickHouse Cloud account. The run is billed like any other use of the service: compute for the time
of the run, storage until you remove the tables.

1. Create a service for this run. The published runs and the tests used three replicas of 32 GiB and 8 vCPU;
   other sizes were not tested with this script.
2. Note the password of the user `default`. It is shown once when the service is created and can be reset in
   the console.
3. In the settings of the service, add the address of the machine that runs the script to the IP access list (a
   connection from an address that is not on the list is closed without an answer), and set the same minimum and
   maximum memory, so that the size is fixed for the run. The report states the size the service had when the
   measurement began.
4. Copy the host name from the "Connect" panel of the service. It is the name only, without `https://` and
   without a port.

```bash
export CLICKHOUSE_PASSWORD='the password of the user default'
python3 reproduce/run.py --dataset small --host <id>.<region>.<provider>.clickhouse.cloud --secure \
  --files 2 --database bench_repro_check all
```

When you are done, remove the tables (step 6) or delete the service.

## 2. Check the setup

The last command of each block above is the check. With `--files 2` the script loads only two files of each
form into a database of its own (`bench_repro_check` here) and runs every step up to the comparison of the query
results. It shows whether the server accepts the tables, can reach the files, keeps a query log, accepts the
cache statements and returns equal results from both tables. It measures nothing.

For `small` the two files hold 8 million rows per table and the check took 2 to 7 minutes in our tests, nearly
all of it the download. For `large` they hold 70 million rows per table, more than the whole small dataset, and
the check took 7 to 8 minutes on a local server.

A check that passed ends with:

```text
check: the server keeps a query log; cache statements accepted: 13/13
the setup works with this server. The tables in bench_repro_check hold part of the dataset: remove them with the step drop (same options) when you no longer need them, and use another --database for the full run, or the default.
```

Remove the tables of the check with the same options and the step `drop` instead of `all`:

```bash
python3 reproduce/run.py --dataset small --host localhost --files 2 --database bench_repro_check drop
```

## 3. Run the benchmark

The same command without `--files` and `--database`, with the options of your server:

```bash
python3 reproduce/run.py --dataset small --host localhost all                                              # single binary, Docker
python3 reproduce/run.py --dataset small --host <id>.<region>.<provider>.clickhouse.cloud --secure all    # ClickHouse Cloud
```

For the 1-billion-row benchmark write `large` in place of `small`. Each dataset gets a database of its own
(`bench_repro` and `bench_repro_large`, unless you name one with `--database`), so both can be on one server.

**What to expect.** Nearly all of the time goes into the load: the server downloads the files, inserts them and
merges each table into one part. These are the times of our tests ([What was tested](#what-was-tested)); the
connection of the server to the files and its disks decide most of it.

| | 68 million rows | 1 billion rows, local server | 1 billion rows, ClickHouse Cloud |
|---|---|---|---|
| `create`, `load` and the merge | 13 to 36 min | 1 h 50 min | 1 h 41 min |
| `verify` | 17 to 68 s | 5 min | 21 min |
| `validate` | 5 to 27 s | 2 min | 6 min |
| `bench` | 43 s to 4.5 min | 10 min | 23 min |
| In all | 14 to 38 min | 2 h 06 min | 2 h 32 min |

A healthy run looks like this. These are lines of our second test on Linux, shortened where `...` stands. That
run was started with `--name linux-binary`; without `--name` the results folder is named after the time. Times
are UTC.

```text
note: CLICKHOUSE_PASSWORD is not set; connecting without a password
[01:52:40] dataset small; database bench_repro; server 26.12.1.2006; results in reproduce/results/small-linux-binary; times are UTC
[01:52:40] create: create_logs_unstructured
[01:52:40] create: create_logs_structured
[01:52:48] load: logs_structured file 1/17 (703,437 rows) done, 7s elapsed
[01:53:08] load: logs_structured file 2/17 (4,350,577 rows) done, 27s elapsed
...
[01:58:15] load: logs_structured file 17/17 (3,501,275 rows) done, 335s elapsed
[01:59:15] load: logs_structured: 11 parts, 0 merges running, merging for 60s
[01:59:55] load: logs_structured holds 68,049,604 rows in one part (merged after a further 100s)
[02:00:00] load: logs_unstructured file 1/17 (703,437 rows) done, 5s elapsed
...
[02:04:06] load: logs_unstructured file 17/17 (3,501,275 rows) done, 251s elapsed
[02:04:06] load: logs_unstructured: 11 parts, 1 merges running (furthest at 2%), merging for 0s
[02:05:25] load: logs_unstructured holds 68,049,604 rows in one part (merged after a further 79s)
...
[02:05:43] verify: structured_fingerprint: OK {"rows": 68049604, "row_fingerprint_sum": 2253142784097013366, "other_fields_fingerprint_sum": 5274597358233123081}
[02:05:43] verify: unstructured_round_trip: OK {"rows": 68049604, "unparsed_lines": 0, "row_fingerprint_sum": 2253142784097013366, "other_fields_fingerprint_sum": 5274597358233123081}
[02:05:45] validate: q01 EQUIVALENT rows=3572, equal to the published result
...
[02:05:49] validate: q10 EQUIVALENT rows=14, equal to the published result
[02:05:49] validate: all 10 results are equal to the published ones
[02:05:49] bench: row counts verified (68,049,604 in both tables, each in one part)
[02:05:50] bench: q01 structured    first 88 ms, fastest later 83 ms (cache statements accepted: 13/13)
[02:05:57] bench: q01 unstructured  first 1109 ms, fastest later 989 ms (cache statements accepted: 13/13)
...
[02:06:32] bench: q10 structured    first 89 ms, fastest later 6 ms (cache statements accepted: 13/13)
[02:06:32] storage: logs_structured: columns 2,168 MiB, on disk 3,490 MiB
[02:06:32] storage: logs_unstructured: columns 2,781 MiB, on disk 5,479 MiB
```

- While a file is inserted nothing is printed. A file of the 1-billion-row dataset is up to 0.8 GiB, so on a
  slow connection minutes can pass between two lines.
- While a table is merged the script prints a line at the start and then one about every five minutes
  (`... parts, ... merges running`). That is normal, and it can take half an hour for a table of the
  1-billion-row dataset. If the server cannot start a merge, the script prints the server's reason once.
- During a merge the terminal of the single binary can show an error `DynamicQueryHandler: ... Broken pipe, while
  writing to socket` with a stack trace. That is expected and harmless: the script asks for the merge, does not
  keep that request open and watches the parts of the table instead.
- Running the same command again is safe: `create` keeps existing tables, `load` skips the files that are
  complete and loads nothing twice. If a load was interrupted inside a file, the script says so and asks you to
  remove the tables first.

## 4. Read the result

The run above ended with its headline figures next to the published ones and with the path of its report page:

```text
[02:06:32] result: hot (fastest of runs 2 to 5): the structured table is 8.43x faster, geometric mean over 10 queries, range 0.50x to 30.00x. Published run: 7.43x
[02:06:32] result: cold (first run after the caches were emptied): the structured table is 5.14x faster, geometric mean over 10 queries, range 0.09x to 18.11x. Published run: 3.82x
[02:06:32] result: the published cold figure is the first run after a restart of the service; yours is not (see reproduce/README.md)
[02:06:32] report: open /work/structured-logging-benchmark/reproduce/results/small-linux-binary/index.html
```

Open that page in a browser: it is the report of your run, in the format of the published one, with every
query, the table sizes and the configuration of your server. It is one self-contained file. If the script ran
on a remote machine, copy the file to your own and open it there.

The folder next to the page (`raw/`) holds what the page was built from: every execution with the server's
statistics, the results of the checks and the table sizes. The page and these files name your server as it
names itself (`hostName()`); replace that before you pass them on.

## 5. Does your result agree with the published one?

**These must hold on any server**, and the script stops or says so when one does not:

- `verify` prints `OK` for both tables: they hold exactly the published records (row count and two content
  fingerprints, which are sums of hashes over every value of every row).
- `validate` prints `EQUIVALENT` for all ten queries: both tables return the same result, row for row.

| Benchmark | Rows returned by Q1 to Q10 |
|---|---|
| 68 million rows | 3572, 1369, 19, 9, 48, 100, 864, 120, 15, 14 |
| 1 billion rows | 3068, 1468, 17, 20, 564, 100, 599, 106, 10, 13 |

**The results are the published ones, with one exception that depends on the server version.** `validate`
compares every result with the result of the published run and prints `equal to the published result`. In our
tests that held for all ten queries of the 68-million-row benchmark on every server we ran it on (versions
26.4.1, 26.6.1, 26.11.9 and 26.12.1). Five queries of the 1-billion-row benchmark (Q1, Q2, Q5, Q7 and Q8) put
their rows into time buckets with `toStartOfInterval`, and server versions differ there:

| Server version | What it does differently from the published run (26.8.1) | What `validate` prints |
|---|---|---|
| 26.4 to 26.6 | Q8 has buckets of 600 ms. These versions round a timestamp to the millisecond before they look for its bucket, so a record in the last half millisecond before a boundary is counted in the next bucket. 10 of the 106 rows of Q8 differ by one payment. | Q8: `NOT the published result`; the other nine: `equal to the published result` |
| 26.7 to 26.10 | Nothing | `equal to the published result` for all ten |
| 26.11 and later | The buckets are returned with nine decimal places: `00:13:30.000000000` where the published results have `00:13:30` (Q1, Q2, Q5, Q7) or `00:13:30.000` (Q8). The values are the same. | For these five: `equal to the published result (this server writes the timestamps with another number of decimal places)` |

Both tables agree with each other on every version, so the comparison of the two tables is not affected. How
each row of this table was established is in [`tests/README.md`](tests/README.md#time-buckets-by-server-version).

**The table sizes on the page.** For 68 million rows, 6.5 GiB for the unstructured table and 3.8 GiB for the
structured one, as published. For 1 billion rows, 53 and 21 GiB, where the published tables take 59 and 25 GiB.
The columns of the benchmark take the same space on every server. Two things explain the rest:

- **The text index took less space on server 26.11 and 26.12** than on 26.4 to 26.8 in our tests: the two tables
  of 68 million rows took 5.4 and 3.4 GiB there.
- **The published tables of the 1-billion-row run hold more in two columns that ClickHouse Cloud keeps for every
  row** (`_block_number` and `_block_offset`). How well these compress depends on the order in which a table was
  filled: in the published tables they take 5.7 and 4.3 GiB, in tables filled from the published files almost
  nothing. No query reads them. Our test tables took 53 and 21 GiB on a local server and on ClickHouse Cloud
  alike.

**The multipliers will not be equal, and need not be.** They depend on the hardware, the storage and the
version of your server. What carries over is the comparison of the two tables on the same server.

In our tests ([What was tested](#what-was-tested)), next to the published figures:

| Benchmark | Hot, published | Hot, our tests | Cold, published | Cold, our tests |
|---|---|---|---|---|
| 68 million rows | 7.43x | 6.30x to 8.86x, eight runs | 3.82x | 3.66x to 5.14x |
| 1 billion rows | 16.7x | 10.8x (local server), 17.2x (ClickHouse Cloud) | 5.03x | 4.65x, 6.11x |

- **Cold differs more than hot.** The script restarts nothing, and on a server with local disks the operating
  system still holds the table files in memory after the caches of ClickHouse were emptied. Cold times are
  therefore warmer than the published ones, and their ratios move.
- **Q10 can fall on either side of 1.** It looks up one trace and takes a few milliseconds once the server has
  run it (0.67x hot in the published 68-million-row run, 0.43x to 1.20x in our tests). On local disks its first
  run took about 90 to 200 ms on the structured table against 8 to 16 ms on the unstructured one. That is the low
  end of the cold range (0.09x in the lines above, 0.05x to 0.14x over our tests on local disks), not a broken
  run.
- **On server 26.8 or later a query can get fewer threads when little memory is free.** The page marks hot
  values of such runs. The findings of the 1-billion-row run explain the effect. In our test of the
  1-billion-row benchmark on ClickHouse Cloud (26.8.1), runs 2 to 5 of the unstructured form of Q1, Q5 and Q9
  got 4 or 5 threads and were slower than the first run, as in the published run.

**Worth reporting** (please open an issue with the output and the server version): a `DIFFERENT` in `validate`,
a `NOT the published result` other than the one in the table above, a failed `verify` on a fresh database, or a
hot geometric mean below 1.

## 6. Clean up

```bash
python3 reproduce/run.py --dataset small --host localhost drop        # add --secure, --database as in your run
```

`drop` removes the two tables the script created in the database of the run, and the database itself if nothing
else is in it. It lifts the server's limit on the size of a table that may be dropped (50 GB by default, which
the unstructured table of the 1-billion-row benchmark exceeds). Then remove the server if you created it for
this:

- the single binary: Ctrl-C in its terminal, then `rm -rf ~/clickhouse-bench`
- Docker: `docker rm -f -v clickhouse-bench`
- ClickHouse Cloud: delete the service, or keep it without the tables

The results of your runs are under `reproduce/results/`; delete the folder when you no longer need them.

## If a step fails

The script stops at the first problem and says what it found. A server error is printed as the server's own
answer, followed by the likely cause.

| Message | What it means | What to do |
|---|---|---|
| `cannot reach a ClickHouse server at ...` with `ConnectionRefusedError` | Nothing listens at that address and port | Wait until `curl http://localhost:8123/ping` answers `Ok.`, or correct `--port`. ClickHouse Cloud needs `--secure`. |
| `cannot reach ...` with `ConnectionResetError`, `RemoteDisconnected` or `WRONG_VERSION_NUMBER` | The other side closed the connection | ClickHouse Cloud: add the address of your machine to the IP access list of the service, and use `--secure`. Self-managed: the port speaks another protocol (HTTP is 8123, HTTPS 8443 with `--secure`). |
| `cannot reach ...` with `timed out` | No answer in time | A ClickHouse Cloud service that is stopped or idle needs a minute or more to start: check in the console that it is running, then run the command again. |
| `cannot reach ...` with `CERTIFICATE_VERIFY_FAILED` | The TLS certificate could not be verified | A self-signed certificate: `--insecure-skip-verify`. ClickHouse Cloud: this Python has no root certificates (python.org builds on macOS: run "Install Certificates.command"). |
| `... answered, and refused the user 'default' or the password` | Wrong or missing password, or a password where the server has none | The single binary has no password: `unset CLICKHOUSE_PASSWORD`. Docker and ClickHouse Cloud: `export CLICKHOUSE_PASSWORD='...'` with the password of the user. |
| `this server does not record queries in system.query_log ...` | The query log is off, or the user may not read it | Start the single binary with `reproduce/server/config.xml`, or enable `<query_log>` in the server configuration. Nothing was created yet; run the command again. |
| `step create stopped. The server answered: ...` | The server did not accept the table definitions | A server older than 26.4 does not know the `text` index as the tables define it. On a newer server the user lacks the right to create a database or a table. |
| `step load stopped. The server answered: ...` | An insert failed | The script adds the likely cause: the server cannot reach `storage.googleapis.com`, it ran out of memory (run again with `--insert-threads 1`) or its storage is full. Fix it and run the same command again. |
| `... holds N rows that are not in the files to load` | The database holds the other dataset, or the files of a `--files` check | Use another `--database`, or remove the tables with the step `drop`. |
| `... an insert of that file was interrupted` | A file is in the table in part | Remove the tables with the step `drop` and run `create load` (or `all`) again. |
| `load: ...: the server started no merge and says: ...` | The server refuses to merge the table into one part, usually for lack of free storage | Free storage on the server (see "What you need"); the script goes on waiting and merges as soon as the server allows it. |
| `... did not reach one part in ...s` | Merging took longer than `--merge-timeout` (six hours by default) | Run the same command again to go on waiting, or raise `--merge-timeout`. |
| `verification failed` | The tables do not hold the published records | Remove the tables with the step `drop` and run again. If it fails twice, please open an issue with the output. |
| `query pairs returned different results` | A query gives different answers from the two tables on this server | Not expected on any server. Please open an issue with the server version and the output. |
| `... is in N parts; the published tables are merged to one part` | `bench` was started before the merge had ended | Run the step `load` again: it loads nothing twice and waits for the merge. |
| `could not reach replica ...` | On a service with several replicas no connection ended on the replica the script wanted | Run `bench storage report` again. |
| `... holds no finished measurement` | `report` was run for a folder whose `bench` step did not end | Give the `--name` of a finished run, or run `bench storage report`. |

## Reference

### The steps

`all` runs these steps in order. To run them one at a time, keep the order; a step without `--name` goes on in
the newest results folder of the dataset.

| Step | What it does |
|---|---|
| `create` | Creates the database and the two empty tables from `runs/<dataset>/reproduce/create_tables.sql` |
| `load` | One `INSERT ... SELECT FROM url(...)` for every published file, then merges each table into one part. A load that was interrupted between two files continues with the next file. |
| `verify` | Row counts and content fingerprints of both tables must equal the published values in `runs/<dataset>/reproduce/manifest.json` |
| `validate` | Each of the ten query pairs must return the identical result from both tables. The result is compared with the published one (`runs/<dataset>/raw/validation/full.json`). |
| `bench` | For every query and table: empty the server's caches, run the query five times on one connection, keep the server-side statistics of every run |
| `storage` | Compressed and uncompressed size of every column and index |
| `report` | Writes `reproduce/results/<dataset>-<name>/index.html` from the results and prints the headline figures. It reads the files of the run only: `python3 reproduce/run.py --dataset small report` builds the page of the newest finished run again without a server. |
| `drop` | Not part of `all`. Removes the two tables, and the database if nothing else is in it. |

### The options

| Option | Default | Meaning |
|---|---|---|
| `--dataset` | `small` | `small` (68 million rows) or `large` (1 billion rows) |
| `--host` | required, except for `report` alone | Name or address of the server or service, without `https://` and without a port |
| `--port` | 8123, or 8443 with `--secure` | Port of the HTTP interface |
| `--secure` | off | HTTPS. Use it for ClickHouse Cloud. |
| `--insecure-skip-verify` | off | Do not verify the TLS certificate (a server with a self-signed certificate) |
| `--user` | `default` | The password is read from the environment variable `CLICKHOUSE_PASSWORD` and never written anywhere |
| `--database` | `bench_repro` for `small`, `bench_repro_large` for `large` | The only database the script creates tables in |
| `--runs` | 5 | Executions per query and table, at least 2: the first gives the cold figure, the fastest of the others the hot one |
| `--cold` | `drop-caches` | `drop-caches` empties the server's caches before each query and table; `none` leaves them |
| `--insert-threads` | 4 | `max_insert_threads` of the load, as in the published measurement |
| `--files` | all | Load only N consecutive files of each form: a check of the setup, not the benchmark |
| `--merge-timeout` | 21600 | Seconds to wait for a table to be merged into one part |
| `--manifest` | `runs/<dataset>/reproduce/manifest.json` | Load the files of another manifest of the dataset. `runs/small/raw/publish/parquet/manifest.json` lists the Parquet files of version 1 of the 68-million-row benchmark, which hold the same records. |
| `--name` | the UTC time for `all` and `create`, else the newest folder | Name of the results folder, `reproduce/results/<dataset>-<name>/` |

### A self-managed server and a ClickHouse Cloud service

The same command works on both. What the script does differently:

- **A single server** runs everything. Its tables are plain MergeTree tables on its own disks.
- **A ClickHouse Cloud service** is several replicas behind one address. The script finds them, and for every
  query it opens connections until it has one on the replica it wants and keeps that connection for all five runs,
  so that "this replica has already run this query" holds for runs 2 to 5. Both forms of a query run on the same
  replica, and the replica changes from query to query (the published runs alternated between two replicas; the
  script takes every replica in turn). Server-side statistics are read from the query log of every replica, and
  the caches are emptied on the replica that measures.
- **The table definitions are the same**, with every codec written out, so a self-managed server (default codec
  LZ4) builds the same tables as ClickHouse Cloud (default ZSTD(1)).

### What is the same as the published runs

- The data: `verify` fails unless both tables hold exactly the published records.
- The table definitions, the ten query pairs (`runs/<dataset>/queries/`) and the query settings
  (`scripts/bench_settings.py`).
- Five runs of every query and table on one connection, the order of the queries, and the order of the two
  tables within a query.
- The definitions: cold is the first run, hot the fastest of the later runs; times are the server's
  `query_duration_ms`; a multiplier is unstructured time ÷ structured time.

### What is different, and why it matters

This is the complete list; other documents of the repository refer to it.

- **Cold is not a restart.** The published cold figure is the first run after the service was stopped and started
  and every cache of the measuring replica was then emptied. The script restarts nothing. Before each query and
  table it sends the thirteen statements of the published runs: the file-system, mark, index mark, primary index,
  uncompressed, index uncompressed, text index, query condition, query result, page, mmap and compiled-expression
  caches are emptied and the primary keys unloaded. It calls the first run after that cold, and the line of every
  query and table says how many statements the server accepted. On a server with local disks the operating
  system's page cache still holds the table files, so cold times there are warmer than the published ones.
  `--cold none` skips the statements.
- **No run on a second replica.** A published group has a sixth run on another replica; the script runs five on
  one.
- **The read path is your server's.** The published 1-billion-row run read its cold runs from object storage,
  because run 1 was sent with the setting `force_read_through_distributed_cache = 0`, and it reports a separate
  figure for the first run through a regional cache. The script sends no such setting and reports cold and hot
  only.
- **No resource sweep.** The published runs measured the structured table again with the service resized to 24,
  16, 12 and 8 GiB per replica. The script measures the server at the size it has.
- **No control session and no ingestion measurement.** The 1-billion-row run measured three queries a second
  time with the server's thread limit switched off, and both runs measured what an insert costs for each table.
  The script does neither.
- **No design experiments and no building of the snapshot.** The published files are the snapshot both tables
  were built from. How the sort key, the codecs and the form of each unstructured query were chosen is recorded
  in the findings and the methodology of the 68-million-row benchmark and is not repeated.
- **Hardware, storage and version are yours.** Expect other absolute times. The comparison between the two tables
  on the same server is what carries over.

## What was tested

The script was run with the data of this repository on 2026-12-07 and 2026-12-08, on the servers below. "All
steps" is the command of section 3; "setup check" is the command of section 2. The self-managed tests ran on
one workstation, often several at a time, so the times and multipliers are results of tests, not of a
benchmark.

**68 million rows**

| Server | ClickHouse | What ran | Time | Checks | Hot (range) | Cold (range) | Log |
|---|---|---|---|---|---|---|---|
| Self-managed: the single binary on macOS 26.7 (Apple M5 Max, 18 cores, 64 GiB), local disk | 26.6.1.141 | all steps | 23 min (load and merge 21 min) | 68,049,604 rows per table; content as published; 10 of 10 query pairs identical; all 100 measured results as published | 7.05x (1.20x to 15.8x) | 4.01x (0.09x to 12.7x) | [`small-single-binary-macos.log`](tests/small-single-binary-macos.log) |
| The same server, the database already loaded | 26.6.1.141 | all steps a second time, with `--runs 2`; nothing was loaded again | 1 min 18 s | content as published; 10 of 10 query pairs identical; all 40 measured results as published | 6.57x (0.90x to 18.8x) | 3.66x (0.08x to 12.0x) | [`small-single-binary-macos-again.log`](tests/small-single-binary-macos-again.log) |
| Self-managed: the single binary started with `reproduce/server/config.xml`, as the instructions say, on the same machine | 26.6.1.141 | all steps (other loads shared the machine and its connection) | 38 min (load and merge 36 min) | 68,049,604 rows per table; content as published; 10 of 10 query pairs identical; all 100 measured results as published | 7.05x (1.17x to 18.6x) | 3.72x (0.05x to 14.2x) | [`small-single-binary-macos-repository-config.log`](tests/small-single-binary-macos-repository-config.log) |
| The same server, the database already loaded, with the script as it is published | 26.6.1.141 | all steps; nothing was loaded again | 1 min 28 s | content as published; 10 of 10 query pairs identical; all 100 measured results as published | 6.30x (1.20x to 19.4x) | 4.00x (0.14x to 12.4x) | [`small-single-binary-macos-final.log`](tests/small-single-binary-macos-final.log) |
| Self-managed: the newest single binary with `reproduce/server/config.xml` in a fresh Ubuntu 24.04 container (Linux aarch64, 18 cores, 31 GiB), following the instructions from a clean copy of the published files, Python 3.12.3 | 26.12.1.1998 | setup check, then `drop` | 4 min (load and merge 3 min) | 7,992,081 rows per table; both tables hold the same records; 10 of 10 query pairs identical | not measured | not measured | [`small-single-binary-linux-check.log`](tests/small-single-binary-linux-check.log) |
| The same container | 26.12.1.1998 | all steps, then `drop` (the load of the 1-billion-row test shared the machine and its connection) | 17 min (load and merge 16 min) | 68,049,604 rows per table; content as published; 10 of 10 query pairs identical; all 100 measured results as published | 8.17x (0.43x to 30.6x) | 5.13x (0.11x to 20.1x) | [`small-single-binary-linux.log`](tests/small-single-binary-linux.log) |
| A second fresh container of the same kind (newest single binary, clean copy of the published files), with the script as it was on 2026-12-08 at 01:49 | 26.12.1.2006 | setup check, then `drop` | 2 min 21 s (load and merge 2 min 17 s) | 7,992,081 rows per table; both tables hold the same records; 10 of 10 query pairs identical | not measured | not measured | [`small-single-binary-linux-second-check.log`](tests/small-single-binary-linux-second-check.log) |
| The same container | 26.12.1.2006 | all steps, then `drop` | 14 min (load and merge 13 min) | 68,049,604 rows per table; content as published; 10 of 10 query pairs identical; all 100 measured results as published | 8.43x (0.50x to 30.0x) | 5.14x (0.09x to 18.1x) | [`small-single-binary-linux-second.log`](tests/small-single-binary-linux-second.log) |
| A third fresh container of the same kind, from a clean copy of the files as they are published, with the script as it is published | 26.12.1.2006 | setup check, then `drop` | 1 min 59 s (load and merge 1 min 55 s) | 7,992,081 rows per table; both tables hold the same records; 10 of 10 query pairs identical | not measured | not measured | [`small-single-binary-linux-third-check.log`](tests/small-single-binary-linux-third-check.log) |
| Self-managed: the Docker image `clickhouse/clickhouse-server:26.11.9.22` on Docker Desktop (Linux aarch64, 18 cores, 31 GiB) | 26.11.9.22 | setup check | 6 min (load and merge 6 min) | 7,992,081 rows per table; both tables hold the same records; 10 of 10 query pairs identical | not measured | not measured | [`small-docker-check.log`](tests/small-docker-check.log) |
| The same container | 26.11.9.22 | all steps (other loads shared the machine and its connection) | 30 min (load and merge 28 min) | 68,049,604 rows per table; content as published; 10 of 10 query pairs identical; all 100 measured results as published | 8.86x (0.75x to 28.9x) | 4.94x (0.10x to 16.5x) | [`small-docker.log`](tests/small-docker.log) |
| Self-managed: the single binary on macOS, the script run by Python 3.9.6 | 26.6.1.141 | setup check | 7 min (load and merge 7 min) | 7,992,081 rows per table; both tables hold the same records; 10 of 10 query pairs identical | not measured | not measured | [`small-python-3.9-check.log`](tests/small-python-3.9-check.log) |
| Self-managed: the single binary on macOS, loading the Parquet files of version 1 (`--manifest`) | 26.6.1.141 | setup check, then `drop` | 3 min (load and merge 3 min) | 7,992,081 rows per table; both tables hold the same records; 10 of 10 query pairs identical | not measured | not measured | [`small-parquet-check.log`](tests/small-parquet-check.log) |
| ClickHouse Cloud: three replicas of 32 GiB and 8 vCPU, AWS us-east-1 | 26.4.1 on two replicas, 26.6.1 on one | all steps | 22 min (load and merge 16 min) | 68,049,604 rows per table; content as published; 10 of 10 query pairs identical; all 100 measured results as published | 7.72x (0.77x to 25.8x) | 3.98x (1.11x to 19.6x) | [`small-cloud.log`](tests/small-cloud.log) |
| ClickHouse Cloud: three replicas of 32 GiB and 8 vCPU, AWS us-east-2, with the script as it is published | 26.8.1.969 on three replicas | setup check, then `drop` | 3 min (load and merge 2 min 42 s) | 7,992,081 rows per table; both tables hold the same records; 10 of 10 query pairs identical | not measured | not measured | [`small-cloud-check.log`](tests/small-cloud-check.log) |

**1 billion rows**

| Server | ClickHouse | What ran | Time | Checks | Hot (range) | Cold (range) | Log |
|---|---|---|---|---|---|---|---|
| Self-managed: the single binary on macOS 26.7 (Apple M5 Max, 18 cores, 64 GiB), local disk | 26.6.1.141 | setup check | 7 min (load and merge 7 min) | 70,200,596 rows per table; both tables hold the same records; 10 of 10 query pairs identical | not measured | not measured | [`large-single-binary-macos-check.log`](tests/large-single-binary-macos-check.log) |
| The same server | 26.6.1.141 | all steps (other tests shared the machine and its connection during the load) | 2 h 06 min (load and merge 1 h 50 min) | 999,979,001 rows per table; content as published; 10 of 10 query pairs identical; 90 of 100 measured results as published (the ten runs of Q8 differ: this server version puts a record of the last half millisecond before a boundary into the next 600 ms bucket, see [section 5](#5-does-your-result-agree-with-the-published-one)) | 10.8x (3.67x to 33.5x) | 4.65x (0.31x to 25.0x) | [`large-single-binary-macos.log`](tests/large-single-binary-macos.log) |
| ClickHouse Cloud: three replicas of 32 GiB and 8 vCPU, AWS us-east-2 | 26.8.1.969 on three replicas | all steps, in two parts (the log says why), then `validate` again and `drop` | 2 h 32 min of work (load and merge 1 h 41 min); 26 min more passed between the two parts | 999,979,001 rows per table; content as published; 10 of 10 query pairs identical; all 100 measured results as published | 17.2x (2.10x to 94.2x) | 6.11x (0.13x to 56.5x) | [`large-cloud.log`](tests/large-cloud.log) |

The logs of these runs are under [`tests/`](tests/). [`tests/README.md`](tests/README.md) says which run used
which state of the script, and how the differences between server versions were established.

## The data

Public, readable without credentials, in ClickHouse's Native format compressed with zstd. Native is the format in
which a client such as a log collector sends blocks of rows to ClickHouse. The rows of every file are in time
order, the order in which the records arrived. Each dataset comes in two forms: the typed columns
(`structured/`) and the timestamp with the log line (`unstructured/`).

| Dataset | Files | Folder |
|---|---|---|
| 68 million rows | 34 files, 5.1 GiB: `NN` from `00` to `16`, one per three hours of `Timestamp` | `https://storage.googleapis.com/clickhouse-structured-logs-benchmark/native/` |
| 1 billion rows | 60 files, 35.4 GiB: `NN` from `00` to `29`, one per minute of `Timestamp` | `https://storage.googleapis.com/clickhouse-structured-logs-benchmark/1b/native/` |

In each folder the files are `structured/logs_structured_NN.native.zst` and
`unstructured/logs_unstructured_NN.native.zst`. `runs/<dataset>/reproduce/manifest.json` lists every file with its
row count, size and checksum, and the fingerprints `verify` compares against.

- **Structured:** 14 columns. A Native file carries its column types; where they differ from the table's, the
  insert converts them.
- **Unstructured:** `Timestamp` and `Line`. A line holds the same values as the other columns of the structured
  file, as values only, in a fixed order, separated by spaces, with the message last. The exact rules are in
  `scripts/line_format.py`, and the report page shows examples.

To look at the data without loading it (files of the 68-million-row dataset):

```sql
SELECT * FROM url('https://storage.googleapis.com/clickhouse-structured-logs-benchmark/native/structured/logs_structured_08.native.zst', 'Native') LIMIT 5;
SELECT * FROM url('https://storage.googleapis.com/clickhouse-structured-logs-benchmark/native/unstructured/logs_unstructured_08.native.zst', 'Native') LIMIT 5;
```

The data is synthetic. The 68-million-row dataset holds logs of the OpenTelemetry demo application under
generated load. The 1-billion-row dataset comes from a second deployment under synthetic load; by its content it
is the same application, which is an inference from the data. In the 1-billion-row dataset the card numbers and
verification codes that the demo's payment requests carry, which are made up by its load generator, were
replaced digit for digit before anything was measured or published.

## Running the published measurement itself

The published numbers come from `scripts/bench.py`, which also stops, starts and resizes a ClickHouse Cloud
service through the Cloud API before every query, from `scripts/sweep.sh` (the resource sweep, which runs
`scripts/bench.py` at each size) and from `scripts/ingest_test.py` (the ingestion measurement). They need a
ClickHouse Cloud organisation and an API key in a private `.env` file ([`.env.example`](../.env.example) lists
the variables). The methodology file of each dataset (`runs/<dataset>/methodology.md`) records every step and
decision, and the statements that built the tables of the published runs are under `runs/<dataset>/sql/`.
