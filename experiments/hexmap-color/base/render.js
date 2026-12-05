/** COPY for the colour study (experiments/hexmap-color/base/), taken from experiments/hexmap-design at commit 13f1d1d.
 *  Three hooks added, nothing else changed: o.colour(i) replaces a cell's flat colour (the encoding under study);
 *  o.overlay(ctx, frame) draws over the cells before the names; o.cells === false draws only the ground (water, coast,
 *  borders) for the 2.5D view, which extrudes the cells itself; o.layer = 'under' (water, coast, borders) or 'over'
 *  (the overlay, pips, pills and names, on a transparent canvas) for the GPU flat map, which draws the cells between them.
 *
 *  render: draws a fixture under a theme with Canvas 2D. Every visual decision comes from the theme (themes/*.js),
 *  resolved at the current zoom by keyframes.js; nothing here knows what any theme looks like.
 *
 *  Kept to what the WebGL page can reproduce cheaply: flat fills per cell, lines along baked polylines, per-cell colour
 *  and alpha, textured quads (thumbnails, the far raster, picture grids), text as sprites. Canvas-only conveniences used
 *  here and what they would cost in WebGL are listed in THEMES.md ("Porting"). */
import { resolve, rgb, css, mixRGB, ramp, smooth, SQ3 } from './keyframes.js';

// ---- fixture ---------------------------------------------------------------------------------------------------------
const loadImg = url => new Promise((res, rej) => { const im = new Image(); im.decoding = 'async'; im.onload = () => res(im); im.onerror = () => rej(new Error('image ' + url)); im.src = url; });

export async function loadFixture(base) {
  const [man, cells, geo] = await Promise.all(['manifest.json', 'cells.json', 'geometry.json'].map(f => fetch(base + f).then(r => { if (!r.ok) throw new Error(`${base}${f}: ${r.status}`); return r.json(); })));
  const n = cells.q.length, F = { base, man, n, geo };
  F.q = Int16Array.from(cells.q); F.r = Int16Array.from(cells.r); F.reg = Uint8Array.from(cells.reg); F.count = Uint16Array.from(cells.n);
  F.x = new Float32Array(n); F.y = new Float32Array(n); F.col = new Uint8Array(n * 3); F.cw = new Float32Array(n); F.sel = new Float32Array(n); F.share = new Float32Array(n);
  F.fam = new Uint8Array(n); F.at = new Map(); F.kind = man.kind || 'pictures';
  F.cwProd = new Float32Array(n); F.cwMap = new Float32Array(n);
  const P = Math.log1p(man.count.p995_bundle), facet = man.highlight.kind === 'facet';
  const LLO = Math.log(man.count.lo || 1), LSPAN = Math.max(1e-6, Math.log(man.count.hi || man.count.p995_bundle) - LLO);
  for (let i = 0; i < n; i++) {
    F.x[i] = SQ3 * (F.q[i] + F.r[i] / 2); F.y[i] = 1.5 * F.r[i];
    const c = cells.rgb[i]; F.col[i * 3] = c >> 16; F.col[i * 3 + 1] = (c >> 8) & 255; F.col[i * 3 + 2] = c & 255;
    F.cwProd[i] = Math.min(1, Math.log1p(F.count[i]) / P);       // the production picture scale (block-worker.js)
    F.cwMap[i] = Math.min(1, Math.max(0, (Math.log(Math.max(1, F.count[i])) - LLO) / LSPAN));      // the shared scale: the map's own 2nd..99.5th percentile
    F.fam[i] = man.regions[F.reg[i]].family;
    const sh = cells.hl[i] / 255; F.share[i] = sh;
    // production lighting: additions lit by smoothstep(2%, 20%) of the cell, any arrival lights it to 0.55 (gl.js);
    // a facet range the same, with any picture in range at least 0.35
    F.sel[i] = facet ? (sh > 0 ? Math.max(0.35, smooth(0.02, 0.2, sh)) : 0) : Math.max(smooth(0.02, 0.2, sh), cells.holds[i] ? 0.55 : 0);
    F.at.set(F.q[i] * 65536 + F.r[i], i);
  }
  // paths in map units (corner lattice: x = X sqrt3/2, y = Y/2)
  const path = loops => { const p = new Path2D(); for (const L of loops) { for (let j = 0; j < L.length; j += 2) { const x = L[j] * SQ3 / 2, y = L[j + 1] / 2; j ? p.lineTo(x, y) : p.moveTo(x, y); } p.closePath(); } return p; };
  F.regionPath = geo.regions.map(path); F.countryPath = geo.countries.map(path);
  F.allLand = new Path2D(); for (const p of F.regionPath) F.allLand.addPath(p);
  // boxes
  const box = () => [Infinity, Infinity, -Infinity, -Infinity], grow = (b, x, y) => { b[0] = Math.min(b[0], x); b[1] = Math.min(b[1], y); b[2] = Math.max(b[2], x); b[3] = Math.max(b[3], y); };
  F.regionBox = man.regions.map(box); F.familyBox = man.families.map(box); F.box = box();
  for (let i = 0; i < n; i++) { grow(F.regionBox[F.reg[i]], F.x[i], F.y[i]); grow(F.familyBox[F.fam[i]], F.x[i], F.y[i]); grow(F.box, F.x[i], F.y[i]); }
  F.regionCount = man.regions.map(() => 0); for (let i = 0; i < n; i++) F.regionCount[F.reg[i]] += F.count[i];
  F.familyCount = man.families.map(f => f.regions.reduce((a, r) => a + F.regionCount[r], 0));
  // thumbnails: one 32 px sheet, 96 px pages (loaded now: a fixture is small)
  F.cw = F.cwMap;
  F.text = cells.t || null; F.district = cells.d ? Int16Array.from(cells.d) : null; F.wf = cells.wf || null; F.titles = null;
  if (F.kind !== 'pictures') F.titlesP = fetch(base + 'titles.json').then(r => r.json()).then(t => { F.titles = t; }).catch(() => {});
  // Picture sheets are optional and lazy. A page (at most 1024 px a side) is requested the first time a cell on it is
  // drawn at a zoom that shows pictures; at most 4 requests run at once (a burst made the LAN server drop some). A page
  // is fetched as bytes and accepted only when its size matches the manifest exactly (a dropped connection can deliver
  // a cut file, which a browser decodes as a picture whose lower rows are black) and createImageBitmap has decoded it.
  // A failure is never final: retried after 1, 3, 10 s, then every 30 s while its cells are on screen, and at once on
  // `online` or when the tab is shown again. Pages drawn in this or the previous frame are never evicted. Until a
  // cell's page is ready the cell is drawn as before pictures: its colour, edge and count.
  const pages = new Map(); let tick = 0, active = 0;
  F.onChange = () => {}; F.onError = () => {}; F.failed = 0; F.frame = 0;
  const CAP = { 32: 8, 96: 16, m: 16 }, MAXREQ = 4, BACKOFF = [1000, 3000, 10000, 30000];
  const expect = {};      // url -> { bytes, size }
  for (const px of ['32', '96']) { const T = man.thumbs?.[px]; if (T) T.files.forEach((f, j) => { expect[base + f] = { bytes: T.bytes?.[j], size: T.sizes?.[j] }; }); }
  for (const m of Object.values(man.members || {})) (m.files || []).forEach((f, j) => { expect[base + f] = { bytes: m.bytes?.[j] }; });
  const decode = async blob => {
    if (typeof createImageBitmap === 'function') return createImageBitmap(blob);
    const im = new Image(); im.src = URL.createObjectURL(blob);
    try { if (im.decode) await im.decode(); else await new Promise((res, rej) => { im.onload = res; im.onerror = rej; }); return im; } finally { setTimeout(() => URL.revokeObjectURL(im.src), 0); }
  };
  const fetchPage = async url => {
    const r = await fetch(url, { cache: 'no-cache' }); if (!r.ok) throw new Error(`${r.status}`);
    const buf = await r.arrayBuffer(), want = expect[url]?.bytes;
    if (want && buf.byteLength !== want) throw new Error(`cut short: ${buf.byteLength} of ${want} bytes`);
    const im = await decode(new Blob([buf], { type: 'image/webp' })), sz = expect[url]?.size;
    if (sz && (im.width !== sz[0] || im.height !== sz[1])) throw new Error(`decoded ${im.width}x${im.height}, expected ${sz[0]}x${sz[1]}`);
    return im;
  };
  const pump = () => {
    if (active >= MAXREQ) return;
    const now = performance.now();
    const queue = [...pages.entries()].filter(([, p]) => (p.state === 'queued' || (p.state === 'retry' && now >= p.next)) && p.used >= F.frame - 90)      // still wanted (drawn in the last ~1.5 s)
      .sort((a, b) => b[1].used - a[1].used);
    for (const [url, p] of queue) { if (active >= MAXREQ) break; start(url, p); }
  };
  const start = (url, p) => {
    p.state = 'loading'; active++;
    p.promise = fetchPage(url).then(im => { p.img = im; p.state = 'ready'; p.readyAt = performance.now(); p.err = null; evict(p.kind); F.onChange(); return im; })
      .catch(e => { p.tries++; p.err = String(e.message || e); p.state = 'retry'; p.next = performance.now() + BACKOFF[Math.min(p.tries - 1, BACKOFF.length - 1)]; F.failed++;
        if (p.tries === 2) F.onError(url, p.err); setTimeout(() => { pump(); F.onChange(); }, BACKOFF[Math.min(p.tries - 1, BACKOFF.length - 1)] + 20); return null; })
      .finally(() => { active--; pump(); });
    return p.promise;
  };
  const evict = kind => {
    const ready = [...pages.entries()].filter(([, p]) => p.kind === kind && p.state === 'ready' && p.used < F.frame - 1).sort((a, b) => a[1].used - b[1].used);
    const total = [...pages.values()].filter(p => p.kind === kind && p.state === 'ready').length;
    for (let j = 0; j < Math.min(ready.length, total - CAP[kind]); j++) { const p = ready[j][1]; p.img?.close?.(); pages.delete(ready[j][0]); }
  };
  const retryAll = () => { for (const p of pages.values()) if (p.state === 'retry') p.next = 0; pump(); };
  addEventListener('online', retryAll); document.addEventListener('visibilitychange', () => { if (!document.hidden) retryAll(); });
  /** the decoded page at url, or null (then it is queued; F.onChange fires when it arrives) */
  F.page = (url, kind) => {
    let p = pages.get(url);
    if (!p) { p = { state: 'queued', tries: 0, kind, used: F.frame }; pages.set(url, p); queueMicrotask(pump); }
    p.used = F.frame; return p.state === 'ready' ? p.img : null;
  };
  F.pageP = (url, kind) => { F.page(url, kind); const p = pages.get(url); if (p.state === 'ready') return Promise.resolve(p.img); return new Promise(res => { const t = setInterval(() => { p.used = F.frame; pump(); if (p.state === 'ready') { clearInterval(t); res(p.img); } }, 100); }); };
  F.fadeOf = (url, ms = 180) => { const p = pages.get(url); return p?.readyAt ? Math.min(1, (performance.now() - p.readyAt) / ms) : 1; };
  F.beginFrame = () => { F.frame++; };
  /** loading state for the status line, and a debug dump */
  F.pageStats = () => { const s = { loading: 0, queued: 0, retrying: 0, ready: 0 }; const fr = F.frame - 90;
    for (const p of pages.values()) { if (p.state === 'ready') s.ready++; else if (p.used < fr) continue; else if (p.state === 'retry') s.retrying++; else if (p.state === 'queued') s.queued++; else s.loading++; } return s; };
  F.pagesDump = () => [...pages.entries()].map(([url, p]) => ({ page: url.slice(base.length), state: p.state, tries: p.tries, err: p.err || null, usedFramesAgo: F.frame - p.used }));
  F.fading = () => { const now = performance.now(); for (const p of pages.values()) if (p.readyAt && now - p.readyAt < 200) return true; return false; };
  F.pagesNeeded = (px, cells) => { const T = man.thumbs?.[px]; if (!T) return 0; const s = new Set(); for (const i of cells) s.add(Math.floor(i / T.per_page)); return s.size; };
  F.cap = CAP;
  /** cell i's representative at px (32 or 96): [image, sx, sy, fade] once its page is here, else null */
  F.thumb = (px, i) => { const T = man.thumbs?.[px]; if (!T) return null; const pg = Math.floor(i / T.per_page), s = i % T.per_page, url = base + T.files[pg], im = F.page(url, px);
    return im ? [im, (s % T.cols) * px, Math.floor(s / T.cols) * px, F.fadeOf(url)] : null; };
  F.hasThumbs = !!man.thumbs?.['32'];
  F.members = new Map();
  for (const [k, m] of Object.entries(man.members)) F.members.set(+k, { ...m, layout: layoutFor(m.n) });
  /** a member cell's pages, all decoded, or null (requested) */
  F.memberPages = i => { const m = F.members.get(i); if (!m) return null; const ims = m.files.map(f => F.page(base + f, 'm')); return ims.every(Boolean) ? ims : null; };
  F.loadMembers = () => Promise.all([...F.members.values()].flatMap(m => m.files.map(f => F.pageP(base + f, 'm'))));
  F.version = Math.random();
  return F;
}

/** square grid inside the hexagon (inset 0.9), Morton order: near.js layoutFor, unchanged */
function layoutFor(m) {
  const INSET = 0.9, hexd = (x, y) => { x = Math.abs(x); y = Math.abs(y); return Math.max(x, x * 0.5 + y * 0.8660254) / 0.8660254; };
  let lo = 0.02, hi = 1.2, best = null;
  for (let it = 0; it < 30; it++) {
    const s = (lo + hi) / 2, pts = [], g = Math.ceil(2 / s) + 1;
    for (let j = -g; j <= g; j++) for (let i = -g; i <= g; i++) {
      const x = i * s, y = j * s, h = s / 2;
      if ([[-h, -h], [h, -h], [-h, h], [h, h]].every(([a, b]) => hexd(x + a, y + b) <= INSET)) pts.push([x, y, i, j]);
    }
    if (pts.length >= m) { best = { s, pts }; lo = s; } else hi = s;
  }
  const mort = (i, j) => { let z = 0; for (let b = 0; b < 8; b++) z |= (((i >> b) & 1) << (2 * b)) | (((j >> b) & 1) << (2 * b + 1)); return z; };
  best.pts.sort((a, b) => mort(a[2] + 64, a[3] + 64) - mort(b[2] + 64, b[3] + 64));
  return best;
}

// ---- small helpers ------------------------------------------------------------------------------------------------------
const COS = [], SIN = [];
for (let c = 0; c < 6; c++) { const a = Math.PI / 180 * (60 * c - 30); COS.push(Math.cos(a)); SIN.push(Math.sin(a)); }
function hexPath(ctx, x, y, R) { ctx.moveTo(x + R * COS[0], y + R * SIN[0]); for (let c = 1; c < 6; c++) ctx.lineTo(x + R * COS[c], y + R * SIN[c]); ctx.closePath(); }
/** a hexagon with rounded corners (radius rad px) */
function tilePath(ctx, x, y, R, rad) {
  if (!(rad > 0.3)) { hexPath(ctx, x, y, R); return; }
  rad = Math.min(rad, R * 0.5);
  const px = c => x + R * COS[(c + 6) % 6], py = c => y + R * SIN[(c + 6) % 6];
  ctx.moveTo((px(5) + px(0)) / 2, (py(5) + py(0)) / 2);
  for (let c = 0; c < 6; c++) ctx.arcTo(px(c), py(c), px(c + 1), py(c + 1), rad);
  ctx.closePath();
}
const lum = c => 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2];
const rgbStr = (c, a = 1) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
const fmt = n => n.toLocaleString('en-US');
const colOf = (theme, c, i, F) => c === 'family' ? rgb(theme.palette.families[F.fam[i]] || theme.palette.land) : c === 'land' ? rgb(theme.palette.land) : c === 'water' ? rgb(theme.palette.water) : rgb(c);

/** the flat colour of cell i under layers L (fill + density + highlight), 0..255 rgb */
export function cellColour(theme, L, F, i, hlOn) {
  const f = L.fill, d = L.density, h = L.highlight;
  let c;
  const src = f.source || 'mean';
  if (src === 'mean') c = [F.col[i * 3], F.col[i * 3 + 1], F.col[i * 3 + 2]];
  else if (src === 'density') c = ramp(theme.density.stops, F.cw[i]);
  else c = colOf(theme, src, i, F).slice(0, 3);
  const sat = f.saturation ?? 1; if (sat !== 1) { const g = lum(c); c = mixRGB([g, g, g], c, sat); }
  if (f.lumFloor) { const l = lum(c), fl = f.lumFloor * 255; if (l < fl) { const g = fl / Math.max(l, 6); c = [Math.min(255, c[0] * g), Math.min(255, c[1] * g), Math.min(255, c[2] * g)]; } }
  if (f.lumCeil) { const l = lum(c), cl = f.lumCeil * 255; if (l > cl) { const g = cl / l; c = [c[0] * g, c[1] * g, c[2] * g]; } }      /* light mode: pale pictures kept a step darker than the land */
  if (f.tint && f.tintMix) c = mixRGB(c, rgb(f.tint), f.tintMix);
  const dOp = d?.opacity ?? 0;
  if (d && d.fill && dOp) c = mixRGB(c, ramp(theme.density.stops, F.cw[i]), d.fill * dOp);
  if (d && d.tone && dOp) { const f = 1 + d.tone * dOp * 1.5 * (0.75 - F.cw[i]); /* print tone: lighter below 0.75 (the typical cell), darker above */ c = [Math.min(255, c[0] * f), Math.min(255, c[1] * f), Math.min(255, c[2] * f)]; }
  if (d && d.fade && dOp) c = mixRGB(c, rgb(theme.palette.land), d.fade * dOp * (1 - F.cw[i]));      /* light mode: sparse cells fade into the land */
  if (d && d.light && dOp) { const cl = 1 + ((0.42 + 0.58 * F.cw[i]) - 1) * d.light * dOp; c = [c[0] * cl, c[1] * cl, c[2] * cl]; }
  if (hlOn && h && h.opacity > 0) {
    const sel = 1 - (1 - F.sel[i]) * h.opacity;
    if (h.style === 'grey') { const g = Math.min(lum(c), 204) * (h.dim ?? 0.24) * 1.25; c = mixRGB([g, g, g], c, sel); }
    else { const w = rgb(h.washColor || theme.palette.land); const keep = h.dim ?? 0.3; const g = lum(c); const grey = mixRGB([g, g, g], c, 0.25); c = mixRGB(mixRGB(w, grey, keep), c, sel); }
    if (h.glow && F.sel[i] > 0) c = mixRGB(c, rgb(h.litColor || theme.palette.accent), h.glow * F.sel[i] * h.opacity);
  }
  return c;
}

/** a dashed stroke anchored in map space: the dash is a power-of-two length in map units, the level whose on-screen length
 *  is nearest the theme's dash (px); between two levels both are drawn, cross-faded. The phase starts at each path's
 *  start, so dashes neither crawl along the line nor change length continuously while zooming. (Called under the map
 *  transform; `draw(alpha)` strokes the paths.) */
function mapDashed(ctx, dash, k, alpha, draw) {
  if (!dash || !dash.length) { ctx.setLineDash([]); draw(alpha); return; }
  const period = dash.reduce((a, b) => a + b, 0), l2 = Math.log2(period / k), n0 = Math.floor(l2), t = l2 - n0;
  for (const [n, a] of [[n0, 1 - t], [n0 + 1, t]]) {
    if (a < 0.02) continue; const unit = 2 ** n / period;
    ctx.setLineDash(dash.map(d => d * unit)); ctx.lineDashOffset = 0; draw(alpha * a);
  }
  ctx.setLineDash([]);
}

let SCRATCH = null;
const scratch = (w, h) => { if (!SCRATCH) SCRATCH = document.createElement('canvas'); if (SCRATCH.width !== w || SCRATCH.height !== h) { SCRATCH.width = w; SCRATCH.height = h; } return SCRATCH; };

// ---- textures (generated once) ----------------------------------------------------------------------------------------
let NOISE = null, PAPER = null, HATCH = new Map();
function noiseTile() {
  if (NOISE) return NOISE;
  const S = 512, G = 32, cv = document.createElement('canvas'); cv.width = cv.height = S; const c = cv.getContext('2d'), im = c.createImageData(S, S);
  let sd = 12345; const rnd = Array.from({ length: G * G }, () => ((sd = (sd * 16807) % 2147483647) / 2147483647));
  const v = (i, j) => rnd[((j % G + G) % G) * G + ((i % G + G) % G)];
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const fx = x / (S / G), fy = y / (S / G), i = Math.floor(fx), j = Math.floor(fy); let u = fx - i, w = fy - j; u = u * u * (3 - 2 * u); w = w * w * (3 - 2 * w);
    const t = (v(i, j) * (1 - u) + v(i + 1, j) * u) * (1 - w) + (v(i, j + 1) * (1 - u) + v(i + 1, j + 1) * u) * w;
    const o = (y * S + x) * 4, s = t - 0.5; im.data[o] = im.data[o + 1] = im.data[o + 2] = s > 0 ? 255 : 0; im.data[o + 3] = Math.abs(s) * 2 * 255;
  }
  c.putImageData(im, 0, 0); return (NOISE = cv);
}
function paperTile() {
  if (PAPER) return PAPER;
  const S = 256, cv = document.createElement('canvas'); cv.width = cv.height = S; const c = cv.getContext('2d'), im = c.createImageData(S, S);
  let seed = 7; const r = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let o = 0; o < S * S * 4; o += 4) { const s = r() - 0.5; im.data[o] = im.data[o + 1] = im.data[o + 2] = s > 0 ? 255 : 40; im.data[o + 3] = Math.abs(s) * 60; }
  c.putImageData(im, 0, 0);
  c.globalAlpha = 0.07; c.strokeStyle = '#3a2a14'; c.lineWidth = 0.6;      // a few fibres
  for (let k = 0; k < 90; k++) { const x = r() * S, y = r() * S, a = r() * Math.PI, l = 4 + r() * 14; c.beginPath(); c.moveTo(x, y); c.quadraticCurveTo(x + Math.cos(a) * l * 0.5 + r() * 3, y + Math.sin(a) * l * 0.5, x + Math.cos(a) * l, y + Math.sin(a) * l); c.stroke(); }
  return (PAPER = cv);
}
function hatchTile(colour, gap) {
  const key = colour + gap; if (HATCH.has(key)) return HATCH.get(key);
  const S = Math.max(4, Math.round(gap)), cv = document.createElement('canvas'); cv.width = cv.height = S * 4; const c = cv.getContext('2d');
  c.strokeStyle = colour; c.lineWidth = 1;
  for (let k = -4; k <= 8; k++) { c.beginPath(); c.moveTo(k * S, 0); c.lineTo(k * S + S * 4, S * 4); c.stroke(); }
  HATCH.set(key, cv); return cv;
}

// ---- the far raster: the theme's own fill at hexagons 3.46 px wide (what the production far tiles hold) ---------------
const farCache = new Map();
function farRaster(theme, F, hlOn) {
  const key = `${theme.id}|${theme.version || 0}|${hlOn}|${F.version}`;
  if (farCache.has(key)) return farCache.get(key);
  const s = 2, m = 4, b = F.box, cv = document.createElement('canvas');
  cv.width = Math.ceil((b[2] - b[0] + 2 * m) * s); cv.height = Math.ceil((b[3] - b[1] + 2 * m) * s);
  const c = cv.getContext('2d'), L = resolve(theme, SQ3 * s);
  for (let i = 0; i < F.n; i++) {
    c.fillStyle = rgbStr(cellColour(theme, L, F, i, hlOn));
    c.beginPath(); hexPath(c, (F.x[i] - b[0] + m) * s, (F.y[i] - b[1] + m) * s, s + 0.35); c.fill();
  }
  const out = { cv, x0: b[0] - m, y0: b[1] - m, s };
  if (farCache.size > 24) farCache.delete(farCache.keys().next().value);
  farCache.set(key, out); return out;
}

// ---- the frame -----------------------------------------------------------------------------------------------------------
/** draw fixture F under theme at view v = { cx, cy, w (hexagon px), W, H (CSS px), dpr }; o = { highlight, labels, thumbs } */
/** the density scale a theme reads: production's picture scale (Current on picture maps) or the shared map scale */
export const useScale = (F, theme) => { F.cw = theme.density?.scale === 'production' && F.kind === 'pictures' ? F.cwProd : F.cwMap; };

export function draw(ctx, F, theme, v, o = {}) {
  useScale(F, theme);
  const { W, H, dpr } = v, w = v.w, k = w / SQ3, L = resolve(theme, w), hlOn = !!o.highlight;
  const sx = x => (x - v.cx) * k + W / 2, sy = y => (y - v.cy) * k + H / 2;
  const toMap = () => ctx.setTransform(k * dpr, 0, 0, k * dpr, (W / 2 - v.cx * k) * dpr, (H / 2 - v.cy * k) * dpr);
  const toScreen = () => ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const pal = theme.palette, stats = { cells: 0, thumbs: 0, labels: 0 };
  const layered = o.layer === 'under' || o.layer === 'over', under = o.layer !== 'over', overL = o.layer !== 'under';      // the colour study's layers (GPU cells between them)
  toScreen(); ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over'; ctx.setLineDash([]); ctx.lineJoin = 'round'; ctx.lineCap = 'butt';

  const FB = L.familyBorder;
  if (under) {
  // 1. water and its texture
  const Wt = L.water || {};
  ctx.fillStyle = Wt.color || pal.water; ctx.fillRect(0, 0, W, H);
  waterTexture(ctx, Wt, v, k, W, H);

  // 2. family countries (fill), under everything on land
  const FA = L.familyArea;
  if (FA && FA.opacity > 0.005) {
    toMap();
    F.countryPath.forEach((p, f) => { ctx.fillStyle = css(FA.fill === 'family' || !FA.fill ? pal.families[f] : FA.fill, FA.opacity * (FA.alpha ?? 1)); ctx.fill(p); });
    toScreen();
  }
  // 3. family borders' bands and casing sit under the land too (the line itself is drawn later, over the coast)
  if (FB && FB.opacity > 0.005 && FB.band > 0) {
    toMap(); ctx.lineJoin = 'round';
    F.countryPath.forEach((p, f) => {
      ctx.save(); ctx.clip(p); ctx.lineWidth = 2 * FB.band / k; ctx.strokeStyle = css(FB.bandColor === 'family' || !FB.bandColor ? pal.families[f] : FB.bandColor, FB.opacity * (FB.bandOpacity ?? 0.3)); ctx.stroke(p); ctx.restore();
    });
    toScreen();
  }
  // 4. coast: on the water side of every region outline (ripples, shore glow), under the land
  const CO = L.coast;
  if (CO && CO.opacity > 0.005) {
    toMap(); ctx.lineJoin = 'round';
    if (CO.width > 0) { ctx.lineWidth = 2 * CO.width / k; ctx.strokeStyle = css(CO.color, CO.opacity * (CO.alpha ?? 1)); ctx.stroke(F.allLand); }
    // contours: at fixed distances from the coast in map units (doubling), each shown while it is contourMinPx to
    // contourMaxPx from the coast on screen and fading at both ends, fainter further out. Nothing is placed in screen
    // units, so nothing slides across the water while zooming: a contour grows with the map, then fades.
    const D = (CO.contours || []).map(d => {
      const px = d * k, lo = CO.contourMinPx ?? 3, hi = CO.contourMaxPx ?? 40;
      const a = smooth(lo, lo * 1.6, px) * (1 - smooth(hi / 1.6, hi, px)) * (1 - 0.55 * smooth(lo, hi, px));
      return [d, a * (CO.contourAlpha ?? 0.3)];
    }).filter(([, a]) => a > 0.004).sort((x, y) => y[0] - x[0]);
    if (D.length) {
      const S = scratch(ctx.canvas.width, ctx.canvas.height), s = S.getContext('2d');
      s.setTransform(1, 0, 0, 1, 0, 0); s.clearRect(0, 0, S.width, S.height);
      s.setTransform(k * dpr, 0, 0, k * dpr, (W / 2 - v.cx * k) * dpr, (H / 2 - v.cy * k) * dpr); s.lineJoin = 'round';
      const lw = (CO.contourWidth ?? 0.8) / k, col = CO.contourColor || CO.color;
      for (const [d, a] of D) {      // outermost first; a line's inside is cut away before the next one in is drawn
        s.globalCompositeOperation = 'source-over'; s.strokeStyle = css(col, a);
        if (CO.contourStyle === 'band') { s.lineWidth = 2 * d; s.stroke(F.allLand); continue; }      // tone bands: they add up toward the coast
        s.lineWidth = 2 * d + lw; s.stroke(F.allLand);
        s.globalCompositeOperation = 'destination-out'; s.lineWidth = Math.max(0, 2 * d - lw); s.strokeStyle = '#000'; s.stroke(F.allLand);
      }
      s.globalCompositeOperation = 'source-over';
      ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = CO.opacity; ctx.drawImage(S, 0, 0); ctx.globalAlpha = 1;
    }
    toScreen();
  }

  // 5. far raster (what production pre-renders), then the cells
  const FR = L.far;
  if (FR && FR.opacity > 0.005) {
    const R = farRaster(theme, F, hlOn), sc = k / R.s;
    ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high'; ctx.globalAlpha = FR.opacity;
    ctx.drawImage(R.cv, sx(R.x0), sy(R.y0), R.cv.width * sc, R.cv.height * sc); ctx.globalAlpha = 1;
  }
  }
  const fillA = o.cells === false || layered ? 0 : (L.fill?.opacity ?? 0), landA = o.cells === false || layered ? 0 : (L.land?.opacity ?? 0);
  const colourOf = o.colour || (i => cellColour(theme, L, F, i, hlOn));
  const vis = [], mx = k * 1.2;
  if ((fillA > 0.005 || landA > 0.005) || o.needVis || o.layer === 'over') for (let i = 0; i < F.n; i++) { const x = sx(F.x[i]), y = sy(F.y[i]); if (x > -mx && x < W + mx && y > -mx && y < H + mx) vis.push(i); }
  stats.cells = vis.length;
  const gap = Math.max(0, L.gap?.width ?? 0), rad = L.fill?.radius ?? 0;
  // inner circumradius in px: the apothem shrinks by half the gap; with no gap the cells overlap by ~0.45 px (no seams)
  const Ri = Math.max(0.3, k - (gap / 2) / 0.8660254 + (gap < 0.6 ? 0.45 * (1 - gap / 0.6) : 0));
  // 5a. land under the cells: what fills the gap (a flat colour, or the count glow ring)
  const D = L.density || {}, dRing = (D.ring || 0) * (D.opacity ?? 1);
  if (landA > 0.005 && gap > 0.05 && L.gap?.color !== 'water') {
    const base = colOf(theme, L.gap?.color === 'family' ? 'family' : (L.land.color || 'land'), 0, F);
    const RG = theme.density.ring;
    if (dRing > 0.005 && RG) {
      const from = rgb(RG.from), to = rgb(RG.to);
      for (const i of vis) {
        const cw = F.cw[i]; let c = mixRGB(from, to, Math.pow(cw, RG.gamma ?? 1) * (RG.max ?? 1) * dRing);
        if (RG.rim) c = mixRGB(mixRGB(from, [0, 0, 0], 0.45), c, Math.min(1, 1 - (1 - smooth(0, 0.25, cw)) * dRing));
        if (hlOn && L.highlight?.opacity > 0) { const sel = 1 - (1 - F.sel[i]) * L.highlight.opacity; c = mixRGB(mixRGB(c, [0, 0, 0], 0.45), c, sel); }
        ctx.fillStyle = rgbStr(c, landA); ctx.beginPath(); hexPath(ctx, sx(F.x[i]), sy(F.y[i]), k + 0.5); ctx.fill();
      }
    } else if (L.land.color === 'family' || L.gap?.color === 'family') {
      for (const i of vis) { ctx.fillStyle = css(pal.families[F.fam[i]], landA); ctx.beginPath(); hexPath(ctx, sx(F.x[i]), sy(F.y[i]), k + 0.5); ctx.fill(); }
    } else {
      ctx.fillStyle = rgbStr(base, landA); ctx.beginPath(); for (const i of vis) hexPath(ctx, sx(F.x[i]), sy(F.y[i]), k + 0.5); ctx.fill();
    }
  }
  // 5b. cell fills, thumbnails, dimming, edges
  const T = L.thumb || {}, thumbA = o.thumbs === false ? 0 : (T.opacity || 0);
  const opened = (L.pictures?.opacity || 0) > 0.005 ? L.pictures.opacity : 0;
  const HL = L.highlight || {}, hlA = hlOn ? (HL.opacity || 0) : 0;
  if (fillA > 0.005) {
    for (const i of vis) {
      const x = sx(F.x[i]), y = sy(F.y[i]), c = colourOf(i);
      ctx.fillStyle = rgbStr(c, fillA); ctx.beginPath(); tilePath(ctx, x, y, Ri, rad); ctx.fill();
    }
    if (thumbA > 0.005 && Ri > 2 && F.hasThumbs) {
      const mat = Math.max(0, T.inset || 0), Rt = Math.max(1, Ri - mat / 0.8660254), dev = 2 * Rt * dpr;
      // 96 px pages when the hexagon is wider than 34 device px and the pages in view fit the cap (else 32 px, evenly softer)
      const use96 = dev > 34 && F.pagesNeeded('96', vis) <= F.cap[96], side = 2 * Rt, trad = T.radius ?? rad;
      const sat = T.saturation ?? 1, dl = (D.light || 0) * (D.opacity ?? 1) * (T.countLight ?? 1);
      ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
      for (const i of vis) {
        const x = sx(F.x[i]), y = sy(F.y[i]);
        let th = use96 ? F.thumb('96', i) : null, tp = 96; if (!th) { th = F.thumb('32', i); tp = 32; }      // 32 px stands in while 96 arrives
        if (!th) continue;      // not here yet (or retrying): the cell stays as it is before pictures (colour, edge, count)
        const ta = thumbA * th[3];      // a picture that just arrived fades in over 180 ms, in its own cell only
        if (opened && F.memberPages(i)) continue;      // drawn as its pictures below
        if (mat > 0.05 && T.matColor) { ctx.globalAlpha = ta; ctx.fillStyle = T.matColor; ctx.beginPath(); tilePath(ctx, x, y, Ri, rad); ctx.fill(); }
        ctx.save(); ctx.beginPath(); tilePath(ctx, x, y, Rt, trad); ctx.clip();
        ctx.globalAlpha = ta;
        ctx.drawImage(th[0], th[1], th[2], tp, tp, x - side / 2, y - side / 2, side, side);
        if (sat < 0.999) { ctx.globalCompositeOperation = 'saturation'; ctx.globalAlpha = ta * (1 - sat); ctx.fillStyle = '#808080'; ctx.fillRect(x - side / 2, y - side / 2, side, side); ctx.globalCompositeOperation = 'source-over'; }
        if (T.tint && T.tintMix) { ctx.globalAlpha = ta * T.tintMix; ctx.fillStyle = T.tint; ctx.fillRect(x - side / 2, y - side / 2, side, side); }
        if (dl > 0.001) { const cl = 1 + ((0.42 + 0.58 * F.cw[i]) - 1) * dl; ctx.globalAlpha = ta * (1 - cl); ctx.fillStyle = '#000'; ctx.fillRect(x - side / 2, y - side / 2, side, side); }
        if (hlA > 0.005) dimOverlay(ctx, theme, HL, F, i, ta * hlA, x - side / 2, y - side / 2, side);
        ctx.restore(); stats.thumbs++;
      }
      ctx.globalAlpha = 1;
      if (T.paleFrame > 0) {      // pale pictures (mostly white paper): a darker edge, so they read as tiles and not as holes
        ctx.lineWidth = T.paleFrame; ctx.strokeStyle = css(T.paleColor || '#888888', thumbA * (T.paleOpacity ?? 0.8)); ctx.beginPath();
        for (const i of vis) if (0.3 * F.col[i * 3] + 0.59 * F.col[i * 3 + 1] + 0.11 * F.col[i * 3 + 2] > 175) tilePath(ctx, sx(F.x[i]), sy(F.y[i]), Rt - T.paleFrame / 2, trad);
        ctx.stroke();
      }
      if (T.frame > 0 && (T.frameOpacity ?? 1) > 0) {      // a line around the picture (inside the mat)
        ctx.lineWidth = T.frame; ctx.strokeStyle = css(T.frameColor || '#ffffff', thumbA * (T.frameOpacity ?? 1)); ctx.beginPath();
        for (const i of vis) tilePath(ctx, sx(F.x[i]), sy(F.y[i]), Rt - T.frame / 2, trad); ctx.stroke();
      }
    }
    // fog of war hatching over dimmed cells (a board-game idea), drawn only when highlights are on
    if (hlA > 0.005 && HL.hatch > 0) {
      const pat = ctx.createPattern(hatchTile(HL.hatchColor || '#000', HL.hatchGap || 6), 'repeat');
      ctx.fillStyle = pat; ctx.globalAlpha = HL.hatch * hlA; ctx.beginPath();
      for (const i of vis) if (F.sel[i] < 0.3) tilePath(ctx, sx(F.x[i]), sy(F.y[i]), Ri, rad);
      ctx.fill(); ctx.globalAlpha = 1;
    }
    // edges of each cell
    const E = L.edge;
    if (E && E.opacity > 0.005 && E.width > 0.01) {
      const ew = E.width, Re = Math.max(0.5, Ri - ew / 2 / 0.8660254 * (E.inside === false ? 0 : 1));
      if (E.style === 'bevel') {
        // light on the three upper-left edges, dark on the three lower-right ones: corners 3-4-5-0 and 0-1-2-3
        const half = (cl, from) => { ctx.strokeStyle = css(cl, E.opacity * fillA); ctx.lineWidth = ew; ctx.beginPath();
          for (const i of vis) { const x = sx(F.x[i]), y = sy(F.y[i]); ctx.moveTo(x + Re * COS[from], y + Re * SIN[from]); for (let s = 1; s <= 3; s++) { const c = (from + s) % 6; ctx.lineTo(x + Re * COS[c], y + Re * SIN[c]); } } ctx.stroke(); };
        ctx.lineCap = 'round'; half(E.light || '#ffffff', 3); half(E.dark || '#000000', 0); ctx.lineCap = 'butt';
      } else if (E.byDensity) {
        // the frame's brightness is the cell's count (0.25 to 1), in 6 steps so it batches like a per-cell alpha would
        ctx.lineWidth = ew;
        for (let b = 0; b < 6; b++) {
          ctx.strokeStyle = css(E.color || '#ffffff', E.opacity * fillA * (0.25 + 0.75 * b / 5)); ctx.beginPath();
          for (const i of vis) if (Math.min(5, Math.round(F.cw[i] * 5)) === b) tilePath(ctx, sx(F.x[i]), sy(F.y[i]), Re, rad);
          ctx.stroke();
        }
      } else {
        ctx.strokeStyle = css(E.color || '#ffffff', E.opacity * fillA); ctx.lineWidth = ew; ctx.beginPath();
        for (const i of vis) tilePath(ctx, sx(F.x[i]), sy(F.y[i]), Re, rad); ctx.stroke();
      }
    }
    // the lit cells' own outline (highlight)
    if (hlA > 0.005 && HL.edge > 0) {
      ctx.strokeStyle = css(HL.litColor || pal.accent, hlA * fillA * (HL.edgeOpacity ?? 1)); ctx.lineWidth = HL.edge; ctx.beginPath();
      for (const i of vis) if (F.sel[i] >= 0.5) tilePath(ctx, sx(F.x[i]), sy(F.y[i]), Math.max(0.5, Ri - HL.edge / 2 / 0.866), rad);
      ctx.stroke();
    }
  }

  // 6. region outlines: an inner band (tint inside each region), then the line
  const RB = L.regionBorder;
  if (under && RB && RB.opacity > 0.005) {
    toMap(); ctx.lineJoin = 'round';
    if (RB.band > 0) F.regionPath.forEach((p, r) => {
      ctx.save(); ctx.clip(p); ctx.lineWidth = 2 * RB.band / k;
      ctx.strokeStyle = css(RB.bandColor === 'family' || !RB.bandColor ? pal.families[F.man.regions[r].family] : RB.bandColor, RB.opacity * (RB.bandOpacity ?? 0.4)); ctx.stroke(p); ctx.restore();
    });
    if (RB.width > 0) {
      if (RB.casing > 0) { ctx.lineWidth = (RB.width + 2 * RB.casing) / k; ctx.strokeStyle = css(RB.casingColor || pal.water, RB.opacity * (RB.casingOpacity ?? 0.6)); ctx.stroke(F.allLand); }
      ctx.lineWidth = RB.width / k;
      mapDashed(ctx, RB.dash, k, RB.opacity, a => { if (RB.color === 'family') F.regionPath.forEach((p, r) => { ctx.strokeStyle = css(pal.families[F.man.regions[r].family], a); ctx.stroke(p); }); else { ctx.strokeStyle = css(RB.color || '#ffffff', a); ctx.stroke(F.allLand); } });
    }
    toScreen();
  }
  // 7. family borders (the line, over coasts)
  if (under && FB && FB.opacity > 0.005 && FB.width > 0) {
    toMap(); ctx.lineJoin = 'round';
    F.countryPath.forEach((p, f) => {
      if (FB.casing > 0) { ctx.setLineDash([]); ctx.lineWidth = (FB.width + 2 * FB.casing) / k; ctx.strokeStyle = css(FB.casingColor || pal.water, FB.opacity * (FB.casingOpacity ?? 0.5)); ctx.stroke(p); }
      ctx.lineWidth = FB.width / k;
      mapDashed(ctx, FB.dash, k, FB.opacity, a => { ctx.strokeStyle = css(FB.color === 'family' ? pal.families[f] : (FB.color || '#ffffff'), a); ctx.stroke(p); });
    });
    ctx.setLineDash([]); toScreen();
  }

  // 8. a cell's own pictures (innermost zoom)
  if (opened && fillA > 0.005) {
    const PI = L.pictures;
    for (const i of vis) {
      const m = F.members.get(i), mp = F.memberPages(i); if (!mp) continue;
      const x = sx(F.x[i]), y = sy(F.y[i]);
      ctx.globalAlpha = opened; ctx.fillStyle = PI.bg || pal.land; ctx.beginPath(); tilePath(ctx, x, y, Ri, rad); ctx.fill();
      const lay = m.layout, P = lay.pts.length, s = lay.s * k, g = Math.min(PI.gap ?? 1, s * 0.2);
      const order = Array.from({ length: m.n }, (_, j) => j).sort((a, b) => m.slot[a] - m.slot[b] || a - b);
      order.forEach((j, rank) => {
        const rc = m.rects[j]; if (!rc) return; const p = lay.pts[Math.floor(rank * P / m.n)];
        const cx = x + p[0] * k, cy = y + p[1] * k, box = s - g, f = box / Math.max(rc[3], rc[4]), dw = rc[3] * f, dh = rc[4] * f;
        ctx.save();
        if (PI.radius > 0.3) { ctx.beginPath(); ctx.roundRect(cx - dw / 2, cy - dh / 2, dw, dh, Math.min(PI.radius, dw / 4)); ctx.clip(); }
        ctx.drawImage(mp[rc[0]], rc[1], rc[2], rc[3], rc[4], cx - dw / 2, cy - dh / 2, dw, dh);
        if (hlA > 0.005) { const lit = F.man.highlight.kind === 'additions' ? (m.coll[j] !== 0 ? 1 : 0) : F.sel[i]; dimOverlay(ctx, theme, HL, { sel: [lit] }, 0, opened * hlA, cx - dw / 2, cy - dh / 2, Math.max(dw, dh)); }
        ctx.restore();
      });
      ctx.globalAlpha = 1;
    }
  }

  // 8b. the selected cell (its details are open in the panel): an outline inside the hexagon
  if (!layered && o.selected >= 0 && o.selected !== undefined && o.selected !== null) {
    const i = o.selected, x = sx(F.x[i]), y = sy(F.y[i]);
    if (x > -k && x < W + k && y > -k && y < H + k) {
      ctx.lineJoin = 'round'; const lw = Math.max(1.5, Math.min(3, k * 0.08));
      ctx.strokeStyle = css(pal.water, 0.7); ctx.lineWidth = lw + 2; ctx.beginPath(); tilePath(ctx, x, y, Math.max(2, Ri - lw / 2), rad); ctx.stroke();
      ctx.strokeStyle = css(pal.select || pal.ink || '#ffffff', 1); ctx.lineWidth = lw; ctx.beginPath(); tilePath(ctx, x, y, Math.max(2, Ri - lw / 2), rad); ctx.stroke();
    }
  }

  // 9. density markers (pips) inside cells
  if ((D.markers || 0) * (D.opacity ?? 1) > 0.005 && fillA > 0.005) drawPips(ctx, theme, D, F, vis, sx, sy, k, Ri);

  // 9b. the study's overlay (composition glyphs, outlines, hover state), under the names
  if (o.overlay && (fillA > 0.005 || o.layer === 'over')) o.overlay(ctx, { sx, sy, k, Ri, vis, L, rad, W, H, dpr, w, tilePath, hexPath });
  // 10. names
  if (overL && o.labels !== false) stats.labels = drawLabels(ctx, theme, L, F, v, sx, sy, k, hlOn, vis, Ri, o.labelGates, o.recordPlacement);
  ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
  return stats;
}

/** darken / wash a dimmed picture: production makes a dimmed cell a dark grey of its own picture */
function dimOverlay(ctx, theme, HL, F, i, a, x, y, s) {
  const sel = F.sel[i]; if (sel >= 0.999) return; const u = (1 - sel) * a;
  ctx.globalCompositeOperation = 'saturation'; ctx.globalAlpha = u; ctx.fillStyle = '#808080'; ctx.fillRect(x, y, s, s); ctx.globalCompositeOperation = 'source-over';
  if (HL.style === 'grey') { ctx.globalAlpha = u * (1 - (HL.dim ?? 0.24) * 1.25); ctx.fillStyle = '#000'; }
  else { ctx.globalAlpha = u * (1 - (HL.dim ?? 0.3)); ctx.fillStyle = HL.washColor || theme.palette.land; }
  ctx.fillRect(x, y, s, s); ctx.globalAlpha = a;
}

function waterTexture(ctx, Wt, v, k, W, H) {
  const t = Wt.texture, a = Wt.textureStrength ?? 0; if (!t || t === 'none' || a <= 0.001) return;
  if (t === 'noise') {
    // three octaves anchored to the map (production water: n(w * .045) .6 + n(w * .19) .3 + n(w * .8) .1)
    const tile = noiseTile();
    for (const [freq, wt] of [[0.045, 0.6], [0.19, 0.3], [0.8, 0.1]]) {
      const cellPx = k / freq, sc = cellPx / 16; if (cellPx < 1.5) continue;
      const p = ctx.createPattern(tile, 'repeat'); p.setTransform(new DOMMatrix([sc, 0, 0, sc, W / 2 - v.cx * k, H / 2 - v.cy * k]));
      ctx.globalAlpha = a * wt * 1.6; ctx.fillStyle = p; ctx.fillRect(0, 0, W, H);
    }
    ctx.globalAlpha = 1; return;
  }
  if (t === 'paper') {
    // anchored to the map: the tile is a power-of-two size in map units, the level nearest 128 px on screen, cross-faded
    // with the next, so the grain neither slides nor swims while zooming
    const l2 = Math.log2(128 / k), n0 = Math.floor(l2), t = l2 - n0;
    for (const [n, wt] of [[n0, 1 - t], [n0 + 1, t]]) {
      if (wt < 0.02) continue; const sc = 2 ** n * k / 256;
      const p = ctx.createPattern(paperTile(), 'repeat'); p.setTransform(new DOMMatrix([sc, 0, 0, sc, W / 2 - v.cx * k, H / 2 - v.cy * k]));
      ctx.globalAlpha = a * wt; ctx.fillStyle = p; ctx.fillRect(0, 0, W, H);
    }
    ctx.globalAlpha = 1; return;
  }
  if (t === 'scan') {
    ctx.fillStyle = Wt.textureColor || '#ffffff'; ctx.globalAlpha = a;
    for (let y = 0; y < H; y += 3) ctx.fillRect(0, y, W, 1); ctx.globalAlpha = 1; return;
  }
  if (t === 'grid') {
    // a map-anchored graticule: spacing a power of two in map units, chosen so lines are 70..140 px apart on screen;
    // the next finer level fades in as it approaches that range (no lines crawl, nothing pops)
    const target = Wt.gridPx || 96, l2 = Math.log2(target / k), n0 = Math.floor(l2), frac = l2 - n0;
    const draw1 = (unit, alpha) => {
      if (alpha < 0.01) return; const x0 = v.cx - W / 2 / k, y0 = v.cy - H / 2 / k;
      ctx.strokeStyle = css(Wt.textureColor || '#ffffff', alpha); ctx.lineWidth = 1; ctx.beginPath();
      for (let gx = Math.floor(x0 / unit) * unit; gx < x0 + W / k; gx += unit) { const X = Math.round((gx - v.cx) * k + W / 2) + 0.5; ctx.moveTo(X, 0); ctx.lineTo(X, H); }
      for (let gy = Math.floor(y0 / unit) * unit; gy < y0 + H / k; gy += unit) { const Y = Math.round((gy - v.cy) * k + H / 2) + 0.5; ctx.moveTo(0, Y); ctx.lineTo(W, Y); }
      ctx.stroke();
      if (Wt.ticks) {      // small crosses at the intersections of the coarse level: instrument marks
        ctx.strokeStyle = css(Wt.textureColor || '#ffffff', Math.min(1, alpha * 2.2)); ctx.beginPath();
        for (let gx = Math.floor(x0 / unit) * unit; gx < x0 + W / k; gx += unit) for (let gy = Math.floor(y0 / unit) * unit; gy < y0 + H / k; gy += unit) {
          const X = Math.round((gx - v.cx) * k + W / 2) + 0.5, Y = Math.round((gy - v.cy) * k + H / 2) + 0.5; ctx.moveTo(X - 3, Y); ctx.lineTo(X + 4, Y); ctx.moveTo(X, Y - 3); ctx.lineTo(X, Y + 4);
        }
        ctx.stroke();
      }
    };
    draw1(2 ** (n0 + 1), a);
    draw1(2 ** n0, a * (1 - frac) * 0.6);
  }
}

function drawPips(ctx, theme, D, F, vis, sx, sy, k, Ri) {
  const th = theme.density.pips || [30, 60, 120, 240], a = D.markers * (D.opacity ?? 1);
  const r = Math.max(1.2, Math.min(3.2, Ri * 0.07)), step = r * 2.6;
  ctx.globalAlpha = a;
  for (const i of vis) {
    const n = 1 + th.filter(t => F.count[i] >= t).length, x = sx(F.x[i]), y = sy(F.y[i]) + Ri * (D.markerY ?? 0.62);
    const w0 = (n - 1) * step;
    if (D.markerPlate) { ctx.fillStyle = D.markerPlate; ctx.beginPath(); ctx.roundRect(x - w0 / 2 - r * 2, y - r * 2, w0 + r * 4, r * 4, r * 2); ctx.fill();
      if (D.markerLine) { ctx.strokeStyle = D.markerLine; ctx.lineWidth = 0.8; ctx.stroke(); } }
    ctx.fillStyle = D.markerColor || '#000';
    ctx.beginPath(); for (let j = 0; j < n; j++) { const px = x - w0 / 2 + j * step; ctx.moveTo(px + r, y); ctx.arc(px, y, r, 0, Math.PI * 2); } ctx.fill();
  }
  ctx.globalAlpha = 1;
}

// ---- names -------------------------------------------------------------------------------------------------------------
function setFont(ctx, T, fontStack, size) { ctx.font = `${T.italic ? 'italic ' : ''}${T.weight || 400} ${size}px ${fontStack}`; ctx.letterSpacing = `${(T.tracking || 0) * size}px`; }
function plate(ctx, T, x, y, w, h, a) {
  if (!(T.plate > 0.005)) return;
  ctx.globalAlpha = a * T.plate; ctx.fillStyle = T.plateColor || '#000'; ctx.beginPath(); ctx.roundRect(x - w / 2, y - h / 2, w, h, T.plateRadius ?? 4); ctx.fill();
  if (T.plateLine > 0) { ctx.lineWidth = T.plateLine; ctx.strokeStyle = T.plateLineColor || '#fff'; ctx.stroke(); if (T.plateDouble) { ctx.beginPath(); ctx.roundRect(x - w / 2 + 2.5, y - h / 2 + 2.5, w - 5, h - 5, Math.max(0, (T.plateRadius ?? 4) - 2)); ctx.lineWidth = T.plateLine * 0.6; ctx.stroke(); } }
  if (T.plateRule > 0) { ctx.fillStyle = T.plateLineColor || '#fff'; ctx.fillRect(x - w / 2, y - h / 2, T.plateRule, h); }
  ctx.globalAlpha = 1;
}
function textBlock(ctx, T, lines, x, y, size, a, colour) {
  const lh = size * (T.lineHeight || 1.25), y0 = y - (lines.length - 1) * lh / 2;
  if (T.halo > 0.05) { ctx.lineWidth = T.halo; ctx.strokeStyle = T.haloColor || '#000'; ctx.globalAlpha = a; lines.forEach((t, i) => ctx.strokeText(t, x, y0 + i * lh)); }
  ctx.globalAlpha = a; ctx.fillStyle = colour || T.color || '#fff'; lines.forEach((t, i) => ctx.fillText(t, x, y0 + i * lh));
  ctx.globalAlpha = 1;
}
const fadeIn = (w, w0, f = 1.19) => smooth(w0, w0 * f, w);

/** G (colour study): labelGates(kind, i, w) -> 0..1, precomputed thinning (a pure function of zoom, so names never pop
 *  while zooming and nothing changes when a gesture ends); R: an array the greedy placement records into ('f3', 'r5') */
function drawLabels(ctx, theme, L, F, v, sx, sy, k, hlOn, vis, Ri, G = null, R = null) {
  const w = v.w, fonts = theme.fonts || {}; let shown = 0;
  // names are thinned against each other, most pictures first (production bakes this per zoom; a patch's own anchors need it live)
  const placed = [], free = (x, y, bw, bh) => { const b = [x - bw / 2 - 3, y - bh / 2 - 3, x + bw / 2 + 3, y + bh / 2 + 3]; if (placed.some(p => b[0] < p[2] && b[2] > p[0] && b[1] < p[3] && b[3] > p[1])) return false; placed.push(b); return true; };
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
  // cell level first (names are drawn over it): count pills, a text cell's words and titles, audio marks
  if (!R) drawCellText(ctx, theme, L, F, v, sx, sy, k, hlOn, vis, Ri);
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.letterSpacing = '0px';
  // family names
  const FL = L.familyLabel;
  if (FL && FL.opacity > 0.01) for (const fam of [...F.man.families].sort((a, b) => F.familyCount[b.i] - F.familyCount[a.i])) {
    let a = FL.opacity;
    if (FL.useBaked && fam.label.z) { const [z0, z1] = fam.label.z, w0 = SQ3 * 2 ** z0, w1 = SQ3 * 2 ** z1; a *= Math.min(smooth(w0, w0 * 1.19, w), 1 - smooth(w1 / 1.19, w1, w)); }
    if (a < 0.02) continue;
    const size = FL.size || 14, lines = fam.label.lines.map(t => (FL.upper ? t.toUpperCase() : t)), x = sx(fam.label.anchor[0]), y = sy(fam.label.anchor[1]);
    setFont(ctx, FL, fonts.family, size);
    const lh = size * (FL.lineHeight || 1.25), bw = Math.max(...lines.map(t => ctx.measureText(t).width)) + 2 * (FL.padX ?? 10), bh = lines.length * lh + 2 * (FL.padY ?? 5);
    const ro = (FL.readout || 0) * a, rs = FL.readoutSize || size * 0.7, extra = ro > 0.01 ? rs * 1.4 : 0;
    if (G) { a *= G('f', fam.i, w); if (a < 0.02) continue; } else if (a > 0.3 && !free(x, y + extra / 2, bw, bh + extra)) continue;
    if (R) R.push('f' + fam.i);
    globalThis.__labelLog?.push(['f' + fam.i, size]);
    plate(ctx, FL, x, y + extra / 2, bw, bh + extra, a);
    textBlock(ctx, FL, lines, x, y, size, a);
    if (ro > 0.01) {
      setFont(ctx, { ...FL, weight: 400, tracking: FL.readoutTracking ?? 0.08 }, fonts.tag || fonts.family, rs);
      const t = `${fam.regions.length} REGIONS · ${fmt(F.familyCount[fam.i])}`;
      textBlock(ctx, { ...FL, halo: FL.halo }, [t], x, y + bh / 2 + rs * 0.35, rs, ro, FL.readoutColor || FL.color);
    }
    shown++;
  }
  // region names
  const RL = L.regionLabel;
  if (RL && RL.opacity > 0.01) for (const reg of [...F.man.regions].sort((a, b) => b.n - a.n)) {
    const lab = reg.label; if (!lab) continue;
    let a = RL.opacity;
    if (RL.useBaked !== false && lab.z) { const w0 = SQ3 * 2 ** lab.z[0]; if (lab.z[0] > 1.7) a *= fadeIn(w, w0); }     // thinned names start later (baked)
    if (a < 0.02) continue;
    const x = sx(lab.anchor[0]), y = sy(lab.anchor[1]), size = (RL.size || 13) * (lab.scale || 1);
    if (x < -300 || x > v.W + 300 || y < -100 || y > v.H + 100) continue;
    const lines = lab.lines.map(t => (RL.upper ? t.toUpperCase() : t));
    setFont(ctx, { ...RL, italic: RL.italic || (reg.weak && RL.weakItalic !== false) }, fonts.region, size);
    const lh = size * (RL.lineHeight || 1.25), bw = Math.max(...lines.map(t => ctx.measureText(t).width)) + 2 * (RL.padX ?? 6), bh = lines.length * lh + 2 * (RL.padY ?? 3);
    const ro = (RL.readout || 0) * a, rs = RL.readoutSize || size * 0.78, extra = ro > 0.01 ? rs * 1.35 : 0;
    if (G) { a *= G('r', reg.i, w); if (a < 0.02) continue; } else if (a > 0.3 && !free(x, y + extra / 2, bw, bh + extra)) continue;
    if (R) R.push('r' + reg.i);
    globalThis.__labelLog?.push(['r' + reg.i, size]);
    plate(ctx, RL, x, y + extra / 2, bw, bh + extra, a);
    const col = hlOn && reg.state === 'new' && L.highlight?.labelColor && L.highlight.opacity > 0 ? L.highlight.labelColor : RL.color;
    textBlock(ctx, RL, lines, x, y, size, a, col);
    if (ro > 0.01) {
      setFont(ctx, { ...RL, weight: 400, italic: false, tracking: RL.readoutTracking ?? 0.06 }, fonts.tag || fonts.region, rs);
      textBlock(ctx, RL, [`${fmt(reg.n_cells)} CELLS · ${fmt(F.regionCount[reg.i])}`], x, y + bh / 2 + rs * 0.3, rs, ro, RL.readoutColor || RL.color);
    }
    shown++;
  }
  // district names (text and audio maps): under region names in the hierarchy, thinned against them
  const DL = L.districtLabel;
  if (DL && DL.opacity > 0.01 && F.man.districts?.length) for (const d of [...F.man.districts].sort((a, b) => b.n - a.n)) {
    if (d.z_min === null || d.z_min === undefined) continue;
    const a = DL.opacity * fadeIn(w, SQ3 * 2 ** d.z_min, 1.25); if (a < 0.02) continue;
    const x = sx(d.anchor[0]), y = sy(d.anchor[1]); if (x < -200 || x > v.W + 200 || y < -60 || y > v.H + 60) continue;
    const size = DL.size || 11, lines = d.lines.map(t => (DL.upper ? t.toUpperCase() : t));
    setFont(ctx, DL, fonts.region, size);
    const lh = size * (DL.lineHeight || 1.2), bw = Math.max(...lines.map(t => ctx.measureText(t).width)) + 2 * (DL.padX ?? 5), bh = lines.length * lh + 2 * (DL.padY ?? 2);
    let a2 = a; if (G) { a2 *= G('d', d.i, w); if (a2 < 0.02) continue; } else if (a > 0.3 && !free(x, y, bw, bh)) continue;
    if (R) R.push('d' + d.i);
    globalThis.__labelLog?.push(['d' + d.i, size]);
    plate(ctx, DL, x, y, bw, bh, a2); textBlock(ctx, DL, lines, x, y, size, a2); shown++;
  }
  ctx.letterSpacing = '0px';
  return shown;
}

// ---- the cell level: count pill, text cells, audio cells --------------------------------------------------------------
/** counts as people read them: 999, 1.2K, 12K, 1.2M */
export const shortCount = n => (n < 1000 ? String(n) : n < 9950 ? (n / 1000).toFixed(1).replace(/\.0$/, '') + 'K' : n < 1e6 ? Math.round(n / 1000) + 'K' : (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M');
const FUNC = new Set(['of', 'and', 'the', 'in', 'for', 'on', 'to', 'a', 'an', 'by', 'with', 'at', 'from', '&', 'ed.', 'eds', 'eds.', 'de', 'la', 'et']);
/** the key words of a label: from its first segment (before " · ", ": ", "; " or ", "), the two longest words that are
 *  not function words, in their own order (the longest word is the best cheap guess at the topic: "Early Greek
 *  philosophy texts" gives "Greek philosophy", not "Early Greek"); `n` = 1 gives the longest alone */
export function keyWords(t, n = 2) {
  const seg = String(t || '').split(/\s+·\s+|:\s+|;\s+|,\s+/)[0];
  const w = seg.split(/\s+/).map(x => x.replace(/^[("'\[]+|[,.;:)"'\]]+$/g, '')).filter(x => x && !FUNC.has(x.toLowerCase()));
  const keep = new Set(w.map((x, i) => [x.length, -i, i]).sort((a, b) => b[0] - a[0] || b[1] - a[1]).slice(0, n).map(a => a[2]));
  return w.filter((x, i) => keep.has(i)).join(' ');
}
// text widths, cached per font then per string (colour study: two levels, so a lookup does not hash font + text)
let MW = new Map(), MWN = 0;
const mw = (ctx, s) => { const fk = ctx.font + '|' + ctx.letterSpacing; let m = MW.get(fk); if (!m) { m = new Map(); MW.set(fk, m); } let v = m.get(s); if (v === undefined) { if (++MWN > 200000) { MW = new Map(); MWN = 0; m = new Map(); MW.set(fk, m); } v = ctx.measureText(s).width; m.set(s, v); } return v; };
/** colour study: a text cell's layout memoised per 1% step of its hexagon size (and the few things it depends on), so
 *  zooming re-lays out only the cells whose size crossed a step, and the layout stays a pure function of zoom */
let LAYM = new Map(), LAYN = 0;
const layMemo = key => { let m = LAYM.get(key); if (!m) { m = new Map(); LAYM.set(key, m); } if (LAYN > 300000) { LAYM = new Map(); LAYN = 0; m = new Map(); LAYM.set(key, m); } return m; };
const KW = new Map();
const keyWordsM = (t, n) => { const k = n + '|' + t; let v = KW.get(k); if (v === undefined) { if (KW.size > 50000) KW.clear(); v = keyWords(t, n); KW.set(k, v); } return v; };
/** half the width of a pointy-top hexagon of circumradius R at height y from its middle */
const hexHalf = (y, R) => { y = Math.abs(y); return y <= R / 2 ? SQ3 / 2 * R : SQ3 * Math.max(0, R - y); };
/** cut a string with an ellipsis to fit `room` px (ctx.font set) */
function cutTo(ctx, s, room) {
  if (mw(ctx, s) <= room) return s;
  let t = s; while (t.length > 1 && mw(ctx, t + '…') > room) t = t.slice(0, -1).replace(/[\s,;:·/(&-]+$/, '');
  return t.length > 1 ? t + '…' : '';
}
/** Lay words out inside a hexagon of circumradius R, centred on height yc, padded by `pad` from its edge, each line as
 *  wide as the hexagon at the line's narrower edge (lines shorter toward the tips). The fewest lines (up to maxLines)
 *  that hold every word without breaking one; else the deepest block that fits, its last line cut with an ellipsis.
 *  Never hyphenated. Returns { lines: [[text, y]], cut } or null when not even one short line fits. */
function layoutWords(ctx, words, R, pad, yc, lh, maxLines, minRoom) {
  const sp = mw(ctx, ' ');
  let last = null;
  for (let n = 1; n <= maxLines; n++) {
    const top = yc - n * lh / 2, rooms = [];
    for (let i = 0; i < n; i++) rooms.push(2 * Math.min(hexHalf(top + i * lh, R), hexHalf(top + (i + 1) * lh, R)) - 2 * pad);
    if (rooms.some(r => r < minRoom)) break;
    const lines = []; let wi = 0, ok = true;
    for (let i = 0; i < n && wi < words.length; i++) {
      let line = '', lw = 0;
      while (wi < words.length) { const ww = mw(ctx, words[wi]), need = lw ? lw + sp + ww : ww; if (need <= rooms[i]) { line = lw ? line + ' ' + words[wi] : words[wi]; lw = need; wi++; } else break; }
      if (!lw) { ok = false; break; }      // a word wider than its line: this block does not work
      lines.push(line);
    }
    last = { n, top, rooms, ok };
    if (ok && wi >= words.length) return { lines: lines.map((t, i) => [t, top + (i + 0.5) * lh]), cut: false };
  }
  if (!last) return null;
  // the deepest block that fits: fill it, the last line takes the rest of the words and is cut with an ellipsis
  const { n, top, rooms } = last, lines = []; let wi = 0;
  for (let i = 0; i < n && wi < words.length; i++) {
    if (i === n - 1) { lines.push(cutTo(ctx, words.slice(wi).join(' '), rooms[i])); wi = words.length; break; }
    let line = '', lw = 0;
    while (wi < words.length) { const ww = mw(ctx, words[wi]), need = lw ? lw + sp + ww : ww; if (need <= rooms[i]) { line = lw ? line + ' ' + words[wi] : words[wi]; lw = need; wi++; } else break; }
    if (!lw) { lines.push(cutTo(ctx, words[wi], rooms[i])); wi = words.length; break; } else lines.push(line);      // a cut word ends the label
  }
  const out = lines.filter(Boolean).map((t, i) => [t, top + (i + 0.5) * lh]);
  return out.length ? { lines: out, cut: true } : null;
}
/** the audio map's spectral-centroid colours (production audio.js): low = amber, middle = mint, high = sky */
function centroidColour(u8, a) {
  const t = (u8 ?? 128) / 255; let r, g, b;
  if (t < 0.5) { const s = t * 2; r = 245 + (52 - 245) * s; g = 158 + (211 - 158) * s; b = 11 + (153 - 11) * s; } else { const s = (t - 0.5) * 2; r = 52 + 4 * s; g = 211 - 22 * s; b = 153 + 95 * s; }
  return `rgba(${r | 0},${g | 0},${b | 0},${a})`;
}

/** colour study: lay out the text cells of view v ahead of time (fills the layout memo; draws into a scratch canvas),
 *  so a zoom that reaches that size finds its layouts ready */
let WARM = null; const CELLSZ = new Map();
export function warmCellText(theme, F, v, vis) {
  if (!F.text) return; WARM ??= document.createElement('canvas').getContext('2d');
  const L = resolve(theme, v.w), k = v.w / SQ3, gap = Math.max(0, L.gap?.width ?? 0), Ri = Math.max(0.3, k - (gap / 2) / 0.8660254 + (gap < 0.6 ? 0.45 * (1 - gap / 0.6) : 0));
  if (!(L.cellLabel?.opacity > 0.01) || Ri < 14) return;
  drawCellText(WARM, theme, L, F, v, x => (x - v.cx) * k + v.W / 2, y => (y - v.cy) * k + v.H / 2, k, false, vis, Ri);
}
function drawCellText(ctx, theme, L, F, v, sx, sy, k, hlOn, vis, Ri) {
  const fonts = theme.fonts || {}, w = v.w;
  const CT = L.cellTag, CL = L.cellLabel, TI = L.cellTitles, CP = L.clip, PL = L.playing;
  const pillOn = CT && CT.opacity > 0.01 && vis.length < 1500 && Ri >= 20;
  const labelOn = CL && CL.opacity > 0.01 && F.text && vis.length < 1500;
  const titlesOn = TI && TI.opacity > 0.01 && F.titles && vis.length < 400;
  const clipOn = CP && CP.opacity > 0.01 && F.wf;
  // the clip under the crosshair (the view's centre): the nearest cell with a clip within four cells
  let playing = -1;
  if (clipOn && PL && PL.opacity > 0.01) {
    const c0 = cellAt(F, v, v.W / 2, v.H / 2); let best = 1e9;
    for (const i of vis) { if (!F.wf[i]) continue; const d = Math.hypot(F.x[i] - v.cx, F.y[i] - v.cy); if (d < best && d < 7) { best = d; playing = i; } }
    if (c0 >= 0 && F.wf[c0]) playing = c0;
  }
  // pill geometry: bottom centre, centre at 0.66 R; height at most 0.3 R so its top stays below half way
  const pillSize = CT?.size || 11, pillH = pillSize * 1.2 + 2 * (CT?.padY ?? 1.2), pillY = Ri * 0.66, pillFits = pillOn && pillH <= Ri * 0.32 + 0.5;
  const pad = Math.max(3, Ri * 0.12);
  for (const i of vis) {
    if (CT?.skipOpened !== false && (L.pictures?.opacity || 0) > 0.5 && F.members.has(i) && F.memberPages(i)) continue;
    const x = sx(F.x[i]), y = sy(F.y[i]);
    // audio: the clip mark (a dot, a 6-bar or a 32-bar waveform) and the playing state
    let waveTop = null;
    if (clipOn && F.wf[i] && w >= (CP.dotFrom || 5)) {
      const wf = F.wf[i], nb = wf.length - 1, isP = i === playing, col = CP.color === 'centroid' ? null : CP.color;
      const fill = a => (col ? css(col, a) : centroidColour(wf[nb], a));
      ctx.globalAlpha = 1;
      if (CP.content === 'dot') {
        const r = Math.max(1.2, Math.min(4.5, w * 0.13));
        ctx.fillStyle = isP ? css(PL.color, CP.opacity) : fill(0.9 * CP.opacity); ctx.beginPath(); ctx.arc(x, y, r, 0, 6.2832); ctx.fill();
      } else {
        const full = CP.content === 'full', nBars = full ? nb : 6, span = (full ? 0.68 : 0.54) * w, step = span / nBars, bw = Math.max(1, step * (full ? 0.72 : 0.62));
        const maxH = full ? Math.min(w * 0.16, 30) : Math.min(w * 0.2, 12), baseY = y + (labelOn && CL.position === 'upper' ? (full ? -Ri * 0.02 : Ri * 0.16) : Ri * 0.05);
        waveTop = baseY + maxH / 2;
        for (let b = 0; b < nBars; b++) {
          const amp = wf[full ? b : Math.min(nb - 1, Math.floor((b + 0.5) * nb / nBars))] / 255, h = Math.max(1.5, amp * maxH);
          ctx.fillStyle = isP ? (b / nBars <= 0.4 ? css(PL.color, CP.opacity) : css(PL.color, 0.4 * CP.opacity)) : fill(0.88 * CP.opacity);
          ctx.fillRect(x - span / 2 + b * step + (step - bw) / 2, baseY - h / 2, bw, h);
        }
      }
      if (isP && PL.opacity > 0.01) { ctx.strokeStyle = css(PL.color, PL.opacity); ctx.lineWidth = PL.ring || 2; ctx.beginPath(); hexPath(ctx, x, y, Math.max(2, Ri - (PL.ring || 2) / 2)); ctx.stroke(); }
    }
    // a text cell's words
    let labelBottom = null;
    if (labelOn && Ri >= 14) {
      const t = F.text[i], titles = titlesOn && F.titles?.[i]?.length;
      // colour study: the layout as a function of the content mode (memoised per zoom step); the switch from key words
      // to the whole label is a cross-fade over 72 to 83 px (each at its own size), never a jump in type size
      const layFor = CL => {
      const bucket = Math.round(Math.log(Ri) / Math.log(1.01)), memo = layMemo([theme.version, CL.content, CL.position, titles ? 1 : 0, pillFits && CT.opacity > 0.3 ? 1 : 0, CL.readingSize, CL.minSize, CL.size].join('|'));
      let lay = memo.get(i * 4096 + bucket);
      if (lay === undefined) { lay = ((Ri, pad) => {      // laid out at the step's exact size
      const lay1 = size => {      // the label laid out at one type size (null when nothing fits)
        const lh = size * (CL.lineHeight || 1.18);
        ctx.font = `${CL.weight || 600} ${size}px ${fonts.cell || fonts.region}`; ctx.letterSpacing = '0px';
        let yc = 0, maxL = Ri < 50 ? 3 : Ri < 90 ? 4 : 5;
        if (CL.position === 'upper') { yc = -Ri * 0.42; maxL = 2; }
        else if (titles) { maxL = 2; yc = -Ri * 0.58 + lh; }
        else if (pillFits && CT.opacity > 0.3) yc = -Ri * 0.1;
        let lay = null;
        if (CL.content === 'key') {      // one line: the two key words, else the single longest, else nothing (never a cut word)
          for (const kw of [keyWordsM(t, 2), keyWordsM(t, 1)]) { if (!kw) continue; lay = layoutWords(ctx, [kw], Ri, pad, yc, lh, 1, size * 2); if (lay && !lay.cut) break; lay = null; }
        } else {
          lay = layoutWords(ctx, String(t || '').split(/\s+/).filter(Boolean), Ri, pad, yc, lh, maxL, size * 2.4);
          // a label cut inside its first words reads worse than its key words ("Pia…" vs "Piano"): fall back to them
          if (lay?.cut && lay.lines.length <= 2 && lay.lines[lay.lines.length - 1][0].replace('…', '').trim().split(/\s+/).pop().length < 5) {
            lay = null; for (const kw of [keyWordsM(t, 2), keyWordsM(t, 1)]) { if (!kw) continue; lay = layoutWords(ctx, [kw], Ri, pad, yc, lh, 1, size * 2); if (lay && !lay.cut) break; lay = null; }
          }
        }
        return lay && { ...lay, size, lh };
      };
      // Type size: with readingSize, the largest step from readingSize down to minSize at which the whole label fits
      // uncut; if none does, minSize with the ellipsis. So as the hexagon grows the type grows only until the label
      // fits at the reading size and then stays there (never smaller, never larger). Without it: the keyframed size.
      let lay = null;
      if (CL.readingSize) {
        const steps = []; for (let z = CL.readingSize; z >= (CL.minSize || CL.readingSize) - 1e-6; z -= CL.sizeStep || 1) steps.push(+z.toFixed(2));
        if (steps[steps.length - 1] > (CL.minSize || 0) + 1e-6) steps.push(CL.minSize);
        // fitting is monotone in size, so the largest size that fits is found by binary search (3 layouts, not 6)
        let lo = 0, hi = steps.length - 1;
        while (lo <= hi) { const m = (lo + hi) >> 1, L2 = lay1(steps[m]); if (L2 && !L2.cut) { lay = L2; hi = m - 1; } else lo = m + 1; }
        if (!lay) lay = lay1(CL.minSize || CL.readingSize);
      } else lay = lay1(CL.size || 11);
      return lay; })(1.01 ** bucket, Math.max(3, 1.01 ** bucket * 0.12)); memo.set(i * 4096 + bucket, lay); LAYN++; }
      return lay; };
      const wrapW = theme.stops?.wrap ? (typeof theme.stops.wrap === 'object' ? theme.stops.wrap.w : theme.stops.wrap) : 0;
      const tf = CL.content === 'full' && wrapW ? smooth(Math.log(wrapW), Math.log(wrapW * 1.15), Math.log(w)) : 1;
      // a cell's type size moves at most 0.5 px per zoom step toward the size that fits (a wrap that suddenly fits must
      // not make the type leap), for the key words and the whole label each
      const stepped = C2 => {
        const nat = layFor(C2); if (!nat || ctx === WARM) return nat;
        const bucket = Math.round(Math.log(Ri) / Math.log(1.01)), key = theme.version, last = CELLSZ.get(C2.content + i);
        let lay = nat;
        if (last && last[2] === key && Math.abs(last[1] - bucket) <= 12 && Math.abs(nat.size - last[0]) > 0.5) {
          const sz = last[0] + Math.sign(nat.size - last[0]) * 0.5; lay = layFor({ ...C2, readingSize: sz, minSize: sz }) || layFor({ ...C2, readingSize: last[0], minSize: last[0] }) || nat;
        }
        if (lay) { CELLSZ.set(C2.content + i, [lay.size, bucket, key]); if (CELLSZ.size > 100000) CELLSZ.clear(); }
        return lay;
      };
      const parts = tf < 1 ? [[stepped({ ...CL, content: 'key' }), 1 - tf, 'k'], [stepped(CL), tf, '']] : [[stepped(CL), 1, CL.content === 'key' ? 'k' : '']];
      for (const [lay, pa, tag] of parts) {
      if (pa < 0.01) continue;
      const size = lay?.size || CL.size || 11, lh = lay?.lh || size * 1.18;
      if (lay) { ctx.font = `${CL.weight || 600} ${size}px ${fonts.cell || fonts.region}`; if (ctx !== WARM) globalThis.__labelLog?.push(['c' + i + tag, size]); }
      if (lay) {
        ctx.fillStyle = css(CL.color || '#fff', CL.opacity * pa); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        for (const [s2, dy] of lay.lines) ctx.fillText(s2, x, y + dy);
        labelBottom = lay.lines[lay.lines.length - 1][1] + lh / 2;
        if (CL.count === 'line') {      // production: the count under the text, smaller and quieter
          const cs = Math.max(8.5, size * 0.8); ctx.font = `500 ${cs}px ${fonts.cell || fonts.region}`; ctx.fillStyle = css(CL.color || '#fff', CL.opacity * 0.68 * pa);
          ctx.fillText(fmt(F.count[i]), x, y + labelBottom + size * 0.2 + cs * 0.62);
        }
      }
      }
      // the first titles under the label, one line each, cut with an ellipsis, above the pill
      if (titles && labelBottom !== null) {
        const ts = TI.size || 10.5, tlh = ts * 1.28; ctx.font = `${TI.weight || 400} ${ts}px ${fonts.cell || fonts.region}`;
        let ty = Math.max(labelBottom, waveTop ?? -1e9) + ts * 0.9; const stop = (pillFits ? pillY - pillH / 2 : Ri * 0.8) - 3, max = TI.max || 4;
        ctx.fillStyle = css(TI.color || CL.color, TI.opacity * 0.92);
        for (let j = 0; j < Math.min(max, F.titles[i].length) && ty + tlh / 2 <= stop; j++, ty += tlh) {
          const room = 2 * Math.min(hexHalf(ty - tlh / 2, Ri), hexHalf(ty + tlh / 2, Ri)) - 2 * pad; const s3 = cutTo(ctx, F.titles[i][j], room);
          if (s3) ctx.fillText(s3, x, y + ty);
        }
      }
    }
    // the count pill
    if (pillFits) {
      ctx.font = `${CT.weight || 600} ${pillSize}px ${fonts.tag}`; ctx.letterSpacing = `${(CT.tracking || 0) * pillSize}px`;
      const n = F.count[i], c0 = CT.format === 'short' ? shortCount(n) : CT.format === 'pad' ? String(n).padStart(3, '0') : fmt(n), room = 2 * hexHalf(pillY + pillH / 2, Ri) - 4;
      const t = c0, tw = mw(ctx, t) + 2 * (CT.padX ?? 5);      // the count only (coordinates live in the hover readout)
      const ty = y + pillY;
      if (tw > room) continue;      // not even the count fits: leave it out
      plate(ctx, { ...CT, plateRadius: Math.min(CT.plateRadius ?? 8, pillH / 2) }, x, ty, tw, pillH, CT.opacity);
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.globalAlpha = CT.opacity;
      ctx.fillStyle = (hlOn && L.highlight?.opacity > 0 && F.sel[i] >= 0.5 && CT.litColor) ? CT.litColor : (CT.color || '#fff'); ctx.fillText(t, x, ty + 0.5); ctx.globalAlpha = 1;
    }
  }
  ctx.letterSpacing = '0px'; ctx.globalAlpha = 1;
  // the crosshair (audio): thin hairlines through the view's centre on a contrasting backing, a gap around the centre
  if (clipOn && PL && PL.opacity > 0.01 && PL.crosshair !== false) {
    const cx0 = v.W / 2, cy0 = v.H / 2, g = Math.max(14, Math.min(44, w * 0.72));
    const cross = (c, lw) => { ctx.strokeStyle = c; ctx.lineWidth = lw; ctx.beginPath(); ctx.moveTo(0, cy0); ctx.lineTo(cx0 - g, cy0); ctx.moveTo(cx0 + g, cy0); ctx.lineTo(v.W, cy0); ctx.moveTo(cx0, 0); ctx.lineTo(cx0, cy0 - g); ctx.moveTo(cx0, cy0 + g); ctx.lineTo(cx0, v.H); ctx.stroke(); ctx.beginPath(); ctx.arc(cx0, cy0, g, 0, 6.2832); ctx.stroke(); };
    cross(css(PL.backing || '#000000', 0.35 * PL.opacity), 3); cross(css(PL.cross || PL.color, 0.55 * PL.opacity), 1);
  }
}

/** one legend cell: cell i of F drawn at (x, y) with circumradius R as the theme draws it at zoom w, its highlight
 *  forced to `sel` (null: highlights off) and its count position forced to `cw` (null: its own) */
export function legendCell(ctx, F, theme, i, x, y, R, w, { sel = null, cw = null, thumb = true } = {}) {
  useScale(F, theme);
  const L = resolve(theme, w), s0 = F.sel[i], c0 = F.cw[i];
  if (sel !== null) F.sel[i] = sel; if (cw !== null) F.cw[i] = cw;
  const hlOn = sel !== null, gap = L.gap?.width || 0, Ri = R - gap / 2 / 0.866, rad = (L.fill?.radius || 0) * R / (w / SQ3);
  ctx.save();
  if (gap > 0.05) { ctx.fillStyle = css(L.land?.color && L.land.color[0] === '#' ? L.land.color : theme.palette.land); ctx.beginPath(); hexPath(ctx, x, y, R); ctx.fill(); }
  ctx.fillStyle = rgbStr(cellColour(theme, L, F, i, hlOn)); ctx.beginPath(); tilePath(ctx, x, y, Ri, rad); ctx.fill();
  const T = L.thumb || {};
  const lth = thumb && T.opacity > 0.01 ? (F.thumb('96', i) ? [F.thumb('96', i), 96] : F.thumb('32', i) ? [F.thumb('32', i), 32] : null) : null;
  if (lth) {
    const mat = T.inset || 0, Rt = Ri - mat / 0.866, side = 2 * Rt;
    if (mat > 0.05 && T.matColor) { ctx.fillStyle = T.matColor; ctx.beginPath(); tilePath(ctx, x, y, Ri, rad); ctx.fill(); }
    ctx.save(); ctx.beginPath(); tilePath(ctx, x, y, Rt, T.radius ?? rad); ctx.clip(); ctx.globalAlpha = T.opacity;
    ctx.drawImage(lth[0][0], lth[0][1], lth[0][2], lth[1], lth[1], x - side / 2, y - side / 2, side, side);
    if ((T.saturation ?? 1) < 0.999) { ctx.globalCompositeOperation = 'saturation'; ctx.globalAlpha = T.opacity * (1 - T.saturation); ctx.fillStyle = '#808080'; ctx.fillRect(x - side / 2, y - side / 2, side, side); ctx.globalCompositeOperation = 'source-over'; }
    if (hlOn && L.highlight?.opacity > 0) dimOverlay(ctx, theme, L.highlight, F, i, T.opacity * L.highlight.opacity, x - side / 2, y - side / 2, side);
    ctx.restore();
  }
  if (hlOn && L.highlight?.edge > 0 && F.sel[i] >= 0.5) { ctx.strokeStyle = css(L.highlight.litColor || theme.palette.accent); ctx.lineWidth = L.highlight.edge; ctx.beginPath(); tilePath(ctx, x, y, Ri - L.highlight.edge / 2, rad); ctx.stroke(); }
  if (hlOn && L.highlight?.hatch > 0 && F.sel[i] < 0.3) { ctx.fillStyle = ctx.createPattern(hatchTile(L.highlight.hatchColor || '#000', L.highlight.hatchGap || 6), 'repeat'); ctx.globalAlpha = L.highlight.hatch; ctx.beginPath(); tilePath(ctx, x, y, Ri, rad); ctx.fill(); ctx.globalAlpha = 1; }
  ctx.restore();
  F.sel[i] = s0; F.cw[i] = c0;
}

/** the cell under screen point (px, py), or -1 */
export function cellAt(F, v, px, py) {
  const k = v.w / SQ3, mx = (px - v.W / 2) / k + v.cx, my = (py - v.H / 2) / k + v.cy;
  const r = my / 1.5, q = mx / SQ3 - r / 2;
  // cube rounding
  let x = q, z = r, y = -x - z, rx = Math.round(x), ry = Math.round(y), rz = Math.round(z);
  const dx = Math.abs(rx - x), dy = Math.abs(ry - y), dz = Math.abs(rz - z);
  if (dx > dy && dx > dz) rx = -ry - rz; else if (dy > dz) ry = -rx - rz; else rz = -rx - ry;
  return F.at.get(rx * 65536 + rz) ?? -1;
}
