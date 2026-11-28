"""Additions: the arriving collections, their DINOv2 ViT-g/14 + frozen MONET PCA-768 vectors, and their thumbnails.

  $PY adds.py dl <what>      downloads into world104/raw/ (gz2: GZ2 test split; nih: the NIH ChestX-ray14 shards round 3
                             did not take; places: Places365-Standard train 256 px; quickdraw: first 1,500 drawings of
                             each of 345 classes by HTTP range request)
  $PY adds.py lists          meta.parquet per collection (paths, labels, where an existing vector comes from)
  $PY adds.py verify-bl      GPU: 1,000 already-embedded BL images re-embedded; compared with the saved vectors
  $PY adds.py embed [colls]  GPU: every image without a saved vector, in 65,536-row parts (resumable)
  $PY adds.py assemble       pca768.f16.npy per collection: saved vectors where they exist, new ones elsewhere
  $PY adds.py thumbs [colls] 128 px WebP (q80, longest side 128) blob + u64 offsets per collection

Preprocessing is local_surgery_20261123/s0_embed.py's, copied unchanged: short edge 256 bicubic, centre crop 224,
ImageNet mean/std, facebook/dinov2-giant in bfloat16, CLS token, L2-normalised, float16; then the frozen PCA
(basemap.recipe.build.apply_frozen_pca with /data2/monet/random-dino-6m/pca768-model.npz). Batch 128.
"""
from __future__ import annotations

import io, json, os, subprocess, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from w104 import SURG, BL_THUMBS, DINO_DIR, PCA_MODEL, WORK, RAW, OUT, log, jdump, lease, check_disk  # noqa: E402

A = WORK / 'adds'; A.mkdir(parents=True, exist_ok=True)
PART = 65536
ORDER = ('bl', 'rxrx1', 'nct_crc', 'rxrx3', 'prelinger', 'gz2', 'nih_cxr', 'places365', 'quickdraw')
INFO = {
    'bl': dict(name='British Library book images (all 1.08M)', licence='public domain (British Library Flickr release)', commercial=True),
    'rxrx1': dict(name='RxRx1 cell microscopy (WILDS)', licence='CC BY-NC-SA 4.0', commercial=False),
    'nct_crc': dict(name='NCT-CRC-HE-100K histology', licence='CC BY 4.0', commercial=True),
    'rxrx3': dict(name='RxRx3-core cell painting', licence='CC BY-NC-SA 4.0', commercial=False),
    'prelinger': dict(name='Prelinger film frames', licence='public domain (Internet Archive Prelinger collection)', commercial=True),
    'gz2': dict(name='Galaxy Zoo 2', licence='CC BY-NC-SA 4.0', commercial=False),
    'nih_cxr': dict(name='NIH ChestX-ray14', licence='public domain (NIH Clinical Center)', commercial=True),
    'places365': dict(name='Places365-Standard scenes', licence='non-commercial research and education (MIT CSAIL terms)', commercial=False),
    'quickdraw': dict(name='Quick, Draw! sketches', licence='CC BY 4.0', commercial=True),
}
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)[:, None, None]
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)[:, None, None]


# ------------------------------------------------------------------ images
def preprocess_pil(im):
    """s0_embed.py preprocess_pil, unchanged: BitImageProcessor (short edge 256 bicubic, centre crop 224)."""
    from PIL import Image
    if im.mode != 'RGB':
        im = im.convert('RGB')
    w, h = im.size
    if w < h:
        nw, nh = 256, max(224, int(round(h * 256 / w)))
    else:
        nh, nw = 256, max(224, int(round(w * 256 / h)))
    if (w, h) != (nw, nh):
        im = im.resize((nw, nh), Image.BICUBIC)
    left = (nw - 224) // 2; top = (nh - 224) // 2
    im = im.crop((left, top, left + 224, top + 224))
    arr = np.asarray(im, dtype=np.float32).transpose(2, 0, 1) * (1.0 / 255.0)
    return (arr - MEAN) / STD


_QD = {}


def open_image(path: str):
    """A PIL image for a path; 'qd:<class>:<i>' is drawing i of a Quick, Draw! class (28 x 28 bitmap, strokes dark on
    white, upscaled 28 -> 256 bicubic)."""
    from PIL import Image
    if path.startswith('qd:'):
        _, cls, i = path.split(':'); a = _QD.get(cls)
        if a is None:
            a = _QD[cls] = np.load(RAW / 'quickdraw' / f'{cls}.npy', mmap_mode='r')
        g = 255 - np.asarray(a[int(i)], np.uint8).reshape(28, 28)
        return Image.fromarray(g, 'L').resize((256, 256), Image.BICUBIC).convert('RGB')
    return Image.open(path)


def load_one(p):
    try:
        with open_image(p) as im:
            return preprocess_pil(im)
    except Exception:
        return np.zeros((3, 224, 224), dtype=np.float32)


# ------------------------------------------------------------------ downloads
def _get(url, dst, tag):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        return dst.stat().st_size
    tmp = dst.with_suffix(dst.suffix + '.part')
    subprocess.run(['curl', '-sSL', '--retry', '5', '-o', str(tmp), url], check=True); tmp.rename(dst); log('downloaded', tag, dst.stat().st_size); return dst.stat().st_size


def _webp256(raw_b, dst):
    """r3_c6_prepare_holdouts.py _save_webp_bytes, unchanged (RGB, longest side <= 256 bicubic, WebP q85)."""
    from PIL import Image
    with Image.open(io.BytesIO(raw_b)) as im:
        if im.mode != 'RGB':
            im = im.convert('RGB')
        if max(im.size) > 256:
            im.thumbnail((256, 256), Image.BICUBIC)
        im.save(dst, format='WEBP', quality=85)


def dl_gz2():
    """GZ2 'all' test split (2 parquets): the images round 3 did not take. Labels by round 3's rule."""
    import pandas as pd, pyarrow.parquet as pq
    out = RAW / 'gz2'; meta = out / 'meta-test.parquet'
    if meta.exists():
        return
    img = out / 'img256'; [(img / f'{b:02d}').mkdir(parents=True, exist_ok=True) for b in range(100)]
    rows = []; gid = 0; nbytes = 0
    with ThreadPoolExecutor(12) as ex:
        for si in range(2):
            p = out / f'test-{si:05d}.parquet'
            nbytes += _get(f'https://huggingface.co/datasets/mwalmsley/gz2/resolve/main/all/test-{si:05d}-of-00002.parquet', p, f'gz2 test {si}')
            pf = pq.ParquetFile(p); avail = set(pf.schema_arrow.names)
            for batch in pf.iter_batches(batch_size=2000):
                col = lambda c: batch[c].to_pylist() if c in avail else [0] * len(batch)
                ims = batch['image'].to_pylist(); items = []
                for im_s, sm, ft, ar, ey, en, sy, sn, by, bn, rr, ri, rc in zip(ims, *(col(c) for c in (
                        'smooth-or-featured-gz2_smooth', 'smooth-or-featured-gz2_featured-or-disk', 'smooth-or-featured-gz2_artifact', 'disk-edge-on-gz2_yes',
                        'disk-edge-on-gz2_no', 'has-spiral-arms-gz2_yes', 'has-spiral-arms-gz2_no', 'bar-gz2_yes', 'bar-gz2_no', 'how-rounded-gz2_round',
                        'how-rounded-gz2_in-between', 'how-rounded-gz2_cigar'))):
                    tot = max(float(sm + ft + ar), 1.0); sf, ff, af = sm / tot, ft / tot, ar / tot
                    if af >= max(sf, ff):
                        lbl = 'artifact_or_star'
                    elif sf >= ff:
                        lbl = 'smooth_round' if rr >= (ri + rc) else 'smooth_elliptical'
                    elif ey > en:
                        lbl = 'disk_edge_on'
                    elif sy >= sn:
                        lbl = 'spiral_barred' if by > bn else 'spiral_unbarred'
                    else:
                        lbl = 'disk_featured_no_spiral'
                    dst = img / f'{gid % 100:02d}' / f'gz2t_{gid:06d}.webp'
                    items.append(((im_s['bytes'] if isinstance(im_s, dict) else im_s), dst)); rows.append((f'gz2t_{gid:06d}', lbl, str(dst))); gid += 1
                list(ex.map(lambda it: _webp256(*it), items))
            p.unlink(); log('gz2 test shard', si, len(rows))
    pd.DataFrame(rows, columns=['image_id', 'label', 'path']).to_parquet(meta)
    jdump(out / 'download.json', dict(source='mwalmsley/gz2 all/test-0000{0,1}-of-00002.parquet', bytes=nbytes, n=len(rows), licence=INFO['gz2']['licence']))


NIH_LABELS = ['No Finding', 'Atelectasis', 'Cardiomegaly', 'Effusion', 'Infiltration', 'Mass', 'Nodule', 'Pneumonia', 'Pneumothorax', 'Consolidation',
              'Edema', 'Emphysema', 'Fibrosis', 'Pleural_Thickening', 'Hernia']


def dl_nih():
    """NIH ChestX-ray14: train shards 45..72 and test shards 0..9 (round 3 took train 0..44). Same extraction."""
    import pandas as pd, pyarrow.parquet as pq
    out = RAW / 'nih_cxr'; meta = out / 'meta-rest.parquet'
    if meta.exists():
        return
    img = out / 'img256'; [(img / f'{b:02d}').mkdir(parents=True, exist_ok=True) for b in range(100)]
    shards = [f'data/train-{i:05d}-of-00073.parquet' for i in range(45, 73)] + [f'data/test-{i:05d}-of-00010.parquet' for i in range(10)]
    rows = []; gid = 0; nbytes = 0

    def lab(lv):
        if isinstance(lv, (list, tuple, np.ndarray)):
            names = [NIH_LABELS[int(x)] if isinstance(x, (int, np.integer)) and 0 <= int(x) < 15 else str(x) for x in lv] or ['No Finding']
        else:
            names = [NIH_LABELS[int(lv)]] if isinstance(lv, (int, np.integer)) and 0 <= int(lv) < 15 else [p.strip() for p in str(lv).split('|') if p.strip()] or ['No Finding']
        return next((n for n in names if n != 'No Finding'), names[0]), '|'.join(names)
    with ThreadPoolExecutor(12) as ex:
        for k, sh in enumerate(shards):
            check_disk(2)
            p = out / Path(sh).name; nbytes += _get(f'https://huggingface.co/datasets/BahaaEldin0/NIH-Chest-Xray-14/resolve/main/{sh}', p, sh)
            pf = pq.ParquetFile(p); avail = set(pf.schema_arrow.names)
            for batch in pf.iter_batches(batch_size=1000):
                ims = batch['image'].to_pylist(); labs = batch['label'].to_pylist() if 'label' in avail else ['No Finding'] * len(ims)
                vps = batch['View Position'].to_pylist() if 'View Position' in avail else ['UNK'] * len(ims); items = []
                for im_s, lv, vp in zip(ims, labs, vps):
                    prim, alll = lab(lv); dst = img / f'{gid % 100:02d}' / f'nihr_{gid:06d}.webp'
                    items.append(((im_s['bytes'] if isinstance(im_s, dict) else im_s), dst)); rows.append((f'nihr_{gid:06d}', prim, alll, str(vp), sh, str(dst))); gid += 1
                list(ex.map(lambda it: _webp256(*it), items))
            p.unlink(); log('nih shard', k + 1, len(shards), len(rows))
    pd.DataFrame(rows, columns=['image_id', 'label', 'all_labels', 'view_position', 'shard', 'path']).to_parquet(meta)
    jdump(out / 'download.json', dict(source='BahaaEldin0/NIH-Chest-Xray-14 train 45..72 + test 0..9', bytes=nbytes, n=len(rows), licence=INFO['nih_cxr']['licence']))


def dl_places():
    """Places365-Standard, train, 256 x 256 (1,803,460 JPEGs, 26.1 GB tar), streamed straight into tar -x."""
    out = RAW / 'places365'; done = out / 'extracted.json'
    if done.exists():
        return
    check_disk(30); out.mkdir(parents=True, exist_ok=True); t = time.monotonic()
    url = 'https://data.csail.mit.edu/places/places365/train_256_places365standard.tar'
    subprocess.run(f'curl -sSL --retry 5 {url} | tar -x -C {out}', shell=True, check=True)
    n = int(subprocess.run(f'find {out} -name "*.jpg" | wc -l', shell=True, capture_output=True, text=True).stdout)
    jdump(done, dict(url=url, bytes=26103685120, n=n, seconds=round(time.monotonic() - t), licence=INFO['places365']['licence'])); log('places extracted', n)


def dl_quickdraw(per=1500):
    """First `per` drawings of every class of the Quick, Draw! numpy_bitmap files, by HTTP range (28 x 28 uint8)."""
    out = RAW / 'quickdraw'; out.mkdir(parents=True, exist_ok=True); done = out / 'download.json'
    if done.exists():
        return
    lst = json.loads(urllib.request.urlopen('https://storage.googleapis.com/storage/v1/b/quickdraw_dataset/o?prefix=full/numpy_bitmap/&maxResults=1000').read())
    names = sorted(o['name'] for o in lst['items'] if o['name'].endswith('.npy')); total = 0

    def one(name):
        cls = Path(name).stem.replace(' ', '_'); dst = out / f'{cls}.npy'
        if dst.exists():
            return cls, 0
        url = 'https://storage.googleapis.com/quickdraw_dataset/' + urllib.request.quote(name)
        head = urllib.request.urlopen(urllib.request.Request(url, headers={'Range': 'bytes=0-1023'}), timeout=60).read()
        assert head[:6] == b'\x93NUMPY'; hl = int.from_bytes(head[8:10], 'little'); start = 10 + hl
        hdr = eval(head[10:start].decode('latin1'))  # numpy header dict literal from a public numpy file
        assert hdr['descr'] == '|u1' and hdr['shape'][1] == 784
        k = min(per, hdr['shape'][0])
        body = urllib.request.urlopen(urllib.request.Request(url, headers={'Range': f'bytes={start}-{start + k * 784 - 1}'}), timeout=120).read()
        np.save(dst, np.frombuffer(body, np.uint8).reshape(k, 784)); return cls, len(body)
    with ThreadPoolExecutor(16) as ex:
        for cls, b in ex.map(one, names):
            total += b
    jdump(done, dict(source='gs://quickdraw_dataset/full/numpy_bitmap (first %d drawings per class, HTTP range)' % per, classes=len(names), bytes=total, licence=INFO['quickdraw']['licence']))
    log('quickdraw', len(names), 'classes', total, 'bytes')


# ------------------------------------------------------------------ lists
def lists(which):
    import pandas as pd
    S0 = SURG / 's0'; R3 = SURG / 'r3' / 'holdouts'; rec = json.loads((A / 'lists.json').read_text()) if (A / 'lists.json').exists() else {}

    def save(k, df):
        d = A / k; d.mkdir(exist_ok=True); df = df.reset_index(drop=True); df.to_parquet(d / 'meta.parquet')
        rec[k] = dict(n=int(len(df)), reused=int(df['src_row'].ge(0).sum()), to_embed=int(df['src_row'].lt(0).sum())); log(k, rec[k])
    if 'bl' in which:      # all four subsets in the order bl250k was sampled from (subset, then file name); the 250K reuse theirs
        rows = [(sub, f.stem, str(f)) for sub in ('covers', 'embellishments', 'medium', 'plates') for f in sorted((BL_THUMBS / sub).glob('*.webp'))]
        bl = pd.DataFrame(rows, columns=['label', 'thumb_id', 'path']); old = pd.read_parquet(S0 / 'bl250k' / 'meta.parquet')
        pos = pd.Series(np.arange(len(old)), index=old['path']); bl['src'] = 's0/bl250k'; bl['src_row'] = bl['path'].map(pos).fillna(-1).astype(np.int64)
        assert (bl['src_row'] >= 0).sum() == 250000; save('bl', bl)
    for k, p, lc in (('rxrx1', S0 / 'rxrx1', 'cell_type'), ('rxrx3', S0 / 'rxrx3', 'perturbation_type'), ('nct_crc', R3 / 'nct_crc', 'label')):
        if k in which:
            m = pd.read_parquet(p / 'meta.parquet'); save(k, pd.DataFrame(dict(label=m[lc].astype(str), path=m['path'], src=str(p.relative_to(SURG)), src_row=np.arange(len(m)))))
    if 'prelinger' in which:   # every frame on disk; round 2's 23,125 reuse theirs
        pm = pd.read_parquet(SURG / 'r2' / 'b5_fresh' / 'prelinger' / 'meta.parquet'); pos = pd.Series(np.arange(len(pm)), index=pm['path'])
        fr = sorted(str(p) for p in Path('/data/moments/frames').glob('*/*.jpg'))
        pr = pd.DataFrame(dict(path=fr)); pr['label'] = [Path(p).parent.name for p in fr]; pr['src'] = 'r2/b5_fresh/prelinger'
        pr['src_row'] = pr['path'].map(pos).fillna(-1).astype(np.int64); save('prelinger', pr)
    if 'gz2' in which:
        g = pd.read_parquet(R3 / 'gz2' / 'meta.parquet'); gt = pd.read_parquet(RAW / 'gz2' / 'meta-test.parquet')
        save('gz2', pd.concat([pd.DataFrame(dict(label=g['label'], path=g['path'], src='r3/holdouts/gz2', src_row=np.arange(len(g)))),
                               pd.DataFrame(dict(label=gt['label'], path=gt['path'], src='', src_row=-1))]))
    if 'nih_cxr' in which:
        n = pd.read_parquet(R3 / 'nih_cxr' / 'meta.parquet'); nr = pd.read_parquet(RAW / 'nih_cxr' / 'meta-rest.parquet')
        save('nih_cxr', pd.concat([pd.DataFrame(dict(label=n['label'], path=n['path'], src='r3/holdouts/nih_cxr', src_row=np.arange(len(n)))),
                                   pd.DataFrame(dict(label=nr['label'], path=nr['path'], src='', src_row=-1))]))
    if 'places365' in which:
        root = RAW / 'places365'; pl = sorted(str(p) for p in root.rglob('*.jpg'))
        save('places365', pd.DataFrame(dict(label=['/'.join(Path(p).relative_to(root).parts[1:-1]) for p in pl], path=pl, src='', src_row=-1)))
    if 'quickdraw' in which:
        qd = []
        for f in sorted((RAW / 'quickdraw').glob('*.npy')):
            qd += [(f.stem, f'qd:{f.stem}:{i}') for i in range(len(np.load(f, mmap_mode='r')))]
        save('quickdraw', pd.DataFrame(qd, columns=['label', 'path']).assign(src='', src_row=-1))
    jdump(A / 'lists.json', rec)


# ------------------------------------------------------------------ embedding
def _model():
    import torch
    from transformers import AutoModel
    return AutoModel.from_pretrained(str(DINO_DIR), dtype=torch.bfloat16).cuda().eval()


def _embed(model, paths, batch=128, workers=20, every=200, tag=''):
    import torch
    out = np.empty((len(paths), 1536), np.float16); t = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as ex, torch.no_grad():
        nxt = [ex.submit(load_one, p) for p in paths[0:batch]]
        for k, a in enumerate(range(0, len(paths), batch)):
            b = min(len(paths), a + batch)
            cur = np.stack([f.result() for f in nxt])
            nxt = [ex.submit(load_one, p) for p in paths[b:b + batch]]   # the next batch loads while the GPU works
            x = torch.from_numpy(cur).to('cuda', dtype=torch.bfloat16, non_blocking=True)
            o = torch.nn.functional.normalize(model(pixel_values=x).last_hidden_state[:, 0].float(), dim=1)
            out[a:b] = o.cpu().numpy().astype(np.float16)
            if k % every == 0:
                log(f'embed {tag} {b:,}/{len(paths):,} ({b / max(time.monotonic() - t, 1e-3):.0f} img/s)')
    return out


def pca(x):
    from basemap.recipe.build import apply_frozen_pca
    m = np.load(PCA_MODEL); mean, comps = np.ascontiguousarray(m['mean'], np.float32), np.ascontiguousarray(m['components'], np.float32)
    y, r = apply_frozen_pca(np.asarray(x, np.float32), mean, comps); return y.astype(np.float16), r


def verify_bl():
    import pandas as pd
    old = pd.read_parquet(SURG / 's0' / 'bl250k' / 'meta.parquet'); rng = np.random.default_rng(1)
    idx = np.sort(rng.choice(len(old), 1000, replace=False)); paths = old['path'].iloc[idx].tolist()
    g = lease('verify-bl', need_mib=12000)
    try:
        model = _model(); x = _embed(model, paths, tag='verify-bl'); del model
    finally:
        g.release()
    d_old = np.asarray(np.load(SURG / 's0' / 'bl250k' / 'dino1536.f16.npy', mmap_mode='r')[idx], np.float32)
    p_old = np.asarray(np.load(SURG / 's0' / 'bl250k' / 'pca768.f16.npy', mmap_mode='r')[idx], np.float32)
    p_new = pca(x)[0].astype(np.float32); x = x.astype(np.float32)
    cd = (x * d_old).sum(1); cp = (p_new * p_old).sum(1)
    rec = dict(n=1000, rows='bl250k rows rng(1).choice(250000, 1000)', dino_cos=dict(min=float(cd.min()), median=float(np.median(cd)), mean=float(cd.mean())),
               dino_max_abs=float(np.abs(x - d_old).max()), dino_identical_rows=int((np.abs(x - d_old).max(1) == 0).sum()),
               pca_cos=dict(min=float(cp.min()), median=float(np.median(cp))), pca_max_abs=float(np.abs(p_new - p_old).max()),
               pca_identical_rows=int((np.abs(p_new - p_old).max(1) == 0).sum()))
    jdump(A / 'verify-bl.json', rec); log('verify-bl', json.dumps(rec))
    assert cd.min() > 0.99, 'BL vectors do not reproduce'


def embed(colls):
    import pandas as pd
    import torch
    todo = []
    for k in colls:
        m = pd.read_parquet(A / k / 'meta.parquet'); new = np.flatnonzero(m['src_row'].values < 0)
        for p in range(0, len(new), PART):
            f = A / k / f'part-{p // PART:04d}.dino.f16.npy'
            if not f.exists():
                todo.append((k, p // PART, new[p:p + PART], m['path'].values))
    log('parts to embed', len(todo), sum(len(t[2]) for t in todo), 'images')
    if not todo:
        return
    g = lease('embed', need_mib=12000)
    try:
        model = _model(); t = time.monotonic(); done = 0
        for k, pi, rows, paths in todo:
            x = _embed(model, [paths[i] for i in rows], tag=f'{k}/{pi}')
            np.save(A / k / f'part-{pi:04d}.rows.npy', rows); f = A / k / f'part-{pi:04d}.dino.f16.npy'; np.save(str(f) + '.tmp.npy', x); os.rename(str(f) + '.tmp.npy', f)
            done += len(rows); log(f'part {k}/{pi} saved; {done:,} images in {time.monotonic() - t:.0f}s ({done / (time.monotonic() - t):.0f}/s)')
        del model; torch.cuda.empty_cache()
    finally:
        g.release()


def assemble(which=ORDER):
    import pandas as pd
    rec = json.loads((A / 'assemble.json').read_text()) if (A / 'assemble.json').exists() else {}
    for k in which:
        m = pd.read_parquet(A / k / 'meta.parquet'); n = len(m); f = A / k / 'pca768.f16.npy'
        if f.exists() and np.load(f, mmap_mode='r').shape[0] == n:
            rec[k] = json.loads((A / k / 'assemble.json').read_text()); continue
        P = np.zeros((n, 768), np.float16); have = np.zeros(n, bool); ret = np.full(n, np.nan, np.float32)
        reuse = m['src_row'].values >= 0
        if reuse.any():
            src = SURG / m['src'].values[reuse][0] / 'pca768.f16.npy'; P[reuse] = np.load(src, mmap_mode='r')[m['src_row'].values[reuse]]; have[reuse] = True
        for pf in sorted((A / k).glob('part-*.dino.f16.npy')):
            rows = np.load(str(pf).replace('.dino.f16.npy', '.rows.npy')); y, r = pca(np.load(pf)); P[rows] = y; ret[rows] = r; have[rows] = True
        assert have.all(), f'{k}: {int((~have).sum())} rows without a vector'
        nr = np.linalg.norm(P.astype(np.float32), axis=1); assert np.abs(nr - 1).max() < 1e-2
        np.save(f, P); rec[k] = dict(n=n, reused=int(reuse.sum()), embedded=int((~reuse).sum()), pca_ret_new_mean=float(np.nanmean(ret)) if (~reuse).any() else None,
                                      zero_images=int((np.abs(P.astype(np.float32)).sum(1) == 0).sum()))
        jdump(A / k / 'assemble.json', rec[k]); log('assemble', k, rec[k])
    jdump(A / 'assemble.json', rec)


# ------------------------------------------------------------------ thumbnails
def _thumb(p):
    from PIL import Image
    try:
        with open_image(p) as im:
            im = im.convert('RGB'); im.thumbnail((128, 128), Image.LANCZOS); b = io.BytesIO(); im.save(b, 'WEBP', quality=80, method=4); return b.getvalue()
    except Exception:
        return b''


def thumbs(colls):
    import pandas as pd
    from multiprocessing import get_context
    T = OUT / 'thumbs'; T.mkdir(exist_ok=True)
    for k in colls:
        blob = T / f'{k}.blob'; offp = T / f'{k}.offsets.u64'
        if offp.exists():
            continue
        paths = pd.read_parquet(A / k / 'meta.parquet')['path'].tolist(); off = np.zeros(len(paths) + 1, np.uint64); t = time.monotonic(); bad = 0
        with open(str(blob) + '.tmp', 'wb') as f, get_context('fork').Pool(int(os.environ.get('W104_TPROCS', '20'))) as pool:
            for i, b in enumerate(pool.imap(_thumb, paths, chunksize=256)):
                f.write(b); off[i + 1] = off[i] + len(b); bad += not b
                if i % 200000 == 0:
                    log('thumbs', k, i, len(paths), round(time.monotonic() - t), 's')
        os.rename(str(blob) + '.tmp', blob); off.astype('<u8').tofile(offp)
        jdump(T / f'{k}.json', dict(n=len(paths), bytes=int(off[-1]), empty=bad, px=128, fmt='WebP q80 method 4, longest side 128 (Lanczos)', seconds=round(time.monotonic() - t)))
        log('thumbs', k, len(paths), int(off[-1]), 'bytes', bad, 'empty')


if __name__ == '__main__':
    c = sys.argv[1]; rest = sys.argv[2:]
    if c == 'dl':
        {'gz2': dl_gz2, 'nih': dl_nih, 'places': dl_places, 'quickdraw': dl_quickdraw}[rest[0]]()
    elif c == 'lists':
        lists(rest or list(ORDER))
    elif c == 'verify-bl':
        verify_bl()
    elif c == 'embed':
        embed(rest or list(ORDER))
    elif c == 'assemble':
        assemble(rest or list(ORDER))
    elif c == 'thumbs':
        thumbs(rest or list(ORDER))
