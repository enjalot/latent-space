/** knobs: the design-knobs panel and its state (same mechanics as experiments/grid/knobs.js so the two prototypes feel
 *  alike). State lives in the URL hash (only values that differ from the defaults), so a setting can be shared
 *  as a link. Does not own what a knob does: main.js subscribes. */
import { BUNDLES } from './world.js';

export const SCHEMA = [
  { section: 'World' },
  { key: 'world', label: 'world', type: 'select', options: Object.keys(BUNDLES), names: BUNDLES, def: 'world-openalex-v1', hint: 'reloads · keys 1, 2' },
  { section: 'Text: compare by flying' },
  { key: 'outside', label: 'outside a cluster', type: 'select', options: ['sign', 'band', 'medallion', 'face'], names: { sign: 'camera-facing sign', band: 'band of text around the shell', medallion: 'icon medallion plus name', face: 'name large on the biggest face' }, def: 'sign', hint: 'near treatment; from mid distance every option is a short sign (or the icon), from far only region labels · key T cycles', main: true },
  { key: 'terms', label: 'key terms under a sign', type: 'toggle', def: true, hint: 'a second, smaller line on the signs of the clusters nearest you', main: true },
  { key: 'cells', label: 'cells show', type: 'select', options: ['icon', 'title', 'both'], names: { icon: 'icon only', title: 'title on the cube face', both: 'icon far, title near' }, def: 'both', hint: 'inside a cluster · key Y cycles', main: true },
  { key: 'celltext', label: 'a cell’s own line', type: 'select', options: ['auto', 'title', 'term'], names: { auto: 'by world: OpenAlex name + term, Wikipedia first title', title: 'its first title, shortened', term: 'shared name + its own key term' }, def: 'auto', hint: 'cells of one fine node share a name; this is what tells them apart', main: true },
  { key: 'palette', label: 'colours', type: 'select', options: ['domain', 'field', 'mono'], names: { domain: 'four: OpenAlex domains', field: 'by field (shades of the four)', mono: 'one colour' }, def: 'domain', hint: 'Wikipedia has no labels: always one colour', main: true },
  { key: 'tint', label: 'region shades', type: 'toggle', def: true, hint: 'every cluster of a region takes one of three quiet shades of its colour', main: true },
  { key: 'regions', label: 'region labels', type: 'toggle', def: true, hint: 'the 139 / 143 containers, named over their groups of clusters', main: true },
  { key: 'tags', label: 'cluster names', type: 'toggle', def: true, main: true },
  { key: 'peek', label: 'card on the aimed cell', type: 'toggle', def: true, hint: 'its top titles, beside the ship', main: true },
  { section: 'Layout' },
  { key: 'layout', label: 'layout', type: 'select', options: ['spaced', 'packed'], names: { spaced: 'map, spaced apart (stored with the world)', packed: 'packed: spaced in the page' }, def: 'spaced' },
  { key: 'spacer', label: 'spacing method', type: 'select', options: ['legacy', 'jacobi', 'shape', 'prism', 'cartogram'], names: { legacy: 'legacy: sequential bounding spheres', jacobi: 'scale-first Jacobi (spheres)', shape: 'shape-SAT (actual shell clearance)', prism: 'PRISM 3D (neighbour stress + shells)', cartogram: 'cartogram (equal flight corridors)' }, def: 'cartogram', hint: 'anything but cartogram is computed in the page (seconds)' },
  { key: 'expand', label: 'map expansion', type: 'range', min: 0.5, max: 1.8, step: 0.05, def: 1, hint: 'uniform scale multiplier before local overlap clearing' },
  { key: 'sizing', label: 'cluster size', type: 'select', options: ['population', 'equal'], names: { population: 'by population (volume = items)', equal: 'all the same' }, def: 'population' },
  { section: 'Clusters' },
  { key: 'shape', label: 'shape', type: 'select', options: ['wrap', 'voxels'], names: { wrap: 'shell: shrinkwrapped around what is inside', voxels: 'loose voxels: the cells its inside occupies' }, def: 'wrap' },
  { key: 'spread', label: 'world spacing', type: 'range', min: 140, max: 520, step: 10, def: 260, hint: 'metres per layout unit' },
  { key: 'gap', label: 'air between clusters', type: 'range', min: 0.6, max: 2.5, step: 0.05, def: 1.3 },
  { key: 'size', label: 'size multiplier', type: 'range', min: 0.4, max: 1.3, step: 0.05, def: 1 },
  { key: 'lines', label: 'constellation lines', type: 'toggle', def: false },
  { key: 'hud', label: 'HUD', type: 'toggle', def: true, hint: 'a console bar across the top, and a tag under the ship naming what you aim at' },
  { key: 'ship', label: 'ship', type: 'toggle', def: true, hint: 'fly a ship from behind; touching a cluster with it breaches' },
  { key: 'glow', label: 'count halo', type: 'range', min: 0, max: 1.5, step: 0.05, def: 0.7, hint: 'halo size and brightness = number of items' },
  { key: 'rim', label: 'count light', type: 'range', min: 0, max: 1.5, step: 0.05, def: 0.5, hint: 'fuller clusters are lit from within' },
  { section: 'Going in' },
  { key: 'treatment', label: 'treatment', type: 'select', options: ['breach', 'peel', 'dive', 'tunnel', 'fade'], def: 'breach' },
  { key: 'duration', label: 'duration', type: 'select', options: ['0.6', '1.5', '3'], names: { 0.6: '0.6 s', 1.5: '1.5 s', 3: '3 s' }, def: '1.5' },
  { section: 'Inside a cluster' },
  { key: 'spacing', label: 'cell spacing', type: 'range', min: 3, max: 16, step: 0.5, def: 8, hint: 'metres per cell' },
  { key: 'pointSize', label: 'cube size', type: 'range', min: 0.15, max: 0.5, step: 0.01, def: 0.42, hint: 'how much of its grid cell a cube fills (0.45 = 90%)' },
  { key: 'glass', label: 'wall opacity', type: 'range', min: 0, max: 1, step: 0.05, def: 0.75, hint: 'frosted glass: 0 clear, 1 solid' },
  { section: 'Air' },
  { key: 'draw', label: 'fog / draw distance', type: 'range', min: 0.3, max: 3, step: 0.05, def: 1 },
  { key: 'speed', label: 'fly speed', type: 'range', min: 10, max: 300, step: 5, def: 120, hint: 'm/s beside a cluster; up to 8× in open space' },
  { key: 'speedIn', label: 'fly speed inside', type: 'range', min: 5, max: 200, step: 5, def: 45, hint: 'm/s among the cells' },
  { key: 'bigLeaf', label: 'hide cubes larger than', type: 'range', min: 0.15, max: 2, step: 0.05, def: 0.9, hint: 'share of the screen’s height a cube may fill before it fades away so you can see past it' },
  { section: 'Readouts' },
  { key: 'stats', label: 'FPS / bytes', type: 'toggle', def: false },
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
    if (it.section) { const h = document.createElement('h3'); h.textContent = it.section; h.className = it.section.startsWith('Text') ? '' : 'adv'; body.append(h); continue; }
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
    if (it.key !== 'world' && !it.main) row.classList.add('adv');      /* the panel shows the world picker; the rest is behind 'all knobs' */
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
  panel.append(body);
  for (const it of ITEMS) sync(it.key);
  const setOpen = open => { panel.classList.toggle('open', open); toggle.setAttribute('aria-expanded', open); };
  toggle.addEventListener('click', () => setOpen(!panel.classList.contains('open')));
  setOpen(startOpen);
  addEventListener('hashchange', () => { const before = { ...state }; read(); for (const it of ITEMS) if (before[it.key] !== state[it.key]) { sync(it.key); for (const cb of listeners) cb(it.key, state[it.key]); } });
  return { state, set, onChange(cb) { listeners.push(cb); }, setOpen, items: ITEMS, row: key => inputs[key]?.row };
}
