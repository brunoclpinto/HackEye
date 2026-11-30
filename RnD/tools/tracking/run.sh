#!/usr/bin/env bash
# One-off container for the tracking tools (v26.4.6), inside the hackeye-rnd image.
#
#   tools/tracking/run.sh <tool.py> [args ...]            CPU (kinds.py, assoc.py dataset building, ...)
#   tools/tracking/run.sh --gpu <tool.py> [args ...]      GPU (train.py); check nvidia-smi first, the GPU is shared
#   tools/tracking/run.sh --shell                         an interactive bash
#
# Mounts (host -> container): RnD -> /rnd, ../common -> /common (ro), ../models -> /models (rw), ../debug -> /debug (ro, the Lab
# runs), ~/media/hackeye/reference -> /media/reference (ro), ~/media/hackeye/birdseye -> /birdseye (ro, runs.tsv), and
# ~/media/hackeye/tracking -> /tracking (rw: kinds-v1, obs-v1, labels-v1, ds-v1, runs/<name>). The container is removed on exit.
set -euo pipefail
RND="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REPO="$(cd "$RND/.." && pwd)"
MEDIA="${HACKEYE_MEDIA_HOST_DIR:-$HOME/media/hackeye}"
TRACKING_DIR="${HACKEYE_TRACKING_HOST_DIR:-$MEDIA/tracking}"
mkdir -p "$TRACKING_DIR"
gpu=()
if [ "${1:-}" = "--gpu" ]; then gpu=(--gpus all --ipc=host); shift; fi
if [ "${1:-}" = "--shell" ]; then run=(bash); shift; else run=(python "/rnd/tools/tracking/${1:-}"); shift; fi
exec docker run --rm "${gpu[@]}" \
  --user "$(id -u):$(id -g)" \
  --entrypoint "" \
  -w /rnd \
  -e WANDB_MODE=disabled -e HOME=/tmp -e HACKEYE_REFERENCE_DIR=/media/reference \
  -v "$RND":/rnd \
  -v "$REPO/common":/common:ro \
  -v "$REPO/models":/models \
  -v "$REPO/debug":/debug:ro \
  -v "$MEDIA/reference":/media/reference:ro \
  -v "$MEDIA/birdseye":/birdseye:ro \
  -v "$TRACKING_DIR":/tracking \
  "${IMAGE:-hackeye-rnd}" \
  "${run[@]}" "$@"
