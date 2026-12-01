#!/usr/bin/env bash
# v26.4.7 S1: score collision-course decisions (obs-v1 or a collision dir) against the offline course labels, CPU, one-off container.
#
#   tools/course/course_eval.sh [course_eval.py args ...]     e.g.  --split test val train --json /tracking/baseline-course-v1.json
#
# Mounts: RnD -> /rnd, ~/media/hackeye-models/learned/tracking -> /tracking (rw), the reference library -> /reference (ro), common/config -> /cfg (ro).
set -euo pipefail
RND="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MEDIA="${HACKEYE_MEDIA_HOST_DIR:-$HOME/media/hackeye}"
OUT="${HACKEYE_TRACKING_HOST_DIR:-$HOME/media/hackeye-models/learned/tracking}"  # obs-v1 / labels-v1 (built by HackEye-Models learned/tracking)
REF="${HACKEYE_REFERENCE_HOST_DIR:-$MEDIA/reference}"
exec docker run --rm --user "$(id -u):$(id -g)" --entrypoint "" -w /rnd -e HOME=/tmp \
  -v "$RND":/rnd -v "$RND/../common/config":/cfg:ro -v "$OUT":/tracking -v "$REF":/reference:ro \
  "${TRACKING_IMAGE:-hackeye-rnd}" python /rnd/tools/course/course_eval.py "$@"
