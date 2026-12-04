/** near: what is fetched as you come close.
 *  - Sheets: a block of 16×16 cells in (q, r) has one atlas sheet per size (manifest atlas.sizes). Sheets for blocks in
 *    view are fetched nearest first (a few in flight, cancelled when they leave the view) into texture-array layers
 *    (LRU). Each cell's layer is written into the cells' iLayer buffer, so the shader shows the thumbnail once it is
 *    there and the flat colour until then (nothing flashes).
 *  - Opened cells: a hexagon this large on screen opens into its own pictures: members.bin by range request, laid out
 *    inside the hexagon by `slot` (a Morton order over their round 1 places) on a small square grid that fits the
 *    hexagon; each picture's thumbnail goes into an atlas page slot of 128 px, or 256 px when drawn that large (LRU). */
import { SQ3 } from './bundle.js';

export function createNear(B, R, opts = {}) {
  const C = B.cells, BLK = B.atlas.block || 16;
  // sheet sizes from the manifest (atlas.sizes, e.g. 32, 96, 192). The smallest stays resident as the fallback (shader
  // slot 1); one larger size at a time is chosen by the hexagon's width in device pixels (slot 2). Larger sizes get
  // layers by a byte budget (a 192 px sheet is 3072 px square, 37.7 MB), and the array of a size no longer chosen is
  // deleted, so texture memory stays at the small array plus one budgeted array.
  const MAX_TEX = R.maxTex || 4096;
  const SIZES = [...(B.atlas.sizes || [32, 96])].filter(px => px * BLK <= MAX_TEX).sort((a, b) => a - b);
  if (!SIZES.length) SIZES.push(32);
  const SMALL = SIZES[0];
  const sheetBytes = px => (BLK * px) ** 2 * 4, budget = opts.sheetBytes ?? 288e6;
  const layersFor = px => Math.max(1, Math.min(R.maxLayers, px === SMALL ? (opts.layersSmall ?? 64) : Math.min(opts.layersBig ?? 10, Math.floor(budget / sheetBytes(px)))));
  const blockCells = new Map(), dirtyBlocks = new Set(), loaded = new Set();
  const arrays = {}, sheets = {}, free = {};
  const alloc = px => { arrays[px] = R.sheetArray(px, layersFor(px)); sheets[px] = new Map(); free[px] = []; for (let l = layersFor(px) - 1; l >= 0; l--) free[px].push(l); };
  for (const px of SIZES) sheets[px] = new Map();
  alloc(SMALL);
  let frame = 0, inflight = 0, big = null;      // big: the larger size in use (null: small only)
  const N = { arrays, sizes: SIZES, stats: { sheets: {}, pictures: 0 }, onChange: () => {} };
  N.tex = () => ({ small: arrays[SMALL], big: big ? arrays[big] : null });
  N.bigSize = () => big;

  /** a cell's two layers: x the small size, y the size in use (or -1) */
  const slotOf = px => (px === SMALL ? 0 : px === big ? 1 : -1);
  function setLayer(px, key, layer) {
    const off = slotOf(px); if (off < 0) return;
    for (const [blk, i] of blockCells.get(key) || []) { blk.layers[i * 2 + off] = layer; dirtyBlocks.add(blk); }
  }
  /** a block of cells arrived: index its cells by sheet and give them the layers of sheets already on hand */
  N.addBlock = blk => {
    const groups = new Map();       // the block's cells by sheet, then one pass per sheet
    for (let i = 0; i < blk.n; i++) {
      const k = `${Math.floor(blk.qr[i * 2] / BLK)}_${Math.floor(blk.qr[i * 2 + 1] / BLK)}`;
      let g = groups.get(k); if (!g) groups.set(k, g = []); g.push(i);
    }
    blk.sheetKeys = [...groups.keys()]; loaded.add(blk);
    for (const [k, g] of groups) {
      let a = blockCells.get(k); if (!a) blockCells.set(k, a = []); for (const i of g) a.push([blk, i]);
      for (const px of [SMALL, big]) { if (!px) continue; const sh = sheets[px].get(k); if (sh?.state === 'ready') { const off = slotOf(px); for (const i of g) blk.layers[i * 2 + off] = sh.layer; } }
    }
    dirtyBlocks.add(blk);
  };
  N.removeBlock = blk => {
    for (const k of blk.sheetKeys || []) { const a = blockCells.get(k); if (!a) continue; const b = a.filter(e => e[0] !== blk); if (b.length) blockCells.set(k, b); else blockCells.delete(k); }
    dirtyBlocks.delete(blk); loaded.delete(blk);
  };
  /** switch the larger size: drop the old array and its sheets, clear every cell's slot-2 layer */
  function useBig(px) {
    if (px === big) return;
    if (big) { for (const sh of sheets[big].values()) sh.ctrl?.abort(); sheets[big] = new Map(); R.dropTex(arrays[big]); delete arrays[big]; }
    big = px; if (big) alloc(big);
    for (const blk of loaded) { for (let i = 0; i < blk.n; i++) blk.layers[i * 2 + 1] = -1; dirtyBlocks.add(blk); }
  }
  function loadSheet(px, key) {
    const [bq, br] = key.split('_').map(Number), s = { state: 'loading', used: frame, ctrl: new AbortController() }, map = sheets[px];
    map.set(key, s); inflight++;
    B.fetchSheet(px, bq, br, s.ctrl.signal).then(bm => {
      if (!bm) { s.state = 'none'; return; }
      if (sheets[px] !== map) { bm.close?.(); return; }      // its size was dropped meanwhile
      let layer = free[px].pop();
      if (layer === undefined) {      // evict the least recently wanted sheet of this size
        let victim = null; for (const [k, t] of map) if (t.state === 'ready' && t.used < frame && (!victim || t.used < victim[1].used)) victim = [k, t];
        if (!victim) { bm.close?.(); s.state = 'full'; return; }
        layer = victim[1].layer; setLayer(px, victim[0], -1); map.delete(victim[0]);
      }
      R.putSheet(arrays[px], layer, bm); bm.close?.();
      s.state = 'ready'; s.layer = layer; setLayer(px, key, layer); N.stats.sheets[px] = (N.stats.sheets[px] || 0) + 1;
    }).catch(e => { if (e.name === 'AbortError') map.delete(key); else s.state = 'none'; })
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
  /** the size for a hexagon `dev` device pixels wide: the smallest at least that, the largest if none is; stepped down
   *  while the sheets in view would not fit that size's layers (a partly sharp view is worse than an evenly softer one) */
  function sizeFor(dev, need) {
    let i = SIZES.findIndex(s => s >= dev); if (i < 0) i = SIZES.length - 1;
    while (i > 0 && need > layersFor(SIZES[i])) i--;
    return SIZES[i];
  }
  N.thumbOn = hexW => hexW >= (opts.thumbPx ?? 14);
  N.update = (v, hexW) => {
    frame++; let want = 0;
    const on = N.thumbOn(hexW), all = on ? blocksIn(v) : [], dev = hexW * (v.dpr || 1);
    // hysteresis: keep the size in use unless the choice holds with the hexagon 10% smaller and 10% larger
    let px = on ? sizeFor(dev, all.length) : SMALL;
    if (on && big && px !== big && sizeFor(dev / 1.1, all.length) <= big && sizeFor(dev * 1.1, all.length) >= big) px = big;
    useBig(on && px !== SMALL ? px : null);
    for (const sz of [SMALL, big]) {
      if (!sz) continue;
      const list = all.slice(0, layersFor(sz)), keys = new Set(list.map(l => l[0])), map = sheets[sz];
      for (const [k, s] of map) { if (keys.has(k)) s.used = frame; else if (s.state === 'loading') s.ctrl.abort(); else if (s.state === 'full') map.delete(k); }
      for (const [k] of list) { if (map.has(k)) continue; want++; if (inflight < (opts.inflight ?? 4)) loadSheet(sz, k); }
    }
    for (const blk of dirtyBlocks) if (blk.set) R.updateLayers(blk.set, blk.layers); dirtyBlocks.clear();
    want += updatePictures(v, hexW);
    return want;
  };
  N.pending = () => inflight + pinflight + tinflight;

  // ---- opened cells ---------------------------------------------------------------------------------------------
  // pictures go into atlas pages of 128 px slots; a picture drawn larger than ~140 device px whose store holds bigger
  // thumbnails (px 256) goes into a second, small set of 256 px-slot pages instead, so it is not squeezed to 128.
  // Both sets are fixed in size (16 MB a page), so texture memory stays bounded.
  const PAGE_PX = 2048, storePx = ref => B.refPlace(ref)?.px || 128;
  const mkSet = (slot, n) => ({ slot, per: (PAGE_PX / slot) ** 2, pages: Array.from({ length: n }, () => ({ tex: null, free: Array.from({ length: (PAGE_PX / slot) ** 2 }, (_, j) => (PAGE_PX / slot) ** 2 - 1 - j) })) });
  const SETS = { 128: mkSet(128, opts.pages ?? 4), 256: mkSet(256, opts.bigPages ?? 2) };
  const thumbs = new Map(), opened = new Map();     // thumbs: `${slot}:${ref}` -> { state, set slot, page, slot index, w, h }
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
  const isSparseStore = (B.manifest?.thumb_stores?.stores || []).some(s => s.kind === 'sharded' && s.shards != null && s.shards * 16384 < (B.manifest?.n_rows || 0));
  function openCell(i) {
    const o = { state: 'loading', used: frame, i };
    opened.set(i, o); pinflight++;
    B.members(i).then(m => {
      // On sparse-thumb maps (e.g. 12 representative thumbs per cell), tile only the locally stored thumbs inside the
      // hexagon so deep zoom shows a crisp 12-picture mosaic with zero blank squares while click opens the full book.
      let useM = m, origK = null;
      if (isSparseStore) {
        const loc = [];
        for (let k = 0; k < m.n; k++) if (B.refPlace(m.ref[k])) loc.push(k);
        if (loc.length > 0 && loc.length < m.n) {
          const kCap = Math.min(loc.length, opts.openMax ?? 91);
          const pick = loc.slice(0, kCap);
          useM = { n: pick.length, ref: new Uint32Array(pick.length), coll: new Uint8Array(pick.length), slot: new Uint8Array(pick.length) };
          for (let j = 0; j < pick.length; j++) { const k = pick[j]; useM.ref[j] = m.ref[k]; useM.coll[j] = m.coll[k]; useM.slot[j] = m.slot[k]; }
          origK = pick;
        }
      }
      const ord = Array.from({ length: useM.n }, (_, k) => k).sort((a, b) => useM.slot[a] - useM.slot[b] || a - b);
      const lay = layoutFor(useM.n), P = lay.pts.length;
      o.m = useM; o.origK = origK; o.s = lay.s; o.pos = new Float32Array(useM.n * 2);
      ord.forEach((k, rank) => { const p = lay.pts[Math.floor(rank * P / useM.n)]; o.pos[k * 2] = p[0]; o.pos[k * 2 + 1] = p[1]; });
      o.state = 'ready';
    }).catch(e => { o.state = 'error'; console.warn('members', e.message); })
      .finally(() => { pinflight--; N.onChange(); });
  }
  function slotFor(S) {
    for (const p of S.pages) if (p.free.length) { if (!p.tex) p.tex = R.atlasPage(PAGE_PX); return [p, p.free.pop()]; }
    let victim = null; for (const [key, t] of thumbs) if (t.set === S.slot && t.state === 'ready' && t.used < frame && (!victim || t.used < victim[1].used)) victim = [key, t];
    if (!victim) return null; thumbs.delete(victim[0]); return [S.pages[victim[1].page], victim[1].slot];
  }
  function loadThumb(ref, sz) {
    const key = `${sz}:${ref}`, S = SETS[sz], t = { state: 'loading', used: frame, ctrl: new AbortController(), set: sz }; thumbs.set(key, t); tinflight++;
    B.fetchThumb(ref, t.ctrl.signal).then(async blob => {
      if (!blob) { t.state = 'none'; return; }
      let bm = await createImageBitmap(blob, { premultiplyAlpha: 'none', colorSpaceConversion: 'none' });
      if (bm.width > sz || bm.height > sz) { const f = sz / Math.max(bm.width, bm.height); const b2 = await createImageBitmap(bm, { resizeWidth: Math.max(1, Math.round(bm.width * f)), resizeHeight: Math.max(1, Math.round(bm.height * f)), resizeQuality: 'high' }); bm.close?.(); bm = b2; }
      const s = slotFor(S); if (!s) { bm.close?.(); thumbs.delete(key); return; }
      const [p, slot] = s; R.putInPage(p.tex, bm, (slot % (PAGE_PX / sz)) * sz, Math.floor(slot / (PAGE_PX / sz)) * sz);
      Object.assign(t, { state: 'ready', page: S.pages.indexOf(p), slot, w: bm.width, h: bm.height }); bm.close?.(); N.stats.pictures++;
    }).catch(e => { if (e.name === 'AbortError') thumbs.delete(key); else t.state = 'none'; }).finally(() => { tinflight--; N.onChange(); });
  }
  /** the slot size a picture of cell o wants: 256 when drawn over ~140 device px and its store holds bigger thumbnails */
  const slotSize = (o, ref, v) => (o.s * v.k * (v.dpr || 1) > 140 && storePx(ref) >= 256 ? 256 : 128);
  N.geom = null;
  let lastV = null;
  function updatePictures(v, hexW) {
    const list = []; lastV = v;
    if (hexW >= N.openPx && N.geom) {
      const g = N.geom, rmin = Math.floor(v.y0 / 1.5) - 1, rmax = Math.ceil(v.y1 / 1.5) + 1;
      for (let r = rmin; r <= rmax; r++) {
        const qa = Math.floor(v.x0 / SQ3 - r / 2) - 1, qb = Math.ceil(v.x1 / SQ3 - r / 2) + 1;
        for (let q = qa; q <= qb; q++) {
          const c = g.at(q, r) - 1; if (c < 0 || (!isSparseStore && C.count[c] > (opts.openMax ?? 91))) continue;   // dense big cells open as a book; sparse cells open their 12 rep thumbs
          let o = opened.get(c);
          if (!o) { if (pinflight >= 4) continue; openCell(c); o = opened.get(c); }
          o.used = frame; list.push(o);
        }
      }
    }
    N.opened = list;
    const want = [], used = { 128: 0, 256: 0 };
    for (const o of list) {
      if (o.state !== 'ready') continue;
      for (let k = 0; k < o.m.n; k++) {
        const ref = o.m.ref[k], sz = slotSize(o, ref, v), key = `${sz}:${ref}`, t = thumbs.get(key);
        const x = C.x[o.i] + o.pos[k * 2], y = C.y[o.i] + o.pos[k * 2 + 1];
        if (x < v.x0 - 1 || x > v.x1 + 1 || y < v.y0 - 1 || y > v.y1 + 1) continue;
        const other = thumbs.get(`${sz === 256 ? 128 : 256}:${ref}`); if (other) other.used = frame;      // shown until this size arrives
        if (t) { t.used = frame; if (t.state === 'ready' || t.state === 'loading') used[sz]++; continue; }
        want.push([ref, sz, (x - v.cx) ** 2 + (y - v.cy) ** 2]);
      }
    }
    const ws = new Set(want.map(w => `${w[1]}:${w[0]}`));
    for (const [key, t] of thumbs) if (t.state === 'loading' && t.used < frame && !ws.has(key)) t.ctrl.abort();
    want.sort((a, b) => a[2] - b[2]);
    const cap = { 128: SETS[128].pages.length * SETS[128].per - 64, 256: SETS[256].pages.length * SETS[256].per - 8 };
    const room = { 128: Math.max(0, cap[128] - used[128]), 256: Math.max(0, cap[256] - used[256]) }, k = { 128: 0, 256: 0 };
    let started = 0;
    for (const [ref, sz] of want) { if (tinflight >= (opts.thumbInflight ?? 10)) break; if (k[sz] >= room[sz]) continue; k[sz]++; started++; loadThumb(ref, sz); }
    if (opened.size > 300) for (const [c, o] of opened) if (o.used < frame - 60 && o.state !== 'loading') opened.delete(c);
    return Math.max(0, want.filter(w => k[w[1]] < room[w[1]]).length - started) + list.filter(o => o.state === 'loading').length;
  }
  const bufs = { 128: SETS[128].pages.map(() => new Float32Array(9 * 512)), 256: SETS[256].pages.map(() => new Float32Array(9 * 512)) };
  N.pictureDraw = (R, lit) => {
    const pn = { 128: SETS[128].pages.map(() => 0), 256: SETS[256].pages.map(() => 0) }, v = lastV;
    const grow = (a, m) => { if (a.length >= m * 9) return a; const b = new Float32Array(Math.max(m, a.length / 9 * 2) * 9); b.set(a); return b; };
    for (const o of N.opened) {
      if (o.state !== 'ready') continue;
      const h = o.s / 2 * 0.94;
      for (let k = 0; k < o.m.n; k++) {
        const ref = o.m.ref[k], sz = v ? slotSize(o, ref, v) : 128;
        let t = thumbs.get(`${sz}:${ref}`); if (!t || t.state !== 'ready') t = thumbs.get(`${sz === 256 ? 128 : 256}:${ref}`);
        if (!t || t.state !== 'ready') continue; t.used = frame;
        const S = SETS[t.set], per = PAGE_PX / S.slot, x = C.x[o.i] + o.pos[k * 2], y = C.y[o.i] + o.pos[k * 2 + 1];
        const mm = Math.min(t.w, t.h), u0 = (t.slot % per) * S.slot + (t.w - mm) / 2, v0 = Math.floor(t.slot / per) * S.slot + (t.h - mm) / 2;
        const B2 = bufs[t.set], pi = t.page; B2[pi] = grow(B2[pi], pn[t.set][pi] + 1);
        B2[pi].set([...R.rel(x - h, y - h, x + h, y + h), u0 / PAGE_PX, v0 / PAGE_PX, (u0 + mm) / PAGE_PX, (v0 + mm) / PAGE_PX, lit(o.m.coll[k], C.cluster[o.i], o.i, k)], pn[t.set][pi] * 9); pn[t.set][pi]++;
      }
    }
    return [128, 256].flatMap(sz => SETS[sz].pages.map((p, i) => ({ tex: p.tex, data: bufs[sz][i], n: pn[sz][i] })));
  };
  /** picture under map point: { o, k } or null */
  N.pictureAt = (x, y) => {
    for (const o of N.opened) {
      if (o.state !== 'ready') continue;
      const h = o.s / 2; if (Math.abs(x - C.x[o.i]) > 1 || Math.abs(y - C.y[o.i]) > 1) continue;
      for (let k = 0; k < o.m.n; k++) if (Math.abs(x - C.x[o.i] - o.pos[k * 2]) <= h && Math.abs(y - C.y[o.i] - o.pos[k * 2 + 1]) <= h) return { o, k: o.origK ? o.origK[k] : k };
    }
    return null;
  };
  N.openedReady = () => N.opened.filter(o => o.state === 'ready').map(o => o.i);
  N.dispose = () => { for (const px of SIZES) for (const s of sheets[px].values()) s.ctrl?.abort(); for (const t of thumbs.values()) t.ctrl?.abort?.(); for (const px of Object.keys(arrays)) R.dropTex(arrays[px]); };
  /** checks: ready sheets per size, the size in use, texture bytes held by sheet arrays */
  N.sheetCount = () => ({ ...Object.fromEntries(SIZES.map(px => [`s${px}`, [...sheets[px].values()].filter(s => s.state === 'ready').length])), big,
    bytes: Object.keys(arrays).reduce((n, px) => n + layersFor(+px) * sheetBytes(+px), 0) });
  return N;
}
