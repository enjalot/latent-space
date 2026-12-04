"""Phase 4 on gsv (CPU-only, 0 local GPU, 0 Colab CUs):
Build the complete verified LAION-Audio-XL 365M hexmap-2 text+audio bundle with:
  1. `tax_l1` & `tax_l3` acoustic purity @15 appended to score_365m.json.
  2. Unified compact records (`records/audioxl.{rec,off}`) + `titles.{bin,off}` streamed from compact columnar
     metadata arrays enriched with full medoid captions & URLs (zero trailing newline!).
  3. Fast `rooms.npz` + `step_layout`.
  4. Fast acoustic taxonomic naming across ALL 5 tiers (45 families, ~220 sub-families, 1,800 regions,
     ~32k districts, ~1M cells) — $0 API cost!
  5. Complete `hexmap` bundle, bake (with sub-families + text), info, joint-1 facets (`Sound class`, `Language`,
     `Duration`, `License`), and verify.
  6. Installs `baked/waveforms.bin.gz` + `baked/opus/{opus_cells.bin, opus_*.opuspack, opus_meta.json.gz}`
     remapped from centroid_id -> live cell_id so the viewer renders 32-bin waveforms & plays 3s Opus hover clips!
  7. Mirrors verified bundle & scores to `gdrive:audioxl365m/bundle/audioxl365m/`.
"""
from __future__ import annotations

import gzip
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

REPO = Path('/home/enjalot/code/latent-hunt-lab-text2d')
BASEMAP = Path('/home/enjalot/code/latent-basemap-worktrees/recipe-v2-20261129')
WORK = Path('/data2/hunt-lab/hexmap/build/audioxl365m')
OUT = Path('/data2/hunt-lab/hexmap')
CONFIG = REPO / 'configs' / 'audioxl365m_gsv.toml'
REMOTE = 'gdrive:audioxl365m'

sys.path.insert(0, str(REPO / 'pipeline'))
sys.path.insert(0, str(BASEMAP))
sys.path.insert(0, str(REPO / 'pipeline/scale/colab_treeoflife233m'))

from run_phase4_gsv import fast_cut_rooms_kmeans, rclone_cmd  # noqa: E402


def clean_label(s: str, max_len: int = 28) -> str:
    s = ' '.join(str(s or '').replace('_', ' ').split()).strip()
    if len(s) <= max_len:
        return s
    cut = s[:max_len - 1].rsplit(' ', 1)[0]
    return cut if len(cut) >= max_len // 2 else s[:max_len]


def stream_audio_records(N: int, meta_dir: Path, out_dir: Path) -> None:
    """Stream compact JSON records (NO trailing newline) + titles from columnar arrays + medoid captions."""
    rec_p = out_dir / 'audioxl.rec'
    off_p = out_dir / 'audioxl.off'
    tit_p = out_dir / 'titles.bin'
    toff_p = out_dir / 'titles.off'
    if rec_p.exists() and off_p.exists() and tit_p.exists() and toff_p.exists():
        print('records/audioxl.{rec,off} & titles.{bin,off} already built — skipping.', flush=True)
        return

    t0 = time.monotonic()
    voc = json.loads((meta_dir / 'vocabs.json').read_text())
    vl1 = voc['tax_l1']
    vl3 = voc['tax_l3']
    vlg = voc['lang_id']
    vdu = voc['dur_bin']
    vlc = voc['lic_id']
    vsc = voc['src_id']

    a_l1 = np.load(meta_dir / 'tax_l1.u8.npy', mmap_mode='r')
    a_l3 = np.load(meta_dir / 'tax_l3.u16.npy', mmap_mode='r')
    a_lg = np.load(meta_dir / 'lang_id.u8.npy', mmap_mode='r')
    a_du = np.load(meta_dir / 'dur_bin.u8.npy', mmap_mode='r')
    a_lc = np.load(meta_dir / 'lic_id.u8.npy', mmap_mode='r')
    a_sc = np.load(meta_dir / 'src_id.u8.npy', mmap_mode='r')

    # Load rich captions/URLs for medoid rows (~10M rows)
    rich_map: dict[int, tuple[str, str]] = {}
    mp = meta_dir / 'medoid_records.parquet'
    if mp.exists():
        tbl = pq.read_table(mp, columns=['row', 'short_caption', 'url', 'youtube_id'])
        rr = tbl['row'].to_numpy(zero_copy_only=False)
        rc = tbl['short_caption'].to_pylist()
        ru = tbl['url'].to_pylist()
        ry = tbl['youtube_id'].to_pylist()
        for r_i, cap, u, yt in zip(rr.tolist(), rc, ru, ry):
            link = u if u else (f'https://www.youtube.com/watch?v={yt}' if yt else '')
            rich_map[int(r_i)] = ((cap or '').strip(), link)
        print(f'Loaded {len(rich_map):,} rich medoid captions/URLs in {time.monotonic()-t0:.1f}s', flush=True)

    offs = np.empty(N + 1, dtype=np.uint64)
    toffs = np.empty(N + 1, dtype=np.uint64)
    offs[0] = 0
    toffs[0] = 0
    pb = 0
    tb = 0

    CHUNK = 1_000_000
    with open(rec_p, 'wb', buffering=16 * 1024 * 1024) as fr, open(tit_p, 'wb', buffering=8 * 1024 * 1024) as ft:
        for s in range(0, N, CHUNK):
            e = min(N, s + CHUNK)
            l1 = a_l1[s:e].tolist()
            l3 = a_l3[s:e].tolist()
            lg = a_lg[s:e].tolist()
            du = a_du[s:e].tolist()
            lc = a_lc[s:e].tolist()
            sc = a_sc[s:e].tolist()
            rbuf = []
            tbuf = []
            for j in range(e - s):
                gi = s + j
                s1 = vl1[l1[j]]
                s3 = vl3[l3[j]]
                slg = vlg[lg[j]]
                sdu = vdu[du[j]]
                slc = vlc[lc[j]]
                ssc = vsc[sc[j]]
                rich = rich_map.get(gi)
                if rich and rich[0]:
                    title = rich[0]
                    link = rich[1]
                else:
                    title = f'{s3} · {s1}' if (s3 and s1 and s3 != s1) else (s3 or s1 or 'Audio clip')
                    link = rich[1] if rich else ''
                d = {'t': title}
                if s1: d['l1'] = s1
                if s3: d['l3'] = s3
                if slg: d['lg'] = slg
                if sdu: d['du'] = sdu
                if slc: d['lc'] = slc
                if ssc: d['ds'] = ssc
                if link: d['u'] = link
                b = json.dumps(d, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                bt = title[:120].encode('utf-8')
                rbuf.append(b)
                tbuf.append(bt)
                pb += len(b)
                tb += len(bt)
                offs[gi + 1] = pb
                toffs[gi + 1] = tb
            fr.write(b''.join(rbuf))
            ft.write(b''.join(tbuf))
            if (s // CHUNK + 1) % 50 == 0 or e == N:
                print(f'  streamed {e:,}/{N:,} records ({pb/2**30:.2f} GiB, {time.monotonic()-t0:.0f}s)', flush=True)

    offs.astype('<u8').tofile(off_p)
    toffs.astype('<u8').tofile(toff_p)
    print(f'Built audioxl.{{rec,off}} ({pb/2**30:.2f} GiB) + titles in {time.monotonic()-t0:.1f}s!', flush=True)


def build_audio_names_and_celltext(cfg, meta_dir: Path, map_v2: Path) -> None:
    """Fast deterministic acoustic taxonomic naming across ALL 5 tiers (45 fam, ~220 subfam, 1,800 cl, ~32k dist, ~1M cells)."""
    from hexmap import hexlib as H
    from hexmap import text as TX
    from sklearn.cluster import KMeans

    w = cfg.target_work('base')
    tw = w / 'text'
    tw.mkdir(parents=True, exist_ok=True)
    names_p = w / 'names.json'
    subf_p = w / 'subfamilies.json'
    if names_p.exists() and subf_p.exists() and (tw / 'celltext.txt').exists() and (tw / 'districts.json').exists():
        print('Audio names, subfamilies, districts, and celltext already built — skipping.', flush=True)
        return

    t0 = time.monotonic()
    voc = json.loads((meta_dir / 'vocabs.json').read_text())
    vl1, vl3 = voc['tax_l1'], voc['tax_l3']
    a_l1 = np.load(meta_dir / 'tax_l1.u8.npy', mmap_mode='r')
    a_l3 = np.load(meta_dir / 'tax_l3.u16.npy', mmap_mode='r')
    cell_mm = np.load(map_v2 / 'cell.i32.npy', mmap_mode='r')
    med = np.load(map_v2 / 'top10_medoids.npz')['rows']  # (M, 10)

    lay = np.load(w / 'layout.npz')
    coc = lay['cell_of_cent']
    ccl = lay['ccl']
    fam = lay['fam']
    cq, cr = lay['cq'], lay['cr']
    nc = len(cq)
    n_cl = int(ccl.max()) + 1
    n_fam = int(fam.max()) + 1
    N = len(cell_mm)

    # 1. Cell text (1M live cells) from top-10 medoids' majority tax_l3 / tax_l1!
    cent_of_cell = np.empty(nc, dtype=np.int64)
    live = np.flatnonzero(coc >= 0)
    cent_of_cell[coc[live]] = live

    cell_l3 = np.zeros(nc, dtype=np.uint16)
    cell_l1 = np.zeros(nc, dtype=np.uint8)
    cell_texts = [''] * nc
    for ci in range(nc):
        cent = int(cent_of_cell[ci])
        mrows = med[cent]
        mrows = mrows[mrows >= 0]
        if len(mrows) == 0:
            cell_texts[ci] = 'Audio'
            continue
        c3 = Counter(int(x) for x in a_l3[mrows] if x > 0)
        c1 = Counter(int(x) for x in a_l1[mrows] if x > 0)
        if c3:
            top3 = c3.most_common(1)[0][0]
            cell_l3[ci] = top3
            cell_texts[ci] = clean_label(vl3[top3], 30)
        elif c1:
            top1 = c1.most_common(1)[0][0]
            cell_l1[ci] = top1
            cell_texts[ci] = clean_label(vl1[top1], 30)
        else:
            cell_texts[ci] = 'Sound'
        if c1:
            cell_l1[ci] = c1.most_common(1)[0][0]
    (tw / 'celltext.txt').write_text('\n'.join(cell_texts))

    # 2. Districts (~32k parent level-15 nodes)
    counts = np.bincount(coc[cell_mm], minlength=nc)
    cd = TX.cent_district(cfg.work / 'map')
    raw = cd[cent_of_cell]
    ids, cell_d = np.unique(raw, return_inverse=True)
    nd = len(ids)
    xy = H.hex_center(cq, cr)
    dn = np.bincount(cell_d, weights=counts, minlength=nd).astype(np.int64)
    dcells = np.bincount(cell_d, minlength=nd)
    cen = np.stack([np.bincount(cell_d, weights=xy[:, j] * counts, minlength=nd) for j in range(2)], 1) / np.maximum(dn, 1)[:, None]
    d2 = ((xy - cen[cell_d]) ** 2).sum(1)
    o = np.lexsort((d2, cell_d))
    first = o[np.r_[True, cell_d[o][1:] != cell_d[o][:-1]]]

    oc = np.argsort(cell_d, kind='stable')
    st = np.searchsorted(cell_d[oc], np.arange(nd + 1))
    dist_recs = []
    for d in range(nd):
        cs_d = oc[st[d]:st[d + 1]]
        t3 = Counter()
        t1 = Counter()
        for c_i in cs_d:
            w_c = int(counts[c_i])
            if cell_l3[c_i] > 0: t3[int(cell_l3[c_i])] += w_c
            if cell_l1[c_i] > 0: t1[int(cell_l1[c_i])] += w_c
        if t3:
            dname = clean_label(vl3[t3.most_common(1)[0][0]], 26)
        elif t1:
            dname = clean_label(vl1[t1.most_common(1)[0][0]], 26)
        else:
            dname = f'Sound Group {d + 1}'
        dist_recs.append(dict(id=d, name=dname, how='taxonomy', n=int(dn[d]), n_cells=int(dcells[d]), cell=int(first[d])))
    np.save(tw / 'cell_district.i32.npy', cell_d.astype(np.int32))
    (tw / 'districts.json').write_text(json.dumps(dist_recs, ensure_ascii=False))

    # 3. 1,800 Clusters, 45 Families, and ~220 Spatial Sub-Families from strided exact row voting (~3.65M rows!)
    cl_l3 = [Counter() for _ in range(n_cl)]
    cl_l1 = [Counter() for _ in range(n_cl)]
    fam_l1 = [Counter() for _ in range(n_fam)]
    fam_l3 = [Counter() for _ in range(n_fam)]
    STRIDE = 100
    idx = np.arange(0, N, STRIDE)
    cells_s = coc[cell_mm[idx]]
    cls_s = ccl[cells_s]
    fms_s = fam[cls_s]
    s_l1 = a_l1[idx]
    s_l3 = a_l3[idx]
    for cl_i, fm_i, x1, x3 in zip(cls_s.tolist(), fms_s.tolist(), s_l1.tolist(), s_l3.tolist()):
        if x3 > 0:
            cl_l3[cl_i][x3] += 1
            fam_l3[fm_i][x3] += 1
        if x1 > 0:
            cl_l1[cl_i][x1] += 1
            fam_l1[fm_i][x1] += 1

    cl_names, cl_extra = [], []
    seen: dict[str, int] = {}
    for k in range(n_cl):
        t3 = cl_l3[k].most_common(2)
        t1 = cl_l1[k].most_common(1)
        if t3:
            base = clean_label(vl3[t3[0][0]], 24)
            alt = clean_label(vl3[t3[1][0]], 20) if len(t3) > 1 else (clean_label(vl1[t1[0][0]], 20) if t1 else '')
        elif t1:
            base = clean_label(vl1[t1[0][0]], 24)
            alt = ''
        else:
            base, alt = f'Sound Region {k}', ''
        nm = base
        if nm in seen and alt and alt != base:
            nm = clean_label(f'{base} · {alt}', 26)
        if nm in seen:
            seen[nm] += 1
            nm = f'{clean_label(base, 22)} {seen[nm]}'
        else:
            seen[nm] = 1
        cl_names.append(nm)
        cl_extra.append({'tax_l1': vl1[t1[0][0]] if t1 else '', 'tax_l3': vl3[t3[0][0]] if t3 else ''})

    fam_names = []
    seen_f: dict[str, int] = {}
    for f in range(n_fam):
        t1 = fam_l1[f].most_common(2)
        t3 = fam_l3[f].most_common(2)
        if t1 and t3:
            a_s = clean_label(vl1[t1[0][0]], 16)
            b_s = clean_label(vl3[t3[0][0]], 16)
            cand = a_s if a_s.lower() == b_s.lower() else clean_label(f'{a_s} · {b_s}', 26)
        elif t1:
            cand = clean_label(vl1[t1[0][0]], 26)
        else:
            cand = f'Audio Family {f}'
        if cand in seen_f:
            seen_f[cand] += 1
            cand = f'{clean_label(cand, 23)} {seen_f[cand]}'
        else:
            seen_f[cand] = 1
        fam_names.append(cand)

    names_p.write_text(json.dumps({
        'clusters': cl_names, 'how': ['taxonomy'] * n_cl, 'extra': cl_extra,
        'families': fam_names, 'family_how': ['taxonomy'] * n_fam,
        'counts': {'taxonomy': n_cl}, 'family_counts': {'taxonomy': n_fam},
    }, indent=1, ensure_ascii=False))

    subfamilies = []
    sf_id = 0
    for fid in range(n_fam):
        f_cls = [k for k in range(n_cl) if int(fam[k]) == fid]
        if not f_cls:
            continue
        k_sub = max(1, min(6, round(len(f_cls) / 8.0)))
        pts = np.array([xy[ccl == k].mean(axis=0) for k in f_cls], dtype=np.float64)
        wts = np.array([float((ccl == k).sum()) for k in f_cls], dtype=np.float64)
        labels = (np.arange(len(f_cls)) % k_sub) if (k_sub == 1 or len(f_cls) <= k_sub) else KMeans(n_clusters=k_sub, n_init=5, random_state=fid).fit_predict(pts, sample_weight=wts)
        for s in range(k_sub):
            members = [f_cls[i] for i in range(len(f_cls)) if labels[i] == s]
            if not members:
                continue
            mc = np.isin(ccl, members)
            sub_xy = xy[mc]
            c3 = Counter()
            c1 = Counter()
            for k in members:
                c3.update(cl_l3[k]); c1.update(cl_l1[k])
            if c3:
                top2 = c3.most_common(2)
                sname = clean_label(vl3[top2[0][0]], 26)
            elif c1:
                sname = clean_label(vl1[c1.most_common(1)[0][0]], 26)
            else:
                sname = clean_label(cl_names[members[0]], 26)
            subfamilies.append({
                'id': sf_id, 'family': fid, 'name': sname, 'clusters': members,
                'n': int(mc.sum()), 'n_cells': int(mc.sum()),
                'label': [round(float(sub_xy[:, 0].mean()), 2), round(float(sub_xy[:, 1].mean()), 2)],
                'anchor': [round(float(sub_xy[:, 0].mean()), 2), round(float(sub_xy[:, 1].mean()), 2)],
                'bbox': [round(float(sub_xy[:, 0].min()), 2), round(float(sub_xy[:, 1].min()), 2),
                         round(float(sub_xy[:, 0].max()), 2), round(float(sub_xy[:, 1].max()), 2)],
            })
            sf_id += 1
    subf_p.write_text(json.dumps(subfamilies, indent=1, ensure_ascii=False))
    print(f'Audio 5-tier naming done in {time.monotonic()-t0:.1f}s: {n_fam} fam, {len(subfamilies)} subfam, {n_cl} cl, {nd:,} dist, {nc:,} cells', flush=True)


def fast_write_audio_facets(cfg, meta_dir: Path, bdir: Path) -> None:
    """Vectorized numpy replacement for HS.step_facets (~25s instead of 2.5h of JSON parsing on 365M rows).
    Writes byte-identical baked/facets/<key>.bin(.gz) + joint-1 tables and updates manifest.json(.gz)."""
    from hexmap import facets as HF
    from hexmap.bake import index_bundle
    from hexmap.writer import MEM, Members

    out = bdir / 'baked' / 'facets'
    if (out / 'joint.json').exists() and (out / 'sound_class.bin.gz').exists():
        print('Audio facets + joint-1 already built — skipping.', flush=True)
        return

    t0 = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    man_p = bdir / 'manifest.json'
    man = json.loads(man_p.read_text())
    specs = cfg.raw.get('facets') or []
    voc = json.loads((meta_dir / 'vocabs.json').read_text())
    field_map = {
        'l1': ('tax_l1.u8.npy', 'tax_l1'),
        'lg': ('lang_id.u8.npy', 'lang_id'),
        'du': ('dur_bin.u8.npy', 'dur_bin'),
        'lc': ('lic_id.u8.npy', 'lic_id'),
    }

    M = Members(bdir, man)
    mem = M.all()
    nc = len(M.idx) - 1
    n_mem = len(mem)
    cell_of = np.repeat(np.arange(nc, dtype=np.int32), np.diff(M.idx) // MEM.itemsize)
    loc = np.array(mem['ref'], dtype=np.int64, copy=True)
    del mem
    print(f'Loaded {n_mem:,} members across {nc:,} cells in {time.monotonic()-t0:.1f}s', flush=True)

    HF._BINS.clear()
    facets_meta = {}
    CHUNK = 1 << 23  # 8.4M rows per chunk
    for spec in specs:
        key = spec['key']
        field = spec['field']
        npy_name, voc_key = field_map[field]
        arr = np.load(meta_dir / npy_name, mmap_mode='r')
        vlist = voc[voc_key]
        nv_raw = len(vlist)

        # Count raw vocab IDs directly via fast chunked bincount (vocab id 0 == '' == missing)
        raw_cnt = np.zeros(nv_raw, dtype=np.int64)
        for a in range(0, n_mem, CHUNK):
            raw_cnt += np.bincount(arr[loc[a:a + CHUNK]], minlength=nv_raw)

        # Order non-empty values (vocab id >= 1 with non-empty string) by descending frequency
        valid_ids = [i for i in range(1, nv_raw) if vlist[i] and raw_cnt[i] > 0]
        valid_ids.sort(key=lambda i: (-int(raw_cnt[i]), i))
        mx = int(spec.get('max_values', 64))
        top_ids = valid_ids[:mx]
        vals = [str(vlist[i]) for i in top_ids]
        has_other = len(valid_ids) > mx
        if has_other:
            vals.append('Other')
        nv = len(vals)

        # Build LUT: raw vocab id -> facet column (nv == no value)
        lut = np.full(nv_raw, nv, dtype=np.uint16)
        for col_i, vid in enumerate(top_ids):
            lut[vid] = col_i
        if has_other:
            other_col = nv - 1
            for vid in valid_ids[mx:]:
                lut[vid] = other_col

        b = np.empty(n_mem, dtype=np.uint8 if nv + 1 <= 256 else np.uint16)
        cnt = np.zeros((nc, nv + 1), dtype=np.int64)
        for a in range(0, n_mem, CHUNK):
            e = min(n_mem, a + CHUNK)
            part = lut[arr[loc[a:e]]]
            b[a:e] = part
            np.add.at(cnt, (cell_of[a:e], part), 1)

        HF._BINS[key] = (b, nv + 1)
        tbl = np.minimum(cnt, 65535).astype('<u2')
        rel = f'baked/facets/{key}.bin'
        (bdir / rel).write_bytes(tbl.tobytes())
        (bdir / (rel + '.gz')).write_bytes(gzip.compress(tbl.tobytes(), 6, mtime=0))
        tot = cnt.sum(0)
        facets_meta[key] = dict(
            label=spec.get('label', key),
            kind='category',
            field=field,
            value_field=field,
            values=vals,
            collections=['audioxl'],
            file=rel,
            dtype='<u2',
            layout=f'cells x {nv + 1}: the pictures with each value (in `values` order), then the pictures with none; counts saturate at 65535',
            totals=[int(x) for x in tot[:nv]],
            no_value=int(tot[nv]),
            pictures=int(tot.sum()),
            saturated_cells=int((cnt > 65535).any(1).sum()),
        )
        print(f'  facet {key}: {nv} values, no_value={int(tot[nv]):,}/{int(tot.sum()):,} ({time.monotonic()-t0:.1f}s)', flush=True)

    del loc
    man.setdefault('baked', {})['facets'] = facets_meta
    man['baked']['facets_joint'] = HF.write_joint(bdir, [s['key'] for s in specs], cell_of, nc)
    HF._BINS.clear()
    man_p.write_text(json.dumps(man, indent=1))
    (bdir / 'manifest.json.gz').write_bytes(gzip.compress(man_p.read_bytes(), 9))
    index_bundle(bdir)
    print(f'Fast vectorized audio facets + joint-1 complete in {time.monotonic()-t0:.1f}s!', flush=True)


def install_waveforms_and_opus(cfg, opus_src: Path, bdir: Path) -> None:
    """Remap waveforms & repack Opus clips into spatial 16×16 tile shards (`audio-opus-2`) for zero-RTT instant hover."""
    import struct
    from hexmap.bake import index_bundle
    if not (opus_src / 'waveforms.bin').exists() or not (opus_src / 'opus_cells.bin').exists():
        print('Opus/waveform artifacts not present yet — skipping audio_opus install.', flush=True)
        return

    t0 = time.monotonic()
    lay = np.load(cfg.target_work('base') / 'layout.npz')
    coc = lay['cell_of_cent']
    cq = lay['cq']
    cr = lay['cr']
    nc = len(cq)
    cent_of_cell = np.empty(nc, dtype=np.int64)
    live = np.flatnonzero(coc >= 0)
    cent_of_cell[coc[live]] = live

    M = 1 << 20
    wf_cent = np.fromfile(opus_src / 'waveforms.bin', dtype=np.uint8).reshape(M, 33)
    wf_cell = np.ascontiguousarray(wf_cent[cent_of_cell])
    wf_gz_p = bdir / 'baked' / 'waveforms.bin.gz'
    wf_gz_p.write_bytes(gzip.compress(wf_cell.tobytes(), compresslevel=9))

    idx_dt = np.dtype([('shard', '<u2'), ('res', '<u2'), ('length', '<u4'), ('offset', '<u8')])
    idx_cent = np.fromfile(opus_src / 'opus_cells.bin', dtype=idx_dt)
    idx_cell = np.ascontiguousarray(idx_cent[cent_of_cell])

    # Load all source opus shards once (~553 MiB) to repack spatially by 16×16 (tq, tr) tile in ~5 seconds!
    src_shards = sorted(opus_src.glob('opus_*.opuspack'))
    shard_bytes = {int(sp.stem.split('_')[1]): sp.read_bytes() for sp in src_shards}

    TS = 16
    SHIFT = 4
    has_cells = np.flatnonzero(idx_cell['length'] > 0)
    n_packed = int(len(has_cells))

    # Group audio-bearing cells by spatial tile (tq, tr) = (q >> 4, r >> 4)
    tiles: dict[tuple[int, int], list[int]] = {}
    for ci in has_cells.tolist():
        key = (int(cq[ci]) >> SHIFT, int(cr[ci]) >> SHIFT)
        tiles.setdefault(key, []).append(ci)

    opus_dst = bdir / 'baked' / 'opus'
    opus_dst.mkdir(parents=True, exist_ok=True)
    # Remove any old arrival-ordered shards or legacy index before writing spatial tile shards
    for old in list(opus_dst.glob('opus_*.opuspack')) + list(opus_dst.glob('opus_tile_*.atiles')):
        old.unlink(missing_ok=True)
    (opus_dst / 'opus_cells.bin').unlink(missing_ok=True)

    SHARD_CAP = 64 * 1024 * 1024
    tile_idx_dt = np.dtype([
        ('tq', '<i2'), ('tr', '<i2'),
        ('shard', '<u2'), ('count', '<u2'),
        ('byte_len', '<u4'), ('byte_off', '<u8'),
    ])
    sorted_keys = sorted(tiles.keys())
    tile_idx = np.zeros(len(sorted_keys), dtype=tile_idx_dt)

    shard_id = 0
    cur_buf = bytearray()
    total_audio_bytes = 0

    def flush_tile_shard():
        nonlocal shard_id, cur_buf
        if not cur_buf:
            return
        (opus_dst / f'opus_tile_{shard_id:04d}.atiles').write_bytes(cur_buf)
        shard_id += 1
        cur_buf = bytearray()

    for ti, (tq, tr) in enumerate(sorted_keys):
        cids = tiles[(tq, tr)]
        # Tile wire format:
        #   <u2 count, <u2 0
        #   count × (<u4 cell_id, <u4 rel_off, <u4 byte_len)   [12 bytes per entry]
        #   concatenated Ogg/Opus clip bytes (rel_off is relative to start of clip payload)
        n_c = len(cids)
        hdr = bytearray(4 + 12 * n_c)
        struct.pack_into('<HH', hdr, 0, n_c, 0)
        payload = bytearray()
        for j, ci in enumerate(cids):
            rec = idx_cell[ci]
            sh = int(rec['shard'])
            ln = int(rec['length'])
            of = int(rec['offset'])
            clip = shard_bytes[sh][of:of + ln]
            struct.pack_into('<III', hdr, 4 + 12 * j, ci, len(payload), ln)
            payload.extend(clip)
        blob = bytes(hdr) + bytes(payload)
        if cur_buf and len(cur_buf) + len(blob) > SHARD_CAP:
            flush_tile_shard()
        off = len(cur_buf)
        cur_buf.extend(blob)
        total_audio_bytes += len(blob)
        tile_idx[ti] = (tq, tr, shard_id, n_c, len(blob), off)

    flush_tile_shard()
    del shard_bytes

    tiles_bin_p = opus_dst / 'audio_tiles.bin'
    tiles_gz_p = opus_dst / 'audio_tiles.bin.gz'
    tiles_bin_p.write_bytes(tile_idx.tobytes())
    tiles_gz_p.write_bytes(gzip.compress(tile_idx.tobytes(), compresslevel=9))

    # Remap opus_meta.json.gz keys from centroid_id -> cell_id
    meta_src = opus_src / 'opus_meta.json.gz'
    if meta_src.exists():
        raw_m = json.loads(gzip.decompress(meta_src.read_bytes()).decode('utf-8'))
        remapped = {}
        for k_str, v in raw_m.items():
            ci = int(coc[int(k_str)])
            if ci >= 0:
                remapped[str(ci)] = v
        (opus_dst / 'opus_meta.json.gz').write_bytes(gzip.compress(json.dumps(remapped, separators=(',', ':')).encode('utf-8'), 9))

    man_p = bdir / 'manifest.json'
    man = json.loads(man_p.read_text())
    man.setdefault('baked', {})['audio_opus'] = {
        'version': 'audio-opus-2',
        'waveforms': 'baked/waveforms.bin.gz',
        'waveform_stride': 33,
        'n_bins': 32,
        'tile_size': TS,
        'tiles': 'baked/opus/audio_tiles.bin.gz',
        'n_tiles': len(sorted_keys),
        'tile_shard_pattern': 'baked/opus/opus_tile_{shard:04d}.atiles',
        'n_shards': shard_id,
        'meta': 'baked/opus/opus_meta.json.gz',
        'cells_packed': n_packed,
        'total_cells': nc,
        'hover_duration_s': 2.0,
        'duration_s': 3.0,
        'codec': 'audio/ogg; codecs=opus',
    }
    man_p.write_text(json.dumps(man, indent=1))
    (bdir / 'manifest.json.gz').write_bytes(gzip.compress(man_p.read_bytes(), 9))
    index_bundle(bdir)
    print(
        f'Installed audio-opus-2 into {bdir} in {time.monotonic()-t0:.1f}s: '
        f'{n_packed:,}/{nc:,} cells across {len(sorted_keys):,} {TS}x{TS} tiles '
        f'in {shard_id} shards ({total_audio_bytes/2**20:.1f} MiB), '
        f'tiles_idx={tiles_gz_p.stat().st_size/1024:.1f} KiB gz, wf={wf_gz_p.stat().st_size/2**20:.2f} MiB gz',
        flush=True,
    )


def main():
    t0 = time.monotonic()
    map_v2 = WORK / 'map_v2_2d'
    meta_dir = WORK / 'meta'
    opus_dir = WORK / 'opus'
    rec_dir = WORK / 'records'
    for d in (WORK, map_v2, meta_dir, opus_dir, rec_dir):
        d.mkdir(parents=True, exist_ok=True)

    dl_flags = ['--transfers=8', '--multi-thread-streams=4', '--multi-thread-cutoff=64M', '--drive-chunk-size=256M']
    if not (WORK / 'shards_index.json').exists():
        rclone_cmd(['copyto', f'{REMOTE}/shards_index.json', str(WORK / 'shards_index.json')])
    si = json.loads((WORK / 'shards_index.json').read_text())
    N = int(si['total_rows'])

    if not (map_v2 / 'layer.f32.npy').exists():
        print('Fetching map_v2_2d/ & levels/ from Drive...', flush=True)
        rclone_cmd(['copy', f'{REMOTE}/map_v2_2d', str(map_v2), *dl_flags])
        rclone_cmd(['copy', f'{REMOTE}/levels', str(map_v2 / 'levels'), *dl_flags])
    for exp_s, cnt_s in (('15', '32768'), ('18', '262144'), ('20', '1048576')):
        src_l = map_v2 / 'levels' / exp_s
        dst_l = map_v2 / 'levels' / cnt_s
        if src_l.exists() and not dst_l.exists():
            os.symlink(src_l.resolve(), dst_l)
    if not (map_v2 / 'top15.i32.npy').exists():
        c1 = np.load(map_v2 / 'cell.i32.npy', mmap_mode='r')
        np.save(map_v2 / 'top15.i32.npy', c1.reshape(-1, 1))

    if not (meta_dir / 'vocabs.json').exists():
        print('Fetching meta/ from Drive...', flush=True)
        rclone_cmd(['copy', f'{REMOTE}/meta', str(meta_dir), *dl_flags])
    if not (opus_dir / 'opus_summary.json').exists():
        print('Fetching opus/ (waveforms + .opuspack shards) from Drive...', flush=True)
        rclone_cmd(['copy', f'{REMOTE}/opus', str(opus_dir), *dl_flags])

    # Merge audio_purity.json into score_365m.json
    score_p = map_v2 / 'score_365m.json'
    purity_p = meta_dir / 'audio_purity.json'
    if score_p.exists() and purity_p.exists():
        sc = json.loads(score_p.read_text())
        sc['audio_purity@15'] = json.loads(purity_p.read_text())
        score_p.write_text(json.dumps(sc, indent=2))

    # Stream records & titles
    stream_audio_records(N, meta_dir, rec_dir)

    # Monkey-patch fast_cut_rooms_kmeans & run hexmap CPU pipeline
    import basemap.recipe.rooms as BR
    BR.cut_rooms_kmeans = fast_cut_rooms_kmeans
    import hexmap.config as HC
    import hexmap.recipe as HR
    import hexmap.steps as HS

    cfg = HC.load(CONFIG)
    m = cfg.work / 'map'
    rec_p = cfg.work / 'map.json'
    if not ((m / 'rooms.npz').exists() and rec_p.exists()):
        print('== map (base) [fast gsv path]', flush=True)
        if not (m / 'layer.f32.npy').exists():
            m.mkdir(parents=True, exist_ok=True)
            for f in ('levels', 'top15.i32.npy', 'cos1.f32.npy', 'parents.npz'):
                if (map_v2 / f).exists() and not (m / f).exists():
                    os.symlink((map_v2 / f).resolve(), m / f)
            for f in ('recipe.json', 'top.npy', 'world.npz', 'layer.f32.npy'):
                shutil.copyfile(map_v2 / f, m / f)
            HR.scale_map(cfg, m)
        if not (m / 'rooms.npz').exists():
            W = np.load(m / 'world.npz')['W']
            c_mass = HR.finest_mass(m, len(W))
            k_rooms = max(256, int(round(N / float(cfg.sec('recipe').get('target_room_size', 22000)))))
            node_room, _ = fast_cut_rooms_kmeans(W, c_mass, k_rooms, seed=0)
            np.save(cfg.work / 'room-labels.i32.npy', node_room.astype(np.int32))
            rmass, rcen, rrad = BR.room_stats(W, c_mass, node_room, int(node_room.max()) + 1)
            np.savez(
                m / 'rooms.npz',
                c_mass=c_mass, node_room=node_room, node_room_display=node_room,
                rmass=rmass, rmass_home=rmass, rcen=rcen, rcen_home=rcen,
                rrad=rrad, rrad_home=rrad, rspaced=rcen, rspaced_home=rcen,
                centroid_radii=np.zeros(len(W), np.float32),
            )
            print(f'rooms.npz written ({int(node_room.max())+1:,} rooms)!', flush=True)
        rec_p.write_text(json.dumps(dict(
            mode='existing',
            recipe=json.loads((m / 'recipe.json').read_text()),
            scale=json.loads((m / 'scale.json').read_text()),
            seconds=round(time.monotonic() - t0, 1),
        ), indent=1))

    os.environ['HEXMAP_THREADS'] = '16'
    bdir = cfg.bundle_dir('base')
    if not (cfg.target_work('base') / 'layout.npz').exists():
        HS.step_layout(cfg, 'base')
    build_audio_names_and_celltext(cfg, meta_dir, map_v2)
    if not (bdir / 'cells.bin').exists():
        HS.step_bundle(cfg, 'base')

    if not (bdir / 'subfamilies.json').exists():
        shutil.copy2(cfg.target_work('base') / 'subfamilies.json', bdir / 'subfamilies.json')
    if not (bdir / 'baked' / 'blocks.json').exists():
        HS.step_bake(cfg, 'base')
    if not (bdir / 'baked' / 'info' / 'cells.bin').exists():
        HS.step_info(cfg, 'base')
    fast_write_audio_facets(cfg, meta_dir, bdir)
    install_waveforms_and_opus(cfg, opus_dir, bdir)
    HS.step_verify(cfg, 'base')

    # Clean up large temporary record/title files after verify passes to keep /data2 lean
    for tmpf in (rec_dir / 'audioxl.rec', rec_dir / 'audioxl.off', rec_dir / 'titles.bin', rec_dir / 'titles.off'):
        tmpf.unlink(missing_ok=True)

    if '--skip-mirror' not in sys.argv:
        print('Mirroring verified audioxl365m bundle to Drive...', flush=True)
        rclone_cmd(['copy', str(bdir), f'{REMOTE}/bundle/audioxl365m', '--transfers=6', '--drive-chunk-size=256M'])
        if score_p.exists():
            rclone_cmd(['copyto', str(score_p), f'{REMOTE}/map_v2_2d/score_365m.json'])
    print(f'RUNG 2 (LAION-Audio-XL 365M) PHASE 4 COMPLETE in {(time.monotonic()-t0)/60:.1f} min!', flush=True)


if __name__ == '__main__':
    main()
