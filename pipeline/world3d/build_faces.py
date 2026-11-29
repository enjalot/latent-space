"""Sidecar: one atlas of voxel-face pictures per bundle, so a cluster shows the same 64 images far and near.

  <cluster>/proto-aux/faces/<bundle>/faces.webp   grid of cells, cell i = cluster i (top.json order):
        the cluster's own 8x8 mosaic (mosaic/<id>.webp, 512 px, 64 images) scaled down to cellPx
  <cluster>/proto-aux/faces/<bundle>/faces.json   { cellPx, cols, tiles: 8, width, height, bytes }

Near a cluster the prototype swaps in the 512 px mosaic itself: the same images in the same places, twice as sharp.
Usage: <python> build_faces.py
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import sys, json, math
from pathlib import Path
from PIL import Image

ROOT = CFG.cluster; OUT = ROOT / 'proto-aux' / 'faces'
BUNDLES = sys.argv[1:] or ['world-v1', 'world-v1-leiden', 'world-v1-alt', 'world-v1-cleiden', 'world-v1-cleiden-umap', 'world-v1-cleiden-blend', 'world-v1-cleiden-refine', 'world-v2-cleiden65k']   # name bundles on the command line to build only those
for bundle in BUNDLES:
    top = json.loads((ROOT / bundle / 'top.json').read_text()); cs = top['clusters']
    cols = math.ceil(math.sqrt(len(cs))); cell = min(256, 4096 // cols // 8 * 8); rows = math.ceil(len(cs) / cols)
    sheet = Image.new('RGB', (cols * cell, rows * cell), (20, 16, 14))
    for i, c in enumerate(cs):
        im = Image.open(ROOT / bundle / c['mosaic']).convert('RGB').resize((cell, cell), Image.LANCZOS)
        sheet.paste(im, ((i % cols) * cell, (i // cols) * cell))
    out = OUT / bundle; out.mkdir(parents=True, exist_ok=True)
    sheet.save(out / 'faces.webp', quality=82, method=5)
    b = (out / 'faces.webp').stat().st_size
    (out / 'faces.json').write_text(json.dumps(dict(cellPx=cell, cols=cols, tiles=8, width=sheet.width, height=sheet.height, bytes=b)))
    print(bundle, len(cs), 'clusters', f'{cell}px cells ({cell // 8}px per image)', sheet.size, f'{b / 1e6:.2f} MB')
