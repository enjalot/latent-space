"""The map itself, from the basemap recipe CLI (a latent-basemap checkout with `--dim 2`, given by `[recipe] basemap`).

`[recipe] mode`:
  "build"        the recipe from scratch on the base collection's vectors: (center), levels, top, chain, rows, rooms.
  "from_levels"  centroid levels and every row's 15 nearest finest centroids already exist (`levels_from` = a recipe map
                 or build directory with levels/<name>/centroids.npy; `levels`, `top15`, `cos1`, `parents`,
                 `parent_keys` as the recipe's `init` takes them): init, top, chain, rows (no search), rooms.
  "existing"     a finished recipe map directory (`map_dir`: top, chain and rows done): linked/copied, then scaled.
`top` = "dreams" (Recipe v2 DREAMS-openTSNE), "umap" (legacy UMAP), or a (k, 2) .npy of positions made elsewhere.

The result is a recipe map directory `<work>/map/` in 2D. After placement one scale factor is applied (world, top,
layer) so the median ~`target_room_size`-row room has radius `room_radius` (the unit the recipe's frozen update
settings were set in); then `rooms --flat`.
"""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

import numpy as np

from .adapters import open_vectors
from .hexlib import log


def use_basemap(cfg):
    root = cfg.sec('recipe').get('basemap')
    if root and root not in sys.path:
        sys.path.insert(0, root)
    import basemap.recipe  # noqa: F401  (fails clearly when the checkout is missing)


def native_2d(cfg) -> bool:
    """True when the recipe checkout takes `--dim 2` itself (then no z = 0 padding and no island shim is needed)."""
    use_basemap(cfg)
    import basemap.recipe.__main__ as M
    import inspect
    return '--dim' in inspect.getsource(M)


def run_recipe(cfg, *args):
    r = cfg.sec('recipe'); env = dict(os.environ); root = r['basemap']
    env['PYTHONPATH'] = root + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    env.setdefault('OMP_NUM_THREADS', str(cfg.threads))
    cmd = [r['python'] or sys.executable, '-m', 'basemap.recipe', *map(str, args)]
    log('recipe:', ' '.join(cmd[2:])); subprocess.run(cmd, check=True, env=env)


@contextmanager
def gpu(cfg, tag):
    """The GPU lease hook: `[gpu] lease = "module:Class"` (constructed with `kwargs` and controller_id=tag, then
    acquire() / release()); then wait until `need_mib` is free. Off when lease is empty or the device is the CPU."""
    g = cfg.sec('gpu'); obj = None
    if g['lease'] and cfg.map['device'] != 'cpu':
        mod, _, name = g['lease'].partition(':'); cls = getattr(importlib.import_module(mod), name)
        kw = {k: (None if v == 'none' else v) for k, v in g.get('kwargs', {}).items()}       # TOML has no null: "none"
        obj = cls(**{**kw, 'controller_id': f'hexmap-{tag}'}); obj.acquire(); log('GPU lease taken', tag)
        need = int(g['need_mib']); t = time.monotonic()
        while True:
            free = int(subprocess.run(['nvidia-smi', '--query-gpu=memory.free', '--format=csv,noheader,nounits'], capture_output=True, text=True).stdout.split()[0])
            if free >= need or time.monotonic() - t > 3600:
                break
            time.sleep(5)
    try:
        yield
    finally:
        if obj is not None:
            obj.release(); log('GPU lease released', tag)


def _arr(spec):
    if spec.startswith('npz:'):
        f, _, k = spec[4:].rpartition(':'); return np.load(f)[k]
    return np.load(spec)


def pad3(W):
    W = np.asarray(W, np.float64); return np.c_[W[:, :2], np.zeros(len(W))]


def room_scale(cfg, Wf, mass):
    from basemap.recipe.rooms import cut_rooms_kmeans, room_stats
    r = cfg.sec('recipe'); k = max(4, int(round(int(mass.sum()) / int(r['target_room_size']))))
    lab, _ = cut_rooms_kmeans(pad3(Wf), mass, k, seed=0); _, _, rrad = room_stats(pad3(Wf), mass, lab, k)
    np.save(cfg.work / 'room-labels.i32.npy', lab.astype(np.int32))    # reused by `rooms --labels` (k-means is scale-free)
    return float(float(r['room_radius']) / np.median(rrad)), k


def vector_args(cfg, coll):
    """The collection's vectors as `--vectors` parts for the recipe CLI (a part: files joined by commas, `@index.npy`
    for a storage-order mapping). Kinds the CLI cannot read (py adapters) use the copy `hexmap prep` writes."""
    v = coll.vectors; k = v.get('kind', 'npy')
    if k == 'npy':
        return [','.join(v['files']) + (f"@{v['rows']}" if v.get('rows') else '')]
    if k == 'gather':
        return [','.join(s['files']) + (f"@{s['index']}" if s.get('index') else '') for s in v['segments']]
    p = cfg.work / 'vectors' / f'{coll.key}.f16.npy'
    if not p.exists():
        raise RuntimeError(f'{p} missing: run `python -m hexmap prep` first')
    return [str(p)]


def build_map(cfg):
    """Writes <work>/map with the recipe CLI (2D). Skips what exists."""
    use_basemap(cfg); r = cfg.sec('recipe'); m = cfg.work / 'map'; rec_p = cfg.work / 'map.json'
    if (m / 'rooms.npz').exists() and rec_p.exists():
        log('map exists'); return json.loads(rec_p.read_text())
    if not native_2d(cfg):
        raise RuntimeError(f"{r['basemap']}: this recipe checkout has no --dim 2; use one that has (latent-basemap main, 2026-11-29 or later)")
    base = cfg.base(); vec = [] if r['mode'] == 'existing' else vector_args(cfg, base); dev = cfg.map['device']; t0 = time.monotonic(); dim = str(int(r['dim']))
    if not (m / 'layer.f32.npy').exists() and r['mode'] == 'existing':
        # a finished recipe map (top, chain, rows done): link what is not rewritten, copy what the scale rewrites
        import shutil
        src = Path(r['map_dir']); m.mkdir(parents=True, exist_ok=True)
        for f in ('levels', 'top15.i32.npy', 'cos1.f32.npy', 'parents.npz', 'center.npy', 'center.json'):
            if (src / f).exists() and not (m / f).exists():
                os.symlink((src / f).resolve(), m / f)
        for f in ('recipe.json', 'top.npy', 'world.npz', 'layer.f32.npy'):
            shutil.copyfile(src / f, m / f)
        scale_map(cfg, m)
    if not (m / 'layer.f32.npy').exists():
        if r['mode'] == 'from_levels':
            args = ['init', '--map', m, '--from', r['levels_from'], '--dim', dim]
            for k in ('levels', 'top15', 'cos1', 'parents', 'parent_keys'):
                if r.get(k):
                    args += [f"--{k.replace('_', '-')}", r[k] if not isinstance(r[k], list) else ','.join(map(str, r[k]))]
            run_recipe(cfg, *args)
        elif r['mode'] == 'build':
            n = len(open_vectors(base.vectors)); sizes = [int(x) for x in r['sizes']] if r.get('sizes') else chain_sizes(n, float(r['rows_per_cell']))
            with gpu(cfg, 'levels'):
                if not (m / 'levels' / str(sizes[-1]) / 'centroids.npy').exists():
                    if r['center']:
                        run_recipe(cfg, 'center', '--map', m, '--vectors', *vec)
                    run_recipe(cfg, 'levels', '--map', m, '--vectors', *vec, '--sizes', ','.join(map(str, sizes)), '--device', dev, '--dim', dim)
        else:
            raise ValueError(f"[recipe] mode {r['mode']!r}")
        top = r['top']
        if top == 'dreams':
            run_recipe(cfg, 'top', '--map', m, '--dreams', '--dreams-seed', int(cfg.map['seed']), '--threads', cfg.threads)
        elif top == 'umap':
            run_recipe(cfg, 'top', '--map', m, '--umap', '--umap-seed', int(cfg.map['seed']))
        else:
            run_recipe(cfg, 'top', '--map', m, '--positions', top)
        searching = r['mode'] == 'build'                     # from_levels reuses top15: no GPU work in chain or rows
        with gpu(cfg, 'rows') if searching else nullcontext():
            run_recipe(cfg, 'chain', '--map', m, '--device', dev if searching else 'cpu')
            run_recipe(cfg, 'rows', '--map', m, '--vectors', *vec, '--device', dev if searching else 'cpu', '--threads', cfg.threads)
        scale_map(cfg, m)
    with gpu(cfg, 'rooms'):
        if not (m / 'rooms.npz').exists():
            lab = cfg.work / 'room-labels.i32.npy'               # the cut the scale was measured on: no second k-means
            run_recipe(cfg, 'rooms', '--map', m, '--flat', '--device', dev, '--target-room-size', r['target_room_size'], *(['--labels', lab] if lab.exists() else []))
    rec = dict(mode=r['mode'], recipe=json.loads((m / 'recipe.json').read_text()), scale=json.loads((m / 'scale.json').read_text()),
               seconds=round(time.monotonic() - t0, 1))
    rec_p.write_text(json.dumps(rec, indent=1)); return rec


def scale_map(cfg, m):
    """`[recipe] scale`: "auto" (default) = the factor that makes the median radius of the recipe's flat rooms
    (`target_room_size` rows each) equal `room_radius`; 0.2306 is the median room radius of the 3D 19.3M map the
    recipe's frozen update settings were tuned on, so with it the settings' distances (island margin, clearance,
    spacing) mean the same number of room radii on this map. A number = use that factor (to rebuild an earlier map
    exactly); the measured factor is logged either way. Positions are multiplied in place (rows in float32)."""
    r = cfg.sec('recipe'); Wf = np.load(m / 'world.npz')['W']; mass = finest_mass(m, len(Wf)); s, k = room_scale(cfg, Wf, mass); measured = s
    if str(r.get('scale', 'auto')) != 'auto':
        log(f"scale: measured {s!r}, using the configured {r['scale']!r}"); s = float(r['scale'])
    else:
        log(f'scale: {s!r} (median room radius rule)')
    _scale_files(m, s)
    (m / 'scale.json').write_text(json.dumps(dict(scale=s, measured=measured, rooms=k, room_radius=r['room_radius'], target_room_size=r['target_room_size'],
                                                  rule='median radius of the flat rooms = room_radius (or the configured factor)'), indent=1))


def _scale_files(m, s):
    z = dict(np.load(m / 'world.npz')); np.savez(m / 'world.npz', **{k: v * s for k, v in z.items()})
    np.save(m / 'top.npy', np.load(m / 'top.npy') * s)
    L = np.load(m / 'layer.f32.npy', mmap_mode='r+')
    for a in range(0, len(L), 1 << 24):
        L[a:a + (1 << 24)] = L[a:a + (1 << 24)] * np.float32(s)
    L.flush(); del L


def chain_sizes(n, rows_per_cell):
    import math
    fine = 2 ** int(round(math.log2(max(256, n / rows_per_cell)))); sizes = [fine]
    while sizes[0] // 8 >= 256 and len(sizes) < 3 and sizes[0] > 2048:
        sizes.insert(0, sizes[0] // 8)
    if len(sizes) == 1:
        sizes.insert(0, max(64, fine // 8))
    return sizes


def finest_mass(m, k):
    p_cell = m / 'cell.i32.npy'
    if p_cell.exists():
        I = np.load(p_cell, mmap_mode='r'); mass = np.zeros(k, np.int64)
        for a in range(0, len(I), 1 << 24):
            mass += np.bincount(np.asarray(I[a:a + (1 << 24)]), minlength=k)
        return mass
    I = np.load(m / 'top15.i32.npy', mmap_mode='r'); mass = np.zeros(k, np.int64)
    for a in range(0, len(I), 1 << 24):
        mass += np.bincount(np.asarray(I[a:a + (1 << 24), 0]), minlength=k)
    return mass


def finest_of_rows(m):
    p_cell = m / 'cell.i32.npy'
    if p_cell.exists():
        return np.load(p_cell, mmap_mode='r')
    I = np.load(m / 'top15.i32.npy', mmap_mode='r'); out = np.empty(len(I), np.int64)
    for a in range(0, len(I), 1 << 24):
        out[a:a + (1 << 24)] = I[a:a + (1 << 24), 0]
    return out


# ------------------------------------------------------------------ prep
def prep(cfg):
    """Builds the caches of `gather` segments that carry a `build` block, and float16 copies of collections whose
    vectors the recipe CLI cannot read directly (`kind = "py"`)."""
    from .adapters import materialize, vector_segments_to_build
    out = cfg.work / 'vectors'; out.mkdir(parents=True, exist_ok=True); rec = {}
    for c in [cfg.base()] + cfg.additions():
        for seg in vector_segments_to_build(c.vectors):
            log(f'{c.key}: building {seg["files"][0]}'); rec[f'{c.key}:materialize'] = materialize(seg, procs=min(cfg.threads, 8), log=log)
        p = out / f'{c.key}.f16.npy'
        if c.vectors.get('kind', 'npy') in ('npy', 'gather') or p.exists():
            continue
        X = open_vectors(c.vectors); o = np.lib.format.open_memmap(p.with_suffix('.part.npy'), mode='w+', dtype=np.float16, shape=(len(X), X.dim))
        for a, v in X.blocks():
            o[a:a + len(v)] = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        o.flush(); del o; os.replace(p.with_suffix('.part.npy'), p); rec[c.key] = dict(rows=len(X), dim=X.dim)
    (cfg.work / 'prep.json').write_text(json.dumps(rec, indent=1)); return rec
