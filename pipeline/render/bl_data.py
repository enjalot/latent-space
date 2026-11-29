"""Read-only BL readers (copied from the game's scripts/build-corpus.py): voxel coords + thumbnail bytes."""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
from pathlib import Path
import io, json
import numpy as np
from PIL import Image

RELEASE = CFG.bl_release
PACK = RELEASE / 'chunks/bl-siglip2-160-stream-20260907a'
SOURCE = CFG.bl_substrate
SUBSETS = ['covers', 'medium', 'embellishments', 'plates']
N_ROWS = 1080814


def voxel_xyz():
    """(N,3) int16 voxel coordinates on the release's 160^3 grid (x fastest in chunk ids and locals)."""
    v = np.memmap(PACK / 'row_to_voxel.bin', dtype=np.dtype([('chunk', '<u4'), ('local', '<u2'), ('pad', '<u2')]), mode='r')
    chunk, local = v['chunk'].astype(np.int64), v['local'].astype(np.int64)
    x = (chunk % 10) * 16 + local % 16
    y = (chunk // 10 % 10) * 16 + local // 16 % 16
    z = (chunk // 100) * 16 + local // 256
    return np.stack([x, y, z], 1).astype(np.int16)


class ThumbReader:
    """row -> PIL image. Thumbnails are WebP in 2048-image shards with (offset,length) u32 pairs."""

    def __init__(self):
        self.points = np.memmap(PACK / 'point_index.bin', dtype=np.dtype([('subset', 'u1'), ('pad', 'u1'), ('thumb', '<u4'), ('pad2', '<u2')]), mode='r')
        self.offsets = {n: np.memmap(RELEASE / 'thumbs/bl' / n / 'offsets.bin', dtype='<u4', mode='r').reshape(-1, 2) for n in SUBSETS}
        self.shard_rows = json.loads((RELEASE / 'thumbs/bl/manifest.json').read_text())['shard_rows']

    def bytes(self, row):
        p = self.points[row]
        name, thumb = SUBSETS[int(p['subset'])], int(p['thumb'])
        off, size = self.offsets[name][thumb]
        with open(RELEASE / 'thumbs/bl' / name / f'{thumb // self.shard_rows:05d}.blob', 'rb') as f:
            f.seek(int(off))
            return f.read(int(size))

    def square(self, row, px):
        """Centre-cropped square RGB thumbnail at px x px."""
        im = Image.open(io.BytesIO(self.bytes(row))).convert('RGB')
        w, h = im.size
        s = min(w, h)
        im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
        return im.resize((px, px), Image.LANCZOS) if s != px else im
