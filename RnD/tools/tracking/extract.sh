#!/usr/bin/env bash
# v26.4.6 S1: extract the tracking observations of the Lab runs listed in birdseye/runs.tsv into ~/media/hackeye/tracking/obs-v1
# on CPU in a one-off container (the Lab container sees /media read-only).
#
#   tools/tracking/extract.sh [extract_obs.py args ...]      e.g.  --rec Chest-center-0004 --force
#
# Mounts: RnD -> /rnd, ../debug -> /debug (ro, the Lab runs), ~/media/hackeye/birdseye -> /birdseye (ro, runs.tsv),
# ~/media/hackeye/tracking -> /tracking (rw). Nothing is left behind (--rm).
set -euo pipefail
RND="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REPO="$(cd "$RND/.." && pwd)"
MEDIA="${HACKEYE_MEDIA_HOST_DIR:-$HOME/media/hackeye}"
OUT="${HACKEYE_TRACKING_HOST_DIR:-$MEDIA/tracking}"
mkdir -p "$OUT"
exec docker run --rm --user "$(id -u):$(id -g)" --entrypoint "" -w /rnd -e HOME=/tmp \
  -v "$RND":/rnd -v "$REPO/debug":/debug:ro -v "$MEDIA/birdseye":/birdseye:ro -v "$OUT":/tracking \
  "${TRACKING_IMAGE:-hackeye-rnd}" python /rnd/tools/tracking/extract_obs.py "$@"
