"""S4: Build tight shells, contact-sheet mosaics, names for touched rooms (capped at $5 total),
and three-colour 3D diff worlds (grey unchanged, amber split, cyan new) under
/data2/hunt-lab/cluster/surgery-<tier>/, served on the LAN via port 8800 (/hunt-lab/data/cluster/surgery-view/).

Never touches ~/code/latent-hunt-lab or existing worlds.
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from PIL import Image
from scipy.spatial import ConvexHull, cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'naming'))
from llm import DEFAULT_MODEL, LAST, complete  # noqa: E402

OUT_CLUSTER = Path('/data2/hunt-lab/cluster')
SURGERY_DATA = Path('/data2/latent-basemap-research/local-surgery-20261123')
M1 = Path('/data2/latent-basemap-research/ruler-20261109/m/hunt-monet')
POOL = Path('/data2/monet/pool-20m')
THUMBS_MONET = Path('/data2/monet/pool-20m-thumbs256/shards')
E3DBAL_LABELS = Path('/data2/hunt-lab/cluster/work/e3w/dbal/l2.i32.npy')
E3DBAL_NAMES = Path('/data2/hunt-lab/naming/e3w-dbal-l2/names.json')

BUDGET_CAP_USD = 5.00
BUDGET_FILE = SURGERY_DATA / 'naming_budget.json'

CAPTION_PROMPT = """This is a contact sheet of 12 images that a clustering algorithm put in one group.
The top two rows are the 8 most typical images of the group. The bottom row is 4 images drawn at random from the rest of it.

Describe the group, not the individual images. Reply with only a JSON object:
{"common": "one or two sentences on what the typical images share: subject, and how they are made or presented",
 "subjects": ["up to 6 short noun phrases for what is depicted"],
 "medium": "the kind of image, e.g. wood engraving, photograph, fluorescence microscopy, map, printed text",
 "distinctive": "what would tell this group apart from other groups of similar material",
 "spread": "does the bottom row fit the top rows? one short sentence"}
Say only what you can see. If the images share little, say so in "common"."""


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def load_budget() -> dict:
    if BUDGET_FILE.exists():
        return json.loads(BUDGET_FILE.read_text())
    return {'spent_usd': 0.0, 'cap_usd': BUDGET_CAP_USD, 'by_tier': {}}


def save_budget(b: dict):
    BUDGET_FILE.write_text(json.dumps(b, indent=1))


def load_monet_thumb(pool_row: int, sh_arr, lr_arr) -> Image.Image:
    s, r = int(sh_arr[pool_row]), int(lr_arr[pool_row])
    off = np.fromfile(THUMBS_MONET / f'{s:04d}.offsets.u64', dtype='<u8')
    a, b = int(off[r]), int(off[r + 1])
    if b <= a:
        return Image.new('RGB', (160, 160), (24, 24, 28))
    with open(THUMBS_MONET / f'{s:04d}.blob', 'rb') as f:
        f.seek(a)
        raw = f.read(b - a)
    try:
        return Image.open(io.BytesIO(raw)).convert('RGB')
    except Exception:
        return Image.new('RGB', (160, 160), (24, 24, 28))


def make_contact_sheet(images: list[Image.Image], cell_px: int = 160) -> bytes:
    """4x3 contact sheet (12 images, 160px cells -> 640x480 JPEG) matching e3w-dbal-l2 naming."""
    grid = Image.new('RGB', (cell_px * 4, cell_px * 3), (18, 18, 22))
    for i, im in enumerate(images[:12]):
        r, c = divmod(i, 4)
        # Center-crop square then resize
        w, h = im.size
        s = min(w, h)
        im_sq = im.crop(((w - s) // 2, (h - s) // 2, (w + s) // 2, (h + s) // 2)).resize((cell_px, cell_px), Image.BICUBIC)
        grid.paste(im_sq, (c * cell_px, r * cell_px))
    buf = io.BytesIO()
    grid.save(buf, format='JPEG', quality=82)
    return buf.getvalue()


def tight_hull_mesh(pts: np.ndarray, keep: float = 0.85) -> dict:
    """Compute a compact convex-hull mesh (vertices + triangle indices) around the room's core points."""
    if len(pts) < 4:
        c = pts.mean(axis=0) if len(pts) else np.zeros(3)
        return {'v': [], 'f': [], 'center': [round(float(x), 4) for x in c], 'radius': 0.5}
    cen = np.median(pts, axis=0)
    d = np.linalg.norm(pts - cen, axis=1)
    core = pts[d <= np.quantile(d, keep)]
    if len(core) < 6:
        core = pts
    # Project onto 32 Fibonacci directions so hull has <= 32 vertices (tiny JSON, fast 60fps!)
    dirs = 32
    g = (1 + 5 ** 0.5) / 2
    idx = np.arange(dirs) + 0.5
    phi = np.arccos(1 - 2 * idx / dirs)
    th = 2 * np.pi * idx / g
    fib = np.stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)], 1)
    sup = core[np.unique(((core - core.mean(0)) @ fib.T).argmax(0))]
    if len(sup) < 4:
        return {'v': [], 'f': [], 'center': [round(float(x), 4) for x in cen], 'radius': round(float(np.median(d) * 1.5), 4)}
    try:
        hull = ConvexHull(sup)
        # Remap vertices to compact index
        used = np.unique(hull.simplices)
        remap = {int(old): new for new, old in enumerate(used)}
        verts = sup[used]
        faces = [[remap[int(a)], remap[int(b)], remap[int(c)]] for a, b, c in hull.simplices]
        rad = float(np.linalg.norm(verts - cen, axis=1).mean())
        return {
            'v': [[round(float(x), 3) for x in v] for v in verts],
            'f': faces,
            'center': [round(float(x), 4) for x in cen],
            'radius': round(rad, 4),
        }
    except Exception:
        return {'v': [], 'f': [], 'center': [round(float(x), 4) for x in cen], 'radius': round(float(np.median(d) * 1.5), 4)}


def inherit_existing_monet_names(m1_row_indices: np.ndarray, room_ids: np.ndarray, untouched_rooms: np.ndarray) -> dict[int, dict]:
    """Give each untouched T0 room the name and caption of the e3w-dbal-l2 room it overlaps most ($0 cost)."""
    e3_l2 = np.load(E3DBAL_LABELS)
    e3_names_raw = json.loads(E3DBAL_NAMES.read_text())['groups']
    e3_by_id = {int(g['id']): g for g in e3_names_raw}
    k_e3 = int(e3_l2.max()) + 1

    # Subsample up to 1.5M rows for instant majority-overlap matching
    n = len(room_ids)
    step = max(1, n // 1_500_000)
    r_sub = room_ids[::step].astype(np.int64)
    e_sub = e3_l2[m1_row_indices[::step]].astype(np.int64)
    pairs = r_sub * k_e3 + e_sub
    up, uc = np.unique(pairs, return_counts=True)
    o = np.argsort(-uc)
    best_e3 = {}
    for pv in up[o]:
        rid, eid = divmod(int(pv), k_e3)
        if rid not in best_e3:
            best_e3[rid] = eid

    out = {}
    for rid in untouched_rooms:
        rid = int(rid)
        eid = best_e3.get(rid)
        g = e3_by_id.get(eid) if eid is not None else None
        out[rid] = {
            'name': g['name'] if g else f'MONET room {rid}',
            'description': g.get('description', '') if g else '',
            'caption': g.get('caption', {}) if g else {},
            'inherited_from_e3dbal': int(eid) if eid is not None else None,
        }
    return out


def _brief(c: dict) -> str:
    if not c:
        return ''
    return f"{c.get('common', '')} Subjects: {', '.join(c.get('subjects', []))}. Medium: {c.get('medium', '')}. Distinctive: {c.get('distinctive', '')}"


def name_touched_rooms(
    tier_tag: str,
    touched_info: list[dict],
    all_room_centers: np.ndarray,
    existing_names: dict[int, dict],
    sheets_dir: Path,
    cap_dir: Path,
    provider: str = 'openrouter',
    model: str = 'anthropic/claude-haiku-5.5',
) -> tuple[dict[int, dict], float]:
    """Caption + name touched rooms largest-first, strictly enforcing the global $5 cap.
    Uses captions of the 5 nearest existing rooms as contrastive context!"""
    cap_dir.mkdir(parents=True, exist_ok=True)
    budget = load_budget()
    spent_before = float(budget['spent_usd'])
    tier_spent = 0.0

    # Sort touched rooms largest-first so if budget ever caps, largest rooms are named first
    touched_sorted = sorted(touched_info, key=lambda x: -x['count'])
    tree = cKDTree(all_room_centers)

    captions: dict[int, dict] = {}
    # Step A: Captions (resumable per room)
    for item in touched_sorted:
        rid = int(item['id'])
        cf = cap_dir / f'{rid}.json'
        if cf.exists():
            captions[rid] = json.loads(cf.read_text())['caption']
            continue
        if spent_before + tier_spent >= BUDGET_CAP_USD - 0.02:
            log(f'BUDGET CAP reached (${spent_before + tier_spent:.3f}); stopping captions for {tier_tag}')
            break
        sheet_bytes = (sheets_dir / f'{rid}.jpg').read_bytes()
        try:
            text, tok_i, tok_o = complete(provider, model, CAPTION_PROMPT, sheet_bytes)
            cost = float(LAST.cost or 0.0)
            tier_spent += cost
            m = re.search(r'\{.*\}', text, re.S)
            cap = json.loads(m.group(0)) if m else {'common': text.strip()}
            cf.write_text(json.dumps({'id': rid, 'caption': cap, 'cost': cost, 'usage': {'in': tok_i, 'out': tok_o}}, indent=1))
            captions[rid] = cap
        except Exception as e:
            log(f'caption room {rid} failed: {e}')

    # Step B: Contrastive names using 5 nearest existing/other captioned rooms
    named: dict[int, dict] = {}
    for item in touched_sorted:
        rid = int(item['id'])
        if rid not in captions:
            named[rid] = {'name': f'Unnamed {item["status"]} room {rid}', 'description': 'Unnamed (budget cap)', 'unnamed': True}
            continue
        nf = cap_dir / f'{rid}.name.json'
        if nf.exists():
            named[rid] = json.loads(nf.read_text())
            continue
        if spent_before + tier_spent >= BUDGET_CAP_USD - 0.01:
            log(f'BUDGET CAP reached (${spent_before + tier_spent:.3f}); stopping naming for {tier_tag}')
            named[rid] = {'name': f'Unnamed {item["status"]} room {rid}', 'description': 'Unnamed (budget cap)', 'unnamed': True}
            continue

        # 5 nearest rooms that have a caption (existing untouched or already captioned touched)
        _, nids = tree.query(all_room_centers[rid], k=min(25, len(all_room_centers)))
        near_briefs = []
        for nid in nids:
            nid = int(nid)
            if nid == rid:
                continue
            cap_n = captions.get(nid) or (existing_names.get(nid, {}).get('caption'))
            if cap_n and cap_n.get('common'):
                near_briefs.append(_brief(cap_n))
            if len(near_briefs) >= 5:
                break

        meta_hint = f"\nMetadata summary of images in this room: {item['meta_hint']}" if item.get('meta_hint') else ''
        prompt = (
            "You are naming one group of images in a large visual map so a visitor flying through can tell rooms apart.\n\n"
            f"THE GROUP ({item['count']:,} images): {_brief(captions[rid])}{meta_hint}\n\n"
            "ITS NEAREST NEIGHBOUR ROOMS (do not name these; name what sets this group apart):\n"
            + '\n'.join(f'- {b}' for b in near_briefs)
            + "\n\nGive the group a name of 2 to 4 words. Plain words, no quotes, no 'collection of' or 'various'. "
              'Reply with only JSON: {"name": "...", "description": "one sentence a visitor would find useful"}'
        )
        try:
            text, tok_i, tok_o = complete(provider, model, prompt)
            cost = float(LAST.cost or 0.0)
            tier_spent += cost
            m = re.search(r'\{.*\}', text, re.S)
            res = json.loads(m.group(0)) if m else {'name': f'Room {rid}', 'description': ''}
            res['caption'] = captions[rid]
            res['cost'] = cost
            nf.write_text(json.dumps(res, indent=1))
            named[rid] = res
        except Exception as e:
            log(f'name room {rid} failed: {e}')
            named[rid] = {'name': f'Room {rid}', 'description': '', 'caption': captions[rid]}

    budget['spent_usd'] = round(spent_before + tier_spent, 5)
    budget['by_tier'][tier_tag] = round(float(budget['by_tier'].get(tier_tag, 0.0)) + tier_spent, 5)
    save_budget(budget)
    log(f'naming {tier_tag}: named {len(named)} touched rooms, tier_cost=${tier_spent:.4f}, total_spent=${budget["spent_usd"]:.4f}/${BUDGET_CAP_USD:.2f}')
    return named, tier_spent


def build_surgery_world(
    tier_tag: str,
    title: str,
    subtitle: str,
    pos_all: np.ndarray,
    row_room_all: np.ndarray,
    rooms_npz_path: Path,
    m1_row_indices_t0: np.ndarray,
    n0: int,
    get_t1_pil_fn,
    get_t1_meta_hint_fn,
    max_named_touched: int = 80,
):
    """Build tight hulls, contact-sheet mosaics, names for touched rooms, and export world.json
    under /data2/hunt-lab/cluster/surgery-<tier_tag>/."""
    wdir = OUT_CLUSTER / f'surgery-{tier_tag}'
    sheets_dir = wdir / 'sheets'
    cap_dir = wdir / 'captions'
    wdir.mkdir(parents=True, exist_ok=True)
    sheets_dir.mkdir(parents=True, exist_ok=True)

    rz = np.load(rooms_npz_path)
    rspaced = rz['rspaced']
    rcen = rz['rcen']
    rrad = rz['rrad']
    rmass = rz['rmass']
    untouched = set(int(x) for x in rz['untouched_rooms'])
    split_set = set(int(x) for x in rz['split_room_ids'])
    new_start = int(rz['new_room_start'])
    n_rooms = len(rspaced)

    # Inherit existing MONET names for all untouched T0 rooms ($0!)
    existing_names = inherit_existing_monet_names(m1_row_indices_t0, row_room_all[:n0], np.array(sorted(untouched), np.int32))

    # Build tight shells + contact sheets for touched rooms (split + new)
    # Use a fast uniform subsample (up to 1.5M rows) for computing tight hulls around spaced centers
    N = len(pos_all)
    step = max(1, N // 1_500_000)
    sub_idx = np.arange(0, N, step)
    sub_pos = pos_all[sub_idx]
    sub_r = row_room_all[sub_idx]
    o = np.argsort(sub_r, kind='stable')
    rs_s = sub_r[o]
    ps_s = sub_pos[o]
    u_r, s_r = np.unique(rs_s, return_index=True)
    e_r = np.r_[s_r[1:], len(rs_s)]
    pts_by_room = {int(r): ps_s[a:b] for r, a, b in zip(u_r, s_r, e_r)}

    # Also collect full row indices for touched rooms (for sampling 12 contact-sheet images!)
    touched_ids = [r for r in range(n_rooms) if r not in untouched]
    is_touched = np.zeros(n_rooms, dtype=bool)
    is_touched[touched_ids] = True
    touched_rows_idx = np.flatnonzero(is_touched[row_room_all])
    tr_rooms = row_room_all[touched_rows_idx]
    ot = np.argsort(tr_rooms, kind='stable')
    tr_s = tr_rooms[ot]
    ti_s = touched_rows_idx[ot]
    ut, st = np.unique(tr_s, return_index=True)
    et = np.r_[st[1:], len(tr_s)]
    rows_by_touched = {int(r): ti_s[a:b] for r, a, b in zip(ut, st, et)}

    # Preload MONET pool thumb lookup tables
    m1_rows = np.load(M1 / 'rows.npy')
    sh_arr = np.load(POOL / 'prov_shard_idx.npy', mmap_mode='r')
    lr_arr = np.load(POOL / 'prov_local_row.npy', mmap_mode='r')

    rng = np.random.default_rng(0)
    touched_info = []
    # Sort touched rooms largest-first; cap contact sheets + naming at max_named_touched if huge,
    # while still keeping EVERY touched room in world.json with its tight hull & status!
    touched_by_size = sorted(touched_ids, key=lambda r: -int(rmass[r]))
    for rank, rid in enumerate(touched_by_size):
        mem = rows_by_touched.get(rid, np.empty(0, np.int64))
        if len(mem) == 0:
            continue
        status = 'new' if rid >= new_start else 'split'
        if rank < max_named_touched:
            sheet_p = sheets_dir / f'{rid}.jpg'
            if not sheet_p.exists():
                # 8 nearest room center in 3D + 4 random from rest
                d_mem = np.linalg.norm(pos_all[mem] - rcen[rid], axis=1)
                ord_m = np.argsort(d_mem)
                top8 = mem[ord_m[:min(8, len(mem))]]
                rest = mem[ord_m[8:]]
                rnd4 = rng.choice(rest, size=min(4, len(rest)), replace=False) if len(rest) else np.empty(0, np.int64)
                picks = np.concatenate([top8, rnd4])
                pils = []
                for idx in picks:
                    idx = int(idx)
                    if idx < n0:
                        pool_r = int(m1_rows[int(m1_row_indices_t0[idx])])
                        pils.append(load_monet_thumb(pool_r, sh_arr, lr_arr))
                    else:
                        pils.append(get_t1_pil_fn(idx - n0))
                sheet_p.write_bytes(make_contact_sheet(pils, cell_px=160))
            t1_mem = mem[mem >= n0] - n0
            hint = get_t1_meta_hint_fn(t1_mem) if len(t1_mem) > 0 else ''
            touched_info.append({'id': rid, 'count': int(rmass[rid]), 'status': status, 'meta_hint': hint})

    named_touched, tier_cost = name_touched_rooms(tier_tag, touched_info, rcen, existing_names, sheets_dir, cap_dir)

    # Assemble compact world.json for 60 fps 3D viewer (spaced positions + tight hull shells shifted to spaced centers!)
    # Normalize spaced coordinates into a comfortable viewing box [-50, 50]^3
    lo = np.percentile(rspaced, 1, axis=0)
    hi = np.percentile(rspaced, 99, axis=0)
    span = float(max(hi - lo))
    mid = (lo + hi) * 0.5
    scale_vis = 80.0 / max(span, 1e-6)

    rooms_out = []
    for rid in range(n_rooms):
        if rmass[rid] <= 0:
            continue
        status = 'unchanged' if rid in untouched else ('new' if rid >= new_start else 'split')
        pts = pts_by_room.get(rid, np.empty((0, 3)))
        # Shift points from raw room center to spaced center, then apply visual normalization
        if len(pts) >= 4:
            pts_shifted = (pts - rcen[rid] + rspaced[rid] - mid) * scale_vis
            hull = tight_hull_mesh(pts_shifted, keep=0.85)
        else:
            c_vis = (rspaced[rid] - mid) * scale_vis
            hull = {'v': [], 'f': [], 'center': [round(float(x), 3) for x in c_vis], 'radius': round(float(rrad[rid] * scale_vis), 3)}

        info = existing_names.get(rid) if status == 'unchanged' else named_touched.get(rid, {})
        has_sheet = (sheets_dir / f'{rid}.jpg').exists()
        rooms_out.append({
            'id': rid,
            'status': status,
            'count': int(rmass[rid]),
            'center': [round(float(x), 3) for x in ((rspaced[rid] - mid) * scale_vis)],
            'radius': round(float(rrad[rid] * scale_vis), 3),
            'name': info.get('name', f'{status.title()} room {rid}'),
            'description': info.get('description', ''),
            'sheet': f'../surgery-{tier_tag}/sheets/{rid}.jpg' if has_sheet else None,
            'v': hull['v'],
            'f': hull['f'],
        })

    world = {
        'tier': tier_tag,
        'title': title,
        'subtitle': subtitle,
        'counts': {
            'total_rows': int(N),
            't0_rows': int(n0),
            't1_rows': int(N - n0),
            'rooms_total': len(rooms_out),
            'rooms_unchanged': sum(1 for r in rooms_out if r['status'] == 'unchanged'),
            'rooms_split': sum(1 for r in rooms_out if r['status'] == 'split'),
            'rooms_new': sum(1 for r in rooms_out if r['status'] == 'new'),
        },
        'naming_cost_usd': round(tier_cost, 5),
        'rooms': rooms_out,
    }
    (wdir / 'world.json').write_text(json.dumps(world, separators=(',', ':')))
    os.chmod(wdir, 0o755)
    for root, dirs, files in os.walk(wdir):
        os.chmod(root, 0o755)
        for f in files:
            os.chmod(Path(root) / f, 0o644)
    log(f'built surgery-{tier_tag}: {world["counts"]}, cost=${tier_cost:.4f}')


def run_all_s4():
    m1_rows = np.load(M1 / 'rows.npy')
    sh_arr = np.load(POOL / 'prov_shard_idx.npy', mmap_mode='r')
    lr_arr = np.load(POOL / 'prov_local_row.npy', mmap_mode='r')

    # 1. Tier 1 (Withheld MONET)
    t1_winners = list((SURGERY_DATA / 't1' / 'arms').glob('*_winner'))
    if t1_winners:
        wd = t1_winners[0]
        t0_pos = np.load(SURGERY_DATA / 't1' / 't0_pos.i32.npy')
        t1_pos = np.load(SURGERY_DATA / 't1' / 't1_pos.i32.npy')
        pos_all = np.load(wd / 'pos_all.f32.npy')
        rr_all = np.load(wd / 'row_room_all.i32.npy')
        build_surgery_world(
            't1',
            'Tier 1: Withheld MONET (15.56M -> 19.33M)',
            'Grey = unchanged T0 rooms · Amber = split overloaded rooms · Cyan = new rooms for 12 withheld domains',
            pos_all, rr_all, wd / 'rooms_after.npz',
            t0_pos, len(t0_pos),
            get_t1_pil_fn=lambda loc: load_monet_thumb(int(m1_rows[int(t1_pos[loc])]), sh_arr, lr_arr),
            get_t1_meta_hint_fn=lambda locs: '',
            max_named_touched=60,
        )

    # Helper for external tiers on shared 19.3M T0
    t0_19m = SURGERY_DATA / 't0_monet19m'
    if (t0_19m / 'pos_t0.f32.npy').exists():
        pos_t0_19 = np.load(t0_19m / 'pos_t0.f32.npy')
        rr_t0_19 = np.load(t0_19m / 'row_room_t0.i32.npy')
        m1_all_idx = np.arange(len(pos_t0_19), dtype=np.int32)

        # 2. Tier 3 RxRx1
        r1_arms = list((SURGERY_DATA / 't3' / 'rxrx1' / 'arms').glob('arm1_frozen_*'))
        if r1_arms:
            ad = r1_arms[0]
            meta_r1 = pq.read_table(SURGERY_DATA / 's0' / 'rxrx1' / 'meta.parquet', columns=['path', 'cell_type'])
            paths_r1 = meta_r1['path'].to_pylist()
            ct_r1 = np.array([str(x) if x is not None else '' for x in meta_r1['cell_type'].to_pylist()])
            def hint_r1(locs):
                vals, cnts = np.unique(ct_r1[locs], return_counts=True)
                top = sorted(zip(cnts, vals), reverse=True)[:3]
                return 'RxRx1 fluorescence microscopy; cell types: ' + ', '.join(f'{v} ({100*c/len(locs):.0f}%)' for c, v in top)
            build_surgery_world(
                't3-rxrx1',
                'Tier 3A: MONET 19.3M + RxRx1 Microscopy (+125,510 wells)',
                'Grey = unchanged MONET rooms · Amber = split · Cyan = new fluorescence microscopy rooms',
                np.concatenate([pos_t0_19, np.load(ad / 'pos_t1.f32.npy')]),
                np.concatenate([rr_t0_19, np.load(ad / 'row_room_t1.i32.npy')]),
                ad / 'rooms_after.npz',
                m1_all_idx, len(pos_t0_19),
                get_t1_pil_fn=lambda loc: Image.open(paths_r1[loc]).convert('RGB'),
                get_t1_meta_hint_fn=hint_r1,
                max_named_touched=40,
            )

        # 3. Tier 3 RxRx3-core
        r3_arms = list((SURGERY_DATA / 't3' / 'rxrx3' / 'arms').glob('arm1_frozen_*'))
        if r3_arms:
            ad = r3_arms[0]
            meta_r3 = pq.read_table(SURGERY_DATA / 's0' / 'rxrx3' / 'meta.parquet', columns=['path', 'perturbation_type', 'well_type_label'])
            paths_r3 = meta_r3['path'].to_pylist()
            pt_r3 = np.array([str(x) if x is not None else '' for x in meta_r3['perturbation_type'].to_pylist()])
            wt_r3 = np.array([str(x) if x is not None else '' for x in meta_r3['well_type_label'].to_pylist()])
            def hint_r3(locs):
                v1, c1 = np.unique(pt_r3[locs], return_counts=True)
                v2, c2 = np.unique(wt_r3[locs], return_counts=True)
                t1 = ', '.join(f'{v} ({100*c/len(locs):.0f}%)' for c, v in sorted(zip(c1, v1), reverse=True)[:2])
                t2 = ', '.join(f'{v} ({100*c/len(locs):.0f}%)' for c, v in sorted(zip(c2, v2), reverse=True)[:2])
                return f'RxRx3-core HUVEC fluorescence microscopy; perturbations: {t1}; well types: {t2}'
            build_surgery_world(
                't3-rxrx3',
                'Tier 3B: MONET 19.3M + RxRx3-core Microscopy (+222,601 wells)',
                'Grey = unchanged MONET rooms · Amber = split · Cyan = new Cell Painting microscopy rooms',
                np.concatenate([pos_t0_19, np.load(ad / 'pos_t1.f32.npy')]),
                np.concatenate([rr_t0_19, np.load(ad / 'row_room_t1.i32.npy')]),
                ad / 'rooms_after.npz',
                m1_all_idx, len(pos_t0_19),
                get_t1_pil_fn=lambda loc: Image.open(paths_r3[loc]).convert('RGB'),
                get_t1_meta_hint_fn=hint_r3,
                max_named_touched=50,
            )

        # 4. Tier 2B British Library 250K
        bl_arms = list((SURGERY_DATA / 't2b' / 'arms').glob('arm1_frozen_*'))
        if bl_arms:
            ad = bl_arms[0]
            meta_bl = pq.read_table(SURGERY_DATA / 's0' / 'bl250k' / 'meta.parquet', columns=['path', 'subset'])
            paths_bl = meta_bl['path'].to_pylist()
            sub_bl = np.array([str(x) if x is not None else '' for x in meta_bl['subset'].to_pylist()])
            def hint_bl(locs):
                vals, cnts = np.unique(sub_bl[locs], return_counts=True)
                return '19th-century British Library book images: ' + ', '.join(f'{v} ({100*c/len(locs):.0f}%)' for c, v in sorted(zip(cnts, vals), reverse=True)[:3])
            build_surgery_world(
                't2b',
                'Tier 2B: MONET 19.3M + British Library (+250,000 engravings & plates)',
                'Grey = unchanged MONET rooms · Amber = split · Cyan = new British Library rooms',
                np.concatenate([pos_t0_19, np.load(ad / 'pos_t1.f32.npy')]),
                np.concatenate([rr_t0_19, np.load(ad / 'row_room_t1.i32.npy')]),
                ad / 'rooms_after.npz',
                m1_all_idx, len(pos_t0_19),
                get_t1_pil_fn=lambda loc: Image.open(paths_bl[loc]).convert('RGB'),
                get_t1_meta_hint_fn=hint_bl,
                max_named_touched=40,
            )

    # 5. S6 Growth Replay (8 rounds + round slider + sampled row point cloud)
    growth_dir = SURGERY_DATA / 'growth'
    if (growth_dir / 'rounds.json').exists() and (growth_dir / 'sample2m.npz').exists():
        build_growth_world(growth_dir)


def build_growth_world(growth_dir: Path):
    """Export /data2/hunt-lab/cluster/surgery-growth/world.json with per-round room birth/split states,
    tight hulls, inherited MONET names for untouched rooms, and a 200K-row point cloud (drawn from
    sample2m.npz) with arrival_round so the 3D round slider shows both rooms and rows appearing round by round!"""
    wdir = OUT_CLUSTER / 'surgery-growth'
    wdir.mkdir(parents=True, exist_ok=True)
    rounds_doc = json.loads((growth_dir / 'rounds.json').read_text())
    rz = np.load(growth_dir / 'rooms_final.npz')
    pos_all = np.load(growth_dir / 'pos_final.f32.npy')
    rr_all = np.load(growth_dir / 'row_room_final.i32.npy')
    t0_pos = np.load(SURGERY_DATA / 't1' / 't0_pos.i32.npy')
    n0 = len(t0_pos)

    rspaced = rz['rspaced']
    rcen = rz['rcen']
    rrad = rz['rrad']
    rmass = rz['rmass']
    room_birth = rz['room_birth']
    room_parent = rz['room_parent']
    room_state = [str(x) for x in rz['room_state']]
    untouched = set(int(x) for x in rz['untouched_rooms'])
    n_rooms = len(rspaced)

    # Inherit names for untouched rooms ($0) and also overlap-match new/split rooms to e3w-dbal-l2 for instant $0 labels
    # (Tier 1 rooms are all MONET images, so full-data e3w-dbal-l2 covers every room at $0 extra naming spend!)
    all_m1_idx = np.concatenate([t0_pos, np.load(SURGERY_DATA / 't1' / 't1_pos.i32.npy')])
    all_names = inherit_existing_monet_names(all_m1_idx, rr_all, np.arange(n_rooms, dtype=np.int32))

    # Build tight hulls on uniform 1.5M subsample
    step = max(1, len(pos_all) // 1_500_000)
    sub_pos = pos_all[::step]
    sub_r = rr_all[::step]
    o = np.argsort(sub_r, kind='stable')
    rs_s, ps_s = sub_r[o], sub_pos[o]
    u_r, s_r = np.unique(rs_s, return_index=True)
    e_r = np.r_[s_r[1:], len(rs_s)]
    pts_by_room = {int(r): ps_s[a:b] for r, a, b in zip(u_r, s_r, e_r)}

    lo = np.percentile(rspaced, 1, axis=0)
    hi = np.percentile(rspaced, 99, axis=0)
    span = float(max(hi - lo))
    mid = (lo + hi) * 0.5
    scale_vis = 80.0 / max(span, 1e-6)

    # Track per-room first split round (if a T0 room was split in round k, record split_round=k)
    first_split_round = {}
    for rdoc in rounds_doc['rounds']:
        rnum = int(rdoc['round'])
        for rm in rdoc['rooms_table']:
            if rm['state'] == 'split' and rm['id'] not in first_split_round:
                first_split_round[int(rm['id'])] = rnum

    rooms_out = []
    for rid in range(n_rooms):
        if rmass[rid] <= 0:
            continue
        st = room_state[rid]
        br = int(room_birth[rid])
        sr = int(first_split_round.get(rid, br if st == 'split' else 99))
        pts = pts_by_room.get(rid, np.empty((0, 3)))
        if len(pts) >= 4:
            pts_shifted = (pts - rcen[rid] + rspaced[rid] - mid) * scale_vis
            hull = tight_hull_mesh(pts_shifted, keep=0.85)
        else:
            c_vis = (rspaced[rid] - mid) * scale_vis
            hull = {'v': [], 'f': [], 'center': [round(float(x), 3) for x in c_vis], 'radius': round(float(rrad[rid] * scale_vis), 3)}
        info = all_names.get(rid, {})
        rooms_out.append({
            'id': rid,
            'status': st,
            'birth_round': br,
            'split_round': sr,
            'parent_room': int(room_parent[rid]),
            'count': int(rmass[rid]),
            'center': [round(float(x), 3) for x in ((rspaced[rid] - mid) * scale_vis)],
            'radius': round(float(rrad[rid] * scale_vis), 3),
            'name': info.get('name', f'Room {rid}'),
            'description': info.get('description', ''),
            'sheet': None,
            'v': hull['v'],
            'f': hull['f'],
        })

    # Export a 180K-point cloud drawn from sample2m.npz (shifted to spaced room centers) for live round-slider row rendering!
    s2m = np.load(growth_dir / 'sample2m.npz')
    rng = np.random.default_rng(0)
    pick = np.sort(rng.choice(len(s2m['pos']), 180_000, replace=False))
    p_pts = s2m['pos'][pick]
    p_rr = s2m['room_id'][pick]
    p_ar = s2m['arrival_round'][pick]
    p_kd = s2m['kind'][pick]
    # Shift each point to its room's spaced center
    valid = (p_rr >= 0) & (p_rr < n_rooms)
    p_pts = p_pts[valid]; p_rr = p_rr[valid]; p_ar = p_ar[valid]; p_kd = p_kd[valid]
    p_vis = ((p_pts - rcen[p_rr] + rspaced[p_rr] - mid) * scale_vis).astype(np.float32)
    np.save(wdir / 'points_xyz.f32.npy', p_vis)
    (wdir / 'points_xyz.bin').write_bytes(p_vis.tobytes())
    (wdir / 'points_round.u8.bin').write_bytes(p_ar.astype(np.uint8).tobytes())
    (wdir / 'points_kind.u8.bin').write_bytes(p_kd.astype(np.uint8).tobytes())

    round_summaries = [
        {
            'round': int(rd['round']),
            'rows_total': int(rd['rows_total']),
            'rows_added': int(rd['rows_added']),
            'rooms_total': int(rd['rooms_total']),
            'rooms_new_this_round': int(rd.get('rooms_new_this_round', 0)),
            'rooms_split_this_round': int(rd.get('rooms_split_this_round', 0)),
            'nov_wide15': rd['scores'].get('new_novel', {}).get('wide15'),
            'nov_wide100': rd['scores'].get('new_novel', {}).get('wide100'),
            'disp_p95': rd['stability_vs_r0']['room_disp_p95_radii'],
        }
        for rd in rounds_doc['rounds']
    ]

    world = {
        'tier': 'growth',
        'title': 'S6 Growth Replay: 8 Rounds of Sequential Local Surgery (15.56M -> 19.33M)',
        'subtitle': 'Slide round 0..8 · Grey = unchanged T0 · Amber = split · Teal = new rooms born in current round · Cyan = earlier new rooms',
        'has_rounds': True,
        'max_round': 8,
        'n_points': int(len(p_vis)),
        'round_summaries': round_summaries,
        'counts': {
            'total_rows': int(len(pos_all)),
            't0_rows': int(n0),
            't1_rows': int(len(pos_all) - n0),
            'rooms_total': len(rooms_out),
            'rooms_unchanged': sum(1 for r in rooms_out if r['status'] == 'unchanged'),
            'rooms_split': sum(1 for r in rooms_out if r['status'] == 'split'),
            'rooms_new': sum(1 for r in rooms_out if r['status'] == 'new'),
        },
        'naming_cost_usd': 0.0,
        'rooms': rooms_out,
    }
    (wdir / 'world.json').write_text(json.dumps(world, separators=(',', ':')))
    for root, dirs, files in os.walk(wdir):
        os.chmod(root, 0o755)
        for f in files:
            os.chmod(Path(root) / f, 0o644)
    log('built surgery-growth with 8-round slider:', world['counts'])


if __name__ == '__main__':
    run_all_s4()
