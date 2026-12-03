"""Stage 4: fetch classes, per-cell candidates, YouTube load analysis, district quilts.

Inputs (all local): meta/*.npy facets, map/top15 + base/layout (row -> cell), map_v2_2d/cos1 (row-to-centroid cosine),
map_v2_2d/top10_medoids.npz, meta/medoid_records.parquet, bundle waveforms (which cells have a clip),
base/text/cell_district.i32.npy, and the stage 1-2 outputs under sample_plan/rows/.
Success probabilities per fetch class come from --p-json (liveness.json from s5_liveness.py); priors when absent.

Outputs under sample_plan/: candidates.parquet, district_candidates.parquet, tables/*.json used by s6_report.py.

Score of a candidate row r in cell c (all terms in [0, 1]):
  rep   = Phi((cos1[r] - mean_c) / std_c)              # how central the row is in its cell (cos1 = cosine to centroid)
  tax   = 1 if tax_l1[r] == majority tax_l1 of c else 0
  dur   = 1 if clip length >= 3 s, 0.7 if 2-3 s, 0.3 if < 2 s, 0.6 unknown
  sil   = 1 - silence_pct (0.7 unknown)
  Q     = 0.5 rep + 0.2 tax + 0.15 dur + 0.15 sil
  score = P[class] * (0.4 + 0.6 Q) - load[class] + reuse
  load  = 0.10 youtube, 0.02 web_file, 0 otherwise           # cost of rate limiting / politeness, beyond rot
  reuse = 0.03 * min(3, other uncovered cells this YouTube video can serve)  (YouTube only)
A cell's list = up to 3 non-YouTube candidates (distinct media items; the best row of each non-YouTube class first, lowest-risk
class first, then by score) + best YouTube candidates (distinct videos) to 5. s6_finalize.py then sets `rank` = try order. Reserving YouTube slots keeps the last stage of the plan possible for every cell.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from scipy.special import ndtr

B = Path('/data2/hunt-lab/hexmap/build/audioxl365m')
BUNDLE = Path('/data2/hunt-lab/hexmap/audioxl365m')
SP = B / 'sample_plan'
R = SP / 'rows'
T = SP / 'tables'

# fetch classes
CLS = {0: 'none', 1: 'hosted_nc', 2: 'hosted_os', 3: 'hf_file', 4: 'hf_tar', 5: 'inst_file', 6: 'web_file',
       7: 'youtube', 8: 'page'}
KIND_OF = {1: 'hosted', 2: 'hosted', 3: 'file', 4: 'file', 5: 'file', 6: 'file', 7: 'youtube', 8: 'page', 0: 'page'}
PRIOR_P = {'hosted_nc': 0.98, 'hosted_os': 0.98, 'hf_file': 0.8, 'hf_tar': 0.9, 'inst_file': 0.8, 'web_file': 0.5,
           'youtube': 0.8, 'page': 0.0, 'none': 0.0}
LOAD = {'youtube': 0.10, 'web_file': 0.02}
FETCHABLE = [1, 3, 4, 5, 6, 7]          # classes a per-clip fetch can serve (hosted_os only exists in clip cells)
CRAWL_SRC = {'Common Crawl (bulk)', 'CommonCrawlAudio1', 'CommonCrawlAudio2'}
AUDIO_EXT = r'\.(?:wav|mp3|flac|ogg|m4a|opus|aac|aiff?|wma)$'


def log(*a):
    print(*a, flush=True)


# ----------------------------------------------------------------------------------------------- per-row classes
def page_subclass(url: pd.Series, media: pd.Series) -> np.ndarray:
    host = url.str.extract(r'^https?://([^/]+)', expand=False).fillna('')
    hf = host.eq('huggingface.co')
    arch = media.str.contains(r'\.tar|zip://|\.zip', case=False, regex=True)
    ext = media.str.contains(AUDIO_EXT, case=False, regex=True)
    out = np.full(len(url), 8, np.uint8)
    out[(hf & ~arch & ext).values] = 3
    out[(hf & arch).values] = 4
    # BVD audio tars sit in manually-gated repos (laion/BVD-A-*, academic/non-commercial access by request) under paths
    # that do not match media_id: not fetchable per clip without that access -> page
    out[media.str.startswith('BVD_').values] = 8
    inst = host.isin(['archive.org', 'www.xeno-canto.org', 'xeno-canto.org', 'www.jamendo.com'])
    out[inst.values] = 5
    return out


def derived_url(url: str, media: str, cls: int) -> str:
    """Per-clip URL a fetcher would request (for page-style sources that expose single files)."""
    if cls == 3:
        repo = url.split('huggingface.co/datasets/')[-1].split('/raw/')[0].split('/blob/')[0].strip('/')
        if media.startswith('hf://datasets/'):
            body = media[len('hf://datasets/'):]
            repo_rev, _, path = body.partition('/')
            repo2 = '/'.join(body.split('/')[:2])
            rev = 'main'
            if '@' in repo2:
                repo2, rev = repo2.split('@', 1)
            path = '/'.join(body.split('/')[2:])
            return f'https://huggingface.co/datasets/{repo2}/resolve/{rev}/{path}'
        return f'https://huggingface.co/datasets/{repo}/resolve/main/{media}'
    if cls == 5:
        if 'xeno-canto.org/' in url:
            return f'https://xeno-canto.org/{media}/download'
        if 'jamendo.com/track/' in url:
            return f'https://prod-1.storage.jamendo.com/?trackid={media}&format=mp31'
        if 'archive.org/details/' in url:
            item = url.split('archive.org/details/')[-1].strip('/')
            path = media if not media.startswith(item + '/') else media[len(item) + 1:]
            return f'https://archive.org/download/{item}/{path}'
    return url


def build_classes(N, src_names):
    p = R / 'cls.u8.npy'
    if p.exists():
        return np.load(p)
    kind = np.load(R / 'kind.u8.npy')
    cls = np.zeros(N, np.uint8)
    cls[kind == 1] = 7
    cls[kind == 2] = 6
    del kind
    for f in sorted((R / 'nonyt').glob('*.parquet')):
        t = pq.read_table(f).to_pandas()
        t = t[~(t['url'] == t['media_id'])]          # kind 3 rows only (kind 2 = direct file)
        if len(t):
            cls[t['row'].to_numpy()] = page_subclass(t['url'], t['media_id'])
    h = pq.read_table(R / 'hosted.parquet', columns=['row', 'config']).to_pandas()
    h = h[h.row >= 0]
    cls[h.row[h.config == 'noncommercial'].to_numpy()] = 1
    cls[h.row[h.config != 'noncommercial'].to_numpy()] = 2
    np.save(p, cls)
    return cls


# ----------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--p-json', type=Path, default=SP / 'liveness.json')
    ap.add_argument('--stage', default='all', choices=['all', 'pool'])
    a = ap.parse_args()
    T.mkdir(parents=True, exist_ok=True)
    P = dict(PRIOR_P)
    if a.p_json.exists():
        lv = json.loads(a.p_json.read_text())
        P.update({k: v['p_used'] for k, v in lv['classes'].items() if 'p_used' in v})
        log('P from liveness', P)
    else:
        log('P priors', P)

    voc = json.loads((B / 'meta/vocabs.json').read_text())
    src_names = list(voc['src_id'])
    N = 364_959_166
    cell = np.load(R / 'cell.i32.npy', mmap_mode='r')
    C = 1_046_727

    # cells with a clip today (bundle cell order)
    wf = np.frombuffer(gzip.open(BUNDLE / 'baked/waveforms.bin.gz').read(), np.uint8).reshape(-1, 33)
    has = (wf[:, :32] != 0).any(1)
    assert len(has) == C and int(has.sum()) == 79_831
    np.save(T / 'has_clip.npy', has)

    cls = build_classes(N, src_names)
    log('class rows', {CLS[k]: int(v) for k, v in enumerate(np.bincount(cls, minlength=9))})

    # hosted table: source names for hosted rows (local src_id is 0 for them)
    hosted = pq.read_table(R / 'hosted.parquet').to_pandas()
    hosted = hosted[hosted.row >= 0].drop_duplicates('row')
    hsrc_names = sorted(set(hosted.source.fillna('?')) - set(src_names))
    all_src = src_names + hsrc_names
    s2i = {s: i for i, s in enumerate(all_src)}
    src = np.load(B / 'meta/src_id.u8.npy').astype(np.uint16)
    src[hosted.row.to_numpy()] = hosted.source.fillna('?').map(s2i).to_numpy().astype(np.uint16)
    lic_names = list(voc['lic_id'])
    hl_names = sorted(set(hosted.license.fillna('?')) - set(lic_names))
    all_lic = lic_names + hl_names
    l2i = {s: i for i, s in enumerate(all_lic)}
    lic = np.load(B / 'meta/lic_id.u8.npy').astype(np.uint16)
    lic[hosted.row.to_numpy()] = hosted.license.fillna('?').map(l2i).to_numpy().astype(np.uint16)
    l1_names = list(voc['tax_l1'])
    l1 = np.load(B / 'meta/tax_l1.u8.npy')
    h_l1 = hosted.tax_l1.fillna('').map({s: i for i, s in enumerate(l1_names)}).fillna(0).to_numpy().astype(np.uint8)
    l1[hosted.row.to_numpy()] = np.where(h_l1 > 0, h_l1, l1[hosted.row.to_numpy()])

    # ---------------------------------------------------------------- success probability per (class, source)
    # From the liveness sample (s5): stratum rates for youtube / web_file / inst_file, per-source rates for the HF
    # classes (where repos differ: some tars exist, some paths 404, Emilia is gated), class rate otherwise.
    NSRC_ = len(all_src)
    PT = np.zeros((9, NSRC_)); PL = np.zeros((9, NSRC_)); PH = np.zeros((9, NSRC_))
    lvj = json.loads(a.p_json.read_text()) if a.p_json.exists() else {'classes': {}, 'labels': {}}
    for k in range(9):
        c = lvj['classes'].get(CLS[k], {})
        PT[k] = P.get(CLS[k], 0.0); PL[k] = c.get('p_low', PT[k, 0]); PH[k] = c.get('p_high', PT[k, 0])
    def setp(k, names, label):
        v = lvj['labels'].get(label)
        if v is None:
            return
        ids = [s2i[n] for n in names if n in s2i]
        PT[k, ids] = v['p']; PL[k, ids] = v['lo95']; PH[k, ids] = v['hi95']
    yt_other = [n for n in all_src if n not in ('YouTube (bulk)', 'BVD (bulk)')]
    setp(7, yt_other, 'youtube: other YouTube-based datasets')
    setp(7, ['YouTube (bulk)'], 'youtube: YouTube (bulk)')
    setp(7, ['BVD (bulk)'], 'youtube: BVD (bulk)')
    setp(6, [n for n in all_src if n not in CRAWL_SRC], 'web_file: other direct files')
    setp(6, ['Common Crawl (bulk)'], 'web_file: Common Crawl (bulk)')
    setp(6, ['CommonCrawlAudio1', 'CommonCrawlAudio2'], 'web_file: CommonCrawlAudio1/2')
    setp(5, [n for n in all_src if n not in ('Jamendo',)], 'inst_file: xeno-canto')
    setp(5, [n for n in all_src if n in ('archive.org', 'watkins') or n.startswith('IA_')], 'inst_file: archive.org')
    setp(5, ['Jamendo'], 'inst_file: Jamendo')
    if (SP / 'liveness_sample.csv').exists():
        ls = pd.read_csv(SP / 'liveness_sample.csv')
        ls = ls[~ls.status.astype(str).str.startswith('skipped') & ~ls.get('not_sent', pd.Series(False, index=ls.index)).fillna(False).astype(bool)]
        for (fc, sname), g in ls[ls.fetch_class.isin(['hf_file', 'hf_tar'])].groupby(['fetch_class', 'source']):
            k = 3 if fc == 'hf_file' else 4
            n_, x_ = len(g), int(g.alive.sum())
            p_ = x_ / n_
            zz = 1.96; den = 1 + zz * zz / n_; cen = (p_ + zz * zz / (2 * n_)) / den
            hw = zz * math.sqrt(p_ * (1 - p_) / n_ + zz * zz / (4 * n_ * n_)) / den
            if sname in s2i:
                PT[k, s2i[sname]] = p_; PL[k, s2i[sname]] = max(0, cen - hw); PH[k, s2i[sname]] = min(1, cen + hw)
    PT[[0, 8]] = 0; PL[[0, 8]] = 0; PH[[0, 8]] = 0
    np.save(T / 'p_table.npy', np.stack([PT, PL, PH]))
    (T / 'p_sources.json').write_text(json.dumps(all_src))
    P_MIN = 0.05                     # rows of a (class, source) measured below this are treated as not fetchable

    # ---------------------------------------------------------------- audit tables (per source / licence / class)
    NSRC, NLIC = len(all_src), len(all_lic)
    step = 25_000_000
    cc = np.zeros(C * 9, np.int64)
    cce = np.zeros(C * 9, np.int64)      # same, counting only rows whose (class, source) p >= P_MIN
    sc = np.zeros((NSRC, 9), np.int64)
    src_keys, lic_keys = [], []
    for s0 in range(0, N, step):
        s1 = min(N, s0 + step)
        c = np.asarray(cell[s0:s1]).astype(np.int64)
        sv = src[s0:s1].astype(np.int64)
        lv = lic[s0:s1].astype(np.int64)
        cc += np.bincount(c * 9 + cls[s0:s1], minlength=C * 9)
        okp = PT[cls[s0:s1], sv] >= P_MIN
        cce += np.bincount((c * 9 + cls[s0:s1])[okp], minlength=C * 9)
        sc += np.bincount(sv * 9 + cls[s0:s1], minlength=NSRC * 9).reshape(NSRC, 9)
        k, n = np.unique(c * NSRC + sv, return_counts=True)
        src_keys.append(pd.Series(n, index=k))
        k, n = np.unique(c * NLIC + lv, return_counts=True)
        lic_keys.append(pd.Series(n, index=k))
    cc = cc.reshape(C, 9)
    np.save(T / 'cell_class.i64.npy', cc)
    cce = cce.reshape(C, 9)
    np.save(T / 'cell_class_fetchable.i64.npy', cce)

    def pair_table(parts, NK, names, label):
        s_ = pd.concat(parts).groupby(level=0).sum()
        key = s_.index.to_numpy()
        pc = key // NK
        pk = key % NK
        n_in_cell = np.bincount(pc, minlength=C)
        only_ = n_in_cell[pc] == 1
        tab = pd.DataFrame({label: names,
                            'rows': np.bincount(pk, weights=s_.to_numpy(), minlength=NK).astype(np.int64),
                            'cells': np.bincount(pk, minlength=NK),
                            'cells_only': np.bincount(pk, weights=only_.astype(float), minlength=NK).astype(np.int64),
                            'cells_no_clip': np.bincount(pk, weights=(~has[pc]).astype(float), minlength=NK).astype(np.int64),
                            'cells_no_clip_only': np.bincount(pk, weights=((~has[pc]) & only_).astype(float), minlength=NK).astype(np.int64)})
        return tab

    src_tab = pair_table(src_keys, NSRC, all_src, 'source')
    for k in range(9):
        src_tab[f'n_{CLS[k]}'] = sc[:, k]
    src_tab = src_tab[src_tab.rows > 0].sort_values('rows', ascending=False)
    src_tab.to_csv(T / 'sources_audit.csv', index=False)
    lic_tab = pair_table(lic_keys, NLIC, all_lic, 'licence')
    lic_tab = lic_tab[lic_tab.rows > 0].sort_values('rows', ascending=False)
    lic_tab.to_csv(T / 'licences_audit.csv', index=False)
    del src_keys, lic_keys
    log('audit tables written')

    # ---------------------------------------------------------------- per-cell stats for scoring
    cos1 = np.load(B / 'map_v2_2d/cos1.f32.npy', mmap_mode='r')
    s_sum = np.zeros(C); s_sq = np.zeros(C); s_n = np.zeros(C)
    for s0 in range(0, N, step):
        s1 = min(N, s0 + step)
        c = np.asarray(cell[s0:s1])
        x = np.asarray(cos1[s0:s1], dtype=np.float64)
        s_sum += np.bincount(c, x, C); s_sq += np.bincount(c, x * x, C); s_n += np.bincount(c, minlength=C)
    mu = s_sum / np.maximum(s_n, 1)
    sd = np.sqrt(np.maximum(s_sq / np.maximum(s_n, 1) - mu * mu, 1e-8))
    cl1 = np.load(T / 'cell_l1.u32.npy') if (T / 'cell_l1.u32.npy').exists() else None
    cl1 = cl1.copy(); cl1[:, 0] = 0
    maj = cl1.argmax(1).astype(np.uint8)

    # medoid rank (1..10) per row
    med = np.load(B / 'map_v2_2d/top10_medoids.npz')['rows']
    mrank = np.zeros(N, np.uint8)
    for j in range(10):
        v = med[:, j]
        v = v[v >= 0]
        cur = mrank[v]
        mrank[v] = np.where(cur == 0, j + 1, cur)
    del med

    start = np.load(R / 'start.f32.npy', mmap_mode='r')
    end = np.load(R / 'end.f32.npy', mmap_mode='r')
    sil = np.load(R / 'silence.u8.npy', mmap_mode='r')
    media = np.load(R / 'media.u64.npy', mmap_mode='r')
    dur_bin = np.load(B / 'meta/dur_bin.u8.npy', mmap_mode='r')
    h_dur = np.full(N, np.nan, np.float32)
    h_dur[hosted.row.to_numpy()] = hosted.duration.to_numpy(np.float32)
    h_sil = np.full(N, np.nan, np.float32)
    h_sil[hosted.row.to_numpy()] = hosted.silence_pct.to_numpy(np.float32)

    def quality(rows):
        c = np.asarray(cell[rows])
        rep = ndtr((np.asarray(cos1[rows], np.float64) - mu[c]) / sd[c])
        tax = (l1[rows] == maj[c]) & (l1[rows] > 0)
        d = np.asarray(end[rows]) - np.asarray(start[rows])
        d = np.where(np.isfinite(d), d, h_dur[rows])
        dbin = np.asarray(dur_bin[rows])
        dur = np.where(np.isfinite(d), np.where(d >= 3, 1.0, np.where(d >= 2, 0.7, 0.3)),
                       np.where(dbin >= 2, 1.0, 0.6))
        s = np.asarray(sil[rows]).astype(np.float64)
        sp = np.where(s <= 200, s / 200.0, h_sil[rows])
        silq = np.where(np.isfinite(sp), 1 - np.clip(sp, 0, 1), 0.7)
        Q = 0.5 * rep + 0.2 * tax + 0.15 * dur + 0.15 * silq
        return Q, rep, tax, d, sp

    pvec = np.array([P.get(CLS[k], 0.0) for k in range(9)])
    lvec = np.array([LOAD.get(CLS[k], 0.0) for k in range(9)])

    # ---------------------------------------------------------------- candidate pool (rows in cells without a clip)
    pool_parts = []
    for s0 in range(0, N, step):
        s1 = min(N, s0 + step)
        c = np.asarray(cell[s0:s1])
        k = cls[s0:s1]
        ok = ~has[c] & np.isin(k, FETCHABLE) & (PT[k, src[s0:s1]] >= P_MIN)
        idx = np.flatnonzero(ok) + s0
        kk = cls[idx]
        prow = PT[kk, src[idx]]
        Q, rep, tax, d, sp = quality(idx)
        # YouTube pool is thinned to the central rows of each cell (rep >= 0.85, top ~15%) or medoids, to keep the pool small
        keep = (kk != 7) | (rep >= 0.85) | (mrank[idx] > 0)
        idx, kk, Q, rep, tax, d, sp, prow = idx[keep], kk[keep], Q[keep], rep[keep], tax[keep], d[keep], sp[keep], prow[keep]
        base = prow * (0.4 + 0.6 * Q) - lvec[kk]
        pool_parts.append(pd.DataFrame({'row': idx, 'cell': cell[idx], 'cls': kk, 'Q': Q.astype(np.float32),
                                        'rep': rep.astype(np.float32), 'tax': tax, 'clip_s': d.astype(np.float32),
                                        'silence_pct': sp.astype(np.float32), 'base': base.astype(np.float32), 'p': prow.astype(np.float32),
                                        'media': media[idx], 'mrank': mrank[idx]}))
        log('pool', s0, sum(len(x) for x in pool_parts))
    pool = pd.concat(pool_parts, ignore_index=True)
    del pool_parts

    # YouTube reuse: how many distinct uncovered cells each video can serve from this pool
    yt = pool[pool.cls == 7]
    vc = yt[['media', 'cell']].drop_duplicates().groupby('media').size()
    pool['vid_cells'] = 0
    m = pool.cls == 7
    pool.loc[m, 'vid_cells'] = pool.loc[m, 'media'].map(vc).fillna(1).astype(int).values
    pool['score'] = pool['base'] + np.where(m, 0.03 * np.minimum(3, pool['vid_cells'] - 1), 0.0)
    pool.to_parquet(T / 'pool.parquet', compression='zstd')
    log('pool rows', len(pool), pool.cls.value_counts().to_dict())
    if a.stage == 'pool':
        return

    # ---------------------------------------------------------------- per-cell top 5
    pool = pool.sort_values(['cell', 'score'], ascending=[True, False], kind='stable')
    pool = pool.drop_duplicates(['cell', 'media'])            # one row per media item per cell
    # non-YouTube slots (<= 3): first the best row of each non-YouTube class present, lowest-risk class first, so the
    # cheaper stages always get their chance; then the remaining slots by score
    ny = pool[pool.cls != 7].copy()
    ny['tier'] = ny.cls.map({1: 1, 3: 2, 4: 2, 5: 3, 6: 4}).astype(np.int8)
    ny['class_best'] = ~ny.duplicated(['cell', 'cls'])               # pool is sorted by (cell, score desc)
    ny = ny.sort_values(['cell', 'class_best', 'tier', 'score'], ascending=[True, False, True, False], kind='stable')
    ny['g'] = ny.groupby('cell').cumcount()
    ny = ny[ny.g < 3].drop(columns=['tier', 'class_best'])
    yy = pool[pool.cls == 7].copy(); yy['g'] = yy.groupby('cell').cumcount()
    yy = yy[yy.g < 5]
    cand = pd.concat([ny, yy]).sort_values(['cell', 'score'], ascending=[True, False], kind='stable')
    cand['n_ny'] = cand.groupby('cell')['cls'].transform(lambda s: (s != 7).sum()) if False else 0
    nny = ny.groupby('cell').size()
    cand['slot'] = cand.groupby('cell').cumcount()
    # keep all non-YouTube (<=3) + YouTube up to 5 in total
    cand['is_yt'] = cand.cls == 7
    cand['yt_seq'] = cand.groupby('cell')['is_yt'].cumsum()
    cand['ny_cnt'] = cand['cell'].map(nny).fillna(0).astype(int)
    cand = cand[(~cand.is_yt) | (cand.yt_seq <= 5 - cand.ny_cnt)]
    cand['rank'] = cand.groupby('cell').cumcount() + 1
    cand = cand.drop(columns=['g', 'n_ny', 'slot', 'is_yt', 'yt_seq', 'ny_cnt'])
    log('candidates', len(cand), 'cells', cand.cell.nunique())
    pool_small = None

    # strings: urls / ids / captions for candidate rows
    rows_needed = set(cand.row.tolist())
    ytid = np.load(R / 'ytid.S11.npy', mmap_mode='r')
    cand['youtube_id'] = [x.decode() for x in ytid[cand.row.to_numpy()]]
    nonyt = []
    want = np.array(sorted(rows_needed), np.int64)
    for f in sorted((R / 'nonyt').glob('*.parquet')):
        t = pq.read_table(f).to_pandas()
        t = t[np.isin(t.row.to_numpy(), want)]
        if len(t):
            nonyt.append(t)
    nonyt = pd.concat(nonyt).drop_duplicates('row').set_index('row')
    cand = cand.join(nonyt[['url', 'media_id', 'source_type']], on='row')
    hz = hosted.set_index('row')
    cand = cand.join(hz[['file', 'row_group', 'row_in_file', 'short_caption', 'duration']].rename(
        columns={'short_caption': 'h_caption', 'duration': 'h_duration'}), on='row')
    medrec = pq.read_table(B / 'meta/medoid_records.parquet', columns=['row', 'short_caption']).to_pandas()
    medrec = medrec[medrec.row.isin(rows_needed)].drop_duplicates('row').set_index('row')
    cand = cand.join(medrec, on='row')
    l3_names = voc['tax_l3']
    l3 = np.load(B / 'meta/tax_l3.u16.npy', mmap_mode='r')
    cand['tax_l3'] = [l3_names[i] for i in l3[cand.row.to_numpy()]]
    cand['caption'] = cand.short_caption.fillna(cand.h_caption)
    cand['caption_from'] = np.where(cand.short_caption.notna(), 'medoid_records',
                                    np.where(cand.h_caption.notna(), 'hosted_parquet', 'tax_l3 (no caption locally)'))
    cand['caption'] = cand.caption.fillna('[' + cand.tax_l3 + ']')

    def mk_url(r):
        k = r.cls
        if k in (1, 2):
            return f'https://huggingface.co/datasets/laion/laion-audio-xl/resolve/{{rev}}/{r.file}#row_group={int(r.row_group)}&row={int(r.row_in_file)}'
        if k == 7:
            return f'https://www.youtube.com/watch?v={r.youtube_id}' + (f'&t={int(r.start_s)}s' if np.isfinite(r.start_s) else '')
        return derived_url(r.url or '', r.media_id or '', k)

    cand['start_s'] = np.asarray(start[cand.row.to_numpy()], np.float64)
    cand['end_s'] = np.asarray(end[cand.row.to_numpy()], np.float64)
    cand['url_fetch'] = [mk_url(r) for r in cand.itertuples()]
    cand['landing_url'] = cand['url']
    cand['source'] = [all_src[i] for i in src[cand.row.to_numpy()]]
    cand['licence'] = [all_lic[i] for i in lic[cand.row.to_numpy()]]
    cand['fetch_class'] = cand.cls.map(CLS)
    cand['kind'] = cand.cls.map(KIND_OF)
    cand['tax_l1'] = [l1_names[i] for i in l1[cand.row.to_numpy()]]
    cand['duration'] = np.where(np.isfinite(cand.clip_s), cand.clip_s, cand.h_duration)
    cand['host'] = cand.url_fetch.str.extract(r'^https?://([^/]+)', expand=False)
    sv_ = src[cand.row.to_numpy()]
    cand['p_success'] = PT[cand.cls.to_numpy(), sv_]
    cand['p_low'] = PL[cand.cls.to_numpy(), sv_]
    cand['p_high'] = PH[cand.cls.to_numpy(), sv_]

    def why(r):
        parts = [f'{CLS[r.cls]} p={r.p_success:.2f}', f'rep={r.rep:.2f}' + (f' medoid#{r.mrank}' if r.mrank else ''),
                 'tax_l1 matches cell' if r.tax else 'tax_l1 differs from cell majority']
        if np.isfinite(r.duration):
            parts.append(f'{r.duration:.1f}s')
        if np.isfinite(r.silence_pct):
            parts.append(f'silence {r.silence_pct:.0%}')
        if r.cls == 7 and r.vid_cells > 1:
            parts.append(f'video serves {int(r.vid_cells)} cells')
        return '; '.join(parts)

    cand['why'] = [why(r) for r in cand.itertuples()]
    out = cand[['cell', 'rank', 'row', 'source', 'licence', 'kind', 'url_fetch', 'youtube_id', 'start_s', 'end_s', 'duration',
                'caption', 'tax_l1', 'score', 'why', 'fetch_class', 'p_success', 'p_low', 'p_high', 'rep', 'mrank', 'host', 'landing_url',
                'media_id', 'file', 'row_group', 'row_in_file', 'tax_l3', 'caption_from', 'media', 'vid_cells']].rename(
        columns={'url_fetch': 'url', 'mrank': 'medoid_rank'})
    out['youtube_id'] = out.youtube_id.replace('', None)
    out.to_parquet(SP / 'candidates.parquet', compression='zstd', index=False)
    log('wrote candidates.parquet', len(out))

    # ---------------------------------------------------------------- per-cell plan analysis -> tables/cell_plan.json
    import plan_analysis  # noqa: E402
    plan_analysis.run(out, has, cce, P, SP, T, pool_path=T / 'pool.parquet', all_src=all_src, src=src, cls=cls,
                      mrank=mrank, hosted=hosted, l3=l3, l1=l1, cell=cell)


if __name__ == '__main__':
    main()
