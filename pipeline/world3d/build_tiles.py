"""Tiles for the hunt tiles plan (latent-labs/guides/plan-hunt-tiles-three-tiers-20261122.md, steps 3, 4 and 6): colour / far / mid /
near rings of pictures for a flat world, per delivery tier, as KTX2.

  python build_tiles.py <tier> [--world world-monet-v1-leaf16-flat] [--out world-monet-v1-leaf16-tiles] [--workers 8]

Writes <cluster>/proto-aux/tiles/<out>/<tier>/:
  manifest.json       { tier, format, slot[cluster index] -> atlas block, far{...}, mid{..., pages[]}, near{...} }
  colour.png          the colour ring: one texel per mid picture (its mean colour), same layout as the mid atlas; what a
                      distant cluster's faces show until its pictures are near enough to matter
  far.ktx2            one picture per cluster (32 px), every cluster in one small atlas (the far ring)
  mid-<p>.ktx2        the mid ring: a horizontal strip of the full mid atlas (blocks of cells x cells pictures), clusters in
                      spatial (Morton) order of their map position so a strip is roughly a region; the page streams into the
                      client's one mid atlas at its row offset (block-aligned for the copied mip levels)
  near/<slot>.ktx2    the near ring: one cluster's own block of near x near pictures
Pictures per cluster: its 64 mosaic pictures first, then its leaves' pictures (largest leaves first), repeated if short.
Thumbnails: the 256 px MONET store (pool rows), centre-cropped, Lanczos. KTX2 by basisu (Basis Universal 2.50):
ETC1S q 255 for anything downloaded; UASTC for the desktop bundle's mid atlas (local files).
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import argparse, io, json, math, os, subprocess, sys, tempfile, time
from multiprocessing import get_context
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE.parent.parent / 'pipeline' / 'cluster'))
ROOT = CFG.cluster; AUX = ROOT / 'proto-aux'
TIERS = {
    #          far px, mid cells, mid px, rows per page, near cells, near px, mid codec, near codec
    # mid cells == near cells, always: a face shows picture (its number mod cells^2) of whichever ring is drawn, so the
    # rings must hold the same pictures in the same places or every face changes picture as a cluster nears (2026-11-22)
    # 2026-11-24 (owner): four times the pictures at half the size, distinct over clear. Was web 8 x 8 at 32 / 72 px, mobile 6 x 6 at 24 / 80 px.
    'web':     dict(far=32, mid=16, midpx=16, rows=4, near=16, nearpx=36, midc='etc1s', nearc='etc1s', maxtex=8192),
    'desktop': dict(far=32, mid=11, midpx=32, rows=4, near=16, nearpx=64, midc='uastc', nearc='etc1s', maxtex=16384),
    'mobile':  dict(far=32, mid=12, midpx=12, rows=6, near=12, nearpx=40, midc='etc1s', nearc='etc1s', maxtex=4096),
}


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def basisu(png, out, codec, threads=1):
    args = ['nice', '-n', '10', str(CFG.basisu), str(png), '-mipmap', '-output_file', str(out)] + (['-no_multithreading'] if threads == 1 else ['-max_threads', str(threads)])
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
_T = {}


def thumbs_for(world):
    """image(row, px) -> a square PIL picture, for MONET worlds (pool rows) or British Library ones (substrate rows)"""
    if world not in _T:
        top = json.loads((ROOT / world / 'top.json').read_text())
        if top.get('thumbs') == 'monet':
            import monet_world as mw
            if top.get('dataset') == 'monet-104m':             # global rows, the full store: monet_world104 swaps the reader in
                sys.path.insert(0, str(CFG.basemap)); import monet_world104  # noqa: F401
            _T[world] = mw.thumbs().image
        else:
            import common as C
            th = C.Thumbs(); _T[world] = lambda r, px: C.cover(th.image(r), px)
    return _T[world]


WORLD_SHARDS = 65528          # MONET-layout shard ids from here up are the world's own blobs, <world>/thumbs-<shard>.blob (world.js WORLD_SHARDS)


def own_reader(world, c, pool):
    """image(row, px) for one cluster of a world with its own thumbnail blobs (local surgery): its rows that are not MONET pool
    rows (refs shard >= WORLD_SHARDS) are read through the cluster's refs; the rest from the pool as usual"""
    from PIL import Image
    n = json.loads((ROOT / world / c['interior']['meta']).read_text())['count']; rr = np.fromfile(ROOT / world / c['interior']['bin'], dtype='<u4', count=n)
    rf = (AUX / world / 'refs' / f"{c['id']}.bin").read_bytes(); off = np.frombuffer(rf, '<u4', n, 0); ln = np.frombuffer(rf, '<u2', n, n * 4); sh = np.frombuffer(rf, '<u2', n, n * 6)
    at = {int(r): i for i, r in enumerate(rr)}
    def image(r, size):
        i = at.get(int(r))
        if i is None or sh[i] < WORLD_SHARDS:
            return pool(r, size)
        if not ln[i]:
            return Image.new('RGB', (size, size), (24, 20, 18))
        with open(ROOT / world / f'thumbs-{int(sh[i])}.blob', 'rb') as f:
            f.seek(int(off[i])); im = Image.open(io.BytesIO(f.read(int(ln[i])))).convert('RGB')
        w, h = im.size; s = min(w, h)                                       # centre crop + Lanczos, as monet_world.Thumbs.image
        return im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s)).resize((size, size), Image.Resampling.LANCZOS)
    return image


def colours_of(mid, cells, px):
    """the mean colour of each picture of a mid block: cells x cells x 3, in the block's own layout (averaged in linear light)"""
    a = (np.asarray(mid, np.float32) / 255) ** 2.2; a = a.reshape(cells, px, cells, px, 3).mean((1, 3)); return (np.clip(a, 0, 1) ** (1 / 2.2) * 255 + .5).astype(np.uint8)


def colour_work(job):
    world, ci, c, slot, t = job; image = thumbs_for(world); rows = rows_of(world, c, t['mid'] ** 2)
    return slot, colours_of(block([image(r, t['midpx']) for r in rows[:t['mid'] ** 2]], t['mid'], t['midpx']), t['mid'], t['midpx'])


def colours(tier, outname, workers):
    """Add the colour ring to a tiles build that has none: colour.png, one texel per mid picture, and its entry in the manifest."""
    from PIL import Image
    out = AUX / 'tiles' / outname / tier; man = json.loads((out / 'manifest.json').read_text()); world = man['world']; m = man['mid']; t0 = time.monotonic()
    t = dict(mid=m['cells'], midpx=m['tilePx']); cs = json.loads((ROOT / world / 'top.json').read_text())['clusters']; n = len(cs); rows_ = int(math.ceil(n / m['cols']))
    img = np.zeros((rows_ * m['cells'], m['cols'] * m['cells'], 3), np.uint8)
    with get_context('fork').Pool(workers) as pool:
        for s_, col in pool.imap_unordered(colour_work, [(world, i, cs[i], man['slot'][i], t) for i in range(n)], chunksize=8):
            y, x = (s_ // m['cols']) * m['cells'], (s_ % m['cols']) * m['cells']; img[y:y + m['cells'], x:x + m['cells']] = col
    Image.fromarray(img).save(out / 'colour.png', optimize=True)
    man['colour'] = dict(file='colour.png', cells=m['cells'], width=img.shape[1], height=img.shape[0], bytes=(out / 'colour.png').stat().st_size)
    (out / 'manifest.json').write_text(json.dumps(man, separators=(',', ':'))); log(tier, outname, 'colour ring', man['colour'], round(time.monotonic() - t0), 's')


def rows_of(world, c, need):
    """Up to `need` pictures (pool rows) for a cluster: mosaic rows, then its leaves' pictures, largest leaves first."""
    out = list(dict.fromkeys(int(r) for r in c.get('mosaicRows', [])))
    if c.get('subworld') or not (ROOT / world / c['interior']['bin']).exists():   # a container: only its mosaic (its sub-containers' best pictures)
        while len(out) < need:
            out += out[:need - len(out)]
        return out[:need]
    meta = json.loads((ROOT / world / c['interior']['meta']).read_text()); n = meta['count']
    rr = np.fromfile(ROOT / world / c['interior']['bin'], dtype='<u4', count=n)
    seen = set(out); ls = sorted(meta['leaves'], key=lambda l: -l['count'])
    for k in range(max((len(l['sample']) for l in ls), default=0)):       # every leaf's first picture, then every leaf's second: as many
        for l in ls:                                                      # different leaves as possible among the pictures (2026-11-24)
            if k < len(l['sample']) and len(out) < need:
                r = int(rr[l['sample'][k]])
                if r not in seen:
                    seen.add(r); out.append(r)
    if len(out) < need:                                                   # still short: other members, spread evenly through the cluster
        ok = np.ones(n, bool); rf = AUX / world / 'refs' / f"{c['id']}.bin"
        if rf.exists():
            ok = np.fromfile(rf, dtype='<u2', count=n, offset=n * 4) > 0   # members with a thumbnail (bytes 4n..6n are lengths in both layouts)
        for i in np.flatnonzero(ok)[::max(1, int(ok.sum()) // (4 * need))]:
            r = int(rr[i])
            if r not in seen and len(out) < need:
                seen.add(r); out.append(r)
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
    world, ci, c, slot, spec, outdir = job; t = spec; image = thumbs_for(world)
    if any((ROOT / world).glob('thumbs-*.blob')) and not c.get('subworld'):     # rows that are not MONET pool rows: their pictures are in the world
        image = own_reader(world, c, image)
    need = max(t['mid'] ** 2, t['near'] ** 2); rows = rows_of(world, c, need); big = max(t['nearpx'], t['midpx'], t['far'])
    cache = {}
    def img(r):
        if r not in cache:
            cache[r] = image(r, big)
        return cache[r]
    far = np.asarray(img(rows[0]).resize((t['far'], t['far'])))
    mid = np.asarray(block([img(r) for r in rows[:t['mid'] ** 2]], t['mid'], t['midpx']))
    nb = block([img(r) for r in rows[:t['near'] ** 2]], t['near'], t['nearpx'])
    nd = Path(outdir) / 'near'; nd.mkdir(parents=True, exist_ok=True); out = nd / f'{slot}.ktx2'
    if not out.exists():
        with tempfile.TemporaryDirectory(dir=f'{CFG.cluster}/work/tiles') as td:
            png = Path(td) / f'{slot}.png'; nb.save(png); basisu(png, out, t['nearc'])
    return ci, slot, far, mid, out.stat().st_size


def build(tier, world, outname, workers):
    t = TIERS[tier]; out = AUX / 'tiles' / outname / tier; out.mkdir(parents=True, exist_ok=True); t0 = time.monotonic()
    top = json.loads((ROOT / world / 'top.json').read_text()); cs = top['clusters']; n = len(cs)
    pos = np.array([c['pos'] for c in cs], float); order = np.argsort(morton(pos), kind='stable'); slot = np.empty(n, np.int64); slot[order] = np.arange(n)
    t = dict(t)
    while True:                                       # the whole mid atlas must fit one texture of this tier: smaller pictures until it does
        bpx = t['mid'] * t['midpx']; cols = min(int(math.ceil(math.sqrt(n))), t['maxtex'] // bpx); rows_ = int(math.ceil(n / cols))
        if (rows_ * bpx <= t['maxtex'] and bpx % 4 == 0) or t['midpx'] <= 5: break
        t['midpx'] -= 1
    jobs_t = t
    W, H = cols * bpx, rows_ * bpx; assert W <= t['maxtex'] and H <= t['maxtex'], (W, H)
    fcols = int(math.ceil(math.sqrt(n))); frows = int(math.ceil(n / fcols))
    from PIL import Image
    midimg = Image.new('RGB', (W, H)); farimg = Image.new('RGB', (fcols * t['far'], frows * t['far'])); nearbytes = 0
    jobs = [(world, i, cs[i], int(slot[i]), t, str(out)) for i in range(n)]; colour = np.zeros((rows_ * t['mid'], cols * t['mid'], 3), np.uint8)
    with get_context('fork').Pool(workers) as pool:
        for k, (ci, s, far, mid, nb) in enumerate(pool.imap_unordered(work, jobs, chunksize=4)):
            midimg.paste(Image.fromarray(mid), ((s % cols) * bpx, (s // cols) * bpx)); farimg.paste(Image.fromarray(far), ((s % fcols) * t['far'], (s // fcols) * t['far'])); nearbytes += nb
            colour[(s // cols) * t['mid']:(s // cols + 1) * t['mid'], (s % cols) * t['mid']:(s % cols + 1) * t['mid']] = colours_of(mid, t['mid'], t['midpx'])
            if k % 200 == 0:
                log(tier, 'clusters', k, '/', n, round(time.monotonic() - t0), 's')
    with tempfile.TemporaryDirectory(dir=f'{CFG.cluster}/work/tiles') as td:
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
    Image.fromarray(colour).save(out / 'colour.png', optimize=True)
    man = dict(tier=tier, world=world, bundle=outname, clusters=n, format='ktx2', codec=dict(mid=t['midc'], near=t['nearc'], far='etc1s'), maxTexture=t['maxtex'],
               slot=slot.tolist(), far=dict(file='far.ktx2', cols=fcols, blockPx=t['far'], cells=1, width=fcols * t['far'], height=frows * t['far'], bytes=(out / 'far.ktx2').stat().st_size),
               mid=dict(cols=cols, blockPx=bpx, cells=t['mid'], tilePx=t['midpx'], width=W, height=H, levels=levels, pages=pages, bytes=int(sum(p['bytes'] for p in pages))),
               near=dict(pattern='near/{slot}.ktx2', cells=t['near'], tilePx=t['nearpx'], blockPx=t['near'] * t['nearpx'], bytes=nearbytes),
               colour=dict(file='colour.png', cells=t['mid'], width=colour.shape[1], height=colour.shape[0], bytes=(out / 'colour.png').stat().st_size),
               pictures='per cluster: mosaic rows, then its leaves\' pictures (largest leaves first); 256 px thumbnails, centre crop, Lanczos',
               seconds=round(time.monotonic() - t0))
    (out / 'manifest.json').write_text(json.dumps(man, separators=(',', ':'))); log(tier, 'done', {k: man[k] for k in ('clusters', 'seconds')}, 'mid', man['mid']['bytes'], 'near', nearbytes, 'far', man['far']['bytes'])


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('tier'); ap.add_argument('--world', default='world-monet-v1-leaf16-flat'); ap.add_argument('--out', default='world-monet-v1-leaf16-tiles'); ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--colours', action='store_true', help='only add the colour ring to an existing build')
    a = ap.parse_args(); colours(a.tier, a.out, a.workers) if a.colours else build(a.tier, a.world, a.out, a.workers)
