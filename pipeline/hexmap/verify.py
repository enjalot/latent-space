"""Checks of a built bundle, written to <work>/<target>/verify.json, and the wider score per collection.

Every bundle: the baked files (hexmap.verify_baked: labels never overlap at 400 zooms, cluster labels only over their
own land, pictures), territory checks (one patch per cluster, no two clusters touching), counts, every browser-fetched
file under the size limit, per-picture records read back as the page reads them and compared with the source records
(`[verify] info_samples` per collection).
Update bundles, against their base: base cells keep q, r, cluster, representative, colour and packing; their base
members come first and in the same order; no new cell within one hexagon of a base cell.
`[verify] compare_to`: another bundle of the same map (for a rebuild): cells.bin and the member lists compared.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from . import hexlib as H
from .hexlib import log
from .writer import MEM, REC, Members

LIMIT = 256 * 2 ** 20


def _members_old(bdir: Path):
    """(cell starts in records, all member records) of any bundle (sharded or one members.bin)."""
    M = Members(bdir); return M.idx // MEM.itemsize, M.all()


def big_files(bdir: Path, stores_dirs=()):
    out = []
    for root in [bdir, *stores_dirs]:
        for p in Path(root).rglob('*'):
            if p.is_file() and p.stat().st_size > LIMIT:
                out.append([str(p), p.stat().st_size])
    return out


def compare(a: Path, b: Path):
    """Cells and members of two bundles of the same map."""
    ca, cb = np.fromfile(a / 'cells.bin', REC), np.fromfile(b / 'cells.bin', REC); out = dict(cells=[len(ca), len(cb)])
    if len(ca) != len(cb):
        return out
    for f in REC.names:
        if f != 'res':
            out[f'cells_differ_{f}'] = int((ca[f] != cb[f]).sum())
    ia, ma = _members_old(a); ib, mb = _members_old(b)
    out['member_index_identical'] = bool(np.array_equal(ia, ib))
    if len(ma) == len(mb):
        out['members_ref_differ'] = int((ma['ref'] != mb['ref']).sum()); out['members_slot_differ'] = int((ma['slot'] != mb['slot']).sum())
        same_set = 0
        if out['members_ref_differ']:
            cell = np.repeat(np.arange(len(ia) - 1), np.diff(ia)); d = np.unique(cell[ma['ref'] != mb['ref']])
            same_set = int(sum(np.array_equal(np.sort(ma['ref'][ia[c]:ia[c + 1]]), np.sort(mb['ref'][ib[c]:ib[c + 1]])) for c in d))
            out['cells_with_member_order_differences'] = int(len(d)); out['of_those_same_member_set'] = same_set
    ja, jb = json.loads((a / 'clusters.json').read_text()), json.loads((b / 'clusters.json').read_text())
    out['cluster_names_differ'] = sum(x['name'] != y['name'] for x, y in zip(ja, jb)) if len(ja) == len(jb) else 'cluster count differs'
    fa, fb = json.loads((a / 'families.json').read_text()), json.loads((b / 'families.json').read_text())
    out['family_names_differ'] = sum(x['name'] != y['name'] for x, y in zip(fa, fb)) if len(fa) == len(fb) else 'family count differs'
    return out


def base_unchanged(base: Path, upd: Path):
    cb, cu = np.fromfile(base / 'cells.bin', REC), np.fromfile(upd / 'cells.bin', REC); nb = len(cb); u0 = cu[:nb]; out = {}
    for f in ('q', 'r', 'cluster', 'rep_ref', 'cr', 'cg', 'cb', 'packing'):
        out[f'base_cells_changed_{f}'] = int((cb[f] != u0[f]).sum())
    ib, mb = _members_old(base); iu, mu = _members_old(upd); bad = 0; joined = 0
    for c in range(nb):
        a, b = ib[c], ib[c + 1]; x, y = iu[c], iu[c + 1]
        if not np.array_equal(mb['ref'][a:b], mu['ref'][x:x + (b - a)]):
            bad += 1
        joined += (y - x) > (b - a)
    out.update(base_members_not_first_in_order=bad, base_cells_joined=int(joined),
               base_cells_byte_identical=int(sum(1 for c in range(nb) if cb[c].tobytes() == u0[c].tobytes())))
    nq, nr = cu['q'][nb:].astype(np.int64), cu['r'][nb:].astype(np.int64); key = {(int(q), int(r)) for q, r in zip(cb['q'], cb['r'])}; touch = 0
    for q, r in zip(nq.tolist(), nr.tolist()):
        if (q, r) in key or any((q + int(dq), r + int(dr)) in key for dq, dr in H.NB):
            touch += 1
    out['new_cells_touching_or_on_base_cells'] = touch; out['new_cells'] = int(len(nq)); return out


def info_check(cfg, target, bdir, n=20):
    from .info import read_back
    from .steps import colls, records_for
    man = json.loads((bdir / 'manifest.json').read_text()); idx, mem = _members_old(bdir); cell = np.repeat(np.arange(len(idx) - 1), np.diff(idx))
    rng = np.random.default_rng(7); res = {}; cs = colls(cfg, target)
    for ci, c in enumerate(cs):
        R = records_for(cfg, c)
        if R is None:
            continue
        cand = np.flatnonzero(mem['coll'] == ci)
        if not len(cand):
            res[c.key] = dict(checked=0); continue
        text = cfg.map.get('kind') == 'text'                    # a text map's ref is the row itself
        if not text:
            pay = np.load(cfg.work / 'stores' / c.key / 'payload.u32.npy').astype(np.int64); o = np.argsort(pay); ps = pay[o]
        ok = 0; bad = []
        for mbr in rng.choice(cand, min(n, len(cand)), replace=False).tolist():
            got = read_back(bdir, man, int(cell[mbr]), int(mbr - idx[cell[mbr]]))
            row = int(mem['ref'][mbr]) if text else int(o[np.searchsorted(ps, int(mem['ref'][mbr]) & ((1 << 28) - 1))]); exp = json.loads(R.get([row])[0])
            ok += got == exp
            if got != exp and len(bad) < 2:
                bad.append(dict(member=mbr, got=got, expected=exp))
        res[c.key] = dict(checked=min(n, len(cand)), match=ok, mismatches=bad)
    return res


def run(cfg, target):
    from .verify_baked import verify_baked, pair as pair_far
    bd = cfg.bundle_dir(target); w = cfg.target_work(target); v = cfg.sec('verify'); t0 = time.monotonic(); rep = {}
    pair = cfg.bundle_dir('base') if target == 'update' else None
    rep['baked'] = verify_baked(bd, w / 'render')
    if pair:
        rep['baked']['pair'] = pair_far(pair, bd)                 # base first: far tiles and base borders kept by the update
    c = np.fromfile(bd / 'cells.bin', REC); rep['territory'] = H.territory_checks(c['q'], c['r'], c['cluster'])
    from .thumbs import store_dir
    rep['files_over_256MiB'] = big_files(bd, [store_dir(cfg, x.key) for x in ([cfg.base()] + cfg.additions()) if store_dir(cfg, x.key).exists()])
    if pair:
        rep['base_vs_update'] = base_unchanged(pair, bd)
    if v.get('compare_to') and target == 'base':
        rep['compare_to'] = dict(bundle=v['compare_to'], **compare(Path(v['compare_to']), bd))
    if v.get('compare_update_to') and target == 'update':
        rep['compare_update_to'] = v['compare_update_to']
    if (bd / 'baked' / 'info' / 'cells.bin').exists():
        rep['info'] = info_check(cfg, target, bd, int(v.get('info_samples', 20)))
    rep['seconds'] = round(time.monotonic() - t0, 1)
    (w / 'verify.json').write_text(json.dumps(rep, indent=1, default=str)); log('verify', json.dumps({k: rep[k] for k in rep if k != 'baked'}, default=str)[:2000])
    return rep


# ------------------------------------------------------------------ score
def score(cfg, target):
    """Exact truth (top 0.1% of all rows of the target by cosine) for `[score] queries` rows per collection (seed
    `[score] seed`, in config order; base queries from `[score] base_queries` positions when given), then the recipe's
    wider score of the 2D positions."""
    from . import recipe as RC
    from .adapters import open_vectors
    from .steps import colls, jload
    RC.use_basemap(cfg)
    from basemap.recipe.score import compute_truth, score_map, summarize
    s = cfg.sec('score'); w = cfg.target_work(target); cs = colls(cfg, target); readers = [open_vectors(c.vectors) for c in cs]
    counts = [len(r) for r in readers]; off = np.r_[0, np.cumsum(counts)]; n = int(off[-1]); rng = np.random.default_rng(int(s.get('seed', 2026))); nq = int(s.get('queries', 1024))
    qp, qd = [], []
    for i, c in enumerate(cs):
        pool = np.load(s['base_queries']) if (i == 0 and s.get('base_queries')) else counts[i]
        q = np.sort(rng.choice(pool, min(nq, counts[i]), replace=False)).astype(np.int64); qp.append(off[i] + q); qd.append(np.full(len(q), i))
    qpos = np.concatenate(qp); qds = np.concatenate(qd)
    m = cfg.work / 'map'; mu = np.load(m / 'center.npy').astype(np.float32) if (m / 'center.npy').exists() else None

    def norm(x):
        x = np.asarray(x, np.float32)
        if mu is not None:
            x = x - mu
        return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)

    def read(a, b):
        parts = []
        for i, r in enumerate(readers):
            lo, hi = max(a, off[i]), min(b, off[i + 1])
            if lo < hi:
                parts.append(r.read(int(lo - off[i]), int(hi - off[i])))
        return norm(np.concatenate(parts) if len(parts) > 1 else parts[0])
    Q = np.concatenate([norm(readers[i].take(qp[i] - off[i])) for i in range(len(cs))])
    fm = m if target == 'base' else Path(jload(w / 'sequence.json')['final'])
    L = np.load(fm / 'layer.f32.npy', mmap_mode='r'); P = np.zeros((len(L), 3), np.float32)
    for a in range(0, len(L), 1 << 24):
        P[a:a + (1 << 24), :2] = L[a:a + (1 << 24), :2]
    t = time.monotonic(); dev = cfg.map['device']
    with RC.gpu(cfg, f'score-{target}'):
        truth, _ = compute_truth(read, n, qpos, Q, device=dev)
        sc = score_map(P, qpos, truth, device=dev)
    out = {c.key: summarize(sc, qds == i) for i, c in enumerate(cs)}
    out['_'] = dict(rows=n, queries=int(len(qpos)), truth_size=int(truth.shape[1]), seconds=round(time.monotonic() - t, 1))
    (w / 'score.json').write_text(json.dumps(out, indent=1)); log('score', json.dumps(out)); return out
