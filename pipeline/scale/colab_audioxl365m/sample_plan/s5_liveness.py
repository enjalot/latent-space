"""Stage 5: small liveness sample of first-choice candidates, per fetch class. No audio is downloaded.

Budget: at most 400 requests in total (hard cap, counted across every host, HF included), at most 1 request per
second per host, generic User-Agent, nothing personal sent. File URLs get a HEAD; a server that refuses HEAD (405/501)
gets one ranged GET of 16 bytes. YouTube is checked ONLY through the oEmbed endpoint, at most 150 ids. A host is
dropped at the first sign of blocking (two 429/403 in a row, or any 429). The HF token is attached only to
huggingface.co and never forwarded on redirects (add_unredirected_header).

Writes sample_plan/liveness_sample.csv (one line per request) and sample_plan/liveness.json
(per class: n, alive, p, Wilson 95% interval; p_used/p_low/p_high consumed by s4_plan.py).
"""
from __future__ import annotations

import json
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

SP = Path('/data2/hunt-lab/hexmap/build/audioxl365m/sample_plan')
UA = 'Mozilla/5.0 (compatible; audio-map-linkcheck/0.1)'
MAX_REQ = 400
REV = json.loads(Path('/data2/hunt-lab/hexmap/build/audioxl365m/manifest.json').read_text())['aud_revision']
PLAN = [  # (label, fetch_class, filter, n)
    ('youtube: YouTube (bulk)', 'youtube', lambda d: d.source == 'YouTube (bulk)', 90),
    ('youtube: BVD (bulk)', 'youtube', lambda d: d.source == 'BVD (bulk)', 30),
    ('youtube: other YouTube-based datasets', 'youtube', lambda d: ~d.source.isin(['YouTube (bulk)', 'BVD (bulk)']), 30),
    ('web_file: Common Crawl (bulk)', 'web_file', lambda d: d.source == 'Common Crawl (bulk)', 80),
    ('web_file: CommonCrawlAudio1/2', 'web_file', lambda d: d.source.isin(['CommonCrawlAudio1', 'CommonCrawlAudio2']), 25),
    ('web_file: other direct files', 'web_file', lambda d: ~d.source.isin(['Common Crawl (bulk)', 'CommonCrawlAudio1', 'CommonCrawlAudio2']), 15),
    ('inst_file: xeno-canto', 'inst_file', lambda d: d.url.str.contains('xeno-canto', na=False), 15),
    ('inst_file: archive.org', 'inst_file', lambda d: d.url.str.contains('archive.org', na=False), 15),
    ('inst_file: Jamendo', 'inst_file', lambda d: d.url.str.contains('jamendo', na=False), 15),
    ('hf_file: HF dataset file paths', 'hf_file', lambda d: d.fetch_class == 'hf_file', 25),
    ('hf_tar: HF tar shards (non-BVD; BVD tars are in manually-gated repos)', 'hf_tar', lambda d: d.source != 'BVD (bulk)', 10),
    ('hosted_nc: laion-audio-xl noncommercial parquet', 'hosted_nc', lambda d: d.fetch_class == 'hosted_nc', 5),
]

_count = [0]
_lock = threading.Lock()
_host_last = defaultdict(float)
_host_lock = defaultdict(threading.Lock)
_host_bad = defaultdict(int)
_host_dead = set()


def _tok():
    return (Path.home() / '.cache/huggingface/token').read_text().strip()


def wilson(k, n, z=1.96):
    if n == 0:
        return (float('nan'),) * 3
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return p, max(0.0, c - h), min(1.0, c + h)


def quote_url(url):
    """Percent-encode spaces / non-ASCII in path and query (the first run sent such URLs raw and urllib refused them)."""
    p = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((p.scheme, p.netloc.encode('idna').decode() if any(ord(ch) > 127 for ch in p.netloc) else p.netloc,
                                    urllib.parse.quote(p.path, safe='/%:@!$&\'()*+,;=~'),
                                    urllib.parse.quote(p.query, safe='=&%:/?@!$\'()*+,;~'), p.fragment))


def request(url, method='HEAD', rng=None):
    url = quote_url(url)
    host = urllib.parse.urlparse(url).hostname or ''
    with _host_lock[host]:
        if host in _host_dead:
            return {'status': 'skipped_host_blocked'}
        with _lock:
            if _count[0] >= MAX_REQ:
                return {'status': 'skipped_budget'}
            _count[0] += 1
        wait = _host_last[host] + 1.05 - time.time()
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, method=method, headers={'User-Agent': UA})
        if rng:
            req.add_header('Range', rng)
        if host == 'huggingface.co':
            req.add_unredirected_header('Authorization', f'Bearer {_tok()}')
        t0 = time.time()
        res = {}
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                if method == 'GET':
                    r.read(64)
                res = {'status': r.status, 'ctype': r.headers.get('Content-Type', ''), 'final_host': urllib.parse.urlparse(r.url).hostname,
                       'length': r.headers.get('Content-Length')}
        except urllib.error.HTTPError as e:
            res = {'status': e.code, 'ctype': e.headers.get('Content-Type', '') if e.headers else ''}
        except Exception as e:  # noqa: BLE001
            res = {'status': 'error', 'error': type(e).__name__ + ': ' + str(e)[:80]}
        _host_last[host] = time.time()
        res['ms'] = int(1000 * (time.time() - t0))
        st = res['status']
        # huggingface.co answers 403 for a gated repo whose terms the token has not accepted: not a block signal
        blockish = st == 429 or (st == 403 and host != 'huggingface.co')
        if st == 429 or (blockish and _host_bad[host] >= 1):
            _host_dead.add(host)
        _host_bad[host] = _host_bad[host] + 1 if blockish else 0
        return res


def check(row):
    fc = row['fetch_class']
    if fc == 'youtube':
        u = 'https://www.youtube.com/oembed?url=' + urllib.parse.quote(f'https://www.youtube.com/watch?v={row["youtube_id"]}', safe='') + '&format=json'
        r = request(u, 'GET')
        st = r['status']
        r['alive'] = st == 200 or st == 401          # 401 = exists, embedding disabled
        r['note'] = {200: 'exists', 401: 'exists (embedding disabled)', 404: 'removed/private', 400: 'invalid/removed', 403: 'private/blocked'}.get(st, str(st))
        r['req_url'] = u
        return r
    url = row['url']
    if fc in ('hosted_nc', 'hosted_os'):
        url = url.split('#')[0].replace('{rev}', REV)
    if fc == 'hf_tar':
        mid = row['media_id']
        tar = mid.split('.tar/')[0] + '.tar' if '.tar/' in mid else mid
        repo = row['landing_url'].split('huggingface.co/')[-1]
        repo = repo.replace('collections/', 'datasets/') if repo.startswith('collections/') else repo
        url = f'https://huggingface.co/{repo}/resolve/main/{tar}'
    r = request(url, 'HEAD')
    if r['status'] in (405, 501, 400) or (r['status'] == 403 and not fc.startswith('h')):
        r2 = request(url, 'GET', rng='bytes=0-15')
        r2['retry_of_head'] = r['status']
        r = r2
    st = r['status']
    ct = (r.get('ctype') or '').lower()
    r['alive'] = st in (200, 206) and not ct.startswith('text/html')
    r['note'] = 'html instead of audio' if (st in (200, 206) and ct.startswith('text/html')) else str(st)
    r['req_url'] = url
    return r


def summarize(df, first):
    tested = df[~df.status.astype(str).str.startswith('skipped') & ~df.get('not_sent', pd.Series(False, index=df.index)).fillna(False).astype(bool)]
    out = {'requests_sent': int(df.get('sent', pd.Series(True, index=df.index)).fillna(True).astype(bool).sum()), 'budget': 400,
           'hosts_blocked': sorted(set(df.loc[df.status.astype(str) == 'skipped_host_blocked', 'host'].dropna())),
           'labels': {}, 'classes': {}}
    for label, g in tested.groupby('label'):
        p, lo, hi = wilson(int(g.alive.sum()), len(g))
        out['labels'][label] = {'n': len(g), 'alive': int(g.alive.sum()), 'p': p, 'lo95': lo, 'hi95': hi,
                                'statuses': g.note.astype(str).value_counts().to_dict()}
    for fc, g in tested.groupby('fetch_class'):
        d = first[first.fetch_class == fc]
        w, num = [], []
        for label, _, flt, _ in [x for x in PLAN if x[1] == fc]:
            if label in out['labels']:
                w.append(float(flt(d).mean())); num.append(out['labels'][label]['p'])
        k, n = int(g.alive.sum()), len(g)
        p, lo, hi = wilson(k, n)
        pw = float(np.average(num, weights=w)) if w and sum(w) > 0 else p
        out['classes'][fc] = {'n': n, 'alive': k, 'p_raw': p, 'p_weighted': pw, 'lo95': lo, 'hi95': hi,
                              'p_used': pw, 'p_low': max(0.0, pw - (p - lo)), 'p_high': min(1.0, pw + (hi - p))}
    return out


def retest():
    """Second pass inside the same 400-request budget: rows the first pass never sent (URL-encoding errors) or skipped
    (huggingface.co wrongly marked blocked after a gated-repo 403)."""
    cand = pd.read_parquet(SP / 'candidates.parquet')
    first = cand.sort_values(['cell', 'rank']).drop_duplicates(['cell', 'fetch_class'])
    df = pd.read_csv(SP / 'liveness_sample.csv')
    err = df.error.astype(str)
    never_sent = (df.status.astype(str) == 'error') & err.str.contains('InvalidURL|UnicodeEncodeError')
    redo = never_sent | df.status.astype(str).str.startswith('skipped')
    df['sent'] = ~redo & ~never_sent
    # first pass counter (incremented before sending) minus the requests urllib refused to send
    already = int(json.loads((SP / 'liveness.json').read_text())['requests_sent']) - int(never_sent.sum())
    MAXR = 400 - already
    global MAX_REQ
    MAX_REQ = MAXR
    print('already sent', already, 'redo', int(redo.sum()), 'budget left', MAXR, flush=True)
    key = cand.set_index('row')
    jobs = []
    for i in np.flatnonzero(redo.to_numpy()):
        r = df.iloc[i]
        c = key.loc[[r.row]]
        c = c[c.fetch_class == r.fetch_class].iloc[0].to_dict()
        c['row'] = r.row
        jobs.append((i, r.label, c))
    with ThreadPoolExecutor(6) as px:
        res = list(px.map(lambda j: check(j[2]), jobs))
    new = []
    for (i, label, row), rr in zip(jobs, res):
        new.append({'label': label, 'fetch_class': row['fetch_class'], 'source': row['source'], 'cell': row['cell'], 'row': row['row'],
                    'host': urllib.parse.urlparse(rr.get('req_url', '')).hostname, 'pass': 2,
                    'sent': not str(rr.get('status')).startswith('skipped'), **rr})
    df = pd.concat([df[~redo].assign(**{'pass': 1}), df[never_sent].assign(**{'pass': 1, 'not_sent': True, 'sent': False}),
                    pd.DataFrame(new)], ignore_index=True)
    df.to_csv(SP / 'liveness_sample.csv', index=False)
    out = summarize(df, first)
    out['requests_sent'] = already + _count[0]
    out['requests_first_pass'] = already
    out['requests_second_pass'] = _count[0]
    (SP / 'liveness.json').write_text(json.dumps(out, indent=1, default=float))
    print(json.dumps(out, indent=1, default=float))


def main():
    import sys
    if '--retest' in sys.argv:
        return retest()
    cand = pd.read_parquet(SP / 'candidates.parquet')
    rng = np.random.default_rng(11)
    # first choice of each cell within its class
    first = cand.sort_values(['cell', 'rank']).drop_duplicates(['cell', 'fetch_class'])
    jobs = []
    for label, fc, flt, n in PLAN:
        d = first[first.fetch_class == fc]
        d = d[flt(d)]
        if len(d) == 0:
            continue
        pick = d.iloc[rng.choice(len(d), size=min(n, len(d)), replace=False)]
        for _, r in pick.iterrows():
            jobs.append((label, r.to_dict()))
    # interleave by label so a host is never hit back-to-back
    jobs.sort(key=lambda x: rng.random())
    log_rows = []
    with ThreadPoolExecutor(6) as px:
        for (label, row), res in zip(jobs, px.map(lambda j: check(j[1]), jobs)):
            log_rows.append({'label': label, 'fetch_class': row['fetch_class'], 'source': row['source'], 'cell': row['cell'],
                             'row': row['row'], 'host': urllib.parse.urlparse(res.get('req_url', '')).hostname, **res})
    df = pd.DataFrame(log_rows)
    df.to_csv(SP / 'liveness_sample.csv', index=False)
    tested = df[~df.status.astype(str).str.startswith('skipped')]
    out = {'requests_sent': _count[0], 'budget': MAX_REQ, 'hosts_blocked': sorted(_host_dead), 'labels': {}, 'classes': {}}
    for label, g in tested.groupby('label'):
        p, lo, hi = wilson(int(g.alive.sum()), len(g))
        out['labels'][label] = {'n': len(g), 'alive': int(g.alive.sum()), 'p': p, 'lo95': lo, 'hi95': hi,
                                'statuses': g.note.value_counts().to_dict()}
    # class rates weighted by the class's first-choice mix (labels within a class weighted by candidate share)
    for fc, g in tested.groupby('fetch_class'):
        d = first[first.fetch_class == fc]
        w, num = [], []
        for label, _, flt, _ in [x for x in PLAN if x[1] == fc]:
            if label in out['labels']:
                share = float(flt(d).mean())
                w.append(share); num.append(out['labels'][label]['p'])
        k, n = int(g.alive.sum()), len(g)
        p, lo, hi = wilson(k, n)
        pw = float(np.average(num, weights=w)) if w and sum(w) > 0 else p
        out['classes'][fc] = {'n': n, 'alive': k, 'p_raw': p, 'p_weighted': pw, 'lo95': lo, 'hi95': hi,
                              'p_used': pw, 'p_low': max(0.0, pw - (p - lo)), 'p_high': min(1.0, pw + (hi - p))}
    (SP / 'liveness.json').write_text(json.dumps(out, indent=1, default=float))
    print(json.dumps(out, indent=1, default=float))


if __name__ == '__main__':
    main()
