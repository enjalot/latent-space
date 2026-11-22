"""Tiles for the hunt tiles plan (latent-labs/guides/plan-hunt-tiles-three-tiers-20261122.md, steps 3, 4 and 6): far / mid /
near rings of pictures for a flat world, per delivery tier, as KTX2.

  python build_tiles.py <tier> [--world world-monet-v1-leaf16-flat] [--out world-monet-v1-leaf16-tiles] [--workers 8]

Writes /data2/hunt-lab/cluster/proto-aux/tiles/<out>/<tier>/:
  manifest.json       { tier, format, slot[cluster index] -> atlas block, far{...}, mid{..., pages[]}, near{...} }
  far.ktx2            one picture per cluster (32 px), every cluster in one small atlas (the far ring)
  mid-<p>.ktx2        the mid ring: a horizontal strip of the full mid atlas (blocks of cells x cells pictures), clusters in
                      spatial (Morton) order of their map position so a strip is roughly a region; the page streams into the
                      client's one mid atlas at its row offset (block-aligned for the copied mip levels)
  near/<slot>.ktx2    the near ring: one cluster's own block of near x near pictures
Pictures per cluster: its 64 mosaic pictures first, then its leaves' pictures (largest leaves first), repeated if short.
Thumbnails: the 256 px MONET store (pool rows), centre-cropped, Lanczos. KTX2 by basisu (Basis Universal 2.50):
ETC1S q 255 for anything downloaded; UASTC for the desktop bundle's mid atlas (local files).
"""
import argparse, json, math, os, subprocess, sys, tempfile, time
from multiprocessing import get_context
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE.parent.parent / 'pipeline' / 'cluster'))
ROOT = Path('/data2/hunt-lab/cluster'); AUX = ROOT / 'proto-aux'
TIERS = {
    #          far px, mid cells, mid px, rows per page, near cells, near px, mid codec, near codec
    'web':     dict(far=32, mid=5, midpx=32, rows=6, near=12, nearpx=48, midc='etc1s', nearc='etc1s', maxtex=8192),
    'desktop': dict(far=32, mid=11, midpx=32, rows=4, near=16, nearpx=64, midc='uastc', nearc='etc1s', maxtex=16384),
    'mobile':  dict(far=32, mid=4, midpx=32, rows=8, near=8, nearpx=64, midc='etc1s', nearc='etc1s', maxtex=4096),
}


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def basisu(png, out, codec, threads=1):
    args = ['nice', '-n', '10', '/home/enjalot/.local/bin/basisu', str(png), '-mipmap', '-output_file', str(out)] + (['-no_multithreading'] if threads == 1 else ['-max_threads', str(threads)])
    args += ['-etc1s', '-q', '255', '-comp_level', '2'] if codec == 'etc1s' else ['-uastc', '-uastc_level', '1', '-uastc_rdo_l', '1.0']
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0 or not Path(out).exists():
        raise RuntimeError(f'basisu failed for {png}: {r.stdout[-400:]} {r.stderr[-400:]}')


def morton(p, bits=10):
    q = np.clip((p - p.min(0)) / np.maximum(np.ptp(p, 0), 1e-9) * (2 ** bits - 1), 0, 2 ** bits - 1).astype(np.int64); code = np.zeros(len(p), np.int64)
    for b in range(bits):
        for d in range(3):
            code |= ((q[:, d] >> b) & 1) << (3 * b + d)
    return code


_W = {}


def rows_of(world, c, need):
    """Up to `need` pictures (pool rows) for a cluster: mosaic rows, then its leaves' pictures, largest leaves first."""
    out = list(dict.fromkeys(int(r) for r in c.get('mosaicRows', [])))
    if c.get('subworld') or not (ROOT / world / c['interior']['bin']).exists():   # a container: only its mosaic (its sub-containers' best pictures)
        while len(out) < need:
            out += out[:need - len(out)]
        return out[:need]
    meta = json.loads((ROOT / world / c['interior']['meta']).read_text()); n = meta['count']
    rr = np.fromfile(ROOT / world / c['interior']['bin'], dtype='<u4', count=n)
    seen = set(out)
    for l in sorted(meta['leaves'], key=lambda l: -l['count']):
        for i in l['sample']:
            r = int(rr[i])
            if r not in seen:
                seen.add(r); out.append(r)
        if len(out) >= need:
            break
    if not out:
        out = [int(rr[0])]
    while len(out) < need:
        out += out[:need - len(out)]
    return out[:need]


def block(images, cells, px):
    from PIL import Image
    b = Image.new('RGB', (cells * px, cells * px))
    for i, im in enumerate(images[:cells * cells]):
        b.paste(im if im.size == (px, px) else im.resize((px, px), Image.Resampling.LANCZOS), ((i % cells) * px, (i // cells) * px))
    return b


def work(job):
    """One cluster: its far picture, mid block and near file."""
    import monet_world as mw
    world, ci, c, slot, spec, outdir = job; t = spec
    need = max(t['mid'] ** 2, t['near'] ** 2); rows = rows_of(world, c, need); big = max(t['nearpx'], t['midpx'], t['far'])
    cache = {}
    def img(r):
        if r not in cache:
            cache[r] = mw.thumbs().image(r, big)
        return cache[r]
    far = np.asarray(img(rows[0]).resize((t['far'], t['far'])))
    mid = np.asarray(block([img(r) for r in rows[:t['mid'] ** 2]], t['mid'], t['midpx']))
    nb = block([img(r) for r in rows[:t['near'] ** 2]], t['near'], t['nearpx'])
    nd = Path(outdir) / 'near'; nd.mkdir(parents=True, exist_ok=True); out = nd / f'{slot}.ktx2'
    if not out.exists():
        with tempfile.TemporaryDirectory(dir='/data2/hunt-lab/cluster/work/tiles') as td:
            png = Path(td) / f'{slot}.png'; nb.save(png); basisu(png, out, t['nearc'])
    return ci, slot, far, mid, out.stat().st_size


def build(tier, world, outname, workers):
    t = TIERS[tier]; out = AUX / 'tiles' / outname / tier; out.mkdir(parents=True, exist_ok=True); t0 = time.monotonic()
    top = json.loads((ROOT / world / 'top.json').read_text()); cs = top['clusters']; n = len(cs)
    pos = np.array([c['pos'] for c in cs], float); order = np.argsort(morton(pos), kind='stable'); slot = np.empty(n, np.int64); slot[order] = np.arange(n)
    bpx = t['mid'] * t['midpx']; cols = min(int(math.ceil(math.sqrt(n))), t['maxtex'] // bpx); rows_ = int(math.ceil(n / cols))
    W, H = cols * bpx, rows_ * bpx; assert W <= t['maxtex'] and H <= t['maxtex'], (W, H)
    fcols = int(math.ceil(math.sqrt(n))); frows = int(math.ceil(n / fcols))
    from PIL import Image
    midimg = Image.new('RGB', (W, H)); farimg = Image.new('RGB', (fcols * t['far'], frows * t['far'])); nearbytes = 0
    jobs = [(world, i, cs[i], int(slot[i]), t, str(out)) for i in range(n)]
    with get_context('fork').Pool(workers) as pool:
        for k, (ci, s, far, mid, nb) in enumerate(pool.imap_unordered(work, jobs, chunksize=4)):
            midimg.paste(Image.fromarray(mid), ((s % cols) * bpx, (s // cols) * bpx)); farimg.paste(Image.fromarray(far), ((s % fcols) * t['far'], (s // fcols) * t['far'])); nearbytes += nb
            if k % 200 == 0:
                log(tier, 'clusters', k, '/', n, round(time.monotonic() - t0), 's')
    with tempfile.TemporaryDirectory(dir='/data2/hunt-lab/cluster/work/tiles') as td:
        farimg.save(Path(td) / 'far.png'); basisu(Path(td) / 'far.png', out / 'far.ktx2', 'etc1s')
        # mid pages: strips of `rows` block rows; copied mip levels are those where every strip offset stays 4-px aligned
        sh = t['rows'] * bpx; levels = 0
        while levels < 12 and sh % (4 << levels) == 0 and W % (4 << levels) == 0 and bpx >> levels >= 4:
            levels += 1
        pages = []
        for p, y in enumerate(range(0, H, sh)):
            h = min(sh, H - y); png = Path(td) / f'mid-{p}.png'; midimg.crop((0, y, W, y + h)).save(png); basisu(png, out / f'mid-{p}.ktx2', t['midc'], threads=4)
            pages.append(dict(file=f'mid-{p}.ktx2', y=y, h=h, bytes=(out / f'mid-{p}.ktx2').stat().st_size, blocks=[(y // bpx) * cols, min(n, ((y + h) // bpx) * cols)]))
            log(tier, 'page', p, pages[-1]['bytes'])
    man = dict(tier=tier, world=world, bundle=outname, clusters=n, format='ktx2', codec=dict(mid=t['midc'], near=t['nearc'], far='etc1s'), maxTexture=t['maxtex'],
               slot=slot.tolist(), far=dict(file='far.ktx2', cols=fcols, blockPx=t['far'], cells=1, width=fcols * t['far'], height=frows * t['far'], bytes=(out / 'far.ktx2').stat().st_size),
               mid=dict(cols=cols, blockPx=bpx, cells=t['mid'], tilePx=t['midpx'], width=W, height=H, levels=levels, pages=pages, bytes=int(sum(p['bytes'] for p in pages))),
               near=dict(pattern='near/{slot}.ktx2', cells=t['near'], tilePx=t['nearpx'], blockPx=t['near'] * t['nearpx'], bytes=nearbytes),
               pictures='per cluster: mosaic rows, then its leaves\' pictures (largest leaves first); 256 px MONET thumbnails, centre crop, Lanczos',
               seconds=round(time.monotonic() - t0))
    (out / 'manifest.json').write_text(json.dumps(man, separators=(',', ':'))); log(tier, 'done', {k: man[k] for k in ('clusters', 'seconds')}, 'mid', man['mid']['bytes'], 'near', nearbytes, 'far', man['far']['bytes'])


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('tier'); ap.add_argument('--world', default='world-monet-v1-leaf16-flat'); ap.add_argument('--out', default='world-monet-v1-leaf16-tiles'); ap.add_argument('--workers', type=int, default=8)
    a = ap.parse_args(); build(a.tier, a.world, a.out, a.workers)
