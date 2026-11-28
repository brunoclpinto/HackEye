#!/usr/bin/env bash
# Offline references for many recordings (v26.4.0), through the running Lab (http://127.0.0.1:8765).
#
#   tools/reference_batch.sh [recording ...]      # default: every recording the Lab lists
#
# For each recording: a full-length analysis run at the production base (736p, 6 fps, da2-metric-outdoor-small,
# Yolo26m-sem-HackEye26.1-48-1280; orientation from the recording: portrait sources get the portrait request), then
# its reference. The finished reference/ folder, run.json and c1 collision.json are copied to
# ~/media/hackeye/reference/<recording>/ (HACKEYE_REFERENCE_DIR overrides), because a VERSION bump wipes the Lab runs.
# A recording whose copy already holds reference.json with status done is skipped. One line per step goes to stdout;
# failures are logged and the batch moves on. Needs the GPU free (the Lab refuses overlapping jobs with 409).
set -u
LAB=${HACKEYE_LAB:-http://127.0.0.1:8765}
RUNS=${HACKEYE_RUNS_DIR:-$HOME/repos/HackEye/debug/lab/runs}
OUT=${HACKEYE_REFERENCE_DIR:-$HOME/media/hackeye/reference}
MODEL=/hackeye-models/Yolo26m-sem-HackEye26.1-48-1280.pt
mkdir -p "$OUT"

log() { echo "$(date -u +%FT%TZ) $*"; }
json() { python3 -c "import json,sys;d=json.load(sys.stdin);print($1)"; }

recs=("$@")
if [ ${#recs[@]} -eq 0 ]; then
  mapfile -t recs < <(curl -s "$LAB/api/recordings" | json "'\n'.join(r['id'] for r in (d if isinstance(d,list) else d['recordings']))")
fi

for rec in "${recs[@]}"; do
  if [ -f "$OUT/$rec/reference/reference.json" ] && [ "$(json "d['status']" < "$OUT/$rec/reference/reference.json")" = done ]; then
    log "$rec skip (reference already copied)"; continue
  fi
  info=$(curl -s "$LAB/api/recordings" | json "next(f\"{r['duration']} {r['width']} {r['height']}\" for r in (d if isinstance(d,list) else d['recordings']) if r['id']=='$rec')")
  read -r dur w h <<<"$info"
  end=$(python3 -c "import math;print(math.floor($dur))")
  orient=landscape; [ "$h" -gt "$w" ] && orient=portrait
  body="{\"recording\":\"$rec\",\"start\":0,\"end\":$end,\"model\":\"$MODEL\",\"profile\":\"736p\",\"fps\":6,\"depth\":\"da2-metric-outdoor-small\""
  [ $orient = portrait ] && body="$body,\"orientation\":\"portrait\""
  body="$body}"
  # 409 = another job (analysis, collision or reference) is active: wait for it instead of skipping
  while :; do
    resp=$(curl -s -w '\n%{http_code}' -X POST "$LAB/api/runs" -H 'content-type: application/json' -d "$body")
    [ "${resp##*$'\n'}" = 409 ] || break; sleep 30
  done
  id=$(printf '%s' "${resp%$'\n'*}" | json "d.get('id','')" 2>/dev/null)
  if [ -z "$id" ]; then log "$rec FAILED to submit the run"; continue; fi
  log "$rec run $id ($orient ${w}x${h}, 0-$end s)"
  while :; do
    st=$(curl -s "$LAB/api/runs/$id" | json "d['status']" 2>/dev/null || echo unknown)
    case $st in done|failed|cancelled) break;; esac; sleep 20
  done
  if [ "$st" != done ]; then log "$rec run $id $st"; continue; fi
  cur=$(curl -s "$LAB/api/runs/$id/reference" | json "d.get('status','missing')" 2>/dev/null || echo missing)
  if [ "$cur" != running ] && [ "$cur" != done ]; then  # a reference already running / built in the Lab is reused
    while :; do
      code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$LAB/api/runs/$id/reference")
      [ "$code" = 409 ] || break; sleep 30
    done
    case $code in 200|202) ;; *) log "$rec reference start refused ($code)"; continue;; esac
  fi
  while :; do
    st=$(curl -s "$LAB/api/runs/$id/reference" | json "d['status']" 2>/dev/null || echo unknown)
    case $st in running|unknown) sleep 20;; *) break;; esac
  done
  mkdir -p "$OUT/$rec"
  cp -r "$RUNS/$id/reference" "$OUT/$rec/" && cp "$RUNS/$id/run.json" "$OUT/$rec/" \
    && cp "$RUNS/$id/collisions/c1/collision.json" "$OUT/$rec/" 2>/dev/null
  log "$rec reference $st: $(curl -s "$LAB/api/runs/$id/reference" | json "(d.get('error') or '') + ' ' + json.dumps({k: (d.get('metrics') or {}).get('pose',{}).get(k) for k in ('pathM','gpsRatio')})")"
done
log "batch finished"
