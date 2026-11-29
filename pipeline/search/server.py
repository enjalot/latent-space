"""Text search over the British Library images for the hunt-lab prototypes (the search latent-craft has: SigLIP 2 text
encoder + the FAISS SQ8 index of the BL release). CPU only.

  GET /api/search?q=<text>&world=<bundle>&k=48   -> { query, ms, results: [{ row, score, cluster, leaf, at }] }
        cluster = index of the result's cluster in the bundle's top.json, leaf = its leaf in that cluster's interior,
        at = its position in clusters/<id>.bin (all -1 if the row is not in the bundle)
  GET /api/thumb?row=<row>&s=128                 -> JPEG
  GET /api/status

Run: <python> server.py [--port 8812]     (unit: hunt-lab-search.service)
Artifacts (read only): <bl_search>/{text-model, faiss-sq8.index, service.json}.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import argparse, io, json, sys, threading, time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'cluster'))
ROOT = CFG.bl_search; WORLDS = CFG.cluster; N = 1080814


class Search:
    def __init__(self):
        import faiss, torch
        from transformers import AutoTokenizer, Siglip2TextModel
        torch.set_num_threads(4); faiss.omp_set_num_threads(4); self.torch = torch
        self.encoder = Siglip2TextModel.from_pretrained(ROOT / 'text-model', local_files_only=True).eval()
        self.tokenizer = AutoTokenizer.from_pretrained(ROOT / 'text-model', local_files_only=True)
        self.index = faiss.read_index(str(ROOT / 'faiss-sq8.index'), faiss.IO_FLAG_MMAP | faiss.IO_FLAG_READ_ONLY)
        assert self.index.ntotal == N and self.index.d == 1152, 'index is not the BL release'
        self.index.nprobe = json.loads((ROOT / 'service.json').read_text())['backends']['faiss']['nprobes']
        check = np.load(ROOT / 'text-check.npy'); assert np.allclose(check, self.embed('a map of London'), atol=1e-5), 'text encoder differs from the release check'
        self.cache = OrderedDict(); self.lock = threading.Lock(); self.worlds = {}
        import common as C
        self.thumbs = C.Thumbs(); self.tlock = threading.Lock()

    def embed(self, q):
        with self.torch.inference_mode():
            out = self.encoder(**self.tokenizer(q, padding='max_length', truncation=True, max_length=64, return_tensors='pt')).pooler_output
            return self.torch.nn.functional.normalize(out, dim=-1).numpy()[0]

    def world(self, name):
        """row -> (cluster index, position in its interior file, leaf) for one bundle; built on first use"""
        if name not in self.worlds:
            top = json.loads((WORLDS / name / 'top.json').read_text())
            if top.get('thumbs') == 'monet': raise ValueError('search covers the British Library worlds only')
            cl = np.full(N, -1, np.int32); at = np.full(N, -1, np.int32); leaf = np.full(N, -1, np.int32)
            for i, c in enumerate(top['clusters']):
                meta = json.loads((WORLDS / name / c['interior']['meta']).read_text()); n = meta['count']
                rows = np.fromfile(WORLDS / name / c['interior']['bin'], dtype='<u4', count=n); cl[rows] = i; at[rows] = np.arange(n)
                starts = np.array([l['start'] for l in meta['leaves']]); order = np.argsort(starts)
                leaf[rows] = order[np.searchsorted(starts[order], np.arange(n), 'right') - 1]
            self.worlds[name] = (cl, at, leaf)
        return self.worlds[name]

    def search(self, q, world, k):
        t = time.perf_counter()
        with self.lock:
            v = self.cache.pop(q, None)
            if v is None: v = self.embed(q)
            self.cache[q] = v
            while len(self.cache) > 256: self.cache.popitem(last=False)
            scores, ids = self.index.search(v[None, :], k)
            w = self.world(world) if world else None
        res = []
        for row, s in zip(ids[0], scores[0]):
            if row < 0: continue
            r = dict(row=int(row), score=round(float(s), 4))
            if w: r.update(cluster=int(w[0][row]), at=int(w[1][row]), leaf=int(w[2][row]))
            res.append(r)
        return dict(query=q, world=world, ms=round(1000 * (time.perf_counter() - t)), results=res)

    def thumb(self, row, size):
        with self.tlock: im = self.thumbs.image(row, size)
        b = io.BytesIO(); im.save(b, 'JPEG', quality=82); return b.getvalue()


def handler(S):
    class H(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *a): pass
        def reply(self, status, body, kind='application/json', cache='no-store'):
            if not isinstance(body, (bytes, bytearray)): body = json.dumps(body, separators=(',', ':')).encode()
            self.send_response(status); self.send_header('Content-Type', kind); self.send_header('Content-Length', str(len(body)))
            self.send_header('Access-Control-Allow-Origin', '*'); self.send_header('Cache-Control', cache); self.end_headers(); self.wfile.write(body)
        def do_GET(self):
            u = urlsplit(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == '/api/status': return self.reply(200, dict(state='ready', images=N, model='SigLIP 2 so400m patch16-256, text tower', index='FAISS SQ8'))
                if u.path == '/api/search':
                    text = ' '.join((q.get('q') or '').split())[:200]
                    if not text: return self.reply(422, dict(error='empty query'))
                    world = q.get('world') or ''
                    if world and (not world.replace('-', '').isalnum() or not (WORLDS / world / 'top.json').exists()): return self.reply(404, dict(error='unknown world'))
                    return self.reply(200, S.search(text, world, max(1, min(200, int(q.get('k', 48))))))
                if u.path == '/api/thumb':
                    row = int(q['row']); size = max(32, min(256, int(q.get('s', 128))))
                    if not 0 <= row < N: return self.reply(404, dict(error='no such row'))
                    return self.reply(200, S.thumb(row, size), 'image/jpeg', 'public, max-age=86400')
                return self.reply(404, dict(error='not found'))
            except Exception as e:
                return self.reply(500, dict(error=f'{type(e).__name__}: {e}'[:300]))
    return H


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--port', type=int, default=8812); a = ap.parse_args()
    S = Search(); print('search ready on', a.port, flush=True)
    ThreadingHTTPServer(('0.0.0.0', a.port), handler(S)).serve_forever()
