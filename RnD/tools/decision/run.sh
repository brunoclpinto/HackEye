#!/usr/bin/env bash
# One-off container for the decision tools (v26.4.8), inside the hackeye-rnd image.
#
#   tools/decision/run.sh <tool.py> [args ...]            CPU (fold_eval.py, tests, ...)
#   tools/decision/run.sh --gpu <tool.py> [args ...]      GPU (train.py); check nvidia-smi first, the GPU is shared
#   tools/decision/run.sh --shell                         an interactive bash
#
# Mounts (host -> container): RnD -> /rnd, ../common -> /common (ro), ../models -> /models (rw), ../debug -> /debug (ro, the Lab
# runs), ~/media/hackeye/reference -> /reference (ro), ~/media/hackeye/decision -> /decision (rw: runs.tsv, rows-v1, runs/<name>).
# The container is removed on exit.
set -euo pipefail
RND="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REPO="$(cd "$RND/.." && pwd)"
MEDIA="${HACKEYE_MEDIA_HOST_DIR:-$HOME/media/hackeye}"
DECISION_DIR="${HACKEYE_DECISION_HOST_DIR:-$MEDIA/decision}"
mkdir -p "$DECISION_DIR"
gpu=()
if [ "${1:-}" = "--gpu" ]; then gpu=(--gpus all --ipc=host); shift; fi
if [ "${1:-}" = "--shell" ]; then run=(bash); shift; else run=(python "/rnd/tools/decision/${1:-}"); shift; fi
exec docker run --rm "${gpu[@]}" \
  --user "$(id -u):$(id -g)" \
  --entrypoint "" \
  -w /rnd \
  -e WANDB_MODE=disabled -e HOME=/tmp -e HACKEYE_REFERENCE_DIR=/reference \
  -v "$RND":/rnd \
  -v "$REPO/common":/common:ro \
  -v "$REPO/models":/models \
  -v "$REPO/debug":/debug:ro \
  -v "$MEDIA/reference":/reference:ro \
  -v "$DECISION_DIR":/decision \
  "${IMAGE:-hackeye-rnd}" \
  "${run[@]}" "$@"
