"""Per-picture records of the British Library SigLIP 2 substrate, in its row order (covers, medium, embellishments,
plates; row i = local index i - start of its subset), from the BL release's metadata database. The same fields and
encoding as the British Library collection of the MONET map (t title, au author, y year, pub publisher, pl place,
vol volume, p page, book record number, f Flickr page; empty values left out).

    python configs/prep/bl_records.py <metadata.sqlite> <release thumbs manifest.json> <out dir>   -> bl.rec, bl.off
"""
import json, sqlite3, sys
from pathlib import Path

import numpy as np

db_path, thumbs_manifest, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
SUBSETS = ('covers', 'medium', 'embellishments', 'plates')
counts = {s: int(json.loads(Path(thumbs_manifest).read_text())['subsets'][s]['count']) for s in SUBSETS}
db = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
books = {b[0]: b[1:] for b in db.execute('select id, title, author, publisher, place from books')}
recs = []
for s in SUBSETS:
    img = {r[0]: r[1:] for r in db.execute('select local_idx, book, year, volume, page, flickr from images where subset=?', (s,))}
    for j in range(counts[s]):
        book, y, vol, p, f = img[j]; t, au, pub, pl = books.get(book, (None,) * 4)
        d = dict(t=t, au=au, y=y, pub=pub, pl=pl, vol=vol, p=p, book=book, f=f)
        recs.append(json.dumps({k: v for k, v in d.items() if v is not None and v != '' and v == v}, ensure_ascii=False, separators=(',', ':')).encode())
out.mkdir(parents=True, exist_ok=True); off = np.zeros(len(recs) + 1, np.uint64); np.cumsum([len(r) for r in recs], out=off[1:])
(out / 'bl.rec').write_bytes(b''.join(recs)); off.tofile(out / 'bl.off'); print(len(recs), 'records', int(off[-1]), 'bytes')
