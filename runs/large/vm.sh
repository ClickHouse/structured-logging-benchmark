#!/bin/bash
# Large run: working with the client VM.
#
# The long steps of the large run (loads, benchmark sessions, the sweep, the ingestion test) are started on a
# client VM in the region of the service, so that they do not depend on a workstation staying awake. The VM
# holds a copy of this repository without versions/, without the small dataset's raw/ and without the small
# service's credentials. Its address, user and key path are in runs/large/.env (ORCH_HOST, ORCH_USER, ORCH_KEY).
#
# Rule: the workstation is the source of code, SQL, queries and documents; the VM is the source of the raw
# results of what it runs. push never sends raw results, pull only fetches runs/large/raw.
#
#   runs/large/vm.sh push                 from the workstation to the VM: everything except raw results, the small run's
#                                         versions/ and credentials, the private files at the top and the git folder;
#                                         the two env files of the large run travel with it
#   runs/large/vm.sh pull                 from the VM to the workstation: runs/large/raw (the VM's audit log as api/calls_vm.jsonl)
#   runs/large/vm.sh run <name> <cmd...>  start <cmd> on the VM in the repository with BENCH_DATASET=large, detached;
#                                         output in runs/large/raw/logs/<name>.log on the VM, exit code in <name>.exit
#   runs/large/vm.sh status <name>        running or finished (with exit code), and the last lines of the log
#   runs/large/vm.sh sh <cmd...>          run a short command on the VM in the repository with BENCH_DATASET=large
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
get() { grep "^$1=" "$HERE/.env" | head -1 | cut -d= -f2- | sed "s/^'\(.*\)'$/\1/"; }
HOST="$(get ORCH_USER)@$(get ORCH_HOST)"
KEY="$(get ORCH_KEY)"
SSH=(ssh -i "$KEY" -o BatchMode=yes -o ServerAliveInterval=30)
DIR=structured_benchmark
cmd="${1:-}"; shift || true
case "$cmd" in
  push)
    rsync -a --delete -e "${SSH[*]}" \
      --exclude '/.git/' --exclude '/.claude/' --exclude '/.env' --exclude '/creds.md' --exclude '/index.html' \
      --exclude '/runs/small/.env' --exclude '/runs/small/versions/' --exclude '/runs/*/raw/' \
      --exclude '/versions/' --exclude '/raw/' \
      --exclude '/reproduce/results/' --exclude '__pycache__/' --exclude '.DS_Store' \
      "$REPO/" "${HOST}:${DIR}/"
    echo "pushed to the VM" ;;
  pull)
    rsync -a -e "${SSH[*]}" --exclude '/api/calls.jsonl' "${HOST}:${DIR}/runs/large/raw/" "$HERE/raw/"
    "${SSH[@]}" "$HOST" "test -f ${DIR}/runs/large/raw/api/calls.jsonl" && \
      rsync -a -e "${SSH[*]}" "${HOST}:${DIR}/runs/large/raw/api/calls.jsonl" "$HERE/raw/api/calls_vm.jsonl"
    echo "pulled runs/large/raw from the VM" ;;
  run)
    name="$1"; shift
    "${SSH[@]}" "$HOST" "cd ${DIR} && mkdir -p runs/large/raw/logs && rm -f runs/large/raw/logs/${name}.exit && \
      (BENCH_DATASET=large nohup bash -c '$*; echo \$? > runs/large/raw/logs/${name}.exit' > runs/large/raw/logs/${name}.log 2>&1 < /dev/null &) ; sleep 1; echo started ${name}" ;;
  status)
    name="$1"
    "${SSH[@]}" "$HOST" "cd ${DIR}/runs/large/raw/logs && if [ -f ${name}.exit ]; then echo finished, exit code \$(cat ${name}.exit); else echo running; fi; tail -n ${2:-15} ${name}.log" ;;
  sh)
    "${SSH[@]}" "$HOST" "cd ${DIR} && export BENCH_DATASET=large && $*" ;;
  *)
    sed -n '2,19p' "$0"; exit 2 ;;
esac
