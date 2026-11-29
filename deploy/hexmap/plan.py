"""What the hexagon map would send to R2, and what it would cost. Reads local files only; touches nothing remote.

    python3 deploy/hexmap/plan.py --data-root <folder holding the bundles> [--served-prefix /path/] <bundle> ...
    python3 deploy/hexmap/plan.py ... --json out.json

Groups every object a bundle needs into what the page fetches (bundle files, baked files, atlas sheets, members,
per-picture info) plus the thumbnail stores its manifest names. Relative store URLs are read from the data root;
absolute ones under --served-prefix map to the data root's parent; stores named with --on-r2 prefixes are reported as
already uploaded and not counted.

Rate: USD 0.015 per GB-month (the rate deploy/r2.py uses; the 10 GB free allowance is already used by latent-craft),
GB = 1e9 bytes as in deploy/r2.py. Objects over 256 MiB are listed (the map's limit; Cloudflare does not cache objects over 512 MB), so a cold range
request may be served from R2 without the CDN (and the free-egress path still applies, but latency and the R2
Class B operation count do not get the cache's help).
"""
from __future__ import annotations

import argparse, json, os
from pathlib import Path

GB = 1e9
RATE = 0.015
CDN_LIMIT = 256 * 2 ** 20          # the map's own rule (Cloudflare does not cache objects over 512 MB)
ON_R2: tuple = ()
DATA: Path = Path('.')
PREFIX = ''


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


def local_of(url: str, bdir: Path) -> Path | None:
    if not url.startswith(('/', 'http')):
        return (bdir / url).resolve()
    if PREFIX and url.startswith(PREFIX):
        return DATA.parent / url[len(PREFIX):]
    return None


def stores(bdir: Path):
    man = json.loads((bdir / 'manifest.json').read_text()); out = []
    for s in man.get('thumb_stores', {}).get('stores', []):
        if any(s['blob'].startswith(r) for r in ON_R2):
            out.append(dict(key=s['key'], kind='sharded', url=s['blob'], on_r2=True)); continue
        tmpl = local_of(s['blob'], bdir)
        if tmpl is None:
            out.append(dict(key=s['key'], kind='sharded', url=s['blob'], on_r2=False, unknown=True)); continue
        head = str(tmpl).split('{')[0]; folder = Path(head) if head.endswith('/') else Path(head).parent
        files = [(str(p), p, p.stat().st_size) for p in sorted(folder.iterdir()) if p.is_file() and (p.suffix in ('.blob', '.u64'))]
        out.append(dict(key=s['key'], kind='store', folder=str(folder), files=files, inside=str(folder).startswith(str(bdir))))
    return out


def plan(bundles):
    rep = dict(rate_usd_per_gb_month=RATE, bundles={}, stores={}, big=[])
    seen = set()
    for b in bundles:
        bdir = Path(b) if Path(b).is_dir() else DATA / b; g = {}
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
                seen.add(url); e = rep['stores'].setdefault(s['key'], dict(kind='store', objects=0, bytes=0, folder=s['folder']))
                e['objects'] += 1; e['bytes'] += sz or 0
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
            print(f'  {k:46} {"already on R2" if s["on_r2"] else "not found locally"} ({s["url"]})')
        else:
            print(f'  {k:46} {s["objects"]:8,} objects {s["bytes"] / GB:9.3f} GB')
    t = rep['total']; print(f'\nTOTAL to upload: {t["objects"]:,} objects, {t["gb"]} GB, about USD {t["usd_per_month"]} per month at USD {RATE}/GB-month')
    if rep['big']:
        print(f'\n{len(rep["big"])} objects over 256 MiB (the limit for anything a browser fetches):')
        for u, sz in rep['big']:
            print(f'  {sz / GB:7.2f} GB  {u}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('bundles', nargs='+'); ap.add_argument('--json'); ap.add_argument('--data-root', required=True)
    ap.add_argument('--served-prefix', default='', help='URL path the data root is served at (absolute manifest URLs under it are local files)')
    ap.add_argument('--on-r2', nargs='*', default=[], help='URL prefixes of stores already uploaded (not counted)')
    a = ap.parse_args(); DATA = Path(a.data_root); PREFIX = a.served_prefix; ON_R2 = tuple(a.on_r2)
    r = plan(a.bundles); show(r)
    if a.json:
        Path(a.json).write_text(json.dumps(r, indent=1))
