"""CPU inference of the existing OpenAlex 12M-trained 3D parametric-UMAP head over candidate-pool rows.
Reuses the trained model (no fitting). usage: project_openalex.py START END OUTFILE"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import sys, time, json
import numpy as np, torch
sys.path.insert(0, str(CFG.basemap))
from basemap.pumap.parametric_umap.models.mlp import ResidualBottleneckMLP

B = f'{CFG.openalex}/'
FIT = B + 'training/uniform-12000000/native-3d/'
start, end, out = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
torch.set_num_threads(12)
assert not torch.cuda.is_available()
model = ResidualBottleneckMLP(768, 2048, 8, num_layers=3, neck_fraction=.75)
model.proj_out = torch.nn.Linear(2048, 3)
saved = torch.load(FIT + 'model.pt', map_location='cpu', weights_only=False)
model.load_state_dict(saved['model']); model.eval()
store = np.load(B + 'candidate-pool/embeddings.f16.npy', mmap_mode='r')

def project(block):
    x = np.array(block, dtype=np.float32)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    x = x.astype(np.float16).astype(np.float32)   # same input quantisation as training / fp32 projection
    with torch.inference_mode():
        return model(torch.from_numpy(x)).numpy()

ref = np.load(B + 'training/uniform-12000000/native-3d-fp32-projection/evaluation.f32.npy', mmap_mode='r')
err = float(np.abs(project(store[:4096]) - ref[:4096]).max())
print('max abs error vs saved fp32 evaluation projection (first 4096 rows):', err, flush=True)
assert err < 1e-2
z = np.lib.format.open_memmap(out + '.tmp.npy', mode='w+', dtype='<f4', shape=(end - start, 3))
t0 = time.time(); step = 16384
for i, s in enumerate(range(start, end, step)):
    e = min(s + step, end)
    z[s - start:e - start] = project(store[s:e])
    if i % 50 == 0:
        done = e - start; rate = done / (time.time() - t0)
        print(f'{done}/{end-start} rows {rate:.0f} rows/s eta {(end-start-done)/rate/60:.1f} min', flush=True)
assert np.isfinite(z).all()
z.flush(); del z
import os; os.replace(out + '.tmp.npy', out)
json.dump({'reused_model': FIT + 'model.pt', 'start': start, 'end': end, 'max_abs_err_vs_saved_eval': err, 'wall_s': time.time() - t0}, open(out + '.json', 'w'))
print('done', time.time() - t0, flush=True)
