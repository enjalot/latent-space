"""The steps of `python -m hexmap`, for the base bundle (`--target base`) and the update bundle (`--target update`).

  prep      caches of built vector segments; copies of vectors the recipe cannot read
  map       base: the recipe map (hexmap.recipe). update: `basemap.recipe update` once per addition, in config order
  layout    base: clusters, families, leaf layout. update: new clusters (the recipe's display rooms), families, patches
  stores    thumbnail stores of the collections in the target
  names     cluster and family names (hexmap.naming)
  bundle    the hexmap-2 bundle (hexmap.writer)
  bake      baked geometry and labels (hexmap.bake)
  info      per-picture records (hexmap.info)
  verify    checks (hexmap.verify)
  score     wider score per collection (exact truth on the device; hexmap.verify.score)
"""
from __future__ import annotations

import json
import math
import shutil
import time
from pathlib import Path

import numpy as np

from . import hexlib as H
from . import layout as LY
from . import recipe as RC
from . import text as TX
from .hexlib import log

ALL = ('map', 'layout', 'stores', 'names', 'bundle', 'bake', 'info', 'facets', 'verify')
ALL_TEXT = ('map', 'layout', 'celltext', 'names', 'bundle', 'bake', 'info', 'facets', 'verify')     # `[map] kind = "text"` (hexmap.text)


def jdump(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, indent=1, default=lambda o: o.item() if hasattr(o, 'item') else str(o)))


def jload(p, d=None):
    p = Path(p); return json.loads(p.read_text()) if p.exists() else d


def colls(cfg, target):
    """Collections of a target in store-id order: the base first, then the additions (update target)."""
    return [cfg.base()] + (cfg.additions() if target == 'update' else [])


# ------------------------------------------------------------------ map
def step_map(cfg, target):
    RC.use_basemap(cfg)
    if target == 'base':
        return RC.build_map(cfg)
    w = cfg.target_work('update'); w.mkdir(parents=True, exist_ok=True); prev = cfg.work / 'map'; steps = jload(w / 'sequence.json', {'steps': []})
    done = {s['key'] for s in steps['steps']}; r = cfg.sec('recipe'); u = cfg.sec('update')
    for i, c in enumerate(cfg.additions(), start=1):
        out = w / f'map-{i}-{c.key}'
        if c.key in done:
            prev = out; continue
        args = ['update', '--map', prev, '--out', out, '--vectors', *RC.vector_args(cfg, c), '--device', cfg.map['device'], '--seed', int(cfg.map['seed']),
                '--threads', cfg.threads]
        if r.get('settings'):
            args += ['--settings', r['settings']]
        t = time.monotonic()
        with RC.gpu(cfg, f'update-{c.key}'):
            RC.run_recipe(cfg, *args)
        doc = json.loads((out / 'update.json').read_text()); od = doc.get('outskirt_diag') or {}
        steps['steps'].append(dict(i=i, key=c.key, rows=doc['rows_added'], centroids_before=doc['centroids_before'], centroids_added=doc['centroids_added'],
                                   placement=od.get('placement_mode', 'none'), paired_with=od.get('paired_with'), far_ratio=od.get('far_ratio_d15_over_d_int'),
                                   seconds=round(time.monotonic() - t, 1), map=str(out)))
        jdump(w / 'sequence.json', steps)
        if not u.get('keep_intermediate', False) and prev != cfg.work / 'map':
            for f in ('layer.f32.npy', 'top15.i32.npy', 'cos1.f32.npy'):
                (prev / f).unlink(missing_ok=True)
        prev = out
    steps['final'] = str(prev); jdump(w / 'sequence.json', steps); return steps


# ------------------------------------------------------------------ layout
def step_layout(cfg, target):
    lay = cfg.sec('layout'); m = cfg.work / 'map'; w = cfg.target_work(target); w.mkdir(parents=True, exist_ok=True); p = w / 'layout.npz'
    if p.exists():
        log('layout exists'); return
    t0 = time.monotonic(); RC.use_basemap(cfg)
    if target == 'base':
        W = np.load(m / 'world.npz')['W'][:, :2]; mass = RC.finest_mass(m, len(W)); live = mass > 0
        K = int(lay['clusters']) or max(2, int(round(live.sum() / float(lay['cells_per_cluster']))))
        node_cl = LY.cut_clusters(W, mass, K, seed=int(cfg.map['seed']))
        u, inv = np.unique(node_cl[live], return_inverse=True)
        if len(u) != int(node_cl.max()) + 1:                      # clusters made only of empty centroids: renumber
            remap = np.full(int(node_cl.max()) + 1, -1, np.int64); remap[u] = np.arange(len(u)); node_cl = remap[node_cl]
        K = int(node_cl[live].max()) + 1
        cmass, ccen, _ = LY.cluster_centres(W, mass, np.maximum(node_cl, 0), K)
        nf = int(lay['families']) or int(np.clip(round(math.sqrt(K)), 2, 60))
        fam = LY.cut_families(ccen, cmass, nf, seed=int(cfg.map['seed']))
        S = float(lay['scale']) if lay.get('scale') else None; sc = None
        if S is None:
            S, sc = LY.choose_scale(W[live], node_cl[live], lay['scale_ladder'], int(lay['ladder_clusters']), cfg.threads)
        L = LY.base_layout(W, mass, node_cl, fam, S, f=float(lay['expand']), workers=cfg.threads)
        chk = H.territory_checks(L['cq'], L['cr'], L['ccl'])
        np.savez(p, node_cl=node_cl, **L)
        jdump(w / 'layout.json', dict(cells=int(live.sum()), clusters=K, families=nf, S=S, scale=sc, spacing_iterations=int(L['spacing_iterations']),
                                      territory_checks=chk, seconds=round(time.monotonic() - t0, 1),
                                      rows_per_cell=dict(median=float(np.median(mass[live])), p95=float(np.percentile(mass[live], 95)), max=int(mass.max()))))
        return
    # update: new clusters are the recipe's balanced display rooms of the new centroids
    B = dict(np.load(cfg.target_work('base') / 'layout.npz')); seq = jload(w / 'sequence.json'); fm = Path(seq['final'])
    K0 = len(B['cell_of_cent']); W = np.load(fm / 'world.npz')['W'][:, :2]; rz = np.load(fm / 'rooms.npz'); disp = rz['node_room_display'][K0:]
    I0 = RC.finest_of_rows(fm); n_base = len(RC.finest_of_rows(m)); c0 = I0[n_base:]
    mass_new = np.bincount(c0[c0 >= K0] - K0, minlength=len(W) - K0)
    u, ncl_new = np.unique(disp, return_inverse=True)
    coll_of_cent = np.zeros(len(W) - K0, np.int64); island = {}; nf_b = int(B['fam'].max()) + 1
    for s in seq['steps']:
        a = s['centroids_before'] - K0; coll_of_cent[a:a + s['centroids_added']] = s['i']
        if 'outskirt' in s['placement']:
            island[s['i']] = nf_b + len(island)
    Kn = len(u); coll_of_new = np.zeros(Kn, np.int64); np.maximum.at(coll_of_new, ncl_new, coll_of_cent)
    S = float(B['S']); base = dict(cq=B['cq'], cr=B['cr'], ccl=B['ccl'], fam=B['fam'], pre_q=B['pre_q'], pre_r=B['pre_r'], base_mean=B['base_mean'], f=float(B['f']))
    U = LY.update_layout(base, W[K0:], mass_new, ncl_new, coll_of_new, island, S, workers=cfg.threads)
    chk = H.territory_checks(U['cq'], U['cr'], U['ccl'])
    np.savez(p, ncl_new=ncl_new, coll_of_new=coll_of_new, K0=K0, n_base=n_base, **U)
    jdump(w / 'layout.json', dict(new_cells=int(len(U['cq']) - U['n_cells_base']), new_clusters=Kn, island_families={str(k): v for k, v in island.items()},
                                  territory_checks=chk, seconds=round(time.monotonic() - t0, 1)))


# ------------------------------------------------------------------ stores
def step_stores(cfg, target):
    from .thumbs import write_store
    if TX.is_text(cfg):
        log('text map: no thumbnail stores'); return
    for c in colls(cfg, target):
        n = n_rows(cfg, c); write_store(cfg, c, n, threads=cfg.threads)


def n_rows(cfg, c):
    if c.vectors:
        from .adapters import open_vectors
        return len(open_vectors(c.vectors))
    if c.get('rows') is not None:
        return int(c.get('rows'))
    t = c.get('text')
    if t and t.get('offsets'):
        return int(Path(t['offsets']).stat().st_size // 8) - 1
    return int(len(np.load(cfg.work / 'map' / 'layer.f32.npy', mmap_mode='r')))


# ------------------------------------------------------------------ assembled rows (names and bundle use it)
def assemble(cfg, target):
    from . import thumbs as T
    m = cfg.work / 'map'; L = dict(np.load(cfg.target_work(target) / 'layout.npz')); B = L if target == 'base' else dict(np.load(cfg.target_work('base') / 'layout.npz'))
    cs = colls(cfg, target); refs = []; hass = []; counts = []
    for i, c in enumerate(cs):
        if TX.is_text(cfg):                                    # a text map's ref is the row number in its collection (coll stored separately in MEM)
            k = n_rows(cfg, c); r, h = np.arange(k, dtype=np.uint32), np.ones(k, bool)
        else:
            r, h = T.refs(cfg, c, i)
        refs.append(r); hass.append(h); counts.append(len(r))
    n = sum(counts); off = np.r_[0, np.cumsum(counts)]
    coll = np.repeat(np.arange(len(cs)), counts).astype(np.uint8)
    local_dt = np.int32 if max(counts) < (1 << 31) else np.int64
    local = np.concatenate([np.arange(k, dtype=local_dt) for k in counts])
    ref = np.concatenate(refs); has = np.concatenate(hass)
    if target == 'base':
        I0 = RC.finest_of_rows(m)
        row_cell = np.empty(n, np.int32)
        coc_b = B['cell_of_cent'].astype(np.int32)
        for a in range(0, n, 1 << 24):
            b = min(n, a + (1 << 24)); row_cell[a:b] = coc_b[I0[a:b]]
        pos = np.load(m / 'layer.f32.npy', mmap_mode='r')[:, :2]
    else:
        seq = jload(cfg.target_work('update') / 'sequence.json'); fm = Path(seq['final']); I0 = RC.finest_of_rows(fm); K0 = int(L['K0'])
        coc = B['cell_of_cent'].astype(np.int32).copy(); dead = np.flatnonzero(coc < 0)
        if len(dead):                         # an arrival nearest a base centroid with no base rows joins the nearest live one of its cluster
            Wb = np.load(m / 'world.npz')['W'][:, :2]
            for d in dead:
                cand = np.flatnonzero((B['node_cl'] == B['node_cl'][d]) & (B['cell_of_cent'] >= 0)); coc[d] = B['cell_of_cent'][cand[np.argmin(((Wb[cand] - Wb[d]) ** 2).sum(1))]]
        con = L['cell_of_new'].astype(np.int32)
        row_cell = np.empty(n, np.int32)
        for a in range(0, n, 1 << 24):
            b = min(n, a + (1 << 24)); sl = I0[a:b]; old = sl < K0
            rc_sl = np.empty(b - a, np.int32); rc_sl[old] = coc[sl[old]]; rc_sl[~old] = con[sl[~old] - K0]
            row_cell[a:b] = rc_sl
        pos = np.load(fm / 'layer.f32.npy', mmap_mode='r')[:, :2]
    assert len(row_cell) == n == len(pos), (len(row_cell), n, len(pos)); assert (row_cell >= 0).all()
    return dict(L=L, B=B, cs=cs, n=n, off=off, coll=coll, local=local, ref=ref, has=has, row_cell=row_cell, pos=pos, counts=counts,
                n_base=counts[0], K=int(L['ccl'].max()) + 1)


def collections_table(cfg, cs, counts, target):
    seq = jload(cfg.target_work('update') / 'sequence.json', {'steps': []}) if target == 'update' else {'steps': []}
    modes = {s['key']: s['placement'] for s in seq['steps']}; out = []
    for i, c in enumerate(cs):
        pl = modes.get(c.key) or ''
        placement = None if c.role == 'base' else ('island' if 'outskirt_new_island' in pl else 'beside an earlier island' if 'outskirt_paired' in pl else 'docked')
        rec = dict(id=i, key=c.key, name=c.name, n=int(counts[i]), kind='base' if c.role == 'base' else ('far' if placement != 'docked' else 'near'),
                   colour=c.get('colour', '#c8ccd4'), licence=c.get('licence', 'see source'), licence_status=c.get('licence_status', 'unclear'),
                   commercial_ok=bool(c.get('commercial_ok', False)))
        rec.update({k: v for k, v in collection_info(c).items() if k in CREDIT_KEYS})
        if placement:
            rec['placement'] = placement
        out.append(rec)
    return out


# ------------------------------------------------------------------ names
def step_names(cfg, target):
    from . import naming as NM
    from .adapters import Records
    from .thumbs import Reader, manifest_store
    w = cfg.target_work(target)
    if (w / 'names.json').exists():
        log('names exist'); return
    A = assemble(cfg, target); L = A['L']; K = A['K']; cs = A['cs']
    if TX.is_text(cfg):
        TX.text_names(cfg, A, w, target=target); return
    cl_of_row = L['ccl'][A['row_cell']]; fam = L['fam']
    ident = np.empty(A['n'], np.int64)
    for i, c in enumerate(cs):
        a, b = A['off'][i], A['off'][i + 1]; st = jload(cfg.work / 'stores' / c.key / 'store.json')
        ident[a:b] = (A['ref'][a:b] & ((1 << 28) - 1)).astype(np.int64) if st['kind'] == 'existing' else np.arange(b - a)
    labels = []
    for c in cs:
        lab = c.meta.get('label')
        if lab and c.meta:
            R = None
            def f(rows, field=None, c=c, lab=lab, box={}):
                if 'R' not in box:
                    box['R'] = records_for(cfg, c)
                return box['R'].labels(rows, field or lab)
            labels.append(f)
        else:
            labels.append(None)
    cnt = np.bincount(L['ccl'], minlength=K); cs_start = np.r_[0, np.cumsum(cnt)]
    order = np.argsort(A['row_cell'], kind='stable'); starts = np.searchsorted(A['row_cell'][order], np.arange(len(L['cq']) + 1))
    from .writer import cluster_reps
    reps = cluster_reps(order, starts, cs_start, A['has'], A['ref'], k=16)
    dom = np.zeros((K, len(cs)), np.int64); np.add.at(dom, (cl_of_row, A['coll'].astype(np.int64)), 1)
    nbr = neighbours(L['cq'], L['cr'], L['ccl'], K)
    ctx = dict(target=target, K=K, fam=fam, cl_of_row=cl_of_row, coll=A['coll'], ident=ident, local=A['local'], ref=A['ref'], has=A['has'],
               collections=[dict(c.raw, key=c.key, name=c.name, role=c.role) for c in cs], cluster_collection=dom.argmax(1), labels=labels,
               n_per_cluster=dom.sum(1), neighbours=nbr, rep_refs=reps, cells_of_cluster=[np.arange(cs_start[k], cs_start[k + 1]) for k in range(K)],
               island_family={int(v): int(k) for k, v in (jload(w / 'layout.json', {}).get('island_families') or {}).items()})
    if target == 'update':                                     # base clusters and families keep the base bundle's names
        bb = cfg.bundle_dir('base'); bcl = json.loads((bb / 'clusters.json').read_text()); bfam = json.loads((bb / 'families.json').read_text())
        ctx['prefill'] = {c['id']: (c['name'], {k: c[k] for k in ('name_overlap', 'name_from', 'name_weak', 'name_old') if k in c}) for c in bcl}
        ctx['prefill_families'] = {f['id']: f['name'] for f in bfam}
    stores = [manifest_store(cfg, jload(cfg.work / 'stores' / c.key / 'store.json'), i, cfg.bundle_dir(target)) for i, c in enumerate(cs)]
    NM.name_all(cfg, ctx, Reader(stores), w)


def neighbours(cq, cr, ccl, K, k=6):
    xy = H.hex_center(cq, cr); n = np.bincount(ccl, minlength=K)
    cen = np.stack([np.bincount(ccl, weights=xy[:, j], minlength=K) for j in range(2)], 1) / np.maximum(n, 1)[:, None]
    from scipy.spatial import cKDTree
    _, idx = cKDTree(cen).query(cen, k=min(k + 1, K)); return [list(map(int, r[1:])) for r in np.atleast_2d(idx)]


def records_for(cfg, c):
    from .adapters import Records
    if not c.meta:
        return None
    keys = None
    if c.meta.get('key') == 'thumb':
        keys = (np.load(cfg.work / 'stores' / c.key / 'payload.u32.npy')).astype(np.uint64)
    return Records(c.meta, thumb_keys=keys)


# ------------------------------------------------------------------ bundle
def step_bundle(cfg, target):
    from . import writer as WR
    from .thumbs import manifest_store
    out = cfg.bundle_dir(target)
    if (out / 'manifest.json').exists() and not cfg.raw.get('_force'):
        log(f'bundle {out.name} exists'); return
    A = assemble(cfg, target); L = A['L']; K = A['K']; cs = A['cs']; nm = jload(cfg.target_work(target) / 'names.json')
    cq, cr, ccl, fam = L['cq'], L['cr'], L['ccl'], L['fam']; nc = len(cq)
    order, starts = WR.member_order(A['row_cell'], nc, A['pos'], n_base=A['n_base'] if target == 'update' else None, has=A['has'])
    cs_start = np.r_[0, np.cumsum(np.bincount(ccl, minlength=K))]
    reps = WR.cluster_reps(order, starts, cs_start, A['has'], A['ref'])
    M = np.zeros((K, len(cs)), np.int64)
    ccl32 = ccl.astype(np.int32)
    for a in range(0, A['n'], 1 << 24):
        b = min(A['n'], a + (1 << 24))
        np.add.at(M, (ccl32[A['row_cell'][a:b]], A['coll'][a:b].astype(np.int32)), 1)
    mix = [{cs[j].key: int(M[k, j]) for j in range(len(cs)) if M[k, j]} for k in range(K)]
    K_b = int(L['K_b']) if target == 'update' else K
    cl_in = []
    for k in range(K):
        e = dict(nm['extra'][k]); e.setdefault('name_overlap', 1.0); e['name_how'] = nm['how'][k]
        cl_in.append(dict(name=nm['clusters'][k], state='base' if k < K_b else 'new', rep=reps[k], **e))
    cl_rec = WR.cluster_records(cl_in, ccl, cq, cr, cs_start, fam, M.sum(1), K, mix)
    fams = WR.family_records(fam, nm['families'], cl_rec, cq, cr, ccl, int(fam.max()) + 1)
    text = {k: cfg.sec('text')[k] for k in ('noun', 'ramp') if cfg.sec('text').get(k)} if TX.is_text(cfg) else False      # {} = a text map with the defaults
    text = (text or True) if TX.is_text(cfg) else False
    stores = [] if text else [manifest_store(cfg, jload(cfg.work / 'stores' / c.key / 'store.json'), i, out) for i, c in enumerate(cs)]
    rep_from = None
    if target == 'update':
        bb = cfg.bundle_dir('base'); br = np.fromfile(bb / 'cells.bin', WR.REC); nb = len(br)
        rep_from = (nb, br['rep_ref'], np.c_[br['cr'], br['cg'], br['cb']], br['packing'])
    title = cfg.map['title'] if target == 'base' else (cfg.sec('update').get('title') or cfg.map['title'])
    scores = dict(map=jload(cfg.work / 'map.json'), layout=jload(cfg.target_work(target) / 'layout.json'))
    names_note = cfg.sec('naming').get('note') or names_note_of(nm)
    WR.write_bundle(out, out.name, cq, cr, ccl, order, starts, A['pos'], A['ref'], A['coll'], A['has'], collections_table(cfg, cs, A['counts'], target),
                    cl_rec, fams, stores, scores=scores, built=dict(command=f'python -m hexmap bundle --target {target}', config=cfg.path.name, S=float(L['S']) if 'S' in L else None),
                    readme=cfg.sec('update' if target == 'update' else 'map').get('readme', ''), workers=cfg.threads,
                    base_rows=A['n_base'] if target == 'update' else None, rep_from=rep_from, title=title,
                    members_shard_bytes=int(float(cfg.sec('layout')['members_shard_mib']) * 2 ** 20), text=text, extra=dict(names_note=names_note, **({'credits_contact': cfg.map['credits_contact']} if cfg.map.get('credits_contact') else {})),
                    atlas_px=tuple(int(x) for x in (cfg.raw.get('atlas') or {}).get('sizes', WR.ATLAS_PX)))


def names_note_of(nm):
    c = nm['counts']; parts = []
    words = dict(carry='carried over from an earlier build of this map', labels="made from the collection's own labels", api='written by a vision model from sample pictures', districts='taken from their largest district',
                 ollama='written by a local text model from labels', placeholder='placeholders')
    for k, v in sorted(c.items(), key=lambda x: -x[1]):
        parts.append(f'{v} {words.get(k, k)}')
    return 'Region names: ' + '; '.join(parts) + '.'


# ------------------------------------------------------------------ bake, info
def step_bake(cfg, target):
    from .bake import bake
    bake(cfg.bundle_dir(target), workers=min(cfg.threads, 12))
    if TX.is_text(cfg):
        TX.bake_text(cfg, cfg.bundle_dir(target), target)


def step_index(cfg, target):
    """baked-5 index of existing optional files (far tiles, .gz copies) for an already baked bundle; nothing else changes."""
    from .bake import index_bundle
    index_bundle(cfg.bundle_dir(target))


def _ref_rows(cfg, cs):
    inv = []
    for i, c in enumerate(cs):                     # payload (shard << 14 | row) -> collection row
        if TX.is_text(cfg):
            break
        p = np.load(cfg.work / 'stores' / c.key / 'payload.u32.npy')
        # Fast path for large (>268M) representative-only stores: non-rep rows encode 0x80000000 | row_id directly!
        real_mask = (p & np.uint32(0x80000000)) == 0
        if not real_mask.all():
            real_rows = np.flatnonzero(real_mask).astype(np.int64)
            rp = p[real_rows].astype(np.int64); o = np.argsort(rp); inv.append((rp[o], real_rows[o]))
        else:
            p64 = p.astype(np.int64); o = np.argsort(p64); inv.append((p64[o], o))

    def local_of_ref(refs, coll):
        if not inv:                                # text map: the ref is the row
            return refs.astype(np.int64)
        refs_u = np.asarray(refs, np.uint32)
        direct = (refs_u & np.uint32(0x80000000)) != 0
        out = np.empty(len(refs_u), np.int64)
        if direct.any():
            out[direct] = (refs_u[direct] & np.uint32(0x7FFFFFFF)).astype(np.int64)
        rem = ~direct
        if rem.any():
            pay = (refs_u[rem].astype(np.int64) & ((1 << 28) - 1))
            rem_idx = np.flatnonzero(rem); rem_coll = coll[rem]
            for ci in np.unique(rem_coll):
                m = rem_coll == ci; ps, o = inv[int(ci)]; j = np.searchsorted(ps, pay[m]); out[rem_idx[m]] = o[j]
        return out
    return local_of_ref


def step_info(cfg, target):
    from .info import write_info
    bd = cfg.bundle_dir(target); man = json.loads((bd / 'manifest.json').read_text()); cs = colls(cfg, target)
    recs = [records_for(cfg, c) for c in cs]; local_of_ref = _ref_rows(cfg, cs)
    info_coll = {c.key: collection_info(c) for c in cs}
    reuse = None
    if target == 'update':
        bb = cfg.bundle_dir('base'); from .writer import Members
        bm = Members(bb); um = Members(bd); nb = len(bm.idx) - 1; same = np.diff(um.idx)[:nb] == np.diff(bm.idx); reuse = (bb, nb, same)
    write_info(cfg, bd, man, local_of_ref, recs, info_coll, reuse=reuse, workers=cfg.threads)


def step_facets(cfg, target):
    """Facet count tables (baked/facets/<key>.bin) and manifest.baked.facets from the config's [[facets]]; then the
    existing-files index (so the facet's .gz copy is listed). Changes no other file."""
    import gzip
    from .bake import index_bundle
    from .facets import write_facets
    bd = cfg.bundle_dir(target); man = json.loads((bd / 'manifest.json').read_text()); cs = colls(cfg, target)
    write_facets(cfg, bd, man, cs, [records_for(cfg, c) for c in cs], _ref_rows(cfg, cs))
    (bd / 'manifest.json').write_text(json.dumps(man, indent=1)); (bd / 'manifest.json.gz').write_bytes(gzip.compress((bd / 'manifest.json').read_bytes(), 9))
    index_bundle(bd)


def step_verify(cfg, target):
    from . import verify as V
    return V.run(cfg, target)


def step_score(cfg, target):
    from . import verify as V
    return V.score(cfg, target)


CREDIT_KEYS = ('credit', 'attribution', 'licence_url', 'home', 'description', 'noncommercial')


def collection_info(c):
    """A collection's credits as the manifest carries them (collections[] and baked.info.collections)."""
    d = dict(name=c.name, description=c.get('description'), home=c.get('home'), licence=c.get('licence'), licence_url=c.get('licence_url'),
             licence_status=c.get('licence_status', 'unclear'), attribution=c.get('attribution'), credit=c.get('credit'),
             noncommercial=bool(c.get('noncommercial', False)), commercial_ok=bool(c.get('commercial_ok', False)),
             fields=c.get('fields', []), missing=c.get('missing'))
    return {k: v for k, v in d.items() if v is not None}


def step_credits(cfg, target):
    """Rewrites only the credits in a built bundle's manifest (collections[], baked.info.collections, credits_contact)
    from the config; no other file changes."""
    import gzip
    bd = cfg.bundle_dir(target); man = json.loads((bd / 'manifest.json').read_text()); cs = {c.key: c for c in colls(cfg, target)}
    for rec in man['collections']:
        c = cs[rec['key']]; rec.update({k: v for k, v in collection_info(c).items() if k not in ('fields', 'missing', 'name')})
        rec['commercial_ok'] = bool(c.get('commercial_ok', False))
    if man.get('baked', {}).get('info'):
        man['baked']['info']['collections'] = {k: collection_info(c) for k, c in cs.items()}
    if cfg.map.get('credits_contact'):
        man['credits_contact'] = cfg.map['credits_contact']
    (bd / 'manifest.json').write_text(json.dumps(man, indent=1)); (bd / 'manifest.json.gz').write_bytes(gzip.compress((bd / 'manifest.json').read_bytes(), 9))
    log(f'credits rewritten in {bd.name}/manifest.json')


def step_export_names(cfg, target):
    """Writes the bundle's cluster and family names to `[naming] names_file` (base) / `names_file_update` (update)."""
    nm = cfg.sec('naming'); p = nm.get('names_file_update' if target == 'update' else 'names_file')
    if not p:
        raise SystemExit('[naming] names_file / names_file_update is not set')
    bd = cfg.bundle_dir(target); cl = json.loads((bd / 'clusters.json').read_text()); fa = json.loads((bd / 'families.json').read_text())
    keep = ('id', 'name', 'name_overlap', 'name_weak', 'name_how', 'state')
    jdump(p, dict(map=cfg.map['name'], bundle=bd.name, clusters=[{k: c[k] for k in keep if k in c} for c in cl], families=[dict(id=f['id'], name=f['name']) for f in fa]))
    log(f'names: {len(cl)} clusters, {len(fa)} families -> {p}')


def step_check(cfg, target):
    """Resolves the config without building: every input opens and has the expected row count."""
    from .adapters import open_vectors, open_thumbs
    out = {}
    for c in colls(cfg, target):
        from .adapters import vector_segments_to_build
        try:
            n = len(open_vectors(c.vectors)); vstate = 'ok'
        except FileNotFoundError:
            if not vector_segments_to_build(c.vectors):
                raise
            vstate = 'segment cache missing: `hexmap prep` rebuilds it'
            n = len(np.load(c.thumbs['rows'], mmap_mode='r')) if c.thumbs.get('rows') else None
        t = (n or 0) if TX.is_text(cfg) else len(open_thumbs(c.thumbs)); R = records_for(cfg, c); r = None
        if R is not None:
            r = (len(R.pos) if R.pos is not None else len(R.off) - 1) if R.kind == 'records' else len(next(iter(R.cols.values())))
        out[c.key] = dict(vectors=n, vectors_state=vstate, thumbs=t, records=r, ok=(n is None or t >= n) and (r in (None, n)))
    r = cfg.sec('recipe')
    for k in ('map_dir', 'levels_from', 'top', 'top15', 'cos1', 'parents'):
        v = r.get(k)
        if v and v not in ('umap', 'dreams'):
            out[f'recipe.{k}'] = Path(v).exists()
    nm = cfg.sec('naming')
    for k in ('names_file', 'names_file_update', 'carry_from', 'carry_from_update'):
        if nm.get(k):
            out[f'naming.{k}'] = Path(nm[k]).exists()
    jdump(cfg.target_work(target) / 'check.json', out); log('check', json.dumps(out))
    bad = [k for k, v in out.items() if v is False or (isinstance(v, dict) and not v['ok'])]
    if bad:
        raise SystemExit(f'check failed: {bad}')


STEPS = dict(prep=lambda cfg, t: RC.prep(cfg), map=step_map, layout=step_layout, stores=step_stores, names=step_names, bundle=step_bundle,
             bake=step_bake, info=step_info, facets=step_facets, verify=step_verify, score=step_score,
             celltext=lambda cfg, t: TX.step_celltext(cfg, t), cellnames=lambda cfg, t: TX.step_cellnames(cfg, t),
             recolour=lambda cfg, t: TX.recolour(cfg, cfg.bundle_dir(t)),
             ids=lambda cfg, t: TX.step_ids(cfg, t),
             **{'bake-text': lambda cfg, t: TX.bake_text(cfg, cfg.bundle_dir(t), t)},
             **{'index': step_index, 'export-names': step_export_names, 'check': step_check, 'credits': lambda cfg, t: step_credits(cfg, t)})
