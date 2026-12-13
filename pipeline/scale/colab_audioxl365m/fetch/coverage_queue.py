"""Coverage-first YouTube queue, bounded per video; no change to network pacing.

Try alternate candidates when a video is permanently unavailable. Prefer new
videos within each district, prioritize districts with no audio, then yield per
video. Diversity is a preference, not a ceiling on per-cell coverage. Already-filled cells never enter the queue. Six previews is not a ceiling.
"""
import json
import time
import pandas as pd
from store import SP_ROOT, FETCH_ROOT

PERMANENT = ('private', 'unavailable', 'age_restricted', 'geo_blocked', 'copyright', 'restricted')


def select_coverage(candidates, filled, district_counts, failed_videos=(), used_pairs=(), max_sections=12):
    q = candidates[~candidates.cell.isin(filled) & ~candidates.youtube_id.isin(failed_videos)].copy()
    if q.empty:
        return q
    pairs = pd.MultiIndex.from_frame(q[['district', 'youtube_id']])
    q['repeat_video'] = pairs.isin(list(used_pairs))
    q['district_count'] = q.district.map(lambda d: int(district_counts[int(d)]))
    q = q.sort_values(['district_count', 'repeat_video', 'score', 'rank', 'cell'], ascending=[True, True, False, True, True])
    q = q.drop_duplicates('cell')
    # Bound downloads/decoding even when one video has thousands of candidates.
    q = q.groupby('youtube_id', sort=False).head(max_sections).copy()
    q['empty_districts'] = q.district_count.eq(0).groupby(q.youtube_id).transform('sum')
    q['vdeg'] = q.groupby('youtube_id').cell.transform('size')
    return q.sort_values(['empty_districts', 'vdeg', 'youtube_id', 'district_count', 'cell'], ascending=[False, False, True, True, True])


def active_claims(path=None, now=None):
    path = path or FETCH_ROOT/'colab_claims.json'
    if not path.exists():
        return set(), set()
    data = json.loads(path.read_text())
    if data['expires_at'] <= (time.time() if now is None else now):
        return set(), set()
    return set(data['videos']), set(data['cells'])


def coverage_targets(store, attempts_before=None, respect_claims=True):
    q = pd.read_parquet(SP_ROOT / 'candidates.parquet', filters=[('fetch_class', '=', 'youtube')],
                       columns=['cell', 'rank', 'row', 'youtube_id', 'start_s', 'end_s', 'source', 'licence', 'caption', 'tax_l1', 'score'])
    q['district'] = store.dist[q.cell.to_numpy()]
    filled = set(store.base_has.nonzero()[0].tolist()) | store.fetched_cells
    failed, used = set(), set()
    if respect_claims:
        reserved_videos, reserved_cells = active_claims()
        filled.update(reserved_cells)
        failed.update(reserved_videos)
    from urllib.parse import urlparse, parse_qs
    query = "SELECT cell_id,url,status FROM attempts WHERE host='www.youtube.com'"
    params = ()
    if attempts_before is not None:
        query += ' AND tried_at<=?'
        params = (attempts_before,)
    for cid, url, status in store.conn.execute(query, params):
        vid = parse_qs(urlparse(url or '').query).get('v', [''])[0]
        if status in PERMANENT: failed.add(vid)
        if status == 'ok': used.add((int(store.dist[cid]), vid))
    return select_coverage(q, filled, store.district_counts, failed, used)
