/** bundle: every byte the hexmap page fetches. Format hexmap-1 (studies/map2d/BRIEF-HEX.md, CONTRACT-CHANGES.md
 *  "hexmap-1", and the bundle's README.md, which is the final word). Sizes and names come from manifest.json.
 *  Loads at start: manifest, cells.bin (the whole far view), clusters, families. On demand: atlas sheets, a cell's
 *  members (members.idx / members.bin by range request), single thumbnails (offsets + blob by range request). */

export const DATA_ROOT = '/hunt-lab/data/hexmap/';
export const stats = { bytes: {}, requests: 0 };
const count = (kind, n) => { stats.bytes[kind] = (stats.bytes[kind] || 0) + n; stats.requests++; };
export const totalBytes = () => Object.values(stats.bytes).reduce((a, b) => a + b, 0);
export const SQ3 = Math.sqrt(3);
export const hexX = (q, r) => SQ3 * (q + r / 2), hexY = r => 1.5 * r;

async function getBuf(url, kind, signal, range) {
  const res = await fetch(url, { signal, headers: range ? { Range: `bytes=${range[0]}-${range[1] - 1}` } : undefined });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`${url.split('/').slice(-2).join('/')}: HTTP ${res.status}`);
  if (range && res.status !== 206) throw new Error(`${url}: range ignored`);
  const buf = await res.arrayBuffer(); count(kind, buf.byteLength);
  return buf;
}
/** a file, preferring the gzip copy beside it (the LAN server sends no Content-Encoding); 404 on both -> null */
async function getMaybeGz(url, kind) {
  if (typeof DecompressionStream !== 'undefined') {
    const r = await fetch(url + '.gz').catch(() => null);
    if (r && r.ok) {
      const buf = await r.arrayBuffer(); count(kind, buf.byteLength);
      return new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
    }
  }
  return getBuf(url, kind);
}
const getJSON = async (url, kind) => { const b = await getMaybeGz(url, kind); if (!b) throw new Error(`${url.split('/').pop()}: not found`); return JSON.parse(new TextDecoder().decode(b)); };
const u64 = (dv, i) => dv.getUint32(i * 8 + 4, true) * 4294967296 + dv.getUint32(i * 8, true);

export async function openBundle(name) {
  const base = `${DATA_ROOT}${name}/`;
  const manifest = await getJSON(base + 'manifest.json', 'manifest');
  if (manifest.format !== 'hexmap-1') throw new Error(`${name}: format ${manifest.format}, not hexmap-1`);
  const bd = manifest.bounds; if (bd && !Array.isArray(bd)) manifest.bounds = [bd.xmin, bd.ymin, bd.xmax, bd.ymax];   // the pipeline writes an object
  const [cellBuf, clusters, families] = await Promise.all([
    getMaybeGz(base + 'cells.bin', 'cells'), getJSON(base + 'clusters.json', 'clusters'), getJSON(base + 'families.json', 'families'),
  ]);
  if (!cellBuf) throw new Error('cells.bin: not found');
  // cells: 20-byte records -> columns
  const n = cellBuf.byteLength / 20, dv = new DataView(cellBuf);
  const C = { n, q: new Int16Array(n), r: new Int16Array(n), cluster: new Uint16Array(n), count: new Uint16Array(n), rep: new Uint32Array(n),
    rgb: new Uint8Array(n * 4), info: new Uint8Array(n * 4), x: new Float64Array(n), y: new Float64Array(n) };
  for (let i = 0; i < n; i++) {
    const o = i * 20;
    const q = dv.getInt16(o, true), r = dv.getInt16(o + 2, true);
    C.q[i] = q; C.r[i] = r; C.cluster[i] = dv.getUint16(o + 4, true); C.count[i] = dv.getUint16(o + 6, true); C.rep[i] = dv.getUint32(o + 8, true);
    C.rgb[i * 4] = dv.getUint8(o + 12); C.rgb[i * 4 + 1] = dv.getUint8(o + 13); C.rgb[i * 4 + 2] = dv.getUint8(o + 14); C.rgb[i * 4 + 3] = dv.getUint8(o + 16); // a = arrival share
    C.info[i * 4] = dv.getUint8(o + 15); C.info[i * 4 + 1] = dv.getUint8(o + 17); C.info[i * 4 + 2] = dv.getUint8(o + 18);   // flags, collection, packing
    C.x[i] = hexX(q, r); C.y[i] = hexY(r);
  }
  let maxCount = 1; for (let i = 0; i < n; i++) maxCount = Math.max(maxCount, C.count[i]);
  const sorted = Float64Array.from(C.count).sort(); const p95 = sorted[Math.floor(0.95 * (n - 1))] || 1;
  // count on a log scale from 1 to the 99.5th percentile: a one-picture cell is 0, a full one 255
  const p995 = sorted[Math.floor(0.995 * (n - 1))] || 1, lt = Math.log(Math.max(2, p995));
  for (let i = 0; i < n; i++) C.info[i * 4 + 3] = Math.min(255, Math.round(255 * Math.log(Math.max(1, C.count[i])) / lt));
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (let i = 0; i < n; i++) { x0 = Math.min(x0, C.x[i]); x1 = Math.max(x1, C.x[i]); y0 = Math.min(y0, C.y[i]); y1 = Math.max(y1, C.y[i]); }
  C.land = [x0 - 2, y0 - 2, x1 + 2, y1 + 2];
  const byId = new Map(clusters.map(c => [c.id, c])), famById = new Map(families.map(f => [f.id, f]));
  for (const c of clusters) {           // box of each territory in map units
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = c.cell_start; i < c.cell_start + c.n_cells; i++) { x0 = Math.min(x0, C.x[i]); x1 = Math.max(x1, C.x[i]); y0 = Math.min(y0, C.y[i]); y1 = Math.max(y1, C.y[i]); }
    c.box = [x0 - 1, y0 - 1, x1 + 1, y1 + 1];
  }
  for (const f of families) {
    if (!f.bbox) { const cs = clusters.filter(c => c.family === f.id); f.bbox = [Math.min(...cs.map(c => c.box[0])), Math.min(...cs.map(c => c.box[1])), Math.max(...cs.map(c => c.box[2])), Math.max(...cs.map(c => c.box[3]))]; }
  }
  const collections = manifest.collections || [];
  const B = { name, base, manifest, cells: C, clusters, families, byId, famById, collections, p95, maxCount,
    hasArrivals: collections.some(c => c.kind && c.kind !== 'base'),
    newCluster: new Set(clusters.filter(c => c.state === 'new').map(c => c.id)),
    atlas: manifest.atlas || { block: 16, sizes: [32, 96], blocks: [] } };
  B.blockSet = new Set(B.atlas.blocks.map(([a, b]) => `${a}_${b}`));
  // continent preview levels (lod1..3): loaded after the first view
  B.lodMeta = (manifest.lod || []).slice().sort((a, b) => a.level - b.level);
  B.loadLods = () => Promise.all(B.lodMeta.map(async m => {
    const buf = await getMaybeGz(base + (m.file || `lod${m.level}.bin`), 'lod'); if (!buf) return null;
    const k = buf.byteLength / 20, d = new DataView(buf), g = { level: m.level, n: k, meta: m, index: new Map(), rgb: new Uint8Array(k * 3), count: new Uint16Array(k), Q: new Int16Array(k), R: new Int16Array(k) };
    for (let i = 0; i < k; i++) {
      const o = i * 20; g.index.set(`${d.getUint16(o + 4, true)}:${d.getInt16(o, true)}:${d.getInt16(o + 2, true)}`, i);
      g.Q[i] = d.getInt16(o, true); g.R[i] = d.getInt16(o + 2, true); g.count[i] = d.getUint16(o + 6, true); g.rgb[i * 3] = d.getUint8(o + 12); g.rgb[i * 3 + 1] = d.getUint8(o + 13); g.rgb[i * 3 + 2] = d.getUint8(o + 14);
    }
    return g;
  })).then(ls => (B.lods = ls.filter(Boolean)));
  /** a preview sheet: key is "bq_br" (pipeline: sheets by blocks of the coarse (Q, R)) or a sheet number (viewer synth) */
  B.fetchLodSheet = async (L, key, signal) => {
    const m = B.lodMeta.find(m => m.level === L) || {}, px = m.px || 96;
    const path = m.atlas ? m.atlas.replace('{px}', px).replace('{bq}_{br}', key).replace('{page}', key) : `atlas/${px}/L${L}/${key}.webp`;
    const buf = await getBuf(base + path, 'lodsheets', signal); if (!buf) return null;
    return createImageBitmap(new Blob([buf], { type: 'image/webp' }), { premultiplyAlpha: 'none', colorSpaceConversion: 'none' });
  };

  /** an atlas sheet as an ImageBitmap (null if the block does not exist) */
  B.fetchSheet = async (px, bq, br, signal) => {
    const buf = await getBuf(`${base}atlas/${px}/${bq}_${br}.webp`, `sheets${px}`, signal); if (!buf) return null;
    return createImageBitmap(new Blob([buf], { type: 'image/webp' }), { premultiplyAlpha: 'none', colorSpaceConversion: 'none' });
  };
  // members: paged u64 offsets
  const PAGE = 512, pages = new Map();
  const idxPage = p => {
    if (pages.has(p)) return pages.get(p);
    const from = p * PAGE, to = Math.min(n + 1, from + PAGE);
    const pr = getBuf(`${base}members.idx`, 'members', undefined, [from * 8, to * 8]).then(b => { const d = new DataView(b); return Array.from({ length: to - from }, (_, i) => u64(d, i)); });
    pr.catch(() => pages.delete(p)); pages.set(p, pr); return pr;
  };
  const off = async i => (await idxPage(Math.floor(i / PAGE)))[i % PAGE];
  /** pictures of cell i: { n, ref, coll, slot } */
  B.members = async (i, signal) => {
    const a = await off(i), b = await off(i + 1);
    const buf = await getBuf(`${base}members.bin`, 'members', signal, [a, b]);
    const m = buf.byteLength / 8, d = new DataView(buf), out = { n: m, ref: new Uint32Array(m), coll: new Uint8Array(m), slot: new Uint8Array(m) };
    for (let k = 0; k < m; k++) { out.ref[k] = d.getUint32(k * 8, true); out.coll[k] = d.getUint8(k * 8 + 4); out.slot[k] = d.getUint8(k * 8 + 5); }
    return out;
  };
  // thumbnails (as round 1)
  const stores = new Map((manifest.thumb_stores?.stores || []).map(s => [s.id, s]));
  const fill = (t, v) => t.replace(/\{(\w+)(?::0?(\d+)d)?\}/g, (_, k, w) => (w ? String(v[k]).padStart(+w, '0') : String(v[k])));
  B.refPlace = ref => {
    const s = stores.get(ref >>> 28); if (!s) return null;
    if (s.kind === 'sharded') { const v = { shard: (ref >>> 14) & 0x3FFF, row: ref & 0x3FFF }; return { blob: fill(s.blob, v), offsets: fill(s.offsets, v), row: v.row, px: s.px }; }
    return { blob: fill(s.blob, {}), offsets: fill(s.offsets, {}), row: ref & 0x0FFFFFFF, px: s.px };
  };
  B.fetchThumb = async (ref, signal) => {
    const p = B.refPlace(ref); if (!p) return null;
    const o = await getBuf(p.offsets, 'thumbs', signal, [p.row * 8, p.row * 8 + 16]);
    const d = new DataView(o), a = u64(d, 0), b = u64(d, 1); if (!(b > a)) return null;
    return new Blob([await getBuf(p.blob, 'thumbs', signal, [a, b])], { type: 'image/webp' });
  };
  return B;
}
