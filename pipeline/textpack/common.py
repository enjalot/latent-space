"""Shared pieces of the pack track: hierarchy reader, text sources, title cleaning / shortening, block encoders.

Hierarchy layout is the worlds track's (pipeline/textworld/hier.py): levels fine -> sub -> top, `rows.order` sorted so
every node at every level is one contiguous run. A "cell" here is a `fine` node.
"""
import html, json, re, struct, sys, zlib
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = SETTINGS = textsettings.load()              # SETTINGS for scripts that use the name S for something else

PACK = S.pack                                  # every machine path: configs/text.toml (pipeline/textsettings.py)
OA_TREE = f'{S.openalex_search}/'
OA24 = f'{S.openalex24}/'


class Hier:
    def __init__(self, d):
        self.dir = d = Path(d); ld = lambda n: np.load(d / n, mmap_mode='r')
        self.meta = json.loads((d / 'meta.json').read_text())
        self.order = ld('rows.order.i32.npy'); self.fstart = np.asarray(ld('fine.start.i64.npy')); self.fparent = np.asarray(ld('fine.parent.i32.npy'))
        self.sparent = np.asarray(ld('sub.parent.i32.npy')); self.sub_cs = np.asarray(ld('sub.child_start.i32.npy')); self.top_cs = np.asarray(ld('top.child_start.i32.npy'))
        self.kf, self.ks, self.kt = len(self.fparent), len(self.sparent), len(self.top_cs) - 1; self.n = len(self.order)
        self.sample = np.load(d / 'fine.sample.i32.npy') if (d / 'fine.sample.i32.npy').exists() else None   # rows nearest each cell's centre (worlds bundles)

    def subs(self, top): return range(int(self.top_cs[top]), int(self.top_cs[top + 1]))
    def cells(self, sub): return range(int(self.sub_cs[sub]), int(self.sub_cs[sub + 1]))
    def top_cells(self, top): return range(int(self.sub_cs[self.top_cs[top]]), int(self.sub_cs[self.top_cs[top + 1]]))
    def rows(self, cell): return np.asarray(self.order[self.fstart[cell]:self.fstart[cell + 1]])


class Blob:
    def __init__(self, bin_path, off_path):
        self.b = np.memmap(bin_path, dtype=np.uint8, mode='r'); self.o = np.load(off_path, mmap_mode='r')

    def get(self, i): return bytes(self.b[int(self.o[i]):int(self.o[i + 1])]).decode('utf-8', 'replace')
    def many(self, idx): return [self.get(int(i)) for i in idx]


_TAG = re.compile(r'</?[a-zA-Z][^<>]{0,40}>'); _WS = re.compile(r'\s+')


def clean_title(t):
    """Display form kept in the tiles: tags and entities removed, white space collapsed (so \\n can separate titles)."""
    if '<' in t: t = _TAG.sub('', t)
    if '&' in t: t = html.unescape(t)
    return _WS.sub(' ', t).strip()


class OpenAlex:
    """rowmap: hierarchy row id -> candidate-pool store row (identity if the hierarchy already uses store rows)."""
    def __init__(self, rowmap=None):
        self.map = np.load(OA_TREE + 's0/chain/rows.i64.npy') if rowmap is None else rowmap
        self.t = Blob(OA24 + 'titles.utf8.bin', OA24 + 'titles.offsets.u64.npy'); self.d = Blob(PACK / 'src/openalex/doi.utf8.bin', PACK / 'src/openalex/doi.offsets.u64.npy')
        ld = lambda n: np.load(OA24 + n, mmap_mode='r'); self.year = ld('year.i16.npy'); self.topic = ld('topic.u16.npy'); self.subfield = ld('subfield.u16.npy'); self.field = ld('field.u8.npy')
        self.type = np.load(PACK / 'src/openalex/type.u8.npy', mmap_mode='r'); self.vocab = json.load(open(OA24 + 'label_vocab.json')); self.type_names = json.loads((PACK / 'src/openalex/type_names.json').read_text())

    def store(self, rows): return self.map[np.asarray(rows)]
    def titles(self, rows): return [clean_title(x) for x in self.t.many(self.store(rows))]
    def dois(self, rows): return [x.replace('https://doi.org/', '') for x in self.d.many(self.store(rows))]


# ---------------------------------------------------------------- shortening for previews
_SPLIT = re.compile(r'(: | - | – | — |\? |\. |; | \| )')
_LEAD = re.compile(r'^(the|a|an) ', re.I)
_BOILER_LEAD = re.compile(r'^((a |an |the )?(study|studies|analysis|investigation|research|review|survey|note|notes|report|remarks|observations|comment|comments|commentary|essay|inquiry|discussion|overview|introduction|approach|contribution)s? (of|on|into|to|upon|about|regarding) (the )?|(on|towards|toward) (the |a |an )?|(book reviews?|review|editorial|erratum|corrigendum|correction|abstract|letter to the editor|reply|response|commentary)\s*[:.\-–]\s*|\[[^\]]{0,40}\]\s*)', re.I)
_BOILER_TAIL = re.compile(r'(\s*[\(\[][^\)\]]{0,60}[\)\]]|\s*[:,\-–—]?\s*(a |an )?(case study|case report|systematic review( and meta-analysis)?|meta-analysis|literature review|review( of the literature)?|randomi[sz]ed controlled trial|pilot study|cross-sectional study|cohort study|comparative study|preliminary (study|report|results)|an overview|book review|\(book review\))|[\.\s]+)$', re.I)


def cap(s): return s[:1].upper() + s[1:] if s else s


def shorten(t, limit):
    """Returns (text, how): how = whole | subtitle | boiler | cut. Only `cut` ends in an ellipsis."""
    t = t.rstrip(' .')
    if len(t) <= limit: return t, 'whole'
    parts = _SPLIT.split(t)
    if len(parts) > 1:
        head = parts[0] + ('?' if parts[1].startswith('?') else '')
        if 12 <= len(head) <= limit: return head, 'subtitle'
        if len(head) > limit: t2 = head
        else: t2 = t
    else: t2 = t
    prev = None
    while prev != t2:
        prev = t2; t2 = _BOILER_TAIL.sub('', t2); m = _BOILER_LEAD.match(t2)
        if m and len(t2) - m.end() >= 12: t2 = t2[m.end():]
        m = _LEAD.match(t2)
        if m and len(t2) - m.end() >= 12: t2 = t2[m.end():]
    if 0 < len(t2) <= limit: return cap(t2), 'boiler'
    return plain_cut(cap(t2) if len(t2) >= 12 else t, limit), 'cut'


def plain_cut(t, limit):
    if len(t) <= limit: return t
    c = t[:limit - 1]; sp = c.rfind(' ')
    if sp >= limit * 0.6: c = c[:sp]
    return c.rstrip(' ,;:-–(') + '…'


# ---------------------------------------------------------------- block encoders (experiment arms)
def varint(n):
    out = bytearray()
    while True:
        b = n & 0x7f; n >>= 7
        if n: out.append(b | 0x80)
        else: out.append(b); return bytes(out)


def enc_nl(ts): return '\n'.join(ts).encode()
def enc_off32(ts):
    e = [t.encode() for t in ts]; return np.r_[0, np.cumsum([len(x) for x in e])].astype('<u4').tobytes() + b''.join(e)
def enc_len16(ts):
    e = [t.encode() for t in ts]; return np.asarray([min(len(x), 65535) for x in e], '<u2').tobytes() + b''.join(e)
def enc_lp(ts): return b''.join(varint(len(x)) + x for x in (t.encode() for t in ts))
def enc_sorted(ts): return enc_nl(sorted(ts))
def enc_front(ts):
    out = bytearray(); prev = b''
    for x in sorted(t.encode() for t in ts):
        k = 0; m = min(len(x), len(prev), 255)
        while k < m and x[k] == prev[k]: k += 1
        out += varint(k) + varint(len(x) - k) + x[k:]; prev = x
    return bytes(out)
def enc_dict(ts):
    """per-tile word dictionary (most frequent first) + varint ids, 0 ends a title"""
    from collections import Counter
    toks = [t.split(' ') for t in ts]; c = Counter(w for tk in toks for w in tk); words = [w for w, _ in c.most_common()]; ix = {w: i + 1 for i, w in enumerate(words)}
    return varint(len(words)) + '\n'.join(words).encode() + b'\n' + b''.join(b''.join(varint(ix[w]) for w in tk) + b'\0' for tk in toks)
def make_enc_global(vocab):
    ix = {w: i + 1 for i, w in enumerate(vocab)}
    def enc(ts):
        out = bytearray()
        for t in ts:
            for w in t.split(' '):
                i = ix.get(w)
                if i: out += struct.pack('<H', i)
                else: b = w.encode()[:255]; out += b'\xff\xff' + bytes([len(b)]) + b
            out += b'\0\0'
        return bytes(out)
    return enc


def deflate_raw(b, level=9, zdict=None):
    c = zlib.compressobj(level, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, *([zdict] if zdict else [])); return c.compress(b) + c.flush()
