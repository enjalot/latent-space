#!/bin/bash
# leaf-size sweep (numbers only, no bundle written): stats/<dataset>-leaf<size>.json
# Interpreter: TEXT_PYTHON, else `python` in configs/text.toml (pipeline/settings.py text env).
cd "$(dirname "$0")"; eval "$(python3 ../settings.py text env)"
for L in 350 100 75 50; do $TEXT_PYTHON -u text_world.py ${1:-openalex} none --leaf $L --stats-only --workers 8 || exit 1; done
