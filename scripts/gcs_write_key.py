#!/usr/bin/env python3
"""Temporary write access to the publication bucket, for the export scripts.

The published files are written by ClickHouse with the `gcs` table function, which needs an HMAC key of an
account that may write to the bucket. This script creates that access for the duration of an export and removes
it again, with the gcloud CLI as it is authenticated on this machine:

    gcs_write_key.py create    a service account with roles/storage.objectAdmin on this one bucket, and one HMAC
                               key for it. The key is stored in the private .env (GCS_HMAC_KEY, GCS_HMAC_SECRET,
                               with GCS_SA_EMAIL) and is never printed.
    gcs_write_key.py delete    deactivate and delete the key, remove the bucket binding, delete the service
                               account, remove the three entries from .env.
    gcs_write_key.py status    what exists (names only, never a key).

The bucket name comes from GCS_BUCKET in .env. Reading the published files needs no key.

A dataset whose files are not public (dataset.json: ingest.access = "private") keeps them in a private bucket.
There the key is needed for reading too, so it lives as long as the measurement that reads the files, and the
services never see it in a statement: it is put into a named collection on the service once.

    gcs_write_key.py restrict                       replace the account's write role by roles/storage.objectViewer
                                                    (after the export: the key can then only read)
    gcs_write_key.py collection main|ingest         create the named collection on the dataset's service (.env) or on
                                                    its ingestion service (ingest/.env): bucket URL and key
    gcs_write_key.py collection main|ingest --drop  drop it again
    gcs_write_key.py scan [main|ingest|files]       look for the key where it must not be: in the statements both
                                                    services have logged and in every file of this copy of the
                                                    repository except the private env files. The texts are fetched
                                                    and compared on this machine; the key is not sent anywhere.
                                                    Prints counts and file names, never a value. With a name, only
                                                    that service's log is read besides the files (the service of a
                                                    running benchmark is left alone); `files` reads no service
    gcs_write_key.py privacy                        show that the bucket cannot be read without credentials: its
                                                    access settings and policy, and what five requests without
                                                    credentials for one of its objects are answered
                                                    (raw/publish/privacy_checks.jsonl)
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chcloud import ENV_PATH, load_env, set_env  # noqa: E402
from dataset import REPO, ROOT, setting  # noqa: E402

ACCOUNT = setting("ingest.gcs_account", "structured-logs-bench-export")
ROLE = "roles/storage.objectAdmin"
READ_ROLE = "roles/storage.objectViewer"
COLLECTION = setting("ingest.named_collection", "bench_gcs")
KEYS = ("GCS_HMAC_KEY", "GCS_HMAC_SECRET", "GCS_SA_EMAIL")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def gcloud(*args, check=True):
    """Run gcloud and return its stdout. stdout is never echoed: for `hmac create` it holds the secret."""
    res = subprocess.run(["gcloud", *args], capture_output=True, text=True)
    if check and res.returncode != 0:
        raise SystemExit(f"gcloud {' '.join(args[:3])} failed: {res.stderr.strip()[:400]}")
    return res


def del_env(keys, path=ENV_PATH):
    if not os.path.exists(path):
        return
    with open(path) as fh:
        lines = [l.rstrip("\n") for l in fh]
    lines = [l for l in lines if not any(l.startswith(k + "=") for k in keys)]
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write("\n".join(lines) + "\n")


def account_email():
    project = gcloud("config", "get-value", "project").stdout.strip()
    return f"{ACCOUNT}@{project}.iam.gserviceaccount.com", project


def cmd_create(env):
    bucket = env["GCS_BUCKET"]
    email, project = account_email()
    if env.get("GCS_HMAC_KEY"):
        raise SystemExit("a key is already in .env; run delete first")
    if gcloud("iam", "service-accounts", "describe", email, check=False).returncode != 0:
        gcloud("iam", "service-accounts", "create", ACCOUNT, "--project", project,
               "--display-name", "Structured logs benchmark: temporary export account")
    print(f"{now()} service account present", flush=True)
    for attempt in range(12):          # a new account takes a moment to be usable in a policy
        res = gcloud("storage", "buckets", "add-iam-policy-binding", f"gs://{bucket}",
                     f"--member=serviceAccount:{email}", f"--role={ROLE}", check=False)
        if res.returncode == 0:
            break
        time.sleep(10)
    else:
        raise SystemExit(f"could not bind the account to the bucket: {res.stderr.strip()[:300]}")
    print(f"{now()} {ROLE} granted on the bucket only", flush=True)
    for attempt in range(12):
        res = gcloud("storage", "hmac", "create", email, "--project", project, "--format=json", check=False)
        if res.returncode == 0:
            break
        time.sleep(10)
    else:
        raise SystemExit(f"could not create an HMAC key: {res.stderr.strip()[:300]}")
    out = json.loads(res.stdout)
    out = out[0] if isinstance(out, list) else out
    meta = out.get("metadata", out)
    access_id, secret = meta.get("accessId") or out.get("accessId"), out.get("secret")
    if not access_id or not secret:
        raise SystemExit("unexpected answer from `gcloud storage hmac create` (not shown: it may hold the secret)")
    set_env("GCS_HMAC_KEY", access_id)
    set_env("GCS_HMAC_SECRET", secret)
    set_env("GCS_SA_EMAIL", email)
    print(f"{now()} HMAC key created and stored in .env (not shown)", flush=True)


def cmd_delete(env):
    bucket = env["GCS_BUCKET"]
    email, project = account_email()
    access_id = env.get("GCS_HMAC_KEY")
    if access_id:
        gcloud("storage", "hmac", "update", access_id, "--deactivate", "--project", project, check=False)
        res = gcloud("storage", "hmac", "delete", access_id, "--project", project, check=False)
        print(f"{now()} HMAC key {'deleted' if res.returncode == 0 else 'NOT deleted: ' + res.stderr.strip()[:200]}", flush=True)
    res = gcloud("storage", "buckets", "remove-iam-policy-binding", f"gs://{bucket}",
                 f"--member=serviceAccount:{email}", f"--role={ROLE}", check=False)
    # the read-only binding of `restrict`, where it was used
    res2 = gcloud("storage", "buckets", "remove-iam-policy-binding", f"gs://{bucket}",
                  f"--member=serviceAccount:{email}", f"--role={READ_ROLE}", check=False)
    print(f"{now()} bucket binding {'removed' if 0 in (res.returncode, res2.returncode) else 'not present'}", flush=True)
    res = gcloud("iam", "service-accounts", "delete", email, "--project", project, "--quiet", check=False)
    print(f"{now()} service account {'deleted' if res.returncode == 0 else 'not present'}", flush=True)
    del_env(KEYS)
    print(f"{now()} key removed from .env", flush=True)


def cmd_status(env):
    bucket = env["GCS_BUCKET"]
    email, project = account_email()
    exists = gcloud("iam", "service-accounts", "describe", email, check=False).returncode == 0
    policy = json.loads(gcloud("storage", "buckets", "get-iam-policy", f"gs://{bucket}", "--format=json").stdout)
    bound = any(f"serviceAccount:{email}" in b.get("members", []) for b in policy.get("bindings", []))
    roles = sorted(b["role"] for b in policy.get("bindings", []) if f"serviceAccount:{email}" in b.get("members", []))
    keys = 0
    if exists:
        res = gcloud("storage", "hmac", "list", "--service-account", email, "--project", project, "--format=json", check=False)
        if res.returncode == 0 and res.stdout.strip():
            keys = len(json.loads(res.stdout))
    out = {"checked_at": now(), "service_account_exists": exists, "bound_to_bucket": bound, "hmac_keys_of_account": keys,
           "env_entries_present": [k for k in KEYS if env.get(k)]}
    if setting("ingest.access") == "private":
        out["roles_on_bucket"] = roles
        public = [b["role"] for b in policy.get("bindings", []) if {"allUsers", "allAuthenticatedUsers"} & set(b.get("members", []))]
        out["bucket_readable_by_everyone"] = bool(public)
    print(json.dumps(out))


def cmd_restrict(env):
    """After the export the key only has to read: swap the write role for the read role on the bucket."""
    bucket = env["GCS_BUCKET"]
    email, _ = account_email()
    res = gcloud("storage", "buckets", "add-iam-policy-binding", f"gs://{bucket}",
                 f"--member=serviceAccount:{email}", f"--role={READ_ROLE}", check=False)
    if res.returncode != 0:
        raise SystemExit(f"could not grant {READ_ROLE}: {res.stderr.strip()[:300]}")
    res = gcloud("storage", "buckets", "remove-iam-policy-binding", f"gs://{bucket}",
                 f"--member=serviceAccount:{email}", f"--role={ROLE}", check=False)
    print(f"{now()} {READ_ROLE} granted, {ROLE} {'removed' if res.returncode == 0 else 'was not present'}", flush=True)


def cmd_collection(env, which, drop):
    """The bucket URL and the key as a named collection on a service, so that no statement of an export or of
    the ingestion measurement carries the key. `main` is the service of the dataset's .env, `ingest` the one of
    ingest/.env. The key is always read from the dataset's own .env. Nothing the server answers is printed
    unless the key has been removed from it."""
    from chsql import Client, QueryError
    key_env = load_env(os.path.join(ROOT, ".env"))
    svc_env = key_env if which == "main" else load_env(os.path.join(ROOT, "ingest", ".env"))
    client = Client("BENCH", env=svc_env)

    def scrub(text):
        for k in ("GCS_HMAC_SECRET", "GCS_HMAC_KEY"):
            if key_env.get(k):
                text = text.replace(key_env[k], "***")
        return text
    try:
        client.query(f"DROP NAMED COLLECTION IF EXISTS {COLLECTION}")
        if not drop:
            if not key_env.get("GCS_HMAC_KEY") or not key_env.get("GCS_HMAC_SECRET"):
                raise SystemExit("no key in .env; run gcs_write_key.py create first")
            qid = f"named-collection-{which}-{int(time.time())}"
            client.query(f"CREATE NAMED COLLECTION {COLLECTION} AS url = 'https://storage.googleapis.com/{key_env['GCS_BUCKET']}/', "
                         f"access_key_id = '{key_env['GCS_HMAC_KEY']}', secret_access_key = '{key_env['GCS_HMAC_SECRET']}'", query_id=qid)
            # what the server kept of that statement: the key must not be readable in its logs
            client.query("SYSTEM FLUSH LOGS ON CLUSTER default")
            logged = client.query("SELECT query FROM clusterAllReplicas('default', system.query_log) "
                                  f"WHERE query_id = '{qid}' AND event_date >= today() - 1 FORMAT TSVRaw")["text"]
            leaked = [k for k in ("GCS_HMAC_SECRET", "GCS_HMAC_KEY") if key_env[k] in logged]
            print(f"{now()} query log of the CREATE statement: {len(logged.splitlines())} row(s), "
                  f"{'KEY VISIBLE: ' + ', '.join(leaked) if leaked else 'neither the key id nor the secret is in it'}", flush=True)
        seen = client.query("SELECT hostName() AS h, count() AS n FROM clusterAllReplicas('default', system.named_collections) "
                            f"WHERE name = '{COLLECTION}' GROUP BY h ORDER BY h FORMAT TSV")["text"].split()
        print(f"{now()} named collection {COLLECTION} on the {which} service: "
              f"{'dropped' if drop else 'created'}; replicas that list it: {len(seen) // 2}", flush=True)
    except QueryError as exc:
        raise SystemExit("named collection: " + scrub(str(exc))[:500]) from None


def cmd_privacy(env):
    """A dataset that is not published: the bucket must refuse every request that carries no credentials. Reads
    the bucket's access settings and policy with gcloud, then asks for one of its objects, and for a listing,
    without credentials, in each of the ways the storage service can be addressed."""
    import urllib.error
    import urllib.parse
    import urllib.request
    if setting("ingest.access") != "private":
        raise SystemExit("the files of this dataset are public by design")
    bucket = env["GCS_BUCKET"]
    b = json.loads(gcloud("storage", "buckets", "describe", f"gs://{bucket}", "--format=json").stdout)
    policy = json.loads(gcloud("storage", "buckets", "get-iam-policy", f"gs://{bucket}", "--format=json").stdout)
    members = sorted({m.split(":")[0] for bnd in policy.get("bindings", []) for m in bnd.get("members", [])})
    everyone = sorted({m for bnd in policy.get("bindings", []) for m in bnd.get("members", []) if m in ("allUsers", "allAuthenticatedUsers")})
    listed = json.loads(gcloud("storage", "objects", "list", f"gs://{bucket}/**", "--limit=1", "--format=json", check=False).stdout or "[]")
    probe = None
    if not listed:      # an empty bucket: put one small object there for the duration of the check
        probe = "privacy_probe.txt"
        res = subprocess.run(["gcloud", "storage", "cp", "-", f"gs://{bucket}/{probe}"], input="probe\n", capture_output=True, text=True)
        if res.returncode != 0:
            raise SystemExit("could not write the probe object: " + res.stderr.strip()[:300])
    name = probe or listed[0]["name"]
    quoted = urllib.parse.quote(name, safe="")
    requests = {
        "object, path style": f"https://storage.googleapis.com/{bucket}/{urllib.parse.quote(name)}",
        "object, bucket as host name": f"https://{bucket}.storage.googleapis.com/{urllib.parse.quote(name)}",
        "object, JSON API": f"https://storage.googleapis.com/storage/v1/b/{bucket}/o/{quoted}?alt=media",
        "listing, XML API": f"https://storage.googleapis.com/{bucket}/",
        "listing, JSON API": f"https://storage.googleapis.com/storage/v1/b/{bucket}/o",
    }
    answers = {}
    for label, url in requests.items():
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=0-15"}), timeout=30) as resp:
                answers[label] = resp.status
        except urllib.error.HTTPError as err:
            answers[label] = err.code
    if probe:
        gcloud("storage", "rm", f"gs://{bucket}/{probe}", check=False)
    out = {"checked_at": now(), "bucket": bucket, "location": b.get("location"), "storage_class": b.get("default_storage_class"),
           "created": b.get("creation_time"), "uniform_bucket_level_access": b.get("uniform_bucket_level_access"),
           "public_access_prevention": b.get("public_access_prevention"), "labels": b.get("labels"),
           "kinds_of_members_in_the_policy": members, "members_that_mean_everyone": everyone,
           "object_asked_for": "a probe object, removed again" if probe else name,
           "http_status_without_credentials": answers,
           "private": not everyone and b.get("public_access_prevention") == "enforced" and all(a in (401, 403) for a in answers.values())}
    os.makedirs(os.path.join(ROOT, "raw", "publish"), exist_ok=True)
    with open(os.path.join(ROOT, "raw", "publish", "privacy_checks.jsonl"), "a") as fh:
        fh.write(json.dumps(out) + "\n")
    print(json.dumps(out), flush=True)
    if not out["private"]:
        raise SystemExit("THE BUCKET ANSWERS A REQUEST WITHOUT CREDENTIALS")


def cmd_scan(env, only=None):
    """The key must be in the private env files and in the named collections only. Read what both services
    logged of every statement that touches object storage or a named collection, and every file of this copy of
    the repository except the files named .env, and count where the key id or the secret occurs."""
    from chsql import Client
    key_env = load_env(os.path.join(ROOT, ".env"))
    needles = [key_env[k] for k in ("GCS_HMAC_KEY", "GCS_HMAC_SECRET") if len(key_env.get(k, "")) >= 8]
    if not needles:
        raise SystemExit("no key in .env: nothing to look for")
    out = {"checked_at": now(), "looked_for": "key id and secret", "query_log": {}}
    for which, path in (("main", os.path.join(ROOT, ".env")), ("ingest", os.path.join(ROOT, "ingest", ".env"))):
        svc_env = load_env(path) if os.path.exists(path) else {}
        if not svc_env.get("BENCH_HOST") or (only and only != which):
            continue
        client = Client("BENCH", env=svc_env)
        client.query("SYSTEM FLUSH LOGS ON CLUSTER default")
        rows = client.rows("SELECT query FROM clusterAllReplicas('default', system.query_log) WHERE event_date >= today() - 7 AND "
                           "(positionCaseInsensitive(query, 'gcs') > 0 OR positionCaseInsensitive(query, 'named collection') > 0 "
                           "OR positionCaseInsensitive(query, 'googleapis') > 0)", timeout=900)
        out["query_log"][which] = {"logged_statements_read": len(rows),
                                   "with_the_key": sum(any(n in r["query"] for n in needles) for r in rows)}
    scanned, skipped, hits = 0, 0, []
    for folder, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for name in files:
            if name == ".env":
                skipped += 1
                continue
            try:
                with open(os.path.join(folder, name), "rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            scanned += 1
            if any(n.encode() in data for n in needles):
                hits.append(os.path.relpath(os.path.join(folder, name), REPO))
    out["files"] = {"files_read": scanned, "private_env_files_not_read": skipped, "with_the_key": hits}
    print(json.dumps(out), flush=True)
    if hits or any(v["with_the_key"] for v in out["query_log"].values()):
        raise SystemExit("THE KEY IS VISIBLE where it must not be")


if __name__ == "__main__":
    env = load_env()
    if "GCS_BUCKET" not in env:
        raise SystemExit("GCS_BUCKET is not set in .env")
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "collection" and len(sys.argv) > 2 and sys.argv[2] in ("main", "ingest"):
        cmd_collection(env, sys.argv[2], "--drop" in sys.argv[3:])
    elif cmd == "scan" and len(sys.argv) > 2:
        if sys.argv[2] not in ("main", "ingest", "files"):
            sys.exit(__doc__)
        cmd_scan(env, sys.argv[2])
    else:
        {"create": cmd_create, "delete": cmd_delete, "status": cmd_status, "restrict": cmd_restrict, "scan": cmd_scan, "privacy": cmd_privacy}.get(cmd, lambda e: sys.exit(__doc__))(env)
