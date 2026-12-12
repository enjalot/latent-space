/** blocks: the baked map near in. Cells, cluster borders and family borders arrive per block (B × B hexagons in (q, r))
 *  by range request for the blocks in view plus a margin, decoded in a worker, uploaded as one instanced set and two line
 *  sets per block, and evicted (GPU buffers deleted) least recently seen first past a cell budget.
 *  Also the lookups the page needs without any whole-map data: the cell at (q, r) in a loaded block, the nearest loaded
 *  cell, and the cluster at a map point from locate.bin. */
import { fetchRange, SQ3 } from './bundle.js';

export function createBlocks(B, R, O, opts = {}) {
  const bk = B.baked, BS = bk.block, base = B.base + 'baked/', C = B.cells;
  const budget = opts.cellBudget ?? 700000, inflightCap = opts.inflight ?? 4;
  const byKey = new Map(B.blocks.map((b, i) => [`${b.bq}_${b.br}`, { ...b, ord: i, state: 'none', used: 0 }]));
  const worker = new Worker(new URL('./block-worker.js', import.meta.url), { type: 'module' });
  const waiting = new Map(), loading = new Set();
  worker.onmessage = e => { const w = waiting.get(e.data.id); waiting.delete(e.data.id); w?.(e.data); };
  let frame = 0, inflight = 0, held = 0, seq = 0;
  const K = { byKey, loaded: [], stats: { loaded: 0, evicted: 0, cancelled: 0, cellsHeld: 0 }, onLoad: () => {}, onEvict: () => {}, onChange: () => {} };

  async function load(blk) {
    loading.add(blk); blk.state = 'loading'; blk.ctrl = new AbortController(); inflight++;
    try {
      const s = blk.ctrl.signal;
      const g = blk.gz;       // baked-2: one gzip member per block and kind, inflated in the worker
      const [cells, idx, bc, bf] = await Promise.all(g ? [
        fetchRange(base + 'cells.blk.gzm', ...g.cells, 'blocks', s), fetchRange(base + 'idx.blk.gzm', ...g.idx, 'blocks', s),
        fetchRange(base + 'borders.cluster.gzm', ...g.bc, 'borders', s), fetchRange(base + 'borders.family.gzm', ...g.bf, 'borders', s)] : [
        fetchRange(base + 'cells.blk.bin', ...blk.cells, 'blocks', s), fetchRange(base + 'cells.blk.idx', ...blk.idx, 'blocks', s),
        fetchRange(base + 'borders.cluster.bin', ...blk.bc, 'borders', s), fetchRange(base + 'borders.family.bin', ...blk.bf, 'borders', s)]);
      const id = ++seq;
      const d = await new Promise(ok => { waiting.set(id, ok); worker.postMessage({ id, gz: !!g, cells, idx, bc, bf, O, P: bk.count_p995 || 64, BS, bq: blk.bq, br: blk.br }, [cells, idx, bc, bf]); });
      if (s.aborted) { blk.state = 'none'; return; }               // evicted or cancelled meanwhile
      // the GPU upload and indexing happen in K.update, a few blocks per frame within a time budget
      blk.decoded = d; blk.state = 'decoded'; uploads.push(blk);
    } catch (e) {
      if (e.name === 'AbortError') { blk.state = 'none'; K.stats.cancelled++; } else { blk.state = 'error'; console.warn('block', blk.bq, blk.br, e.message); }
    } finally { loading.delete(blk); inflight--; K.onChange(); }
  }
  const uploads = [];
  function upload(blk) {
    const d = blk.decoded; blk.decoded = null; {
      blk.n = d.n; blk.orig = d.orig; blk.count = d.count; blk.cluster = d.cluster; blk.local = d.local; blk.qr = d.qr; blk.col = d.col;      // col: text maps pick light or dark type by it
      blk.layers = new Int16Array(d.n * 2).fill(-1);
      const t0 = performance.now();
      blk.set = R.hexSet({ pos: d.pos, col: d.col, info: d.info, qr: d.qr, layer: blk.layers }, d.n); const t1 = performance.now();
      blk.lineC = R.lineSet(d.bc); blk.lineF = R.lineSet(d.bf);
      for (let i = 0; i < d.n; i++) {          // the sparse columns (indexed by cells.bin order) the rest of the page reads
        const o = d.orig[i], q = d.qr[i * 2], r = d.qr[i * 2 + 1];
        C.q[o] = q; C.r[o] = r; C.cluster[o] = d.cluster[i]; C.count[o] = d.count[i]; C.x[o] = SQ3 * (q + r / 2); C.y[o] = 1.5 * r; C.have[o] = 1;
      }
      const t2 = performance.now();
      blk.state = 'ready'; held += d.n; K.stats.loaded++; blk.used = frame;
      K.onLoad(blk);
      if (K.prof?.length >= 512) K.prof.shift();
      (K.prof ??= []).push([d.n, +(t1 - t0).toFixed(1), +(t2 - t1).toFixed(1), +(performance.now() - t2).toFixed(1)]);
    }
  }
  function evict(blk) {
    R.dropSet(blk.set); R.dropLines(blk.lineC); R.dropLines(blk.lineF); K.onEvict(blk);
    held -= blk.n || 0; blk.set = blk.lineC = blk.lineF = null; blk.orig = blk.count = blk.cluster = blk.local = blk.qr = blk.col = blk.layers = null;
    blk.state = 'none'; K.stats.evicted++;
  }
  const keyAt = (q, r) => `${Math.floor(q / BS)}_${Math.floor(r / BS)}`;
  /** blocks touching map rect v (with a margin), nearest the centre first */
  function blocksIn(v, margin) {
    const mx = (v.x1 - v.x0) * margin, my = (v.y1 - v.y0) * margin, x0 = v.x0 - mx, x1 = v.x1 + mx, y0 = v.y0 - my, y1 = v.y1 + my, out = [];
    for (const b of byKey.values()) {
      const [a, c, d, e] = b.bounds; if (a > x1 || d < x0 || c > y1 || e < y0) continue;
      const cx = (a + d) / 2, cy = (c + e) / 2; out.push([b, (cx - v.cx) ** 2 + (cy - v.cy) ** 2, !(a > v.x1 || d < v.x0 || c > v.y1 || e < v.y0)]);
    }
    return out.sort((p, q) => p[1] - q[1]);
  }
  /** look-ahead (an embedded map playing a track): the blocks the views to come will need, soonest first, with the request
   *  slots the view in hand leaves free; kept from cancellation and eviction for a few frames after each call */
  const ahead = new Map(); const aheadOk = b => (ahead.get(b) ?? -1) >= frame;
  K.prefetch = views => {
    for (const [b, f] of ahead) if (f < frame) ahead.delete(b);
    for (const v of views) for (const [b] of blocksIn(v, 0.1)) { ahead.set(b, frame + 20); b.used = frame; if (b.state === 'none' && inflight < inflightCap) load(b); }
  };
  /** decide what to fetch and draw; active = hexagons large enough for cells (w >= ~2) */
  K.update = (v, active) => {
    frame++; let want = 0; const list = active ? blocksIn(v, 0.25) : [], keep = new Set(list.map(l => l[0]));
    // uploads: nearest first, at least one per frame, then while under the budget (ms)
    if (uploads.length) {
      const t0 = performance.now(), order = new Map(list.map((l, i) => [l[0], i]));
      uploads.sort((a, b) => (order.get(a) ?? 1e9) - (order.get(b) ?? 1e9));
      do { const b = uploads.shift(); if (b.state === 'decoded') { if (keep.has(b) || !active || aheadOk(b)) upload(b); else { b.decoded = null; b.state = 'none'; } } }
      while (uploads.length && performance.now() - t0 < (opts.uploadMs ?? 5));
      K.stats.uploadMs = Math.max(K.stats.uploadMs || 0, performance.now() - t0);
    }
    for (const [b] of list) { b.used = frame; if (b.state === 'none') { want++; if (inflight < inflightCap) load(b); } }
    for (const b of loading) if (!keep.has(b) && !aheadOk(b)) b.ctrl.abort();
    for (const b of list) if (b[0].state === 'decoded') want++;
    if (held > budget) {
      const ready = [...byKey.values()].filter(b => b.state === 'ready' && b.used < frame).sort((a, b) => a.used - b.used);
      for (const b of ready) { if (held <= budget) break; evict(b); }
    }
    K.visible = list.filter(l => l[2] && l[0].state === 'ready').map(l => l[0]);
    K.missing = list.filter(l => l[2] && l[0].state !== 'ready').length;
    K.stats.cellsHeld = held; K.stats.blocksHeld = K.stats.loaded - K.stats.evicted;
    return want;
  };
  K.pending = () => inflight + uploads.length;
  K.ready = () => [...byKey.values()].filter(b => b.state === 'ready');
  /** cell (index in cells.bin) + 1 at (q, r), 0 if water or its block is not loaded */
  K.at = (q, r) => { const b = byKey.get(keyAt(q, r)); if (!b || b.state !== 'ready') return 0; const l = b.local[(r - b.br * BS) * BS + (q - b.bq * BS)]; return l ? b.orig[l - 1] + 1 : 0; };
  K.cellAt = (x, y) => {
    const rf = y / 1.5, qf = x / SQ3 - rf / 2, sf = -qf - rf;
    let q = Math.round(qf), r = Math.round(rf); const s = Math.round(sf);
    const dq = Math.abs(q - qf), dr = Math.abs(r - rf), ds = Math.abs(s - sf);
    if (dq > dr && dq > ds) q = -r - s; else if (dr > ds) r = -q - s;
    return K.at(q, r) - 1;
  };
  K.nearCell = (x, y, rings = 6) => {
    const c = K.cellAt(x, y); if (c >= 0) return c;
    const rf = y / 1.5, qc = Math.round(x / SQ3 - rf / 2), rc = Math.round(rf); let best = -1, bd = Infinity;
    for (let dr = -rings; dr <= rings; dr++) for (let dq = -rings; dq <= rings; dq++) {
      const o = K.at(qc + dq, rc + dr); if (!o) continue;
      const d = (C.x[o - 1] - x) ** 2 + (C.y[o - 1] - y) ** 2; if (d < bd) { bd = d; best = o - 1; }
    }
    return best;
  };
  // locate.bin: per block (blocks.json order) a 16x16 grid of u16 cluster ids over its (q, r) square
  const loc = B.locate ? new Uint16Array(B.locate) : null, LG = 16, LS = BS / LG;
  /** cluster id at map point (x, y) from the baked index, or -1 */
  K.clusterAt = (x, y) => {
    if (!loc) return -1;
    const rf = y / 1.5, q = Math.round(x / SQ3 - rf / 2), r = Math.round(rf), b = byKey.get(keyAt(q, r)); if (!b) return -1;
    const v = loc[b.loc + Math.floor((r - b.br * BS) / LS) * LG + Math.floor((q - b.bq * BS) / LS)];
    return v === 0xFFFF ? -1 : v;
  };
  K.dispose = () => { for (const b of byKey.values()) { if (b.state === 'loading') b.ctrl.abort(); if (b.state === 'ready') evict(b); } worker.terminate(); };
  return K;
}
