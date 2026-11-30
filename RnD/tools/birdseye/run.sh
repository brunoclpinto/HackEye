#!/usr/bin/env bash
# One-off GPU run of a bird's-eye tool inside the hackeye-rnd image (v26.4.5).
#
#   tools/birdseye/run.sh <tool.py> [args ...]      e.g.  tools/birdseye/run.sh train.py --data /birdseye/ds-v1 --name b1
#   tools/birdseye/run.sh --shell                   an interactive bash in the same container
#
# Mounts (host -> container): RnD -> /rnd, ../common -> /common, ../models -> /models (rw), ~/media/hackeye -> /media (ro, the
# reference library is /media/reference), ~/media/hackeye/birdseye -> /birdseye (rw: ds-v1, runs/<name>). The container is
# removed on exit. Do not start it while the Lab's analysis batch is using the GPU (runs.log has BATCH_DONE when it is over).
set -euo pipefail
RND="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REPO="$(cd "$RND/.." && pwd)"
MEDIA="${HACKEYE_MEDIA_HOST_DIR:-$HOME/media/hackeye}"
BIRDSEYE_DIR="${HACKEYE_BIRDSEYE_HOST_DIR:-$MEDIA/birdseye}"
mkdir -p "$BIRDSEYE_DIR"
run=(python "/rnd/tools/birdseye/${1:-}")
if [ "${1:-}" = "--shell" ]; then run=(bash); shift; else shift; fi
exec docker run --rm --gpus all --ipc=host \
  --user "$(id -u):$(id -g)" \
  --entrypoint "" \
  -w /rnd \
  -e WANDB_MODE=disabled -e HOME=/tmp -e HACKEYE_REFERENCE_DIR=/media/reference \
  -v "$RND":/rnd \
  -v "$REPO/common":/common \
  -v "$REPO/models":/models \
  -v "$MEDIA":/media:ro \
  -v "$BIRDSEYE_DIR":/birdseye \
  "${IMAGE:-hackeye-rnd}" \
  "${run[@]}" "$@"
