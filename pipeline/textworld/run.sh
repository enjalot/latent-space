#!/bin/bash
# run.sh <unit-suffix> <script.py> [args...]: one step as a systemd user unit (8 threads, 24 GB cap), log under worlds/logs/
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; L=/data2/hunt-lab/text/worlds/logs; mkdir -p $L; name=$1; shift
systemctl --user reset-failed huntlab-textworld-$name 2>/dev/null || true
systemd-run --user --unit=huntlab-textworld-$name -p MemoryMax=24G --working-directory="$HERE" \
  --setenv=OMP_NUM_THREADS=8 --setenv=OPENBLAS_NUM_THREADS=8 --setenv=MKL_NUM_THREADS=8 --setenv=NUMEXPR_NUM_THREADS=8 \
  bash -c "/data2/hunt-lab/cluster/venv/bin/python -u $* > $L/$name.log 2>&1"
