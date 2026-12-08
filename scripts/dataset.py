"""Which dataset a script works on.

The repository holds one benchmark framework and more than one dataset. Each dataset is a folder under runs/ with
the same layout: queries/, sql/, raw/, report/, reproduce/, methodology.md and its own private .env (the service it
runs on).

  runs/small/   the 68-million-row benchmark, the default
  runs/large/   the 1-billion-row benchmark

Choose with the environment variable BENCH_DATASET (default: small). Every script takes its dataset folder from
here as ROOT. REPO is always the top of the repository, where scripts/, report/template.html and reproduce/ live.

dataset.json in the dataset folder, when present, holds the constants that differ between datasets (row count,
fingerprints, time windows); config() returns it.
"""
import json
import os

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Where the repository is published. The report page links to documents there (the findings of a benchmark, the
# reproduction instructions), so the links work wherever the page is opened.
REPO_URL = "https://github.com/ClickHouse/structured-logging-benchmark"
DEFAULT_DATASET = "small"
DATASET = os.environ.get("BENCH_DATASET", DEFAULT_DATASET)
ROOT = os.path.join(REPO, "runs", DATASET)
if not os.path.isdir(ROOT):
    raise SystemExit(f"BENCH_DATASET={DATASET}: {ROOT} does not exist")


_CONFIG = None


def config():
    global _CONFIG
    if _CONFIG is None:
        path = os.path.join(ROOT, "dataset.json")
        if os.path.exists(path):
            with open(path) as fh:
                _CONFIG = json.load(fh)
        else:
            _CONFIG = {}
    return _CONFIG


def setting(path, default=None):
    """The value at a dotted path of dataset.json, for example setting("dataset.rows"). The default is returned
    when the dataset has no dataset.json or the key is absent; scripts pass the constant of the default dataset
    there, so the default dataset needs no dataset.json."""
    node = config()
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


# Constants that differ between datasets. The defaults are those of the default dataset (68 million rows).
EXPECTED_ROWS = setting("dataset.rows", 68049604)                           # rows of each benchmark table
MEASURE_VERSION_PREFIX = setting("server.measure_version_prefix", "26.4.")  # replicas on this version are measured
