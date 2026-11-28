#!/bin/bash
# CPU chain of the base world after base.py rows: rooms, names, scale, layout, bundle, family names, measures, CPU score.
# STEPS="leaf.py base|world.py bundle-base" ./run_base.sh   runs a subset (each step is a "<script> <command>" pair).
set -euo pipefail
cd "$(dirname "$0")"; PY=/data2/latent-basemap-research/ruler-20261109/env/oct/bin/python
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-16}
STEPS=${STEPS:-"base.py rooms|leaf.py names|leaf.py scale|leaf.py base|world.py bundle-base|famnames.py|world.py measure-base|base.py score-cpu"}
IFS='|' read -ra SS <<< "$STEPS"
for step in "${SS[@]}"; do
  echo "=== $step $(date -u +%T)"; $PY $step
done
echo "=== done $(date -u +%T)"
