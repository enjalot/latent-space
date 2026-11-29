#!/usr/bin/env bash
# run a probe job in headless Chromium: bash run.sh <name> <url> '<json steps>' [width height]; log in /data2/hunt-lab/text/proto/jobs/<name>.log (+ .done)
source ~/.nvm/nvm.sh; cd "$(dirname "$0")"; J=/data2/hunt-lab/text/proto/jobs; rm -f "$J/$1.done"
timeout 1800 node probe.mjs "$2" "$3" ${4:-1280} ${5:-720} > "$J/$1.log" 2>&1; echo "exit $?" >> "$J/$1.log"; touch "$J/$1.done"
