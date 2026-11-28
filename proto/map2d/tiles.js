/** tiles: what the map2d viewer has in memory and what it asks for next.
 *  - Tile pyramid: a tile is fetched only when its parent is on hand and the parent's records say the child is subdivided
 *    (a child that is a single leaf is already drawn by the parent; that saves most of the requests that would 404 or
 *    show one picture). Coarse first, then nearest the centre; a cap on requests in flight; requests for tiles that
 *    left the view are cancelled; least recently drawn tiles are evicted past a cap (levels 0-1 are kept).
 *  - Cells: the finest records on hand for the view (walk from the root into children that are loaded).
 *  - Pictures: a leaf large enough on screen gets its own rows (leaves.bin by range request) and each row's thumbnail
 *    goes into an atlas page slot (128 px); pictures are snapped to a grid near their own position inside the leaf. */

import { morton } from './bundle.js';

export function createTiles(B, R, opts = {}) {
  const cap = opts.tileCap ?? 120, inflightCap = opts.inflight ?? 6, thumbCap = opts.thumbInflight ?? 10;
  const PAGE_PX = 2048, SLOT = 128, PER = (PAGE_PX / SLOT) ** 2, nPages = opts.pages ?? 4;
  const cache = new Map();       // "z/x/y" -> tile
  let frame = 0, inflight = 0;
  const T = { cache, cells: [], zt: 0, onChange: () => {}, stats: { tiles: 0, evicted: 0, cancelled: 0, absent: 0, thumbs: 0 } };
  const key = (z, x, y) => `${z}/${x}/${y}`;

  function makeMask(recs, z, tx, ty) {
    const n = B.cells, data = new Uint8Array(n * n * 4);
    for (const r of recs) {
      const sh = r.d - z; if (sh < 0) continue;
      const side = n >> sh, lx = (r.x - (tx << sh)) * side, ly = (r.y - (ty << sh)) * side;
      for (let j = 0; j < side; j++) for (let i = 0; i < side; i++) {
        const o = ((ly + j) * n + lx + i) * 4; data[o] = r.share; data[o + 1] = r.coll; data[o + 2] = r.flags; data[o + 3] = 255;
      }
    }
    return R.mask(data, n);
  }
  function kidsOf(recs, z) {          // child quadrants that are subdivided (worth a tile of their own)
    const s = new Set();
    for (const r of recs) if (r.d > z + 1) { const sh = r.d - z - 1; s.add(((r.x >>> sh) & 1) + 2 * ((r.y >>> sh) & 1)); }
    return s;
  }
  function load(z, x, y) {
    const t = { z, x, y, state: 'loading', used: frame, ctrl: new AbortController() };
    cache.set(key(z, x, y), t); inflight++;
    B.fetchTile(z, x, y, t.ctrl.signal).then(res => {
      if (!res) { t.state = 'absent'; T.stats.absent++; return; }
      t.tex = R.texture(res.bitmap); res.bitmap.close?.();
      t.recs = res.recs; t.mask = makeMask(res.recs, z, x, y); t.kids = kidsOf(res.recs, z); t.state = 'ready'; T.stats.tiles++;
    }).catch(e => {
      if (e.name === 'AbortError') { cache.delete(key(z, x, y)); T.stats.cancelled++; } else { t.state = 'error'; console.warn(e.message); }
    }).finally(() => { inflight--; T.onChange(); });
  }
  const get = (z, x, y) => cache.get(key(z, x, y));

  /** decide what to fetch for this view; v = { x0, y0, x1, y1, zt } */
  T.update = v => {
    frame++; T.zt = v.zt; T.view = v;
    const want = [], wantKeys = new Set();
    for (let z = 0; z <= v.zt; z++) {
      const n = 2 ** z, ax = Math.max(0, Math.floor(v.x0 * n)), bx = Math.min(n - 1, Math.floor(v.x1 * n)), ay = Math.max(0, Math.floor(v.y0 * n)), by = Math.min(n - 1, Math.floor(v.y1 * n));
      if ((bx - ax + 1) * (by - ay + 1) > 400) continue;    // never at sane zooms; a guard
      for (let y = ay; y <= by; y++) for (let x = ax; x <= bx; x++) {
        if (z > 0) { const p = get(z - 1, x >> 1, y >> 1); if (!p || p.state !== 'ready' || !p.kids.has((x & 1) + 2 * (y & 1))) continue; }
        const t = get(z, x, y), k = key(z, x, y); wantKeys.add(k);
        if (t) { t.used = frame; continue; }
        const cx = (x + .5) / n, cy = (y + .5) / n, dc = Math.hypot(cx - v.cx, cy - v.cy) * n;
        want.push([z, x, y, z * 1000 + dc]);
      }
    }
    for (const [k, t] of cache) if (t.state === 'loading' && !wantKeys.has(k)) t.ctrl.abort();
    want.sort((a, b) => a[3] - b[3]);
    for (const [z, x, y] of want) { if (inflight >= inflightCap) break; load(z, x, y); }
    // evict
    const ready = [...cache.values()].filter(t => t.state === 'ready' && t.z > 1 && t.used < frame);
    let over = [...cache.values()].filter(t => t.state === 'ready').length - cap;
    if (over > 0) {
      ready.sort((a, b) => a.used - b.used);
      for (const t of ready) { if (over-- <= 0) break; R.drop(t.tex); R.drop(t.mask); cache.delete(key(t.z, t.x, t.y)); T.stats.evicted++; }
    }
    T.cells = collectCells(v);
    updatePictures(v);
    return want.length + wantThumbs + wantLeaves;
  };
  T.pending = () => inflight + thumbsInflight + leavesInflight;

  /** ready tiles to draw, deepest first */
  T.drawList = v => {
    const out = [];
    for (const t of cache.values()) {
      if (t.state !== 'ready' || t.z > v.zt + 1) continue;
      const s = 1 / 2 ** t.z, x0 = t.x * s, y0 = t.y * s;
      if (x0 > v.x1 || y0 > v.y1 || x0 + s < v.x0 || y0 + s < v.y0) continue;
      t.used = frame; out.push(t);
    }
    return out.sort((a, b) => b.z - a.z);
  };

  function collectCells(v) {
    const out = []; const root = get(0, 0, 0); if (!root || root.state !== 'ready') return out;
    const walk = t => {
      const z = t.z, groups = [[], [], [], []], own = [];
      for (const r of t.recs) {
        const s = 1 / 2 ** r.d, x0 = r.x * s, y0 = r.y * s;
        if (x0 > v.x1 || y0 > v.y1 || x0 + s < v.x0 || y0 + s < v.y0) continue;
        if (r.d === z) { own.push(r); continue; }
        const sh = r.d - z - 1; groups[((r.x >>> sh) & 1) + 2 * ((r.y >>> sh) & 1)].push(r);
      }
      for (const r of own) out.push(r);
      for (let q = 0; q < 4; q++) {
        if (!groups[q].length) continue;
        const c = z < v.zt ? get(z + 1, 2 * t.x + (q & 1), 2 * t.y + (q >> 1)) : null;
        if (c && c.state === 'ready') walk(c); else for (const r of groups[q]) out.push(r);
      }
    };
    walk(root); return out;
  }

  // ---- pictures -------------------------------------------------------------------------------------------------
  const leaves = new Map();   // "d/x/y" -> { state, rows, slots, g, used }
  let leavesInflight = 0, thumbsInflight = 0;
  const pages = []; for (let i = 0; i < nPages; i++) pages.push({ tex: null, free: Array.from({ length: PER }, (_, j) => PER - 1 - j) });
  const thumbs = new Map();   // ref -> { state, page, slot, w, h, used, ctrl }
  T.pictureLeaves = [];
  const MIN_PX = opts.minPicturePx ?? 12;
  T.minPicturePx = MIN_PX;
  const gridOf = n => Math.max(1, Math.ceil(Math.sqrt(n * 1.25)));

  function layout(rows) {        // greedy: each picture into the free grid slot nearest its own position
    const n = rows.n, g = gridOf(n), taken = new Uint8Array(g * g), sx = new Uint16Array(n), sy = new Uint16Array(n);
    const ord = Array.from({ length: n }, (_, i) => i);
    for (let k = 0; k < n; k++) {
      const i = ord[k], fx = rows.x[i] / 65536 * g, fy = rows.y[i] / 65536 * g;
      let best = -1, bd = Infinity;
      for (let r = 0; best < 0 || r <= Math.ceil(Math.sqrt(bd)) + 1; r++) {
        const cx = Math.floor(fx), cy = Math.floor(fy);
        for (let y = Math.max(0, cy - r); y <= Math.min(g - 1, cy + r); y++) for (let x = Math.max(0, cx - r); x <= Math.min(g - 1, cx + r); x++) {
          if (taken[y * g + x]) continue; const d = (x + .5 - fx) ** 2 + (y + .5 - fy) ** 2; if (d < bd) { bd = d; best = y * g + x; }
        }
        if (r > g) break;
      }
      taken[best] = 1; sx[i] = best % g; sy[i] = (best / g) | 0;
    }
    return { g, sx, sy };
  }
  T.layout = layout;

  async function loadLeaf(L, r) {
    leavesInflight++;
    try {
      const sh = 2 * (B.D - r.d), i = await B.lowerBound(morton(r.x, r.y, r.d) * 2 ** sh);
      const rows = await B.leafRows(i, i + 1, undefined, 4096);
      L.rows = rows; Object.assign(L, layout(rows)); L.state = 'ready';
    } catch (e) { L.state = 'error'; console.warn('leaf', e.message); }
    finally { leavesInflight--; T.onChange(); }
  }
  function slotFor() {
    for (const p of pages) if (p.free.length) { if (!p.tex) p.tex = R.atlasPage(PAGE_PX); return [p, p.free.pop()]; }
    // evict the least recently drawn picture not drawn this frame
    let victim = null;
    for (const [ref, t] of thumbs) if (t.state === 'ready' && t.used < frame && (!victim || t.used < victim[1].used)) victim = [ref, t];
    if (!victim) return null;
    thumbs.delete(victim[0]); return [pages[victim[1].page], victim[1].slot];
  }
  function loadThumb(ref) {
    const t = { state: 'loading', used: frame, ctrl: new AbortController() }; thumbs.set(ref, t); thumbsInflight++;
    B.fetchThumb(ref, t.ctrl.signal).then(async blob => {
      if (!blob) { t.state = 'none'; return; }
      const bm = await createImageBitmap(blob, { premultiplyAlpha: 'none', colorSpaceConversion: 'none' });
      const s = slotFor(); if (!s) { t.state = 'none'; bm.close?.(); thumbs.delete(ref); return; }
      const [p, slot] = s; const w = Math.min(SLOT, bm.width), h = Math.min(SLOT, bm.height);
      R.putInPage(p.tex, bm, (slot % (PAGE_PX / SLOT)) * SLOT, Math.floor(slot / (PAGE_PX / SLOT)) * SLOT); bm.close?.();
      Object.assign(t, { state: 'ready', page: pages.indexOf(p), slot, w, h }); T.stats.thumbs++;
    }).catch(e => { if (e.name === 'AbortError') thumbs.delete(ref); else { t.state = 'none'; } })
      .finally(() => { thumbsInflight--; T.onChange(); });
  }

  let wantThumbs = 0, wantLeaves = 0;
  function updatePictures(v) {
    const k = v.k, list = []; wantLeaves = 0;
    for (const r of T.cells) {
      if (!(r.flags & 1)) continue;
      const px = k / 2 ** r.d; if (px / gridOf(Math.min(r.n, 4096)) < MIN_PX) continue;
      const lk = key(r.d, r.x, r.y); let L = leaves.get(lk);
      if (!L) { L = { state: 'loading', used: frame, rec: r }; leaves.set(lk, L); if (leavesInflight < 4) loadLeaf(L, r); else { leaves.delete(lk); wantLeaves++; continue; } }
      L.used = frame; list.push(L);
    }
    T.pictureLeaves = list;
    // thumbnails wanted, nearest the centre first
    const want = [];
    for (const L of list) {
      if (L.state !== 'ready') continue;
      const s = 1 / 2 ** L.rec.d, ox = L.rec.x * s, oy = L.rec.y * s, cs = s / L.g;
      for (let i = 0; i < L.rows.n; i++) {
        const x0 = ox + L.sx[i] * cs, y0 = oy + L.sy[i] * cs;
        if (x0 > v.x1 || y0 > v.y1 || x0 + cs < v.x0 || y0 + cs < v.y0) continue;
        const ref = L.rows.ref[i], t = thumbs.get(ref);
        if (t) { t.used = frame; continue; }
        want.push([ref, Math.hypot(x0 + cs / 2 - v.cx, y0 + cs / 2 - v.cy)]);
      }
    }
    const wantSet = new Set(want.map(w => w[0]));
    for (const [ref, t] of thumbs) if (t.state === 'loading' && t.used < frame && !wantSet.has(ref)) t.ctrl.abort();
    want.sort((a, b) => a[1] - b[1]);
    const room = nPages * PER - 64;     // never ask for more than the atlas can hold at once
    let n = 0; for (const [ref] of want) { if (thumbsInflight >= thumbCap || n > room) break; n++; loadThumb(ref); }
    wantThumbs = Math.min(want.length, room) - n;
    // leaves not used for a while
    if (leaves.size > 600) for (const [lk, L] of leaves) if (L.used < frame - 120 && L.state !== 'loading') leaves.delete(lk);
  }

  /** instance data for the pictures in view: { backs: Float32Array, nb, pages: [{ tex, data, n }] } */
  const buf = { backs: new Float32Array(9 * 256), pages: pages.map(() => new Float32Array(9 * 1024)) };
  T.pictureDraw = (R, lit) => {
    const v = T.view; let nb = 0; const pn = pages.map(() => 0);
    const grow = (a, n) => { if (a.length >= n * 9) return a; const b = new Float32Array(Math.max(n, a.length / 9 * 2) * 9); b.set(a); return b; };
    for (const L of T.pictureLeaves) {
      if (L.state !== 'ready') continue;
      const s = 1 / 2 ** L.rec.d, ox = L.rec.x * s, oy = L.rec.y * s, cs = s / L.g, pad = cs * 0.04;
      let have = 0, seen = 0;
      const items = [];
      for (let i = 0; i < L.rows.n; i++) {
        const x0 = ox + L.sx[i] * cs, y0 = oy + L.sy[i] * cs;
        if (x0 > v.x1 || y0 > v.y1 || x0 + cs < v.x0 || y0 + cs < v.y0) continue;
        seen++; const t = thumbs.get(L.rows.ref[i]); if (!t || t.state !== 'ready') continue;
        have++; t.used = frame; items.push([i, x0, y0, t]);
      }
      const frac = seen ? have / seen : 0;
      if (frac > 0) {
        buf.backs = grow(buf.backs, nb + 1);
        buf.backs.set([...R.rel(ox, oy, ox + s, oy + s), 0, 0, 0, 0, Math.min(1, frac * 1.6)], nb * 9); nb++;
      }
      for (const [i, x0, y0, t] of items) {
        const pi = t.page; buf.pages[pi] = grow(buf.pages[pi], pn[pi] + 1);
        // centre-crop to a square ("cover")
        const m = Math.min(t.w, t.h), u0 = (t.slot % (PAGE_PX / SLOT)) * SLOT + (t.w - m) / 2, v0 = Math.floor(t.slot / (PAGE_PX / SLOT)) * SLOT + (t.h - m) / 2;
        buf.pages[pi].set([...R.rel(x0 + pad, y0 + pad, x0 + cs - pad, y0 + cs - pad), u0 / PAGE_PX, v0 / PAGE_PX, (u0 + m) / PAGE_PX, (v0 + m) / PAGE_PX, lit(L.rows, i)], pn[pi] * 9); pn[pi]++;
      }
    }
    return { backs: buf.backs, nb, pages: pages.map((p, i) => ({ tex: p.tex, data: buf.pages[i], n: pn[i] })) };
  };
  /** picture under map point (mx,my): { L, i } or null */
  T.pictureAt = (mx, my) => {
    for (const L of T.pictureLeaves) {
      if (L.state !== 'ready') continue;
      const s = 1 / 2 ** L.rec.d, ox = L.rec.x * s, oy = L.rec.y * s;
      if (mx < ox || my < oy || mx >= ox + s || my >= oy + s) continue;
      const gx = Math.floor((mx - ox) / s * L.g), gy = Math.floor((my - oy) / s * L.g);
      for (let i = 0; i < L.rows.n; i++) if (L.sx[i] === gx && L.sy[i] === gy) return { L, i };
      return null;
    }
    return null;
  };
  T.dispose = () => {
    for (const t of cache.values()) { t.ctrl?.abort(); R.drop(t.tex); R.drop(t.mask); }
    for (const t of thumbs.values()) t.ctrl?.abort?.();
    for (const p of pages) R.drop(p.tex);
    cache.clear(); thumbs.clear(); leaves.clear();
  };
  T.thumbCount = () => thumbs.size;
  return T;
}
