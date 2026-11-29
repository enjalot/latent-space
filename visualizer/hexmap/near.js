/** near: what is fetched as you come close.
 *  - Sheets: a block of 16×16 cells in (q, r) has one atlas sheet per size (32 px and 96 px). Sheets for blocks in
 *    view are fetched nearest first (a few in flight, cancelled when they leave the view) into texture-array layers
 *    (LRU). Each cell's layer is written into the cells' iLayer buffer, so the shader shows the thumbnail once it is
 *    there and the flat colour until then (nothing flashes).
 *  - Opened cells: a hexagon this large on screen opens into its own pictures: members.bin by range request, laid out
 *    inside the hexagon by `slot` (a Morton order over their round 1 places) on a small square grid that fits the
 *    hexagon; each picture's 128 px thumbnail goes into an atlas page slot (LRU). */
import { SQ3 } from './bundle.js';

export function createNear(B, R, opts = {}) {
  const C = B.cells, BLK = B.atlas.block || 16;
  const L = { 32: opts.layers32 ?? 64, 96: opts.layers96 ?? 10 };
  // sheets are 16x16 cells in (q, r); the map's cells come in loaded blocks: sheet key -> [[block, local index]...]
  const blockCells = new Map(), dirtyBlocks = new Set();
  const arrays = {}, sheets = { 32: new Map(), 96: new Map() }, free = { 32: [], 96: [] };
  for (const px of [32, 96]) { arrays[px] = R.sheetArray(px, Math.min(L[px], R.maxLayers)); for (let l = L[px] - 1; l >= 0; l--) free[px].push(l); }
  let frame = 0, inflight = 0;
  const N = { arrays, stats: { sheets32: 0, sheets96: 0, pictures: 0 }, onChange: () => {} };

  function setLayer(px, key, layer) {
    const off = px === 32 ? 0 : 1;
    for (const [blk, i] of blockCells.get(key) || []) { blk.layers[i * 2 + off] = layer; dirtyBlocks.add(blk); }
  }
  /** a block of cells arrived: index its cells by sheet and give them the layers of sheets already on hand */
  N.addBlock = blk => {
    const groups = new Map();       // the block's cells by sheet, then one pass per sheet
    for (let i = 0; i < blk.n; i++) {
      const k = `${Math.floor(blk.qr[i * 2] / BLK)}_${Math.floor(blk.qr[i * 2 + 1] / BLK)}`;
      let g = groups.get(k); if (!g) groups.set(k, g = []); g.push(i);
    }
    blk.sheetKeys = [...groups.keys()];
    for (const [k, g] of groups) {
      let a = blockCells.get(k); if (!a) blockCells.set(k, a = []); for (const i of g) a.push([blk, i]);
      for (const px of [32, 96]) { const s = sheets[px].get(k); if (s?.state === 'ready') { const off = px === 32 ? 0 : 1; for (const i of g) blk.layers[i * 2 + off] = s.layer; } }
    }
    dirtyBlocks.add(blk);
  };
  N.removeBlock = blk => {
    for (const k of blk.sheetKeys || []) { const a = blockCells.get(k); if (!a) continue; const b = a.filter(e => e[0] !== blk); if (b.length) blockCells.set(k, b); else blockCells.delete(k); }
    dirtyBlocks.delete(blk);
  };
  function loadSheet(px, key) {
    const [bq, br] = key.split('_').map(Number), s = { state: 'loading', used: frame, ctrl: new AbortController() };
    sheets[px].set(key, s); inflight++;
    B.fetchSheet(px, bq, br, s.ctrl.signal).then(bm => {
      if (!bm) { s.state = 'none'; return; }
      let layer = free[px].pop();
      if (layer === undefined) {      // evict the least recently wanted sheet of this size
        let victim = null; for (const [k, t] of sheets[px]) if (t.state === 'ready' && t.used < frame && (!victim || t.used < victim[1].used)) victim = [k, t];
        if (!victim) { bm.close?.(); s.state = 'full'; return; }
        layer = victim[1].layer; setLayer(px, victim[0], -1); sheets[px].delete(victim[0]);
      }
      R.putSheet(arrays[px], layer, bm); bm.close?.();
      s.state = 'ready'; s.layer = layer; setLayer(px, key, layer); N.stats[`sheets${px}`]++;
    }).catch(e => { if (e.name === 'AbortError') sheets[px].delete(key); else s.state = 'none'; })
      .finally(() => { inflight--; N.onChange(); });
  }
  /** blocks touching the view rectangle (map units) */
  function blocksIn(v) {
    const out = [], rmin = Math.floor(v.y0 / 1.5) - 1, rmax = Math.ceil(v.y1 / 1.5) + 1;
    for (let br = Math.floor(rmin / BLK); br <= Math.floor(rmax / BLK); br++) {
      const ra = Math.max(rmin, br * BLK), rb = Math.min(rmax, br * BLK + BLK - 1);
      const qa = Math.floor(v.x0 / SQ3 - rb / 2) - 1, qb = Math.ceil(v.x1 / SQ3 - ra / 2) + 1;
      for (let bq = Math.floor(qa / BLK); bq <= Math.floor(qb / BLK); bq++) {
        const key = `${bq}_${br}`; if (!B.blockSet.has(key)) continue;
        const cx = SQ3 * (bq * BLK + 8 + (br * BLK + 8) / 2), cy = 1.5 * (br * BLK + 8);
        out.push([key, (cx - v.cx) ** 2 + (cy - v.cy) ** 2]);
      }
    }
    return out.sort((a, b) => a[1] - b[1]);
  }
  N.update = (v, hexW) => {
    frame++; let want = 0;
    for (const px of [32, 96]) {
      const on = px === 32 ? hexW >= (opts.thumbPx ?? 14) : hexW >= (opts.bigPx ?? 46);
      const list = on ? blocksIn(v).slice(0, L[px]) : [];
      const keys = new Set(list.map(l => l[0]));
      for (const [k, s] of sheets[px]) { if (keys.has(k)) s.used = frame; else if (s.state === 'loading') s.ctrl.abort(); else if (s.state === 'full') sheets[px].delete(k); }
      for (const [k] of list) { if (sheets[px].has(k)) continue; want++; if (inflight < (opts.inflight ?? 4)) loadSheet(px, k); }
    }
    for (const blk of dirtyBlocks) if (blk.set) R.updateLayers(blk.set, blk.layers); dirtyBlocks.clear();
    want += updatePictures(v, hexW);
    return want;
  };
  N.pending = () => inflight + pinflight + tinflight;

  // ---- opened cells ---------------------------------------------------------------------------------------------
  const PAGE_PX = 2048, SLOT = 128, PER = (PAGE_PX / SLOT) ** 2, nPages = opts.pages ?? 4;
  const pages = Array.from({ length: nPages }, () => ({ tex: null, free: Array.from({ length: PER }, (_, j) => PER - 1 - j) }));
  const thumbs = new Map(), opened = new Map();
  let pinflight = 0, tinflight = 0;
  N.openPx = opts.openPx ?? 230; N.opened = [];
  const INSET = opts.inset ?? 0.9;
  const layouts = new Map();
  /** square grid positions inside the inner hexagon, at least m of them, in Morton order: { s, pts: [[x,y]...] } (hex units) */
  function layoutFor(m) {
    if (layouts.has(m)) return layouts.get(m);
    const hexd = (x, y) => { x = Math.abs(x); y = Math.abs(y); return Math.max(x, x * .5 + y * .8660254) / .8660254; };
    let lo = 0.02, hi = 1.2, best = null;
    for (let it = 0; it < 30; it++) {
      const s = (lo + hi) / 2, pts = [], g = Math.ceil(2 / s) + 1;
      for (let j = -g; j <= g; j++) for (let i = -g; i <= g; i++) {
        const x = i * s + ((g & 1) ? 0 : 0), y = j * s, h = s / 2;
        if ([[-h, -h], [h, -h], [-h, h], [h, h]].every(([a, b]) => hexd(x + a, y + b) <= INSET)) pts.push([x, y, i, j]);
      }
      if (pts.length >= m) { best = { s, pts }; lo = s; } else hi = s;
    }
    const mort = (i, j) => { let z = 0; for (let b = 0; b < 8; b++) z |= (((i >> b) & 1) << (2 * b)) | (((j >> b) & 1) << (2 * b + 1)); return z; };
    best.pts.sort((a, b) => mort(a[2] + 64, a[3] + 64) - mort(b[2] + 64, b[3] + 64));
    layouts.set(m, best); return best;
  }
  function openCell(i) {
    const o = { state: 'loading', used: frame, i };
    opened.set(i, o); pinflight++;
    B.members(i).then(m => {
      const ord = Array.from({ length: m.n }, (_, k) => k).sort((a, b) => m.slot[a] - m.slot[b] || a - b);
      const lay = layoutFor(m.n), P = lay.pts.length;
      o.m = m; o.s = lay.s; o.pos = new Float32Array(m.n * 2);
      ord.forEach((k, rank) => { const p = lay.pts[Math.floor(rank * P / m.n)]; o.pos[k * 2] = p[0]; o.pos[k * 2 + 1] = p[1]; });
      o.state = 'ready';
    }).catch(e => { o.state = 'error'; console.warn('members', e.message); })
      .finally(() => { pinflight--; N.onChange(); });
  }
  function slotFor() {
    for (const p of pages) if (p.free.length) { if (!p.tex) p.tex = R.atlasPage(PAGE_PX); return [p, p.free.pop()]; }
    let victim = null; for (const [ref, t] of thumbs) if (t.state === 'ready' && t.used < frame && (!victim || t.used < victim[1].used)) victim = [ref, t];
    if (!victim) return null; thumbs.delete(victim[0]); return [pages[victim[1].page], victim[1].slot];
  }
  function loadThumb(ref) {
    const t = { state: 'loading', used: frame, ctrl: new AbortController() }; thumbs.set(ref, t); tinflight++;
    B.fetchThumb(ref, t.ctrl.signal).then(async blob => {
      if (!blob) { t.state = 'none'; return; }
      let bm = await createImageBitmap(blob, { premultiplyAlpha: 'none', colorSpaceConversion: 'none' });
      if (bm.width > SLOT || bm.height > SLOT) { const f = SLOT / Math.max(bm.width, bm.height); const b2 = await createImageBitmap(bm, { resizeWidth: Math.max(1, Math.round(bm.width * f)), resizeHeight: Math.max(1, Math.round(bm.height * f)), resizeQuality: 'high' }); bm.close?.(); bm = b2; }
      const s = slotFor(); if (!s) { bm.close?.(); thumbs.delete(ref); return; }
      const [p, slot] = s; R.putInPage(p.tex, bm, (slot % 16) * SLOT, Math.floor(slot / 16) * SLOT);
      Object.assign(t, { state: 'ready', page: pages.indexOf(p), slot, w: bm.width, h: bm.height }); bm.close?.(); N.stats.pictures++;
    }).catch(e => { if (e.name === 'AbortError') thumbs.delete(ref); else t.state = 'none'; }).finally(() => { tinflight--; N.onChange(); });
  }
  N.geom = null;
  function updatePictures(v, hexW) {
    const list = [];
    if (hexW >= N.openPx && N.geom) {
      const g = N.geom, rmin = Math.floor(v.y0 / 1.5) - 1, rmax = Math.ceil(v.y1 / 1.5) + 1;
      for (let r = rmin; r <= rmax; r++) {
        const qa = Math.floor(v.x0 / SQ3 - r / 2) - 1, qb = Math.ceil(v.x1 / SQ3 - r / 2) + 1;
        for (let q = qa; q <= qb; q++) {
          const c = g.at(q, r) - 1; if (c < 0 || C.count[c] > (opts.openMax ?? 91)) continue;   // bigger cells open as a book
          let o = opened.get(c);
          if (!o) { if (pinflight >= 4) continue; openCell(c); o = opened.get(c); }
          o.used = frame; list.push(o);
        }
      }
    }
    N.opened = list;
    const want = [];
    for (const o of list) {
      if (o.state !== 'ready') continue;
      for (let k = 0; k < o.m.n; k++) {
        const ref = o.m.ref[k], t = thumbs.get(ref);
        const x = C.x[o.i] + o.pos[k * 2], y = C.y[o.i] + o.pos[k * 2 + 1];
        if (x < v.x0 - 1 || x > v.x1 + 1 || y < v.y0 - 1 || y > v.y1 + 1) continue;
        if (t) { t.used = frame; continue; }
        want.push([ref, (x - v.cx) ** 2 + (y - v.cy) ** 2]);
      }
    }
    const ws = new Set(want.map(w => w[0]));
    for (const [ref, t] of thumbs) if (t.state === 'loading' && t.used < frame && !ws.has(ref)) t.ctrl.abort();
    want.sort((a, b) => a[1] - b[1]);
    let k = 0; const room = nPages * PER - 64;
    for (const [ref] of want) { if (tinflight >= (opts.thumbInflight ?? 10) || k >= room) break; k++; loadThumb(ref); }
    if (opened.size > 300) for (const [c, o] of opened) if (o.used < frame - 60 && o.state !== 'loading') opened.delete(c);
    return Math.max(0, Math.min(want.length, room) - k) + list.filter(o => o.state === 'loading').length;
  }
  const buf = { pages: pages.map(() => new Float32Array(9 * 512)) };
  N.pictureDraw = (R, lit) => {
    const pn = pages.map(() => 0);
    const grow = (a, m) => { if (a.length >= m * 9) return a; const b = new Float32Array(Math.max(m, a.length / 9 * 2) * 9); b.set(a); return b; };
    for (const o of N.opened) {
      if (o.state !== 'ready') continue;
      const h = o.s / 2 * 0.94;
      for (let k = 0; k < o.m.n; k++) {
        const t = thumbs.get(o.m.ref[k]); if (!t || t.state !== 'ready') continue; t.used = frame;
        const x = C.x[o.i] + o.pos[k * 2], y = C.y[o.i] + o.pos[k * 2 + 1];
        const mm = Math.min(t.w, t.h), u0 = (t.slot % 16) * SLOT + (t.w - mm) / 2, v0 = Math.floor(t.slot / 16) * SLOT + (t.h - mm) / 2;
        const pi = t.page; buf.pages[pi] = grow(buf.pages[pi], pn[pi] + 1);
        buf.pages[pi].set([...R.rel(x - h, y - h, x + h, y + h), u0 / PAGE_PX, v0 / PAGE_PX, (u0 + mm) / PAGE_PX, (v0 + mm) / PAGE_PX, lit(o.m.coll[k], C.cluster[o.i], o.i, k)], pn[pi] * 9); pn[pi]++;
      }
    }
    return pages.map((p, i) => ({ tex: p.tex, data: buf.pages[i], n: pn[i] }));
  };
  /** picture under map point: { o, k } or null */
  N.pictureAt = (x, y) => {
    for (const o of N.opened) {
      if (o.state !== 'ready') continue;
      const h = o.s / 2; if (Math.abs(x - C.x[o.i]) > 1 || Math.abs(y - C.y[o.i]) > 1) continue;
      for (let k = 0; k < o.m.n; k++) if (Math.abs(x - C.x[o.i] - o.pos[k * 2]) <= h && Math.abs(y - C.y[o.i] - o.pos[k * 2 + 1]) <= h) return { o, k };
    }
    return null;
  };
  N.openedReady = () => N.opened.filter(o => o.state === 'ready').map(o => o.i);
  N.dispose = () => { for (const px of [32, 96]) for (const s of sheets[px].values()) s.ctrl?.abort(); for (const t of thumbs.values()) t.ctrl?.abort?.(); };
  N.sheetCount = () => ({ s32: [...sheets[32].values()].filter(s => s.state === 'ready').length, s96: [...sheets[96].values()].filter(s => s.state === 'ready').length });
  return N;
}
