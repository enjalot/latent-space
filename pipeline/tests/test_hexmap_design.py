"""The design-1 additions on the synthetic test bundle (a copy; the original is not touched), in under a minute.

    HEXMAP_TEST_BUNDLE=<a baked synthetic bundle, default /data2/hunt-lab/hexmap/test-data/test-plus2> \
        python -m pytest -q pipeline/tests/test_hexmap_design.py

The bundle is what test_hexmap_synthetic.py builds (base + docked + island: three collections). A category facet with
14 values is added to the copy so both kinds of set, and the "11 largest + other" grouping, are exercised.
"""
from __future__ import annotations

import json, os, shutil
from pathlib import Path

import numpy as np
import pytest

SRC = Path(os.environ.get('HEXMAP_TEST_BUNDLE', '/data2/hunt-lab/hexmap/test-data/test-plus2'))
pytestmark = pytest.mark.skipif(not (SRC / 'manifest.json').exists(), reason=f'no synthetic bundle at {SRC}')


def add_facet(bdir: Path, n_values=14, seed=1):
    from hexmap.design import REC
    c = np.fromfile(bdir / 'cells.bin', REC); rng = np.random.default_rng(seed); n = len(c)
    p = 0.6 ** np.arange(n_values); p /= p.sum()
    rows = np.stack([rng.multinomial(int(k), np.r_[p * 0.9, 0.1]) for k in c['count']]).astype('<u2')
    (bdir / 'baked' / 'facets').mkdir(exist_ok=True); rows.tofile(bdir / 'baked' / 'facets' / 'shade.bin')
    man = json.loads((bdir / 'manifest.json').read_text()); vals = [f'shade {i}' for i in range(n_values)]
    man['baked']['facets'] = dict(shade=dict(label='Shade', kind='category', field='s', value_field='s', values=vals, totals=rows[:, :-1].sum(0).tolist(),
                                             no_value=int(rows[:, -1].sum()), pictures=int(rows.sum()), file='baked/facets/shade.bin', dtype='u16', layout='cells x (values + 1)'))
    (bdir / 'manifest.json').write_text(json.dumps(man, indent=1))
    return man


def test_design(tmp_path):
    from hexmap.design import run, Bundle
    from hexmap.design_coast import encode, decode
    b = tmp_path / 'bundle'; shutil.copytree(SRC, b, ignore=shutil.ignore_patterns('design'))
    before = add_facet(b); files_before = {p for p in b.rglob('*') if p.is_file()}
    run('all', b, workers=4)
    man = json.loads((b / 'manifest.json').read_text())
    assert {k: v for k, v in man.items() if k != 'design'} == before, 'only the design key may change'
    added = {p for p in b.rglob('*') if p.is_file()} - files_before
    assert added and all(p.is_relative_to(b / 'baked' / 'design') for p in added), 'new files only under baked/design/'
    D = man['design']; assert D['version'] == 'design-1'
    # encoding round trip: within a step
    d = np.array([-4, -1, -0.1, 0, 0.05, 0.5, 3, 12, 24, 31.9])
    assert np.all(np.abs(decode(encode(d)) - d) <= np.maximum(0.03, 0.012 * np.abs(d)) + 0.02)
    # sets: the collections (3) and the facet (11 largest + other), ordered flags, totals
    S = {s['key']: s for s in D['sets']}; assert set(S) == {'collection', 'shade'}
    assert len(S['collection']['groups']) == 3 and S['collection']['kind'] == 'collection'
    sh = S['shade']; assert len(sh['groups']) == 12 and sh['groups'][-1].get('other') and not sh['ordered']
    assert [g['label'] for g in sh['groups'][:3]] == ['shade 0', 'shade 1', 'shade 2']
    pres = run('presence', b, workers=4)          # checks itself (raises on a wrong bit)
    assert set(pres) == {'collection', 'shade'} and all(r['texels'] for v in pres.values() for r in v.values())
    rep = run('verify', b, shots=tmp_path / 'shots')
    assert rep['tiles_listed_ok']
    e = rep['coast_err']; assert e['water_p99'] < e['texel'] and e['water_max'] < 2 * e['texel'] and e['land_max'] < e['texel']
    assert rep['seams']['pairs'] > 0 and rep['seams']['edge_step_max'] <= rep['seams']['inner_step_max'] * 1.5 + 0.02
    for k in ('collection', 'shade'):
        assert rep[f'set:{k}']['totals_ok'] and rep[f'set:{k}']['dominant_match'] > 0.99
    assert max(rep['thumb_bytes'].values()) <= 40_000 and (tmp_path / 'shots' / 'bundle.png').exists()
    # every listed tile is on disk; deepest coast level texel <= 0.3
    assert D['coast']['texel'] <= 0.3 and D['coast']['levels'] > Bundle(b).tmax + 1


def test_timeline(tmp_path):
    """the synthetic bundle's two additions renamed as months: the collection set becomes a timeline"""
    from hexmap.design import run
    b = tmp_path / 'bundle'; shutil.copytree(SRC, b, ignore=shutil.ignore_patterns('design'))
    man = json.loads((b / 'manifest.json').read_text())
    for c, k in zip(man['collections'], ['base', '2026-01', '2026-02']):
        c['key'] = k
    (b / 'manifest.json').write_text(json.dumps(man, indent=1))
    run('coast', b, workers=4); run('sets', b, workers=4); run('timeline', b, workers=4); run('thumb', b)
    D = json.loads((b / 'manifest.json').read_text())['design']
    S = next(s for s in D['sets'] if s['key'] == 'collection')
    assert S['ordered'] and [g['label'] for g in S['timeline']['groups']] == ['Up to 2025', 'Jan 2026', 'Feb 2026']
    assert [g['n'] for g in S['groups']] == [c['n'] for c in man['collections']]
    T = json.loads((b / 'baked' / 'design' / 'timeline.json').read_text())
    n = man['n_cells']; birth = np.fromfile(b / 'baked' / 'design' / 'timeline' / 'birth.bin', np.uint8)
    assert len(birth) == n and birth.max() <= 2 and [m['cells_born'] for m in T['months']] == np.bincount(birth, minlength=3).tolist()
    assert T['months'][-1]['cumulative'] == man['n_rows'] and T['months'][-1]['cells'] == n
    assert len(T['clusters']['birth']) == man['n_clusters'] and sum(map(sum, T['clusters']['counts'])) == man['n_rows']
    assert D['present']['timeline-far'] and D['present']['coast-birth']
    pres = run('presence', b, workers=4)
    assert all(r['strength_ok'] == r['texels'] for r in pres['collection'].values())
    D = json.loads((b / 'manifest.json').read_text())['design']; assert D['presence']['strength']['set'] == 'collection'
    rep = run('verify', b)
    assert rep['tiles_listed_ok']


def test_work_locate(tmp_path):
    """per-member work ids (one repeated) -> locator; every sampled work resolves to a cell that lists it"""
    from hexmap.design import run
    b = tmp_path / 'bundle'; shutil.copytree(SRC, b, ignore=shutil.ignore_patterns('design', 'work_locate'))
    man = json.loads((b / 'manifest.json').read_text()); n = int(open(b / 'members.idx', 'rb').seek(0, 2) // 8 - 1)
    m = int(np.fromfile(b / 'members.idx', '<u8')[-1] // 8); assert m == man['n_rows']
    ids = np.random.default_rng(3).choice(2**39, m, replace=False).astype(np.uint64) + 1; ids[5] = ids[4]
    raw = np.stack([((ids >> np.uint64(8 * k)) & np.uint64(255)).astype(np.uint8) for k in range(5)], 1)
    (b / 'baked' / 'ids').mkdir(exist_ok=True); raw.tofile(b / 'baked' / 'ids' / 's0.bin')
    man['baked']['ids'] = dict(record_bytes=5, shards=[dict(file='baked/ids/s0.bin', bytes=int(raw.size), records=m)]); (b / 'manifest.json').write_text(json.dumps(man))
    rep = run('locate', b)
    I = json.loads((b / 'baked' / 'work_locate' / 'index.json').read_text())
    assert rep['listed_by_located_cell'] == rep['sampled'] and I['n_works'] == m - 1 and I['duplicates']['member_ids_repeated'] == 1
    assert json.loads((b / 'manifest.json').read_text())['baked']['work_locate'] == 'baked/work_locate/index.json'
    assert run('locate-register', b)['listed_by_located_cell'] == 200
