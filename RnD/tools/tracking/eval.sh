#!/usr/bin/env bash
# v26.4.6 S1: score a causal world-track run (obs-v1) against labels-v1 on CPU in a one-off container.
#
#   tools/tracking/eval.sh [track_eval.py args ...]        e.g.  --split test val --json /tracking/baseline-rule.json
#
# Mounts: RnD -> /rnd, ~/media/hackeye/tracking -> /tracking (rw, so --json can write there).
set -euo pipefail
RND="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MEDIA="${HACKEYE_MEDIA_HOST_DIR:-$HOME/media/hackeye}"
OUT="${HACKEYE_TRACKING_HOST_DIR:-$MEDIA/tracking}"
exec docker run --rm --user "$(id -u):$(id -g)" --entrypoint "" -w /rnd -e HOME=/tmp \
  -v "$RND":/rnd -v "$OUT":/tracking "${TRACKING_IMAGE:-hackeye-rnd}" python /rnd/tools/tracking/track_eval.py "$@"
