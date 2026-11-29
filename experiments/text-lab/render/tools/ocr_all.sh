#!/usr/bin/env bash
# The whole legibility measurement (about 25 minutes on 6 CPU threads): the base grid, then the legibility tricks.
#   base        13 techniques x 5 views x dark / light x 3 title sets x 6 sizes
#   busy-*      on the pictures ground, face-on and turned 60 degrees: nothing, halo, plate
#   dark-*      on the dark ground: weight +0.02 em, gamma 1.6
set -euo pipefail
cd "$(dirname "$0")"; source ~/.nvm/nvm.sh >/dev/null; P=/data2/hunt-lab/text/render/venv/bin/python
run() { node ocr-run.mjs capture "$1" "$2" && $P ocr_rectify.py "$2" && node ocr-run.mjs read "$2"; }
run '{}' base
run '{"views":["turn0","turn60"],"grounds":["busy"]}' busy-none
run '{"views":["turn0","turn60"],"grounds":["busy"],"halo":1}' busy-halo
run '{"views":["turn0","turn60"],"grounds":["busy"],"plate":1}' busy-plate
run '{"views":["turn0","turn60"],"grounds":["dark"],"weight":0.02}' dark-weight
run '{"views":["turn0","turn60"],"grounds":["dark"],"gamma":1.6}' dark-gamma
$P ocr_score.py base busy-none busy-halo busy-plate dark-weight dark-gamma
