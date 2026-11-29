"""Dataset adapters for the text naming study: the worlds track's hierarchy plus text and row vectors.

  d = load('openalex' | 'wikipedia')
  d.h                 the hierarchy reader (pipeline/textworld/hier.py): levels fine -> sub -> top
  d.items(rows)       [{title, text}]  (OpenAlex: title only, text ''; Wikipedia: article title + cleaned passage)
  d.vectors(rows)     unit float32 row vectors (for the median-vector samples)
  d.label_shares(lv, k)   OpenAlex only: top topics / subfields / fields with shares, from the per-row labels
"""
import json, mmap, re, sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'textworld'))
import hier  # noqa: E402

NAMING = Path('/data2/hunt-lab/text/naming')
LEVELS = ('fine', 'sub', 'top')
PARENT = {'fine': 'sub', 'sub': 'top'}
CHILD = {'sub': 'fine', 'top': 'sub'}


def unit(x):
    x = np.asarray(x, np.float32); return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-9)


def held(rows):
    """The fixed held-out tenth of the rows: never shown to a namer, used only for the judge panel."""
    r = np.asarray(rows, np.int64); return ((r * 2654435761) >> 7) % 10 == 0


class Base:
    def __init__(self, name):
        self.name = name; self.h = hier.Hierarchy(name); self.k = {lv: len(self.h.size[lv]) for lv in LEVELS}
        self.parent = {lv: np.asarray(self.h.parent[lv]) for lv in PARENT}
        g = self.h.dir / 'global_mean.f32.npy'; self.gmean = np.load(g) if g.exists() else None

    def mean(self, lv):
        """Node mean directions, centred on the dataset mean (so 'nearest' is about content, not the shared cone)."""
        m = self.h.mean(lv)
        if self.gmean is not None and not self.h.meta.get('centred'): m = m - self.gmean[None]
        return unit(m)

    def subtree(self, tops):
        """Node ids at every level under the given top containers."""
        subs = np.concatenate([self.h.children('top', t) for t in tops]); fines = np.concatenate([self.h.children('sub', s) for s in subs])
        return dict(top=np.asarray(tops, np.int64), sub=subs.astype(np.int64), fine=fines.astype(np.int64))

    def label_shares(self, lv, k, rows=None):
        return None


class OpenAlex(Base):
    unit_word = 'paper titles'; item_word = 'paper title'; corpus = 'a map of 18 million scholarly works (OpenAlex)'

    def __init__(self):
        super().__init__('openalex')
        import pyarrow as pa
        self.t = pa.ipc.open_file(pa.memory_map(str(NAMING / 'openalex' / 'titles.arrow'))).read_all()['title']
        R = Path('/data2/latent-basemap-research'); self.store_rows = np.load(R / 'ruler-20261109/i/q19/rows.i64.npy')
        self.store = np.load('/data/openalex-denseon/20261012T073823Z/candidate-pool/embeddings.f16.npy', mmap_mode='r'); self.store._mmap.madvise(mmap.MADV_RANDOM)
        self.lab = np.load(R / 'openalex-search-20261122/s3/labels.npz'); self.labnames = json.loads((R / 'openalex-search-20261122/s3/label-names.json').read_text())
        self._lab = {}

    def items(self, rows):
        import pyarrow as pa
        tl = self.t.take(pa.array(np.asarray(rows, np.int64))).to_pylist()
        return [dict(title=re.sub(r'\s+', ' ', x or '').strip(), text='') for x in tl]

    def vectors(self, rows):
        rows = np.asarray(rows, np.int64); sr = self.store_rows[rows]; o = np.argsort(sr); out = np.empty((len(rows), self.store.shape[1]), np.float32)
        out[o] = np.asarray(self.store[sr[o]], np.float32); return unit(out)

    def label_shares(self, lv, k, rows=None, top=4):
        rows = self.h.rows(lv, k) if rows is None else rows
        if len(rows) > 20000: rows = np.random.default_rng(0).choice(rows, 20000, replace=False)
        rows = np.sort(rows); out = {}
        for nm in ('field', 'subfield', 'topic'):
            if nm not in self._lab: self._lab[nm] = np.asarray(self.lab[nm])
            l = self._lab[nm][rows]; l = l[l > 0]
            if not len(l): out[nm] = []; continue
            c = np.bincount(l); o = np.argsort(-c)[:top]
            out[nm] = [[self.labnames[nm][j], round(float(c[j] / len(l)), 3)] for j in o if c[j] > 0]
        return out


def clean_wordpiece(s):
    """Lower-cased WordPiece output -> readable text: drop [CLS]/[SEP], join ## pieces, tidy spaces around punctuation."""
    s = re.sub(r'\[(CLS|SEP|PAD|UNK)\]', ' ', s or ''); s = re.sub(r'\s+##', '', s); s = re.sub(r'\s+', ' ', s).strip()
    s = re.sub(r"\s+([,.;:!?%)\]'])", r'\1', s); s = re.sub(r"([(\[$'])\s+", r'\1', s); s = re.sub(r'\s+-\s+', '-', s); s = re.sub(r"(\w)' s\b", r"\1's", s)
    return s


class Wikipedia(Base):
    """The worlds track's 4,000,000-passage sample: text through its RowText reader, vectors from its work file (sample row order)."""
    def __init__(self):
        super().__init__('wikipedia')
        import rowtext
        self.rt = rowtext.RowText('wikipedia'); self.X = np.load(hier.ROOT / 'wikipedia' / 'work' / 'X.f16.npy', mmap_mode='r'); self.X._mmap.madvise(mmap.MADV_RANDOM)
        assert len(self.X) == len(self.h.fine), (len(self.X), len(self.h.fine))

    def items(self, rows):
        rows = np.asarray(rows, np.int64); tt = self.rt.title(rows); pp = self.rt.passage(rows)
        return [dict(title=t or '', text=clean_wordpiece(p) if ('##' in p or p.startswith('[CLS]')) else p) for t, p in zip(tt, pp)]

    def label_shares(self, lv, k, rows=None, top=5):
        """The Wikipedia stand-in for labels: the articles that hold most of the node's passages (held-out rows left out)."""
        rows = self.h.rows(lv, k) if rows is None else rows; rows = rows[~held(rows)]
        if len(rows) > 20000: rows = np.random.default_rng(0).choice(rows, 20000, replace=False)
        if not len(rows): return dict(article=[])
        a, c = np.unique(self.rt.article(np.sort(rows)), return_counts=True); o = np.argsort(-c)[:top]
        return dict(article=[[t, round(float(c[j] / len(rows)), 3)] for t, j in zip(self.rt.titles.get(a[o]), o)], articles=int(len(a)))

    def vectors(self, rows):
        rows = np.asarray(rows, np.int64); o = np.argsort(rows); out = np.empty((len(rows), self.X.shape[1]), np.float32); out[o] = np.asarray(self.X[rows[o]], np.float32); out = unit(out)
        if self.gmean is not None and not self.h.meta.get('centred') and not self.h.meta.get('work_vectors_centred'): out = unit(out - self.gmean[None])
        return out


def load(name):
    return OpenAlex() if name == 'openalex' else Wikipedia()


def show(it, n=220):
    """One item as a prompt line."""
    if it.get('text'): return f"{it['title']}: {it['text'][:n]}"
    return it['title'][:n]
