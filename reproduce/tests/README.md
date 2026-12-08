# Logs of the test runs

Before this repository was published, `reproduce/run.py` was run from start to end with the published data on
the servers listed under ["What was tested"](../README.md#what-was-tested). This folder holds what the script
printed in each of those runs.

- The logs name no server: the script prints the version of a server, not its name. The path of the local copy
  of the repository is cut off. Nothing else was changed.
- Times are UTC. The runs began on 2026-12-07 and ended on 2026-12-08.
- A line that begins with `==` was not printed by the script. The Linux logs have such lines from the wrapper
  that ran the recipe in a container, and other logs have one where a part of a run or a further step begins.
- The result folders of these runs are not in the repository: their records name the servers. A run of your own
  writes the same files under `reproduce/results/`.
- The times and multipliers in these logs are results of tests, not of a benchmark: the self-managed tests ran
  on one workstation, often several at a time.

## The script changed while it was tested

The tests found things, and the script was improved between them. The logs therefore differ in details from
what the script prints today:

- The earliest runs end with lines of the report builder (`baseline cold ...`, `sweep repro ...`). The script
  now prints its own `result:` lines there.
- Since 2026-12-08 the first line of a run names the database, `validate` says whether a result is equal to the
  published one, and a line announces the long content check (`verify: reading every row ...`). For the runs
  before that, the comparison with the published results was made afterwards from the stored results. Every
  measured result of every full run of the 68-million-row benchmark has the hash of the published result. In
  the 1-billion-row run on server 26.6.1 that holds for 90 of 100: the ten runs of Q8 differ, for the reason
  given under [Time buckets by server version](#time-buckets-by-server-version).
- The note on a query that returns no rows on a partial load (`--files`) was added after the setup check of the
  1-billion-row dataset.
- `large-cloud.log` has parts. In the first, the content check of the unstructured table ran for 19 minutes
  on the service. The script's connection was silent for that time and was dropped on the way, without an error
  on either side: the service finished the check, and the script went on waiting. It was stopped by hand. The
  script now keeps such a connection alive (the server sends progress headers every ten seconds, and the
  connection uses TCP keepalive), and the next part is the rest of the run with that script, in the same
  results folder.

## Which runs used the script as it is published

The last two changes to the script were made on 2026-12-08 between 02:07 and 02:14: the comparison of the values
of a result when a server writes the same timestamps with other decimal places, and the wording of one line of
`verify`. The runs after that used the script as it is published:

- `small-single-binary-macos-final.log`: all steps on a self-managed server whose tables were loaded.
- `large-cloud.log` from the line `== the step validate once more`: `validate` on the 1-billion-row tables on
  ClickHouse Cloud, then `drop`.
- `small-cloud-check.log`: the setup check on ClickHouse Cloud, then `drop`.
- `small-single-binary-linux-third-check.log`: the recipe of the instructions and the setup check in a fresh
  Ubuntu container, from a clean copy of the files as they are published.

The two logs `small-single-binary-linux-second*.log` are from the script of 01:49, which lacks only those two
changes. It has the option `--manifest`, the progress headers and the keepalive, which the runs before 01:49
do not have.

## Time buckets by server version

Five queries of the 1-billion-row benchmark put their rows into time buckets with `toStartOfInterval` on the
column `Timestamp`, a `DateTime64(9)`: Q1, Q2, Q5 and Q7 with an interval in seconds, Q8 with 600 milliseconds.
ClickHouse versions differ in what that function returns. The queries of the 68-million-row benchmark use
`toStartOfMinute` and its relatives, and every result of that benchmark was the published one on every version
we ran it on.

| Version | Bucket of `00:13:30.599811267`, interval 600 ms | Its type | Bucket, interval 9 s | Its type |
|---|---|---|---|---|
| 26.4.5, 26.5.7, 26.6.1, 26.6.8 | `00:13:30.600` | `DateTime64(3)` | `00:13:30` | `DateTime` |
| 26.7.38, 26.8.1, 26.8.58, 26.9.49, 26.10.24 | `00:13:30.000` | `DateTime64(3)` | `00:13:30` | `DateTime` |
| 26.11.9, 26.11.13, 26.12.1 | `00:13:30.000000000` | `DateTime64(9)` | `00:13:30.000000000` | `DateTime64(9)` |

The first group rounds the timestamp to the millisecond before it looks for the bucket, so a record in the last
half millisecond before a boundary is counted in the next bucket. The published run used 26.8.1.

How this was established:

- **The whole benchmark** ran on 26.6.1 (self-managed) and on 26.8.1 (ClickHouse Cloud). On 26.8.1 all ten
  results are the published ones. On 26.6.1 nine are. Q8 returns 106 rows there as well, of which 10 differ from
  the published result by one payment: 6 of the 7,185 records that Q8 counts lie in the last half millisecond
  before a boundary and are counted in the next bucket. Both tables return the same.
- **The expression** was evaluated on the release images 26.4 to 26.11 and on the 26.12.1 binary. That is the
  table above.
- **On 26.11.9,** Q8 was run in both forms on the 36 seconds of records it reads: the result has the values of
  the published result, with nine decimal places in the bucket. The first two files of the dataset (70,200,596
  rows per table) were then loaded into a 26.6.1 and a 26.11.9 server and all ten pairs compared. Q3, Q4, Q6 and
  Q9 return the same text on both. Q1, Q2, Q5 and Q7 return the same values with other decimal places. Q8
  differs as described. Q10 selects no record of these two files. On empty tables of 26.11.9, the result
  columns of all twenty queries have the types of the published results, except the bucket of these five.

The published queries were not changed for this: they are the queries that were measured. `validate` compares
the values when the text of a result differs, and says which of the two it found.
