"""Stage 6a: final ordering of candidates.parquet + coverage scenarios.

1. Put each cell's YouTube candidate that the shared-video plan picked (tables/yt_shared_pick.parquet) into its list
   (replacing the lowest-scored YouTube candidate when it is not already there) and flag it `shared_video_pick`.
2. `rank` becomes the try order a fetch job should follow: stage (S1 hosted NC, S2 HF tar, S3 institutional file,
   S4 web file, S5/S6 YouTube) first, then within a stage the shared-video pick first, then score.
   `score_rank` keeps the pure score order inside the cell.
3. Coverage scenarios -> tables/coverage_scenarios.json:
   - 'all5': every candidate tried in order until one works (independent failures; optimistic)
   - 'first_per_stage': only the first candidate of each stage is tried
   each with p (point), p_low and p_high from the liveness sample.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

B = Path('/data2/hunt-lab/hexmap/build/audioxl365m')
SP = B / 'sample_plan'
R = SP / 'rows'
T = SP / 'tables'
STAGE = {'hosted_nc': 1, 'hf_file': 2, 'hf_tar': 2, 'inst_file': 3, 'web_file': 4, 'youtube': 5}


def main():
    src_p = T / 'candidates_pre_finalize.parquet'      # stage-4 output (kept so this step can be re-run)
    if not src_p.exists():
        import shutil
        shutil.copy(SP / 'candidates.parquet', src_p)
    cand = pd.read_parquet(src_p)
    pick = pd.read_parquet(T / 'yt_shared_pick.parquet')            # cell, media
    pool = pd.read_parquet(T / 'pool.parquet', columns=['row', 'cell', 'cls', 'media', 'score', 'rep', 'mrank', 'clip_s', 'silence_pct', 'p', 'tax'])
    pool = pool[pool.cls == 7]
    prow = pool.merge(pick, on=['cell', 'media']).sort_values('score', ascending=False).drop_duplicates('cell')
    have = cand[cand.fetch_class == 'youtube'][['cell', 'media']].assign(inlist=True)
    prow = prow.merge(have, on=['cell', 'media'], how='left')
    missing = prow[prow.inlist.isna()].copy()
    print('shared picks', len(prow), 'already in list', int(prow.inlist.notna().sum()), 'to insert', len(missing), flush=True)

    # build candidate records for the missing picks
    voc = json.loads((B / 'meta/vocabs.json').read_text())
    ytid = np.load(R / 'ytid.S11.npy', mmap_mode='r')
    start = np.load(R / 'start.f32.npy', mmap_mode='r')
    end = np.load(R / 'end.f32.npy', mmap_mode='r')
    src = np.load(B / 'meta/src_id.u8.npy', mmap_mode='r')
    lic = np.load(B / 'meta/lic_id.u8.npy', mmap_mode='r')
    l1 = np.load(B / 'meta/tax_l1.u8.npy', mmap_mode='r')
    l3 = np.load(B / 'meta/tax_l3.u16.npy', mmap_mode='r')
    rows = missing.row.to_numpy()
    o = np.argsort(rows)
    rs = rows[o]
    inv = np.empty_like(o); inv[o] = np.arange(len(o))
    def g(a):
        return np.asarray(a[rs])[inv]
    medrec = pd.read_parquet(B / 'meta/medoid_records.parquet', columns=['row', 'short_caption'])
    medrec = medrec[medrec.row.isin(set(rows.tolist()))].drop_duplicates('row').set_index('row').short_caption
    pt = np.load(T / 'p_table.npy')
    psrc = json.loads((T / 'p_sources.json').read_text())
    s_ids = g(src).astype(int)
    new = pd.DataFrame({
        'cell': missing.cell.to_numpy(), 'row': rows,
        'source': [voc['src_id'][i] for i in s_ids], 'licence': [voc['lic_id'][i] for i in g(lic)],
        'kind': 'youtube', 'youtube_id': [x.decode() for x in g(ytid)],
        'start_s': g(start).astype(float), 'end_s': g(end).astype(float),
        'duration': missing.clip_s.to_numpy(), 'tax_l3': [voc['tax_l3'][i] for i in g(l3)],
        'tax_l1': [voc['tax_l1'][i] for i in g(l1)], 'score': missing.score.to_numpy(), 'fetch_class': 'youtube',
        'p_success': pt[0, 7, s_ids], 'p_low': pt[1, 7, s_ids], 'p_high': pt[2, 7, s_ids],
        'rep': missing.rep.to_numpy(), 'medoid_rank': missing.mrank.to_numpy(), 'host': 'www.youtube.com',
        'media': missing.media.to_numpy(), 'vid_cells': 0,
    })
    new['url'] = 'https://www.youtube.com/watch?v=' + new.youtube_id + '&t=' + new.start_s.fillna(0).astype(int).astype(str) + 's'
    cap = new.row.map(medrec)
    new['caption_from'] = np.where(cap.notna(), 'medoid_records', 'tax_l3 (no caption locally)')
    new['caption'] = cap.fillna('[' + new.tax_l3 + ']')
    new['why'] = [f'youtube p={p:.2f}; rep={r:.2f}; shared-video pick (video also serves other cells)' for p, r in zip(new.p_success, new.rep)]
    # drop the lowest-scored YouTube candidate of those cells to keep <= 5
    cand['_drop'] = False
    yt = cand[(cand.fetch_class == 'youtube') & cand.cell.isin(set(new.cell.tolist()))]
    worst = yt.sort_values('score').drop_duplicates('cell', keep='first').index
    n_per = cand.groupby('cell').size()
    full = set(n_per[n_per >= 5].index)
    drop_idx = [i for i in worst if cand.at[i, 'cell'] in full]
    cand = cand.drop(index=drop_idx).drop(columns='_drop')
    cand = pd.concat([cand, new], ignore_index=True)
    # (a 2-column to_numpy() of int32 + uint64 upcasts to float64 and breaks the match: merge instead)
    cand = cand.merge(pick.assign(shared_video_pick=True), on=['cell', 'media'], how='left')
    cand['shared_video_pick'] = cand.shared_video_pick.fillna(False).astype(bool) & (cand.fetch_class == 'youtube')
    cand['stage'] = cand.fetch_class.map(STAGE)
    cand['score_rank'] = cand.groupby('cell').score.rank(ascending=False, method='first').astype(int)
    cand = cand.sort_values(['cell', 'stage', 'shared_video_pick', 'score'], ascending=[True, True, False, False])
    cand['rank'] = cand.groupby('cell').cumcount() + 1
    cols = ['cell', 'rank', 'row', 'source', 'licence', 'kind', 'url', 'youtube_id', 'start_s', 'end_s', 'duration', 'caption',
            'tax_l1', 'score', 'why', 'stage', 'fetch_class', 'p_success', 'p_low', 'p_high', 'rep', 'medoid_rank',
            'shared_video_pick', 'score_rank', 'host', 'landing_url', 'media_id', 'file', 'row_group', 'row_in_file',
            'tax_l3', 'caption_from', 'media', 'vid_cells']
    cand = cand[cols]
    cand.to_parquet(SP / 'candidates.parquet', compression='zstd', index=False)
    print('candidates', len(cand), 'cells', cand.cell.nunique(), 'max per cell', int(cand.groupby('cell').size().max()), flush=True)

    # coverage scenarios
    has = np.load(T / 'has_clip.npy')
    out = {}
    for name, sub in [('all5', cand), ('first_per_stage', cand.sort_values(['cell', 'rank']).drop_duplicates(['cell', 'stage']))]:
        res = {}
        for col in ('p_success', 'p_low', 'p_high'):
            f = (1 - sub[col]).groupby(sub.cell).prod()
            res[col] = float(has.sum() + (1 - f).sum())
        res['pct'] = {k: 100 * v / len(has) for k, v in res.items()}
        out[name] = res
    (T / 'coverage_scenarios.json').write_text(json.dumps(out, indent=1))

    # expected YouTube video downloads: a cell reaches YouTube with prob r_c = prod over its non-YouTube candidates
    # of (1 - p); a video is needed with prob 1 - prod over the cells whose first YouTube try it is of (1 - r_c)
    ny = cand[cand.fetch_class != 'youtube']
    r = (1 - ny.p_success).groupby(ny.cell).prod()
    yt = cand[cand.fetch_class == 'youtube']
    ye = {}
    for name, order in [('shared_order', 'rank'), ('score_order', 'score_rank')]:
        f = yt.sort_values(['cell', order]).drop_duplicates('cell').copy()
        f['reach'] = f.cell.map(r).fillna(1.0).to_numpy()
        lg = np.log1p(-f.reach.clip(upper=1 - 1e-12))
        v = 1 - np.exp(lg.groupby(f.youtube_id).sum())
        ye[f'expected_distinct_videos_{name}'] = float(v.sum())
        ye[f'distinct_videos_{name}_all_cells_with_youtube'] = int(f.youtube_id.nunique())
        if name == 'shared_order':
            ye['expected_cells_reaching_youtube'] = float(f.reach.sum())
            ye['cells_with_youtube_candidates'] = int(len(f))
            ye['pilot_random_3000_cells_distinct_videos'] = int(f.sample(3000, random_state=7).youtube_id.nunique())
            per_v = f.groupby('youtube_id').size()
            ye['videos_serving_2plus_cells'] = int((per_v >= 2).sum())
            ye['cells_on_shared_videos'] = int(per_v[per_v >= 2].sum())
            ye['max_cells_one_video'] = int(per_v.max())
    (T / 'youtube_expected.json').write_text(json.dumps(ye, indent=1))
    print(json.dumps(ye, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()
