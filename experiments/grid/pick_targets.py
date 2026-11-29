"""Pick hunt targets for the grid prototype: rows that exist in a world bundle, with their block + leaf.
Usage: python pick_targets.py <world dir> <out json> [contact sheet png]
Candidates: one image from a mid-sized leaf in blocks spread over the size range; even candidates are the
leaf's atlas tile image (visible without opening the leaf), odd ones are another member (leaf must be opened)."""
import json, struct, sys, io, random
import numpy as np
from PIL import Image

world, out = sys.argv[1], sys.argv[2]
sheet = sys.argv[3] if len(sys.argv) > 3 else None
keep = [int(x) for x in sys.argv[4].split(',')] if len(sys.argv) > 4 else None
top = json.load(open(f'{world}/top.json'))
rng = random.Random(7)

def load(bid):
    buf = open(f'{world}/blocks/{bid}.bin', 'rb').read()
    n, L, g, dim = struct.unpack_from('<IIHH', buf, 4); o = 16
    def take(dt, c):
        global_o = take.o; a = np.frombuffer(buf, dt, c, global_o); take.o += a.nbytes; return a
    take.o = 16
    d = dict(n=n, L=L, g=g)
    for name, dt, c in [('row', '<u4', n), ('xyz', '<i2', n * 3), ('leaf', '<u2', n), ('cell', '<u2', L * 3), ('start', '<u4', L + 1),
                        ('rep', '<u4', L), ('subset', 'u1', n), ('thumb', '<u4', n), ('off', '<u4', n), ('len', '<u2', n)]:
        d[name] = take(dt, c)
    return d

def thumb(I, i):
    p = f"{world}/thumbs/bl/{top['thumbs']['subsets'][I['subset'][i]]}/{int(I['thumb'][i]) // 2048:05d}.blob"
    with open(p, 'rb') as f:
        f.seek(int(I['off'][i])); return Image.open(io.BytesIO(f.read(int(I['len'][i])))).convert('RGB')

blocks = sorted(top['blocks'], key=lambda b: b['count'])
blocks = [b for b in blocks if b['count'] >= 400]
picks = [blocks[int(i * (len(blocks) - 1) / 39)] for i in range(40)]
cands = []
for k, b in enumerate(picks):
    I = load(b['id'])
    sizes = np.diff(I['start'])
    ok = np.where((sizes >= 6) & (sizes <= 30))[0]
    l = int(rng.choice(list(ok)))
    members = list(range(int(I['start'][l]), int(I['start'][l + 1])))
    rep_i = [i for i in members if I['row'][i] == I['rep'][l]]
    if k % 2 == 0 and rep_i: i, on_tile = rep_i[0], True
    else: i, on_tile = rng.choice([m for m in members if m not in rep_i]), False
    cands.append(dict(row=int(I['row'][i]), block=b['id'], leaf=l, index=i, onTile=on_tile, blockCount=b['count'], leafCount=len(members),
                      subset=int(I['subset'][i]), thumb=int(I['thumb'][i]), off=int(I['off'][i]), len=int(I['len'][i]), _img=thumb(I, i)))
if sheet:
    S = Image.new('RGB', (8 * 200, 5 * 200), (20, 20, 30))
    for k, c in enumerate(cands):
        im = c['_img'].copy(); im.thumbnail((196, 196)); S.paste(im, ((k % 8) * 200 + 2, (k // 8) * 200 + 2))
    S.save(sheet)
    print('aspects', [c['_img'].size for c in cands[:8]])
sel = [cands[k] for k in keep] if keep else cands
for c in sel: c.pop('_img')
json.dump(dict(world=world.rstrip('/').split('/')[-1], targets=sel), open(out, 'w'), indent=1)
print(len(sel), 'targets')
