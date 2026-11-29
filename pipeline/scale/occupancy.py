"""Grid occupancy statistics for every substrate -> studies/scale/occupancy.json + table."""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, sys
import numpy as np
from common import *
STUDY = f'{settings.REPO}/studies/scale/'
sets = [s for s in ['bl-1m', 'monet-2m', 'monet-12m', 'monet-19m', 'monet-104m', 'openalex-2m', 'openalex-24m'] if (OUT / s / 'coords3d.f32.npy').exists()]
res = {'grids': GRIDS, 'frame_rule': 'robust_percentile_cubify 0.1-99.9 pct, 2% pad, clipped; cubic G^3 over that cube', 'thresh': 10, 'datasets': {}}
variants = [(s, 'coords3d.f32.npy') for s in sets] + [(s + ' (tight frame)', 'coords3d_tight.f32.npy') for s in sets if (OUT / s / 'coords3d_tight.f32.npy').exists()]
for s, fname in variants:
    unit = np.load(OUT / s.split(' ')[0] / fname, mmap_mode='r')
    rows = []
    for G in GRIDS + ([512] if s == 'monet-104m' else []):
        rows.append(occupancy_from_ids(cell_ids(unit, G), G))
        print(s, rows[-1], flush=True)
    res['datasets'][s] = {'n': int(len(unit)), 'coords_file': fname, 'rows': rows}
# cross-checks against existing voxel artifacts
chk = {}
if 'bl-1m' in sets:
    v = np.load(OUT / 'bl-1m/voxel160.u8.npy').astype(np.int64)
    chk['bl_160_from_row_to_voxel'] = occupancy_stats(np.unique(v @ [1, 160, 25600], return_counts=True)[1], 160)
    for G in [8, 10, 16, 20, 32, 40, 80]:  # integer-divide path the brief asked for
        q = v // (160 // G)
        o = occupancy_stats(np.unique(q @ [1, G, G * G], return_counts=True)[1], G)
        mine = next(r for r in res['datasets']['bl-1m']['rows'] if r['G'] == G)
        chk[f'bl_{G}_intdiv_occupied'] = [o['occupied'], mine['occupied']]
if 'monet-104m' in sets:
    a = json.load(open(f'{CFG.monet_dino_release}/audit.json'))
    mine = next(r for r in res['datasets']['monet-104m']['rows'] if r['G'] == 512)
    chk['monet104m_512'] = {'release_audit': {'occupied_voxels': a['occupied_voxels'], 'max_voxel_count': a['max_voxel_count']},
                            'recomputed_here': {'occupied': mine['occupied'], 'max': mine['max']}}
res['cross_checks'] = chk
write_json(STUDY + 'occupancy.json', res)
L = ['| dataset | N | G | cells | occupied | occ % | min | median | mean | p90 | p99 | max | cells <10 | points in <10 cells | cells >=10 | Gini |', '|' + ' --- |' * 16]
for s, d in res['datasets'].items():
    for r in d['rows']:
        L.append(f"| {s} | {d['n']:,} | {r['G']} | {r['cells_total']:,} | {r['occupied']:,} | {100*r['occupied_frac']:.1f} | {r['min']} | {r['median']:,.0f} | {r['mean']:,.1f} | {r['p90']:,.0f} | {r['p99']:,.0f} | {r['max']:,} | {100*r['cells_lt10_share']:.1f}% | {100*r['points_in_lt10_share']:.3f}% | {r['cells_ge10']:,} | {r['gini_occupied']:.3f} |")
open(STUDY + 'occupancy_table.md', 'w').write('\n'.join(L) + '\n')
print(json.dumps(chk, indent=1))
