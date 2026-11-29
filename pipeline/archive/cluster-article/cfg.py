"""Shared paths for the cluster-article extra statistics. CPU only, <= 12 threads.
Run with /data2/hunt-lab/cluster/venv/bin/python. Imports the cluster track's helpers read-only."""
import os
import sys
os.environ.setdefault('OMP_NUM_THREADS', '12')
os.environ.setdefault('NUMBA_NUM_THREADS', '12')
from pathlib import Path
sys.path.insert(0, '/home/enjalot/code/latent-hunt-lab/pipeline/cluster')
OUT_WORK = Path('/data2/hunt-lab/cluster-article/work')
OUT_STUDY = Path('/home/enjalot/code/latent-hunt-lab/studies/cluster-article')
SCALE = Path('/data2/hunt-lab/scale')
CLUSTER_WORK = Path('/data2/hunt-lab/cluster/work')
KS = (50, 75, 100, 150, 200, 300)
