/** Cloudflare Worker: batch OpenAlex work_id -> [cell, q, r] locator backed by R2.
 *
 *  Accepts POST /locate with JSON { "bundle": "openalex125m", "ids": [4214947431, ...] } (up to 500 IDs).
 *  Reads baked/work_locate/index.json + blocks.u64 once per isolate (cached in memory), then issues parallel
 *  R2 range reads inside Cloudflare's network (~30-60 ms total, $0 egress).
 *
 *  Point the hexmap viewer at this Worker by setting `locateUrl: 'https://your-worker.workers.dev/locate'`
 *  in visualizer/hexmap/config.js (when omitted, the viewer falls back to direct HTTP Range fetches). */

const u64 = (dv, off) => dv.getUint32(off + 4, true) * 4294967296 + dv.getUint32(off, true);
const u40 = (dv, off) => dv.getUint32(off, true) + dv.getUint8(off + 4) * 4294967296;
const u24 = (dv, off) => dv.getUint8(off) | (dv.getUint8(off + 1) << 8) | (dv.getUint8(off + 2) << 16);

const metaCache = new Map();

function upperBoundLE(arr, target) {
  let lo = 0, hi = arr.length - 1, ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >>> 1;
    if (arr[mid] <= target) { ans = mid; lo = mid + 1; }
    else hi = mid - 1;
  }
  return ans;
}

function searchBlock(buf, recBytes, wid) {
  const dv = new DataView(buf);
  const n = Math.floor(buf.byteLength / recBytes);
  let lo = 0, hi = n - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >>> 1;
    const off = mid * recBytes;
    const w = u40(dv, off);
    if (w === wid) return [u24(dv, off + 5), dv.getInt16(off + 8, true), dv.getInt16(off + 10, true)];
    if (w < wid) lo = mid + 1;
    else hi = mid - 1;
  }
  return null;
}

async function loadMeta(env, prefix) {
  if (!metaCache.has(prefix)) {
    const idxObj = await env.HEXMAP_BUCKET.get(`${prefix}baked/work_locate/index.json`);
    if (!idxObj) throw new Error('work_locate/index.json not found in R2');
    const idx = await idxObj.json();
    const blkObj = await env.HEXMAP_BUCKET.get(`${prefix}${idx.blocks_file}`);
    if (!blkObj) throw new Error('work_locate/blocks.u64 not found in R2');
    const raw = await blkObj.arrayBuffer();
    const dv = new DataView(raw);
    const firstWids = new Float64Array(idx.n_blocks);
    for (let i = 0; i < idx.n_blocks; i++) firstWids[i] = u64(dv, i * 8);
    metaCache.set(prefix, { idx, firstWids });
  }
  return metaCache.get(prefix);
}

function corsHeaders(env, request) {
  const allowed = env.ALLOW_ORIGIN || '*';
  const origin = request.headers.get('Origin') || '';
  const allow = allowed === '*' ? '*' : (allowed.split(',').map(s => s.trim()).includes(origin) ? origin : allowed.split(',')[0].trim());
  return {
    'Access-Control-Allow-Origin': allow,
    'Access-Control-Allow-Methods': 'POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type',
    'Content-Type': 'application/json',
  };
}

export default {
  async fetch(request, env) {
    const headers = corsHeaders(env, request);
    if (request.method === 'OPTIONS') return new Response(null, { status: 204, headers });
    const url = new URL(request.url);
    if (url.pathname !== '/locate' || request.method !== 'POST') {
      return new Response(JSON.stringify({ error: 'POST /locate expected' }), { status: 404, headers });
    }
    try {
      const body = await request.json();
      const bundle = String(body.bundle || 'openalex125m').replace(/[^a-z0-9_-]/gi, '');
      const ids = [...new Set((body.ids || []).map(Number).filter(n => Number.isFinite(n) && n > 0))].slice(0, 500);
      const basePrefix = (env.R2_PREFIX || 'hexmap/').replace(/^\/+|\/+$/g, '');
      const prefix = basePrefix ? `${basePrefix}/${bundle}/` : `${bundle}/`;
      const { idx, firstWids } = await loadMeta(env, prefix);

      const byBlock = new Map();
      for (const wid of ids) {
        if (wid < idx.min_work_id || wid > idx.max_work_id) continue;
        const bi = upperBoundLE(firstWids, wid);
        if (bi < 0) continue;
        let list = byBlock.get(bi);
        if (!list) byBlock.set(bi, list = []);
        list.push(wid);
      }

      const found = {};
      await Promise.all([...byBlock.entries()].map(async ([bi, wids]) => {
        const sh = idx.shards.find(s => bi >= s.block_start && bi < s.block_start + s.blocks);
        if (!sh) return;
        const offset = (bi - sh.block_start) * idx.block_bytes;
        const length = Math.min(idx.block_bytes, sh.bytes - offset);
        const obj = await env.HEXMAP_BUCKET.get(`${prefix}${sh.file}`, { range: { offset, length } });
        if (!obj) return;
        const buf = await obj.arrayBuffer();
        for (const wid of wids) {
          const hit = searchBlock(buf, idx.record_bytes, wid);
          if (hit) found[String(wid)] = hit;
        }
      }));

      return new Response(JSON.stringify({ bundle, count: Object.keys(found).length, found }), { status: 200, headers });
    } catch (e) {
      return new Response(JSON.stringify({ error: e.message }), { status: 500, headers });
    }
  },
};
