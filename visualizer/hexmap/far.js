/** far: the baked far view. Tile pyramid baked/far/{z}/{x}_{y}.webp (flat colour per cell, water transparent) and its
 *  twin baked/far-add/… (arrival share, flags, collection, log count; nearest filtering), plus baked/borders.far.bin
 *  (x0, y0, x1, y1, kind: 1 family / 0 cluster). The level is chosen so a tile pixel is about one screen pixel; coarser
 *  tiles stay under finer ones until those arrive. No cell data is needed for any of it. */
import { fetchBitmap, fetchMaybeGz } from './bundle.js';
import { polylineSegments } from './polyline.js';

export function createFar(B, R, O, opts = {}) {
  const f = B.baked.farGeom, base = B.base + 'baked/', cap = opts.tileCap ?? 64;
  // picture maps with tuned far tiles (design far_tuned): the colour tile of the current mode, tuned per cell before
  // averaging, drawn as it is; tiles are kept per mode, so a mode switch loads the other pyramid (main.js holds the
  // picture until it is in)
  const tuned = opts.tuned || null; let mode = opts.mode || 'dark';
  const kp = () => (tuned ? mode + '|' : '');
  const dens = !!opts.density && !!B.baked.far?.meta && (!f.present || !!f.present['far-meta']);      // a text map's count tiles (exact, 8 bit)
  // only tiles with land exist: baked-5 lists them (manifest.baked.present); for older bundles a 404 is remembered so it is never asked again
  const tiles = new Map(); let frame = 0, inflight = 0; const FADE_MS = 220;      // a newly arrived finer tile fades in once, over this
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
    const t = { z, x, y, mode: tuned ? mode : null, state: 'loading', used: frame, ctrl: new AbortController() }; tiles.set(k, t); inflight++;
    const get = d => (has(d, z, x, y) ? fetchBitmap(`${base}${d}/${z}/${x}_${y}.webp`, 'far', t.ctrl.signal) : Promise.resolve(null));
    // baked-2: far-meta carries collection, count and share; far-add is only needed for its new-cluster flag ("Only new regions")
    // text maps (plain) read far-meta for the count alone: the design draws them on the mode's density ramp, not the stored colour
    const metaName = f.plain ? (dens ? 'far-meta' : null) : f.meta ? (f.meta3 ? 'far-meta3' : 'far-meta') : null;
    const colour = tuned ? fetchBitmap(B.base + tuned.files[t.mode].replace('{t}', z).replace('{x}', x).replace('{y}', y), 'far', t.ctrl.signal) : get('far');
    const tlu = opts.tlUrl?.(z, x, y);      // a timeline map: its far tile of births and arrivals, beside the colour tile
    Promise.all([colour, tlu ? fetchBitmap(tlu, 'far', t.ctrl.signal).catch(() => null) : null, f.plain ? null : !f.meta || F.needFlags ? get('far-add').catch(() => null) : null, metaName ? get(metaName).catch(() => null) : null])      // plain (text maps): the colour tile and its count
      // the uploads (a colour tile with its mipmaps, a few ms each) wait for the frame loop: one or two a frame (F.update)
      .then(([a, tl, b, c]) => { if (!a) { t.state = 'none'; return; } t.state = 'decoded'; tileUploads.push([t, a, tl, b, c]); })
      .catch(e => { if (e.name === 'AbortError') tiles.delete(k); else t.state = 'none'; })
      .finally(() => { inflight--; F.onChange(); });
  }
  function loadFlags(t, k) {
    t.addLoading = true; if (!has('far-add', t.z, t.x, t.y)) return; inflight++;
    fetchBitmap(`${base}far-add/${t.z}/${t.x}_${t.y}.webp`, 'far').then(b => { if (b) { t.add = R.tileTex(b, true); b.close?.(); } }).catch(() => {}).finally(() => { inflight--; F.onChange(); });
  }
  /** fetch for view v (map rect, k CSS px per map unit, dpr); returns how many wanted tiles are missing */
  F.deepTexelsPerUnit = f.tile_px * 2 ** f.levels[f.levels.length - 1] / f.side;
  const tileUploads = [];
  function uploadTiles() {
    const t0 = performance.now();
    while (tileUploads.length) {
      const [t, a, tl, b, c] = tileUploads.shift();
      if (t.state === 'decoded') { t.tex = R.tileTex(a, false); if (tl) t.tl = R.tileTex(tl, true); t.add = b ? R.tileTex(b, true) : null; t.meta = c ? R.tileTex(c, true) : null; t.state = 'ready'; t.readyAt = performance.now(); F.stats.tiles++; }
      for (const x of [a, tl, b, c]) x?.close?.();
      if (performance.now() - t0 > 2) break;
    }
  }
  F.update = (v, wantAny) => {
    uploadTiles();
    frame++; if (!wantAny) { F.fading = false; return 0; }      // not drawn: nothing is fading (else idle() waits forever)
    // level chosen in device pixels (v.dpr): a tile texel is at most ~1.15 device pixels, so high-density screens get the
    // finer level instead of a magnified, blurred coarser one
    const zt = Math.max(0, Math.min(f.levels[f.levels.length - 1], Math.ceil(Math.log2(v.k * (v.dpr || 1) * f.side / f.tile_px) - 0.2)));
    let want = 0; const keep = new Set();
    for (let z = 0; z <= zt; z++) {
      const s = f.side / 2 ** z, ax = Math.floor((v.x0 - f.origin[0]) / s), bx = Math.floor((v.x1 - f.origin[0]) / s), ay = Math.floor((v.y0 - f.origin[1]) / s), by = Math.floor((v.y1 - f.origin[1]) / s);
      for (let y = ay; y <= by; y++) for (let x = ax; x <= bx; x++) {
        if (x < 0 || y < 0 || x >= 2 ** z || y >= 2 ** z) continue;
        const k = `${kp()}${z}/${x}_${y}`; keep.add(k);
        const t = tiles.get(k); if (t) { t.used = frame; if (t.state === 'ready' && f.meta && F.needFlags && !t.add && !t.addLoading) loadFlags(t, k); continue; }
        if (!has('far', z, x, y)) { tiles.set(k, { z, x, y, state: 'none', used: frame }); continue; }    // listed absent: water, nothing to wait for
        want++; if (inflight < 6) load(k, z, x, y);
      }
    }
    for (const [k, t] of tiles) if (t.state === 'loading' && !keep.has(k)) t.ctrl.abort();
    const ready = [...tiles.entries()].filter(([, t]) => t.state === 'ready' && t.z > 0 && t.used < frame).sort((a, b) => a[1].used - b[1].used);
    for (let i = 0; i < ready.length && tiles.size > cap; i++) { const [k, t] = ready[i]; R.dropTex(t.tex); R.dropTex(t.add); R.dropTex(t.meta); R.dropTex(t.tl); tiles.delete(k); }
    F.zt = zt; return want;
  };
  /** draw ready tiles in view, coarse first so finer ones cover them */
  // a coarser tile is drawn only where the finest level is not ready yet: drawn under finer tiles, its blurred land showed
  // through their water as a light halo / fill between territories
  // a tile counts as shown when it is ready and has finished fading in, or when the bundle lists it as water; an area
  // is covered when its own tile is shown or all four quarters are covered at the next level (down to the target level)
  const shown = (z, x, y) => { const t = tiles.get(`${kp()}${z}/${x}_${y}`); return !!t && (t.state === 'none' || (t.state === 'ready' && performance.now() - t.readyAt >= FADE_MS)); };
  const coveredBelow = (z, x, y, v) => {
    if (z > F.zt) return false;
    const s = f.side / 2 ** z, x0 = f.origin[0] + x * s, y0 = f.origin[1] + y * s;
    if (x0 > v.x1 || x0 + s < v.x0 || y0 > v.y1 || y0 + s < v.y0) return true;      // out of view: nothing to cover
    if (shown(z, x, y)) return true;
    if (z === F.zt) return false;
    for (let q = 0; q < 4; q++) if (!coveredBelow(z + 1, 2 * x + (q & 1), 2 * y + (q >> 1), v)) return false;
    return true;
  };
  /** a coarser tile is drawn only where finer tiles do not yet cover its area (all coarser levels under a missing finer
   *  one showed through as a light fill between territories, flickering in as levels changed) */
  const covered = (t, v) => { for (let q = 0; q < 4; q++) if (!coveredBelow(t.z + 1, 2 * t.x + (q & 1), 2 * t.y + (q >> 1), v)) return false; return true; };
  F.draw = (v, o) => {
    F.fading = false;
    const list = [...tiles.values()].filter(t => t.state === 'ready' && t.z <= F.zt && (!tuned || t.mode === mode)).sort((a, b) => a.z - b.z);
    for (const t of list) { const r = rect(t.z, t.x, t.y); if (r[0] > v.x1 || r[2] < v.x0 || r[1] > v.y1 || r[3] < v.y0) continue;
      if (t.z < F.zt && covered(t, v)) continue; t.used = frame;
      const fa = t.z === F.zt && t.z > 0 ? Math.min(1, (performance.now() - t.readyAt) / FADE_MS) : 1; if (fa < 1) F.fading = true;   // monotonic: from arrival, never restarted
      const ex = o.extra?.(t.z, t.x, t.y), ot = { ...o, alpha: (o.alpha ?? 1) * fa, tuned: !!tuned, tlt: t.tl || null, pres: ex?.pres || null, str: ex?.str || null };      // presence-1 tiles of the same (z, x, y)
      if (t.meta) R.farTile(t.tex, t.meta, r, { ...ot, addFormat: f.meta3 && !f.plain ? 3 : 2 }, t.add); else R.farTile(t.tex, t.add, r, { ...ot, addFormat: 1 }); }
  };
  /** the page's mode ('dark' | 'light'): with tuned tiles, the other pyramid is drawn from now on */
  F.setMode = m => { mode = m; F.onChange(); };
  F.tuned = !!tuned;
  F.pending = () => inflight + tileUploads.length + (F.fading ? 1 : 0);
  F.dispose = () => { for (const t of tiles.values()) { t.ctrl?.abort(); R.dropTex(t.tex); R.dropTex(t.add); R.dropTex(t.meta); R.dropTex(t.tl); } tiles.clear(); R.dropLines(F.lines?.cluster); R.dropLines(F.lines?.family); };
  return F;
}
