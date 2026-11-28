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
  // A leaf big enough on screen spreads its pictures over a grid that fills its square. Small leaves (<= 64) keep their
  // shape: each picture takes the free slot nearest its own position. Bigger ones (most rows at depth 13 in the real
  // bundles, up to 26K) use a rank grid: sorted into columns by x, then by y inside a column, so relative positions are
  // kept and the square is filled. The grid has its own levels of detail: far out one picture per t×t block (t a power
  // of two) drawn t times larger, refining to every picture as you zoom in. Only drawn blocks fetch thumbnails.
  const leaves = new Map();   // "d/x/y" -> { state, rec, rows, g, sx, sy, slot, t, used }
  let leavesInflight = 0, thumbsInflight = 0, rowsHeld = 0;
  const pages = []; for (let i = 0; i < nPages; i++) pages.push({ tex: null, free: Array.from({ length: PER }, (_, j) => PER - 1 - j) });
  const thumbs = new Map();   // ref -> { state, page, slot, w, h, used, ctrl }
  T.pictureLeaves = [];
  const MIN_PX = opts.minPicturePx ?? 30, START_PX = opts.startPx ?? 96, ROW_CAP = 32768;
  T.minPicturePx = MIN_PX;

  function layout(rows) {
    const n = rows.n, sx = new Uint16Array(n), sy = new Uint16Array(n);
    if (n > 64) {          // rank grid
      const g = Math.ceil(Math.sqrt(n)), per = Math.ceil(n / g), slot = new Int32Array(g * g).fill(-1);
      const byX = Array.from({ length: n }, (_, i) => i).sort((a, b) => rows.x[a] - rows.x[b] || rows.y[a] - rows.y[b]);
      for (let c = 0; c * per < n; c++) {
        const col = byX.slice(c * per, (c + 1) * per).sort((a, b) => rows.y[a] - rows.y[b] || rows.x[a] - rows.x[b]);
        col.forEach((i, j) => { sx[i] = c; sy[i] = j; slot[j * g + c] = i; });
      }
      return { g, sx, sy, slot, rank: true };
    }
    const g = Math.max(1, Math.ceil(Math.sqrt(n * 1.25))), slot = new Int32Array(g * g).fill(-1);
    for (let i = 0; i < n; i++) {   // greedy: the free slot nearest its own position
      const fx = rows.x[i] / 65536 * g, fy = rows.y[i] / 65536 * g; let best = -1, bd = Infinity;
      for (let y = 0; y < g; y++) for (let x = 0; x < g; x++) {
        if (slot[y * g + x] >= 0) continue; const d = (x + .5 - fx) ** 2 + (y + .5 - fy) ** 2; if (d < bd) { bd = d; best = y * g + x; }
      }
      slot[best] = i; sx[i] = best % g; sy[i] = (best / g) | 0;
    }
    return { g, sx, sy, slot, rank: false };
  }
  T.layout = layout;
  const strideFor = (g, px) => { let t = 1; while ((px / g) * t < MIN_PX && t < g) t *= 2; return t; };
  /** row standing for block (bx, by) of side t: the first picture in it */
  function blockRow(L, bx, by, t) {
    const g = L.g, r0 = L.slot[by * g + bx]; if (r0 >= 0 || t === 1) return r0;
    if (t * t > 64) return -1;
    for (let y = by; y < Math.min(g, by + t); y++) for (let x = bx; x < Math.min(g, bx + t); x++) { const r = L.slot[y * g + x]; if (r >= 0) return r; }
    return -1;
  }
  /** visit the blocks of L in view: f(row, x0, y0, size) */
  function eachBlock(L, v, f) {
    const s = 1 / 2 ** L.rec.d, ox = L.rec.x * s, oy = L.rec.y * s, g = L.g, cs = s / g, t = L.t;
    const bx0 = Math.max(0, Math.floor((v.x0 - ox) / cs / t) * t), bx1 = Math.min(g - 1, Math.floor((v.x1 - ox) / cs));
    const by0 = Math.max(0, Math.floor((v.y0 - oy) / cs / t) * t), by1 = Math.min(g - 1, Math.floor((v.y1 - oy) / cs));
    for (let by = by0; by <= by1; by += t) for (let bx = bx0; bx <= bx1; bx += t) {
      const r = blockRow(L, bx, by, t); if (r < 0) continue;
      f(r, ox + bx * cs, oy + by * cs, Math.min(t, g - bx) * cs, Math.min(t, g - by) * cs);
    }
  }

  async function loadLeaf(L, r) {
    leavesInflight++;
    try {
      const i = await B.lowerBound(morton(r.x, r.y, r.d) * 2 ** (2 * (B.D - r.d)));
      const rows = await B.leafRows(i, i + 1, undefined, ROW_CAP);
      L.rows = rows; Object.assign(L, layout(rows)); L.t = strideFor(L.g, L.px || START_PX); L.state = 'ready'; rowsHeld += rows.n;
    } catch (e) { L.state = 'error'; console.warn('leaf', e.message); }
    finally { leavesInflight--; T.onChange(); }
  }
  function slotFor() {
    for (const p of pages) if (p.free.length) { if (!p.tex) p.tex = R.atlasPage(PAGE_PX); return [p, p.free.pop()]; }
    let victim = null;     // the least recently drawn picture not drawn this frame
    for (const [ref, t] of thumbs) if (t.state === 'ready' && t.used < frame && (!victim || t.used < victim[1].used)) victim = [ref, t];
    if (!victim) return null;
    thumbs.delete(victim[0]); return [pages[victim[1].page], victim[1].slot];
  }
  function loadThumb(ref) {
    const t = { state: 'loading', used: frame, ctrl: new AbortController() }; thumbs.set(ref, t); thumbsInflight++;
    B.fetchThumb(ref, t.ctrl.signal).then(async blob => {
      if (!blob) { t.state = 'none'; return; }
      let bm = await createImageBitmap(blob, { premultiplyAlpha: 'none', colorSpaceConversion: 'none' });
      if (bm.width > SLOT || bm.height > SLOT) {        // arrivals are 256 px: fit into the 128 px slot
        const f = SLOT / Math.max(bm.width, bm.height), w = Math.max(1, Math.round(bm.width * f)), h = Math.max(1, Math.round(bm.height * f));
        const b2 = await createImageBitmap(bm, { resizeWidth: w, resizeHeight: h, resizeQuality: 'high' }); bm.close?.(); bm = b2;
      }
      const s = slotFor(); if (!s) { bm.close?.(); thumbs.delete(ref); return; }
      const [p, slot] = s; const w = bm.width, h = bm.height;
      R.putInPage(p.tex, bm, (slot % (PAGE_PX / SLOT)) * SLOT, Math.floor(slot / (PAGE_PX / SLOT)) * SLOT); bm.close?.();
      Object.assign(t, { state: 'ready', page: pages.indexOf(p), slot, w, h }); T.stats.thumbs++;
    }).catch(e => { if (e.name === 'AbortError') thumbs.delete(ref); else t.state = 'none'; })
      .finally(() => { thumbsInflight--; T.onChange(); });
  }

  let wantThumbs = 0, wantLeaves = 0;
  function updatePictures(v) {
    const k = v.k, list = [], queue = []; wantLeaves = 0;
    for (const r of T.cells) {
      if (!(r.flags & 1)) continue;
      const px = k / 2 ** r.d; if (px < START_PX) continue;
      const lk = key(r.d, r.x, r.y); const L = leaves.get(lk);
      if (!L) { const s = 1 / 2 ** r.d; queue.push([lk, r, Math.hypot((r.x + .5) * s - v.cx, (r.y + .5) * s - v.cy)]); continue; }
      L.used = frame; L.px = px; if (L.state === 'ready') L.t = strideFor(L.g, px);
      list.push(L);
    }
    queue.sort((a, b) => a[2] - b[2]);
    for (const [lk, r] of queue) {
      if (leavesInflight >= 4) { wantLeaves++; continue; }
      const L = { state: 'loading', used: frame, rec: r, px: k / 2 ** r.d }; leaves.set(lk, L); loadLeaf(L, r); list.push(L);
    }
    T.pictureLeaves = list;
    const want = [];
    for (const L of list) {
      if (L.state !== 'ready') continue;
      eachBlock(L, v, (i, x0, y0, w) => {
        const ref = L.rows.ref[i], t = thumbs.get(ref);
        if (t) { t.used = frame; return; }
        want.push([ref, Math.hypot(x0 + w / 2 - v.cx, y0 + w / 2 - v.cy)]);
      });
    }
    const wantSet = new Set(want.map(w => w[0]));
    for (const [ref, t] of thumbs) if (t.state === 'loading' && t.used < frame && !wantSet.has(ref)) t.ctrl.abort();
    want.sort((a, b) => a[1] - b[1]);
    const room = nPages * PER - 64;     // never ask for more than the atlas can hold at once
    let n = 0; for (const [ref] of want) { if (thumbsInflight >= thumbCap || n >= room) break; n++; loadThumb(ref); }
    wantThumbs = Math.min(want.length, room) - n;
    T.wantedPictures = want.length;
    // memory: forget leaves not drawn for a while once many rows are held (a 26K leaf is 314 KB of rows)
    if (leaves.size > 400 || rowsHeld > 400000) for (const [lk, L] of leaves) if (L.used < frame - 60 && L.state === 'ready') { rowsHeld -= L.rows.n; leaves.delete(lk); }
  }

  const buf = { backs: new Float32Array(9 * 256), pages: pages.map(() => new Float32Array(9 * 1024)) };
  T.pictureDraw = (R, lit) => {
    const v = T.view; let nb = 0; const pn = pages.map(() => 0);
    const grow = (a, n) => { if (a.length >= n * 9) return a; const b = new Float32Array(Math.max(n, a.length / 9 * 2) * 9); b.set(a); return b; };
    for (const L of T.pictureLeaves) {
      if (L.state !== 'ready') continue;
      const s = 1 / 2 ** L.rec.d, ox = L.rec.x * s, oy = L.rec.y * s;
      let have = 0, seen = 0; const items = [];
      eachBlock(L, v, (i, x0, y0, w, h) => {
        seen++; const t = thumbs.get(L.rows.ref[i]); if (!t || t.state !== 'ready') return;
        have++; t.used = frame; items.push([i, x0, y0, w, h, t]);
      });
      const frac = seen ? have / seen : 0;
      if (frac > 0) { buf.backs = grow(buf.backs, nb + 1); buf.backs.set([...R.rel(ox, oy, ox + s, oy + s), 0, 0, 0, 0, Math.min(1, frac * 1.6)], nb * 9); nb++; }
      const pad = Math.min(0.06, 1.2 / (L.px / L.g * L.t));     // about 1 px gap, at most 6%
      for (const [i, x0, y0, w, h, t] of items) {
        const pi = t.page; buf.pages[pi] = grow(buf.pages[pi], pn[pi] + 1);
        const m = Math.min(t.w, t.h), u0 = (t.slot % (PAGE_PX / SLOT)) * SLOT + (t.w - m) / 2, v0 = Math.floor(t.slot / (PAGE_PX / SLOT)) * SLOT + (t.h - m) / 2;
        const px = w * pad, py = h * pad;
        buf.pages[pi].set([...R.rel(x0 + px, y0 + py, x0 + w - px, y0 + h - py), u0 / PAGE_PX, v0 / PAGE_PX, (u0 + m) / PAGE_PX, (v0 + m) / PAGE_PX, lit(L.rows, i)], pn[pi] * 9); pn[pi]++;
      }
    }
    return { backs: buf.backs, nb, pages: pages.map((p, i) => ({ tex: p.tex, data: buf.pages[i], n: pn[i] })) };
  };
  /** the spread-out leaf under map point (mx,my), or null */
  T.leafAt = (mx, my) => {
    for (const L of T.pictureLeaves) {
      if (L.state !== 'ready') continue;
      const s = 1 / 2 ** L.rec.d, ox = L.rec.x * s, oy = L.rec.y * s;
      if (mx >= ox && my >= oy && mx < ox + s && my < oy + s) return L;
    }
    return null;
  };
  /** picture under map point (mx,my): { L, i } or null */
  T.pictureAt = (mx, my) => {
    const L = T.leafAt(mx, my); if (!L) return null;
    const s = 1 / 2 ** L.rec.d, gx = Math.floor((mx - L.rec.x * s) / s * L.g), gy = Math.floor((my - L.rec.y * s) / s * L.g);
    const bx = gx - (gx % L.t), by = gy - (gy % L.t), i = blockRow(L, bx, by, L.t);
    return i >= 0 ? { L, i } : null;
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
