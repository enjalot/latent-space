"""Phase 4 (Colab High-RAM CPU or gsv): Assemble unified records + run hexmap build (no LLM naming) + upload bundle."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve()
_CANDS = [_HERE.parent]
if len(_HERE.parents) > 3:
    _CANDS.insert(0, _HERE.parents[3] / 'configs' / 'prep')
for _cand in _CANDS:
    if _cand.exists() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from openalex_records_stream import concat_record_shards  # noqa: E402


def rclone_cmd(args: list[str], retries: int = 4) -> subprocess.CompletedProcess:
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            return subprocess.run(['rclone', *args], check=True, text=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            last_err = e
            print(f'[rclone retry {attempt}/{retries}] {args[:3]} err={e.stderr[-300:]!r}', flush=True)
            time.sleep(min(30, 5 * attempt))
    raise RuntimeError(f'rclone failed: {args}\n{last_err.stderr if last_err else ""}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--remote', default='gdrive:openalex125m')
    ap.add_argument('--work', default='/content/work/openalex125m')
    ap.add_argument('--out', default='/content/out/hexmap')
    ap.add_argument('--config', default='/content/src/latent-hunt-lab-text2d/configs/openalex125m.toml')
    ap.add_argument('--basemap-repo', default='/content/src/latent-basemap')
    ap.add_argument('--hexmap-repo', default='/content/src/latent-hunt-lab-text2d')
    ap.add_argument('--threads', type=int, default=12)
    args = ap.parse_args()

    remote = args.remote.rstrip('/')
    work = Path(args.work)
    map_v2 = work / 'map_v2_2d'
    rec_shards = work / 'records_shards'
    rec_dir = work / 'records'
    for d in (work, map_v2, rec_shards, rec_dir):
        d.mkdir(parents=True, exist_ok=True)

    t0 = time.monotonic()
    rclone_cmd(['copyto', f'{remote}/meta/manifest.json', str(work / 'manifest.json')])
    manifest = json.loads((work / 'manifest.json').read_text())
    n_shards = int(manifest['n_shards'])
    N = int(manifest['total_rows'])

    # 1. Fetch Phase 3 map_v2_2d (~11 GB)
    dl_flags = ['--transfers=4', '--multi-thread-streams=4', '--multi-thread-cutoff=64M', '--drive-chunk-size=256M', '--no-traverse']
    print('Fetching map/ (~11 GB) from Drive...', flush=True)
    rclone_cmd(['copy', f'{remote}/map/levels', str(map_v2 / 'levels'), *dl_flags])
    # Ensure canonical basemap.recipe level directory names (32768, 262144, 1048576) exist alongside 15/18/20
    for exp_s, cnt_s in (('15', '32768'), ('18', '262144'), ('20', '1048576')):
        src_l = map_v2 / 'levels' / exp_s
        dst_l = map_v2 / 'levels' / cnt_s
        if src_l.exists() and not dst_l.exists():
            os.symlink(src_l.resolve(), dst_l)
    for fn in ('top15.i32.npy', 'cos1.f32.npy', 'recipe.json', 'top.npy', 'top-2d-dreams.npy', 'world.npz', 'layer.f32.npy'):
        rclone_cmd(['copyto', f'{remote}/map/{fn}', str(map_v2 / fn), *dl_flags])
    rclone_cmd(['copyto', f'{remote}/map/parents_recipe.npz', str(map_v2 / 'parents.npz'), *dl_flags])
    if subprocess.run(['rclone', 'lsf', f'{remote}/map/center.npy'], capture_output=True, text=True).stdout.strip():
        rclone_cmd(['copyto', f'{remote}/map/center.npy', str(map_v2 / 'center.npy'), *dl_flags])
        rclone_cmd(['copyto', f'{remote}/map/center.json', str(map_v2 / 'center.json'), *dl_flags])

    # 2. Fetch records_shards (~37 GB) and stream-concatenate into records/ (then delete shards to save disk!)
    if not (rec_dir / 'openalex.rec').exists() or not (rec_dir / 'titles.bin').exists():
        print('Fetching records_shards/ (~37 GB) from Drive...', flush=True)
        rclone_cmd(['copy', f'{remote}/records_shards', str(rec_shards), *dl_flags])
        print('Streaming records_shards -> unified records/{openalex.rec,titles.bin}...', flush=True)
        stats = concat_record_shards(range(n_shards), rec_shards, rec_dir, expected_rows=N)
        print(f'Concatenated records: {json.dumps(stats)}', flush=True)
        shutil.rmtree(rec_shards, ignore_errors=True)

    # 3. Run hexmap pipeline (zero LLM API calls!)
    env = dict(os.environ)
    env['PYTHONPATH'] = f"{args.hexmap_repo}/pipeline:{args.basemap_repo}" + (
        os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else ''
    )
    env['HEXMAP_THREADS'] = str(args.threads)

    cmd = [
        sys.executable, '-m', 'hexmap',
        'map,layout,celltext,names,bundle,bake,info,facets,verify',
        '--config', args.config,
    ]
    print('[hexmap]', ' '.join(cmd), flush=True)
    subprocess.run(cmd, check=True, env=env)

    # 4. Upload final ~10.3 GB bundle to Drive!
    bundle_dir = Path(args.out) / 'openalex125m'
    assert bundle_dir.exists(), f'Expected bundle at {bundle_dir}'
    print(f'Uploading final verified bundle {bundle_dir} to {remote}/bundle/openalex125m ...', flush=True)
    rclone_cmd(['copy', str(bundle_dir), f'{remote}/bundle/openalex125m', '--transfers=4', '--drive-chunk-size=256M', '--no-traverse', '--retries=5'])
    print(f'Phase 4 complete in {(time.monotonic() - t0)/60:.1f} min!', flush=True)


if __name__ == '__main__':
    main()
