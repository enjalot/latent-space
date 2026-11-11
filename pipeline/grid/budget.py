"""Study 5: budget numbers from the built world bundles (measured file sizes) -> studies/grid/budget.json
Usage: python budget.py <world_dir> [<world_dir> ...]"""
import sys, gzip
import numpy as np
from common import *
kb = lambda b: f'{b / 1024:,.0f} KB' if b < 1024 * 1024 * 0.95 else f'{b / 1024 / 1024:.2f} MB'
out = []; rows = []
for w in sys.argv[1:]:
    w = Path(w); top = json.loads((w / 'top.json').read_text()); B = top['blocks']; c = top['config']
    slim = {k: v for k, v in top.items() if k != 'blocks'}; slim['blocks'] = [{k: v for k, v in b.items() if k not in ('reps64', 'interior')} for b in B]
    gz_full = len(gzip.compress((w / 'top.json').read_bytes(), 6)); gz_slim = len(gzip.compress(json.dumps(slim, separators=(',', ':')).encode(), 6))
    pos_only = len(gzip.compress(np.array([b['ijk'] + [b['count'], b['cluster']] for b in B], np.uint16).tobytes(), 6))
    I = [b['interior'] for b in B if b.get('interior')]
    gzbin = [len(gzip.compress((w / 'blocks' / f"{i['id']}.bin").read_bytes(), 6)) for i in I]
    q = lambda v: {'median': int(np.median(v)), 'p90': int(np.percentile(v, 90)), 'max': int(np.max(v)), 'sum': int(np.sum(v))}
    tex = top['textures']; side = top['atlasSide']
    o = {'world': w.name, 'config': c, 'blocks': len(B), 'top_json_gzip': gz_full, 'top_json_slim_gzip': gz_slim, 'positions_only_gzip': pos_only, 'textures': tex, 'atlas_side_tiles': side,
         'atlas_px': {'medoid64': side * 64, '4x4x32': side * 128, '8x8x32': side * 256},
         'before_flight': {'medoid64': gz_slim + tex['top-medoid-64.webp'], '4x4x32': gz_slim + tex['top-mosaic-4x4-32.webp'], '8x8x32': gz_slim + tex['top-mosaic-8x8-32.webp']},
         'interiors_built': len(I), 'interior_bin': q([i['binBytes'] for i in I]), 'interior_bin_gzip': q(gzbin), 'interior_atlas32': q([i['atlas32Bytes'] for i in I]), 'interior_atlas64': q([i['atlas64Bytes'] for i in I]),
         'interior_leaves': q([i['leaves'] for i in I]), 'interior_g': q([i['g'] for i in I]),
         'enter_block_bytes_median': int(np.median(np.array(gzbin) + np.array([i['atlas32Bytes'] for i in I]))), 'enter_block_bytes_max': int(np.max(np.array(gzbin) + np.array([i['atlas32Bytes'] for i in I]))),
         'draw': {'top_instances': len(B), 'top_draw_calls': 1, 'top_textures': 1, 'interior_instances_median': int(np.median([i['leaves'] for i in I])), 'interior_instances_max': int(max(i['leaves'] for i in I)), 'interior_draw_calls': 1, 'interior_textures': 1}}
    out.append(o)
    rows.append([f"{w.name}: {c['layout']} G={c['G']} T={c['T']}", len(B), kb(gz_slim), kb(tex['top-medoid-64.webp']), kb(tex['top-mosaic-4x4-32.webp']), kb(tex['top-mosaic-8x8-32.webp']), kb(o['before_flight']['4x4x32']),
                 f"{len(B)} / 1", f"{o['interior_leaves']['median']} / {o['interior_leaves']['max']:,}", f"{kb(o['enter_block_bytes_median'])} / {kb(o['enter_block_bytes_max'])}", kb(o['interior_bin_gzip']['sum'] + o['interior_atlas32']['sum'])])
game = {'voxels': 14688, 'before_flight_bytes': 1.8e6, 'overview_atlas_bytes': 619e3, 'world_json_gzip': 240e3, 'scores_bin_gzip': 232e3, 'streamed_chunks_resident': 72, 'chunks_total': 246, 'closeup_blocks': 32}
rows.append(['current game: 160³ voxels', '14,688', '240 KB (world.json)', '–', '619 KB (2048² KTX2, 1 image per voxel)', '–', '~1.8 MB', '14,688 / 1 (+ up to 72 chunk atlases, 32 closeups)', '–', 'streams ≤72 of 246 chunk atlases', '–'])
table = {'cols': ['world', 'top-level blocks', 'top.json (gzip, no 8×8 reps)', 'texture: medoid 64 px', 'texture: 4×4 × 32 px', 'texture: 8×8 × 32 px', 'before flight (json + 4×4)', 'top instances / draw calls', 'interior instances (median / max leaves)', 'bytes to enter a block (median / max: bin.gz + 32 px atlas)', 'all interiors'], 'rows': rows, 'rec': 0}
dump(STUDY / 'budget.json', {'about': 'Study 5. Measured from the bundles under /data2/hunt-lab/grid/. WebP q75 atlases; gzip -6 for JSON/bin. GPU: the 4x4x32 atlas is (atlas_px)^2 RGBA8 uncompressed unless transcoded to KTX2 like the game.', 'worlds': out, 'game': game, 'table': table})
for r_ in rows: print(r_)
