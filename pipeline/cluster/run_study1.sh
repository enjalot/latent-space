#!/usr/bin/env bash
# Study 1/3 arms on BL 1.08M. Usage: run_study1.sh kmeans|evoc|leiden
set -uo pipefail
cd "$(dirname "$0")"
eval "$(python3 ../settings.py world3d env)"      # WORLD3D_* from configs/world3d.toml; WORLD3D_<KEY> in the environment wins
PY=$WORLD3D_PYTHON
case "${1:-kmeans}" in
kmeans)
  for k in 50 100 150 200 300; do
    for s in 1 2 3; do
      $PY -u methods.py emeans --k $k --seed $s --epochs 2
      $PY -u methods.py lloyd --k $k --seed $s --niter 25
    done
  done
  $PY -u methods.py emeans --k 150 --seed 1 --epochs 1
  $PY -u methods.py emeans --k 150 --seed 1 --epochs 5
  $PY -u methods.py emeans --k 150 --seed 1 --epochs 2 --d 96
  $PY -u methods.py emeans --k 150 --seed 1 --epochs 2 --d 1152
  $PY -u methods.py lloyd --k 150 --seed 1 --niter 25 --d 1152
  for s in 1 2 3; do $PY -u methods.py twolevel --seed $s --micro 4096; done
  ;;
evoc)
  export NUMBA_NUM_THREADS=10
  $PY -u methods.py evoc --seed 1
  $PY -u methods.py evoc --seed 2
  $PY -u methods.py evoc --seed 1 --approx 150
  ;;
leiden)
  $PY -u methods.py leiden --res 0.5,1,2,4,8
  ;;
esac
