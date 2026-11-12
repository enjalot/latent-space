/** knobs: the design-knobs panel and its state (same mechanics as proto/grid/knobs.js so the two prototypes feel
 *  alike). State lives in the URL hash (only values that differ from the defaults), so a setting can be shared
 *  as a link. Does not own what a knob does: main.js subscribes. */
import { BUNDLES } from './world.js';

export const SCHEMA = [
  { section: 'World' },
  { key: 'world', label: 'clustering', type: 'select', options: Object.keys(BUNDLES), names: BUNDLES, def: 'world-v1', hint: 'reloads · keys 1 2 3 4' },
  { key: 'wild', label: 'wilderness', type: 'select', options: ['dust', 'cells', 'hidden'], names: { dust: 'drifting dust (bubbles of pictures)', cells: 'same as clusters', hidden: 'left out' }, def: 'dust', hint: 'EVoC only: the 200 stray groups' },
  { section: 'Clusters' },
  { key: 'shape', label: 'shape', type: 'select', options: ['sphere', 'ellipsoid', 'rounded', 'blob'], names: { sphere: 'sphere', ellipsoid: 'ellipsoid (old-map axes)', rounded: 'rounded cube', blob: 'blob (low-poly)' }, def: 'sphere' },
  { key: 'look', label: 'surface look', type: 'select', options: ['cell', 'mosaic', 'triplanar'], names: { cell: 'cell: membrane + sparks when near', mosaic: 'plain mosaic', triplanar: 'triplanar mosaic' }, def: 'cell' },
  { key: 'surface', label: 'near surface', type: 'select', options: ['atlas', 'sharp'], names: { atlas: '4×4 atlas only (nothing on demand)', sharp: '8×8 for the nearest four (≈50 KB each)' }, def: 'atlas' },
  { key: 'spread', label: 'world spacing', type: 'range', min: 140, max: 520, step: 10, def: 260, hint: 'metres per layout unit' },
  { key: 'size', label: 'cluster size', type: 'range', min: 0.4, max: 1.3, step: 0.05, def: 1, hint: '1 = the bundle’s radii (no overlap)' },
  { key: 'lines', label: 'constellation lines', type: 'toggle', def: true },
  { key: 'tags', label: 'name tags', type: 'toggle', def: true },
  { key: 'glow', label: 'far lanterns', type: 'range', min: 0, max: 1.5, step: 0.05, def: 1, hint: 'coloured glow once fog takes the shape' },
  { key: 'rim', label: 'rim glow', type: 'range', min: 0, max: 1.5, step: 0.05, def: 0.5, hint: 'brighter = more images' },
  { key: 'tint', label: 'far tint', type: 'range', min: 0, max: 1, step: 0.05, def: 0.15, hint: 'cluster colour at a distance' },
  { section: 'Going in' },
  { key: 'treatment', label: 'treatment', type: 'select', options: ['breach', 'peel', 'dive', 'tunnel', 'fade'], def: 'breach' },
  { key: 'duration', label: 'duration', type: 'select', options: ['0.6', '1.5', '3'], names: { 0.6: '0.6 s', 1.5: '1.5 s', 3: '3 s' }, def: '1.5' },
  { section: 'Inside a cluster' },
  { key: 'spacing', label: 'leaf spacing', type: 'range', min: 3, max: 16, step: 0.5, def: 8, hint: 'metres per leaf cell (next entry)' },
  { key: 'pointSize', label: 'picture size', type: 'range', min: 0.2, max: 1, step: 0.01, def: 0.45, hint: 'picture ÷ leaf cell' },
  { key: 'inside', label: 'shows', type: 'select', options: ['pictures', 'leaves'], names: { pictures: 'up to 8 pictures per leaf, on the map', leaves: 'one face per leaf' }, def: 'pictures', hint: 'next entry' },
  { key: 'ease', label: 'ease piles apart', type: 'toggle', def: true, hint: 'a leaf’s pictures stop overlapping (next entry)' },
  { key: 'sharp', label: 'sharp near thumbs', type: 'toggle', def: true },
  { key: 'kin', label: 'kin windows', type: 'toggle', def: true },
  { section: 'Air' },
  { key: 'draw', label: 'fog / draw distance', type: 'range', min: 0.3, max: 3, step: 0.05, def: 1 },
  { key: 'speed', label: 'fly speed', type: 'range', min: 6, max: 40, step: 1, def: 18, hint: 'm/s outside; inside is half' },
  { section: 'Readouts' },
  { key: 'stats', label: 'FPS / bytes', type: 'toggle', def: false },
  { key: 'hunt', label: 'hunt', type: 'toggle', def: false },
  { key: 'target', label: 'hunt target', type: 'range', min: 0, max: 11, step: 1, def: 0 },
];
const ITEMS = SCHEMA.filter(s => s.key);

function parse(item, raw) {
  if (item.type === 'toggle') return raw === '1' || raw === 'true';
  if (item.type === 'range') { const v = Number(raw); return Number.isFinite(v) ? Math.min(item.max, Math.max(item.min, v)) : item.def; }
  return item.options.includes(raw) ? raw : item.def;
}
const format = (item, v) => (item.type === 'toggle' ? (v ? '1' : '0') : String(v));

export function createKnobs({ panel, toggle, startOpen }) {
  const state = {}, listeners = [];
  function read() {
    const q = new URLSearchParams(location.hash.slice(1));
    for (const it of ITEMS) state[it.key] = q.has(it.key) ? parse(it, q.get(it.key)) : it.def;
  }
  let writing = null;
  function write(now = false) {
    clearTimeout(writing);
    const go = () => {
      const q = new URLSearchParams();
      for (const it of ITEMS) if (state[it.key] !== it.def) q.set(it.key, format(it, state[it.key]));
      const hash = q.toString();
      history.replaceState(null, '', hash ? '#' + hash : location.pathname + location.search);
    };
    if (now) go(); else writing = setTimeout(go, 150);
  }
  read();
  const inputs = {};
  function set(key, value, { silent = false } = {}) {
    if (state[key] === value) return;
    state[key] = value; sync(key); write(key === 'world');
    if (!silent) for (const cb of listeners) cb(key, value);
  }
  function sync(key) {
    const el = inputs[key]; if (!el) return;
    const it = ITEMS.find(i => i.key === key);
    if (it.type === 'toggle') el.input.checked = state[key]; else el.input.value = state[key];
    if (el.out) el.out.textContent = it.type === 'range' ? (+state[key]).toFixed(it.step < 0.1 ? 2 : it.step < 1 ? 1 : 0) : '';
  }
  // ---- panel DOM ----
  const body = document.createElement('div'); body.className = 'knob-body';
  for (const it of SCHEMA) {
    if (it.section) { const h = document.createElement('h3'); h.textContent = it.section; body.append(h); continue; }
    const row = document.createElement('label'); row.className = 'knob knob-' + it.type; row.title = it.hint || ''; row.dataset.key = it.key;
    const name = document.createElement('span'); name.className = 'knob-name'; name.textContent = it.label; row.append(name);
    let input, out = null;
    if (it.type === 'range') {
      input = Object.assign(document.createElement('input'), { type: 'range', min: it.min, max: it.max, step: it.step });
      out = document.createElement('output');
      input.addEventListener('input', () => set(it.key, Number(input.value)));
    } else if (it.type === 'select') {
      input = document.createElement('select');
      for (const o of it.options) input.append(Object.assign(document.createElement('option'), { value: o, textContent: it.names?.[o] ?? o }));
      input.addEventListener('change', () => set(it.key, input.value));
    } else {
      input = Object.assign(document.createElement('input'), { type: 'checkbox' });
      input.addEventListener('change', () => set(it.key, input.checked));
    }
    row.append(input); if (out) row.append(out);
    if (it.hint) { const hint = document.createElement('small'); hint.textContent = it.hint; row.append(hint); }
    body.append(row); inputs[it.key] = { input, out, row };
  }
  const foot = document.createElement('div'); foot.className = 'knob-foot';
  const reset = Object.assign(document.createElement('button'), { textContent: 'reset all', type: 'button' });
  reset.onclick = () => { for (const it of ITEMS) if (it.key !== 'world') set(it.key, it.def); };
  const copy = Object.assign(document.createElement('button'), { textContent: 'copy link', type: 'button' });
  copy.onclick = () => { setTimeout(() => navigator.clipboard?.writeText(location.href).then(() => { copy.textContent = 'copied'; setTimeout(() => (copy.textContent = 'copy link'), 1200); }, () => {}), 200); };
  foot.append(reset, copy); body.append(foot);
  panel.append(body);
  for (const it of ITEMS) sync(it.key);
  const setOpen = open => { panel.classList.toggle('open', open); toggle.setAttribute('aria-expanded', open); };
  toggle.addEventListener('click', () => setOpen(!panel.classList.contains('open')));
  setOpen(startOpen);
  addEventListener('hashchange', () => { const before = { ...state }; read(); for (const it of ITEMS) if (before[it.key] !== state[it.key]) { sync(it.key); for (const cb of listeners) cb(it.key, state[it.key]); } });
  return { state, set, onChange(cb) { listeners.push(cb); }, setOpen, items: ITEMS, row: key => inputs[key]?.row };
}
