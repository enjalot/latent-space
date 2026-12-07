#!/usr/bin/env python3
"""Plan, upload and check the hexagon map's R2 release (deploy/r2.py's conventions: resumable, never overwrites,
`Cache-Control: public, max-age=31536000, immutable`, `.gz`/`.gzm` stored as bytes with no Content-Encoding so range
requests into them return exactly the local bytes).

  uv run --with boto3 deploy/hexmap/r2.py plan   --data-root /data2/hunt-lab/hexmap --release hexmap-20261129a monet104-base monet104-plus8
  uv run --with boto3 deploy/hexmap/r2.py upload ... [--publish]
  uv run --with boto3 deploy/hexmap/r2.py verify ...          # GET + range requests from outside, bytes compared with local files

Keys: hunt/<release>/hexmap/<bundle>/... for each bundle, and hunt/<release>/hexmap/<store path>/... for every thumbnail
store a manifest names by a relative URL (the page resolves `../stores/<map>/<key>/...` against the bundle folder, so
the same relative layout works on R2). Stores named by absolute URLs (MONET's 128 px store) are already in the bucket
and are not sent. Credentials: deploy/r2.py's client (~/.config/latent-craft/r2.json, mode 600).
"""
import argparse, hashlib, json, os, random, sys, time, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import r2 as R  # noqa: E402  (deploy/r2.py: client, existing, upload, TYPES, CACHE)

R.TYPES.update({'.gzm': 'application/octet-stream', '.bin': 'application/octet-stream', '.idx': 'application/octet-stream',
                '.u64': 'application/octet-stream', '.blob': 'application/octet-stream'})
SKIP = {'README.md', 'names-ledger.jsonl'}      # names-ledger: the naming step's spending ledger, not read by the page


def files(root: Path, key: str):
    for d, _, fs in os.walk(root, followlinks=True):
        for f in sorted(fs):
            if f in SKIP:
                continue
            p = Path(d) / f; yield f"{key}/{p.relative_to(root).as_posix()}", p, p.stat().st_size


def inventory(data_root: Path, release: str, bundles):
    base = f'hunt/{release}/hexmap'; groups = {}; stores = set(); outside = {}
    for b in bundles:
        bd = data_root / b; groups[f'{b} · bundle'] = list(files(bd, f'{base}/{b}'))
        for s in json.loads((bd / 'manifest.json').read_text())['thumb_stores']['stores']:
            if not s['blob'].startswith(('/', 'http')):
                stores.add((bd / s['blob'].split('{')[0]).resolve())
        info = json.loads((bd / 'manifest.json').read_text()).get('baked', {}).get('info', {})
        for u in info.get('files', []):
            assert not u.startswith(('/', 'http')), f'{b}: absolute info URL {u}'
            p = (bd / u).resolve(); assert p.is_relative_to(data_root.resolve()), u
            if not p.is_relative_to(bd.resolve()):      # an info file in another bundle's folder (OpenAlex Live: earlier months'): that file only
                rel = p.relative_to(data_root.resolve()).as_posix(); outside.setdefault(rel.split('/')[0], []).append((f'{base}/{rel}', p, p.stat().st_size))
    sent = {k for g in groups.values() for k, _, _ in g}      # info files of a bundle that is itself in this release are sent with it
    for k, items in sorted(outside.items()):
        if (rest := sorted({i for i in items if i[0] not in sent})):
            groups[f'info in {k}'] = rest
    for d in sorted(stores):
        rel = d.relative_to(data_root.resolve()).as_posix(); groups[f'store {rel}'] = list(files(d, f'{base}/{rel}'))
    return groups


def verify(groups, data_root: Path, release: str, n_per_group=3):
    """Real GETs from outside: whole small files and ranges in large ones, bytes compared with the local files."""
    rng = random.Random(1); bad = 0; done = 0
    kinds = {}
    for g, items in groups.items():
        for k, p, size in items:
            parts = k.split('/'); kind = next((x for x in ('members', 'atlas', 'coast', 'far-dark', 'far-light', 'sets', 'far-meta3', 'far-meta', 'far-add', 'far', 'info') if x in parts), None) \
                or ('thumb' if parts[-1].startswith('thumb-') else Path(k).suffix)      # design files (coast, tuned far, set tiles, picker thumbnails) each a kind
            kinds.setdefault((g.split(' ·')[0] if ' · ' in g else g, kind), []).append((k, p, size))
    for (g, kind), items in sorted(kinds.items()):
        for k, p, size in rng.sample(items, min(n_per_group, len(items))):
            if size <= 2_000_000:
                a, b = 0, size - 1; hdr = {}
            else:
                a = rng.randrange(0, size - 65536); b = a + 65535; hdr = {'Range': f'bytes={a}-{b}'}
            # ranges are asked as a browser asks (any encoding accepted: they must come back unencoded); whole files are compared
            # byte for byte with identity (Cloudflare may brotli-compress whole JSON responses, which the browser undoes)
            hdr.update({'Origin': 'https://enjalot.github.io', 'User-Agent': 'hunt-lab-deploy-check/1', 'Accept-Encoding': 'gzip, br' if 'Range' in hdr else 'identity'})
            try:
                with urllib.request.urlopen(urllib.request.Request(R.PUBLIC + k, headers=hdr), timeout=60) as r:
                    body = r.read(); enc = r.headers.get('Content-Encoding'); st = r.status; cc = r.headers.get('Cache-Control'); cors = r.headers.get('Access-Control-Allow-Origin')
                with open(p, 'rb') as f:
                    f.seek(a); want = f.read(b - a + 1)
                ok = body == want and not enc and cors == '*' and 'immutable' in (cc or '') and (st == 206 if 'Range' in hdr else st == 200)
                note = f"{st} {len(body)} B enc={enc} cache={r.headers.get('CF-Cache-Status')}"
            except Exception as e:
                ok, note = False, str(e)
            bad += not ok; done += 1; print('ok  ' if ok else 'FAIL', g, kind, k.split('/', 3)[-1], note, flush=True)
    print(f'{done - bad}/{done} passed'); return bad == 0


def md5(p):
    h = hashlib.md5()
    with open(p, 'rb') as f:
        for c in iter(lambda: f.read(1 << 22), b''):
            h.update(c)
    return h.hexdigest()


def release(groups, release, source, publish, workers):
    """A new release from an older one: an object whose bytes are unchanged (same size and MD5 as the source release's
    ETag; every object here is below the multipart threshold, so ETag = MD5) is copied inside the bucket (CopyObject,
    metadata copied: content type and Cache-Control stay); the rest is uploaded. Never overwrites."""
    from concurrent.futures import ThreadPoolExecutor
    s3, bucket = R.client(); items = [i for g in groups.values() for i in g]
    have = R.existing(s3, bucket, f'hunt/{release}/')
    src = {}
    for page in s3.get_paginator('list_objects_v2').paginate(Bucket=bucket, Prefix=f'hunt/{source}/'):
        for o in page.get('Contents', []):
            src[o['Key'][len(f'hunt/{source}/'):]] = (o['Size'], o['ETag'].strip('"'))
    todo = [i for i in items if i[0] not in have]; copy, up = [], []
    with ThreadPoolExecutor(16) as ex:
        sums = list(ex.map(lambda i: md5(i[1]) if src.get(i[0][len(f'hunt/{release}/'):], (None,))[0] == i[2] else None, todo))
    for i, m in zip(todo, sums):
        (copy if m and src[i[0][len(f'hunt/{release}/'):]][1] == m else up).append(i)
    print(f'{len(items) - len(todo):,} already there; {len(copy):,} to copy from hunt/{source}/ ({sum(i[2] for i in copy) / R.GB:.2f} GB), '
          f'{len(up):,} to upload ({sum(i[2] for i in up) / R.GB:.2f} GB)')
    if not publish:
        print('dry run; add --publish'); return
    done = [0]
    def cp(i):
        k = i[0]; s3.copy_object(Bucket=bucket, Key=k, CopySource={'Bucket': bucket, 'Key': f'hunt/{source}/' + k[len(f'hunt/{release}/'):]}, MetadataDirective='COPY')
        done[0] += 1
        if done[0] % 2000 == 0:
            print(f'  copied {done[0]:,}/{len(copy):,}', flush=True)
    t = time.monotonic()
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(cp, copy))
    print(f'copied {len(copy):,} objects in {time.monotonic() - t:.0f} s', flush=True)
    R.upload({'changed': up}, release, True, workers)
    for k, _, _ in random.Random(2).sample(copy, min(5, len(copy))):          # copies keep their headers
        h = s3.head_object(Bucket=bucket, Key=k); print('copied object', k.split('/', 3)[-1], h['ContentType'], h.get('CacheControl'))


def delete_release(release, expect, publish):
    """Delete every object under hunt/<release>/ (only there): lists it, requires the count to equal `expect`, deletes in
    batches of 1,000, lists again."""
    s3, bucket = R.client(); prefix = f'hunt/{release}/'; assert release and '/' not in release
    keys = list(R.existing(s3, bucket, prefix)); size = sum(R.existing(s3, bucket, prefix).values())
    print(f'{len(keys):,} objects, {size / R.GB:.2f} GB under {prefix}')
    if len(keys) != expect:
        sys.exit(f'expected {expect:,} objects; nothing deleted')
    if not publish:
        print('dry run; add --publish to delete'); return
    for i in range(0, len(keys), 1000):
        r = s3.delete_objects(Bucket=bucket, Delete={'Objects': [{'Key': k} for k in keys[i:i + 1000]], 'Quiet': True})
        if r.get('Errors'):
            sys.exit(f"errors: {r['Errors'][:3]}")
    print(f'deleted; {len(R.existing(s3, bucket, prefix)):,} objects left under {prefix}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['plan', 'upload', 'verify', 'release', 'delete']); ap.add_argument('bundles', nargs='+')
    ap.add_argument('--data-root', required=True); ap.add_argument('--release', required=True); ap.add_argument('--publish', action='store_true')
    ap.add_argument('--workers', type=int, default=16); ap.add_argument('--from-release', help='release to copy unchanged objects from (release command)')
    ap.add_argument('--expect', type=int, help='object count the delete command must find')
    a = ap.parse_args()
    if a.cmd == 'delete':
        delete_release(a.release, a.expect, a.publish); sys.exit(0)
    G = inventory(Path(a.data_root), a.release, a.bundles)
    if a.cmd == 'plan':
        R.plan(G)
    elif a.cmd == 'upload':
        R.plan(G); print(); t = time.monotonic(); R.upload(G, a.release, a.publish, a.workers); print(f'{time.monotonic() - t:.0f} s')
    elif a.cmd == 'release':
        R.plan(G); print(); release(G, a.release, a.from_release, a.publish, a.workers)
    else:
        sys.exit(0 if verify(G, Path(a.data_root), a.release) else 1)
