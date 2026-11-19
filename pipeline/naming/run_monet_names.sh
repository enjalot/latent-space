#!/usr/bin/env bash
# Names for the MONET worlds: 150 e-means clusters (v0), 145 containers and 2,049 sub-containers (v1), then publish.
set -uo pipefail
cd "$(dirname "$0")"
PY=/data2/hunt-lab/cluster/venv/bin/python; M=/data2/latent-basemap-research/ruler-20261109/m/hunt-monet; MODEL=anthropic/claude-haiku-5.5; TAG=anthropic_claude-haiku-5.5
for pair in "l1:labels-l1" "e150:labels-emeans150" "l2:labels-l2"; do
  r=monet-${pair%%:*}; L=$M/${pair##*:}.i32.npy
  echo "=== $(date -u +%H:%M:%S) $r"
  [ -e /data2/hunt-lab/naming/$r/samples.json ] || $PY -u sample.py --dataset monet --labels $L --run $r --cap 4000 || exit 1
  $PY -u caption.py --run $r --model $MODEL --tag $TAG --parallel 8 || exit 1
  $PY -u name.py --run $r --captions $TAG --model $MODEL --parallel 8 || exit 1
  $PY publish_monet.py; chmod -R a+rX /data2/hunt-lab/cluster/proto-aux/names /data2/hunt-lab/naming
done
echo "=== $(date -u +%H:%M:%S) DONE"
