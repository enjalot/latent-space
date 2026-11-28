/** map2d viewer: a pan-and-zoom map of a map2d-1 bundle (studies/map2d/BRIEF.md).
 *  #bundle=<name>&x=<centre x>&y=<centre y>&z=<log2(px per map unit / 512)>&show=<0|1|2>&off=<collection keys>
 *  window.map2d exposes state for scripted checks (shots.mjs). */
import { openBundle, stats, totalBytes, DATA_ROOT } from './bundle.js';
import { createRenderer } from './gl.js';
import { createTiles } from './tiles.js';

// Page-level names for bundles (data names stay in the manifest); pairs = the toggle between a map and its update.
const TITLES = {
  'monet2d-base': 'MONET: 19.3 million images by likeness',
  'monet2d-surgery-r6': 'MONET plus seven collections added later',
  'fixture-2m': 'Test map: 2 million MONET images (rough layout)',
  'viewer-synth': 'Synthetic test map (positions are random)',
};
const PAIRS = { 'monet2d-base': 'monet2d-surgery-r6', 'monet2d-surgery-r6': 'monet2d-base' };
const VERSION_LABEL = { 'monet2d-base': 'Original', 'monet2d-surgery-r6': 'After the additions' };
const DEFAULTS = ['monet2d-surgery-r6', 'monet2d-base', 'fixture-2m', 'viewer-synth'];

const $ = id => document.getElementById(id);
const phone = matchMedia('(pointer: coarse)').matches;
const fmt = n => n.toLocaleString('en-US');
const about = n => (n >= 1e6 ? `${(n / 1e6).toPrecision(n >= 1e7 ? 3 : 2)} million` : n >= 1000 ? fmt(Math.round(n / (n >= 1e4 ? 1000 : 100)) * (n >= 1e4 ? 1000 : 100)) : fmt(Math.round(n)));

const canvas = $('map'), over = $('overlay'), ctx = over.getContext('2d');
const R = createRenderer(canvas);
let B = null, T = null, W = innerWidth, H = innerHeight, DPR = Math.min(devicePixelRatio || 1, 2);
const cam = { cx: 0.5, cy: 0.5, k: 1 };
const state = { mode: 0, off: new Set(), names: true, sel: null, ready: false };
let dirty = true, anim = null, overview = null;
const M = window.map2d = { cam, state, stats, frames: [], cpu: [], get B() { return B; }, get T() { return T; } };

function resize() {
  W = innerWidth; H = innerHeight; R.resize(W, H, DPR);
  over.width = Math.round(W * DPR); over.height = Math.round(H * DPR); over.style.width = W + 'px'; over.style.height = H + 'px';
  dirty = true;
}
addEventListener('resize', resize); resize();

// ---- camera -----------------------------------------------------------------------------------------------------
const kMin = () => Math.min(W, H) * 0.5;
// Zoom limit: a deepest square fills about 0.6 of the screen; inside a square whose pictures are spread out, until one
// picture is about 240 px. The hard ceiling (for links into a spot before it has loaded) uses the largest square.
const kBase = () => (B ? 2 ** B.D : 4096) * Math.max(W, H) * 0.6;
const kCeil = () => (B ? 2 ** B.D * Math.ceil(Math.sqrt(B.manifest.leaves?.leaf_rows_max || 64)) * 240 : 1e9);
function kMax(mx = cam.cx, my = cam.cy) {
  const L = T?.leafAt(mx, my);
  return Math.min(kCeil(), Math.max(kBase(), L ? 2 ** L.rec.d * L.g * 240 : 0));
}
const clampCam = (cap = kCeil()) => {
  cam.k = Math.min(cap, Math.max(kMin(), cam.k));
  cam.cx = Math.min(1.05, Math.max(-0.05, cam.cx)); cam.cy = Math.min(1.05, Math.max(-0.05, cam.cy));
};
const toMap = (sx, sy) => [cam.cx + (sx - W / 2) / cam.k, cam.cy + (sy - H / 2) / cam.k];
const sideBar = () => (W > 900 ? 356 : 0);       // on wide screens the options box sits over the left of the map
const fitK = () => Math.min(W - sideBar(), H) * 0.96;
const homeView = () => { const k = fitK(); return { cx: 0.5 - sideBar() / 2 / k, cy: 0.5, k }; };
function zoomAt(sx, sy, f) {
  const [mx, my] = toMap(sx, sy), cap = kMax(mx, my);
  if (f > 1 && cam.k >= cap) return;
  cam.k = Math.min(f > 1 ? cap : Infinity, cam.k * f); clampCam();
  cam.cx = mx - (sx - W / 2) / cam.k; cam.cy = my - (sy - H / 2) / cam.k; clampCam(); changed();
}
function flyTo(t, ms = 650) {
  const a = { ...cam }, b = { cx: t.cx, cy: t.cy, k: Math.min(kMax(t.cx, t.cy), Math.max(kMin(), t.k)) };
  anim = { a, b, t0: performance.now(), ms };
  dirty = true;
}
function stepAnim(now) {
  if (!anim) return;
  const { a, b, t0, ms } = anim; let u = Math.min(1, (now - t0) / ms); u = u < .5 ? 2 * u * u : 1 - (-2 * u + 2) ** 2 / 2;
  const k = Math.exp(Math.log(a.k) + (Math.log(b.k) - Math.log(a.k)) * u);
  // keep the motion steady on screen: the centre moves in proportion to 1/k when the scale changes a lot
  const f = Math.abs(Math.log(b.k / a.k)) > 0.1 ? (1 / k - 1 / a.k) / (1 / b.k - 1 / a.k) : u;
  cam.k = k; cam.cx = a.cx + (b.cx - a.cx) * f; cam.cy = a.cy + (b.cy - a.cy) * f;
  if (u >= 1) anim = null;
  changed();
}
const fitRect = (x0, y0, x1, y1, pad = 1.25) => ({ cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, k: Math.min(W / ((x1 - x0) * pad), (H - (phone ? H * 0.25 : 0)) / ((y1 - y0) * pad)) });

// ---- hash -------------------------------------------------------------------------------------------------------
let hashTimer = 0;
function writeHash() {
  clearTimeout(hashTimer);
  hashTimer = setTimeout(() => {
    const p = new URLSearchParams();
    p.set('bundle', B.name); p.set('x', cam.cx.toFixed(7)); p.set('y', cam.cy.toFixed(7)); p.set('z', Math.log2(cam.k / 512).toFixed(3));
    if (state.mode) p.set('show', state.mode);
    if (state.off.size) p.set('off', [...state.off].join(','));
    history.replaceState(history.state, '', '#' + p.toString());
  }, 250);
}
const readHash = () => Object.fromEntries(new URLSearchParams(location.hash.slice(1)));
function changed() { dirty = true; if (B) writeHash(); }

// ---- input ------------------------------------------------------------------------------------------------------
const ptrs = new Map(); let gesture = null, lastTap = null, tapTimer = 0;
canvas.addEventListener('pointerdown', e => {
  canvas.setPointerCapture(e.pointerId); ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
  anim = null; hideHint();
  if (ptrs.size === 1) gesture = { kind: 'pan', x: e.clientX, y: e.clientY, moved: 0, t: performance.now() };
  else if (ptrs.size === 2) { const [p, q] = [...ptrs.values()]; gesture = { kind: 'pinch', d: Math.hypot(p.x - q.x, p.y - q.y), mx: (p.x + q.x) / 2, my: (p.y + q.y) / 2, moved: 99 }; }
});
canvas.addEventListener('pointermove', e => {
  if (!ptrs.has(e.pointerId)) return;
  const prev = ptrs.get(e.pointerId); ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (!gesture) return;
  if (gesture.kind === 'pan' && ptrs.size === 1) {
    const dx = e.clientX - prev.x, dy = e.clientY - prev.y; gesture.moved += Math.abs(dx) + Math.abs(dy);
    if (gesture.moved > 6) canvas.classList.add('dragging');
    cam.cx -= dx / cam.k; cam.cy -= dy / cam.k; clampCam(); changed();
  } else if (gesture.kind === 'pinch' && ptrs.size === 2) {
    const [p, q] = [...ptrs.values()], d = Math.hypot(p.x - q.x, p.y - q.y), mx = (p.x + q.x) / 2, my = (p.y + q.y) / 2;
    cam.cx -= (mx - gesture.mx) / cam.k; cam.cy -= (my - gesture.my) / cam.k;
    zoomAt(mx, my, d / gesture.d); gesture.d = d; gesture.mx = mx; gesture.my = my;
  }
});
const endPtr = e => {
  if (!ptrs.has(e.pointerId)) return;
  ptrs.delete(e.pointerId); canvas.classList.remove('dragging');
  if (gesture?.kind === 'pan' && ptrs.size === 0 && gesture.moved < 8 && performance.now() - gesture.t < 500 && e.type === 'pointerup') tap(e.clientX, e.clientY);
  if (ptrs.size === 0) gesture = null;
  else if (ptrs.size === 1) { const [p] = [...ptrs.values()]; gesture = { kind: 'pan', x: p.x, y: p.y, moved: 99, t: 0 }; }
};
canvas.addEventListener('pointerup', endPtr); canvas.addEventListener('pointercancel', endPtr);
canvas.addEventListener('wheel', e => {
  e.preventDefault(); anim = null; hideHint();
  const dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY;
  zoomAt(e.clientX, e.clientY, Math.exp(-dy * (e.ctrlKey ? 0.01 : 0.0018)));
}, { passive: false });
function tap(sx, sy) {
  const now = performance.now();
  if (lastTap && now - lastTap.t < 320 && Math.hypot(sx - lastTap.x, sy - lastTap.y) < 30) {   // double tap / double click: zoom in
    clearTimeout(tapTimer); lastTap = null;
    const [mx, my] = toMap(sx, sy), k = cam.k * 2.5;
    flyTo({ cx: mx - (sx - W / 2) / k, cy: my - (sy - H / 2) / k, k }, 380); return;
  }
  lastTap = { t: now, x: sx, y: sy };
  clearTimeout(tapTimer); tapTimer = setTimeout(() => { lastTap = null; pick(sx, sy); }, 260);
}
addEventListener('keydown', e => {
  if (e.target.tagName === 'INPUT') return;
  if (viewerOpen()) return;
  const step = 80 / cam.k;
  if (e.key === '+' || e.key === '=') zoomAt(W / 2, H / 2, 1.6);
  else if (e.key === '-' || e.key === '_') zoomAt(W / 2, H / 2, 1 / 1.6);
  else if (e.key === 'ArrowLeft') { cam.cx -= step; changed(); } else if (e.key === 'ArrowRight') { cam.cx += step; changed(); }
  else if (e.key === 'ArrowUp') { cam.cy -= step; changed(); } else if (e.key === 'ArrowDown') { cam.cy += step; changed(); }
  else if (e.key === 'Escape') closePanel();
  else return;
  e.preventDefault();
});
let hintShown = true;
function hideHint() { if (hintShown) { hintShown = false; setTimeout(() => $('hint').classList.add('gone'), 1500); } }

// ---- what the shader needs ------------------------------------------------------------------------------------
const onMask = () => { let m = 0xFFFFFFFF; for (const c of B.collections) if (state.off.has(c.key)) m &= ~(1 << c.id); return (m | 1) >>> 0; };
const DIM = 0.22;
function litOf(rows, i) {
  const c = rows.coll[i]; let lit = 1;
  if (state.mode === 1) lit = c !== 0 ? 1 : DIM;
  else if (state.mode === 2) lit = B.newCluster[rows.cluster[i]] ? 1 : DIM;
  if (c !== 0 && state.off.has(collById.get(c)?.key)) lit = Math.min(lit, DIM * 0.6);
  return lit;
}
let collById = new Map();

// ---- drawing ------------------------------------------------------------------------------------------------------
function viewRect() {
  const x0 = cam.cx - W / 2 / cam.k, x1 = cam.cx + W / 2 / cam.k, y0 = cam.cy - H / 2 / cam.k, y1 = cam.cy + H / 2 / cam.k;
  const eff = Math.min(DPR, phone ? 1.5 : 2);          // tiles are chosen for at most this pixel ratio (bytes on phones)
  const zt = Math.max(0, Math.min(B.tileMax, Math.ceil(Math.log2(cam.k * eff / B.tilePx) - 0.25)));   // tiles shown at 0.84x to 1.68x their own size
  return { x0, y0, x1, y1, cx: cam.cx, cy: cam.cy, k: cam.k, zt };
}
let lastFrame = performance.now();
function frame(now) {
  requestAnimationFrame(frame);
  stepAnim(now);
  if (!B || !T) return;
  const dt = now - lastFrame; lastFrame = now;
  if (!dirty) return;
  dirty = false;
  const t0 = performance.now();
  const v = viewRect();
  M.lastWant = T.update(v); const t1 = performance.now();
  R.begin(cam);
  const mode = B.hasArrivals ? state.mode : 0, on = onMask();
  for (const t of T.drawList(v)) {
    const s = 1 / 2 ** t.z;
    R.quad(t.tex, [t.x * s, t.y * s, (t.x + 1) * s, (t.y + 1) * s], [0, 0, 1, 1], { test: true, depth: 0.5 - t.z / 64, mask: t.mask, mode, on, dim: DIM });
  }
  if (overview) R.quad(overview, [0, 0, 1, 1], [0, 0, 1, 1], { test: true, depth: 0.95, mode, dim: 0.5, bright: 0.85 });
  const pd = T.pictureDraw(R, litOf);
  R.images(null, pd.backs, pd.nb, [0.055, 0.055, 0.06, 1]);
  for (const p of pd.pages) if (p.n) R.images(p.tex, p.data, p.n);
  const t2 = performance.now(); drawOverlay(v); const t3 = performance.now();
  readout(v);
  const cpu = performance.now() - t0;
  M.cpu.push(cpu); if (M.cpu.length > 600) M.cpu.shift();
  (M.split ??= []).push([t1 - t0, t2 - t1, t3 - t2]); if (M.split.length > 600) M.split.shift();
  M.frames.push(dt); if (M.frames.length > 600) M.frames.shift();
  if (T.pending() || anim) dirty = true;      // keep drawing while things arrive
}

// cluster names: biggest first, more as you zoom, never overlapping. reach = a cluster's size on the map: its outline's
// outline's area, or its share of the occupied map (manifest levels) when the outline (largest region only) is smaller.
function labelOrder() {
  const N = B.clusters.reduce((a, c) => a + c.n, 0), lv = B.manifest.levels?.[Math.min(B.D, 8)], occ = lv?.occupied_share ?? 0.05;
  for (const c of B.clusters) c.reach = Math.sqrt(Math.max(c.area, occ * c.n / N));
  return [...B.clusters].sort((a, b) => b.n - a.n);
}
/** outlines on the 2D overlay: only clusters in view and big enough to matter; a dark under-stroke keeps them legible on pictures */
function drawOutlines(v) {
  const mode = B.hasArrivals ? state.mode : 0;
  const deep = Math.max(0, Math.min(1, (Math.log2(cam.k / 512) - (B.tileMax + 0.5)) / 2));   // step back among single pictures
  const paths = [new Path2D(), new Path2D()]; let n = 0;
  for (const c of B.clusters) {
    const P = c.polygon; if (!P || P.length < 3) continue;
    const [x0, y0, x1, y1] = c.box;
    if (x0 > v.x1 || y0 > v.y1 || x1 < v.x0 || y1 < v.y0) continue;
    if (Math.max(x1 - x0, y1 - y0) * cam.k < 40) continue;
    const path = paths[mode && c.state === 'new' ? 1 : 0];
    for (let i = 0; i < P.length; i++) { const sx = (P[i][0] - cam.cx) * cam.k + W / 2, sy = (P[i][1] - cam.cy) * cam.k + H / 2; i ? path.lineTo(sx, sy) : path.moveTo(sx, sy); }
    path.closePath(); n++;
  }
  M.outlinesDrawn = n;
  const a = 1 - 0.75 * deep;
  ctx.lineJoin = 'round';
  ctx.lineWidth = 2.5; ctx.strokeStyle = `rgba(0,0,0,${0.35 * a})`; ctx.stroke(paths[0]); ctx.stroke(paths[1]);
  ctx.lineWidth = 1; ctx.strokeStyle = `rgba(255,255,255,${(mode ? 0.18 : 0.4) * a})`; ctx.stroke(paths[0]);
  ctx.lineWidth = 1.5; ctx.strokeStyle = `rgba(240,194,90,${0.9 * a})`; ctx.stroke(paths[1]);
}
let order = [];
function drawOverlay(v) {
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0); ctx.clearRect(0, 0, W, H);
  if (state.names) drawOutlines(v);
  if (state.names) {
    const placed = [], seen = new Map();
    // how many names: by the screen area the map covers, so the whole map is not buried in names
    const mw = Math.min(W, cam.k * (v.x1 - v.x0 > 1 ? 1 : v.x1 - v.x0)), mh = Math.min(H, cam.k * (v.y1 - v.y0 > 1 ? 1 : v.y1 - v.y0));
    const maxN = Math.max(6, Math.floor(mw * mh / 16000));
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
    const mode = B.hasArrivals ? state.mode : 0;
    for (const [rank, c] of order.entries()) {
      if (placed.length >= maxN) break;
      const size = c.reach * cam.k; if (size < 20 && rank >= 12) continue;     // the 12 largest are named even far out
      const sx = (c.cx - cam.cx) * cam.k + W / 2, sy = (c.cy - cam.cy) * cam.k + H / 2;
      if (sx < -50 || sy < -20 || sx > W + 50 || sy > H + 20) continue;
      if (mode === 2 && c.state !== 'new') continue;
      const weak = (c.name_overlap ?? 1) < 0.5;
      const px = size > 260 ? 15 : 13;
      ctx.font = `${weak ? 'italic ' : ''}${px > 13 ? 600 : 500} ${px}px system-ui, sans-serif`;
      const w = (c._w ??= {})[ctx.font] ??= ctx.measureText(c.name).width;
      const box = [sx - w / 2 - 4, sy - px * 0.75, sx + w / 2 + 4, sy + px * 0.75];
      if (placed.some(b => !(box[2] < b[0] || box[0] > b[2] || box[3] < b[1] || box[1] > b[3]))) continue;
      // the same name nearby once is enough (several 2D regions carry one 3D name)
      if ((seen.get(c.name) || []).some(([x, y]) => Math.hypot(x - sx, y - sy) < 260)) continue;
      placed.push(box); (seen.get(c.name) || seen.set(c.name, []).get(c.name)).push([sx, sy]);
      const alpha = weak ? 0.5 + 0.4 * Math.min(1, (c.name_overlap || 0) / 0.5) : 1;
      ctx.lineWidth = 3.5; ctx.strokeStyle = `rgba(0,0,0,${0.75 * alpha})`; ctx.strokeText(c.name, sx, sy);
      ctx.fillStyle = mode && c.state === 'new' ? `rgba(240,194,90,${alpha})` : `rgba(240,238,232,${alpha})`;
      ctx.fillText(c.name, sx, sy);
    }
  }
  for (const L of T.pictureLeaves) {          // "everything in this spot, spread out": a frame and a caption
    if (L.state !== 'ready' || L.rows.n <= 64) continue;
    const s = 1 / 2 ** L.rec.d, a = (L.rec.x * s - cam.cx) * cam.k + W / 2, b = (L.rec.y * s - cam.cy) * cam.k + H / 2, w = s * cam.k;
    if (w < 160 || a > W || b > H || a + w < 0 || b + w < 0) continue;
    ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(255,255,255,0.35)'; ctx.strokeRect(a - 3, b - 3, w + 6, w + 6);
    const label = `${fmt(L.rows.n)} pictures from one spot`;
    ctx.font = '500 12px system-ui, sans-serif'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    const tw = ctx.measureText(label).width, lx = Math.max(a, 8), ly = Math.max(b - 14, 8);
    if (ly > H - 30) continue;
    ctx.fillStyle = 'rgba(12,12,14,0.85)'; ctx.fillRect(lx - 2, ly - 9, tw + 12, 18);
    ctx.fillStyle = 'rgba(240,238,232,0.95)'; ctx.fillText(label, lx + 4, ly);
  }
  if (state.sel) {
    const r = state.sel, s = 1 / 2 ** r.d, a = (r.x * s - cam.cx) * cam.k + W / 2, b = (r.y * s - cam.cy) * cam.k + H / 2, w = s * cam.k;
    ctx.lineWidth = 2; ctx.strokeStyle = 'rgba(0,0,0,.7)'; ctx.strokeRect(a - 1.5, b - 1.5, w + 3, w + 3);
    ctx.strokeStyle = '#f0c25a'; ctx.strokeRect(a, b, w, w);
  }
}

let lastReadout = '';
function readout(v) {
  let n = 0;
  for (const r of T.cells) {
    const s = 1 / 2 ** r.d, x0 = r.x * s, y0 = r.y * s;
    const fx = Math.max(0, Math.min(x0 + s, v.x1) - Math.max(x0, v.x0)) / s, fy = Math.max(0, Math.min(y0 + s, v.y1) - Math.max(y0, v.y0)) / s;
    n += r.n * fx * fy;
  }
  const level = Math.max(0, Math.round(Math.log2(cam.k / 512)) + 3);
  const L = T.leafAt(cam.cx, cam.cy);
  let spot = '';
  if (L && L.rows.n > 64) {
    spot = L.t > 1 ? `Inside one spot: its ${fmt(L.rows.n)} pictures spread out in a grid, 1 in ${fmt(L.t * L.t)} shown. Zoom in for all.`
      : `Inside one spot: all ${fmt(L.rows.n)} of its pictures, spread out in a grid.`;
    n = Math.min(n, L.rows.n * Math.min(1, (W * H) / (cam.k / 2 ** L.rec.d) ** 2) / (L.t * L.t));
  } else if (L) spot = 'Single pictures, each near its own place.';
  const lv = level <= B.D ? `Zoom level ${level} of ${B.D}` : `Zoom level ${level} (map ends at ${B.D})`;
  const ct = n ? `about ${about(n)} pictures on screen` : 'no pictures here';
  M.onScreen = Math.round(n); M.level = level; M.spot = spot;
  if (lv + ct + spot !== lastReadout) { lastReadout = lv + ct + spot; $('r-level').textContent = lv; $('r-count').textContent = ct; $('r-spot').textContent = spot; $('r-spot').hidden = !spot; }
}

// ---- picking a cell or a picture -----------------------------------------------------------------------------------
function pick(sx, sy) {
  const [mx, my] = toMap(sx, sy);
  const hit = T.pictureAt(mx, my);
  if (hit) { const { L, i } = hit; openViewer(L.rows, i, L.rec); return; }
  let best = null;
  for (const r of T.cells) {
    const s = 1 / 2 ** r.d, x0 = r.x * s, y0 = r.y * s;
    if (mx >= x0 && my >= y0 && mx < x0 + s && my < y0 + s && (!best || r.d > best.d)) best = r;
  }
  if (!best) { closePanel(); return; }
  select(best);
}
M.pick = pick;

let panelGen = 0, panelHist = false;
const thumbQueue = []; let thumbBusy = 0;
function queueThumb(ref, img, added) {
  thumbQueue.push({ ref, img, gen: panelGen }); pumpThumbs();
}
function pumpThumbs() {
  while (thumbBusy < 6 && thumbQueue.length) {
    const j = thumbQueue.shift(); if (j.gen !== panelGen) continue;
    thumbBusy++;
    B.fetchThumb(j.ref).then(b => { if (b && j.gen === panelGen) { j.img.src = URL.createObjectURL(b); j.img.onload = () => { j.img.classList.add('in'); URL.revokeObjectURL(j.img.src); }; } })
      .catch(() => {}).finally(() => { thumbBusy--; pumpThumbs(); });
  }
}
const io = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting) { io.unobserve(e.target); queueThumb(+e.target.dataset.ref, e.target.querySelector('img')); } }, { root: $('p-grid'), rootMargin: '200px' });

function collName(id) { return collById.get(id)?.name ?? `collection ${id}`; }
function collColour(id) { return collById.get(id)?.colour ?? '#888'; }
function mixHtml(counts, approx) {
  const parts = [...counts.entries()].filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
  if (parts.length <= 1 && B.collections.length <= 1) return '';
  return parts.map(([id, n]) => `<span style="--c:${collColour(id)}">${collName(id)} ${approx ? 'about ' : ''}${fmt(n)}</span>`).join('');
}

async function select(r) {
  state.sel = r; dirty = true; const gen = ++panelGen;
  const c = B.byId.get(r.cluster);
  const nameEl = $('p-name'); nameEl.textContent = c ? c.name : 'Unnamed region'; nameEl.classList.toggle('weak', !!c && (c.name_overlap ?? 1) < 0.5);
  $('p-sub').textContent = c ? ((c.name_overlap ?? 1) < 0.5 ? `name is a weak guess (${Math.round(100 * (c.name_overlap || 0))}% match)` : `region of ${fmt(c.n)} pictures`) + (c.state === 'new' ? ' · new region' : '') : '';
  const leaf = !!(r.flags & 1);
  $('p-facts').innerHTML = `<div class="big">${fmt(r.n)} picture${r.n === 1 ? '' : 's'}</div>` +
    `<div>${leaf ? 'All of them below.' : 'A sample below; zoom in for every picture.'}${r.share ? ` About ${Math.round(100 * r.share / 255)}% were added later.` : ''}</div><div class="mix"></div>`;
  $('p-note').textContent = '';
  const grid = $('p-grid'); grid.replaceChildren(); thumbQueue.length = 0;
  openPanel();
  // the pictures: a leaf's own rows; a bigger cell: one picture per square under it, or its rows when it is deep
  let refs = [], rows = null, counts = new Map(), approx = false;
  try {
    if (leaf || r.d > B.tileMax || r.n <= 3000) {      // its rows: exact counts and an even sample (a few KB to 36 KB)
      const [i, j] = leaf ? await leafSpanOf(r) : await B.leafSpan(r.d, r.x, r.y);
      rows = await B.leafRows(i, j, undefined, 32768);
      for (let k = 0; k < rows.n; k++) counts.set(rows.coll[k], (counts.get(rows.coll[k]) || 0) + 1);
      let idx = Array.from({ length: rows.n }, (_, k) => k);
      if (!leaf && idx.length > 96) { const st = idx.length / 96; idx = Array.from({ length: 96 }, (_, k) => Math.floor(k * st)); }
      refs = idx.map(k => ({ ref: rows.ref[k], coll: rows.coll[k], k }));
      if (rows.n < r.n) $('p-note').textContent = `showing the first ${fmt(rows.n)}`;
    } else {
      const recs = await B.fetchRecs(r.d, r.x, r.y);
      approx = true;
      for (const q of recs || []) counts.set(q.coll, (counts.get(q.coll) || 0) + q.n);
      refs = (recs || []).sort((a, b) => b.n - a.n).map(q => ({ ref: q.ref, coll: q.coll, n: q.n }));
    }
  } catch (e) { $('p-note').textContent = 'could not load: ' + e.message; }
  if (gen !== panelGen) return;
  $('p-facts').querySelector('.mix').innerHTML = mixHtml(counts, approx);
  const list = refs, PAGE = 120; let shown = 0;
  const more = document.createElement('button'); more.className = 'more';
  const page = () => {
    more.remove();
    for (const [k, it] of list.slice(shown, shown + PAGE).entries()) {
      const i = shown + k, d = document.createElement('div'); d.className = 't' + (it.coll ? ' added' : ''); d.dataset.ref = it.ref;
      if (it.coll) d.style.setProperty('--c', collColour(it.coll));
      d.title = it.n ? `stands for ${fmt(it.n)} pictures` : collName(it.coll);
      d.append(document.createElement('img')); grid.append(d); io.observe(d);
      d.addEventListener('click', () => openViewer(null, i, r, list));
    }
    shown = Math.min(list.length, shown + PAGE); M.panelShown = shown;
    if (shown < list.length) { more.textContent = `Show ${fmt(Math.min(PAGE, list.length - shown))} more (${fmt(list.length - shown)} not shown yet)`; grid.append(more); }
  };
  more.addEventListener('click', page); page();
  if (leaf && list.length > PAGE) $('p-note').textContent = `${fmt(list.length)} pictures, ${PAGE} at a time`;
  M.panelRefs = list.length;
}
async function leafSpanOf(r) { const [i] = await B.leafSpan(r.d, r.x, r.y); return [i, i + 1]; }
$('p-zoom').addEventListener('click', () => {
  const r = state.sel; if (!r) return; const s = 1 / 2 ** r.d;
  const t = fitRect(r.x * s, r.y * s, (r.x + 1) * s, (r.y + 1) * s, 1.15);
  if (!phone) t.cx += (380 / 2) / t.k;     // leave room for the panel on the right
  else t.cy += (H * 0.29) / t.k;
  flyTo(t);
});
$('p-close').addEventListener('click', () => closePanel());

function openPanel() {
  const p = $('panel'); if (p.classList.contains('open')) return;
  p.classList.add('open'); p.setAttribute('aria-hidden', 'false');
  history.pushState({ m2: 'panel' }, '', location.hash); panelHist = true;
}
function closePanel(fromHistory = false) {
  const p = $('panel'); if (!p.classList.contains('open')) { if (state.sel) { state.sel = null; dirty = true; } return; }
  p.classList.remove('open'); p.setAttribute('aria-hidden', 'true'); state.sel = null; dirty = true; panelGen++;
  if (panelHist && !fromHistory) { panelHist = false; ignorePop++; history.back(); } else panelHist = false;
}

// ---- the larger picture -----------------------------------------------------------------------------------------
let vList = null, vIdx = 0, vRec = null, viewerHist = false, ignorePop = 0, vGen = 0;
const viewerOpen = () => $('viewer').classList.contains('open');
function openViewer(rows, i, rec, list) {
  vList = list || Array.from({ length: rows.n }, (_, k) => ({ ref: rows.ref[k], coll: rows.coll[k], cluster: rows.cluster[k] }));
  vIdx = i; vRec = rec;
  const v = $('viewer'); v.classList.add('open'); v.setAttribute('aria-hidden', 'false');
  if (!viewerHist) { history.pushState({ m2: 'viewer' }, '', location.hash); viewerHist = true; }
  showPicture();
}
function showPicture() {
  const it = vList[vIdx], gen = ++vGen, img = $('v-img');
  img.removeAttribute('src');
  const c = B.byId.get(it.cluster ?? vRec?.cluster);
  $('v-cap').textContent = `${vIdx + 1} of ${fmt(vList.length)}` + (it.coll ? ` · ${collName(it.coll)}` : ` · ${collName(0)}`) + (c ? ` · ${c.name}` : '') + (it.n ? ` · stands for ${fmt(it.n)} pictures` : '');
  B.fetchThumb(it.ref).then(b => { if (b && gen === vGen) { img.src = URL.createObjectURL(b); M.viewerImage = { w: 0, h: 0 }; img.onload = () => { M.viewerImage = { w: img.naturalWidth, h: img.naturalHeight }; }; } });
}
function stepViewer(d) { if (!vList) return; vIdx = (vIdx + d + vList.length) % vList.length; showPicture(); }
function closeViewer(fromHistory = false) {
  const v = $('viewer'); if (!v.classList.contains('open')) return;
  v.classList.remove('open'); v.setAttribute('aria-hidden', 'true');
  if (viewerHist && !fromHistory) { viewerHist = false; ignorePop++; history.back(); } else viewerHist = false;
}
$('v-close').addEventListener('click', () => closeViewer());
$('v-prev').addEventListener('click', e => { e.stopPropagation(); stepViewer(-1); });
$('v-next').addEventListener('click', e => { e.stopPropagation(); stepViewer(1); });
$('viewer').addEventListener('click', e => { if (e.target.id === 'viewer') closeViewer(); });
addEventListener('keydown', e => {
  if (!viewerOpen()) return;
  if (e.key === 'ArrowRight') stepViewer(1); else if (e.key === 'ArrowLeft') stepViewer(-1); else if (e.key === 'Escape') closeViewer(); else return;
  e.preventDefault();
});
{ let sx = 0, sy = 0; const v = $('viewer');
  v.addEventListener('pointerdown', e => { sx = e.clientX; sy = e.clientY; });
  v.addEventListener('pointerup', e => { const dx = e.clientX - sx, dy = e.clientY - sy;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy)) stepViewer(dx < 0 ? 1 : -1); else if (Math.abs(dy) > 80) closeViewer(); }); }
addEventListener('popstate', () => {
  if (ignorePop > 0) { ignorePop--; return; }
  if (viewerOpen()) { viewerHist = false; closeViewer(true); } else if ($('panel').classList.contains('open')) { panelHist = false; closePanel(true); }
});

// ---- controls -----------------------------------------------------------------------------------------------------
function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove('show'), 2600); }
$('toggle-controls').addEventListener('click', () => { const b = $('bar'); const x = b.classList.toggle('expanded'); $('toggle-controls').setAttribute('aria-expanded', x); $('toggle-controls').textContent = x ? 'Hide' : 'Options'; });
$('names').addEventListener('change', e => { state.names = e.target.checked; dirty = true; });
$('home').addEventListener('click', () => flyTo(homeView()));
$('copy').addEventListener('click', async () => {
  clearTimeout(hashTimer); const p = new URLSearchParams(location.hash.slice(1));
  writeHashNow(); const url = location.href;
  let ok = false;
  try { if (navigator.clipboard && isSecureContext) { await navigator.clipboard.writeText(url); ok = true; } } catch {}
  if (!ok) { const ta = document.createElement('textarea'); ta.value = url; document.body.append(ta); ta.select(); try { ok = document.execCommand('copy'); } catch {} ta.remove(); }
  toast(ok ? 'Link copied' : url);
});
function writeHashNow() { writeHash(); clearTimeout(hashTimer); const p = new URLSearchParams(); p.set('bundle', B.name); p.set('x', cam.cx.toFixed(7)); p.set('y', cam.cy.toFixed(7)); p.set('z', Math.log2(cam.k / 512).toFixed(3)); if (state.mode) p.set('show', state.mode); if (state.off.size) p.set('off', [...state.off].join(',')); history.replaceState(history.state, '', '#' + p); }
$('show').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; state.mode = +b.dataset.mode; syncControls(); changed(); });

const jumpAt = new Map();
function buildControls() {
  $('title').textContent = TITLES[B.name] || B.manifest.name;
  document.title = TITLES[B.name] || B.manifest.name;
  $('g-show').hidden = !B.hasArrivals;
  $('name-note').hidden = !B.clusters.some(c => (c.name_overlap ?? 1) < 0.5);
  const ul = $('colls'); ul.replaceChildren();
  for (const c of B.collections.filter(c => c.kind !== 'base')) {
    const li = document.createElement('li');
    li.innerHTML = `<input type="checkbox" ${state.off.has(c.key) ? '' : 'checked'} aria-label="show ${c.name}"><label><span class="dot" style="background:${c.colour}"></span><span class="nm"></span></label><span class="n">${fmt(c.n)}</span><button title="Go to where this collection landed">Find</button>`;
    li.querySelector('.nm').textContent = c.name; li.title = `${c.name}: ${fmt(c.n)} pictures, ${c.kind === 'far' ? 'placed on an island outside the map' : 'placed beside the regions they resemble'}${c.licence ? ' · licence: ' + c.licence : ''}`;
    const cb = li.querySelector('input');
    cb.addEventListener('change', () => { if (cb.checked) state.off.delete(c.key); else state.off.add(c.key); changed(); });
    li.querySelector('label').addEventListener('click', () => { cb.checked = !cb.checked; cb.dispatchEvent(new Event('change')); });
    li.querySelector('button').addEventListener('click', () => findCollection(c, li.querySelector('button')));
    ul.append(li);
  }
  syncControls();
}
function syncControls() {
  for (const b of $('show').querySelectorAll('button')) b.classList.toggle('on', +b.dataset.mode === state.mode);
}
function findCollection(c, btn) {
  hideHint();
  const places = B.clusters.filter(k => (k.collection_mix?.[c.key] || 0) >= Math.max(20, 0.005 * c.n)).sort((a, b) => b.collection_mix[c.key] - a.collection_mix[c.key]);
  if (!places.length) { toast(`No region holds ${c.name}`); return; }
  const i = (jumpAt.get(c.key) ?? -1) + 1, k = places[i % places.length]; jumpAt.set(c.key, i % places.length);
  const [x0, y0, x1, y1] = k.box; flyTo(fitRect(x0, y0, x1, y1, 1.6), 800);
  const share = k.collection_mix[c.key];
  toast(`${c.name}: place ${i % places.length + 1} of ${places.length} · ${fmt(share)} of its ${fmt(c.n)} pictures${k.name ? ' · ' + k.name : ''}`);
}
async function exists(name) { try { const r = await fetch(`${DATA_ROOT}${name}/manifest.json`, { method: 'HEAD' }); return r.ok; } catch { return false; } }
async function buildVersion() {
  const partner = PAIRS[B.name]; const g = $('g-version'), seg = $('version');
  if (!partner || !(await exists(partner))) { g.hidden = true; return; }
  g.hidden = false; seg.replaceChildren();
  for (const n of [B.name, partner].sort((a, b) => (a === 'monet2d-base' ? -1 : b === 'monet2d-base' ? 1 : 0))) {
    const b = document.createElement('button'); b.textContent = VERSION_LABEL[n] || n; b.classList.toggle('on', n === B.name);
    b.addEventListener('click', () => { if (n !== B.name) switchTo(n); }); seg.append(b);
  }
}

// ---- loading ------------------------------------------------------------------------------------------------------
async function load(name) {
  const nb = await openBundle(name);
  if (T) T.dispose(); if (overview) { R.drop(overview); overview = null; }
  B = nb; M.bundle = B.name; collById = new Map(B.collections.map(c => [c.id, c]));
  T = createTiles(B, R, phone ? { tileCap: 56, inflight: 4, thumbInflight: 8, pages: 2 } : { tileCap: 120, inflight: 6, thumbInflight: 10, pages: 4 });
  T.onChange = () => { dirty = true; };
  order = [];
  B.clustersReady.then(() => { if (B !== nb) return; order = labelOrder(); buildControls(); dirty = true; M.clustersAt = performance.now(); }).catch(e => console.warn('clusters', e.message));
  B.fetchOverview().then(bm => { if (bm && B === nb) { overview = R.texture(bm); bm.close?.(); dirty = true; } }).catch(e => console.warn('overview', e.message));
  closePanel(); buildControls(); buildVersion(); dirty = true;
}
async function switchTo(name) {
  const keep = { ...cam }; await load(name); Object.assign(cam, keep); clampCam(); changed();
}
M.switchTo = switchTo; M.flyTo = flyTo; M.select = select;
M.setView = (x, y, z) => { anim = null; cam.cx = x; cam.cy = y; cam.k = 512 * 2 ** z; clampCam(); changed(); };
M.idle = () => !!T && T.pending() === 0 && !anim && !dirty && M.lastWant === 0;

(async () => {
  const h = readHash();
  let name = h.bundle;
  if (!name) for (const n of DEFAULTS) if (await exists(n)) { name = n; break; }
  try { await load(name); }
  catch (e) { $('loading').textContent = `This map could not be opened (${name}): ${e.message}`; return; }
  state.mode = +(h.show || 0) || 0; if (h.off) for (const k of h.off.split(',')) state.off.add(k);
  buildControls();
  if (h.x && h.y && h.z) { cam.cx = +h.x; cam.cy = +h.y; cam.k = 512 * 2 ** +h.z; } else Object.assign(cam, homeView());
  clampCam(); dirty = true; requestAnimationFrame(frame);
  const wait = () => (T.cache.get('0/0/0')?.state === 'ready' ? done() : setTimeout(wait, 30));
  const done = () => { $('loading').classList.add('gone'); state.ready = true; M.readyAt = performance.now(); M.bytesAtReady = totalBytes(); };
  wait();
})();
M.totalBytes = totalBytes;
