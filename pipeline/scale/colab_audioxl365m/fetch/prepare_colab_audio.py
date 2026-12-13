"""Export small, disjoint CPU-worker jobs from the current coverage queue (read-only)."""
import argparse
import datetime
import json
from pathlib import Path
import sqlite3
import tarfile
from types import SimpleNamespace

import numpy as np
from coverage_queue import coverage_targets
from store import BUILD_ROOT, SP_ROOT, DB_PATH


def main():
    p = argparse.ArgumentParser()
    p.add_argument('run_dir', type=Path)
    p.add_argument('--workers', type=int, default=3)
    p.add_argument('--videos', type=int, default=10)
    p.add_argument('--reserve-local', type=int, default=100)
    p.add_argument('--active-local-start', help='Reconstruct and exclude the active local batch at this UTC ISO timestamp')
    p.add_argument('--active-local-videos', type=int, default=100)
    a = p.parse_args()
    if not 1 <= a.workers <= 3 or not 1 <= a.videos <= 300 or a.reserve_local < 0:
        p.error('Supported range: 1–3 workers and 1–300 videos each')
    if a.run_dir.exists():
        p.error('Use a new run directory to preserve prior plans and results')
    conn = sqlite3.connect('file:'+str(DB_PATH)+'?mode=ro', uri=True)
    try:
        dist = np.load(BUILD_ROOT/'base/text/cell_district.i32.npy')
        base = np.load(SP_ROOT/'tables/has_clip.npy')
        fetched = {r[0] for r in conn.execute('SELECT cell_id FROM clips')}
        filled = base.copy(); filled[list(fetched)] = True
        store = SimpleNamespace(conn=conn, dist=dist, base_has=base, fetched_cells=fetched,
            district_counts=np.bincount(dist, weights=filled, minlength=int(dist.max())+1))
        q = coverage_targets(store)
        active_vids, active_cells = set(), set()
        if a.active_local_start:
            cutoff = datetime.datetime.fromisoformat(a.active_local_start.replace('Z', '+00:00')).timestamp()
            earlier = {r[0] for r in conn.execute('SELECT cell_id FROM clips WHERE fetched_at<=?', (cutoff,))}
            old_filled = base.copy(); old_filled[list(earlier)] = True
            snapshot = SimpleNamespace(conn=conn, dist=dist, base_has=base, fetched_cells=earlier,
                district_counts=np.bincount(dist, weights=old_filled, minlength=int(dist.max())+1))
            old_queue = coverage_targets(snapshot, attempts_before=cutoff, respect_claims=False)
            active_vids = set(old_queue.youtube_id.drop_duplicates().tolist()[:a.active_local_videos])
            active_cells = set(old_queue[old_queue.youtube_id.isin(active_vids)].cell.tolist())
            q = q[~q.youtube_id.isin(active_vids) & ~q.cell.isin(active_cells)]
    finally:
        conn.close()
    vids = q.youtube_id.drop_duplicates().tolist()[a.reserve_local:a.reserve_local+a.workers*a.videos]
    a.run_dir.mkdir(parents=True)
    summary = dict(reserved_for_local_next_batch=a.reserve_local, workers=[],
                   active_local_videos=sorted(active_vids), active_local_cells=len(active_cells))
    cells = set()
    for w in range(a.workers):
        selected = vids[w::a.workers]
        sub = q[q.youtube_id.isin(selected)]
        assert not cells.intersection(sub.cell.tolist())
        cells.update(sub.cell.tolist())
        target = a.run_dir/f'worker-{w+1}-targets.json'
        sub.to_json(target, orient='records', indent=1)
        with tarfile.open(a.run_dir/f'worker-{w+1}-input.tar.gz', 'w:gz') as t:
            for name in ['store.py', 'fetch_s5_youtube_pilot.py']:
                t.add(Path(__file__).with_name(name), arcname=name)
            t.add(target, arcname='targets.json')
        summary['workers'].append(dict(worker=w+1, videos=len(selected), cells=len(sub), video_ids=selected))
    summary['cells'] = len(cells)
    (a.run_dir/'plan.json').write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    main()
