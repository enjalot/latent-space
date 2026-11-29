"""Blocks for the browser decode benchmark: the titles of 400 cells of one container under each encoding, raw and
deflate-raw, as <enc>.bin = u32 n | u32[n+1] offsets | blocks, and <enc>.df.bin likewise. Vocabulary for the id arm."""
import json, sys
from collections import Counter
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
from common import *
h = Hier(PACK / 'hier/openalex-interim'); oa = OpenAlex(); out = PACK / 'exp/bench'; out.mkdir(parents=True, exist_ok=True)
cells = list(h.top_cells(75))[:400]; T = [oa.titles(h.rows(c)) for c in cells]
wc = Counter(w for t in T for x in t for w in x.split(' ')); vocab = [w for w, _ in wc.most_common(65534)]; (out / 'vocab.txt').write_text('\n'.join(vocab))
ENC = dict(nl=enc_nl, off32=enc_off32, lenprefix=enc_lp, front=enc_front, tile_dict=enc_dict, global_ids=make_enc_global(vocab))
def pack(blocks): return np.uint32(len(blocks)).tobytes() + (np.r_[0, np.cumsum([len(b) for b in blocks])] + 4 + 4 * (len(blocks) + 1)).astype('<u4').tobytes() + b''.join(blocks)
meta = dict(cells=len(cells), titles=sum(map(len, T)), enc={})
for k, f in ENC.items():
    raw = [f(t) for t in T]; df = [deflate_raw(b) for b in raw]; (out / f'{k}.bin').write_bytes(pack(raw)); (out / f'{k}.df.bin').write_bytes(pack(df)); meta['enc'][k] = dict(raw=sum(map(len, raw)), deflate=sum(map(len, df)))
(out / 'meta.json').write_text(json.dumps(meta)); print(meta)
