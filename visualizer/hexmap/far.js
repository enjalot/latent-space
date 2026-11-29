/** far: the baked far view. Tile pyramid baked/far/{z}/{x}_{y}.webp (flat colour per cell, water transparent) and its
 *  twin baked/far-add/… (arrival share, flags, collection, log count; nearest filtering), plus baked/borders.far.bin
 *  (x0, y0, x1, y1, kind: 1 family / 0 cluster). The level is chosen so a tile pixel is about one screen pixel; coarser
 *  tiles stay under finer ones until those arrive. No cell data is needed for any of it. */
import { fetchBitmap, fetchMaybeGz } from './bundle.js';
import { polylineSegments } from './polyline.js';

export function createFar(B, R, O, opts = {}) {
  const f = B.baked.farGeom, base = B.base + 'baked/', cap = opts.tileCap ?? 64;
  // only tiles with land exist: baked-5 lists them (manifest.baked.present); for older bundles a 404 is remembered so it is never asked again
  const tiles = new Map(); let frame = 0, inflight = 0;
  const F = { stats: { tiles: 0 }, onChange: () => {}, lines: null };
  fetchMaybeGz(base + 'borders.far.bin', 'far').then(buf => {
    if (!buf) return; const p = polylineSegments(buf, O);
    F.lines = { cluster: R.lineSet(p.cluster), family: R.lineSet(p.family) }; F.onChange();
  }).catch(e => console.warn('far borders', e.message));
  const rect = (z, x, y) => { const s = f.side / 2 ** z; return [f.origin[0] + x * s, f.origin[1] + y * s, f.origin[0] + (x + 1) * s, f.origin[1] + (y + 1) * s]; };
  // baked-5: a tile the bundle does not list is open water: drawn as nothing, never requested
  const has = (d, z, x, y) => !f.present || !!f.present[d]?.[z]?.has(y * 2 ** z + x);
  function load(k, z, x, y) {
    if (!has('far', z, x, y)) { tiles.set(k, { z, x, y, state: 'none', used: frame }); return; }
    const t = { z, x, y, state: 'loading', used: frame, ctrl: new AbortController() }; tiles.set(k, t); inflight++;
    const get = d => (has(d, z, x, y) ? fetchBitmap(`${base}${d}/${z}/${x}_${y}.webp`, 'far', t.ctrl.signal) : Promise.resolve(null));
    // baked-2: far-meta carries collection, count and share; far-add is only needed for its new-cluster flag ("Only new regions")
    Promise.all([get('far'), !f.meta || F.needFlags ? get('far-add').catch(() => null) : null, f.meta ? get(f.meta3 ? 'far-meta3' : 'far-meta').catch(() => null) : null])
      .then(([a, b, c]) => { if (!a) { t.state = 'none'; return; } t.tex = R.tileTex(a, false); t.add = b ? R.tileTex(b, true) : null; t.meta = c ? R.tileTex(c, true) : null; a.close?.(); b?.close?.(); c?.close?.(); t.state = 'ready'; F.stats.tiles++; })
      .catch(e => { if (e.name === 'AbortError') tiles.delete(k); else t.state = 'none'; })
      .finally(() => { inflight--; F.onChange(); });
  }
  function loadFlags(t, k) {
    t.addLoading = true; if (!has('far-add', t.z, t.x, t.y)) return; inflight++;
    fetchBitmap(`${base}far-add/${t.z}/${t.x}_${t.y}.webp`, 'far').then(b => { if (b) { t.add = R.tileTex(b, true); b.close?.(); } }).catch(() => {}).finally(() => { inflight--; F.onChange(); });
  }
  /** fetch for view v (map rect + k); returns how many wanted tiles are missing */
  F.update = (v, wantAny) => {
    frame++; if (!wantAny) return 0;
    const zt = Math.max(0, Math.min(f.levels[f.levels.length - 1], Math.ceil(Math.log2(v.k * f.side / f.tile_px) - 0.2)));
    let want = 0; const keep = new Set();
    for (let z = 0; z <= zt; z++) {
      const s = f.side / 2 ** z, ax = Math.floor((v.x0 - f.origin[0]) / s), bx = Math.floor((v.x1 - f.origin[0]) / s), ay = Math.floor((v.y0 - f.origin[1]) / s), by = Math.floor((v.y1 - f.origin[1]) / s);
      for (let y = ay; y <= by; y++) for (let x = ax; x <= bx; x++) {
        if (x < 0 || y < 0 || x >= 2 ** z || y >= 2 ** z) continue;
        const k = `${z}/${x}_${y}`; keep.add(k);
        const t = tiles.get(k); if (t) { t.used = frame; if (t.state === 'ready' && f.meta && F.needFlags && !t.add && !t.addLoading) loadFlags(t, k); continue; }
        if (!has('far', z, x, y)) { tiles.set(k, { z, x, y, state: 'none', used: frame }); continue; }    // listed absent: water, nothing to wait for
        want++; if (inflight < 6) load(k, z, x, y);
      }
    }
    for (const [k, t] of tiles) if (t.state === 'loading' && !keep.has(k)) t.ctrl.abort();
    const ready = [...tiles.entries()].filter(([, t]) => t.state === 'ready' && t.z > 0 && t.used < frame).sort((a, b) => a[1].used - b[1].used);
    for (let i = 0; i < ready.length && tiles.size > cap; i++) { const [k, t] = ready[i]; R.dropTex(t.tex); R.dropTex(t.add); R.dropTex(t.meta); tiles.delete(k); }
    F.zt = zt; return want;
  };
  /** draw ready tiles in view, coarse first so finer ones cover them */
  // a coarser tile is drawn only where the finest level is not ready yet: drawn under finer tiles, its blurred land showed
  // through their water as a light halo / fill between territories
  const covered = (t, v) => {
    const zt = F.zt, n = 2 ** (zt - t.z), s = f.side / 2 ** zt;
    for (let y = t.y * n; y < (t.y + 1) * n; y++) for (let x = t.x * n; x < (t.x + 1) * n; x++) {
      const x0 = f.origin[0] + x * s, y0 = f.origin[1] + y * s; if (x0 > v.x1 || x0 + s < v.x0 || y0 > v.y1 || y0 + s < v.y0) continue;
      const c = tiles.get(`${zt}/${x}_${y}`); if (!c || (c.state !== 'ready' && c.state !== 'none')) return false;
    }
    return true;
  };
  F.draw = (v, o) => {
    const list = [...tiles.values()].filter(t => t.state === 'ready' && t.z <= F.zt).sort((a, b) => a.z - b.z);
    for (const t of list) { const r = rect(t.z, t.x, t.y); if (r[0] > v.x1 || r[2] < v.x0 || r[1] > v.y1 || r[3] < v.y0) continue;
      if (t.z < F.zt && covered(t, v)) continue; t.used = frame; if (t.meta) R.farTile(t.tex, t.meta, r, { ...o, addFormat: f.meta3 ? 3 : 2 }, t.add); else R.farTile(t.tex, t.add, r, { ...o, addFormat: 1 }); }
  };
  F.pending = () => inflight;
  F.dispose = () => { for (const t of tiles.values()) { t.ctrl?.abort(); R.dropTex(t.tex); R.dropTex(t.add); } R.dropLines(F.lines?.cluster); R.dropLines(F.lines?.family); };
  return F;
}
