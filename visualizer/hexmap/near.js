/** near: what is fetched as you come close.
 *  - Sheets: a block of 16×16 cells in (q, r) has one atlas sheet per size (manifest atlas.sizes). Sheets for blocks in
 *    view are fetched nearest first (a few in flight, cancelled when they leave the view) into texture-array layers
 *    (LRU). Each cell's layer is written into the cells' iLayer buffer, so the shader shows the thumbnail once it is
 *    there and the flat colour until then (nothing flashes).
 *  The largest state of a picture cell is its one thumbnail (the sharpest sheet size the map has); a click opens the book. */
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
  const blockCells = new Map(), dirtyBlocks = new Set(), loaded = new Set(), uploads = [];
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
      // the upload waits for the frame loop, a few rows at a time within a budget (N.update), not here in the fetch's callback
      s.state = 'uploading'; s.layer = layer; uploads.push({ px, key, s, bm, map, y: 0 });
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
  /** look-ahead (an embedded map playing a track): the sheets the views to come will need at the sizes in use, soonest
   *  first, with the request slots the view in hand leaves free; kept from cancellation for a few frames after each call */
  const ahead = new Map(); const aheadOk = (sz, k) => (ahead.get(sz + '|' + k) ?? -1) >= frame;
  N.prefetch = views => {
    for (const [k, f] of ahead) if (f < frame) ahead.delete(k);
    const room = {}, seen = new Set(); for (const sz of [SMALL, big]) if (sz) room[sz] = layersFor(sz) - (N.inView?.[sz] || 0);      // never more than the layers left beside the view's own
    for (const v of views) {
      if (!N.thumbOn(SQ3 * v.k)) continue;
      for (const [k] of blocksIn(v)) for (const sz of [SMALL, big]) {
        if (!sz || seen.has(sz + '|' + k)) continue; seen.add(sz + '|' + k);
        const map = sheets[sz], s = map.get(k); if (!(map.get(k)?.used === frame) && room[sz]-- <= 0) continue; ahead.set(sz + '|' + k, frame + 20);
        if (s) { if (s.state === 'ready') s.used = frame; continue; }
        if (inflight < (opts.inflight ?? 4)) loadSheet(sz, k);
      }
    }
  };
  N.update = (v, hexW) => {
    frame++; let want = 0;
    const on = N.thumbOn(hexW), all = on ? blocksIn(v) : [], dev = hexW * (v.dpr || 1);
    // hysteresis: keep the size in use unless the choice holds with the hexagon 10% smaller and 10% larger
    let px = on ? sizeFor(dev, all.length) : SMALL;
    if (on && big && px !== big && sizeFor(dev / 1.1, all.length) <= big && sizeFor(dev * 1.1, all.length) >= big) px = big;
    useBig(on && px !== SMALL ? px : null);
    for (const sz of [SMALL, big]) {
      if (!sz) continue;
      const list = all.slice(0, layersFor(sz)), keys = new Set(list.map(l => l[0])), map = sheets[sz]; (N.inView ??= {})[sz] = list.length;
      for (const [k, s] of map) { if (keys.has(k)) s.used = frame; else if (s.state === 'loading' && !aheadOk(sz, k)) s.ctrl.abort(); else if (s.state === 'full') map.delete(k); }
      for (const [k] of list) { if (map.has(k)) continue; want++; if (inflight < (opts.inflight ?? 4)) loadSheet(sz, k); }
    }
    // sheet uploads: rows in strips, the sheets in view first, within a time budget per frame (at least one strip)
    if (uploads.length) {
      const t0 = performance.now(), STRIP = opts.uploadRows ?? 256;
      uploads.sort((a, b) => (b.s.used === frame) - (a.s.used === frame));
      while (uploads.length) {
        const u = uploads[0];
        if (sheets[u.px] !== u.map || u.map.get(u.key) !== u.s) { u.bm.close?.(); uploads.shift(); continue; }      // dropped meanwhile
        const h = Math.min(STRIP, u.bm.height - u.y); R.putSheetRows(arrays[u.px], u.s.layer, u.bm, u.y, h); u.y += h;
        if (u.y >= u.bm.height) { uploads.shift(); u.bm.close?.(); u.s.state = 'ready'; setLayer(u.px, u.key, u.s.layer); N.stats.sheets[u.px] = (N.stats.sheets[u.px] || 0) + 1; }
        if (performance.now() - t0 > (opts.uploadMs ?? 2)) break;
      }
      if (uploads.length) want++;
    }
    for (const blk of dirtyBlocks) if (blk.set) R.updateLayers(blk.set, blk.layers); dirtyBlocks.clear();
    return want;
  };
  N.pending = () => inflight + uploads.length;

  N.geom = null;
  N.dispose = () => { for (const u of uploads) u.bm.close?.(); uploads.length = 0; for (const px of SIZES) for (const s of sheets[px].values()) s.ctrl?.abort(); for (const px of Object.keys(arrays)) R.dropTex(arrays[px]); };
  /** checks: ready sheets per size, the size in use, texture bytes held by sheet arrays */
  N.sheetCount = () => ({ ...Object.fromEntries(SIZES.map(px => [`s${px}`, [...sheets[px].values()].filter(s => s.state === 'ready').length])), big,
    bytes: Object.keys(arrays).reduce((n, px) => n + layersFor(+px) * sheetBytes(+px), 0) });
  return N;
}
