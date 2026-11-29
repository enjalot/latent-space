/** facets: filters over a per-picture value (so far numbers, e.g. the British Library year) that light the map the way
 *  "Light the additions" does. Format (docs/hexmap-format.md "Facets", baked-8): manifest.baked.facets[key] with bin
 *  `edges` (open-ended first and last bins when `open_ended`), display `bins`, map-wide `totals` and `no_value`, and
 *  `file`: per cell in cells.bin order, its pictures in each bin and then its pictures with no value (u16).
 *  A chosen range gives each cell the share of its pictures inside it (the shader's iFac), each region and family a
 *  count in range (the heads-up display), and each picture in or out (its info record, field `value_field`).
 *  Nothing here draws; main.js applies it. */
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
  return { key, label: f.label || key, field: f.value_field || f.field, nb, lo, hi, labels, open,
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
export function createFacets(B) {
  const raw = B.manifest.baked?.facets || B.manifest.facets || {};
  const entries = Array.isArray(raw) ? raw.map(f => [f.key, f]) : Object.entries(raw);
  const list = entries.filter(([, f]) => (f.kind === 'number' || f.kind === 'numeric') && Array.isArray(f.edges) && f.edges.length > 1).map(([k, f]) => normalise(k, f));
  const N = B.manifest.n_cells;
  const F = { list, active: null, onChange: () => {}, onValues: () => {}, version: 0 };
  const data = new Map();      // key -> Promise<Uint16Array | Uint32Array>
  F.load = f => {
    if (!data.has(f.key)) data.set(f.key, (async () => {
      const url = /^(https?:)?\//.test(f.file) ? f.file : B.base + f.file;
      const r = await fetch(url); if (!r.ok) throw new Error(`${r.status} ${f.file}`);
      const buf = await r.arrayBuffer(), a = f.u16 ? new Uint16Array(buf) : new Uint32Array(buf);
      if (a.length !== N * f.width) throw new Error(`facet ${f.key}: ${a.length} counts, expected ${N} cells x ${f.width}`);
      return a;
    })().catch(e => { data.delete(f.key); throw e; }));
    return data.get(f.key);
  };
  /** choose bins a..z (inclusive) of facet `key`; null clears. Resolves once shares are computed. */
  F.set = async (key, a, z) => {
    const f = list.find(x => x.key === key);
    if (!f || a === null || a === undefined || a < 0) { F.active = null; F.version++; values.clear(); F.onChange(); return; }
    a = Math.max(0, Math.min(f.nb - 1, a)); z = Math.max(a, Math.min(f.nb - 1, z));
    const cnt = await F.load(f), w = f.width, share = new Float32Array(N), inr = new Uint32Array(N);
    for (let c = 0, o = 0; c < N; c++, o += w) {
      let s = 0, t = 0; for (let b = 0; b < w; b++) { const v = cnt[o + b]; t += v; if (b >= a && b <= z) s += v; }
      inr[c] = s; share[c] = t ? s / t : 0;
    }
    const byCluster = new Map(), byFamily = new Map(); let total = 0, at = 0;
    // cells.bin holds each cluster's cells together, in cluster id order (cell_start = running n_cells)
    for (const cl of [...B.clusters].sort((p, q) => p.id - q.id)) {
      const c0 = cl.cell_start ?? at; at = c0 + cl.n_cells;
      let s = 0; for (let i = c0; i < at; i++) s += inr[i];
      byCluster.set(cl.id, s); byFamily.set(cl.family, (byFamily.get(cl.family) || 0) + s); total += s;
    }
    const lo = f.lo(a), hi = f.hi(z);
    F.active = { f, key, lo: a, hi: z, share, inr, byCluster, byFamily, total, text: rangeText(f, a, z),
      inRange: v => { const n = parseNumber(v); return n !== null && n >= lo && n < hi; } };
    F.version++; values.clear(); F.onChange();
  };
  /** the hash form of the active range: key:from-to with the bins' own bounds, an open end left empty */
  F.hash = () => { const A = F.active; if (!A) return ''; const lo = A.f.lo(A.lo), hi = A.f.hi(A.hi); return `${A.key}:${lo === -Infinity ? '' : lo}-${hi === Infinity ? '' : hi}`; };
  /** bins for a hash value or (from, to) bounds; null if they do not match this bake's bins */
  F.binsFor = (key, from, to) => {
    const f = list.find(x => x.key === key); if (!f) return null;
    let a = -1, z = -1;
    for (let i = 0; i < f.nb; i++) { if ((from === null ? -Infinity : from) === f.lo(i)) a = i; if ((to === null ? Infinity : to) === f.hi(i)) z = i; }
    return a >= 0 && z >= a ? [a, z] : null;
  };
  F.parseHash = h => { const [key, r = ''] = h.split(':'), [x, y] = r.split('-'); return [key, x === '' ? null : +x, y === '' || y === undefined ? null : +y]; };
  // per-picture values from the info records, cached per cell (the book and the pictures opened on the map)
  const values = new Map();
  F.values = cell => {
    const A = F.active; if (!A || !B.cellInfo) return Promise.resolve(null);
    if (!values.has(cell)) {
      values.set(cell, B.cellInfo(cell).then(recs => (recs || []).map(r => r?.[A.f.field])).catch(e => { values.delete(cell); throw e; }));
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
