"""Text tiles builder (format `texttiles-1`, described in experiments/text-lab/pack/README.md).

    python pipeline/textpack/build.py --dataset openalex  --hierarchy <dir> --out <dir> [--tops 3,17,40 | --all] [--names names.json]
    python pipeline/textpack/build.py --dataset wikipedia --hierarchy <dir> --out <dir> --all
    python pipeline/textpack/build.py --dataset wikipedia --passages --out <dir>      # the passage store (once, no hierarchy needed)

<hierarchy dir> is the worlds track layout (fine -> sub -> top, see HIERARCHY-SCHEMA.md in the worlds root, `worlds` in configs/text.toml).
--names: optional {"top": [...], "sub": [...], "fine": [...], "top_icon": [...], "sub_icon": [...], "fine_icon": [...]}
(any subset; missing levels fall back to label-made names). CPU only; one process per container, 8 at a time.
"""
import argparse, gzip, json, os, struct, sys, time
from collections import Counter
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
from common import *

PREVIEW_CHARS, PREVIEW_LINES, SNIPPET_CHARS, PASSAGE_BLOCK = 60, 3, 90, 16
u16 = lambda a: np.asarray(a, '<u2').tobytes(); u32 = lambda a: np.asarray(a, '<u4').tobytes(); u8 = lambda a: np.asarray(a, np.uint8).tobytes()


# ---------------------------------------------------------------- payloads (before compression)
def cells_table(cells):
    """block 0 of a preview pack: everything needed to draw every cell of the container with its name."""
    n = len(cells)
    return (struct.pack('<I', n) + u32([c['tt'] for c in cells]) + u32([c['rc'] for c in cells]) + u16([min(c['n'], 65535) for c in cells])
            + u16([c['icon'] for c in cells]) + u16([c['sub'] for c in cells]) + '\n'.join(c['name'] for c in cells).encode())


def preview_payload(cells):
    """block 1+s of a preview pack: up to PREVIEW_LINES lines per cell of sub-container s."""
    return u8([len(c['preview']) for c in cells]) + '\n'.join(l for c in cells for l in c['preview']).encode()


def titles_payload(c):
    """one cell of a titles pack"""
    if 'snips' in c:   # passages: the article title is written on every passage (measured: a per-cell title table + index is larger after deflate, 9.8 against 8.4 B per passage)
        return struct.pack('<HH', c['n'], 0) + u32(c['rows']) + u16(np.minimum(c['chunk'], 65535)) + '\n'.join([c['arts'][i] for i in c['art_ix']] + c['snips']).encode()
    pal = c['pal']; w = u8 if len(pal) <= 256 else u16
    return struct.pack('<HH', c['n'], len(pal)) + u16(pal) + w(c['pal_ix']) + u8(c['year8']) + '\n'.join(c['titles']).encode()


def records_payload(c):
    return u8(c['types']) + '\n'.join(c['dois']).encode()


# ---------------------------------------------------------------- worlds
class OpenAlexWorld:
    kind = 'titles'

    def __init__(self, h, oa=None, names=None):
        self.h = h; self.oa = oa or OpenAlex(None if h.meta.get('rows', '').startswith('index into') or h.n == 18273675 else np.arange(24_260_000)); self.names = names or {}
        self.tn = self.oa.vocab['topic']['names']; self.sn = self.oa.vocab['subfield']['names']

    def cell(self, c):
        o = self.oa; rows = self.h.rows(c); st = o.store(rows); titles = o.titles(rows); topic = np.asarray(o.topic[st]).astype(np.int64); year = np.asarray(o.year[st]).astype(np.int64)
        pal, ix = np.unique(topic, return_inverse=True); cnt = np.bincount(ix); maj = int(pal[cnt.argmax()])
        name = self.names['fine'][c] if 'fine' in self.names else self.tn[maj]
        icon = self.names['fine_icon'][c] if 'fine_icon' in self.names else int(np.bincount(np.asarray(o.subfield[st])).argmax())
        cand = []; pos = {int(r): i for i, r in enumerate(rows)} if self.h.sample is not None else {}
        first = [pos[int(r)] for r in (self.h.sample[c] if self.h.sample is not None else []) if int(r) in pos]   # the bundle's rows nearest the cell's centre come first
        for i in np.r_[np.array(first, np.int64), np.flatnonzero(topic == maj), np.flatnonzero(topic != maj)]:
            if not titles[i]: continue
            s, how = shorten(titles[i], PREVIEW_CHARS)
            if any(s == x for _, x in cand): continue
            cand.append((how == 'cut' and len(cand) >= len(first), s))
            if sum(1 for k, _ in cand if not k) >= PREVIEW_LINES: break
        prev = [s for _, s in sorted(cand, key=lambda x: x[0])][:PREVIEW_LINES]
        return dict(n=len(rows), name=name, icon=icon, preview=prev, titles=titles, pal=pal, pal_ix=ix, year8=np.where((year > 1850) & (year < 2106), year - 1850, 0),
                    types=np.asarray(o.type[st]), dois=o.dois(rows))

    def level_names(self):
        h = self.h; o = self.oa; out = {}
        for lv, k, start in (('top', h.kt, np.load(h.dir / 'top.start.i64.npy')), ('sub', h.ks, np.load(h.dir / 'sub.start.i64.npy'))):
            if lv in self.names: out[lv] = self.names[lv]; out[lv + '_icon'] = self.names.get(lv + '_icon', [0] * k); continue
            given = h.meta.get(lv + '_names'); nm = []; ic = []
            for j in range(k):
                r = np.asarray(h.order[start[j]:start[j + 1]]); r = r[:: max(1, len(r) // 4000)]; sf = np.bincount(np.asarray(o.subfield[o.store(r)]), minlength=len(self.sn)); top2 = np.argsort(-sf)[:2]
                nm.append(self.sn[top2[0]] if sf[top2[0]] >= 0.5 * sf.sum() or sf[top2[1]] < 0.15 * sf.sum() else f'{self.sn[top2[0]]} / {self.sn[top2[1]]}'); ic.append(int(top2[0]))
                if given and len(given) == k and given[j]: nm[-1] = given[j]
            out[lv] = nm; out[lv + '_icon'] = ic
        return out

    def labels(self):
        v = self.oa.vocab; return dict(topic=v['topic']['names'], subfield=v['subfield']['names'], field=v['field']['names'], topic_subfield=v['topic_to_subfield'], subfield_field=v['subfield_to_field'],
                                       type=self.oa.type_names, link='https://doi.org/{doi}')


class Wiki:
    """Original-case passages (pipeline/textpack/prep_wikipedia.py). Global row = the chunk parquet / embedding row."""
    def __init__(self):
        d = PACK / 'src/wikipedia'; self.sh = []
        for i in range(41):
            p = d / f'{i:02d}'; ld = lambda n: np.load(p / n, mmap_mode='r')
            self.sh.append(dict(seg=Blob(p / 'seg.utf8.bin', p / 'seg.off.u64.npy'), tail=ld('tail.u16.npy'), art=ld('art.u32.npy'), astart=ld('art.start.u32.npy'), title=Blob(p / 'art.title.utf8.bin', p / 'art.title.off.u32.npy')))
        self.base = np.r_[0, np.cumsum([len(s['tail']) for s in self.sh])]

    def loc(self, row): s = int(np.searchsorted(self.base, row, side='right') - 1); return self.sh[s], int(row - self.base[s])
    def title(self, row): s, i = self.loc(row); return s['title'].get(int(s['art'][i]))
    def chunk(self, row): s, i = self.loc(row); return i - int(s['astart'][int(s['art'][i])])
    def passage(self, row):
        s, i = self.loc(row); t = s['seg'].get(i); tl = int(s['tail'][i])
        return t + (s['seg'].get(i + 1).encode('utf-16-le')[:2 * tl].decode('utf-16-le', 'ignore') if tl else '')


def snippet(p, limit=SNIPPET_CHARS):
    p = ' '.join(p.split()); return plain_cut(p, limit)


class WikipediaWorld:
    kind = 'passages'

    def __init__(self, h, names=None):
        self.h = h; self.w = Wiki(); self.names = names or {}   # hierarchy rows may be a sample: rows.global.i64.npy maps them to global passage rows
        g = h.meta.get('global_rows') or (str(h.dir / 'rows.global.i64.npy') if (h.dir / 'rows.global.i64.npy').exists() else None); self.g = np.load(g) if g else None

    def cell(self, c):
        w = self.w; rows = self.h.rows(c).astype(np.int64); rows = rows if self.g is None else self.g[rows]; titles = [w.title(r) for r in rows]; cnt = Counter(titles); arts = [t for t, _ in cnt.most_common()]; ix = {t: i for i, t in enumerate(arts)}
        name = self.names['fine'][c] if 'fine' in self.names else arts[0]
        icon = self.names['fine_icon'][c] if 'fine_icon' in self.names else 0
        return dict(n=len(rows), name=name, icon=icon, preview=[plain_cut(t, PREVIEW_CHARS) for t in arts[:PREVIEW_LINES]], rows=rows, arts=arts, art_ix=[ix[t] for t in titles],
                    chunk=np.array([w.chunk(r) for r in rows]), snips=[snippet(w.passage(r)) for r in rows])

    def level_names(self):
        h = self.h; out = {}
        for lv, k, start in (('top', h.kt, np.load(h.dir / 'top.start.i64.npy')), ('sub', h.ks, np.load(h.dir / 'sub.start.i64.npy'))):
            if lv in self.names: out[lv] = self.names[lv]; out[lv + '_icon'] = self.names.get(lv + '_icon', [0] * k); continue
            nm = []; given = h.meta.get(lv + '_names')
            for j in range(k):
                if given and len(given) == k and given[j]: nm.append(given[j]); continue
                r = np.asarray(h.order[start[j]:start[j + 1]]); r = r[:: max(1, len(r) // 300)]; r = r if self.g is None else self.g[r]; nm.append(Counter(self.w.title(x) for x in r).most_common(1)[0][0])
            out[lv] = nm; out[lv + '_icon'] = [0] * k
        return out

    def labels(self): return dict(link='https://en.wikipedia.org/wiki/{title_}', passage_block=PASSAGE_BLOCK, shard_rows=self.w.base.tolist())


# ---------------------------------------------------------------- writers
WORLD = None


def build_top(top):
    """writes c/<top>.pv .tt .rc; returns the manifest row"""
    h = WORLD.h; out = OUT / 'c'; subs = list(h.subs(top)); cells = []; tt = bytearray(); rc = bytearray(); pv_blocks = []; raw = dict(pv=0, tt=0, rc=0)
    for si, s in enumerate(subs):
        sc = []
        for c in h.cells(s):
            info = WORLD.cell(c); p = titles_payload(info); b = deflate_raw(p); tt += b; raw['tt'] += len(p); rl = 0
            if WORLD.kind == 'titles': p = records_payload(info); b2 = deflate_raw(p); rc += b2; rl = len(b2); raw['rc'] += len(p)
            sc.append(dict(n=info['n'], name=info['name'].replace('\n', ' '), icon=info['icon'], sub=si, tt=len(b), rc=rl, preview=info['preview']))
        p = preview_payload(sc); pv_blocks.append(deflate_raw(p)); raw['pv'] += len(p); cells += sc
    p = cells_table(cells); b0 = deflate_raw(p); raw['pv'] += len(p); blocks = [b0] + pv_blocks; head = 8 + 4 * (len(blocks) + 1)
    offs = np.r_[0, np.cumsum([len(b) for b in blocks])] + head
    (out / f'{top}.pv').write_bytes(b'TXP1' + struct.pack('<I', len(blocks)) + u32(offs) + b''.join(blocks)); (out / f'{top}.tt').write_bytes(bytes(tt))
    if WORLD.kind == 'titles': (out / f'{top}.rc').write_bytes(bytes(rc))
    return dict(top=top, items=int(sum(c['n'] for c in cells)), subs=len(subs), cells=len(cells), head=int(offs[1]), pv=int(offs[-1]), tt=len(tt), rc=len(rc), raw=raw)


def build_passages(shard):
    """p/NN.seg: blocks of PASSAGE_BLOCK consecutive passages (article order), each deflate-raw; p/NN.idx: u32 offsets, uncompressed (read by range)."""
    w = WORLD_W.sh[shard]; n = len(w['tail']); out = OUT / 'p'; blob = bytearray(); offs = [0]; raw = 0; first = np.zeros(n, np.uint8); first[np.asarray(w['astart'][:-1])[np.asarray(w['astart'][:-1]) < n]] = 1
    seg = w['seg']; tail = np.asarray(w['tail'])
    for a in range(0, n, PASSAGE_BLOCK):
        e = min(a + PASSAGE_BLOCK, n); k = e - a
        p = struct.pack('<H', k) + u16(tail[a:e]) + u8(first[a:e]) + b'\0'.join(bytes(seg.b[int(seg.o[i]):int(seg.o[i + 1])]) for i in range(a, e))
        raw += len(p); blob += deflate_raw(p); offs.append(len(blob))
    (out / f'{shard:02d}.seg').write_bytes(bytes(blob)); (out / f'{shard:02d}.idx').write_bytes(u32(offs))
    return dict(shard=shard, rows=n, blocks=len(offs) - 1, seg=len(blob), idx=4 * len(offs), raw=raw)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--dataset', required=True); ap.add_argument('--hierarchy'); ap.add_argument('--out', required=True); ap.add_argument('--tops'); ap.add_argument('--all', action='store_true')
    ap.add_argument('--names'); ap.add_argument('--passages', action='store_true'); ap.add_argument('--procs', type=int, default=8); a = ap.parse_args()
    from multiprocessing import Pool
    OUT = Path(a.out); t0 = time.time()
    if a.passages:
        (OUT / 'p').mkdir(parents=True, exist_ok=True); WORLD_W = Wiki()
        with Pool(a.procs) as pool: rows = pool.map(build_passages, range(41), chunksize=1)
        (OUT / 'p/passages.json').write_text(json.dumps(dict(block=PASSAGE_BLOCK, shards=rows, seconds=round(time.time() - t0)), indent=1)); print(json.dumps(dict(seg=sum(r['seg'] for r in rows), idx=sum(r['idx'] for r in rows), raw=sum(r['raw'] for r in rows), rows=sum(r['rows'] for r in rows))))
        sys.exit()
    (OUT / 'c').mkdir(parents=True, exist_ok=True); h = Hier(a.hierarchy)
    if a.dataset == 'wikipedia' and not (OUT / 'p').exists() and (OUT.parent / 'wikipedia-passages/p').exists(): (OUT / 'p').symlink_to('../wikipedia-passages/p')   # one passage store for every Wikipedia world
    names = json.loads(Path(a.names).read_text()) if a.names else None
    WORLD = OpenAlexWorld(h, names=names) if a.dataset == 'openalex' else WikipediaWorld(h, names=names)
    tops = list(range(h.kt)) if a.all else [int(x) for x in a.tops.split(',')]
    with Pool(a.procs) as pool: built = {r['top']: r for r in pool.imap_unordered(build_top, tops, chunksize=1)}
    ln = WORLD.level_names(); tsz = np.load(h.dir / 'top.size.i64.npy'); ssz = np.load(h.dir / 'sub.size.i64.npy')
    man = dict(format='texttiles-1', dataset=a.dataset, kind=WORLD.kind, codec='deflate-raw', items=int(h.n), hierarchy=str(h.dir), built=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
               preview=dict(lines=PREVIEW_LINES, chars=PREVIEW_CHARS), counts=dict(top=h.kt, sub=h.ks, cell=h.kf),
               tops=dict(name=ln['top'], icon=ln['top_icon'], items=tsz.tolist(), sub_start=h.top_cs.tolist(),
                         **{k: [built[t][k] if t in built else None for t in range(h.kt)] for k in ('cells', 'head', 'pv', 'tt', 'rc')}),
               subs=dict(name=ln['sub'], icon=ln['sub_icon'], items=ssz.tolist()))
    js = json.dumps(man, separators=(',', ':'), ensure_ascii=False).encode(); (OUT / 'manifest.json').write_bytes(js); (OUT / 'manifest.json.gz').write_bytes(gzip.compress(js, 9))
    lb = json.dumps(WORLD.labels(), separators=(',', ':'), ensure_ascii=False).encode(); (OUT / 'labels.json').write_bytes(lb); (OUT / 'labels.json.gz').write_bytes(gzip.compress(lb, 9))
    tot = {k: sum(r[k] for r in built.values()) for k in ('items', 'cells', 'pv', 'head', 'tt', 'rc')}; tot['raw'] = {k: sum(r['raw'][k] for r in built.values()) for k in ('pv', 'tt', 'rc')}
    tot.update(manifest=len(js), manifest_gz=len(gzip.compress(js, 9)), labels=len(lb), labels_gz=len(gzip.compress(lb, 9)), tops_built=len(built), seconds=round(time.time() - t0))
    (OUT / 'build.json').write_text(json.dumps(dict(totals=tot, tops=sorted(built.values(), key=lambda r: r['top'])), indent=1)); print(json.dumps(tot))
