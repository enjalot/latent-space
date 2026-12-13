#!/usr/bin/env bash
# Polite, flock-guarded YouTube shared-video drip for LAION-Audio-XL K=6 district quilts.
# Runs one bounded batch (default 100 videos, 6-10s jittered sleep, hard circuit breaker on any bot/429)
# and automatically rebakes audio-opus-2 spatial tiles when new clips are added.
set -euo pipefail

LOCK=/data2/hunt-lab/hexmap/build/audioxl365m/fetch_quilt/yt_drip.lock
LOG=/data2/hunt-lab/hexmap/build/audioxl365m/fetch_quilt/yt_drip.log
PY=/data2/hunt-lab/hexmap/build/audioxl365m/fetch-env/bin/python
FETCH_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)

MAX_VIDEOS=${MAX_VIDEOS:-100}
SLEEP_MIN=${SLEEP_MIN:-6.0}
SLEEP_MAX=${SLEEP_MAX:-10.0}

exec 9>"$LOCK"
if ! flock -n 9; then
  echo "[$(date -u +%FT%TZ)] yt_drip already running — skipping overlapping trigger" >> "$LOG"
  exit 0
fi

{
  echo "=== [$(date -u +%FT%TZ)] Starting YouTube drip (max_videos=$MAX_VIDEOS sleep=${SLEEP_MIN}-${SLEEP_MAX}s) ==="
  before=$("$PY" -c 'import sqlite3; c=sqlite3.connect("file:/data2/hunt-lab/hexmap/build/audioxl365m/fetch_quilt/state.db?mode=ro", uri=True); print(c.execute("SELECT count(*) FROM clips").fetchone()[0])')
  "$PY" "$FETCH_DIR/fetch_s5_youtube_pilot.py" \
    --mode "${FETCH_MODE:-coverage}" \
    --max-videos "$MAX_VIDEOS" \
    --sleep-min "$SLEEP_MIN" \
    --sleep-max "$SLEEP_MAX" \
    --shard-base 1000
  after=$("$PY" -c 'import sqlite3; c=sqlite3.connect("file:/data2/hunt-lab/hexmap/build/audioxl365m/fetch_quilt/state.db?mode=ro", uri=True); print(c.execute("SELECT count(*) FROM clips").fetchone()[0])')
  if [ "$after" -gt "$before" ]; then
    echo "--- [$(date -u +%FT%TZ)] Rebaking audio-opus-2 spatial tiles ($((after-before)) new clips) ---"
    "$PY" "$FETCH_DIR/merge_and_rebake.py"
  else
    echo "No new previews; keeping current audio tiles."
  fi
  echo "=== [$(date -u +%FT%TZ)] Drip batch complete ==="
} 2>&1 | tee -a "$LOG"
