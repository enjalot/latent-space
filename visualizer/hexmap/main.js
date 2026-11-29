/** hexmap visualizer: pan and zoom a baked hexmap bundle (docs/hexmap-format.md). It computes nothing about the
 *  map's shape: far view from baked tile pyramids and borders, near view from cells and borders by block, names from
 *  the baked label table. Where data lives and which maps to offer: config.js.
 *  Hash: #bundle=<name>&x=&y=&z=<log2 px per map unit>&show=<0|1|2>&off=<keys>&glow=<0|1|2>&pv=1&fo=1&fc=<facet>:<from>-<to>
 *  window.hexmap exposes state for scripted checks (tools/shots.mjs, test/smoke.mjs). */
import { openBundle, stats, totalBytes, SQ3, DATA_ROOT } from './bundle.js';
import config from './config.js';
import { createRenderer } from './gl.js';
import { createBlocks } from './blocks.js';
import { createFar } from './far.js';
import { createNear } from './near.js';
import { createPreview } from './preview.js';
import { createBook } from './book.js';
import { createFacets, rangeText } from './facets.js';

const OPEN_MAX = 91;           // a cell opens into its own pictures on the map up to this many; bigger ones open as a book

const $ = id => document.getElementById(id);
const phone = matchMedia('(pointer: coarse)').matches;
const fmt = n => Math.round(n).toLocaleString('en-US');
const many = (n, one, more = one + 's') => `${fmt(n)} ${n === 1 ? one : more}`;
const about = n => (n >= 1e6 ? `${(n / 1e6).toPrecision(n >= 1e7 ? 3 : 2)} million` : n >= 1e4 ? `${fmt(Math.round(n / 1000))} thousand` : fmt(n));

const canvas = $('map'), over = $('overlay'), ctx = over.getContext('2d');
const R = createRenderer(canvas);
let B = null, G = null, N = null, PV = null, FAR = null, FC = null, O = [0, 0];      // FC: facet filters (facets.js)      // G: the block manager (cell lookups)
let W = innerWidth, H = innerHeight; const DPR = Math.min(devicePixelRatio || 1, 3);      // full device resolution up to 3x (it was capped at 2: blurry on 3x phones)
const cam = { cx: 0, cy: 0, k: 1 };
const state = { mode: 0, off: new Set(), glow: 1, previews: false, famOutline: false, guide: false, panel: true, ready: false, hover: null };
let dirty = true, anim = null;
const M = window.hexmap = { cam, state, stats, cpu: [], frames: [], get B() { return B; }, get N() { return N; }, get G() { return G; }, get PV() { return PV; }, get FAR() { return FAR; }, get FC() { return FC; } };

function resize() {
  W = innerWidth; H = innerHeight; R.resize(W, H, DPR);
  over.width = Math.round(W * DPR); over.height = Math.round(H * DPR); over.style.width = W + 'px'; over.style.height = H + 'px'; dirty = true;
}
addEventListener('resize', resize); resize();

// ---- camera and the zoom ladder ---------------------------------------------------------------------------------
const hexW = () => SQ3 * cam.k;                       // a hexagon's width on screen, CSS px
// the free area of the screen: below the header, right of the options panel when it is open beside the map (on a phone
// it covers the map instead), left of the zoom guide when shown
const narrow = () => W <= 760 || (phone && W <= 900);
const topBar = () => (narrow() ? 48 : 52);
const sideBar = () => (!narrow() && state.panel ? 320 : 0);
const guideW = () => (state.guide ? (narrow() ? 118 : 186) : 0);
const freeArea = () => ({ x0: sideBar(), y0: topBar(), x1: W - (narrow() ? 0 : guideW()), y1: H - (narrow() && state.guide ? 150 : 0) });
function fitBox([x0, y0, x1, y1], pad = 1.25) {
  const A = freeArea(), w = A.x1 - A.x0 - 40, h = A.y1 - A.y0 - 40;
  const k = Math.min(w / ((x1 - x0) * pad), h / ((y1 - y0) * pad));
  return { cx: (x0 + x1) / 2 - (A.x0 + A.x1 - W) / 2 / k, cy: (y0 + y1) / 2 - (A.y0 + A.y1 - H) / 2 / k, k };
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
  const p = new URLSearchParams(); if (MAPS.length > 1) p.set('map', mapOf(B.name).id); p.set('bundle', B.name); p.set('x', cam.cx.toFixed(3)); p.set('y', cam.cy.toFixed(3)); p.set('z', Math.log2(cam.k).toFixed(3));
  if (state.mode) p.set('show', state.mode); if (state.off.size) p.set('off', [...state.off].join(',')); if (state.glow !== 1) p.set('glow', state.glow); if (state.previews) p.set('pv', 1); if (state.famOutline) p.set('fo', 1); if (state.guide) p.set('zg', 1);
  if (FC?.active) p.set('fc', FC.hash());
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
  root: $('book'), getB: () => B, getLit: () => (B?.hasArrivals || FC?.active ? { mode: B.hasArrivals ? state.mode : 0, off: B.hasArrivals ? state.off : new Set(), facet: facetOn() ? FC.active : null, values: c => FC.values(c) } : null),
  describe: i => {
    const C = B.cells, cl = B.byId.get(C.cluster[i]), f = cl && B.famById.get(cl.family), k = cl ? i - cl.cell_start : 0;
    const part = (text, cls, fn) => { const b = document.createElement('button'); b.className = cls; b.textContent = text; b.onclick = fn; return b; };
    const path = [];
    if (f) path.push(part(f.name, 'fam', () => { book.close(); flyTo(fitBox(f.bbox)); }), document.createTextNode(' › '));
    if (cl) path.push(part(cl.name, 'clu' + ((cl.name_overlap ?? 1) < 0.5 ? ' weak' : ''), () => { book.close(); flyTo(fitBox(cl.box, 1.4)); }));
    return { path, count: `cell ${fmt(k + 1)} of ${fmt(cl?.n_cells || 1)} in this region · ${fmt(C.count[i])} picture${C.count[i] === 1 ? '' : 's'}`,
      hasPrev: cl && k > 0, hasNext: cl && k < cl.n_cells - 1 };
  },
  onStep: async d => {
    const C = B.cells, cl = B.byId.get(C.cluster[bookCell]); if (!cl) return;
    const k = bookCell - cl.cell_start + d; if (k < 0 || k >= cl.n_cells) return;
    if (!C.have[cl.cell_start + k]) await B.cellRecord(cl.cell_start + k);      // its block is not loaded: 20 bytes by range
    bookCell = cl.cell_start + k; cam.cx = C.x[bookCell]; cam.cy = C.y[bookCell]; changed(); book.show(bookCell); M.bookCell = bookCell;
  },
  onClose: () => { bookCell = -1; dirty = true; },
});
function openBook(i, picture = -1) {
  bookCell = i; M.bookCell = i; dirty = true;
  B.record(B.cells.cluster[i]).catch(() => {}).then(() => book.show(i)).then(() => { if (picture >= 0) book.openViewer(picture); });
}
M.openBook = openBook;
/** checks: open cell i's book at its member k (members.bin order) */
M.openMember = async (i, k) => { if (!B.cells.have[i]) await B.cellRecord(i); bookCell = i; M.bookCell = i; return B.record(B.cells.cluster[i]).catch(() => {}).then(() => book.show(i)).then(() => book.openMember(k)); };

// ---- what the shader needs ---------------------------------------------------------------------------------------------
const DIM = 0.24;
const onMask = () => { let m = 0xFFFFFFFF; for (const c of B.collections) if (state.off.has(c.key)) m &= ~(1 << c.id); return (m | 1) >>> 0; };
/** a picture opened on the map: lit, or dimmed by the additions mode, a switched-off collection or the facet range */
function litOf(coll, cluster, cell, k) {
  let lit = 1;
  if (state.mode === 1 && B.hasArrivals) lit = coll !== 0 ? 1 : DIM;
  if (facetOn()) { const vals = FC.valuesNow(cell); if (!vals) lit = Math.min(lit, 0.55); else if (!FC.active.inRange(vals[k])) lit = DIM; }
  if (coll !== 0 && state.off.has(B.collections.find(c => c.id === coll)?.key)) lit = Math.min(lit, DIM * .6);
  return lit;
}
// ---- facet filters (facets.js): a year range lights cells by their share in range, through the same path as additions --
const CELL_BUDGET = phone ? 250000 : 700000;
/** far tiles cannot carry an arbitrary range, so a filter draws real cells at every zoom: only when they all fit */
const facetFits = () => !!B && B.manifest.n_cells <= CELL_BUDGET;
const facetOn = () => !!FC?.active && facetFits();
function facetToBlock(blk) {
  if (!blk.set) return; const A = facetOn() ? FC.active : null;
  if (!A && !blk.facetSet) return;      // a fresh block is already all lit
  const fac = new Float32Array(blk.n); if (A) for (let i = 0; i < blk.n; i++) fac[i] = A.share[blk.orig[i]]; else fac.fill(1);
  R.updateFacet(blk.set, fac); blk.facetSet = !!A;
}
/** one control per facet: a two-handle range over the bins, the map-wide totals as a histogram behind it */
function buildFacets() {
  const g = $('g-facets'); g.replaceChildren(); g.hidden = !FC?.list.length; if (g.hidden) return;
  for (const f of FC.list) {
    const nb = f.nb, tot = f.totals, all = tot.reduce((a, b) => a + b, 0) + f.none, fits = facetFits();
    const box = document.createElement('div'); box.className = 'facet'; box.dataset.key = f.key;
    box.innerHTML = `<div class="label">${f.label}</div><div class="fx-read"></div>
      <div class="fx-box"><canvas class="fx-hist"></canvas><input type="range" class="fx-lo" min="0" max="${nb - 1}" step="1" aria-label="${f.label}: from"><input type="range" class="fx-hi" min="0" max="${nb - 1}" step="1" aria-label="${f.label}: to"></div>
      <div class="fx-foot"><span>${f.labels[0]}</span><button class="fx-clear small">Clear</button><span>${f.labels[nb - 1]}</span></div>
      <p class="note fx-why" ${fits ? 'hidden' : ''}>Too many cells (${fmt(B.manifest.n_cells)}) to light exactly at every zoom here, so this filter is off on this map.</p>`;
    g.append(box);
    const lo = box.querySelector('.fx-lo'), hi = box.querySelector('.fx-hi'), cv = box.querySelector('.fx-hist'), read = box.querySelector('.fx-read'), clr = box.querySelector('.fx-clear');
    const A = FC.active?.key === f.key ? FC.active : null;
    lo.value = A ? A.lo : 0; hi.value = A ? A.hi : nb - 1; lo.disabled = hi.disabled = clr.disabled = !fits;
    const draw = () => {
      const a = +lo.value, z = +hi.value, whole = a === 0 && z === nb - 1, n = tot.slice(a, z + 1).reduce((x, y) => x + y, 0);
      read.textContent = whole ? `All · ${fmt(all)} pictures${f.none ? ` (${fmt(f.none)} without a ${f.label.toLowerCase()})` : ''}` : `${rangeText(f, a, z)} · ${fmt(n)} pictures`;
      clr.disabled = !fits || whole;
      const W2 = cv.clientWidth || 260, H2 = cv.clientHeight || 40; cv.width = W2 * DPR; cv.height = H2 * DPR;
      const c = cv.getContext('2d'); c.setTransform(DPR, 0, 0, DPR, 0, 0); c.clearRect(0, 0, W2, H2);
      const mx = Math.sqrt(Math.max(1, ...tot)), bw = W2 / nb;      // square-root heights: one huge decade does not flatten the rest
      for (let i = 0; i < nb; i++) { const h = Math.max(tot[i] ? 1.5 : 0, Math.sqrt(tot[i] || 0) / mx * (H2 - 2)); c.fillStyle = !whole && i >= a && i <= z ? 'rgba(240,194,90,0.9)' : 'rgba(200,196,186,0.35)'; c.fillRect(i * bw + 0.5, H2 - h, Math.max(1, bw - 1), h); }
    };
    let t = 0;
    const apply = () => { clearTimeout(t); t = setTimeout(() => {
      const a = +lo.value, z = +hi.value, whole = a === 0 && z === nb - 1;
      (whole ? FC.set(null) : FC.set(f.key, a, z)).then(() => changed()).catch(e => toast('Could not load the filter: ' + e.message));
    }, 60); };
    const input = which => () => { if (+lo.value > +hi.value) { if (which === lo) hi.value = lo.value; else lo.value = hi.value; } draw(); apply(); };
    lo.addEventListener('input', input(lo)); hi.addEventListener('input', input(hi));
    box.querySelector('.fx-box').addEventListener('pointerdown', () => FC.load(f).catch(() => {}), { once: true });      // fetch the counts on first touch
    clr.onclick = () => { lo.value = 0; hi.value = nb - 1; draw(); apply(); };
    requestAnimationFrame(draw);
  }
}
/** checks: set facet `key` to the bins from..to (their bounds; null = open end), or clear with clear = true */
M.setFacet = (key, from, to, clear = false) => { const bins = clear ? null : FC.binsFor(key, from, to); if (!clear && !bins) return Promise.resolve(false);
  return (clear ? FC.set(null) : FC.set(key, ...bins)).then(() => { buildFacets(); changed(); return true; }); };
const LAND = [0.165, 0.172, 0.168];
// glow: amber, so it is not mistaken for a border

// ---- frame ----------------------------------------------------------------------------------------------------------------
let lastFrame = performance.now();
function frameNow() { dirty = true; frame(performance.now(), true); }
function frame(now, once) {
  if (!once) requestAnimationFrame(frame); stepAnim(now);
  if (!B || !G) return;
  const dt = now - lastFrame; lastFrame = now;
  if (!dirty) return; dirty = false;
  const t0 = performance.now();
  const v = { x0: cam.cx - W / 2 / cam.k, x1: cam.cx + W / 2 / cam.k, y0: cam.cy - H / 2 / cam.k, y1: cam.cy + H / 2 / cam.k, cx: cam.cx, cy: cam.cy, k: cam.k };
  const w = hexW();
  const vis = B.clusters.filter(c => !(c.box[0] > v.x1 || c.box[2] < v.x0 || c.box[1] > v.y1 || c.box[3] < v.y0));
  // which level: flat colour far, preview level L (pictures w * 2^L about 42..85 px), cells near
  const Lf = Math.log2(60 / w), maxL = PV?.levels.length ? Math.max(...PV.levels.map(l => l.L)) : 0;
  let A = Math.floor(Lf), t = Lf - A; t = Math.min(1, Math.max(0, (t - 0.35) / 0.3)); t = t * t * (3 - 2 * t);
  if (A < 0) { A = 0; t = 0; }
  const farFade = Math.min(1, Math.max(0, (Lf - (maxL + 0.4)) / 0.5));     // beyond the coarsest preview: flat colours
  // far range from tiles; cells by block from hexagons of ~2 px (fetch), cross-fading in over 2.5..3.5 px
  // hand over from far tiles to real cells where the deepest far level would be magnified (below ~0.9 texels per device
  // pixel): on 2x-3x screens that is earlier than the 2.5 px hexagons of a 1x screen. Cells are exact hexagons.
  const wHand = Math.min(2.5, SQ3 * FAR.deepTexelsPerUnit / (0.9 * DPR)), wFull = wHand * 1.4;
  const fOn = facetOn();      // a facet range cannot be carried by far tiles: real cells at every zoom (the map fits the cell budget)
  const cellA = Math.min(1, Math.max(0, (w - wHand) / (wFull - wHand))), farOn = fOn ? G.missing > 0 : w < wFull + 0.1 || G.missing > 0;
  const drawA = fOn ? 1 : cellA;
  FAR.needFlags = state.mode === 1;     // far-add: the holds-arrivals flag
  v.dpr = DPR;
  let want = FAR.update(v, farOn) + G.update(v, fOn || w >= wHand * 0.8) + N.update(v, w);      // far tiles only while they are drawn
  if (PV && A <= maxL + 1) want += PV.update((t > 0.02 ? [A, A + 1] : [A]).filter(L => L >= 1 && L <= maxL), vis.slice().sort((a, b) => ((a.box[0] + a.box[2]) / 2 - v.cx) ** 2 + ((a.box[1] + a.box[3]) / 2 - v.cy) ** 2 - (((b.box[0] + b.box[2]) / 2 - v.cx) ** 2 + ((b.box[1] + b.box[3]) / 2 - v.cy) ** 2)));
  M.lastWant = want;
  R.begin(cam);
  const mode = B.hasArrivals ? state.mode : 0, on = onMask();
  // count as brightness at far and preview levels when the glow shows count (cells carry it in the ring instead)
  // far: full range; previews: gentler, so a continent stays filled; cells: the ring carries it
  // one strength at every zoom: a level-dependent strength made cells change brightness as levels crossed
  const pvOn = !!PV?.levels.length, ringFrom = pvOn ? 30 : 6;
  const farCount = !!B.baked?.farGeom?.meta, countLit = state.glow === 1 ? 0.45 * (farCount ? 1 : cellA) : 0;     // baked-2 far tiles carry count
  const base = { mode, on, facet: fOn, minPx: fOn && w < wHand ? 1.6 : 0, dim: DIM, countLit, density: w >= ringFrom ? state.glow : 0, landCol: LAND, glow: [0.95, 0.72, 0.38], t32: N.tex().small, t96: N.tex().big, tl: PV?.tex };
  const minPx = 1.6;
  // countries (family land with a coast) only while zoomed out; nearer, the borders hug each territory's own cells
  const famA = 1 - Math.min(1, Math.max(0, (w - 4) / 5));
  if (farOn) FAR.draw(v, { mode, on, dim: DIM, countLit: farCount ? countLit : 0 });
  const blks = drawA > 0 ? G.visible : [];
  // the ring between cells grows in with the hexagons (from 6 px without previews, 30 px with), at most ~5 px
  const inset = w < ringFrom ? 1 : 1 - Math.min(0.12 * Math.min(1, (w - ringFrom) / 24), 5 / cam.k);
  const open = []; for (const i of N.openedReady()) open.push(B.cells.q[i], B.cells.r[i]);
  const each = (o, alpha = 1) => { for (const b of blks) R.hexes(b.set, null, { ...o, alpha: alpha * drawA }); };
  const drawLevel = (L, alpha) => {
    if (L === 0) { each({ ...base, inset, thumb: N.thumbOn(w) ? (N.bigSize() ? 2 : 1) : 0, open }, alpha); return; }
    const l = PV?.level(L); if (!l) return;
    for (const b of blks) { const d = b.lod?.[L]; if (d) R.hexes(b.set, null, { ...base, inset: 1, thumb: 3, lod: d.buf, lodScale: l.f, alpha: alpha * drawA }); }
  };
  if (!pvOn) { if (w >= 14) drawLevel(0, 1); else each({ ...base, inset, thumb: 0 }); }
  else if (farFade >= 1) each({ ...base, inset: 1, thumb: 0 });
  else {
    const a0 = Math.min(A, maxL);
    drawLevel(a0, 1);
    if (t > 0.001 && A + 1 <= maxL) drawLevel(A + 1, t);
    if (farFade > 0) each({ ...base, inset: 1, thumb: 0 }, farFade);
  }
  M.level = { Lf: +Lf.toFixed(2), A, t: +t.toFixed(2), w: +w.toFixed(1), cellA: +cellA.toFixed(2) };
  // borders: cluster edges fade in once hexagons are a couple of pixels; family edges always
  const ca = Math.min(1, Math.max(0, (w - 1.2) / 2.5));
  // far: thin dark-ish region lines so the land's colour leads; families a little heavier and lighter
  const cw = w < 8 ? 0.7 : w < 30 ? 1.1 : 1.5, cc = w < 6 ? [0.05, 0.07, 0.08, 0.55 * ca] : [0.88, 0.85, 0.77, 0.8 * ca];
  // family outlines only when asked (switch), from the families rung through regions; thin and quiet
  const famLineA = 0;      // the baked family borders wrap each territory: too busy to read as one area; outlines are hulls (overlay)
  const fc = [0.9, 0.86, 0.74, 0.5 * famLineA];
  if (FAR.lines && cellA < 1) { const fa = 1 - cellA; R.lines(FAR.lines.cluster, null, cw, [cc[0], cc[1], cc[2], cc[3] * fa]); R.lines(FAR.lines.family, null, 1, [fc[0], fc[1], fc[2], fc[3] * fa]); }
  for (const b of blks) { R.lines(b.lineC, null, cw, [cc[0], cc[1], cc[2], cc[3] * cellA]); R.lines(b.lineF, null, 1, [fc[0], fc[1], fc[2], fc[3] * cellA]); }
  for (const p of N.pictureDraw(R, litOf)) if (p.n) R.images(p.tex, p.data, p.n);
  drawOverlay(v, w, vis);
  hud(v, w);
  if (M.afterFrame) M.afterFrame(R.gl, canvas);      // checks: read the drawing buffer in the same task (tools/sweep.mjs)
  const cpu = performance.now() - t0; M.cpu.push(cpu); if (M.cpu.length > 600) M.cpu.shift(); M.frames.push(dt); if (M.frames.length > 600) M.frames.shift();
  if (N.pending() || PV?.pending() || FAR.pending() || G.pending() || anim) dirty = true;
}

// ---- names ---------------------------------------------------------------------------------------------------------------
const sx = x => (x - cam.cx) * cam.k + W / 2, sy = y => (y - cam.cy) * cam.k + H / 2;
function drawOverlay(v, w, vis) {
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0); ctx.clearRect(0, 0, W, H);
  // names straight from the baked table (labels.json, baked-1): shown for z_min <= z < z_max, box centred on the anchor;
  // short fades at the ends of a range; the phone set below 700 CSS px wide
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
  const busy = w >= 12, z = Math.log2(cam.k), set = W < 700 ? 'phone' : 'desktop', FADE = 0.25; let nNames = 0;
  // baked-4 ranges follow the owner's rules (no names at the world view; cluster names until the 14 px thumbnail zoom):
  // the table is used as it is. Older tables get the same rules as guards.
  const famW = rungW(RUNGS[1]), baked4 = !!B.baked?.labels4;
  const wA = baked4 ? 1 : Math.min(1, Math.max(0, (w - famW * 0.75) / (famW * 0.25)));
  const thumbA = baked4 ? 1 : 1 - Math.min(1, Math.max(0, (w - 14) / 4));
  const FA = freeArea(), vx0 = FA.x0 + 8, vx1 = FA.x1 - 8, vy0 = FA.y0 + 6, vy1 = FA.y1 - 30;
  for (const l of labelsBy[set] || []) {
    const clu = l.kind === 'cluster';
    if (z < l.z_min || ((!clu || baked4) && z >= l.z_max) || wA <= 0) continue;
    const a = wA * Math.min(1, l.z_min < -50 ? 1 : (z - l.z_min) / FADE, clu ? (baked4 ? Math.min(1, (l.z_max - z) / 0.12) : thumbA) : (l.z_max - z) / FADE); if (a < 0.03) continue;
    let x = sx(l.x), y = sy(l.y);
    // drawn at the baked anchor only: the bake guarantees no two names overlap there; a name moved to stay on screen
    // could land on another, so names whose anchor leaves the view simply leave with it
    if (x < -l.w || x > W + l.w || y < -40 || y > H + 40) continue;
    nNames++;
    const fam = l.kind === 'family', lh = fam ? 19 : 16 * l.s, y0 = y - (l.lines.length - 1) * lh / 2;
    if (fam) {
      ctx.font = `400 15px Georgia, 'Times New Roman', serif`; ctx.letterSpacing = '3px';
      l.lines.forEach((t, i) => { const T = t.toUpperCase(); ctx.lineWidth = 5; ctx.strokeStyle = `rgba(8,11,14,${0.9 * a})`; ctx.strokeText(T, x, y0 + i * lh); ctx.fillStyle = `rgba(246,236,206,${a})`; ctx.fillText(T, x, y0 + i * lh); });
      ctx.letterSpacing = '0px'; continue;
    }
    const c = B.byId.get(l.id), weak = c?.rec ? (c.name_overlap ?? 1) < 0.5 : !!c?.weak;     // baked-3 startup carries the flag
    ctx.font = `${weak ? 'italic ' : ''}600 ${13 * l.s}px system-ui, sans-serif`;      // baked-7 size: labels.json scale
    if (busy) { ctx.fillStyle = `rgba(16,18,20,${0.78 * a})`; roundRect(x - l.w / 2, y - l.h / 2, l.w, l.h, 5); ctx.fill(); }
    const fill = (B.hasArrivals && state.mode && c?.state === 'new') ? `rgba(240,194,90,${a})` : `rgba(244,240,230,${a * (weak ? 0.88 : 1)})`;
    l.lines.forEach((t, i) => { if (!busy) { ctx.lineWidth = 4.5; ctx.strokeStyle = `rgba(8,11,14,${0.92 * a})`;      // strong halo: names may overhang water and other land
      ctx.strokeText(t, x, y0 + i * lh); } ctx.fillStyle = fill; ctx.fillText(t, x, y0 + i * lh); });
  }
  M.namesShown = nNames;
  // family outlines (switch): baked locate index closed and smoothed per family, from the families rung through regions
  if (state.famOutline && famHulls) {
    const fa = Math.min(1, Math.max(0, (w - famW * 0.75) / (famW * 0.25))) * (1 - Math.min(1, Math.max(0, (w - 12) / 6)));
    if (fa > 0.02) {
      ctx.lineJoin = 'round'; ctx.setLineDash([]);
      for (const P of famHulls) {
        ctx.beginPath();
        for (let i = 0; i < P.length; i++) { const x = sx(P[i][0]), y = sy(P[i][1]); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
        ctx.closePath();
        ctx.lineWidth = 3; ctx.strokeStyle = `rgba(8,11,14,${0.45 * fa})`; ctx.stroke();
        ctx.lineWidth = 1.2; ctx.strokeStyle = `rgba(236,226,198,${0.55 * fa})`; ctx.stroke();
      }
      ctx.setLineDash([]);
    }
  }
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
  const n = B.cells.count[c], what = facetOn() ? `${fmt(FC.active.inr[c])} of ${many(n, 'picture')} in ${FC.active.text}` : many(n, 'picture');
  return `${what} · ${n <= OPEN_MAX ? 'click to open, or zoom in' : 'click to open the book'}`;
}
function roundRect(x, y, w, h, r) { ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }

// ---- heads-up display: what the view is centred on, and the zoom ladder -------------------------------------------
let hudKey = '';
function hud(v, w) {
  if (hudHeld) return;      // the old map's display stays while its picture is held
  const R2 = rungs();
  const c = G.nearCell(cam.cx, cam.cy, 5);
  let cl = c >= 0 ? B.byId.get(B.cells.cluster[c]) : null;
  if (!cl) { const id = G.clusterAt(cam.cx, cam.cy); if (id >= 0) cl = B.byId.get(id) || null; }      // baked locate index
  if (!cl) { let bd = Infinity; for (const k of B.clusters) { const x = k.label?.[0] ?? (k.box[0] + k.box[2]) / 2, y = k.label?.[1] ?? (k.box[1] + k.box[3]) / 2, d = (x - cam.cx) ** 2 + (y - cam.cy) ** 2; if (d < bd) { bd = d; cl = k; } } if (bd * cam.k * cam.k > (Math.min(W, H) * 0.6) ** 2) cl = null; }
  if (cl && B.record && !cl.rec) B.record(cl.id).then(() => { hudKey = ''; dirty = true; }).catch(() => {});
  const f = cl ? B.famById.get(cl.family) : null;
  const zoomedOut = w < 2.2 && !cl;
  // ladder position: interpolate log hexagon width between rungs
  const ws = R2.map(rungW), lw = Math.log(w); let pos = 0;
  for (let i = 0; i < ws.length - 1; i++) { const a = Math.log(ws[i]), b = Math.log(ws[i + 1]); if (lw >= a) pos = i + Math.min(1, (lw - a) / Math.max(1e-6, b - a)); }
  const cellN = c >= 0 && w >= 30 ? B.cells.count[c] : 0;      // the cell aimed at, once cells are visible
  const fa = facetOn() ? FC.active : null, inr = (n, x) => (fa ? `${fmt(x)} of ${fmt(n)} pictures in range` : `${about(n)} pictures`);
  const key = `${f?.id}|${cl?.id}|${pos.toFixed(2)}|${cellN}|${zoomedOut}|${fa ? FC.version : 0}`;
  M.hud = { family: f?.name, cluster: cl?.name, pos: +pos.toFixed(2) };
  document.body.classList.toggle('trail-wins', !!cl && w >= rungW(RUNGS[2]) * 0.9);      // phones: title at world/families, trail inside a region
  if (key === hudKey) return; hudKey = key;
  $('h-fam').textContent = f ? f.name : (zoomedOut ? 'The whole map' : 'Open sea'); $('h-fam').dataset.fit = f ? `f${f.id}` : 'home';
  $('h-fam-n').textContent = f ? `${many(f.n_clusters, 'region')} · ${inr(f.n, fa?.byFamily.get(f.id) || 0)}` : zoomedOut ? `${fmt(B.clusters.length)} regions · ${inr(B.manifest.n_rows, fa?.total || 0)}` : 'no region here · click for the whole map';
  $('h-sep').style.visibility = cl ? 'visible' : 'hidden';
  $('h-clu').textContent = cl ? cl.name : ''; $('h-clu').classList.toggle('weak', !!cl && (cl.rec || cl.weak === undefined ? (cl.name_overlap ?? 1) < 0.5 : cl.weak)); $('h-clu').dataset.fit = cl ? `c${cl.id}` : '';
  $('h-clu-n').textContent = !cl ? '' : cellN ? `this cell: ${fa ? `${fmt(fa.inr[c])} of ${many(cellN, 'picture')} in range` : many(cellN, 'picture')} · ${cellN > OPEN_MAX ? 'tap it to open the book' : 'tap to open, or zoom in'}` : `${many(cl.n_cells, 'cell')} · ${inr(cl.n, fa?.byCluster.get(cl.id) || 0)}`;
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
/** the options panel: open by default on desktop, closed on phones; the choice is remembered (local storage) */
const PANEL_KEY = 'hexmap.panel';
function applyPanel() {
  document.body.classList.toggle('panel-closed', !state.panel); $('panel-btn').setAttribute('aria-expanded', state.panel);
  dirty = true;
}
{ const saved = (() => { try { return localStorage.getItem(PANEL_KEY); } catch { return null; } })();
  state.panel = saved === null ? !narrow() : saved === '1'; applyPanel(); }
$('panel-btn').addEventListener('click', () => {
  state.panel = !state.panel; applyPanel(); try { localStorage.setItem(PANEL_KEY, state.panel ? '1' : '0'); } catch {}
});
function applyGuide() { $('ladder-box').hidden = !state.guide; dirty = true; }
$('zoomguide').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { state.guide = b.dataset.zg === '1'; applyGuide(); sync(); changed(); } });
$('home').addEventListener('click', () => flyTo(homeView()));
$('copy').addEventListener('click', () => {
  clearTimeout(hashTimer); hashNow(); const url = location.href; let ok = false;
  try { if (navigator.clipboard && isSecureContext) { navigator.clipboard.writeText(url); ok = true; } } catch {}
  if (!ok) { const ta = document.createElement('textarea'); ta.value = url; document.body.append(ta); ta.select(); try { ok = document.execCommand('copy'); } catch {} ta.remove(); }
  toast(ok ? 'Link copied' : url);
});
$('show').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; state.mode = +b.dataset.mode; sync(); changed(); book.refreshLit(); });
$('glow').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; state.glow = +b.dataset.glow; sync(); changed(); });
function sync() {
  for (const b of $('show').querySelectorAll('button')) b.classList.toggle('on', +b.dataset.mode === state.mode);
  for (const b of $('glow').querySelectorAll('button')) b.classList.toggle('on', +b.dataset.glow === state.glow);
  for (const b of $('previews').querySelectorAll('button')) b.classList.toggle('on', (b.dataset.pv === '1') === state.previews);
  for (const b of $('famoutline').querySelectorAll('button')) b.classList.toggle('on', (b.dataset.fo === '1') === state.famOutline);
  for (const b of $('zoomguide').querySelectorAll('button')) b.classList.toggle('on', (b.dataset.zg === '1') === state.guide);
}
const jumpAt = new Map();
/** description, licence, credit and home page of a collection, from manifest.info.collections (nothing per collection here) */
function aboutNodes(c) {
  const m = { ...(B.info?.collections?.[c.key] || {}), ...Object.fromEntries(['description', 'home', 'licence', 'credit'].filter(k => c[k]).map(k => [k, c[k]])) }, out = [], line = (txt, cls) => { const p = document.createElement('div'); if (cls) p.className = cls; p.textContent = txt; out.push(p); };
  if (m.description) line(m.description);
  const lic = m.licence || c.licence; if (lic) line(`Licence: ${lic}${c.commercial_ok === false ? ' · non-commercial use only' : ''}`);
  if (m.credit) line(m.credit);
  if (m.home) { const a = document.createElement('a'); a.href = m.home; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = m.home.replace(/^https?:\/\//, '').replace(/\/$/, ''); out.push(a); }
  if (!out.length) line('No details for this collection.');
  return out;
}
function buildCredits() {
  const box = $('credits'); box.replaceChildren();
  for (const c of B.collections) {
    const p = document.createElement('p'), b = document.createElement('b'); b.textContent = B.info?.collections?.[c.key]?.name || c.name; p.append(b);
    for (const n of aboutNodes(c)) { p.append(document.createElement('br'), n.tagName === 'A' ? n : document.createTextNode(n.textContent)); }
    box.append(p);
  }
  const n = document.querySelector('#names-note');
  n.textContent = B.manifest.names_note || ''; n.hidden = !n.textContent;      // how this bundle's names were made
}
$('credits-btn').addEventListener('click', () => { const c = $('credits'); c.hidden = !c.hidden; $('credits-btn').textContent = c.hidden ? 'Sources and credits' : 'Hide sources'; });
function buildControls() {
  const t = B.manifest.title || B.manifest.name || B.name; const lbl = mapOf(B.name)?.label || t; document.title = `${lbl} — Latent Space 2D Atlas`; $('title').textContent = lbl; $('title').title = t;
  $('g-show').hidden = !B.hasArrivals; buildCredits(); buildFacets();
  const ul = $('colls'); ul.replaceChildren();
  for (const c of B.collections.filter(c => c.kind !== 'base')) {
    const li = document.createElement('li');
    li.innerHTML = `<input type="checkbox" ${state.off.has(c.key) ? '' : 'checked'}><label><span class="dot" style="background:${c.colour}"></span><span class="nm"></span></label><span class="n">${fmt(c.n)}</span><button class="about" title="About this collection" aria-label="About ${c.name}">i</button><button class="find">Find</button>`;
    li.querySelector('.nm').textContent = c.name; li.title = `${c.name}: ${fmt(c.n)} pictures${c.kind === 'far' ? ', on an island' : ', beside the regions they resemble'}${c.licence ? ' · licence: ' + c.licence : ''}`;
    const cb = li.querySelector('input'); cb.onchange = () => { if (cb.checked) state.off.delete(c.key); else state.off.add(c.key); changed(); book.refreshLit(); };
    li.querySelector('label').onclick = () => { cb.checked = !cb.checked; cb.onchange(); };
    li.querySelector('.about').onclick = () => {
      const open = li.querySelector('.about-box'); if (open) { open.remove(); return; }
      const box = document.createElement('div'); box.className = 'about-box'; box.append(...aboutNodes(c)); li.append(box);
    };
    li.querySelector('.find').onclick = () => {
      hideHint();
      // baked-3: the top places by share from startup.json; otherwise from full records
      const top = B.find?.[c.key], frac = new Map((top || []).map(([id, f]) => [id, f]));
      const share = k => (frac.size ? Math.round((frac.get(k.id) || 0) * c.n) : k.collection_mix ? k.collection_mix[c.key] || 0 : 0);
      const places = top ? top.filter(([, f]) => f * c.n >= Math.max(20, 0.005 * c.n)).map(([id]) => B.byId.get(id)).filter(Boolean)
        : B.clusters.filter(k => share(k) >= Math.max(20, 0.005 * c.n)).sort((a, b) => share(b) - share(a));
      if (!places.length) { toast(`No region holds ${c.name}`); return; }
      const i = ((jumpAt.get(c.key) ?? -1) + 1) % places.length, k = places[i]; jumpAt.set(c.key, i);
      flyTo(fitBox(k.box, 1.8), 800); toast(`${c.name}: place ${i + 1} of ${places.length} · ${fmt(share(k))} of its ${fmt(c.n)} pictures · ${k.name}`);
    };
    ul.append(li);
  }
  sync();
}
/** maps: config.maps = [{ id, label?, bundle, toggle?: [{ bundle, label? }, ...], world3d? }]; older configs give one map
 *  from defaultBundle + toggle. A map's bundles are its default bundle and its toggle's; titles come from manifests. */
const MAPS = config.maps?.length ? config.maps : [{ id: 'map', bundle: config.defaultBundle, toggle: config.toggle || [] }];
const mapOf = name => MAPS.find(m => m.bundle === name || (m.toggle || []).some(t => t.bundle === name)) || MAPS[0];
M.maps = MAPS; M.mapOf = mapOf;
/** the map toggle: the two bundles named in the current map's toggle, when the current bundle is one of them */
const titles = new Map();
const titleOf = name => {
  if (!titles.has(name)) titles.set(name, fetch(`${DATA_ROOT}${name}/manifest.json`).then(r => (r.ok ? r.json() : {})).then(j => j.title || name).catch(() => name));
  return titles.get(name);
};
/** the map toggle: the two bundles named in config.toggle, when the current bundle is one of them. A missing label is
 *  the bundle's manifest title, shortened to what it adds when it extends the other side's title. */
async function buildSwitches() {
  buildMapChooser();
  const g = $('g-version'), seg = $('version'), pair = mapOf(B.name).toggle || [], nb = B;
  seg.replaceChildren(); g.hidden = !pair.some(t => t.bundle === B.name) || pair.length < 2;
  if (g.hidden) { M.switchesReady = true; return; }
  const T = await Promise.all(pair.map(t => (t.label ? t.label : titleOf(t.bundle))));
  if (B !== nb) return;
  const labels = pair.map((t, i) => {
    if (t.label) return t.label;
    const other = pair.length === 2 && !pair[1 - i].label ? T[1 - i] : null;
    return other && T[i].startsWith(other) && T[i].length > other.length ? T[i].slice(other.length).trim() : T[i];
  });
  pair.forEach((t, i) => {
    const b = document.createElement('button'); b.textContent = labels[i]; b.classList.toggle('on', t.bundle === B.name);
    b.onclick = () => { if (t.bundle !== B.name) return switchTo(t.bundle).catch(e => { console.error('switch', e); toast('Could not open that map: ' + e.message); }); };
    seg.append(b);
  });
  M.switchesReady = true;
}

/** the map chooser (more than one map in config.maps) and the link to the 3D world of the same data (config.world3d) */
async function buildMapChooser() {
  const g = $('g-map'), seg = $('maps'), cur = mapOf(B.name), nb = B;
  if (g) {
    g.hidden = MAPS.length < 2;
    if (!g.hidden) {
      const T = await Promise.all(MAPS.map(m => (m.label ? m.label : titleOf(m.bundle)))); if (B !== nb) return;
      seg.replaceChildren(...MAPS.map((m, i) => {
        const b = document.createElement('button'); b.textContent = T[i]; b.classList.toggle('on', m === cur);
        b.onclick = () => { if (m !== mapOf(B.name)) switchMap(m).catch(e => { console.error('map', e); toast('Could not open that map: ' + e.message); }); };
        return b;
      }));
    }
  }
  const a = $('to3d');
  if (a) { const w = cur.world3d; a.hidden = !(w && config.world3dUrl); if (!a.hidden) { a.href = `${config.world3dUrl}#world=${w}`; a.textContent = '→ 3D version'; } }
}
/** another map: its default bundle, the view reset to its whole-map fit */
async function switchMap(m) {
  await load(m.bundle); anim = null; Object.assign(cam, homeView()); clampCam(); changed();
}
M.switchMap = id => switchMap(MAPS.find(m => m.id === id));

// ---- loading ---------------------------------------------------------------------------------------------------------------
/** previews: the lod tables and sheets are only fetched while previews are on */
function startPreviews() {
  const nb = B; if (PV || !nb) return;
  (nb.lods ? Promise.resolve() : nb.loadLods()).then(() => { if (B !== nb || !state.previews || PV) return; PV = createPreview(B, R, O, { layers: phone ? 10 : 24 }); PV.onChange = () => { dirty = true; }; for (const blk of G.ready()) PV.addBlock(blk); dirty = true; M.lodAt = performance.now(); }).catch(e => console.warn('lod', e.message));
}
function setPreviews(on) {
  state.previews = on; if (on) startPreviews(); else { PV?.dispose(); PV = null; }
  buildLadder(); hudKey = ''; sync(); changed();
}
$('famoutline').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { state.famOutline = b.dataset.fo === '1'; sync(); changed(); } });
$('previews').addEventListener('click', e => { const b = e.target.closest('button'); if (b) setPreviews(b.dataset.pv === '1'); });
async function load(name) {
  const nb = await openBundle(name);
  if (!nb.baked) throw new Error('this map needs baking (pipeline: bake.py), the page reads baked bundles only');
  N?.dispose(); PV?.dispose(); G?.dispose(); FAR?.dispose(); book.close();
  B = nb; M.bundle = B.name; PV = null;
  const b = B.fits.land; O = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]; R.setOrigin(O);
  labelsBy = { desktop: B.labels.filter(l => (l.set || 'desktop') === 'desktop'), phone: B.labels.filter(l => (l.set || 'desktop') === 'phone') };
  if (!labelsBy.phone.length) labelsBy.phone = labelsBy.desktop;
  FAR = createFar(B, R, O, { tileCap: phone ? 40 : 80 }); FAR.onChange = () => { dirty = true; };
  G = createBlocks(B, R, O, { cellBudget: phone ? 250000 : 700000 }); G.onChange = () => { dirty = true; };
  N = createNear(B, R, phone ? { layersSmall: 32, layersBig: 6, sheetBytes: 96e6, pages: 2, bigPages: 1, inflight: 3, thumbInflight: 8 } : {});
  N.geom = G; N.onChange = () => { dirty = true; };
  G.onLoad = blk => { N.addBlock(blk); PV?.addBlock(blk); facetToBlock(blk); dirty = true; };
  FC = createFacets(B); FC.onValues = () => { dirty = true; }; FC.onChange = () => { for (const blk of G.ready()) facetToBlock(blk); hudKey = ''; dirty = true; book.refreshLit(); };
  G.onEvict = blk => { N.removeBlock(blk); PV?.removeBlock(blk); };
  if (state.previews) startPreviews();
  buildFamHulls();
  buildControls(); M.switchesReady = false; buildSwitches().catch(e => console.error('switches', e)); buildLadder(); hudKey = ''; dirty = true;
}
let labelsBy = {}, famHulls = null;
/** family outlines from the baked locate index: each 8x8-hexagon square gets its family, the grid is closed (dilate,
 *  then erode) so a family's scattered territories read as one area, boundary edges are chained into loops and
 *  smoothed (Chaikin), in map units. Built once per bundle from data already loaded. */
async function loadFamOutlines(nb) {
  if (!nb.baked?.family_outlines) return false;                // the bundle says whether the file exists (baked-4 and later)
  const r = await fetch(`${nb.base}baked/family-outlines.json`).catch(() => null); if (!r?.ok) { r?.body?.cancel().catch(() => {}); return false; }
  const j = await r.json(); if (B !== nb) return true;
  famHulls = j.families.flatMap(f => f.rings); M.famLoops = famHulls.length; M.famSource = 'baked'; dirty = true; return true;
}
function buildFamHulls() {
  famHulls = null; const nb = B;
  if (B.baked?.labels4) { loadFamOutlines(nb).then(ok => { if (!ok && B === nb) traceFamHulls(); }); return; }
  traceFamHulls();
}
function traceFamHulls() {
  famHulls = null; if (!B.locate || !B.blocks) return; M.famSource = 'traced';
  const loc = new Uint16Array(B.locate), BS = B.baked.block, LS = BS / 16;
  let q0 = Infinity, r0 = Infinity, q1 = -Infinity, r1 = -Infinity;
  for (const b of B.blocks) { q0 = Math.min(q0, b.bq); r0 = Math.min(r0, b.br); q1 = Math.max(q1, b.bq); r1 = Math.max(r1, b.br); }
  const GW = (q1 - q0 + 1) * 16 + 4, GH = (r1 - r0 + 1) * 16 + 4, g = new Int16Array(GW * GH).fill(-1), Q0 = q0 * 16 - 2, R0 = r0 * 16 - 2;
  for (const b of B.blocks) for (let j = 0; j < 16; j++) for (let i = 0; i < 16; i++) {
    const v = loc[b.loc + j * 16 + i]; if (v === 0xFFFF) continue; const c = B.byId.get(v); if (!c) continue;
    g[(b.br * 16 + j - R0) * GW + (b.bq * 16 + i - Q0)] = c.family;
  }
  const pass = (src, grow) => {      // one step of dilation (grow) or erosion of every family
    const out = new Int16Array(src);
    for (let y = 1; y < GH - 1; y++) for (let x = 1; x < GW - 1; x++) {
      const k = y * GW + x, v = src[k];
      if (grow && v < 0) { let f = -1, n = 0; for (const d of [1, -1, GW, -GW]) { const u = src[k + d]; if (u >= 0) { if (f < 0) f = u; if (u === f) n++; } } if (n >= 2) out[k] = f; }
      if (!grow && v >= 0) for (const d of [1, -1, GW, -GW]) if (src[k + d] !== v) { out[k] = -1; break; }
    }
    return out;
  };
  let h = g; for (let i = 0; i < 3; i++) h = pass(h, true); for (let i = 0; i < 2; i++) h = pass(h, false);
  for (let k = 0; k < h.length; k++) if (g[k] >= 0) h[k] = g[k];      // never lose real land
  // boundary edges (corner lattice of the coarse grid), directed so each family is on the left; chain into loops
  const nexts = new Map(), key = (x, y) => x * 65536 + y;
  const add = (ax, ay, bx, by, f) => { const k = key(ax, ay) * 64 + (f & 63); const a = nexts.get(k) || []; a.push([bx, by]); nexts.set(k, a); };
  const fams = new Set();
  for (let y = 0; y < GH; y++) for (let x = 0; x < GW; x++) {
    const f = h[y * GW + x]; if (f < 0) continue; fams.add(f);
    const at = (xx, yy) => (xx < 0 || yy < 0 || xx >= GW || yy >= GH ? -1 : h[yy * GW + xx]);
    if (at(x, y - 1) !== f) add(x, y, x + 1, y, f); if (at(x + 1, y) !== f) add(x + 1, y, x + 1, y + 1, f);
    if (at(x, y + 1) !== f) add(x + 1, y + 1, x, y + 1, f); if (at(x - 1, y) !== f) add(x, y + 1, x, y, f);
  }
  famHulls = [];
  const toMap = (x, y) => { const q = (x + Q0) * LS, r = (y + R0) * LS; return [SQ3 * (q + r / 2), 1.5 * r]; };
  for (const [k0] of nexts) {
    const f = k0 % 64; let k = k0; const loop = [];
    while (nexts.get(k)?.length) {
      const p = Math.floor(k / 64), px = Math.floor(p / 65536), py = p % 65536, n = nexts.get(k).pop();
      loop.push([px, py]); k = key(n[0], n[1]) * 64 + f;
      if (loop.length > 200000) break;
    }
    if (loop.length < 8) continue;
    let P = loop.map(([x, y]) => toMap(x, y));
    for (let it = 0; it < 3; it++) { const Q = []; for (let i = 0; i < P.length; i++) { const a = P[i], b = P[(i + 1) % P.length]; Q.push([a[0] * .75 + b[0] * .25, a[1] * .75 + b[1] * .25], [a[0] * .25 + b[0] * .75, a[1] * .25 + b[1] * .75]); } P = Q; }
    famHulls.push(P);
  }
  M.famLoops = famHulls.length;
}
/** hold the current picture (map + names) on top until the new bundle has drawn this view */
const freeze = document.createElement('canvas'); freeze.id = 'freeze'; document.body.insertBefore(freeze, over.nextSibling);
function holdPicture() {
  freeze.width = canvas.width; freeze.height = canvas.height; freeze.style.width = W + 'px'; freeze.style.height = H + 'px';
  const f = freeze.getContext('2d'); f.drawImage(canvas, 0, 0); f.drawImage(over, 0, 0); freeze.className = 'on'; M.frozen = true; hudHeld = true;
}
function releasePicture() { if (!M.frozen) return; M.frozen = false; hudHeld = false; hudKey = ''; freeze.className = 'fade'; setTimeout(() => { if (!M.frozen) freeze.className = ''; }, 260); }
let hudHeld = false;
/** switch to the other bundle of the toggle: same frame, so the exact view is kept and the old picture is held */
async function switchTo(name) {
  const keep = { ...cam };
  dirty = true; await new Promise(r => requestAnimationFrame(() => { frameNow(); holdPicture(); r(); }));
  try { await load(name); } catch (e) { releasePicture(); throw e; }
  const t0 = performance.now(); const wait = () => (M.idle() || performance.now() - t0 > 8000 ? releasePicture() : setTimeout(wait, 50)); setTimeout(wait, 80);
  Object.assign(cam, keep); clampCam(); changed();
}
M.switchTo = switchTo; M.flyTo = flyTo; M.fitBox = (b, p) => fitBox(b, p);
M.setView = (x, y, z) => { anim = null; cam.cx = x; cam.cy = y; cam.k = 2 ** z; clampCam(); changed(); };
M.setHexW = (w, x = cam.cx, y = cam.cy) => M.setView(x, y, Math.log2(w / SQ3));
M.idle = () => !!N && !anim && !dirty && N.pending() === 0 && !(PV?.pending()) && !FAR.pending() && !G.pending() && M.lastWant === 0;
M.totalBytes = totalBytes;
/** texels of the far tile level in use per device pixel (1 = sharp; below 1 the tile is magnified) */
M.farTexelsPerDevicePx = () => { const f = B?.baked?.farGeom; if (!f || FAR?.zt === undefined) return null; return (f.tile_px * 2 ** FAR.zt / f.side) / (cam.k * DPR); };

(async () => {
  const h = readHash(), name = h.bundle || (MAPS.find(m => m.id === h.map) || MAPS.find(m => m.id === config.defaultMap) || MAPS[0]).bundle;
  try { await load(name); } catch (e) { $('loading').textContent = `This map could not be opened (${name}): ${e.message}`; console.error(e); return; }
  state.mode = h.show === '1' ? 1 : 0;      // 'Only new regions' (show=2) is gone: old links show everything
  state.guide = h.zg === '1'; applyGuide(); state.glow = h.glow !== undefined ? +h.glow : 1; if (h.pv === '1') setPreviews(true); state.famOutline = h.fo === '1'; if (h.off) for (const k of h.off.split(',')) state.off.add(k);
  if (h.fc && FC.list.length && facetFits()) { const [key, a, z] = FC.parseHash(h.fc), bins = FC.binsFor(key, a, z); if (bins) await FC.set(key, ...bins).catch(e => console.warn('facet', e.message)); }
  buildControls();
  if (h.x && h.y && h.z) { cam.cx = +h.x; cam.cy = +h.y; cam.k = 2 ** +h.z; } else Object.assign(cam, homeView());
  clampCam(); dirty = true; requestAnimationFrame(frame);
  requestAnimationFrame(() => { $('loading').classList.add('gone'); state.ready = true; M.readyAt = performance.now(); M.bytesAtReady = totalBytes(); });
})();
