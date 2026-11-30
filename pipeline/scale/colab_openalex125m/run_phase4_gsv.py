"""Phase 4 on gsv (0 Colab CUs, 125 GiB RAM, 32 CPUs):

1. Downloads map/ (~11 GB) and records_shards/ (~37 GB) from gdrive:openalex125m/ into
   /data2/hunt-lab/hexmap/build/openalex125m/ and streams unified records/ (deleting shards after).
2. Runs hexmap map,layout,celltext,names,bundle,bake,info,facets,verify with exact cKDTree
   weighted Lloyd k-means for large k>=256 (avoiding 10h sklearn KMeans on k=12,513) and
   fast rooms.npz (skipping unused O(r^2) room spacing and 1M x 1M CPU centroid_radii).
3. Uploads the verified ~7.2 GB bundle to gdrive:openalex125m/bundle/openalex125m/ while keeping
   the local bundle at /data2/hunt-lab/hexmap/openalex125m/.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path('/home/enjalot/code/latent-hunt-lab-text2d')
BASEMAP = Path('/home/enjalot/code/latent-basemap')
WORK = Path('/data2/hunt-lab/hexmap/build/openalex125m')
OUT = Path('/data2/hunt-lab/hexmap')
CONFIG = REPO / 'configs' / 'openalex125m_gsv.toml'
REMOTE = 'gdrive:openalex125m'

sys.path.insert(0, str(REPO / 'configs' / 'prep'))
sys.path.insert(0, str(REPO / 'pipeline'))
sys.path.insert(0, str(BASEMAP))

from openalex_records_stream import concat_record_shards  # noqa: E402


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


def main():
    t0 = time.monotonic()
    map_v2 = WORK / 'map_v2_2d'
    rec_shards = WORK / 'records_shards'
    rec_dir = WORK / 'records'
    for d in (WORK, map_v2, rec_shards, rec_dir):
        d.mkdir(parents=True, exist_ok=True)

    dl_flags = ['--transfers=6', '--multi-thread-streams=4', '--multi-thread-cutoff=64M', '--drive-chunk-size=256M', '--no-traverse']

    if not (WORK / 'manifest.json').exists():
        rclone_cmd(['copyto', f'{REMOTE}/meta/manifest.json', str(WORK / 'manifest.json'), *dl_flags])
    manifest = json.loads((WORK / 'manifest.json').read_text())
    n_shards = int(manifest['n_shards'])
    N = int(manifest['total_rows'])

    # 1. Fetch Phase 3 map_v2_2d (~11 GB)
    if not (map_v2 / 'layer.f32.npy').exists() or not (map_v2 / 'top15.i32.npy').exists():
        print('Fetching map/ (~11 GB) from Drive...', flush=True)
        rclone_cmd(['copy', f'{REMOTE}/map/levels', str(map_v2 / 'levels'), *dl_flags])
        for fn in ('top15.i32.npy', 'cos1.f32.npy', 'recipe.json', 'top.npy', 'top-2d-dreams.npy', 'world.npz', 'layer.f32.npy', 'score_125m.json'):
            rclone_cmd(['copyto', f'{REMOTE}/map/{fn}', str(map_v2 / fn), *dl_flags])
        rclone_cmd(['copyto', f'{REMOTE}/map/parents_recipe.npz', str(map_v2 / 'parents.npz'), *dl_flags])
    for exp_s, cnt_s in (('15', '32768'), ('18', '262144'), ('20', '1048576')):
        src_l = map_v2 / 'levels' / exp_s
        dst_l = map_v2 / 'levels' / cnt_s
        if src_l.exists() and not dst_l.exists():
            os.symlink(src_l.resolve(), dst_l)

    # 2. Fetch records_shards (~37 GB) and stream-concatenate into records/
    if not (rec_dir / 'openalex.rec').exists() or not (rec_dir / 'titles.bin').exists():
        print('Fetching records_shards/ (~37 GB) from Drive...', flush=True)
        rclone_cmd(['copy', f'{REMOTE}/records_shards', str(rec_shards), *dl_flags])
        print('Streaming records_shards -> unified records/{openalex.rec,titles.bin}...', flush=True)
        stats = concat_record_shards(range(n_shards), rec_shards, rec_dir, expected_rows=N)
        print(f'Concatenated records: {json.dumps(stats)}', flush=True)
        shutil.rmtree(rec_shards, ignore_errors=True)

    # 3. Monkey-patch cut_rooms_kmeans + build_map's rooms call in-process (keeps latent-basemap repo 100% clean!)
    import basemap.recipe.rooms as BR
    BR.cut_rooms_kmeans = fast_cut_rooms_kmeans

    import hexmap.config as HC
    import hexmap.recipe as HR
    import hexmap.steps as HS

    cfg = HC.load(CONFIG)

    # Pre-build <work>/map + scaled layer + fast rooms.npz cleanly without O(r^2) spacing or 1M x 1M CPU centroid_radii
    m = cfg.work / 'map'
    rec_p = cfg.work / 'map.json'
    if not ((m / 'rooms.npz').exists() and rec_p.exists()):
        print('== map (base) [fast gsv path]', flush=True)
        if not (m / 'layer.f32.npy').exists():
            m.mkdir(parents=True, exist_ok=True)
            for f in ('levels', 'top15.i32.npy', 'cos1.f32.npy', 'parents.npz', 'center.npy', 'center.json'):
                if (map_v2 / f).exists() and not (m / f).exists():
                    os.symlink((map_v2 / f).resolve(), m / f)
            for f in ('recipe.json', 'top.npy', 'world.npz', 'layer.f32.npy'):
                shutil.copyfile(map_v2 / f, m / f)
            HR.scale_map(cfg, m)
        if not (m / 'rooms.npz').exists():
            W = np.load(m / 'world.npz')['W']
            c_mass = HR.finest_mass(m, len(W))
            node_room = np.load(cfg.work / 'room-labels.i32.npy').astype(np.int32)
            k_rooms = int(node_room.max()) + 1
            rmass, rcen, rrad = BR.room_stats(W, c_mass, node_room, k_rooms)
            np.savez(
                m / 'rooms.npz',
                c_mass=c_mass, node_room=node_room, node_room_display=node_room,
                rmass=rmass, rmass_home=rmass, rcen=rcen, rcen_home=rcen,
                rrad=rrad, rrad_home=rrad, rspaced=rcen, rspaced_home=rcen,
                centroid_radii=np.zeros(len(W), np.float32),
            )
            print(f'rooms.npz written ({k_rooms:,d} rooms) in fast mode!', flush=True)
        rec_p.write_text(json.dumps(dict(
            mode='existing',
            recipe=json.loads((m / 'recipe.json').read_text()),
            scale=json.loads((m / 'scale.json').read_text()),
            seconds=round(time.monotonic() - t0, 1),
        ), indent=1))

    # 4. Run full remaining hexmap steps in-process (inherits patched fast_cut_rooms_kmeans for layout!)
    os.environ['HEXMAP_THREADS'] = '16'
    steps = ['layout', 'celltext', 'names', 'bundle', 'bake', 'info', 'facets', 'verify']
    for s in steps:
        print(f'== {s} (base)', flush=True)
        HS.STEPS[s](cfg, 'base')

    # 5. Upload final verified bundle (~7.2 GB) to Drive!
    bundle_dir = OUT / 'openalex125m'
    assert bundle_dir.exists(), f'Missing bundle {bundle_dir}'
    print(f'Uploading verified bundle {bundle_dir} -> {REMOTE}/bundle/openalex125m ...', flush=True)
    rclone_cmd(['copy', str(bundle_dir), f'{REMOTE}/bundle/openalex125m', '--transfers=6', '--drive-chunk-size=256M', '--no-traverse', '--retries=5'])
    print(f'PHASE 4 COMPLETE ON GSV in {(time.monotonic() - t0) / 60:.1f} min!', flush=True)


if __name__ == '__main__':
    main()
