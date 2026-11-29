#!/usr/bin/env bash
# One-off GPU run of a student tool inside the hackeye-rnd image (v26.4.2).
#
#   tools/student/run.sh <tool.py> [args ...]      e.g.  tools/student/run.sh build_dataset.py --out /student/ds1
#   tools/student/run.sh --shell                   an interactive bash in the same container
#
# Mounts (host -> container): RnD -> /rnd, ../common -> /common, ../models -> /models (rw), ~/media/hackeye -> /media (ro, the
# reference library is /media/reference), ~/media/hackeye/student -> /student (rw), HackEye-Models taxonomies -> /taxonomies (ro),
# ~/media/hackeye-models/datasets -> /datasets (ro), ~/models -> /base-models (ro), HackEye-Models/models -> /hackeye-models (ro).
# Override with STUDENT_IMAGE (default hackeye-rnd) and STUDENT_PIP (extra pip packages installed inside the container for this
# run only, e.g. STUDENT_PIP=coremltools). The container is removed on exit; nothing is installed into the image.
set -euo pipefail
RND="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REPO="$(cd "$RND/.." && pwd)"
HOME_DIR="${HOME}"
MEDIA="${HACKEYE_MEDIA_HOST_DIR:-$HOME_DIR/media/hackeye}"
STUDENT_DIR="${HACKEYE_STUDENT_HOST_DIR:-$MEDIA/student}"
mkdir -p "$STUDENT_DIR"
run=(python "/rnd/tools/student/${1:-}")
if [ "${1:-}" = "--shell" ]; then run=(bash); shift; else shift; fi
if [ -n "${STUDENT_PIP:-}" ]; then
  run=(bash -c 'pip install --quiet --target /tmp/pip-extra $STUDENT_PIP && PYTHONPATH=/tmp/pip-extra exec "$@"' _ "${run[@]}")
fi
exec docker run --rm --gpus all --ipc=host \
  --user "$(id -u):$(id -g)" \
  --entrypoint "" \
  -w /rnd \
  -e WANDB_MODE=disabled -e YOLO_CONFIG_DIR=/tmp/ultralytics -e HOME=/tmp -e STUDENT_PIP="${STUDENT_PIP:-}" \
  -e HACKEYE_REFERENCE_DIR=/media/reference \
  -v "$RND":/rnd \
  -v "$REPO/common":/common \
  -v "$REPO/models":/models \
  -v "$MEDIA":/media:ro \
  -v "$STUDENT_DIR":/student \
  -v "$HOME_DIR/repos/HackEye-Models/taxonomies":/taxonomies:ro \
  -v "$HOME_DIR/media/hackeye-models/datasets":/datasets:ro \
  -v "$HOME_DIR/models":/base-models:ro \
  -v "$HOME_DIR/repos/HackEye-Models/models":/hackeye-models:ro \
  "${STUDENT_IMAGE:-hackeye-rnd}" \
  "${run[@]}" "$@"
