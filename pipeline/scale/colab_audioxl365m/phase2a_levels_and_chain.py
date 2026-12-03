"""Phase 2a for Rung 2 (Colab A100/L4): LAION-Audio-XL 365M (CLAP2-M 640d).
Builds unified eval/q4096 + shards_index, fits 2^15 / 2^18 / 2^20 spherical GPU e-means centroids,
computes exact parents.npz, runs DREAMS-openTSNE 2D + basemap.recipe chain, and builds Recipe v2 nested-4m client.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import subprocess
from pathlib import Path

import numpy as np

# Reuse all core GPU e-means & top-k primitives directly from TreeOfLife Phase 2a!
_HERE = Path(__file__).resolve()
for cand in (_HERE.parent, _HERE.parent.parent / 'colab_treeoflife233m'):
    if cand.exists() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

import phase2a_levels_and_chain as TOL2A  # noqa: E402


def build_audio_shards_index_and_eval(remote: str, work: Path, manifest: dict) -> dict:
    n_shards = int(manifest['n_shards'])
    meta_dir = work / 'shard_metas'
    eval_dir = work / 'eval'
    meta_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)

    print(f'Downloading {n_shards} Audio-XL shard metas & eval slices...', flush=True)
    TOL2A.rclone_cmd(['copy', f'{remote}/shards', str(meta_dir), '--include', 'shard_*.meta.json', '--transfers=8'])
    TOL2A.rclone_cmd(['copy', f'{remote}/eval', str(eval_dir), '--include', 'q_*', '--transfers=8'])

    metas = [json.loads((meta_dir / f'shard_{s:02d}.meta.json').read_text()) for s in range(n_shards)]
    start = 0
    shard_rows = []
    q_vecs_list, q_gids_list, q_aids_list = [], [], []
    for s, m in enumerate(metas):
        nr = int(m['n_rows'])
        shard_rows.append({'shard_id': s, 'start_row': start, 'n_rows': nr, 'n_zero_norm': int(m.get('n_zero_norm', 0))})
        q_vecs_list.append(np.load(eval_dir / f'q_{s:02d}.f32.npy'))
        q_gids_list.append(np.load(eval_dir / f'q_{s:02d}.local_i64.npy') + start)
        q_aids_list.append(np.load(eval_dir / f'q_{s:02d}.audio_id.i64.npy'))
        start += nr

    Q_all = np.concatenate(q_vecs_list, axis=0)
    G_all = np.concatenate(q_gids_list, axis=0)
    A_all = np.concatenate(q_aids_list, axis=0)
    rng = np.random.default_rng(4096)
    target_q = min(4096, len(Q_all))
    keep = np.sort(rng.choice(len(Q_all), size=target_q, replace=False))

    np.save(eval_dir / 'q4096.f32.npy', Q_all[keep].astype(np.float32))
    np.save(eval_dir / 'q4096.i64.npy', G_all[keep].astype(np.int64))
    np.save(eval_dir / 'q4096.audio_id.i64.npy', A_all[keep].astype(np.int64))

    shards_index = {
        'dataset': manifest['emb_dataset'],
        'config': manifest['emb_config'],
        'revision': manifest['emb_revision'],
        'dim': int(manifest['dim']),
        'n_shards': n_shards,
        'total_rows': int(start),
        'eval_queries': int(target_q),
        'shards': shard_rows,
    }
    (work / 'shards_index.json').write_text(json.dumps(shards_index, indent=2))
    TOL2A.rclone_cmd(['copyto', str(work / 'shards_index.json'), f'{remote}/shards_index.json'])
    for fn in ('q4096.f32.npy', 'q4096.i64.npy', 'q4096.audio_id.i64.npy'):
        TOL2A.rclone_cmd(['copyto', str(eval_dir / fn), f'{remote}/eval/{fn}'])
    print(f'Unified Audio-XL shards_index: total_rows={start:,}, dim={manifest["dim"]}, q4096={target_q}', flush=True)
    return shards_index


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', type=Path, required=True)
    ap.add_argument('--basemap-repo', type=Path, required=True)
    ap.add_argument('--remote-root', type=str, default='gdrive:audioxl365m')
    ap.add_argument('--work', type=Path, default=Path('/content/work_aud_p2a'))
    ap.add_argument('--c20-source', choices=['full', 'sample'], default='full')
    ap.add_argument('--c20-epochs', type=int, default=2)
    a = ap.parse_args()

    sys.path.insert(0, str(a.basemap_repo))
    from basemap.recipe.dreams import dreams_opentsne_positions
    from basemap.recipe.client import build_client_index

    a.work.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(a.manifest.read_text())
    shards_index = build_audio_shards_index_and_eval(a.remote_root, a.work, manifest)
    n_shards = int(shards_index['n_shards'])

    sample_dir = a.work / 'sample_20m'
    sample_dir.mkdir(parents=True, exist_ok=True)
    need_sample = not all(TOL2A.remote_exists(f'{a.remote_root}/levels/{e}/centroids.npy') for e in ('15', '18', '20'))
    if need_sample:
        print('Downloading Audio-XL sample_20m (~12.8 GiB) from Drive...', flush=True)
        TOL2A.rclone_cmd(['copy', f'{a.remote_root}/sample_20m', str(sample_dir), '--transfers=8', '--multi-thread-streams=4'])
    else:
        print('All 3 Audio-XL centroid levels (15, 18, 20) already exist on Drive — skipping sample_20m download!', flush=True)

    lev_dir = a.work / 'levels'
    for exp_s in ('15', '18', '20'):
        (lev_dir / exp_s).mkdir(parents=True, exist_ok=True)

    level_recs = {}
    for exp_s, k, seed in [('15', 1 << 15, 0), ('18', 1 << 18, 1)]:
        out_p = lev_dir / exp_s / 'centroids.npy'
        rem_p = f'{a.remote_root}/levels/{exp_s}/centroids.npy'
        if TOL2A.remote_exists(rem_p):
            TOL2A.rclone_cmd(['copyto', rem_p, str(out_p)])
        else:
            C, rec = TOL2A.fit_emeans_on_sample(sample_dir, n_shards, k=k, seed=seed, epochs=3)
            np.save(out_p, C)
            level_recs[exp_s] = rec
            TOL2A.rclone_cmd(['copyto', str(out_p), rem_p, '--drive-chunk-size=128M'])
            print(f'[Audio-XL level {exp_s}] uploaded ({json.dumps(rec)})', flush=True)

    out_20 = lev_dir / '20' / 'centroids.npy'
    rem_20 = f'{a.remote_root}/levels/20/centroids.npy'
    if TOL2A.remote_exists(rem_20):
        TOL2A.rclone_cmd(['copyto', rem_20, str(out_20), '--multi-thread-streams=4'])
    else:
        if a.c20_source == 'full':
            C20, rec20 = TOL2A.fit_emeans_stream_full(shards_index, sample_dir, a.remote_root, a.work, k=1 << 20, seed=2, epochs=a.c20_epochs)
        else:
            C20, rec20 = TOL2A.fit_emeans_on_sample(sample_dir, n_shards, k=1 << 20, seed=2, epochs=3)
        np.save(out_20, C20)
        level_recs['20'] = rec20
        TOL2A.rclone_cmd(['copyto', str(out_20), rem_20, '--drive-chunk-size=128M'])
        print(f'[Audio-XL level 20] uploaded ({json.dumps(rec20)})', flush=True)

    import shutil
    map_dir = a.work / 'map_v2_2d'
    if map_dir.exists():
        shutil.rmtree(map_dir)
    C15 = np.load(lev_dir / '15' / 'centroids.npy')
    C18 = np.load(lev_dir / '18' / 'centroids.npy')
    C20 = np.load(lev_dir / '20' / 'centroids.npy')
    p18_to_15, _ = TOL2A.exact_topk_gpu(C18, C15, k=15)
    p20_to_18, _ = TOL2A.exact_topk_gpu(C20, C18, k=15)
    parents_tmp = a.work / 'parents_init.npz'
    np.savez(
        parents_tmp,
        p262144=p18_to_15.astype(np.int32),
        p1048576=p20_to_18.astype(np.int32),
    )

    W_top, dreams_meta = dreams_opentsne_positions(C15, dim=2, perplexity=30.0, lam=0.03, seed=0, threads=os.cpu_count() or 8)
    top_dreams_tmp = a.work / 'top-2d-dreams.npy'
    np.save(top_dreams_tmp, W_top.astype(np.float64))
    print(f'[Audio-XL DREAMS-2D] {json.dumps(dreams_meta)}', flush=True)

    env = dict(os.environ, PYTHONPATH=str(a.basemap_repo))
    subprocess.run([sys.executable, '-m', 'basemap.recipe', 'init',
                    '--map', str(map_dir), '--from', str(a.work), '--levels', '15,18,20',
                    '--parents', str(parents_tmp), '--parent-keys', 'p262144,p1048576',
                    '--dim', '2'], check=True, env=env)
    shutil.copy2(top_dreams_tmp, map_dir / 'top-2d-dreams.npy')
    (map_dir / 'top-2d-dreams.json').write_text(json.dumps(dreams_meta, indent=2))
    subprocess.run([sys.executable, '-m', 'basemap.recipe', 'top',
                    '--map', str(map_dir), '--positions', str(map_dir / 'top-2d-dreams.npy'),
                    '--dim', '2'], check=True, env=env)
    subprocess.run([sys.executable, '-m', 'basemap.recipe', 'chain',
                    '--map', str(map_dir), '--device', 'cuda'], check=True, env=env)

    try:
        cmeta = build_client_index(map_dir, threads=os.cpu_count() or 8)
        print(f'[Audio-XL client index] {json.dumps(cmeta)}', flush=True)
        cdir = map_dir / 'client'
        if cdir.exists():
            TOL2A.rclone_cmd(['copy', str(cdir), f'{a.remote_root}/client_nested4m', '--transfers=4', '--drive-chunk-size=128M'])
    except Exception as e:
        print(f'[Audio-XL client index note] {e}', flush=True)

    for fn in ('recipe.json', 'top.npy', 'top-2d-dreams.npy', 'top-2d-dreams.json', 'world.npz', 'parents.npz'):
        fp = map_dir / fn
        if fp.exists():
            TOL2A.rclone_cmd(['copyto', str(fp), f'{a.remote_root}/map_v2_2d/{fn}', '--drive-chunk-size=128M'])
    (a.work / 'phase2a_summary.json').write_text(json.dumps({'levels': level_recs, 'dreams': dreams_meta}, indent=2))
    TOL2A.rclone_cmd(['copyto', str(a.work / 'phase2a_summary.json'), f'{a.remote_root}/map_v2_2d/phase2a_summary.json'])
    print('AUDIO-XL PHASE 2a COMPLETE!', flush=True)


if __name__ == '__main__':
    main()
