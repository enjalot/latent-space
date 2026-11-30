"""DeepSeek V4 Flash naming helpers for OpenAlex 125.1M:
  --stage districts    : Name all 32,757 districts in cluster-grouped sibling batches (~1,800 calls, ~$0.50).
  --stage subfamilies  : Build ~220 spatial sub-families (4-6 per family) and name them per family (45 calls, ~$0.02).

Reads OPENROUTER_KEY from environment or ~/code/.env. Shares the config's naming-ledger.jsonl & cap_usd.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

REPO = Path('/home/enjalot/code/latent-hunt-lab-text2d')
BASEMAP = Path('/home/enjalot/code/latent-basemap')
sys.path.insert(0, str(REPO / 'pipeline'))
sys.path.insert(0, str(BASEMAP))

from hexmap import config as C, naming as NM, text as TX  # noqa: E402
from hexmap.hexlib import hex_center, log  # noqa: E402
from hexmap.steps import assemble  # noqa: E402


def load_openrouter_key() -> None:
    if os.environ.get('OPENROUTER_KEY'):
        return
    env_p = Path.home() / 'code' / '.env'
    if env_p.exists():
        for line in env_p.read_text().splitlines():
            if line.startswith(('OPENROUTER_KEY=', 'OPENROUTER_API_KEY=')):
                os.environ['OPENROUTER_KEY'] = line.split('=', 1)[1].strip().strip('"\'')
                return
    raise RuntimeError('OPENROUTER_KEY not found in environment or ~/code/.env')


DISTRICT_PROMPT = """Each numbered item below is one local district inside the same region on a map of {subject}.
For each district write a short, specific map label (1 to 3 words, 24 characters max, title case, plain noun phrase, no quotes, no filler like "Studies" or "Research"). Sibling districts must be easy to tell apart by name alone.
{groups}

Reply with one line per district and nothing else, in the form:
<number>: <label>"""


SUBFAMILY_PROMPT = """You are naming {n} sub-areas inside the large discipline "{family}" on a map of {subject}.
Each sub-area groups several neighbouring regions (largest regions listed in brackets):
{groups}

Give each sub-area a clear, distinct atlas name (1 to 3 words, at most 26 characters, title case, plain noun phrase) that sits cleanly between "{family}" and its individual regions. Every sub-area must have a different name (and not simply repeat "{family}").
Reply with JSON only: [{{"id": 0, "name": "..."}}, ...] covering every id."""


def run_districts(cfg, limit: int | None = None) -> None:
    w_base = cfg.target_work('base')
    w = w_base / 'text'
    a, _ = TX._api(cfg, w_base)
    assert a, 'naming api not enabled or key missing'

    # Preserve original IDF districts backup once
    orig_p = w / 'districts.idf.json'
    dist_p = w / 'districts.json'
    if not orig_p.exists():
        shutil.copy2(dist_p, orig_p)

    A = assemble(cfg, 'base')
    L = A['L']
    nc = len(L['cq'])
    ccl = L['ccl']
    D = json.loads(orig_p.read_text())
    nd = len(D)
    cd = np.load(w / 'cell_district.i32.npy')
    terms = json.loads((w / 'terms.json').read_text())
    T = TX.titles_of(cfg)

    # Map each district to its dominant cluster & collect sample titles + top terms
    counts = np.bincount(A['row_cell'], minlength=nc)
    d_rows_order = np.argsort(cd[A['row_cell']], kind='stable')
    d_rows_start = np.searchsorted(cd[A['row_cell']][d_rows_order], np.arange(nd + 1))

    # Dominant cluster per district (by row weight)
    K = int(ccl.max()) + 1
    d_cl_key = cd.astype(np.int64) * K + ccl.astype(np.int64)
    u, inv = np.unique(d_cl_key, return_inverse=True)
    wsum = np.bincount(inv, weights=counts)
    ud = u // K
    ucl = u % K
    o_dc = np.lexsort((-wsum, ud))
    first_dc = o_dc[np.r_[True, ud[o_dc][1:] != ud[o_dc][:-1]]]
    dom_cl = np.zeros(nd, dtype=np.int64)
    dom_cl[ud[first_dc]] = ucl[first_dc]

    # Top terms per district (weighted by cell row count)
    oc = np.argsort(cd, kind='stable')
    st_c = np.searchsorted(cd[oc], np.arange(nd + 1))
    d_terms: list[list[str]] = [[] for _ in range(nd)]
    for d in range(nd):
        tally = Counter()
        for c in oc[st_c[d]:st_c[d + 1]]:
            w_c = int(counts[c])
            for tm in terms[c][:4]:
                tally[tm] += w_c
        d_terms[d] = [k for k, _ in tally.most_common(5)]

    cache_p = w / 'districts.api.json'
    done: dict[int, str] = {int(k): v for k, v in json.loads(cache_p.read_text()).items()} if cache_p.exists() else {}

    # Batch remaining districts by dominant cluster (up to 30 per call)
    todo = np.array([d for d in range(nd) if d not in done], dtype=np.int64)
    o = todo[np.argsort(dom_cl[todo], kind='stable')]
    jobs: list[np.ndarray] = []
    i = 0
    B = 30
    while i < len(o):
        j = i
        while j < len(o) and j - i < B and dom_cl[o[j]] == dom_cl[o[i]]:
            j += 1
        jobs.append(o[i:j])
        i = j

    if limit is not None:
        jobs = jobs[:limit]

    subject = cfg.sec('naming').get('subject') or cfg.base().name
    lock = NM._lock
    stop = [False]
    log(f'districts api: {len(todo):,} remaining in {len(jobs):,} calls (already done: {len(done):,})')

    def one(dids: np.ndarray):
        if stop[0]:
            return
        groups = []
        for g, d in enumerate(dids.tolist(), 1):
            rows = d_rows_order[d_rows_start[d]:d_rows_start[d + 1]]
            if len(rows) > 4:
                rows = rows[np.linspace(0, len(rows) - 1, 4).astype(np.int64)]
            ts = ' | '.join(TX.clip_title(T.get(int(r)), 80) for r in rows if T.get(int(r)))
            kw = ', '.join(d_terms[d][:4])
            groups.append(f'{g}. [{kw}] {ts}')
        prompt = DISTRICT_PROMPT.format(subject=subject, groups='\n'.join(groups))
        got = {}
        for _ in range(2):
            try:
                txt = NM.api_call(a, 'districts', int(dids[0]), prompt, max_tokens=16 * len(dids) + 60)
            except (RuntimeError, OSError) as e:
                if 'spending cap' in str(e):
                    stop[0] = True
                    return
                log(f'districts api err: {str(e)[:160]}')
                time.sleep(2)
                continue
            for m in re.finditer(r'^\s*(\d+)\s*[:.)]\s*(.+?)\s*$', txt, re.M):
                g = int(m.group(1)) - 1
                lab = TX._cap(m.group(2))
                if 0 <= g < len(dids) and 2 <= len(lab) <= 32:
                    got[int(dids[g])] = lab
            if len(got) >= 0.85 * len(dids):
                break
        with lock:
            done.update(got)

    t0 = time.monotonic()
    with ThreadPoolExecutor(int(a.get('parallel', 24))) as ex:
        for k, _ in enumerate(ex.map(one, jobs), 1):
            if k % 150 == 0 or k == len(jobs):
                with lock:
                    cache_p.write_text(json.dumps({str(kk): vv for kk, vv in done.items()}, ensure_ascii=False))
                log(
                    f'districts api: {k}/{len(jobs)} calls, {len(done):,}/{nd:,} named, '
                    f'spent=${NM.spent(Path(a["ledger"])):.4f}, {time.monotonic() - t0:.0f}s'
                )

    # Apply to districts.json if full run (or always update named entries cleanly!)
    if limit is None:
        updated = []
        n_api = 0
        for rec in D:
            d = int(rec['id'])
            r2 = dict(rec)
            if d in done:
                r2['name'] = done[d]
                r2['how'] = 'api'
                r2['name_from'] = a['model']
                n_api += 1
            updated.append(r2)
        dist_p.write_text(json.dumps(updated, ensure_ascii=False))
        log(f'Updated {dist_p}: {n_api:,}/{nd:,} districts named by {a["model"]}')
    else:
        sample = [(int(d), D[int(d)]['name'], done.get(int(d))) for d in jobs[0][:10]]
        print('Canary sample (id, old_idf, new_deepseek):', json.dumps(sample, indent=2, ensure_ascii=False))


def run_subfamilies(cfg) -> None:
    """Partition each of the 45 families into 3-7 spatial sub-families (~220 total) and name them via DeepSeek."""
    from sklearn.cluster import KMeans

    w_base = cfg.target_work('base')
    a, _ = TX._api(cfg, w_base)
    assert a, 'naming api not enabled or key missing'

    L = dict(np.load(w_base / 'layout.npz'))
    names_rec = json.loads((w_base / 'names.json').read_text())
    cl_names = names_rec['clusters']
    fam_names = names_rec['families']

    A = assemble(cfg, 'base')
    nc = len(L['cq'])
    ccl = L['ccl']
    fam = L['fam']
    K = len(cl_names)
    nf = len(fam_names)
    counts = np.bincount(A['row_cell'], minlength=nc)
    n_cl = np.bincount(ccl, weights=counts, minlength=K).astype(np.int64)

    # Cluster 2D centres (mass-weighted across their cells)
    xy = hex_center(L['cq'], L['cr'])
    cl_cen = np.stack([np.bincount(ccl, weights=xy[:, j] * counts, minlength=K) for j in range(2)], 1) / np.maximum(n_cl, 1)[:, None]

    # Build ~220 spatial sub-families (target ~8 clusters per sub-family, clamped to [2, 7] per family)
    sub_defs = []
    sub_of_cl = np.full(K, -1, dtype=np.int32)
    for f in range(nf):
        mem = np.flatnonzero(fam == f)
        k_sub = max(2, min(7, int(round(len(mem) / 8.0))))
        if len(mem) <= k_sub:
            lab = np.arange(len(mem), dtype=np.int32)
            k_sub = len(mem)
        else:
            km = KMeans(n_clusters=k_sub, n_init=8, random_state=f)
            lab = km.fit_predict(cl_cen[mem], sample_weight=np.maximum(n_cl[mem], 1)).astype(np.int32)
        for s in range(k_sub):
            cl_ids = mem[lab == s]
            if not len(cl_ids):
                continue
            sid = len(sub_defs)
            sub_of_cl[cl_ids] = sid
            # Anchor = mass-weighted centroid of its cells, snapped onto its own cells if needed
            cell_mask = np.isin(ccl, cl_ids)
            c_xy = xy[cell_mask]
            c_w = counts[cell_mask].astype(np.float64)
            anch = (c_xy * c_w[:, None]).sum(axis=0) / max(c_w.sum(), 1.0)
            # Snap to nearest own cell if anchor falls in water
            d2 = ((c_xy - anch) ** 2).sum(axis=1)
            anch = c_xy[int(np.argmin(d2))]
            bb = [
                round(float(c_xy[:, 0].min() - 1), 2),
                round(float(c_xy[:, 1].min() - 1), 2),
                round(float(c_xy[:, 0].max() + 1), 2),
                round(float(c_xy[:, 1].max() + 1), 2),
            ]
            cl_sorted = sorted(cl_ids.tolist(), key=lambda k: -int(n_cl[k]))
            sub_defs.append(dict(
                id=sid,
                family=int(f),
                clusters=cl_sorted,
                n=int(n_cl[cl_ids].sum()),
                n_cells=int(cell_mask.sum()),
                label=[round(float(anch[0]), 3), round(float(anch[1]), 3)],
                bbox=bb,
                name=cl_names[cl_sorted[0]],
            ))

    log(f'subfamilies: built {len(sub_defs)} sub-families across {nf} families; naming via {a["model"]}...')
    subject = cfg.sec('naming').get('subject') or cfg.base().name

    by_fam: dict[int, list[dict]] = {}
    for sd in sub_defs:
        by_fam.setdefault(sd['family'], []).append(sd)

    def name_fam_subs(f: int):
        subs = by_fam.get(f, [])
        if not subs:
            return
        lines = []
        for idx, sd in enumerate(subs):
            top_cs = '; '.join(f"{cl_names[k]} ({int(n_cl[k]):,})" for k in sd['clusters'][:8])
            lines.append(f"- id {idx}: {sd['n']:,} works; regions: {top_cs}")
        prompt = SUBFAMILY_PROMPT.format(n=len(subs), family=fam_names[f], subject=subject, groups='\n'.join(lines))
        r = TX._ask(
            NM, a, 'subfamilies', f, prompt,
            lambda x: isinstance(x, list) and {int(e['id']) for e in x if 'id' in e} >= set(range(len(subs))),
            max_tokens=1200,
        )
        if r:
            for e in r:
                idx = int(e['id'])
                if 0 <= idx < len(subs) and e.get('name'):
                    subs[idx]['name'] = TX._cap(e['name'])
                    subs[idx]['how'] = 'api'
                    subs[idx]['name_from'] = a['model']

    with ThreadPoolExecutor(int(a.get('parallel', 16))) as ex:
        list(ex.map(name_fam_subs, range(nf)))

    out_p = w_base / 'subfamilies.json'
    out_p.write_text(json.dumps(sub_defs, ensure_ascii=False, indent=1))
    # Also write directly into bundle dir if it already exists
    bdir = cfg.bundle_dir('base')
    if bdir.exists():
        shutil.copy2(out_p, bdir / 'subfamilies.json')
    log(
        f'subfamilies: named {sum(s.get("how") == "api" for s in sub_defs)}/{len(sub_defs)} '
        f'(spent=${NM.spent(Path(a["ledger"])):.4f}) -> {out_p}'
    )


def main():
    load_openrouter_key()
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', default=str(REPO / 'configs' / 'openalex125m_gsv.toml'))
    ap.add_argument('--stage', choices=('districts', 'subfamilies'), required=True)
    ap.add_argument('--limit', type=int, default=None)
    args = ap.parse_args()
    cfg = C.load(args.config)
    if args.stage == 'districts':
        run_districts(cfg, limit=args.limit)
    else:
        run_subfamilies(cfg)


if __name__ == '__main__':
    main()
