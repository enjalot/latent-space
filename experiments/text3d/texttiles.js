/** texttiles.js: loader for `texttiles-1` worlds (builder: pipeline/textpack/build.py, format: README.md beside this file).
 *  No dependencies. Needs fetch with Range and DecompressionStream('deflate-raw') (Chrome 103+, Safari 16.4+, Firefox 113+).
 *
 *    const tt = new TextTiles('/hunt-lab/data/text/pack/tiles/openalex-interim/');
 *    const man = await tt.open();                      // before flight: names + icons of containers and sub-containers
 *    const box = await tt.container(top);              // entering: every cell's name, icon, size (+ preview lines, see `previews`)
 *    const lines = await tt.previews(top, subIndex);   // approaching: up to 3 short titles per cell of one sub-container
 *    const list = await tt.titles(top, cellIndex);     // peeking: the cell's items
 *    const rec = await tt.record(top, cellIndex, i);   // opening: the full record
 *    const { top, cell } = await tt.locate(subId, leafIndex);   // from a world bundle's ids (clusters/<sub>.json leaves[leafIndex])
 *
 *  Every call is cached (byte-capped, least recently used first out) and de-duplicated while in flight.
 *  `tt.stats` counts requests and bytes on the wire; `tt.onfetch(entry)` is called per request.
 *  opts.previews: 'whole' (default, web tier: the container's preview pack in one request) or 'range' (phone tier:
 *  cell table first, each sub-container's preview lines by range when asked for). */
const td = new TextDecoder();

export async function inflate(bytes) {
  const s = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
  return new Response(s).arrayBuffer();
}
const lines = (buf, off) => { const s = td.decode(new Uint8Array(buf, off)); return s.length ? s.split('\n') : []; };

export class TextTiles {
  constructor(base, opts = {}) {
    this.base = base.endsWith('/') ? base : base + '/';
    this.opts = Object.assign({ previews: 'whole', cacheBytes: 24e6, gzManifest: true }, opts);
    this.stats = { requests: 0, bytes: 0, decodeMs: 0, log: [] };
    this.cache = new Map(); this.cacheSize = 0; this.pending = new Map(); this.onfetch = null; this.manifest = null; this._labels = null;
  }

  // ---- transport
  async _get(path, a, b, what) {
    const t0 = performance.now(); const ranged = a != null;
    const res = await fetch(this.base + path, ranged ? { headers: { Range: `bytes=${a}-${b - 1}` } } : undefined);
    if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
    let buf = await res.arrayBuffer();
    if (ranged && res.status === 200) buf = buf.slice(a, b);   // a server that ignores Range sent the whole file
    const e = { what, path, range: ranged ? [a, b] : null, bytes: res.status === 200 && ranged ? buf.byteLength + a : buf.byteLength, ms: performance.now() - t0 };
    this.stats.requests++; this.stats.bytes += e.bytes; this.stats.log.push(e); if (this.stats.log.length > 500) this.stats.log.shift();
    if (this.onfetch) this.onfetch(e);
    return buf;
  }
  async _inflate(bytes) { const t0 = performance.now(); const out = await inflate(bytes); this.stats.decodeMs += performance.now() - t0; return out; }
  /** cached, single-flight */
  _memo(key, size, make) {
    if (this.cache.has(key)) { const v = this.cache.get(key); this.cache.delete(key); this.cache.set(key, v); return Promise.resolve(v.value); }
    if (this.pending.has(key)) return this.pending.get(key);
    const p = make().then((value) => {
      const bytes = size(value); this.cache.set(key, { value, bytes }); this.cacheSize += bytes; this.pending.delete(key);
      for (const [k, v] of this.cache) { if (this.cacheSize <= this.opts.cacheBytes) break; if (k === key || v.pin) continue; this.cache.delete(k); this.cacheSize -= v.bytes; }
      return value;
    }, (err) => { this.pending.delete(key); throw err; });
    this.pending.set(key, p); return p;
  }
  async _json(name) {
    if (this.opts.gzManifest && typeof DecompressionStream !== 'undefined') {
      const buf = await this._get(name + '.gz', null, null, name);
      return new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).json();
    }
    return JSON.parse(td.decode(await this._get(name, null, null, name)));
  }

  // ---- level 1: before flight
  async open() { if (!this.manifest) this.manifest = await this._json('manifest.json'); return this.manifest; }
  labels() { return this._labels || (this._labels = this._json('labels.json')); }

  // ---- level 2: a container's cells
  container(top) {
    return this._memo(`c${top}`, (v) => v.bytes, async () => {
      const m = await this.open(); const T = m.tops; if (T.pv[top] == null) throw new Error(`container ${top} is not built in this world`);
      const whole = this.opts.previews === 'whole';
      const buf = await this._get(`c/${top}.pv`, whole ? null : 0, whole ? null : T.head[top], 'cells');
      const dv = new DataView(buf); if (dv.getUint32(0, true) !== 0x31505854) throw new Error('not a TXP1 pack');
      const nb = dv.getUint32(4, true); const offs = new Uint32Array(buf.slice(8, 8 + 4 * (nb + 1)));
      const t = await this._inflate(new Uint8Array(buf, offs[0], offs[1] - offs[0])); const n = new DataView(t).getUint32(0, true);
      let o = 4; const ttLen = new Uint32Array(t, o, n); o += 4 * n; const rcLen = new Uint32Array(t, o, n); o += 4 * n;
      const count = new Uint16Array(t, o, n); o += 2 * n; const icon = new Uint16Array(t, o, n); o += 2 * n; const sub = new Uint16Array(t, o, n); o += 2 * n;
      const name = lines(t, o); const ttOff = new Float64Array(n + 1), rcOff = new Float64Array(n + 1), subStart = [0];
      for (let i = 0; i < n; i++) { ttOff[i + 1] = ttOff[i] + ttLen[i]; rcOff[i + 1] = rcOff[i] + rcLen[i]; if (i && sub[i] !== sub[i - 1]) subStart.push(i); }
      subStart.push(n);
      return { top, n, name, icon, count, sub, subStart, ttOff, rcOff, offs, pack: whole ? buf : null, preview: new Array(subStart.length - 1), bytes: buf.byteLength + t.byteLength,
        subId: (s) => m.tops.sub_start[top] + s };
    });
  }

  /** preview lines of the cells of the s-th sub-container of `top`: array (one per cell, in cell order) of arrays of strings */
  async previews(top, s) {
    const c = await this.container(top); if (c.preview[s]) return c.preview[s];
    return c.preview[s] = (async () => {
      const a = c.offs[s + 1], b = c.offs[s + 2];
      const raw = c.pack ? new Uint8Array(c.pack, a, b - a) : new Uint8Array(await this._get(`c/${top}.pv`, a, b, 'previews'));
      const t = await this._inflate(raw); const nc = c.subStart[s + 1] - c.subStart[s]; const k = new Uint8Array(t, 0, nc); const all = lines(t, nc); const out = []; let p = 0;
      for (let i = 0; i < nc; i++) { out.push(all.slice(p, p + k[i])); p += k[i]; }
      return out;
    })();
  }
  /** all preview lines of a container, indexed by cell */
  async allPreviews(top) {
    const c = await this.container(top); const parts = await Promise.all(c.preview.map((_, s) => this.previews(top, s))); return parts.flat();
  }

  /** A world bundle names a cell as (sub-container id, leaf index inside it). Returns { top, cell } for the calls below. */
  async locate(sub, leaf) {
    const m = await this.open(); const ss = m.tops.sub_start; let top = 0, hi = ss.length - 2;
    while (top < hi) { const mid = (top + hi + 1) >> 1; if (ss[mid] <= sub) top = mid; else hi = mid - 1; }
    const c = await this.container(top); return { top, cell: c.subStart[sub - ss[top]] + leaf };
  }

  // ---- level 3: a cell's items
  titles(top, cell) {
    return this._memo(`t${top}.${cell}`, (v) => v.bytes, async () => {
      const c = await this.container(top); const m = this.manifest;
      const t = await this._inflate(await this._get(`c/${top}.tt`, c.ttOff[cell], c.ttOff[cell + 1], 'titles')); const dv = new DataView(t); const n = dv.getUint16(0, true), k = dv.getUint16(2, true); let o = 4;
      if (m.kind === 'passages') {
        const row = new Uint32Array(t, o, n); o += 4 * n; const chunk = new Uint16Array(t, o, n); o += 2 * n; const s = lines(t, o);
        return { kind: 'passages', n, chunk, row, snippet: s.slice(n), title: (i) => s[i], bytes: t.byteLength * 3 };
      }
      const pal = new Uint16Array(t, o, k); o += 2 * k; const ix = k <= 256 ? new Uint8Array(t, o, n) : new Uint16Array(t.slice(o, o + 2 * n)); o += (k <= 256 ? 1 : 2) * n;
      const y = new Uint8Array(t, o, n); o += n; const title = lines(t, o);
      return { kind: 'titles', n, title, topic: (i) => pal[ix[i]], year: (i) => (y[i] ? 1850 + y[i] : null), bytes: t.byteLength * 3 };
    });
  }

  // ---- level 4: one item
  async record(top, cell, i) {
    const list = await this.titles(top, cell); const L = await this.labels();
    if (list.kind === 'titles') {
      const r = await this._memo(`r${top}.${cell}`, (v) => v.bytes, async () => {
        const c = await this.container(top); const t = await this._inflate(await this._get(`c/${top}.rc`, c.rcOff[cell], c.rcOff[cell + 1], 'records'));
        return { type: new Uint8Array(t, 0, list.n), doi: lines(t, list.n), bytes: t.byteLength * 3 };
      });
      const tp = list.topic(i), sf = L.topic_subfield[tp], doi = r.doi[i] || null;
      return { title: list.title[i], year: list.year(i), topic: L.topic[tp], subfield: L.subfield[sf], field: L.field[L.subfield_field[sf]], type: L.type[r.type[i]], doi, link: doi ? L.link.replace('{doi}', doi) : null };
    }
    const row = list.row[i]; const title = list.title(i); const p = await this.passage(row);
    return Object.assign(p, { title, chunk: list.chunk[i], link: L.link.replace('{title_}', encodeURIComponent(title.replace(/ /g, '_'))) });
  }

  /** Wikipedia: passage `row` (global passage row) with what precedes and follows it in the same article, from the passage store */
  async passage(row) {
    const L = await this.labels(); const K = L.passage_block, base = L.shard_rows; let s = 0; while (base[s + 1] <= row) s++;
    const local = row - base[s], b = Math.floor(local / K), j = local % K; const nb = Math.ceil((base[s + 1] - base[s]) / K); const f = String(s).padStart(2, '0');
    const block = (bi) => this._memo(`p${s}.${bi}`, (v) => v.bytes, async () => {
      const PAGE = 1024, p0 = bi - (bi % PAGE);
      const idx = await this._memo(`i${s}.${p0}`, (v) => v.byteLength, async () => new Uint32Array(await this._get(`p/${f}.idx`, 4 * p0, 4 * (Math.min(p0 + PAGE, nb) + 1), 'passage index')));
      const t = await this._inflate(await this._get(`p/${f}.seg`, idx[bi - p0], idx[bi - p0 + 1], 'passages')); const k = new DataView(t).getUint16(0, true);
      return { k, tail: new Uint16Array(t, 2, k), first: new Uint8Array(t, 2 + 2 * k, k), seg: td.decode(new Uint8Array(t, 2 + 3 * k)).split('\0'), bytes: t.byteLength * 3 };
    });
    const B = await block(b); let tailText = '';
    if (B.tail[j]) tailText = j + 1 < B.k ? B.seg[j + 1].slice(0, B.tail[j]) : (b + 1 < nb ? (await block(b + 1)).seg[0].slice(0, B.tail[j]) : '');
    let a = j; while (a > 0 && !B.first[a]) a--; let e = j + 1; while (e < B.k && !B.first[e]) e++;
    return { row, passage: B.seg[j] + tailText, own: B.seg[j], tail: tailText, before: B.seg.slice(a, j).join(''), after: B.seg.slice(j + 1, e).join(''), startsArticle: !!B.first[j] };
  }
}
