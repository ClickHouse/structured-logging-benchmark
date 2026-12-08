#!/usr/bin/env python3
"""Write runs/large/reproduce/manifest.json, the file list reproduce/run.py loads for this dataset.

It is derived, not measured: the files, their rows, time spans, sizes and checksums and the content fingerprints
are those of ingest/manifest.json (the files of the ingestion measurement, written and verified on 2026-12-04), and
the address is the public folder the same files were copied to on 2026-12-07 (dataset.json, block "published";
raw/publish/public_copy.json records that every copy equals its original in size and checksum).

    python3 runs/large/make_reproduce_manifest.py
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
src = json.load(open(os.path.join(HERE, "ingest", "manifest.json")))
pub = json.load(open(os.path.join(HERE, "dataset.json")))["published"]
copy = json.load(open(os.path.join(HERE, "raw", "publish", "public_copy.json")))
assert copy["files"] and all(f.get("all_equal") for f in copy["files"]) and len(copy["files"]) == pub["files"]
files = {rep: [{k: f[k] for k in ("path", "rows", "from", "to", "bytes", "crc32c_base64")} for f in src["files"][rep]]
         for rep in ("structured", "unstructured")}
assert sum(len(v) for v in files.values()) == pub["files"]
assert sum(f["bytes"] for v in files.values() for f in v) == pub["bytes"]
assert all(sum(f["rows"] for f in v) == src["rows"] == pub["rows_per_form"] for v in files.values())
out = {
    "description": f"Dataset of the 1-billion-row structured vs unstructured log benchmark: the same {src['rows']:,} log records as typed "
                   "columns (native/structured/) and as one log line per record plus its timestamp (native/unstructured/), written by "
                   "ClickHouse in the Native format, compressed with zstd, rows in time order, one file per minute of Timestamp (UTC). "
                   "Public, no credentials needed.",
    "format": src["format"],
    "compression": src["compression"],
    "base_url": pub["base_url"].rstrip("/"),
    "rows": src["rows"],
    "time_range_utc": src["time_range_utc"],
    "fingerprints": src["fingerprints"],
    "line_fingerprint_sum": src["line_fingerprint_sum"],
    "files": files,
    "total_bytes": {rep: sum(f["bytes"] for f in v) for rep, v in files.items()},
    "derived_from": "ingest/manifest.json (files written and verified 2026-12-04) and dataset.json, block published (public copies of 2026-12-07)",
    "public_since": pub["since"],
}
path = os.path.join(HERE, "reproduce", "manifest.json")
with open(path, "w") as fh:
    json.dump(out, fh, indent=1)
    fh.write("\n")
print(f"{os.path.relpath(path)}: {sum(len(v) for v in files.values())} files, {sum(out['total_bytes'].values()):,} bytes, {out['rows']:,} rows per form")
