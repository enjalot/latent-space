"""thumb-atlas builder: rows -> mosaic atlas (WebP, optional KTX2/ETC1S) + JSON index.

An atlas is a uniform grid of square *blocks* (block_px). A block is one mosaic: n x n
thumbnails of cell_px = block_px // n. A container owns `faces` consecutive blocks
(1 = same mosaic on every face, 6 = +x,-x,+y,-y,+z,-z). Block b sits at column b % cols,
row b // cols, origin top-left. The JS loader (visualizer/world3d/shared/thumb-atlas.js) turns a
container index into UV rects from {width,height,blockPx,cols,faces} alone.

Library:  build_atlas(reader, containers, out_stem, n=4, block_px=256, faces=1)
CLI:      python thumb_atlas.py spec.json out_stem   (spec: {"n":4,"block_px":256,"faces":1,
          "containers":[{"id":"a","rows":[[r,...n*n rows] x faces]}, ...]})
`reader.square(row, px)` must return a PIL RGB image (see bl_data.ThumbReader).
"""
import json, math, subprocess, shutil, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from PIL import Image

BG = (18, 22, 34)


def _pot(v):
    return 1 << max(0, math.ceil(math.log2(max(1, v))))


def build_atlas(reader, containers, out_stem, n=4, block_px=256, faces=1, quality=80, ktx2=False, max_size=4096, threads=12):
    """containers: [{'id': str, 'rows': [list of rows per face]}]. Short row lists are tiled (repeated) to fill n*n."""
    out_stem = Path(out_stem)
    out_stem.parent.mkdir(parents=True, exist_ok=True)
    cell = block_px // n
    blocks = len(containers) * faces
    cols = min(max_size // block_px, _pot(math.ceil(math.sqrt(blocks))))
    rows_needed = math.ceil(blocks / cols)
    width, height = cols * block_px, _pot(rows_needed * block_px)
    assert height <= max_size, f'{blocks} blocks of {block_px}px do not fit in {max_size}^2'
    jobs = []
    for ci, c in enumerate(containers):
        assert len(c['rows']) == faces, (c['id'], len(c['rows']), faces)
        for f, rows in enumerate(c['rows']):
            rows = list(rows)
            if not rows:
                continue
            b = ci * faces + f
            for k in range(n * n):
                jobs.append((b, k, int(rows[k % len(rows)])))
    canvas = np.zeros((height, width, 3), np.uint8)
    canvas[:] = BG

    def work(job):
        b, k, row = job
        im = np.asarray(reader.square(row, cell))
        x = (b % cols) * block_px + (k % n) * cell
        y = (b // cols) * block_px + (k // n) * cell
        canvas[y:y + cell, x:x + cell] = im

    with ThreadPoolExecutor(threads) as pool:
        list(pool.map(work, jobs, chunksize=64))
    colors = []
    for ci in range(len(containers)):
        acc = np.zeros(3)
        for f in range(faces):
            b = ci * faces + f
            x, y = (b % cols) * block_px, (b // cols) * block_px
            acc += canvas[y:y + block_px, x:x + block_px].reshape(-1, 3).mean(0)
        colors.append([round(float(v) / faces / 255, 3) for v in acc])
    image = Image.fromarray(canvas)
    webp = out_stem.with_suffix('.webp')
    image.save(webp, 'WEBP', quality=quality, method=5)
    index = {
        'image': webp.name, 'width': width, 'height': height, 'blockPx': block_px, 'cols': cols,
        'n': n, 'cellPx': cell, 'faces': faces, 'ids': [str(c['id']) for c in containers], 'colors': colors,
        'bytes': {'webp': webp.stat().st_size},
        'gpuBytes': {'rgba8_mips': int(width * height * 4 * 4 / 3), 'etc2_mips': int(width * height / 2 * 4 / 3)},
    }
    if ktx2 and shutil.which('basisu'):
        with tempfile.TemporaryDirectory(dir=out_stem.parent) as tmp:
            png = Path(tmp) / (out_stem.name + '.png')
            image.save(png)
            subprocess.run(['basisu', '-ktx2', '-mipmap', '-q', '128', '-output_path', tmp, str(png)], check=True, stdout=subprocess.DEVNULL)
            shutil.move(str(png.with_suffix('.ktx2')), out_stem.with_suffix('.ktx2'))
        index['ktx2'] = out_stem.with_suffix('.ktx2').name
        index['bytes']['ktx2'] = out_stem.with_suffix('.ktx2').stat().st_size
    out_stem.with_suffix('.json').write_text(json.dumps(index, separators=(',', ':')))
    return index


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).parent))
    from bl_data import ThumbReader
    spec = json.loads(Path(sys.argv[1]).read_text())
    idx = build_atlas(ThumbReader(), spec['containers'], sys.argv[2], n=spec.get('n', 4), block_px=spec.get('block_px', 256),
                      faces=spec.get('faces', 1), ktx2=spec.get('ktx2', False))
    print(json.dumps({k: idx[k] for k in ('width', 'height', 'cols', 'bytes')}))
