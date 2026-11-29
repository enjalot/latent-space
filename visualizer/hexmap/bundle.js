/** bundle: every byte the hexmap page fetches. Format hexmap-1 (studies/map2d/BRIEF-HEX.md, CONTRACT-CHANGES.md
 *  "hexmap-1", and the bundle's README.md, which is the final word). Sizes and names come from manifest.json.
 *  Loads at start: manifest, cells.bin (the whole far view), clusters, families. On demand: atlas sheets, a cell's
 *  members (members.idx / members.bin by range request), single thumbnails (offsets + blob by range request). */

import config from './config.js';
export const DATA_ROOT = config.dataRoot;
/** a URL named by a manifest: config.rewrite prefixes first; a relative path is read from the bundle's own folder */
/** a file named by a manifest: a URL string, or { shards: [{ url, bytes }] }; every URL resolved */
export const resolveFile = (f, base) => (typeof f === 'string' ? resolveData(f, base) : { ...f, shards: f.shards.map(s => ({ ...s, url: resolveData(s.url, base) })) });
export function resolveData(u, base) {
  for (const [from, to] of config.rewrite || []) if (u.startsWith(from)) return to + u.slice(from.length);
  return /^(\/|[a-z][a-z0-9+.-]*:)/i.test(u) ? u : base + u;
}
export const stats = { bytes: {}, requests: 0 };
const count = (kind, n) => { stats.bytes[kind] = (stats.bytes[kind] || 0) + n; stats.requests++; };
export const totalBytes = () => Object.values(stats.bytes).reduce((a, b) => a + b, 0);
export const SQ3 = Math.sqrt(3);
export const hexX = (q, r) => SQ3 * (q + r / 2), hexY = r => 1.5 * r;

/** fetch with a stall guard: a request with no answer in 10 s is abandoned and tried once more (seen in headless runs
 *  against the LAN server: an occasional request never completes and holds the view's data back) */
async function fetchGuarded(url, opts, signal) {
  for (let attempt = 0; ; attempt++) {
    const ctl = new AbortController(), t = setTimeout(() => ctl.abort('stall'), 10000);
    const onAbort = () => ctl.abort(signal.reason); signal?.addEventListener('abort', onAbort);
    try { const r = await fetch(url, { ...opts, signal: ctl.signal }); const buf = r.ok ? await r.arrayBuffer() : (r.body?.cancel().catch(() => {}), null); return { r, buf }; }
    catch (e) { if (ctl.signal.reason === 'stall' && attempt === 0 && !signal?.aborted) { stats.stalls = (stats.stalls || 0) + 1; continue; } if (signal?.aborted) throw new DOMException('aborted', 'AbortError'); throw e; }
    finally { clearTimeout(t); signal?.removeEventListener('abort', onAbort); }
  }
}
/** A file may be sharded: { shards: [{ url, bytes }, ...] } (each under 256 MB) stands for their concatenation.
 *  A range read is split at shard boundaries and the pieces joined, so callers address the logical file. */
async function getBuf(file, kind, signal, range) {
  if (typeof file !== 'string') {
    const sh = file.shards; if (!range) throw new Error('a sharded file is read by range');
    const parts = []; let at = 0;
    for (const s of sh) {
      const a = Math.max(range[0], at), z = Math.min(range[1], at + s.bytes);
      if (a < z) { const p = await getBuf1(s.url, kind, signal, [a - at, z - at]); if (!p) return null; parts.push(new Uint8Array(p)); }
      at += s.bytes; if (at >= range[1]) break;
    }
    if (parts.length === 1) return parts[0].buffer;
    const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0)); let o = 0; for (const p of parts) { out.set(p, o); o += p.length; }
    return out.buffer;
  }
  return getBuf1(file, kind, signal, range);
}
async function getBuf1(url, kind, signal, range) {
  const { r: res, buf: body } = await fetchGuarded(url, { headers: range ? { Range: `bytes=${range[0]}-${range[1] - 1}` } : undefined }, signal);
  // an unread body keeps the connection busy (HTTP/1.1, 6 per host): a few 404s for missing far tiles stalled every later fetch
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`${url.split('/').slice(-2).join('/')}: HTTP ${res.status}`);
  if (range && res.status !== 206) throw new Error(`${url}: range ignored`);
  const buf = body; count(kind, buf.byteLength);
  return buf;
}
/** a file, preferring the gzip copy beside it (the LAN server sends no Content-Encoding); 404 on both -> null */
async function getMaybeGz(url, kind) {
  if (typeof DecompressionStream !== 'undefined') {
    const r = await fetch(url + '.gz').catch(() => null);
    if (r && !r.ok) r.body?.cancel().catch(() => {});
    if (r && r.ok) {
      const buf = await r.arrayBuffer(); count(kind, buf.byteLength);
      return new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
    }
  }
  return getBuf(url, kind);
}
const getJSON = async (url, kind) => { const b = await getMaybeGz(url, kind); if (!b) throw new Error(`${url.split('/').pop()}: not found`); return JSON.parse(new TextDecoder().decode(b)); };
const u64 = (dv, i) => dv.getUint32(i * 8 + 4, true) * 4294967296 + dv.getUint32(i * 8, true);

function decodeAll(cellBuf) {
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
  const sorted = Float64Array.from(C.count).sort(); C.p95 = sorted[Math.floor(0.95 * (n - 1))] || 1; C.maxCount = maxCount;
  // count on a log scale from 1 to the 99.5th percentile: a one-picture cell is 0, a full one 255
  const p995 = sorted[Math.floor(0.995 * (n - 1))] || 1, lt = Math.log(Math.max(2, p995));
  for (let i = 0; i < n; i++) C.info[i * 4 + 3] = Math.min(255, Math.round(255 * Math.log(Math.max(1, C.count[i])) / lt));
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (let i = 0; i < n; i++) { x0 = Math.min(x0, C.x[i]); x1 = Math.max(x1, C.x[i]); y0 = Math.min(y0, C.y[i]); y1 = Math.max(y1, C.y[i]); }
  C.land = [x0 - 2, y0 - 2, x1 + 2, y1 + 2];
  return C;
}

/** one byte range of a baked file (absolute range in the file) */
export const fetchRange = (url, a, b, kind, signal) => (b > a ? getBuf(url, kind, signal, [a, b]) : Promise.resolve(new ArrayBuffer(0)));
/** a baked tile as an ImageBitmap (null if missing) */
export async function fetchBitmap(url, kind, signal) {
  const buf = await getBuf(url, kind, signal); if (!buf) return null;
  return createImageBitmap(new Blob([buf], { type: 'image/webp' }), { premultiplyAlpha: 'none', colorSpaceConversion: 'none' });
}
export const fetchMaybeGz = getMaybeGz;

const B0 = {};
export async function openBundle(name) {
  B0.recordAt = null; B0.recordFile = null; B0.find = null;
  const base = `${DATA_ROOT}${name}/`;
  const manifest = await getJSON(base + 'manifest.json', 'manifest');
  if (manifest.format !== 'hexmap-1') throw new Error(`${name}: format ${manifest.format}, not hexmap-1`);
  const bd = manifest.bounds; if (bd && !Array.isArray(bd)) manifest.bounds = [bd.xmin, bd.ymin, bd.xmax, bd.ymax];   // the pipeline writes an object
  const bk = manifest.baked;
  let C, clusters, families, fits = null, labels = null, blocks = null, locate = null;
  if (bk) {
    // baked: nothing about every cell is fetched up front; cells arrive by block. These sparse columns (indexed by the
    // cell's place in cells.bin) are filled as blocks load, so members, the book and region runs keep their indices.
    let startup = null;
    if (bk.startup) [startup, fits, labels, blocks, locate] = await Promise.all([
      getJSON(base + bk.startup, 'startup'), getJSON(base + 'baked/fits.json', 'fits'),
      getJSON(base + 'baked/labels.json', 'labels'), getJSON(base + 'baked/blocks.json', 'blocks'), getMaybeGz(base + 'baked/locate.bin', 'locate')]);
    else [clusters, families, fits, labels, blocks, locate] = await Promise.all([
      getJSON(base + 'clusters.json', 'clusters'), getJSON(base + 'families.json', 'families'), getJSON(base + 'baked/fits.json', 'fits'),
      getJSON(base + 'baked/labels.json', 'labels'), getJSON(base + 'baked/blocks.json', 'blocks'), getMaybeGz(base + 'baked/locate.bin', 'locate')]);
    if (startup) {      // baked-2: slim columns; names from the label table; full records (cell_start, name_overlap, ...) on demand
      const names = new Map(labels.labels.filter(l => l.kind === 'cluster').map(l => [l.id, l.text.join(' ')]));
      const centre = new Map(fits.clusters.map(c => [c.id, c.centre]));
      const STATE = ['base', 'joined', 'new'];
      clusters = Array.from({ length: startup.n_clusters }, (_, k) => ({ id: k, family: startup.family[k], n: startup.n[k], n_cells: startup.n_cells[k],
        state: STATE[startup.state[k]], collection: startup.collection[k], weak: startup.weak_name ? !!startup.weak_name[k] : undefined, name: names.get(k) || `region ${k}`, label: centre.get(k), rec: null }));
      families = startup.families; B0.find = startup.find || null;
      B0.recordAt = startup.record_offsets; B0.recordFile = base + 'baked/' + startup.record;
    }
    // normalise the pipeline's baked-1 files (CONTRACT-CHANGES.md "baked-1") into what the page reads
    const rng = ([o, l]) => [o, o + l];
    blocks = blocks.blocks.map(b => ({ id: b.id, bq: b.bq, br: b.br, bounds: b.bounds, n: b.n_cells, clusters: b.clusters, gz: b.gz ? { cells: rng(b.gz.cells), idx: rng(b.gz.idx), bc: rng(b.gz.borders_cluster), bf: rng(b.gz.borders_family) } : null,
      cells: rng(b.cells), idx: rng(b.idx), bc: rng(b.borders_cluster), bf: rng(b.borders_family), loc: b.locate[0] / 2 }));
    const fc = {}, ff = {}; let land = [Infinity, Infinity, -Infinity, -Infinity];
    for (const c of fits.clusters) { fc[c.id] = c.bbox; land = [Math.min(land[0], c.bbox[0]), Math.min(land[1], c.bbox[1]), Math.max(land[2], c.bbox[2]), Math.max(land[3], c.bbox[3])]; }
    for (const f of fits.families) ff[f.id] = f.bbox;
    fits = { clusters: fc, families: ff, land: [land[0] - 2, land[1] - 2, land[2] + 2, land[3] + 2], centres: Object.fromEntries(fits.clusters.map(c => [c.id, c.centre])) };
    const L = [], labelsVersion = labels.version || '';
    for (const l of labels.labels) for (const set of ['desktop', 'phone']) {
      const z = l.z?.[set]; if (!z) continue;
      L.push({ kind: l.kind, id: l.id, lines: l.text, x: l.anchor[0], y: l.anchor[1], w: l.box[0], h: l.box[1], z_min: z[0], z_max: z[1], set, anchors: l.anchors || null });
    }
    labels = L; bk.labelsVersion = labelsVersion;
    const H = bk.far.frame_half;
    bk.farGeom = { origin: [-H, -H], side: 2 * H, tile_px: bk.far.tile_px, levels: Array.from({ length: bk.far.levels }, (_, i) => i), addFormat: 'baked-1' };
    // count on the log scale needs a high percentile; baked-1 does not carry one (requested): p95 x 2.2, capped at the max
    const st = manifest.cells_per_picture_stats || {};
    bk.count_p995 = bk.far.meta?.count_p995 || bk.count_p995 || Math.min(st.max || 64, (st.p95 || 64) * 2.2);
    bk.labels4 = String(bk.version || '') >= 'baked-4' || labelsVersion >= 'baked-4';
    bk.farGeom.meta = !!bk.far.meta; bk.farGeom.meta3 = !!bk.meta3;
    const n = manifest.n_cells;
    C = { n, sparse: true, q: new Int16Array(n), r: new Int16Array(n), cluster: new Uint16Array(n), count: new Uint16Array(n),
      x: new Float32Array(n), y: new Float32Array(n), have: new Uint8Array(n), land: fits.land };
  } else {
    let cellBuf;
    [cellBuf, clusters, families] = await Promise.all([
      getMaybeGz(base + 'cells.bin', 'cells'), getJSON(base + 'clusters.json', 'clusters'), getJSON(base + 'families.json', 'families'),
    ]);
    if (!cellBuf) throw new Error('cells.bin: not found');
    C = decodeAll(cellBuf);
  }
  const byId = new Map(clusters.map(c => [c.id, c])), famById = new Map(families.map(f => [f.id, f]));
  if (bk) {
    for (const c of clusters) c.box = fits.clusters[c.id] || [0, 0, 1, 1];
    for (const f of families) f.bbox = fits.families[f.id] || f.bbox;
  } else {
    for (const c of clusters) {           // box of each territory in map units
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (let i = c.cell_start; i < c.cell_start + c.n_cells; i++) { x0 = Math.min(x0, C.x[i]); x1 = Math.max(x1, C.x[i]); y0 = Math.min(y0, C.y[i]); y1 = Math.max(y1, C.y[i]); }
      c.box = [x0 - 1, y0 - 1, x1 + 1, y1 + 1];
    }
    for (const f of families) {
      if (!f.bbox) { const cs = clusters.filter(c => c.family === f.id); f.bbox = [Math.min(...cs.map(c => c.box[0])), Math.min(...cs.map(c => c.box[1])), Math.max(...cs.map(c => c.box[2])), Math.max(...cs.map(c => c.box[3]))]; }
    }
  }
  const p95 = C.p95 || 1, maxCount = C.maxCount || 1;
  const collections = manifest.collections || [];
  const B = { name, base, manifest, cells: C, clusters, families, byId, famById, collections, p95, maxCount, baked: bk || null, fits, labels, blocks, locate,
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
    const from = p * PAGE, to = Math.min(C.n + 1, from + PAGE);
    const pr = getBuf(`${base}members.idx`, 'members', undefined, [from * 8, to * 8]).then(b => { const d = new DataView(b); return Array.from({ length: to - from }, (_, i) => u64(d, i)); });
    pr.catch(() => pages.delete(p)); pages.set(p, pr); return pr;
  };
  const off = async i => (await idxPage(Math.floor(i / PAGE)))[i % PAGE];
  /** pictures of cell i: { n, ref, coll, slot } */
  // members.bin may be sharded (manifest.files.members = { shards }); members.idx stays one small file
  const membersFile = resolveFile(manifest.files?.members || 'members.bin', base);
  B.memberStart = async i => (await off(i)) / 8;
  B.members = async (i, signal) => {
    const a = await off(i), b = await off(i + 1);
    const buf = await getBuf(membersFile, 'members', signal, [a, b]);
    const m = buf.byteLength / 8, d = new DataView(buf), out = { n: m, ref: new Uint32Array(m), coll: new Uint8Array(m), slot: new Uint8Array(m) };
    for (let k = 0; k < m; k++) { out.ref[k] = d.getUint32(k * 8, true); out.coll[k] = d.getUint8(k * 8 + 4); out.slot[k] = d.getUint8(k * 8 + 5); }
    return out;
  };
  /** one cell's record from cells.bin by range (for the book stepping into a block that is not loaded) */
  // per-picture information, format info-1 (manifest.baked.info, CONTRACT-CHANGES.md): 16 bytes per cell in
  // baked/info/cells.bin (u16 file, u16 reserved, u32 length, u64 offset), then one gzip member of files[file] holding
  // one JSON line per member of the cell. Files may live in the base bundle (absolute URL paths). A cell's records are
  // cached while its book is open, so stepping through pictures does not refetch.
  const I = manifest.baked?.info || null;
  B.info = I ? { collections: I.collections || {} } : null;
  const cellInfo = new Map();
  B.cellInfo = cell => {
    if (!I) return Promise.resolve(null);
    if (cellInfo.has(cell)) return cellInfo.get(cell);
    const p = (async () => {
      const ix = await getBuf(base + (I.cells || 'baked/info/cells.bin'), 'info', undefined, [cell * 16, cell * 16 + 16]); if (!ix) return null;
      const d = new DataView(ix), file = d.getUint16(0, true), len = d.getUint32(4, true), at = u64(d, 1);
      if (!len || !I.files?.[file]) return [];
      const gz = await getBuf(resolveFile(I.files[file], base), 'info', undefined, [at, at + len]); if (!gz) return null;
      const text = await new Response(new Blob([gz]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
      return text.split('\n').filter(Boolean).map(l => { try { return JSON.parse(l); } catch { return null; } });
    })().catch(e => { cellInfo.delete(cell); throw e; });
    cellInfo.set(cell, p); if (cellInfo.size > 8) cellInfo.delete(cellInfo.keys().next().value);
    return p;
  };
  B.fetchInfo = async (cell, k) => (await B.cellInfo(cell))?.[k] ?? null;
  /** a cluster's full record (baked-2: one gzip member each in clusters.rec.gzm), merged into B.byId's object once */
  B.find = B0.find || null;
  const recs = new Map(), recAt = B0.recordAt, recFile = B0.recordFile;
  B.record = id => {
    const c = byId.get(id); if (!c || !recAt) return Promise.resolve(c);
    if (c.rec) return Promise.resolve(c); if (recs.has(id)) return recs.get(id);
    const [o, l] = recAt[id], file = recFile;
    const p = getBuf(file, 'records', undefined, [o, o + l]).then(buf => new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).json())
      .then(r => { const { box, label, name, ...rest } = r; Object.assign(c, rest, { rec: true }); if (!c.name || c.name.startsWith('region ')) c.name = name || c.name; return c; })
      .catch(e => { recs.delete(id); throw e; });
    recs.set(id, p); return p;
  };
  B.cellRecord = async i => {
    const buf = await getBuf(`${base}cells.bin`, 'cells', undefined, [i * 20, i * 20 + 20]); const d = new DataView(buf);
    const q = d.getInt16(0, true), r = d.getInt16(2, true);
    if (C.sparse && !C.have[i]) { C.q[i] = q; C.r[i] = r; C.cluster[i] = d.getUint16(4, true); C.count[i] = d.getUint16(6, true); C.x[i] = hexX(q, r); C.y[i] = hexY(r); C.have[i] = 1; }
    return i;
  };
  // thumbnails (as round 1)
  const stores = new Map((manifest.thumb_stores?.stores || []).map(s => [s.id, { ...s, blob: resolveFile(s.blob, base), offsets: resolveFile(s.offsets, base) }]));
  const fill = (t, v) => t.replace(/\{(\w+)(?::0?(\d+)d)?\}/g, (_, k, w) => (w ? String(v[k]).padStart(+w, '0') : String(v[k])));
  B.refPlace = ref => {
    const s = stores.get(ref >>> 28); if (!s) return null;
    if (s.kind === 'sharded') { const v = { shard: (ref >>> 14) & 0x3FFF, row: ref & 0x3FFF }; return { blob: fill(s.blob, v), offsets: fill(s.offsets, v), row: v.row, px: s.px }; }
    const f = x => (typeof x === 'string' ? fill(x, {}) : x);      // single-blob stores may be sharded files
    return { blob: f(s.blob), offsets: f(s.offsets), row: ref & 0x0FFFFFFF, px: s.px };
  };
  B.fetchThumb = async (ref, signal) => {
    const p = B.refPlace(ref); if (!p) return null;
    const o = await getBuf(p.offsets, 'thumbs', signal, [p.row * 8, p.row * 8 + 16]);
    const d = new DataView(o), a = u64(d, 0), b = u64(d, 1); if (!(b > a)) return null;
    return new Blob([await getBuf(p.blob, 'thumbs', signal, [a, b])], { type: 'image/webp' });
  };
  return B;
}
