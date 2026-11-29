#!/bin/bash
# build_world.sh <dataset> <bundle> <leaf size>: interiors + top.json, shells (the prototype's own builders), spaced layout.
# Interpreter, worlds root and nvm: TEXT_PYTHON / TEXT_WORLDS / TEXT_NVM, else configs/text.toml (pipeline/settings.py text env).
set -eo pipefail
cd "$(dirname "$0")"; eval "$(python3 ../settings.py text env)"; PY=$TEXT_PYTHON; W=$TEXT_WORLDS
OMP_NUM_THREADS=1 $PY -u text_world.py $1 $2 --leaf $3 --workers 8
OMP_NUM_THREADS=4 $PY -u shells.py $2
source "$TEXT_NVM"; node layout.mjs $2
$PY -u sizes.py $2
chmod -R a+rX $W/$2 $W/proto-aux
echo DONE $2
