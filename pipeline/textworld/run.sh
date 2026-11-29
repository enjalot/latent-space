#!/bin/bash
# run.sh <unit-suffix> <script.py> [args...]: one step as a systemd user unit (8 threads, 24 GB cap), log under worlds/logs/
# Interpreter and worlds root: TEXT_PYTHON / TEXT_WORLDS, else configs/text.toml (pipeline/settings.py text env);
# every resolved TEXT_* value is passed into the unit, so environment overrides reach the step.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; eval "$(python3 "$HERE/../settings.py" text env)"
L=$TEXT_WORLDS/logs; mkdir -p $L; name=$1; shift
envs=(); for v in $(compgen -e | grep '^TEXT_'); do envs+=("--setenv=$v=${!v}"); done
systemctl --user reset-failed huntlab-textworld-$name 2>/dev/null || true
systemd-run --user --unit=huntlab-textworld-$name -p MemoryMax=24G --working-directory="$HERE" \
  --setenv=OMP_NUM_THREADS=8 --setenv=OPENBLAS_NUM_THREADS=8 --setenv=MKL_NUM_THREADS=8 --setenv=NUMEXPR_NUM_THREADS=8 "${envs[@]}" \
  bash -c "$TEXT_PYTHON -u $* > $L/$name.log 2>&1"
