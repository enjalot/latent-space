#!/bin/bash
# GPU lane after the BL embedding: surgery steps 1-5 (vectors exist), then the remaining embeddings, then steps 6-9,
# display clusters, truth and scores. Every step is resumable; each takes the GPU lease itself.
set -euo pipefail
cd "$(dirname "$0")"; PY=/data2/latent-basemap-research/ruler-20261109/env/oct/bin/python
export HF_HOME=/data/hf OMP_NUM_THREADS=${OMP_NUM_THREADS:-8}
w() { echo "=== $* $(date -u +%T)"; }
while systemctl --user is-active --quiet world104-embed-bl; do sleep 30; done
w assemble 1; $PY adds.py assemble bl rxrx1 nct_crc rxrx3 prelinger
until [ -f /data2/hunt-lab/hexmap/world104/work/base/rooms.npz ]; do sleep 30; done
w surgery 1-5; W104_STOP=5 $PY surgery.py run
w embed gq; $PY adds.py embed gz2 quickdraw nih_cxr
w assemble 2; $PY adds.py assemble gz2 quickdraw nih_cxr
w embed places; $PY adds.py embed places365
w assemble 3; $PY adds.py assemble places365
w surgery 6-9; $PY surgery.py run
w rooms; $PY surgery.py rooms
w truth; $PY surgery.py truth
w score; $PY surgery.py score
w base score gpu; $PY base.py score
w done
