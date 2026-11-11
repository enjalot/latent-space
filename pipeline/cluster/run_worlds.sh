#!/usr/bin/env bash
# Build world bundles. Usage: run_worlds.sh v1|alt
set -uo pipefail
cd "$(dirname "$0")"
PY=/data2/hunt-lab/cluster/venv/bin/python; W=/data2/hunt-lab/cluster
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
esac
