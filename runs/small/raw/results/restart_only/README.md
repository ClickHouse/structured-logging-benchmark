# First baseline session: restart only

The complete first baseline session (2026-12-03, 15:56 to 17:51 UTC, 32 GiB per replica, ten queries, both tables),
run with the protocol "stop and start the service before every group" and nothing else. It is kept unchanged as a
second, independent sample and as the comparison for the final protocol, in which every cache of the measuring
replicas is also emptied explicitly after the restart (`scripts/bench.py run --clear-caches`; methodology.md,
"Emptying the caches").

- `runs.jsonl`, `groups.jsonl`, `sessions.jsonl`, `events.jsonl`, `outputs/`, `logs/`: same formats as `raw/results/`.
  The first line of `sessions.jsonl` and `logs/baseline_32g_attempt1_aborted.log` belong to the attempt that
  stopped before any query ran (control-plane replica replacement).
- `fs_cache_bytes` and `fs_cache_segments` in `groups.jsonl` of this session are three times the real values:
  `system.filesystem_cache` lists each cached segment once per disk definition, and three disk definitions share
  one cache directory on this service. The harness was corrected afterwards (segments counted by `cache_path`).
- `scripts/compare_protocols.py` compares this session with the final one.
