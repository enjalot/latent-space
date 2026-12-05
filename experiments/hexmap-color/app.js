/** The colour study page: real patches of map, a scenario (groups with a count per cell), one to four encodings side
 *  by side at one view, flat or extruded. The renderer is the first study's (base/render.js, with a colour hook); the
 *  encodings are encodings.js; colour science is colour.js; the 2.5D view is extrude.js. */
import { loadFixture, draw, cellAt, shortCount } from './base/render.js';
import { toU, fromU, W_MIN, W_MAX, SQ3, ramp } from './base/keyframes.js';
import deep from './base/themes/deep-field.js';
import atlas from './base/themes/atlas.js';
import * as K from './colour.js';
import * as EN from './encodings.js';
import { drawExtruded, pickExtruded } from './extrude.js';

const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const BASE = document.documentElement.dataset.fixtures;
const MODES = { dark: deep, light: atlas };
const fmt = n => Math.round(n).toLocaleString('en-US'), pct = (x, d = 0) => (100 * x).toFixed(d) + '%';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const LETTERS = 'ABCD';
const DEFAULTS = {
  cyclic: [['months', { palette: 'stepped' }], ['months', { palette: 'quarters' }], ['vsup', {}], ['dominant', { palette: 'optimised' }]],
  ordered: [['months', { palette: 'seq', stat: 'mean' }], ['months', { palette: 'quarters' }], ['vsup', {}], ['dominant', { palette: 'optimised' }]],
  unordered: [['dominant', { palette: 'optimised' }], ['bivariate', {}], ['vsup', {}], ['dominant', { palette: 'tableau', share: 'none' }]],
  subset: [['highlight', {}], ['dominant', { palette: 'okabe' }], ['bivariate', {}], ['vsup', {}]],
  overlay: [['dominant', { palette: 'optimised' }], ['vsup', {}], ['bivariate', {}], ['highlight', {}]],
};

// ---- state -------------------------------------------------------------------------------------------------------------
const st = {
  fx: 'monet', sc: 'months', mode: 'dark', view: null, n: 2, panes: [], tab: 0,
  tilt3d: false, tilt: 52, rot: 0, hsrc: 'density', hscale: 'log', hmax: '4',
  pics: false, names: true, cvd: 'none', dpr: 2, lock: null, bins: null,
};
let F = null, GJ = null, SC = null, RAW = null, S = null, hoverIso = null, hover = -1, select = -1, hoverT = 0, hoverAt = 0;
let tiltE = 0, tiltAnim = null;
const raws = new Map();

function readHash() {
  try { const h = decodeURIComponent(location.hash.slice(1)); if (!h) return; const o = JSON.parse(h); Object.assign(st, o); } catch (e) { /* a hand-edited link */ }
}
let hashT = 0;
function writeHash() {
  clearTimeout(hashT);
  hashT = setTimeout(() => { const o = { ...st, lock: st.lock ? [...st.lock] : null, view: st.view && { cx: +st.view.cx.toFixed(2), cy: +st.view.cy.toFixed(2), w: +st.view.w.toFixed(2) } }; delete o.tab; history.replaceState(null, '', '#' + encodeURIComponent(JSON.stringify(o))); }, 250);
}

// ---- data ----------------------------------------------------------------------------------------------------------------
async function getBytes(url, bytes) {
  let err;
  for (let t = 0; t < 5; t++) {
    try { const r = await fetch(url, { cache: 'no-cache' }); if (!r.ok) throw new Error(r.status); const b = await r.arrayBuffer(); if (bytes && b.byteLength !== bytes) throw new Error(`cut short: ${b.byteLength} of ${bytes}`); return b; }
    catch (e) { err = e; status(`retrying ${url.split('/').pop()} (${e.message})`); await sleep([400, 1200, 3000, 6000, 9000][t]); }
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
  $('#loading').hidden = false;
  for (let t = 0; ; t++) {
    try { F = await loadFixture(BASE + st.fx + '/'); GJ = JSON.parse(new TextDecoder().decode(await getBytes(BASE + st.fx + '/groups.json'))); break; }
    catch (e) { if (t >= 4) { $('#loading').textContent = 'Could not load the map: ' + e.message; throw e; } await sleep(800 * (t + 1)); }
  }
  F.onChange = () => frame();
  const scs = GJ.scenarios; if (!scs.some(s => s.id === st.sc)) st.sc = scs[0].id;
  $('#sc').innerHTML = scs.map(s => `<option value="${s.id}">${s.name}</option>`).join('');
  $('#sc').value = st.sc;
  if (!st.view || st.view.fx !== st.fx) { const b = F.box; st.view = { fx: st.fx, cx: (b[0] + b[2]) / 2, cy: (b[1] + b[3]) / 2, w: 0 }; st.view.w = fitW(); }
  neutralCache.clear();
  await openScenario(false);
  $('#loading').hidden = true;
}
async function openScenario(resetPanes = true) {
  SC = GJ.scenarios.find(s => s.id === st.sc); RAW = await loadScenarioRaw(SC);
  if (SC.kind === 'overlay' && (!st.bins || st.bins.length !== 2 || st.bins[1] >= SC.bins.length)) st.bins = [0, SC.bins.length - 1];
  prepareS();
  if (resetPanes || !st.panes.length || st.panes.some(p => !EN.byId[p.enc] || !EN.byId[p.enc].kinds.includes(SC.kind))) st.panes = DEFAULTS[SC.kind].map(([enc, P]) => ({ enc, P: { ...P } }));
  st.lock = null; hoverIso = null; select = -1;
  renderSide(); renderNumbers(); renderEvidence(); layout(); frame(); writeHash();
}
function prepareS() {
  const bins = SC.kind === 'overlay' ? SC.bins.map((_, b) => b >= st.bins[0] && b <= st.bins[1]) : null;
  S = EN.prepare(F, SC, RAW, bins);
  const v = Array.from(S.tot).sort((a, b) => a - b); S.p99 = v[Math.floor(v.length * 0.99)] || 1;
  for (const p of st.panes) p.cache = null;
}
function fitW() { const p = $('#panes'), b = F.box, W = p.clientWidth / Math.max(1, visiblePanes().length), H = p.clientHeight; return Math.max(W_MIN, Math.min(W_MAX, SQ3 * 0.92 * Math.min(W / (b[2] - b[0] + 4), H / (b[3] - b[1] + 4)))); }

// ---- themes and colour environments -----------------------------------------------------------------------------------------
const themeCache = new Map();
function setPath(o, path, v) { const k = path.split('.'); let t = o; for (let i = 0; i < k.length - 1; i++) t = t[k[i]] ??= {}; t[k[k.length - 1]] = v; }
function themeFor(mode, edge) {
  const key = [mode, F.kind, st.pics, edge, F.base].join('|'); if (themeCache.has(key)) return themeCache.get(key);
  const t = JSON.parse(JSON.stringify(MODES[mode]));
  if (F.kind !== 'pictures' && t.kinds?.[F.kind]) for (const [p, v] of Object.entries(t.kinds[F.kind])) setPath(t, p, v);
  const fams = t.palette.families; t.palette.families = F.man.families.map((_, i) => fams[i % fams.length]);      // the whole map has 52 families; the modes define three
  if (F.man.coarse_level) setPath(t, 'layers.familyLabel.readout', 0);      // coarse map: one region per family, the count line says nothing
  setPath(t, 'layers.far.opacity', 0); setPath(t, 'layers.fill.opacity', 1); setPath(t, 'layers.land.opacity', 1); setPath(t, 'layers.highlight.opacity', 0);
  if (!st.pics || F.kind !== 'pictures') { setPath(t, 'layers.thumb.opacity', 0); setPath(t, 'layers.pictures.opacity', 0); }
  if (edge) {
    if (mode === 'light') t.layers.edge = { opacity: [['space*0.85', 0], ['space*1.2', 0.85]], width: [[8, 0.8], [40, 1.3], [200, 1.6]], color: '#3c3328', byDensity: true };
  } else setPath(t, 'layers.edge.opacity', 0);
  t.id = mode + '-colour'; t.version = key;
  themeCache.set(key, t); return t;
}
const neutralCache = new Map();
/** the quiet ground under every encoding: the mode's own density ramp from the first study, at a third of its chroma,
 *  so a cell with none of the groups still shows how full it is; `dim` is the same pushed toward the background (what
 *  isolation drops the other groups to) */
function grounds(mode) {
  const key = st.fx + mode; if (neutralCache.has(key)) return neutralCache.get(key);
  const th = MODES[mode], n = F.n, N = [], D = [], P = th.palette, bg = K.hexToRgb(mode === 'light' ? P.land : P.space);
  for (let i = 0; i < n; i++) { const c = EN.withC(ramp(th.density.stops, F.cwMap[i]), 0.35); N.push(c); D.push(EN.mix(c, bg, mode === 'light' ? 0.55 : 0.5)); }
  const g = { N, D }; neutralCache.set(key, g); return g;
}
function paletteFor(enc, P) {
  const G = S.G, mode = st.mode, th = MODES[mode].palette, gr = [th.water, th.land, th.space], cyc = SC.kind === 'cyclic';
  let p = P.palette || 'optimised';
  if (p === 'auto') p = SC.kind === 'unordered' || SC.kind === 'overlay' ? 'optimised' : 'quarters';
  const hex = K.ORDERED[p] ? K.ordered(p, G, mode, cyc) : K.categorical(p, G, mode, gr);
  return { id: p, hex, rgb: hex.map(K.hexToRgb) };
}
function paramsOf(pane) { const enc = EN.byId[pane.enc], P = {}; for (const [k, d] of Object.entries(enc.params)) P[k] = pane.P[k] ?? d.value; return P; }
function envFor(pane) {
  const enc = EN.byId[pane.enc], P = paramsOf(pane), pal = paletteFor(enc, P), g = grounds(st.mode), th = MODES[st.mode];
  return { enc, P, pal: pal.rgb, palHex: pal.hex, palId: pal.id, mode: st.mode, cw: F.cwMap, neutral: i => g.N[i], dim: i => g.D[i], accent: K.hexToRgb(th.palette.accent), iso: currentIso() };
}
const currentIso = () => hoverIso || st.lock;
function coloursFor(pane) {
  const iso = currentIso(), key = [st.fx, st.sc, st.mode, pane.enc, JSON.stringify(pane.P), iso ? [...iso].join(',') : '', st.bins?.join(',')].join('|');
  if (pane.cache?.key === key) return pane.cache;
  const E = envFor(pane), n = F.n, arr = new Uint8ClampedArray(n * 3), quiet = new Uint8ClampedArray(n * 3), ring = new Uint8ClampedArray(n * 3);
  for (let i = 0; i < n; i++) {
    const c = E.iso ? EN.isolated(i, S, E, E.enc.groupColour) : E.enc.colour(i, S, E);
    arr[i * 3] = c[0]; arr[i * 3 + 1] = c[1]; arr[i * 3 + 2] = c[2];
    // over words or pictures the colour moves to a ring inside the cell's edge and the fill goes quiet
    const q = EN.mix(E.neutral(i), c, 0.22); quiet[i * 3] = q[0]; quiet[i * 3 + 1] = q[1]; quiet[i * 3 + 2] = q[2];
    ring[i * 3] = c[0]; ring[i * 3 + 1] = c[1]; ring[i * 3 + 2] = c[2];
  }
  pane.cache = { key, arr, quiet, ring, E }; return pane.cache;
}

// ---- panes -------------------------------------------------------------------------------------------------------------------
const narrow = () => innerWidth < 860;
const visiblePanes = () => (narrow() ? [st.panes[st.tab] ? st.tab : 0] : st.panes.slice(0, st.n).map((_, i) => i));
function layout() {
  const host = $('#panes'); host.innerHTML = '';
  const vis = visiblePanes();
  for (const pi of vis) {
    const d = document.createElement('div'); d.className = 'pane'; d.dataset.i = pi;
    d.innerHTML = `<canvas></canvas><div class="pane-name"></div>`; host.appendChild(d);
    bindPane(d, pi);
  }
  const tabs = $('#tabs'); tabs.hidden = !(narrow() && st.n > 1);
  tabs.innerHTML = st.panes.slice(0, st.n).map((p, i) => `<button role="tab" aria-selected="${i === st.tab}" data-i="${i}">${LETTERS[i]} ${EN.byId[p.enc].name.split(':')[0]}</button>`).join('');
  tabs.querySelectorAll('button').forEach(b => b.onclick = () => { st.tab = +b.dataset.i; layout(); frame(); });
  sizeCanvases();
  host.style.filter = st.cvd === 'none' ? '' : `url(#cvd-${st.cvd})`; $('#cards').style.filter = host.style.filter;
}
function sizeCanvases() {
  for (const d of $$('.pane')) { const c = d.querySelector('canvas'), W = d.clientWidth, H = d.clientHeight; c.style.width = W + 'px'; c.style.height = H + 'px'; c.width = Math.round(W * st.dpr); c.height = Math.round(H * st.dpr); }
}
const qStop = () => (F.kind === 'pictures' ? (st.pics ? 15 : Infinity) : 37);
function drawPane(d) {
  const pi = +d.dataset.i, pane = st.panes[pi]; if (!pane) return;
  const cv = d.querySelector('canvas'), ctx = cv.getContext('2d'), W = d.clientWidth, H = d.clientHeight, v = { ...st.view, W, H, dpr: st.dpr };
  const C = coloursFor(pane), enc = C.E.enc, theme = themeFor(st.mode, C.E.P.density === 'edge');
  d.querySelector('.pane-name').textContent = `${LETTERS[pi]} · ${enc.name}${C.E.P.palette ? ' · ' + (K.CATEGORICAL[C.E.palId]?.name || K.ORDERED[C.E.palId]?.name || '') : ''}`;
  const quiet = v.w >= qStop(), A = quiet ? C.quiet : C.arr;
  const colour = i => [A[i * 3], A[i * 3 + 1], A[i * 3 + 2]];
  if (tiltE > 0.001) {
    const hv = heightFn(C);
    const regionTop = new Float32Array(F.man.regions.length); for (let i = 0; i < F.n; i++) { const h = hv(i); if (h > regionTop[F.reg[i]]) regionTop[F.reg[i]] = h; }
    d._fr = drawExtruded(ctx, F, theme, { ...v, tilt: st.tilt * Math.PI / 180 * tiltE, rot: st.rot * Math.PI / 180 * tiltE }, {
      colour: i => [C.arr[i * 3], C.arr[i * 3 + 1], C.arr[i * 3 + 2]], height: hv, hMax: +st.hmax, grow: tiltE, hover, hoverT, select, mode: st.mode, regionNames: st.names, regionTop });
    return;
  }
  d._fr = null;
  draw(ctx, F, theme, v, {
    highlight: false, labels: st.names, thumbs: st.pics, colour, selected: select,
    overlay: (g, f) => {
      if (quiet && f.Ri > 6) {      // the encoding's colour as a ring inside the edge, over words or pictures
        const lw = Math.max(2, Math.min(7, f.Ri * 0.11));
        g.lineWidth = lw;
        for (const i of f.vis) { const o = i * 3; if (C.ring[o] === C.arr[o] && S.dom[i] < 0 && !C.E.iso) continue; g.strokeStyle = `rgb(${C.ring[o]},${C.ring[o + 1]},${C.ring[o + 2]})`; g.beginPath(); f.tilePath(g, f.sx(F.x[i]), f.sy(F.y[i]), f.Ri - lw / 2, f.rad); g.stroke(); }
      }
      if (hover >= 0) {      // hovered: a thin bright outline on a dark (or white) casing, eased in
        const x = f.sx(F.x[hover]), y = f.sy(F.y[hover]); if (x < -f.k || x > f.W + f.k || y < -f.k || y > f.H + f.k) return;
        const P = MODES[st.mode].palette, lw = Math.max(1.2, Math.min(2.5, f.k * 0.07)) * (0.6 + 0.4 * hoverT);
        g.lineJoin = 'round'; g.beginPath(); f.tilePath(g, x, y, Math.max(1.5, f.Ri + (f.Ri > 4 ? lw * 0.4 : 0.6)), f.rad);
        g.strokeStyle = st.mode === 'light' ? 'rgba(255,255,255,.95)' : 'rgba(0,0,0,.85)'; g.lineWidth = lw + 2.5; g.stroke();
        g.strokeStyle = P.select || P.ink; g.lineWidth = lw; g.stroke();
      }
    },
  });
}
function heightFn(C) {
  const iso = currentIso(), G = S.G, P = C.E.P, lit = C.E.enc.id === 'highlight' ? new Set([+P.lit]) : null;
  const norm = st.hscale === 'log' ? v => (v <= 0 ? 0 : Math.min(1, Math.log1p(v) / Math.log1p(S.p99))) : v => Math.min(1, v / S.p99);
  if (st.hsrc === 'density') return st.hscale === 'log' ? i => 0.04 + 0.96 * F.cwMap[i] : i => 0.04 + 0.96 * norm(S.tot[i]);
  if (st.hsrc === 'dom') return i => (S.dom[i] < 0 ? 0 : norm(S.cnt[i * G + S.dom[i]]));
  const set = iso || lit; if (!set) return i => norm(S.sum[i]);
  return i => { let s = 0; for (const g of set) s += S.cnt[i * G + g]; return norm(s); };
}
let raf = 0;
function frame() { if (!raf) raf = requestAnimationFrame(drawAll); }
function drawAll() {
  raf = 0; if (!F || !S) return;
  const now = performance.now();
  hoverT = hover >= 0 ? Math.min(1, (now - hoverAt) / 120) : 0;
  if (tiltAnim) { const t = Math.min(1, (now - tiltAnim.t0) / 480), e = 1 - (1 - t) ** 3; tiltE = tiltAnim.from + (tiltAnim.to - tiltAnim.from) * e; if (t >= 1) tiltAnim = null; }
  const t0 = performance.now();
  for (const d of $$('.pane')) drawPane(d);
  const ms = performance.now() - t0;
  $('#wread').textContent = st.view.w.toFixed(st.view.w < 10 ? 1 : 0) + ' px';
  $('#zoom').value = Math.round(toU(st.view.w) * 1000);
  status(`${fmt(F.n)} cells · ${SC.real ? 'real data' : 'simulated'} · draw ${ms.toFixed(0)} ms${tiltE > 0 ? ' · 2.5D' : ''}`);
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
function setHover(i, ev) {
  if (i !== hover) { hover = i; hoverAt = performance.now(); frame(); }
  showReadout(select >= 0 ? select : i, ev);
}
function zoomAt(d, px, py, f) {
  const [mx, my] = screenToMap(d, px, py), w1 = Math.max(W_MIN, Math.min(W_MAX, st.view.w * f)), r = st.view.w / w1;
  st.view.cx = mx + (st.view.cx - mx) * r; st.view.cy = my + (st.view.cy - my) * r; st.view.w = w1; frame(); writeHash();
}
function bindPane(d, pi) {
  const cv = d.querySelector('canvas'), pts = new Map(); let moved = 0, last = null, pinch = null;
  cv.addEventListener('pointerdown', e => { cv.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.offsetX, e.offsetY]); moved = 0; last = [e.offsetX, e.offsetY]; if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), w: st.view.w }; } });
  cv.addEventListener('pointermove', e => {
    if (!pts.has(e.pointerId)) { if (e.pointerType === 'mouse') setHover(pick(d, e.offsetX, e.offsetY), e); return; }
    pts.set(e.pointerId, [e.offsetX, e.offsetY]);
    if (pinch && pts.size === 2) { const [a, b] = [...pts.values()], dd = Math.hypot(a[0] - b[0], a[1] - b[1]); zoomAt(d, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (pinch.w * dd / pinch.d) / st.view.w); moved += 10; return; }
    const dx = e.offsetX - last[0], dy = e.offsetY - last[1]; last = [e.offsetX, e.offsetY]; moved += Math.abs(dx) + Math.abs(dy);
    if (e.shiftKey && tiltE > 0.5) { st.rot = Math.max(-60, Math.min(60, st.rot + dx * 0.3)); $('#rot').value = st.rot; $('#rotv').textContent = Math.round(st.rot) + '°'; frame(); writeHash(); return; }
    const [m0x, m0y] = screenToMap(d, 0, 0), [m1x, m1y] = screenToMap(d, dx, dy);
    st.view.cx -= m1x - m0x; st.view.cy -= m1y - m0y; frame(); writeHash();
  });
  const up = e => {
    pts.delete(e.pointerId); if (pts.size < 2) pinch = null;
    if (moved < 6 && e.type === 'pointerup') {      // a click or a tap: focus a cell (its readout stays), or let go on the water
      const i = pick(d, e.offsetX, e.offsetY); select = i === select ? -1 : i; hover = e.pointerType === 'mouse' ? i : -1; hoverAt = performance.now();
      showReadout(select, e); frame();
    }
  };
  cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up);
  cv.addEventListener('pointerleave', () => { if (!pts.size) { hover = -1; if (select < 0) $('#readout').hidden = true; frame(); } });
  cv.addEventListener('wheel', e => { e.preventDefault(); zoomAt(d, e.offsetX, e.offsetY, Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0018))); }, { passive: false });
}
function showReadout(i, ev) {
  const R = $('#readout');
  if (!(i >= 0)) { R.hidden = true; return; }
  const G = S.G, reg = F.man.regions[F.reg[i]], noun = F.man.noun?.[1] || 'items', pane = st.panes[0], C = coloursFor(pane), pal = C.E.enc.id === 'highlight' ? null : C.E.pal;
  const rows = []; for (let g = 0; g < G; g++) if (S.cnt[i * G + g] > 0) rows.push([g, S.cnt[i * G + g]]);
  rows.sort((a, b) => b[1] - a[1]);
  const tot = S.tot[i] || 1, col = g => (pal ? `rgb(${pal[g].join(',')})` : (g === +C.E.P.lit ? MODES[st.mode].palette.accent : '#888'));
  const order = rows.slice().sort((a, b) => a[0] - b[0]);
  const restC = st.mode === 'light' ? '#d9d3c7' : '#2a3a40';
  R.innerHTML = `<div class="rd-h">${reg?.name || ''}${F.text ? ' · ' + (F.text[i] || '').slice(0, 60) : ''}</div>
    <div class="rd-n">${fmt(F.count[i])} ${noun}${S.rest[i] > 0 && SC.rest_name ? ` · ${fmt(S.rest[i])} ${SC.rest_name}` : ''}</div>
    <div class="rd-bar">${order.map(([g, v]) => `<i style="width:${(100 * v / tot).toFixed(2)}%;background:${col(g)}"></i>`).join('')}${S.rest[i] > 0 ? `<i style="flex:1;background:${restC}"></i>` : ''}</div>
    <div class="rd-l">${rows.slice(0, 4).map(([g, v]) => `<s style="background:${col(g)}"></s><span>${SC.groups[g].name}</span><em>${shortCount(Math.round(v))} · ${pct(v / tot, v / tot < 0.1 ? 1 : 0)}</em>`).join('')}
    ${rows.length > 4 ? `<s></s><span class="dim">${rows.length - 4} more groups</span><em>${pct(rows.slice(4).reduce((a, r) => a + r[1], 0) / tot, 1)}</em>` : ''}
    ${!rows.length ? `<s></s><span>none of the groups</span><em></em>` : ''}</div>`;
  R.hidden = false;
  const x = ev?.clientX ?? innerWidth / 2, y = ev?.clientY ?? innerHeight / 2, w = R.offsetWidth, h = R.offsetHeight;
  R.style.left = Math.min(innerWidth - w - 8, x + 16) + 'px'; R.style.top = Math.max(8, Math.min(innerHeight - h - 8, y - h - 12 < 60 ? y + 18 : y - h - 12)) + 'px';
}

// ---- the side panel: per-pane cards with the encoding, its parameters and its legend ----------------------------------------
function optionsFor(spec) {
  if (spec.options === 'categorical') return Object.entries(K.CATEGORICAL).map(([k, v]) => [k, v.name]);
  if (spec.options === 'ordered') return Object.entries(K.ORDERED).map(([k, v]) => [k, v.name]);
  if (spec.options === 'auto') return [['auto', 'automatic (quarters or optimised)'], ...Object.entries(K.ORDERED).map(([k, v]) => [k, v.name]), ...Object.entries(K.CATEGORICAL).map(([k, v]) => [k, v.name])];
  if (spec.options === 'groups') return SC.groups.map((g, i) => [String(i), g.name]);
  return spec.options;
}
function renderSide() {
  const cards = $('#cards'); cards.innerHTML = '';
  const encs = EN.ENCODINGS.filter(e => e.kinds.includes(SC.kind));
  st.panes.slice(0, st.n).forEach((pane, pi) => {
    const enc = EN.byId[pane.enc], P = paramsOf(pane), c = document.createElement('div'); c.className = 'card';
    c.innerHTML = `<div class="card-h"><span class="tag">${LETTERS[pi]}</span><select class="enc">${encs.map(e => `<option value="${e.id}"${e.id === pane.enc ? ' selected' : ''}>${e.name}</option>`).join('')}</select></div>
      <div class="params">${Object.entries(enc.params).map(([k, spec]) => `<label>${spec.label}</label><select data-k="${k}">${optionsFor(spec).map(([v, l]) => `<option value="${v}"${String(P[k]) === String(v) ? ' selected' : ''}>${l}</option>`).join('')}</select>`).join('')}</div>
      <div class="legend"></div>
      <dl class="carries">${Object.entries(enc.carries).map(([ch, w]) => `<div><dt>${ch}:</dt> <dd>${w}</dd></div>`).join('')}</dl>
      <p class="sacr">Gives up: ${enc.sacrifices}</p>`;
    c.querySelector('.enc').onchange = e => { pane.enc = e.target.value; pane.P = {}; pane.cache = null; renderSide(); renderEvidence(); frame(); writeHash(); };
    c.querySelectorAll('.params select').forEach(s => s.onchange = () => { pane.P[s.dataset.k] = s.value; pane.cache = null; renderSide(); renderEvidence(); frame(); writeHash(); });
    cards.appendChild(c);
    renderLegend(c.querySelector('.legend'), pane);
  });
  renderFilter();
}
let brush = null;
function isoEvents(el, g) {
  el.addEventListener('pointerenter', () => { if (brush !== null) setIso(range(brush, g)); else setIso(new Set([g])); });
  el.addEventListener('pointerleave', () => { if (brush === null) setIso(null); });
  el.addEventListener('pointerdown', e => { e.preventDefault(); brush = g; brush0 = g; setIso(new Set([g])); });
}
let brush0 = null;
addEventListener('pointerup', () => {
  if (brush === null) return;
  const iso = hoverIso; brush = null;
  const same = st.lock && iso && st.lock.size === iso.size && [...iso].every(g => st.lock.has(g));
  st.lock = same ? null : iso; hoverIso = null; refreshIso(); writeHash();
});
const range = (a, b) => { const s = new Set(); for (let g = Math.min(a, b); g <= Math.max(a, b); g++) s.add(g); return s; };
function setIso(s) { hoverIso = s; refreshIso(); }
function refreshIso() {
  for (const p of st.panes) p.cache = null;
  const on = currentIso();
  $$('[data-g]').forEach(el => { const g = +el.dataset.g; el.classList.toggle('on', !!on?.has(g)); el.classList.toggle('lock', !!st.lock?.has(g)); });
  frame();
}
const hexSw = c => `<svg width="14" height="15" viewBox="-7 -7.5 14 15"><polygon points="0,-7 6.06,-3.5 6.06,3.5 0,7 -6.06,3.5 -6.06,-3.5" fill="${c}"/></svg>`;
function renderLegend(el, pane) {
  const enc = EN.byId[pane.enc], C = coloursFor(pane), E = C.E, G = S.G, tot = S.stats.total || 1;
  const name = g => SC.groups[g].name, share = g => pct(S.gtot[g] / tot, S.gtot[g] / tot < 0.1 ? 1 : 0);
  const rgb = c => `rgb(${c.map(x => Math.round(x)).join(',')})`;
  let h = '';
  if (enc.legend === 'wheel') {
    const cyc = SC.kind === 'cyclic', span = cyc ? 360 : 320, a0 = cyc ? -90 - 15 : -90 + 20, R0 = 34, R1 = 58;
    const pt = (a, r) => [r * Math.cos(a * Math.PI / 180), r * Math.sin(a * Math.PI / 180)];
    h += `<svg width="160" height="150" viewBox="-80 -75 160 150">`;
    for (let g = 0; g < G; g++) {
      const a = a0 + g * span / G, b = a + span / G - 1.2, [x0, y0] = pt(a, R1), [x1, y1] = pt(b, R1), [x2, y2] = pt(b, R0), [x3, y3] = pt(a, R0), [tx, ty] = pt((a + b) / 2, 66);
      h += `<path class="wedge" data-g="${g}" d="M${x0},${y0}A${R1},${R1} 0 0 1 ${x1},${y1}L${x2},${y2}A${R0},${R0} 0 0 0 ${x3},${y3}Z" fill="${rgb(E.pal[g])}"/>`;
      h += `<text x="${tx}" y="${ty}" font-size="8" fill="#a39d90" text-anchor="middle" dominant-baseline="middle">${SC.groups[g].short.slice(0, 3)}</text>`;
    }
    h += `<text x="0" y="0" font-size="9" fill="#a39d90" text-anchor="middle" dominant-baseline="middle">${cyc ? 'a year' : 'oldest → newest'}</text></svg>`;
  }
  if (enc.legend === 'grid') {
    h += `<div class="lg-grid" style="grid-template-columns: minmax(0,1fr) repeat(5, 18px)"><span>sparse → dense</span>${'<span></span>'.repeat(5)}`;
    for (let g = 0; g < G; g++) { h += `<span class="lg-row" data-g="${g}">${name(g)}</span>`; for (let s = 0; s < 5; s++) h += `<i style="background:${rgb(EN.withL(E.pal[g], EN.densityL(st.mode, s / 4)))}"></i>`; }
    h += `</div>`;
  } else if (enc.legend === 'arc') {
    const ord = SC.kind !== 'unordered' && SC.kind !== 'overlay';
    h += `<div class="lg-grid" style="grid-template-columns: minmax(0,1fr) 18px 18px 18px"><span>certain → uncertain</span><span></span><span></span><span></span>`;
    for (let g = 0; g < G; g++) {
      let mid; if (ord) { const q = Math.floor(g * 4 / G), lo = Math.round(q * G / 4), hi = Math.round((q + 1) * G / 4); let A = [0, 0, 0]; for (let k = lo; k < hi; k++) { const o = K.rgbToOklab(E.pal[k]); A = A.map((v, j) => v + o[j] / (hi - lo)); } mid = EN.withC(K.oklabToRgb(A), 0.75); } else mid = EN.withC(E.pal[g], 0.45);
      const gmid = E.neutral(Math.floor(F.n / 2));
      h += `<span class="lg-row" data-g="${g}">${name(g)}</span><i style="background:${rgb(E.pal[g])}"></i><i style="background:${rgb(EN.mix(gmid, mid, 0.8))}"></i><i style="background:${rgb(EN.mix(gmid, EN.withC(E.pal[g], 0.2), 0.3))}"></i>`;
    }
    h += `</div>`;
  } else {
    for (let g = 0; g < G; g++) {
      const c = enc.id === 'highlight' ? (g === +E.P.lit ? E.accent : E.dim(Math.floor(F.n / 2))) : E.pal[g];
      h += `<div class="lg-row" data-g="${g}">${hexSw(rgb(c))}<span class="nm">${name(g)}</span><span class="pc">${share(g)}</span></div>`;
    }
  }
  if (SC.rest_name) h += `<div class="lg-row" style="cursor:default">${hexSw(rgb(E.neutral(Math.floor(F.n / 2))))}<span class="nm">${SC.rest_name} (the ground)</span><span class="pc">${pct(S.rest.reduce((a, b) => a + b, 0) / (tot + S.rest.reduce((a, b) => a + b, 0)))}</span></div>`;
  h += `<p class="lg-hint">Hover to isolate, click to keep, drag to brush a range.</p>`;
  el.innerHTML = h;
  el.querySelectorAll('[data-g]').forEach(x => isoEvents(x, +x.dataset.g));
  refreshIso();
}
function renderFilter() {
  const f = $('#filter'); if (SC.kind !== 'overlay') { f.hidden = true; return; }
  f.hidden = false; const B = SC.bins.length;
  f.innerHTML = `<div class="row" style="justify-content:space-between"><b>Filter: published</b><span id="binlab" class="num"></span></div>
    <input type="range" id="b0" min="0" max="${B - 1}" value="${st.bins[0]}"><input type="range" id="b1" min="0" max="${B - 1}" value="${st.bins[1]}">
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
    box(pct(s.pure / n), 'hold one group only', 'cells whose items are all in one group (among cells with any)'),
    box(pct(s.mixed / n), 'hold two or more', 'mixed cells: a single colour hides the rest'),
    box(pct(s.weak / n), 'top group under half', 'mixed cells where even the largest group is under 50%: any "dominant" colour misleads here'),
    box(s.medGroups, 'groups in a typical cell', 'median number of groups present, among cells with any'),
    s.empty ? box(pct(s.empty / n), 'none of the groups', 'cells with only the rest (the ground)') : '',
    box(`${pct(s.largest, 1)} / ${pct(s.smallest, s.smallest < 0.01 ? 2 : 1)}`, 'largest / smallest group', `the largest group is ${Math.round(s.skew)} times the smallest`),
  ].join('');
  $('#sc-note').innerHTML = `<b>${SC.real ? 'Real data.' : 'Simulated.'}</b> ${SC.note}`;
}

// ---- evidence: the palettes in use ------------------------------------------------------------------------------------------
function renderEvidence() {
  const seen = new Set(), out = [];
  for (const pane of st.panes.slice(0, st.n)) {
    const C = coloursFor(pane), id = C.E.palId; if (C.E.enc.id === 'highlight' || seen.has(id)) continue; seen.add(id);
    const hex = C.E.palHex, rgb = C.E.pal, names = rgb.map(K.colourName);
    const sims = K.SIMS.map(s => { const [d, a, b] = K.minPair(rgb, s); return `${s === 'none' ? 'normal vision' : s}: <b>${d.toFixed(1)}</b> (${SC.groups[a]?.short} / ${SC.groups[b]?.short})`; });
    const adj = SC.kind === 'cyclic' || SC.kind === 'ordered' ? `<div class="mins">Neighbours in order, smallest ΔE: <b>${Math.min(...rgb.slice(1).map((c, i) => K.dE(c, rgb[i])), ...(SC.kind === 'cyclic' ? [K.dE(rgb[0], rgb[rgb.length - 1])] : [])).toFixed(1)}</b></div>` : '';
    const dup = names.filter((x, i) => names.indexOf(x) !== i);
    const note = K.CATEGORICAL[id]?.note || K.ORDERED[id]?.note || '';
    out.push(`<div class="pal"><div class="pal-h">${K.CATEGORICAL[id]?.name || K.ORDERED[id]?.name} · ${st.mode === 'dark' ? 'Deep field' : 'Atlas'}</div>
      <div class="sw">${hex.map((h, g) => `<div><i style="background:${h}"></i>${SC.groups[g].short}<br>${names[g]} · ${h}</div>`).join('')}</div>
      <div class="mins">Worst pair, ΔE<sub>OK</sub>: ${sims.join(' · ')}</div>${adj}
      <div class="mins">${dup.length ? `Shared names: ${[...new Set(dup)].join(', ')} (two or more colours a person would call the same).` : 'Every colour has its own basic name.'}</div>
      <p class="dim small">${note}</p></div>`);
  }
  $('#pal-ev').innerHTML = out.join('') || '<p class="dim">The highlight uses one colour: the mode\'s accent.</p>';
}

// ---- controls ------------------------------------------------------------------------------------------------------------
function segs() {
  const set = (id, v) => $$(`#${id} button`).forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === String(v))));
  set('view', st.tilt3d ? 'tilt' : 'flat'); set('npanes', st.n); set('dpr', st.dpr);
  $('#tiltbar').hidden = !st.tilt3d; document.body.dataset.mode = st.mode;
  $('#tilt').value = st.tilt; $('#tiltv').textContent = st.tilt + '°'; $('#rot').value = st.rot; $('#rotv').textContent = Math.round(st.rot) + '°';
  $('#hsrc').value = st.hsrc; $('#hscale').value = st.hscale; $('#hmax').value = st.hmax; $('#pics').checked = st.pics; $('#names').checked = st.names; $('#cvd').value = st.cvd;
}
function setTilt(on) {
  st.tilt3d = on; tiltAnim = { t0: performance.now(), from: tiltE, to: on ? 1 : 0 }; segs(); frame(); writeHash();
}
function controls() {
  $('#fx').onchange = async e => { st.fx = e.target.value; st.view = null; st.sc = ''; await openFixture(); };
  $('#sc').onchange = async e => { st.sc = e.target.value; await openScenario(true); };
  $('#mode').onclick = () => { st.mode = st.mode === 'dark' ? 'light' : 'dark'; for (const p of st.panes) p.cache = null; segs(); renderSide(); renderEvidence(); frame(); writeHash(); };
  $$('#view button').forEach(b => b.onclick = () => setTilt(b.dataset.v === 'tilt'));
  $$('#npanes button').forEach(b => b.onclick = () => { st.n = +b.dataset.v; while (st.panes.length < st.n) st.panes.push({ enc: 'dominant', P: {} }); segs(); renderSide(); renderEvidence(); layout(); frame(); writeHash(); });
  $$('#dpr button').forEach(b => b.onclick = () => { st.dpr = +b.dataset.v; segs(); sizeCanvases(); frame(); writeHash(); });
  $('#zoom').oninput = e => { const d = $('.pane'); zoomAt(d, d.clientWidth / 2, d.clientHeight / 2, fromU(+e.target.value / 1000) / st.view.w); };
  $('#zin').onclick = () => { const d = $('.pane'); zoomAt(d, d.clientWidth / 2, d.clientHeight / 2, 1.5); };
  $('#zout').onclick = () => { const d = $('.pane'); zoomAt(d, d.clientWidth / 2, d.clientHeight / 2, 1 / 1.5); };
  $('#tilt').oninput = e => { st.tilt = +e.target.value; segs(); frame(); writeHash(); };
  $('#rot').oninput = e => { st.rot = +e.target.value; segs(); frame(); writeHash(); };
  for (const id of ['hsrc', 'hscale', 'hmax']) $('#' + id).onchange = e => { st[id] = e.target.value; frame(); writeHash(); };
  $('#pics').onchange = e => { st.pics = e.target.checked; frame(); writeHash(); };
  $('#names').onchange = e => { st.names = e.target.checked; frame(); writeHash(); };
  $('#cvd').onchange = e => { st.cvd = e.target.value; layout(); frame(); writeHash(); };
  $('#copylink').onclick = async () => { writeHash(); await sleep(300); try { await navigator.clipboard.writeText(location.href); toast('Link copied'); } catch { toast(location.href); } };
  addEventListener('keydown', e => {
    if (e.target.closest('input, select, textarea')) return; const d = $('.pane'); if (!d) return;
    if (e.key === '+' || e.key === '=') zoomAt(d, d.clientWidth / 2, d.clientHeight / 2, 1.25);
    else if (e.key === '-') zoomAt(d, d.clientWidth / 2, d.clientHeight / 2, 0.8);
    else if (e.key === 't' || e.key === 'T') setTilt(!st.tilt3d);
    else if (e.key.startsWith('Arrow')) { const k = st.view.w / SQ3, s = 80 / k; if (e.key === 'ArrowLeft') st.view.cx -= s; if (e.key === 'ArrowRight') st.view.cx += s; if (e.key === 'ArrowUp') st.view.cy -= s; if (e.key === 'ArrowDown') st.view.cy += s; frame(); writeHash(); }
    else if (e.key === 'Escape') { select = -1; st.lock = null; $('#readout').hidden = true; refreshIso(); }
  });
  let rt = 0; addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(() => { layout(); frame(); }, 120); });
}
function toast(t) { const el = $('#toast'); el.textContent = t; el.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => { el.hidden = true; }, 2200); }

// ---- start ---------------------------------------------------------------------------------------------------------------
readHash();
if (st.lock) st.lock = new Set(st.lock);
$('#fx').value = st.fx;
segs(); controls();
if (st.tilt3d) tiltE = 1;
await openFixture();
window.study = { st, get F() { return F; }, get S() { return S; }, frame, drawAll, setTilt, ready: true, setView: v => { Object.assign(st.view, v); frame(); }, frameNow: () => drawAll(), K, EN };
