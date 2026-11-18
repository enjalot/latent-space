#!/usr/bin/env bash
# world-v2-cleiden65k: Leiden over the 65,536 layer centroids (leiden_sweep.py arm layer65536, seed 1), refined interiors.
set -uo pipefail
cd "$(dirname "$0")"
PY=/data2/hunt-lab/cluster/venv/bin/python; W=/data2/hunt-lab/cluster; A=cleiden_f65536_k150_s1; B=world-v2-cleiden65k
OMP_NUM_THREADS=2 $PY -u sheets.py $A
OMP_NUM_THREADS=4 $PY -u layout.py $A --fills 0.08
HUNT_REFINE_EPOCHS=200 HUNT_GLOBAL_COORDS=$W/work/layer/k65536/mean-old.coords3d.f32.npy $PY -u interior.py $A --world $W/$B --workers 6 --coords refine --tag=-refine-e200
OMP_NUM_THREADS=4 $PY -u bundle.py $A --world $W/$B --layout umap-relaxed --interiors-tag=-refine-e200 --method "Leiden (CPM) over 65,536 e-means centroids, balanced; interiors = global positions refined by a 200-epoch UMAP per container"
cd ../../proto/cluster
$PY -u build_aux.py; $PY -u build_map.py $B; $PY -u build_shapes.py $B; $PY -u build_faces.py $B
chmod -R a+rX $W/$B $W/proto-aux
cd ../../pipeline/naming
$PY bundle_labels.py $B && $PY sample.py --labels /data2/hunt-lab/naming/labels/$B.i32.npy --run bl-$B \
  && $PY caption.py --run bl-$B --model anthropic/claude-haiku-5.5 --tag anthropic_claude-haiku-5.5 \
  && $PY name.py --run bl-$B --captions anthropic_claude-haiku-5.5 --model anthropic/claude-haiku-5.5 && $PY publish.py $B
chmod -R a+rX $W/proto-aux /data2/hunt-lab/naming
echo DONE
