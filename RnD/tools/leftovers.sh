#!/usr/bin/env bash
# Cleanup check (user rule, 2026-12-08: "enforce the rule of correctly cleaning up when done").
# Lists what is still running besides the expected services. Exit 0 = clean, 1 = leftovers found.
# Run at the end of every delivery and before reporting a task done; --kill stops the leftover shells and one-off containers.
#   RnD/tools/leftovers.sh [--kill]
set -uo pipefail
KILL="${1:-}"
found=0

# 1. Agent shells: wait loops and commands from Claude Code shell snapshots (excluding this script's own process tree).
me=$$
while read -r pid etime cmd; do
  [[ "$pid" == "$me" || "$PPID" == "$pid" ]] && continue
  pstree -p "$pid" 2>/dev/null | grep -q "($me)" && continue
  echo "shell    pid $pid  up $etime  ${cmd:0:160}"
  found=1
  [[ "$KILL" == "--kill" ]] && kill "$pid" 2>/dev/null && echo "         killed"
done < <(ps -eo pid=,etime=,cmd= | grep -E "shell-snapshots/snapshot-bash" | grep -v -E "grep|leftovers\.sh")

# 2. One-off containers (compose `run`, playwright, check images) and any non-service container.
EXPECTED='^(rnd-lab-1|hackeye-models-lab-1|hackeye-models-sam-1|rnd-modular-lab-1)$'
while read -r name status; do
  [[ -z "$name" ]] && continue
  if [[ "$name" =~ $EXPECTED ]]; then
    [[ "$name" == rnd-modular-* ]] && { echo "staging  $name  $status  (staging Lab: tools/staging.sh down when the E2E is done)"; found=1; }
    continue
  fi
  echo "container $name  $status"
  found=1
  [[ "$KILL" == "--kill" ]] && docker rm -f "$name" >/dev/null && echo "         removed"
done < <(docker ps --format '{{.Names}} {{.Status}}')

# 3. Heavy processes outside the Lab server.
while read -r pid etime cmd; do
  echo "process  pid $pid  up $etime  ${cmd:0:160}"
  found=1
done < <(ps -eo pid=,etime=,cmd= | grep -E "pytest|tools/(model_ab|input_ab|offline_pass|equivalence|speech_audit|ground_lidar_check)\.py|playwright" | grep -v -E "grep|leftovers\.sh|shell-snapshots")

# 4. Big images that are pulled per run and must be removed afterwards.
docker image inspect mcr.microsoft.com/playwright/python:v1.63.0-noble >/dev/null 2>&1 && {
  echo "image    playwright (~3.5 GB): docker rmi mcr.microsoft.com/playwright/python:v1.63.0-noble"; found=1; }

[[ $found == 0 ]] && echo "clean: only the expected services are running"
exit $found
