#!/usr/bin/env bash
# Browser E2E tests for the HackEye Lab (CONTRACTS section 13).
#
#   RnD/tests/e2e/run.sh                 # all tests
#   RnD/tests/e2e/run.sh -k audio -x     # extra args go to pytest
#   LAB_URL=http://127.0.0.1:8765 PW_TAG=v1.63.0-noble RnD/tests/e2e/run.sh
#
# Needs the `lab` compose service running. The test recordings default (v26.5.0) to the iPhone recording Chest-left-iphone-0014
# (>= 2 min, long and short; the GoPro library was removed); override with HACKEYE_E2E_RECORDING / HACKEYE_E2E_SHORT_RECORDING (missing proxies are built first).
# The session analyses the first 120 s of the long one itself and deletes that run's directory afterwards. The Playwright image is
# ~3.5 GB; pull it once with
#   docker pull mcr.microsoft.com/playwright/python:v1.63.0-noble
# and `docker rmi` it when you no longer need it. Google Chrome (not the
# bundled Chromium: it plays H.264) is installed inside the throwaway
# container on every run (~20 s).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TAG="${PW_TAG:-v1.63.0-noble}"
PWV="${TAG#v}"; PWV="${PWV%%-*}"   # python package version matching the image
LAB_MOUNT=()
E2E_LAB_DIR="${HACKEYE_E2E_LAB_DIR:-$HERE/../../../debug/lab}"   # HACKEYE_E2E_LAB_DIR: the Lab's LAB_DIR on the host (staging Lab)
if [ -d "$E2E_LAB_DIR/runs" ]; then   # lets the session delete the run it created
  LAB_MOUNT=(-v "$(cd "$E2E_LAB_DIR" && pwd):/lab" -e LAB_DIR_MOUNT=/lab)
fi
docker run --rm --network host --ipc host "${LAB_MOUNT[@]}" \
  -e LAB_URL="${LAB_URL:-http://127.0.0.1:8765}" \
  ${HACKEYE_E2E_RECORDING:+-e HACKEYE_E2E_RECORDING="$HACKEYE_E2E_RECORDING"} \
  ${HACKEYE_E2E_SHORT_RECORDING:+-e HACKEYE_E2E_SHORT_RECORDING="$HACKEYE_E2E_SHORT_RECORDING"} \
  ${HACKEYE_E2E_DEVICE:+-e HACKEYE_E2E_DEVICE="$HACKEYE_E2E_DEVICE"} \
  ${HACKEYE_E2E_TIMEOUT_SCALE:+-e HACKEYE_E2E_TIMEOUT_SCALE="$HACKEYE_E2E_TIMEOUT_SCALE"} \
  -e PYTHONDONTWRITEBYTECODE=1 -e PWV="$PWV" \
  -v "$HERE:/e2e:ro" -w /e2e \
  "mcr.microsoft.com/playwright/python:$TAG" \
  bash -c 'pip install -q --root-user-action=ignore pytest playwright==$PWV 2>&1 | tail -2; python -m playwright install chrome >/tmp/chrome-install.log 2>&1 || { cat /tmp/chrome-install.log; exit 1; }; exec python -m pytest -p no:cacheprovider -v "$@"' _ "$@"
