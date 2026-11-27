#!/bin/bash
# leaf-size sweep (numbers only, no bundle written): stats/<dataset>-leaf<size>.json
cd "$(dirname "$0")"; for L in 350 100 75 50; do /data2/hunt-lab/cluster/venv/bin/python -u text_world.py ${1:-openalex} none --leaf $L --stats-only --workers 8 || exit 1; done
