#!/usr/bin/env bash
# v26.4.8 S1: decision rows (and the obs / labels they need) from the S0 Lab runs, CPU, one-off containers (the Lab container sees /media read-only).
#
#   tools/decision/extract_rows.sh prep                 obs-v2 (tools/tracking/extract.sh) + labels-v2 (tools/tracking/labels.sh) into ~/media/hackeye/decision
#   tools/decision/extract_rows.sh lab [args ...]       rows-v1/lab/<rec>.npz of every finished run in decision/runs.tsv   (extract_rows.py lab --rec ...)
#   tools/decision/extract_rows.sh reviews [args ...]   rows-v1/reviews.npz: the review fixtures replayed under `rule`
#   tools/decision/extract_rows.sh all                  prep + lab + reviews
#
# Mounts: RnD -> /rnd, common/config -> /common/config (ro), ../debug -> /debug (ro, the Lab runs), the reference library -> /reference (ro),
# ~/media/hackeye/decision -> /decision (rw). Nothing is left behind (--rm).
set -euo pipefail
RND="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REPO="$(cd "$RND/.." && pwd)"
MEDIA="${HACKEYE_MEDIA_HOST_DIR:-$HOME/media/hackeye}"
DEC="${HACKEYE_DECISION_HOST_DIR:-$MEDIA/decision}"
REF="${HACKEYE_REFERENCE_HOST_DIR:-$MEDIA/reference}"
mkdir -p "$DEC"
mode="${1:-all}"
[ $# -gt 0 ] && shift
py() {
  docker run --rm --user "$(id -u):$(id -g)" --entrypoint "" -w /rnd -e HOME=/tmp \
    -v "$RND":/rnd -v "$REPO/common/config":/common/config:ro -v "$REPO/debug":/debug:ro -v "$REF":/reference:ro -v "$DEC":/decision \
    "${TRACKING_IMAGE:-hackeye-rnd}" python /rnd/tools/decision/extract_rows.py "$@"
}
prep() {
  HACKEYE_TRACKING_HOST_DIR="$DEC" "$RND/tools/tracking/extract.sh" --out /tracking/obs-v2 --runs-tsv /tracking/runs.tsv "$@"
  HACKEYE_TRACKING_HOST_DIR="$DEC" "$RND/tools/tracking/labels.sh" --obs /tracking/obs-v2 --out /tracking/labels-v2 "$@"
}
case "$mode" in
  prep) prep "$@" ;;
  lab) py lab "$@" ;;
  reviews) py reviews "$@" ;;
  all) prep; py lab; py reviews ;;
  *) echo "usage: $0 prep|lab|reviews|all [args]" >&2; exit 2 ;;
esac
