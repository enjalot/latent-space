#!/usr/bin/env python3
"""Plan, upload and check the R2 release the public site reads.

  uv run --with boto3 deploy/r2.py plan                      # inventory, sizes, monthly cost; writes nothing remote
  uv run --with boto3 deploy/r2.py upload                    # dry run: what would be sent / is already there
  uv run --with boto3 deploy/r2.py upload --publish          # send it (resumable: rerun the same command)
  uv run --with boto3 deploy/r2.py check                     # public range + CORS probes on a sample of objects

Worlds default to the ones on the prototype's list. Keys mirror what the LAN server serves under /hunt-lab/data/, below
hunt/<release>/, so the site only needs a different base (proto/cluster/config.js). MONET thumbnail shards go under
their own prefix because every release shares them. Nothing is overwritten or deleted: an object that exists with a
different size stops the run. Credentials: ~/.config/latent-craft/r2.json (mode 600), the bucket-only publisher key.
"""
import argparse, json, mimetypes, os, random, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path('/data2/hunt-lab')                      # served at /hunt-lab/data/
AUX = 'cluster/proto-aux'
SIDECARS = ['faces', 'map', 'names', 'shapes', 'info', 'tiles', 'experiment', 'story', 'members']
WORLDS = {                                          # world -> thumbnail source
    'world-v3-voronoi': 'bl',
    'world-monet-104m-voronoi-flat': 'monet-all',   # all 10,880 shards
    'surgery-r6-e3dbal-flat': 'monet-pool',         # shards 0..2014 (the 19.3M pool) + the world's own thumbs-*.blob
}
MONET_SHARDS = Path('/data2/monet/pool-20m-thumbs256/shards')
MONET_PREFIX = 'monet/thumbs/full-256-20260905a/'
POOL_SHARDS = 2015
PUBLIC = 'https://assets.latent.download/'
CACHE = 'public, max-age=31536000, immutable'
TYPES = {'.json': 'application/json', '.webp': 'image/webp', '.png': 'image/png', '.ktx2': 'image/ktx2', '.txt': 'text/plain; charset=utf-8',
         '.gz': 'application/gzip', '.glb': 'model/gltf-binary'}          # .gz is decompressed by the page: never Content-Encoding
SKIP = {'README.md'}
CDN_LIMIT = 512 * 2**20                              # Cloudflare will not cache larger objects; a cold range request can return the whole file
GB = 1e9


def walk(local, key):
    """(key, path, bytes) for every file under local (symlinks followed)"""
    if local.is_file():
        yield key, local, local.stat().st_size; return
    for d, _, files in os.walk(local, followlinks=True):
        for f in sorted(files):
            if f in SKIP or f.endswith(('.done', '.meta.json', '.pyc')): continue
            p = Path(d) / f; yield f"{key}/{p.relative_to(local).as_posix()}", p, p.stat().st_size


def inventory(worlds, release):
    base = f'hunt/{release}/'; groups = {}
    def add(group, items): groups.setdefault(group, []).extend(items)
    for w in worlds:
        add(f'{w} · bundle', walk(ROOT / 'cluster' / w, f'{base}cluster/{w}'))
        add(f'{w} · thumbnail refs', walk(ROOT / AUX / w, f'{base}{AUX}/{w}'))
        for s in SIDECARS:
            if (ROOT / AUX / s / w).exists(): add(f'{w} · {s}', walk(ROOT / AUX / s / w, f'{base}{AUX}/{s}/{w}'))
    for f in ('points.i16.bin', 'points.i16.bin.gz', 'grid.bin', 'grid.bin.gz'):
        if (ROOT / AUX / 'map' / f).exists(): add('shared map layer', walk(ROOT / AUX / 'map' / f, f'{base}{AUX}/map/{f}'))
    kinds = {WORLDS[w] for w in worlds}
    if 'bl' in kinds: add('BL thumbnails 256 px', walk(ROOT / AUX / 'thumbs' / 'bl', f'{base}{AUX}/thumbs/bl'))
    n = 10880 if 'monet-all' in kinds else POOL_SHARDS if 'monet-pool' in kinds else 0
    add(f'MONET thumbnails 256 px ({n:,} shards)', ((f'{MONET_PREFIX}{i:04d}.blob', MONET_SHARDS / f'{i:04d}.blob', (MONET_SHARDS / f'{i:04d}.blob').stat().st_size) for i in range(n)))
    return groups


def plan(groups):
    total = files = 0; big = []
    print(f"{'what':58} {'files':>8} {'GB':>9} {'$/month':>8}")
    for g, items in groups.items():
        b = sum(i[2] for i in items); total += b; files += len(items); big += [i for i in items if i[2] > CDN_LIMIT]
        if items: print(f'{g:58} {len(items):8,} {b / GB:9.2f} {b / GB * 0.015:8.2f}')
    print(f"{'TOTAL':58} {files:8,} {total / GB:9.2f} {total / GB * 0.015:8.2f}")
    print(f'\nstorage $0.015/GB-month (the 10 GB free allowance is already used by latent-craft); upload about {files:,} Class A operations'
          f' plus one per 64 MB part of larger files (1M/month free, then $4.50/M); reads $0.36/M after 10M/month free; egress free.')
    if big:
        print(f'\n{len(big)} objects are over 512 MB. Cloudflare does not cache these and a cold range request can come back as the whole file;'
              ' each needs an exact-path cache bypass (latent-craft ops/cloudflare_setup.py --large-range-domain) or re-sharding:')
        for k, _, b in big: print(f'  {b / GB:6.2f} GB  {k}')
    return total, files


def client():
    cfg_path = Path.home() / '.config/latent-craft/r2.json'
    if cfg_path.stat().st_mode & 0o077: sys.exit('R2 credential file must be mode 600')
    cfg = json.loads(cfg_path.read_text())
    import boto3
    from botocore.config import Config
    return boto3.client('s3', endpoint_url=f"https://{cfg['account_id']}.r2.cloudflarestorage.com", aws_access_key_id=cfg['access_key_id'],
        aws_secret_access_key=cfg['secret_access_key'], region_name='auto', config=Config(retries={'max_attempts': 5, 'mode': 'standard'},
        max_pool_connections=16, request_checksum_calculation='when_required', response_checksum_validation='when_required')), cfg['bucket']


def existing(s3, bucket, prefix):
    have = {}; pages = s3.get_paginator('list_objects_v2').paginate(Bucket=bucket, Prefix=prefix)
    for page in pages:
        for o in page.get('Contents', []): have[o['Key']] = o['Size']
    return have


def upload(groups, release, publish, workers):
    from boto3.s3.transfer import TransferConfig
    s3, bucket = client(); items = [i for g in groups.values() for i in g]
    have = {**existing(s3, bucket, f'hunt/{release}/'), **(existing(s3, bucket, MONET_PREFIX) if any(k.startswith(MONET_PREFIX) for k, _, _ in items) else {})}
    clash = [(k, b, have[k]) for k, _, b in items if k in have and have[k] != b]
    if clash: sys.exit(f'{len(clash)} objects exist with a different size (first: {clash[0]}); use a new release name, nothing was sent')
    todo = [i for i in items if i[0] not in have]; b = sum(i[2] for i in todo)
    print(f'{len(items) - len(todo):,} already there, {len(todo):,} to send ({b / GB:.2f} GB) to r2:{bucket}')
    if not publish: print('dry run; add --publish to send'); return
    tc = TransferConfig(multipart_threshold=256 * 2**20, multipart_chunksize=64 * 2**20, max_concurrency=4); done = [0, 0]
    def send(item):
        k, p, n = item; ext = ''.join(Path(k).suffixes[-1:])
        s3.upload_file(str(p), bucket, k, Config=tc, ExtraArgs={'ContentType': TYPES.get(ext, mimetypes.guess_type(k)[0] or 'application/octet-stream'), 'CacheControl': CACHE})
        done[0] += 1; done[1] += n
        if done[0] % 200 == 0: print(f'  {done[0]:,}/{len(todo):,} files, {done[1] / GB:.2f}/{b / GB:.2f} GB', flush=True)
    with ThreadPoolExecutor(workers) as ex: list(ex.map(send, sorted(todo, key=lambda i: i[2])))       # small files first: the site works before the thumbnails finish
    print(f'sent {done[0]:,} files, {done[1] / GB:.2f} GB')


def check(groups, n):
    """what a browser needs: 206 with the right Content-Range, CORS for any origin, no Content-Encoding"""
    items = [i for g in groups.values() for i in random.Random(0).sample(g, min(len(g), max(1, n // len(groups)))) if i[2] > 32]; bad = 0
    for k, _, size in items:
        req = urllib.request.Request(PUBLIC + k, headers={'Range': f'bytes={size - 16}-{size - 1}', 'Origin': 'https://example.org', 'User-Agent': 'hunt-lab-deploy-check/1'})
        try:
            with urllib.request.urlopen(req, timeout=30) as r: ok = r.status == 206 and r.headers.get('Content-Range') == f'bytes {size - 16}-{size - 1}/{size}' and r.headers.get('Access-Control-Allow-Origin') == '*' and not r.headers.get('Content-Encoding'); note = f"{r.status} {r.headers.get('Content-Range')} cache={r.headers.get('CF-Cache-Status')}"
        except Exception as e: ok, note = False, str(e)
        bad += not ok; print('ok  ' if ok else 'FAIL', k, note)
    print(f'{len(items) - bad}/{len(items)} passed'); sys.exit(1 if bad else 0)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['plan', 'upload', 'check']); ap.add_argument('--release', default='20261127a')
    ap.add_argument('--worlds', nargs='+', default=list(WORLDS), choices=list(WORLDS)); ap.add_argument('--publish', action='store_true')
    ap.add_argument('--workers', type=int, default=4); ap.add_argument('--samples', type=int, default=40)
    a = ap.parse_args(); G = inventory(a.worlds, a.release)
    if a.cmd == 'plan': plan(G)
    elif a.cmd == 'upload': plan(G); print(); upload(G, a.release, a.publish, a.workers)
    else: check(G, a.samples)
