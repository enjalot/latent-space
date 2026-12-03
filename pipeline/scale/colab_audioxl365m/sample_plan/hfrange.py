"""Ranged-read helper for laion/laion-audio-xl parquets on huggingface.co (token sent only to huggingface.co).
Reads parquet footers and selected column chunks by HTTP range; never downloads whole files or audio columns."""
from __future__ import annotations
import io, json, struct, time
from pathlib import Path
import urllib.request, urllib.error, urllib.parse
import pyarrow.parquet as pq

REPO = 'laion/laion-audio-xl'
MANIFEST = Path('/data2/hunt-lab/hexmap/build/audioxl365m/manifest.json')
BYTES = [0]
REQS = [0]
UA = 'hexmap-audit/0.1'


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _tok():
    return (Path.home() / '.cache/huggingface/token').read_text().strip()


def rev():
    return json.loads(MANIFEST.read_text())['aud_revision']


def file_url(rp):
    return f'https://huggingface.co/datasets/{REPO}/resolve/{rev()}/{rp}'


def resolve(rp):
    """HEAD on huggingface.co with the token; follow the redirect by hand WITHOUT the token."""
    for att in range(5):
        try:
            req = urllib.request.Request(file_url(rp), method='HEAD', headers={'Authorization': f'Bearer {_tok()}', 'User-Agent': UA})
            try:
                r = _OPENER.open(req, timeout=60); loc = None; hdr = r.headers
            except urllib.error.HTTPError as e:
                if e.code not in (301, 302, 303, 307, 308):
                    raise
                loc = e.headers['Location']; hdr = e.headers
            REQS[0] += 1
            if loc is None:
                return file_url(rp), int(hdr['Content-Length']), True
            if loc.startswith('/'):
                loc = 'https://huggingface.co' + loc
            size = hdr.get('X-Linked-Size') or hdr.get('Content-Length')
            if not size or int(size) == 0:
                r2 = urllib.request.urlopen(urllib.request.Request(loc, method='HEAD', headers={'User-Agent': UA}), timeout=60)
                REQS[0] += 1; size = r2.headers['Content-Length']
            auth = urllib.parse.urlparse(loc).hostname.endswith('huggingface.co')
            return loc, int(size), auth
        except Exception as ex:
            err = ex
            time.sleep(2 + att * 3)
    raise RuntimeError(rp)


def get_range(url, a, b, auth=False):
    """bytes [a, b). The token is attached only when the host is huggingface.co."""
    host = urllib.parse.urlparse(url).hostname or ''
    for att in range(6):
        try:
            h = {'Range': f'bytes={a}-{b-1}', 'User-Agent': UA}
            if host == 'huggingface.co' or host.endswith('.huggingface.co'):
                h['Authorization'] = f'Bearer {_tok()}'
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=120) as r:
                d = r.read()
            REQS[0] += 1
            if len(d) == b - a:
                BYTES[0] += len(d)
                return d
        except Exception:
            pass
        time.sleep(2 + att * 3)
    raise RuntimeError(f'range {url[:80]} {a}-{b}')


class RangeFile(io.RawIOBase):
    def __init__(self, url, size):
        self.url, self.size, self.pos, self.spans = url, size, 0, []
    def readable(self): return True
    def seekable(self): return True
    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else (self.pos + off if whence == 1 else self.size + off)
        return self.pos
    def tell(self): return self.pos
    def add_spans(self, ranges, gap=64 * 1024):
        rs = sorted(ranges)
        if not rs: return
        m = [list(rs[0])]
        for a, b in rs[1:]:
            if a <= m[-1][1] + gap: m[-1][1] = max(m[-1][1], b)
            else: m.append([a, b])
        import concurrent.futures as _cf
        with _cf.ThreadPoolExecutor(min(8, len(m))) as px:
            datas = list(px.map(lambda ab: get_range(self.url, ab[0], ab[1]), m))
        for (a, b), d in zip(m, datas):
            self.spans.append((a, b, d))
    def readinto(self, buf):
        n = len(buf)
        if n == 0 or self.pos >= self.size: return 0
        end = min(self.size, self.pos + n)
        for a, e, d in self.spans:
            if a <= self.pos < e:  # short read inside a prefetched span (BufferedReader asks for 64 KiB blocks)
                stop = min(end, e)
                c = d[self.pos - a:stop - a]; buf[:len(c)] = c; self.pos += len(c); return len(c)
        d = get_range(self.url, self.pos, end); buf[:len(d)] = d; self.pos += len(d); return len(d)


def open_pf(rp):
    url, size, _ = resolve(rp)
    tail = min(size, 1 << 20)
    tb = get_range(url, size - tail, size)
    flen = struct.unpack('<I', tb[-8:-4])[0]
    if flen + 8 > tail:
        tail = flen + 8
        tb = get_range(url, size - tail, size)
    rf = RangeFile(url, size)
    rf.spans.append((size - tail, size, tb))
    pf = pq.ParquetFile(io.BufferedReader(rf, buffer_size=1 << 16))
    return pf, rf


def read_cols(rp, cols, row_groups=None):
    pf, rf = open_pf(rp)
    md = pf.metadata
    cs = set(cols)
    rgs = range(md.num_row_groups) if row_groups is None else row_groups
    ranges = []
    for g in rgs:
        rg = md.row_group(g)
        for ci in range(rg.num_columns):
            c = rg.column(ci)
            if c.path_in_schema.split('.')[0] in cs:
                off = c.dictionary_page_offset if (c.has_dictionary_page and c.dictionary_page_offset) else c.data_page_offset
                ranges.append((off, off + c.total_compressed_size))
    rf.add_spans(ranges)
    if row_groups is None:
        return pf.read(columns=cols)
    return pf.read_row_groups(list(row_groups), columns=cols)
