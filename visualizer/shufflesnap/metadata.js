// HexMap-compatible per-image metadata & cell-book loader via HTTP Range requests.
// Resolves (q, r) directly against the HexMap bundle's baked/blocks.json,
// baked/cells.blk.*, members.*, thumb_stores, and baked/info/ (info-1).

const INAT_ORIG = /^(https?:\/\/inaturalist-open-data\.s3\.amazonaws\.com\/photos\/\d+\/)original(\.[a-zA-Z0-9]+)$/;
const SQ3 = Math.sqrt(3);

const isHttpUrl = s => typeof s === 'string' && (s.startsWith('https://') || s.startsWith('http://'));

export function hexWorldPos(q, r) {
  return { x: SQ3 * (q + r / 2), y: 1.5 * r };
}

export function shortUrl(u) {
  try {
    const x = new URL(u);
    return x.hostname.replace(/^www\./, '') + (x.pathname.length > 1 ? x.pathname.slice(0, 28) + (x.pathname.length > 28 ? '…' : '') : '');
  } catch {
    return String(u).slice(0, 40);
  }
}

export function labelOf(rec) {
  if (!rec) return '';
  const t = rec.t || rec.title || rec.sn || rec.caption || '';
  const sn = rec.sn && rec.sn !== t ? rec.sn : '';
  return t ? (sn ? `${t} · ${sn}` : String(t)) : '';
}

export function imgUrlCandidates(rec, mode = 'viewer') {
  if (!rec) return [];
  const raw = isHttpUrl(rec.u) ? rec.u : isHttpUrl(rec.url) ? rec.url : isHttpUrl(rec.image_url) ? rec.image_url : '';
  if (!raw) return [];
  const out = [];
  const add = u => { if (u && !out.includes(u)) out.push(u); };
  const m = raw.match(INAT_ORIG);
  if (m) {
    if (mode === 'card') { add(`${m[1]}small${m[2]}`); add(`${m[1]}medium${m[2]}`); }
    else { add(`${m[1]}medium${m[2]}`); add(`${m[1]}large${m[2]}`); }
  }
  if (location.protocol === 'https:' && raw.startsWith('http://')) add('https://' + raw.slice(7));
  add(raw);
  return out;
}

const u64 = (dv, i) => dv.getUint32(i * 8 + 4, true) * 4294967296 + dv.getUint32(i * 8, true);

function resolveUrl(u, base, rewrite = []) {
  for (const [from, to] of rewrite) {
    if (u.startsWith(from)) {
      u = to + u.slice(from.length);
      break;
    }
  }
  if (/^(\/|[a-z][a-z0-9+.-]*:)/i.test(u)) return u;
  // Normalize relative segments like ../stores/... against base URL path without encoding {tpl} placeholders
  try {
    const resolved = new URL(u, new URL(base.endsWith('/') ? base : base + '/', location.origin));
    const raw = resolved.origin === location.origin ? (resolved.pathname + resolved.search) : resolved.href;
    const out = raw.replace(/%7B/gi, '{').replace(/%7D/gi, '}');
    for (const [from, to] of rewrite) {
      if (out.startsWith(from)) return to + out.slice(from.length);
    }
    return out;
  } catch {
    return `${base}/${u}`;
  }
}

const fillTpl = (t, v) => t.replace(/\{(\w+)(?::0?(\d+)d)?\}/g, (_, k, w) => (w ? String(v[k]).padStart(+w, '0') : String(v[k])));

async function gunzipBuf(buf) {
  return new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
}

async function fetchRangeBuf(url, start, end, signal) {
  const r = await fetch(url, { headers: { Range: `bytes=${start}-${end - 1}` }, signal });
  if (r.status === 404) { r.body?.cancel?.(); return null; }
  if (r.status !== 206) { r.body?.cancel?.(); throw new Error(`Expected 206 for ${url}, got ${r.status}`); }
  const range = r.headers.get('content-range');
  if (range && !range.startsWith(`bytes ${start}-${end-1}/`)) {
    await r.body?.cancel();
    throw Error('Incorrect metadata range');
  }
  const buf = await r.arrayBuffer();
  if (buf.byteLength !== end-start) throw Error('Truncated metadata range');
  return buf;
}

async function fetchShardedRange(file, base, start, end, signal, rewrite = []) {
  if (typeof file === 'string') {
    return fetchRangeBuf(resolveUrl(file, base, rewrite), start, end, signal);
  }
  const parts = [];
  let at = 0;
  for (const s of file.shards) {
    const a = Math.max(start, at);
    const z = Math.min(end, at + s.bytes);
    if (a < z) {
      const p = await fetchRangeBuf(resolveUrl(s.url, base, rewrite), a - at, z - at, signal);
      if (!p) return null;
      parts.push(new Uint8Array(p));
    }
    at += s.bytes;
    if (at >= end) break;
  }
  if (parts.length === 1) return parts[0].buffer;
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let o = 0;
  for (const p of parts) { out.set(p, o); o += p.length; }
  return out.buffer;
}

export function createMetadataClient(hexDataBase, rewrite = []) {
  const bundles = new Map();
  const blockCache = new Map();
  const shardOffsetsCache = new Map();
  const cellInfoCache = new Map();

  async function openBundleMeta(bundleName, customHexBase = null) {
    const root = customHexBase || hexDataBase;
    const cacheKey = `${root}/${bundleName}`;
    if (bundles.has(cacheKey)) return bundles.get(cacheKey);
    const p = (async () => {
      const base = `${root.replace(/\/$/, '')}/${bundleName}`;
      const [manifest, blocksJson] = await Promise.all([
        fetch(`${base}/manifest.json`).then(r => { if (!r.ok) throw new Error(`manifest ${r.status}`); return r.json(); }),
        fetch(`${base}/baked/blocks.json`).then(r => { if (!r.ok) throw new Error(`blocks ${r.status}`); return r.json(); }),
      ]);
      const blockSize = manifest.baked?.block || 64;
      const byKey = new Map();
      for (const b of blocksJson.blocks || []) {
        byKey.set(`${b.bq}_${b.br}`, b);
      }
      const stores = new Map();
      for (const s of manifest.thumb_stores?.stores || []) {
        stores.set(s.id, {
          ...s,
          blob: typeof s.blob === 'string' ? resolveUrl(s.blob, base, rewrite) : s.blob,
          offsets: typeof s.offsets === 'string' ? resolveUrl(s.offsets, base, rewrite) : s.offsets,
        });
      }
      return { base, manifest, blockSize, byKey, stores };
    })();
    p.catch(() => bundles.delete(cacheKey));
    bundles.set(cacheKey, p);
    return p;
  }

  function refPlace(bundle, ref) {
    if (ref === 0xFFFFFFFF) return null;
    const s = bundle.stores.get(ref >>> 28);
    if (!s) return null;
    if (s.kind === 'sharded') {
      const v = { shard: (ref >>> 14) & 0x3FFF, row: ref & 0x3FFF };
      if (s.shards != null && v.shard >= s.shards) return null;
      return {
        blob: typeof s.blob === 'string' ? fillTpl(s.blob, v) : s.blob,
        offsets: typeof s.offsets === 'string' ? fillTpl(s.offsets, v) : s.offsets,
        row: v.row,
        px: s.px || 256,
      };
    }
    return {
      blob: typeof s.blob === 'string' ? fillTpl(s.blob, {}) : s.blob,
      offsets: typeof s.offsets === 'string' ? fillTpl(s.offsets, {}) : s.offsets,
      row: ref & 0x0FFFFFFF,
      px: s.px || 256,
    };
  }

  async function fetchMemberThumb(bundle, ref, signal) {
    const place = refPlace(bundle, ref);
    if (!place) return null;
    const oBuf = await fetchRangeBuf(place.offsets, place.row * 8, place.row * 8 + 16, signal);
    if (!oBuf) return null;
    const dv = new DataView(oBuf);
    const a = u64(dv, 0);
    const b = u64(dv, 1);
    if (!(b > a)) return null;
    const imgBuf = await fetchRangeBuf(place.blob, a, b, signal);
    if (!imgBuf) return null;
    return new Blob([imgBuf], { type: 'image/webp' });
  }

  async function locateHexCell(bundle, q, r, signal) {
    const BS = bundle.blockSize;
    const bq = Math.floor(q / BS);
    const br = Math.floor(r / BS);
    const bKey = `${bundle.base}:${bq}_${br}`;
    let map = blockCache.get(bKey);
    if (!map) {
      const blk = bundle.byKey.get(`${bq}_${br}`);
      if (!blk) return null;
      let cellsBuf, idxBuf;
      if (blk.gz) {
        const [co, cl] = blk.gz.cells;
        const [io, il] = blk.gz.idx;
        const [cg, ig] = await Promise.all([
          fetchRangeBuf(`${bundle.base}/baked/cells.blk.gzm`, co, co + cl, signal),
          fetchRangeBuf(`${bundle.base}/baked/idx.blk.gzm`, io, io + il, signal),
        ]);
        [cellsBuf, idxBuf] = await Promise.all([gunzipBuf(cg), gunzipBuf(ig)]);
      } else {
        const [co, cl] = blk.cells;
        const [io, il] = blk.idx;
        [cellsBuf, idxBuf] = await Promise.all([
          fetchRangeBuf(`${bundle.base}/baked/cells.blk.bin`, co, co + cl, signal),
          fetchRangeBuf(`${bundle.base}/baked/cells.blk.idx`, io, io + il, signal),
        ]);
      }
      const dv = new DataView(cellsBuf);
      const orig = new Uint32Array(idxBuf);
      const n = cellsBuf.byteLength / 20;
      map = new Map();
      for (let i = 0; i < n; i++) {
        const o = i * 20;
        const cq = dv.getInt16(o, true);
        const cr = dv.getInt16(o + 2, true);
        const repRef = dv.getUint32(o + 8, true);
        map.set(`${cq},${cr}`, { cellIdx: orig[i], repRef });
      }
      blockCache.set(bKey, map);
      if (blockCache.size > 64) blockCache.delete(blockCache.keys().next().value);
    }
    return map.get(`${q},${r}`) || null;
  }

  async function resolveRowInShard(offsetsUrl, byteOffset, byteLength, signal) {
    let offs = shardOffsetsCache.get(offsetsUrl);
    if (!offs) {
      const r = await fetch(offsetsUrl, { signal });
      if (!r.ok) return -1;
      const buf = await r.arrayBuffer();
      const dv = new DataView(buf);
      const n = buf.byteLength / 8;
      offs = new Float64Array(n);
      for (let i = 0; i < n; i++) offs[i] = u64(dv, i);
      shardOffsetsCache.set(offsetsUrl, offs);
      if (shardOffsetsCache.size > 64) shardOffsetsCache.delete(shardOffsetsCache.keys().next().value);
    }
    let lo = 0, hi = offs.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (offs[mid] <= byteOffset) lo = mid + 1;
      else hi = mid;
    }
    const row = lo - 1;
    return row >= 0 && offs[row] === byteOffset && offs[row+1] === byteOffset+byteLength ? row : -1;
  }

  async function readCellMembers(bundle, cellIdx, signal) {
    const idxBuf = await fetchRangeBuf(`${bundle.base}/members.idx`, cellIdx * 8, cellIdx * 8 + 16, signal);
    if (!idxBuf) return { n: 0, ref: new Uint32Array(0), coll: new Uint8Array(0), slot: new Uint8Array(0) };
    const dv = new DataView(idxBuf);
    const mLo = u64(dv, 0);
    const mHi = u64(dv, 1);
    if (!(mHi > mLo)) return { n: 0, ref: new Uint32Array(0), coll: new Uint8Array(0), slot: new Uint8Array(0) };
    const membersFile = bundle.manifest.files?.members || 'members.bin';
    const mbuf = await fetchShardedRange(membersFile, bundle.base, mLo, mHi, signal, rewrite);
    if (!mbuf) return { n: 0, ref: new Uint32Array(0), coll: new Uint8Array(0), slot: new Uint8Array(0) };
    const mdv = new DataView(mbuf);
    const n = mbuf.byteLength / 8;
    const ref = new Uint32Array(n);
    const coll = new Uint8Array(n);
    const slot = new Uint8Array(n);
    for (let k = 0; k < n; k++) {
      ref[k] = mdv.getUint32(k * 8, true);
      coll[k] = mdv.getUint8(k * 8 + 4);
      slot[k] = mdv.getUint8(k * 8 + 5);
    }
    return { n, ref, coll, slot };
  }

  async function fetchCellInfoLines(bundle, cellIdx, signal) {
    const cKey = `${bundle.base}:${cellIdx}`;
    if (cellInfoCache.has(cKey)) return cellInfoCache.get(cKey);
    const I = bundle.manifest.baked?.info;
    if (!I) return null;
    const icBuf = await fetchRangeBuf(`${bundle.base}/${I.cells || 'baked/info/cells.bin'}`, cellIdx * 16, cellIdx * 16 + 16, signal);
    if (!icBuf) return null;
    const dv = new DataView(icBuf);
    const fileIdx = dv.getUint16(0, true);
    const len = dv.getUint32(4, true);
    const at = u64(dv, 1);
    if (!len || !I.files?.[fileIdx]) return [];
    const gz = await fetchShardedRange(I.files[fileIdx], bundle.base, at, at + len, signal, rewrite);
    if (!gz) return null;
    const plain = await gunzipBuf(gz);
    const lines = new TextDecoder().decode(plain).trimEnd().split('\n').map(l => {
      try { return JSON.parse(l); } catch { return null; }
    });
    cellInfoCache.set(cKey, lines);
    if (cellInfoCache.size > 64) cellInfoCache.delete(cellInfoCache.keys().next().value);
    return lines;
  }

  function collectionMetaOf(bundle, id = 0) {
    const coll = bundle.manifest.collections?.find(c => c.id === id) || null;
    const infoColls = bundle.manifest.baked?.info?.collections || {};
    const collMeta = (coll && infoColls[coll.key]) || Object.values(infoColls)[0] || null;
    return { coll, collMeta, fields: collMeta?.fields || [] };
  }

  /**
   * Resolve exact HexMap info-1 metadata for a single photo (MONET 104M full pyramid).
   */
  async function lookup({ bundleName, hexDataBase: customHexBase = null, q, r, thumbRef, isFullPhotos, signal }) {
    if (!bundleName) return null;
    const bundle = await openBundleMeta(bundleName, customHexBase);
    const loc = await locateHexCell(bundle, q, r, signal);
    if (!loc) return null;

    let targetRef = loc.repRef;
    if (isFullPhotos && !thumbRef?.store?.blob) return null;
    if (isFullPhotos) {
      const storeMeta = bundle.stores.get(thumbRef.store.id);
      const isSingle = storeMeta?.kind === 'single';
      const offsetsUrl = resolveUrl(
        thumbRef.store.blob
          .replace('{shard:04d}', String(thumbRef.shard).padStart(4, '0'))
          .replace(/\.blob$/, '.offsets.u64'),
        bundle.base,
        rewrite,
      );
      const row = await resolveRowInShard(offsetsUrl, thumbRef.byteOffset, thumbRef.byteLength, signal);
      if (row < 0 || (!isSingle && row >= 16384)) return null;
      targetRef = isSingle
        ? (((thumbRef.store.id << 28) | (row & 0x0FFFFFFF)) >>> 0)
        : (((thumbRef.store.id << 28) | (thumbRef.shard << 14) | row) >>> 0);
    }

    const [members, lines] = await Promise.all([
      readCellMembers(bundle, loc.cellIdx, signal),
      fetchCellInfoLines(bundle, loc.cellIdx, signal),
    ]);
    const k = members.ref.indexOf(targetRef);
    if (k < 0) return null;
    const rec = lines?.[k] ?? null;
    const { coll, collMeta, fields } = collectionMetaOf(bundle, members.coll[k]);
    return {
      rec,
      memberIndex: k,
      memberCount: members.n,
      collection: coll,
      collectionMeta: collMeta,
      fields,
    };
  }

  /**
   * Open a HexMap-style Cell Book for a cell-level map (TreeOfLife 233M, ReLAION 514M).
   * Returns all cell members (local thumbnails pinned first, then external URLs)
   * plus a non-blocking promise for the cell's info-1 records and a member thumbnail fetcher.
   */
  async function openCellBook({ bundleName, hexDataBase: customHexBase = null, q, r, signal }) {
    if (!bundleName) return null;
    const bundle = await openBundleMeta(bundleName, customHexBase);
    const loc = await locateHexCell(bundle, q, r, signal);
    if (!loc) return null;

    const recsPromise = fetchCellInfoLines(bundle, loc.cellIdx, signal).catch(() => null);
    const m = await readCellMembers(bundle, loc.cellIdx, signal);
    const hasLocalArr = new Uint8Array(m.n);
    let localCount = 0;
    for (let k = 0; k < m.n; k++) {
      if (refPlace(bundle, m.ref[k])) {
        hasLocalArr[k] = 1;
        localCount++;
      }
    }
    const ord = Array.from({ length: m.n }, (_, k) => k).sort(
      (a, b) => (hasLocalArr[b] - hasLocalArr[a]) || (m.slot[a] - m.slot[b]) || (a - b)
    );
    const items = ord.map(k => ({
      ref: m.ref[k],
      coll: m.coll[k],
      slot: m.slot[k],
      k,
      local: hasLocalArr[k] === 1,
    }));
    const { coll, collMeta, fields } = collectionMetaOf(bundle);
    return {
      cellIdx: loc.cellIdx,
      q,
      r,
      n: m.n,
      localCount,
      items,
      recsPromise,
      fetchThumb: (ref, sig) => fetchMemberThumb(bundle, ref, sig || signal),
      sourceFor: id => collectionMetaOf(bundle, id),
      collection: coll,
      collectionMeta: collMeta,
      fields,
    };
  }

  return { lookup, openCellBook };
}
