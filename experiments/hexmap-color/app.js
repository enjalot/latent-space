/** The colour study page: real patches of map, a scenario (groups with a count per cell), one to four encodings side
 *  by side at one view, flat or extruded. The renderer is the first study's (base/render.js, with a colour hook); the
 *  encodings are encodings.js; colour science is colour.js; the 2.5D view is extrude.js; the written parts notes.js.
 *
 *  Each pane has three canvases: `base` (the map, redrawn only when something other than the hover changes), `gl` (the
 *  2.5D prisms) and `over` (hover, selection, test marker), so a hover costs one small overlay (and the prisms). */
import { loadFixture, draw, cellAt, shortCount, warmCellText } from './base/render.js';
import { toU, fromU, W_MIN, W_MAX, SQ3, ramp, resolve } from './base/keyframes.js';
import { makeFlatGL, drawFlatGL } from './flatgl.js';
import deep from './base/themes/deep-field.js';
import atlas from './base/themes/atlas.js';
import * as K from './colour.js';
import * as EN from './encodings.js';
import { drawExtruded, pickExtruded, makeGL, PROF } from './extrude.js';
import * as NOTES from './notes.js';

const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const BASE = document.documentElement.dataset.fixtures, SHOTS = document.documentElement.dataset.shots;
const MODES = { dark: deep, light: atlas };
const fmt = n => Math.round(n).toLocaleString('en-US'), pct = (x, d = 0) => (100 * x).toFixed(d) + '%';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const LETTERS = 'ABCD';
const DEFAULTS = {
  cyclic: [['months', { palette: 'quarters' }], ['vsup', {}], ['composition', { glyph: 'wedges' }], ['dither', {}]],
  ordered: [['months', { palette: 'quarters' }], ['months', { palette: 'seq', stat: 'mean' }], ['vsup', {}], ['composition', { glyph: 'bar' }]],
  unordered: [['dominant', { palette: 'optimised' }], ['outline', {}], ['vsup', {}], ['texture', {}]],
  subset: [['highlight', {}], ['dominant', { palette: 'okabe' }], ['composition', { glyph: 'bar' }], ['outline', {}]],
  overlay: [['dominant', { palette: 'optimised' }], ['vsup', {}], ['composition', { glyph: 'wedges' }], ['highlight', {}]],
};

// ---- state -------------------------------------------------------------------------------------------------------------
const st = {
  fx: 'monet', sc: 'months', mode: 'dark', view: null, n: 2, panes: [], tab: 0,
  tilt3d: false, tilt: 52, rot: 0, hsrc: 'density', hscale: 'log', hmax: '4', hstack: 'single',
  pics: false, names: true, cvd: 'none', dpr: 2, lock: null, bins: null, time: null, tw: null, pins: null, thr: 10,
};
let F = null, GJ = null, SC = null, RAW = null, S = null, hoverIso = null, hover = -1, hoverPane = 0, select = -1, hoverT = 0, hoverAt = 0;
let tiltE = 0, tiltAnim = null, loadTick = 0, testing = null, playT = 0;
const raws = new Map();

const SNAP = ['fx', 'sc', 'mode', 'view', 'n', 'panes', 'tilt3d', 'tilt', 'rot', 'hsrc', 'hscale', 'hmax', 'hstack', 'bins', 'time', 'lock', 'pics', 'names', 'cvd'];
function snapshot() { const o = {}; for (const k of SNAP) o[k] = k === 'lock' ? (st.lock ? [...st.lock] : null) : k === 'panes' ? st.panes.map(p => ({ enc: p.enc, P: p.P })) : k === 'view' ? st.view && { fx: st.view.fx, cx: +st.view.cx.toFixed(2), cy: +st.view.cy.toFixed(2), w: +st.view.w.toFixed(2) } : st[k]; return JSON.parse(JSON.stringify(o)); }
function readHash() {
  try { const h = decodeURIComponent(location.hash.slice(1)); if (!h) return; Object.assign(st, JSON.parse(h)); } catch (e) { /* a hand-edited link */ }
  if (st.lock) st.lock = new Set(st.lock); if (st.tw) Object.assign(EN.TW, st.tw);
}
let hashT = 0;
function writeHash() {
  clearTimeout(hashT);
  hashT = setTimeout(() => { const o = snapshot(); o.tw = changedTW(); o.pins = st.pins?.length ? st.pins : undefined; o.thr = st.thr; history.replaceState(null, '', '#' + encodeURIComponent(JSON.stringify(o))); }, 250);
}
const TW0 = { ...EN.TW };
const changedTW = () => { const o = {}; for (const k in EN.TW) if (EN.TW[k] !== TW0[k]) o[k] = EN.TW[k]; return Object.keys(o).length ? o : null; };

// ---- data (the LAN server drops connections under load: one file at a time, sizes checked, retried) ------------------
async function getBytes(url, bytes) {
  let err;
  for (let t = 0; t < 6; t++) {
    try { const r = await fetch(url, { cache: 'no-cache' }); if (!r.ok) throw new Error(r.status); const b = await r.arrayBuffer(); if (bytes && b.byteLength !== bytes) throw new Error(`cut short: ${b.byteLength} of ${bytes}`); return b; }
    catch (e) { err = e; status(`retrying ${url.split('/').pop()} (${e.message})`); await sleep([400, 1200, 3000, 6000, 9000, 15000][t]); }
  }
  throw err;
}
async function loadScenarioRaw(sc) {
  const key = st.fx + '/' + sc.id; if (raws.has(key)) return raws.get(key);
  const b = await getBytes(BASE + st.fx + '/' + sc.file, sc.bytes), u = new Uint16Array(b), m = sc.shape[0] * sc.shape[1];
  const raw = { counts: Float32Array.from(u.subarray(0, m)), rest: Float32Array.from(u.subarray(m, m + sc.shape[0])) };
  raws.set(key, raw); return raw;
}
async function openFixture() {
  $('#loading').hidden = false; $('#loading').textContent = 'Loading the map…';
  for (let t = 0; ; t++) {
    try { F = await loadFixture(BASE + st.fx + '/'); GJ = JSON.parse(new TextDecoder().decode(await getBytes(BASE + st.fx + '/groups.json'))); break; }
    catch (e) { if (t >= 5) { $('#loading').textContent = 'Could not load the map: ' + e.message; throw e; } status(`retrying the map (${e.message})`); await sleep(800 * (t + 1)); }
  }
  F.onChange = () => { loadTick++; frame(); };
  const scs = GJ.scenarios; if (!scs.some(s => s.id === st.sc)) st.sc = scs[0].id;
  $('#sc').innerHTML = scs.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('');
  $('#sc').value = st.sc; $('#fx').value = st.fx;
  if (!st.view || st.view.fx !== st.fx || !(st.view.w > 0)) { const b = F.box; st.view = { fx: st.fx, cx: (b[0] + b[2]) / 2, cy: (b[1] + b[3]) / 2, w: 1 }; layout(); st.view.w = fitW(); }
  neutralCache.clear(); themeCache.clear();
  await openScenario(false);
  $('#loading').hidden = true;
}
async function openScenario(resetPanes = true) {
  SC = GJ.scenarios.find(s => s.id === st.sc); RAW = await loadScenarioRaw(SC);
  if (SC.kind === 'overlay' && (!st.bins || st.bins.length !== 2 || st.bins[1] >= SC.bins.length)) st.bins = [0, SC.bins.length - 1];
  if (resetPanes || !st.panes.length || st.panes.some(p => !EN.byId[p.enc] || !EN.byId[p.enc].kinds.includes(SC.kind))) st.panes = DEFAULTS[SC.kind].map(([enc, P]) => ({ enc, P: { ...P } }));
  if (resetPanes) { st.lock = null; st.time = null; }
  if (st.time && !(SC.kind === 'cyclic' || SC.kind === 'ordered')) st.time = null;
  prepareS(); hoverIso = null; select = -1;
  renderAll();
}
function prepareS() {
  const bins = SC.kind === 'overlay' ? SC.bins.map((_, b) => b >= st.bins[0] && b <= st.bins[1]) : null;
  S = EN.prepare(F, SC, RAW, bins); S.key = st.fx + st.sc + (st.bins || '') + Math.random();
  const v = Array.from(S.tot).sort((a, b) => a - b); S.p99 = v[Math.floor(v.length * 0.99)] || 1;
  invalidate();
}
const invalidate = () => { for (const p of st.panes) p.cache = null; };
function fitW() { const p = $('#panes'), b = F.box, W = p.clientWidth / Math.max(1, visiblePanes().length), H = p.clientHeight; return Math.max(W_MIN, Math.min(W_MAX, SQ3 * 0.92 * Math.min(W / (b[2] - b[0] + 4), H / (b[3] - b[1] + 4)))); }
function renderAll() { renderSide(); renderNumbers(); renderTime(); renderEvidence(); layout(); frame(); renderMultiples(); writeHash(); }

// ---- themes and colour environments -----------------------------------------------------------------------------------------
const themeCache = new Map();
function setPath(o, path, v) { const k = path.split('.'); let t = o; for (let i = 0; i < k.length - 1; i++) t = t[k[i]] ??= {}; t[k[k.length - 1]] = v; }
function themeFor(mode, edge, names = st.names) {
  const key = [mode, F.kind, st.pics, edge, F.base].join('|'); if (themeCache.has(key)) return themeCache.get(key);
  const t = JSON.parse(JSON.stringify(MODES[mode]));
  if (F.kind !== 'pictures' && t.kinds?.[F.kind]) for (const [p, v] of Object.entries(t.kinds[F.kind])) setPath(t, p, v);
  const fams = t.palette.families; t.palette.families = F.man.families.map((_, i) => fams[i % fams.length]);      // the whole map has 52 families; the modes define three
  if (F.man.coarse_level) setPath(t, 'layers.familyLabel.readout', 0);      // coarse map: one region per family, the count line says nothing
  setPath(t, 'layers.far.opacity', 0); setPath(t, 'layers.fill.opacity', 1); setPath(t, 'layers.land.opacity', 1); setPath(t, 'layers.highlight.opacity', 0);
  if (!st.pics || F.kind !== 'pictures') { setPath(t, 'layers.thumb.opacity', 0); setPath(t, 'layers.pictures.opacity', 0); }
  if (edge) { if (mode === 'light') t.layers.edge = { opacity: [['space*0.85', 0], ['space*1.2', 0.85]], width: [[8, 0.8], [40, 1.3], [200, 1.6]], color: '#3c3328', byDensity: true }; }
  else setPath(t, 'layers.edge.opacity', 0);
  t.id = mode + '-colour'; t.version = key;
  themeCache.set(key, t); return t;
}
const neutralCache = new Map();
/** the quiet ground under every encoding: the mode's own density ramp from the first study at a third of its chroma, so a
 *  cell with none of the groups still shows how full it is; `dim` is the same pushed toward the background (what
 *  isolation drops the other groups to) */
function grounds(mode) {
  const key = st.fx + mode; if (neutralCache.has(key)) return neutralCache.get(key);
  const th = MODES[mode], n = F.n, N = [], D = [], P = th.palette, bg = K.hexToRgb(mode === 'light' ? P.land : P.space);
  for (let i = 0; i < n; i++) { const c = EN.withC(ramp(th.density.stops, F.cwMap[i]), 0.35); N.push(c); D.push(EN.mix(c, bg, mode === 'light' ? 0.55 : 0.5)); }
  const g = { N, D }; neutralCache.set(key, g); return g;
}
function paletteFor(P, mode = st.mode) {
  const G = S.G, th = MODES[mode].palette, gr = [th.water, th.land, th.space], cyc = SC.kind === 'cyclic';
  let p = P.palette || 'optimised';
  if (p === 'auto') p = SC.kind === 'unordered' || SC.kind === 'overlay' || SC.kind === 'subset' ? 'optimised' : 'quarters';
  const hex = K.ORDERED[p] ? K.ordered(p, G, mode, cyc) : K.categorical(p, G, mode, gr);
  return { id: p, hex, rgb: hex.map(K.hexToRgb), name: K.CATEGORICAL[p]?.name || K.ORDERED[p]?.name || p };
}
function paramsOf(pane) { const enc = EN.byId[pane.enc], P = {}; for (const [k, d] of Object.entries(enc.params)) P[k] = pane.P[k] ?? d.value; return P; }
function envFor(pane, iso = currentIso()) {
  const enc = EN.byId[pane.enc], P = paramsOf(pane), pal = paletteFor(P), g = grounds(st.mode), th = MODES[st.mode];
  return { enc, P, F, w: st.view.w, pal: pal.rgb, palHex: pal.hex, palId: pal.id, palName: pal.name, mode: st.mode, cw: F.cwMap, neutral: i => g.N[i], dim: i => g.D[i], accent: K.hexToRgb(th.palette.accent), iso };
}
const timeSet = () => { if (!st.time) return null; const s = new Set(); for (let g = st.time.mode === 'single' ? st.time.m : 0; g <= st.time.m; g++) s.add(g); return s; };
const currentIso = () => (testing ? null : hoverIso || st.lock || timeSet());
function coloursFor(pane) {
  const iso = currentIso(), enc = EN.byId[pane.enc];
  const key = [st.fx, st.sc, st.mode, pane.enc, JSON.stringify(pane.P), iso ? [...iso].join(',') : '', st.bins?.join(','), JSON.stringify(EN.TW), S.key].join('|');
  if (pane.cache?.key === key) return pane.cache;
  const E = envFor(pane, iso), n = F.n, arr = new Uint8ClampedArray(n * 3), near = enc.near && !E.iso ? new Uint8ClampedArray(n * 3) : null, N = new Uint8ClampedArray(n * 3);
  for (let i = 0; i < n; i++) {
    const c = E.iso ? EN.isolated(i, S, E, E.enc.groupColour) : E.enc.colour(i, S, E);
    arr[i * 3] = c[0]; arr[i * 3 + 1] = c[1]; arr[i * 3 + 2] = c[2];
    if (near) { const m = enc.near(i, S, E); near[i * 3] = m[0]; near[i * 3 + 1] = m[1]; near[i * 3 + 2] = m[2]; }
    const g = E.neutral(i); N[i * 3] = g[0]; N[i * 3 + 1] = g[1]; N[i * 3 + 2] = g[2];
  }
  pane.cache = { key, arr, near, N, E }; return pane.cache;
}
/** the pairs of a palette closer than the threshold in any vision: [[a, b, ΔE, vision], ...], worst first */
function failingPairs(rgb, thr = st.thr) {
  const out = [];
  for (const s of K.SIMS) { const sim = rgb.map(c => K.simulate(c, s)); for (let a = 0; a < rgb.length; a++) for (let b = a + 1; b < rgb.length; b++) { const d = K.dE(sim[a], sim[b]); if (d < thr) out.push([a, b, d, s]); } }
  const best = new Map(); for (const p of out) { const k = p[0] + '-' + p[1]; if (!best.has(k) || best.get(k)[2] > p[2]) best.set(k, p); }
  return [...best.values()].sort((x, y) => x[2] - y[2]);
}

// ---- panes -------------------------------------------------------------------------------------------------------------------
const narrow = () => innerWidth < 860;
const visiblePanes = () => (narrow() ? [st.panes[st.tab] ? st.tab : 0] : st.panes.slice(0, st.n).map((_, i) => i));
function layout() {
  const host = $('#panes'); host.innerHTML = '';
  for (const pi of visiblePanes()) {
    const d = document.createElement('div'); d.className = 'pane'; d.dataset.i = pi;
    d.innerHTML = `<canvas class="base"></canvas><canvas class="gl"></canvas><canvas class="lab"></canvas><canvas class="over"></canvas><div class="pane-name"></div><div class="pane-warn" hidden></div>`; host.appendChild(d);
    bindPane(d);
  }
  const tabs = $('#tabs'); tabs.hidden = !(narrow() && st.n > 1);
  tabs.innerHTML = st.panes.slice(0, st.n).map((p, i) => `<button role="tab" aria-selected="${i === st.tab}" data-i="${i}">${LETTERS[i]} ${EN.byId[p.enc].name.split(':')[0]}</button>`).join('');
  tabs.querySelectorAll('button').forEach(b => b.onclick = () => { st.tab = +b.dataset.i; layout(); frame(); });
  sizeCanvases();
  const f = st.cvd === 'none' ? '' : `url(#cvd-${st.cvd})`; host.style.filter = f; $('#cards').style.filter = f; $('#multiples').style.filter = f;
}
function sizeCanvases() {
  for (const d of $$('.pane')) for (const c of d.querySelectorAll('canvas')) { const W = d.clientWidth, H = d.clientHeight; c.style.width = W + 'px'; c.style.height = H + 'px'; if (!c.classList.contains('gl')) { c.width = Math.round(W * st.dpr); c.height = Math.round(H * st.dpr); } c._fkey = c._tkey = c._key = null; }
}
const qStop = enc => (enc.quietFrom ? enc.quietFrom() : F.kind === 'pictures' ? (st.pics ? 15 : Infinity) : 37);
/** Label thinning, precomputed per map and mode: the greedy placement of the first study's renderer (most items first,
 *  no overlaps) run once at 122 zooms from 0.5 to 60 px over the whole patch, then each name's alpha is the fraction of
 *  placements around the current zoom (a cross-fade over one 4% step; runs shorter than three steps removed). A pure
 *  function of zoom: names never pop in and out while zooming, and nothing changes when a gesture ends. */
const gateCache = new Map(), GSTEP = 1.04, GW0 = 0.5, GN = Math.ceil(Math.log(60 / GW0) / Math.log(GSTEP)) + 1;
function gatesFor(theme) {
  const key = F.base + theme.version; if (gateCache.has(key)) return gateCache.get(key);
  const b = F.box, cv = document.createElement('canvas'); cv.width = cv.height = 8; const c = cv.getContext('2d'), rec = new Map();
  for (let j = 0; j < GN; j++) {
    const w = GW0 * GSTEP ** j, k = w / SQ3, R = [];
    draw(c, F, theme, { cx: (b[0] + b[2]) / 2, cy: (b[1] + b[3]) / 2, w, W: (b[2] - b[0]) * k + 800, H: (b[3] - b[1]) * k + 300, dpr: 1 }, { layer: 'over', labels: true, recordPlacement: R });
    for (const id of R) { if (!rec.has(id)) rec.set(id, new Uint8Array(GN)); rec.get(id)[j] = 1; }
  }
  for (const a of rec.values()) for (let j = 1; j < GN - 1; j++) {      // remove blips: a step that differs from both neighbours, then runs of two
    if (a[j - 1] === a[j + 1] && a[j] !== a[j - 1]) a[j] = a[j - 1];
    if (j < GN - 2 && a[j - 1] === a[j + 2] && a[j] === a[j + 1] && a[j] !== a[j - 1]) { a[j] = a[j - 1]; a[j + 1] = a[j - 1]; }
  }
  const gate = (kind, i, w) => {
    const a = rec.get(kind + i); if (!a) return 0;
    const u = Math.log(Math.max(GW0, w) / GW0) / Math.log(GSTEP), j = Math.floor(u); if (j >= GN - 1) return a[GN - 1];
    return a[j] + (a[j + 1] - a[j]) * (u - j);
  };
  gateCache.set(key, gate); return gate;
}
let gestureDown = 0;
/** text maps: between frames, lay out the cells for the zoom steps next to this one (1% apart, both ways), so a frame
 *  that crosses a step finds its layouts ready (an idle-time cache fill: it never changes what is on screen) */
let warmJob = null;
function warmLater(theme, v) {
  const k = v.w / SQ3, m = k * 1.2, vis = [];
  for (let i = 0; i < F.n; i++) { const x = (F.x[i] - v.cx) * k + v.W / 2, y = (F.y[i] - v.cy) * k + v.H / 2; if (x > -m && x < v.W + m && y > -m && y < v.H + m) vis.push(i); }
  const ws = Math.exp(40 * 0.0018);      // one mouse-wheel step
  const queue = [1.01, 1 / 1.01, ws, 1 / ws, 1.0201, 1 / 1.0201, ws * ws, 1 / (ws * ws), 1.0303, 1 / 1.0303].map(f => ({ ...v, w: v.w * f }));
  if (warmJob) (window.cancelIdleCallback || clearTimeout)(warmJob);
  const step = dl => { const t0 = performance.now(); while (queue.length && (dl ? dl.timeRemaining() > 4 : performance.now() - t0 < 6)) warmCellText(theme, F, queue.shift(), vis); if (queue.length) warmJob = (window.requestIdleCallback || setTimeout)(step); else warmJob = null; };
  warmJob = (window.requestIdleCallback || setTimeout)(step);
}
function drawPane(d) {
  const pi = +d.dataset.i, pane = st.panes[pi]; if (!pane) return;
  const base = d.querySelector('canvas.base'), glc = d.querySelector('canvas.gl'), lab = d.querySelector('canvas.lab'), over = d.querySelector('canvas.over');
  const ctx = base.getContext('2d'), octx = over.getContext('2d'), W = d.clientWidth, H = d.clientHeight, v = { ...st.view, W, H, dpr: st.dpr };
  const C = coloursFor(pane), enc = C.E.enc, theme = themeFor(st.mode, C.E.P.density === 'edge');
  if (d._encKey !== C.key + st.thr) {      // the pane's name and failing pairs change only with the encoding
    d._encKey = C.key + st.thr;
    const fails = enc.id === 'highlight' ? [] : failingPairs(C.E.pal);
    d.querySelector('.pane-name').textContent = `${LETTERS[pi]} · ${enc.name}${enc.id !== 'highlight' ? ' · ' + C.E.palName : ''}`;
    const warn = d.querySelector('.pane-warn'); warn.hidden = !fails.length;
    if (fails.length) warn.textContent = `${fails.length} pair${fails.length > 1 ? 's' : ''} under ΔE ${st.thr}: ${fails.slice(0, 3).map(([a, b, dd, s]) => `${SC.groups[a].short}/${SC.groups[b].short} ${dd.toFixed(1)}${s === 'none' ? '' : ' ' + s}`).join(', ')}${fails.length > 3 ? '…' : ''}`;
  }
  let t0 = performance.now();
  if (tiltE > 0.001) {
    glc.hidden = false; lab.hidden = true;
    d._gl ??= makeGL(glc);
    const hv = heightFn(C), hkey = [st.hsrc, st.hscale, st.hstack, C.key].join('|');
    d._fr = drawExtruded({ base: ctx, glS: d._gl, over: octx }, F, theme, { ...v, tilt: st.tilt * Math.PI / 180 * tiltE, rot: st.rot * Math.PI / 180 * tiltE }, {
      colour: i => [C.arr[i * 3], C.arr[i * 3 + 1], C.arr[i * 3 + 2]], height: hv, segments: segmentsFn(C), hMax: +st.hmax, grow: tiltE,
      hover, hoverT, select, mode: st.mode, regionNames: st.names, keys: { colour: C.key, height: hkey }, gate: gatesFor(theme) });
    base._fkey = null;
    PROF.extrude = +(performance.now() - t0).toFixed(2); return;
  }
  d._fr = null;
  // over words, pictures or glyphs the colour moves to a ring (or the glyph) and the fill goes quiet: a cross-fade over
  // a zoom range, as is the hand-over from a far colour to a near one (dither -> dominant), so nothing pops
  const tq = +EN.fade(v.w, qStop(enc)).toFixed(3), tn = C.near ? +EN.fade(v.w, enc.nearFrom(), 1.3).toFixed(3) : 0, quiet = tq > 0;
  const A = C.arr, B = C.near, N = C.N;
  const colourAt = i => { const o = i * 3; let r = A[o], g = A[o + 1], b = A[o + 2]; if (tn > 0) { r += (B[o] - r) * tn; g += (B[o + 1] - g) * tn; b += (B[o + 2] - b) * tn; }
    if (tq > 0) { r += (0.78 * N[o] + 0.22 * r - r) * tq; g += (0.78 * N[o + 1] + 0.22 * g - g) * tq; b += (0.78 * N[o + 2] + 0.22 * b - b) * tq; } return [r, g, b]; };
  const fullAt = i => { const o = i * 3; return tn > 0 ? [A[o] + (B[o] - A[o]) * tn, A[o + 1] + (B[o + 1] - A[o + 1]) * tn, A[o + 2] + (B[o + 2] - A[o + 2]) * tn] : [A[o], A[o + 1], A[o + 2]]; };
  const overlay = (g, f) => {
    f.w = v.w;
    if (quiet && !enc.ownsQuiet && f.Ri > 6) {      // the encoding's colour as a ring inside the edge, over words or pictures
      const lw = Math.max(2, Math.min(7, f.Ri * EN.TW.ring)); g.lineWidth = lw; g.globalAlpha = tq;
      for (const i of f.vis) { if (S.dom[i] < 0 && !C.E.iso) continue; const c = fullAt(i); g.strokeStyle = `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})`; g.beginPath(); f.tilePath(g, f.sx(F.x[i]), f.sy(F.y[i]), f.Ri - lw / 2, f.rad); g.stroke(); }
      g.globalAlpha = 1;
    }
    if (enc.overlay) enc.overlay(g, f, S, C.E);
  };
  if (d._fgl === undefined) d._fgl = makeFlatGL(glc);
  const gpu = !!d._fgl && !(st.pics && F.kind === 'pictures');
  if (gpu) {
    // GPU cells every frame; the 2D layers below (water, coast) and above (glyphs, pills, names) only when settled
    glc.hidden = false; lab.hidden = false;
    const L = resolve(theme, v.w), E = L.edge, edgeOn = C.E.P.density === 'edge' && E && E.opacity > 0.005 && E.width > 0.01;
    drawFlatGL(d._fgl, F, v, { colourKey: [C.key, tq, tn].join('|'), fill: arr => { for (let i = 0; i < F.n; i++) { const c = colourAt(i); arr[i * 4] = c[0]; arr[i * 4 + 1] = c[1]; arr[i * 4 + 2] = c[2]; arr[i * 4 + 3] = 255; } },
      gap: L.gap?.width ?? 0, rad: L.fill?.radius ?? 0, gapColour: L.land?.color?.[0] === '#' ? L.land.color : theme.palette.space, edge: edgeOn ? { width: E.width, alpha: E.opacity, colour: E.color } : null });
    const ukey = [v.cx, v.cy, v.w, W, H, st.dpr, theme.version, loadTick].join('|'), lkey = [ukey, C.key, tq, tn, st.names].join('|');
    // every frame the view changes: the 2D layers are redrawn at their true size (names constant on screen, coast
    // contours fading by zoom), so the picture during a gesture is the picture you get if you stop there
    if (base._fkey !== ukey) { base._fkey = ukey; draw(ctx, F, theme, v, { layer: 'under', labels: false }); }
    if (lab._key !== lkey) { lab._key = lkey; const lc = lab.getContext('2d'); lc.setTransform(1, 0, 0, 1, 0, 0); lc.clearRect(0, 0, lab.width, lab.height); draw(lc, F, theme, v, { layer: 'over', labels: st.names, overlay, labelGates: gatesFor(theme) }); if (F.text && st.names) warmLater(theme, v); }
  } else {
    glc.hidden = true; lab.hidden = true;
    const bkey = [C.key, tq, tn, v.cx, v.cy, v.w, W, H, st.dpr, theme.version, st.names, st.pics, loadTick].join('|');
    if (base._fkey !== bkey) { base._fkey = bkey; draw(ctx, F, theme, v, { highlight: false, labels: st.names, thumbs: st.pics, colour: colourAt, overlay, labelGates: gatesFor(theme) }); }
  }
  PROF.flat = +(performance.now() - t0).toFixed(2);
  // the overlay: selected and hovered cells (a bright outline on a casing, eased in) and the self-test's target
  octx.setTransform(1, 0, 0, 1, 0, 0); octx.clearRect(0, 0, over.width, over.height); octx.setTransform(st.dpr, 0, 0, st.dpr, 0, 0);
  const k = v.w / SQ3, sx = x => (x - v.cx) * k + W / 2, sy = y => (y - v.cy) * k + H / 2, hexp = (x, y, R) => { octx.beginPath(); for (let c = 0; c < 6; c++) { const a = Math.PI / 180 * (60 * c - 30); c ? octx.lineTo(x + R * Math.cos(a), y + R * Math.sin(a)) : octx.moveTo(x + R * Math.cos(a), y + R * Math.sin(a)); } octx.closePath(); };
  const P = MODES[st.mode].palette;
  for (const [i, strong] of [[select, 1], [testing ? -1 : hover, 0]]) {
    if (!(i >= 0)) continue;
    const x = sx(F.x[i]), y = sy(F.y[i]), lw = Math.max(1.2, Math.min(strong ? 3 : 2.5, k * (strong ? 0.09 : 0.07))) * (strong ? 1 : 0.6 + 0.4 * hoverT);
    octx.lineJoin = 'round'; hexp(x, y, Math.max(1.5, k + (k > 4 ? lw * 0.3 : 0.6)));
    octx.strokeStyle = st.mode === 'light' ? 'rgba(255,255,255,.95)' : 'rgba(0,0,0,.85)'; octx.lineWidth = lw + 2.5; octx.stroke();
    octx.strokeStyle = P.select || P.ink; octx.lineWidth = lw; octx.stroke();
  }
  if (testing?.cell >= 0) {      // corner brackets around the target, clear of the cell itself
    const x = sx(F.x[testing.cell]), y = sy(F.y[testing.cell]), r = k + 7, l = 7;
    octx.strokeStyle = st.mode === 'light' ? '#1a73e8' : '#ffb547'; octx.lineWidth = 2;
    for (const [dx, dy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) { octx.beginPath(); octx.moveTo(x + dx * r, y + dy * (r - l)); octx.lineTo(x + dx * r, y + dy * r); octx.lineTo(x + dx * (r - l), y + dy * r); octx.stroke(); }
  }
}
function heightFn(C) {
  const iso = currentIso(), G = S.G, P = C.E.P, lit = C.E.enc.id === 'highlight' ? new Set([+P.lit]) : null;
  const norm = st.hscale === 'log' ? v => (v <= 0 ? 0 : Math.min(1, Math.log1p(v) / Math.log1p(S.p99))) : v => Math.min(1, v / S.p99);
  if (st.hsrc === 'density') return st.hscale === 'log' ? i => 0.04 + 0.96 * F.cwMap[i] : i => 0.04 + 0.96 * norm(S.tot[i]);
  if (st.hsrc === 'dom') return i => (S.dom[i] < 0 ? 0 : norm(S.cnt[i * G + S.dom[i]]));
  const set = iso || lit; if (!set) return i => norm(S.sum[i]);
  return i => { let s = 0; for (const g of set) s += S.cnt[i * G + g]; return norm(s); };
}
/** stacked columns: the column's height split by share, bottom to top: the rest (ground colour), the groups past the
 *  third (grey), then the third, second and largest group, so the top face still shows the dominant group */
function segmentsFn(C) {
  if (st.hstack !== 'stack') return null;
  const G = S.G, E = C.E, grey = st.mode === 'light' ? [150, 146, 138] : [110, 120, 124];
  return (i, ht) => {
    const tot = S.tot[i]; if (!tot || ht <= 0) return [[0, Math.max(ht, 0), [C.arr[i * 3], C.arr[i * 3 + 1], C.arr[i * 3 + 2]]]];
    const rows = []; for (let g = 0; g < G; g++) if (S.cnt[i * G + g] > 0) rows.push([g, S.cnt[i * G + g]]);
    rows.sort((a, b) => b[1] - a[1]);
    const top = rows.slice(0, 3).reverse(), others = rows.slice(3).reduce((a, r) => a + r[1], 0), out = []; let h = 0;
    const push = (v, c) => { if (v <= 0) return; const dh = ht * v / tot; out.push([h, h + dh, c]); h += dh; };
    push(S.rest[i], E.neutral(i)); push(others, grey); for (const [g, v] of top) push(v, E.pal[g]);
    return out;
  };
}
let raf = 0;
function frame() { if (!raf) raf = requestAnimationFrame(drawAll); }
let lastMs = 0;
function drawAll() {
  raf = 0; if (!F || !S) return;
  const now = performance.now();
  hoverT = hover >= 0 ? Math.min(1, (now - hoverAt) / 120) : 0;
  if (tiltAnim) { const t = Math.min(1, (now - tiltAnim.t0) / 480), e = 1 - (1 - t) ** 3; tiltE = tiltAnim.from + (tiltAnim.to - tiltAnim.from) * e; if (t >= 1) tiltAnim = null; }
  const t0 = performance.now();
  globalThis.__labelLog?.push(['#', 0]);      // a draw boundary, for gesture.mjs
  for (const d of $$('.pane')) drawPane(d);
  lastMs = performance.now() - t0;
  $('#wread').textContent = st.view.w.toFixed(st.view.w < 10 ? 1 : 0) + ' px';
  $('#zoom').value = Math.round(toU(st.view.w) * 1000);
  status(`${fmt(F.n)} cells · ${SC.real ? 'real data' : 'simulated'} · last frame ${lastMs.toFixed(1)} ms${tiltE > 0 ? ' · 2.5D' : ''}`);
  if (tiltAnim || (hover >= 0 && hoverT < 1)) frame();
}
function status(t) { $('#status').textContent = t; }

// ---- interaction ----------------------------------------------------------------------------------------------------------
function screenToMap(d, px, py) {
  const W = d.clientWidth, H = d.clientHeight, k = st.view.w / SQ3;
  if (tiltE <= 0.001) return [(px - W / 2) / k + st.view.cx, (py - H / 2) / k + st.view.cy];
  const th = st.rot * Math.PI / 180 * tiltE, cp = Math.cos(st.tilt * Math.PI / 180 * tiltE), rx = px - W / 2, ry = (py - H / 2) / cp;
  return [(rx * Math.cos(th) + ry * Math.sin(th)) / k + st.view.cx, (-rx * Math.sin(th) + ry * Math.cos(th)) / k + st.view.cy];
}
function pick(d, px, py) { return tiltE > 0.001 ? pickExtruded(d._fr, px, py) : cellAt(F, { ...st.view, W: d.clientWidth, H: d.clientHeight }, px, py); }
function setHover(i, ev, pi) {
  if (i !== hover) { hover = i; hoverPane = pi; hoverAt = performance.now(); frame(); }
  if (!testing) showReadout(select >= 0 ? select : i, ev, pi);
}
function zoomAt(d, px, py, f) {
  const [mx, my] = screenToMap(d, px, py), w1 = Math.max(W_MIN, Math.min(W_MAX, st.view.w * f)), r = st.view.w / w1;
  st.view.cx = mx + (st.view.cx - mx) * r; st.view.cy = my + (st.view.cy - my) * r; st.view.w = w1; frame(); writeHash();
}
/** Gestures, with pointer events only (touch-action: none on the map). Each pointer keeps its own last position. One
 *  pointer pans; two pinch: the map point under the midpoint at the start stays under the moving midpoint and the zoom is
 *  the ratio of finger distances, both measured from the gesture's start (no drift). Whenever a pointer goes down or
 *  lifts, the gesture restarts from the current view and the current positions of the pointers left, so lifting one
 *  finger turns a pinch into a pan with no movement at the lift, and lifting both leaves the view where it is. No
 *  snapping, no inertia, no settle animation. The same anchoring holds in 2.5D (screenToMap is the tilted inverse). */
function bindPane(d) {
  const cv = d.querySelector('canvas.over'), pts = new Map(), pi = +d.dataset.i; let moved = 0, g = null;
  const pos = e => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const restart = () => {
    const P = [...pts.values()];
    if (P.length >= 2) { const [a, b] = P, mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; g = { kind: 'pinch', d0: Math.max(1, Math.hypot(a[0] - b[0], a[1] - b[1])), w0: st.view.w, anchor: screenToMap(d, mid[0], mid[1]) }; }
    else if (P.length === 1) g = { kind: 'pan' }; else g = null;
  };
  cv.addEventListener('pointerdown', e => { if (e.pointerType === 'mouse' && e.button !== 0) return; cv.setPointerCapture(e.pointerId); pts.set(e.pointerId, pos(e)); if (pts.size === 1) moved = 0; gestureDown = pts.size; restart(); });
  cv.addEventListener('pointermove', e => {
    if (!pts.has(e.pointerId)) { if (e.pointerType === 'mouse') setHover(pick(d, ...pos(e)), e, pi); return; }
    const prev = pts.get(e.pointerId), p = pos(e); pts.set(e.pointerId, p);
    if (testing) return;
    if (g?.kind === 'pinch' && pts.size >= 2) {
      const [a, b] = [...pts.values()], mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], dd = Math.hypot(a[0] - b[0], a[1] - b[1]);
      st.view.w = Math.max(W_MIN, Math.min(W_MAX, g.w0 * dd / g.d0));
      const [mx, my] = screenToMap(d, mid[0], mid[1]); st.view.cx += g.anchor[0] - mx; st.view.cy += g.anchor[1] - my;
      moved += 10; frame(); writeHash(); return;
    }
    const dx = p[0] - prev[0], dy = p[1] - prev[1]; moved += Math.abs(dx) + Math.abs(dy);
    if (e.shiftKey && tiltE > 0.5) { st.rot = Math.max(-60, Math.min(60, st.rot + dx * 0.3)); segs(); frame(); writeHash(); return; }
    const [m0x, m0y] = screenToMap(d, 0, 0), [m1x, m1y] = screenToMap(d, dx, dy);
    st.view.cx -= m1x - m0x; st.view.cy -= m1y - m0y; frame(); writeHash();
  });
  const up = e => {
    if (!pts.has(e.pointerId)) return;
    pts.delete(e.pointerId); gestureDown = pts.size; restart();
    if (!pts.size && moved < 6 && e.type === 'pointerup' && !testing) {      // a click or a tap: focus a cell (its readout stays), or let go on the water
      const i = pick(d, ...pos(e)); select = i === select ? -1 : i; hover = e.pointerType === 'mouse' ? i : -1; hoverAt = performance.now();
      showReadout(select, e, pi);
    }
    frame();
  };
  cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up); cv.addEventListener('lostpointercapture', up);
  cv.addEventListener('pointerleave', () => { if (!pts.size) { hover = -1; if (select < 0) $('#readout').hidden = true; frame(); } });
  // wheel and trackpad pinch (ctrl + wheel): zoom about the pointer, never the page
  cv.addEventListener('wheel', e => {
    e.preventDefault(); if (testing) return;
    const k = e.deltaMode ? 0.05 : e.ctrlKey ? 0.01 : 0.0018;
    const p = pos(e); zoomAt(d, p[0], p[1], Math.exp(-e.deltaY * k));
  }, { passive: false });
  // Safari's own pinch-zoom of the page
  for (const t of ['gesturestart', 'gesturechange', 'gestureend']) d.addEventListener(t, e => e.preventDefault(), { passive: false });
}
function showReadout(i, ev, pi = 0) {
  const R = $('#readout');
  if (!(i >= 0)) { R.hidden = true; return; }
  const G = S.G, reg = F.man.regions[F.reg[i]], noun = F.man.noun?.[1] || 'items', pane = st.panes[pi] || st.panes[0], C = coloursFor(pane), hl = C.E.enc.id === 'highlight', pal = C.E.pal;
  const rows = []; for (let g = 0; g < G; g++) if (S.cnt[i * G + g] > 0) rows.push([g, S.cnt[i * G + g]]);
  rows.sort((a, b) => b[1] - a[1]);
  const tot = S.tot[i] || 1, col = g => (!hl ? `rgb(${pal[g].join(',')})` : (g === +C.E.P.lit ? MODES[st.mode].palette.accent : '#888'));
  const order = rows.slice().sort((a, b) => a[0] - b[0]), restC = st.mode === 'light' ? '#d9d3c7' : '#2a3a40';
  R.innerHTML = `<div class="rd-h">${esc(reg?.name || '')}${F.text ? ' · ' + esc((F.text[i] || '').slice(0, 60)) : ''}</div>
    <div class="rd-n">${fmt(F.count[i])} ${noun}${S.rest[i] > 0 && SC.rest_name ? ` · ${fmt(S.rest[i])} ${esc(SC.rest_name)}` : ''}</div>
    <div class="rd-bar">${order.map(([g, v]) => `<i style="width:${(100 * v / tot).toFixed(2)}%;background:${col(g)}"></i>`).join('')}${S.rest[i] > 0 ? `<i style="flex:1;background:${restC}"></i>` : ''}</div>
    <div class="rd-l">${rows.slice(0, 4).map(([g, v]) => `<s style="background:${col(g)}"></s><span>${esc(SC.groups[g].name)}</span><em>${shortCount(Math.round(v))} · ${pct(v / tot, v / tot < 0.1 ? 1 : 0)}</em>`).join('')}
    ${rows.length > 4 ? `<s></s><span class="dim">${rows.length - 4} more groups</span><em>${pct(rows.slice(4).reduce((a, r) => a + r[1], 0) / tot, 1)}</em>` : ''}
    ${!rows.length ? `<s></s><span>none of the groups</span><em></em>` : ''}</div>`;
  R.hidden = false;
  const x = ev?.clientX ?? innerWidth / 2, y = ev?.clientY ?? innerHeight / 2, w = R.offsetWidth, h = R.offsetHeight;
  R.style.left = Math.max(8, Math.min(innerWidth - w - 8, x + 16)) + 'px'; R.style.top = Math.max(8, Math.min(innerHeight - h - 8, y - h - 12 < 60 ? y + 18 : y - h - 12)) + 'px';
}

// ---- the side panel ---------------------------------------------------------------------------------------------------------
function optionsFor(spec) {
  const cat = Object.entries(K.CATEGORICAL).map(([k, v]) => [k, v.name]), ord = Object.entries(K.ORDERED).map(([k, v]) => [k, v.name]);
  if (spec.options === 'categorical') return cat;
  if (spec.options === 'ordered') return ord;
  if (spec.options === 'auto' || spec.options === 'any') return [['auto', 'automatic (quarters or optimised)'], ...ord, ...cat];
  if (spec.options === 'groups') return SC.groups.map((g, i) => [String(i), g.name]);
  return spec.options;
}
function renderSide() {
  const cards = $('#cards'); cards.innerHTML = '';
  const encs = EN.ENCODINGS.filter(e => e.kinds.includes(SC.kind));
  st.panes.slice(0, st.n).forEach((pane, pi) => {
    const enc = EN.byId[pane.enc], P = paramsOf(pane), c = document.createElement('div'); c.className = 'card';
    c.innerHTML = `<div class="card-h"><span class="tag">${LETTERS[pi]}</span><select class="enc" aria-label="Encoding ${LETTERS[pi]}">${encs.map(e => `<option value="${e.id}"${e.id === pane.enc ? ' selected' : ''}>${e.name}</option>`).join('')}</select></div>
      <div class="params">${Object.entries(enc.params).map(([k, spec]) => `<label>${spec.label}</label><select data-k="${k}">${optionsFor(spec).map(([v, l]) => `<option value="${v}"${String(P[k]) === String(v) ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`).join('')}</div>
      <div class="legend"></div>
      <details class="why"><summary>What it carries, what it gives up</summary><dl class="carries">${Object.entries(enc.carries).map(([ch, w]) => `<div><dt>${ch}:</dt> <dd>${w}</dd></div>`).join('')}</dl>
      <p class="sacr">Gives up: ${enc.sacrifices}</p><p class="dim small">${enc.note}</p></details>`;
    c.querySelector('.enc').onchange = e => { pane.enc = e.target.value; pane.P = {}; pane.cache = null; renderSide(); renderEvidence(); renderMultiples(); frame(); writeHash(); };
    c.querySelectorAll('.params select').forEach(s => s.onchange = () => { pane.P[s.dataset.k] = s.value; pane.cache = null; renderSide(); renderEvidence(); if (pi === 0) renderMultiples(); frame(); writeHash(); });
    cards.appendChild(c);
    renderLegend(c.querySelector('.legend'), pane);
  });
  renderFilter(); renderTweaks(); renderPins();
}
let brush = null;
function isoEvents(el, g) {
  el.addEventListener('pointerenter', () => { if (testing) return; setIso(brush !== null ? range(brush, g) : new Set([g])); });
  el.addEventListener('pointerleave', () => { if (brush === null && !testing) setIso(null); });
  el.addEventListener('pointerdown', e => { if (testing) return; e.preventDefault(); brush = g; setIso(new Set([g])); });
}
addEventListener('pointerup', () => {
  if (brush === null) return;
  const iso = hoverIso; brush = null;
  const same = st.lock && iso && st.lock.size === iso.size && [...iso].every(g => st.lock.has(g));
  st.lock = same ? null : iso; hoverIso = null; refreshIso(); writeHash();
});
const range = (a, b) => { const s = new Set(); for (let g = Math.min(a, b); g <= Math.max(a, b); g++) s.add(g); return s; };
function setIso(s) { hoverIso = s; refreshIso(); }
function refreshIso() {
  invalidate();
  const on = currentIso();
  $$('[data-g]').forEach(el => { const g = +el.dataset.g; el.classList.toggle('on', !!on?.has(g)); el.classList.toggle('lock', !!st.lock?.has(g)); });
  frame();
}
const hexSw = (c, pat) => `<svg width="15" height="16" viewBox="-7.5 -8 15 16"><polygon points="0,-7.5 6.5,-3.75 6.5,3.75 0,7.5 -6.5,3.75 -6.5,-3.75" fill="${c}"/>${pat ? `<polygon points="0,-7.5 6.5,-3.75 6.5,3.75 0,7.5 -6.5,3.75 -6.5,-3.75" fill="url(#${pat})"/>` : ''}</svg>`;
const rgbc = c => `rgb(${c.map(x => Math.round(x)).join(',')})`;
function renderLegend(el, pane) {
  const enc = EN.byId[pane.enc], C = coloursFor(pane), E = C.E, G = S.G, tot = S.stats.total || 1, mid = Math.floor(F.n / 2);
  const name = g => esc(SC.groups[g].name), share = g => pct(S.gtot[g] / tot, S.gtot[g] / tot < 0.1 ? 1 : 0);
  let h = '';
  if (enc.legend === 'wheel' || (enc.id === 'composition' && (SC.kind === 'cyclic'))) {
    const cyc = SC.kind === 'cyclic', span = cyc ? 360 : 320, a0 = cyc ? -90 - 15 : -90 + 20, R0 = 34, R1 = 58;
    const pt = (a, r) => [r * Math.cos(a * Math.PI / 180), r * Math.sin(a * Math.PI / 180)];
    h += `<svg width="160" height="150" viewBox="-80 -75 160 150">`;
    for (let g = 0; g < G; g++) {
      const a = a0 + g * span / G, b = a + span / G - 1.2, [x0, y0] = pt(a, R1), [x1, y1] = pt(b, R1), [x2, y2] = pt(b, R0), [x3, y3] = pt(a, R0), [tx, ty] = pt((a + b) / 2, 68);
      h += `<path class="wedge" data-g="${g}" d="M${x0},${y0}A${R1},${R1} 0 0 1 ${x1},${y1}L${x2},${y2}A${R0},${R0} 0 0 0 ${x3},${y3}Z" fill="${rgbc(E.pal[g])}"/>`;
      h += `<text x="${tx}" y="${ty}" font-size="8" fill="#a39d90" text-anchor="middle" dominant-baseline="middle">${esc(SC.groups[g].short.slice(0, 4))}</text>`;
    }
    h += `<text x="0" y="0" font-size="9" fill="#a39d90" text-anchor="middle" dominant-baseline="middle">${cyc ? 'a year' : 'oldest → newest'}</text></svg>`;
  }
  if (enc.legend === 'grid') {
    h += `<div class="lg-grid" style="grid-template-columns: minmax(0,1fr) repeat(5, 18px)"><span>sparse → dense</span>${'<span></span>'.repeat(5)}`;
    for (let g = 0; g < G; g++) { h += `<span class="lg-row" data-g="${g}">${name(g)}</span>`; for (let s = 0; s < 5; s++) h += `<i style="background:${rgbc(EN.withL(E.pal[g], EN.densityL(st.mode, s / 4)))}"></i>`; }
    h += `</div>`;
  } else if (enc.legend === 'arc') {
    const ord = SC.kind === 'cyclic' || SC.kind === 'ordered', gmid = E.neutral(mid);
    h += `<div class="lg-grid" style="grid-template-columns: minmax(0,1fr) 18px 18px 18px"><span>certain → uncertain</span><span></span><span></span><span></span>`;
    for (let g = 0; g < G; g++) {
      let m2; if (ord) { const q = Math.floor(g * 4 / G), lo = Math.round(q * G / 4), hi = Math.round((q + 1) * G / 4); let A = [0, 0, 0]; for (let k = lo; k < hi; k++) { const o = K.rgbToOklab(E.pal[k]); A = A.map((v, j) => v + o[j] / (hi - lo)); } m2 = EN.withC(K.oklabToRgb(A), 0.75); } else m2 = EN.withC(E.pal[g], 0.45);
      h += `<span class="lg-row" data-g="${g}">${name(g)}</span><i style="background:${rgbc(E.pal[g])}"></i><i style="background:${rgbc(EN.mix(gmid, m2, 0.8))}"></i><i style="background:${rgbc(EN.mix(gmid, EN.withC(E.pal[g], 0.2), 0.3))}"></i>`;
    }
    h += `</div>`;
  } else {
    for (let g = 0; g < G; g++) {
      const c = enc.id === 'highlight' ? (g === +E.P.lit ? E.accent : E.dim(mid)) : enc.groupColour(g, S, E);
      const pat = enc.id === 'texture' ? patternDef(g, enc, E) : null;
      h += `<div class="lg-row" data-g="${g}">${hexSw(rgbc(c), pat)}<span class="nm">${name(g)}</span><span class="pc">${share(g)}</span></div>`;
    }
  }
  if (SC.rest_name) { const rs = S.rest.reduce((a, b) => a + b, 0); h += `<div class="lg-row" style="cursor:default">${hexSw(rgbc(E.neutral(mid)))}<span class="nm">${esc(SC.rest_name)} (the ground)</span><span class="pc">${pct(rs / (tot + rs))}</span></div>`; }
  h += `<p class="lg-hint">Hover to isolate, click to keep, drag to brush a range.</p>`;
  el.innerHTML = h;
  el.querySelectorAll('[data-g]').forEach(x => isoEvents(x, +x.dataset.g));
  $$('[data-g]').forEach(x => { const g = +x.dataset.g, on = currentIso(); x.classList.toggle('on', !!on?.has(g)); x.classList.toggle('lock', !!st.lock?.has(g)); });
}
/** SVG pattern defs for the texture legend (one hidden <svg> holds them) */
function patternDef(g, enc, E) {
  const kind = enc.patterns[g % enc.patterns.length]; if (kind === 'none') return null;
  const id = `pt-${kind}-${st.mode}`, defs = $('#patdefs'); if (defs.querySelector('#' + id)) return id;
  const L = K.toLch(E.pal[g])[0], ink = st.mode === 'light' || L > 0.62 ? 'rgba(40,36,30,.7)' : 'rgba(255,255,255,.7)', S0 = 5;
  const body = { diag: `<path d="M0,${S0} L${S0},0" stroke="${ink}" stroke-width="1.2"/>`, anti: `<path d="M0,0 L${S0},${S0}" stroke="${ink}" stroke-width="1.2"/>`, horiz: `<path d="M0,2.5 H${S0}" stroke="${ink}" stroke-width="1.2"/>`, vert: `<path d="M2.5,0 V${S0}" stroke="${ink}" stroke-width="1.2"/>`,
    cross: `<path d="M0,${S0} L${S0},0 M0,0 L${S0},${S0}" stroke="${ink}" stroke-width="1"/>`, grid: `<path d="M0,2.5 H${S0} M2.5,0 V${S0}" stroke="${ink}" stroke-width="1"/>`, dots: `<circle cx="2.5" cy="2.5" r="0.9" fill="${ink}"/>`, big: `<circle cx="2.5" cy="2.5" r="1.5" fill="${ink}"/>`,
    ring: `<circle cx="2.5" cy="2.5" r="1.4" fill="none" stroke="${ink}" stroke-width="0.7"/>`, tri: `<path d="M2.5,1 L4,4 L1,4 Z" fill="${ink}"/>`, dash: `<path d="M0.8,2.5 H2.6" stroke="${ink}" stroke-width="1.2"/>` }[kind] || '';
  defs.insertAdjacentHTML('beforeend', `<pattern id="${id}" width="${S0}" height="${S0}" patternUnits="userSpaceOnUse">${body}</pattern>`); return id;
}
function renderFilter() {
  const f = $('#filter'); if (SC.kind !== 'overlay') { f.hidden = true; return; }
  f.hidden = false; const B = SC.bins.length;
  f.innerHTML = `<div class="row" style="justify-content:space-between"><b>Filter: published</b><span id="binlab" class="num"></span></div>
    <input type="range" id="b0" min="0" max="${B - 1}" value="${st.bins[0]}" aria-label="From"><input type="range" id="b1" min="0" max="${B - 1}" value="${st.bins[1]}" aria-label="To">
    <p class="dim small">The second overlay: works outside the range fall to the ground; inside, the field is the hue.</p>`;
  const lab = () => { $('#binlab').textContent = `${SC.bins[st.bins[0]].name} to ${SC.bins[st.bins[1]].name}`; };
  lab();
  const on = () => { let a = +$('#b0').value, b = +$('#b1').value; if (a > b) [a, b] = [b, a]; st.bins = [a, b]; lab(); prepareS(); renderNumbers(); frame(); writeHash(); };
  $('#b0').oninput = on; $('#b1').oninput = on;
}
function renderNumbers() {
  const s = S.stats, n = s.n;
  const box = (v, l, t = '') => `<div class="stat" title="${t}"><b>${v}</b><span>${l}</span></div>`;
  $('#numbers').innerHTML = [
    box(fmt(n), 'cells in this patch'),
    box(pct(s.pure / n), 'hold one group only', 'cells whose items are all in one group'),
    box(pct(s.mixed / n), 'hold two or more', 'mixed cells: a single colour hides the rest'),
    box(pct(s.weak / n), 'top group under half', 'mixed cells where even the largest group is under 50%: any "dominant" colour misleads here'),
    box(s.medGroups, 'groups in a typical cell', 'median number of groups present, among cells with any'),
    s.empty ? box(pct(s.empty / n), 'none of the groups', 'cells with only the rest (the ground)') : '',
    box(`${pct(s.largest, 1)} / ${pct(s.smallest, s.smallest < 0.01 ? 2 : 1)}`, 'largest / smallest group', `the largest group is ${Math.round(s.skew)} times the smallest`),
  ].join('');
  const twelve = (SC.kind === 'cyclic' || SC.kind === 'ordered') && S.G >= 10;
  $('#sc-note').innerHTML = `<b>${SC.real ? 'Real data.' : 'Simulated.'}</b> ${esc(SC.note)}${twelve ? ' <button id="vs12" class="small">Compare: the best twelve hues against quarters as hue</button>' : ''}`;
  if (twelve) $('#vs12').onclick = () => { st.n = Math.max(2, st.n); st.panes[0] = { enc: 'dominant', P: { palette: 'maxmin', share: 'none' } }; st.panes[1] = { enc: 'months', P: { palette: 'quarters' } }; st.view.w = Math.max(st.view.w, 6); invalidate(); segs(); renderAll(); $('#evidence').scrollIntoView({ behavior: 'smooth' }); };
}

// ---- time: brush and scrubber with play ----------------------------------------------------------------------------------
function renderTime() {
  const el = $('#time'), ord = SC.kind === 'cyclic' || SC.kind === 'ordered';
  el.hidden = !ord; if (!ord) return;
  const G = S.G, t = st.time;
  el.innerHTML = `<button id="tplay" class="small" aria-label="Play">${playT ? 'Pause' : 'Play'}</button>
    <input type="range" id="tm" min="0" max="${G - 1}" step="1" value="${t ? t.m : G - 1}" aria-label="Up to">
    <output id="tml" class="num"></output>
    <div class="seg small" id="tmode"><button data-v="cumulative" title="Everything up to this step: the map fills in">up to</button><button data-v="single" title="This step alone">only</button></div>
    <button id="toff" class="small" ${t ? '' : 'disabled'}>All</button>`;
  const lab = () => { $('#tml').textContent = st.time ? `${st.time.mode === 'single' ? '' : 'up to '}${SC.groups[st.time.m].name}` : 'all steps'; $$('#tmode button').forEach(b => b.setAttribute('aria-pressed', String((st.time?.mode || 'cumulative') === b.dataset.v))); };
  const set = (m, mode = st.time?.mode || 'cumulative') => { st.time = { m, mode }; $('#tm').value = m; $('#toff').disabled = false; lab(); refreshIso(); writeHash(); };
  $('#tm').oninput = e => set(+e.target.value);
  $$('#tmode button').forEach(b => b.onclick = () => set(st.time?.m ?? 0, b.dataset.v));
  $('#toff').onclick = () => { stopPlay(); st.time = null; $('#tm').value = G - 1; $('#toff').disabled = true; lab(); refreshIso(); writeHash(); };
  $('#tplay').onclick = () => { if (playT) { stopPlay(); return; } const m0 = !st.time || st.time.m >= G - 1 ? 0 : st.time.m + 1; set(m0); $('#tplay').textContent = 'Pause'; playT = setInterval(() => { const m = st.time.m + 1; if (m >= G) { stopPlay(); return; } set(m); }, 700); };
  lab();
}
function stopPlay() { clearInterval(playT); playT = 0; const b = $('#tplay'); if (b) b.textContent = 'Play'; }

// ---- small multiples: one tiny map per group, in pane A's colours --------------------------------------------------------
let multT = 0;
function renderMultiples() {
  clearTimeout(multT);
  multT = setTimeout(() => {
    const host = $('#multiples'), pane = st.panes[0]; if (!pane || !S) return;
    const G = S.G, E0 = envFor(pane, null), th = themeFor(st.mode, false), b = F.box, Wc = 168, Hc = Math.round(Wc * Math.min(1.1, (b[3] - b[1] + 6) / (b[2] - b[0] + 6))), dpr = 2;
    const w = SQ3 * 0.94 * Math.min(Wc / (b[2] - b[0] + 4), Hc / (b[3] - b[1] + 4)), v = { cx: (b[0] + b[2]) / 2, cy: (b[1] + b[3]) / 2, w, W: Wc, H: Hc, dpr };
    host.innerHTML = '';
    for (let g = 0; g < G; g++) {
      const fig = document.createElement('figure'), cv = document.createElement('canvas'); cv.width = Wc * dpr; cv.height = Hc * dpr; cv.style.width = Wc + 'px'; cv.style.height = Hc + 'px';
      const E = { ...E0, iso: new Set([g]) };
      draw(cv.getContext('2d'), F, th, v, { highlight: false, labels: false, thumbs: false, colour: i => EN.isolated(i, S, E, E.enc.id === 'highlight' ? (() => E.accent) : E.enc.groupColour) });
      fig.innerHTML = `<figcaption><span style="background:${rgbc(E.enc.id === 'highlight' ? E.accent : E.enc.groupColour(g, S, E))}"></span>${esc(SC.groups[g].name)} · ${pct(S.gtot[g] / (S.stats.total || 1), 1)}</figcaption>`;
      fig.prepend(cv); fig.dataset.g = g; isoEvents(fig, g); host.appendChild(fig);
    }
  }, 60);
}

// ---- evidence: palettes, matrices, sizes ---------------------------------------------------------------------------------
function renderEvidence() {
  const seen = new Set(), out = [];
  for (const pane of st.panes.slice(0, st.n)) {
    const C = coloursFor(pane), id = C.E.palId; if (C.E.enc.id === 'highlight' || seen.has(id)) continue; seen.add(id);
    const hex = C.E.palHex, rgb = C.E.pal, names = rgb.map(K.colourName), G = rgb.length, short = g => esc(SC.groups[g].short);
    const mats = K.SIMS.map(s => {
      const sim = rgb.map(c => K.simulate(c, s));
      let t = `<table class="mat"><caption>${s === 'none' ? 'normal vision' : s + 'ia'}</caption><tr><th></th>${rgb.map((c, g) => `<th><i style="background:${rgbc(sim[g])}"></i>${short(g).slice(0, 3)}</th>`).join('')}</tr>`;
      for (let a = 0; a < G; a++) { t += `<tr><th><i style="background:${rgbc(sim[a])}"></i>${short(a).slice(0, 3)}</th>`; for (let b = 0; b < G; b++) { if (a === b) { t += '<td></td>'; continue; } const d = K.dE(sim[a], sim[b]); t += `<td class="${d < 5 ? 'bad' : d < st.thr ? 'warn' : d < 20 ? 'ok' : 'good'}" data-pair="${a},${b}">${d.toFixed(0)}</td>`; } t += '</tr>'; }
      return t + '</table>';
    }).join('');
    const fails = failingPairs(rgb);
    const adj = SC.kind === 'cyclic' || SC.kind === 'ordered' ? `<div class="mins">Neighbours in order, smallest ΔE: <b>${Math.min(...rgb.slice(1).map((c, i) => K.dE(c, rgb[i])), ...(SC.kind === 'cyclic' ? [K.dE(rgb[0], rgb[rgb.length - 1])] : [])).toFixed(1)}</b></div>` : '';
    const dup = [...new Set(names.filter((x, i) => names.indexOf(x) !== i))];
    out.push(`<div class="pal"><div class="pal-h">${esc(C.E.palName)} · ${st.mode === 'dark' ? 'Deep field' : 'Atlas'} · ${G} colours</div>
      <div class="sw">${hex.map((h, g) => `<div><i style="background:${h}"></i>${short(g)}<br>${names[g]} · ${h}</div>`).join('')}</div>
      <div class="mins">Worst pair, ΔE<sub>OK</sub>: ${K.SIMS.map(s => { const [d, a, b] = K.minPair(rgb, s); return `${s === 'none' ? 'normal' : s} <b>${d.toFixed(1)}</b> (${short(a)} / ${short(b)})`; }).join(' · ')}</div>${adj}
      <div class="mins">${dup.length ? `Shared names: ${dup.join(', ')}.` : 'Every colour has its own basic name.'}</div>
      <div class="mins fails">${fails.length ? `<b>${fails.length} pairs under ΔE ${st.thr}</b> in some vision (click one to light both on the map): ` + fails.map(([a, b, d, s]) => `<button class="pair small" data-pair="${a},${b}">${short(a)} / ${short(b)} ${d.toFixed(1)}${s === 'none' ? '' : ' ' + s}</button>`).join(' ') : `No pair under ΔE ${st.thr} in any of the four visions.`}</div>
      <details><summary>Pairwise ΔE<sub>OK</sub>, four visions</summary><div class="mats">${mats}</div></details>
      <div class="sizes" data-pal="${id}"></div>
      <p class="dim small">${K.CATEGORICAL[id]?.note || K.ORDERED[id]?.note || ''}</p></div>`);
    queueMicrotask(() => sizeDemo($(`.sizes[data-pal="${id}"]`), rgb, fails));
  }
  $('#pal-ev').innerHTML = out.join('') || '<p class="dim">The highlight uses one colour: the mode\'s accent.</p>';
  $$('#pal-ev [data-pair]').forEach(b => b.onclick = () => { const [a, c] = b.dataset.pair.split(',').map(Number); st.lock = new Set([a, c]); refreshIso(); writeHash(); $('#stage').scrollIntoView({ behavior: 'smooth' }); });
  $('#thr').value = st.thr;
  howMany();
}
/** hexagons of every colour at 2, 4, 8 and 16 px wide on both grounds, a random mosaic, then the worst pair checkered */
function sizeDemo(el, rgb, fails) {
  if (!el) return;
  const sizes = [2, 4, 8, 16], cols = 30, rows = 5, dpr = 2, grounds = [['Deep field', '#04070b'], ['Atlas', '#f3f0e9']];
  const pair = fails[0] ? [fails[0][0], fails[0][1]] : [0, 1];
  el.innerHTML = `<div class="dim small">Smallest size: the same colours as hexagons 2, 4, 8 and 16 px wide; top a random mosaic, bottom row only the worst pair (${esc(SC.groups[pair[0]].short)} and ${esc(SC.groups[pair[1]].short)}) alternating. Where the bottom row looks like one colour, that pair is lost at that size.</div>`;
  for (const [gname, bg] of grounds) {
    const row = document.createElement('div'); row.className = 'sizerow';
    for (const wpx of sizes) {
      const R = wpx / SQ3, dx = wpx, dy = 1.5 * R, W = Math.ceil(cols * dx + dx), H = Math.ceil((rows + 1.3) * dy + R * 2 + 4), cv = document.createElement('canvas');
      cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + 'px'; cv.style.height = H + 'px'; const c = cv.getContext('2d'); c.scale(dpr, dpr);
      c.fillStyle = bg; c.fillRect(0, 0, W, H); let seed = 11 + wpx;
      const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
      const hex = (x, y, col) => { c.fillStyle = rgbc(col); c.beginPath(); for (let q = 0; q < 6; q++) { const a = Math.PI / 180 * (60 * q - 30); q ? c.lineTo(x + R * Math.cos(a), y + R * Math.sin(a)) : c.moveTo(x + R * Math.cos(a), y + R * Math.sin(a)); } c.closePath(); c.fill(); };
      for (let r = 0; r < rows; r++) for (let q = 0; q < cols; q++) hex(R + q * dx + (r % 2) * dx / 2, R + r * dy, rgb[Math.floor(rnd() * rgb.length)]);
      for (let q = 0; q < cols; q++) hex(R + q * dx, R + (rows + 0.6) * dy + 2, rgb[pair[q % 2]]);
      const fig = document.createElement('figure'); fig.appendChild(cv); fig.insertAdjacentHTML('beforeend', `<figcaption>${wpx} px · ${gname}</figcaption>`); row.appendChild(fig);
    }
    el.appendChild(row);
  }
}
let howDone = '';
/** how many colours can a palette hold: the optimiser's worst pair for 3 to 14 colours, normal and worst colour-blind */
function howMany() {
  const key = st.mode; if (howDone === key) return; howDone = key;
  const el = $('#howmany'); el.innerHTML = '<p class="dim small">Measuring…</p>';
  setTimeout(() => {
    const P = MODES[st.mode].palette, gr = [P.water, P.land, P.space], rows = [];
    for (let n = 3; n <= 14; n++) {
      const r = [n];
      for (const kind of ['optimised', 'maxmin']) { const p = K.categorical(kind, n, st.mode, gr).map(K.hexToRgb); const nm = K.minPair(p, 'none')[0], cv = Math.min(...['protan', 'deutan', 'tritan'].map(s => K.minPair(p, s)[0])); r.push(nm, cv); }
      rows.push(r);
    }
    const cell = d => `<td class="${d < 5 ? 'bad' : d < 10 ? 'warn' : d < 20 ? 'ok' : 'good'}">${d.toFixed(1)}</td>`;
    el.innerHTML = `<table class="mat wide"><caption>${st.mode === 'dark' ? 'Deep field' : 'Atlas'}: worst pair ΔE<sub>OK</sub> of the best palette the optimiser finds for n colours</caption>
      <tr><th>n</th><th>one name each: normal</th><th>colour-blind (worst of three)</th><th>ΔE only: normal</th><th>colour-blind</th></tr>
      ${rows.map(r => `<tr><th>${r[0]}</th>${r.slice(1).map(cell).join('')}</tr>`).join('')}</table>`;
  }, 30);
}

// ---- self-test -------------------------------------------------------------------------------------------------------------
const TKEY = 'hexmap-color-test';
const results = () => { try { return JSON.parse(localStorage.getItem(TKEY) || '[]'); } catch { return []; } };
function startTest() {
  const pane = st.panes[0], C = coloursFor(pane), w = +$('#tw').value, cand = [];
  for (let i = 0; i < F.n; i++) if (S.dom[i] >= 0 && S.share[i] >= 0.6 && S.cover[i] >= 0.3) cand.push(i);
  if (cand.length < 8) { toast('Not enough clear cells in this scenario for a test'); return; }
  st.lock = null; hoverIso = null; st.time = null; stopPlay(); if (st.tilt3d) setTilt(false);
  testing = { trials: [], i: 0, w, key: `${C.E.enc.name} · ${C.E.enc.id === 'highlight' ? 'accent' : C.E.palName} · ${st.mode === 'dark' ? 'Deep field' : 'Atlas'} · ${SC.name} · ${w} px`, cand, n: 8 };
  invalidate(); renderTestUI(); nextTrial();
}
function nextTrial() {
  const T = testing; if (T.i >= T.n) { finishTest(); return; }
  let seed = Date.now() % 100000 + T.i * 7919; const r = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const cell = T.cand[Math.floor(r() * T.cand.length)]; T.cell = cell; T.t0 = performance.now();
  st.view.cx = F.x[cell] + (r() - 0.5) * 6; st.view.cy = F.y[cell] + (r() - 0.5) * 6; st.view.w = T.w;
  $('#testq').textContent = `Trial ${T.i + 1} of ${T.n}: which ${SC.kind === 'cyclic' ? 'month' : SC.kind === 'ordered' ? 'period' : 'group'} holds most of the marked cell (pane A)?`;
  frame();
}
function answer(g) {
  const T = testing; if (!T) return;
  T.trials.push({ cell: T.cell, truth: S.dom[T.cell], answer: g, ok: g === S.dom[T.cell], ms: Math.round(performance.now() - T.t0) });
  T.i++; nextTrial();
}
function finishTest() {
  const T = testing, ok = T.trials.filter(t => t.ok).length, ms = T.trials.map(t => t.ms).sort((a, b) => a - b)[T.trials.length >> 1];
  const all = results(); all.push({ key: T.key, when: new Date().toISOString(), n: T.trials.length, ok, medianMs: ms, trials: T.trials }); localStorage.setItem(TKEY, JSON.stringify(all));
  testing = null; invalidate(); renderTestUI(); frame(); toast(`${ok} of ${T.trials.length} right, median ${(ms / 1000).toFixed(1)} s`);
}
function renderTestUI() {
  const el = $('#testbox'), pane = st.panes[0];
  if (testing) {
    const C = coloursFor(pane), E = C.E;
    el.innerHTML = `<p id="testq"></p><div class="answers">${SC.groups.map((g, i) => `<button class="ans" data-a="${i}">${hexSw(rgbc(E.enc.id === 'highlight' ? (i === +E.P.lit ? E.accent : E.dim(0)) : E.enc.groupColour(i, S, E)))} ${esc(g.short)}</button>`).join('')}</div><button id="tstop" class="small">Stop</button>`;
    el.querySelectorAll('.ans').forEach(b => b.onclick = () => answer(+b.dataset.a)); $('#tstop').onclick = () => { testing = null; invalidate(); renderTestUI(); frame(); };
    return;
  }
  const R = results(), agg = new Map();
  for (const r of R) { const a = agg.get(r.key) || { n: 0, ok: 0, ms: [] }; a.n += r.n; a.ok += r.ok; a.ms.push(...r.trials.map(t => t.ms)); agg.set(r.key, a); }
  el.innerHTML = `<div class="row"><button id="tstart">Start: 8 trials with pane A</button><label class="sel">Hexagons <select id="tw"><option value="4">4 px</option><option value="8" selected>8 px</option><option value="16">16 px</option><option value="32">32 px</option></select></label>
      <button id="texport" class="small">Export results</button><button id="tclear" class="small">Clear</button></div>
    ${agg.size ? `<table class="res"><tr><th>encoding · palette · mode · question · size</th><th>trials</th><th>right</th><th>median time</th></tr>${[...agg].map(([k, a]) => { a.ms.sort((x, y) => x - y); return `<tr><td>${esc(k)}</td><td>${a.n}</td><td>${pct(a.ok / a.n)}</td><td>${(a.ms[a.ms.length >> 1] / 1000).toFixed(1)} s</td></tr>`; }).join('')}</table>` : '<p class="dim small">No results yet. They stay in this browser only.</p>'}`;
  $('#tstart').onclick = startTest; $('#tclear').onclick = () => { if (confirm('Clear all test results in this browser?')) { localStorage.removeItem(TKEY); renderTestUI(); } };
  $('#texport').onclick = () => download('hexmap-color-test.json', JSON.stringify(results(), null, 1));
}

// ---- pins and tweaks ------------------------------------------------------------------------------------------------------
const PKEY = 'hexmap-color-pins';
function pins() { if (!st.pins) { try { st.pins = JSON.parse(localStorage.getItem(PKEY) || 'null'); } catch { st.pins = null; } if (!st.pins) st.pins = NOTES.STARTER_PINS.map(p => ({ ...p, starter: true })); } return st.pins; }
const savePins = () => { localStorage.setItem(PKEY, JSON.stringify(st.pins)); writeHash(); };
function renderPins() {
  const el = $('#pinlist'); const P = pins();
  el.innerHTML = P.map((p, j) => `<div class="pinrow"><div class="ph"><button class="go small" data-j="${j}">Go</button><span class="who">${esc(p.title || p.s.fx + ' · ' + p.s.sc)}${p.starter ? ' <span class="dim">(designer)</span>' : ''}</span><button class="del small" data-j="${j}" aria-label="Delete pin">×</button></div><div class="pn" data-j="${j}" title="Click to edit">${esc(p.note || '')}</div></div>`).join('') || '<p class="dim small">No pins.</p>';
  el.querySelectorAll('.go').forEach(b => b.onclick = () => goPin(P[+b.dataset.j]));
  el.querySelectorAll('.del').forEach(b => b.onclick = () => { P.splice(+b.dataset.j, 1); savePins(); renderPins(); });
  el.querySelectorAll('.pn').forEach(d => d.onclick = () => { const p = P[+d.dataset.j], t = prompt('Note for this pin', p.note || ''); if (t !== null) { p.note = t; savePins(); renderPins(); } });
}
async function goPin(p) {
  const s = JSON.parse(JSON.stringify(p.s)), fxChanged = s.fx !== st.fx;
  stopPlay(); Object.assign(st, s); st.lock = s.lock ? new Set(s.lock) : null; invalidate(); segs();
  if (fxChanged) { raws.clear(); if (s.view) st.view = s.view; await openFixture(); }
  else { SC = GJ.scenarios.find(x => x.id === st.sc) || GJ.scenarios[0]; RAW = await loadScenarioRaw(SC); prepareS(); }
  if (!st.view || !(st.view.w > 0) || st.view.fx !== st.fx) { const b = F.box; st.view = { fx: st.fx, cx: (b[0] + b[2]) / 2, cy: (b[1] + b[3]) / 2, w: fitW() }; }
  if (st.tilt3d) { tiltE = 0; setTilt(true); } else tiltE = 0;
  $('#sc').value = st.sc; renderAll();
}
function renderTweaks() {
  const el = $('#tweaks'); if (el.dataset.done) { el.querySelectorAll('input').forEach(i => { i.value = EN.TW[i.dataset.k]; i.nextElementSibling.textContent = EN.TW[i.dataset.k]; }); return; }
  el.dataset.done = 1;
  el.innerHTML = EN.TW_SPEC.map(([k, l, a, b, s]) => `<div class="tw"><label for="tw-${k}">${l}</label><input id="tw-${k}" type="range" min="${a}" max="${b}" step="${s}" value="${EN.TW[k]}" data-k="${k}"><output>${EN.TW[k]}</output></div>`).join('');
  el.querySelectorAll('input').forEach(i => i.oninput = () => { EN.TW[i.dataset.k] = +i.value; i.nextElementSibling.textContent = i.value; invalidate(); frame(); writeHash(); });
}

// ---- controls ------------------------------------------------------------------------------------------------------------
function segs() {
  const set = (id, v) => $$(`#${id} button`).forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === String(v))));
  set('view', st.tilt3d ? 'tilt' : 'flat'); set('npanes', st.n); set('dpr', st.dpr);
  $('#tiltbar').hidden = !st.tilt3d; document.body.dataset.mode = st.mode;
  $('#tilt').value = st.tilt; $('#tiltv').textContent = st.tilt + '°'; $('#rot').value = st.rot; $('#rotv').textContent = Math.round(st.rot) + '°';
  $('#hsrc').value = st.hsrc; $('#hscale').value = st.hscale; $('#hmax').value = st.hmax; $('#hstack').value = st.hstack; $('#pics').checked = st.pics; $('#names').checked = st.names; $('#cvd').value = st.cvd;
}
function setTilt(on) { st.tilt3d = on; tiltAnim = { t0: performance.now(), from: tiltE, to: on ? 1 : 0 }; segs(); frame(); writeHash(); }
function download(name, text) { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], { type: 'application/json' })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); }
function controls() {
  $('#fx').onchange = async e => { stopPlay(); st.fx = e.target.value; st.view = null; st.sc = ''; raws.clear(); await openFixture(); };
  $('#sc').onchange = async e => { stopPlay(); st.sc = e.target.value; await openScenario(true); };
  $('#mode').onclick = () => { st.mode = st.mode === 'dark' ? 'light' : 'dark'; invalidate(); segs(); renderSide(); renderEvidence(); renderMultiples(); frame(); writeHash(); };
  $$('#view button').forEach(b => b.onclick = () => setTilt(b.dataset.v === 'tilt'));
  $$('#npanes button').forEach(b => b.onclick = () => { st.n = +b.dataset.v; while (st.panes.length < st.n) st.panes.push({ enc: DEFAULTS[SC.kind][st.panes.length][0], P: { ...DEFAULTS[SC.kind][st.panes.length][1] } }); segs(); renderSide(); renderEvidence(); layout(); frame(); writeHash(); });
  $$('#dpr button').forEach(b => b.onclick = () => { st.dpr = +b.dataset.v; segs(); sizeCanvases(); frame(); writeHash(); });
  const mid = () => { const d = $('.pane'); return [d, d.clientWidth / 2, d.clientHeight / 2]; };
  $('#zoom').oninput = e => { const [d, x, y] = mid(); zoomAt(d, x, y, fromU(+e.target.value / 1000) / st.view.w); };
  $('#zin').onclick = () => { const [d, x, y] = mid(); zoomAt(d, x, y, 1.5); };
  $('#zout').onclick = () => { const [d, x, y] = mid(); zoomAt(d, x, y, 1 / 1.5); };
  $('#tilt').oninput = e => { st.tilt = +e.target.value; segs(); frame(); writeHash(); };
  $('#rot').oninput = e => { st.rot = +e.target.value; segs(); frame(); writeHash(); };
  for (const id of ['hsrc', 'hscale', 'hmax', 'hstack']) $('#' + id).onchange = e => { st[id] = e.target.value; frame(); writeHash(); };
  $('#pics').onchange = e => { st.pics = e.target.checked; themeCache.clear(); frame(); writeHash(); };
  $('#names').onchange = e => { st.names = e.target.checked; frame(); writeHash(); };
  $('#cvd').onchange = e => { st.cvd = e.target.value; layout(); frame(); writeHash(); };
  $('#thr').onchange = e => { st.thr = +e.target.value; renderEvidence(); frame(); writeHash(); };
  $('#copylink').onclick = async () => { writeHash(); await sleep(300); try { await navigator.clipboard.writeText(location.href); toast('Link copied'); } catch { toast(location.href); } };
  $('#pin').onclick = () => { const note = prompt('A note for this pin (what to look at)', ''); if (note === null) return; pins().unshift({ title: `${F.man.title.split(':')[0]} · ${SC.name} · ${st.view.w.toFixed(1)} px${st.tilt3d ? ' · 2.5D' : ''}`, note, s: snapshot() }); savePins(); renderPins(); toast('Pinned (kept in this browser and in the link)'); };
  $('#pexport').onclick = () => download('hexmap-color-pins.json', JSON.stringify(pins(), null, 1));
  $('#pimport').onchange = async e => { const f = e.target.files[0]; if (!f) return; try { const a = JSON.parse(await f.text()); if (Array.isArray(a)) { st.pins = [...a, ...pins()]; savePins(); renderPins(); toast(`${a.length} pins imported`); } } catch { toast('Not a pins file'); } };
  $('#copyjson').onclick = async () => { const t = JSON.stringify({ scenario: `${st.fx}/${st.sc}`, mode: st.mode, panes: st.panes.slice(0, st.n).map(p => ({ encoding: p.enc, params: paramsOf(p) })), tweaks: EN.TW, height: { source: st.hsrc, scale: st.hscale, tallest: +st.hmax, columns: st.hstack } }, null, 1); $('#copybox').hidden = false; $('#copybox').value = t; try { await navigator.clipboard.writeText(t); toast('JSON copied'); } catch { $('#copybox').select(); } };
  $('#twreset').onclick = () => { Object.assign(EN.TW, TW0); renderTweaks(); invalidate(); frame(); writeHash(); };
  addEventListener('keydown', e => {
    if (e.target.closest('input, select, textarea')) return; const d = $('.pane'); if (!d) return;
    if (testing && /^[0-9]$/.test(e.key)) { answer((+e.key + 9) % 10); return; }
    if (e.key === '+' || e.key === '=') zoomAt(d, d.clientWidth / 2, d.clientHeight / 2, 1.25);
    else if (e.key === '-') zoomAt(d, d.clientWidth / 2, d.clientHeight / 2, 0.8);
    else if (e.key === 't' || e.key === 'T') setTilt(!st.tilt3d);
    else if (e.key === ' ' && $('#tplay') && !$('#time').hidden) { e.preventDefault(); $('#tplay').click(); }
    else if (e.key.startsWith('Arrow')) { const k = st.view.w / SQ3, s = 80 / k; if (e.key === 'ArrowLeft') st.view.cx -= s; if (e.key === 'ArrowRight') st.view.cx += s; if (e.key === 'ArrowUp') st.view.cy -= s; if (e.key === 'ArrowDown') st.view.cy += s; frame(); writeHash(); }
    else if (e.key === 'Escape') { select = -1; st.lock = null; $('#readout').hidden = true; refreshIso(); }
  });
  let rt = 0; addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(() => { layout(); frame(); }, 120); });
}
function toast(t) { const el = $('#toast'); el.textContent = t; el.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => { el.hidden = true; }, 2600); }

// ---- the written parts and the contact sheets -------------------------------------------------------------------------------
function renderNotes() {
  $('#rec-body').innerHTML = NOTES.RECOMMENDATION; $('#notes-body').innerHTML = NOTES.NOTES;
  $('#qlist').innerHTML = NOTES.QUESTIONS.map(q => `<li>${q}</li>`).join('');
}
async function renderSheets() {
  const el = $('#sheets');
  try {
    const idx = JSON.parse(new TextDecoder().decode(await getBytes(SHOTS + 'sheets/index.json')));
    el.innerHTML = idx.map(s => `<figure><figcaption>${esc(s.caption)}</figcaption><a href="${SHOTS}sheets/${s.file}" target="_blank"><img loading="lazy" decoding="async" src="${SHOTS}sheets/${s.file}" width="${s.w}" height="${s.h}" alt="${esc(s.caption)}"></a></figure>`).join('');
  } catch (e) { el.innerHTML = '<p class="dim">Contact sheets not built yet.</p>'; }
}

// ---- start ---------------------------------------------------------------------------------------------------------------
readHash();
$('#fx').value = st.fx;
segs(); controls(); renderNotes(); renderTestUI();
if (st.tilt3d) tiltE = 1;
await openFixture();
renderSheets();
window.study = { st, toMap: (pi, x, y) => screenToMap($$('.pane')[pi], x, y), get F() { return F; }, get S() { return S; }, frame, drawAll, setTilt, ready: true, setView: v => { Object.assign(st.view, v); frame(); }, frameNow: () => drawAll(), K, EN, get lastMs() { return lastMs; }, PROF, setHover: (i, pi = 0) => { hover = i; hoverPane = pi; hoverAt = performance.now() - 200; drawAll(); }, goPin };
