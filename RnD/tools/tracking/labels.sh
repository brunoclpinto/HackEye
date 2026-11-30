#!/usr/bin/env bash
# v26.4.6 S1: build the offline track labels ~/media/hackeye/tracking/labels-v1 from obs-v1 and the reference library
# on CPU in a one-off container.
#
#   tools/tracking/labels.sh [build_labels.py args ...]      e.g.  --rec Chest-center-0004 --force
#
# Mounts: RnD -> /rnd, the reference library -> /media/reference (ro), ~/media/hackeye/tracking -> /tracking (rw).
set -euo pipefail
RND="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MEDIA="${HACKEYE_MEDIA_HOST_DIR:-$HOME/media/hackeye}"
OUT="${HACKEYE_TRACKING_HOST_DIR:-$MEDIA/tracking}"
mkdir -p "$OUT"
exec docker run --rm --user "$(id -u):$(id -g)" --entrypoint "" -w /rnd -e HOME=/tmp \
  -v "$RND":/rnd -v "$MEDIA/reference":/media/reference:ro -v "$OUT":/tracking \
  "${TRACKING_IMAGE:-hackeye-rnd}" python /rnd/tools/tracking/build_labels.py "$@"
