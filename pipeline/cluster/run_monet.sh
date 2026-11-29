#!/bin/bash
# MONET worlds (plan-hunt-monet-world-20261117, lab steps 3-7), once the ruler compute's outputs exist.
set -uo pipefail
cd "$(dirname "$0")/../.."; export HF_HUB_OFFLINE=1
eval "$(python3 pipeline/settings.py world3d env)"      # WORLD3D_* from configs/world3d.toml; WORLD3D_<KEY> in the environment wins
PY=$WORLD3D_PYTHON; M=$WORLD3D_RULER_M
step() { echo "=== $(date -u +%H:%M:%S) $*"; "$@" || { echo "FAILED $*"; return 1; }; }
until [ -e $M/labels-emeans150.i32.npy ]; do sleep 30; done
step $PY pipeline/cluster/monet_world.py v0 --workers 12
until [ -e $M/leaves-16.json ] && [ -e $M/leaves-18.json ]; do sleep 30; done
step $PY pipeline/cluster/monet_world.py v1 16 --workers 12
step $PY pipeline/cluster/monet_world.py v1 18 --workers 12
for w in world-monet-v0 world-monet-v1-leaf16 world-monet-v1-leaf18; do AUX_WORKERS=8 step $PY pipeline/world3d/build_monet_aux.py $w; done
echo "=== $(date -u +%H:%M:%S) MONET worlds done"
