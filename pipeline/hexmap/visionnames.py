"""Names for a picture map's regions, sub-families and families from what the pictures show. It reads a built bundle
(cells, members, thumbnail stores, per-picture records), so it works on any picture map whatever made its names.

Full run (plan: latent-labs guides/plan-hexmap-vision-naming-20261203.md; runner pipeline/scale/run_visionnames.sh):

  census   every thumbnail of the store hashed (md5 prefix, bytes, the cell holding it); placeholder rules flag stock
           "no image" pictures: 20+ copies map-wide, or 3+ copies over 3+ cells, or 5+ copies under 100 px over 3+
           cells (a real picture at several URLs embeds the same and stays in one cell; a stock picture stands in for
           many different originals and spreads). Montages of the flagged pictures to look at before purging.
  purge    flagged entries blanked (each store shard holding one rewritten without those bytes; originals kept as hard
           links + offsets copies, restore script beside them), checked by a second census, then the atlas sheets and
           continent pages whose representative was blanked are re-rendered (copies of them kept first).
  regions  per region 32 pictures on two sheets from cells spread over it and drawn by picture count, a metadata hint
           (taxonomy shares or URL words) and the old name to Claude Haiku 5.5; length and the "and" rule checked in
           code with one retry; 16 held-out pictures from other cells score the draft against the old name; under half
           gets one redraft.
  upper    sub-families, then families (Claude Sonnet 5.5, with a sheet each), one pass over all families together,
           then duplicate passes (with each one's sheet) over families, sub-families and regions.
  final    every name scored on its held-out sheet in both orders (mean), a duplicate-pass rename under half goes back
           to its earlier name, repeats inside a family get a number, hand fixes (fixes.json), sentence case;
           acceptance numbers, names.json and the review page (index.html).
  apply    names.json into the bundle's records and the build's names, then `hexmap bake`; backups first, protected
           files (members, cells, atlas, records, stores' offsets) checksummed before and after.

    python -m hexmap.visionnames census --bundle <bundle> --out <dir>
    python -m hexmap.visionnames regions --bundle <bundle> --out <dir> --subject "..." --hint taxonomy --cap-usd 7

Pilot (no subcommand): one sheet of 16 a region and a sibling pass per family, for a few families:

    python -m hexmap.visionnames --bundle <bundle dir> --families 20,21 --out <dir> --subject "organisms (TreeOfLife)" \
        --hint taxonomy --cap-usd 3            # --hint urls for web pictures; --families all for the whole map
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import io
import json
import os
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

import numpy as np

from . import hexlib as H
from . import naming as NM
from .hexlib import log
from .writer import MEM, Members

_IO = threading.Lock()          # file handles are shared by the worker threads: one read at a time
REC = np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rest', 'V12')])
INFO = np.dtype([('file', '<u2'), ('res', '<u2'), ('len', '<u4'), ('off', '<u8')])

REGION_PROMPT = '''These {n} pictures are a sample spread across one region of a map of {subject}. The map puts pictures that look alike together, so a region is defined by what its pictures share (the subject, the setting, the kind of shot). That is often broader than any single {unit}.
{hint}
Its current automatic name, which is often too narrow or simply wrong: "{old}".

Name the region as a map would: 2 to 4 plain words, at most 28 characters, true of most of the sample and no broader than it needs to be. If one {unit} clearly makes up more than half, its common name is right. Otherwise name the group or the scene the pictures share (for example "Birds in flight", "Savanna mammals", "Pressed plant specimens", "Used cars for sale"). No "photos of", no web addresses, no brand unless nearly every picture is that brand.
Reply with JSON only: {{"name": "...", "covers": "one short line on what most pictures show", "confidence": "high" | "medium" | "low"}}'''

SIBLING_PROMPT = '''These are the {n} regions of one area of a map of {subject}, each with a draft name, what it covers and a hint from its metadata.
{rows}

Make the final names, read together like neighbouring districts on a map: every name distinct and none a reader would confuse; each as specific as its contents allow (when two regions hold the same kind of thing, say what differs: the setting, the kind of shot, the sub-group); 2 to 4 plain words, at most 28 characters. Keep a draft that already works.
Then name the whole area in 2 or 3 plain words (at most 26 characters) for a reader seeing the map from far away: what its regions have in common, broad and true of most of them.
Reply with JSON only: {{"area": "...", "regions": [{{"id": 0, "name": "..."}}, ...]}} with every id.'''

URL_STOP = set('''www http https com net org jpg jpeg png gif webp img image images photo photos pics pic picture pictures media static cdn
upload uploads content wp files file assets asset cache thumb thumbs thumbnail thumbnails large medium small full original resize resized
resizer crop cropped width height quality format auto fit max min size sizes src data public storage default main product products prod
item items detail details gallery galleries album albums article articles news blog post posts page pages view views index html php aspx
the and for with from that this una des les der die und del los las'''.split())


# ------------------------------------------------------------------ the bundle
class Bundle:
    def __init__(self, bdir: Path):
        self.dir = bdir; self.man = json.loads((bdir / 'manifest.json').read_text()); self.cells = np.fromfile(bdir / 'cells.bin', REC)
        self.clusters = json.loads((bdir / 'clusters.json').read_text()); self.families = json.loads((bdir / 'families.json').read_text())
        self.M = Members(bdir, self.man); self.xy = H.hex_center(self.cells['q'], self.cells['r'])
        self.stores = {s['id']: s for s in self.man['thumb_stores']['stores']}; self.fd: dict = {}
        self.info = self.man['baked'].get('info'); self.fields = None
        if self.info:
            self.itab = np.memmap(bdir / self.info['cells'], INFO, 'r')
            self.fields = next(iter(self.info['collections'].values())).get('fields', [])

    def _fd(self, p):
        fd = self.fd.get(p)
        if fd is None:
            if len(self.fd) > 300:
                for v in self.fd.values():
                    os.close(v)
                self.fd.clear()
            fd = self.fd[p] = os.open(p, os.O_RDONLY)
        return fd

    def _path(self, tmpl, shard):
        return str((self.dir / tmpl.format(shard=shard)).resolve()) if not tmpl.startswith('/') else tmpl.format(shard=shard)

    def thumb(self, ref):
        """Thumbnail bytes of a member ref, or b'' (a ref past the store's shards has no thumbnail: sparse stores)."""
        ref = int(ref)
        if ref & 0x80000000:
            return b''
        s = self.stores.get(ref >> 28); shard, row = (ref >> 14) & 0x3FFF, ref & 0x3FFF
        if s is None or (s.get('shards') is not None and shard >= s['shards']):
            return b''
        try:
            with _IO:
                o = np.frombuffer(os.pread(self._fd(self._path(s['offsets'], shard)), 16, row * 8), '<u8')
                return os.pread(self._fd(self._path(s['blob'], shard)), int(o[1] - o[0]), int(o[0])) if len(o) == 2 and o[1] > o[0] else b''
        except FileNotFoundError:
            return b''

    def records(self, cell):
        if not self.info:
            return []
        e = self.itab[cell]
        if not e['len']:
            return []
        url = self.info['files'][int(e['file'])]; p = str((self.dir / url).resolve()) if not url.startswith('/') else url
        with _IO:
            z = os.pread(self._fd(p), int(e['len']), int(e['off']))
        out = []
        for line in gzip.decompress(z).decode('utf-8', 'replace').split('\n'):
            try:
                out.append(json.loads(line))
            except ValueError:
                out.append({})
        return out


def dup_hashes(B: Bundle, every: int, dup_min: int, cache: Path):
    """Hashes of thumbnails seen `dup_min` times or more in a sample of the store's shards (every `every`-th)."""
    if cache.exists():
        return set(json.loads(cache.read_text())['hashes'])
    t0 = time.monotonic(); cnt: Counter = Counter(); n = 0
    for s in B.stores.values():
        for shard in range(0, int(s.get('shards') or 0), every):
            try:
                off = np.fromfile(B._path(s['offsets'], shard), '<u8'); blob = Path(B._path(s['blob'], shard)).read_bytes()
            except FileNotFoundError:
                continue
            for i in range(len(off) - 1):
                if off[i + 1] > off[i]:
                    cnt[hashlib.md5(blob[int(off[i]):int(off[i + 1])]).hexdigest()[:16]] += 1; n += 1
    bad = {h: c for h, c in cnt.items() if c >= dup_min}
    cache.write_text(json.dumps(dict(sampled=n, every=every, dup_min=dup_min, thumbs_in_repeats=int(sum(bad.values())), hashes=sorted(bad, key=bad.get, reverse=True),
                                     top=sorted(bad.items(), key=lambda x: -x[1])[:20])))
    log(f'placeholders: {n:,} thumbnails hashed, {len(bad):,} pictures repeat {dup_min}+ times ({sum(bad.values()):,} thumbnails, {100 * sum(bad.values()) / max(n, 1):.2f}%), {time.monotonic() - t0:.0f}s')
    return set(bad)


# ------------------------------------------------------------------ placeholder census and purge (full run)
ROWS = 1 << 14                  # rows a store shard can address


def hx(h):
    return format(int(h), '016x')


def _hash_shard(job):
    """(shard, blob path, offsets path) -> (shard, md5 first 8 bytes as u64 per row, length per row)."""
    shard, bp, op = job
    try:
        off = np.fromfile(op, '<u8'); blob = Path(bp).read_bytes()
    except FileNotFoundError:
        return shard, np.zeros(0, np.uint64), np.zeros(0, np.int64)
    ln = np.diff(off.astype(np.int64)); h = np.zeros(len(ln), np.uint64)
    for i in np.flatnonzero(ln > 0):
        h[i] = int.from_bytes(hashlib.md5(blob[int(off[i]):int(off[i + 1])]).digest()[:8], 'big')
    return shard, h, ln


def census(B: Bundle, out: Path, workers=10):
    """Every thumbnail of the bundle's (one) store: shard, row, md5 prefix, bytes, and the cell whose members hold it.
    Written to out/census.npz; nothing in the store changes."""
    from multiprocessing import get_context
    p = out / 'census.npz'
    if p.exists():
        return dict(np.load(p))
    assert len(B.stores) == 1, 'one store per bundle expected'; s = next(iter(B.stores.values())); sid = s['id']; t0 = time.monotonic()
    jobs = [(k, B._path(s['blob'], k), B._path(s['offsets'], k)) for k in range(int(s['shards']))]
    parts = {}
    with get_context('fork').Pool(workers) as pool:
        for i, (k, h, ln) in enumerate(pool.imap_unordered(_hash_shard, jobs, chunksize=2)):
            parts[k] = (h, ln)
            if i % 100 == 99:
                log(f'census: {i + 1}/{len(jobs)} shards, {time.monotonic() - t0:.0f}s')
    shard = np.concatenate([np.full(len(parts[k][0]), k, np.int32) for k in sorted(parts)]); row = np.concatenate([np.arange(len(parts[k][0]), dtype=np.int32) for k in sorted(parts)])
    h = np.concatenate([parts[k][0] for k in sorted(parts)]); ln = np.concatenate([parts[k][1] for k in sorted(parts)])
    # the cell of each entry, from the members (a member with a stored thumbnail has ref store << 28 | shard << 14 | row)
    cell_of = np.full(int(s['shards']) * ROWS, -1, np.int32); nc = len(B.M.idx) - 1; step = 1 << 18
    for a in range(0, nc, step):
        b = min(nc, a + step); mem = np.frombuffer(B.M.bytes(int(B.M.idx[a]), int(B.M.idx[b])), MEM)
        cnt = np.diff(B.M.idx[a:b + 1]) // MEM.itemsize; cells = np.repeat(np.arange(a, b, dtype=np.int32), cnt)
        ref = mem['ref'].astype(np.int64); ok = ((ref & 0x80000000) == 0) & ((ref >> 28) == sid) & (((ref >> 14) & 0x3FFF) < int(s['shards']))
        cell_of[((ref[ok] >> 14) & 0x3FFF) * ROWS + (ref[ok] & 0x3FFF)] = cells[ok]
    cell = cell_of[shard.astype(np.int64) * ROWS + row]
    np.savez(p, shard=shard, row=row, hash=h, len=ln, cell=cell)
    log(f'census: {int((ln > 0).sum()):,} thumbnails in {len(jobs)} shards, {int((cell < 0).sum()):,} entries held by no member, {time.monotonic() - t0:.0f}s')
    return dict(shard=shard, row=row, hash=h, len=ln, cell=cell)


def _thumb_at(B: Bundle, shard, row):
    s = next(iter(B.stores.values())); return B.thumb((s['id'] << 28) | (int(shard) << 14) | int(row))


def flag(B: Bundle, C: dict, out: Path, map_min=20, small_min=5, small_px=100, small_cells=3, spread_min=3, spread_cells=3, cell_min=0):
    """Placeholder rules: a picture repeated `map_min`+ times map-wide; or `small_min`+ times, under `small_px` on its long
    side and in `small_cells`+ cells; or `spread_min`+ times over `spread_cells`+ cells; or (off by default) `cell_min`+
    times inside one cell. The plan's rules were map-wide 20, small 5 and in-one-cell 5; looking at the flagged pictures
    showed the small and in-one-cell rules catch real photographs: one picture at several URLs embeds the same and so
    lands in one cell, while a stock "no image" picture stands in for many different originals and spreads over cells.
    Returns the flagged hash table."""
    from PIL import Image
    live = C['len'] > 0; h = C['hash'][live]; cell = C['cell'][live]
    u, inv, cnt = np.unique(h, return_inverse=True, return_counts=True)
    pair = np.unique(np.stack([inv.astype(np.int64), cell.astype(np.int64)], 1), axis=0, return_counts=True)
    cell_max = np.zeros(len(u), np.int64); np.maximum.at(cell_max, pair[0][:, 0], pair[1]); n_cells = np.bincount(pair[0][:, 0], minlength=len(u))
    first = np.full(len(u), -1, np.int64); idx = np.flatnonzero(live); first[inv[::-1]] = idx[::-1]
    cand = np.flatnonzero(cnt >= min(x for x in (small_min, spread_min, cell_min or 10 ** 9, map_min))); table = {}
    for j in cand:
        b = _thumb_at(B, C['shard'][first[j]], C['row'][first[j]])
        try:
            w, hh = Image.open(io.BytesIO(b)).size
        except Exception:
            w = hh = 0
        rule = ('map' if cnt[j] >= map_min else 'small' if (cnt[j] >= small_min and max(w, hh) < small_px and n_cells[j] >= small_cells) else
                'spread' if (cnt[j] >= spread_min and n_cells[j] >= spread_cells) else 'cell' if (cell_min and cell_max[j] >= cell_min) else None)
        table[hx(u[j])] = dict(count=int(cnt[j]), cell_max=int(cell_max[j]), px=[int(w), int(hh)], bytes=int(C['len'][first[j]]), rule=rule,
                               cells=int(n_cells[j]), at=[int(C['shard'][first[j]]), int(C['row'][first[j]])])
    flagged = {k: v for k, v in table.items() if v['rule']}
    n_thumbs = int(live.sum()); n_flag = sum(v['count'] for v in flagged.values())
    summary = dict(thumbnails=n_thumbs, distinct=int(len(u)), repeated_5=int((cnt >= 5).sum()), thumbs_in_repeats_5=int(cnt[cnt >= 5].sum()),
                   flagged_pictures=len(flagged), flagged_thumbnails=n_flag, flagged_share=round(n_flag / max(n_thumbs, 1), 5),
                   by_rule={r: dict(pictures=sum(1 for v in flagged.values() if v['rule'] == r), thumbnails=sum(v['count'] for v in flagged.values() if v['rule'] == r)) for r in ('map', 'small', 'spread', 'cell')},
                   rules=dict(map_min=map_min, small_min=small_min, small_px=small_px, small_cells=small_cells, spread_min=spread_min, spread_cells=spread_cells, cell_min=cell_min))
    (out / 'flags.json').write_text(json.dumps(dict(summary=summary, flagged=dict(sorted(flagged.items(), key=lambda x: -x[1]['count'])),
                                                    near=dict(sorted(((k, v) for k, v in table.items() if not v['rule']), key=lambda x: -x[1]['count'])[:500])), indent=0))
    log(f"flags: {json.dumps(summary)}")
    return flagged, summary


def montage(B: Bundle, items, path: Path, cols=10, px=112):
    """A labelled sheet of pictures: items = [(label, shard, row)]."""
    from PIL import Image, ImageDraw
    rows = (len(items) + cols - 1) // cols; S = Image.new('RGB', (cols * px, rows * (px + 14)), (30, 30, 30)); d = ImageDraw.Draw(S)
    for i, (lab, sh, rw) in enumerate(items):
        x, y = (i % cols) * px, (i // cols) * (px + 14)
        try:
            im = Image.open(io.BytesIO(_thumb_at(B, sh, rw))).convert('RGB'); im.thumbnail((px - 4, px - 4)); S.paste(im, (x + 2, y + 2))
        except Exception:
            pass
        d.text((x + 2, y + px), str(lab)[:18], fill=(240, 200, 90))
    S.save(path, 'JPEG', quality=85)


def purge(B: Bundle, C: dict, bad_hashes: set, out: Path):
    """Blanks flagged entries: each store shard holding one is rewritten without those bytes (its entry becomes empty,
    every other entry keeps its bytes). The originals stay as hard links under out/backup/store/ (no copy; the
    offsets files are copied as well), with restore.sh beside them. Returns counts."""
    s = next(iter(B.stores.values())); bk = out / 'backup' / 'store'; bk.mkdir(parents=True, exist_ok=True)
    badv = np.array(sorted(int(x, 16) for x in bad_hashes), np.uint64)
    hit = np.isin(C['hash'], badv) & (C['len'] > 0); shards = np.unique(C['shard'][hit]); done = []; t0 = time.monotonic()
    log_p = out / 'purge.json'
    prev = json.loads(log_p.read_text()) if log_p.exists() else dict(shards={})
    for k in shards.tolist():
        if str(k) in prev['shards']:
            continue
        bp, op = Path(B._path(s['blob'], k)), Path(B._path(s['offsets'], k))
        off = np.fromfile(op, '<u8').astype(np.int64); blob = bp.read_bytes(); ln = np.diff(off)
        m = hit[C['shard'] == k]; assert len(m) == len(ln)
        keep_ln = np.where(m, 0, ln); new_off = np.r_[0, np.cumsum(keep_ln)].astype('<u8')
        new_blob = b''.join(blob[off[i]:off[i + 1]] for i in range(len(ln)) if ln[i] > 0 and not m[i])
        assert len(new_blob) == int(new_off[-1])
        bb, bo = bk / bp.name, bk / op.name
        if not bb.exists():
            os.link(bp, bb)
        if not bo.exists():
            bo.write_bytes(op.read_bytes())
        tb, to = bp.with_name(bp.name + '.new'), op.with_name(op.name + '.new')
        tb.write_bytes(new_blob); new_off.tofile(to)
        os.replace(to, op); os.replace(tb, bp)                     # offsets then blob: the two land within milliseconds
        prev['shards'][str(k)] = dict(blanked=int(m.sum()), bytes_before=len(blob), bytes_after=len(new_blob))
        if len(prev['shards']) % 50 == 0:
            log_p.write_text(json.dumps(prev)); log(f'purge: {len(prev["shards"])}/{len(shards)} shards, {time.monotonic() - t0:.0f}s')
    prev.update(store=str(Path(B._path(s['blob'], 0)).parent), entries_blanked=int(sum(v['blanked'] for v in prev['shards'].values())), shards_rewritten=len(prev['shards']))
    log_p.write_text(json.dumps(prev, indent=0))
    (bk.parent / 'restore-store.sh').write_text(
        '#!/usr/bin/env bash\n# Puts back the store shards the placeholder purge rewrote (originals are hard links / copies here).\nset -euo pipefail\n'
        f'S={prev["store"]}\nfor f in {bk}/*; do cp -f "$f" "$S/$(basename "$f").restore" && mv -f "$S/$(basename "$f").restore" "$S/$(basename "$f")"; done\n'
        'echo restored\n')
    log(f"purge: {prev['entries_blanked']:,} entries blanked in {prev['shards_rewritten']} shards, {time.monotonic() - t0:.0f}s")
    return prev


# ------------------------------------------------------------------ sampling a region
def spread(xy, k, seed=0):
    """k indices spread over the points: the one nearest the centre, then farthest-point picks."""
    n = len(xy)
    if n <= k:
        return list(range(n))
    c = xy.mean(0); first = int(np.argmin(((xy - c) ** 2).sum(1))); pick = [first]; d = ((xy - xy[first]) ** 2).sum(1)
    for _ in range(k - 1):
        j = int(np.argmax(d)); pick.append(j); d = np.minimum(d, ((xy - xy[j]) ** 2).sum(1))
    return pick


def sample_region(B: Bundle, c, bad: set, n_img=16, n_cells=40):
    """Up to n_img pictures from cells spread over the region (one a cell, no placeholder, no repeat) and the records of
    the sampled cells' members (the hint is made from them)."""
    cells = np.arange(c['cell_start'], c['cell_start'] + c['n_cells']); order = spread(B.xy[cells], min(n_cells, len(cells)))
    imgs = []; seen = set(); recs = []; skipped = Counter()
    for j in order:
        cell = int(cells[j])
        with _IO:
            mem = B.M.cell(cell)
        r = B.records(cell)
        recs.extend(r[:60])
        if len(imgs) >= n_img:
            continue
        for ref in mem['ref'][:24]:
            b = B.thumb(ref)
            if not b:
                continue
            h = hashlib.md5(b).hexdigest()[:16]
            if h in bad:
                skipped['placeholder'] += 1; continue
            if h in seen:
                skipped['repeat'] += 1; continue
            seen.add(h); imgs.append(b); break
    return imgs, recs, dict(skipped)


def sheet(imgs, cols=4, px=160):
    from PIL import Image
    ims = []
    for b in imgs:
        try:
            im = Image.open(io.BytesIO(b)).convert('RGB')
        except Exception:
            continue
        w, h = im.size; s = min(w, h)
        ims.append(im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s)).resize((px, px)))
    if not ims:
        return None, 0
    rows = (len(ims) + cols - 1) // cols; S = Image.new('RGB', (cols * px, rows * px), (255, 255, 255))
    for i, im in enumerate(ims):
        S.paste(im, ((i % cols) * px, (i // cols) * px))
    out = io.BytesIO(); S.save(out, 'JPEG', quality=80); return out.getvalue(), len(ims)


# ------------------------------------------------------------------ hints from the records
def top(counter, n, total=None, pct=True):
    total = total or sum(counter.values()) or 1
    return ', '.join(f'{k} {100 * v / total:.0f}%' if pct else str(k) for k, v in counter.most_common(n) if k)


def hint_taxonomy(recs, keys):
    """Shares by rank among the sampled records. keys: record fields for (class, order, family, common name)."""
    n = len(recs) or 1; out = []
    for label, k in zip(('Classes', 'Orders', 'Families'), keys[:3]):
        c = Counter(r.get(k) for r in recs if r.get(k)); out.append(f'{label}: {top(c, 4, n)}')
    c = Counter(r.get(keys[3]) for r in recs if r.get(keys[3])); lead = c.most_common(1)[0][1] / n if c else 0
    out.append(f'Most common organisms: {top(c, 6, n)} ({len(c)} different in the sample; the commonest is {100 * lead:.0f}% of it)')
    return 'What the labels of its pictures say (shares in a sample):\n' + '\n'.join(out), dict(lead=round(lead, 3), kinds=len(c))


def hint_urls(recs, key='u'):
    hosts: Counter = Counter(); words: Counter = Counter(); n = 0
    for r in recs:
        u = r.get(key)
        if not u:
            continue
        n += 1; p = urlparse(str(u)); hosts[p.netloc.lower().removeprefix('www.')] += 1
        for w in set(re.findall(r'[a-z]{3,}', p.path.lower())):
            if w not in URL_STOP and len(w) <= 14:
                words[w] += 1
    words = Counter({w: c for w, c in words.items() if c >= max(3, 0.01 * n)})
    lead = hosts.most_common(1)[0][1] / max(n, 1) if hosts else 0
    return ('Hints from the web addresses of its pictures (weak: file names are noisy): frequent words: ' + (top(words, 14, n, pct=False) or 'none') +
            f'. Sites: {top(hosts, 4, n)}.'), dict(lead_host=round(lead, 3), hosts=len(hosts))


# ------------------------------------------------------------------ the run
def run(a):
    bdir = Path(a.bundle); out = Path(a.out); (out / 'sheets').mkdir(parents=True, exist_ok=True); B = Bundle(bdir)
    api = dict(model=a.model, key_env='OPENROUTER_KEY', cap_usd=a.cap_usd, ledger=str(out / 'ledger.jsonl'), extra_body={'reasoning': {'enabled': False}})
    bad = dup_hashes(B, a.dup_every, a.dup_min, out / 'placeholders.json') if a.dup_every > 0 else set()
    fams = [f['id'] for f in B.families] if a.families == 'all' else [int(x) for x in a.families.split(',')]
    tax_keys = a.tax_keys.split(','); unit = 'species' if a.hint == 'taxonomy' else 'product or site'
    todo = [c for c in B.clusters if c['family'] in fams]; res = {}; t0 = time.monotonic()
    done_p = out / 'regions.json'
    if done_p.exists():
        res = {int(k): v for k, v in json.loads(done_p.read_text()).items()}

    def one(c):
        k = c['id']
        if k in res and res[k].get('draft'):
            return
        imgs, recs, skipped = sample_region(B, c, bad, a.images, a.cells); jpg, n = sheet(imgs)
        hint, hstat = (hint_taxonomy(recs, tax_keys) if a.hint == 'taxonomy' else hint_urls(recs)) if recs else ('', {})
        r = dict(id=k, family=c['family'], old=c['name'], n=c['n'], n_cells=c['n_cells'], images=n, skipped=skipped, hint=hint, hstat=hstat)
        if jpg is None:
            r.update(draft=None, covers='no pictures to show', confidence='none'); res[k] = r; return
        (out / 'sheets' / f'{k}.jpg').write_bytes(jpg)
        for _ in range(3):
            try:
                j = NM.parse(NM.api_call(api, 'region', k, REGION_PROMPT.format(n=n, subject=a.subject, unit=unit, hint=hint, old=c['name']), jpg, max_tokens=200))
            except RuntimeError as e:
                if 'spending cap' in str(e):
                    return
                log(f'region {k}: {str(e)[:140]}'); time.sleep(2); continue
            except OSError as e:
                log(f'region {k}: {str(e)[:140]}'); time.sleep(2); continue
            if isinstance(j, dict) and j.get('name'):
                r.update(draft=' '.join(str(j['name']).split()), covers=str(j.get('covers', ''))[:200], confidence=str(j.get('confidence', ''))); break
        res[k] = r

    with ThreadPoolExecutor(a.parallel) as ex:
        for i, _ in enumerate(ex.map(one, todo)):
            if i % 50 == 49:
                done_p.write_text(json.dumps(res, ensure_ascii=False)); log(f'{i + 1}/{len(todo)} regions, {NM.spent(Path(api["ledger"])):.3f} USD, {time.monotonic() - t0:.0f}s')
    done_p.write_text(json.dumps(res, ensure_ascii=False))

    # one text pass per family: distinct region names, and the family's own name from them
    fam_res = {}
    for f in fams:
        mem = sorted((r for r in res.values() if r['family'] == f and r.get('draft')), key=lambda r: -r['n'])
        if not mem:
            continue
        rows = '\n'.join(f"- id {r['id']}: draft \"{r['draft']}\" ({r['n']:,} pictures); covers: {r['covers']}; hint: {r['hint'].splitlines()[-1][:160] if r['hint'] else ''}" for r in mem)
        fin = None
        for _ in range(3):
            try:
                fin = NM.parse(NM.api_call(api, 'family', f, SIBLING_PROMPT.format(n=len(mem), subject=a.subject, rows=rows), max_tokens=60 * len(mem) + 300))
            except (RuntimeError, OSError) as e:
                log(f'family {f}: {str(e)[:140]}'); time.sleep(2); continue
            if isinstance(fin, dict) and isinstance(fin.get('regions'), list) and {int(x['id']) for x in fin['regions'] if 'id' in x} >= {r['id'] for r in mem}:
                break
            fin = None
        old = next(x['name'] for x in B.families if x['id'] == f)
        for r in mem:
            r['name'] = r['draft']
        if fin:
            for x in fin['regions']:
                if int(x['id']) in res and x.get('name'):
                    res[int(x['id'])]['name'] = ' '.join(str(x['name']).split())
        fam_res[f] = dict(id=f, old=old, name=(fin or {}).get('area') or old, regions=len(mem))
    spent = NM.spent(Path(api['ledger'])); calls = sum(1 for _ in open(api['ledger'])) if Path(api['ledger']).exists() else 0
    names = dict(bundle=bdir.name, model=a.model, made=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), usd=round(spent, 4), calls=calls,
                 families=list(fam_res.values()), clusters=[dict(id=r['id'], name=r.get('name') or r['old'], old=r['old'], covers=r.get('covers'), confidence=r.get('confidence'),
                                                              images=r['images'], skipped=r['skipped'], hstat=r['hstat']) for r in sorted(res.values(), key=lambda r: r['id']) if r['family'] in fams])
    (out / 'names.json').write_text(json.dumps(names, ensure_ascii=False, indent=1)); done_p.write_text(json.dumps(res, ensure_ascii=False))
    review(out, B, res, fam_res, names)
    log(f"{len(names['clusters'])} regions in {len(fam_res)} families: {spent:.3f} USD in {calls} calls ({spent / max(len(names['clusters']), 1):.4f} USD a region), {time.monotonic() - t0:.0f}s")


def review(out: Path, B: Bundle, res, fam_res, names):
    """index.html: per family, every region's sheet with its old and new name."""
    e = html.escape; parts = [f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>{e(B.man.get('title', B.dir.name))}: names from pictures</title>"
                              "<style>body{font:14px/1.4 system-ui,sans-serif;background:#14181c;color:#e6e1d6;margin:16px}h1{font-size:18px}h2{font-size:16px;margin:28px 0 8px;border-top:1px solid #333;padding-top:14px}"
                              ".g{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}.c{background:#1c2227;border-radius:8px;padding:10px}.c img{width:100%;border-radius:4px;display:block}"
                              ".o{color:#9aa3ad;text-decoration:line-through}.n{font-weight:700;font-size:16px;color:#f0c25a}.m{color:#9aa3ad;font-size:12px}.low{color:#f08a5a}</style>"
                              f"<h1>{e(B.man.get('title', B.dir.name))}: region names from pictures (pilot)</h1><p class=m>{names['calls']} calls, {names['usd']:.3f} USD, model {e(names['model'])}. "
                              "Struck through: the current name. Each sheet is what the model saw.</p>"]
    for f, fr in fam_res.items():
        parts.append(f"<h2><span class=o>{e(fr['old'])}</span> → <span class=n>{e(fr['name'])}</span> <span class=m>{fr['regions']} regions</span></h2><div class=g>")
        for r in sorted((r for r in res.values() if r['family'] == f), key=lambda r: -r['n']):
            img = f"<img loading=lazy src='sheets/{r['id']}.jpg'>" if r.get('images') else '<div class=m>no pictures</div>'
            sk = ', '.join(f'{v} {k}' for k, v in (r.get('skipped') or {}).items())
            parts.append(f"<div class=c>{img}<div class=o>{e(r['old'])}</div><div class=n>{e(r.get('name') or '—')}</div><div class=m>{e(r.get('covers') or '')}</div>"
                         f"<div class='m {'low' if r.get('confidence') == 'low' else ''}'>{r['n']:,} pictures · {r['images']} shown · confidence {e(str(r.get('confidence')))}{' · skipped ' + e(sk) if sk else ''}</div></div>")
        parts.append('</div>')
    (out / 'index.html').write_text('\n'.join(parts))


def cmd_census(a):
    """Hash census + flags + montages of the top flagged pictures (look before purging)."""
    B = Bundle(Path(a.bundle)); out = Path(a.out) / 'placeholders'; out.mkdir(parents=True, exist_ok=True)
    C = census(B, out, a.workers)
    flagged, summ = flag(B, C, out, a.map_min, a.small_min, a.small_px, a.small_cells, a.spread_min, a.spread_cells, a.cell_min)
    top = sorted(flagged.items(), key=lambda x: -x[1]['count'])[:a.montage]
    for i in range(0, len(top), 100):
        montage(B, [(f"{v['count']} {v['rule'][:2]} n{v['cells']}", *v['at']) for _, v in top[i:i + 100]], out / f'flagged-{i // 100}.jpg')
    low = [v for v in flagged.values() if v['rule'] != 'map']; rs = np.random.default_rng(0)
    pick = [low[i] for i in rs.choice(len(low), min(100, len(low)), replace=False)] if low else []
    montage(B, [(f"{v['count']} {v['rule'][:2]} n{v['cells']}", *v['at']) for v in sorted(pick, key=lambda v: -v['count'])], out / 'flagged-below20-sample.jpg')
    near = json.loads((out / 'flags.json').read_text())['near']
    montage(B, [(f"{v['count']} c{v['cell_max']} n{v['cells']}", *v['at']) for v in list(near.values())[:100]], out / 'near-0.jpg')
    # cells whose every thumbnail is flagged, and representatives (cells.bin rep_ref) that are flagged
    badv = np.array(sorted(int(x, 16) for x in flagged), np.uint64); live = C['len'] > 0; f = np.isin(C['hash'], badv) & live
    nc = len(B.cells); tot = np.bincount(C['cell'][live & (C['cell'] >= 0)], minlength=nc); fl = np.bincount(C['cell'][f & (C['cell'] >= 0)], minlength=nc)
    left = tot - fl; cells_live = int((tot > 0).sum())
    rep = np.fromfile(B.dir / 'cells.bin', np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep_ref', '<u4'), ('rest', 'V8')]))['rep_ref'].astype(np.int64)
    s = next(iter(B.stores.values())); key = np.where(((rep & 0x80000000) == 0) & (((rep >> 14) & 0x3FFF) < int(s['shards'])), ((rep >> 14) & 0x3FFF) * ROWS + (rep & 0x3FFF), -1)
    ent = np.full(int(s['shards']) * ROWS, False); ent[C['shard'][f].astype(np.int64) * ROWS + C['row'][f]] = True
    rep_bad = int(ent[key[key >= 0]].sum())
    cells = dict(cells=nc, cells_with_thumbs=cells_live, cells_all_flagged=int(((tot > 0) & (left == 0)).sum()), cells_under_4_after=int(((tot > 0) & (left < 4)).sum()),
                 cells_under_4_before=int(((tot > 0) & (tot < 4)).sum()), cells_without_thumbs_before=int(nc - cells_live), rep_ref_flagged=rep_bad)
    j = json.loads((out / 'flags.json').read_text()); j['cells'] = cells; (out / 'flags.json').write_text(json.dumps(j, indent=0))
    log('cells: ' + json.dumps(cells))


def fix_atlas(B: Bundle, bad_entries: np.ndarray, out: Path, workers=8):
    """Re-renders the atlas sheets (cell sheets and continent pages) whose representative is a blanked entry, from the
    purged store; the slot of a blanked representative is left empty (the page shows the cell's colour). Copies of the
    files rewritten go to out/backup/atlas/ first. Cell colours, cells.bin and lod*.bin do not change."""
    import shutil
    from multiprocessing import get_context
    from . import writer as WR
    bdir = B.dir; man = B.man; S = int(next(iter(B.stores.values()))['shards']); sizes = tuple(man['atlas']['sizes'])
    def bad(refs):
        refs = np.asarray(refs, np.int64); ok = ((refs & 0x80000000) == 0) & (((refs >> 14) & 0x3FFF) < S); o = np.zeros(len(refs), bool)
        o[ok] = bad_entries[((refs[ok] >> 14) & 0x3FFF) * ROWS + (refs[ok] & 0x3FFF)]; return o
    loc = lambda t: t if t.startswith('/') else str((bdir / t).parent.resolve() / Path(t).name)          # keeps the {shard:04d} template
    stores = [dict(st, local_blob=loc(st['blob']), local_offsets=loc(st['offsets'])) for st in man['thumb_stores']['stores']]
    rec = np.fromfile(bdir / 'cells.bin', WR.REC); cq = rec['q'].astype(np.int64); cr = rec['r'].astype(np.int64)
    bq = np.floor_divide(cq, WR.BLOCK); br = np.floor_divide(cr, WR.BLOCK); bk = (bq + 32768) * 65536 + (br + 32768)
    o = np.argsort(bk, kind='stable'); st_ = np.flatnonzero(np.r_[True, bk[o][1:] != bk[o][:-1]]); en = np.r_[st_[1:], len(rec)]; w = bad(rec['rep_ref'])
    jobs = [((int(bq[o[a]]), int(br[o[a]])), [(int(i), int(cq[i]), int(cr[i]), int(rec['rep_ref'][i])) for i in o[a:b]], bdir, stores, sizes) for a, b in zip(st_, en) if w[o[a:b]].any()]
    pjobs = []
    for L in WR.LOD_LEVELS:
        f = bdir / f'lod{L}.bin'
        if not f.exists():
            continue
        g = np.fromfile(f, WR.REC); wg = bad(g['rep_ref'])
        for p in np.unique(np.flatnonzero(wg) // 256).tolist():
            pjobs.append((p, [(i - p * 256, int(g['rep_ref'][i])) for i in range(p * 256, min(len(g), (p + 1) * 256))], bdir, stores, f'L{L}', sizes))
    bk_dir = out / 'backup' / 'atlas'; files = [f'{px}/{j[0][0]}_{j[0][1]}.webp' for j in jobs for px in sizes] + [f'{px}/{j[4]}/p{j[0]}.webp' for j in pjobs for px in sizes]
    for rel in files:
        src, dst = bdir / 'atlas' / rel, bk_dir / rel
        if src.exists() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(src, dst)
    (out / 'backup' / 'atlas-files.json').write_text(json.dumps(files))
    log(f'atlas: {len(jobs)} cell sheets and {len(pjobs)} continent pages to re-render at {sizes}; {len(files)} files backed up')
    t = time.monotonic()
    with get_context('fork').Pool(workers) as pool:
        for k, _ in enumerate(pool.imap_unordered(WR._block_job, jobs, chunksize=4)):
            if k % 500 == 0:
                log(f'atlas {k}/{len(jobs)} sheets, {time.monotonic() - t:.0f}s')
        for k, _ in enumerate(pool.imap_unordered(WR._page_job, pjobs, chunksize=4)):
            if k % 500 == 0:
                log(f'atlas pages {k}/{len(pjobs)}, {time.monotonic() - t:.0f}s')
    log(f'atlas re-rendered: {len(jobs)} sheets, {len(pjobs)} pages, {time.monotonic() - t:.0f}s')
    return dict(sheets=len(jobs), pages=len(pjobs), files=len(files))


def cmd_purge(a):
    B = Bundle(Path(a.bundle)); out = Path(a.out) / 'placeholders'; C = dict(np.load(out / 'census.npz'))
    flagged = json.loads((out / 'flags.json').read_text())['flagged']
    keep = set(a.keep.split(',')) if a.keep else set()
    bad = set(flagged) - keep; res = purge(B, C, bad, out)
    # verify: a fresh census of the purged store; every entry not flagged keeps its bytes (hash, length), flagged ones are empty
    (out / 'after').mkdir(exist_ok=True); B2 = Bundle(Path(a.bundle)); A = census(B2, out / 'after', a.workers)
    badv = np.array(sorted(int(x, 16) for x in bad), np.uint64); f = np.isin(C['hash'], badv) & (C['len'] > 0)
    same = (A['hash'] == C['hash']) & (A['len'] == C['len']); ok_keep = bool(same[~f].all()); ok_blank = bool((A['len'][f] == 0).all())
    v = dict(entries=int(len(f)), blanked=int(f.sum()), unflagged_unchanged=ok_keep, flagged_empty=ok_blank, mismatches=int((~same[~f]).sum()))
    log('purge verify: ' + json.dumps(v)); res['verify'] = v
    if not (ok_keep and ok_blank):
        raise SystemExit('purge verify FAILED: restore with backup/restore-store.sh')
    ent = np.zeros(int(next(iter(B.stores.values()))['shards']) * ROWS, bool); ent[C['shard'][f].astype(np.int64) * ROWS + C['row'][f]] = True
    res['atlas'] = fix_atlas(B2, ent, out, a.workers) if not a.no_atlas else None
    (out / 'purge.json').write_text(json.dumps(res, indent=0))


# ------------------------------------------------------------------ full run: names (plan "Full run" 2 and 3)
HAIKU, SONNET = 'anthropic/claude-haiku-5.5', 'anthropic/claude-sonnet-5.5'
LIM = dict(region=28, subfamily=28, family=26)
STOP = threading.Event()        # set when the spending cap is reached: every worker stops cleanly


class Cap(Exception):
    pass


def apis(out: Path, cap):
    base = dict(key_env='OPENROUTER_KEY', cap_usd=cap, ledger=str(out / 'ledger.jsonl'))
    return dict(region=dict(base, model=HAIKU, extra_body={'reasoning': {'enabled': False}}),
                strong=dict(base, model=SONNET, extra_body={'reasoning': {'effort': 'low'}}),        # Sonnet 5.5 on OpenRouter cannot turn reasoning off
                atlas=dict(base, model=SONNET, extra_body={'reasoning': {'max_tokens': 3000}}))


def parse_last(txt):
    """The last complete JSON object or list in a reply (a model that corrects itself writes a second one)."""
    dec = json.JSONDecoder(); out = None; i = 0
    while True:
        m = re.search(r'[\[{]', txt[i:])
        if not m:
            return out
        try:
            obj, end = dec.raw_decode(txt, i + m.start()); out = obj; i = end
        except ValueError:
            i += m.start() + 1


def ask(api, kind, gid, text, imgs=None, max_tokens=400, want=None, parser=None):
    """One reply through naming.api_call (ledger, spending cap), parsed as JSON; three tries on transport or parse
    errors. Raises Cap once the cap is reached (and stops every other worker)."""
    for t in range(5):
        if STOP.is_set():
            raise Cap()
        try:
            j = (parser or NM.parse)(NM.api_call(api, kind, gid, text, imgs, max_tokens=max_tokens))
        except RuntimeError as e:
            if 'spending cap' in str(e):
                STOP.set(); raise Cap() from None
            log(f'{kind} {gid}: {str(e)[:160]}'); time.sleep(2 + 4 * t); continue
        except (OSError, KeyError, IndexError, TypeError, ValueError) as e:
            log(f'{kind} {gid}: {type(e).__name__} {str(e)[:120]}'); time.sleep(3 * 2 ** t); continue
        if j is not None and (want is None or want(j)):
            return j
    return None


def tidy(s):
    s = ' '.join(str(s or '').replace('"', '').split()).strip(' .;:')
    w = s.split(' ')[0] if s else ''
    return s if any(c.isupper() for c in w[1:]) and w[:1].islower() else s[:1].upper() + s[1:]      # iPhone, eBay stay as written


def common_words(texts):
    """Words the given texts (the model's own descriptions) write in lower case inside a sentence at least as often as
    with a capital: ordinary words, as against place names, peoples and brands."""
    up_: Counter = Counter(); low_: Counter = Counter()
    for t in texts:
        for sent in re.split(r'[.!?;:\n]+', str(t or '')):
            for w in re.findall(r"[A-Za-z][\w'’]*", sent)[1:]:
                (up_ if w[:1].isupper() else low_)[w.lower()] += 1
    return {w for w, c in low_.items() if c >= up_[w]}


def sentence(name, common):
    """Sentence case: a non-first word loses its capital when it is an ordinary word (`common`), is not an acronym
    (two capitals or more) and does not start a run of capitalised words that stays (New England, Dr Martens)."""
    words = name.split(' '); stay = [True] * len(words)
    for i in range(len(words) - 1, 0, -1):
        core = re.sub(r"[^\w'’-]", '', words[i]); parts = core.split('-')
        capital = core[:1].isupper(); acro = sum(ch.isupper() for ch in core) >= 2 and not core.istitle() or core.isupper()
        nxt = i + 1 < len(words) and stay[i + 1] and re.sub(r"[^\w]", '', words[i + 1])[:1].isupper()
        stay[i] = not capital or acro or nxt or core.lower() not in common and parts[0].lower() not in common
        if not stay[i]:
            words[i] = words[i].replace(core, core[:1].lower() + core[1:], 1)
    first = words[0].split('-')                         # "Blue-Purple": the parts after a hyphen of the first word too
    words[0] = '-'.join([first[0]] + [x[:1].lower() + x[1:] if x.lower() in common and not x.isupper() else x for x in first[1:]])
    return ' '.join(words)


def cut(s, lim):
    """At most lim characters, at a word boundary, without a dangling joiner."""
    if len(s) <= lim:
        return s
    w = s.split(); out = []
    for x in w:
        if len(' '.join(out + [x])) > lim:
            break
        out.append(x)
    while out and out[-1].lower().strip(',') in ('and', '&', 'or', 'of', 'in', 'on', 'with', 'the', 'a', 'for', 'at', 'from', 'by', 'to', '-'):
        out.pop()
    return ' '.join(out).strip(',') or s[:lim]


JOIN = re.compile(r'\band\b|&|\bor\b', re.I)


def name_problems(j, n, lim):
    """What breaks the rules in a region reply: length, and an "and" joining kinds that are not each a quarter."""
    name = tidy(j.get('name')); p = []
    if not name:
        return ['no name given']
    if len(name) > lim:
        p.append(f'"{name}" has {len(name)} characters; the limit is {lim}')
    if JOIN.search(name) and j.get('joins_two_kinds') is not False:
        big = [k for k in (j.get('kinds') or []) if isinstance(k, dict) and _int(k.get('count')) * 4 >= n]
        if len(big) < 2:
            p.append(f'"{name}" joins two kinds with "and", but by your own count fewer than two kinds reach a quarter of the pictures ({(n + 3) // 4} of {n})')
    return p


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return 0


REGION2 = '''These two sheets hold {n} pictures sampled across one region of a map of {subject}: each from a different spot of the region, more from its fuller parts. The map puts pictures that look alike together, so a region is defined by what its pictures share (the subject, the setting, the kind of shot), which is often broader than any single {unit}.
{hint}
Its current automatic name, often too narrow or simply wrong: "{old}".

Name the region as a map would: 2 to 4 plain words, at most 28 characters, true of most of the pictures and no broader than it needs to be.
- If one {unit} clearly makes up more than half, its common name is right. Otherwise name the group, or the scene or kind of shot the pictures share (for example "Birds in flight", "Savanna mammals", "Pressed plant specimens", "Night camera-trap mammals", "Used cars for sale").
- Join two kinds with "and" only when each is at least a quarter of the pictures ({q} or more of {n}); otherwise use the broader group or the shared scene. Never build a name from two things that merely happen to be on the sheets.
- No "photos of", no web addresses, no brand unless nearly every picture is that brand.
First count: the up to three commonest kinds of picture, with how many of the {n} each covers.
Reply with JSON only: {{"kinds": [{{"what": "...", "count": 0}}], "name": "...", "joins_two_kinds": true or false, "covers": "one short line on what most pictures show"}}'''
RETRY = '''

Your previous answer: {prev}
Problem: {why}. Answer again in the same JSON shape, fixing this.'''
REDRAFT = '''

A first name, "{draft}", described only {k} of {nh} other pictures of this region (a sample you have not seen). Give a different name that holds for the region as a whole: usually a broader group, or the scene or kind of shot the pictures share; drop any part of the name (a setting, a kind of shot, a second kind) that is not true of most of the pictures.'''
SCORE = '''These {n} pictures (numbered 1 to {n}, left to right, top to bottom) are a random sample from one group of pictures. Two candidate names for the group:
A: "{a}"
B: "{b}"
For each name, list the numbers of the pictures it correctly describes (a picture counts only if the name is true of what it shows). Reply with JSON only, nothing before or after it: {{"A": [numbers], "B": [numbers]}}'''


def sample_full(B: Bundle, c, bad: set, seed, n_name=32, n_held=16, n_spread=160):
    """Pictures of a region for naming (n_name) and a held-out check (n_held), one a cell, every cell different: cells
    spread over the region (farthest-point picks), then drawn in proportion to their picture counts; of the drawn
    cells every third goes to the held-out set (both sets follow the same draw). Hint records come from the naming
    cells only. Returns refs and bytes per set, the records, and what was skipped."""
    cells = np.arange(c['cell_start'], c['cell_start'] + c['n_cells']); cand = cells[spread(B.xy[cells], min(n_spread, len(cells)))]
    w = np.maximum(B.cells['count'][cand].astype(np.float64), 1.0); rng = np.random.default_rng(seed)
    cand = cand[np.argsort(-(rng.random(len(cand)) ** (1.0 / w)))]
    sets = dict(name=[], held=[]); seen = set(); skipped: Counter = Counter(); recs = []; k = 0
    for cell in cand.tolist():
        if len(sets['name']) >= n_name and len(sets['held']) >= n_held:
            break
        with _IO:
            mem = B.M.cell(cell)
        got = None
        for ref in mem['ref'][:24]:
            b = B.thumb(ref)
            if not b:
                continue
            h = hashlib.md5(b).hexdigest()[:16]
            if h in bad:
                skipped['placeholder'] += 1; continue
            if h in seen:
                skipped['repeat'] += 1; continue
            seen.add(h); got = (int(ref), b); break
        if got is None:
            skipped['cell without a picture'] += 1; continue
        to = 'held' if (k % 3 == 2 and len(sets['held']) < n_held) or len(sets['name']) >= n_name else 'name'; k += 1
        sets[to].append(got)
        if to == 'name' and len(recs) < 2400:
            recs.extend(B.records(cell)[:60])
    if len(sets['held']) < 8:                         # too few for a check: every picture goes to the naming sheets
        sets['name'] += sets['held']; sets['held'] = []
    return sets, recs, dict(skipped)


def score(api, k, jpg, nh, old, new, seed, both=False):
    """Held-out fit: how many of nh unseen pictures the old and the new name each describe (shown unlabelled). One
    call in random order, or (both=True) the mean of both orders: the judge sometimes credits the second name with
    nothing when the first already fits, so a single order is noisy for one region."""
    if tidy(old).lower() == tidy(new).lower():
        return None
    import random
    cnt = lambda xs: len({_int(x) for x in xs if 1 <= _int(x) <= nh}); got = []
    flips = [False, True] if both else [random.Random(seed).random() < 0.5]
    for flip in flips:
        a, b = (old, new) if flip else (new, old)
        j = ask(api, 'check', k, SCORE.format(n=nh, a=a, b=b), jpg, max_tokens=600, parser=parse_last,
                want=lambda j: isinstance(j, dict) and isinstance(j.get('A'), list) and isinstance(j.get('B'), list))
        if j:
            o, w = (j['A'], j['B']) if flip else (j['B'], j['A']); got.append((cnt(o), cnt(w)))
    if not got:
        return None
    return dict(old=sum(x[0] for x in got) / len(got), new=sum(x[1] for x in got) / len(got), n=nh, name=new, orders=len(got))


def ctx_of(a):
    out = Path(a.out); B = Bundle(Path(a.bundle)); (out / 'sheets').mkdir(parents=True, exist_ok=True)
    fl = out / 'placeholders' / 'flags.json'; bad = set(json.loads(fl.read_text())['flagged']) if fl.exists() else set()
    sf = json.loads((B.dir / 'subfamilies.json').read_text()); sub_of = {k: s['id'] for s in sf for k in s['clusters']}
    unit = 'species' if a.hint == 'taxonomy' else 'product or site'
    return out, B, bad, sf, sub_of, unit


def load(p, d):
    return json.loads(p.read_text()) if p.exists() else d


def save(p, obj):
    tmp = p.with_name(p.name + '.tmp'); tmp.write_text(json.dumps(obj, ensure_ascii=False)); os.replace(tmp, p)


def cmd_regions(a):
    """Region names: two sheets (32 pictures), rules checked in code with one retry, held-out check with one redraft."""
    out, B, bad, sf, sub_of, unit = ctx_of(a); A = apis(out, a.cap_usd); api = A['region']; tax_keys = a.tax_keys.split(',')
    rp = out / 'regions.json'; res = {int(k): v for k, v in load(rp, {}).items()}; lock = threading.Lock(); t0 = time.monotonic()
    redo = lambda r: not r.get('done') or (r.get('held', 0) >= 8 and not r.get('scores') and tidy(r.get('old', '')).lower() != tidy(r.get('name', '')).lower())
    todo = [c for c in B.clusters if redo(res.get(c['id'], {}))]
    if a.limit:
        todo = todo[:a.limit]

    def draft(prompt, imgs, n, k, kind):
        j = ask(api, kind, k, prompt, imgs, max_tokens=600, want=lambda j: isinstance(j, dict) and j.get('name'))
        if not j:
            return None, []
        why = name_problems(j, n, LIM['region']); notes = []
        if why:
            j2 = ask(api, kind + '-retry', k, prompt + RETRY.format(prev=json.dumps(j, ensure_ascii=False), why='; '.join(why)), imgs, max_tokens=600,
                     want=lambda j: isinstance(j, dict) and j.get('name'))
            notes.append('retried: ' + '; '.join(why))
            if j2:
                j = j2; why = name_problems(j, n, LIM['region'])
                if why:
                    notes.append('still: ' + '; '.join(why))
        nm = tidy(j['name'])
        if len(nm) > LIM['region']:
            notes.append(f'cut from "{nm}"'); nm = cut(nm, LIM['region'])
        return dict(name=nm, covers=str(j.get('covers', ''))[:200], kinds=j.get('kinds') or [], joins=j.get('joins_two_kinds')), notes

    def one(c):
        k = c['id']
        if STOP.is_set():
            return
        try:
            sets, recs, skipped = sample_full(B, c, bad, seed=k)
            hint, hstat = (hint_taxonomy(recs, tax_keys) if a.hint == 'taxonomy' else hint_urls(recs)) if recs else ('', {})
            na = sets['name'][:16]; nb = sets['name'][16:]; jh, nh = sheet([b for _, b in sets['held']])
            ja, n1 = sheet([b for _, b in na]); jb, n2 = sheet([b for _, b in nb]); n = n1 + n2
            r = dict(id=k, family=c['family'], sub=sub_of.get(k), old=c['name'], n=c['n'], n_cells=c['n_cells'], images=n, held=nh if jh else 0, skipped=skipped,
                     hint=hint, hstat=hstat, refs=dict(name=[x for x, _ in sets['name']], held=[x for x, _ in sets['held']]), notes=[])
            for nm, jj in (('a', ja), ('b', jb), ('h', jh)):
                if jj:
                    (out / 'sheets' / f'{k}-{nm}.jpg').write_bytes(jj)
            if not n:
                r.update(name=c['name'], covers='no pictures to show', done=True, notes=['no pictures: old name kept'])
            else:
                prompt = REGION2.format(n=n, q=(n + 3) // 4, subject=a.subject, unit=unit, hint=hint, old=c['name'])
                d, notes = draft(prompt, [x for x in (ja, jb) if x], n, k, 'region')
                if d is None:
                    return
                r.update(draft=d['name'], name=d['name'], covers=d['covers'], kinds=d['kinds'], joins=d['joins']); r['notes'] += notes
                if jh and nh >= 8:
                    s = score(api, k, jh, nh, c['name'], d['name'], k); r['scores'] = [s] if s else []
                    if s and s['new'] * 2 < nh:
                        d2, notes2 = draft(prompt + REDRAFT.format(draft=d['name'], k=s['new'], nh=nh), [x for x in (ja, jb) if x], n, k, 'redraft')
                        if d2:
                            r['redraft'] = d2['name']; r['notes'] += ['redraft: ' + x for x in notes2]
                            s2 = score(api, k, jh, nh, c['name'], d2['name'], k + 7)
                            if s2:
                                r['scores'].append(s2)
                            if s2 and s2['new'] > s['new']:
                                r.update(name=d2['name'], covers=d2['covers'], kinds=d2['kinds'], joins=d2['joins'])
                    best = max((x for x in r['scores'] if x['name'] == r['name']), key=lambda x: x['new'], default=None)
                    r['score'] = best
                    r['weak'] = bool(best and best['new'] * 2 < nh)
                r['done'] = True
            with lock:
                res[k] = r
        except Cap:
            return

    with ThreadPoolExecutor(a.parallel) as ex:
        for i, _ in enumerate(ex.map(one, todo)):
            if i % 50 == 49:
                with lock:
                    save(rp, res)
                log(f'{i + 1}/{len(todo)} regions, {NM.spent(Path(api["ledger"])):.3f} USD, {time.monotonic() - t0:.0f}s')
    save(rp, res); left = sum(1 for c in B.clusters if not res.get(c['id'], {}).get('done'))
    log(f'regions: {len(B.clusters) - left} done, {left} left{" (spending cap reached)" if STOP.is_set() else ""}; {NM.spent(Path(api["ledger"])):.3f} USD, {time.monotonic() - t0:.0f}s')


def pick_sheet(B: Bundle, regs, seed, n=16):
    """16 pictures across a group of regions, in proportion to their sizes (from the regions' naming pictures)."""
    regs = [r for r in regs if r.get('refs', {}).get('name')]
    if not regs:
        return None
    rng = np.random.default_rng(seed); w = np.array([r['n'] for r in regs], np.float64); cnt = Counter(rng.choice(len(regs), n, p=w / w.sum()).tolist()); imgs = []
    for i, m in cnt.items():
        refs = regs[i]['refs']['name']
        for ref in rng.permutation(refs)[:m].tolist():
            b = B.thumb(ref)
            if b:
                imgs.append(b)
    rng.shuffle(imgs); return sheet(imgs)[0]


SUBFAM = '''These 16 pictures are a sample across one part of a map of {subject}, drawn from its regions in proportion to their size. The part holds {k} regions; their names, sizes and what each shows, largest first:
{rows}
Name this part for a reader seeing the map at middle distance: 2 to 4 plain words, at most 28 characters. Broader than its regions' names and true of most of its pictures (weigh the regions by size); not simply the name of its largest region unless that region is most of it; no "and" list of two regions. Its current automatic name, usually meaningless: "{old}".
Reply with JSON only: {{"name": "...", "covers": "one short line on what most of it shows"}}'''
FAMILY2 = '''These 16 pictures are a sample across one large area of a map of {subject}, drawn from its regions in proportion to their size. The area holds {k} regions in {s} parts, {share} of the map's pictures.
Its parts, largest first (name, pictures, what it shows):
{subs}
Its largest regions:
{regs}
Name the area for a reader seeing the whole map from far away: 2 or 3 plain words, at most 26 characters, saying what most of the area shows and what sets it apart from the rest of a map that is all {subject} (a name like "Wild animals" or "Photographs" says too little). Its current automatic name, usually meaningless: "{old}".
Reply with JSON only: {{"name": "...", "covers": "one short line on what most of the area shows"}}'''
ATLAS = '''Below are the {n} areas of one map of {subject}, each with a draft name, what it covers, its largest parts and its share of the map's pictures. Make the final list of area names, read together like the countries of an atlas:
- every name distinct, and no two a reader would confuse;
- all at the same level of generality, 2 or 3 plain words, at most 26 characters;
- each says what sets its area apart from the others (the subject, the setting, the kind of shot), not what they all share;
- keep a draft that already does this; change only what needs changing.
{rows}
Reply with JSON only: [{{"id": 0, "name": "..."}}, ...] with every id.'''
DUPS_IMG = '''These {n} {what} of a map of {subject} have the same or nearly the same name. Each comes with a sheet of its pictures (the sheets are in the order listed). Each with where it sits on the map, its size and what it shows:
{rows}
Give each a distinct name that says what sets it apart from the others, as seen on its sheet (the subject, the setting, the kind of shot, the sub-group): 2 to 4 plain words, at most {lim} characters. The name must stay true of most pictures on its own sheet: prefer the smallest change (one added word that holds for most of its pictures) over a new name, and never name it after something only a few of its pictures show. At most one may keep the current name (the one it fits best).{avoid}
Reply with JSON only: [{{"id": 0, "name": "..."}}, ...] with every id.'''
DUPS = '''These {n} {what} of a map of {subject} have the same or nearly the same name. Each with where it sits on the map, its size and what it shows:
{rows}
Give each a distinct name that says what sets it apart from the others (the subject, the setting, the kind of shot, the sub-group): 2 to 4 plain words, at most {lim} characters, still true of most of its pictures. At most one may keep the current name (the one it fits best).{avoid}
Reply with JSON only: [{{"id": 0, "name": "..."}}, ...] with every id.'''


def norm(s):
    """Key under which two names count as the same (case, plural s, word order and small words ignored)."""
    w = [x[:-1] if len(x) > 3 and x.endswith('s') and not x.endswith('ss') else x for x in re.findall(r'[a-z0-9]+', str(s).lower())]
    return ' '.join(sorted(x for x in w if x not in ('and', 'the', 'of', 'a', 'an', 'in', 'on', 'with', 'for', 'at')))


def one_name(api, kind, gid, prompt, img, lim, max_tokens=3000):
    j = ask(api, kind, gid, prompt, img, max_tokens=max_tokens, want=lambda j: isinstance(j, dict) and j.get('name')); notes = []
    if not j:
        return None
    nm = tidy(j['name'])
    if len(nm) > lim:
        notes.append(f'"{nm}" over {lim}: retried')
        j2 = ask(api, kind + '-retry', gid, prompt + RETRY.format(prev=json.dumps(j, ensure_ascii=False), why=f'"{nm}" has {len(nm)} characters; the limit is {lim}'), img,
                 max_tokens=max_tokens, want=lambda j: isinstance(j, dict) and j.get('name'))
        if j2:
            j = j2; nm = tidy(j['name'])
        if len(nm) > lim:
            notes.append(f'cut from "{nm}"'); nm = cut(nm, lim)
    return dict(name=nm, covers=str(j.get('covers', ''))[:200], notes=notes)


def small(jpg, px=320):
    """A sheet at px on its side (fewer image tokens for passes that show many sheets at once)."""
    from PIL import Image
    im = Image.open(io.BytesIO(jpg)).convert('RGB'); im.thumbnail((px, px)); o = io.BytesIO(); im.save(o, 'JPEG', quality=78); return o.getvalue()


def dedupe(api, items, what, lim, subject, kind, rounds=2, imgs=None, chunk=10):
    """items: {id: dict(name, n, covers, where)}. Names equal under norm() are sent back together to be told apart,
    with a sheet of each one's pictures when `imgs` ({id: jpeg}) has it (a text-only pass invents differences it
    cannot see), at most `chunk` a call; what still repeats after `rounds` is numbered, largest first. Changes items
    in place; returns the log."""
    logs = []; imgs = imgs or {}
    for rnd in range(rounds):
        groups: dict = {}
        for k, it in items.items():
            groups.setdefault(norm(it['name']), []).append(k)
        calls = []
        for g in groups.values():
            if len(g) > 1:
                g = sorted(g, key=lambda k: -items[k]['n'])
                calls += [g[i:i + chunk] for i in range(0, len(g), chunk) if len(g[i:i + chunk]) > 1] if all(k in imgs for k in g) else [g]
        if not calls:
            break

        def fix(g):
            pics = [imgs[k] for k in g if k in imgs] if all(k in imgs for k in g) else []
            rows = '\n'.join(f"- id {k}{f' (sheet {i + 1})' if pics else ''}: \"{items[k]['name']}\" ({items[k]['n']:,} pictures) in {items[k]['where']}; shows: {items[k].get('covers', '')}"
                             for i, k in enumerate(g))
            prompt = (DUPS_IMG if pics else DUPS).format(n=len(g), what=what, subject=subject, rows=rows, lim=lim, avoid='')
            want = lambda j: isinstance(j, list) and {_int(x.get('id', -1)) for x in j if isinstance(x, dict)} >= set(g)
            return g, ask(api, kind, g[0], prompt, pics or None, max_tokens=80 * len(g) + 3000, want=want)
        with ThreadPoolExecutor(6) as ex:
            for g, j in ex.map(fix, calls):
                if not j:
                    continue
                for x in j:
                    k = _int(x.get('id', -1))
                    if k in g and x.get('name'):
                        nm = tidy(x['name']); nm = cut(nm, lim) if len(nm) > lim else nm
                        if nm != items[k]['name']:
                            logs.append(dict(id=k, round=rnd, old=items[k]['name'], new=nm)); items[k]['name'] = nm
    number(items, lim, logs)
    return logs


def number(items, lim, logs=None, scope=None):
    """Names still equal under norm() get a number, largest first keeps the plain name. scope (item -> key): only
    names inside one scope (a family) count as repeats; the same name in two scopes is left as it is."""
    groups: dict = {}
    for k, it in items.items():
        groups.setdefault((scope(it) if scope else 0, norm(it['name'])), []).append(k)
    taken = set(groups)
    for g in list(groups.values()):
        if len(g) > 1:
            for k in sorted(g, key=lambda k: -items[k]['n'])[1:]:
                base = re.sub(r' \d+$', '', items[k]['name']); i = 2
                sc = scope(items[k]) if scope else 0
                while True:                                  # the smallest number not already used by a name like it
                    suf = f' {i}'; nm = cut(base, lim - len(suf)) + suf
                    if (sc, norm(nm)) not in taken:
                        break
                    i += 1
                taken.add((sc, norm(nm)))
                if logs is not None:
                    logs.append(dict(id=k, round='number', old=items[k]['name'], new=nm))
                items[k]['name'] = nm


def cmd_upper(a):
    """Sub-families, then families (draft each, then one call over all families), then the duplicate passes."""
    out, B, bad, sf, sub_of, unit = ctx_of(a); A = apis(out, a.cap_usd); res = {int(k): v for k, v in load(out / 'regions.json', {}).items()}
    up = load(out / 'upper.json', dict(subfamilies={}, families={}, atlas=None, dups={})); total = sum(c['n'] for c in B.clusters); lock = threading.Lock()
    def rname(k):
        return res.get(k, {}).get('name') or next(c['name'] for c in B.clusters if c['id'] == k)
    try:
        # 1. sub-families
        def subf(s):
            if str(s['id']) in up['subfamilies']:
                return
            regs = sorted((res[k] for k in s['clusters'] if k in res and res[k].get('done')), key=lambda r: -r['n'])
            if not regs:
                return
            rows = '\n'.join(f"- \"{r['name']}\" ({r['n']:,}): {r.get('covers', '')}" for r in regs[:25])
            img = pick_sheet(B, regs, 1000 + s['id'])
            if img:
                (out / 'sheets' / f"sf-{s['id']}.jpg").write_bytes(img)
            d = one_name(A['strong'], 'subfamily', s['id'], SUBFAM.format(subject=a.subject, k=len(s['clusters']), rows=rows, old=s['name']), img, LIM['subfamily'])
            if d:
                with lock:
                    up['subfamilies'][str(s['id'])] = dict(id=s['id'], family=s['family'], old=s['name'], n=sum(r['n'] for r in regs), **d)
        with ThreadPoolExecutor(a.parallel) as ex:
            list(ex.map(subf, sf[:a.limit] if a.limit else sf))
        save(out / 'upper.json', up); log(f"sub-families: {len(up['subfamilies'])}/{len(sf)}; {NM.spent(Path(A['strong']['ledger'])):.3f} USD")
        # 2. families: a draft each
        def fam(f):
            if str(f['id']) in up['families']:
                return
            subs = sorted((v for v in up['subfamilies'].values() if v['family'] == f['id']), key=lambda v: -v['n'])
            regs = sorted((res[k] for k in f['clusters'] if k in res and res[k].get('done')), key=lambda r: -r['n'])
            if not regs:
                return
            img = pick_sheet(B, regs, 2000 + f['id'])
            if img:
                (out / 'sheets' / f"fam-{f['id']}.jpg").write_bytes(img)
            p = FAMILY2.format(subject=a.subject, k=len(f['clusters']), s=len(subs), share=f"{100 * f['n'] / total:.1f}%", old=f['name'],
                               subs='\n'.join(f"- \"{v['name']}\" ({v['n']:,}): {v.get('covers', '')}" for v in subs),
                               regs='\n'.join(f"- \"{r['name']}\" ({r['n']:,}): {r.get('covers', '')}" for r in regs[:10]))
            d = one_name(A['strong'], 'family', f['id'], p, img, LIM['family'])
            if d:
                with lock:
                    up['families'][str(f['id'])] = dict(id=f['id'], old=f['name'], n=f['n'], draft=d['name'], name=d['name'], covers=d['covers'], notes=d['notes'],
                                                         subs=[v['name'] for v in subs])
        with ThreadPoolExecutor(a.parallel) as ex:
            list(ex.map(fam, B.families[:a.limit] if a.limit else B.families))
        save(out / 'upper.json', up); log(f"families drafted: {len(up['families'])}/{len(B.families)}; {NM.spent(Path(A['strong']['ledger'])):.3f} USD")
        # 3. one call over all families together
        if up.get('atlas') is None and len(up['families']) == len(B.families):
            fs = sorted(up['families'].values(), key=lambda v: v['id'])
            rows = '\n'.join(f"- id {v['id']}: draft \"{v['draft']}\" ({100 * v['n'] / total:.1f}% of the map); covers: {v['covers']}; parts: {'; '.join(v['subs'][:5])}" for v in fs)
            ids = {v['id'] for v in fs}; prompt = ATLAS.format(n=len(fs), subject=a.subject, rows=rows)
            def ok(j):
                return isinstance(j, list) and {_int(x.get('id', -1)) for x in j if isinstance(x, dict) and x.get('name')} >= ids
            j = ask(A['atlas'], 'atlas', -1, prompt, max_tokens=12000, want=ok); notes = []
            if j:
                names = {_int(x['id']): tidy(x['name']) for x in j if isinstance(x, dict) and _int(x.get('id', -1)) in ids}
                why = [f'id {k}: "{v}" has {len(v)} characters (limit 26)' for k, v in names.items() if len(v) > LIM['family']]
                rep = Counter(norm(v) for v in names.values()); why += [f'"{v}" (id {k}) repeats another name' for k, v in names.items() if rep[norm(v)] > 1]
                if why:
                    notes.append('retried: ' + '; '.join(why))
                    j2 = ask(A['atlas'], 'atlas-retry', -1, prompt + RETRY.format(prev=json.dumps(j, ensure_ascii=False), why='; '.join(why)), max_tokens=12000, want=ok)
                    if j2:
                        names = {_int(x['id']): tidy(x['name']) for x in j2 if isinstance(x, dict) and _int(x.get('id', -1)) in ids}
                for k, v in names.items():
                    up['families'][str(k)]['name'] = cut(v, LIM['family']) if len(v) > LIM['family'] else v
            up['atlas'] = dict(done=bool(j), notes=notes)
            save(out / 'upper.json', up)
        # 4. duplicates: families (whole map), sub-families (whole map), regions (whole map)
        if a.redo_dups:                                   # undo an earlier pass (its log, newest change first) and run it again
            for kind in ('regions', 'subfamilies'):
                for x in reversed(up['dups'].pop(kind, [])):
                    if kind == 'regions':
                        r = res[x['id']]
                        if r['name'] == x['new']:                 # (a region named again since keeps its new name)
                            r['name'] = x['old']; r['notes'] = [n for n in r.get('notes', []) if not n.startswith('duplicate pass')]
                    else:
                        up['subfamilies'][str(x['id'])]['name'] = x['old']
            save(out / 'regions.json', res); save(out / 'upper.json', up)
        def sheets_of(names):
            return {k: small((out / 'sheets' / f).read_bytes()) for k, f in names.items() if (out / 'sheets' / f).exists()}
        fam_name = {int(k): v['name'] for k, v in up['families'].items()}
        if 'families' not in up['dups']:
            items = {int(k): dict(name=v['name'], n=v['n'], covers=v['covers'], where='the whole map') for k, v in up['families'].items()}
            up['dups']['families'] = dedupe(A['strong'], items, 'areas', LIM['family'], a.subject, 'dup-family')
            for k, it in items.items():
                up['families'][str(k)]['name'] = it['name']
            fam_name = {int(k): v['name'] for k, v in up['families'].items()}; save(out / 'upper.json', up)
        if 'subfamilies' not in up['dups']:
            items = {int(k): dict(name=v['name'], n=v['n'], covers=v['covers'], where=f"area \"{fam_name.get(v['family'], '')}\"") for k, v in up['subfamilies'].items()}
            up['dups']['subfamilies'] = dedupe(A['strong'], items, 'parts', LIM['subfamily'], a.subject, 'dup-subfamily', imgs=sheets_of({k: f'sf-{k}.jpg' for k in items}))
            for k, it in items.items():
                up['subfamilies'][str(k)]['name'] = it['name']
            save(out / 'upper.json', up)
        if 'regions' not in up['dups']:
            sfn = {int(k): v['name'] for k, v in up['subfamilies'].items()}
            items = {k: dict(name=r['name'], n=r['n'], covers=r.get('covers', ''), where=f"area \"{fam_name.get(r['family'], '')}\", part \"{sfn.get(r.get('sub'), '')}\"")
                     for k, r in res.items() if r.get('done')}
            for k in items:
                res[k]['pre_dup'] = res[k]['name']
            up['dups']['regions'] = dedupe(A['strong'], items, 'regions', LIM['region'], a.subject, 'dup-region', imgs=sheets_of({k: f'{k}-a.jpg' for k in items}))
            for k, it in items.items():
                if it['name'] != res[k]['name']:
                    res[k].setdefault('notes', []).append(f"duplicate pass: \"{res[k]['name']}\" -> \"{it['name']}\""); res[k]['name'] = it['name']
            save(out / 'regions.json', res); save(out / 'upper.json', up)
    except Cap:
        save(out / 'upper.json', up); log('spending cap reached: upper levels stopped'); return
    log(f"upper: {len(up['subfamilies'])} sub-families, {len(up['families'])} families, dup changes "
        f"{ {k: len(v) for k, v in up['dups'].items()} }; {NM.spent(Path(A['strong']['ledger'])):.3f} USD in the ledger")


def cmd_final(a):
    """Held-out check of the final names (those changed after their check) and the acceptance numbers; names.json."""
    out, B, bad, sf, sub_of, unit = ctx_of(a); A = apis(out, a.cap_usd); res = {int(k): v for k, v in load(out / 'regions.json', {}).items()}
    up = load(out / 'upper.json', {}); lock = threading.Lock()
    fx = load(out / 'fixes.json', {})                     # hand fixes after reading the review page; region fixes are scored like the rest
    for k, nm in fx.get('clusters', {}).items():
        r = res[int(k)]
        if r['name'] != nm:
            r.setdefault('notes', []).append(f"hand fix: \"{r['name']}\" -> \"{nm}\""); r['name'] = nm; r['hand'] = True
    def one(r):
        if not r.get('done') or not r.get('held') or r['held'] < 8:
            return
        if r.get('final') and r['final'].get('name') == r['name'] and r['final'].get('how') == 'both':
            return                                                    # already scored (a resumed run)
        if tidy(r['old']).lower() == tidy(r['name']).lower():
            r['final'] = None; return
        jh = (out / 'sheets' / f"{r['id']}-h.jpg").read_bytes()
        try:
            s2 = score(A['region'], r['id'], jh, r['held'], r['old'], r['name'], r['id'] + 13, both=True)
        except Cap:
            return
        with lock:
            r['final'] = dict(s2, how='both') if s2 else None
    with ThreadPoolExecutor(a.parallel) as ex:
        list(ex.map(one, list(res.values())))
    # guard: a duplicate-pass rename that fits under half of the held-out pictures goes back to its name before the
    # pass when that one fits at least half and better (scored the same way); repeats then get a number
    cand = [r for r in res.values() if r.get('final') and r.get('pre_dup') and r['pre_dup'] != r['name'] and r['final']['new'] * 2 < r['final']['n'] and not r.get('hand')]
    def pre(r):
        jh = (out / 'sheets' / f"{r['id']}-h.jpg").read_bytes()
        try:
            return r, score(A['region'], r['id'], jh, r['held'], r['old'], r['pre_dup'], r['id'] + 29, both=True)
        except Cap:
            return r, None
    with ThreadPoolExecutor(a.parallel) as ex:
        back = [(r, s) for r, s in ex.map(pre, cand) if s and s['new'] * 2 >= s['n'] and s['new'] > r['final']['new']]
    for r, s in back:
        r.setdefault('notes', []).append(f"back to \"{r['pre_dup']}\" (held-out {s['new']:g}/{s['n']}) from \"{r['name']}\" ({r['final']['new']:g}/{r['final']['n']})")
        r['name'] = r['pre_dup']; r['final'] = dict(s, how='both')
    if True:      # numbers only where a family holds the same name twice (the same name in two families is listed, not numbered)
        for r in res.values():
            if r.get('done') and re.search(r' \d+$', r['name']) and any(n.startswith(('duplicate pass', 'numbered')) for n in r.get('notes', [])):
                r['name'] = re.sub(r' \d+$', '', r['name'])
        items = {k: dict(name=r['name'], n=r['n'], family=r['family']) for k, r in res.items() if r.get('done')}; logs = []
        number(items, LIM['region'], logs, scope=lambda it: it['family'])
        for x in logs:
            res[x['id']]['name'] = x['new']; res[x['id']].setdefault('notes', []).append(f"numbered: \"{x['old']}\" repeats")
        with ThreadPoolExecutor(a.parallel) as ex:
            list(ex.map(one, [res[x['id']] for x in logs]))
    log(f'guard: {len(cand)} duplicate-pass renames under half, {len(back)} put back to their earlier name')
    for r in res.values():
        f = r.get('final'); r['weak'] = bool(f and f['new'] * 2 < f['n'])
    save(out / 'regions.json', res)
    sc = [r['final'] for r in res.values() if r.get('final')]; npic = sum(s['n'] for s in sc)
    fams = up.get('families', {}); subs = up.get('subfamilies', {})
    fam_rep = [k for k, v in Counter(norm(v['name']) for v in fams.values()).items() if v > 1]
    in_fam = Counter((r['family'], norm(r['name'])) for r in res.values()); map_rep = Counter(norm(r['name']) for r in res.values())
    acc = dict(regions=len(B.clusters), named=sum(1 for r in res.values() if r.get('done')), with_held_out=len(sc), held_out_pictures=npic,
               old_fit=round(sum(s['old'] for s in sc) / max(npic, 1), 4), new_fit=round(sum(s['new'] for s in sc) / max(npic, 1), 4),
               new_better=sum(s['new'] > s['old'] for s in sc), old_better=sum(s['old'] > s['new'] for s in sc), ties=sum(s['old'] == s['new'] for s in sc),
               new_under_half=sum(s['new'] * 2 < s['n'] for s in sc), old_under_half=sum(s['old'] * 2 < s['n'] for s in sc),
               same_name_unscored=sum(1 for r in res.values() if r.get('held', 0) >= 8 and not r.get('final')),
               redrafted=sum(1 for r in res.values() if r.get('redraft')), redraft_kept=sum(1 for r in res.values() if r.get('redraft') and r.get('name') == r.get('redraft')),
               cut=sum(1 for r in res.values() if any(n.startswith('cut') for n in r.get('notes', []))), put_back=sum(1 for r in res.values() if any(n.startswith('back to') for n in r.get('notes', []))),
               numbered=sum(1 for r in res.values() if re.search(r' \d+$', r.get('name', ''))),
               renamed_by_duplicate_pass=sum(1 for r in res.values() if r.get('pre_dup') and r['pre_dup'] != r['name']),
               family_repeats=fam_rep, region_repeats_in_family=sum(1 for v in in_fam.values() if v > 1),
               region_repeats_map=sorted([k for k, v in map_rep.items() if v > 1]),
               over_limit=dict(region=[r['name'] for r in res.values() if len(r['name']) > LIM['region']], subfamily=[v['name'] for v in subs.values() if len(v['name']) > LIM['subfamily']],
                               family=[v['name'] for v in fams.values() if len(v['name']) > LIM['family']]))
    led = [json.loads(l) for l in (out / 'ledger.jsonl').read_text().splitlines() if l.strip()] if (out / 'ledger.jsonl').exists() else []
    acc['spend'] = {m: dict(calls=sum(1 for x in led if x['model'] == m), usd=round(sum(x.get('cost') or 0 for x in led if x['model'] == m), 4)) for m in sorted({x['model'] for x in led})}
    acc['usd'] = round(sum(x.get('cost') or 0 for x in led), 4)
    models = dict(regions=HAIKU, subfamilies=SONNET, families=SONNET, duplicates=SONNET)
    names = dict(bundle=B.dir.name, made=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), models=models, acceptance=acc,
                 clusters=[dict(id=c['id'], name=res.get(c['id'], {}).get('name') or c['name'], old=c['name'], covers=res.get(c['id'], {}).get('covers'),
                                **({'name_weak': 1} if res.get(c['id'], {}).get('weak') else {})) for c in B.clusters],
                 families=[dict(id=f['id'], name=fams.get(str(f['id']), {}).get('name') or f['name'], old=f['name'], covers=fams.get(str(f['id']), {}).get('covers')) for f in B.families],
                 subfamilies=[dict(id=s['id'], family=s['family'], name=subs.get(str(s['id']), {}).get('name') or s['name'], old=s['name'], covers=subs.get(str(s['id']), {}).get('covers')) for s in sf])
    # sentence case throughout (the one pass over all families answered in title case), then owner-reviewed fixes
    keep = common_words([r.get('covers') for r in res.values()] + [str(k.get('what', '')) for r in res.values() for k in r.get('kinds') or [] if isinstance(k, dict)] +
                        [v.get('covers') for v in fams.values()] + [v.get('covers') for v in subs.values()])
    for level in ('clusters', 'families', 'subfamilies'):
        for x in names[level]:
            if level != 'clusters' or (res.get(x['id'], {}).get('done') and not res[x['id']].get('hand')):
                x['name'] = sentence(x['name'], keep)
    for level in ('families', 'subfamilies'):          # hand fixes of the upper levels (region fixes went in above)
        for x in names[level]:
            if str(x['id']) in fx.get(level, {}):
                x['fixed_from'] = x['name']; x['name'] = fx[level][str(x['id'])]
    acc['over_limit'] = {level: [x['name'] for x in names[level] if len(x['name']) > lim]
                         for level, lim in (('clusters', LIM['region']), ('families', LIM['family']), ('subfamilies', LIM['subfamily']))}
    acc['family_repeats'] = [k for k, v in Counter(norm(f['name']) for f in names['families']).items() if v > 1]
    acc['region_repeats_in_family'] = sum(1 for v in Counter((r['family'], norm(c['name'])) for c, r in ((c, res.get(c['id'], {'family': -1})) for c in names['clusters'])).values() if v > 1)
    acc['region_repeats_map'] = sorted(k for k, v in Counter(norm(c['name']) for c in names['clusters']).items() if v > 1)
    acc['hand_fixes'] = {k: len(v) for k, v in fx.items()}
    (out / 'names.json').write_text(json.dumps(names, ensure_ascii=False, indent=1)); log('acceptance ' + json.dumps(acc, ensure_ascii=False)[:3000])
    review_full(out, B, res, up, names)


def review_full(out: Path, B: Bundle, res, up, names):
    """index.html: families and sub-families first, then every region weakest first (held-out share of the new name)."""
    e = html.escape; acc = names['acceptance']; title = e(B.man.get('title', B.dir.name))
    spend = ', '.join(f"{e(k)}: {v['calls']} calls, USD {v['usd']}" for k, v in acc['spend'].items())
    css = ("body{font:14px/1.4 system-ui,sans-serif;background:#14181c;color:#e6e1d6;margin:16px;max-width:1500px}h1{font-size:19px}h2{font-size:16px;margin:26px 0 8px;border-top:1px solid #333;padding-top:12px}"
           ".g{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:12px}.c{background:#1c2227;border-radius:8px;padding:10px}.c img{width:32%;border-radius:3px;margin-right:1%}"
           ".o{color:#9aa3ad;text-decoration:line-through}.n{font-weight:700;font-size:16px;color:#f0c25a}.m{color:#9aa3ad;font-size:12px}.w{color:#f08a5a;font-weight:700}"
           "table{border-collapse:collapse}td{padding:3px 8px;border-bottom:1px solid #2a3036;vertical-align:top}.sh{width:150px}")
    p = [f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>{title}: names from pictures</title><style>{css}</style>",
         f"<h1>{title}: names from pictures (full run, {e(names['made'])})</h1>",
         f"<p class=m>Regions: {e(names['models']['regions'])}; sub-families, families and duplicate passes: {e(names['models']['families'])}. Spend USD {acc['usd']} ({spend}).</p>",
         f"<p>Held-out check over {acc['with_held_out']} regions ({acc['held_out_pictures']:,} pictures the namer never saw): old names fit {100 * acc['old_fit']:.1f}%, new names {100 * acc['new_fit']:.1f}%; "
         f"new better in {acc['new_better']}, old better in {acc['old_better']}, ties {acc['ties']}. New names under half: <b>{acc['new_under_half']}</b> (marked weak); old under half: {acc['old_under_half']}. "
         f"The same model writes and judges the names: the gap is the usable part.</p>",
         "<h2>Families</h2><table>"]
    fams = {f['id']: f for f in names['families']}; subs = names['subfamilies']
    for f in names['families']:
        img = f"<img class=sh loading=lazy src='sheets/fam-{f['id']}.jpg'>" if (out / 'sheets' / f"fam-{f['id']}.jpg").exists() else ''
        ss = '; '.join(e(s['name']) for s in subs if s['family'] == f['id'])
        p.append(f"<tr><td>{img}</td><td><span class=o>{e(f['old'])}</span><br><span class=n>{e(f['name'])}</span><div class=m>{e(f.get('covers') or '')}</div><div class=m>parts: {ss}</div></td></tr>")
    p.append("</table><h2>Sub-families</h2><table>")
    for s in sorted(subs, key=lambda s: (s['family'], s['id'])):
        img = f"<img class=sh loading=lazy src='sheets/sf-{s['id']}.jpg'>" if (out / 'sheets' / f"sf-{s['id']}.jpg").exists() else ''
        p.append(f"<tr><td>{img}</td><td class=m>{e(fams[s['family']]['name'])}</td><td><span class=o>{e(s['old'])}</span><br><span class=n>{e(s['name'])}</span><div class=m>{e(s.get('covers') or '')}</div></td></tr>")
    p.append("</table><h2>Regions, weakest first</h2><p class=m>Three sheets each: the two the namer saw, then the held-out sheet (16 pictures from other cells) the names were scored on. "
             "Score = pictures of the held-out sheet each name describes.</p><div class=g>")
    def key(r):
        f = r.get('final'); return (0, f['new'] / f['n']) if f else (1, 0)
    shown = {c['id']: c for c in names['clusters']}
    for r in sorted(res.values(), key=key):
        r = dict(r, name=shown[r['id']]['name'])
        f = r.get('final'); sc = f"held-out: new {f['new']:g}/{f['n']}, old {f['old']:g}/{f['n']}" if f else 'no held-out score'
        imgs = ''.join(f"<img loading=lazy src='sheets/{r['id']}-{x}.jpg'>" for x in 'abh' if (out / 'sheets' / f"{r['id']}-{x}.jpg").exists())
        notes = '; '.join(r.get('notes', []))
        p.append(f"<div class=c id=r{r['id']}>{imgs}<div class=o>{e(r['old'])}</div><div class=n>{e(r['name'])}{' <span class=w>weak</span>' if r.get('weak') else ''}</div>"
                 f"<div class=m>{e(r.get('covers') or '')}</div><div class=m>#{r['id']} · {e(fams[r['family']]['name'])} · {r['n']:,} pictures · {sc}"
                 f"{' · first draft: ' + e(r['draft']) if r.get('draft') and r.get('draft') != r['name'] else ''}{' · ' + e(notes) if notes else ''}</div></div>")
    p.append('</div>'); (out / 'index.html').write_text('\n'.join(p))


# ------------------------------------------------------------------ apply (plan "Full run" 4)
def _md5_file(p):
    h = hashlib.md5()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 22), b''):
            h.update(b)
    return str(p), h.hexdigest()


def protected(bdir: Path, store_dir: Path, workers=8):
    """Checksums of what renaming must not change: members, cells, continent levels, atlas sheets, per-picture records,
    facets, and the store's offsets files (blobs by size)."""
    from multiprocessing import get_context
    files = [bdir / 'members.idx', bdir / 'cells.bin'] + sorted((bdir / 'members').glob('*')) + sorted(bdir.glob('lod*.bin')) + \
        sorted(p for d in ('baked/info', 'baked/facets', 'atlas') for p in (bdir / d).rglob('*') if p.is_file()) + sorted(store_dir.glob('*.offsets.u64'))
    with get_context('fork').Pool(workers) as pool:
        sums = dict(pool.imap_unordered(_md5_file, files, chunksize=16))
    sums.update({str(p): f'size {p.stat().st_size}' for p in sorted(store_dir.glob('*.blob'))})
    return sums


NAME_FILES = ('clusters.json', 'families.json', 'subfamilies.json', 'manifest.json', 'README.md')


def cmd_apply(a):
    """Puts the names of names.json into the bundle through the pipeline's own records and bake: clusters.json and
    families.json get the new names (every other field as the bundle step wrote it), subfamilies.json and the build's
    names.json / subfamilies.json likewise, then `hexmap bake` re-bakes labels (and the rest of baked/, which depends
    on no name). Everything bake or this step writes is backed up first; on any failure it is put back."""
    import gzip
    import shutil
    from . import config as HC
    from . import steps as HS
    cfg = HC.load(Path(a.config)); bdir = cfg.bundle_dir('base'); w = cfg.target_work('base'); out = Path(a.out)
    assert bdir.resolve() == Path(a.bundle).resolve(), (bdir, a.bundle)
    N = json.loads((out / 'names.json').read_text()); bk = out / 'backup' / 'apply'; t0 = time.monotonic()
    store_dir = Path(Bundle(bdir)._path(next(iter(Bundle(bdir).stores.values()))['blob'], 0)).parent
    # 1. backups (once): name-bearing files and .gz copies, all of baked/ but info/ and facets/, the build's names
    files = [bdir / f for f in NAME_FILES] + [bdir / (f + '.gz') for f in NAME_FILES]
    files += [p for p in (bdir / 'baked').rglob('*') if p.is_file() and not str(p.relative_to(bdir)).startswith(('baked/info/', 'baked/facets/'))]
    files += [w / 'names.json', w / 'subfamilies.json']; files = [p for p in files if p.exists()]
    if not (bk / 'done').exists():
        for p in files:
            rel = ('bundle/' + str(p.relative_to(bdir))) if p.is_relative_to(bdir) else ('build/' + p.name)
            d = bk / rel; d.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(p, d)
        (bk / 'files.json').write_text(json.dumps(dict(bundle=str(bdir), build=str(w), files=[str(p) for p in files])))
        (bk / 'restore.sh').write_text('#!/usr/bin/env bash\n# Puts back every file the name apply step (and its bake) rewrote.\nset -euo pipefail\n'
                                       f'B={bdir}\nW={w}\nK={bk}\n'
                                       'find "$B/baked" -type f -not -path "*/baked/info/*" -not -path "*/baked/facets/*" -newer "$K/done" -delete\n'
                                       'cp -a "$K/bundle/." "$B/"\ncp -a "$K/build/names.json" "$K/build/subfamilies.json" "$W/"\necho restored\n')
        (bk / 'done').write_text(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
        log(f'apply: {len(files)} files backed up to {bk}')
    before = protected(bdir, store_dir, a.workers); (out / 'checksums-before.json').write_text(json.dumps(before, indent=0))
    log(f'apply: {len(before)} protected files summed, {time.monotonic() - t0:.0f}s')
    old_cl = json.loads((bdir / 'clusters.json').read_text())

    def restore():
        log('apply FAILED: restoring from the backup')
        for p in (bdir / 'baked').rglob('*'):
            if p.is_file() and not str(p.relative_to(bdir)).startswith(('baked/info/', 'baked/facets/')) and not (bk / 'bundle' / p.relative_to(bdir)).exists():
                p.unlink()
        for p in (bk / 'bundle').rglob('*'):
            if p.is_file():
                d = bdir / p.relative_to(bk / 'bundle'); d.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(p, d)
        for f in ('names.json', 'subfamilies.json'):
            if (bk / 'build' / f).exists():
                shutil.copy2(bk / 'build' / f, w / f)
    try:
        # 2. the records: names only
        cl = json.loads((bdir / 'clusters.json').read_text()); fa = json.loads((bdir / 'families.json').read_text()); sf = json.loads((bdir / 'subfamilies.json').read_text())
        C = {c['id']: c for c in N['clusters']}; F = {f['id']: f for f in N['families']}; S = {s['id']: s for s in N['subfamilies']}
        model = N['models']['regions']
        for c in cl:
            n = C[c['id']]
            if n['name'] != c['name'] or c.get('name_how') != 'vision':
                c['name_old'] = c.get('name_old') or c['name']
            c['name'] = n['name']; c['name_how'] = 'vision'; c['name_from'] = model
            if n.get('name_weak'):
                c['name_weak'] = 1
            else:
                c.pop('name_weak', None)
        for f in fa:
            f['name'] = F[f['id']]['name']
        for s in sf:
            s['name'] = S[s['id']]['name']
        (bdir / 'clusters.json').write_text(json.dumps(cl, separators=(',', ':'))); (bdir / 'families.json').write_text(json.dumps(fa, separators=(',', ':')))
        (bdir / 'subfamilies.json').write_text(json.dumps(sf, indent=1, ensure_ascii=False))
        man = json.loads((bdir / 'manifest.json').read_text()); man['names_note'] = cfg.sec('naming').get('note') or man.get('names_note')
        (bdir / 'manifest.json').write_text(json.dumps(man, indent=1))
        rd = bdir / 'README.md'                           # its second paragraph is the config's readme (writer.write_bundle)
        if rd.exists() and cfg.map.get('readme'):
            parts = rd.read_text().split('\n\n'); parts[1] = cfg.map['readme']; rd.write_text('\n\n'.join(parts))
        # the build's copies, so a rebuild of the bundle (step_bundle) writes the same names
        nm = json.loads((w / 'names.json').read_text())
        for c in cl:
            k = c['id']; nm['clusters'][k] = c['name']; nm['how'][k] = 'vision'; e = nm['extra'][k]
            e.update(name_from=model, name_old=c['name_old']) if 'name_old' in c else e.update(name_from=model)
            e.pop('name_weak', None)
            if c.get('name_weak'):
                e['name_weak'] = 1
        nm['families'] = [F[i]['name'] for i in range(len(nm['families']))]; nm['family_how'] = ['vision'] * len(nm['families'])
        nm['counts'] = {'vision': len(cl)}; nm['family_counts'] = {'vision': len(nm['families'])}
        (w / 'names.json').write_text(json.dumps(nm, indent=1, ensure_ascii=False))
        bsf = json.loads((w / 'subfamilies.json').read_text())
        for s in bsf:
            s['name'] = S[s['id']]['name']
        (w / 'subfamilies.json').write_text(json.dumps(bsf, indent=1, ensure_ascii=False))
        nf = cfg.sec('naming').get('names_file')
        if nf:
            HS.jdump(nf, dict(map=cfg.map['name'], bundle=bdir.name, clusters=[{k: c[k] for k in ('id', 'name', 'name_overlap', 'name_weak', 'name_how') if k in c} for c in cl],
                              families=[dict(id=f['id'], name=f['name']) for f in fa], subfamilies=[dict(id=s['id'], family=s['family'], name=s['name']) for s in sf]))
        # 3. bake (labels, startup, cluster records, fits; the rest of baked/ is rewritten the same) + .gz copies
        t = time.monotonic(); HS.step_bake(cfg, 'base'); log(f'apply: bake {time.monotonic() - t:.0f}s')
        for f in ('clusters.json', 'families.json'):
            assert gzip.decompress((bdir / (f + '.gz')).read_bytes()) == (bdir / f).read_bytes(), f
    except BaseException:
        restore(); raise
    # 4. checks: protected files unchanged; cluster records differ in name fields only
    after = protected(bdir, store_dir, a.workers); (out / 'checksums-after.json').write_text(json.dumps(after, indent=0))
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    new_cl = json.loads((bdir / 'clusters.json').read_text()); NAMEK = {'name', 'name_how', 'name_from', 'name_old', 'name_weak'}
    other = sum(1 for o, n in zip(old_cl, new_cl) if {k: v for k, v in o.items() if k not in NAMEK} != {k: v for k, v in n.items() if k not in NAMEK})
    rep = dict(protected_files=len(before), protected_changed=changed[:20], n_protected_changed=len(changed), cluster_records_other_fields_changed=other,
               names_changed=sum(1 for o, n in zip(old_cl, new_cl) if o['name'] != n['name']), weak=sum(1 for c in new_cl if c.get('name_weak')), seconds=round(time.monotonic() - t0, 1))
    (out / 'apply.json').write_text(json.dumps(rep, indent=1)); log('apply: ' + json.dumps(rep))
    if changed or other:
        raise SystemExit('apply check FAILED: protected files or other record fields changed (see apply.json); restore with backup/apply/restore.sh')


if __name__ == '__main__' and len(__import__('sys').argv) > 1 and __import__('sys').argv[1] in ('census', 'purge', 'regions', 'upper', 'final', 'review', 'apply'):
    ap = argparse.ArgumentParser(description='full run: placeholders, then names from pictures (plan-hexmap-vision-naming-20261203)')
    sp = ap.add_subparsers(dest='cmd', required=True)
    p = sp.add_parser('census'); p.add_argument('--bundle', required=True); p.add_argument('--out', required=True); p.add_argument('--workers', type=int, default=10)
    p.add_argument('--map-min', type=int, default=20); p.add_argument('--small-min', type=int, default=5); p.add_argument('--small-px', type=int, default=100)
    p.add_argument('--small-cells', type=int, default=3); p.add_argument('--spread-min', type=int, default=3); p.add_argument('--spread-cells', type=int, default=3)
    p.add_argument('--cell-min', type=int, default=0, help='plan rule (5) catches real duplicate photos; off'); p.add_argument('--montage', type=int, default=200)
    p = sp.add_parser('purge'); p.add_argument('--bundle', required=True); p.add_argument('--out', required=True); p.add_argument('--keep', default='', help='flagged hashes to keep (comma list)')
    p.add_argument('--workers', type=int, default=8); p.add_argument('--no-atlas', action='store_true')
    for cmd in ('regions', 'upper', 'final'):
        p = sp.add_parser(cmd); p.add_argument('--bundle', required=True); p.add_argument('--out', required=True)
        p.add_argument('--subject', required=True); p.add_argument('--hint', choices=['taxonomy', 'urls'], required=True)
        p.add_argument('--tax-keys', default='c,o,f,t'); p.add_argument('--cap-usd', type=float, required=True)
        p.add_argument('--parallel', type=int, default=8); p.add_argument('--limit', type=int, default=0)
        p.add_argument('--redo-dups', action='store_true', help='upper: undo the region and sub-family duplicate passes and run them again')
    p = sp.add_parser('apply'); p.add_argument('--bundle', required=True); p.add_argument('--out', required=True); p.add_argument('--config', required=True)
    p.add_argument('--workers', type=int, default=8)
    a = ap.parse_args(); globals()['cmd_' + a.cmd](a)
elif __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--bundle', required=True); ap.add_argument('--out', required=True); ap.add_argument('--families', default='all')
    ap.add_argument('--subject', default='pictures'); ap.add_argument('--hint', choices=['taxonomy', 'urls'], default='urls')
    ap.add_argument('--tax-keys', default='c,o,f,t', help='record fields for class, order, family, common name')
    ap.add_argument('--model', default='anthropic/claude-haiku-5.5'); ap.add_argument('--cap-usd', type=float, default=2.0)
    ap.add_argument('--images', type=int, default=16); ap.add_argument('--cells', type=int, default=40); ap.add_argument('--parallel', type=int, default=6)
    ap.add_argument('--dup-every', type=int, default=8, help='hash every n-th store shard to find placeholder pictures (0 = off)'); ap.add_argument('--dup-min', type=int, default=5)
    run(ap.parse_args())
