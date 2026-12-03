"""Per-cell staged plan, YouTube load, district quilts. Called from s4_plan.py (shares its in-memory arrays).

Writes sample_plan/tables/plan.json (all numbers used by s6_report.py) and sample_plan/district_candidates.parquet.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd

B = Path('/data2/hunt-lab/hexmap/build/audioxl365m')
CLS = {0: 'none', 1: 'hosted_nc', 2: 'hosted_os', 3: 'hf_file', 4: 'hf_tar', 5: 'inst_file', 6: 'web_file',
       7: 'youtube', 8: 'page'}
# fetch stages in order (lowest risk first); YouTube split into a pilot and the rest
STAGES = [('S1 hosted noncommercial (HF parquet)', [1]),
          ('S2 HF-hosted dataset files + tar members', [3, 4]),
          ('S3 institutional per-clip files (xeno-canto, archive.org, Jamendo)', [5]),
          ('S4 web file URLs (Common Crawl etc.)', [6]),
          ('S5 YouTube pilot (3,000 cells)', [7]),
          ('S6 YouTube rest', [7])]
PILOT = 3000
SEED = 7


def log(*a):
    print(*a, flush=True)


def stage_of_cls(k):
    for i, (_, ks) in enumerate(STAGES[:5]):
        if k in ks:
            return i
    return 99


def run(cand, has, cc, P, SP, T, pool_path, all_src, src, cls, mrank, hosted, l3, l1, cell):
    lv = json.loads((SP / 'liveness.json').read_text()) if (SP / 'liveness.json').exists() else {'classes': {}}
    def pr(k, which):
        c = lv['classes'].get(CLS[k], {})
        return c.get(which, P.get(CLS[k], 0.0))
    C = len(has)
    unc = ~has
    out = {'cells': int(C), 'cells_with_clip': int(has.sum()), 'cells_without_clip': int(unc.sum())}

    # ------------------------------------------------ coverable per class / tier (from all rows, not only candidates)
    present = cc > 0
    fetch_cls = [1, 3, 4, 5, 6, 7]
    out['uncovered_cells_with_class'] = {CLS[k]: int((present[:, k] & unc).sum()) for k in range(9)}
    best_stage = np.full(C, 99, np.int16)
    for i, (_, ks) in enumerate(STAGES[:5]):
        m = present[:, ks].any(1) & (best_stage == 99)
        best_stage[m] = i
    cum = 0
    tiers = []
    for i, (name, ks) in enumerate(STAGES[:5]):
        n = int(((best_stage == i) & unc).sum())
        cum += n
        tiers.append({'stage': name, 'classes': [CLS[k] for k in ks], 'cells_first_coverable_here': n, 'cumulative': cum})
    out['coverable_by_tier'] = tiers
    out['uncovered_no_fetchable_row'] = int(((best_stage == 99) & unc).sum())
    nonyt_any = present[:, [1, 3, 4, 5, 6]].any(1)
    out['youtube_only_cells'] = int((unc & present[:, 7] & ~nonyt_any).sum())
    out['uncovered_with_nonyt'] = int((unc & nonyt_any).sum())

    # ------------------------------------------------ medoid-pool narrowness (per cell)
    medrows = np.flatnonzero(mrank > 0)
    mc = np.bincount(np.asarray(cell[medrows]).astype(np.int64) * 9 + cls[medrows], minlength=C * 9).reshape(C, 9)
    med_nonyt = (mc[:, [1, 3, 4, 5, 6]] > 0).any(1)
    med_yt_share = mc[:, 7] / np.maximum(mc.sum(1), 1)
    m = unc & nonyt_any
    out['medoid_pool'] = {
        'uncovered_cells_with_nonyt_rows': int(m.sum()),
        'of_which_no_nonyt_medoid': int((m & ~med_nonyt).sum()),
        'uncovered_cells_all10_medoids_youtube': int((unc & (mc[:, 7] == mc.sum(1)) & (mc.sum(1) > 0)).sum()),
        'mean_youtube_share_of_medoids_uncovered': float(med_yt_share[unc].mean()),
        'mean_youtube_share_of_rows_uncovered': float((cc[unc, 7] / np.maximum(cc[unc].sum(1), 1)).mean()),
    }

    # ------------------------------------------------ expected success per stage (candidates only)
    cand = cand.copy()
    cand['stage'] = cand['fetch_class'].map({v: k for k, v in CLS.items()}).map(stage_of_cls)
    # YouTube pilot: PILOT random cells among those whose list reaches YouTube
    rng = np.random.default_rng(SEED)
    yt_cells = np.unique(cand.cell[cand.stage == 4].to_numpy())
    pilot = set(rng.choice(yt_cells, size=min(PILOT, len(yt_cells)), replace=False).tolist())
    out['youtube_pilot_cells'] = len(pilot)
    cand['pl'] = cand['p_low']
    cand['ph'] = cand['p_high']
    cand = cand.sort_values(['cell', 'stage', 'rank'])
    cand['fail'] = 1 - cand.p_success
    cand['fail_l'] = 1 - cand.pl
    cand['fail_h'] = 1 - cand.ph
    stage_rows = []
    served_p = np.zeros(C)
    served_l = np.zeros(C)
    served_h = np.zeros(C)
    surv = pd.DataFrame({'p': 1.0, 'l': 1.0, 'h': 1.0}, index=pd.Index(np.flatnonzero(unc), name='cell'))
    req_rows = []
    for si, (name, ks) in enumerate(STAGES):
        if si < 4:
            sub = cand[cand.stage == si]
        elif si == 4:
            sub = cand[(cand.stage == 4) & cand.cell.isin(pilot)]
        else:
            sub = cand[(cand.stage == 4) & ~cand.cell.isin(pilot)]
        # expected attempts: each candidate is tried only while the cell is still empty
        sub = sub.copy()
        fc = sub['fail'].clip(lower=1e-6)
        sub['prev_fail'] = fc.groupby(sub['cell']).cumprod() / fc     # P(all earlier candidates of the cell failed)
        sub['reach'] = sub['prev_fail'] * surv.p.reindex(sub.cell).to_numpy()
        req = sub.groupby('host')['reach'].sum().sort_values(ascending=False)
        first = sub[sub.groupby('cell').cumcount() == 0]
        f = sub.groupby('cell')[['fail', 'fail_l', 'fail_h']].prod()
        before = surv.loc[f.index].copy()
        surv.loc[f.index, 'p'] *= f.fail.to_numpy()
        surv.loc[f.index, 'l'] *= f.fail_l.to_numpy()
        surv.loc[f.index, 'h'] *= f.fail_h.to_numpy()
        gain = (before.p - surv.loc[f.index, 'p']).sum()
        cov = len(surv) - surv.p.sum()
        stage_rows.append({
            'stage': name, 'cells_with_candidates': int(sub.cell.nunique()),
            'expected_attempts': float(sub.reach.sum()), 'first_choice_requests': int(len(first)),
            'distinct_hosts': int(sub.host.nunique()),
            'distinct_videos_first_choice': int(first.youtube_id.nunique()) if si >= 4 else 0,
            'expected_new_cells': float(gain),
            'cum_expected_cells_with_clip': float(has.sum() + cov),
            'cum_low': float(has.sum() + len(surv) - surv.l.sum()),
            'cum_high': float(has.sum() + len(surv) - surv.h.sum()),
            'top_hosts_expected_requests': {str(k): round(float(v), 1) for k, v in req.head(12).items()},
        })
        req_rows.append(req.rename(name))
        log(stage_rows[-1]['stage'], round(stage_rows[-1]['cum_expected_cells_with_clip']))
    out['stages'] = stage_rows
    for r in stage_rows:
        r['cum_pct'] = 100 * r['cum_expected_cells_with_clip'] / C
        r['cum_low_pct'] = 100 * r['cum_low'] / C
        r['cum_high_pct'] = 100 * r['cum_high'] / C
    hosts_all = pd.concat(req_rows, axis=1).fillna(0)
    hosts_all['total'] = hosts_all.sum(1)
    hosts_all.sort_values('total', ascending=False).to_csv(T / 'requests_per_host.csv')
    out['distinct_hosts_whole_plan'] = int((hosts_all.total > 0).sum())
    out['hosts_over_1000_requests'] = int((hosts_all.total > 1000).sum())
    out['cell_served_prob'] = None
    cell_p = pd.Series(1 - surv.p.to_numpy(), index=surv.index)

    # ------------------------------------------------ YouTube load
    ytc = cand[cand.fetch_class == 'youtube']
    yt_only = np.flatnonzero(unc & present[:, 7] & ~nonyt_any)
    first_yt = ytc[ytc.groupby('cell').cumcount() == 0]
    fy_only = first_yt[first_yt.cell.isin(yt_only)]
    pool = pd.read_parquet(pool_path, columns=['cell', 'cls', 'media', 'score', 'row'])
    pyall = pool[pool.cls == 7]
    del pool

    def share_plan(cells_set, delta=0.05, rounds=4):
        """Each cell may use any of its YouTube rows scoring within `delta` of its best YouTube row. Rounds: every cell
        takes the eligible video that the most cells could use (degree), degrees recomputed on the picks."""
        py = pyall[pyall.cell.isin(cells_set)]
        best = py.groupby('cell').score.transform('max')
        el = py[py.score >= best - delta][['cell', 'media']].drop_duplicates()
        deg = el.groupby('media').size()
        pick = None
        for _ in range(rounds):
            e = el.assign(deg=el.media.map(deg).fillna(0).to_numpy())
            pick = e.sort_values(['cell', 'deg'], ascending=[True, False]).drop_duplicates('cell')
            deg = pick.groupby('media').size()
        first_v = py.sort_values(['cell', 'score'], ascending=[True, False]).drop_duplicates('cell')
        return el, pick, first_v

    elig, chosen, firstv_only = share_plan(set(yt_only.tolist()))
    reach_cells = set(first_yt.cell.tolist())
    elig_all, chosen_all, firstv_all = share_plan(reach_cells)
    out['youtube_shared_all_reaching'] = {
        'cells': int(len(chosen_all)), 'first_choice_distinct_videos': int(firstv_all.media.nunique()),
        'shared_distinct_videos': int(chosen_all.media.nunique()),
        'cells_per_video_shared': float(len(chosen_all) / max(1, chosen_all.media.nunique())),
        'top_video_cells': int(chosen_all.groupby('media').size().max())}
    np.save(T / 'yt_shared_pick_cells.npy', chosen_all[['cell']].to_numpy().ravel())
    chosen_all[['cell', 'media']].to_parquet(T / 'yt_shared_pick.parquet', index=False)
    yt_rows_all = int((cls == 7).sum())
    m7 = cls == 7
    med_all = np.load(B / 'sample_plan/rows/media.u64.npy', mmap_mode='r')
    # distinct videos over all YouTube rows (chunked unique)
    uniq = []
    step = 40_000_000
    for s0 in range(0, len(cls), step):
        s1 = min(len(cls), s0 + step)
        mm = m7[s0:s1]
        uniq.append(np.unique(np.asarray(med_all[s0:s1])[mm]))
    vids = np.unique(np.concatenate(uniq))
    out['youtube'] = {
        'youtube_rows_all_sources': yt_rows_all,
        'distinct_videos_all_rows': int(len(vids)),
        'clips_per_video_mean': yt_rows_all / max(1, len(vids)),
        'youtube_only_cells': int(len(yt_only)),
        'youtube_only_cells_with_candidates': int(fy_only.cell.nunique()),
        'first_choice_distinct_videos_youtube_only_cells': int(fy_only.youtube_id.nunique()),
        'first_choice_distinct_videos_all_cells_reaching_youtube': int(first_yt.youtube_id.nunique()),
        'cells_reaching_youtube_lists': int(first_yt.cell.nunique()),
        'first_choice_distinct_videos_youtube_only_cells_pool': int(firstv_only.media.nunique()),
        'shared_plan_distinct_videos_youtube_only_cells': int(chosen.media.nunique()) if chosen is not None else 0,
        'shared_plan_cells': int(len(chosen)) if chosen is not None else 0,
        'eligible_pairs': int(len(elig)),
        'videos_serving_2plus_cells_shared_plan': int((chosen.groupby('media').size() >= 2).sum()) if chosen is not None else 0,
        'expected_youtube_attempts': float(stage_rows[4]['expected_attempts'] + stage_rows[5]['expected_attempts']),
    }
    log('youtube', out['youtube'])

    # ------------------------------------------------ districts
    dist = np.load(B / 'base/text/cell_district.i32.npy')
    D = int(dist.max()) + 1
    nd = np.bincount(dist, minlength=D)
    packed = np.bincount(dist, weights=has.astype(float), minlength=D).astype(int)
    out['districts'] = {'n': D, 'cells_median': float(np.median(nd)), 'cells_p05': float(np.percentile(nd, 5)),
                        'cells_p95': float(np.percentile(nd, 95)),
                        'districts_fewer_than_10_cells': int((nd < 10).sum()),
                        'now': {f'>={k}': int((packed >= k).sum()) for k in (1, 3, 5, 10)}}
    # after each per-cell stage: one realisation of cell outcomes (seeded), cumulative
    rng = np.random.default_rng(SEED)
    u = rng.random(C)
    clips = has.astype(int).copy()
    surv2 = pd.Series(1.0, index=pd.Index(np.flatnonzero(unc)))
    after = []
    for si, (name, _) in enumerate(STAGES):
        if si < 4:
            sub = cand[cand.stage == si]
        elif si == 4:
            sub = cand[(cand.stage == 4) & cand.cell.isin(pilot)]
        else:
            sub = cand[(cand.stage == 4) & ~cand.cell.isin(pilot)]
        f = sub.groupby('cell')['fail'].prod()
        surv2.loc[f.index] *= f.to_numpy()
        got = np.zeros(C, bool)
        got[surv2.index.to_numpy()] = u[surv2.index.to_numpy()] > surv2.to_numpy()
        cnt = np.bincount(dist, weights=(has | got).astype(float), minlength=D)
        after.append({'stage': name, **{f'>={k}': int((cnt >= k).sum()) for k in (1, 3, 5, 10)},
                      'cells_with_clip': int((has | got).sum())})
    out['districts']['after_stage'] = after

    # quilts: fill each district from free clips, then lowest-risk tier first (one clip per cell)
    # extra hosted open/sharealike rows in packed cells (a second clip from a cell that already has one) = tier 'hosted_os_extra'
    tier_cls = [('hosted_nc', [1]), ('hosted_os_extra', [2]), ('hf', [3, 4]), ('inst_file', [5]), ('web_file', [6]),
                ('youtube', [7])]
    cell_best = np.full(C, -1, np.int16)
    for ti, (tn, ks) in enumerate(tier_cls):
        if tn == 'hosted_os_extra':
            m = has & (cc[:, 2] >= 2) & (cell_best < 0)
        else:
            m = unc & present[:, ks].any(1) & (cell_best < 0)
        cell_best[m] = ti
    avail = np.zeros((D, len(tier_cls)), int)
    for ti in range(len(tier_cls)):
        avail[:, ti] = np.bincount(dist, weights=(cell_best == ti).astype(float), minlength=D)
    # per-tier success probability = mean over that tier's candidates (per-source / per-stratum p from the liveness sample)
    pt = {'hosted_os_extra': (0.98, 0.95, 1.0)}
    for tn, ks in tier_cls:
        if tn == 'hosted_os_extra':
            continue
        sub = cand[cand.fetch_class.isin([CLS[k] for k in ks])]
        pt[tn] = (float(sub.p_success.mean()), float(sub.p_low.mean()), float(sub.p_high.mean())) if len(sub) else (0.0, 0.0, 0.0)
    out['quilt_tier_p'] = pt
    quilts = {}
    # per-district YouTube video sharing: (district, video) degree among the district's YouTube-tier cells
    yt_tier = len(tier_cls) - 1
    ytc_cells = np.flatnonzero(cell_best == yt_tier)
    pe = elig_all[elig_all.cell.isin(set(ytc_cells.tolist()))].copy()
    pe['district'] = dist[pe.cell.to_numpy()]
    pe['deg'] = pe.groupby(['district', 'media']).cell.transform('size')
    pe = pe.sort_values(['district', 'deg'], ascending=[True, False])
    fv = firstv_all.set_index('cell').media
    pd_d = pe.district.to_numpy(); pd_m = pe.media.to_numpy(); pd_c = pe.cell.to_numpy()
    bounds = np.flatnonzero(np.r_[True, pd_d[1:] != pd_d[:-1], True])
    for K in (4, 6, 10):
        need = np.maximum(0, K - np.minimum(packed, K))
        rem = need.copy()
        per = {}
        att = 0.0
        att_l = 0.0
        exp_succ = np.minimum(packed, K).astype(float)
        no_yt_complete = None
        for ti, (tn, _) in enumerate(tier_cls):
            if tn == 'youtube':
                no_yt_complete = int((rem == 0).sum())
                yt_need = rem.copy()
            take = np.minimum(rem, avail[:, ti])
            per[tn] = int(take.sum())
            p, pl, ph = pt[tn]
            att += take.sum() / max(p, 1e-6)
            att_l += take.sum() / max(pl, 1e-6)
            exp_succ += avail[:, ti] * p          # trying every available cell of the tier if needed
            rem -= take
        complete_possible = int((rem == 0).sum())
        # distinct videos: shared (greedy within district by video degree) vs first-choice (each cell its best row)
        vids_shared = set()
        vids_first = set()
        for bi in range(len(bounds) - 1):
            a0, a1 = bounds[bi], bounds[bi + 1]
            d = pd_d[a0]
            y = int(yt_need[d])
            if y <= 0:
                continue
            got = set()
            used_v = []
            for j in range(a0, a1):
                c = pd_c[j]
                if c in got:
                    continue
                got.add(c)
                vids_shared.add(pd_m[j])
                if len(got) >= y:
                    break
            for c in list(got)[:y]:
                vids_first.add(fv.get(c, c))
        quilts[K] = {'clips_free': int(np.minimum(packed, K).sum()), 'clips_to_fetch': int(need.sum() - rem.sum()),
                     'by_tier': per, 'expected_attempts': float(att), 'expected_attempts_low_p': float(att_l),
                     'districts_complete_free': int((packed >= K).sum()),
                     'districts_complete_without_youtube': no_yt_complete,
                     'districts_completable_at_all': complete_possible,
                     'districts_expected_complete_with_rot': int((exp_succ >= K - 1e-9).sum()),
                     'districts_short_of_K': int((rem > 0).sum()), 'clips_short': int(rem.sum()),
                     'youtube_clips': per['youtube'],
                     'youtube_distinct_videos_first_choice': len(vids_first),
                     'youtube_distinct_videos_shared_within_district': len(vids_shared)}
        log('quilt', K, quilts[K])
    out['quilts'] = quilts

    # district candidates (15 per district): free clips first, then each cell's best candidate, ranked for spread
    L = np.load(B / 'base/layout.npz')
    q = L['cq'].astype(np.int64)
    r = L['cr'].astype(np.int64)
    meta = json.loads(gzip.open(B / 'opus/opus_meta.json.gz').read())
    coc = L['cell_of_cent']
    pk = pd.DataFrame([(int(coc[int(k)]), v['aid'], v.get('l1', ''), v.get('cap', ''), v.get('lic', ''))
                       for k, v in meta.items()], columns=['cell', 'aid', 'tax_l1', 'caption', 'licence'])
    aids_dir = B / 'sample_plan/aids'
    si = json.loads((B / 'shards_index.json').read_text())
    aids = np.concatenate([np.load(aids_dir / f'shard_{s:02d}.audio_id.i64.npy') for s in range(si['n_shards'])])
    want = pk.aid.to_numpy(np.int64)
    srt = np.argsort(aids)
    pos = np.searchsorted(aids[srt], want)
    pk['row'] = srt[np.minimum(pos, len(srt) - 1)]
    pk.loc[aids[pk.row.to_numpy()] != want, 'row'] = -1
    del aids, srt
    hz = hosted.set_index('row')
    pk['source'] = pk.row.map(hz.source)
    pk['fetch_class'] = 'packed'
    pk['kind'] = 'hosted'
    pk['p'] = 1.0
    l3n = None
    first = cand[cand.groupby('cell').cumcount() == 0].copy()   # each uncovered cell's first candidate in stage order (lowest risk tier, then score)
    # extra hosted open/sharealike rows from packed cells (not the packed row itself)
    hx = hosted[(hosted.config != 'noncommercial')]
    hx = hx.assign(cell=np.asarray(cell[hx.row.to_numpy()]))
    hx = hx[~hx.row.isin(set(pk.row))]
    hx = hx.drop_duplicates('cell')
    hx = hx.assign(fetch_class='hosted_os', kind='hosted', p=P.get('hosted_os', 0.98), licence=hx.license,
                   caption=hx.short_caption,
                   url='https://huggingface.co/datasets/laion/laion-audio-xl/resolve/{rev}/' + hx.file + '#row_group=' +
                       hx.row_group.astype(str) + '&row=' + hx.row_in_file.astype(str))
    items = pd.concat([
        pk.assign(url='packed: bundle opus', youtube_id=None, start_s=np.nan, end_s=np.nan, duration=3.0, group=0)[
            ['cell', 'row', 'source', 'licence', 'kind', 'url', 'youtube_id', 'start_s', 'end_s', 'duration', 'caption', 'tax_l1', 'fetch_class', 'p', 'group']],
        first.assign(p=first.p_success - first.fetch_class.map(lambda c: 0.10 if c == 'youtube' else (0.02 if c == 'web_file' else 0.0)), group=1)[
            ['cell', 'row', 'source', 'licence', 'kind', 'url', 'youtube_id', 'start_s', 'end_s', 'duration', 'caption', 'tax_l1', 'fetch_class', 'p', 'group']],
        hx.assign(youtube_id=None, start_s=np.nan, end_s=np.nan, group=1)[
            ['cell', 'row', 'source', 'licence', 'kind', 'url', 'youtube_id', 'start_s', 'end_s', 'duration', 'caption', 'tax_l1', 'fetch_class', 'p', 'group']],
    ], ignore_index=True)
    items = items[items.row >= 0]
    items['district'] = dist[items.cell.to_numpy()]
    items['q'] = q[items.cell.to_numpy()]
    items['r'] = r[items.cell.to_numpy()]
    items['l3'] = np.asarray(l3[items.row.to_numpy()])
    items['l1i'] = np.asarray(l1[items.row.to_numpy()])
    # district diameter in hexagons (max distance of its cells from their centroid x2, approx)
    dq = pd.DataFrame({'d': dist, 'q': q, 'r': r})
    g = dq.groupby('d')
    cq_ = g.q.mean(); cr_ = g.r.mean()
    rad = np.sqrt(((dq.q - dq.d.map(cq_)) ** 2 + (dq.r - dq.d.map(cr_)) ** 2 + (dq.q - dq.d.map(cq_)) * (dq.r - dq.d.map(cr_))))
    diam = (2 * rad.groupby(dq.d).max()).clip(lower=1.0)
    rows_out = []
    spread_stats = {4: [], 6: [], 10: []}
    for d, grp in items.groupby('district', sort=False):
        grp = grp.reset_index(drop=True)
        n = len(grp)
        qq = grp.q.to_numpy(); rr = grp.r.to_numpy()
        hd = (np.abs(qq[:, None] - qq[None]) + np.abs(rr[:, None] - rr[None]) + np.abs((qq + rr)[:, None] - (qq + rr)[None])) / 2
        dia = float(diam.get(d, 1.0))
        chosen_i = []
        mind = np.full(n, dia)
        seen_l3 = set(); seen_l1 = set()
        used_cells = set()
        avail_m = np.ones(n, bool)
        for step_ in range(min(15, n)):
            spread = np.minimum(mind / dia, 1.0) + 0.2 * ~np.isin(grp.l3.to_numpy(), list(seen_l3)) + 0.1 * ~np.isin(grp.l1i.to_numpy(), list(seen_l1))
            val = np.where(grp.group.to_numpy() == 0, 10.0, grp.p.to_numpy()) + 0.6 * spread
            val = np.where(avail_m, val, -np.inf)
            # a second clip from a cell already chosen only after every other cell
            val = val - 5.0 * grp.cell.isin(used_cells).to_numpy()
            j = int(np.argmax(val))
            if not np.isfinite(val[j]):
                break
            chosen_i.append((j, float(val[j]), float(min(mind[j] / dia, 1.0))))
            avail_m[j] = False
            mind = np.minimum(mind, hd[j])
            seen_l3.add(grp.l3[j]); seen_l1.add(grp.l1i[j]); used_cells.add(grp.cell[j])
        for rk, (j, v, sp) in enumerate(chosen_i):
            x = grp.iloc[j]
            rows_out.append((d, rk + 1, int(x.cell), int(x.row), x.source, x.licence, x.kind, x.url, x.youtube_id,
                             x.start_s, x.end_s, x.duration, x.caption, x.tax_l1, v, x.fetch_class, sp,
                             f"{x.fetch_class}{' (free)' if x.group == 0 else ''}; min hex distance to earlier picks = {sp:.2f} of district diameter"))
        for K in (4, 6, 10):
            if len(chosen_i) >= K:
                js = [c[0] for c in chosen_i[:K]]
                sub = hd[np.ix_(js, js)]
                spread_stats[K].append((sub[np.triu_indices(K, 1)].mean() / dia, len(set(grp.l3[js]))))
    dc = pd.DataFrame(rows_out, columns=['district', 'rank', 'cell', 'row', 'source', 'licence', 'kind', 'url', 'youtube_id',
                                         'start_s', 'end_s', 'duration', 'caption', 'tax_l1', 'score', 'fetch_class',
                                         'spread', 'why'])
    dc.to_parquet(SP / 'district_candidates.parquet', compression='zstd', index=False)
    out['district_candidates_rows'] = int(len(dc))
    out['district_spread'] = {K: {'districts': len(v), 'mean_pairwise_hex_over_diameter': float(np.mean([a for a, _ in v])) if v else None,
                                  'mean_distinct_tax_l3': float(np.mean([b for _, b in v])) if v else None}
                              for K, v in spread_stats.items()}
    # medoid pool vs all rows, district level
    dmed_cells = np.bincount(dist, weights=(med_nonyt & unc).astype(float), minlength=D)
    dall_cells = np.bincount(dist, weights=(nonyt_any & unc).astype(float), minlength=D)
    out['district_medoid_pool'] = {f'K{K}': {'districts_reaching_K_nonyt_from_medoids_plus_free': int((packed + dmed_cells >= K).sum()),
                                             'districts_reaching_K_nonyt_from_all_rows_plus_free': int((packed + dall_cells >= K).sum())}
                                   for K in (4, 6, 10)}
    (T / 'plan.json').write_text(json.dumps(out, indent=1, default=float))
    log('plan.json written')
