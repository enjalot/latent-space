/** hexmap page: a board-game map of a hexmap-1 bundle (studies/map2d/BRIEF-HEX.md, with the amendment).
 *  #bundle=<name>&x=&y=&z=<log2 px per map unit>&show=<0|1|2>&off=<keys>&glow=<0|1|2>
 *  window.hexmap exposes state for scripted checks (shots.mjs). */
import { openBundle, stats, totalBytes, DATA_ROOT, SQ3 } from './bundle.js';
import { createRenderer } from './gl.js';
import { buildGeom } from './geom.js';
import { createNear } from './legacy-near.js';
import { createPreview } from './legacy-preview.js';
import { createBook } from './book.js';

const LAYOUTS = { leaf: 'Small groups', place: 'Where things are', even: 'Even cells' };
const VERSIONS = { base: 'Original', 'surgery-r6': 'After the additions' };
const parseName = n => { const m = /^monet-(place|even|leaf)-(base|surgery-r6)$/.exec(n); return m ? { layout: m[1], version: m[2] } : null; };
const nameOf = (layout, version) => `monet-${layout}-${version}`;
const DEFAULTS = ['monet-leaf-surgery-r6', 'monet-place-surgery-r6', 'monet-place-base', 'monet-even-surgery-r6', 'monet-even-base', 'fixture', 'viewer-synth'];
const OPEN_MAX = 91;           // a cell opens into its own pictures on the map up to this many; bigger ones open as a book

const $ = id => document.getElementById(id);
const phone = matchMedia('(pointer: coarse)').matches;
const fmt = n => Math.round(n).toLocaleString('en-US');
const many = (n, one, more = one + 's') => `${fmt(n)} ${n === 1 ? one : more}`;
const about = n => (n >= 1e6 ? `${(n / 1e6).toPrecision(n >= 1e7 ? 3 : 2)} million` : n >= 1e4 ? `${fmt(Math.round(n / 1000))} thousand` : fmt(n));

const canvas = $('map'), over = $('overlay'), ctx = over.getContext('2d');
const R = createRenderer(canvas);
let B = null, G = null, N = null, PV = null, cellSet = null, landSet = null, clusterLines = null, familyLines = null, O = [0, 0];
let W = innerWidth, H = innerHeight; const DPR = Math.min(devicePixelRatio || 1, 2);
const cam = { cx: 0, cy: 0, k: 1 };
const state = { mode: 0, off: new Set(), glow: 1, previews: false, ready: false, hover: null };
let dirty = true, anim = null;
const M = window.hexmap = { cam, state, stats, cpu: [], frames: [], get B() { return B; }, get N() { return N; }, get G() { return G; }, get PV() { return PV; } };

function resize() {
  W = innerWidth; H = innerHeight; R.resize(W, H, DPR);
  over.width = Math.round(W * DPR); over.height = Math.round(H * DPR); over.style.width = W + 'px'; over.style.height = H + 'px'; dirty = true;
}
addEventListener('resize', resize); resize();

// ---- camera and the zoom ladder ---------------------------------------------------------------------------------
const hexW = () => SQ3 * cam.k;                       // a hexagon's width on screen, CSS px
const sideBar = () => (W > 900 ? 330 : 0);
function fitBox([x0, y0, x1, y1], pad = 1.25) {
  // the clear area: below the HUD (~70 px), above the phone's bottom controls (~130 px), right of the desktop options box
  const top = 70, bottom = phone || W <= 760 ? 130 : 20, w = W - sideBar() - 40, h = H - top - bottom - 20;
  const k = Math.min(w / ((x1 - x0) * pad), h / ((y1 - y0) * pad));
  return { cx: (x0 + x1) / 2 - sideBar() / 2 / k, cy: (y0 + y1) / 2 - (top - bottom) / 2 / k, k };
}
const homeView = () => fitBox(B.cells.land, 1.04);            // fit the land, not the bounding box
const kMin = () => homeView().k * 0.6;
const kMax = () => (W > 0 ? Math.max(360, Math.min(W, H) * 0.9) / SQ3 : 300);
const clampCam = () => { cam.k = Math.min(kMax(), Math.max(kMin(), cam.k)); const b = B.manifest.bounds; cam.cx = Math.min(b[2], Math.max(b[0], cam.cx)); cam.cy = Math.min(b[3], Math.max(b[1], cam.cy)); };
const toMap = (sx, sy) => [cam.cx + (sx - W / 2) / cam.k, cam.cy + (sy - H / 2) / cam.k];
function zoomAt(sx, sy, f) { const [mx, my] = toMap(sx, sy); cam.k *= f; clampCam(); cam.cx = mx - (sx - W / 2) / cam.k; cam.cy = my - (sy - H / 2) / cam.k; clampCam(); changed(); }
function flyTo(t, ms = 650) { anim = { a: { ...cam }, b: { ...t, k: Math.min(kMax(), Math.max(kMin(), t.k)) }, t0: performance.now(), ms }; dirty = true; }
function stepAnim(now) {
  if (!anim) return;
  const { a, b, t0, ms } = anim; let u = Math.min(1, (now - t0) / ms); u = u < .5 ? 2 * u * u : 1 - (-2 * u + 2) ** 2 / 2;
  const k = Math.exp(Math.log(a.k) + (Math.log(b.k) - Math.log(a.k)) * u);
  const f = Math.abs(Math.log(b.k / a.k)) > 0.1 ? (1 / k - 1 / a.k) / (1 / b.k - 1 / a.k) : u;
  cam.k = k; cam.cx = a.cx + (b.cx - a.cx) * f; cam.cy = a.cy + (b.cy - a.cy) * f; if (u >= 1) anim = null; changed();
}
// rungs by hexagon width on screen, so the ladder means the same on every map; the last rung depends on the cell aimed at
const RUNGS = [
  { id: 'world', label: 'World', w: null, says: 'the whole map, one colour per cell' },
  { id: 'families', label: 'Families', w: 2.2, says: 'groups of neighbouring regions' },
  { id: 'regions', label: 'Regions', w: 5.5, says: 'named regions' },
  { id: 'previews', label: 'Previews', w: 16, says: 'sample pictures spread over each region' },
  { id: 'cells', label: 'Cells', w: 64, says: 'one picture per cell, every cell the same size' },
  { id: 'pictures', label: 'Pictures', w: 300, says: "a cell's own pictures" },
];
const rungs = () => RUNGS.filter(r => r.id !== 'previews' || state.previews).map(r => (r.id === 'cells' && !state.previews ? { ...r, w: 24 } : r));
const rungW = r => (r.w === null ? SQ3 * homeView().k : Math.max(r.w, SQ3 * homeView().k));

// ---- hash ---------------------------------------------------------------------------------------------------------
let hashTimer = 0;
function hashNow() {
  const p = new URLSearchParams(); p.set('bundle', B.name); p.set('x', cam.cx.toFixed(3)); p.set('y', cam.cy.toFixed(3)); p.set('z', Math.log2(cam.k).toFixed(3));
  if (state.mode) p.set('show', state.mode); if (state.off.size) p.set('off', [...state.off].join(',')); if (state.glow !== 1) p.set('glow', state.glow); if (state.previews) p.set('pv', 1);
  history.replaceState(history.state, '', '#' + p);
}
function changed() { dirty = true; if (B) { clearTimeout(hashTimer); hashTimer = setTimeout(hashNow, 250); } }
const readHash = () => Object.fromEntries(new URLSearchParams(location.hash.slice(1)));

// ---- input ----------------------------------------------------------------------------------------------------------
const ptrs = new Map(); let gesture = null, lastTap = null, tapTimer = 0;
canvas.addEventListener('pointerdown', e => {
  canvas.setPointerCapture(e.pointerId); ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY }); anim = null; hideHint();
  if (ptrs.size === 1) gesture = { kind: 'pan', moved: 0, t: performance.now() };
  else if (ptrs.size === 2) { const [p, q] = [...ptrs.values()]; gesture = { kind: 'pinch', d: Math.hypot(p.x - q.x, p.y - q.y), mx: (p.x + q.x) / 2, my: (p.y + q.y) / 2 }; }
});
canvas.addEventListener('pointermove', e => {
  if (e.pointerType === 'mouse' && !ptrs.size) { state.hover = [e.clientX, e.clientY]; dirty = true; }
  if (!ptrs.has(e.pointerId)) return;
  const prev = ptrs.get(e.pointerId); ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY }); if (!gesture) return;
  if (gesture.kind === 'pan' && ptrs.size === 1) {
    const dx = e.clientX - prev.x, dy = e.clientY - prev.y; gesture.moved += Math.abs(dx) + Math.abs(dy);
    if (gesture.moved > 6) canvas.classList.add('dragging');
    cam.cx -= dx / cam.k; cam.cy -= dy / cam.k; clampCam(); changed();
  } else if (gesture.kind === 'pinch' && ptrs.size === 2) {
    const [p, q] = [...ptrs.values()], d = Math.hypot(p.x - q.x, p.y - q.y), mx = (p.x + q.x) / 2, my = (p.y + q.y) / 2;
    cam.cx -= (mx - gesture.mx) / cam.k; cam.cy -= (my - gesture.my) / cam.k; zoomAt(mx, my, d / gesture.d); Object.assign(gesture, { d, mx, my });
  }
});
const endPtr = e => {
  if (!ptrs.has(e.pointerId)) return; ptrs.delete(e.pointerId); canvas.classList.remove('dragging');
  if (gesture?.kind === 'pan' && !ptrs.size && gesture.moved < 8 && performance.now() - gesture.t < 500 && e.type === 'pointerup') tap(e.clientX, e.clientY);
  if (!ptrs.size) gesture = null; else if (ptrs.size === 1) gesture = { kind: 'pan', moved: 99, t: 0 };
};
canvas.addEventListener('pointerup', endPtr); canvas.addEventListener('pointercancel', endPtr);
canvas.addEventListener('pointerleave', () => { state.hover = null; dirty = true; });
canvas.addEventListener('wheel', e => { e.preventDefault(); anim = null; hideHint(); const dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY; zoomAt(e.clientX, e.clientY, Math.exp(-dy * (e.ctrlKey ? 0.01 : 0.0018))); }, { passive: false });
function tap(sx, sy) {
  const now = performance.now();
  if (lastTap && now - lastTap.t < 320 && Math.hypot(sx - lastTap.x, sy - lastTap.y) < 30) {
    clearTimeout(tapTimer); lastTap = null; const [mx, my] = toMap(sx, sy), k = Math.min(kMax(), cam.k * 2.5);
    flyTo({ cx: mx - (sx - W / 2) / k, cy: my - (sy - H / 2) / k, k }, 380); return;
  }
  lastTap = { t: now, x: sx, y: sy }; clearTimeout(tapTimer); tapTimer = setTimeout(() => { lastTap = null; pick(sx, sy); }, 260);
}
addEventListener('keydown', e => {
  if (e.target.tagName === 'INPUT' || book.open) return;
  const s = 80 / cam.k;
  if (e.key === '+' || e.key === '=') zoomAt(W / 2, H / 2, 1.6); else if (e.key === '-' || e.key === '_') zoomAt(W / 2, H / 2, 1 / 1.6);
  else if (e.key === 'ArrowLeft') { cam.cx -= s; changed(); } else if (e.key === 'ArrowRight') { cam.cx += s; changed(); }
  else if (e.key === 'ArrowUp') { cam.cy -= s; changed(); } else if (e.key === 'ArrowDown') { cam.cy += s; changed(); } else return;
  e.preventDefault();
});
let hintShown = true; function hideHint() { if (hintShown) { hintShown = false; setTimeout(() => $('hint').classList.add('gone'), 1200); } }

// ---- picking ---------------------------------------------------------------------------------------------------------
function pick(sx, sy) {
  const [mx, my] = toMap(sx, sy);
  const pic = N.pictureAt(mx, my);
  if (pic) { openBook(pic.o.i, pic.k); return; }
  const c = G.cellAt(mx, my); if (c < 0) return;
  if (hexW() >= 14) { openBook(c); return; }
  const cl = B.byId.get(B.cells.cluster[c]); if (cl) flyTo(fitBox(cl.box, 1.4));
}
M.pick = pick;

// ---- the book -------------------------------------------------------------------------------------------------------
let bookCell = -1;
const book = createBook({
  root: $('book'), getB: () => B,
  describe: i => {
    const C = B.cells, cl = B.byId.get(C.cluster[i]), f = cl && B.famById.get(cl.family), k = cl ? i - cl.cell_start : 0;
    const part = (text, cls, fn) => { const b = document.createElement('button'); b.className = cls; b.textContent = text; b.onclick = fn; return b; };
    const path = [];
    if (f) path.push(part(f.name, 'fam', () => { book.close(); flyTo(fitBox(f.bbox)); }), document.createTextNode(' › '));
    if (cl) path.push(part(cl.name, 'clu' + ((cl.name_overlap ?? 1) < 0.5 ? ' weak' : ''), () => { book.close(); flyTo(fitBox(cl.box, 1.4)); }));
    return { path, count: `cell ${fmt(k + 1)} of ${fmt(cl?.n_cells || 1)} in this region · ${fmt(C.count[i])} picture${C.count[i] === 1 ? '' : 's'}`,
      hasPrev: cl && k > 0, hasNext: cl && k < cl.n_cells - 1 };
  },
  onStep: d => {
    const C = B.cells, cl = B.byId.get(C.cluster[bookCell]); if (!cl) return;
    const k = bookCell - cl.cell_start + d; if (k < 0 || k >= cl.n_cells) return;
    bookCell = cl.cell_start + k; cam.cx = C.x[bookCell]; cam.cy = C.y[bookCell]; changed(); book.show(bookCell); M.bookCell = bookCell;
  },
  onClose: () => { bookCell = -1; dirty = true; },
});
function openBook(i, picture = -1) {
  bookCell = i; M.bookCell = i; dirty = true; book.show(i).then(() => { if (picture >= 0) book.openViewer(picture); });
}
M.openBook = openBook;

// ---- what the shader needs ---------------------------------------------------------------------------------------------
const DIM = 0.24;
const onMask = () => { let m = 0xFFFFFFFF; for (const c of B.collections) if (state.off.has(c.key)) m &= ~(1 << c.id); return (m | 1) >>> 0; };
function litOf(coll, cluster) {
  let lit = 1;
  if (state.mode === 1) lit = coll !== 0 ? 1 : DIM; else if (state.mode === 2) lit = B.newCluster.has(cluster) ? 1 : DIM;
  if (coll !== 0 && state.off.has(B.collections.find(c => c.id === coll)?.key)) lit = Math.min(lit, DIM * .6);
  return lit;
}
const LAND = [0.165, 0.172, 0.168];
// glow: amber, so it is not mistaken for a border

// ---- frame ----------------------------------------------------------------------------------------------------------------
let lastFrame = performance.now();
function frame(now) {
  requestAnimationFrame(frame); stepAnim(now);
  if (!B || !cellSet) return;
  const dt = now - lastFrame; lastFrame = now;
  if (!dirty) return; dirty = false;
  const t0 = performance.now();
  const v = { x0: cam.cx - W / 2 / cam.k, x1: cam.cx + W / 2 / cam.k, y0: cam.cy - H / 2 / cam.k, y1: cam.cy + H / 2 / cam.k, cx: cam.cx, cy: cam.cy, k: cam.k };
  const w = hexW();
  const vis = B.clusters.filter(c => !(c.box[0] > v.x1 || c.box[2] < v.x0 || c.box[1] > v.y1 || c.box[3] < v.y0));
  let runs = null;
  if (vis.length < 400) { runs = []; for (const c of [...vis].sort((a, b) => a.cell_start - b.cell_start)) { const l = runs[runs.length - 1]; if (l && l[0] + l[1] === c.cell_start) l[1] += c.n_cells; else runs.push([c.cell_start, c.n_cells]); } }
  // which level: flat colour far, preview level L (pictures w * 2^L about 42..85 px), cells near
  const Lf = Math.log2(60 / w), maxL = PV?.levels.length ? Math.max(...PV.levels.map(l => l.L)) : 0;
  let A = Math.floor(Lf), t = Lf - A; t = Math.min(1, Math.max(0, (t - 0.35) / 0.3)); t = t * t * (3 - 2 * t);
  if (A < 0) { A = 0; t = 0; }
  const farFade = Math.min(1, Math.max(0, (Lf - (maxL + 0.4)) / 0.5));     // beyond the coarsest preview: flat colours
  let want = N.update(v, w);
  if (PV && A <= maxL + 1) want += PV.update((t > 0.02 ? [A, A + 1] : [A]).filter(L => L >= 1 && L <= maxL), vis.slice().sort((a, b) => ((a.box[0] + a.box[2]) / 2 - v.cx) ** 2 + ((a.box[1] + a.box[3]) / 2 - v.cy) ** 2 - (((b.box[0] + b.box[2]) / 2 - v.cx) ** 2 + ((b.box[1] + b.box[3]) / 2 - v.cy) ** 2)));
  M.lastWant = want;
  R.begin(cam);
  const mode = B.hasArrivals ? state.mode : 0, on = onMask();
  // count as brightness at far and preview levels when the glow shows count (cells carry it in the ring instead)
  // far: full range; previews: gentler, so a continent stays filled; cells: the ring carries it
  // one strength at every zoom: a level-dependent strength made cells change brightness as levels crossed
  const pvOn = !!PV?.levels.length, ringFrom = pvOn ? 30 : 6;
  const countLit = state.glow === 1 ? 0.45 : 0;
  const base = { mode, on, dim: DIM, countLit, density: w >= ringFrom ? state.glow : 0, landCol: LAND, glow: [0.95, 0.72, 0.38], t32: N.arrays[32], t96: N.arrays[96], tl: PV?.tex };
  const minPx = 1.6;
  // countries (family land with a coast) only while zoomed out; nearer, the borders hug each territory's own cells
  const famA = 1 - Math.min(1, Math.max(0, (w - 4) / 5));
  if (famA > 0.01) R.hexes(landSet, null, { land: true, landCol: LAND, minPx: w < 3 ? minPx * 0.8 : 0, alpha: famA });
  // the ring between cells grows in with the hexagons (from 6 px without previews, 30 px with), at most ~5 px
  const inset = w < ringFrom ? 1 : 1 - Math.min(0.12 * Math.min(1, (w - ringFrom) / 24), 5 / cam.k);
  const open = []; for (const i of N.openedReady()) open.push(B.cells.q[i], B.cells.r[i]);
  const lodOf = L => { const l = PV?.level(L); return l ? { thumb: 3, lod: l.buf, lodScale: l.f } : { thumb: 0 }; };
  const drawLevel = (L, alpha) => {
    if (L === 0) R.hexes(cellSet, runs, { ...base, inset, thumb: w >= 46 ? 2 : w >= 14 ? 1 : 0, alpha, open });
    else R.hexes(cellSet, runs, { ...base, inset: 1, ...lodOf(L), alpha });
  };
  if (!pvOn) { if (w >= 14) drawLevel(0, 1); else R.hexes(cellSet, runs, { ...base, inset, thumb: 0, minPx }); }
  else if (farFade >= 1) R.hexes(cellSet, runs, { ...base, inset: 1, thumb: 0, minPx });
  else {
    const a0 = Math.min(A, maxL);
    drawLevel(a0, 1);
    if (t > 0.001 && A + 1 <= maxL) drawLevel(A + 1, t);
    if (farFade > 0) R.hexes(cellSet, runs, { ...base, inset: 1, thumb: 0, alpha: farFade, minPx });
  }
  M.level = { Lf: +Lf.toFixed(2), A, t: +t.toFixed(2), w: +w.toFixed(1) };
  // borders: cluster edges fade in once hexagons are a couple of pixels; family edges always
  const ca = Math.min(1, Math.max(0, (w - 1.2) / 2.5));
  const cRuns = runs ? vis.map(c => G.clusterRange.get(c.id)).filter(Boolean) : null;
  // far: thin dark-ish region lines so the land's colour leads; families a little heavier and lighter
  R.lines(clusterLines, cRuns, w < 8 ? 0.7 : w < 30 ? 1.1 : 1.5, w < 6 ? [0.05, 0.07, 0.08, 0.55 * ca] : [0.88, 0.85, 0.77, 0.8 * ca]);
  const famLineA = Math.min(1, Math.max(0, (w - 1.5) / 1.5)) * famA;     // none at the world rung: there the land colour leads
  R.lines(familyLines, null, 1.2, [0.86, 0.83, 0.74, 0.55 * famLineA]);
  for (const p of N.pictureDraw(R, litOf)) if (p.n) R.images(p.tex, p.data, p.n);
  drawOverlay(v, w, vis);
  hud(v, w);
  const cpu = performance.now() - t0; M.cpu.push(cpu); if (M.cpu.length > 600) M.cpu.shift(); M.frames.push(dt); if (M.frames.length > 600) M.frames.shift();
  if (N.pending() || PV?.pending() || anim) dirty = true;
}

// ---- names ---------------------------------------------------------------------------------------------------------------
const sx = x => (x - cam.cx) * cam.k + W / 2, sy = y => (y - cam.cy) * cam.k + H / 2;
function drawOverlay(v, w, vis) {
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0); ctx.clearRect(0, 0, W, H);
  const placed = [], hit = b => placed.some(p => !(b[2] < p[0] || b[0] > p[2] || b[3] < p[1] || b[1] > p[3]));
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
  const busy = w >= 12;                // pictures behind the names: a plate, not just a halo
  // cluster names: inside the territory, largest first; they fade in as the territory grows and out once it fills the screen
  const seen = new Map(); let nNames = 0;
  const minWH = Math.min(W, H);
  for (const c of vis.slice().sort((a, b) => b.n - a.n)) {
    const D = Math.sqrt(c.n_cells) * w; if (D < 46) continue;
    const fadeIn = Math.min(1, (D - 46) / 30), fadeOut = 1 - Math.min(1, Math.max(0, (D - minWH * 0.7) / (minWH * 0.5))), a = fadeIn * fadeOut;
    if (a < 0.05) continue;
    const x = sx(c.label?.[0] ?? (c.box[0] + c.box[2]) / 2), y = sy(c.label?.[1] ?? (c.box[1] + c.box[3]) / 2);
    if (x < -60 || y < -20 || x > W + 60 || y > H + 20) continue;
    const weak = (c.name_overlap ?? 1) < 0.5, px = D > 220 ? 15 : 13;
    ctx.font = `${weak ? 'italic ' : ''}600 ${px}px system-ui, sans-serif`;
    const tw = ctx.measureText(c.name).width, box = [x - tw / 2 - 7, y - px * 0.8, x + tw / 2 + 7, y + px * 0.8];
    if (hit(box)) continue;
    if ((seen.get(c.name) || []).some(([u, q]) => Math.hypot(u - x, q - y) < 260)) continue;
    placed.push(box); (seen.get(c.name) || seen.set(c.name, []).get(c.name)).push([x, y]); nNames++;
    if (busy) { ctx.fillStyle = `rgba(16,18,20,${0.78 * a})`; roundRect(box[0], box[1], box[2] - box[0], box[3] - box[1], 5); ctx.fill(); }
    else { ctx.lineWidth = 3.5; ctx.strokeStyle = `rgba(10,14,17,${0.85 * a})`; ctx.strokeText(c.name, x, y); }
    ctx.fillStyle = (B.hasArrivals && state.mode && c.state === 'new') ? `rgba(240,194,90,${a})` : `rgba(244,240,230,${a * (weak ? 0.88 : 1)})`;
    ctx.fillText(c.name, x, y);
  }
  // family names: spaced capitals, like country names; they step back as regions get named
  for (const f of B.families.slice().sort((a, b) => b.n - a.n)) {
    const bw = (f.bbox[2] - f.bbox[0]) * cam.k; if (bw < 70) continue;
    const a = Math.min(1, (bw - 70) / 60) * (1 - Math.min(1, Math.max(0, (w - 4) / 6))) * (1 - Math.min(1, Math.max(0, (bw - W * 1.4) / W)));
    if (a < 0.05) continue;
    const x = sx(f.label[0]), y = sy(f.label[1]); if (x < -100 || x > W + 100 || y < -30 || y > H + 30) continue;
    const px = Math.max(12, Math.min(20, bw / 14)), text = f.name.toUpperCase();
    ctx.font = `600 ${px}px Georgia, 'Times New Roman', serif`;
    ctx.letterSpacing = `${(px * 0.12).toFixed(1)}px`;
    const tw = ctx.measureText(text).width, box = [x - tw / 2, y - px * 0.7, x + tw / 2, y + px * 0.7];
    const L0 = sideBar() + 8, R0 = W - (W > 900 ? 190 : 8);   // keep clear of the options box and the ladder
    if (hit(box) || box[0] < L0 || box[2] > R0 || box[1] < 70 || box[3] > H - 30) { ctx.letterSpacing = '0px'; continue; }
    placed.push(box);
    ctx.lineWidth = 5; ctx.strokeStyle = `rgba(8,11,14,${0.9 * a})`; ctx.strokeText(text, x, y);
    ctx.fillStyle = `rgba(246,236,206,${a})`; ctx.fillText(text, x, y); ctx.letterSpacing = '0px';
  }
  M.namesShown = nNames;
  // the cell under the pointer (desktop) or the book's cell: a hexagon outline
  const mark = (i, colour, lw) => {
    const C = B.cells, cx = sx(C.x[i]), cy = sy(C.y[i]), r = cam.k;
    ctx.beginPath(); for (let k = 0; k < 6; k++) { const an = (Math.PI / 180) * (60 * k - 30); const px = cx + r * Math.cos(an), py = cy + r * Math.sin(an); k ? ctx.lineTo(px, py) : ctx.moveTo(px, py); }
    ctx.closePath(); ctx.lineWidth = lw; ctx.strokeStyle = colour; ctx.stroke();
  };
  const tag = $('tag');
  let tagText = '';
  if (state.hover && w >= 14 && !book.open) {
    const [mx, my] = toMap(...state.hover), c = G.cellAt(mx, my);
    if (c >= 0) { mark(c, 'rgba(240,194,90,0.95)', 2); tagText = cellLine(c); tag.style.transform = `translate(${Math.round(state.hover[0] + 14)}px, ${Math.round(state.hover[1] + 12)}px)`; }
  }
  if (bookCell >= 0) mark(bookCell, '#f0c25a', 2.5);
  if (tag.textContent !== tagText) tag.textContent = tagText; tag.hidden = !tagText;
}
function cellLine(c) {
  const n = B.cells.count[c];
  return `${fmt(n)} picture${n === 1 ? '' : 's'} · ${n <= OPEN_MAX ? 'click to open, or zoom in' : 'click to open the book'}`;
}
function roundRect(x, y, w, h, r) { ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }

// ---- heads-up display: what the view is centred on, and the zoom ladder -------------------------------------------
let hudKey = '';
function hud(v, w) {
  const R2 = rungs();
  const c = G.nearCell(cam.cx, cam.cy, 5);
  let cl = c >= 0 ? B.byId.get(B.cells.cluster[c]) : null;
  if (!cl) { let bd = Infinity; for (const k of B.clusters) { const x = k.label?.[0] ?? (k.box[0] + k.box[2]) / 2, y = k.label?.[1] ?? (k.box[1] + k.box[3]) / 2, d = (x - cam.cx) ** 2 + (y - cam.cy) ** 2; if (d < bd) { bd = d; cl = k; } } if (bd * cam.k * cam.k > (Math.min(W, H) * 0.6) ** 2) cl = null; }
  const f = cl ? B.famById.get(cl.family) : null;
  const zoomedOut = w < 2.2 && !cl;
  // ladder position: interpolate log hexagon width between rungs
  const ws = R2.map(rungW), lw = Math.log(w); let pos = 0;
  for (let i = 0; i < ws.length - 1; i++) { const a = Math.log(ws[i]), b = Math.log(ws[i + 1]); if (lw >= a) pos = i + Math.min(1, (lw - a) / Math.max(1e-6, b - a)); }
  const cellN = c >= 0 && w >= 30 ? B.cells.count[c] : 0;      // the cell aimed at, once cells are visible
  const key = `${f?.id}|${cl?.id}|${pos.toFixed(2)}|${cellN}|${zoomedOut}`;
  M.hud = { family: f?.name, cluster: cl?.name, pos: +pos.toFixed(2) };
  if (key === hudKey) return; hudKey = key;
  $('h-fam').textContent = f ? f.name : (zoomedOut ? 'The whole map' : 'Open sea'); $('h-fam').dataset.fit = f ? `f${f.id}` : 'home';
  $('h-fam-n').textContent = f ? `${many(f.n_clusters, 'region')} · ${about(f.n)} pictures` : zoomedOut ? `${fmt(B.clusters.length)} regions · ${about(B.manifest.n_rows)} pictures` : 'no region here · click for the whole map';
  $('h-sep').style.visibility = cl ? 'visible' : 'hidden';
  $('h-clu').textContent = cl ? cl.name : ''; $('h-clu').classList.toggle('weak', !!cl && (cl.name_overlap ?? 1) < 0.5); $('h-clu').dataset.fit = cl ? `c${cl.id}` : '';
  $('h-clu-n').textContent = cl ? `${many(cl.n_cells, 'cell')} · ${about(cl.n)} pictures` : '';
  // ladder
  const els = $('ladder').children, last = R2.length - 1;
  for (let i = 0; i < R2.length; i++) {
    const el = els[i]; if (!el) continue; el.classList.toggle('here', Math.round(pos) === i); el.classList.toggle('past', i < Math.round(pos));
    if (i === last) el.querySelector('.l').textContent = cellN > OPEN_MAX ? `Open the book` : 'Pictures';
    if (i === last) el.title = cellN > OPEN_MAX ? `This cell holds ${fmt(cellN)} pictures: too many to lay out on the map, so it opens as a book` : R2[i].says;
  }
  $('ladder-mark').style.setProperty('--p', (pos / last).toFixed(4));
  const next = Math.min(last, Math.floor(pos + 0.5) + 1), here = Math.round(pos);
  $('ladder-next').textContent = here >= last ? (cellN > OPEN_MAX ? `This cell holds ${fmt(cellN)} pictures: tap it to open the book.` : 'All the way down: each cell shows its own pictures.')
    : next === last && cellN > OPEN_MAX ? `Next: open the book of this cell (${fmt(cellN)} pictures)` : `Next: ${R2[next].says}`;
}
$('hud').addEventListener('click', e => {
  const fit = e.target.closest('[data-fit]')?.dataset.fit; if (!fit) return;
  if (fit === 'home') flyTo(homeView()); else if (fit[0] === 'f') flyTo(fitBox(B.famById.get(+fit.slice(1)).bbox)); else if (fit[0] === 'c') flyTo(fitBox(B.byId.get(+fit.slice(1)).box, 1.4));
});
function buildLadder() {
  const el = $('ladder'); el.replaceChildren();
  const R2 = rungs();
  R2.forEach((r, i) => {
    const b = document.createElement('button'); b.className = 'rung'; b.innerHTML = `<span class="d"></span><span class="l">${r.label}</span>`; b.title = r.says;
    b.onclick = () => {
      if (i === R2.length - 1) { const c = G.nearCell(cam.cx, cam.cy, 3); if (c >= 0 && B.cells.count[c] > OPEN_MAX) { openBook(c); return; } }
      const k = i === 0 ? homeView().k : rungW(r) / SQ3; flyTo(i === 0 ? homeView() : { cx: cam.cx, cy: cam.cy, k });
    };
    el.append(b);
  });
}

// ---- controls ---------------------------------------------------------------------------------------------------------------
function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove('show'), 2800); }
$('toggle-controls').addEventListener('click', () => { const x = $('bar').classList.toggle('expanded'); $('toggle-controls').textContent = x ? 'Hide' : 'Options'; });
$('home').addEventListener('click', () => flyTo(homeView()));
$('copy').addEventListener('click', () => {
  clearTimeout(hashTimer); hashNow(); const url = location.href; let ok = false;
  try { if (navigator.clipboard && isSecureContext) { navigator.clipboard.writeText(url); ok = true; } } catch {}
  if (!ok) { const ta = document.createElement('textarea'); ta.value = url; document.body.append(ta); ta.select(); try { ok = document.execCommand('copy'); } catch {} ta.remove(); }
  toast(ok ? 'Link copied' : url);
});
$('show').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; state.mode = +b.dataset.mode; sync(); changed(); });
$('glow').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; state.glow = +b.dataset.glow; sync(); changed(); });
function sync() {
  for (const b of $('show').querySelectorAll('button')) b.classList.toggle('on', +b.dataset.mode === state.mode);
  for (const b of $('glow').querySelectorAll('button')) b.classList.toggle('on', +b.dataset.glow === state.glow);
  for (const b of $('previews').querySelectorAll('button')) b.classList.toggle('on', (b.dataset.pv === '1') === state.previews);
}
const jumpAt = new Map();
function buildControls() {
  $('title').textContent = B.manifest.title || (parseName(B.name) ? `MONET${parseName(B.name).version === 'base' ? '' : ' plus seven collections'}` : B.manifest.name);
  $('g-show').hidden = !B.hasArrivals;
  const ul = $('colls'); ul.replaceChildren();
  for (const c of B.collections.filter(c => c.kind !== 'base')) {
    const li = document.createElement('li');
    li.innerHTML = `<input type="checkbox" ${state.off.has(c.key) ? '' : 'checked'}><label><span class="dot" style="background:${c.colour}"></span><span class="nm"></span></label><span class="n">${fmt(c.n)}</span><button>Find</button>`;
    li.querySelector('.nm').textContent = c.name; li.title = `${c.name}: ${fmt(c.n)} pictures${c.kind === 'far' ? ', on an island' : ', beside the regions they resemble'}${c.licence ? ' · licence: ' + c.licence : ''}`;
    const cb = li.querySelector('input'); cb.onchange = () => { if (cb.checked) state.off.delete(c.key); else state.off.add(c.key); changed(); };
    li.querySelector('label').onclick = () => { cb.checked = !cb.checked; cb.onchange(); };
    li.querySelector('button').onclick = () => {
      hideHint();
      const places = B.clusters.filter(k => (k.collection_mix?.[c.key] || 0) >= Math.max(20, 0.005 * c.n)).sort((a, b) => b.collection_mix[c.key] - a.collection_mix[c.key]);
      if (!places.length) { toast(`No region holds ${c.name}`); return; }
      const i = ((jumpAt.get(c.key) ?? -1) + 1) % places.length, k = places[i]; jumpAt.set(c.key, i);
      flyTo(fitBox(k.box, 1.8), 800); toast(`${c.name}: place ${i + 1} of ${places.length} · ${fmt(k.collection_mix[c.key])} of its ${fmt(c.n)} pictures · ${k.name}`);
    };
    ul.append(li);
  }
  sync();
}
const exists = async name => { try { return (await fetch(`${DATA_ROOT}${name}/manifest.json`, { method: 'HEAD' })).ok; } catch { return false; } };
async function buildSwitches() {
  const me = parseName(B.name);
  for (const [id, field, labels] of [['version', 'version', VERSIONS], ['layout', 'layout', LAYOUTS]]) {
    const g = $(`g-${id}`), seg = $(id); seg.replaceChildren();
    if (!me) { g.hidden = true; continue; }
    const opts = [];
    for (const val of Object.keys(labels)) { const name = nameOf(field === 'layout' ? val : me.layout, field === 'version' ? val : me.version); if (name === B.name || await exists(name)) opts.push([val, name]); }
    g.hidden = opts.length < 2;
    for (const [val, name] of opts) {
      const b = document.createElement('button'); b.textContent = labels[val]; b.classList.toggle('on', name === B.name);
      b.onclick = () => { if (name !== B.name) return switchTo(name, field === 'layout').catch(e => { console.error('switch', e); toast('Could not open that map: ' + e.message); }); }; seg.append(b);
    }
  }
}

// ---- loading ---------------------------------------------------------------------------------------------------------------
/** previews: the lod tables and sheets are only fetched while previews are on */
function startPreviews() {
  const nb = B; if (PV || !nb) return;
  (nb.lods ? Promise.resolve() : nb.loadLods()).then(() => { if (B !== nb || !state.previews || PV) return; PV = createPreview(B, R, O, { layers: phone ? 10 : 24 }); PV.onChange = () => { dirty = true; }; dirty = true; M.lodAt = performance.now(); }).catch(e => console.warn('lod', e.message));
}
function setPreviews(on) {
  state.previews = on; if (on) startPreviews(); else { PV?.dispose(); PV = null; }
  buildLadder(); hudKey = ''; sync(); changed();
}
$('previews').addEventListener('click', e => { const b = e.target.closest('button'); if (b) setPreviews(b.dataset.pv === '1'); });
async function load(name) {
  const nb = await openBundle(name);
  N?.dispose(); PV?.dispose(); book.close();
  B = nb; M.bundle = B.name;
  const b = B.manifest.bounds; O = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]; R.setOrigin(O);
  const C = B.cells, n = C.n, pos = new Float32Array(n * 2), qr = new Int16Array(n * 2);
  for (let i = 0; i < n; i++) { pos[i * 2] = C.x[i] - O[0]; pos[i * 2 + 1] = C.y[i] - O[1]; qr[i * 2] = C.q[i]; qr[i * 2 + 1] = C.r[i]; }
  cellSet = R.hexSet({ pos, col: C.rgb, info: C.info, qr }, n);
  const tg = performance.now(); G = buildGeom(B, O); M.geomMs = G.ms;
  landSet = R.hexSet({ pos: G.land }, G.land.length / 2);
  clusterLines = R.lineSet(G.clusterSegs); familyLines = R.lineSet(G.familySegs);
  N = createNear(B, R, cellSet, phone ? { layers32: 32, layers96: 6, pages: 2, inflight: 3, thumbInflight: 8 } : {});
  N.geom = G; N.onChange = () => { dirty = true; };
  PV = null;
  if (state.previews) startPreviews();
  buildControls(); buildSwitches(); buildLadder(); hudKey = ''; dirty = true;
}
/** switch bundles; a layout switch keeps the cluster the view was centred on (coordinates differ), a version switch keeps x, y */
async function switchTo(name, layout = false) {
  const c = G.nearCell(cam.cx, cam.cy, 8), clId = c >= 0 ? B.cells.cluster[c] : null, keep = { ...cam }, wasW = hexW();
  await load(name);
  if (layout && clId !== null && B.byId.get(clId)) { const t = fitBox(B.byId.get(clId).box, 1.4); Object.assign(cam, t); }
  else Object.assign(cam, keep);
  clampCam(); changed();
}
M.switchTo = switchTo; M.flyTo = flyTo; M.fitBox = (b, p) => fitBox(b, p);
M.setView = (x, y, z) => { anim = null; cam.cx = x; cam.cy = y; cam.k = 2 ** z; clampCam(); changed(); };
M.setHexW = (w, x = cam.cx, y = cam.cy) => M.setView(x, y, Math.log2(w / SQ3));
M.idle = () => !!N && !anim && !dirty && N.pending() === 0 && !(PV?.pending()) && M.lastWant === 0;
M.totalBytes = totalBytes;

(async () => {
  const h = readHash(); let name = h.bundle || window.HEX_BUNDLE;
  if (!name) for (const n of DEFAULTS) if (await exists(n)) { name = n; break; }
  try { await load(name); } catch (e) { $('loading').textContent = `This map could not be opened (${name}): ${e.message}`; console.error(e); return; }
  state.mode = +(h.show || 0) || 0; state.glow = h.glow !== undefined ? +h.glow : 1; if (h.pv === '1') setPreviews(true); if (h.off) for (const k of h.off.split(',')) state.off.add(k);
  buildControls();
  if (h.x && h.y && h.z) { cam.cx = +h.x; cam.cy = +h.y; cam.k = 2 ** +h.z; } else Object.assign(cam, homeView());
  clampCam(); dirty = true; requestAnimationFrame(frame);
  requestAnimationFrame(() => { $('loading').classList.add('gone'); state.ready = true; M.readyAt = performance.now(); M.bytesAtReady = totalBytes(); });
})();
