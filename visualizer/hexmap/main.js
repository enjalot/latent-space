/** hexmap visualizer: pan and zoom a baked hexmap bundle (docs/hexmap-format.md). It computes nothing about the
 *  map's shape: far view from baked tile pyramids and borders, near view from cells and borders by block, names from
 *  the baked label table. Where data lives and which maps to offer: config.js.
 *  Hash: #bundle=<name>&x=&y=&z=<log2 px per map unit>&show=<0|1|2>&off=<keys>&pv=1&fc=<facet>:<from>-<to>&cb=<set>&so=0&sv=0&iso=<groups>
 *  window.hexmap exposes state for scripted checks (tools/shots.mjs, test/smoke.mjs). */
import { openBundle, stats, totalBytes, SQ3, dataRootOf } from './bundle.js';
import { createShuffle } from './shuffle.js';
import config from './config.js';
import { createRenderer } from './gl.js';
import { createBlocks } from './blocks.js';
import { createFar } from './far.js';
import { createNear } from './near.js';
import { createPreview } from './preview.js';
import { createBook } from './book.js';
import { createText } from './text.js';
import { createList, cellIdsOf } from './list.js';
import { createFacets, rangeText } from './facets.js';
import { createSearch } from './search.js';
import { createAudio } from './audio.js';
import { createAppearance, themeFor } from './themes/index.js';
import { resolve, value, rgb1, css, smooth } from './keyframes.js';
import { drawName, nameBox, pill, pillFits, resetMeasures as MW_RESET } from './marks.js';
import { createPicker } from './picker.js';
import { createDesign } from './design.js';
import { createSets } from './sets.js';
import { createTimeline } from './timeline.js';
import { renderCredits, aboutNodesForCollection } from './credits.js';


const $ = id => document.getElementById(id);
const phone = matchMedia('(pointer: coarse)').matches;
const fmt = n => Math.round(n).toLocaleString('en-US');
const many = (n, one, more = one + 's') => `${fmt(n)} ${n === 1 ? one : more}`;
const about = n => (n >= 1e9 ? `${(n / 1e9).toPrecision(3)} billion` : n >= 1e6 ? `${n >= 1e8 ? Math.round(n / 1e6) : (n / 1e6).toPrecision(n >= 1e7 ? 3 : 2)} million` : n >= 1e4 ? `${fmt(Math.round(n / 1000))} thousand` : fmt(n));

/** what one row of the map is called: config (maps[].noun), then the manifest (text.noun), else works on a text map, pictures otherwise */
const noun = () => { const v = mapOf(B.name)?.noun || B.text?.noun || (B.text ? 'work' : 'picture'); return Array.isArray(v) ? v : [v, v + 's']; };
const nouns = () => noun()[1], things = n => many(n, ...noun());

const canvas = $('map'), over = $('overlay'), ctx = over.getContext('2d');
const R = createRenderer(canvas);
let B = null, G = null, N = null, PV = null, FAR = null, TXT = null, FC = null, AUD = null, O = [0, 0], DS = null, SETS = null, TL = null;      // TL: a map that grows month by month (timeline.js)      // DS: the design data (design.js: coast field, sets); SETS: colour by a set (sets.js)      // G: the block manager (cell lookups); TXT: a text map's names and cell text; FC: facet filters (facets.js); AUD: audio waveforms/Opus (audio.js)
let W = innerWidth, H = innerHeight; const DPR = Math.min(devicePixelRatio || 1, 3);      // full device resolution up to 3x (it was capped at 2: blurry on 3x phones)
const cam = { cx: 0, cy: 0, k: 1 };
/** "Color by" options: outlines and the fill by largest group, both on unless the visitor switched one off (remembered here) */
const SETOPT_KEY = 'hexmap.setopts', setPref = (() => { try { const v = JSON.parse(localStorage.getItem(SETOPT_KEY) || '{}'); return { line: v.line !== false, fill: v.fill !== false }; } catch { return { line: true, fill: true }; } })();
const saveSetPref = () => { setPref.line = state.setLine; setPref.fill = state.setFill; try { localStorage.setItem(SETOPT_KEY, JSON.stringify(setPref)); } catch {} };
const state = { setFill: setPref.fill, setLine: setPref.line, mode: 0, off: new Set(), previews: false, guide: false, panel: true, ready: false, hover: null };
let dirty = true, anim = null, snap = null;
// the design system (themes/): Deep field (dark) or Atlas (light), from the system setting unless the options say otherwise
const APP = createAppearance();
let TH = null;      // the current mode's theme for this kind of map (themes/index.js themeFor)
const kindOf = () => (!B ? 'pictures' : AUD ? 'audio' : B.text ? 'text' : 'pictures');
const theme = () => TH || (TH = themeFor(APP.mode, kindOf()));
// the bundled faces the map's canvas uses: asked for at once (a canvas does not ask for a face it has not been given
// yet), and the map is redrawn when they arrive, so names never appear later than the frame that should show them
const FACES = ['400 12px "Source Sans 3"', '600 12px "Source Sans 3"', '400 12px "Source Code Pro"', '600 12px "Source Code Pro"'];
const fontsReady = document.fonts ? Promise.all(FACES.map(f => document.fonts.load(f).catch(() => null))) : Promise.resolve();
document.fonts?.addEventListener?.('loadingdone', () => { MW_RESET(); TXT?.resetLayouts(); dirty = true; });
const M = window.hexmap = { cam, state, stats, get theme() { return theme(); }, get appearance() { return APP; }, cpu: [], frames: [], get B() { return B; }, get N() { return N; }, get G() { return G; }, get PV() { return PV; }, get FAR() { return FAR; }, get TXT() { return TXT; }, get FC() { return FC; }, get AUD() { return AUD; }, get DS() { return DS; }, get SETS() { return SETS; }, get TL() { return TL; } };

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
const topBar = () => EMBED ? 0 : (narrow() ? 48 : 52);
const sideBar = () => (!narrow() && state.panel ? 320 : 0);
const guideW = () => (state.guide ? (narrow() ? 118 : 186) : 0);
const freeArea = () => ({ x0: sideBar(), y0: topBar(), x1: W - (narrow() ? 0 : guideW()), y1: H - (narrow() && state.guide ? 150 : 0) });
function fitBox([x0, y0, x1, y1], pad = 1.25) {
  const A = freeArea(), w = Math.max(1,A.x1 - A.x0 - 40), h = Math.max(1,A.y1 - A.y0 - 40);
  const k = Math.min(w / ((x1 - x0) * pad), h / ((y1 - y0) * pad));
  return { cx: (x0 + x1) / 2 - (A.x0 + A.x1 - W) / 2 / k, cy: (y0 + y1) / 2 - (A.y0 + A.y1 - H) / 2 / k, k };
}
/** a text map opens on its main land: the box holding all but the outermost 1% (by cells) of regions on each side, so
 *  a few far islands do not shrink everything else; zooming out further still reaches them */
function mainLand() {
  if (B.mainLand) return B.mainLand;
  const cs = B.clusters.filter(c => c.n_cells > 0), tot = cs.reduce((a, c) => a + c.n_cells, 0);
  const q = (k, p, up) => { const o = cs.slice().sort((a, b) => (up ? b.box[k] - a.box[k] : a.box[k] - b.box[k])); let acc = 0; for (const c of o) { acc += c.n_cells; if (acc >= p * tot) return c.box[k]; } return o[o.length - 1].box[k]; };
  const L = B.cells.land, m = [q(0, 0.005, false), q(1, 0.005, false), q(2, 0.005, true), q(3, 0.005, true)];
  return (B.mainLand = m[2] > m[0] && m[3] > m[1] ? [Math.max(L[0], m[0] - 2), Math.max(L[1], m[1] - 2), Math.min(L[2], m[2] + 2), Math.min(L[3], m[3] + 2)] : L);
}
const homeView = () => snap?.active ? snap.home() : hexHome();
const hexHome = () => fitBox(B.text ? mainLand() : B.cells.land, 1.04);            // fit the land, not the bounding box
const kMin = () => Math.min(homeView().k, B.text ? fitBox(B.cells.land, 1.04).k : Infinity) * 0.6;
/** every map stops where a hexagon is this wide (CSS px): a picture cell is its one thumbnail and count, a text or audio
 *  cell its label and count; a click opens the details (the book, the list). The camera is clamped on every input, so the
 *  limit is a soft stop: nothing springs back when a pinch or wheel ends, and a link with a deeper zoom opens at it. */
const MAX_W = 256;
const kMax = () => MAX_W / SQ3;
const clampCam = () => { cam.k = Math.min(kMax(), Math.max(kMin(), cam.k)); const b = snap?.active ? snap.bounds : B.manifest.bounds; cam.cx = Math.min(b[2], Math.max(b[0], cam.cx)); cam.cy = Math.min(b[3], Math.max(b[1], cam.cy)); };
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
  { id: 'world', label: 'World', w: null, says: 'the whole map, one color per cell' },
  { id: 'families', label: 'Families', w: 2.2, says: 'groups of neighboring regions' },
  { id: 'regions', label: 'Regions', w: 5.5, says: 'named regions' },
  { id: 'previews', label: 'Previews', w: 16, says: 'sample pictures spread over each region' },
  { id: 'cells', label: 'Cells', w: 64, says: 'one picture per cell, every cell the same size; click a cell for its book' },
];
// a text map: no pictures, so the ladder ends at cells; districts and cells sit where their names and text read well
const textW = () => ({ district: SQ3 * 2 ** B.text.zDistrict, cell: SQ3 * 2 ** B.text.zCell });
const textRungs = () => { const t = textW(); return [
  { id: 'world', label: 'Whole map', w: null, says: `the whole map, colored by how many ${nouns()} share a cell` },
  { id: 'families', label: 'Families', w: 2.2, says: 'groups of neighboring regions' },
  { id: 'regions', label: 'Regions', w: 7, says: 'named regions' },      // a little past where region names start (5.5), so the rung lands on names
  { id: 'districts', label: 'Districts', w: Math.min(t.cell * 0.7, theme().stops.label.w * 0.8, Math.max(t.district * 1.5, Math.sqrt(t.district * t.cell) * 1.2)), says: 'named districts, a few dozen cells each' },      // before the cells' own words take over (themes/: label)
  { id: 'cells', label: 'Cells', w: Math.min(MAX_W, t.cell * 1.3), says: `each cell says what its ${nouns()} are about, with its count` },
]; };
const rungs = () => (B?.text ? textRungs() : RUNGS.filter(r => r.id !== 'previews' || state.previews).map(r => (r.id === 'cells' && !state.previews ? { ...r, w: 24 } : r)));
const rungW = r => (r.w === null ? SQ3 * homeView().k : Math.max(r.w, SQ3 * homeView().k));

// ---- hash ---------------------------------------------------------------------------------------------------------
let hashTimer = 0;
function hashNow() {
  if (EMBED) return;      // the host keeps the frame's address
  const p = new URLSearchParams(); if (MAPS.length > 1) p.set('map', mapOf(B.name).id); p.set('bundle', B.name); p.set('x', cam.cx.toFixed(3)); p.set('y', cam.cy.toFixed(3)); p.set('z', Math.log2(cam.k).toFixed(3));
  if (state.mode) p.set('show', state.mode); if (state.off.size) p.set('off', [...state.off].join(',')); if (state.previews) p.set('pv', 1); if (state.guide) p.set('zg', 1);
  if (FC?.sel.size) p.set('fc', FC.hash());
  if (TL && TL.m !== TL.last) p.set('tm', TL.m); if (TL?.mode) p.set('tmm', 1);
  if (SETS && SETS.key !== (mapOf(B.name).colourBy ?? null)) p.set('cb', SETS.key || 'none'); if (SETS?.key && !state.setLine) p.set('so', 0); if (SETS?.key && !state.setFill) p.set('sv', 0); if (SETS?.lock.size) p.set('iso', [...SETS.lock].join(','));
  snap?.write(p);
  history.replaceState(history.state, '', '#' + p);
}
function changed() { dirty = true; if (B) { clearTimeout(hashTimer); hashTimer = setTimeout(hashNow, 250); } }
const readHash = () => Object.fromEntries(new URLSearchParams(location.hash.slice(1)));
/** embed mode (#embed=1): the map alone in a frame, its camera driven by the host page (embed.js, loaded only then; README,
 *  "Embedding"); no input unless #interactive=1, nothing opens on a click */
const H0 = readHash(), EMBED = H0.embed === '1', INPUT = !EMBED || H0.interactive === '1'; let EMB = null;
if (EMBED) document.documentElement.classList.add('embed'); if (EMBED && H0.loading === '1') document.documentElement.classList.add('embed-loading');      // the map's own 'Loading this view' note, off unless asked for

// ---- input ----------------------------------------------------------------------------------------------------------
const ptrs = new Map(); let gesture = null, lastTap = null, tapTimer = 0;
canvas.addEventListener('pointerdown', e => {
  if (!INPUT || snap?.moving) return;
  canvas.setPointerCapture(e.pointerId); ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY }); anim = null; hideHint();
  if (ptrs.size === 1) gesture = { kind: 'pan', moved: 0, t: performance.now() };
  else if (ptrs.size === 2) { const [p, q] = [...ptrs.values()]; gesture = { kind: 'pinch', d: Math.hypot(p.x - q.x, p.y - q.y), mx: (p.x + q.x) / 2, my: (p.y + q.y) / 2 }; }
});
canvas.addEventListener('pointermove', e => {
  if (!INPUT || snap?.moving) return;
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
  dirty = true;      // draw the same frame once more as the gesture ends: headless Chromium showed a stale overlay buffer otherwise (test/gesture.mjs)
};
canvas.addEventListener('pointerup', endPtr); canvas.addEventListener('pointercancel', endPtr);
canvas.addEventListener('pointerleave', () => { state.hover = null; dirty = true; });
canvas.addEventListener('wheel', e => { if (!INPUT || snap?.moving) return; e.preventDefault(); anim = null; hideHint(); const dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY; zoomAt(e.clientX, e.clientY, Math.exp(-dy * (e.ctrlKey ? 0.01 : 0.0018))); clearTimeout(wheelEnd); wheelEnd = setTimeout(() => { dirty = true; }, 120); }, { passive: false });
let wheelEnd = 0;
function tap(sx, sy) {
  const now = performance.now();
  if (lastTap && now - lastTap.t < 320 && Math.hypot(sx - lastTap.x, sy - lastTap.y) < 30) {
    clearTimeout(tapTimer); lastTap = null; const [mx, my] = toMap(sx, sy), k = Math.min(kMax(), cam.k * 2.5);
    flyTo({ cx: mx - (sx - W / 2) / k, cy: my - (sy - H / 2) / k, k }, 380); return;
  }
  lastTap = { t: now, x: sx, y: sy }; clearTimeout(tapTimer); tapTimer = setTimeout(() => { lastTap = null; pick(sx, sy); }, 260);
}
addEventListener('keydown', e => {
  if (snap?.moving) return;
  if (!INPUT || e.target.tagName === 'INPUT' || book.open) return;
  const s = 80 / cam.k;
  if (e.key === '+' || e.key === '=') zoomAt(W / 2, H / 2, 1.6); else if (e.key === '-' || e.key === '_') zoomAt(W / 2, H / 2, 1 / 1.6);
  else if (e.key === 'ArrowLeft') { cam.cx -= s; changed(); } else if (e.key === 'ArrowRight') { cam.cx += s; changed(); }
  else if (e.key === 'ArrowUp') { cam.cy -= s; changed(); } else if (e.key === 'ArrowDown') { cam.cy += s; changed(); } else return;
  clampCam(); e.preventDefault();
});
let hintShown = true; function hideHint() { if (hintShown) { hintShown = false; setTimeout(() => $('hint').classList.add('gone'), 1200); } }

// ---- picking ---------------------------------------------------------------------------------------------------------
const cellAt = (x,y) => snap?.active ? snap.at(x,y) : G.cellAt(x,y);
const regionBox = cl => snap?.active ? snap.region(cl) : cl.box;
const familyBox = f => snap?.active ? snap.family(f) : f.bbox;
function pick(sx, sy) {
  if (EMBED || snap?.moving) return;      // an embedded map opens nothing
  if (SR.hasResults && !snap?.active) {
    const hit = SR.pickAt(sx, sy, x => (x - cam.cx) * cam.k + W / 2, y => (y - cam.cy) * cam.k + H / 2, hexW());
    if (hit >= 0) { SR.selectResult(hit, true); return; }
  }
  const [mx, my] = toMap(sx, sy);
  const c = cellAt(mx, my); if (c < 0 || tlGone(c)) return;
  if (hexW() >= 14) { if (AUD) AUD.click(c, TXT?.of(c)?.text || ''); if (B.text) openList(c); else openBook(c); return; }
  if (snap?.active) {
    const [cx,cy] = snap.point(c);
    flyTo({cx,cy,k:48/SQ3}); return;
  }
  const cl = B.byId.get(B.cells.cluster[c]); if (cl) flyTo(fitBox(regionBox(cl), 1.4));
}
M.pick = pick;

// ---- the book -------------------------------------------------------------------------------------------------------
let bookCell = -1;
const book = createBook({
  root: $('book'), getB: () => B, colourOf: id => collColour(id), nounOf: noun, getLit: () => (B?.hasArrivals || FC?.active ? { mode: B.hasArrivals ? state.mode : 0, off: B.hasArrivals ? state.off : new Set(), selName: B.hasArrivals ? selName() : '', subset: subsetOn(), facet: facetOn() ? FC.active : null, values: c => FC.values(c) } : null),
  describe: i => {
    const C = B.cells, cl = B.byId.get(C.cluster[i]), f = cl && B.famById.get(cl.family), k = cl ? i - cl.cell_start : 0;
    const part = (text, cls, fn) => { const b = document.createElement('button'); b.className = cls; b.textContent = text; b.onclick = fn; return b; };
    const path = [];
    if (f) path.push(part(f.name, 'fam', () => { book.close(); flyTo(fitBox(familyBox(f))); }), document.createTextNode(' › '));
    if (cl) path.push(part(cl.name, 'clu' + ((cl.name_overlap ?? 1) < 0.5 ? ' weak' : ''), () => { book.close(); flyTo(fitBox(regionBox(cl), 1.4)); }));
    return { path, count: `cell ${fmt(k + 1)} of ${fmt(cl?.n_cells || 1)} in this region · ${things(C.count[i])}`,
      hasPrev: cl && k > 0, hasNext: cl && k < cl.n_cells - 1 };
  },
  onStep: async d => {
    const C = B.cells, cl = B.byId.get(C.cluster[bookCell]); if (!cl) return;
    const k = bookCell - cl.cell_start + d; if (k < 0 || k >= cl.n_cells) return;
    if (!C.have[cl.cell_start + k]) await B.cellRecord(cl.cell_start + k);      // its block is not loaded: 20 bytes by range
    bookCell = cl.cell_start + k;
    const pos = snap?.active ? snap.point(bookCell) : [C.x[bookCell], C.y[bookCell]];
    if (pos) [cam.cx,cam.cy] = pos;
    changed(); book.show(bookCell); M.bookCell = bookCell;
  },
  onClose: () => { bookCell = -1; dirty = true; },
});
function openBook(i, picture = -1) {
  bookCell = i; M.bookCell = i; dirty = true;
  B.record(B.cells.cluster[i]).catch(() => {}).then(() => book.show(i)).then(() => { if (picture >= 0) book.openViewer(picture); });
}
M.openBook = openBook;
// ---- the list (text maps): a cell's works -------------------------------------------------------------------------
const pathButton = (text, cls, fn) => { const b = document.createElement('button'); b.className = cls; b.textContent = text; b.onclick = fn; return b; };
/** a view of one district: where its own name shows, a little before cells take over at the latest */
const districtView = d => ({ cx: d.x, cy: d.y, k: Math.min(2 ** B.text.zCell * 0.85, Math.max(textRungs()[3].w / SQ3, 2 ** (d.z_min ?? B.text.zDistrict) * 1.25)) });
const list = createList({
  root: $('list'), getB: () => B, getFacet: () => (facetOn() ? FC.active : null),
  getAudio: () => AUD, getG: () => G,
  // a timeline map: the works that had arrived by the current month (members' collections are the months)
  rowsOf: c => (TL ? memberMonths(B, c).then(mo => (rows => asOfRows(rows, mo))).catch(() => null) : null),
  onJumpCell: c => {
    if (B?.cells?.have?.[c]) { cam.cx = B.cells.x[c]; cam.cy = B.cells.y[c]; changed(); }      // the camera is in the cells' coordinates (O is the renderer's origin only)
    M.openList(c);
  },
  describe: i => {
    const C = B.cells, cl = B.byId.get(C.cluster[i]), f = cl && B.famById.get(cl.family), t = TXT?.of(i), path = [], sep = () => document.createTextNode(' › ');
    const narrowClose = () => { if (narrow()) list.close(); };
    if (f) path.push(pathButton(f.name, 'fam', () => { narrowClose(); flyTo(fitBox(familyBox(f))); }));
    if (cl) path.push(sep(), pathButton(cl.name, 'clu', () => { narrowClose(); flyTo(fitBox(regionBox(cl), 1.4)); }));
    if (t?.district) path.push(sep(), pathButton(t.district.name, 'dis', () => { narrowClose(); flyTo(districtView(t.district)); }));
    return { title: t?.text || (t ? 'This cell' : '…'), path, count: things(asOfCount(i)) + asOfText() };
  },
  onClose: () => { bookCell = -1; M.bookCell = -1; dirty = true; },
});
// the search box sits in the header bar; on phones an icon opens it as a row under the bar (and closes it again)
$('search-btn').addEventListener('click', () => { const g = $('g-search'), on = !g.classList.contains('open'); g.classList.toggle('open', on); $('search-btn').setAttribute('aria-expanded', on); if (on) g.querySelector('.sr-in')?.focus(); });
function openList(i, focus = null) { bookCell = i; M.bookCell = i; dirty = true; tip.hide(); return list.show(i, focus); }
M.openList = async (i, focus = null) => { if (!B.cells.have[i]) await B.cellRecord(i); return openList(i, focus); };
const SR = createSearch({
  root: $('g-search'), getB: () => B, flyTo, fitBox,
  openCell: (c, focus) => M.openList(c, focus),      // focus: the located work (or the version of it on the map)
  openPanel: () => { $('g-search').classList.add('open'); $('search-btn').setAttribute('aria-expanded', 'true'); },      // '/': on phones the box opens under the bar
  locateOf: b => mapOf(b.name)?.search?.workLocate || null,
  // a timeline map: a located work that had not arrived by the current month moves the time bar to its month, and says so
  onLocate: async it => {
    if (!TL || !it?.wid) return; const nb = B, c = it.loc.cell;
    const [mo, ids] = await Promise.all([memberMonths(nb, c), nb.cellInfo(c).then(r => cellIdsOf(nb, c, r?.length || 0))]).catch(() => [null, null]);
    if (B !== nb || !mo || !ids) return; const k = ids.indexOf(it.wid); if (k < 0) return; const m = mo[k];
    M.locatedMonth = m; if (m <= TL.m) return;
    TL.go(m); toast(`Moved timeline to ${TL.months[m].label} (when this work arrived).`);
  },
  onChange: () => { dirty = true; },
  toast,
});
/** checks: open cell i's book at its member k (members.bin order) */
M.openMember = async (i, k) => { if (!B.cells.have[i]) await B.cellRecord(i); bookCell = i; M.bookCell = i; return B.record(B.cells.cluster[i]).catch(() => {}).then(() => book.show(i)).then(() => book.openMember(k)); };

// ---- what the shader needs ---------------------------------------------------------------------------------------------
const DIM = 0.24;
/** The additions selected: the added collections switched on (all of them unless some are switched off). One rule
 *  everywhere ("Light the additions", the book, the hover card, the trail): a cell is lit if and only if it holds at least
 *  one item from a selected collection, brighter with those items' share of the cell. Exact from the collection set's
 *  per-cell counts (design data), fetched by block while the mode is on; additionsRamp gives the brightness ramp. */
const addedColls = () => B.collections.filter(c => c.kind !== 'base');
const selectedColls = () => addedColls().filter(c => !state.off.has(c.key));
const subsetOn = () => !!B?.hasArrivals && selectedColls().length < addedColls().length;
const selName = () => { const s = selectedColls(); return s.length === 1 ? s[0].name : s.length === addedColls().length ? 'the additions' : 'the selected collections'; };
const ADD = { data: new Map(), sel: '', ix: null, inflight: 0 };
function addSelMask() { let m = 0; if (!ADD.ix) return 0; for (const c of selectedColls()) { const g = ADD.ix.columns?.[c.id]; if (g >= 0) m |= 1 << g; } return m; }
function addShareOf(d, i, m) { let s = 0, t = 0; const G1 = d.G + 1; for (let g = 0; g <= d.G; g++) { const v = d.c[i * G1 + g]; t += v; if (m >> g & 1) s += v; } return [s, t]; }
function addUpload(blk, d) { if (!blk.set) return; const m = addSelMask(), a = new Float32Array(blk.n); for (let i = 0; i < blk.n; i++) { const [s, t] = addShareOf(d, i, m); a[i] = t ? s / t : 0; } R.updateAdd(blk.set, a); d.sel = ADD.sel; }
function addUpdate(blocks) {
  const set = DS?.sets.find(s => s.key === 'collection' && !s.timeline); if (!set || state.mode !== 1 || !B.hasArrivals) return 0;
  if (!ADD.ix) { DS.index().then(ix => { ADD.ix = ix.collection; dirty = true; }).catch(() => {}); return 1; }
  const sel = selectedColls().map(c => c.key).join(); if (sel !== ADD.sel) { ADD.sel = sel; for (const b of blocks) { const d = ADD.data.get(b.id); if (d?.c) addUpload(b, d); } }
  let want = 0;
  for (const b of blocks) {
    let d = ADD.data.get(b.id); if (d?.c) { if (d.sel !== ADD.sel) addUpload(b, d); continue; }
    want++; if (d || ADD.inflight >= 3) continue;
    ADD.data.set(b.id, d = { G: set.groups.length }); ADD.inflight++;
    DS.blockCounts('collection', b).then(c => { d.c = c; if (b.state === 'ready') addUpload(b, d); hudKey = ''; }).catch(() => ADD.data.delete(b.id)).finally(() => { ADD.inflight--; dirty = true; });
  }
  return want;
}
/** cell c's items from the selected collections and its total, from the counts; null until its block's counts are in */
function selCount(c) {
  if (c < 0 || !B.cells.have[c]) return null; const C = B.cells, BS = B.baked.block, b = G.byKey.get(`${Math.floor(C.q[c] / BS)}_${Math.floor(C.r[c] / BS)}`), d = b && ADD.data.get(b.id); if (!d?.c) return null;
  const l = b.local[(C.r[c] - b.br * BS) * BS + (C.q[c] - b.bq * BS)]; if (!l) return null; return addShareOf(d, l - 1, addSelMask());
}
M.selCount = selCount;
const onMask = () => { let m = 0xFFFFFFFF; for (const c of B.collections) if (state.off.has(c.key)) m &= ~(1 << c.id); return (m | 1) >>> 0; };
// ---- facet filters (facets.js): a year range lights cells by their share in range, through the same path as additions --
const CELL_BUDGET = phone ? 250000 : 700000;
/** far tiles cannot carry an arbitrary range, so a filter draws real cells at every zoom: only when they all fit */
const facetFits = () => !!B && B.manifest.n_cells <= CELL_BUDGET;
const facetOn = () => !!FC?.active;
/** every cell drawn at every zoom while a filter is on (the map fits the budget); a larger map lights its far tiles from
 *  the share picture instead (facet-worker.js) and its cells exactly once they are drawn */
const facetAll = () => facetOn() && facetFits();
const TL_BUDGET = 1200000;      // a timeline map draws every cell at every zoom up to this many (desktop)
let shareTex = null;      // { tex, box }: the active filter's share over the land, for the far view of a large map
function facetToBlock(blk) {
  if (!blk.set) return; const A = facetOn() ? FC.active : null;
  if (!A && !blk.facetSet) return;      // a fresh block is already all lit
  let fac, inr = null, exact = true;
  if (!A) fac = new Float32Array(blk.n).fill(1);
  else if (A.joint) {      // exact pairs by block; until they land, the coarse hexagon's share (what the far view showed)
    const d = FC.blockCounts(blk);
    if (d) { fac = d.share; inr = d.inr; } else { fac = new Float32Array(blk.n); for (let i = 0; i < blk.n; i++) fac[i] = FC.groupShare(blk.qr[i * 2], blk.qr[i * 2 + 1]); exact = d === false ? 'failed' : false; }
  } else { fac = new Float32Array(blk.n); inr = new Uint32Array(blk.n); for (let i = 0; i < blk.n; i++) { fac[i] = A.share[blk.orig[i]]; inr[i] = A.inr[blk.orig[i]]; } }
  R.updateFacet(blk.set, fac); blk.facetSet = !!A; blk.facShare = A ? fac : null; blk.facInr = inr; blk.facExact = exact; blk.facV = FC.version;
}
/** the loaded block of cell c (index in cells.bin) and its index there, if the block carries the current filter */
const facSlot = c => { const C = B.cells; if (c < 0 || !C.have[c]) return null; const BS = B.baked.block, b = G.byKey.get(`${Math.floor(C.q[c] / BS)}_${Math.floor(C.r[c] / BS)}`);
  if (!b || b.state !== 'ready' || b.facV !== FC.version) return null; const l = b.local[(C.r[c] - b.br * BS) * BS + (C.q[c] - b.bq * BS)]; return l ? [b, l - 1] : null; };
/** works (pictures) of cell c inside the active filter, exactly; null while that is not known yet */
const facIn = c => { const s = facSlot(c); return s && s[0].facInr ? s[0].facInr[s[1]] : null; };
const facInText = c => { const v = facIn(c); return v === null ? '…' : fmt(v); };
/** a region's exact count inside the filter once every block holding its cells is drawn with exact counts; else null */
let blocksOfCluster = null;
function clusterIn(cl) {
  const A = FC.active; if (!A?.joint) return A?.byCluster.get(cl.id) || 0;
  if (!blocksOfCluster || blocksOfCluster.B !== B) { blocksOfCluster = new Map(); blocksOfCluster.B = B; for (const b of B.blocks) for (const id of b.clusters || []) { let a = blocksOfCluster.get(id); if (!a) blocksOfCluster.set(id, a = []); a.push(`${b.bq}_${b.br}`); } }
  let sum = 0;
  for (const k of blocksOfCluster.get(cl.id) || []) { const b = G.byKey.get(k); if (!b || b.state !== 'ready' || b.facV !== FC.version || !b.facInr) return null; for (let i = 0; i < b.n; i++) if (b.cluster[i] === cl.id) sum += b.facInr[i]; }
  return sum;
}
/** one control per facet. A number: a two-handle range over the bins, the map-wide totals as a histogram behind it.
 *  A category: its values with their totals, each a switch (one or several). Facets combine by multiplying shares. */
let facetSync = [];
const syncFacets = () => { for (const fn of facetSync) fn(); const n = $('fx-note'); if (n) n.textContent = facetNote(); };
const facetNote = () => {
  const J = FC?.joint, mb = n => (n / 1048576).toFixed(1);
  if (J) {
    if (J.state === 'loading') return `Loading filter index (${mb(J.got)} / ${mb(J.total)} MB)… You can pick filters now; results apply once loaded.`;
    if (J.state === 'error') return `Could not load filter index (${J.error}). Click a filter to retry.`;
    return 'Combined filters are exact at cell zoom; zoomed out, highlights are grouped into ~16-cell hexes.';
  }
  const parts = [];
  if (FC?.active?.estimated) parts.push('Combined filters estimate counts by multiplying shares per cell.');
  if (FC?.list.length && !facetFits()) parts.push('Zoomed out, highlights show an overview; exact per-cell counts appear as you zoom in.');
  return parts.join(' ');
};
function buildFacets() {
  const g = $('g-facets'); g.replaceChildren(); facetSync = []; g.hidden = !FC?.list.length; if (g.hidden) return;
  const fail = e => toast('Could not load the filter: ' + e.message), noun2 = () => nouns();
  for (const f of FC.list) {
    const nb = f.nb, all = f.totals.reduce((a, b) => a + b, 0) + f.none;
    // totals under the other facets' selection when the bundle counts facets together (exact), else the map-wide totals
    const T = () => FC.active?.cond?.[f.key] || f.totals, other = () => !!FC.active?.joint && FC.active.parts.some(p => p.key !== f.key);
    let tot = T();
    const box = document.createElement('div'); box.className = 'facet ' + f.kind; box.dataset.key = f.key; g.append(box);
    if (f.kind === 'category') {
      box.innerHTML = `<div class="fx-head"><div class="label">${f.label}</div><button class="fx-clear small">Clear</button></div><div class="fx-read"></div><div class="fx-vals" role="group" aria-label="${f.label}"></div>`;
      const vals = box.querySelector('.fx-vals'), read = box.querySelector('.fx-read'), clr = box.querySelector('.fx-clear'), mx = Math.max(1, ...tot);
      const btns = f.labels.map((label, i) => {
        const bt = document.createElement('button'); bt.className = 'fx-val'; bt.dataset.i = i; bt.setAttribute('aria-pressed', 'false');
        bt.innerHTML = `<span class="bar" style="width:${(100 * Math.sqrt((tot[i] || 0) / mx)).toFixed(1)}%"></span><span class="nm"></span><span class="n">${about(tot[i] || 0)}</span>`;
        bt.querySelector('.nm').textContent = label; bt.title = `${label}: ${fmt(tot[i] || 0)} ${noun2()}`; vals.append(bt); return bt;
      });
      const chosen = () => FC.sel.get(f.key)?.set || new Set();
      const draw = () => {
        tot = T(); const mx2 = Math.max(1, ...tot.slice(0, nb));
        btns.forEach((bt, i) => { bt.querySelector('.bar').style.width = `${(100 * Math.sqrt((tot[i] || 0) / mx2)).toFixed(1)}%`; bt.querySelector('.n').textContent = about(tot[i] || 0); bt.title = `${f.labels[i]}: ${fmt(tot[i] || 0)} ${noun2()}${other() ? ' matching other filters' : ''}`; });
        const set = chosen(), n = [...set].reduce((a, i) => a + (tot[i] || 0), 0);
        btns.forEach((bt, i) => { bt.classList.toggle('on', set.has(i)); bt.setAttribute('aria-pressed', set.has(i)); });
        read.textContent = set.size ? `${[...set].sort((a, b) => a - b).map(i => f.labels[i]).join(', ')} · ${fmt(n)} ${noun2()}` : other() ? `All · ${fmt(FC.active.total)} ${noun2()} matching other filters` : `All · ${fmt(all)} ${noun2()}`; read.title = read.textContent;
        clr.disabled = !set.size;
      };
      vals.addEventListener('click', e => { const bt = e.target.closest('.fx-val'); if (!bt) return; const set = new Set(chosen()), i = +bt.dataset.i; if (set.has(i)) set.delete(i); else set.add(i);
        FC.setValues(f.key, [...set]).then(() => changed()).catch(fail); draw(); });
      clr.onclick = () => { FC.setValues(f.key, []).then(() => changed()).catch(fail); draw(); };
      facetSync.push(draw); draw(); continue;
    }
    box.innerHTML = `<div class="label">${f.label}</div><div class="fx-read"></div>
      <div class="fx-box"><canvas class="fx-hist"></canvas><input type="range" class="fx-lo" min="0" max="${nb - 1}" step="1" aria-label="${f.label}: from"><input type="range" class="fx-hi" min="0" max="${nb - 1}" step="1" aria-label="${f.label}: to"></div>
      <div class="fx-foot"><span>${f.labels[0]}</span><button class="fx-clear small">Clear</button><span>${f.labels[nb - 1]}</span></div>`;
    const lo = box.querySelector('.fx-lo'), hi = box.querySelector('.fx-hi'), cv = box.querySelector('.fx-hist'), read = box.querySelector('.fx-read'), clr = box.querySelector('.fx-clear');
    const fromSel = () => { const A = FC.sel.get(f.key); lo.value = A ? A.a : 0; hi.value = A ? A.z : nb - 1; };
    fromSel();
    const draw = () => {
      tot = T(); const a = +lo.value, z = +hi.value, whole = a === 0 && z === nb - 1, n = tot.slice(a, z + 1).reduce((x, y) => x + y, 0);
      read.textContent = whole && other() ? `All · ${fmt(FC.active.total)} ${noun2()} matching other filters` : whole ? `All · ${fmt(all)} ${noun2()}${f.none ? ` (${fmt(f.none)} without ${f.label.toLowerCase()})` : ''}` : `${rangeText(f, a, z)} · ${fmt(n)} ${noun2()}`;
      clr.disabled = whole;
      const W2 = cv.clientWidth || 260, H2 = cv.clientHeight || 40; cv.width = W2 * DPR; cv.height = H2 * DPR;
      const c = cv.getContext('2d'); c.setTransform(DPR, 0, 0, DPR, 0, 0); c.clearRect(0, 0, W2, H2);
      const mx = Math.sqrt(Math.max(1, ...tot.slice(0, nb))), bw = W2 / nb;      // square-root heights: one huge decade does not flatten the rest
      for (let i = 0; i < nb; i++) { const h = Math.max(tot[i] ? 1.5 : 0, Math.sqrt(tot[i] || 0) / mx * (H2 - 2)); c.fillStyle = !whole && i >= a && i <= z ? `rgb(${cssVar('--accent-rgb')} / 0.9)` : `rgb(${cssVar('--fg-rgb')} / 0.3)`; c.fillRect(i * bw + (bw > 3 ? 0.5 : 0), H2 - h, Math.max(1, bw - (bw > 3 ? 1 : 0)), h); }
    };
    let t = 0;
    const apply = () => { clearTimeout(t); t = setTimeout(() => {
      const a = +lo.value, z = +hi.value, whole = a === 0 && z === nb - 1;
      (whole ? FC.set(f.key, null) : FC.set(f.key, a, z)).then(() => changed()).catch(fail);
    }, facetFits() ? 60 : 140); };
    const input = which => () => { if (+lo.value > +hi.value) { if (which === lo) hi.value = lo.value; else lo.value = hi.value; } draw(); apply(); };
    lo.addEventListener('input', input(lo)); hi.addEventListener('input', input(hi));
    box.querySelector('.fx-box').addEventListener('pointerdown', () => (FC.joint ? FC.prepare() : FC.load(f)).then(syncFacets).catch(() => {}), { once: true });      // fetch the counts on first touch
    clr.onclick = () => { lo.value = 0; hi.value = nb - 1; draw(); apply(); };
    facetSync.push(() => { if (!t) fromSel(); draw(); });
    requestAnimationFrame(draw);
  }
  const note = document.createElement('p'); note.className = 'note'; note.id = 'fx-note'; note.textContent = facetNote(); g.append(note);
  if (FC.joint) g.addEventListener('pointerdown', () => FC.prepare().catch(() => {}), { once: true });
}
/** checks: set facet `key` to the bins from..to (their bounds; null = open end), or clear every filter with clear = true */
M.setFacet = (key, from, to, clear = false) => { const bins = clear ? null : FC.binsFor(key, from, to); if (!clear && !bins) return Promise.resolve(false);
  return (clear ? FC.set(null) : FC.set(key, ...bins)).then(() => { buildFacets(); buildSets(); changed(); return true; }); };
/** checks: choose values of a category facet by label ([] clears it) */
M.setFacetValues = (key, labels) => { const f = FC.list.find(x => x.key === key && x.kind === 'category'); if (!f) return Promise.resolve(false);
  return FC.setValues(key, labels.map(l => f.labels.indexOf(l))).then(() => { buildFacets(); buildSets(); changed(); return true; }); };
/** what the renderer needs of the theme at this zoom (gl.js R.setLook): the colour rules, the space between cells, the
 *  cell's frame, the picture's mat and frame, the selection's lighting, the water and its graticule */
const cwScale = () => {      // the shared density scale: (log count - log lo) / (log hi - log lo), from the count byte
  if (B.cwS) return B.cwS;
  const P995 = B.baked.count_p995 || 64, st = B.manifest.cells_per_picture_stats || {};
  const dd = DS?.density, lo = Math.max(1, dd?.count_lo || B.text?.ramp?.count_lo || st.p05 || 1), hi = Math.max(lo * 1.5, dd?.count_hi || B.text?.ramp?.count_p995 || P995);      // design.density when baked
  return (B.cwS = [Math.log1p(P995), Math.log(lo), 1 / (Math.log(hi) - Math.log(lo))]);
};
/** "Light the additions": a cell is lit by the additions' share of its items. On a map where additions are a small part
 *  (MONET: 2%) the ramp is 2% to 20% and any addition at all lights a cell part way. Where additions are a large part
 *  of the map (FineWeb 2.17B: 53%, in 99% of cells) that would light nearly everything, so the ramp is set around the
 *  map's own share instead (from 0.8x to that share plus 60% of what remains) and holding any addition no longer lights a
 *  cell: lit means more additions than the map's average. */
function additionsRamp() {
  const key = selectedColls().map(c => c.key).join(); if (B.addRamp && B.addRampKey === key) return B.addRamp; B.addRampKey = key;
  const tot = B.manifest.n_rows || 1, add = selectedColls().reduce((a, c) => a + (c.n || 0), 0), A = add / tot;
  // additions that are a large part of the map (FineWeb 2.17B: half of every cell) are fully lit from their map-wide share up:
  // a cell holding its usual share looks exactly as with Everything; only cells with fewer of them dim (it was lit fully only
  // past 81%, so every cell of FineWeb dimmed by about half)
  return (B.addRamp = A > 0.15 ? [A * 0.35, A, 0] : [0.02, 0.2, 0.55]);
}
M.additionsRamp = () => additionsRamp();
/** a set's outline width (CSS px): 2 px, thinner far out (the colour study's rule) */
const setLineW = w => (w < 4 ? 1.4 : 2);
/** coast contours from the baked distance field (themes/: coast): a nested set at fixed map distances, each shown while it
 *  is contourMinPx to contourMaxPx from the coast on screen, fading at both ends, fainter further out */
function drawCoast(v, w, T, L) {
  const CO = L.coast, P = DS?.coast; if (!P || !(CO.opacity > 0.005) || !(CO.contourAlpha > 0)) return;
  const k = w / SQ3, lo = CO.contourMinPx ?? 5, hi = CO.contourMaxPx ?? 44, cd = [], ca = [];
  for (const d of [...CO.contours].sort((a, b) => b - a)) {
    const px = d * k, a = smooth(lo, lo * 1.6, px) * (1 - smooth(hi / 1.6, hi, px)) * (1 - 0.55 * smooth(lo, hi, px)) * CO.contourAlpha * CO.opacity;
    if (a > 0.004) { cd.push(d); ca.push(a); }
  }
  M.contours = cd.length; if (!cd.length) return;
  const e = DS.coastEncoding, o = { cd, ca, band: CO.contourStyle === 'band', col: rgb1(CO.contourColor), enc: [e.coast_v ?? 64, e.water_max ?? 32, e.land_max ?? 4], width: CO.contourWidth ?? 0.8, dpr: DPR };
  const CB = TL && DS.coastBirth, CBa = TL && DS.coastBase, bm = TL ? Math.floor(TL.mf + 0.5) : 255;
  P.draw(v, (tex, r, z, x, y) => R.coastTile(tex, r, CB ? { ...o, birth: CB.texAt(z, x, y), base: CBa?.texAt(z, x, y) || null, birthMax: bm } : o));
}
/** the set's palette and switches in the renderer, when any of them changed */
let setUniKey = null;
function syncSetUniforms(T) {
  const key = SETS?.key ? [SETS.key, SETS.version, T.mode, state.setFill, [...(SETS.iso || [])].join()].join('|') : '';
  if (key === setUniKey) return; setUniKey = key;
  if (!key) { R.setSets(null); return; }
  const p = SETS.palette(T.mode, T.sets.grounds); if (!p) { R.setSets(null); return; }
  R.setSets({ ...p, ownGround: T.kind === 'pictures', ground: SETS.groundMask(), iso: SETS.isoMask(), fill: state.setFill, dimTo: rgb1(T.sets.dimTo), dimMix: T.sets.dimMix });
  buildSetLegend();
}
/** how rare the lit selection is, as a factor for the accents that make it findable (the lit cells' glow toward the
 *  accent far out, their outline near in): 1 for a selection of 5% of the items or less (MONET's additions, 2%; Atlantic's
 *  contaminated documents, 0.1%), fading to 0 at 25% and above. A selection that is a large part of the map (FineWeb's
 *  additions, half of it) needs no accent to be found, and with one every lit cell changed colour: the whole map shifted. */
function rareLit() {
  const n = B?.manifest?.n_rows || 1; let s = 1;
  if (B?.hasArrivals && state.mode === 1) s = Math.min(s, selectedColls().reduce((a, c) => a + (c.n || 0), 0) / n);
  if (facetOn() && FC.active?.total >= 0) s = Math.min(s, FC.active.total / n);
  if (SETS?.iso?.size && SETS.set) s = Math.min(s, [...SETS.iso].reduce((a, g) => a + (SETS.set.groups[g]?.n || 0), 0) / n);
  return Math.min(1, Math.max(0, (0.25 - s) / 0.2));
}
function lookOf(T, L, w) {
  const P = T.palette, F = L.fill, D = L.density, H = L.highlight, E = L.edge || {}, Th = L.thumb || {}, Wt = L.water, k = w / SQ3;
  const ramp = []; for (const [p, c] of T.density.stops.slice(0, 6)) ramp.push(...rgb1(c), p);
  const l2 = Math.log2((Wt.gridPx || 120) / k), n0 = Math.floor(l2), ed = E.opacity > 0.005 && E.width > 0.01;
  return {
    kind: F.source === 'density' ? 1 : F.source === 'mean' ? 0 : 2,
    sat: F.saturation ?? 1, floor: F.lumFloor || 0, ceil: F.lumCeil || 0, tint: rgb1(F.tint || P.land), tintMix: F.tintMix || 0,
    fade: (D.fade || 0) * D.opacity, light: (D.light || 0) * D.opacity, land: rgb1(P.land), ramp, cwS: cwScale(),
    hlStyle: H.style === 'wash' ? 1 : 0, hlDim: H.dim ?? 0.24, glow: (H.glow || 0) * H.opacity * rareLit(), wash: rgb1(H.washColor || P.land), lit: rgb1(H.litColor || P.accent), hlEdge: (H.edge || 0) * H.opacity * rareLit(),
    water: rgb1(Wt.color), grid: Wt.texture === 'grid' && Wt.textureStrength > 0.001 ? [...rgb1(Wt.textureColor), Wt.textureStrength] : [0, 0, 0, 0], gridU: [2 ** (n0 + 1), 1 - (l2 - n0)], ticks: Wt.ticks ? 1 : 0,
    gap: Math.max(0, L.gap.width || 0), rad: F.radius || 0, gapC: rgb1(L.land.color?.[0] === '#' ? L.land.color : P.space),
    edgeW: ed ? E.width : 0, edgeA: ed ? E.opacity : 0, edgeByD: !!E.byDensity, edgeC: rgb1(E.color || '#ffffff'),
    thumbA: Th.opacity || 0, mat: Th.inset || 0, matC: rgb1(Th.matColor || P.space), trad: Th.radius ?? F.radius ?? 0, tsat: Th.saturation ?? 1,
    frameW: Th.frame || 0, frameA: Th.frameOpacity ?? 1, frameC: rgb1(Th.frameColor || '#ffffff'), paleW: Th.paleFrame || 0, paleA: Th.paleOpacity ?? 0.8, paleC: rgb1(Th.paleColor || '#888888'),
  };
}

// ---- the grid's highlights -------------------------------------------------------------------------------------------
/** ShuffleSnap's grid (shuffle.js) shows the same cells at other places, so it shows the hex view's highlights by looking
 *  them up: the hex view's own drawing of the whole land, rendered offscreen with every selection in force but writing how
 *  lit each place is (gl.js uOut 1) and, with a set's fill, its set colour (uOut 2). Each grid square reads both at its
 *  cell's hex position. Only when something is highlighted, and only on change (or while the data it needs arrives). */
const LIT = { key: '', pending: false, hi: null, lit: null, tint: null, shareGen: 0 };
function highlightKey() {
  const k = [];
  if (facetOn()) k.push(`f${FC.version}:${LIT.shareGen}`);
  if (state.off.size || (B.hasArrivals && state.mode === 1)) k.push(`a${state.mode}:${[...state.off].join()}`);
  if (SETS?.key && (SETS.iso || state.setFill)) k.push(`s${SETS.key}:${SETS.version}:${state.setFill}:${[...(SETS.iso || [])].join()}`);
  return k.join('|');
}
function litPicture(T, look) {
  const key = highlightKey();
  if (!key) { LIT.key = ''; return null; }
  if (key === LIT.key && !LIT.pending) return LIT.hi;
  const L0 = B.cells.land, S = Math.min(4096, R.maxTex), bw = L0[2] - L0[0], bh = L0[3] - L0[1], k = S / Math.max(bw, bh);
  const tw = Math.max(1, Math.ceil(bw * k)), th = Math.max(1, Math.ceil(bh * k)), tint = !!SETS?.key && state.setFill;
  if (LIT.lit?.w !== tw || LIT.lit?.h !== th) { R.dropTarget(LIT.lit); R.dropTarget(LIT.tint); LIT.lit = R.renderTarget(tw, th); LIT.tint = null; }
  if (tint && !LIT.tint) LIT.tint = R.renderTarget(tw, th);
  const camL = { cx: L0[0] + tw / k / 2, cy: L0[1] + th / k / 2, k }, vL = { x0: L0[0], y0: L0[1], x1: L0[0] + tw / k, y1: L0[1] + th / k, cx: camL.cx, cy: camL.cy, k, dpr: 1 }, wL = SQ3 * k;
  // the data the whole land needs: real cells when the map fits its cell budget and a filter asks for them, else far tiles
  const fOn = facetOn(), fAll = facetAll(); let want = 0;
  if (fAll) {
    want += G.update(vL, true);
    for (const b of G.visible) { if (fOn && FC.active.joint && b.facV !== FC.version) facetToBlock(b); if (b.facExact === false) want++; }
    if (!TL) want += addUpdate(G.visible); if (SETS?.key) { SETS.setFill(state.setFill); want += SETS.update(G.visible, false); }
  }
  const farOn = !fAll || G.missing > 0;
  want += FAR.update(vL, farOn); if (DS) want += DS.update(vL, false, SETS?.key && farOn ? SETS.key : null);
  const presAdd = farOn && B.hasArrivals && state.mode === 1 && subsetOn() ? DS?.presTiles('collection') : null, presIso = farOn && SETS?.key && SETS.iso ? DS?.presTiles(SETS.key) : null;
  if (DS) want += DS.updateExtra(vL, [presAdd, presIso !== presAdd ? presIso : null]);
  const LL = lookOf(T, resolve(T, wL), wL), mode = B.hasArrivals ? state.mode : 0, on = onMask(), subset = state.mode === 1 && subsetOn();
  const cells = o => R.hexBlocks(G.visible, { subset, blend: false, mode, on, facet: fOn, facRamp: null, addRamp: additionsRamp(), minPx: 0, dim: DIM, inset: 1, thumb: 0, t32: N.tex().small, t96: N.tex().big, alpha: 1, ...o });
  // how lit: the filters, the additions and switched-off collections (far tiles or cells), then the isolated groups multiplied in
  R.target(LIT.lit); R.begin(camL, LL); R.clear(0, 0, 0, 0); syncSetUniforms(T); R.setOut(1);
  if (farOn) FAR.draw(vL, { mode, on, dim: DIM, addRamp: additionsRamp(), subset, share: fOn && !fAll ? shareTex : null, facRamp: null, presMask: addSelMask(), extra: presAdd ? (z, x, y) => ({ pres: presAdd.texAt(z, x, y) || null, str: null }) : null });
  if (farOn && SETS?.key && SETS.iso) DS.setTiles(SETS.key)?.draw(vL, (tex, r, z, x, y) => R.setTile(tex, r, { fill: true, line: false, lineW: 1, dpr: 1, pres: presIso?.texAt(z, x, y) || null, multiply: true }));
  if (fAll) cells();
  R.target(null);
  // a set's fill: its colours
  if (tint) {
    R.target(LIT.tint); R.begin(camL, LL); R.clear(0, 0, 0, 0); R.setOut(2);
    if (farOn) DS.setTiles(SETS.key)?.draw(vL, (tex, r, z, x, y) => R.setTile(tex, r, { fill: true, line: false, lineW: 1, dpr: 1, pres: presIso?.texAt(z, x, y) || null }));
    if (fAll) cells();
    R.target(null);
  }
  R.setOut(0);
  LIT.key = key; LIT.pending = want > 0; if (LIT.pending) dirty = true;
  LIT.hi = { lit: LIT.lit.tex, tint: tint ? LIT.tint.tex : null, box: [vL.x0, vL.y0, vL.x1, vL.y1], style: look.hlStyle, dim: look.hlDim, wash: look.wash };
  M.litStats = (which = 'lit') => { const t = LIT[which]; if (!t) return null; const gl = R.gl; gl.bindFramebuffer(gl.FRAMEBUFFER, t.fbo); const px = new Uint8Array(t.w * t.h * 4); gl.readPixels(0, 0, t.w, t.h, gl.RGBA, gl.UNSIGNED_BYTE, px); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    let cov = 0, lit = 0, dark = 0; for (let i = 0; i < px.length; i += 4) if (px[i + 3] > 5) { cov++; const l = px[i] / px[i + 3]; lit += l; if (l < .3) dark++; } return { w: t.w, h: t.h, covered: +(cov / (t.w * t.h)).toFixed(3), meanLit: +(lit / Math.max(1, cov)).toFixed(3), dark: +(dark / Math.max(1, cov)).toFixed(3) }; };
  M.lit = { key, pending: LIT.pending, size: [tw, th], perHex: +(wL).toFixed(2), fAll, farOn };
  return LIT.hi;
}

// ---- frame ----------------------------------------------------------------------------------------------------------------
let lastFrame = performance.now();
function frameNow() { dirty = true; frame(performance.now(), true); }
function frame(now, once) {
  if (!once) requestAnimationFrame(frame); stepAnim(now); if (TL?.tick(now)) dirty = true;
  if (!B || !G) return;
  if (EMB) { EMB.tick(now); EMB.after(); }
  snap?.step(now);
  const dt = now - lastFrame; lastFrame = now;
  if (!dirty) return; dirty = false;
  const t0 = performance.now();
  const v = { x0: cam.cx - W / 2 / cam.k, x1: cam.cx + W / 2 / cam.k, y0: cam.cy - H / 2 / cam.k, y1: cam.cy + H / 2 / cam.k, cx: cam.cx, cy: cam.cy, k: cam.k };
  const w = hexW();
  if (snap?.active || snap?.opaque) {
    const T = theme(), L = resolve(T,w), look = lookOf(T,L,w);
    snap.setHighlights(snap.layoutReady ? litPicture(T, look) : null);      // filters, collections and colors in the grid
    R.begin(cam,look);
    if (!snap.opaque) snap.draw(v,W,H,now);
    snap.drawMotion(W,H);
    drawOverlay(v,w,[],T,L);
    if (!EMBED && !snap.moving) hud(v,w);
    M.lastWant=snap.pending();
    if (M.afterFrame) M.afterFrame(R.gl,canvas);
    if (anim) dirty=true;
    return;
  }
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
  M.hand = { wHand, wFull, tuned: !!FAR.tuned };
  // a facet range cannot be carried by far tiles: real cells at every zoom when the map fits the cell budget; a timeline
  // map likewise on a desktop (a month's arrivals are one or two works in each of 15% of the cells: only cells show that)
  const fOn = facetOn(), fAll = facetAll() || (!!TL && !phone && B.manifest.n_cells <= TL_BUDGET);
  const cellA = Math.min(1, Math.max(0, (w - wHand) / (wFull - wHand))), farOn = fAll ? G.missing > 0 : w < wFull + 0.1 || G.missing > 0;
  const drawA = fAll ? 1 : cellA;
  // a text map asks "where is this": a cell is fully lit at twice the selection's map-wide share (at most the usual 20%),
  // and a cell with only a trace of it stays dimmer (but clearly lit), so a thin selection (one decade) still shows where it concentrates
  const facRamp = fOn && B.text ? [Math.min(0.2, Math.max(0.05, 2 * FC.active.total / Math.max(1, B.manifest.n_rows))), 0.42] : null;      // floor: any match at all reads clearly apart from none
  FAR.needFlags = state.mode === 1;     // far-add: the holds-arrivals flag
  v.dpr = DPR;
  let want = FAR.update(v, farOn) + G.update(v, fAll || w >= wHand * 0.8) + N.update(v, w);
  if (EMB?.playing && now - (EMB.aheadAt || 0) > 150) { EMB.aheadAt = now; const vs = EMB.ahead(W, H); G.prefetch(vs.filter(x => SQ3 * x.k >= wHand * 0.8)); if (!B.text) N.prefetch(vs.map(x => ({ ...x, dpr: DPR }))); }      // embedded, playing a track: what the camera will need next      // far tiles only while they are drawn
  if (fOn && FC.active.joint) for (const b of G.visible || []) { if (b.facV !== FC.version) facetToBlock(b); if (b.facExact === false) want++; }      // exact cell counts by block
  const text = !!B.text; if (TXT) want += TXT.update(v, Math.log2(cam.k) >= B.text.zDistrict - 0.3);
  if (DS) want += DS.update(v, true, SETS?.key && farOn ? SETS.key : null);
  // presence-1 far out: the collection set's presence for a subset of the additions, the set's for its isolated groups,
  // and a timeline's month strength (all only while the far view is drawn)
  const presAdd = farOn && B.hasArrivals && state.mode === 1 && subsetOn() ? DS?.presTiles('collection') : null, presIso = farOn && SETS?.key && SETS.iso ? DS?.presTiles(SETS.key) : null, strP = farOn && TL ? DS?.strTiles() : null;
  if (presAdd && !ADD.ix) { want++; if (!ADD.ixP) ADD.ixP = DS.index().then(ix => { ADD.ix = ix.collection; dirty = true; }).catch(() => {}).finally(() => { ADD.ixP = null; }); }      // the group of each collection
  if (DS) want += DS.updateExtra(v, [presAdd, presIso !== presAdd ? presIso : null, strP]); M.presence = { add: !!presAdd, zt: presAdd?.zt ?? null, mask: addSelMask(), iso: !!presIso, str: !!strP, farOn, fAll, w: +w.toFixed(3), wFull: +wFull.toFixed(3), drawA: +drawA?.toFixed?.(2) };      // cell text and district ids by block, from a little before district names show
  if (PV && A <= maxL + 1) want += PV.update((t > 0.02 ? [A, A + 1] : [A]).filter(L => L >= 1 && L <= maxL), vis.slice().sort((a, b) => ((a.box[0] + a.box[2]) / 2 - v.cx) ** 2 + ((a.box[1] + a.box[3]) / 2 - v.cy) ** 2 - (((b.box[0] + b.box[2]) / 2 - v.cx) ** 2 + ((b.box[1] + b.box[3]) / 2 - v.cy) ** 2)));
  M.lastWant = want;
  const T = theme(), L = resolve(T, w); M.L = L;
  R.begin(cam, lookOf(T, L, w));
  syncSetUniforms(T); if (TL) TL.quiet = !!SETS?.key && SETS.key !== TL.set.key;      // another set coloured: its colors, not the arrivals' accent
  R.setTimeline(TL ? TL.uniforms(T) : null); syncTimeNote();
  drawCoast(v, w, T, L);
  const mode = B.hasArrivals ? state.mode : 0, on = onMask();
  // count is the colour on text and audio maps (the density ramp) and never in a picture map's fill; the space between
  // cells is the mode's space colour
  const pvOn = !!PV?.levels.length;
  const addRamp = additionsRamp(), subset = state.mode === 1 && subsetOn(), base = { subset, blend: !!TL, mode: TL ? 0 : mode, on, facet: fOn, facRamp, addRamp, minPx: fAll && w < wHand ? (TL ? 1.0 : 1.6) : 0, dim: DIM, t32: N.tex().small, t96: N.tex().big, tl: PV?.tex };
  const minPx = 1.6;
  // countries (family land with a coast) only while zoomed out; nearer, the borders hug each territory's own cells
  const famA = 1 - Math.min(1, Math.max(0, (w - 4) / 5));
  if (farOn) FAR.draw(v, { mode: TL ? 0 : mode, on, dim: DIM, addRamp, subset, share: fOn && !fAll ? shareTex : null, facRamp, presMask: addSelMask(), extra: presAdd || strP ? (z, x, y) => ({ pres: presAdd?.texAt(z, x, y) || null, str: strP?.texAt(z, x, y) || null }) : null });
  // a set far out: its pyramid's value-suppressed fill and outlines (cells take over as they come in)
  if (farOn && SETS?.key && (state.setFill || state.setLine)) DS.setTiles(SETS.key)?.draw(v, (tex, r, z, x, y) => R.setTile(tex, r, { fill: state.setFill, line: state.setLine, lineW: setLineW(w) * 0.5, dpr: DPR, pres: presIso?.texAt(z, x, y) || null }));
  const blks = drawA > 0 ? G.visible : [];
  const inset = 1;      // the space between cells is the theme's gap (lookOf)
  const each = (o, alpha = 1) => R.hexBlocks(blks, { ...o, alpha: alpha * drawA });
  const drawLevel = (L, alpha) => {
    if (L === 0) { each({ ...base, inset, thumb: !text && N.thumbOn(w) ? (N.bigSize() ? 2 : 1) : 0 }, alpha); return; }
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
  // region outlines in the mode's coast colour and width (themes/: regionBorder)
  const RB = L.regionBorder, cw = RB.width, cc = [...rgb1(RB.color), RB.opacity * ca];
  // family outlines only when asked (switch), from the families rung through regions; thin and quiet
  const famLineA = 0;      // the baked family borders wrap each territory: too busy to read as one area; outlines are hulls (overlay)
  const fc = [0.9, 0.86, 0.74, 0.5 * famLineA];
  if (FAR.lines && cellA < 1) { const fa = 1 - cellA; R.lines(FAR.lines.cluster, null, cw, [cc[0], cc[1], cc[2], cc[3] * fa]); R.lines(FAR.lines.family, null, 1, [fc[0], fc[1], fc[2], fc[3] * fa]); }
  // a text map's districts as areas: a thin, quiet line between neighbouring cells of different districts, from the
  // zoom where district names show; under the region borders, a little stronger than the gap between cells near in
  if (TXT && cellA > 0) {
    const zd = Math.log2(cam.k) - B.text.zDistrict, da = Math.min(1, Math.max(0, zd / 0.25)) * cellA;
    const DB = L.districtBorder;
    if (da > 0.02) { const dc = [...rgb1(DB.color), DB.opacity * da]; let n = 0;
      for (const b of blks) { const ls = TXT.lines(b); if (ls) { R.lines(ls, null, DB.width, dc); n += ls.n; } } M.districtEdges = n; } else M.districtEdges = 0;
  }
  for (const b of blks) { R.lines(b.lineC, null, cw, [cc[0], cc[1], cc[2], cc[3] * cellA]); R.lines(b.lineF, null, 1, [fc[0], fc[1], fc[2], fc[3] * cellA]); }
  if (TL && blks.length) want += TL.update(blks);
  if (!TL && blks.length) want += addUpdate(blks);
  // a set near in: per-cell attributes and outlines by block (sets.js), outlines on a casing, each group on its side of a border
  if (SETS?.key) {
    SETS.setFill(state.setFill); want += SETS.update(blks, state.setLine && cellA > 0);
    if (state.setLine && cellA > 0) { const lw = setLineW(w), cas = T.mode === 'light' ? [1, 1, 1, 0.9] : [0, 0, 0, 0.75];
      for (const b of blks) R.setLines(SETS.lines(b), lw + 2, lw / 2, cas, drawA);
      for (const b of blks) R.setLines(SETS.lines(b), lw, lw / 2, null, drawA); }
  }
  if (snap?.moving) snap.setHighlights(litPicture(T, lookOf(T, L, w)));      // the moving points carry the highlights
  snap?.drawMotion(W,H);
  drawOverlay(v, w, vis, T, L);
  if (!EMBED && !snap?.moving) hud(v, w);
  if (M.afterFrame) M.afterFrame(R.gl, canvas);      // checks: read the drawing buffer in the same task (tools/sweep.mjs)
  const cpu = performance.now() - t0; M.cpu.push(cpu); if (M.cpu.length > 600) M.cpu.shift(); M.frames.push(dt); if (M.frames.length > 600) M.frames.shift();
  if (want) M.lastWant = want;
  if (N.pending() || PV?.pending() || FAR.pending() || G.pending() || TXT?.pending() || DS?.pending() || SETS?.pending() || TL?.pending() || anim) dirty = true;
}

// ---- names ---------------------------------------------------------------------------------------------------------------
const sx = x => (x - cam.cx) * cam.k + W / 2, sy = y => (y - cam.cy) * cam.k + H / 2;
function drawOverlay(v, w, vis, T, L) {
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0); ctx.clearRect(0, 0, W, H);
  // a frame that only clears the canvas let Chromium later show an older buffer (names reappearing after a gesture,
  // test/gesture.mjs): every frame also draws one invisible pixel under the header
  ctx.fillStyle = 'rgba(0,0,0,0.004)'; ctx.fillRect(0, 0, 1, 1);
  if (snap?.moving) return;
  const grid = snap?.active;
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
  const z = Math.log2(cam.k), set = W < 700 ? 'phone' : 'desktop', FADE = 0.25, fonts = T.fonts, text = !!B.text; let nNames = 0;
  const FA = freeArea(), LOG = globalThis.__labelLog || null; if (LOG) LOG.push(['#', 0]);      // checks (test/gesture.mjs): every label's type size, per draw
  // the cell level first, names over it: a picture cell's count pill (from 64 px), a text or audio cell's words and pill
  const CT = L.cellTag, Ri = Math.max(1, cam.k - (L.gap.width || 0) / 2 / 0.8660254);
  if (grid && CT.opacity > .01 && pillFits(CT,Ri)) {
    let n = 0;
    snap.visible(v,(x,y,count) => { if (pill(ctx, CT, fonts.tag, count, sx(x), sy(y), Ri)) n++; });
    M.pillsShown=n;
  } else if (!grid && !text && CT.opacity > 0.01 && pillFits(CT, Ri) && G.visible) {
    let np = 0;
    for (const b of G.visible) {
      if (b.state !== 'ready' || !b.qr) continue;
      for (let i = 0; i < b.n; i++) {
        const q = b.qr[i * 2], r = b.qr[i * 2 + 1], x = sx(SQ3 * (q + r / 2)), y = sy(1.5 * r);
        if (x < FA.x0 - Ri || x > W + Ri || y < FA.y0 - Ri || y > H + Ri) continue;
        if (pill(ctx, CT, fonts.tag, b.count[i], x, y, Ri)) np++;
      }
    }
    M.pillsShown = np;
  } else M.pillsShown = 0;
  // an audio map's dots and waveforms go down first, so district names and cell words always sit over them
  if (AUD) AUD.draw(ctx, G, cam, W, H, O, { CP: L.clip, PL: L.playing, upper: L.cellLabel.opacity > 0.01, Ri });
  // a text map's two deeper levels of names: districts until the cells speak, then each cell's own words on its hexagon
  if (TXT) {
    M.districtsShown = TXT.drawDistricts(ctx, cam, W, H, z, L.districtLabel, fonts.region);
    const fa = facetOn() ? FC.active : null, hi = fa ? Math.min(0.2, Math.max(0.05, 2 * fa.total / Math.max(1, B.manifest.n_rows))) : 0;      // the shader's ramp (frame: facRamp)
    const litOf = fa ? (b, i) => { const sh = b.facShare && b.facV === FC.version ? b.facShare[i] : 0; if (!(sh > 0)) return 0; const t = Math.min(1, Math.max(0, (sh - 0.02) / (hi - 0.02))); return Math.max(0.42, t * t * (3 - 2 * t)); } : null;
    const at = wb => ({ Ri: Math.max(1, wb / SQ3 - value(T, T.layers.gap.width, wb) / 2 / 0.8660254), up: Math.round(20 * value(T, T.layers.cellTag.opacity, wb)) / 20 });
    const keyA = 1 - smooth(T.stops.wrap.w / 1.08, T.stops.wrap.w, w);
    M.cellTextShown = TXT.drawCells(ctx, cam, W, H, { CL: L.cellLabel, CT, stack: fonts.cell, tagStack: fonts.tag, at, keyA, litOf, area: FA, log: LOG, hide: TL ? TL.hidden : null, countOf: TL ? TL.countOf : null });
  }
  // names straight from the baked table (labels.json): shown for z_min <= z < z_max, centred on the anchor, short fades
  // at the ends of a range; the phone set below 700 CSS px wide. Styled by the mode (familyLabel, regionLabel).
  const famW = rungW(RUNGS[1]), baked4 = !!B.baked?.labels4;
  // In ShuffleSnap grid mode, keep the overview completely unobscured until zoomed past the grid filling the screen.
  const gridFillK = grid
    ? Math.max((FA.x1 - FA.x0) / Math.max(1e-6, snap.bounds[2] - snap.bounds[0]), (FA.y1 - FA.y0) / Math.max(1e-6, snap.bounds[3] - snap.bounds[1]))
    : 0;
  const gridLabelA = grid ? smooth(gridFillK * 1.02, gridFillK * 1.35, cam.k) : 1;
  const wA = gridLabelA * (baked4 ? 1 : Math.min(1, Math.max(0, (w - famW * 0.75) / (famW * 0.25))));
  const thumbA = baked4 ? 1 : 1 - Math.min(1, Math.max(0, (w - 14) / 4));
  const FL = L.familyLabel, RL = L.regionLabel;
  // Region names start at the regions rung (5.5 px hexagons: the baked z_min of all but the thinned ones) and fade in
  // over the 35% of zoom before it (from 3.6 px), while family names are still up; in that early stretch a name is drawn only where its
  // plate meets no name already drawn (families first, then regions in the table's order, most pictures first), so the
  // two never collide. Names thinned by the bake (a later z_min) keep their baked start: before it they would overlap.
  const zReg = B.zRegions ?? (B.zRegions = Math.min(...(labelsBy[set] || []).filter(l => l.kind === 'cluster' && l.z_min > -50).map(l => l.z_min))), EARLY = Math.log2(1 / 0.65);
  const placed = [], free = (x, y, bw, bh) => { const r = [x - bw / 2 - 2, y - bh / 2 - 2, x + bw / 2 + 2, y + bh / 2 + 2]; for (const p of placed) if (r[0] < p[2] && r[2] > p[0] && r[1] < p[3] && r[3] > p[1]) return false; return true; };
  const keep = (x, y, bw, bh) => placed.push([x - bw / 2, y - bh / 2, x + bw / 2, y + bh / 2]);
  const list = labelsBy[set] || []; let nReg = 0, nRegFull = 0;
  for (const pass of [0, 1]) for (const l of list) {
    const clu = l.kind === 'cluster'; if (clu !== (pass === 1)) continue;
    const tlb = TL && clu ? TL.clusterBorn(B.byId.get(l.id)) : 0; if (TL && tlb > TL.m) continue;      // a region made by a later month does not exist yet
    const start = clu && Math.abs(l.z_min - zReg) < 0.02 ? l.z_min - EARLY : l.z_min, early = clu && z < l.z_min;
    if (z < start || ((!clu || baked4) && z >= l.z_max) || wA <= 0) continue;
    const a = wA * Math.min(1, l.z_min < -50 ? 1 : start < l.z_min ? (z - start) / EARLY : (z - l.z_min) / FADE, clu ? (baked4 ? Math.min(1, (l.z_max - z) / 0.12) : thumbA) : (l.z_max - z) / FADE); if (a < 0.03) continue;
    const point = grid ? snap.label(l) : null;
    if (grid && !point) continue;
    const x = sx(point ? point[0] : l.x), y = sy(point ? point[1] : l.y), tla = TL && tlb ? Math.min(1, Math.max(0, TL.mf - tlb + 1)) : 1; if (tla < 0.03) continue;
    // Grid labels have different neighbors, so recheck collisions even above z_min.
    if (x < -l.w || x > W + l.w || y < -40 || y > H + 40) continue;
    if (l.kind === 'family') {
      if (grid) {
        const [bw,bh] = nameBox(ctx,FL,fonts.family,l.lines,FL.size);
        const margin = FL.readout ? FL.size : 0;
        if (y-bh/2<FA.y0 || y+bh/2+margin>FA.y1 || x-bw/2<FA.x0 || x+bw/2>FA.x1 ||
            !free(x,y+margin/2,bw,bh+margin)) continue;
      }
      const f = B.famById.get(l.id), ro = f && FL.readout ? `${many(f.n_clusters, 'region')} · ${fmt(f.n)}`.toUpperCase() : null;
      const [bw, bh] = drawName(ctx, FL, fonts.family, l.lines, x, y, FL.size, a * FL.opacity, null, ro); keep(x, y, bw, bh); nNames++; continue;
    }
    if (l.kind === 'subfamily') { const [bw, bh] = drawName(ctx, { ...FL, readout: 0, tracking: (FL.tracking || 0) * 0.5 }, fonts.family, l.lines, x, y, FL.size * 0.92, a * FL.opacity); keep(x, y, bw, bh); nNames++; continue; }
    const c = B.byId.get(l.id), weak = c?.rec ? (c.name_overlap ?? 1) < 0.5 : !!c?.weak;     // baked-3 startup carries the flag
    const col = (!grid && B.hasArrivals && state.mode && c?.state === 'new') ? L.highlight.labelColor : null, T2 = weak ? { ...RL, italic: true } : RL, size = (RL.size || 13) * (l.s || 1);
    const [bw, bh] = nameBox(ctx, T2, fonts.region, l.lines, size);
    if (grid && (y-bh/2<FA.y0 || y+bh/2>FA.y1 || x-bw/2<FA.x0 || x+bw/2>FA.x1)) continue;
    if ((grid || early) && !free(x, y, bw, bh)) continue;
    drawName(ctx, T2, fonts.region, l.lines, x, y, size, a * RL.opacity * tla, col); keep(x, y, bw, bh); nNames++; nReg++; if (a > 0.9) nRegFull++;
    if (LOG) LOG.push([`r${l.id}`, size]);
  }
  M.namesShown = nNames; M.regionNames = [nReg, nRegFull];
  if (grid) return drawSelection(w,L,Ri);
  // a month's new regions while playing: an expanding ring in the accent for 1.6 s at the region's middle
  for (let k = flashes.length - 1; k >= 0; k--) {
    const f = flashes[k], u = (performance.now() - f.t0) / 1600; if (u >= 1) { flashes.splice(k, 1); continue; }
    const c = f.c, x = sx((c.box[0] + c.box[2]) / 2), y = sy((c.box[1] + c.box[3]) / 2), r = 10 + 40 * u + Math.max(c.box[2] - c.box[0], c.box[3] - c.box[1]) * cam.k * 0.5;
    ctx.beginPath(); ctx.arc(x, y, r, 0, 6.2832); ctx.lineWidth = 2.5; ctx.strokeStyle = css(T.palette.accent, 1 - u); ctx.stroke();
  }
  if (flashes.length) dirty = true;
  // search results overlay (pins at far/mid zoom, glowing hexagon outlines at near zoom)
  SR.draw(ctx, sx, sy, cam, W, H, w);
  // the cell under the pointer (desktop) or the opened cell: an outline inside the hexagon on a casing (one state
  // language: hovered = a thin outline in the mode's hover colour, selected = a thicker one in its select colour)
  drawSelection(w,L,Ri);
}
function drawSelection(w,L,Ri) {
  const SEL = L.select;
  const mark = (i, colour, lw) => {
    const C = B.cells, point = snap?.active ? snap.point(i) : [C.x[i],C.y[i]];
    if (!point) return;
    const cx = sx(point[0]), cy = sy(point[1]), r = Math.max(2, Ri - lw / 2);
    ctx.beginPath();
    if (snap?.active) ctx.rect(cx-w/2+lw/2,cy-w/2+lw/2,w-lw,w-lw);
    else for (let k = 0; k < 6; k++) { const an = (Math.PI / 180) * (60 * k - 30); const px = cx + r * Math.cos(an), py = cy + r * Math.sin(an); k ? ctx.lineTo(px, py) : ctx.moveTo(px, py); }
    ctx.closePath(); ctx.lineJoin = 'round'; ctx.lineWidth = lw + 2; ctx.strokeStyle = css(SEL.casing, 0.7); ctx.stroke(); ctx.lineWidth = lw; ctx.strokeStyle = colour; ctx.stroke();
  };
  let tipCell = -1;
  if (state.hover && w >= 14 && !book.open) {
    const [mx, my] = toMap(...state.hover), c = cellAt(mx, my);
    if (c >= 0 && !tlGone(c)) {
      mark(c, SEL.hover, 1.6);
      if (c !== bookCell) tipCell = c;
    }
  }
  if (tipCell >= 0 && !gesture) tip.show(tipCell, state.hover[0], state.hover[1]); else tip.hide();
  if (AUD) AUD.hover(!gesture && tipCell >= 0 ? tipCell : -1, tipCell >= 0 ? (TXT?.of(tipCell)?.text || '') : '');
  if (bookCell >= 0) mark(bookCell, SEL.color, Math.max(2, Math.min(3, cam.k * 0.08)));
}
// ---- hover tooltip: text maps show titles; picture maps show a 3x2 contact sheet + top species/titles --------------
const titleKey = () => { const F = B.info?.collections?.[B.collections[0]?.key]?.fields || []; return (F.find(f => f.key === 't') || F.find(f => !f.link) || { key: 't' }).key; };
const TIP_INAT = /^(https?:\/\/inaturalist-open-data\.s3\.amazonaws\.com\/photos\/\d+\/)original(\.[a-zA-Z0-9]+)$/;
const tipUrlCandidates = rec => {
  if (!rec) return [];
  const raw = typeof rec.u === 'string' && /^https?:\/\//.test(rec.u) ? rec.u : typeof rec.url === 'string' && /^https?:\/\//.test(rec.url) ? rec.url : '';
  if (!raw) return [];
  const out = [], add = u => { if (u && !out.includes(u)) out.push(u); };
  const m = raw.match(TIP_INAT); if (m) add(`${m[1]}small${m[2]}`);
  if (location.protocol === 'https:' && raw.startsWith('http://')) add('https://' + raw.slice(7));
  add(raw);
  return out;
};
const tip = (() => {
  const el = $('tip'), SHOW = 4, PIC_SLOTS = 6;
  let cur = -1, timer = 0, recs = null, mons = null, failed = false, sig = '', size = [0, 0], picGen = 0, picUrls = [], picGrid = null, picCell = -1;
  const div = (cls, text) => { const d = document.createElement('div'); d.className = cls; d.textContent = text; return d; };
  const clearPicUrls = () => { for (const u of picUrls) URL.revokeObjectURL(u); picUrls = []; };
  // a slot's picture: shimmer while on its way (the slot has its final size), fade in, or settle into a plain tile
  const picIn = (img, g) => { if (g !== picGen) return; img.parentNode?.classList.remove('wait'); img.parentNode?.classList.add('in'); };
  const picFail = (img, g) => { img.onload = img.onerror = null; img.removeAttribute('src'); if (g !== picGen) return; img.parentNode?.classList.remove('wait'); img.parentNode?.classList.add('fail'); };
  const fillExt = (img, urls, g) => {
    let idx = 0, t = 0;
    const step = () => {
      clearTimeout(t);
      if (g !== picGen || idx >= urls.length) return picFail(img, g);
      img.referrerPolicy = 'no-referrer'; img.decoding = 'async';
      img.onload = () => { clearTimeout(t); img.onload = img.onerror = null; if (img.naturalWidth < 8) { idx++; return step(); } picIn(img, g); };      // a 1-pixel answer is no picture
      img.onerror = () => { idx++; step(); };
      t = setTimeout(() => { idx++; step(); }, 9000);      // a source that never answers
      img.src = urls[idx];
    };
    step();
  };
  async function loadPicSheet(c, gridEl, g) {
    const nb = B;
    try {
      const m = await nb.members(c);
      if (B !== nb || cur !== c || g !== picGen) return;
      const loc = [], ext = [];
      for (let k = 0; k < m.n; k++) (nb.refPlace(m.ref[k]) ? loc : ext).push(k);
      const want = Math.min(PIC_SLOTS, m.n);
      const picked = [...loc.slice(0, want)];
      if (picked.length < want) {
        const stride = Math.max(1, Math.floor(ext.length / Math.max(1, want - picked.length)));
        for (let j = 0; j < ext.length && picked.length < want; j += stride) picked.push(ext[j]);
      }
      gridEl.classList.toggle('single', want === 1);
      gridEl.replaceChildren();
      const slots = picked.map(k => {
        const box = document.createElement('div'); box.className = 'tp-thumb wait';
        const img = document.createElement('img'); img.alt = '';
        box.append(img); gridEl.append(box);
        return { k, ref: m.ref[k], img, local: !!nb.refPlace(m.ref[k]) };
      });
      size = [el.offsetWidth, el.offsetHeight];
      // 1) Local WebP thumbnails immediately in parallel
      for (const s of slots) {
        if (!s.local) continue;
        nb.fetchThumb(s.ref).then(b => {
          if (B !== nb || cur !== c || g !== picGen) return;
          if (!b) return picFail(s.img, g);
          const u = URL.createObjectURL(b); picUrls.push(u);
          s.img.onload = () => picIn(s.img, g); s.img.onerror = () => picFail(s.img, g);
          s.img.src = u;
        }).catch(() => picFail(s.img, g));
      }
      // 2) Fill remaining non-local contact-sheet slots from baked/info/ external URLs
      const needExt = slots.filter(s => !s.local);
      if (needExt.length && nb.info) {
        const r = recs || await nb.cellInfo(c).catch(() => null);
        if (B !== nb || cur !== c || g !== picGen) return;
        for (const s of needExt) {
          const urls = tipUrlCandidates(r?.[s.k]);
          if (urls.length) fillExt(s.img, urls, g); else picFail(s.img, g);
        }
      }
    } catch { for (const b of gridEl.querySelectorAll('.tp-thumb.wait')) { b.classList.remove('wait'); b.classList.add('fail'); } }
  }
  function renderText(c) {
    el.classList.remove('pic-tip');
    const n = asOfCount(c), t = TXT.of(c), cl = B.byId.get(B.cells.cluster[c]), rs = recs && asOfRows(recs, mons);
    const fa = facetOn() ? FC.active : null;
    const bd = breakdownNode(c), s = `T|${B.name}|${c}|${t ? t.text : '?'}|${recs ? recs.length : failed ? 'x' : '-'}|${fa ? FC.version + ':' + facIn(c) : 0}|${SETS?.key}:${SETS?.version}:${!!bd}|${TL ? TL.m + ':' + n + ':' + !!mons + ':' + !!monthsNode(c) : ''}`; if (s === sig) return; sig = s;
    const hits = fa && rs ? rs.filter(r => fa.inRange(r)).length : fa ? facIn(c) : 0;
    const out = [div('tp-t', t ? t.text || 'This cell' : '…'), div('tp-m', [fa ? `${hits === null ? '…' : fmt(hits)} of ${things(n)} in ${fa.text}` : things(n) + asOfText(), [t?.district?.name, cl?.name].filter(Boolean).join(' › ')].filter(Boolean).join(' · '))];
    if (bd) out.push(bd);
    const tm = monthsNode(c); if (tm) out.push(tm);
    if (rs) {
      const k = titleKey(), show = rs.length <= SHOW + 1 ? rs.length : SHOW, ol = document.createElement('ol'); ol.className = 'tp-l';
      const order = fa ? [...rs.filter(r => fa.inRange(r)), ...rs.filter(r => !fa.inRange(r))] : rs;
      for (let i = 0; i < show; i++) { const li = document.createElement('li'); li.textContent = order[i]?.[k] || 'Untitled'; if (fa && !fa.inRange(order[i])) li.className = 'out'; ol.append(li); }
      out.push(ol, div('tp-x', rs.length > show ? `and ${fmt(rs.length - show)} more · click for the list` : 'click for the list'));
    } else out.push(div('tp-x', failed ? 'titles could not be loaded' : 'titles…'));
    el.replaceChildren(...out); el.hidden = false; size = [el.offsetWidth, el.offsetHeight];
    M.tip = { cell: c, text: t?.text ?? null, n, titles: rs ? rs.slice(0, SHOW + 1).map(r => r?.[titleKey()]) : null };
  }
  function renderPic(c) {
    el.classList.add('pic-tip');
    const C = B.cells, n = C.count[c], cl = B.byId.get(C.cluster[c]), fam = cl ? B.famById.get(cl.family) : null;
    const fa = facetOn() ? FC.active : null;
    const bd = breakdownNode(c), s = `P|${B.name}|${c}|${recs ? recs.length : failed ? 'x' : '-'}|${fa ? FC.version + ':' + facIn(c) : 0}|${SETS?.key}:${SETS?.version}:${!!bd}|${state.mode}:${ADD.sel}:${selCount(c)?.[0]}`;
    if (s === sig) return; sig = s;
    const k = titleKey();
    let headTitle = cl?.name || 'This cell';
    let topLabels = [];
    if (recs?.length) {
      const seen = new Set();
      for (const r of recs) {
        const v = (r?.[k] || '').trim();
        if (v && !seen.has(v)) { seen.add(v); topLabels.push(v); if (topLabels.length >= 3) break; }
      }
      if (topLabels.length) headTitle = topLabels[0];
    }
    const sc = state.mode === 1 && B.hasArrivals ? selCount(c) : null;
    const metaParts = [fa ? `${facInText(c)} of ${things(n)} in ${fa.text}` : sc ? `${fmt(sc[0])} of ${things(n)} from ${selName()}` : things(n), [fam?.name, cl?.name].filter(Boolean).join(' › ')].filter(Boolean);
    if (picCell !== c || !picGrid) {
      clearPicUrls(); picGen++; picCell = c;
      picGrid = document.createElement('div'); picGrid.className = 'tp-grid';
      const slotsN = Math.min(PIC_SLOTS, Math.max(1, n));
      if (slotsN === 1) picGrid.classList.add('single');
      for (let i = 0; i < slotsN; i++) { const b = document.createElement('div'); b.className = 'tp-thumb wait'; picGrid.append(b); }
      const g = picGen;
      setTimeout(() => { if (cur === c && g === picGen) loadPicSheet(c, picGrid, g); }, B.cellInfoCached(c) ? 0 : 110);
    }
    const out = [div('tp-t', headTitle), div('tp-m', metaParts.join(' · ')), picGrid];
    if (topLabels.length > 1) out.push(div('tp-taxa', topLabels.slice(1).join(' · ')));
    if (bd) out.push(bd);
    out.push(div('tp-x', `click to browse all ${things(n)}`));
    el.replaceChildren(...out); el.hidden = false; size = [el.offsetWidth, el.offsetHeight];
    M.tip = { cell: c, kind: 'pic', titles: topLabels };
  }
  function fetchFor(c) {
    const nb = B;
    if (!nb.info) return;
    Promise.all([nb.cellInfo(c), TL ? memberMonths(nb, c).catch(() => null) : null]).then(([r, mo]) => { if (B !== nb || cur !== c) return; recs = r || []; mons = mo; dirty = true; }).catch(() => { if (B === nb && cur === c) { failed = true; dirty = true; } });
  }
  return {
    show(c, x, y) {
      if (c !== cur) {
        cur = c; recs = null; mons = null; failed = false; clearTimeout(timer);
        if (B.info) { if (B.cellInfoCached(c)) fetchFor(c); else timer = setTimeout(() => { if (cur === c) fetchFor(c); }, 120); }
      }
      if (TXT) renderText(c); else renderPic(c);
      const [w, h] = size, px = x + 16 + w > W - 8 ? Math.max(8, x - 14 - w) : x + 16, py = y + 18 + h > H - 8 ? Math.max(topBar() + 4, y - 12 - h) : y + 18;
      el.style.transform = `translate(${Math.round(px)}px, ${Math.round(py)}px)`;
    },
    hide() { if (cur < 0) return; cur = -1; picCell = -1; picGrid = null; sig = ''; recs = null; picGen++; clearPicUrls(); clearTimeout(timer); el.hidden = true; M.tip = null; },
  };
})();
function roundRect(x, y, w, h, r) { ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }

// ---- heads-up display: what the view is centred on, and the zoom ladder -------------------------------------------
let hudKey = '';
function hud(v, w) {
  if (hudHeld) return;      // the old map's display stays while its picture is held
  const R2 = rungs();
  const c = snap?.active ? (w > rungW(R2[0])*1.04 ? snap.centerCell() : -1) : G.nearCell(cam.cx, cam.cy, 5);
  let cl = c >= 0 ? B.byId.get(B.cells.cluster[c]) : null;
  if (!cl && !snap?.active) { const id = G.clusterAt(cam.cx, cam.cy); if (id >= 0) cl = B.byId.get(id) || null; }      // baked locate index
  if (!cl && !snap?.active) { let bd = Infinity; for (const k of B.clusters) { const x = k.label?.[0] ?? (k.box[0] + k.box[2]) / 2, y = k.label?.[1] ?? (k.box[1] + k.box[3]) / 2, d = (x - cam.cx) ** 2 + (y - cam.cy) ** 2; if (d < bd) { bd = d; cl = k; } } if (bd * cam.k * cam.k > (Math.min(W, H) * 0.6) ** 2) cl = null; }
  if (cl && B.record && !cl.rec) B.record(cl.id).then(() => { hudKey = ''; dirty = true; }).catch(() => {});
  let f = cl ? B.famById.get(cl.family) : null;
  let zoomedOut = w < 2.2 && !cl;
  // ladder position: interpolate log hexagon width between rungs
  const ws = R2.map(rungW), lw = Math.log(w); let pos = 0;
  for (let i = 0; i < ws.length - 1; i++) { const a = Math.log(ws[i]), b = Math.log(ws[i + 1]); if (lw >= a) pos = i + Math.min(1, (lw - a) / Math.max(1e-6, b - a)); }
  const cellN = c >= 0 && w >= 30 ? B.cells.count[c] : 0;      // the cell aimed at, once cells are visible
  // a text map: the district once district names show, the cell's own text once cells carry text
  const TX = B.text, zNow = Math.log2(cam.k), ct = TX && c >= 0 && zNow >= TX.zDistrict ? TXT.of(c) : null;
  const dis = ct?.district || null, cellOn = !!TX && c >= 0 && zNow >= TX.zCell;
  const here = TX ? (zNow >= TX.zCell ? 4 : zNow >= TX.zDistrict ? 3 : w <= ws[0] * 1.03 ? 0 : Math.min(2, Math.round(pos))) : Math.round(pos);
  const fa = facetOn() && !snap?.active ? FC.active : null, asOf = (n, id, kind) => (TL ? TL.worksOf(id, kind) ?? n : n), inr = (n, x, rough = fa?.estimated) => (fa ? `${rough ? 'about ' : ''}${fmt(x)} of ${fmt(n)} ${nouns()} in range` : `${about(n)} ${nouns()}`);
  // facets counted together: the map's total is exact; a family's is summed from coarse hexagons (about); a region's is exact once its cells are in
  // a text map's whole-map view with a filter on: the trail speaks for the whole map (its exact total), not for the region under the centre
  if (TX && fa && here === 0) { cl = null; f = null; zoomedOut = true; }
  const cluIn = cl && fa ? clusterIn(cl) : null, famRough = fa ? fa.estimated || !!fa.regionsApprox : false, cellIn = fa && c >= 0 ? facIn(c) : null;
  const key = `${snap?.active}:${state.mode}:${ADD.sel}|${f?.id}|${cl?.id}|${pos.toFixed(2)}|${cellN}|${zoomedOut}|${fa ? `${FC.version}:${cluIn}:${cellIn}` : 0}` + (TX ? `|${dis?.id}|${cellOn ? c : ''}|${ct ? ct.text : ''}|${here}` : '');
  M.hud = { family: f?.name, cluster: cl?.name, pos: +pos.toFixed(2), here, district: dis?.name ?? null, cell: cellOn ? ct?.text ?? null : null };
  document.body.classList.toggle('deep-3', !!dis && !cellOn); document.body.classList.toggle('deep-4', cellOn && !!ct);      // phones show the deepest name only
  document.body.classList.toggle('trail-wins', !!cl && w >= rungW(RUNGS[2]) * 0.9);      // phones: title at world/families, trail inside a region
  if (key === hudKey) return; hudKey = key;
  $('h-fam').textContent = f ? f.name : (zoomedOut ? 'The whole map' : 'Open sea'); $('h-fam').dataset.fit = f ? `f${f.id}` : 'home';
  $('h-fam-n').textContent = TX && (dis || cellOn) ? '' : f ? `${many(f.n_clusters, 'region')} · ${inr(asOf(f.n, f.id, "families"), fa?.byFamily.get(f.id) || 0, famRough)}` : zoomedOut ? `${fmt(B.clusters.length)} regions · ${inr(TL ? TL.total() : B.manifest.n_rows, fa?.total || 0)}${TL ? ` · as of ${TL.months[TL.m].label}` : ''}` : 'no region here · click for the whole map';
  $('h-sep').style.visibility = cl ? 'visible' : 'hidden';
  $('h-clu').textContent = cl ? cl.name : ''; $('h-clu').classList.toggle('weak', !!cl && (cl.rec || cl.weak === undefined ? (cl.name_overlap ?? 1) < 0.5 : cl.weak)); $('h-clu').dataset.fit = cl ? `c${cl.id}` : '';
  $('h-clu-n').textContent = !cl ? '' : TX ? (dis || cellOn ? '' : `${many(cl.n_cells, 'cell')} · ${inr(asOf(cl.n, cl.id, "clusters"), cluIn ?? (fa?.byCluster.get(cl.id) || 0), fa ? fa.estimated || cluIn === null : false)}`)
    : cellN ? `this cell: ${fa ? `${facInText(c)} of ${things(cellN)} in range` : things(cellN)} · ${phone ? 'tap' : 'click'} to inspect` : `${many(cl.n_cells, 'cell')} · ${inr(cl.n, cluIn ?? (fa?.byCluster.get(cl.id) || 0), fa ? fa.estimated || cluIn === null : false)}`;
  // Light the additions: the region's items from the selected collections (its record's collection mix), the same selection
  // the family's total follows the selected collections as the region's does (the sum of its regions' collection mixes)
  if (!snap?.active && f && !TX && state.mode === 1 && B.hasArrivals && $('h-fam-n').textContent) { const k = B.clusters.filter(c2 => c2.family === f.id).map(c2 => c2.id).reduce((a2, id) => { const m = B.byId.get(id)?.collection_mix;      // by the regions' own family (families.json lists only base regions)
 return a2 + (m ? selectedColls().reduce((a3, c2) => a3 + (m[c2.key] || 0), 0) : 0); }, 0); $('h-fam-n').textContent += ` · ${fmt(k)} from ${selName()}`; M.famSel = k; }
  if (!snap?.active && cl && !TX && !cellN && state.mode === 1 && B.hasArrivals && cl.collection_mix) { const k = selectedColls().reduce((a2, c2) => a2 + (cl.collection_mix[c2.key] || 0), 0); $('h-clu-n').textContent += ` · ${fmt(k)} from ${selName()}`; }
  // text maps: › district, then › the cell's text
  const showDis = !!dis, showCel = cellOn && !!ct; hudCell = showCel ? c : -1;
  $('h-sep2').hidden = $('h-dis-part').hidden = !showDis; $('h-sep3').hidden = $('h-cel-part').hidden = !showCel;
  if (showDis) { $('h-dis').textContent = dis.name; $('h-dis').dataset.fit = `d${dis.id}`; $('h-dis-n').textContent = showCel ? '' : `${many(dis.n_cells, 'cell')} · ${things(dis.n)}`; }
  if (showCel) { $('h-cel').textContent = ct.text || 'this cell'; $('h-cel-n').textContent = fa ? `${facInText(c)} of ${things(B.cells.count[c])} in range` : things(B.cells.count[c]); }
  // ladder
  const els = $('ladder').children, last = R2.length - 1;
  for (let i = 0; i < R2.length; i++) {
    const el = els[i]; if (!el) continue; el.classList.toggle('here', here === i); el.classList.toggle('past', i < here);
  }
  $('ladder-mark').style.setProperty('--p', (Math.min(last, pos) / last).toFixed(4));
  const next = Math.min(last, Math.floor(pos + 0.5) + 1);
  $('ladder-next').textContent = TX ? (here >= last ? `Deepest zoom: ${phone ? 'tap' : 'click'} a cell to list its ${nouns()}.` : `Next: ${R2[Math.min(last, here + 1)].says}`)
    : here >= last ? `Deepest zoom: ${phone ? 'tap' : 'click'} a cell to inspect it${cellN ? ` (${things(cellN)})` : ''}.` : `Next: ${R2[next].says}`;
}
let hudCell = -1;
$('hud').addEventListener('click', e => {
  const fit = e.target.closest('[data-fit]')?.dataset.fit; if (!fit) return;
  if (fit === 'cell') { if (hudCell >= 0) openList(hudCell); }
  else if (fit[0] === 'd') { const d = B.text?.districts?.[+fit.slice(1)]; if (d) flyTo(districtView(d)); }
  else if (fit === 'home') flyTo(homeView());
  else if (fit[0] === 'f') { const f = B.famById.get(+fit.slice(1)); if (f) flyTo(fitBox(familyBox(f))); }
  else if (fit[0] === 'c') { const cl = B.byId.get(+fit.slice(1)); if (cl) flyTo(fitBox(regionBox(cl), 1.4)); }
});
function buildLadder() {
  const el = $('ladder'); el.replaceChildren();
  const R2 = rungs();
  R2.forEach((r, i) => {
    const b = document.createElement('button'); b.className = 'rung'; b.innerHTML = `<span class="d"></span><span class="l">${r.label}</span>`; b.title = r.says;
    b.onclick = () => {
      const k = i === 0 ? homeView().k : rungW(r) / SQ3; flyTo(i === 0 ? homeView() : { cx: cam.cx, cy: cam.cy, k });
    };
    el.append(b);
  });
}

const cssVar = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
// ---- controls ---------------------------------------------------------------------------------------------------------------
function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove('show'), 2800); }
/** the options panel: open by default on desktop, closed on phones; the choice is remembered (local storage) */
const PANEL_KEY = 'hexmap.panel';
function applyPanel() {
  snap?.resize();
  document.body.classList.toggle('panel-closed', !state.panel); $('panel-btn').setAttribute('aria-expanded', state.panel);
  dirty = true;
}
{ const saved = (() => { try { return localStorage.getItem(PANEL_KEY); } catch { return null; } })();
  state.panel = saved === null ? !narrow() : saved === '1'; applyPanel(); }
$('panel-btn').addEventListener('click', () => {
  if (!state.panel) FC?.prepare?.().catch(() => {});      // opening the options: the filter data starts loading if it has not
  state.panel = !state.panel; applyPanel(); try { localStorage.setItem(PANEL_KEY, state.panel ? '1' : '0'); } catch {}
});
function applyGuide() { snap?.resize(); $('ladder-box').hidden = !state.guide; dirty = true; }
$('zoomguide').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { state.guide = b.dataset.zg === '1'; applyGuide(); sync(); changed(); } });
$('home').addEventListener('click', () => flyTo(homeView()));
$('copy')?.addEventListener('click', () => {
  clearTimeout(hashTimer); hashNow(); const url = location.href; let ok = false;
  try { if (navigator.clipboard && isSecureContext) { navigator.clipboard.writeText(url); ok = true; } } catch {}
  if (!ok) { const ta = document.createElement('textarea'); ta.value = url; document.body.append(ta); ta.select(); try { ok = document.execCommand('copy'); } catch {} ta.remove(); }
  toast(ok ? 'Link copied' : url);
});
$('appearance').addEventListener('click', e => { const b = e.target.closest('button'); if (b) APP.set(b.dataset.ap); });
APP.onPref = () => { sync(); };
APP.onChange = () => {
  // with tuned far tiles the other mode's pyramid has to arrive: the current picture is held over the map until it has
  // (at most 4 s) and then fades, instead of a moment of empty water
  if (FAR?.tuned && cam.k * SQ3 < 6) { frameNow(); holdPicture(); const t0 = performance.now(), wait = () => (M.idle() || performance.now() - t0 > 4000 ? releasePicture() : setTimeout(wait, 50)); setTimeout(wait, 80); }
  FAR?.setMode(APP.mode);
  TH = null; TXT?.resetLayouts(); if (B) { buildLegend(); buildLadder(); syncFacets(); } picker.refresh(); hudKey = ''; dirty = true; M.modeChangedAt = performance.now(); };
$('show').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; state.mode = +b.dataset.mode; sync(); changed(); book.refreshLit(); });
function sync() {
  for (const b of $('show').querySelectorAll('button')) b.classList.toggle('on', +b.dataset.mode === state.mode);
  for (const b of $('previews').querySelectorAll('button')) b.classList.toggle('on', (b.dataset.pv === '1') === state.previews);
  for (const b of $('zoomguide').querySelectorAll('button')) b.classList.toggle('on', (b.dataset.zg === '1') === state.guide);
  for (const b of $('appearance').querySelectorAll('button')) { const on = b.dataset.ap === APP.pref; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); }
}
/** "Colour by": the sets the bundle offers (design.sets). None by default, or the map's own default (config.js maps[].colourBy);
 *  outlines by default when one is chosen, the value-suppressed fill a toggle (both can be on); a legend whose rows isolate
 *  their group on hover, and lock it on a tap or click (several can be locked). */
/** When a category facet is currently the colored set, keep its selected filter values isolated in their group colors. */
function syncFilterIso() {
  if (!SETS) return;
  const fx = SETS.key && FC?.list.find(f => f.key === SETS.key && f.kind === 'category');
  const sel = fx && FC.sel.get(fx.key)?.set;
  if (sel?.size && SETS.ix?.columns) {
    const gs = [...sel].map(i => SETS.ix.columns[i]).filter(g => g >= 0);
    SETS.filter = gs.length ? new Set(gs) : null;
  } else SETS.filter = null;
  SETS.setIso();
}
async function chooseSet(key, lock = null) {
  if (!SETS) return;
  if (key && !SETS.available().some(s => s.key === key)) key = null;
  await SETS.choose(key).catch(e => { toast('Could not load the set: ' + e.message); });
  if (lock && SETS.key) SETS.lock = new Set(lock.filter(g => g >= 0 && g < SETS.set.groups.length));
  syncFilterIso();
  setUniKey = null; buildSets(); changed();
}
M.chooseSet = chooseSet;
/** Colour by a set is a switch on the field it groups by: "Colour" in the header of the collection list (a set of
 *  collections) or of the filter on the same field (a facet's set). The set's options and legend sit under that field.
 *  Where the field already lists its values (the collections, a category filter), those rows carry the colours and
 *  isolate on hover, and no second list is shown; a range filter (years) gets the legend under its histogram. */
const SET_UI = $('set-ui');      // kept by reference: it moves into a filter's box, which buildFacets rebuilds
function buildSets() {
  for (const b of document.querySelectorAll('.col-btn')) b.remove();
  const ui = SET_UI, list = SETS?.available() || [];
  for (const st of list) {
    const head = st.kind === 'collection' ? document.querySelector('#g-show .colls-head') : document.querySelector(`.facet[data-key="${st.key}"] .fx-head, .facet[data-key="${st.key}"] > .label`);
    if (!head || (st.kind === 'collection' && $('g-show').hidden)) continue;
    const b = document.createElement('button'); b.className = 'col-btn small'; b.dataset.key = st.key; const on = SETS.key === st.key;
    b.textContent = on ? 'Colored' : 'Color'; b.setAttribute('aria-pressed', on); b.classList.toggle('on', on);
    b.title = on ? `Stop coloring by ${st.label.toLowerCase()}` : `Color the map by ${st.label.toLowerCase()}`;
    b.onclick = () => chooseSet(on ? null : st.key);
    if (head.classList.contains('label')) { const w = document.createElement('div'); w.className = 'fx-head'; head.replaceWith(w); w.append(head, b); } else head.append(b);
  }
  const box = !SETS?.key ? null : TL && SETS.key === TL.set.key ? TL.bar.querySelector('.tb-setui') : SETS.set.kind === 'collection' ? $('g-show') : document.querySelector(`.facet[data-key="${SETS.key}"]`);
  if (box) box.append(ui); else $('controls').insertBefore(ui, $('g-appearance'));
  ui.hidden = !box; $('set-line').checked = state.setLine; $('set-fill').checked = state.setFill;
  buildSetLegend();
}
function buildSetLegend() {
  const ul = $('set-legend'), S = SETS?.set; decorateRows(); syncTimeColours(); if (!S || !SETS.key) { ul.replaceChildren(); delete ul.dataset.sig; ul.hidden = true; $('set-note').textContent = ''; return; }
  const mode = theme().mode, p = SETS.palette(mode, theme().sets.grounds); if (!p) return;
  const fx = FC?.list.find(f => f.key === SETS.key);
  ul.hidden = S.kind === 'collection' || fx?.kind === 'category';      // those rows carry the colours themselves (a timeline's months: the time bar's steps)
  const gm = SETS.groundMask(), iso = SETS.iso, sig = `${B?.name}|${SETS.key}|${mode}`;
  if (ul.dataset.sig !== sig || ul.children.length !== S.groups.length) {
    ul.dataset.sig = sig;
    ul.replaceChildren(...S.groups.map((gr, i) => {
      const li = document.createElement('li'); li.className = 'sl-row'; li.dataset.g = i; li.tabIndex = 0; li.setAttribute('role', 'button');
      const ground = (gm >> i) & 1;
      li.innerHTML = `<span class="sw" style="background:${ground ? 'transparent' : p.hex[i]}"></span><span class="nm"></span><span class="pc">${(100 * gr.n / Math.max(1, S.n_items)).toFixed(gr.n / S.n_items < 0.1 ? 1 : 0)}%</span>`;
      li.querySelector('.nm').textContent = gr.label + (ground ? ' (base)' : ''); li.title = `${gr.label}: ${things(gr.n)}${ground ? ' · base collection (uncolored background)' : ''} · hover to isolate, click to pin`;
      return li;
    }));
  }
  for (const li of ul.children) {
    const i = +li.dataset.g, locked = SETS.lock.has(i);
    li.classList.toggle('locked', locked);
    li.classList.toggle('out', !!iso && !iso.has(i));
    li.setAttribute('aria-pressed', locked);
  }
  const noteParts = [SETS.lock.size ? 'Click a pinned group again, or press Esc, to clear.' : 'Hover a group to isolate it; click to pin.'];
  if (S.no_group?.n) noteParts.push(`${things(S.no_group.n)} have no ${S.label.toLowerCase()}.`);
  $('set-note').textContent = noteParts.join(' ');
}
{ const ul = $('set-legend');
  const gOf = e => { const li = e.target.closest('.sl-row'); return li ? +li.dataset.g : null; };
  ul.addEventListener('pointerover', e => { if (e.pointerType !== 'mouse') return; const g = gOf(e); if (g === null || !SETS) return; SETS.hover = [g]; SETS.setIso(); });
  ul.addEventListener('pointerleave', () => { if (!SETS?.hover) return; SETS.hover = null; SETS.setIso(); });
  ul.addEventListener('click', e => { const g = gOf(e); if (g === null || !SETS) return; if (SETS.lock.has(g)) SETS.lock.delete(g); else SETS.lock.add(g); SETS.hover = null; SETS.setIso(); buildSetLegend(); changed(); });
  ul.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.target.closest('.sl-row')?.click(); } });
  ul.addEventListener('focusin', e => { const g = gOf(e); if (g === null || !SETS) return; SETS.hover = [g]; SETS.setIso(); });
  ul.addEventListener('focusout', () => { if (SETS) { SETS.hover = null; SETS.setIso(); } });
  addEventListener('keydown', e => { if (e.key === 'Escape' && SETS?.lock.size && !book.open && !list.open && !picker.open) { SETS.lock.clear(); SETS.setIso(); buildSetLegend(); changed(); } });
  $('set-line').addEventListener('change', e => { state.setLine = e.target.checked; saveSetPref(); changed(); });
  $('set-fill').addEventListener('change', e => { state.setFill = e.target.checked; saveSetPref(); setUniKey = null; changed(); });
  for (const b of document.querySelectorAll('.set-opts .info')) b.addEventListener('click', e => {
    e.stopPropagation(); const pop = $(b.getAttribute('aria-controls')), open = pop.hidden;
    for (const o of document.querySelectorAll('.set-opts .info')) { o.setAttribute('aria-expanded', 'false'); $(o.getAttribute('aria-controls')).hidden = true; }
    pop.hidden = !open; b.setAttribute('aria-expanded', open);
  });
  const closeInfo = () => { for (const o of document.querySelectorAll('.set-opts .info[aria-expanded="true"]')) { o.setAttribute('aria-expanded', 'false'); $(o.getAttribute('aria-controls')).hidden = true; } };
  addEventListener('pointerdown', e => { if (!e.target.closest?.('.set-opts .opt')) closeInfo(); });
  addEventListener('keydown', e => { if (e.key === 'Escape') closeInfo(); }); }
/** the rows that list a coloured field's values take its colours: the collection list (each collection's group) and a
 *  category filter's values (the group each value is counted in); hovering a row isolates its group, its swatch keeps it */
function decorateRows() {
  const S = SETS?.set, ix = SETS?.ix, p = S && ix ? SETS.palette(theme().mode, theme().sets.grounds) : null, gm = SETS?.groundMask() || 0;
  const paint = (el, g) => {
    const host = el.querySelector('label') || el; let sw = host.querySelector('.sw-set'); const col = p && g >= 0 && !(gm >> g & 1) ? p.hex[g] : null;
    if (!col) { sw?.remove(); delete el.dataset.g; el.classList.remove('locked', 'out'); return; }
    if (!sw) { sw = document.createElement('span'); sw.className = 'sw-set'; sw.setAttribute('role', 'button'); sw.title = 'Pin this group (click again to clear)'; host.prepend(sw); }
    sw.style.background = col; el.dataset.g = g; el.classList.toggle('locked', SETS.lock.has(g)); el.classList.toggle('out', !!SETS.iso && !SETS.iso.has(g));
  };
  for (const li of document.querySelectorAll('#colls li')) { const c = B?.collections.find(x => x.key === li.dataset.key); paint(li, S?.kind === 'collection' && c ? ix?.columns?.[c.id] ?? -1 : -1); }
  for (const box of document.querySelectorAll('.facet.category')) {
    const on = S && box.dataset.key === SETS.key;
    box.querySelectorAll('.fx-val').forEach((bt, i) => paint(bt, on ? ix?.columns?.[i] ?? -1 : -1));
  }
}
{ // hover and keep from the rows that carry colours (collections, category values)
  const ctl = $('controls'), gOf = e => { const r = e.target.closest('[data-g]'); return r && (r.closest('#colls') || r.closest('.fx-vals')) ? +r.dataset.g : null; };
  ctl.addEventListener('pointerover', e => {
    if (e.pointerType !== 'mouse' || !SETS?.key || e.target.closest('#set-legend')) return;
    const g = e.target.closest('#colls') || e.target.closest('.fx-vals') ? gOf(e) : null;
    const h = g === null ? null : [g];
    if (String(h) === String(SETS.hover)) return;
    SETS.hover = h; SETS.setIso(); decorateRows();
  });
  ctl.addEventListener('pointerleave', () => { if (SETS?.hover) { SETS.hover = null; SETS.setIso(); decorateRows(); } });
  ctl.addEventListener('click', e => { if (!e.target.classList.contains('sw-set') || !SETS?.key) return; e.preventDefault(); e.stopPropagation(); const row = e.target.closest('[data-g]'); if (!row) return; const g = +row.dataset.g; if (SETS.lock.has(g)) SETS.lock.delete(g); else SETS.lock.add(g); SETS.setIso(); decorateRows(); changed(); }, true);
}
/** the hover card's breakdown of a cell by the set coloured by: the largest groups with their shares */
function breakdownNode(c) {
  const bd = SETS?.key ? SETS.breakdown(c) : null; if (!bd) return null;
  const p = SETS.palette(theme().mode, theme().sets.grounds), box = document.createElement('div'); box.className = 'tp-set';
  const head = document.createElement('div'); head.className = 'tp-sh'; head.textContent = SETS.set.label; box.append(head);
  for (const o of bd.slice(0, 5)) {
    const r = document.createElement('div'); r.className = 'tp-sr' + (SETS.iso && !SETS.iso.has(o.g) ? ' out' : '');
    r.innerHTML = `<span class="sw" style="background:${o.g >= 0 && !(SETS.groundMask() >> o.g & 1) ? p.hex[o.g] : 'transparent'}"></span><span class="nm"></span><span class="bar"><i style="width:${(100 * o.share).toFixed(1)}%"></i></span><span class="pc">${(100 * o.share).toFixed(o.share < 0.1 ? 1 : 0)}%</span>`;
    r.querySelector('.nm').textContent = o.label; box.append(r);
  }
  if (bd.length > 5) { const m = document.createElement('div'); m.className = 'tp-sm'; m.textContent = `and ${bd.length - 5} more`; box.append(m); }
  return box;
}
/** a collection's colour: only while the map is coloured by collection, then the set palette's colour of its group */
function collColour(id) {
  if (!SETS || SETS.key !== 'collection' || !SETS.ix || id === undefined || id === null) return null;
  const g = SETS.ix.columns?.[id]; if (!(g >= 0) || (SETS.groundMask() >> g) & 1) return null;
  return SETS.palette(theme().mode, theme().sets.grounds)?.hex[g] || null;
}
/** A timeline map's extras on the time bar. "Colour by month": the timeline set coloured (the ordered palette), its steps
 *  then carry the month colours and are the legend: hovering a step isolates its month, Shift and drag across steps keeps
 *  a range; its outlines / fill switches open above the bar. "What arrived": for the current month, the places where most
 *  new works landed (the bake's find table) and the regions it created, each a button that flies there. While playing, a
 *  month's new regions get a brief ring. */
function buildTimeExtras() {
  if (!TL) return; const bar = TL.bar;
  const tools = document.createElement('div'); tools.className = 'tb-tools';
  tools.innerHTML = `<button class="tb-col" aria-pressed="false" title="Color the map by the month its works arrived">Color by month</button><button class="tb-what" aria-expanded="false" title="Where this month's works landed, and the regions it made">What arrived</button>`;
  const setui = document.createElement('div'); setui.className = 'tb-pop tb-setui'; setui.hidden = true;
  const what = document.createElement('div'); what.className = 'tb-pop tb-whatpanel'; what.hidden = true;
  bar.append(tools, setui, what);
  tools.querySelector('.tb-col').onclick = () => chooseSet(SETS?.key === TL.set.key ? null : TL.set.key);
  tools.querySelector('.tb-what').onclick = e => { what.hidden = !what.hidden; e.currentTarget.setAttribute('aria-expanded', !what.hidden); fillWhat(); };
  const track = bar.querySelector('.tb-track'), gOf = e => { const st = e.target.closest('.tb-step'); return st ? +st.dataset.i : null; };
  let brush = null;
  track.addEventListener('pointerover', e => { if (e.pointerType !== 'mouse' || SETS?.key !== TL.set.key || brush) return; const g = gOf(e); if (g === null) return; SETS.hover = [g]; SETS.setIso(); });
  track.addEventListener('pointerleave', () => { if (SETS?.hover && SETS.key === TL.set.key) { SETS.hover = null; SETS.setIso(); } });
  track.addEventListener('pointerdown', e => { if (!e.shiftKey || SETS?.key !== TL.set.key) return; e.stopImmediatePropagation(); brush = gOf(e); }, true);
  track.addEventListener('pointermove', e => { if (brush === null) return; e.stopImmediatePropagation(); const g = gOf(e); if (g === null) return; const a = Math.min(brush, g), b = Math.max(brush, g); SETS.lock = new Set(Array.from({ length: b - a + 1 }, (_, k) => a + k)); SETS.hover = null; SETS.setIso(); }, true);
  addEventListener('pointerup', () => { if (brush !== null) { brush = null; changed(); } });
  // touch has no hover: with the months coloured, a tap on a step goes to that month and keeps it isolated (the step marked
  // kept); a second tap on the kept step lets go. Mouse keeps hover-to-isolate and Shift-drag.
  let touchTap = false; track.addEventListener('pointerdown', e => { touchTap = e.pointerType !== 'mouse'; }, true);
  track.addEventListener('click', e => {
    if (!touchTap || SETS?.key !== TL.set.key) return; const g = gOf(e); if (g === null) return;
    SETS.lock = SETS.lock.size === 1 && SETS.lock.has(g) ? new Set() : new Set([g]); SETS.hover = null; SETS.setIso(); changed();
  });
  const prevStep = TL.onStep;
  TL.onStep = m => { prevStep(m); fillWhat(); if (TL.playing) for (const c of B.clusters) if (TL.clusterBorn(c) === m) flashes.push({ c, t0: performance.now() }); };
  const note = document.createElement('div'); note.className = 'tb-note'; note.hidden = true; note.setAttribute('role', 'status');
  note.innerHTML = '<span></span> <button class="small tb-clearyear">Clear year filter</button>';
  bar.querySelector('.tb-read').after(note);
  note.querySelector('.tb-clearyear').onclick = () => document.querySelector('.facet[data-key="year"] .fx-clear')?.click();
  fillWhat(); syncTimeColours();
}
/** the time bar's note on how the filters meet the months: the time bar says what exists (as of its month); a filter which
 *  of that is lit. Arrivals in 2026 are works published in 2025 or later (all of a sample of 296 had year 2026), so a Year
 *  filter that leaves out its last bin lights no arrivals: say so, and offer to clear it. Filter counts are for all
 *  months (the joint table has no month), so before the last month they are said to be "as of" the latest month. */
let tlNoteKey = '';
function syncTimeNote() {
  if (!TL) return; const note = TL.bar.querySelector('.tb-note'); if (!note) return;
  const yf = FC?.list?.find(f => f.key === 'year'), ys = yf && FC.sel?.get('year'), lights = !TL.coloured && !TL.quiet;
  const noArr = lights && TL.m >= 1 && ys && ys.z !== undefined && ys.z < yf.nb - 1;
  const asOf = !noArr && facetOn() && TL.m < TL.last;
  const k = `${noArr}|${asOf}|${TL.m}`; if (k === tlNoteKey) return; tlNoteKey = k;
  note.hidden = !noArr && !asOf; note.querySelector('.tb-clearyear').hidden = !noArr;
  note.querySelector('span').textContent = noArr ? `No arrivals match the Year filter: 2026 additions are in “${yf.labels[yf.nb - 1]}”.`
    : asOf ? `Filter counts span through ${TL.months[TL.last].label}; the map shows works through ${TL.months[TL.m].label}.` : '';
  M.timeNote = note.hidden ? null : note.querySelector('span').textContent;
}
function syncTimeColours() {
  if (!TL) return; const on = SETS?.key === TL.set.key; TL.coloured = on; const p = on ? SETS.palette(theme().mode, theme().sets.grounds) : null, gm = on ? SETS.groundMask() : 0;
  const b = TL.bar.querySelector('.tb-col'); b.classList.toggle('on', on); b.setAttribute('aria-pressed', on);
  TL.bar.querySelector('.tb-setui').hidden = !on; TL.bar.classList.toggle('coloured', on);
  for (const st of TL.bar.querySelectorAll('.tb-step')) { const g = +st.dataset.i, col = on && !(gm >> g & 1) ? p.hex[g] : ''; st.querySelector('i').style.background = col; st.classList.toggle('out', on && !!SETS.iso && !SETS.iso.has(g)); st.classList.toggle('kept', on && SETS.lock.has(g)); }
}
const flashes = [];
function fillWhat() {
  const el = TL?.bar.querySelector('.tb-whatpanel'); if (!el || el.hidden) return;
  const M = TL.months[TL.m], fly = (c, k) => { const b = document.createElement('button'); b.className = 'tw-row'; b.innerHTML = `<span class="nm"></span><span class="n">${fmt(k)}</span>`; b.querySelector('.nm').textContent = c.name; b.onclick = () => flyTo(fitBox(c.box, 1.6)); return b; };
  const head = document.createElement('div'); head.className = 'tw-h'; head.textContent = TL.m === 0 ? `${M.label}: base map` : `Arrived in ${M.label} · ${things(M.added)}`;
  const out = [head];
  if (TL.m > 0) {
    const mi = TL.monthInfo();      // timeline.json: the regions holding most of the month's works, the regions it made
    const top = mi?.top_regions ? mi.top_regions.slice(0, 8).map(r => [B.byId.get(r.id), r.works]).filter(([c]) => c)
      : (B.find?.[M.key] || []).slice(0, 8).map(([id, f]) => [B.byId.get(id), Math.round(f * M.added)]).filter(([c]) => c);
    const born = mi?.regions_born ? mi.regions_born.map(r => Object.assign(Object.create(B.byId.get(r.id) || {}), { n: r.works_this_month ?? r.works })).filter(c => c.box).sort((a, b) => b.n - a.n).slice(0, 8)
      : B.clusters.filter(c => TL.clusterBorn(c) === TL.m).sort((a, b) => b.n - a.n).slice(0, 8);
    if (top.length) { const h = document.createElement('div'); h.className = 'tw-s'; h.textContent = 'Where most landed'; out.push(h, ...top.map(([c, k]) => fly(c, k))); }
    // the month's emerging topics as the build reported them: a topic matched to regions flies there, one with no place is
    // listed as text, so the month's story is not lost
    const topics = mi?.topics || [];
    if (topics.length) { const h = document.createElement('div'); h.className = 'tw-s'; h.textContent = 'Emerging topics'; out.push(h);
      for (const t of topics.slice(0, 6)) { const r0 = t.regions?.[0], c = r0 && B.byId.get(r0.id);
        if (c) { const b = fly(c, r0.works); b.querySelector('.nm').textContent = t.topic; b.title = c.name; out.push(b); }
        else { const d = document.createElement('div'); d.className = 'tw-row tw-text'; d.textContent = t.topic; d.title = 'No region is named for this topic yet'; out.push(d); } } }
    if (born.length) { const h = document.createElement('div'); h.className = 'tw-s'; h.textContent = `New regions (${mi?.regions_born?.length ?? B.clusters.filter(c => TL.clusterBorn(c) === TL.m).length})`; out.push(h, ...born.map(c => fly(c, c.n))); }
  }
  el.replaceChildren(...out);
}
/** the hover card's works by month for cell c (a timeline map): the base, then a bar per month, the current one marked */
/** cell c's loaded block and index in it (for the timeline's per-cell data), or null */
function tlAt(c) {
  if (!TL || c < 0 || !B.cells.have[c]) return null;
  const C = B.cells, BS = B.baked.block, b = G.byKey.get(`${Math.floor(C.q[c] / BS)}_${Math.floor(C.r[c] / BS)}`); if (!b || b.state !== 'ready') return null;
  const l = b.local[(C.r[c] - b.br * BS) * BS + (C.q[c] - b.bq * BS)]; return l ? [b, l - 1] : null;
}
/** a timeline map before its last month: cell c holds no work yet (it is not drawn, so it cannot be hovered or opened) */
const tlGone = c => { const a = TL && TL.m < TL.months.length - 1 ? tlAt(c) : null; return !!a && TL.hidden(...a); };
/** cell c's works as of the current month (all of them on other maps and in the last month) */
const asOfCount = c => { const a = TL ? tlAt(c) : null; return a ? TL.countOf(...a) : B.cells.count[c]; };
/** "…as of Mar 2026" on a timeline map before its last month, else '' */
const asOfText = () => (TL && TL.m < TL.months.length - 1 ? (TL.m === 0 ? ` (${TL.months[0].label.toLowerCase()})` : ` as of ${TL.months[TL.m].label}`) : '');
/** each of cell c's works' month (members order = the info records' order), from the collection of each member */
async function memberMonths(nb, c) {
  const mc = nb.monthOfColl ??= new Map(TL.months.map((mo, m) => [nb.collections.find(x => x.key === mo.key)?.id, m]));
  const m = await nb.members(c); return Uint8Array.from(m.coll, k => mc.get(k) ?? 0);
}
/** the works of a cell up to the current month: recs (and ids) filtered by their months; unchanged in the last month */
const asOfRows = (rows, mon) => (TL && mon && TL.m < TL.months.length - 1 ? rows.filter((_, k) => mon[k] <= TL.m) : rows);
M.cellIds = async c => cellIdsOf(B, c, (await B.cellInfo(c))?.length || 0); M.asOfCount = c => asOfCount(c); M.cellMonths = c => { const a = tlAt(c); return a ? TL.cellMonths(...a) : null; };
function monthsNode(c) {
  const a = tlAt(c); if (!a) return null; const [b, i] = a;
  const ms = TL.cellMonths(b, i); if (!ms) return null;
  const mx = Math.max(1, ...ms.slice(1)), box = document.createElement('div'); box.className = 'tp-tl';
  box.innerHTML = `<div class="tp-sh">Works by month · ${fmt(ms[0])} (${TL.months[0].label.toLowerCase()})</div><div class="tp-bars">${ms.slice(1).map((v, k) => `<span class="${k + 1 === TL.m ? 'cur' : k + 1 > TL.m ? 'later' : ''}" title="${TL.months[k + 1].label}: ${fmt(v)}"><i style="height:${v ? Math.max(8, 100 * v / mx) : 0}%"></i><b>${TL.months[k + 1].short[0]}</b></span>`).join('')}</div>`;
  return box;
}
const jumpAt = new Map();
function buildCredits() {
  const hasSearch = !!(B.manifest.baked?.work_locate || mapOf(B.name)?.search?.workLocate || config.locateUrl);
  renderCredits($('credits'), B, { hasTimeline: !!TL, hasSearch });
  const n = document.querySelector('#names-note');
  if (n) { n.textContent = ''; n.hidden = true; }      // region naming now lives inside Sources and credits
}
if (config.homeUrl) for (const id of ['home-link', 'home-icon']) { const h = $(id); if (h) { h.href = config.homeUrl; h.hidden = false; } }      // the site's index of maps (public build)
$('credits-btn').addEventListener('click', () => { const c = $('credits'); c.hidden = !c.hidden; $('credits-btn').textContent = c.hidden ? 'Sources and credits' : 'Hide sources'; });
function buildControls() {
  snap?.reset(B);
  const t = B.manifest.title || B.manifest.name || B.name; const mp = mapOf(B.name), tg = mp?.bundle !== B.name ? (mp?.toggle || []).find(x => x.bundle === B.name) : null, lbl = tg?.label || mp?.label || t;      // the toggle's other bundle is named as the toggle names it
  document.title = `${lbl} — Latent Space 2D Atlas`; $('title').textContent = lbl; $('title').title = t;
  $('g-show').hidden = !B.hasArrivals || !!TL; buildCredits(); buildFacets();      // a timeline map shows its additions with the time bar
  // a text map has no pictures to sample and its colour already is the count: those switches go, the density legend comes
  const text = !!B.text; document.body.classList.toggle('text-map', text); $('g-previews').hidden = text || !(B.manifest.lod?.length);
  canvas.setAttribute('aria-label', `Map of ${nouns()}`); $('h-cel').title = `List this cell's ${nouns()}`; buildLegend();
  const ul = $('colls'); ul.replaceChildren();
  for (const c of B.collections.filter(c => c.kind !== 'base')) {
    const li = document.createElement('li'); li.dataset.key = c.key;
    li.innerHTML = `<input type="checkbox" ${state.off.has(c.key) ? '' : 'checked'}><label><span class="nm"></span></label><span class="n">${fmt(c.n)}</span><button class="about" title="About this collection" aria-label="About ${c.name}">i</button><button class="find">Find</button>`;
    li.querySelector('.nm').textContent = c.name; li.title = `${c.name}: ${things(c.n)}${c.kind === 'far' ? ', on an island' : ', placed beside similar regions'}${c.licence ? ' · license: ' + c.licence : ''}`;
    const cb = li.querySelector('input'); cb.onchange = () => { if (cb.checked) state.off.delete(c.key); else state.off.add(c.key); changed(); book.refreshLit(); };
    li.querySelector('label').onclick = () => { cb.checked = !cb.checked; cb.onchange(); };
    li.querySelector('.about').onclick = () => {
      const open = li.querySelector('.about-box'); if (open) { open.remove(); return; }
      const box = document.createElement('div'); box.className = 'about-box'; box.append(...aboutNodesForCollection(B, c)); li.append(box);
    };
    li.querySelector('.find').onclick = () => {
      hideHint();
      // baked-3: the top places by share from startup.json; otherwise from full records
      const top = B.find?.[c.key], frac = new Map((top || []).map(([id, f]) => [id, f]));
      const share = k => (frac.size ? Math.round((frac.get(k.id) || 0) * c.n) : k.collection_mix ? k.collection_mix[c.key] || 0 : 0);
      // places that hold at least 20 of its items, most first. (Places used to need 0.5% of the collection each, which a
      // large collection spread over thousands of regions never reaches: OpenAlex in the 1.14B map tops out at 0.47%.)
      const places = top ? top.filter(([, f]) => f * c.n >= 20).map(([id]) => B.byId.get(id)).filter(Boolean)
        : B.clusters.filter(k => share(k) >= 20).sort((a, b) => share(b) - share(a));
      if (!places.length) { toast(`No region holds ${c.name}`); return; }
      const i = ((jumpAt.get(c.key) ?? -1) + 1) % places.length, k = places[i]; jumpAt.set(c.key, i);
      flyTo(fitBox(regionBox(k), 1.8), 800); toast(`${c.name}: place ${i + 1} of ${places.length} · ${fmt(share(k))} of its ${fmt(c.n)} ${nouns()} · ${k.name}`);
    };
    ul.append(li);
  }
  sync(); buildSets();
}
/** the density legend of a text map: the ramp (manifest.text.ramp, log scale) with a few counts marked on it */
function buildLegend() {
  const el = $('legend'), r = B.text?.ramp; el.hidden = !r?.stops?.length; if (el.hidden) return;
  const top = Math.max(2, r.count_p995 || r.count_max || 2), lo = Math.max(1, r.count_lo || 1), at = n => Math.min(1, Math.max(0, (Math.log(n) - Math.log(lo)) / (Math.log(top) - Math.log(lo))));      // count_lo: where the scale starts (1 on older bundles)
  $('lg-t').textContent = `${nouns()[0].toUpperCase()}${nouns().slice(1)} per cell`;
  $('lg-bar').style.background = `linear-gradient(to right, ${theme().density.stops.map(([p, c]) => `${c} ${(p * 100).toFixed(1)}%`).join(', ')})`;      // the mode's density ramp (cells are drawn on it)
  // 1, the median and the top of the scale (99.5% of cells hold fewer); a power of ten between them where there is room
  const ticks = [[lo, lo > 1 ? `${fmt(lo)} or fewer` : '1'], [top, `${fmt(top)}${(r.count_max || 0) > top ? '+' : ''}`]];
  const room = n => ticks.every(([m]) => Math.abs(at(m) - at(n)) >= 0.17);
  if (r.count_median > 1 && room(r.count_median)) ticks.push([r.count_median, fmt(r.count_median)]);
  for (const n of [10, 100, 1000, 10000]) if (n > lo && n < top && room(n)) ticks.push([n, fmt(n)]);
  $('lg-ticks').replaceChildren(...ticks.map(([n, label]) => { const t = document.createElement('span'); t.textContent = label; t.style.left = `${(at(n) * 100).toFixed(1)}%`; if (n === r.count_median) t.title = 'the median cell'; return t; }));
  M.legend = ticks.map(t => t[1]);
}
/** maps: config.maps = [{ id, label?, bundle, toggle?: [{ bundle, label? }, ...], world3d?, hidden? }]; older configs give one map
 *  from defaultBundle + toggle. A map's bundles are its default bundle and its toggle's; titles come from manifests. */
const MAPS = config.maps?.length ? config.maps : [{ id: 'map', bundle: config.defaultBundle, toggle: config.toggle || [] }];
const mapOf = name => MAPS.find(m => m.bundle === name || (m.toggle || []).some(t => t.bundle === name)) || MAPS[0];
/** the maps the chooser lists: a hidden map (config hidden: true) opens by its link (#map=<id>) and is listed only while it is the one open */
const listed = () => { const cur = B && mapOf(B.name); return MAPS.filter(m => !m.hidden || m === cur); };
M.maps = MAPS; M.mapOf = mapOf; M.listed = listed;
/** the map chooser in the header (picker.js): a card per map with its thumbnail, count and kind */
const picker = createPicker({
  button: $('picker-btn'), root: $('picker'), getMaps: listed, getCurrent: () => { if (!B) return null; const m = mapOf(B.name); return m.bundle === B.name || (m.toggle || []).some(t => t.bundle === B.name) ? m : { id: B.name, bundle: B.name }; },      // a bundle opened by the link but not in the config is shown as itself
  manifestUrl: name => `${dataRootOf(name)}${name}/manifest.json`,
  thumbUrl: (name, j) => { const t = j.design?.version === 'design-1' ? j.design.thumb?.[APP.mode]?.file : null; return t ? `${dataRootOf(name)}${name}/${t}` : null; },      // the baked thumbnail of the current mode (design-1)
  nounOf: (m, j, kind) => { const v = m.noun || j.text?.noun || (kind === 'text' ? 'works' : kind === 'audio' ? 'clips' : 'pictures'); return Array.isArray(v) ? v[1] : /s$/.test(v) ? v : v + 's'; },
  colours: () => theme().picker,
  choose: m => switchMap(m).catch(e => { console.error('map', e); toast('Could not open that map: ' + e.message); }),
});
M.picker = picker;
/** the map toggle: the two bundles named in the current map's toggle, when the current bundle is one of them */
const titles = new Map();
const titleOf = name => {
  if (!titles.has(name)) titles.set(name, fetch(`${dataRootOf(name)}${name}/manifest.json`).then(r => (r.ok ? r.json() : {})).then(j => j.title || name).catch(() => name));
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
  const cur = mapOf(B.name);
  picker.refresh().catch(e => console.warn('picker', e.message));      // the header's map chooser replaces the panel's buttons
  const a = $('to3d'); $('g-3d').hidden = !(cur.world3d && config.world3dUrl);
  if (a) { const w = cur.world3d; a.hidden = !(w && config.world3dUrl); if (!a.hidden) { a.href = `${config.world3dUrl}#world=${w}`; a.textContent = '→ 3D version'; } }
}
/** another map: its default bundle, the view reset to its whole-map fit */
async function switchMap(m) {
  state.setFill = setPref.fill; state.setLine = setPref.line;
  await load(m.bundle); if (m.colourBy) await chooseSet(m.colourBy); anim = null; Object.assign(cam, homeView()); clampCam(); changed();
}
M.switchMap = id => switchMap(MAPS.find(m => m.id === id));

// ---- loading ---------------------------------------------------------------------------------------------------------------
/** previews: the lod tables and sheets are only fetched while previews are on */
function startPreviews() {
  const nb = B; if (PV || !nb) return;
  (nb.lods ? Promise.resolve() : nb.loadLods()).then(() => { if (B !== nb || !state.previews || PV) return; PV = createPreview(B, R, O, { layers: phone ? 10 : 24 }); PV.onChange = () => { dirty = true; }; for (const blk of G.ready()) PV.addBlock(blk); dirty = true; M.lodAt = performance.now(); }).catch(e => console.warn('lod', e.message));
}
function setPreviews(on) {
  state.previews = on; if (on && !B?.text) startPreviews(); else { PV?.dispose(); PV = null; }
  buildLadder(); hudKey = ''; sync(); changed();
}
$('previews').addEventListener('click', e => { const b = e.target.closest('button'); if (b) setPreviews(b.dataset.pv === '1'); });
const crosshairBtn = $('audio-crosshair');
function syncCrosshairBtn(st) {
  if (!crosshairBtn) return;
  crosshairBtn.hidden = !AUD;
  const on = !!st?.crosshairEnabled;
  crosshairBtn.classList.toggle('on', on);
  crosshairBtn.setAttribute('aria-pressed', String(on));
}
if (crosshairBtn) {
  crosshairBtn.addEventListener('click', () => { if (AUD) AUD.toggleCrosshair(); });
}
async function load(name) {
  const nb = await openBundle(name);
  // region names override (design.names, names-1: baked/design/names.json): its names over clusters.json wherever a region
  // is named (labels, trail, list, book, "what arrived"), and its label entries in place of labels.json's (same kind and id)
  await applyNames(nb);
  // a map may carry a stub of its design data (config maps[].designStub: a folder with design.json and its files) until its
  // bake writes baked/design/; the bundle's own manifest.design always wins
  const stub = mapOf(name)?.designStub;
  if (stub && !nb.manifest.design) { const j = await fetch(stub + 'design.json', { cache: 'no-cache' }).then(r => (r.ok ? r.json() : null)).catch(() => null); if (j) { j.base = stub; nb.manifest.design = j; } }
  if (!nb.baked) throw new Error('this map needs baking (pipeline: bake.py), the page reads baked bundles only');
  $('controls').insertBefore(SET_UI, $('g-appearance')); SET_UI.hidden = true;
  N?.dispose(); PV?.dispose(); G?.dispose(); FAR?.dispose(); TXT?.dispose(); AUD?.dispose(); SETS?.dispose(); TL?.dispose(); TL = null; document.body.classList.remove('has-timeline'); DS?.dispose(); book.close(); list.close(); tip.hide();
  flashes.length = 0; tlNoteKey = '';
  ADD.data.clear(); ADD.sel = ''; ADD.ix = null;
  B = nb; M.bundle = B.name; PV = null; TXT = null; AUD = null; TH = null;
  syncCrosshairBtn(null);
  const b = B.fits.land; O = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]; R.setOrigin(O);
  labelsBy = { desktop: B.labels.filter(l => (l.set || 'desktop') === 'desktop'), phone: B.labels.filter(l => (l.set || 'desktop') === 'phone') };
  if (!labelsBy.phone.length) labelsBy.phone = labelsBy.desktop;
  DS = createDesign(B, R, { coastCap: phone ? 24 : 48, setCap: phone ? 24 : 40 }); DS.onChange = () => { dirty = true; };
  // picture maps whose bundle bakes tuned far tiles for both modes (design far_tuned): those, else the far tiles tuned in the shader
  const ft = DS.ok && !B.text ? B.manifest.design?.far_tuned : null, ftOk = ft?.files?.dark && ft?.files?.light && B.manifest.design.present?.['far-dark'] && B.manifest.design.present?.['far-light'];
  FAR = createFar(B, R, O, { tileCap: phone ? 40 : 80, density: !!B.text, tuned: ftOk ? { files: ft.files } : null, mode: APP.mode, tlUrl: DS.tlFarUrl }); FAR.onChange = () => { dirty = true; };
  G = createBlocks(B, R, O, { uploadMs: EMBED ? 2 : 5, cellBudget: phone ? 250000 : B.manifest.design?.timeline && B.manifest.n_cells <= TL_BUDGET ? TL_BUDGET + 50000 : 700000 }); G.onChange = () => { dirty = true; };
  // a text map has no sheets, members' thumbnails or opened cells: nothing of the near layer is created or fetched
  N = B.text ? NO_NEAR() : createNear(B, R, phone ? { layersSmall: 32, layersBig: 6, sheetBytes: 96e6, pages: 2, bigPages: 1, inflight: 3, thumbInflight: 8 } : EMBED ? { layersBig: 20, retain: true, uploadMs: 1.4, uploadBytes: 4 * 1024 * 1024 } : {});      // embedded on a desktop: room for the sheets ahead of a track
  N.geom = G; N.onChange = () => { dirty = true; };
  if (B.text) { TXT = createText(B, G, { blocks: phone ? 12 : 24, R, O }); TXT.onChange = () => { dirty = true; hudKey = ''; list.refresh(); }; }
  AUD = createAudio(B, () => { dirty = true; }, {
    getLabel: c => TXT?.of(c)?.text || '',
    isDrawerOpen: () => !!list.open,
    onStateChange: st => { syncCrosshairBtn(st); list.syncAudio(); },
  });
  syncCrosshairBtn(AUD?.getState()); TH = null;      // the kind of map (audio) is known now
  SETS = createSets(B, R, DS, G, O); SETS.onChange = () => { dirty = true; hudKey = ''; };
  TL = createTimeline(B, R, DS, G); if (TL) { TL.onChange = () => { dirty = true; hudKey = ''; }; TL.onStep = () => { changed(); hudKey = ''; if (list.open) list.show(list.open.cell); }; buildTimeExtras(); }
  G.onLoad = blk => { N.addBlock(blk); PV?.addBlock(blk); facetToBlock(blk); SETS?.addBlock(blk); TL?.addBlock(blk); const ad = ADD.data.get(blk.id); if (ad?.c) addUpload(blk, ad); dirty = true; };
  FC?.dispose(); R.dropTex(shareTex?.tex); shareTex = null;
  // over the cell budget: the worker also makes a share picture of the land (about one texel per hexagon, capped) for the far view
  const land = B.fits.land, side = Math.max(land[2] - land[0], land[3] - land[1]);
  FC = createFacets(B, { clusterAt: (x, y) => G.clusterAt(x, y), jointBlocks: phone ? 40 : 96, far: facetFits() ? null : { box: [land[0], land[1], land[0] + side, land[1] + side], size: Math.min(phone ? 1024 : 2048, Math.max(256, Math.ceil(side / 1.6))) } });
  FC.onValues = () => { dirty = true; };
  FC.onBusy = () => { $('g-facets').classList.toggle('busy', FC.busy > 0); };
  FC.onProgress = () => { const n = $('fx-note'); if (n) n.textContent = facetNote(); M.facetLoad = FC.joint ? { ...FC.joint } : null; };
  { const nb = B; FC.onBlock = id => { if (B !== nb) return; const blk = G.ready().find(b => b.id === id); if (blk && facetOn()) facetToBlock(blk); hudKey = ''; dirty = true; }; }
  FC.onChange = () => {
    R.dropTex(shareTex?.tex); const fr = FC.active?.far; shareTex = fr ? { tex: R.shareTex(fr.data, fr.size), box: fr.box } : null; if (fr) fr.data = null; LIT.shareGen++;
    if (!FC.active?.joint) for (const blk of G.ready()) facetToBlock(blk);      // counted together: blocks take their exact counts as they are drawn (frame)
    syncFilterIso(); decorateRows();
    hudKey = ''; dirty = true; book.refreshLit(); list.refresh(true); tip.hide(); syncFacets();
  };
  G.onEvict = blk => { N.removeBlock(blk); PV?.removeBlock(blk); SETS?.removeBlock(blk); TL?.removeBlock(blk); ADD.data.delete(blk.id); };
  if (state.previews && !B.text) startPreviews();
  // the far table of facets counted together: fetched in the background once the map is up and idle (never on first paint)
  if (FC.joint) { const nb = B, t0 = performance.now(), tick = () => { if (B !== nb || FC.joint.state !== 'idle') return;
    if ((state.ready && M.idle()) || performance.now() - t0 > 15000) setTimeout(() => { if (B === nb) FC.prepare().catch(() => {}); }, 1200); else setTimeout(tick, 300); }; setTimeout(tick, 300); }
  setUniKey = null; buildControls(); SR.onBundle(B); $('search-btn').hidden = $('g-search').hidden; M.switchesReady = false; buildSwitches().catch(e => console.error('switches', e)); buildLadder(); hudKey = ''; dirty = true;
}
let labelsBy = {};
const NO_NEAR = () => ({ arrays: {}, tex: () => ({}), thumbOn: () => false, bigSize: () => false, geom: null, stats: {}, onChange() {}, update: () => 0, pending: () => 0, addBlock() {}, removeBlock() {},
  sheetCount: () => ({ s32: 0, s96: 0 }), dispose() {} });
async function applyNames(nb) {
  const N0 = nb.manifest.design?.names; if (!N0?.file || nb.manifest.design.version !== 'design-1') return;
  let j = null; for (let i = 0; i < 3 && !j; i++) j = await fetch(nb.base + N0.file, { cache: 'no-cache' }).then(r => (r.ok ? r.json() : null)).catch(() => null);
  if (!j?.regions) return;
  for (const r of j.regions) { const c = nb.byId.get(r.id); if (c && r.name) c.name = r.name; }
  const repl = new Map((j.labels || []).map(l => [`${l.kind}|${l.id}`, l]));
  if (!repl.size) return;
  const keep = nb.labels.filter(l => !repl.has(`${l.kind}|${l.id}`));
  for (const l of repl.values()) for (const set of ['desktop', 'phone']) { const z = l.z?.[set]; if (z) keep.push({ kind: l.kind, id: l.id, lines: l.text, x: l.anchor[0], y: l.anchor[1], w: l.box[0], h: l.box[1], z_min: z[0], z_max: z[1], set, anchors: l.anchors || null, s: l.scale || 1 }); }
  nb.labels.length = 0; nb.labels.push(...keep); M.namesOverride = j.regions.length;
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
  const keepSet = SETS?.key, keepLock = SETS ? [...SETS.lock] : null;
  try { await load(name); } catch (e) { releasePicture(); throw e; }
  if (keepSet) await chooseSet(keepSet, keepLock);      // the other bundle of the pair keeps the set when it has it
  const t0 = performance.now(); const wait = () => (M.idle() || performance.now() - t0 > 8000 ? releasePicture() : setTimeout(wait, 50)); setTimeout(wait, 80);
  Object.assign(cam, keep); clampCam(); changed();
}
const hasSnap = !!(config.shuffleRoot || MAPS.some(m => m.shuffleRoot) || config.dataRoot === '/hunt-lab/data/hexmap/');
const snapRootFor = b => (MAPS.find(m => m.bundle === b?.name || (m.toggle || []).some(t => t.bundle === b?.name))?.shuffleRoot) || config.shuffleRoot || (config.dataRoot === '/hunt-lab/data/hexmap/' ? config.dataRoot : null);
if (hasSnap) {
  snap = M.shuffle = createShuffle({
    root: snapRootFor, R, cam, fitBox, hexHome, phone,
    view: () => {
      const A = freeArea();
      return {dx:(A.x0+A.x1-W)/2,dy:(A.y0+A.y1-H)/2};
    },
    prepare() {
      anim = null; hideHint(); tip.hide(); clearTimeout(tapTimer); lastTap=null;
      ptrs.clear(); gesture=null; canvas.classList.remove('dragging');
      if (narrow() && state.panel) { state.panel = false; applyPanel(); }
    },
    repaint: () => { dirty=true; }, changed, toast,
  });
  addEventListener('resize', () => snap.resize());
}

M.toMap = (x, y) => toMap(x, y); M.homeView = () => homeView();
M.switchTo = switchTo; M.flyTo = flyTo; M.fitBox = (b, p) => fitBox(b, p);
M.setView = (x, y, z) => { anim = null; cam.cx = x; cam.cy = y; cam.k = 2 ** z; clampCam(); changed(); };
M.setHexW = (w, x = cam.cx, y = cam.cy) => M.setView(x, y, Math.log2(w / SQ3));
/** a note while the view's data (cells, set counts, months, far tiles) has been on its way for more than 300 ms */
{ let since = 0; setInterval(() => {
  const p = state.ready && !!B && (snap?.active ? snap.pending()>0 : M.lastWant > 0 || G.pending() > 0 || !!SETS?.pending() || !!TL?.pending() || !!DS?.pending() || FAR.pending() > 0), now = performance.now();
  since = p ? since || now : 0; const show = p && now - since > 300; if ($('pending').hidden === show) $('pending').hidden = !show; M.pendingShown = show;
}, 100); }
M.idle = () => snap?.active ? !snap.moving && !anim && !dirty && !snap.pending() : !!N && !anim && !dirty && N.pending() === 0 && !(PV?.pending()) && !FAR.pending() && !G.pending() && !(TXT?.pending()) && !(DS?.pending()) && !(SETS?.pending()) && !(TL?.pending()) && M.lastWant === 0;
M.totalBytes = totalBytes;
/** texels of the far tile level in use per device pixel (1 = sharp; below 1 the tile is magnified) */
M.farTexelsPerDevicePx = () => { const f = B?.baked?.farGeom; if (!f || FAR?.zt === undefined) return null; return (f.tile_px * 2 ** FAR.zt / f.side) / (cam.k * DPR); };

(async () => {
  // a link may name a bundle its map no longer offers (FineWeb's earlier steps, dropped 2026-12-16): open the map's own
  // bundle then, instead of failing; a bare #bundle= with no known map is left alone (maps under development)
  const h = readHash(), hm = MAPS.find(m => m.id === h.map), known = b => MAPS.some(m => m.bundle === b || (m.toggle || []).some(t => t.bundle === b));
  const name = (h.bundle && (known(h.bundle) || !hm) ? h.bundle : null) || (hm || MAPS.find(m => m.id === config.defaultMap) || MAPS[0]).bundle;
  await Promise.race([fontsReady, new Promise(r => setTimeout(r, 2500))]);      // the faces first (at most 2.5 s), so the first names drawn are the right ones
  if (EMBED) {
    if (h.mode === 'dark' || h.mode === 'light') APP.set(h.mode, false);
    state.panel = false; applyPanel();
    EMB = (await import('./embed.js')).createEmbed(M, {
      setCamera: (x, y, k) => { anim = null; cam.cx = x; cam.cy = y; cam.k = k; clampCam(); dirty = true; },
      setMode: m => { if (m === 'dark' || m === 'light' || m === 'auto') APP.set(m, false); },
      setMonth: m => { if (TL && TL.m !== m) TL.go(m, false); },
      mapId: () => mapOf(B.name)?.id ?? B.name, limits: () => ({ wMin: kMin() * SQ3, wMax: MAX_W }),
      bounds: () => snap?.active ? snap.bounds : B.manifest.bounds,
      pending: () => snap?.active ? snap.pending() : (M.lastWant || 0) + G.pending() + (FAR.pending() || 0) + (N?.pending() || 0) + (PV?.pending() || 0) + (TXT?.pending() || 0),
      cellTitle: c => TXT?.of(c)?.text || null,
    });
    M.embed = EMB;
  }
  try { await load(name); } catch (e) { $('loading').textContent = `This map could not be opened (${name}): ${e.message}`; console.error(e); return; }
  state.mode = h.show === '1' ? 1 : 0;      // 'Only new regions' (show=2) is gone: old links show everything
  state.guide = h.zg === '1'; applyGuide(); if (h.pv === '1' && !B.text) setPreviews(true); if (h.off) for (const k of h.off.split(',')) state.off.add(k);      // glow= and fo= of older links are ignored
  if (h.fc && FC.list.length) { await FC.setHash(h.fc).catch(e => console.warn('facet', e.message)); buildFacets(); buildSets(); }
  state.setLine = h.so === '0' ? false : h.so === '1' ? true : setPref.line; state.setFill = h.sv === '0' ? false : h.sv === '1' ? true : setPref.fill;      // a link's choice, else the remembered one (both on by default)
  if (TL) { if (h.tm !== undefined && !isNaN(+h.tm)) TL.go(+h.tm, false); if (h.tmm === '1') TL.setMode(1); }
  if (h.cb) await chooseSet(h.cb === 'none' ? null : h.cb, h.iso ? h.iso.split(',').map(Number) : null);
  else if (mapOf(B.name).colourBy) await chooseSet(mapOf(B.name).colourBy);      // the map's own default (config.js), none unless it says
  buildControls();
  if (h.x && h.y && h.z) { cam.cx = +h.x; cam.cy = +h.y; cam.k = 2 ** +h.z; } else Object.assign(cam, homeView());
  clampCam(); dirty = true; requestAnimationFrame(frame);
  if (H0.layout === 'grid') {
    await snap?.open(H0);
    if (EMBED && !snap?.active) {
      parent.postMessage({source:'hexmap',type:'error',message:'Could not open the grid'}, '*');
      return;
    }
  }
  requestAnimationFrame(() => { $('loading').classList.add('gone'); state.ready = true; M.readyAt = performance.now(); M.bytesAtReady = totalBytes(); EMB?.announce(); });
})();
