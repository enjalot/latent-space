"""Per-picture information for the two 104M hexmap bundles (baked addition `baked/info/`, format in CONTRACT-CHANGES
"info-1"). The 3D worlds' idea (proto/cluster/build_info.py, whose MONET reader is reused) moved to hexmap cells.

  PY=/data2/latent-basemap-research/ruler-20261109/env/oct/bin/python
  $PY info104.py records          one record buffer per collection, by its own row (work/info104/<key>.rec + .off)
  $PY info104.py bundle <name>    baked/info/ for monet104-leaf-base, then monet104-leaf-surgery (which reuses the base's
                                  file entries for every base cell that arrivals did not join)
  $PY info104.py verify <name>    20 random pictures per collection read back through the index, compared with the sources

A record is one JSON object (short keys, empty values left out) for one picture. Fields per collection, their labels
and whether a value is a link: FIELDS below, copied into manifest.baked.info.collections.
"""
import gzip, json, os, re, sys, time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parents[1] / 'proto' / 'cluster'))
OUT = Path('/data2/hunt-lab/hexmap'); W = OUT / 'work' / 'info104'; W.mkdir(parents=True, exist_ok=True)
A = OUT / 'world104' / 'work' / 'adds'; RAW = OUT / 'world104' / 'raw'
SURG = Path('/data2/latent-basemap-research/local-surgery-20261123')
BLDB = '/data/latent-craft/metadata/bl-20260907a-v1/metadata.sqlite'
STORE_SHIFT = 28


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def enc(d):
    return json.dumps({k: v for k, v in d.items() if v is not None and v != '' and v == v}, ensure_ascii=False, separators=(',', ':')).encode()


NCT = dict(ADI='adipose tissue', BACK='background', DEB='debris', LYM='lymphocytes', MUC='mucus', MUS='smooth muscle',
           NORM='normal colon mucosa', STR='cancer-associated stroma', TUM='colorectal adenocarcinoma epithelium')

FIELDS = {
    'monet': dict(
        name='MONET pool', description='Web images gathered from several open image collections for the MONET pool (DINOv2 ViT-g embeddings).',
        home=None, licence='as given by each source collection', credit=None,
        fields=[('s', 'source collection', False), ('u', 'original URL', True), ('w', 'original width (px)', False), ('h', 'original height (px)', False),
                ('a', 'aesthetic score', False)],
        missing='Home page and credit line: not recorded on this machine. Original URLs are as recorded when the pool was built and may no longer resolve.'),
    'bl': dict(
        name='British Library book images', description='Illustrations and pages from 19th-century books digitised by the British Library and released on Flickr.',
        home='https://www.flickr.com/photos/britishlibrary/', licence='public domain (British Library Flickr release)',
        credit='British Library, via Flickr Commons',
        fields=[('t', 'book title', False), ('au', 'author', False), ('y', 'year', False), ('pub', 'publisher', False), ('pl', 'place of publication', False),
                ('vol', 'volume', False), ('p', 'page', False), ('book', 'British Library record number', False), ('f', 'Flickr page', True)],
        missing='Flickr page present for 1,019,200 of 1,080,814 images (the rest have none in the metadata).'),
    'rxrx1': dict(
        name='RxRx1 (WILDS)', description='Fluorescence microscopy of four human cell types treated with siRNAs (Recursion RxRx1, as packaged by WILDS).',
        home='https://www.rxrx.ai/rxrx1', licence='CC BY-NC-SA 4.0', credit='Recursion Pharmaceuticals, RxRx1 (CC BY-NC-SA 4.0), via WILDS',
        fields=[('ct', 'cell type', False), ('ex', 'experiment', False), ('pl', 'plate', False), ('we', 'well', False), ('si', 'site', False),
                ('wt', 'well type', False), ('sr', 'siRNA', False)], missing=None),
    'rxrx3': dict(
        name='RxRx3-core', description='Cell Painting images of HUVEC cells under gene knockouts (CRISPR) and compounds (Recursion RxRx3-core).',
        home='https://www.rxrx.ai/rxrx3', licence='CC BY-NC-SA 4.0', credit='Recursion Pharmaceuticals, RxRx3-core (CC BY-NC-SA 4.0)',
        fields=[('pt', 'perturbation type', False), ('g', 'gene', False), ('tr', 'treatment', False), ('co', 'concentration', False),
                ('ct', 'cell type', False), ('ex', 'experiment', False), ('pl', 'plate', False), ('we', 'well', False), ('wt', 'well type', False)],
        missing='Concentration units are not stated in the table (values as published).'),
    'nct_crc': dict(
        name='NCT-CRC-HE-100K', description='224 px tiles of H&E-stained colorectal cancer and normal tissue, nine tissue classes (Kather et al., 2018).',
        home='https://zenodo.org/record/1214456', licence='CC BY 4.0', credit='Kather, Halama and Marx (2018), NCT-CRC-HE-100K, Zenodo, CC BY 4.0',
        fields=[('tc', 'tissue class', False), ('code', 'class code', False), ('id', 'tile id', False)], missing=None),
    'gz2': dict(
        name='Galaxy Zoo 2', description='SDSS galaxy images with morphology from Galaxy Zoo 2 volunteer votes (as packaged by mwalmsley/gz2).',
        home='https://data.galaxyzoo.org/', licence='CC BY-NC-SA 4.0', credit='Galaxy Zoo 2 (Willett et al. 2013) and SDSS; images via mwalmsley/gz2',
        fields=[('m', 'morphology', False), ('fs', 'share of votes: smooth', False), ('ff', 'share of votes: features or disk', False),
                ('fe', 'share of votes: edge-on', False), ('fa', 'share of votes: star or artefact', False)],
        missing='No SDSS object id in the tables on this machine, so no SkyServer link. Vote shares only for the 166,850 train images.'),
    'nih_cxr': dict(
        name='NIH ChestX-ray14', description='Frontal chest X-rays with up to 14 text-mined finding labels (NIH Clinical Center).',
        home='https://nihcc.app.box.com/v/ChestXray-NIHCC', licence='public domain (NIH Clinical Center); cite the paper',
        credit='NIH Clinical Center; Wang et al., ChestX-ray8, CVPR 2017',
        fields=[('fi', 'finding labels', False), ('vp', 'view position', False), ('ag', 'patient age', False), ('sx', 'patient sex', False)],
        missing='Patient age and sex are in the tables for 55,305 of 100,908 images; the other 45,603 were taken without them.'),
    'prelinger': dict(
        name='Prelinger Archives', description='Frames from public-domain educational, industrial and amateur films of the Prelinger Archives.',
        home='https://archive.org/details/prelinger', licence='public domain', credit='Prelinger Archives, Internet Archive',
        fields=[('t', 'film title', False), ('y', 'date', False), ('ts', 'frame time in the film (s)', False), ('l', 'film on archive.org', True),
                ('id', 'archive.org identifier', False)], missing='Date present for about 80% of films.'),
    'places365': dict(
        name='Places365-Standard', description='Scene photographs in 365 categories (MIT CSAIL), the 256 px training split.',
        home='http://places2.csail.mit.edu/', licence='non-commercial research and education (MIT CSAIL terms)',
        credit='Places365, Zhou et al., MIT CSAIL', fields=[('c', 'scene category', False), ('sp', 'split', False)],
        missing=None),
    'quickdraw': dict(
        name='Quick, Draw!', description='28 px drawings made in the Google Quick, Draw! game, the first 1,500 of each of 345 words.',
        home='https://quickdraw.withgoogle.com/data', licence='CC BY 4.0', credit='Google Creative Lab, Quick, Draw! dataset (CC BY 4.0)',
        fields=[('wd', 'word drawn', False), ('n', 'drawing number in the word\'s file', False)],
        missing='Country and "recognised" are not in the bitmap files used here (they are in the ndjson files, not downloaded).'),
}


def tidy_places(lab):
    parts = lab.split('/')[1:] if re.match(r'^[a-z]/', lab) else lab.split('/')
    base = parts[0].replace('_', ' '); return base + (f' ({", ".join(p.replace("_", " ") for p in parts[1:])})' if len(parts) > 1 else '')


# ------------------------------------------------------------------ per-collection record buffers
def write_buf(key, recs):
    off = np.zeros(len(recs) + 1, np.uint64); np.cumsum([len(r) for r in recs], out=off[1:])
    (W / f'{key}.rec').write_bytes(b''.join(recs)); off.tofile(W / f'{key}.off'); log(key, len(recs), int(off[-1]), 'bytes')


def records_adds():
    import pandas as pd, sqlite3
    m = pd.read_parquet(A / 'bl' / 'meta.parquet'); db = sqlite3.connect(f'file:{BLDB}?mode=ro', uri=True)
    books = {b[0]: b[1:] for b in db.execute('select id, title, author, publisher, place from books')}
    img = {(r[0], r[1]): r[2:] for r in db.execute('select subset, local_idx, book, year, volume, page, flickr from images')}
    recs = []
    for sub, tid in zip(m['label'], m['thumb_id']):
        book, y, vol, p, f = img[(sub, int(tid))]; t, au, pub, pl = books.get(book, (None,) * 4)
        recs.append(enc(dict(t=t, au=au, y=y, pub=pub, pl=pl, vol=vol, p=p, book=book, f=f)))
    write_buf('bl', recs)
    r1 = pd.read_parquet(SURG / 's0' / 'rxrx1' / 'meta.parquet'); m = pd.read_parquet(A / 'rxrx1' / 'meta.parquet'); assert (m['src_row'].values == np.arange(len(r1))).all()
    write_buf('rxrx1', [enc(dict(ct=a, ex=b, pl=int(c), we=d, si=int(e), wt=f.replace('_', ' '), sr=g)) for a, b, c, d, e, f, g in
                        zip(r1['cell_type'], r1['experiment'], r1['plate'], r1['well'], r1['site'], r1['well_type'], r1['sirna'])])
    r3 = pd.read_parquet(SURG / 's0' / 'rxrx3' / 'meta.parquet'); m = pd.read_parquet(A / 'rxrx3' / 'meta.parquet'); assert (m['src_row'].values == np.arange(len(r3))).all()
    write_buf('rxrx3', [enc(dict(pt=pt.lower(), g=g if isinstance(g, str) else None, tr=tr if isinstance(tr, str) else None,
                                 co=float(co) if co == co else None, ct=ct, ex=ex, pl=int(pl), we=we, wt=wt))
                        for pt, g, tr, co, ct, ex, pl, we, wt in zip(r3['perturbation_type'], r3['gene'], r3['treatment'], r3['concentration'],
                                                                      r3['cell_type'], r3['experiment_name'], r3['plate'], r3['address'], r3['well_type_label'])])
    n = pd.read_parquet(SURG / 'r3' / 'holdouts' / 'nct_crc' / 'meta.parquet'); m = pd.read_parquet(A / 'nct_crc' / 'meta.parquet'); assert (m['src_row'].values == np.arange(len(n))).all()
    write_buf('nct_crc', [enc(dict(tc=NCT[c], code=c, id=i)) for c, i in zip(n['label'], n['image_id'])])
    g = pd.read_parquet(SURG / 'r3' / 'holdouts' / 'gz2' / 'meta.parquet'); m = pd.read_parquet(A / 'gz2' / 'meta.parquet')
    recs = [enc(dict(m=l.replace('_', ' '), fs=round(float(a), 3), ff=round(float(b), 3), fe=round(float(c), 3), fa=round(float(d), 3)))
            for l, a, b, c, d in zip(g['label'], g['smooth_frac'], g['featured_frac'], g['edge_on_frac'], g['artifact_frac'])]
    recs += [enc(dict(m=l.replace('_', ' '))) for l in m['label'].values[len(g):]]; assert len(recs) == len(m); write_buf('gz2', recs)
    a = pd.read_parquet(SURG / 'r3' / 'holdouts' / 'nih_cxr' / 'meta.parquet'); b = pd.read_parquet(RAW / 'nih_cxr' / 'meta-rest.parquet'); m = pd.read_parquet(A / 'nih_cxr' / 'meta.parquet')
    recs = [enc(dict(fi=fl.replace('|', ', ').replace('_', ' '), vp=vp, ag=int(ag) if str(ag).isdigit() else None, sx=sx)) for fl, vp, ag, sx in
            zip(a['all_labels'], a['view_position'], a['patient_age'], a['patient_gender'])]
    recs += [enc(dict(fi=fl.replace('|', ', ').replace('_', ' '), vp=vp)) for fl, vp in zip(b['all_labels'], b['view_position'])]; assert len(recs) == len(m); write_buf('nih_cxr', recs)
    mo = pd.read_parquet('/data/moments/meta/moments.parquet', columns=['identifier', 'title', 'date', 'ia_url', 'chunk_start', 'thumb_url'])
    key = {u.split('/thumbs/')[1]: (t, d, ia, cs, i) for t, d, ia, cs, i, u in zip(mo['title'], mo['date'], mo['ia_url'], mo['chunk_start'], mo['identifier'], mo['thumb_url'])}
    m = pd.read_parquet(A / 'prelinger' / 'meta.parquet'); recs = []; miss = 0
    for p in m['path']:
        k = '/'.join(Path(p).parts[-2:]); v = key.get(k)
        if v is None:
            miss += 1; recs.append(enc(dict(id=Path(p).parent.name))); continue
        t, d, ia, cs, i = v; recs.append(enc(dict(t=t, y=(d[:10] if isinstance(d, str) else None), ts=round(float(cs), 1), l=ia, id=i)))
    log('prelinger frames without a moments row:', miss); write_buf('prelinger', recs)
    m = pd.read_parquet(A / 'places365' / 'meta.parquet'); write_buf('places365', [enc(dict(c=tidy_places(l), sp='train')) for l in m['label']])
    m = pd.read_parquet(A / 'quickdraw' / 'meta.parquet'); write_buf('quickdraw', [enc(dict(wd=l.replace('_', ' '), n=int(p.rsplit(':', 1)[1]))) for l, p in zip(m['label'], m['path'])])


def records_monet(workers=24):
    """build_info.monet104's per-shard reader over every (shard, local row) the 104M world uses, keyed by thumbnail key."""
    import build_info as BI
    t = time.monotonic(); N = Path('/data2/latent-basemap-research/ruler-20261109/n/monet-104m')
    sh = np.concatenate([np.load(BI.POOL / 'prov_shard_idx.npy'), np.load(BI.COMP / 'prov_shard_idx.npy')]); lr = np.concatenate([np.load(BI.POOL / 'prov_local_row.npy'), np.load(BI.COMP / 'prov_local_row.npy')])
    rows = np.load(N / 'rows.npy'); s = sh[rows].astype(np.int64); l = lr[rows].astype(np.int64); del sh, lr
    key = (s << 14) | l; o = np.argsort(key, kind='stable'); ks = key[o]; assert (np.diff(ks) > 0).all(), 'duplicate thumbnail keys'
    tmp = W / 'monet-shards'; tmp.mkdir(exist_ok=True)
    so = s[o]; b = np.r_[0, np.flatnonzero(np.diff(so)) + 1, len(so)]
    jobs = [(int(so[b[i]]), rows[o[b[i]:b[i + 1]]], l[o[b[i]:b[i + 1]]], tmp) for i in range(len(b) - 1)]
    ln = np.zeros(len(rows), np.uint64); seg = {int(so[b[i]]): (b[i], b[i + 1]) for i in range(len(b) - 1)}; withurl = 0
    with get_context('fork').Pool(workers) as pool:
        for k, (shard, lens, wu) in enumerate(pool.imap_unordered(BI._shard, jobs, chunksize=4)):
            a, e = seg[shard]; ln[a:e] = lens; withurl += wu
            if k % 1000 == 0:
                log('monet shards', k, '/', len(jobs), round(time.monotonic() - t), 's')
    off = np.zeros(len(rows) + 1, np.uint64); np.cumsum(ln, out=off[1:])
    with open(W / 'monet.rec', 'wb') as f:
        for i in range(len(b) - 1):
            p = tmp / f'{int(so[b[i]])}.rec'; f.write(p.read_bytes()); p.unlink()
    off.tofile(W / 'monet.off'); ks.astype('<u8').tofile(W / 'monet.keys')
    log('monet records', len(rows), int(off[-1]), 'bytes,', withurl, 'with a URL', round(time.monotonic() - t), 's')


# ------------------------------------------------------------------ bundles
MEM = np.dtype([('ref', '<u4'), ('coll', 'u1'), ('slot', 'u1'), ('res', '<u2')])


class Records:
    """Record bytes for a member ref, from the per-collection buffers (memory-mapped)."""
    def __init__(self, keys):
        self.keys = keys; self.buf = {}; self.off = {}
        for k in keys:
            self.buf[k] = np.memmap(W / f'{k}.rec', np.uint8, 'r'); self.off[k] = np.fromfile(W / f'{k}.off', np.uint64).astype(np.int64)
        self.mkeys = np.fromfile(W / 'monet.keys', np.uint64)

    def spans(self, refs):
        """(collection index, start, length) arrays for refs."""
        refs = refs.astype(np.int64); store = refs >> STORE_SHIFT; pay = refs & ((1 << STORE_SHIFT) - 1)
        st = np.zeros(len(refs), np.int64); ln = np.zeros(len(refs), np.int64)
        for si in np.unique(store):
            m = store == si; k = self.keys[si]; o = self.off[k]
            if k == 'monet':
                pos = np.searchsorted(self.mkeys, pay[m].astype(np.uint64)); assert (self.mkeys[pos] == pay[m].astype(np.uint64)).all()
            else:
                pos = pay[m]
            st[m] = o[pos]; ln[m] = o[pos + 1] - o[pos]
        return store, st, ln

    def text(self, refs):
        store, st, ln = self.spans(refs); parts = []
        for s_, a, n in zip(store.tolist(), st.tolist(), ln.tolist()):
            parts.append(bytes(self.buf[self.keys[s_]][a:a + n]))
        return b'\n'.join(parts)


def cmd_bundle(name):
    t0 = time.monotonic(); bd = OUT / name; man = json.loads((bd / 'manifest.json').read_text()); keys = [c['key'] for c in man['collections']]
    blocks = json.loads((bd / 'baked' / 'blocks.json').read_text())['blocks']; bidx = np.fromfile(bd / 'baked' / 'cells.blk.idx', '<u4').astype(np.int64)
    midx = np.fromfile(bd / 'members.idx', '<u8').astype(np.int64) // 8; mem = np.memmap(bd / 'members.bin', MEM, 'r'); nc = len(midx) - 1
    R = Records(keys); out = bd / 'baked' / 'info'; out.mkdir(parents=True, exist_ok=True)
    table = np.zeros(nc, dtype=[('file', '<u2'), ('res', '<u2'), ('len', '<u4'), ('off', '<u8')]); files = []
    reuse = None
    if name == 'monet104-leaf-surgery':        # base cells whose members did not change point at the base bundle's files
        bb = OUT / 'monet104-leaf-base'; bt = np.fromfile(bb / 'baked' / 'info' / 'cells.bin', table.dtype); bman = json.loads((bb / 'manifest.json').read_text())['baked']['info']
        bm = np.fromfile(bb / 'members.idx', '<u8').astype(np.int64) // 8; nb = len(bm) - 1; same = (np.diff(midx)[:nb] == np.diff(bm))
        files = list(bman['files']); reuse = (nb, same, bt)
    nbase_files = len(files)
    for b in blocks:
        cells = bidx[b['cells'][0] // 20: b['cells'][0] // 20 + b['n_cells']]
        if reuse is not None:
            nb, same, bt = reuse; keep = (cells < nb) & same[np.minimum(cells, nb - 1)]
            table[cells[keep]] = bt[cells[keep]]; cells = cells[~keep]
        if len(cells) == 0:
            continue
        fi = len(files); fn = f'b{b["id"]}.gzm'; files.append(f'/hunt-lab/data/hexmap/{name}/baked/info/{fn}'); o = 0
        with open(out / fn, 'wb') as f:
            for c in cells.tolist():
                refs = np.asarray(mem['ref'][midx[c]:midx[c + 1]]); z = gzip.compress(R.text(refs), 6); f.write(z)
                table[c] = (fi, 0, len(z), o); o += len(z)
        if b['id'] % 100 == 0:
            log(name, 'block', b['id'], '/', len(blocks), round(time.monotonic() - t0), 's')
    table.tofile(out / 'cells.bin')
    info = dict(version='info-1', cells='baked/info/cells.bin', record='16 bytes per cell (cells.bin order): u16 file, u16 reserved, u32 length, u64 offset',
                files=files, files_from_base=nbase_files if reuse is not None else 0,
                member='gzip of UTF-8 text: one JSON object per line, line i = member i of the cell in members.bin order',
                collections={k: dict(FIELDS[k], fields=[dict(key=a, label=b, link=c) for a, b, c in FIELDS[k]['fields']]) for k in keys})
    size = sum(p.stat().st_size for p in out.iterdir())
    info.update(bytes=int(size), seconds=round(time.monotonic() - t0, 1),
                cells_reusing_base=int((table['file'] < nbase_files).sum()) if reuse is not None else None)
    man_full = json.loads((bd / 'manifest.json').read_text()); man_full['baked']['info'] = info
    (bd / 'manifest.json').write_text(json.dumps(man_full, indent=1))
    if (bd / 'manifest.json.gz').exists():
        (bd / 'manifest.json.gz').write_bytes(gzip.compress((bd / 'manifest.json').read_bytes(), 9))
    log(name, 'info', size / 2 ** 30, 'GiB', round(time.monotonic() - t0), 's')


def cmd_verify(name, n=20):
    """As the page: cell -> 16 bytes of cells.bin -> the gzip member by its URL -> line i; then the expected record from
    the source tables, independently of the record buffers."""
    import pandas as pd, sqlite3
    bd = OUT / name; man = json.loads((bd / 'manifest.json').read_text()); info = man['baked']['info']; keys = [c['key'] for c in man['collections']]
    midx = np.fromfile(bd / 'members.idx', '<u8').astype(np.int64) // 8; mem = np.memmap(bd / 'members.bin', MEM, 'r'); rng = np.random.default_rng(7)
    coll = np.asarray(mem['coll']); cell_of = np.repeat(np.arange(len(midx) - 1), np.diff(midx)); res = {}
    def read(member):
        c = int(cell_of[member]); i = member - midx[c]
        e = np.fromfile(bd / 'baked' / 'info' / 'cells.bin', dtype=[('file', '<u2'), ('res', '<u2'), ('len', '<u4'), ('off', '<u8')], count=1, offset=c * 16)[0]
        url = info['files'][int(e['file'])]; p = Path('/data2/hunt-lab/' + url[len('/hunt-lab/data/'):])
        with open(p, 'rb') as f:
            f.seek(int(e['off'])); z = f.read(int(e['len']))
        return json.loads(gzip.decompress(z).decode().split('\n')[i])
    srcs = {}
    for ci, k in enumerate(keys):
        cand = np.flatnonzero(coll == ci)
        if len(cand) == 0:
            continue
        pick = rng.choice(cand, min(n, len(cand)), replace=False); ok = 0; bad = []
        for mbr in pick.tolist():
            got = read(mbr); ref = int(mem['ref'][mbr]); row = ref & ((1 << STORE_SHIFT) - 1); exp = expected(k, row, srcs)
            if all(got.get(a) == b for a, b in exp.items() if b is not None and b == b):      # NaN = absent in the source
                ok += 1
            else:
                bad.append(dict(member=mbr, got=got, expected=exp))
        res[k] = dict(checked=len(pick), match=ok, mismatches=bad[:2])
    (HERE.parents[1] / 'studies' / 'map2d' / f'info-verify-{name}.json').write_text(json.dumps(res, indent=1, default=str)); print(json.dumps({k: (v['checked'], v['match']) for k, v in res.items()}))


def expected(k, row, S):
    """The fields that can be checked directly against the source table for one row (not through the record buffers)."""
    import pandas as pd, sqlite3
    if k == 'monet':
        import build_info as BI, pyarrow.parquet as pq
        shard, lr = row >> 14, row & 0x3FFF; f = BI.URLS[shard >= BI.NPOOL_SHARDS] / f'{shard:04d}.parquet'
        if not f.exists():
            return dict(s=BI._cols()['shards'][shard])
        t = pq.read_table(f, columns=['local_row', 'url', 'width', 'height']).to_pandas().set_index('local_row')
        if lr not in t.index:
            return dict(s=BI._cols()['shards'][shard])
        r = t.loc[lr]; return dict(s=BI._cols()['shards'][shard], u=r['url'], w=int(r['width']) if r['width'] == r['width'] else None)
    if k == 'bl':
        m = S.setdefault('bl', pd.read_parquet(A / 'bl' / 'meta.parquet')); db = sqlite3.connect(f'file:{BLDB}?mode=ro', uri=True)
        book, y, f = list(db.execute('select book, year, flickr from images where subset=? and local_idx=?', (m['label'][row], int(m['thumb_id'][row]))))[0]
        t = list(db.execute('select title from books where id=?', (book,))); return dict(book=book, y=y, f=f, t=t[0][0] if t else None)
    if k == 'rxrx1':
        m = S.setdefault('rxrx1', pd.read_parquet(SURG / 's0' / 'rxrx1' / 'meta.parquet')); return dict(ct=m['cell_type'][row], we=m['well'][row], sr=m['sirna'][row], pl=int(m['plate'][row]))
    if k == 'rxrx3':
        m = S.setdefault('rxrx3', pd.read_parquet(SURG / 's0' / 'rxrx3' / 'meta.parquet')); g = m['gene'][row]
        return dict(we=m['address'][row], ex=m['experiment_name'][row], g=g if isinstance(g, str) else None)
    if k == 'nct_crc':
        m = S.setdefault('nct', pd.read_parquet(SURG / 'r3' / 'holdouts' / 'nct_crc' / 'meta.parquet')); return dict(id=m['image_id'][row], tc=NCT[m['label'][row]])
    if k == 'gz2':
        m = S.setdefault('gz2', pd.read_parquet(A / 'gz2' / 'meta.parquet')); return dict(m=m['label'][row].replace('_', ' '))
    if k == 'nih_cxr':
        m = S.setdefault('nih', pd.concat([pd.read_parquet(SURG / 'r3' / 'holdouts' / 'nih_cxr' / 'meta.parquet'), pd.read_parquet(RAW / 'nih_cxr' / 'meta-rest.parquet')], ignore_index=True))
        return dict(fi=m['all_labels'][row].replace('|', ', ').replace('_', ' '), vp=m['view_position'][row])
    if k == 'prelinger':
        m = S.setdefault('pre', pd.read_parquet(A / 'prelinger' / 'meta.parquet')); return dict(id=Path(m['path'][row]).parent.name)
    if k == 'places365':
        m = S.setdefault('pl', pd.read_parquet(A / 'places365' / 'meta.parquet')); return dict(c=tidy_places(m['label'][row]))
    if k == 'quickdraw':
        m = S.setdefault('qd', pd.read_parquet(A / 'quickdraw' / 'meta.parquet')); return dict(wd=m['label'][row].replace('_', ' '))
    return {}


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'records':
        records_adds(); records_monet()
    elif cmd == 'adds':
        records_adds()
    elif cmd == 'bundle':
        cmd_bundle(sys.argv[2])
    elif cmd == 'verify':
        cmd_verify(sys.argv[2])
