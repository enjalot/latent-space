#!/bin/bash
# waits for the full-pool OpenAlex projection (unit huntlab-scale-oa24m), then refreshes derived outputs
set -e
cd "$(dirname "$0")"
eval "$(python3 ../settings.py world3d env)"      # WORLD3D_* from configs/world3d.toml; WORLD3D_<KEY> in the environment wins
PY=$WORLD3D_BASEMAP/.venv/bin/python
while systemctl --user is-active -q huntlab-scale-oa24m; do sleep 20; done
test -f $WORLD3D_SCALE/openalex-24m/coords3d.f32.npy
$PY openalex_tight.py
$PY occupancy.py
$PY previews.py
chmod -R a+rX $WORLD3D_SCALE
echo POST_DONE
