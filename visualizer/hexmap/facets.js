/** facets: filters over a per-picture value that light the map the way "Light the additions" does: numbers (a range of
 *  bins, e.g. a year) and categories (any subset of values, e.g. a field of study). Format (docs/hexmap-format.md
 *  "Facets", baked-8): manifest.baked.facets[key] with `edges` / `bins` (number) or `values` (category), map-wide
 *  `totals` and `no_value`, and `file`: per cell in cells.bin order, its pictures in each bin or value, then those with
 *  none (u16). A selection gives each cell the share of its pictures inside it (the shader's iFac), each region and
 *  family a count (the heads-up display), and each picture in or out (its info record, field `value_field`).
 *  Several facets at once multiply their shares: the true joint count is not in the data, so counts are then
 *  estimates. The tables and every pass over all cells live in facet-worker.js; they are fetched when a filter is
 *  first touched. Nothing here draws; main.js applies it. */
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
  if (from === -Infinity && to === Infinity) return 'any year';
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
const valuesText = (f, idx) => (idx.length <= 2 ? idx.map(i => f.labels[i]).join(' or ') : `${idx.length} of ${f.nb} ${f.label.toLowerCase()}s`);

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
      worker.onmessage = e => { const w = waiting.get(e.data.id); waiting.delete(e.data.id); if (e.data.bytes) F.bytes = e.data.bytes; if (w) (e.data.error ? w[1](new Error(e.data.error)) : w[0](e.data)); }; }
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
  let gen = 0;
  /** recompute from F.sel; resolves when the shares are in (a newer selection wins) */
  async function apply() {
    const g = ++gen, parts = list.filter(f => F.sel.has(f.key)).map(f => partOf(f, F.sel.get(f.key)));
    if (!parts.length) { F.active = null; F.version++; values.clear(); F.onChange(); return; }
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
    F.active = { parts, f: p0.f, key: p0.key, lo: p0.lo, hi: p0.hi, share, inr, byCluster, byFamily, total, far: res.far, estimated: parts.length > 1,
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
