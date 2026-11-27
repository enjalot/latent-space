#!/bin/bash
# build_world.sh <dataset> <bundle> <leaf size>: interiors + top.json, shells (the prototype's own builders), spaced layout.
set -eo pipefail
cd "$(dirname "$0")"; PY=/data2/hunt-lab/cluster/venv/bin/python; W=/data2/hunt-lab/text/worlds
OMP_NUM_THREADS=1 $PY -u text_world.py $1 $2 --leaf $3 --workers 8
OMP_NUM_THREADS=4 $PY -u shells.py $2
source ~/.nvm/nvm.sh; node layout.mjs $2
$PY -u sizes.py $2
chmod -R a+rX $W/$2 $W/proto-aux
echo DONE $2
