#!/bin/bash
# waits for the full-pool OpenAlex projection (unit huntlab-scale-oa24m), then refreshes derived outputs
set -e
PY=~/code/latent-basemap/.venv/bin/python
while systemctl --user is-active -q huntlab-scale-oa24m; do sleep 20; done
test -f /data2/hunt-lab/scale/openalex-24m/coords3d.f32.npy
$PY openalex_tight.py
$PY occupancy.py
$PY previews.py
chmod -R a+rX /data2/hunt-lab/scale
echo POST_DONE
