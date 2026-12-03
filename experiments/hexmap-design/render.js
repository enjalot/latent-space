/** render: draws a fixture under a theme with Canvas 2D. Every visual decision comes from the theme (themes/*.js),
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
  F.fam = new Uint8Array(n); F.at = new Map();
  const P = Math.log1p(man.count.p995_bundle), facet = man.highlight.kind === 'facet';
  for (let i = 0; i < n; i++) {
    F.x[i] = SQ3 * (F.q[i] + F.r[i] / 2); F.y[i] = 1.5 * F.r[i];
    const c = cells.rgb[i]; F.col[i * 3] = c >> 16; F.col[i * 3 + 1] = (c >> 8) & 255; F.col[i * 3 + 2] = c & 255;
    F.cw[i] = Math.min(1, Math.log1p(F.count[i]) / P);       // the production density scale (block-worker.js)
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
  F.t32 = await loadImg(base + man.thumbs['32'].files[0]);
  F.t96 = await Promise.all(man.thumbs['96'].files.map(f => loadImg(base + f)));
  F.members = new Map();
  for (const [k, m] of Object.entries(man.members)) F.members.set(+k, { ...m, img: null, layout: layoutFor(m.n) });
  F.loadMembers = () => Promise.all([...F.members.values()].map(m => m.img ? m.img : loadImg(base + m.file).then(im => (m.img = im)))).catch(e => console.warn(e));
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
  if (f.tint && f.tintMix) c = mixRGB(c, rgb(f.tint), f.tintMix);
  const dOp = d?.opacity ?? 0;
  if (d && d.fill && dOp) c = mixRGB(c, ramp(theme.density.stops, F.cw[i]), d.fill * dOp);
  if (d && d.tone && dOp) { const f = 1 + d.tone * dOp * 1.5 * (0.75 - F.cw[i]); /* print tone: lighter below 0.75 (the typical cell), darker above */ c = [Math.min(255, c[0] * f), Math.min(255, c[1] * f), Math.min(255, c[2] * f)]; }
  if (d && d.light && dOp) { const cl = 1 + ((0.42 + 0.58 * F.cw[i]) - 1) * d.light * dOp; c = [c[0] * cl, c[1] * cl, c[2] * cl]; }
  if (hlOn && h && h.opacity > 0) {
    const sel = 1 - (1 - F.sel[i]) * h.opacity;
    if (h.style === 'grey') { const g = Math.min(lum(c), 204) * (h.dim ?? 0.24) * 1.25; c = mixRGB([g, g, g], c, sel); }
    else { const w = rgb(h.washColor || theme.palette.land); const keep = h.dim ?? 0.3; const g = lum(c); const grey = mixRGB([g, g, g], c, 0.25); c = mixRGB(mixRGB(w, grey, keep), c, sel); }
    if (h.glow && F.sel[i] > 0) c = mixRGB(c, rgb(h.litColor || theme.palette.accent), h.glow * F.sel[i] * h.opacity);
  }
  return c;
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
export function draw(ctx, F, theme, v, o = {}) {
  const { W, H, dpr } = v, w = v.w, k = w / SQ3, L = resolve(theme, w), hlOn = !!o.highlight;
  const sx = x => (x - v.cx) * k + W / 2, sy = y => (y - v.cy) * k + H / 2;
  const toMap = () => ctx.setTransform(k * dpr, 0, 0, k * dpr, (W / 2 - v.cx * k) * dpr, (H / 2 - v.cy * k) * dpr);
  const toScreen = () => ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const pal = theme.palette, stats = { cells: 0, thumbs: 0, labels: 0 };
  toScreen(); ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over'; ctx.setLineDash([]); ctx.lineJoin = 'round'; ctx.lineCap = 'butt';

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
  const FB = L.familyBorder;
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
    const nR = Math.round(CO.ripples || 0);
    if (nR > 0) {
      // water lines: rings at fixed screen distances from the coast, drawn outermost first on a scratch canvas (each
      // ring's inside is cut away before the next smaller ring is drawn), then laid over the water
      const S = scratch(ctx.canvas.width, ctx.canvas.height), s = S.getContext('2d');
      s.setTransform(1, 0, 0, 1, 0, 0); s.clearRect(0, 0, S.width, S.height);
      s.setTransform(k * dpr, 0, 0, k * dpr, (W / 2 - v.cx * k) * dpr, (H / 2 - v.cy * k) * dpr); s.lineJoin = 'round';
      for (let j = nR; j >= 1; j--) {
        const off = (CO.rippleStart ?? 2) + (j - 1) * (CO.rippleGap ?? 4), rw = CO.rippleWidth ?? 0.8;
        s.globalCompositeOperation = 'source-over'; s.lineWidth = (2 * off + rw) / k;
        s.strokeStyle = css(CO.rippleColor || CO.color, (CO.rippleAlpha ?? 0.5) * (1 - (j - 1) / (nR + 0.5))); s.stroke(F.allLand);
        s.globalCompositeOperation = 'destination-out'; s.lineWidth = (2 * off - rw) / k; s.strokeStyle = '#000'; s.stroke(F.allLand);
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
  const fillA = L.fill?.opacity ?? 0, landA = L.land?.opacity ?? 0;
  const vis = [], mx = k * 1.2;
  if (fillA > 0.005 || landA > 0.005) for (let i = 0; i < F.n; i++) { const x = sx(F.x[i]), y = sy(F.y[i]); if (x > -mx && x < W + mx && y > -mx && y < H + mx) vis.push(i); }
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
      const x = sx(F.x[i]), y = sy(F.y[i]), c = cellColour(theme, L, F, i, hlOn);
      ctx.fillStyle = rgbStr(c, fillA); ctx.beginPath(); tilePath(ctx, x, y, Ri, rad); ctx.fill();
    }
    if (thumbA > 0.005 && Ri > 2) {
      const mat = Math.max(0, T.inset || 0), Rt = Math.max(1, Ri - mat / 0.8660254), dev = 2 * Rt * dpr;
      const use96 = dev > 34, side = 2 * Rt, trad = T.radius ?? rad;
      const sat = T.saturation ?? 1, dl = (D.light || 0) * (D.opacity ?? 1) * (T.countLight ?? 1);
      ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
      for (const i of vis) {
        const x = sx(F.x[i]), y = sy(F.y[i]);
        if (opened && F.members.get(i)?.img) continue;      // drawn as its pictures below
        if (mat > 0.05 && T.matColor) { ctx.globalAlpha = thumbA; ctx.fillStyle = T.matColor; ctx.beginPath(); tilePath(ctx, x, y, Ri, rad); ctx.fill(); }
        ctx.save(); ctx.beginPath(); tilePath(ctx, x, y, Rt, trad); ctx.clip();
        ctx.globalAlpha = thumbA;
        if (use96) { const per = F.man.thumbs['96'].per_page, pg = Math.floor(i / per), s = i % per; ctx.drawImage(F.t96[pg], (s % 32) * 96, Math.floor(s / 32) * 96, 96, 96, x - side / 2, y - side / 2, side, side); }
        else ctx.drawImage(F.t32, (i % 64) * 32, Math.floor(i / 64) * 32, 32, 32, x - side / 2, y - side / 2, side, side);
        if (sat < 0.999) { ctx.globalCompositeOperation = 'saturation'; ctx.globalAlpha = thumbA * (1 - sat); ctx.fillStyle = '#808080'; ctx.fillRect(x - side / 2, y - side / 2, side, side); ctx.globalCompositeOperation = 'source-over'; }
        if (T.tint && T.tintMix) { ctx.globalAlpha = thumbA * T.tintMix; ctx.fillStyle = T.tint; ctx.fillRect(x - side / 2, y - side / 2, side, side); }
        if (dl > 0.001) { const cl = 1 + ((0.42 + 0.58 * F.cw[i]) - 1) * dl; ctx.globalAlpha = thumbA * (1 - cl); ctx.fillStyle = '#000'; ctx.fillRect(x - side / 2, y - side / 2, side, side); }
        if (hlA > 0.005) dimOverlay(ctx, theme, HL, F, i, thumbA * hlA, x - side / 2, y - side / 2, side);
        ctx.restore(); stats.thumbs++;
      }
      ctx.globalAlpha = 1;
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
  if (RB && RB.opacity > 0.005) {
    toMap(); ctx.lineJoin = 'round';
    if (RB.band > 0) F.regionPath.forEach((p, r) => {
      ctx.save(); ctx.clip(p); ctx.lineWidth = 2 * RB.band / k;
      ctx.strokeStyle = css(RB.bandColor === 'family' || !RB.bandColor ? pal.families[F.man.regions[r].family] : RB.bandColor, RB.opacity * (RB.bandOpacity ?? 0.4)); ctx.stroke(p); ctx.restore();
    });
    if (RB.width > 0) {
      if (RB.casing > 0) { ctx.lineWidth = (RB.width + 2 * RB.casing) / k; ctx.strokeStyle = css(RB.casingColor || pal.water, RB.opacity * (RB.casingOpacity ?? 0.6)); ctx.stroke(F.allLand); }
      ctx.lineWidth = RB.width / k; ctx.setLineDash(RB.dash ? RB.dash.map(d => d / k) : []);
      if (RB.color === 'family') F.regionPath.forEach((p, r) => { ctx.strokeStyle = css(pal.families[F.man.regions[r].family], RB.opacity); ctx.stroke(p); });
      else { ctx.strokeStyle = css(RB.color || '#ffffff', RB.opacity); ctx.stroke(F.allLand); }
      ctx.setLineDash([]);
    }
    toScreen();
  }
  // 7. family borders (the line, over coasts)
  if (FB && FB.opacity > 0.005 && FB.width > 0) {
    toMap(); ctx.lineJoin = 'round';
    F.countryPath.forEach((p, f) => {
      if (FB.casing > 0) { ctx.setLineDash([]); ctx.lineWidth = (FB.width + 2 * FB.casing) / k; ctx.strokeStyle = css(FB.casingColor || pal.water, FB.opacity * (FB.casingOpacity ?? 0.5)); ctx.stroke(p); }
      ctx.lineWidth = FB.width / k; ctx.setLineDash(FB.dash ? FB.dash.map(d => d / k) : []);
      ctx.strokeStyle = css(FB.color === 'family' ? pal.families[f] : (FB.color || '#ffffff'), FB.opacity); ctx.stroke(p);
    });
    ctx.setLineDash([]); toScreen();
  }

  // 8. a cell's own pictures (innermost zoom)
  if (opened && fillA > 0.005) {
    const PI = L.pictures;
    for (const i of vis) {
      const m = F.members.get(i); if (!m?.img) continue;
      const x = sx(F.x[i]), y = sy(F.y[i]);
      ctx.globalAlpha = opened; ctx.fillStyle = PI.bg || pal.land; ctx.beginPath(); tilePath(ctx, x, y, Ri, rad); ctx.fill();
      const lay = m.layout, P = lay.pts.length, s = lay.s * k, g = Math.min(PI.gap ?? 1, s * 0.2);
      const order = Array.from({ length: m.n }, (_, j) => j).sort((a, b) => m.slot[a] - m.slot[b] || a - b);
      order.forEach((j, rank) => {
        const rc = m.rects[j]; if (!rc) return; const p = lay.pts[Math.floor(rank * P / m.n)];
        const cx = x + p[0] * k, cy = y + p[1] * k, box = s - g, f = box / Math.max(rc[2], rc[3]), dw = rc[2] * f, dh = rc[3] * f;
        ctx.save();
        if (PI.radius > 0.3) { ctx.beginPath(); ctx.roundRect(cx - dw / 2, cy - dh / 2, dw, dh, Math.min(PI.radius, dw / 4)); ctx.clip(); }
        ctx.drawImage(m.img, rc[0], rc[1], rc[2], rc[3], cx - dw / 2, cy - dh / 2, dw, dh);
        if (hlA > 0.005) { const lit = F.man.highlight.kind === 'additions' ? (m.coll[j] !== 0 ? 1 : 0) : F.sel[i]; dimOverlay(ctx, theme, HL, { sel: [lit] }, 0, opened * hlA, cx - dw / 2, cy - dh / 2, Math.max(dw, dh)); }
        ctx.restore();
      });
      ctx.globalAlpha = 1;
    }
  }

  // 9. density markers (pips) inside cells
  if ((D.markers || 0) * (D.opacity ?? 1) > 0.005 && fillA > 0.005) drawPips(ctx, theme, D, F, vis, sx, sy, k, Ri);

  // 10. names
  if (o.labels !== false) stats.labels = drawLabels(ctx, theme, L, F, v, sx, sy, k, hlOn, vis, Ri);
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
    const p = ctx.createPattern(paperTile(), 'repeat'); p.setTransform(new DOMMatrix([0.5, 0, 0, 0.5, ((W / 2 - v.cx * k) % 128), ((H / 2 - v.cy * k) % 128)]));
    ctx.globalAlpha = a; ctx.fillStyle = p; ctx.fillRect(0, 0, W, H); ctx.globalAlpha = 1; return;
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

function drawLabels(ctx, theme, L, F, v, sx, sy, k, hlOn, vis, Ri) {
  const w = v.w, fonts = theme.fonts || {}; let shown = 0;
  // names are thinned against each other, most pictures first (production bakes this per zoom; a patch's own anchors need it live)
  const placed = [], free = (x, y, bw, bh) => { const b = [x - bw / 2 - 3, y - bh / 2 - 3, x + bw / 2 + 3, y + bh / 2 + 3]; if (placed.some(p => b[0] < p[2] && b[2] > p[0] && b[1] < p[3] && b[3] > p[1])) return false; placed.push(b); return true; };
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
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
    if (a > 0.3 && !free(x, y + extra / 2, bw, bh + extra)) continue;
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
    if (a > 0.3 && !free(x, y + extra / 2, bw, bh + extra)) continue;
    plate(ctx, RL, x, y + extra / 2, bw, bh + extra, a);
    const col = hlOn && reg.state === 'new' && L.highlight?.labelColor && L.highlight.opacity > 0 ? L.highlight.labelColor : RL.color;
    textBlock(ctx, RL, lines, x, y, size, a, col);
    if (ro > 0.01) {
      setFont(ctx, { ...RL, weight: 400, italic: false, tracking: RL.readoutTracking ?? 0.06 }, fonts.tag || fonts.region, rs);
      textBlock(ctx, RL, [`${fmt(reg.n_cells)} CELLS · ${fmt(F.regionCount[reg.i])}`], x, y + bh / 2 + rs * 0.3, rs, ro, RL.readoutColor || RL.color);
    }
    shown++;
  }
  // cell tags (count, coordinates)
  const CT = L.cellTag;
  if (CT && CT.opacity > 0.01 && vis.length < 1500) {
    const size = CT.size || 11; setFont(ctx, CT, fonts.tag, size);
    for (const i of vis) {
      if (CT.skipOpened !== false && (L.pictures?.opacity || 0) > 0.5 && F.members.get(i)?.img) continue;
      const x = sx(F.x[i]), y = sy(F.y[i]), pos = CT.position || 'bottom';
      const t = CT.format === 'pad' ? String(F.count[i]).padStart(3, '0') : CT.format === 'words' ? `${fmt(F.count[i])} pictures` : fmt(F.count[i]);
      const lines = CT.coords ? [t, `${F.q[i]}:${F.r[i]}`] : [t];
      const lh = size * 1.2, tw = Math.max(...lines.map(s => ctx.measureText(s).width)) + 2 * (CT.padX ?? 4), th = lines.length * lh + 2 * (CT.padY ?? 1.5);
      let tx = x, ty = y + Ri * 0.58;
      if (pos === 'top') ty = y - Ri * 0.58; else if (pos === 'center') ty = y;
      else if (pos === 'corner') { tx = x - Ri * 0.866 + tw / 2 + Ri * 0.12; ty = y - Ri * 0.32 + th / 2; ctx.textAlign = 'center'; }
      plate(ctx, CT, tx, ty, tw, th, CT.opacity);
      textBlock(ctx, CT, lines, tx, ty, size, CT.opacity, (hlOn && L.highlight?.opacity > 0 && F.sel[i] >= 0.5 && CT.litColor) ? CT.litColor : CT.color);
    }
  }
  ctx.letterSpacing = '0px';
  return shown;
}

/** one legend cell: cell i of F drawn at (x, y) with circumradius R as the theme draws it at zoom w, its highlight
 *  forced to `sel` (null: highlights off) and its count position forced to `cw` (null: its own) */
export function legendCell(ctx, F, theme, i, x, y, R, w, { sel = null, cw = null, thumb = true } = {}) {
  const L = resolve(theme, w), s0 = F.sel[i], c0 = F.cw[i];
  if (sel !== null) F.sel[i] = sel; if (cw !== null) F.cw[i] = cw;
  const hlOn = sel !== null, gap = L.gap?.width || 0, Ri = R - gap / 2 / 0.866, rad = (L.fill?.radius || 0) * R / (w / SQ3);
  ctx.save();
  if (gap > 0.05) { ctx.fillStyle = css(L.land?.color && L.land.color[0] === '#' ? L.land.color : theme.palette.land); ctx.beginPath(); hexPath(ctx, x, y, R); ctx.fill(); }
  ctx.fillStyle = rgbStr(cellColour(theme, L, F, i, hlOn)); ctx.beginPath(); tilePath(ctx, x, y, Ri, rad); ctx.fill();
  const T = L.thumb || {};
  if (thumb && T.opacity > 0.01) {
    const mat = T.inset || 0, Rt = Ri - mat / 0.866, side = 2 * Rt;
    if (mat > 0.05 && T.matColor) { ctx.fillStyle = T.matColor; ctx.beginPath(); tilePath(ctx, x, y, Ri, rad); ctx.fill(); }
    ctx.save(); ctx.beginPath(); tilePath(ctx, x, y, Rt, T.radius ?? rad); ctx.clip(); ctx.globalAlpha = T.opacity;
    const per = F.man.thumbs['96'].per_page, pg = Math.floor(i / per), s = i % per;
    ctx.drawImage(F.t96[pg], (s % 32) * 96, Math.floor(s / 32) * 96, 96, 96, x - side / 2, y - side / 2, side, side);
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
