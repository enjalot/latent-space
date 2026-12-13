#!/usr/bin/env python3
"""Plan, upload, and verify ShuffleSnap tile pyramids on Cloudflare R2.

Follows deploy/r2.py and deploy/hexmap/r2.py conventions:
  - Resumable, never overwrites existing keys with different sizes
  - Cache-Control: public, max-age=31536000, immutable
  - .gz files stored as raw bytes (application/gzip, no Content-Encoding)
  - Any thumbs.bin / meta.bin larger than 256 MiB is automatically sharded into
    <= 256 MiB chunks so every object stays below Cloudflare's 512 MiB CDN cache limit,
    with an updated manifest.json referencing `files.thumbs` / `files.meta` shards.

Usage:
  uv run --with boto3 deploy/shufflesnap/r2.py plan --release shufflesnap-20261213a
  uv run --with boto3 deploy/shufflesnap/r2.py upload --release shufflesnap-20261213a --publish --workers 48
  uv run --with boto3 deploy/shufflesnap/r2.py verify --release shufflesnap-20261213a
"""
from __future__ import annotations

import argparse
import io
import json
import mimetypes
import os
import random
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import r2 as R  # noqa: E402

R.TYPES.update({
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.webp': 'image/webp',
    '.bin': 'application/octet-stream',
    '.gz': 'application/gzip',
    '.json': 'application/json',
})

DEFAULT_ROOT = Path('/data2/hunt-lab/hexmap/shufflesnap/tiled')
DEFAULT_MAPS = ['bl1m', 'treeoflife233m', 'monet104-plus8', 'relaion514m', 'bl1m-all', 'monet104m']
SHARD_BYTES = 256 * 1024 * 1024  # 256 MiB: safely under Cloudflare's 512 MiB cache ceiling
SKIP_DIRS = {'bands_done', 'pilot-v1', '__pycache__'}
SKIP_FILES = {'preview_4096.jpg', 'layout_meta.json', 'README.md'}


def shard_spec(path: Path, stem: str):
    size = path.stat().st_size
    if size <= SHARD_BYTES:
        return None
    shards = []
    off = 0
    idx = 0
    while off < size:
        n = min(SHARD_BYTES, size - off)
        shards.append({'url': f'{stem}.{idx:03d}.bin', 'bytes': n, 'offset': off})
        off += n
        idx += 1
    return shards


def map_items(root: Path, release: str, map_id: str, max_z: int | None = None):
    """Return list of (key, source, size, slice_range_or_bytes) sorted by upload priority:
    metadata & sharded binaries first, then pyramid tiles z=0..max_z in ascending zoom order."""
    d = root / map_id
    if not d.is_dir():
        sys.exit(f'missing tiled map dir: {d}')
    prefix = f'hunt/{release}/shufflesnap/tiled/{map_id}'
    manifest = json.loads((d / 'manifest.json').read_text())

    # Optional max_z trim (only if user explicitly requests e.g. --monet-max-z 9)
    if max_z is not None and 'pyramid' in manifest:
        levels = [lv for lv in manifest['pyramid'].get('levels', []) if lv['z'] <= max_z]
        manifest['pyramid']['levels'] = levels
        manifest['pyramid']['max_z'] = max(lv['z'] for lv in levels)
        manifest['pyramid']['total_tiles'] = sum(lv['nx'] * lv['ny'] for lv in levels)

    files_meta = {}
    items = []  # (priority, key, path_or_none, size, payload_or_slice)

    # Top-level files (excluding raw >256 MiB thumbs.bin / meta.bin which we shard)
    for name in sorted(os.listdir(d)):
        p = d / name
        if name in SKIP_DIRS or name in SKIP_FILES or p.is_dir():
            continue
        if name == 'manifest.json':
            continue
        if name in ('thumbs.bin', 'meta.bin'):
            stem = name[:-4]
            sh = shard_spec(p, stem)
            if sh:
                files_meta[stem] = {'shards': [{'url': s['url'], 'bytes': s['bytes']} for s in sh]}
                for s in sh:
                    items.append((0, f"{prefix}/{s['url']}", p, s['bytes'], (s['offset'], s['bytes'])))
                continue
        items.append((0, f'{prefix}/{name}', p, p.stat().st_size, None))

    if files_meta:
        manifest['files'] = files_meta
    man_bytes = (json.dumps(manifest, indent=2) + '\n').encode('utf-8')
    items.insert(0, (0, f'{prefix}/manifest.json', None, len(man_bytes), man_bytes))

    # Pyramid tiles in ascending zoom order z=0, 1, 2, ...
    tiles_dir = d / 'tiles'
    if tiles_dir.is_dir():
        z_dirs = sorted(
            (p for p in tiles_dir.iterdir() if p.is_dir() and p.name.isdigit()),
            key=lambda p: int(p.name),
        )
        for zd in z_dirs:
            z = int(zd.name)
            if max_z is not None and z > max_z:
                continue
            for cur, _, fs in os.walk(zd):
                cur_p = Path(cur)
                for f in sorted(fs):
                    p = cur_p / f
                    rel = p.relative_to(d).as_posix()
                    items.append((1 + z, f'{prefix}/{rel}', p, p.stat().st_size, None))

    items.sort(key=lambda x: (x[0], x[1]))
    return items


def build_inventory(root: Path, release: str, maps: list[str], monet_max_z: int | None):
    groups = {}
    for m in maps:
        mz = monet_max_z if m == 'monet104m' else None
        items = map_items(root, release, m, max_z=mz)
        groups[m] = items
    return groups


def print_plan(groups):
    total_b = total_n = 0
    big = []
    print(f"{'map':26} {'files':>10} {'GB':>9} {'$/month':>8}")
    for name, items in groups.items():
        b = sum(i[3] for i in items)
        total_b += b
        total_n += len(items)
        big += [(i[1], i[3]) for i in items if i[3] > R.CDN_LIMIT]
        print(f'{name:26} {len(items):10,} {b / R.GB:9.2f} {b / R.GB * 0.015:8.2f}')
    print(f"{'TOTAL':26} {total_n:10,} {total_b / R.GB:9.2f} {total_b / R.GB * 0.015:8.2f}")
    print(f'\nStorage: ${total_b / R.GB * 0.015:.2f}/month at $0.015/GB-mo ($0 egress).')
    print(f'Class A upload ops: ~{total_n:,} (1M/mo free, then $4.50/M).')
    if big:
        print(f'WARNING: {len(big)} objects exceed 512 MiB CDN limit!')
    else:
        print('All objects are <= 256 MiB (100% Cloudflare CDN cacheable).')


def make_client(pool_size: int):
    cfg_path = Path.home() / '.config/latent-craft/r2.json'
    if cfg_path.stat().st_mode & 0o077:
        sys.exit('R2 credential file must be mode 600')
    cfg = json.loads(cfg_path.read_text())
    import boto3
    from botocore.config import Config
    return (
        boto3.client(
            's3',
            endpoint_url=f"https://{cfg['account_id']}.r2.cloudflarestorage.com",
            aws_access_key_id=cfg['access_key_id'],
            aws_secret_access_key=cfg['secret_access_key'],
            region_name='auto',
            config=Config(
                retries={'max_attempts': 6, 'mode': 'standard'},
                max_pool_connections=pool_size,
                request_checksum_calculation='when_required',
                response_checksum_validation='when_required',
            ),
        ),
        cfg['bucket'],
    )


def do_upload(groups, release: str, publish: bool, workers: int):
    s3, bucket = make_client(max(16, workers + 8))
    prefix = f'hunt/{release}/shufflesnap/tiled/'
    t_list = time.monotonic()
    have = R.existing(s3, bucket, prefix)
    print(f'Listed {len(have):,} existing keys under {prefix} in {time.monotonic() - t_list:.1f}s', flush=True)

    # Preserve group order (small cell grids -> bl1m-all -> monet104m z=0..max_z)
    all_items = [i for items in groups.values() for i in items]
    clash = [(i[1], i[3], have[i[1]]) for i in all_items if i[1] in have and have[i[1]] != i[3]]
    if clash:
        sys.exit(f'{len(clash)} objects exist with a different size (first: {clash[0]}); use a new release name')

    todo = [i for i in all_items if i[1] not in have]
    todo_bytes = sum(i[3] for i in todo)
    print(f'{len(all_items) - len(todo):,} already uploaded; {len(todo):,} to send ({todo_bytes / R.GB:.2f} GB) to r2:{bucket}', flush=True)
    if not publish:
        print('dry run; add --publish to send')
        return
    if not todo:
        print('Nothing to upload.')
        return

    from boto3.s3.transfer import TransferConfig
    tc = TransferConfig(multipart_threshold=64 * 1024 * 1024, multipart_chunksize=32 * 1024 * 1024, max_concurrency=4)
    done = [0, 0]
    t0 = time.monotonic()

    def send(item):
        _, key, path, size, payload = item
        ext = Path(key).suffix.lower()
        ctype = R.TYPES.get(ext, mimetypes.guess_type(key)[0] or 'application/octet-stream')
        extra = {'ContentType': ctype, 'CacheControl': R.CACHE}
        if isinstance(payload, bytes):
            s3.put_object(Bucket=bucket, Key=key, Body=payload, **extra)
        elif isinstance(payload, tuple):
            off, length = payload
            with open(path, 'rb') as f:
                f.seek(off)
                data = f.read(length)
            assert len(data) == length, f'short read on {path}'
            if length <= 64 * 1024 * 1024:
                s3.put_object(Bucket=bucket, Key=key, Body=data, **extra)
            else:
                s3.upload_fileobj(io.BytesIO(data), bucket, key, Config=tc, ExtraArgs=extra)
        else:
            if size <= 16 * 1024 * 1024:
                s3.put_object(Bucket=bucket, Key=key, Body=path.read_bytes(), **extra)
            else:
                s3.upload_file(str(path), bucket, key, Config=tc, ExtraArgs=extra)
        done[0] += 1
        done[1] += size
        if done[0] % 2000 == 0 or done[0] == len(todo):
            el = max(0.1, time.monotonic() - t0)
            mbps = done[1] / (1024 * 1024) / el
            print(f'  {done[0]:,}/{len(todo):,} files | {done[1] / R.GB:.2f}/{todo_bytes / R.GB:.2f} GB | {mbps:.1f} MiB/s | {el:.0f}s', flush=True)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for _ in ex.map(send, todo):
            pass
    el = time.monotonic() - t0
    print(f'DONE: sent {done[0]:,} files ({done[1] / R.GB:.2f} GB) in {el:.1f}s ({done[1] / (1024*1024) / max(0.1, el):.1f} MiB/s)', flush=True)


def do_verify(groups, n_per_map: int = 5):
    rng = random.Random(42)
    bad = done = 0
    for name, items in groups.items():
        # Always check manifest.json + first shard/bin + sampled tiles
        picks = [i for i in items if i[1].endswith('manifest.json') or i[1].endswith('.000.bin') or i[1].endswith('layout-v2.bin.gz')]
        tiles = [i for i in items if '/tiles/' in i[1]]
        picks += rng.sample(tiles, min(n_per_map, len(tiles)))
        for _, key, path, size, payload in picks:
            if size <= 1_000_000:
                a, b = 0, size - 1
                hdr = {}
            else:
                a = rng.randrange(0, size - 4096)
                b = a + 4095
                hdr = {'Range': f'bytes={a}-{b}'}
            hdr.update({
                'Origin': 'https://enjalot.github.io',
                'User-Agent': 'hunt-lab-deploy-check/1',
                'Accept-Encoding': 'gzip, br' if 'Range' in hdr else 'identity',
            })
            try:
                req = urllib.request.Request(R.PUBLIC + key, headers=hdr)
                with urllib.request.urlopen(req, timeout=60) as r:
                    body = r.read()
                    enc = r.headers.get('Content-Encoding')
                    st = r.status
                    cc = r.headers.get('Cache-Control')
                    cors = r.headers.get('Access-Control-Allow-Origin')
                if isinstance(payload, bytes):
                    want = payload[a : b + 1]
                elif isinstance(payload, tuple):
                    off, _ = payload
                    with open(path, 'rb') as f:
                        f.seek(off + a)
                        want = f.read(b - a + 1)
                else:
                    with open(path, 'rb') as f:
                        f.seek(a)
                        want = f.read(b - a + 1)
                ok = (
                    body == want
                    and not enc
                    and cors == '*'
                    and 'immutable' in (cc or '')
                    and (st == 206 if 'Range' in hdr else st == 200)
                )
                note = f"{st} {len(body)}B cache={r.headers.get('CF-Cache-Status')}"
            except Exception as e:
                ok, note = False, str(e)
            bad += not ok
            done += 1
            print('ok  ' if ok else 'FAIL', name, key.split('/tiled/', 1)[-1], note, flush=True)
    print(f'{done - bad}/{done} verified')
    return bad == 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['plan', 'upload', 'verify'])
    ap.add_argument('--data-root', type=Path, default=DEFAULT_ROOT)
    ap.add_argument('--release', default='shufflesnap-20261213a')
    ap.add_argument('--maps', nargs='+', default=DEFAULT_MAPS)
    ap.add_argument('--monet-max-z', type=int, default=None, help='Optional max zoom level for monet104m (default: all z=0..10)')
    ap.add_argument('--publish', action='store_true')
    ap.add_argument('--workers', type=int, default=48)
    args = ap.parse_args()

    groups = build_inventory(args.data_root, args.release, args.maps, args.monet_max_z)
    if args.cmd == 'plan':
        print_plan(groups)
    elif args.cmd == 'upload':
        print_plan(groups)
        print()
        do_upload(groups, args.release, args.publish, args.workers)
    else:
        sys.exit(0 if do_verify(groups) else 1)
