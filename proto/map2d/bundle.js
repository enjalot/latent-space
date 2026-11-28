/** bundle: every byte the map2d viewer fetches. Format map2d-1 (studies/map2d/BRIEF.md, CONTRACT-CHANGES.md, and the
 *  bundle's own README.md, which is the final word). Sizes, depths, stores and names come from manifest.json.
 *  Owns: manifest, clusters, overview, tiles (.webp + .bin), leaf rows (leaves.start.u64 / leaves.idx / leaves.bin by
 *  range request) and single thumbnails (offsets + blob by range request). Counts bytes by kind in `stats`. */

export const DATA_ROOT = '/hunt-lab/data/map2d/';
export const stats = { bytes: {}, requests: 0, aborted: 0, t0: performance.now(), log: [] };
const count = (kind, n) => { stats.bytes[kind] = (stats.bytes[kind] || 0) + n; stats.requests++; };
export const totalBytes = () => Object.values(stats.bytes).reduce((a, b) => a + b, 0);

async function getBuf(url, kind, signal, range) {
  const res = await fetch(url, { signal, headers: range ? { Range: `bytes=${range[0]}-${range[1] - 1}` } : undefined });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`${url.split('/').slice(-2).join('/')}: HTTP ${res.status}`);
  if (range && res.status !== 206) throw new Error(`${url}: range ignored`);
  const buf = await res.arrayBuffer(); count(kind, buf.byteLength);
  return { buf, total: range ? Number((res.headers.get('content-range') || '').split('/')[1]) : buf.byteLength };
}
/** JSON, preferring a gzip copy beside it (the LAN server sends no Content-Encoding) */
async function getJSON(url, kind) {
  if (typeof DecompressionStream !== 'undefined') {
    const r = await fetch(url + '.gz').catch(() => null);
    if (r && r.ok) {
      const buf = await r.arrayBuffer(); count(kind, buf.byteLength);
      return new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).json();
    }
  }
  const r = await getBuf(url, kind);
  if (!r) throw new Error(`${url.split('/').slice(-2).join('/')}: not found`);
  return JSON.parse(new TextDecoder().decode(r.buf));
}

/** Morton code at depth d (x in the even bits, y in the odd bits), as a Number (d <= 26 keeps it exact) */
export function morton(x, y, d) {
  let m = 0, p = 1;
  for (let b = 0; b < d; b++) { m += (((x >>> b) & 1) + 2 * ((y >>> b) & 1)) * p; p *= 4; }
  return m;
}
const u64 = (dv, i) => dv.getUint32(i * 8 + 4, true) * 4294967296 + dv.getUint32(i * 8, true);

const PAGE = 1024;   // entries per range request into leaves.start.u64 / leaves.idx (8 KB)

export async function openBundle(name) {
  const base = `${DATA_ROOT}${name}/`;
  const manifest = await getJSON(base + 'manifest.json', 'manifest');
  if (manifest.format !== 'map2d-1') throw new Error(`${name}: format ${manifest.format}, not map2d-1`);
  const D = manifest.max_depth, tileMax = D - Math.log2(manifest.tile_cells || 8);
  const collections = manifest.collections || [];
  const nLeaves = manifest.leaves?.leaves ?? manifest.levels.reduce((a, l) => a + (l.leaves || 0), 0);
  // clusters (outlines, names; ~580 KB gzipped at 2,014 clusters) load beside the first tiles, not before them
  const B = {
    name, base, manifest, clusters: [], byId: new Map(), collections, D, tileMax, nLeaves,
    tilePx: manifest.tile_px || (manifest.tile_cells || 8) * (manifest.thumb_px || 64),
    cells: manifest.tile_cells || 8,
    hasArrivals: collections.some(c => c.kind && c.kind !== 'base'),
    newCluster: new Uint8Array(65536),
  };
  B.clustersReady = getJSON(base + 'clusters.json', 'clusters').then(clusters => {
    for (const c of clusters) {         // area and box, for label choice and fly-to
      let a = 0, x0 = 1, y0 = 1, x1 = 0, y1 = 0; const P = c.polygon || [];
      for (let i = 0; i < P.length; i++) {
        const [x, y] = P[i], [u, v] = P[(i + 1) % P.length]; a += x * v - u * y;
        x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
      }
      c.area = Math.abs(a) / 2; c.box = P.length ? [x0, y0, x1, y1] : [c.cx, c.cy, c.cx, c.cy];
      if (c.state === 'new') B.newCluster[c.id] = 1;
    }
    B.clusters = clusters; B.byId = new Map(clusters.map(c => [c.id, c]));
    return clusters;
  });
  B.overviewUrl = base + 'overview.webp';
  B.fetchOverview = async () => { const r = await getBuf(B.overviewUrl, 'overview'); return r && createImageBitmap(new Blob([r.buf], { type: 'image/webp' }), { premultiplyAlpha: 'none', colorSpaceConversion: 'none' }); };

  /** tile (z,x,y): { bitmap, recs } or null when the tile does not exist */
  B.fetchTile = async (z, x, y, signal) => {
    const u = `${base}tiles/${z}/${x}/${y}`;
    const [img, bin] = await Promise.all([getBuf(u + '.webp', 'tiles', signal), getBuf(u + '.bin', 'tiles', signal)]);
    if (!img || !bin) return null;
    const bitmap = await createImageBitmap(new Blob([img.buf], { type: 'image/webp' }), { premultiplyAlpha: 'none', colorSpaceConversion: 'none' });
    return { bitmap, recs: parseRecs(bin.buf) };
  };
  B.fetchRecs = async (z, x, y, signal) => {
    const bin = await getBuf(`${base}tiles/${z}/${x}/${y}.bin`, 'tiles', signal);
    return bin && parseRecs(bin.buf);
  };

  // ---- leaves: paged binary search on leaves.start.u64 (strictly increasing, morton << 2*(D - depth)) -------------
  const pages = { start: new Map(), idx: new Map() };
  const page = (file, p, signal) => {
    const m = pages[file]; if (m.has(p)) return m.get(p);
    const n = file === 'idx' ? nLeaves + 1 : nLeaves;
    const from = p * PAGE, to = Math.min(n, from + PAGE);
    const pr = getBuf(`${base}leaves.${file === 'idx' ? 'idx' : 'start.u64'}`, 'leaves', undefined, [from * 8, to * 8])
      .then(r => { const dv = new DataView(r.buf); return Array.from({ length: to - from }, (_, i) => u64(dv, i)); })
      .catch(e => { m.delete(p); throw e; });
    m.set(p, pr); return pr;
  };
  const entry = async (file, i) => (await page(file, Math.floor(i / PAGE)))[i % PAGE];
  /** first leaf index whose start >= key (nLeaves if none) */
  B.lowerBound = async key => {
    const nP = Math.ceil(nLeaves / PAGE); let lo = 0, hi = nP - 1, p = -1;
    while (lo <= hi) {          // last page whose first start <= key
      const mid = (lo + hi) >> 1; const pg = await page('start', mid);
      if (pg[0] <= key) { p = mid; lo = mid + 1; } else hi = mid - 1;
    }
    if (p < 0) return 0;
    const pg = await page('start', p); let a = 0, b = pg.length;
    while (a < b) { const m = (a + b) >> 1; if (pg[m] < key) a = m + 1; else b = m; }
    return p * PAGE + a;
  };
  /** leaves under cell (d,x,y): [first, end) */
  B.leafSpan = async (d, x, y) => {
    const sh = 2 * (D - d), k0 = morton(x, y, d) * 2 ** sh, k1 = k0 + 2 ** sh;
    return [await B.lowerBound(k0), await B.lowerBound(k1)];
  };
  /** rows of leaves [i, j), at most `cap` rows: { ref, x, y, coll, cluster (typed arrays), n, leafAt (row offsets per leaf) } */
  B.leafRows = async (i, j, signal, cap = Infinity) => {
    if (j <= i) return { n: 0, ref: new Uint32Array(0), x: new Uint16Array(0), y: new Uint16Array(0), coll: new Uint8Array(0), cluster: new Uint16Array(0), leafAt: [0] };
    const offs = []; for (let k = i; k <= j; k++) offs.push(await entry('idx', k));
    let end = offs[offs.length - 1]; if ((end - offs[0]) / 12 > cap) end = offs[0] + cap * 12;
    const r = await getBuf(`${base}leaves.bin`, 'leaves', signal, [offs[0], end]);
    const n = r.buf.byteLength / 12, dv = new DataView(r.buf);
    const out = { n, ref: new Uint32Array(n), x: new Uint16Array(n), y: new Uint16Array(n), coll: new Uint8Array(n), cluster: new Uint16Array(n), leafAt: offs.map(o => Math.min(n, (o - offs[0]) / 12)) };
    for (let k = 0; k < n; k++) {
      const o = k * 12; out.ref[k] = dv.getUint32(o, true); out.x[k] = dv.getUint16(o + 4, true); out.y[k] = dv.getUint16(o + 6, true);
      out.coll[k] = dv.getUint8(o + 8); out.cluster[k] = dv.getUint16(o + 10, true);
    }
    return out;
  };

  // ---- thumbnails --------------------------------------------------------------------------------------------
  const stores = new Map((manifest.thumb_stores?.stores || []).map(s => [s.id, s]));
  const fill = (t, v) => t.replace(/\{(\w+)(?::0?(\d+)d)?\}/g, (_, k, w) => (w ? String(v[k]).padStart(+w, '0') : String(v[k])));
  /** where a ref's bytes live: { blob, offsets, row } */
  B.refPlace = ref => {
    const s = stores.get(ref >>> 28); if (!s) return null;
    if (s.kind === 'sharded') { const v = { shard: (ref >>> 14) & 0x3FFF, row: ref & 0x3FFF }; return { blob: fill(s.blob, v), offsets: fill(s.offsets, v), row: v.row, px: s.px }; }
    return { blob: fill(s.blob, {}), offsets: fill(s.offsets, {}), row: ref & 0x0FFFFFFF, px: s.px };
  };
  /** one thumbnail as a Blob (two range requests: 16 bytes of offsets, then the image); null if the store has none */
  B.fetchThumb = async (ref, signal) => {
    const p = B.refPlace(ref); if (!p) return null;
    const o = await getBuf(p.offsets, 'thumbs', signal, [p.row * 8, p.row * 8 + 16]);
    const dv = new DataView(o.buf), a = u64(dv, 0), b = u64(dv, 1);
    if (!(b > a)) return null;
    const r = await getBuf(p.blob, 'thumbs', signal, [a, b]);
    return new Blob([r.buf], { type: 'image/webp' });
  };
  return B;
}

/** 24-byte tile records (README): u8 depth, u8 flags, u16 cluster, u32 x, u32 y, u32 count, u32 rep_ref, u8 coll, u8 arrival share, u16 res */
export function parseRecs(buf) {
  const n = buf.byteLength / 24, dv = new DataView(buf), out = new Array(n);
  for (let i = 0; i < n; i++) {
    const o = i * 24;
    out[i] = { d: dv.getUint8(o), flags: dv.getUint8(o + 1), cluster: dv.getUint16(o + 2, true), x: dv.getUint32(o + 4, true), y: dv.getUint32(o + 8, true),
      n: dv.getUint32(o + 12, true), ref: dv.getUint32(o + 16, true), coll: dv.getUint8(o + 20), share: dv.getUint8(o + 21) };
  }
  return out;
}
