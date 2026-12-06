/** app: the hexmap design study page. Panes (one theme, or two to four locked to the same view), the zoom slider and
 *  presets, pins, the timeline, the tweak panel, legends and switches. Rendering: render.js; zoom rules: keyframes.js;
 *  themes: themes/*.js. */
import { THEME_IDS, loadTheme } from './themes/index.js';
import { loadFixture, draw, cellAt, cellColour, legendCell, useScale, shortCount } from './render.js';
import { SQ3, W_MIN, W_MAX, toU, fromU, resolve, isKF, points, refOf, css, ramp } from './keyframes.js';
import { createTimeline } from './timeline.js';
import { STARTER_PINS } from './pins-starter.js';

const $ = id => document.getElementById(id);
const DATA = new URL(document.documentElement.dataset.fixtures || '../data/hexmap-design/fixture/', location.href).href;
const FIXTURES = { monet: { label: 'Photos', long: 'MONET photos' }, bl1m: { label: 'Engravings', long: 'British Library engravings' }, openalex: { label: 'Text', long: 'OpenAlex works' }, audio: { label: 'Audio', long: 'LAION-Audio-XL clips' } };
/** the two modes of the design system, and the round-1 references */
const LABEL = { 'deep-field': 'Deep field (dark)', atlas: 'Atlas (light)', current: 'Current (production)', board: 'Board (round 1)', 'atlas-dark': 'Atlas dark (round 1)' };
const TWIN = { 'deep-field': 'atlas', atlas: 'deep-field' };
const nameOf = id => LABEL[id] || base[id]?.name || id;
const KEY_PINS = 'hexmap-design.pins.v1', KEY_TW = 'hexmap-design.tweaks.v1', KEY_HIDE = 'hexmap-design.hidden-starters.v1';
const fmt = n => Math.round(n).toLocaleString('en-US');
const fmtW = w => (w < 10 ? w.toFixed(w < 2 ? 2 : 1) : w < 100 ? w.toFixed(1) : Math.round(w)) + ' px';
const clone = o => JSON.parse(JSON.stringify(o));
const phone = () => innerWidth < 760;

// ---- state ------------------------------------------------------------------------------------------------------------
const S = { fx: 'monet', panes: ['deep-field'], tab: 0, active: 'deep-field', colour: 'density', open: -1, w: 4, cx: 0, cy: 0, region: null, highlight: false, labels: true, thumbs: true,
  legend: true, dpr: 'device', cvd: 'none', stack: true, starters: true };
const base = {}, themes = {}; let overrides = {};
const fixtures = {}; let F = null;
try { overrides = JSON.parse(localStorage.getItem(KEY_TW) || '{}'); } catch { overrides = {}; }

// ---- themes and tweaks -----------------------------------------------------------------------------------------------
const getPath = (o, path) => path.split('.').reduce((a, k) => a?.[k], o);
const setPath = (o, path, v) => { const ks = path.split('.'), last = ks.pop(); const t = ks.reduce((a, k) => (a[k] ??= {}), o); t[last] = v; };
const scaleVal = (v, m) => (isKF(v) ? v.map(p => [p[0], typeof p[1] === 'number' ? p[1] * m : p[1], ...p.slice(2)]) : typeof v === 'number' ? v * m : v);
let version = 0;
function build(id) {
  const t = clone(base[id]), kind = F?.kind || 'pictures';
  // what this kind of map changes (text, audio), or the picture-colour option on a picture map
  const apply = o => { for (const [path, v] of Object.entries(o || {})) setPath(t, path, v === undefined ? v : clone(v)); };
  if (kind !== 'pictures') apply(t.kinds?.[kind]);
  else if (S.colour === 'picture') apply(t.variants?.picture);
  else if (S.colour === 'raw') apply(t.variants?.raw);
  for (const [path, o] of Object.entries(overrides[id] || {})) {
    if (o.kind === 'scale') setPath(t, path, scaleVal(getPath(base[id], path), o.value));
    else if (o.kind === 'stop') { const cur = getPath(t, path); setPath(t, path, typeof cur === 'object' && cur ? { ...cur, w: o.value } : o.value); }
    else setPath(t, path, o.value);
  }
  t.version = ++version; themes[id] = t; return t;
}
const saveTweaks = () => localStorage.setItem(KEY_TW, JSON.stringify(overrides));
function setOverride(id, path, kind, value) { (overrides[id] ??= {})[path] = { kind, value }; saveTweaks(); build(id); changed(true); }

// ---- panes ----------------------------------------------------------------------------------------------------------------
const panesEl = $('panes'); let panes = [];
function buildPanes() {
  panesEl.replaceChildren(); panesEl.dataset.n = S.panes.length;
  panes = S.panes.map((id, j) => {
    const el = document.createElement('div'); el.className = 'pane'; el.dataset.j = j;
    el.innerHTML = `<canvas></canvas><div class="pane-name"></div><canvas class="pane-legend"></canvas>`;
    panesEl.append(el);
    const p = { id, el, cv: el.querySelector('canvas'), name: el.querySelector('.pane-name'), lg: el.querySelector('.pane-legend'), W: 0, H: 0 };
    attachInput(p); return p;
  });
  const tabs = $('tabs'); tabs.replaceChildren();
  S.panes.forEach((id, j) => { const b = document.createElement('button'); b.role = 'tab'; b.textContent = nameOf(id); b.onclick = () => { S.tab = j; layoutTabs(); }; tabs.append(b); });
  layoutTabs(); resize();
}
function layoutTabs() {
  S.tab = Math.max(0, Math.min(S.tab, S.panes.length - 1));
  panes.forEach((p, j) => p.el.classList.toggle('off', phone() && S.panes.length > 1 && j !== S.tab));
  [...$('tabs').children].forEach((b, j) => b.setAttribute('aria-selected', j === S.tab));
  $('tabs').hidden = !(phone() && S.panes.length > 1); resize();
}
// swipe between panes on a phone (on the tab strip and the pane name)
{ let x0 = null; $('tabs').addEventListener('pointerdown', e => { x0 = e.clientX; }); $('tabs').addEventListener('pointerup', e => { if (x0 === null) return; const d = e.clientX - x0; x0 = null; if (Math.abs(d) > 40) { S.tab = (S.tab + (d < 0 ? 1 : -1) + S.panes.length) % S.panes.length; layoutTabs(); } }); }
const dprNow = () => (S.dpr === 'device' ? Math.min(3, devicePixelRatio || 1) : +S.dpr);
function resize() {
  for (const p of panes) {
    const r = p.el.getBoundingClientRect(); p.W = Math.max(1, Math.round(r.width)); p.H = Math.max(1, Math.round(r.height));
    const d = dprNow(); p.cv.width = Math.round(p.W * d); p.cv.height = Math.round(p.H * d); p.cv.style.width = p.W + 'px'; p.cv.style.height = p.H + 'px';
  }
  dirty = true;
}
new ResizeObserver(() => resize()).observe(panesEl);
addEventListener('resize', () => layoutTabs());

// ---- drawing ----------------------------------------------------------------------------------------------------------------
let dirty = true, lastStats = {};
function frame() {
  requestAnimationFrame(frame);
  if (F?.fading?.()) dirty = true;      // a picture that just arrived is still fading in
  if (!dirty || !F) return; dirty = false;
  F.beginFrame?.();
  const t0 = performance.now();
  for (const p of panes) {
    if (p.el.classList.contains('off')) continue;
    const ctx = p.cv.getContext('2d'), th = themes[p.id];
    lastStats[p.id] = draw(ctx, F, th, { cx: S.cx, cy: S.cy, w: S.w, W: p.W, H: p.H, dpr: dprNow() }, { highlight: S.highlight, labels: S.labels, thumbs: S.thumbs, selected: S.open });
    p.name.textContent = th.name + (Object.keys(overrides[p.id] || {}).length ? ' (tweaked)' : '');
    p.name.style.borderColor = th.accent;
    drawPaneLegend(p, th);
  }
  $('perf').textContent = `${(performance.now() - t0).toFixed(0)} ms`;
  sheetsNote();
  $('wread').textContent = fmtW(S.w);
  $('zoom').value = Math.round(toU(S.w) * 1000);
  tl.cursor(S.w);
}
requestAnimationFrame(frame);

/** what each colour source keeps and loses, for the mode in view (next to the control) */
function colourNote() {
  const el = $('colour-note'); if (!el) return;
  if (F?.kind !== 'pictures') { el.textContent = ''; return; }
  const dark = (themes[S.active]?.mode || 'dark') === 'dark', cur = S.active === 'current';
  el.textContent = cur ? 'Current always shows one colour per cell (production); the choice applies to Deep field and Atlas.'
    : S.colour === 'density' ? `Density: each cell's colour is how many pictures it holds, on the ${dark ? 'cyan' : 'sand-to-amber'} ramp. Lost: what the pictures look like, until they appear at 15 px.`
    : S.colour === 'raw' ? `One colour per cell, raw: the representative picture's mean colour exactly as stored (production's far view), crisp, one pixel per cell far out. Lost: count in the fill. ${dark ? 'Count still shows as the brightness of each cell\'s frame from 8 px, and the count pill from 64 px.' : 'Nothing shows count until the count pill at 64 px.'}`
    : `One colour per cell, tuned for ${dark ? 'dark' : 'light'}: the mean colour ${dark ? 'lifted to a luminance floor so dark pictures do not sink into the black, and dimmed for sparse cells' : 'capped in luminance and desaturated so pale pictures do not vanish into the land, and faded toward the land for sparse cells'}. Kept: count, as ${dark ? 'brightness' : 'strength of colour'} (weaker than with density). Lost: the exact colours.`;
}

/** a quiet line under the map while picture sheets load or retry, so loading is not mistaken for a fault */
function sheetsNote() {
  const st = F?.pageStats?.(), el = $('sheets-note'); if (!el) return;
  if (!st) { el.textContent = ''; return; }
  const parts = []; const n = st.loading + st.queued;
  if (n) parts.push(`${n} picture sheet${n > 1 ? 's' : ''} loading`); if (st.retrying) parts.push(`${st.retrying} retrying`);
  el.textContent = parts.join(' · ');
}

// ---- view ---------------------------------------------------------------------------------------------------------------
const paneSize = () => { const p = panes.find(p => !p.el.classList.contains('off')) || panes[0]; return [p?.W || 800, p?.H || 500]; };
const clampW = w => Math.max(W_MIN, Math.min(W_MAX, w));
function setView(v, push = true) {
  if (v.w !== undefined) S.w = clampW(v.w); if (v.cx !== undefined) S.cx = v.cx; if (v.cy !== undefined) S.cy = v.cy;
  dirty = true; if (push) hashSoon();
}
function fit(box, margin = 0.08) {
  const [W, H] = paneSize(), bw = box[2] - box[0] + 2, bh = box[3] - box[1] + 2;
  return { cx: (box[0] + box[2]) / 2, cy: (box[1] + box[3]) / 2, w: clampW(SQ3 * Math.min(W * (1 - 2 * margin) / bw, H * (1 - 2 * margin) / bh)) };
}
const regionNow = () => (S.region ?? F.man.focus_region);
const regionCentre = r => { const l = F.man.regions[r].label; return l ? { cx: l.anchor[0], cy: l.anchor[1] } : { cx: F.man.regions[r].centre[0], cy: F.man.regions[r].centre[1] }; };
const memberCell = () => {
  if (F.kind === 'pictures') return [...F.members.keys()][0];
  // a text or audio cell worth reading: in the chosen region, a long label (audio: one with a clip), many works
  let best = 0, bs = -1; const r = regionNow();
  for (let i = 0; i < F.n; i++) { if (F.reg[i] !== r || (F.kind === 'audio' && !F.wf[i])) continue; const s = (F.text?.[i]?.length || 0) * 2 + Math.log(F.count[i]); if (s > bs) { bs = s; best = i; } }
  return best;
};
const PRESETS = [
  { id: 'patch', label: 'Whole patch', key: '1', view: () => fit(F.box) },
  { id: 'family', label: 'One family', key: '2', view: () => fit(F.familyBox[F.man.regions[regionNow()].family]) },
  { id: 'region', label: 'One region', key: '3', view: () => fit(F.regionBox[regionNow()], 0.12) },
  { id: 'cells', label: 'Cells', key: '4', view: () => ({ ...regionCentre(regionNow()), w: 9 }) },
  { id: 'thumbs', label: 'Thumbnails', key: '5', view: () => (F.kind === 'pictures' ? { ...regionCentre(regionNow()), w: 56 } : (() => { const i = memberCell(); return { cx: F.x[i], cy: F.y[i], w: 90 }; })()) },
  { id: 'inside', label: 'Inside a cell', key: '6', view: () => { const i = memberCell(); return { cx: F.x[i], cy: F.y[i], w: 300 }; } },
];
function zoomAbout(f, px, py, p) {
  const k0 = S.w / SQ3, w1 = clampW(S.w * f), k1 = w1 / SQ3;
  if (p) { const mx = (px - p.W / 2) / k0 + S.cx, my = (py - p.H / 2) / k0 + S.cy; setView({ w: w1, cx: mx - (px - p.W / 2) / k1, cy: my - (py - p.H / 2) / k1 }); }
  else setView({ w: w1 });
}
function attachInput(p) {
  const pts = new Map(); let pinch = null, down = null;
  p.cv.addEventListener('pointerdown', e => { p.cv.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.offsetX, e.offsetY]); down = pts.size === 1 ? [e.offsetX, e.offsetY] : null; if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), w: S.w }; } });
  p.cv.addEventListener('pointermove', e => {
    if (!pts.has(e.pointerId)) { hoverAt(p, e.offsetX, e.offsetY); return; }
    const prev = pts.get(e.pointerId); pts.set(e.pointerId, [e.offsetX, e.offsetY]);
    if (pts.size === 2 && pinch) { const [a, b] = [...pts.values()]; const d = Math.hypot(a[0] - b[0], a[1] - b[1]); setView({ w: pinch.w * d / pinch.d }); return; }
    const k = S.w / SQ3; setView({ cx: S.cx - (e.offsetX - prev[0]) / k, cy: S.cy - (e.offsetY - prev[1]) / k });
  });
  const up = e => {
    // a tap or click that did not pan: on a text or audio map it opens the cell's details (pictures open by zooming)
    if (down && e.type === 'pointerup' && Math.hypot(e.offsetX - down[0], e.offsetY - down[1]) < 5 && F.kind !== 'pictures') {
      const i = cellAt(F, { cx: S.cx, cy: S.cy, w: S.w, W: p.W, H: p.H }, e.offsetX, e.offsetY); openDetail(i);
    }
    down = null; pts.delete(e.pointerId); if (pts.size < 2) pinch = null;
  };
  p.cv.addEventListener('pointerup', up); p.cv.addEventListener('pointercancel', up);
  p.cv.addEventListener('pointerleave', () => { $('status').textContent = ' '; });
  p.cv.addEventListener('wheel', e => { e.preventDefault(); zoomAbout(Math.pow(2, -e.deltaY / (e.deltaMode ? 8 : 360)), e.offsetX, e.offsetY, p); }, { passive: false });
  p.cv.addEventListener('dblclick', e => zoomAbout(e.shiftKey ? 0.5 : 2, e.offsetX, e.offsetY, p));
}
function hoverAt(p, x, y) {
  const i = cellAt(F, { cx: S.cx, cy: S.cy, w: S.w, W: p.W, H: p.H }, x, y);
  p.cv.style.cursor = i >= 0 && F.kind !== 'pictures' ? 'pointer' : '';
  if (i < 0) { $('status').textContent = ' '; return; }
  const reg = F.man.regions[F.reg[i]], fam = F.man.families[reg.family], hl = F.man.highlight;
  const nn = F.man.noun?.[1] || 'pictures';
  $('status').textContent = `${fam.name} › ${reg.name} · cell ${F.q[i]}:${F.r[i]} · ${fmt(F.count[i])} ${nn}` + (F.text ? ` · "${F.text[i]}"${F.wf ? (F.wf[i] ? ' · has a clip' : ' · no clip') : ''} · click to open its ${F.kind === 'audio' ? 'clips' : 'works'}` : ` · ${hl.short}: ${Math.round(F.share[i] * 100)}%${F.members.has(i) ? ' · opens into its pictures' : ''}`);
}

// ---- details of a text or audio cell: opened by a click, in a side panel (a bottom sheet on a phone) ------------------
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
function openDetail(i) {
  S.open = F && F.kind !== 'pictures' && i >= 0 ? i : -1; renderDetail(); dirty = true; hashSoon();
}
function renderDetail() {
  const el = $('detail'), i = S.open;
  if (i < 0 || !F || F.kind === 'pictures') { el.hidden = true; return; }
  const reg = F.man.regions[F.reg[i]], d = F.district?.[i] >= 0 ? F.man.districts[F.district[i]] : null, audio = F.kind === 'audio', nn = F.man.noun?.[1] || 'works';
  const items = F.titles?.[i] || [], wf = F.wf?.[i];
  const bars = wf ? `<svg class="dt-wave" viewBox="0 0 ${(wf.length - 1) * 4} 24" preserveAspectRatio="none">${wf.slice(0, -1).map((a, b) => `<rect x="${b * 4 + 0.6}" y="${12 - Math.max(1, a / 255 * 22) / 2}" width="2.8" height="${Math.max(1, a / 255 * 22)}"/>`).join('')}</svg>` : '';
  el.innerHTML = `<button class="dt-x" aria-label="Close">×</button>
    <div class="dt-trail">${esc(reg.name)}${d ? ' › ' + esc(d.name) : ''}</div>
    <h3 class="dt-h">${esc(F.text[i] || 'This cell')}</h3>
    <div class="dt-n"><span class="dt-pill">${fmt(F.count[i])} ${esc(nn)}</span>${audio ? (wf ? ' <span class="dt-clip">has a playable clip</span>' : ' <span class="dim">no playable clip here</span>') : ''}</div>
    ${bars}
    <ol class="dt-list">${items.map(t => `<li>${audio ? '<span class="dt-play" aria-hidden="true">▶</span>' : ''}<span>${esc(t)}</span></li>`).join('') || '<li class="dim">Loading…</li>'}</ol>
    <p class="dt-note dim">The fixture holds the first ${items.length} of ${fmt(F.count[i])}; the real panel lists them all, paged${audio ? ', each clip playable' : ', each linked to its record'}. Esc or × closes.</p>`;
  el.hidden = false; el.querySelector('.dt-x').onclick = () => openDetail(-1);
}
addEventListener('keydown', e => { if (e.key === 'Escape' && S.open >= 0) openDetail(-1); });

// ---- controls ---------------------------------------------------------------------------------------------------------------
const zoomEl = $('zoom');
zoomEl.addEventListener('input', () => setView({ w: fromU(zoomEl.value / 1000) }));
$('zin').onclick = () => setView({ w: S.w * 2 ** 0.25 }); $('zout').onclick = () => setView({ w: S.w / 2 ** 0.25 });
addEventListener('keydown', e => {
  if (e.target.closest('input, textarea, select') && e.target.type !== 'range') return;
  if (e.target.type === 'range' && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return;
  const step = e.shiftKey ? 2 : 2 ** 0.25, k = S.w / SQ3, pan = 80 / k;
  if (e.key === '=' || e.key === '+') setView({ w: S.w * step });
  else if (e.key === '-' || e.key === '_') setView({ w: S.w / step });
  else if (e.key === 'ArrowLeft') setView({ cx: S.cx - pan }); else if (e.key === 'ArrowRight') setView({ cx: S.cx + pan });
  else if (e.key === 'ArrowUp') setView({ cy: S.cy - pan }); else if (e.key === 'ArrowDown') setView({ cy: S.cy + pan });
  else if (e.key === 'p') addPin();
  else { const pr = PRESETS.find(p => p.key === e.key); if (pr) setView(pr.view()); else return; }
  e.preventDefault();
});
function buildPresets() {
  const el = $('presets'); el.replaceChildren();
  for (const p of PRESETS) { const b = document.createElement('button'); b.textContent = p.id === 'thumbs' && F.kind !== 'pictures' ? 'Labels' : p.label; b.title = `${p.label} (key ${p.key})`; b.onclick = () => setView(p.view()); el.append(b); }
  const sel = document.createElement('select'); sel.id = 'region'; sel.title = 'The region the presets centre on';
  F.man.regions.forEach(r => { const o = document.createElement('option'); o.value = r.i; o.textContent = r.name + (r.state === 'new' ? ' (added)' : ''); sel.append(o); });
  sel.value = regionNow(); sel.onchange = () => { S.region = +sel.value; setView(regionCentre(S.region)); };
  const lab = document.createElement('label'); lab.className = 'sel'; lab.append('Centre on ', sel); el.append(lab);
}
// fixture switch
function syncSeg(id, val) { for (const b of $(id).querySelectorAll('button')) b.setAttribute('aria-pressed', b.dataset.v === String(val)); }
$('fx').addEventListener('click', e => { const b = e.target.closest('button'); if (b) openFixture(b.dataset.v); });
async function openFixture(name, keepView = false) {
  S.fx = name; syncSeg('fx', name); $('loading').hidden = false;
  try {
    F = fixtures[name] ??= await loadFixture(DATA + name + '/'); F.titlesP?.then(() => { dirty = true; });
    // pictures arrive lazily; a page that fails twice leaves its cells in flat colour, with one quiet note
    let lgT = 0; F.onChange = () => { dirty = true; clearTimeout(lgT); lgT = setTimeout(buildLegends, 600); };
    F.onError = (url, err) => { console.warn('picture sheet not loaded yet, retrying:', url, err); };
  }
  catch (e) { $('loading').textContent = 'Could not load the fixture: ' + e.message; throw e; }
  $('loading').hidden = true;
  if (S.region !== null && S.region >= F.man.regions.length) S.region = null;
  if (S.open >= F.n || F.kind === 'pictures') S.open = -1; F.titlesP?.then(renderDetail); renderDetail();
  for (const id of THEME_IDS) build(id);
  document.body.dataset.kind = F.kind;
  buildPresets(); if (!keepView) setView(PRESETS[0].view(), false);
  const nn = F.man.noun?.[1] || 'pictures', c = F.man.count;
  $('fx-note').textContent = `${F.man.title}. ${F.n.toLocaleString('en-US')} cells; ${nn} per cell ${c.min} to ${shortCount(c.max)} (median ${c.median}); the shared density scale runs from ${Math.round(c.lo)} to ${Math.round(c.hi)} (this map's 2nd and 99.5th percentile). `
    + (F.kind === 'pictures' ? `Highlight here: ${F.man.highlight.label}. ${F.members.size} cells carry their own pictures for the innermost zoom (the others keep their thumbnail).`
      : F.kind === 'audio' ? `${F.wf.filter(Boolean).length} of ${F.n} cells (${Math.round(100 * F.wf.filter(Boolean).length / F.n)}%) hold a playable clip; the crosshair at the centre picks the clip that plays. No highlight.` : 'Each cell has its own label and titles. No highlight.');
  changed(true); hashSoon();
}
// theme picker and compare
function buildThemeControls() {
  const sel = $('theme'); sel.replaceChildren();
  for (const id of THEME_IDS) { const o = document.createElement('option'); o.value = id; o.textContent = nameOf(id); sel.append(o); }
  sel.value = S.active; sel.onchange = () => { S.active = sel.value; if (S.panes.length === 1) S.panes = [S.active]; else if (!S.panes.includes(S.active)) S.panes[0] = S.active; buildPanes(); changed(true); };
  const cmp = $('cmp'); cmp.replaceChildren();
  for (const id of THEME_IDS) {
    const l = document.createElement('label'); l.className = 'chip'; l.style.setProperty('--c', base[id].accent);
    l.innerHTML = `<input type="checkbox" value="${id}"><span>${nameOf(id)}</span>`; cmp.append(l);
    l.querySelector('input').onchange = e => {
      const on = e.target.checked; let list = S.panes.filter(x => x !== id); if (on) list.push(id);
      if (!list.length) list = [id]; if (list.length > 4) list = list.slice(-4);
      S.panes = THEME_IDS.filter(x => list.includes(x)); if (!S.panes.includes(S.active)) S.active = S.panes[0]; buildPanes(); changed(true);
    };
  }
}
/** light / dark: swap each mode for its twin at the same view */
$('mode').onclick = () => {
  const has = S.panes.some(id => TWIN[id]);
  S.panes = has ? S.panes.map(id => TWIN[id] || id) : [S.active === 'atlas' ? 'deep-field' : 'atlas'];
  S.panes = S.panes.filter((id, j) => S.panes.indexOf(id) === j); S.active = TWIN[S.active] || S.panes[0];
  buildPanes(); changed(true);
};
function syncThemeControls() {
  const dark = S.panes.includes('deep-field') && !S.panes.includes('atlas'), light = S.panes.includes('atlas') && !S.panes.includes('deep-field');
  $('mode').textContent = dark ? 'Light mode' : light ? 'Dark mode' : 'Light / dark';
  $('theme').value = S.active;
  for (const i of $('cmp').querySelectorAll('input')) i.checked = S.panes.includes(i.value);
}
// switches
const SW = { highlight: 'Highlights on', labels: 'Names', thumbs: 'Thumbnails', legend: 'Legend on map', stack: 'Stack compared themes in the timeline' };
function buildSwitches() {
  const el = $('switches'); el.replaceChildren();
  for (const [k, label] of Object.entries(SW)) {
    if (k === 'stack') continue;
    const l = document.createElement('label'); l.className = 'switch'; l.innerHTML = `<input type="checkbox" data-k="${k}"><span>${label}</span>`; el.append(l);
    l.querySelector('input').onchange = e => { S[k] = e.target.checked; changed(k === 'highlight' || k === 'stack'); };
  }
  $('stack').onchange = e => { S.stack = e.target.checked; changed(true); };
  $('dpr').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; S.dpr = b.dataset.v; resize(); changed(); });
  $('cvd').onchange = e => { S.cvd = e.target.value; changed(); };
  $('colour').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; S.colour = b.dataset.v; for (const id of THEME_IDS) build(id); changed(true); });
}
function syncSwitches() {
  for (const i of $('switches').querySelectorAll('input')) i.checked = !!S[i.dataset.k];
  $('stack').checked = S.stack; syncSeg('dpr', S.dpr); syncSeg('colour', S.colour); $('cvd').value = S.cvd;
  $('colour-row').hidden = F?.kind !== 'pictures';
  colourNote();
  document.body.dataset.mode = themes[S.active]?.mode || 'dark';
  panesEl.style.filter = S.cvd === 'none' ? '' : `url(#cvd-${S.cvd})`;
  const d = dprNow();
  $('dpr-note').textContent = S.dpr === 'device' ? `Drawing at this screen's density (${d}x).` : d === 1
    ? 'Drawing at 1x: what a standard-density screen shows, magnified here. Lines under 1 px turn grey and soft, text loses weight, 32 px thumbnail sheets serve hexagons up to 34 px.'
    : `Drawing at ${d}x: what a high-density screen (most phones, Mac laptops) shows.`;
}

// ---- tweak panel ------------------------------------------------------------------------------------------------------------
function buildTweaks() {
  const id = S.active, t = base[id], el = $('tweaks'); el.replaceChildren(); $('tw-theme').textContent = t.name;
  if (F?.kind === 'pictures' && t.variants?.picture) { const r = document.createElement('div'); r.className = 'tw'; r.innerHTML = `<label>Colour source</label><div class="seg small" style="grid-column: span 2"><button data-v="density">Density</button><button data-v="raw">Raw</button><button data-v="picture">Tuned</button></div>`; r.querySelectorAll('button').forEach(b => { b.setAttribute('aria-pressed', b.dataset.v === S.colour); b.onclick = () => { S.colour = b.dataset.v; for (const id2 of THEME_IDS) build(id2); changed(true); }; }); el.append(r); }
  for (const tw of (t.tweaks || []).filter(tw => !tw.kinds || tw.kinds.includes(F?.kind || 'pictures'))) {
    const o = overrides[id]?.[tw.path], cur = tw.kind === 'scale' ? (o?.value ?? 1) : tw.kind === 'stop' ? (o?.value ?? (typeof getPath(t, tw.path) === 'object' ? getPath(t, tw.path).w : getPath(t, tw.path))) : (o?.value ?? getPath(t, tw.path));
    const row = document.createElement('div'); row.className = 'tw';
    const show = v => (tw.kind === 'scale' ? `x ${(+v).toFixed(2)}` : tw.kind === 'stop' ? fmtW(+v) : (+v).toFixed(2));
    row.innerHTML = `<label>${tw.label}</label><input type="range" min="${tw.min}" max="${tw.max}" step="${tw.step}" value="${cur}"><output>${show(cur)}</output>`;
    const inp = row.querySelector('input'), out = row.querySelector('output');
    inp.oninput = () => { out.textContent = show(inp.value); setOverride(id, tw.path, tw.kind, +inp.value); };
    el.append(row);
  }
  const n = Object.keys(overrides[id] || {}).length; $('tw-state').textContent = n ? `${n} change${n > 1 ? 's' : ''} from the file` : 'as in the file';
}
$('reset').onclick = () => { delete overrides[S.active]; saveTweaks(); build(S.active); buildTweaks(); changed(true); };
$('copyjson').onclick = async () => {
  const t = clone(themes[S.active]); delete t.version;
  const txt = `// themes/${t.id}.js (tweaked on the design page ${new Date().toISOString().slice(0, 16)})\nexport default ${JSON.stringify(t, null, 2)};\n`;
  try { await navigator.clipboard.writeText(txt); toast('Theme copied: paste it over themes/' + t.id + '.js'); }
  catch { const ta = $('copybox'); ta.value = txt; ta.hidden = false; ta.select(); toast('Select all and copy from the box'); }
};
$('reload').onclick = async () => {
  const id = S.active; base[id] = await loadTheme(id, Date.now()); build(id); buildTweaks(); changed(true); toast(`Reloaded themes/${id}.js`);
};
function toast(t) { const el = $('toast'); el.textContent = t; el.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => { el.hidden = true; }, 2600); }

// ---- legends --------------------------------------------------------------------------------------------------------------
function legendSample(th) {
  // a cell of median count with a picture that is neither very dark nor very light, for the swatches
  let best = 0, bd = 1e9; for (let i = 0; i < F.n; i += 7) { const l = F.col[i * 3] + F.col[i * 3 + 1] + F.col[i * 3 + 2], d = Math.abs(l - 380) + Math.abs(F.count[i] - F.man.count.median); if (d < bd && F.share[i] === 0) { bd = d; best = i; } }
  return best;
}
/** density: the theme's own colour for counts across the range, at a far, a middle and (if shown) a near zoom */
function drawDensityLegend(c, th, W, H, compact = false) {
  useScale(F, th);
  const g = c.getContext('2d'), P = Math.log1p(F.man.count.p995_bundle), i0 = legendSample(th), prodScale = th.density?.scale === 'production' && F.kind === 'pictures';
  if (!compact) g.clearRect(0, 0, W, H); g.font = `11px system-ui, sans-serif`; g.textBaseline = 'middle';
  const zooms = compact ? [[Math.min(S.w, 14), '']] : [[2.69, 'far'], [9, 'mid']];
  const fams = th.layers.fill?.source === 'family' && !compact ? F.man.families.map(f => f.i) : [null];
  const x0 = compact ? 8 : 34, bw = W - x0 - 10; let y = compact ? 16 : 4;
  const bar = compact ? 8 : 10;
  for (const [w, name] of zooms) {
    const L = resolve(th, w);
    if (!compact) { g.fillStyle = '#9a9a9a'; g.fillText(name, 2, y + (fams.length * (bar + 1)) / 2); }
    for (const f of fams) {
      const sv = F.fam[i0], sc = F.col.slice(i0 * 3, i0 * 3 + 3);
      if (f !== null) F.fam[i0] = f; if (th.layers.fill?.source === 'mean' && th.id === 'current') { F.col[i0 * 3] = F.col[i0 * 3 + 1] = F.col[i0 * 3 + 2] = 150; }
      for (let x = 0; x < bw; x++) { const t = x / (bw - 1), cw0 = F.cw[i0]; F.cw[i0] = t; const col = cellColour(th, L, F, i0, false); F.cw[i0] = cw0; g.fillStyle = `rgb(${col[0] | 0},${col[1] | 0},${col[2] | 0})`; g.fillRect(x0 + x, y, 1, bar); }
      F.fam[i0] = sv; F.col.set(sc, i0 * 3); y += bar + 1;
    }
    // the ring (Current): the count glow between cells
    if (th.density.ring && (L.density?.ring || 0) > 0 && (L.gap?.width || 0) > 0) { /* shown in the near row */ }
    y += 3;
  }
  const RG = th.density.ring; if (RG && !compact) {
    g.fillStyle = '#9a9a9a'; g.fillText('ring', 2, y + bar / 2);
    for (let x = 0; x < bw; x++) { const t = x / (bw - 1), a = Math.pow(t, RG.gamma ?? 1) * (RG.max ?? 1), f = css(RG.from), A = f.match(/[\d.]+/g).map(Number), B = css(RG.to).match(/[\d.]+/g).map(Number); let col = A.map((v, j) => v + (B[j] - v) * a); if (RG.rim && t < 0.25) { const s = t / 0.25, sm = s * s * (3 - 2 * s); col = col.map((v, j) => A[j] * 0.55 * (1 - sm) + v * sm); } g.fillStyle = `rgb(${col[0] | 0},${col[1] | 0},${col[2] | 0})`; g.fillRect(x0 + x, y, 1, bar); }
    y += bar + 4;
  }
  // count ticks
  g.fillStyle = compact ? '#fff' : '#bdbdbd'; g.textAlign = 'center';
  // the shared scale: ticks at fixed positions, labelled with this map's own counts there; production's picture scale: fixed counts
  const ticks = prodScale ? (Array.isArray(th.density.legendCounts) ? th.density.legendCounts : [10, 30, 100, 300]).map(n => [Math.min(1, Math.log1p(n) / P), n])
    : [0, 0.25, 0.5, 0.75, 1].map(t => [t, Math.exp(Math.log(F.man.count.lo) + t * (Math.log(F.man.count.hi) - Math.log(F.man.count.lo)))]);
  for (const [t, n] of ticks) { const x = x0 + t * (bw - 1); g.fillRect(x, y - 2, 1, 3); g.fillText((t === 0 && !prodScale ? '≤' : t === 1 && !prodScale ? '≥' : '') + shortCount(Math.round(n)), Math.min(W - 14, Math.max(x0 + 8, x)), y + 7); }
  g.textAlign = 'left'; y += 14;
  // pips
  if (th.density.pips && !compact) {
    const th2 = th.density.pips, labels = [`< ${th2[0]}`, ...th2.slice(0, -1).map((a, j) => `${a}-${th2[j + 1] - 1}`), `${th2[th2.length - 1]}+`];
    let x = x0; g.fillStyle = '#9a9a9a'; g.fillText('pips', 2, y + 6);
    labels.forEach((lab, j) => { g.fillStyle = '#d8cfb8'; for (let p = 0; p <= j; p++) { g.beginPath(); g.arc(x + 4 + p * 6, y + 3, 2.2, 0, 7); g.fill(); } g.fillStyle = '#bdbdbd'; g.fillText(lab, x, y + 13); x += Math.max(36, (j + 1) * 6 + 10); });
    y += 22;
  }
  return y;
}
/** highlight: three cells of the fixture drawn as the theme draws them, lit, partly lit (any added picture) and dimmed */
function drawHighlightLegend(c, th, W, w) {
  const g = c.getContext('2d'); g.clearRect(0, 0, c.width, c.height);
  const i = legendSample(th), R = 22, names = ['lit', 'partly', 'dimmed'], sels = [1, F.man.highlight.kind === 'facet' ? 0.35 : 0.55, 0];
  g.fillStyle = th.palette.water; g.fillRect(0, 0, W, 64);
  sels.forEach((s, j) => { legendCell(g, F, th, i, 30 + j * 62, 28, R, w, { sel: s }); g.fillStyle = th.palette.ink || '#fff'; g.font = '10px system-ui, sans-serif'; g.textAlign = 'center'; g.fillText(names[j], 30 + j * 62, 58); });
  // the same three as flat colour, as far out
  const L = resolve(th, 2.69);
  sels.forEach((s, j) => { const s0 = F.sel[i]; F.sel[i] = s; const col = cellColour(th, L, F, i, true); F.sel[i] = s0; g.fillStyle = `rgb(${col[0] | 0},${col[1] | 0},${col[2] | 0})`; g.fillRect(200 + j * 14, 18, 12, 12); });
  g.fillStyle = th.palette.ink || '#fff'; g.textAlign = 'left'; g.fillText('far', 200, 44);
}
function buildLegends() {
  const el = $('legends'); el.replaceChildren();
  for (const id of S.panes) {
    const th = themes[id], box = document.createElement('div'); box.className = 'legend';
    box.innerHTML = `<div class="lg-h" style="border-color:${th.accent}">${nameOf(id)}</div><div class="lg-l">${th.density.label}${th.density.scale === 'map' || F.kind !== 'pictures' ? ` <span title="${(th.density.scaleNote || '').replace(/"/g, '&quot;')}">(shared scale: ${F.man.noun?.[1] || 'pictures'} per cell on this map)</span>` : ''}</div><canvas class="lg-d"></canvas><div class="lg-l">${th.highlight.label}</div><canvas class="lg-h2"></canvas><p class="check">Checked: ${th.density.check} ${th.highlight.check}</p>`;
    el.append(box);
    const d = box.querySelector('.lg-d'), h = box.querySelector('.lg-h2'), W = 280, r = devicePixelRatio || 1;
    d.width = W * r; d.height = 120 * r; d.style.width = W + 'px'; d.getContext('2d').scale(r, r);
    const used = drawDensityLegend(d, th, W, 120); d.style.height = used + 'px'; d.height = used * r; d.getContext('2d').scale(r, r); drawDensityLegend(d, th, W, used);
    h.width = W * r; h.height = 64 * r; h.style.width = W + 'px'; h.style.height = '64px'; h.getContext('2d').scale(r, r);
    if (F.man.highlight.kind === 'none' || !F.hasThumbs) { h.hidden = true; box.querySelectorAll('.lg-l')[1].hidden = true; } else drawHighlightLegend(h, th, W, Math.max(S.w, 40));
  }
}
function drawPaneLegend(p, th) {
  p.lg.hidden = !S.legend; if (!S.legend) return;
  const W = 190, H = 40, r = dprNow(); if (p.lg.width !== W * r) { p.lg.width = W * r; p.lg.height = H * r; p.lg.style.width = W + 'px'; p.lg.style.height = H + 'px'; }
  const g = p.lg.getContext('2d'); g.setTransform(r, 0, 0, r, 0, 0); g.clearRect(0, 0, W, H); g.fillStyle = 'rgba(8,10,12,0.86)'; g.beginPath(); g.roundRect(0, 0, W, H, 6); g.fill();
  if (S.colour === 'raw' && F.kind === 'pictures' && p.id !== 'current') {      // raw colour: the fill carries no count, so no ramp
    g.font = '10px system-ui, sans-serif'; g.fillStyle = '#ddd'; g.textAlign = 'left'; g.textBaseline = 'middle'; g.fillText('one colour per cell (raw):', 8, 14); g.fillText('the fill shows no count', 8, 28); return;
  }
  drawDensityLegend(p.lg, th, W, H, true);
  g.font = '10px system-ui, sans-serif'; g.fillStyle = '#ddd'; g.textAlign = 'left'; g.textBaseline = 'middle'; g.fillText(`${F.man.noun?.[1] || 'pictures'} per cell, at ${fmtW(Math.min(S.w, 14))}`, 8, 8);
}

// ---- pins -------------------------------------------------------------------------------------------------------------------
let userPins = []; let hiddenStarters = new Set();
try { userPins = JSON.parse(localStorage.getItem(KEY_PINS) || '[]'); hiddenStarters = new Set(JSON.parse(localStorage.getItem(KEY_HIDE) || '[]')); } catch { userPins = []; }
const savePins = () => { localStorage.setItem(KEY_PINS, JSON.stringify(userPins)); localStorage.setItem(KEY_HIDE, JSON.stringify([...hiddenStarters])); };
function allPins() {
  const mine = new Map(userPins.map(p => [p.id, p]));
  const st = S.starters ? STARTER_PINS.filter(p => !hiddenStarters.has(p.id) && !mine.has(p.id)).map(p => ({ ...p, starter: true })) : [];
  return [...st, ...userPins].filter(p => p.fx === S.fx || !p.fx).sort((a, b) => a.w - b.w);
}
const pinColour = p => (p.theme === '*' ? '#bbbbbb' : base[p.theme]?.accent || '#bbb');
function pinTitle(p) { return `${p.theme === '*' ? 'All themes' : base[p.theme]?.name || p.theme} · ${fmtW(p.w)}: ${p.note || '(no note)'}`; }
function addPin() {
  const p = { id: 'p' + Date.now().toString(36), fx: S.fx, theme: S.panes.length === 1 ? S.active : '*', w: +S.w.toFixed(3), cx: +S.cx.toFixed(2), cy: +S.cy.toFixed(2), note: '', author: 'you', made: new Date().toISOString().slice(0, 10) };
  userPins.push(p); savePins(); renderPins(p.id); changed(true); hashSoon();
}
$('pin').onclick = addPin;
async function goPin(id) {
  const p = allPins().find(x => x.id === id) || userPins.find(x => x.id === id) || STARTER_PINS.find(x => x.id === id); if (!p) return;
  if (p.fx && p.fx !== S.fx) await openFixture(p.fx, true);      // a pin made on the other pictures
  if (p.state?.colour && p.state.colour !== S.colour) { S.colour = p.state.colour; for (const id of THEME_IDS) build(id); }
  if (p.theme !== '*' && base[p.theme]) S.tab = Math.max(0, S.panes.indexOf(p.theme));
  if (p.theme !== '*' && base[p.theme] && !S.panes.includes(p.theme)) { if (S.panes.length === 1) S.panes = [p.theme]; else S.panes[S.panes.length - 1] = p.theme; S.active = p.theme; buildPanes(); syncThemeControls(); }
  Object.assign(S, { highlight: false, open: -1 }, p.state || {}); renderDetail(); if (!p.state?.colour && S.colour !== 'density' && F.kind === 'pictures') { S.colour = 'density'; for (const id of THEME_IDS) build(id); }      // a pin says whether highlights were on
  setView({ w: p.w, cx: p.cx, cy: p.cy }); changed(true);
  document.querySelectorAll('.pinrow').forEach(r => r.classList.toggle('cur', r.dataset.id === id));
}
function renderPins(editId) {
  const list = $('pinlist'); list.replaceChildren();
  const pins = allPins().filter(p => p.theme === '*' || S.panes.includes(p.theme));
  if (!pins.length) list.innerHTML = '<p class="dim">No pins for the themes shown. "Pin this" (or the key P) marks the current view.</p>';
  for (const p of pins) {
    const row = document.createElement('div'); row.className = 'pinrow'; row.dataset.id = p.id;
    row.innerHTML = `<div class="ph"><span class="dot" style="background:${pinColour(p)}"></span><button class="go small">${fmtW(p.w)}</button><span class="who">${p.theme === '*' ? 'all themes' : base[p.theme]?.name || p.theme}${p.starter ? ' · starter' : ''}</span><button class="ed small">Edit</button><button class="del small">${p.starter ? 'Hide' : 'Delete'}</button></div><div class="pn"></div>`;
    row.querySelector('.pn').textContent = p.note || '(no note)';
    row.querySelector('.go').onclick = () => goPin(p.id);
    row.querySelector('.pn').onclick = () => goPin(p.id);
    row.querySelector('.del').onclick = () => { if (p.starter) hiddenStarters.add(p.id); else userPins = userPins.filter(x => x.id !== p.id); savePins(); renderPins(); changed(true); };
    const edit = () => {
      const ta = document.createElement('textarea'); ta.value = p.note || ''; ta.rows = 3; row.querySelector('.pn').replaceWith(ta); ta.focus();
      const keep = document.createElement('div'); keep.className = 'row';
      keep.innerHTML = `<label class="small">Theme <select><option value="*">all</option>${THEME_IDS.map(id => `<option value="${id}">${base[id].name}</option>`).join('')}</select></label><button class="small sv">Save</button><button class="small here">Move to this view</button>`;
      keep.querySelector('select').value = p.theme; row.append(keep);
      const save = (here = false) => {
        let q = userPins.find(x => x.id === p.id); if (!q) { q = { ...p }; delete q.starter; q.author = 'you (edited starter)'; userPins.push(q); }
        q.note = ta.value; q.theme = keep.querySelector('select').value; if (here) Object.assign(q, { w: +S.w.toFixed(3), cx: +S.cx.toFixed(2), cy: +S.cy.toFixed(2), fx: S.fx });
        savePins(); renderPins(); changed(true); hashSoon();
      };
      keep.querySelector('.sv').onclick = () => save(); keep.querySelector('.here').onclick = () => save(true);
      ta.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) save(); });
    };
    row.querySelector('.ed').onclick = edit;
    list.append(row); if (p.id === editId) edit();
  }
  // markers on the slider
  const mk = $('slider-marks'); mk.replaceChildren();
  for (const p of pins) { const b = document.createElement('button'); b.className = 'mark'; b.style.left = (toU(p.w) * 100) + '%'; b.style.setProperty('--c', pinColour(p)); b.title = pinTitle(p); b.onclick = () => goPin(p.id); mk.append(b); }
}
$('export').onclick = () => {
  const blob = new Blob([JSON.stringify({ format: 'hexmap-design-pins-1', exported: new Date().toISOString(), pins: userPins, hiddenStarters: [...hiddenStarters] }, null, 2)], { type: 'application/json' });
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `hexmap-design-pins-${new Date().toISOString().slice(0, 10)}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
};
$('import').onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  try { const j = JSON.parse(await f.text()); mergePins(j.pins || j); toast(`Imported ${(j.pins || j).length} pins`); } catch (err) { toast('Not a pins file: ' + err.message); }
  e.target.value = '';
};
function mergePins(list) { const ids = new Map(userPins.map(p => [p.id, p])); for (const p of list) if (p && p.id && typeof p.w === 'number') ids.set(p.id, p); userPins = [...ids.values()]; savePins(); renderPins(); changed(true); }
$('starter').onchange = e => { S.starters = e.target.checked; if (S.starters) hiddenStarters.clear(); savePins(); renderPins(); changed(true); };

// ---- hash (a pinned view can be sent as a link) -------------------------------------------------------------------------
const b64 = s => btoa(unescape(encodeURIComponent(s))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const unb64 = s => decodeURIComponent(escape(atob(s.replace(/-/g, '+').replace(/_/g, '/'))));
function hashOf(withPins) {
  const p = new URLSearchParams();
  p.set('theme', S.active); if (S.panes.length > 1 || S.panes[0] !== S.active) p.set('cmp', S.panes.join(','));
  p.set('fx', S.fx); p.set('w', S.w.toFixed(3)); p.set('x', S.cx.toFixed(2)); p.set('y', S.cy.toFixed(2));
  if (S.highlight) p.set('hl', 1); if (!S.labels) p.set('lab', 0); if (!S.thumbs) p.set('th', 0); if (S.dpr !== 'device') p.set('dpr', S.dpr); if (S.cvd !== 'none') p.set('cvd', S.cvd);
  if (S.region !== null) p.set('reg', S.region); if (S.colour === 'picture') p.set('col', 'pic'); if (S.colour === 'raw') p.set('col', 'raw'); if (S.open >= 0) p.set('open', S.open);
  if (withPins && userPins.length) p.set('pins', b64(JSON.stringify(userPins)));
  return '#' + p.toString();
}
let hashT = 0; function hashSoon() { clearTimeout(hashT); hashT = setTimeout(() => history.replaceState(null, '', hashOf(false)), 250); }
$('copylink').onclick = async () => { const url = location.href.split('#')[0] + hashOf(true); try { await navigator.clipboard.writeText(url); toast('Link copied (view, themes, switches and your pins)'); } catch { prompt('Copy this link', url); } };
function readHash() {
  const h = new URLSearchParams(location.hash.slice(1)); const v = {};
  if (h.get('theme') && THEME_IDS.includes(h.get('theme'))) S.active = h.get('theme');
  S.panes = h.get('cmp') ? h.get('cmp').split(',').filter(id => THEME_IDS.includes(id)).slice(0, 4) : [S.active]; if (!S.panes.length) S.panes = [S.active];
  if (!S.panes.includes(S.active)) S.active = S.panes[0];
  if (h.get('fx') && FIXTURES[h.get('fx')]) S.fx = h.get('fx');
  for (const [k, key] of [['w', 'w'], ['x', 'cx'], ['y', 'cy']]) if (h.get(k) !== null && isFinite(+h.get(k))) v[key] = +h.get(k);
  S.highlight = h.get('hl') === '1'; S.labels = h.get('lab') !== '0'; S.thumbs = h.get('th') !== '0'; S.dpr = h.get('dpr') || 'device'; S.cvd = h.get('cvd') || 'none';
  S.region = h.get('reg') !== null ? +h.get('reg') : null; S.colour = h.get('col') === 'pic' ? 'picture' : h.get('col') === 'raw' ? 'raw' : 'density'; S.open = h.get('open') !== null ? +h.get('open') : -1;
  if (h.get('pins')) { try { mergePins(JSON.parse(unb64(h.get('pins')))); } catch (e) { console.warn('pins in link', e); } }
  return v;
}

// ---- timeline ---------------------------------------------------------------------------------------------------------------
const tl = createTimeline($('timeline'), $('tl-tip'), {
  onSeek: w => setView({ w }),
  onPin: id => goPin(id),
  onStop: (th, name, w) => setOverride(th, `stops.${name}`, 'stop', +w.toFixed(3)),
  onKey: (th, layer, prop, i, w) => {
    const t = themes[th], kf = clone(t.layers[layer][prop]), at = kf[i][0], ref = refOf(at);
    if (ref) { setOverride(th, `stops.${ref.name}`, 'stop', +(w / ref.factor).toFixed(3)); return; }
    kf[i][0] = +w.toFixed(3); setOverride(th, `layers.${layer}.${prop}`, 'value', kf);
  },
});
function renderTimeline() {
  const ids = S.stack ? S.panes : [S.active];
  tl.render({ themes: ids.map(id => themes[id]), w: S.w, F, pins: allPins().filter(p => p.theme === '*' || ids.includes(p.theme)).map(p => ({ id: p.id, w: p.w, colour: pinColour(p), title: pinTitle(p) })) });
}
let tlT = 0;
function changed(structural = false) {
  dirty = true; syncSwitches(); hashSoon();
  if (structural) { clearTimeout(tlT); tlT = setTimeout(() => { renderTimeline(); buildLegends(); buildTweaks(); renderPins(); syncThemeControls(); }, 30); }
}
new ResizeObserver(() => { if (F) renderTimeline(); }).observe($('timeline'));

// ---- theme cards (intent, rationale) ----------------------------------------------------------------------------------------
function buildCards() {
  const el = $('cards'); el.replaceChildren();
  for (const id of THEME_IDS) {
    const t = base[id]; if (id === 'atlas-dark' || id === 'board') continue;
    const c = document.createElement('article'); c.className = 'card'; c.style.borderColor = t.accent;
    c.innerHTML = `<h3>${nameOf(id)}</h3><p></p><dl><dt>What it is for</dt><dd></dd><dt>What it costs</dt><dd></dd><dt>Porting to the WebGL page</dt><dd></dd></dl>`;
    c.querySelector('p').textContent = t.intent; const dd = c.querySelectorAll('dd'); dd[0].textContent = t.rationale?.for || ''; dd[1].textContent = t.rationale?.costs || ''; dd[2].textContent = t.rationale?.port || '';
    el.append(c);
  }
}

// ---- start ------------------------------------------------------------------------------------------------------------------
(async function start() {
  // themes are required: each import is tried twice (the LAN server can drop a request under load), then named plainly
  for (const id of THEME_IDS) {
    try { base[id] = await loadTheme(id).catch(() => new Promise(r => setTimeout(r, 800)).then(() => loadTheme(id, Date.now()))); }
    catch (e) { throw new Error(`could not load themes/${id}.js (${e.message}). Reload the page; if it persists the file is missing from the deploy.`); }
    build(id);
  }
  const v = readHash();
  buildThemeControls(); buildSwitches(); buildCards(); buildPanes();
  $('starter').checked = S.starters;
  await openFixture(S.fx, true).catch(async e => { await new Promise(r => setTimeout(r, 800)); delete fixtures[S.fx]; return openFixture(S.fx, true); });
  setView(v.cx !== undefined && v.cy !== undefined ? v : { ...PRESETS[0].view(), ...(v.w ? { ...regionCentre(regionNow()), w: v.w } : {}) }, false);
  syncThemeControls(); changed(true);
  window.study = { S, themes, get F() { return F; }, setView, goPin, openFixture, ready: true, stats: () => lastStats, PRESETS, frameNow: () => { dirty = true; } };
  window.__study = { ...window.study, pages: () => F?.pagesDump?.() || [] };      // debug: every picture sheet's state
})().catch(e => { console.error(e); $('loading').hidden = false; $('loading').textContent = 'Failed to start: ' + e.message; });
