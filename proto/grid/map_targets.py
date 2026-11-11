"""Write targets.json for the prototype: the rows chosen with pick_targets.py, located in every world bundle
(block via assign.npz, leaf + thumbnail byte range via blocks/<id>.bin).
Usage: python map_targets.py <selected.json from pick_targets.py> <out targets.json> <world dir>..."""
import json, struct, sys
import numpy as np
sel = json.load(open(sys.argv[1]))['targets']; out = {}
for world in sys.argv[3:]:
    block = np.load(f'{world}/assign.npz')['block']; res = []
    for t in sel:
        bid = int(block[t['row']]); buf = open(f'{world}/blocks/{bid}.bin', 'rb').read()
        n, L, g, dim = struct.unpack_from('<IIHH', buf, 4); o = 16
        row = np.frombuffer(buf, '<u4', n, o); o += 4 * n + 6 * n
        leaf = np.frombuffer(buf, '<u2', n, o); o += 2 * n + 6 * L
        start = np.frombuffer(buf, '<u4', L + 1, o); o += 4 * (L + 1)
        rep = np.frombuffer(buf, '<u4', L, o)
        i = int(np.where(row == t['row'])[0][0]); l = int(leaf[i])
        res.append(dict(row=t['row'], block=bid, leaf=l, index=i, onTile=bool(rep[l] == t['row']), leafCount=int(start[l + 1] - start[l]),
                        subset=t['subset'], thumb=t['thumb'], off=t['off'], len=t['len']))
    out[world.rstrip('/').split('/')[-1]] = res
json.dump(out, open(sys.argv[2], 'w'), indent=1)
print({k: [(t['block'], t['leaf'], t['onTile']) for t in v] for k, v in out.items()})
