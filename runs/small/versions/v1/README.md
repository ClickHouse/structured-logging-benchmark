# Version 1 (frozen 2026-12-04)

The benchmark as first completed and published on 2026-12-04: 68,049,604 records, ten query pairs, baseline,
resource sweep, table sizes and the ingestion measurement. Nothing in this folder is changed any more, with two
exceptions. On 2026-12-07 and 2026-12-08, before the repository was published, identifiers were masked and one
sentence was reworded. On 2026-12-08, after it was published, the passages on decision D17 were shortened and
the design-experiment timings that had been discarded on 2026-12-03 were removed. No figure changed, and no
result file that the report was built from; the places are listed at the end of this file.

| Path | Content |
|---|---|
| `index.html` | The report as published (self-contained) |
| `methodology.md`, `REVIEW.md` | The complete record and the review document as they stood |
| `raw/` | Every raw result that report was built from (without the control-plane logs, which are not in the repository) |
| `queries/`, `sql/` | The ten query pairs and the table definitions |
| `reproduce/` | The reproduction script and manifest of this version, kept as a record. The script does not run from this folder, because the scripts it imports are not copied here; see below for loading the Parquet files |

What distinguishes this version from the current one at the top of the repository:

- **Ingestion** was measured by inserting from tables inside the benchmark service. The current version inserts
  from Native files compressed with zstd, which is closer to what a collector sends.
- **The published dataset** was Parquet. The current version publishes it as Native compressed with zstd. The
  Parquet files of this version stay in the bucket. To load them, run the current script from the top of the
  repository with the manifest of the Parquet files (add `--secure` for a ClickHouse Cloud service):
  `python3 reproduce/run.py --manifest runs/small/raw/publish/parquet/manifest.json --host <your-server> all`.
- **Queries, baseline, resource sweep and table sizes** are the same measurements in both versions; they were not
  run again.

The scripts are not copied here. The report in this folder is already built; the scripts at the top of the
repository have since changed where the points above say so.

## What was changed before the repository was published

No figure and no result file changed.

- `raw/source_inspection/07_resource_attribute_keys.txt` (2026-12-08): six example values of attributes of the
  source that the benchmark tables do not carry are masked. They are the account in the name of a container
  image, the UUIDs of the cluster, of a pod and of a replica set, a container id and the time of a restart.
- `raw/source_inspection/08_log_attribute_keys_by_service.txt`: the example card number and verification code
  of the payment service (2026-12-07); the UUID of the pod in six log file paths, two examples of the last four
  digits of a card and one of its first six digits (2026-12-08). The card numbers of this dataset are made up by
  the load generator of the demo shop.
- `methodology.md`, `index.html` and `raw/repro_test/index.html` (2026-12-08): the first characters of the id of
  a deleted service are replaced by `<service-id>`, and the reason of decision D5, which was a quotation, is
  replaced by a paraphrase of the same decision.

The same changes were made in the current files of the benchmark (`runs/small/methodology.md`,
`runs/small/raw/`).

## What was changed after the repository was published

No figure changed, and no result file that the report was built from.

- `methodology.md`, `REVIEW.md`, `index.html` and `raw/repro_test/index.html` (2026-12-08): the section on
  decision D17 (one replica executes a query) and the sentences that referred to it are shortened to the
  decision, the settings sent and the checks. The decision, the settings and the checks are unchanged.
- `raw/experiments/` (2026-12-08): the folder with the design-experiment timings that were discarded and
  measured again on 2026-12-03 is removed (seven files). The report was not built from them.
- `reproduce/run.py` (2026-12-08): the wording of the message with which the script rejects a run that the
  replica asked did not execute alone.

The same changes were made in the current files of the benchmark (`runs/small/methodology.md`, `REVIEW.md`,
`runs/small/raw/`, `reproduce/run.py`).
