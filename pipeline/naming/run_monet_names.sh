#!/usr/bin/env bash
# Names for the MONET worlds: 150 e-means clusters (v0), 145 containers and 2,049 sub-containers (v1), then publish.
set -uo pipefail
cd "$(dirname "$0")"
eval "$(python3 ../settings.py world3d env)"      # WORLD3D_* from configs/world3d.toml; WORLD3D_<KEY> in the environment wins
PY=$WORLD3D_PYTHON; M=$WORLD3D_RULER_M; MODEL=anthropic/claude-haiku-5.5; TAG=anthropic_claude-haiku-5.5
for pair in "l1:labels-l1" "e150:labels-emeans150" "l2:labels-l2"; do
  r=monet-${pair%%:*}; L=$M/${pair##*:}.i32.npy
  echo "=== $(date -u +%H:%M:%S) $r"
  [ -e $WORLD3D_NAMING/$r/samples.json ] || $PY -u sample.py --dataset monet --labels $L --run $r --cap 4000 || exit 1
  $PY -u caption.py --run $r --model $MODEL --tag $TAG --parallel 8 || exit 1
  $PY -u name.py --run $r --captions $TAG --model $MODEL --parallel 8 || exit 1
  $PY publish_monet.py; chmod -R a+rX $WORLD3D_CLUSTER/proto-aux/names $WORLD3D_NAMING
done
echo "=== $(date -u +%H:%M:%S) DONE"
