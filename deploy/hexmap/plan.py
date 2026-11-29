"""What the hexagon map would send to R2, and what it would cost. Reads local files only; touches nothing remote.

    python3 deploy/hexmap/plan.py [bundle ...]          (default: monet104-leaf-base monet104-leaf-surgery)
    python3 deploy/hexmap/plan.py --json out.json ...

Groups every object a bundle needs into what the page fetches (bundle files, baked files, atlas sheets, members,
per-picture info) plus the thumbnail stores its manifest names. Stores are resolved from `thumb_stores.stores[].local_*`
when present, else from the URL under /hunt-lab/data/ -> /data2/hunt-lab/. The MONET 128 px store is reported as
already on R2 (monet/thumbs/full-128-20260908a/shards/, latent-craft's) and not counted for upload.

Rate: USD 0.015 per GB-month (the rate deploy/r2.py uses; the 10 GB free allowance is already used by latent-craft),
GB = 1e9 bytes as in deploy/r2.py. Objects over 512 MB are listed: Cloudflare does not cache them, so a cold range
request may be served from R2 without the CDN (and the free-egress path still applies, but latency and the R2
Class B operation count do not get the cache's help).
"""
from __future__ import annotations

import argparse, json, os
from pathlib import Path

DATA = Path('/data2/hunt-lab')
HEX = DATA / 'hexmap'
GB = 1e9
RATE = 0.015
CDN_LIMIT = 512 * 2 ** 20
ON_R2 = ('/hunt-lab/data/monet-thumbs128/',)          # served from R2 already (monet/thumbs/full-128-20260908a/shards/)


def group_of(rel: str) -> str:
    p = rel.split('/')
    if p[0] == 'atlas':
        return 'atlas sheets (cells)' if len(p) == 3 else 'atlas sheets (lod previews)'
    if p[0] == 'baked':
        if len(p) > 1 and p[1] == 'info':
            return 'per-picture info'
        if len(p) > 1 and p[1].startswith('far'):
            return 'baked far pyramids'
        return 'baked geometry, labels, startup'
    if p[0].startswith('members'):
        return 'members (picture lists)'
    if p[0] == 'thumbs':
        return 'thumbnails inside the bundle'
    return 'bundle top files (manifest, cells, clusters, lod)'


def walk(root: Path):
    for dp, _, fs in os.walk(root):
        for f in fs:
            p = Path(dp) / f
            yield p, p.stat().st_size


def local_of(url: str) -> Path | None:
    if url.startswith('/hunt-lab/data/'):
        return DATA / url[len('/hunt-lab/data/'):]
    return None


def stores(bdir: Path):
    man = json.loads((bdir / 'manifest.json').read_text()); out = []
    for s in man.get('thumb_stores', {}).get('stores', []):
        if s['kind'] == 'sharded':
            out.append(dict(key=s['key'], kind='sharded', url=s['blob'], on_r2=any(s['blob'].startswith(r) for r in ON_R2)))
            continue
        files = []
        for k in ('blob', 'offsets'):
            lp = Path(s['local_' + k]) if s.get('local_' + k) else local_of(s[k])
            files.append((s[k], lp, lp.stat().st_size if lp and lp.exists() else None))
        out.append(dict(key=s['key'], kind='single', files=files, inside=all(str(f[1]).startswith(str(bdir)) for f in files)))
    return out


def plan(bundles):
    rep = dict(rate_usd_per_gb_month=RATE, bundles={}, stores={}, big=[])
    seen = set()
    for b in bundles:
        bdir = Path(b) if Path(b).is_dir() else HEX / b; g = {}
        for p, sz in walk(bdir):
            rel = str(p.relative_to(bdir)); k = group_of(rel); e = g.setdefault(k, [0, 0]); e[0] += 1; e[1] += sz
            if sz > CDN_LIMIT:
                rep['big'].append([f'{bdir.name}/{rel}', sz])
        rep['bundles'][bdir.name] = {k: dict(objects=v[0], bytes=v[1]) for k, v in sorted(g.items())}
        for s in stores(bdir):
            if s['kind'] == 'sharded':
                rep['stores'][s['key']] = dict(kind='sharded', on_r2=s['on_r2'], url=s['url']); continue
            if s['inside']:
                continue
            for url, lp, sz in s['files']:
                if url in seen:
                    continue
                seen.add(url); e = rep['stores'].setdefault(s['key'], dict(kind='single', objects=0, bytes=0, files=[]))
                e['objects'] += 1; e['bytes'] += sz or 0; e['files'].append([url, sz])
                if sz and sz > CDN_LIMIT:
                    rep['big'].append([url, sz])
    tot_o = sum(v['objects'] for b in rep['bundles'].values() for v in b.values()) + sum(s.get('objects', 0) for s in rep['stores'].values())
    tot_b = sum(v['bytes'] for b in rep['bundles'].values() for v in b.values()) + sum(s.get('bytes', 0) for s in rep['stores'].values())
    rep['total'] = dict(objects=tot_o, bytes=tot_b, gb=round(tot_b / GB, 2), usd_per_month=round(tot_b / GB * RATE, 2))
    return rep


def show(rep):
    for b, g in rep['bundles'].items():
        print(f'\n{b}')
        for k, v in g.items():
            print(f'  {k:46} {v["objects"]:8,} objects {v["bytes"] / GB:9.3f} GB')
        print(f'  {"(bundle total)":46} {sum(v["objects"] for v in g.values()):8,} objects {sum(v["bytes"] for v in g.values()) / GB:9.3f} GB')
    print('\nthumbnail stores outside the bundles')
    for k, s in rep['stores'].items():
        if s['kind'] == 'sharded':
            print(f'  {k:46} sharded, {"already on R2" if s["on_r2"] else "NOT on R2"} ({s["url"]})')
        else:
            print(f'  {k:46} {s["objects"]:8,} objects {s["bytes"] / GB:9.3f} GB')
    t = rep['total']; print(f'\nTOTAL to upload: {t["objects"]:,} objects, {t["gb"]} GB, about USD {t["usd_per_month"]} per month at USD {RATE}/GB-month')
    if rep['big']:
        print(f'\n{len(rep["big"])} objects over 512 MB (not cached by Cloudflare):')
        for u, sz in rep['big']:
            print(f'  {sz / GB:7.2f} GB  {u}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('bundles', nargs='*', default=['monet104-leaf-base', 'monet104-leaf-surgery']); ap.add_argument('--json')
    a = ap.parse_args(); r = plan(a.bundles); show(r)
    if a.json:
        Path(a.json).write_text(json.dumps(r, indent=1))
