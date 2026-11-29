// Decode benchmark, run in headless Chromium by bench-run.cjs. Results land in window.BENCH.
import { TextTiles, inflate } from './texttiles.js';
const DATA = '/hunt-lab/data/text/pack/'; const td = new TextDecoder(); const out = {};
const med = (a) => { const s = [...a].sort((x, y) => x - y); return s[s.length >> 1]; };
const p90 = (a) => { const s = [...a].sort((x, y) => x - y); return s[Math.floor(s.length * 0.9)]; };
out.userAgent = navigator.userAgent;
out.decompressionStream = {};
for (const f of ['gzip', 'deflate', 'deflate-raw', 'brotli', 'zstd']) { try { new DecompressionStream(f); out.decompressionStream[f] = true; } catch (e) { out.decompressionStream[f] = false; } }

// ---- decoders for each encoding (block -> array of strings)
function varint(u8, p) { let r = 0, s = 0, b; do { b = u8[p.i++]; r |= (b & 127) << s; s += 7; } while (b & 128); return r; }
const DEC = {
  nl: (u8) => td.decode(u8).split('\n'),
  off32: (u8, n) => { const dv = new DataView(u8.buffer, u8.byteOffset); const base = 4 * (n + 1); const s = td.decode(u8.subarray(base)); if (s.length === u8.length - base) { const o = []; for (let i = 0; i < n; i++) o.push(s.slice(dv.getUint32(4 * i, true), dv.getUint32(4 * i + 4, true))); return o; } const o = []; for (let i = 0; i < n; i++) o.push(td.decode(u8.subarray(base + dv.getUint32(4 * i, true), base + dv.getUint32(4 * i + 4, true)))); return o; },
  lenprefix: (u8) => { const o = []; const p = { i: 0 }; while (p.i < u8.length) { const l = varint(u8, p); o.push(td.decode(u8.subarray(p.i, p.i + l))); p.i += l; } return o; },
  front: (u8) => { const o = []; const p = { i: 0 }; let prev = new Uint8Array(0); while (p.i < u8.length) { const k = varint(u8, p), l = varint(u8, p); const cur = new Uint8Array(k + l); cur.set(prev.subarray(0, k)); cur.set(u8.subarray(p.i, p.i + l), k); p.i += l; o.push(td.decode(cur)); prev = cur; } return o; },
  tile_dict: (u8) => { const p = { i: 0 }; const nw = varint(u8, p); let e = p.i, c = 0; while (c < nw) { if (u8[e++] === 10) c++; } const words = td.decode(u8.subarray(p.i, e - 1)).split('\n'); p.i = e; const o = []; let cur = []; while (p.i < u8.length) { const id = varint(u8, p); if (id === 0) { o.push(cur.join(' ')); cur = []; } else cur.push(words[id - 1]); } return o; },
  global_ids: (u8, n, vocab) => { const o = []; let cur = []; let i = 0; while (i < u8.length) { const id = u8[i] | (u8[i + 1] << 8); i += 2; if (id === 0) { o.push(cur.join(' ')); cur = []; } else if (id === 65535) { const l = u8[i++]; cur.push(td.decode(u8.subarray(i, i + l))); i += l; } else cur.push(vocab[id - 1]); } return o; },
};
async function pack(name) { const b = await (await fetch(DATA + 'exp/bench/' + name)).arrayBuffer(); const dv = new DataView(b); const n = dv.getUint32(0, true); const blocks = []; for (let i = 0; i < n; i++) blocks.push(new Uint8Array(b, dv.getUint32(4 + 4 * i, true), dv.getUint32(8 + 4 * i, true) - dv.getUint32(4 + 4 * i, true))); return blocks; }
const meta = await (await fetch(DATA + 'exp/bench/meta.json')).json(); const vocab = (await (await fetch(DATA + 'exp/bench/vocab.txt')).text()).split('\n');
const ref = (await pack('nl.bin')).map((b) => DEC.nl(b)); out.encodings = {}; out.titles = meta.titles; out.cells = meta.cells;
for (const enc of Object.keys(DEC)) {
  const raw = await pack(enc + '.bin'), df = await pack(enc + '.df.bin'); let ok = true; const tParse = [], tInfl = [];
  for (let rep = 0; rep < 5; rep++) {
    let t0 = performance.now(); let res; for (let i = 0; i < raw.length; i++) { res = DEC[enc](raw[i], ref[i].length, vocab); if (rep === 0) { const a = enc === 'front' ? [...ref[i]].sort((x, y) => (x < y ? -1 : x > y ? 1 : 0)) : ref[i]; if (enc !== 'front' && (res.length !== a.length || res[0] !== a[0] || res[res.length - 1] !== a[a.length - 1])) ok = false; if (enc === 'front' && res.length !== a.length) ok = false; } }
    tParse.push(performance.now() - t0);
    t0 = performance.now(); for (let i = 0; i < df.length; i++) await inflate(df[i]); tInfl.push(performance.now() - t0);
  }
  out.encodings[enc] = { ok, raw: meta.enc[enc].raw, deflate: meta.enc[enc].deflate, parse_ms_per_1000_titles: med(tParse) / meta.titles * 1000, inflate_ms_per_1000_titles: med(tInfl) / meta.titles * 1000, inflate_ms_per_block: med(tInfl) / meta.cells, parse_ms_per_block: med(tParse) / meta.cells };
}
// inflate in parallel (how a container's 14 preview blocks are decoded)
{ const df = await pack('nl.df.bin'); const t0 = performance.now(); await Promise.all(df.map((b) => inflate(b))); out.inflate_parallel_ms_per_block = (performance.now() - t0) / df.length; }

// ---- a flight through the real tiles with the loader
async function flight(world, opts) {
  const tt = new TextTiles(DATA + 'tiles/' + world + '/', opts); const t0 = performance.now(); const steps = []; const mark = (name) => steps.push({ step: name, requests: tt.stats.requests, bytes: tt.stats.bytes, ms: performance.now() - t0 });
  const man = await tt.open(); mark('before flight: manifest'); const top = man.tops.pv.findIndex((v, i) => v != null && (i >= (opts.startTop || 0)));
  const c = await tt.container(top); mark('enter: cell table'); const subs = [0, 1, 2].filter((s) => s < c.preview.length); const pv = await Promise.all(subs.map((s) => tt.previews(top, s))); mark('look: previews of 3 sub-containers');
  if (opts.previews === 'whole') { await tt.allPreviews(top); mark('all previews of the container'); }
  const look = []; for (const s of subs) for (let i = c.subStart[s]; i < Math.min(c.subStart[s] + 10, c.subStart[s + 1]); i++) look.push(i);
  const peek = [look[0], look[3], look[11 % look.length], look[17 % look.length], look[25 % look.length]]; const lists = []; for (const p of peek) lists.push(await tt.titles(top, p)); mark('peek 5 cells');
  const recs = [await tt.record(top, peek[0], 0), await tt.record(top, peek[0], 5 % lists[0].n), await tt.record(top, peek[1], 1 % lists[1].n)]; mark('open 3 items');
  return { world, opts, top, cells: c.n, steps, decodeMs: tt.stats.decodeMs, sample: { cell: c.name[look[0]], preview: pv[0][0], title: lists[0].title ? lists[0].title[0] : lists[0].title, record: recs[0] }, log: tt.stats.log.map((e) => ({ what: e.what, bytes: e.bytes, ms: Math.round(e.ms * 10) / 10 })) };
}
out.flights = [];
for (const world of (new URLSearchParams(location.search).get('worlds') || 'openalex-interim').split(',')) for (const previews of ['whole', 'range']) { try { out.flights.push(await flight(world, { previews })); } catch (e) { out.flights.push({ world, previews, error: String(e) }); } }
window.BENCH = out; document.getElementById('o').textContent = JSON.stringify(out, null, 1);
