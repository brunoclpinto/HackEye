#!/usr/bin/env bash
# v26.4.5 S1: build / extend the bird's-eye dataset ds-v1 on CPU in a one-off container (the Lab container sees /media read-only).
#
#   tools/birdseye/dataset.sh [build_dataset.py args ...]      e.g.  --rec Chest-center-0004 --force
#
# Mounts: RnD -> /rnd, ../common -> /common (ro), ../debug -> /debug (ro, the Lab runs), the reference library -> /media/reference
# (ro), ~/media/hackeye/birdseye -> /birdseye (rw; runs.tsv in, ds-v1/ out). Nothing is left behind (--rm).
set -euo pipefail
RND="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REPO="$(cd "$RND/.." && pwd)"
MEDIA="${HACKEYE_MEDIA_HOST_DIR:-$HOME/media/hackeye}"
OUT="${HACKEYE_BIRDSEYE_HOST_DIR:-$MEDIA/birdseye}"
mkdir -p "$OUT"
exec docker run --rm --user "$(id -u):$(id -g)" --entrypoint "" -w /rnd -e HOME=/tmp \
  -v "$RND":/rnd -v "$REPO/common":/common:ro -v "$REPO/debug":/debug:ro \
  -v "$MEDIA/reference":/media/reference:ro -v "$OUT":/birdseye \
  "${BIRDSEYE_IMAGE:-hackeye-rnd}" python /rnd/tools/birdseye/build_dataset.py "$@"
