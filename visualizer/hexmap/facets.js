/** facets: filters over a per-picture value that light the map the way "Light the additions" does: numbers (a range of
 *  bins, e.g. a year) and categories (any subset of values, e.g. a field of study). Format (docs/hexmap-format.md
 *  "Facets", baked-8): manifest.baked.facets[key] with `edges` / `bins` (number) or `values` (category), map-wide
 *  `totals` and `no_value`, and `file`: per cell in cells.bin order, its pictures in each bin or value, then those with
 *  none (u16). A selection gives each cell the share of its pictures inside it (the shader's iFac), each region and
 *  family a count (the heads-up display), and each picture in or out (its info record, field `value_field`).
 *  Several facets at once: a bundle with a joint table (manifest.baked.facets_joint, joint-1) is counted exactly,
 *  from a far table per coarse hexagon (fetched in the background) and per-cell pairs by block; none of the per-facet
 *  tables is fetched then. Without one, shares multiply and counts are estimates. The tables and every pass over all
 *  cells or groups live in facet-worker.js. Nothing here draws; main.js applies it. */
const NUM = /\d{4}/g;
/** the bake's parse_number: a number in 1000..2099 as it is; a string's first 4-digit number in that range; else none */
export function parseNumber(v) {
  if (typeof v === 'number') return v >= 1000 && v <= 2099 ? v : null;
  if (typeof v !== 'string') return null;
  for (const m of v.matchAll(NUM)) { const n = +m[0]; if (n >= 1000 && n <= 2099) return n; }
  return null;
}
function normalise(key, f) {
  const E = f.edges.map(Number), open = !!f.open_ended && Array.isArray(f.bins);
  const nb = open ? f.bins.length : E.length - 1;
  const lo = i => (open ? (i === 0 ? -Infinity : E[i - 1]) : E[i]), hi = i => (open ? (i === nb - 1 ? Infinity : E[i]) : E[i + 1]);
  const labels = open ? f.bins : E.slice(0, -1).map(e => String(e));
  return { key, kind: 'number', label: f.label || key, field: f.value_field || f.field, nb, lo, hi, labels, open,
    width: nb + 1, u16: /u2|u16/.test(f.dtype || ''), file: f.file, totals: f.totals || [], none: f.no_value ?? f.none ?? 0 };
}
/** a range of bins in words: "1840 to 1869", "up to 1699", "1900 and later" */
export function rangeText(f, a, z) {
  const from = f.lo(a), to = f.hi(z);
  if (from === -Infinity && to === Infinity) return `any ${f.label.toLowerCase()}`;
  if (from === -Infinity) return `up to ${to - 1}`;
  if (to === Infinity) return `${from} and later`;
  return `${from} to ${to - 1}`;
}
/** a category facet: `values` (labels, most pictures first; a last "Other" holds every label not listed) */
function category(key, f) {
  const nb = f.values.length;
  return { key, kind: 'category', label: f.label || key, field: f.value_field || f.field, nb, labels: f.values.map(String), other: f.values[nb - 1] === 'Other' ? nb - 1 : -1,
    width: nb + 1, u16: /u2|u16/.test(f.dtype || ''), file: f.file, totals: f.totals || [], none: f.no_value ?? f.none ?? 0 };
}
/** a set of values in words: "Medicine", "Medicine or Engineering", "3 fields" */
const valuesText = (f, idx) => (idx.length <= 2 ? idx.map(i => f.labels[i]).join(' or ') : `${idx.length} of ${f.nb} selected`);

/** opts.far: null, or { size } = also make the low-resolution share picture for the far view (maps over the cell budget) */
export function createFacets(B, opts = {}) {
  const raw = B.manifest.baked?.facets || B.manifest.facets || {};
  const entries = Array.isArray(raw) ? raw.map(f => [f.key, f]) : Object.entries(raw);
  const list = entries.map(([k, f]) => ((f.kind === 'number' || f.kind === 'numeric') && Array.isArray(f.edges) && f.edges.length > 1 ? normalise(k, f)
    : f.kind === 'category' && Array.isArray(f.values) && f.values.length ? category(k, f) : null)).filter(Boolean);
  const N = B.manifest.n_cells, gz = new Set(B.manifest.baked?.present?.gz || []);
  const abs = u => (/^(https?:)?\//.test(u) ? u : B.base + u);
  const spec = f => ({ key: f.key, url: abs(f.file), gz: gz.has(f.file) && typeof DecompressionStream !== 'undefined', width: f.width, u16: f.u16 });
  const F = { list, active: null, sel: new Map(), busy: 0, bytes: 0, onChange: () => {}, onValues: () => {}, onBusy: () => {}, version: 0 };
  let worker = null, seq = 0; const waiting = new Map();
  const ask = (msg, transfer = []) => new Promise((ok, fail) => {
    if (!worker) { worker = new Worker(new URL('./facet-worker.js', import.meta.url), { type: 'module' });
      worker.onmessage = e => { if (e.data.progress) { if (F.joint) { F.joint.got = e.data.progress[0]; F.joint.total = e.data.progress[1] || F.joint.total; F.onProgress(); } return; }
        const w = waiting.get(e.data.id); waiting.delete(e.data.id); if (e.data.bytes) F.bytes = e.data.bytes; if (w) (e.data.error ? w[1](new Error(e.data.error)) : w[0](e.data)); }; }
    const id = ++seq; waiting.set(id, [ok, fail]); worker.postMessage({ ...msg, id }, transfer);
  });
  /** fetch a facet's table ahead of the first selection (a control was touched) */
  F.load = f => ask({ type: 'load', spec: spec(f), n: N });
  F.dispose = () => { worker?.terminate(); worker = null; waiting.clear(); };

  const partOf = (f, s) => {
    if (f.kind === 'number') {
      const lo = f.lo(s.a), hi = f.hi(s.z), mask = new Uint8Array(f.width); for (let b = s.a; b <= s.z; b++) mask[b] = 1;
      return { f, key: f.key, lo: s.a, hi: s.z, mask, text: rangeText(f, s.a, s.z), test: r => { const n = parseNumber(r?.[f.field]); return n !== null && n >= lo && n < hi; } };
    }
    const idx = [...s.set].sort((a, b) => a - b), mask = new Uint8Array(f.width), known = new Set(f.labels), chosen = new Set(idx.map(i => f.labels[i])), other = s.set.has(f.other);
    for (const i of idx) mask[i] = 1;
    return { f, key: f.key, idx, mask, text: valuesText(f, idx), test: r => { const v = r?.[f.field]; if (v === undefined || v === null || v === '') return false; const t = String(v); return chosen.has(t) || (other && !known.has(t)); } };
  };
  // ---- facets together (joint-1, manifest.baked.facets_joint): exact counts for any selection in several facets ------
  // The far table (per coarse hexagon) lives in the worker: the far view's share picture, map-wide and conditional
  // totals. Per-cell (code, count) pairs come by block for the blocks in view (F.blockCounts). With these, none of the
  // per-facet tables nor cells.bin is fetched.
  const JM = B.manifest.baked?.facets_joint || null;
  const jok = !!JM && Array.isArray(JM.keys) && JM.keys.length === list.length && JM.keys.every((k, i) => list.find(f => f.key === k)?.width === JM.radix[i]) && !!JM.far?.file;
  const jlist = jok ? JM.keys.map(k => list.find(f => f.key === k)) : null;
  F.joint = jok ? { state: 'idle', got: 0, total: JM.bytes?.far_gz || 0, held: 0, blockBytes: 0, blocks: 0, error: '' } : null;
  F.onProgress = () => {}; F.onBlock = () => {};
  let JG = null, jp = null;      // JG: the far table's groups on this side { n, level, x, y, total, index: Map((Q, R) -> group), cluster }
  /** start (or join) the background fetch of the far table; resolves when it is ready */
  F.prepare = () => {
    if (!F.joint) return Promise.resolve();
    if (!jp) { F.joint.state = 'loading'; F.joint.error = ''; F.onProgress();
      jp = ask({ type: 'joint-load', url: abs(JM.far.file), gz: gz.has(JM.far.file) && typeof DecompressionStream !== 'undefined', total: F.joint.total }).then(r => {
        const index = new Map(); for (let i = 0; i < r.groups; i++) index.set(r.qr[2 * i] * 65536 + r.qr[2 * i + 1], i);
        JG = { n: r.groups, level: r.level, x: r.x, y: r.y, total: r.total, index, cluster: null };
        F.joint.state = 'ready'; F.joint.held = r.held; F.onProgress();
      }).catch(e => { jp = null; F.joint.state = 'error'; F.joint.error = e.message; F.onProgress(); throw e; }); }
    return jp;
  };
  /** the level-L coarse hexagon of cell (q, r) (docs/hexmap-format.md "Grid") */
  const coarse = (q, r, L) => { const sc = 1 << L, x = q / sc, z = r / sc, y = -x - z; let rx = Math.floor(x + 0.5), ry = Math.floor(y + 0.5), rz = Math.floor(z + 0.5);
    const dx = Math.abs(rx - x), dy = Math.abs(ry - y), dz = Math.abs(rz - z); if (dx > dy && dx > dz) rx = -ry - rz; else if (dy > dz) ry = -rx - rz; else rz = -rx - ry; return rx * 65536 + rz; };
  /** the share of cell (q, r)'s coarse hexagon in the active selection: what the far view shows, used for a block
   *  whose own pairs have not arrived yet */
  F.groupShare = (q, r) => { const A = F.active; if (!A?.gShare || !JG) return 0; const g = JG.index.get(coarse(q, r, JG.level)); return g === undefined ? 0 : A.gShare[g]; };
  // per-cell pairs by block
  let jix = null; const jblocks = new Map(), nOf = new Map((B.blocks || []).map(b => [b.id, b.n]));
  const jindex = () => (jix ??= (async () => {
    const u = B.base + JM.index, zip = gz.has(JM.index) && typeof DecompressionStream !== 'undefined', r = await fetch(zip ? u + '.gz' : u); if (!r.ok) throw new Error(`${JM.index}: HTTP ${r.status}`);
    const j = zip ? await new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).json() : await r.json();
    return { file: abs(j.blocks?.file || JM.blocks_file), ranges: j.blocks.ranges };
  })().catch(e => { jix = null; throw e; }));
  async function loadBlock(id, e) {
    try {
      const ix = await jindex(), [o, len] = ix.ranges[id] || [0, 0], n = nOf.get(id) || 0;
      if (!len) { e.data = { off: new Uint32Array(n + 1), pairs: new Uint16Array(0) }; e.state = 'ready'; return; }
      const r = await fetch(ix.file, { headers: { Range: `bytes=${o}-${o + len - 1}` } }); if (r.status !== 206) throw new Error(`joint block ${id}: HTTP ${r.status}`);
      const buf = await new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer(), per = new Uint16Array(buf, 0, n), off = new Uint32Array(n + 1);
      for (let i = 0; i < n; i++) off[i + 1] = off[i] + per[i];
      e.data = { off, pairs: new Uint16Array(buf, 2 * n, 2 * off[n]) }; e.state = 'ready'; e.bytes = buf.byteLength; F.joint.blockBytes += len; F.joint.blocks++;
    } catch (err) { e.state = 'error'; console.warn('facets', err.message); }
    finally { F.onBlock(id); F.onProgress(); }
  }
  /** exact { share f32(n), inr u32(n) } of block blk's cells (cells.blk order) for the active selection; null while
   *  its pairs are on their way (F.onBlock(id) fires when they land), false if they could not be read */
  F.blockCounts = blk => {
    const A = F.active; if (!A?.match) return null;
    let e = jblocks.get(blk.id); if (!e) { e = { state: 'loading', used: 0 }; jblocks.set(blk.id, e); loadBlock(blk.id, e);
      if (jblocks.size > (opts.jointBlocks ?? 96)) for (const [k, v] of jblocks) { if (jblocks.size <= (opts.jointBlocks ?? 96)) break; if (v.state !== 'loading' && k !== blk.id) jblocks.delete(k); } }
    if (e.state === 'error') return false; if (e.state !== 'ready') return null;
    const { off, pairs } = e.data, n = off.length - 1, share = new Float32Array(n), inr = new Uint32Array(n), match = A.match;
    for (let i = 0; i < n; i++) { let h = 0, t = 0; for (let p = off[i], z = off[i + 1]; p < z; p++) { const c = pairs[2 * p + 1]; t += c; if (match[pairs[2 * p]]) h += c; } inr[i] = h; share[i] = t ? h / t : 0; }
    return { share, inr };
  };
  async function applyJoint(g, parts) {
    F.busy++; F.onBusy(); let res;
    try {
      await F.prepare(); if (g !== gen) return;
      const masks = jlist.map(f => parts.find(p => p.key === f.key)?.mask || new Uint8Array(f.width).fill(1));
      res = await ask({ type: 'joint-compute', masks, radix: JM.radix, far: opts.far || null });
      if (g !== gen) return;
      const nk = JM.radix.length, mult = [1]; for (let k = 1; k < nk; k++) mult[k] = mult[k - 1] * JM.radix[k - 1];
      const match = new Uint8Array(mult[nk - 1] * JM.radix[nk - 1]);
      for (let c = 0; c < match.length; c++) { let ok = 1; for (let k = 0; k < nk; k++) ok &= masks[k][Math.floor(c / mult[k]) % JM.radix[k]]; match[c] = ok; }
      const gShare = new Float32Array(JG.n), byCluster = new Map(), byFamily = new Map();
      // regions and families from the far table: each coarse hexagon counted under the region at its centre (an
      // estimate at borders; the page shows a region's exact count once its own cells are in)
      if (!JG.cluster && opts.clusterAt) { JG.cluster = new Int32Array(JG.n); for (let i = 0; i < JG.n; i++) JG.cluster[i] = opts.clusterAt(JG.x[i], JG.y[i]); }
      for (let i = 0; i < JG.n; i++) { const h = res.hit[i]; gShare[i] = JG.total[i] ? h / JG.total[i] : 0; const c = JG.cluster ? JG.cluster[i] : -1; if (h && c >= 0) byCluster.set(c, (byCluster.get(c) || 0) + h); }
      for (const [c, h] of byCluster) { const fam = B.byId.get(c)?.family; if (fam !== undefined) byFamily.set(fam, (byFamily.get(fam) || 0) + h); }
      const p0 = parts[0], cond = {}; jlist.forEach((f, k) => { cond[f.key] = res.cond[k]; });
      F.active = { parts, f: p0.f, key: p0.key, lo: p0.lo, hi: p0.hi, joint: true, estimated: false, regionsApprox: true, share: null, inr: null, match, gShare, byCluster, byFamily,
        total: res.total, cond, far: res.far, text: parts.map(p => p.text).join(', '), inRange: r => parts.every(p => p.test(r)) };
      F.version++; values.clear(); F.onChange();
    } finally { F.busy--; F.onBusy(); }
  }

  let gen = 0;
  /** recompute from F.sel; resolves when the shares are in (a newer selection wins) */
  async function apply() {
    const g = ++gen, parts = list.filter(f => F.sel.has(f.key)).map(f => partOf(f, F.sel.get(f.key)));
    if (!parts.length) { F.active = null; F.version++; values.clear(); F.onChange(); return; }
    if (F.joint) return applyJoint(g, parts);
    F.busy++; F.onBusy();
    let res;
    try { res = await ask({ type: 'compute', n: N, parts: parts.map(p => ({ spec: spec(p.f), mask: p.mask })),
      far: opts.far ? { cells: { url: B.base + 'cells.bin', gz: gz.has('cells.bin') && typeof DecompressionStream !== 'undefined' }, box: opts.far.box, size: opts.far.size } : null }); }
    finally { F.busy--; F.onBusy(); }
    if (g !== gen) return;
    const { share, inr } = res, byCluster = new Map(), byFamily = new Map(); let total = 0, at = 0;
    // cells.bin holds each cluster's cells together, in cluster id order (cell_start = running n_cells)
    for (const cl of [...B.clusters].sort((p, q) => p.id - q.id)) {
      const c0 = cl.cell_start ?? at; at = c0 + cl.n_cells;
      let s = 0; for (let i = c0; i < at; i++) s += inr[i];
      byCluster.set(cl.id, s); byFamily.set(cl.family, (byFamily.get(cl.family) || 0) + s); total += s;
    }
    const p0 = parts[0];
    F.active = { parts, f: p0.f, key: p0.key, lo: p0.lo, hi: p0.hi, joint: false, share, inr, byCluster, byFamily, total, far: res.far, estimated: parts.length > 1,
      text: parts.map(p => p.text).join(', '), inRange: r => parts.every(p => p.test(r)) };
    F.version++; values.clear(); F.onChange();
  }
  /** number facet: choose bins a..z (inclusive) of facet `key`; a null key clears every facet, a null a this one */
  F.set = (key, a, z) => {
    const f = list.find(x => x.key === key);
    if (!f) F.sel.clear(); else if (a === null || a === undefined || a < 0 || f.kind !== 'number') F.sel.delete(key);
    else { a = Math.max(0, Math.min(f.nb - 1, a)); z = Math.max(a, Math.min(f.nb - 1, z)); if (a === 0 && z === f.nb - 1) F.sel.delete(key); else F.sel.set(key, { a, z }); }
    return apply();
  };
  /** category facet: the chosen value indexes (none = cleared) */
  F.setValues = (key, idx) => {
    const f = list.find(x => x.key === key && x.kind === 'category'); if (!f) return Promise.resolve();
    const set = new Set((idx || []).filter(i => i >= 0 && i < f.nb)); if (set.size) F.sel.set(key, { set }); else F.sel.delete(key);
    return apply();
  };
  /** the hash form: facets joined by ';'; a range is key:from-to (the bins' own bounds, an open end left empty), a set
   *  of values key:=Label|Label */
  F.hash = () => list.filter(f => F.sel.has(f.key)).map(f => { const s = F.sel.get(f.key);
    if (f.kind === 'category') return `${f.key}:=${[...s.set].sort((a, b) => a - b).map(i => f.labels[i]).join('|')}`;
    const lo = f.lo(s.a), hi = f.hi(s.z); return `${f.key}:${lo === -Infinity ? '' : lo}-${hi === Infinity ? '' : hi}`; }).join(';');
  /** bins for (from, to) bounds; null if they do not match this bake's bins */
  F.binsFor = (key, from, to) => {
    const f = list.find(x => x.key === key && x.kind === 'number'); if (!f) return null;
    let a = -1, z = -1;
    for (let i = 0; i < f.nb; i++) { if ((from === null ? -Infinity : from) === f.lo(i)) a = i; if ((to === null ? Infinity : to) === f.hi(i)) z = i; }
    return a >= 0 && z >= a ? [a, z] : null;
  };
  F.parseHash = h => { const [key, r = ''] = h.split(':'), [x, y] = r.split('-'); return [key, x === '' ? null : +x, y === '' || y === undefined ? null : +y]; };
  /** apply a whole hash value (as F.hash writes it); parts that do not match this bake are skipped */
  F.setHash = h => {
    F.sel.clear();
    for (const part of String(h || '').split(';')) {
      const i = part.indexOf(':'); if (i < 0) continue; const key = part.slice(0, i), rest = part.slice(i + 1), f = list.find(x => x.key === key); if (!f) continue;
      if (f.kind === 'category') { if (rest[0] !== '=') continue; const set = new Set(rest.slice(1).split('|').map(l => f.labels.indexOf(l)).filter(i => i >= 0)); if (set.size) F.sel.set(key, { set }); }
      else { const [, a, z] = F.parseHash(part), bins = F.binsFor(key, a, z); if (bins && !(bins[0] === 0 && bins[1] === f.nb - 1)) F.sel.set(key, { a: bins[0], z: bins[1] }); }
    }
    return apply();
  };
  // per-picture records, cached per cell (the book, the list and the pictures opened on the map): F.active.inRange(record)
  const values = new Map();
  F.values = cell => {
    const A = F.active; if (!A || !B.cellInfo) return Promise.resolve(null);
    if (!values.has(cell)) {
      values.set(cell, B.cellInfo(cell).then(recs => recs || []).catch(e => { values.delete(cell); throw e; }));
      if (values.size > 128) values.delete(values.keys().next().value);
    }
    return values.get(cell);
  };
  const ready = new Map();
  /** values of cell's pictures if already loaded (else starts loading and returns null; onChange fires when they arrive) */
  F.valuesNow = cell => {
    const A = F.active; if (!A) return null;
    const r = ready.get(cell); if (r && r.v === F.version) return r.vals;
    const v = F.version; ready.set(cell, { v, vals: null });
    F.values(cell).then(vals => { if (A === F.active) { ready.set(cell, { v, vals }); F.onValues(); } }).catch(() => {});
    if (ready.size > 256) ready.delete(ready.keys().next().value);
    return null;
  };
  return F;
}
