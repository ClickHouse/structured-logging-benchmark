#!/usr/bin/env python3
"""Large run: replace internal identifiers in the kept result files, as the small run did for its records.

scripts/snapshot_config.py stores the control plane's description of the service, which includes the id of the
service. Identifiers of that kind say nothing about the measurement and belong in runs/large/.env only. This
replaces them in every text file under runs/large/raw/ except raw/api/ (the control-plane log, ignored by git):

    id of the service            <service-id>         id of the organisation     <organisation-id>
    host name of the service     <service-host>       address of the client VM   <client-vm>
    instance id of the client VM <instance-id>        address of the workstation <client-ip>

The ingestion measurement runs on a second service (runs/large/ingest/.env); its id and host name are replaced by
<ingest-service-id> and <ingest-service-host>.

It prints file names and counts, never a value. Run it after every step that writes configuration snapshots, on
the machine that wrote them (the client VM before a pull, or the workstation).

Usage: BENCH_DATASET=large python3 runs/large/mask_identifiers.py [--check]     (--check changes nothing)
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
from chcloud import load_env  # noqa: E402
from dataset import ROOT  # noqa: E402

PLACEHOLDERS = {"BENCH_SERVICE_ID": "<service-id>", "CHC_ORG_ID": "<organisation-id>", "BENCH_HOST": "<service-host>",
                "ORCH_HOST": "<client-vm>", "ORCH_INSTANCE_ID": "<instance-id>", "CLIENT_IP": "<client-ip>"}
INGEST_PLACEHOLDERS = {"BENCH_SERVICE_ID": "<ingest-service-id>", "BENCH_HOST": "<ingest-service-host>"}


def main():
    check = "--check" in sys.argv[1:]
    env = load_env(os.path.join(ROOT, ".env"))       # the dataset's own service, whatever BENCH_ENV_FILE names
    values = {env[k]: p for k, p in PLACEHOLDERS.items() if len(env.get(k, "")) >= 6}
    second = os.path.join(ROOT, "ingest", ".env")
    if os.path.exists(second):
        env2 = load_env(second)
        values.update({env2[k]: p for k, p in INGEST_PLACEHOLDERS.items() if len(env2.get(k, "")) >= 6 and env2[k] not in values})
    raw, found = os.path.join(ROOT, "raw"), 0
    for folder, dirs, files in os.walk(raw):
        dirs[:] = [d for d in dirs if not (folder == raw and d == "api")]
        for name in files:
            path = os.path.join(folder, name)
            try:
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
            except (UnicodeDecodeError, OSError):
                continue
            counts = {p: text.count(v) for v, p in values.items() if v in text}
            if not counts:
                continue
            found += sum(counts.values())
            print(os.path.relpath(path, ROOT), counts)
            if not check:
                for v, p in values.items():
                    text = text.replace(v, p)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(text)
    print(f"{found} occurrence(s) {'found' if check else 'replaced'} under {os.path.relpath(raw, os.path.join(ROOT, '..', '..'))}"
          f" (identifiers looked for: {len(values)})")
    return 1 if (check and found) else 0


if __name__ == "__main__":
    sys.exit(main())
