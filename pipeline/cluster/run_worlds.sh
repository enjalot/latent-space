#!/usr/bin/env bash
# Build world bundles. Usage: run_worlds.sh v1|alt|cleiden|cleiden-variants
set -uo pipefail
cd "$(dirname "$0")"
eval "$(python3 ../settings.py world3d env)"      # WORLD3D_* from configs/world3d.toml; WORLD3D_<KEY> in the environment wins
PY=$WORLD3D_PYTHON; W=$WORLD3D_CLUSTER
case "$1" in
v1)
  OMP_NUM_THREADS=4 $PY -u layout.py emeans_k150_e2_s1
  until [ -f ../../studies/cluster/interiors-emeans_k150_e2_s1.json ]; do sleep 5; done
  OMP_NUM_THREADS=2 $PY -u bundle.py emeans_k150_e2_s1 --world $W/world-v1 --layout centroid-umap --method "e-means k=150, 2 epochs, spherical, PCA-128"
  ;;
alt)
  A=evoc_s1_L4__motes
  OMP_NUM_THREADS=2 $PY -u sheets.py $A
  OMP_NUM_THREADS=4 $PY -u layout.py $A --fills 0.08
  $PY -u interior.py $A --world $W/world-v1-alt --workers 8
  OMP_NUM_THREADS=2 $PY -u bundle.py $A --world $W/world-v1-alt --layout centroid-umap --motes-from 126 --method "EVoC layer 4 (126 clusters) + confident reassignment + 200 wilderness motes"
  ;;
cleiden)
  # Leiden over 2,048 fine centroids (F4 recipe), interiors = members' global BL positions, rescaled
  A=cleiden_f2048_k150_s1
  [ -f $W/work/labels/$A.i32.npy ] || $PY -u centroid_leiden.py --fine 2048 --target 150 --seed 1
  OMP_NUM_THREADS=2 $PY -u sheets.py $A
  OMP_NUM_THREADS=4 $PY -u layout.py $A --fills 0.08
  $PY -u interior.py $A --world $W/world-v1-cleiden --workers 8 --coords global
  # same containers, fresh UMAP interiors, numbers only (paired comparison; no atlas, scratch dir)
  $PY -u interior.py $A --world $W/work/scratch-cleiden-umap --workers 8 --coords umap --no-atlas --tag=-umap
  OMP_NUM_THREADS=2 $PY -u bundle.py $A --world $W/world-v1-cleiden --layout umap-relaxed --method "Leiden (CPM) over 2,048 e-means centroids, balanced; interiors = global BL positions rescaled"
  ;;
cleiden-variants)
  # same 153 containers and top level as world-v1-cleiden; only the interiors differ
  A=cleiden_f2048_k150_s1
  $PY -u interior.py $A --world $W/world-v1-cleiden-umap --workers 8 --coords umap --tag=-umap
  OMP_NUM_THREADS=4 $PY -u bundle.py $A --world $W/world-v1-cleiden-umap --layout umap-relaxed --interiors-tag=-umap --method "Leiden over 2,048 centroids; interiors = fresh 3D UMAP per container"
  HUNT_GLOBAL_COORDS=$W/work/layer/k65536/mean-old.coords3d.f32.npy $PY -u interior.py $A --world $W/world-v1-cleiden-blend --workers 8 --coords global --blend 0.5 --tag=-layer-mean-old-blend05
  OMP_NUM_THREADS=4 $PY -u bundle.py $A --world $W/world-v1-cleiden-blend --layout umap-relaxed --interiors-tag=-layer-mean-old-blend05 --method "Leiden over 2,048 centroids; interiors = centroid-layer global positions, blended half-way to equal mass"
  # second stage: 200-epoch UMAP per container started from the global positions
  HUNT_REFINE_EPOCHS=200 HUNT_GLOBAL_COORDS=$W/work/layer/k65536/mean-old.coords3d.f32.npy $PY -u interior.py $A --world $W/world-v1-cleiden-refine --workers 8 --coords refine --tag=-refine-e200
  OMP_NUM_THREADS=4 $PY -u bundle.py $A --world $W/world-v1-cleiden-refine --layout umap-relaxed --interiors-tag=-refine-e200 --method "Leiden over 2,048 centroids; interiors = global positions refined by a 200-epoch UMAP per container"
  ;;
esac
