/** design: what the bundle bakes for the new design (docs/hexmap-format.md "Design additions", design-1): the coast
 *  distance field (a tile pyramid on the far frame, one level deeper), the sets a visitor can colour by (a far pyramid per
 *  set, per-cell group counts by block, sets.json), shared density bounds and the picker thumbnails. A bundle without
 *  `manifest.design` (or one made from another bake) simply has none of it: no contours, no "Colour by".
 *
 *  Every tile and block is fetched only when listed (design.present), verified (a tile must decode at its stated size,
 *  a block must inflate to cells x (groups + 1) counts) and retried after 1, 3, 10, then every 30 s while still wanted
 *  (the LAN server drops connections under load), and at once when the browser comes back online. */
import { fetchBitmap, fetchRange, SQ3 } from './bundle.js';

const BACKOFF = [1000, 3000, 10000, 30000];
const inflate = async buf => new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();

/** a tile pyramid on the far frame: tiles in view at the level whose texel is about one device pixel (coarser ones under
 *  it until it is there), fetched nearest first, kept up to `cap`, drawn coarse to fine where finer ones do not cover */
function pyramid(B, R, { url, present, levels, tilePx, nearest, cap = 64, inflightCap = 4 }) {
  const f = B.baked.farGeom, tiles = new Map(); let frame = 0, inflight = 0;
  const P = { zt: 0, onChange: () => {}, stats: { tiles: 0, failed: 0 } };
  const has = (z, x, y) => !!present?.[z]?.has(y * 2 ** z + x);
  const rect = (z, x, y) => { const s = f.side / 2 ** z; return [f.origin[0] + x * s, f.origin[1] + y * s, f.origin[0] + (x + 1) * s, f.origin[1] + (y + 1) * s]; };
  function load(k, t) {
    t.state = 'loading'; t.ctrl = new AbortController(); inflight++;
    fetchBitmap(url(t.z, t.x, t.y), 'design', t.ctrl.signal).then(bm => {
      if (!bm) throw new Error('missing');
      if (bm.width !== tilePx || bm.height !== tilePx) { bm.close?.(); throw new Error(`decoded ${bm.width}x${bm.height}`); }
      t.tex = R.tileTex(bm, nearest); bm.close?.(); t.state = 'ready'; P.stats.tiles++;
    }).catch(e => {
      if (e.name === 'AbortError') { tiles.delete(k); return; }
      t.tries = (t.tries || 0) + 1; t.state = 'retry'; t.next = performance.now() + BACKOFF[Math.min(t.tries - 1, 3)]; P.stats.failed++;
      setTimeout(() => P.onChange(), BACKOFF[Math.min(t.tries - 1, 3)] + 20);
    }).finally(() => { inflight--; P.onChange(); });
  }
  const onOnline = () => { for (const t of tiles.values()) if (t.state === 'retry') t.next = 0; P.onChange(); };
  addEventListener('online', onOnline);
  /** v: map rect + k + dpr; on: drawn this frame. Returns how many wanted tiles are missing. */
  P.update = (v, on) => {
    frame++; if (!on) return 0;
    const zt = Math.max(0, Math.min(levels - 1, Math.ceil(Math.log2(v.k * (v.dpr || 1) * f.side / tilePx) - 0.2)));
    P.zt = zt; let want = 0; const keep = new Set(), now = performance.now(), queue = [];
    for (let z = 0; z <= zt; z++) {
      const s = f.side / 2 ** z, ax = Math.floor((v.x0 - f.origin[0]) / s), bx = Math.floor((v.x1 - f.origin[0]) / s), ay = Math.floor((v.y0 - f.origin[1]) / s), by = Math.floor((v.y1 - f.origin[1]) / s);
      for (let y = ay; y <= by; y++) for (let x = ax; x <= bx; x++) {
        if (x < 0 || y < 0 || x >= 2 ** z || y >= 2 ** z || !has(z, x, y)) continue;
        const k = `${z}/${x}_${y}`; keep.add(k); let t = tiles.get(k);
        if (!t) tiles.set(k, t = { z, x, y, state: 'none', used: frame });
        t.used = frame;
        if (t.state === 'none' || (t.state === 'retry' && now >= t.next)) { want++; queue.push([k, t, z === zt ? 0 : 1, Math.hypot((x + 0.5) * s + f.origin[0] - v.cx, (y + 0.5) * s + f.origin[1] - v.cy)]); }
        else if (t.state !== 'ready') want++;
      }
    }
    queue.sort((a, b) => a[2] - b[2] || a[3] - b[3]);
    for (const [k, t] of queue) { if (inflight >= inflightCap) break; load(k, t); }
    for (const [k, t] of tiles) if (t.state === 'loading' && !keep.has(k)) t.ctrl.abort();
    const ready = [...tiles.entries()].filter(([, t]) => t.state === 'ready' && t.z > 0 && t.used < frame).sort((a, b) => a[1].used - b[1].used);
    for (let i = 0; i < ready.length && tiles.size > cap; i++) { R.dropTex(ready[i][1].tex); tiles.delete(ready[i][0]); }
    return want;
  };
  const shown = (z, x, y) => { if (!has(z, x, y)) return true; const t = tiles.get(`${z}/${x}_${y}`); return t?.state === 'ready'; };
  const coveredBelow = (z, x, y, v) => {
    if (z > P.zt) return false;
    const s = f.side / 2 ** z, x0 = f.origin[0] + x * s, y0 = f.origin[1] + y * s;
    if (x0 > v.x1 || x0 + s < v.x0 || y0 > v.y1 || y0 + s < v.y0) return true;
    if (shown(z, x, y)) return true; if (z === P.zt) return false;
    for (let q = 0; q < 4; q++) if (!coveredBelow(z + 1, 2 * x + (q & 1), 2 * y + (q >> 1), v)) return false;
    return true;
  };
  /** draw(tex, rect) for each ready tile in view, coarse first, a coarser one only where finer ones do not cover it yet */
  P.draw = (v, draw) => {
    const list = [...tiles.values()].filter(t => t.state === 'ready' && t.z <= P.zt).sort((a, b) => a.z - b.z);
    for (const t of list) {
      const r = rect(t.z, t.x, t.y); if (r[0] > v.x1 || r[2] < v.x0 || r[1] > v.y1 || r[3] < v.y0) continue;
      if (t.z < P.zt) { let cov = true; for (let q = 0; q < 4; q++) if (!coveredBelow(t.z + 1, 2 * t.x + (q & 1), 2 * t.y + (q >> 1), v)) { cov = false; break; } if (cov) continue; }
      t.used = frame; draw(t.tex, r, t.z, t.x, t.y);
    }
  };
  /** the ready texture of tile (z, x, y), or null */
  P.texAt = (z, x, y) => { const t = tiles.get(`${z}/${x}_${y}`); if (t) t.used = frame; return t?.state === 'ready' ? t.tex : null; };
  P.has = has;
  P.pending = () => inflight;
  P.dispose = () => { removeEventListener('online', onOnline); for (const t of tiles.values()) { t.ctrl?.abort(); R.dropTex(t.tex); } tiles.clear(); };
  return P;
}

export function createDesign(B, R, opts = {}) {
  const M = B.manifest.design, bk = B.baked;
  const ok = !!M && M.version === 'design-1' && (!M.made_from || ((M.made_from.baked_version ?? bk.version) === bk.version && (M.made_from.frame_half ?? bk.far.frame_half) === bk.far.frame_half));
  const D = { ok, density: ok ? M.density || null : null, sets: ok ? (M.sets || []) : [], thumb: M?.thumb || null, onChange: () => {}, stats: { blocks: 0, blockFailed: 0 } };
  if (!ok) { D.coast = null; D.update = () => 0; D.pending = () => 0; D.dispose = () => {}; D.setTiles = () => null; D.presTiles = () => null; D.strTiles = () => null; D.updateExtra = () => 0; return D; }
  const base = B.base, pres = Object.fromEntries(Object.entries(M.present || {}).filter(([k]) => k !== 'gz').map(([k, lv]) => [k, Object.fromEntries(Object.entries(lv).map(([z, ids]) => [z, new Set(ids)]))]));
  const tpl = (file, z, x, y) => base + file.replace('{t}', z).replace('{x}', x).replace('{y}', y);
  const C = M.coast;
  D.coast = C && pres.coast ? pyramid(B, R, { url: (z, x, y) => tpl(C.file, z, x, y), present: pres.coast, levels: C.levels, tilePx: C.tile_px || 1024, nearest: false, cap: opts.coastCap ?? 48 }) : null;
  if (D.coast) D.coast.onChange = () => D.onChange();
  /** decode a coast texel value (0..1, as sampled) into map units: positive in water, negative on land */
  D.coastEncoding = C?.encoding || { coast_v: 64, water_max: 32, land_max: 4 };
  const setPyr = new Map();
  /** the far pyramid of set `key` (created on first use) */
  D.setTiles = key => {
    if (setPyr.has(key)) return setPyr.get(key);
    const s = D.sets.find(x => x.key === key), p = s && pres['set:' + key] ? pyramid(B, R, { url: (z, x, y) => tpl(s.files.far, z, x, y), present: pres['set:' + key], levels: bk.far.levels, tilePx: 1024, nearest: true, cap: opts.setCap ?? 40 }) : null;
    if (p) p.onChange = () => D.onChange();
    setPyr.set(key, p); return p;
  };
  D.dropSet = key => { setPyr.get(key)?.dispose(); setPyr.delete(key); };
  // presence-1 (design.presence): per far texel, a bit per group of a set present under it (R | G << 8), and on a timeline
  // the months' strength (2 bits per month, R | G << 8 | B << 16); the same frame and levels as the set tiles
  const PR = M.presence?.version === 'presence-1' ? M.presence : null, extra = new Map();
  const extraPyr = (name, file) => {
    if (extra.has(name)) return extra.get(name);
    const p = file && pres[name] ? pyramid(B, R, { url: (z, x, y) => tpl(file, z, x, y), present: pres[name], levels: bk.far.levels, tilePx: 1024, nearest: true, cap: opts.setCap ?? 40 }) : null;
    if (p) p.onChange = () => D.onChange(); extra.set(name, p); return p;
  };
  /** the presence pyramid of set `key`, or null (bundles before presence-1) */
  D.presTiles = key => extraPyr('presence:' + key, PR?.sets?.[key]?.file);
  /** the timeline's month strength pyramid, or null */
  D.strTiles = () => (PR?.strength ? extraPyr('strength:' + PR.strength.set, PR.strength.file) : null);
  D.updateExtra = (v, names) => { let w = 0; for (const p of names) w += p?.update(v, true) || 0; return w; };
  // sets.json: per set the column -> group map, block ranges and adjacency (fetched once, when a set is first chosen)
  let index = null;
  D.index = () => index || (index = (async () => {
    for (let i = 0; ; i++) {
      try { const r = await fetch(M.base ? M.base + 'sets.json' : base + 'baked/design/sets.json', { cache: 'no-cache' }); if (!r.ok) throw new Error(`sets.json: HTTP ${r.status}`); return (await r.json()).sets; }
      catch (e) { if (i >= 3) { index = null; throw e; } await new Promise(r => setTimeout(r, BACKOFF[i])); }
    }
  })());
  /** the group counts of block `blk` for set `key`: Uint16Array (or Uint32Array, design dtype <u4) n x (G + 1) in the block's cell order (groups, then
   *  "no group"); verified by length; retried by the caller (null on failure) */
  D.blockCounts = async (key, blk, signal) => {
    const s = D.sets.find(x => x.key === key), ix = (await D.index())[key], r = ix?.blocks?.[blk.id];
    if (!s || !r || !r[1]) return new (s?.dtype === '<u4' ? Uint32Array : Uint16Array)(blk.n * ((s?.groups.length || 0) + 1));
    const gz = await fetchRange((M.base || base) + s.files.cells, r[0], r[0] + r[1], 'design', signal); if (!gz) throw new Error('block set data missing');
    const u4 = s.dtype === '<u4', buf = await inflate(gz), want = blk.n * (s.groups.length + 1) * (u4 ? 4 : 2);      // u32 when a cell holds more than 65,535
    if (buf.byteLength !== want) throw new Error(`block ${blk.id}: ${buf.byteLength} bytes, expected ${want}`);
    D.stats.blocks++; return u4 ? new Uint32Array(buf) : new Uint16Array(buf);
  };
  /** the timeline (manifest.design.timeline, or a set marked timeline: true): an ordered collection set whose groups are
   *  the base and then one per month; null on other maps */
  D.timeline = (M.timeline ? D.sets.find(s => s.key === M.timeline.set) : D.sets.find(s => s.timeline)) || null;
  D.timelineMeta = M.timeline || null;      // timeline-1: months, timeline.json, birth, far and coast-birth pyramids
  D.base = base; D.present = pres;
  const TF = M.timeline?.far, CB = M.timeline?.coast_birth;
  /** the timeline's far tile at (z, x, y) (R birth, G month with most arrivals, B the additions' share, sqrt), loaded with
   *  the far tile it goes with; and the coast-birth tile that goes with a coast tile (absent = 0, all born at the base) */
  D.tlFarUrl = TF && pres['timeline-far'] ? (z, x, y) => (pres['timeline-far'][z]?.has(y * 2 ** z + x) ? tpl(TF.file, z, x, y) : null) : null;
  D.coastBirth = CB && D.coast && pres['coast-birth'] ? pyramid(B, R, { url: (z, x, y) => tpl(CB.file, z, x, y), present: pres['coast-birth'], levels: C.levels, tilePx: C.tile_px || 1024, nearest: true, cap: opts.coastCap ?? 48 }) : null;
  if (D.coastBirth) D.coastBirth.onChange = () => D.onChange();
  const CBASE = M.timeline?.coast_base;      // the coast field of the base land alone, where coast birth is after the month shown
  D.coastBase = CBASE && D.coast && pres['coast-base'] ? pyramid(B, R, { url: (z, x, y) => tpl(CBASE.file, z, x, y), present: pres['coast-base'], levels: CBASE.levels || C.levels, tilePx: C.tile_px || 1024, nearest: false, cap: opts.coastCap ?? 48 }) : null;
  if (D.coastBase) D.coastBase.onChange = () => D.onChange();
  D.update = (v, coastOn, setKey) => (D.coast ? D.coast.update(v, coastOn) : 0) + (D.coastBirth && coastOn ? D.coastBirth.update(v, true) : 0) + (D.coastBase && coastOn ? D.coastBase.update(v, true) : 0) + (setKey ? D.setTiles(setKey)?.update(v, true) || 0 : 0);
  D.pending = () => (D.coast?.pending() || 0) + (D.coastBirth?.pending() || 0) + (D.coastBase?.pending() || 0) + [...setPyr.values(), ...extra.values()].reduce((a, p) => a + (p?.pending() || 0), 0);
  D.dispose = () => { D.coast?.dispose(); D.coastBirth?.dispose(); D.coastBase?.dispose(); for (const p of [...setPyr.values(), ...extra.values()]) p?.dispose(); setPyr.clear(); extra.clear(); };
  return D;
}
export { SQ3 };
