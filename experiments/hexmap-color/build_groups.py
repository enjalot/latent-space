#!/usr/bin/env python3
"""Fixtures for the colour study: real patches of map with a count per group per cell.

    /data2/hunt-lab/cluster/venv/bin/python build_groups.py all        # or monet / world / bl1m / openalex

Each patch is cut by the first study's builder (experiments/hexmap-design/build_fixture.py, imported, not changed):
manifest.json, cells.json, geometry.json (+ thumbnails on picture maps). This script then adds groups.json and one
binary file per scenario: little-endian u16, cells x groups (cells in cells.json order), plus a u16 "rest" column
(items of the cell that are in no group: the original collection, works with no year, ...). Overlays (two facets at
once) are cells x groups x bins.

  monet     MONET plus 8, 17 regions around "Domestic genre scenes": British Library engravings arrived both as new
            territories and sprinkled through existing cells. Scenarios: twelve monthly drops (SIMULATED from the real
            arrival pattern, see simulate_months), the collections present (real), the additions (real).
  world     the whole MONET plus 8 map at coarse level 4 (one hexagon = 16 x 16 cells): nine collections (real).
  bl1m      British Library, 13 regions of ornament and music: twelve periods of publication (real, from the decade
            facet), 1860-1879 (real, production's year filter).
  openalex  OpenAlex, 6 regions around "Signal Processing & Control": top nine fields + other (real), twelve periods
            of publication (real), field x period (real, the exact joint table), works from 2020 on (real).
"""
import argparse, gzip, json, math, os, sys, time, zlib
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'hexmap-design'))
import build_fixture as BF  # noqa: E402  (the first study's builder, used read-only)

OUT = '/data2/hunt-lab/hexmap-color/fixture'
HX = '/data2/hunt-lab/hexmap'
MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']


def window(bundle, centre, R):
    C = np.fromfile(os.path.join(bundle, 'cells.bin'), BF.DT)
    K = int(C['cl'].max()) + 1
    x, y = BF.axial_xy(C['q'].astype(float), C['r'].astype(float))
    nc = np.bincount(C['cl'], minlength=K)
    cx = np.bincount(C['cl'], x, K) / np.maximum(nc, 1); cy = np.bincount(C['cl'], y, K) / np.maximum(nc, 1)
    d = np.hypot(cx - cx[centre], cy - cy[centre])
    ids = [int(i) for i in np.argsort(-nc) if d[i] < R and nc[i] > 0]
    return C, ids


def selection(C, ids):
    """cell indices of the bundle in the order build_fixture writes them"""
    reg_of = {cid: i for i, cid in enumerate(ids)}
    sel = np.where(np.isin(C['cl'], ids))[0]
    return np.array(sorted(sel.tolist(), key=lambda i: (reg_of[int(C['cl'][i])], int(C['r'][i]), int(C['q'][i]))))


def write_scenarios(out, scen):
    meta = []
    for s in scen:
        a = np.ascontiguousarray(np.minimum(s.pop('counts'), 65535).astype('<u2'))
        rest = np.ascontiguousarray(np.minimum(s.pop('rest'), 65535).astype('<u2'))
        fn = f"groups-{s['id']}.bin"
        with open(os.path.join(out, fn), 'wb') as f: f.write(a.tobytes()); f.write(rest.tobytes())
        s.update(file=fn, bytes=os.path.getsize(os.path.join(out, fn)), shape=list(a.shape))
        meta.append(s)
    json.dump(dict(format='hexmap-color-groups-1', scenarios=meta), open(os.path.join(out, 'groups.json'), 'w'), indent=1)
    for s in meta: print(f"  {s['id']}: {s['shape']} {s['bytes']} bytes, {s['name']}")


def stats_note(cnt):
    tot = cnt.sum(1); has = (cnt > 0).sum(1)
    return dict(cells=int(len(cnt)), empty=int((tot == 0).sum()), pure=int((has == 1).sum()), mixed=int((has > 1).sum()))


# ---- MONET window: real collections, simulated months ---------------------------------------------------------------
def monet_counts(bundle, sel):
    man = json.load(open(os.path.join(bundle, 'manifest.json')))
    out = np.zeros((len(sel), 9), np.int64)
    for k, c in enumerate(sel):
        rec = BF.members_of(bundle, man, int(c)); out[k] = np.bincount(rec['coll'], minlength=9)[:9]
    return out, man


def smooth_field(x, y, seed, wl=45.0, n=5):
    """a smooth random field over map units (sum of a few plane waves), deterministic"""
    rs = np.random.RandomState(seed); f = np.zeros_like(x)
    for _ in range(n):
        a = rs.uniform(0, 2 * np.pi); k = 2 * np.pi / (wl * rs.uniform(0.7, 1.5))
        f += np.cos(k * (x * np.cos(a) + y * np.sin(a)) + rs.uniform(0, 2 * np.pi))
    return f / math.sqrt(n / 2)


def simulate_months(P, cnt, reg, regions, x, y):
    """Twelve monthly drops on top of the real map, made from the real arrival pattern of this patch:
    - compact new territories: each new region (real British Library territory) lands whole in one month (the three
      largest in March, August and November; the small ones in January, June and October);
    - sprinkled arrivals: the real added pictures inside existing cells are split between February, April, May,
      September and December by smooth map-anchored fields (so a month is a loose spatial patch, and a cell can hold
      one, two or three of them), with very different month sizes;
    - July: a thin synthetic sprinkle, 1 to 3 pictures in about 40% of all existing cells (nothing in the real data
      looks like it; it stands for a small collection spread thinly across the whole map).
    Returns cells x 12 counts and the docked/island state of each new territory."""
    n = len(P); M = np.zeros((n, 12), np.int64); rs = np.random.RandomState(20261205)
    added = cnt[:, 1:].sum(1)
    new_regs = [i for i, r in enumerate(regions) if r['state'] == 'new']
    new_regs.sort(key=lambda i: -regions[i]['n_cells'])
    big = [2, 7, 10]; small = [0, 5, 9]
    plan = {}
    for j, ri in enumerate(new_regs): plan[ri] = big[j] if j < 3 else small[(j - 3) % 3]
    is_new = np.array([regions[r]['state'] == 'new' for r in reg])
    for ri, m in plan.items():
        sel = reg == ri; M[sel, m] = added[sel]
    # docked or island: the territory's nearest existing land, in hexagon steps (docked: 3 or fewer)
    qa, ra = P['q'].astype(int), P['r'].astype(int); base_ix = np.where(~is_new)[0]
    docked = {}
    for ri in plan:
        k = np.where(reg == ri)[0]
        dq = qa[k][:, None] - qa[base_ix][None, :]; dr = ra[k][:, None] - ra[base_ix][None, :]
        docked[ri] = int((np.abs(dq) + np.abs(dr) + np.abs(dq + dr)).min() // 2)
    # sprinkled real arrivals in existing cells
    sp = [1, 3, 4, 8, 11]; size = np.array([1.0, 0.45, 2.2, 0.8, 0.12])
    F = np.stack([smooth_field(x, y, 100 + m) for m in sp], 1)
    W = size[None, :] * np.exp(2.2 * F)
    for k in np.where(~is_new & (added > 0))[0]:
        p = W[k] / W[k].sum(); M[k, sp] += rs.multinomial(int(added[k]), p)
    # July: thin synthetic sprinkle
    base = np.where(~is_new)[0]; pick = base[rs.rand(len(base)) < 0.4]
    M[pick, 6] += rs.randint(1, 4, len(pick))
    return M, plan, docked


def build_monet(out_root):
    bundle = f'{HX}/monet104-plus8'
    C, ids = window(bundle, 135, 90)
    CL = json.load(open(os.path.join(bundle, 'clusters.json')))
    new_ids = [i for i in ids if CL[i]['state'] == 'new']; base_ids = [i for i in ids if CL[i]['state'] != 'new']
    spec = dict(bundle=bundle, title='MONET plus 8: 17 regions around "Domestic genre scenes", engravings added as new territories and sprinkled through existing cells',
                clusters=ids, highlight=dict(kind='additions', label='Pictures added in the update', short='Added pictures'),
                members_near=(new_ids[0], base_ids[0]), focus=new_ids[0])
    BF.build('monet', spec, out_root)
    out = os.path.join(out_root, 'monet'); sel = selection(C, ids)
    man = json.load(open(os.path.join(out, 'manifest.json'))); cells = json.load(open(os.path.join(out, 'cells.json')))
    cnt, bman = monet_counts(bundle, sel)
    assert (cnt.sum(1) == C['n'][sel]).all(), 'member counts disagree with cells.bin'
    P = C[sel]; reg = np.array(cells['reg']); x, y = BF.axial_xy(P['q'].astype(float), P['r'].astype(float))
    M, plan, docked = simulate_months(P, cnt, reg, man['regions'], x, y)
    present = [c for c in range(9) if cnt[:, c].sum() > 0]
    cols = bman['collections']
    scen = [
        dict(id='months', name='Twelve monthly additions (simulated)', kind='cyclic', real=False, groups=[dict(key=m[:3].lower(), name=m, short=m[:3]) for m in MONTHS],
             rest_name='original pictures', counts=M, rest=cnt[:, 0],
             note=f'Simulated on the real map, from where pictures really arrived in this patch. {len(plan)} new territories (real British Library regions; {sum(d <= 3 for d in docked.values())} docked within 3 cells of existing land, {sum(d > 3 for d in docked.values())} islands further out) each land whole in one month: the three largest in March, August and November, the rest in January, June and October. The real pictures added inside existing cells are split between February, April, May, September and December by smooth map-anchored fields, with very different month sizes. July is a thin synthetic sprinkle: 1 to 3 pictures in 40% of existing cells. The original collection is the ground.',
             territories=[dict(region=man['regions'][ri]['name'], month=MONTHS[m], steps_to_land=docked[ri]) for ri, m in plan.items()]),
        dict(id='collections', name='Collections in this patch (real)', kind='unordered', real=True,
             groups=[dict(key=cols[c]['key'], name=cols[c]['name'], short=cols[c]['key']) for c in present if c],
             rest_name='original pool', counts=cnt[:, [c for c in present if c]], rest=cnt[:, 0],
             note='Real: every picture\'s collection, from the bundle\'s members file, with the original pool as the ground. The added collections are a thin minority except in their own territories.'),
        dict(id='added', name='Added pictures against the original (real)', kind='subset', real=True,
             groups=[dict(key='added', name='Added in the update', short='added'), dict(key='original', name='Original collection', short='original')],
             rest_name='', counts=np.stack([cnt[:, 1:].sum(1), cnt[:, 0]], 1), rest=np.zeros(len(sel), np.int64),
             note='Real: production\'s "Light the additions" on this patch.'),
    ]
    write_scenarios(out, scen)


# ---- the whole MONET map at coarse level 4 -----------------------------------------------------------------------------
def coarse(q, r, L):
    s = 1 << L; x = q / s; z = r / s; y = -x - z
    rx = np.floor(x + 0.5); ry = np.floor(y + 0.5); rz = np.floor(z + 0.5)
    dx = np.abs(rx - x); dy = np.abs(ry - y); dz = np.abs(rz - z)
    a = (dx > dy) & (dx > dz); b = ~a & (dy > dz)
    rx = np.where(a, -ry - rz, rx); rz = np.where(~a & ~b, -rx - ry, rz)
    return rx.astype(np.int32), rz.astype(np.int32)


def build_world(out_root, L=4):
    t0 = time.time(); bundle = f'{HX}/monet104-plus8'; out = os.path.join(out_root, 'world'); os.makedirs(out, exist_ok=True)
    man = json.load(open(os.path.join(bundle, 'manifest.json'))); C = np.fromfile(os.path.join(bundle, 'cells.bin'), BF.DT)
    FA = json.load(open(os.path.join(bundle, 'families.json'))); CL = json.load(open(os.path.join(bundle, 'clusters.json')))
    n = len(C); idx = np.fromfile(os.path.join(bundle, man['members']['index']), '<u8')
    per = np.diff(idx) // 8
    coll = np.empty(int(idx[-1] // 8), np.uint8); pos = 0
    for sh in man['files']['members']['shards']:
        b = np.fromfile(os.path.join(bundle, sh['url']), np.uint8); m = len(b) // 8
        coll[pos:pos + m] = b[4::8][:m]; pos += m
    cell = np.repeat(np.arange(n, dtype=np.int32), per.astype(np.int64))
    cc = np.bincount(cell.astype(np.int64) * 9 + coll, minlength=n * 9).reshape(n, 9); del cell, coll
    assert (cc.sum(1) == C['n']).all()
    Q, R = coarse(C['q'].astype(np.int64), C['r'].astype(np.int64), L)
    key = (Q + 4096) * 8192 + (R + 4096); uk, inv = np.unique(key, return_inverse=True); g = len(uk)
    gq = (uk // 8192 - 4096).astype(int); gr = (uk % 8192 - 4096).astype(int)
    G = np.zeros((g, 9), np.int64); np.add.at(G, inv, cc)
    fam = np.array([CL[c]['family'] for c in range(len(CL))])[C['cl']]
    FG = np.zeros((g, len(FA)), np.int64); np.add.at(FG, (inv, fam), C['n'].astype(np.int64))
    gfam = FG.argmax(1)
    tot = G.sum(1); w = C['n'].astype(float)
    rgb = np.stack([np.bincount(inv, C[ch] * w, g) / np.maximum(np.bincount(inv, w, g), 1) for ch in 'RGB'], 1).astype(int)
    used = sorted(set(gfam.tolist()), key=lambda f: -FG[:, f].sum()); floc = {f: i for i, f in enumerate(used)}
    reg = np.array([floc[f] for f in gfam])
    order = np.lexsort((gq, gr, reg)); gq, gr, reg, G, tot, rgb, gfam = gq[order], gr[order], reg[order], G[order], tot[order], rgb[order], gfam[order]
    xs, ys = BF.axial_xy(gq.astype(float), gr.astype(float))
    newfam = {f for f in range(len(FA)) if all(CL[c]['state'] == 'new' for c in FA[f]['clusters'])}

    def wrap(name):
        w = name.split();
        if len(name) < 16 or len(w) < 2: return [name]
        best = min(range(1, len(w)), key=lambda i: abs(len(' '.join(w[:i])) - len(' '.join(w[i:]))))
        return [' '.join(w[:best]), ' '.join(w[best:])]
    regions = []
    for f in used:
        i = floc[f]; m = reg == i; mx, my = xs[m].mean(), ys[m].mean(); k = np.argmin(np.hypot(xs[m] - mx, ys[m] - my))
        regions.append(dict(i=i, id=int(f), name=FA[f]['name'], family=i, n=int(tot[m].sum()), n_cells=int(m.sum()), state='new' if f in newfam else 'base', weak=0,
                            mix={}, centre=[float(mx), float(my)], label=dict(lines=wrap(FA[f]['name']), anchor=[float(xs[m][k]), float(ys[m][k])], scale=1)))
    families = [dict(i=r['i'], id=r['id'], name=r['name'], n=r['n'], n_regions_total=1, regions=[r['i']], label=dict(lines=r['label']['lines'], anchor=r['label']['anchor'])) for r in regions]
    land = {r['i']: {(int(a), int(b)) for a, b, c in zip(gq, gr, reg) if c == r['i']} for r in regions}
    cty = BF.countries(land, 2)
    geometry = dict(lattice='corner lattice', regions=[BF.loops_of(land[i]) for i in range(len(regions))], countries=[BF.loops_of(cty[i]) for i in range(len(regions))], country_radius=2)
    arr = np.round(255 * G[:, 1:].sum(1) / np.maximum(tot, 1)).astype(int)
    cells = dict(q=gq.tolist(), r=gr.tolist(), reg=reg.tolist(), n=np.minimum(tot, 65535).tolist(), rgb=((rgb[:, 0] << 16) | (rgb[:, 1] << 8) | rgb[:, 2]).tolist(),
                 fl=(G[:, 1:].sum(1) > 0).astype(int).tolist(), arr=arr.tolist(), coll=G.argmax(1).tolist(), hl=arr.tolist(), holds=(G[:, 1:].sum(1) > 0).astype(int).tolist(), ref=[0] * g)
    lo, hi = float(np.percentile(tot, 2)), float(np.percentile(tot, 99.5))
    manifest = dict(format='hexmap-design-fixture-2', name='world', kind='pictures', title=f'MONET plus 8, the whole map: {g:,} coarse hexagons of 16 x 16 cells (level {L})',
                    source='monet104-plus8', noun=['picture', 'pictures'], districts=[], built=time.strftime('%Y-%m-%d %H:%M'), n_cells=g,
                    bounds=[float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())],
                    count=dict(min=int(tot.min()), median=float(np.median(tot)), max=int(tot.max()), p995_bundle=hi, lo=lo, hi=hi, note='counts per coarse hexagon (16 x 16 cells); clipped at 65,535'),
                    collections=[dict(id=c['id'], key=c['key'], name=c['name'], colour=c['colour'], kind=c['kind'], placement=c.get('placement')) for c in man['collections']],
                    highlight=dict(kind='additions', label='Pictures added in the update', short='Added pictures'), regions=regions, families=families,
                    focus_region=0, members={}, thumbs={}, named_zooms={}, far={}, coarse_level=L,
                    unit=f'one hexagon here = {1 << L} x {1 << L} cells of the real map (cube-rounded coarse hexagons, docs/hexmap-format.md)')
    json.dump(manifest, open(os.path.join(out, 'manifest.json'), 'w'), separators=(',', ':'))
    json.dump(cells, open(os.path.join(out, 'cells.json'), 'w'), separators=(',', ':'))
    json.dump(geometry, open(os.path.join(out, 'geometry.json'), 'w'), separators=(',', ':'))
    cols = man['collections']
    scen = [dict(id='collections', name='Eight added collections on the original, the whole map (real)', kind='unordered', real=True,
                 groups=[dict(key=c['key'], name=c['name'], short=c['key']) for c in cols[1:]], rest_name='original pool', counts=G[:, 1:], rest=G[:, 0],
                 note='Real: every picture\'s collection summed over coarse hexagons of 16 x 16 cells. The original pool (97.8% of the pictures) is the ground, not a group: given a colour it would paint the whole map. Seven of the eight added collections are far islands; Prelinger is docked; British Library engravings are also sprinkled through thousands of existing cells.'),
            dict(id='added', name='Added pictures against the original (real)', kind='subset', real=True,
                 groups=[dict(key='added', name='Added in the update', short='added'), dict(key='original', name='Original collection', short='original')],
                 rest_name='', counts=np.stack([G[:, 1:].sum(1), G[:, 0]], 1), rest=np.zeros(g, np.int64), note='Real.')]
    write_scenarios(out, scen)
    print(f'world: {g} coarse cells, {len(regions)} regions, {time.time() - t0:.1f}s')


# ---- British Library: twelve periods ------------------------------------------------------------------------------------
def build_bl1m(out_root):
    bundle = f'{HX}/bl1m'; C, ids = window(bundle, 127, 55)
    spec = dict(bundle=bundle, title='British Library 1.08M: 13 regions of ornament, music and marks', clusters=ids,
                highlight=dict(kind='facet', facet='year', range=[1860, 1880], label='Pictures published 1860 to 1879 (the year filter)', short='Published 1860-1879'),
                members_near=(ids[0], ids[1]), focus=ids[0])
    BF.build('bl1m', spec, out_root)
    out = os.path.join(out_root, 'bl1m'); sel = selection(C, ids)
    Y = np.fromfile(os.path.join(bundle, 'baked/facets/year.bin'), '<u2').reshape(len(C), -1)[sel].astype(np.int64)
    grp = [list(range(0, 13))] + [[i] for i in range(13, 23)] + [[23]]
    names = ['before 1800'] + [f'{1800 + 10 * i}s' for i in range(10)] + ['1900 and later']
    P = np.stack([Y[:, g].sum(1) for g in grp], 1)
    scen = [dict(id='periods', name='Twelve periods of publication (real)', kind='ordered', real=True,
                 groups=[dict(key=f'p{i}', name=nm, short=nm.replace(' and later', '+').replace('before ', '<')) for i, nm in enumerate(names)],
                 rest_name='pictures with no year', counts=P, rest=Y[:, -1],
                 note='Real: the bundle\'s decade facet re-binned to twelve periods (everything before 1800 is one period: it holds 1.5% of the map). Ordered, not cyclic.'),
            dict(id='subset', name='Published 1860-1879 against the rest (real)', kind='subset', real=True,
                 groups=[dict(key='in', name='Published 1860-1879', short='1860-79'), dict(key='out', name='Other years', short='other')],
                 rest_name='', counts=np.stack([Y[:, 19:21].sum(1), Y.sum(1) - Y[:, 19:21].sum(1)], 1), rest=np.zeros(len(sel), np.int64), note='Real: production\'s year filter.')]
    write_scenarios(out, scen)


# ---- OpenAlex: fields, periods, the joint table ---------------------------------------------------------------------
def build_openalex(out_root):
    bundle = f'{HX}/openalex125m'; C, ids = window(bundle, 415, 70)
    spec = dict(bundle=bundle, title='OpenAlex 125M: 6 regions around "Signal Processing & Control"', clusters=ids, highlight=None, focus=ids[0])
    BF.build('openalex', spec, out_root)
    out = os.path.join(out_root, 'openalex'); sel = selection(C, ids); n = len(sel)
    man = json.load(open(os.path.join(bundle, 'manifest.json'))); fac = man['baked']['facets']
    V = fac['field']['values']; nf = len(V) + 1
    Fd = np.fromfile(os.path.join(bundle, fac['field']['file']), '<u2').reshape(len(C), -1)[sel].astype(np.int64)
    top = list(np.argsort(-Fd[:, :len(V)].sum(0))[:9])
    other = [i for i in range(len(V)) if i not in top]
    fgroups = top + [other]
    FC = np.stack([Fd[:, g].sum(1) if isinstance(g, list) else Fd[:, g] for g in fgroups], 1)
    Yd = np.fromfile(os.path.join(bundle, fac['year']['file']), '<u2').reshape(len(C), -1)[sel].astype(np.int64)
    ybins = fac['year']['bins']; ygrp = [[0, 1]] + [[i] for i in range(2, 13)]
    ynames = ['before 1960'] + ybins[2:13]
    YC = np.stack([Yd[:, g].sum(1) for g in ygrp], 1)
    # the joint table: per cell (code, count), code = year column + 14 * field column
    J = json.load(open(os.path.join(bundle, 'baked/facets/joint.json'))); BJ = json.load(open(os.path.join(bundle, 'baked/blocks.json')))
    pos = {int(c): k for k, c in enumerate(sel)}; JT = np.zeros((n, 10, 12), np.int64)
    ycol = np.full(14, -1);
    for gi, g in enumerate(ygrp):
        for b in g: ycol[b] = gi
    fcol = np.full(27, -1)
    for gi, g in enumerate(fgroups):
        for b in (g if isinstance(g, list) else [g]): fcol[b] = gi
    want = {(int(q) // BJ['block'], int(r) // BJ['block']) for q, r in zip(C['q'][sel], C['r'][sel])}
    with open(os.path.join(bundle, J['blocks']['file']), 'rb') as fz, open(os.path.join(bundle, 'baked/cells.blk.idx'), 'rb') as fi:
        for j, b in enumerate(BJ['blocks']):
            if (b['bq'], b['br']) not in want: continue
            fi.seek(b['idx'][0]); orig = np.frombuffer(fi.read(b['idx'][1]), '<u4')
            o, ln = J['blocks']['ranges'][j]; fz.seek(o); raw = zlib.decompress(fz.read(ln), 31)
            npairs = np.frombuffer(raw[:2 * len(orig)], '<u2'); pr = np.frombuffer(raw[2 * len(orig):], '<u2').reshape(-1, 2)
            start = np.concatenate([[0], np.cumsum(npairs.astype(np.int64))]).astype(np.int64)
            for k2, ci in enumerate(orig.tolist()):
                k = pos.get(ci)
                if k is None: continue
                for code, ct in pr[start[k2]:start[k2 + 1]]:
                    yc, fc = int(code) % 14, int(code) // 14
                    if ycol[yc] >= 0 and fcol[fc] >= 0: JT[k, fcol[fc], ycol[yc]] += int(ct)
    fg = [dict(key=f'f{i}', name=V[g] if not isinstance(g, list) else 'Other fields', short=(V[g] if not isinstance(g, list) else 'Other')) for i, g in enumerate(fgroups)]
    scen = [dict(id='fields', name='Top nine fields of study + other (real)', kind='unordered', real=True, groups=fg, rest_name='works with no field', counts=FC, rest=Fd[:, -1],
                 note='Real: OpenAlex\'s field of each work (26 fields; the nine largest in this patch, the other 17 together).'),
            dict(id='periods', name='Twelve periods of publication (real)', kind='ordered', real=True,
                 groups=[dict(key=f'y{i}', name=nm, short=nm.replace(' and later', '+').replace('before ', '<')) for i, nm in enumerate(ynames)],
                 rest_name='works with no year', counts=YC, rest=Yd[:, 13],
                 note='Real: the bundle\'s year facet (before 1950, 1950s ... 2020-2024, 2025 and later) with the two earliest bins joined: twelve unequal periods, as production bakes them (decades, then five-year spans; the last one a partial year).'),
            dict(id='overlay', name='Field x period: a group and a filter at once (real)', kind='overlay', real=True, groups=fg,
                 bins=[dict(key=f'y{i}', name=nm) for i, nm in enumerate(ynames)], rest_name='', counts=JT.reshape(n, -1), rest=np.zeros(n, np.int64),
                 note='Real: the exact joint table (joint.blk.gzm), cells x 10 fields x 12 periods: the field is the hue, the period range a filter.'),
            dict(id='subset', name='Published 2020 or later against the rest (real)', kind='subset', real=True,
                 groups=[dict(key='in', name='Published 2020 or later', short='2020+'), dict(key='out', name='Earlier', short='earlier')],
                 rest_name='', counts=np.stack([Yd[:, 11:13].sum(1), Yd[:, :11].sum(1)], 1), rest=np.zeros(n, np.int64), note='Real: production\'s year filter.')]
    assert JT.sum() > 0.9 * FC.sum() * 0.9, 'joint table looks empty'
    write_scenarios(out, scen)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('which', choices=['monet', 'world', 'bl1m', 'openalex', 'all'])
    ap.add_argument('--out', default=OUT)
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)
    todo = ['monet', 'world', 'bl1m', 'openalex'] if a.which == 'all' else [a.which]
    for k in todo: globals()['build_' + k](a.out)
