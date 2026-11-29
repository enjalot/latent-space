/** knobs: the design-knobs panel and its state. State lives in the URL hash (only values that differ from the
 *  defaults), so a setting can be shared as a link. Does not own what a knob does: main.js subscribes. */
import { WORLDS } from './world.js';

export const SCHEMA = [
  { section: 'World' },
  { key: 'world', label: 'world', type: 'select', options: Object.keys(WORLDS), names: WORLDS, def: 'world-v1', hint: 'reloads' },
  { section: 'Blocks' },
  { key: 'fill', label: 'cube fill', type: 'range', min: 0.3, max: 1, step: 0.01, def: 0.62, hint: '1 = solid mass, 0.55 = open lattice' },
  { key: 'bySize', label: 'size by count', type: 'range', min: 0, max: 1, step: 0.05, def: 0.5, hint: 'fuller blocks draw bigger' },
  { key: 'mosaic', label: 'face mosaic', type: 'select', options: ['1', '4', '8'], names: { 1: '1 image', 4: '4×4', 8: '8×8' }, def: '4' },
  { key: 'look', label: 'face look', type: 'select', options: ['mosaic', 'interior'], names: { mosaic: 'flat mosaic', interior: 'room (parallax)' }, def: 'mosaic' },
  { key: 'rim', label: 'rim glow', type: 'range', min: 0, max: 1.5, step: 0.05, def: 0.5, hint: 'brighter = more images' },
  { key: 'tint', label: 'far tint', type: 'range', min: 0, max: 1, step: 0.05, def: 0.15, hint: 'cluster colour at a distance' },
  { section: 'Going in' },
  { key: 'treatment', label: 'treatment', type: 'select', options: ['breach', 'peel', 'dive', 'tunnel', 'fade'], def: 'breach' },
  { key: 'duration', label: 'duration', type: 'select', options: ['0.6', '1.5', '3'], names: { 0.6: '0.6 s', 1.5: '1.5 s', 3: '3 s' }, def: '1.5' },
  { section: 'Inside a block' },
  { key: 'spacing', label: 'leaf spacing', type: 'range', min: 2, max: 12, step: 0.5, def: 5, hint: 'metres between leaf cells (next entry)' },
  { key: 'leafSize', label: 'leaf size', type: 'range', min: 0.25, max: 1, step: 0.01, def: 0.5, hint: 'tile ÷ cell' },
  { key: 'placement', label: 'grid ↔ map', type: 'range', min: 0, max: 1, step: 0.05, def: 0, hint: '0 = cell centres, 1 = where the images sit (next entry)' },
  { key: 'tilePx', label: 'leaf tiles', type: 'select', options: ['32', '64'], names: { 32: '32 px', 64: '64 px' }, def: '64', hint: 'next entry' },
  { key: 'sharp', label: 'sharp near thumbs', type: 'toggle', def: true },
  { key: 'portals', label: 'neighbour portals', type: 'toggle', def: true },
  { section: 'Air' },
  { key: 'draw', label: 'fog / draw distance', type: 'range', min: 0.3, max: 3, step: 0.05, def: 1 },
  { key: 'speed', label: 'fly speed', type: 'range', min: 10, max: 150, step: 5, def: 45, hint: 'm/s beside a block; up to 8× in open space' },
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
  function write() {
    clearTimeout(writing);
    writing = setTimeout(() => {
      const q = new URLSearchParams();
      for (const it of ITEMS) if (state[it.key] !== it.def) q.set(it.key, format(it, state[it.key]));
      const hash = q.toString();
      history.replaceState(null, '', hash ? '#' + hash : location.pathname + location.search);
    }, 150);
  }
  read();
  const inputs = {};
  function set(key, value, { silent = false } = {}) {
    if (state[key] === value) return;
    state[key] = value; sync(key); write();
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
    const row = document.createElement('label'); row.className = 'knob knob-' + it.type; row.title = it.hint || '';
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
    body.append(row); inputs[it.key] = { input, out };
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
  return { state, set, onChange(cb) { listeners.push(cb); }, setOpen, items: ITEMS };
}
