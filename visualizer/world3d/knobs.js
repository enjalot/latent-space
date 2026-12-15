/** knobs: the design-knobs panel and its state (same mechanics as experiments/grid/knobs.js so the two prototypes feel
 *  alike). State lives in the URL hash (only values that differ from the defaults), so a setting can be shared
 *  as a link. Does not own what a knob does: main.js subscribes. */
import { BUNDLES } from './world.js';
import { DEFAULT_WORLD, MAP2D_URL, MAP2D, HOME_URL } from './config.js';

export const SCHEMA = [
  { section: 'World' },
  { key: 'world', label: 'clustering', type: 'select', options: Object.keys(BUNDLES), names: BUNDLES, def: DEFAULT_WORLD, hint: 'reloads · keys 1–9, 0' },
  { key: 'wild', label: 'wilderness', type: 'select', options: ['dust', 'cells', 'hidden'], names: { dust: 'drifting dust (bubbles of pictures)', cells: 'same as clusters', hidden: 'left out' }, def: 'dust', hint: 'EVoC only: the 200 stray groups' },
  { key: 'layout', label: 'layout', type: 'select', options: ['packed', 'spaced', 'map'], names: { packed: 'packed: by similarity, spaced apart', spaced: 'map, spaced apart', map: 'map: true places (shapes overlap)' }, def: 'spaced', hint: 'key M cycles' },
  { key: 'spacer', label: 'spacing method', type: 'select', options: ['legacy', 'jacobi', 'shape', 'prism', 'cartogram'], names: { legacy: 'legacy: sequential bounding spheres', jacobi: 'scale-first Jacobi (spheres)', shape: 'shape-SAT (actual shell clearance)', prism: 'PRISM 3D (neighbour stress + shells)', cartogram: 'cartogram (equal flight corridors)' }, def: 'prism', hint: 'how overlap is cleared (best with layout = map, spaced apart)' },
  { key: 'expand', label: 'map expansion', type: 'range', min: 0.5, max: 1.8, step: 0.05, def: 1.5, hint: 'uniform scale multiplier before local overlap clearing (non-legacy methods)' },
  { key: 'sizing', label: 'cluster size', type: 'select', options: ['population', 'equal', 'footprint'], names: { population: 'by population (volume = images)', equal: 'all the same', footprint: 'by spread in the original map' }, def: 'population' },
  { section: 'The original map (map layout)' },
  { key: 'hulls', label: 'cluster shapes', type: 'toggle', def: true, hint: 'key C' },
  { key: 'points', label: 'image points', type: 'select', options: ['off', '100k', '300k', 'all'], names: { off: 'off', '100k': '100,000 (a sample)', '300k': '300,000 (a sample)', all: 'all 1,080,814' }, def: '300k', hint: 'key O · 6.5 MB once' },
  { key: 'dot', label: 'point size', type: 'range', min: 0.4, max: 3, step: 0.1, def: 1 },
  { key: 'grid', label: 'fine grid', type: 'toggle', def: false, hint: 'key G · the game’s 160³ voxels' },
  { section: 'Clusters' },
  { key: 'shape', label: 'shape', type: 'select', options: ['wrap', 'voxels', 'hull', 'sphere', 'ellipsoid', 'rounded', 'blob'], names: { wrap: 'shell: shrinkwrapped around what is inside', voxels: 'loose voxels: the cells its inside occupies', hull: 'hull of the cluster’s core in the map', sphere: 'sphere', ellipsoid: 'ellipsoid (old-map axes)', rounded: 'rounded cube', blob: 'noise blob (decorative, not data)' }, def: 'wrap' },
  { key: 'palette', label: 'colours', type: 'select', options: ['mono', 'few', 'many'], names: { mono: 'one colour', few: 'six, by region', many: 'one per cluster' }, def: 'mono' },
  { key: 'look', label: 'surface look', type: 'select', options: ['mosaic', 'cell', 'triplanar'], names: { cell: 'cell: membrane + sparks when near', mosaic: 'plain mosaic', triplanar: 'triplanar mosaic' }, def: 'mosaic', hint: 'hulls are always triplanar' },
  { key: 'surface', label: 'near surface', type: 'select', options: ['atlas', 'sharp'], names: { atlas: '4×4 atlas only (nothing on demand)', sharp: '8×8 for the nearest ten (≈50 KB each)' }, def: 'sharp' },
  { key: 'spread', label: 'world spacing', type: 'range', min: 140, max: 520, step: 10, def: 260, hint: 'metres per layout unit' },
  { key: 'gap', label: 'air between clusters', type: 'range', min: 0.6, max: 2.5, step: 0.05, def: 1.3, hint: '1 = bounding spheres just touch (packed and spaced layouts)' },
  { key: 'size', label: 'size multiplier', type: 'range', min: 0.4, max: 1.3, step: 0.05, def: 1, hint: '1 = the bundle’s radii (no overlap)' },
  { key: 'lines', label: 'constellation lines', type: 'toggle', def: true },
  { key: 'tags', label: 'name tags', type: 'toggle', def: true },
  { key: 'hud', label: 'HUD', type: 'toggle', def: true, hint: 'a console bar across the top, and a tag under the pointer naming what you aim at (signs stay small)' },
  { key: 'ship', label: 'ship', type: 'toggle', def: true, hint: 'fly a ship from behind; touching a cluster with it breaches' },
  { key: 'peek', label: 'peek into leaves', type: 'toggle', def: true, hint: 'pictures pop out of the leaf you point at' },
  { key: 'naming', label: 'names from', type: 'select', options: ['places', 'vocabulary'], names: { places: 'from its images (captioned, then named)', vocabulary: 'best phrase from a fixed list (first version)' }, def: 'places' },
  { key: 'glow', label: 'count halo', type: 'range', min: 0, max: 1.5, step: 0.05, def: 0.7, hint: 'halo size and brightness = number of images' },
  { key: 'rim', label: 'count light', type: 'range', min: 0, max: 1.5, step: 0.05, def: 0.5, hint: 'fuller clusters are lit from within' },
  { key: 'tint', label: 'far tint', type: 'range', min: 0, max: 1, step: 0.05, def: 0.15, hint: 'cluster colour at a distance (not with one colour)' },
  { section: 'Going in' },
  { key: 'treatment', label: 'treatment', type: 'select', options: ['breach', 'peel', 'dive', 'tunnel', 'fade'], def: 'breach' },
  { key: 'duration', label: 'duration', type: 'select', options: ['0.6', '1.5', '3'], names: { 0.6: '0.6 s', 1.5: '1.5 s', 3: '3 s' }, def: '1.5' },
  { section: 'Inside a cluster' },
  { key: 'spacing', label: 'leaf spacing', type: 'range', min: 3, max: 16, step: 0.5, def: 8, hint: 'metres per leaf cell' },
  { key: 'pointSize', label: 'leaf size', type: 'range', min: 0.15, max: 1, step: 0.01, def: 0.32, hint: 'how much of its cell a leaf fills (0.45 = the fullest leaf fills 90%)' },
  { key: 'inside', label: 'shows', type: 'select', options: ['pictures', 'leaves', 'cubes'], names: { pictures: 'up to 8 pictures per leaf, on the map', leaves: 'one face per leaf', cubes: 'a cube per leaf, sized by its images' }, def: 'cubes', hint: 'key B' },
  { key: 'ease', label: 'ease piles apart', type: 'toggle', def: true, hint: 'a leaf’s pictures stop overlapping' },
  { key: 'glass', label: 'wall opacity', type: 'range', min: 0, max: 1, step: 0.05, def: 0.75, hint: 'frosted glass: 0 clear, 1 solid (shells)' },
  { key: 'sharp', label: 'sharp near thumbs', type: 'toggle', def: true },
  { key: 'kin', label: 'kin windows', type: 'toggle', def: true },
  { section: 'Air' },
  { key: 'draw', label: 'fog / draw distance', type: 'range', min: 0.3, max: 3, step: 0.05, def: 1 },
  { key: 'speed', label: 'fly speed', type: 'range', min: 10, max: 300, step: 5, def: 120, hint: 'm/s beside a cluster; up to 8× in open space' },
  { key: 'speedIn', label: 'fly speed inside', type: 'range', min: 5, max: 200, step: 5, def: 45, hint: 'm/s among the leaves' },
  { key: 'bigLeaf', label: 'hide leaves larger than', type: 'range', min: 0.15, max: 2, step: 0.05, def: 0.5, hint: 'share of the screen’s height a cube may fill before it fades away so you can see past it' },
  { section: 'Readouts' },
  { key: 'stats', label: 'FPS / bytes', type: 'toggle', def: false },
  { key: 'hunt', label: 'hunt', type: 'toggle', def: false },
  { key: 'target', label: 'hunt target', type: 'range', min: 0, max: 11, step: 1, def: 0 },
];
const ITEMS = SCHEMA.filter(s => s.key);

function parse(item, raw) {
  if (item.type === 'toggle') return raw === '1' || raw === 'true';
  if (item.type === 'range') { const v = Number(raw); return Number.isFinite(v) ? Math.min(item.max, Math.max(item.min, v)) : item.def; }
  if (item.key === 'world' && item.options.includes(raw.split('/sub/')[0])) return raw;
  if (item.key === 'world' && /^(world|surgery)-[\w-]+(\/sub\/\d+)?$/.test(raw)) return raw;      // a world that is off the list still opens by name      // a MONET sub-world: <bundle>/sub/<container>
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
      for (const [k, v] of new URLSearchParams(location.hash.slice(1))) if (!ITEMS.some(it => it.key === k)) q.set(k, v);      // what is not a knob (an experiment's view) stays in the link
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
    if (it.type === 'toggle') el.input.checked = state[key]; else el.input.value = key === 'world' ? String(state[key]).split('/sub/')[0] : state[key];   // a MONET sub-world shows its bundle
    if (el.out) el.out.textContent = it.type === 'range' ? (+state[key]).toFixed(it.step < 0.1 ? 2 : it.step < 1 ? 1 : 0) : '';
  }
  // ---- panel DOM ----
  const body = document.createElement('div'); body.className = 'knob-body';
  for (const it of SCHEMA) {
    if (it.section) { const h = document.createElement('h3'); h.textContent = it.section; h.className = 'adv'; body.append(h); continue; }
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
    if (it.key !== 'world') row.classList.add('adv');      /* the panel shows the world picker; the rest is behind 'all knobs' */
    body.append(row); inputs[it.key] = { input, out, row };
  }
  const foot = document.createElement('div'); foot.className = 'knob-foot';
  const reset = Object.assign(document.createElement('button'), { textContent: 'reset all', type: 'button' });
  reset.onclick = () => { for (const it of ITEMS) if (it.key !== 'world') set(it.key, it.def); };
  const copy = Object.assign(document.createElement('button'), { textContent: 'copy link', type: 'button' });
  copy.onclick = () => { setTimeout(() => navigator.clipboard?.writeText(location.href).then(() => { copy.textContent = 'copied'; setTimeout(() => (copy.textContent = 'copy link'), 1200); }, () => {}), 200); };
  const all = Object.assign(document.createElement('button'), { textContent: 'all knobs', type: 'button' });
  all.onclick = () => { const on = panel.classList.toggle('all'); all.textContent = on ? 'fewer knobs' : 'all knobs'; };
  if (new URLSearchParams(location.search).has('knobs')) { panel.classList.add('all'); all.textContent = 'fewer knobs'; }
  reset.classList.add('adv'); foot.append(reset, copy, all); body.append(foot);
  if (MAP2D_URL && MAP2D[state.world]) {                  /* the same data as a flat map; a world change reloads the page, so once is enough */
    const to2d = Object.assign(document.createElement('a'), { className: 'to2d', href: `${MAP2D_URL}#map=${MAP2D[state.world]}`, textContent: '\u2192 2D version' });
    body.append(to2d);
  }
  {                                                       /* the site's own links: the index of maps (public build), the two repositories, latent.estate */
    const box = Object.assign(document.createElement('div'), { className: 'site-links' });
    const add = (href, text, ext) => { const a = Object.assign(document.createElement('a'), { href, textContent: text }); if (ext) { a.target = '_blank'; a.rel = 'noopener'; } box.append(a); };
    if (HOME_URL) add(HOME_URL, '\u2190 All maps');
    const hi = document.getElementById('home-icon'); if (HOME_URL && hi) { hi.href = HOME_URL; hi.hidden = false; }
    add('https://github.com/enjalot/latent-space', 'latent-space on GitHub \u2197', true);
    add('https://github.com/enjalot/latent-basemap', 'latent-basemap on GitHub \u2197', true);
    add('https://latent.estate', 'latent.estate \u2197', true);
    body.append(box);
  }
  panel.append(body);
  for (const it of ITEMS) sync(it.key);
  const setOpen = open => { panel.classList.toggle('open', open); toggle.setAttribute('aria-expanded', open); };
  toggle.addEventListener('click', () => setOpen(!panel.classList.contains('open')));
  setOpen(startOpen);
  addEventListener('hashchange', () => { const before = { ...state }; read(); for (const it of ITEMS) if (before[it.key] !== state[it.key]) { sync(it.key); for (const cb of listeners) cb(it.key, state[it.key]); } });
  return { state, set, onChange(cb) { listeners.push(cb); }, setOpen, items: ITEMS, row: key => inputs[key]?.row };
}
