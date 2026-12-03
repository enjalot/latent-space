"""Phase 4 on gsv (CPU-only, 0 local GPU, 0 Colab CUs):
Build the complete verified TreeOfLife-233M hexmap-2 bundle with:
  1. 7-rank Taxonomic Purity @15 (species -> kingdom) appended to score_233m.json.
  2. Unified compact records (`records/treeoflife.{rec,off}`) streamed from the 47 zstd Parquets.
  3. Representative-only cell thumbnails (`fetch_rep_thumbs.py`: 1 live 128px WebP per live hexagon, ~3.2 GB!).
  4. Automatic biological taxonomic naming (45 families, ~220 sub-families, 1,800 regions; $0 API cost).
  5. Complete `hexmap` bundle, bake (with sub-families + far mosaic + sheets), info, joint-1 facets, and verify.
  6. Mirror verified bundle to `gdrive:treeoflife233m/bundle/treeoflife233m/`.
"""
from __future__ import annotations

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
WORK = Path('/data2/hunt-lab/hexmap/build/treeoflife233m')
OUT = Path('/data2/hunt-lab/hexmap')
CONFIG = REPO / 'configs' / 'treeoflife233m_gsv.toml'
REMOTE = 'gdrive:treeoflife233m'

sys.path.insert(0, str(REPO / 'pipeline'))
sys.path.insert(0, str(BASEMAP))

RANKS = ['species', 'genus', 'family', 'order', 'class', 'phylum', 'kingdom']


def rclone_cmd(args: list[str], retries: int = 4) -> None:
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            subprocess.run(['rclone', *args], check=True)
            return
        except subprocess.CalledProcessError as e:
            last_err = e
            print(f'[rclone retry {attempt}/{retries}] {args[:3]}', flush=True)
            time.sleep(min(30, 5 * attempt))
    raise RuntimeError(f'rclone failed: {args}: {last_err}')


def fast_cut_rooms_kmeans(node_pos: np.ndarray, node_mass: np.ndarray, k_rooms: int, seed: int = 0, init_centers=None):
    from scipy.spatial import cKDTree
    pos = np.asarray(node_pos, np.float64)
    w = np.maximum(np.asarray(node_mass, np.float64), 1e-6)
    k = min(int(k_rooms), int((node_mass > 0).sum()))
    if k <= 1:
        lab = np.zeros(len(pos), dtype=np.int32)
        cen = (pos * w[:, None]).sum(axis=0, keepdims=True) / w.sum()
        return lab, cen
    if k >= 256 and len(pos) >= 50000:
        rng = np.random.default_rng(seed)
        active = np.ptp(pos, axis=0) > 0
        if not active.any():
            active[:] = True
        pos_q = np.ascontiguousarray(pos[:, active], np.float64)
        if init_centers is not None:
            cen = np.asarray(init_centers, np.float64).copy()
            k = len(cen)
        else:
            p = w / w.sum()
            idx = rng.choice(len(pos), size=k, replace=False, p=p)
            cen = pos[idx].copy()
        lab = np.full(len(pos), -1, dtype=np.int32)
        for it in range(50):
            _, new_lab = cKDTree(np.ascontiguousarray(cen[:, active], np.float64)).query(pos_q, k=1, workers=-1)
            new_lab = new_lab.astype(np.int32, copy=False)
            changed = int((new_lab != lab).sum())
            lab = new_lab
            wsum = np.bincount(lab, weights=w, minlength=k)
            alive = wsum > 0
            for j in range(pos.shape[1]):
                cen[alive, j] = np.bincount(lab, weights=w * pos[:, j], minlength=k)[alive] / wsum[alive]
            dead = np.flatnonzero(~alive)
            if len(dead):
                cen[dead] = pos[rng.choice(len(pos), size=len(dead), replace=(len(dead) > len(pos)))]
            if it >= 3 and changed < max(10, len(pos) // 10000):
                break
        return lab, cen.astype(np.float64)
    from sklearn.cluster import KMeans
    if init_centers is not None:
        km = KMeans(n_clusters=len(init_centers), init=np.asarray(init_centers, np.float64), n_init=1, random_state=seed, max_iter=100)
    else:
        km = KMeans(n_clusters=k, init='k-means++', n_init=2, random_state=seed, max_iter=100)
    lab = km.fit_predict(pos, sample_weight=w).astype(np.int32)
    return lab, km.cluster_centers_.astype(np.float64)


def compute_taxonomic_purity(shards_index: dict, rec_dir: Path, eval_dir: Path, map_v2: Path) -> dict:
    """Compute 7-rank taxonomic purity @15 (species -> kingdom) on q4096 map neighbors."""
    score_p = map_v2 / 'score_233m.json'
    score = json.loads(score_p.read_text())
    if 'taxonomic_purity@15' in score:
        return score['taxonomic_purity@15']

    print('Computing 7-rank taxonomic purity @15 across 4,096 eval queries...', flush=True)
    q_tax = pq.read_table(eval_dir / 'q4096_taxa.parquet')
    map15 = np.load(map_v2 / 'q4096_map15.i64.npy')  # (4096, 15)
    need_sorted = np.unique(map15.ravel())
    row_to_tax: dict[int, tuple] = {}

    for sh in shards_index['shards']:
        sid = int(sh['shard_id'])
        sr = int(sh['start_row'])
        nr = int(sh['n_rows'])
        lo = int(np.searchsorted(need_sorted, sr, side='left'))
        hi = int(np.searchsorted(need_sorted, sr + nr, side='left'))
        if hi <= lo:
            continue
        loc_need = (need_sorted[lo:hi] - sr).astype(np.int64)
        pf = pq.ParquetFile(rec_dir / f'rec_{sid:02d}.parquet')
        rcur = 0
        pi = 0
        nloc = len(loc_need)
        for batch in pf.iter_batches(batch_size=131072, columns=RANKS):
            bn = batch.num_rows
            if pi >= nloc:
                break
            cols = [batch.column(c).to_pylist() for c in RANKS]
            while pi < nloc and loc_need[pi] < rcur + bn:
                pos = int(loc_need[pi] - rcur)
                row_to_tax[int(sr + loc_need[pi])] = tuple(cols[r][pos] or '' for r in range(len(RANKS)))
                pi += 1
            rcur += bn

    q_cols = [q_tax.column(c).to_pylist() for c in RANKS]
    purity = {}
    for ri, rank in enumerate(RANKS):
        vals = []
        for qi in range(len(map15)):
            qt = (q_cols[ri][qi] or '').strip()
            if not qt:
                continue
            hits = sum(1 for nb in map15[qi] if (row_to_tax.get(int(nb), ('',) * 7)[ri] or '').strip() == qt)
            vals.append(hits / 15.0)
        purity[rank] = {'purity_pct': round(100.0 * float(np.mean(vals)), 2), 'n_labeled_queries': len(vals)}

    score['taxonomic_purity@15'] = purity
    score_p.write_text(json.dumps(score, indent=2))
    print(f'[TAXONOMIC PURITY @15] {json.dumps(purity, indent=2)}', flush=True)
    return purity


def stream_records_file(shards_index: dict, rec_dir: Path, out_dir: Path) -> None:
    """Stream 47 zstd Parquets -> hexmap records/treeoflife.{rec,off} (newline JSON per row)."""
    rec_p = out_dir / 'treeoflife.rec'
    off_p = out_dir / 'treeoflife.off'
    if rec_p.exists() and off_p.exists():
        print('records/treeoflife.{rec,off} already built — skipping.', flush=True)
        return

    t0 = time.monotonic()
    N = int(shards_index['total_rows'])
    offs = np.empty(N + 1, dtype=np.uint64)
    offs[0] = 0
    pos_byte = 0
    row_i = 0

    cols = ['common_name', 'scientific_name', 'kingdom', 'phylum', 'class', 'order', 'family', 'img_type', 'source_dataset', 'identifier']
    with open(rec_p, 'wb', buffering=8 * 1024 * 1024) as fp:
        for sh in shards_index['shards']:
            sid = int(sh['shard_id'])
            pf = pq.ParquetFile(rec_dir / f'rec_{sid:02d}.parquet')
            for batch in pf.iter_batches(batch_size=65536, columns=cols):
                bn = batch.num_rows
                c_lists = [batch.column(c).to_pylist() for c in cols]
                lines = []
                for j in range(bn):
                    cn = (c_lists[0][j] or '').strip()
                    sn = (c_lists[1][j] or '').strip()
                    title = cn if cn else (sn if sn else 'Organism')
                    d = {'t': title}
                    if sn: d['sn'] = sn
                    if c_lists[2][j]: d['k'] = c_lists[2][j]
                    if c_lists[3][j]: d['p'] = c_lists[3][j]
                    if c_lists[4][j]: d['c'] = c_lists[4][j]
                    if c_lists[5][j]: d['o'] = c_lists[5][j]
                    if c_lists[6][j]: d['f'] = c_lists[6][j]
                    if c_lists[7][j]: d['it'] = c_lists[7][j]
                    if c_lists[8][j]: d['ds'] = c_lists[8][j]
                    if c_lists[9][j]: d['u'] = c_lists[9][j]
                    b = json.dumps(d, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                    lines.append(b)
                    pos_byte += len(b)
                    row_i += 1
                    offs[row_i] = pos_byte
                fp.write(b''.join(lines))
            if (sid + 1) % 10 == 0 or sid == shards_index['n_shards'] - 1:
                print(f'  streamed records shard {sid+1}/{shards_index["n_shards"]} ({row_i:,} rows, {pos_byte/2**30:.2f} GiB, {time.monotonic()-t0:.0f}s)', flush=True)

    assert row_i == N, f'row mismatch {row_i} vs {N}'
    offs.astype('<u8').tofile(off_p)
    print(f'Built records/treeoflife.{{rec,off}} ({pos_byte/2**30:.2f} GiB) in {time.monotonic()-t0:.1f}s!', flush=True)


def build_taxonomic_names(cfg, shards_index: dict, rec_dir: Path, cell_mm: np.ndarray) -> None:
    """Deterministic $0 biological taxonomic naming for 1,800 clusters, ~220 sub-families, and 45 families!"""
    w = cfg.target_work('base')
    names_p = w / 'names.json'
    subf_p = w / 'subfamilies.json'
    if names_p.exists() and subf_p.exists():
        print('names.json & subfamilies.json already built — skipping.', flush=True)
        return

    t0 = time.monotonic()
    lay = np.load(w / 'layout.npz')
    cell_of_cent = lay['cell_of_cent']
    ccl = lay['ccl']
    fam = lay['fam']
    cq, cr = lay['cq'], lay['cr']
    n_cl = int(ccl.max()) + 1
    n_fam = int(fam.max()) + 1

    # Sample up to 2M evenly spaced rows across all 47 shards for fast, exact taxonomic voting
    cl_votes = [Counter() for _ in range(n_cl)]
    cl_fam_votes = [Counter() for _ in range(n_cl)]
    cl_ord_votes = [Counter() for _ in range(n_cl)]
    fam_cls_votes = [Counter() for _ in range(n_fam)]
    fam_ord_votes = [Counter() for _ in range(n_fam)]
    fam_kin_votes = [Counter() for _ in range(n_fam)]

    STRIDE = 100  # ~2.33M sampled rows -> ~1,300 samples/cluster, < 10s runtime!
    for sh in shards_index['shards']:
        sid = int(sh['shard_id'])
        sr = int(sh['start_row'])
        nr = int(sh['n_rows'])
        pf = pq.ParquetFile(rec_dir / f'rec_{sid:02d}.parquet')
        rcur = 0
        for batch in pf.iter_batches(batch_size=131072, columns=['common_name', 'family', 'order', 'class', 'kingdom']):
            bn = batch.num_rows
            idx = np.arange(0, bn, STRIDE)
            if len(idx) == 0:
                rcur += bn
                continue
            grows = sr + rcur + idx
            cents = cell_mm[grows]
            cells = cell_of_cent[cents]
            cls = ccl[cells]
            fms = fam[cls]
            cn = batch.column(0).to_pylist()
            fa = batch.column(1).to_pylist()
            od = batch.column(2).to_pylist()
            kl = batch.column(3).to_pylist()
            kg = batch.column(4).to_pylist()
            for j, cl_i, fm_i in zip(idx.tolist(), cls.tolist(), fms.tolist()):
                if cl_i < 0:
                    continue
                if cn[j]: cl_votes[cl_i][cn[j].strip()] += 1
                if fa[j]: cl_fam_votes[cl_i][fa[j].strip()] += 1
                if od[j]:
                    cl_ord_votes[cl_i][od[j].strip()] += 1
                    fam_ord_votes[fm_i][od[j].strip()] += 1
                if kl[j]: fam_cls_votes[fm_i][kl[j].strip()] += 1
                if kg[j]: fam_kin_votes[fm_i][kg[j].strip()] += 1
            rcur += bn

    def clean_label(s: str, max_len: int = 26) -> str:
        s = ' '.join(s.split()).strip()
        if len(s) <= max_len:
            return s
        return s[:max_len - 1].rsplit(' ', 1)[0] if ' ' in s[:max_len] else s[:max_len]

    # Name 1,800 clusters from majority family/common_name/order, disambiguating siblings cleanly
    cl_names = []
    cl_extra = []
    seen: dict[str, int] = {}
    for k in range(n_cl):
        top_cn = cl_votes[k].most_common(2)
        top_fa = cl_fam_votes[k].most_common(2)
        top_od = cl_ord_votes[k].most_common(1)
        if top_cn and top_fa and top_cn[0][0].lower() != top_fa[0][0].lower():
            base = clean_label(top_cn[0][0], 24)
            alt = clean_label(top_fa[0][0], 24)
        elif top_fa:
            base = clean_label(top_fa[0][0], 24)
            alt = clean_label(top_od[0][0], 24) if top_od else ''
        elif top_od:
            base = clean_label(top_od[0][0], 24)
            alt = ''
        else:
            base = f'Taxa Group {k}'
            alt = ''
        nm = base
        if nm in seen and alt and alt != base:
            nm = clean_label(f'{base} ({alt})', 26)
        if nm in seen:
            seen[nm] += 1
            nm = f'{clean_label(base, 22)} {seen[nm]}'
        else:
            seen[nm] = 1
        cl_names.append(nm)
        cl_extra.append({'taxon_family': top_fa[0][0] if top_fa else '', 'taxon_order': top_od[0][0] if top_od else ''})

    # Name 45 families from majority class + top orders / kingdom
    fam_names = []
    seen_f: dict[str, int] = {}
    for f in range(n_fam):
        tc = fam_cls_votes[f].most_common(2)
        to = fam_ord_votes[f].most_common(2)
        tk = fam_kin_votes[f].most_common(1)
        if tc and to:
            cand = clean_label(f'{tc[0][0]} · {to[0][0]}', 26)
        elif tc:
            cand = clean_label(tc[0][0], 26)
        elif tk:
            cand = clean_label(tk[0][0], 26)
        else:
            cand = f'Clade {f}'
        if cand in seen_f:
            seen_f[cand] += 1
            cand = f'{clean_label(cand, 23)} {seen_f[cand]}'
        else:
            seen_f[cand] = 1
        fam_names.append(cand)

    rec = {
        'clusters': cl_names,
        'how': ['taxonomy'] * n_cl,
        'extra': cl_extra,
        'families': fam_names,
        'family_how': ['taxonomy'] * n_fam,
        'counts': {'taxonomy': n_cl},
        'family_counts': {'taxonomy': n_fam},
    }
    names_p.write_text(json.dumps(rec, indent=1, ensure_ascii=False))

    # Build ~220 spatial sub-families (4-6 per family via weighted k-means on cluster centers)
    from sklearn.cluster import KMeans
    from hexmap import hexlib as H
    xy = H.hex_center(cq, cr)
    subfamilies = []
    sf_id = 0
    for fid in range(n_fam):
        f_cls = [k for k in range(n_cl) if int(fam[k]) == fid]
        if not f_cls:
            continue
        k_sub = max(1, min(6, round(len(f_cls) / 8.0)))
        # Cluster centroids + cell counts
        c_pts = []
        c_w = []
        for k in f_cls:
            m = (ccl == k)
            c_pts.append(xy[m].mean(axis=0))
            c_w.append(float(m.sum()))
        pts = np.array(c_pts, dtype=np.float64)
        wts = np.array(c_w, dtype=np.float64)
        if k_sub == 1 or len(f_cls) <= k_sub:
            labels = np.arange(len(f_cls)) % k_sub
        else:
            labels = KMeans(n_clusters=k_sub, n_init=5, random_state=fid).fit_predict(pts, sample_weight=wts)
        for s in range(k_sub):
            members = [f_cls[i] for i in range(len(f_cls)) if labels[i] == s]
            if not members:
                continue
            m_cells = np.isin(ccl, members)
            sub_xy = xy[m_cells]
            anchor = [round(float(sub_xy[:, 0].mean()), 2), round(float(sub_xy[:, 1].mean()), 2)]
            bbox = [round(float(sub_xy[:, 0].min()), 2), round(float(sub_xy[:, 1].min()), 2),
                    round(float(sub_xy[:, 0].max()), 2), round(float(sub_xy[:, 1].max()), 2)]
            # Majority order / family across member clusters
            oc = Counter()
            fc = Counter()
            for k in members:
                oc.update(cl_ord_votes[k])
                fc.update(cl_fam_votes[k])
            if oc and fc:
                sname = clean_label(f'{oc.most_common(1)[0][0]} · {fc.most_common(1)[0][0]}', 26)
            elif oc:
                sname = clean_label(oc.most_common(1)[0][0], 26)
            else:
                sname = clean_label(cl_names[members[0]], 26)
            subfamilies.append({
                'id': sf_id,
                'family': fid,
                'name': sname,
                'clusters': members,
                'n': int(m_cells.sum()),
                'n_cells': int(m_cells.sum()),
                'label': anchor,
                'anchor': anchor,
                'bbox': bbox,
            })
            sf_id += 1
    subf_p.write_text(json.dumps(subfamilies, indent=1, ensure_ascii=False))
    print(f'Taxonomic names built in {time.monotonic()-t0:.1f}s: {n_fam} families, {len(subfamilies)} sub-families, {n_cl} clusters', flush=True)


def main():
    t0 = time.monotonic()
    map_v2 = WORK / 'map_v2_2d'
    rec_shards = WORK / 'records_shards'
    rec_dir = WORK / 'records'
    eval_dir = WORK / 'eval'
    for d in (WORK, map_v2, rec_shards, rec_dir, eval_dir):
        d.mkdir(parents=True, exist_ok=True)

    dl_flags = ['--transfers=8', '--multi-thread-streams=4', '--multi-thread-cutoff=64M', '--drive-chunk-size=256M']

    # 1. Fetch shards_index, map_v2_2d, levels, eval, records_shards (~12 GB total!)
    rclone_cmd(['copyto', f'{REMOTE}/shards_index.json', str(WORK / 'shards_index.json')])
    shards_index = json.loads((WORK / 'shards_index.json').read_text())
    N = int(shards_index['total_rows'])

    if not (map_v2 / 'layer.f32.npy').exists():
        print('Fetching map_v2_2d/ & levels/ & eval/ from Drive...', flush=True)
        rclone_cmd(['copy', f'{REMOTE}/map_v2_2d', str(map_v2), *dl_flags])
        rclone_cmd(['copy', f'{REMOTE}/levels', str(map_v2 / 'levels'), *dl_flags])
        rclone_cmd(['copy', f'{REMOTE}/eval', str(eval_dir), '--include', 'q4096*', *dl_flags])
    for exp_s, cnt_s in (('15', '32768'), ('18', '262144'), ('20', '1048576')):
        src_l = map_v2 / 'levels' / exp_s
        dst_l = map_v2 / 'levels' / cnt_s
        if src_l.exists() and not dst_l.exists():
            os.symlink(src_l.resolve(), dst_l)

    # Create hexmap-compatible 1-column top15.i32.npy view from cell.i32.npy (zero extra copy of 15 cols!)
    if not (map_v2 / 'top15.i32.npy').exists():
        c1 = np.load(map_v2 / 'cell.i32.npy', mmap_mode='r')
        np.save(map_v2 / 'top15.i32.npy', c1.reshape(-1, 1))

    if len(list(rec_shards.glob('rec_*.parquet'))) < shards_index['n_shards']:
        print('Fetching records_shards/ (~5.1 GB) from Drive...', flush=True)
        rclone_cmd(['copy', f'{REMOTE}/records_shards', str(rec_shards), *dl_flags])

    # 2. Compute 7-rank Taxonomic Purity @15
    compute_taxonomic_purity(shards_index, rec_shards, eval_dir, map_v2)

    # 3. Build representative-only thumbnail store (12 diverse 256px WebPs per live hexagon, sorted first in members!)
    per_cell = int(os.environ.get('TOL_PER_CELL', '12'))
    thumb_px = int(os.environ.get('TOL_THUMB_PX', '256'))
    store_work = WORK / 'stores' / 'treeoflife'
    store_dir = OUT / 'stores' / 'treeoflife233m' / 'treeoflife'
    need_fetch = not (store_work / 'store.json').exists()
    if not need_fetch:
        cur_st = json.loads((store_work / 'store.json').read_text())
        if int(cur_st.get('px', 0)) < thumb_px or int(cur_st.get('rep_thumbs', 0)) < 1_500_000 * (per_cell > 1):
            print(f'Upgrading thumbnail store from {cur_st.get("px")}px ({cur_st.get("rep_thumbs"):,} thumbs) -> {per_cell}/cell @ {thumb_px}px...', flush=True)
            need_fetch = True
            # Stage into clean work/store folders when upgrading so existing live map stays readable until swap
            stage_work = WORK / 'stores' / f'treeoflife_{per_cell}x{thumb_px}'
            stage_dir = OUT / 'stores' / f'treeoflife233m_{per_cell}x{thumb_px}' / 'treeoflife'
            subprocess.run([
                sys.executable, '-u', str(REPO / 'pipeline/scale/colab_treeoflife233m/fetch_rep_thumbs.py'),
                '--medoids', str(map_v2 / 'top10_medoids.npz'),
                '--cell-assign', str(map_v2 / 'cell.i32.npy'),
                '--max-cands', '28',
                '--shards-index', str(WORK / 'shards_index.json'),
                '--records-dir', str(rec_shards),
                '--store-dir', str(stage_dir),
                '--work-store', str(stage_work),
                '--per-cell', str(per_cell), '--px', str(thumb_px), '--concurrency', '256', '--per-host', '48',
            ], check=True)
            # Atomic swap into canonical store paths once staged store is 100% complete
            for src, dst in ((stage_dir, store_dir), (stage_work, store_work)):
                bak = dst.with_name(dst.name + '.prev128')
                if bak.exists():
                    shutil.rmtree(bak)
                if dst.exists():
                    dst.rename(bak)
                src.rename(dst)
            # Fix dir path inside store.json after rename
            sj = json.loads((store_work / 'store.json').read_text())
            sj['dir'] = str(store_dir)
            (store_work / 'store.json').write_text(json.dumps(sj, indent=1))
            # Force bundle/bake/info/facets rebuild so members sort the 12 thumbs first and 256px atlas sheets regenerate
            os.environ['TOL_FORCE_REBUNDLE'] = '1'
            need_fetch = False
    if need_fetch:
        print(f'Running polite representative-only thumbnail fetcher ({per_cell} live {thumb_px}px WebPs per live cell)...', flush=True)
        subprocess.run([
            sys.executable, '-u', str(REPO / 'pipeline/scale/colab_treeoflife233m/fetch_rep_thumbs.py'),
            '--medoids', str(map_v2 / 'top10_medoids.npz'),
            '--cell-assign', str(map_v2 / 'cell.i32.npy'),
            '--max-cands', '28',
            '--shards-index', str(WORK / 'shards_index.json'),
            '--records-dir', str(rec_shards),
            '--store-dir', str(store_dir),
            '--work-store', str(store_work),
            '--per-cell', str(per_cell), '--px', str(thumb_px), '--concurrency', '128', '--per-host', '32',
        ], check=True)

    # 4. Stream unified hexmap records file
    stream_records_file(shards_index, rec_shards, rec_dir)

    # 5. Monkey-patch fast_cut_rooms_kmeans & build fast rooms.npz + run full hexmap pipeline on CPU!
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
            k_rooms = max(256, int(round(N / float(cfg.sec('recipe').get('target_room_size', 15000)))))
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
            print(f'rooms.npz written ({int(node_room.max())+1:,} rooms) in fast mode!', flush=True)
        rec_p.write_text(json.dumps(dict(
            mode='existing',
            recipe=json.loads((m / 'recipe.json').read_text()),
            scale=json.loads((m / 'scale.json').read_text()),
            seconds=round(time.monotonic() - t0, 1),
        ), indent=1))

    os.environ['HEXMAP_THREADS'] = '16'
    HS.step_layout(cfg, 'base')

    cell_mm = np.load(map_v2 / 'cell.i32.npy', mmap_mode='r')
    build_taxonomic_names(cfg, shards_index, rec_shards, cell_mm)

    force_rebundle = os.environ.get('TOL_FORCE_REBUNDLE') == '1'
    if force_rebundle:
        cfg.raw['_force'] = True
    HS.step_bundle(cfg, 'base')
    bdir = cfg.bundle_dir('base')
    shutil.copy2(cfg.target_work('base') / 'subfamilies.json', bdir / 'subfamilies.json')
    if force_rebundle or not (bdir / 'baked' / 'blocks.json').exists():
        HS.step_bake(cfg, 'base')
    if force_rebundle or not (bdir / 'baked' / 'info' / 'cells.bin').exists():
        HS.step_info(cfg, 'base')
    HS.step_facets(cfg, 'base')
    HS.step_verify(cfg, 'base')

    # Mirror verified bundle & scores to Drive
    print('Mirroring verified treeoflife233m bundle to Drive...', flush=True)
    rclone_cmd(['copy', str(bdir), f'{REMOTE}/bundle/treeoflife233m', '--transfers=6', '--drive-chunk-size=256M'])
    rclone_cmd(['copyto', str(map_v2 / 'score_233m.json'), f'{REMOTE}/map_v2_2d/score_233m.json'])
    print(f'RUNG 1 (TreeOfLife-233M) PHASE 4 COMPLETE in {(time.monotonic()-t0)/60:.1f} min!', flush=True)


if __name__ == '__main__':
    main()
