#!/usr/bin/env bash
# world-v3-voronoi: British Library cut along the map (bl_voronoi.py), refined interiors, current shells, 128 pictures, names.
set -uo pipefail
cd "$(dirname "$0")"
eval "$(python3 ../settings.py world3d env)"      # WORLD3D_* from configs/world3d.toml; WORLD3D_<KEY> in the environment wins
PY=$WORLD3D_PYTHON; W=$WORLD3D_CLUSTER; A=voronoi_k150_s1; B=world-v3-voronoi
step() { echo "=== $(date -u +%H:%M:%S) $*"; "$@" || { echo "FAILED: $*"; exit 1; }; }
OMP_NUM_THREADS=2 step $PY -u sheets.py $A
OMP_NUM_THREADS=4 step $PY -u layout.py $A --fills 0.08
HUNT_REFINE_EPOCHS=200 HUNT_GLOBAL_COORDS="${HUNT_GLOBAL_COORDS:-$W/work/layer/k65536/mean-old.coords3d.f32.npy}" step $PY -u interior.py $A --world $W/$B --workers 6 --coords refine --tag=-refine-e200
OMP_NUM_THREADS=4 step $PY -u bundle.py $A --world $W/$B --layout umap-relaxed --interiors-tag=-refine-e200 --method "Map-aligned (Voronoi) cut: k-means on the images' positions in the 3D map, balanced; interiors = global positions refined by a 200-epoch UMAP per cluster"
cd ../world3d
step $PY -u build_aux.py $B; step $PY -u build_map.py $B; step $PY -u build_shapes.py $B; step $PY -u build_faces.py $B; step $PY -u build_hull.py $B; step $PY -u build_faces2.py bl $B; step $PY -u ../../experiments/explainers/build_members.py $B
chmod -R a+rX $W/$B $W/proto-aux
cd ../naming
step $PY bundle_labels.py $B
step $PY sample.py --labels $WORLD3D_NAMING/labels/$B.i32.npy --run bl-$B
step $PY caption.py --run bl-$B --model anthropic/claude-haiku-5.5 --tag anthropic_claude-haiku-5.5
step $PY name.py --run bl-$B --captions anthropic_claude-haiku-5.5 --model anthropic/claude-haiku-5.5
step $PY publish.py $B
chmod -R a+rX $W/proto-aux $WORLD3D_NAMING
echo "=== $(date -u +%H:%M:%S) DONE"
