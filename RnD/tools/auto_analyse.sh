#!/usr/bin/env bash
# Auto-analyse new footage (user request, 2026-12-08: "for now analyze any footage that pops up").
# For every recording the live Lab lists that has no analysis run yet: build its proxy if missing, then queue a
# full-length run with the standard settings (the Lab adds collision c1 when the run is done). Idempotent.
# Manual only since 2026-12-27 (user rule "work with what you need only": the cron entry was removed; run it by hand when
# every new recording is needed). Logs to debug/lab/auto-analyse.log.
#   RnD/tools/auto_analyse.sh [--dry-run]
set -euo pipefail
LAB="${LAB_URL:-http://127.0.0.1:8765}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG="$HERE/../../debug/lab/auto-analyse.log"
DRY="${1:-}"
MODEL="${HACKEYE_AUTO_MODEL:-/hackeye-models/Yolo26m-sem-HackEye26.1-48-1280.pt}"

curl -sf "$LAB/api/version" >/dev/null || exit 0   # Lab down or restarting: try next time

python3 - "$LAB" "$MODEL" "$DRY" <<'EOF' >>"$LOG" 2>&1
import json, sys, time, urllib.request
lab, model, dry = sys.argv[1], sys.argv[2], sys.argv[3] == "--dry-run"

def get(path):
    with urllib.request.urlopen(lab + path, timeout=30) as r:
        return json.load(r)

def post(path, body=None):
    req = urllib.request.Request(lab + path, data=json.dumps(body or {}).encode(), method="POST",
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)

stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
recs = get("/api/recordings")
recs = recs if isinstance(recs, list) else recs.get("recordings", [])
have = {r["request"]["recording"] for r in get("/api/runs")}
for r in recs:
    rid = r["id"]
    if rid in have or not r.get("duration"):
        continue
    if (r.get("proxy") or {}).get("status") == "missing":
        print(f"{stamp} {rid}: proxy" + (" (dry run)" if dry else ""))
        if not dry:
            post(f"/api/recordings/{rid}/proxy")
    body = {"recording": rid, "start": 0.0, "end": float(r["duration"]), "model": model, "profile": "736p",
            "depth": "hkm"}  # v26.6.0: no fps: the phone's frames when the recording has a timings sidecar, else 6 fps
    print(f"{stamp} {rid}: analysis 0-{r['duration']:.0f} s" + (" (dry run)" if dry else ""))
    if not dry:
        out = post("/api/runs", body)
        print(f"{stamp} {rid}: run {out.get('id')} {out.get('status')}")
EOF
