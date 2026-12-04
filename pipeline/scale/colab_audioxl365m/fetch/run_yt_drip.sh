#!/usr/bin/env bash
# Polite, flock-guarded YouTube shared-video drip for LAION-Audio-XL K=6 district quilts.
# Runs one bounded batch (default 100 videos, 6-10s jittered sleep, hard circuit breaker on any bot/429)
# and automatically rebakes audio-opus-2 spatial tiles when new clips are added.
set -euo pipefail

LOCK=/data2/hunt-lab/hexmap/build/audioxl365m/fetch_quilt/yt_drip.lock
LOG=/data2/hunt-lab/hexmap/build/audioxl365m/fetch_quilt/yt_drip.log
PY=/data2/hunt-lab/hexmap/build/audioxl365m/fetch-env/bin/python
FETCH_DIR=/home/enjalot/code/latent-hunt-lab-text2d/pipeline/scale/colab_audioxl365m/fetch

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
  "$PY" "$FETCH_DIR/fetch_s5_youtube_pilot.py" \
    --mode quilt_shared \
    --max-videos "$MAX_VIDEOS" \
    --sleep-min "$SLEEP_MIN" \
    --sleep-max "$SLEEP_MAX" \
    --shard-base 1000
  echo "--- [$(date -u +%FT%TZ)] Rebaking audio-opus-2 spatial tiles ---"
  "$PY" "$FETCH_DIR/merge_and_rebake.py"
  echo "=== [$(date -u +%FT%TZ)] Drip batch complete ==="
} 2>&1 | tee -a "$LOG"
