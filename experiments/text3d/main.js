/** Track CLUSTER prototype: 100–330 clusters as picture-covered cells, all there from the first frame; shrink
 *  into one and arrive in its own map. This file is the whole journey in one place:
 *  top level → aim → enter (shared transition) → cell → leaf → exit. Laid out like experiments/grid/main.js on purpose.
 *  Rendering primitives come from visualizer/world3d/shared (not edited here); data from world.js; the top level from top.js;
 *  a cluster's inside from cell.js. */
import * as THREE from 'three';
import { createStage } from 'shared/stage.js';
import { createEnterTransition } from 'shared/enter-transition.js';
import { createVoxels } from 'shared/containers.js';
import { createFlyControls } from 'shared/fly-controls.js';
import { loadWorld, flatAtlas, loadHulls, loadShapes, loadNames, legend, BUNDLES, BUNDLE_SHORT } from './world.js';
import { createTop } from './top.js';
import { createCell } from './cell.js';
import { createKnobs } from './knobs.js';
import { createSheet } from './sheet.js';
import { createCard } from './card.js';
import { createShip } from './ship.js';
import { loadTextAssets, loadBitmapIcons } from './textlayer.js';
import { createTextSource } from './textsource.js';
import { OUTSIDE } from './labels.js';
import { shorten, distinctTerms, monogram } from './celltext.js';

const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('en-US');
const kb = b => (b >= 1048576 ? (b / 1048576).toFixed(2) + ' MB' : Math.round(b / 1024) + ' KB');
const touch = matchMedia('(pointer: coarse)').matches;
document.body.classList.toggle('touch', touch);

// ---- bytes on the wire (Resource Timing; same origin, so sizes are exposed) ------------------------------
// `data` = world bundle + thumbnails (what a game would stream); the rest is this page's code (three.js and modules).
const net = { wire: 0, body: 0, data: 0, requests: 0, top: 0, topData: 0, marks: {} };
new PerformanceObserver(list => { for (const e of list.getEntries()) { net.wire += e.transferSize || 0; net.body += e.encodedBodySize || 0; net.requests++;
  if (e.name.includes('/hunt-lab/data/')) net.data += e.encodedBodySize || 0; } })
  .observe({ type: 'resource', buffered: true });
const bytesNow = () => (net.wire || net.body);          // cached reloads report 0 on the wire: fall back to body bytes

// ---- knobs + stage ---------------------------------------------------------------------------------------
const knobs = createKnobs({ panel: $('knobs'), toggle: $('knob-toggle'), startOpen: false });       // settings stay closed until asked for
const state = knobs.state;
const syncKnobClass = () => document.body.classList.toggle('knobs-open', $('knobs').classList.contains('open'));
$('knob-toggle').addEventListener('click', syncKnobClass); syncKnobClass();

// the bundle switch: the way to compare clustering methods by feel, so it sits on the playfield, not in the panel
for (const [key, name] of Object.entries(BUNDLE_SHORT)) {
  const b = Object.assign(document.createElement('button'), { type: 'button', textContent: name, title: BUNDLES[key] });
  b.setAttribute('role', 'radio'); b.setAttribute('aria-checked', key === state.world); b.dataset.world = key;
  b.onclick = () => knobs.set('world', key);
  $('bundles').append(b);
}

const canvas = $('c');
// darker, neutral air than the shared default: fog fades things to night instead of to milk, so pictures keep their contrast
const stage = createStage({ canvas, night: { background: '#080c14', fog: '#0b1019' }, warm: { background: '#120c0b', fog: '#1a1210' } });
const { camera, worldRoot, scene } = stage;
// fog / draw distance knob: the shared stage owns the mood palette; scale its fog range after every mood change
// and, inside a cluster, fit the fog to the cell (far membrane just visible) so depth reads
const baseMood = stage.setMood;
let roomSpan = 0;                       // diameter of the cell being entered, in player metres
stage.setMood = m => {
  baseMood(m);
  // outside, the fog is sized to the constellation: the near side reads as pictures, the far side as lanterns
  const near0 = state.spread * 2.2, far0 = state.spread * 12;
  scene.fog.near = near0; scene.fog.far = far0;
  if (roomSpan) { scene.fog.near = near0 + (roomSpan * 0.45 - near0) * m; scene.fog.far = far0 + (roomSpan * 2.4 - far0) * m; }
  scene.fog.near *= state.draw; scene.fog.far *= state.draw;
};
stage.setMood(0);

function toast(text, ms = 2600) { const t = $('toast'); t.textContent = text; t.classList.add('show'); clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.remove('show'), ms); }

// ---- world -----------------------------------------------------------------------------------------------
let world, atlas, assets = null;
/** a world with everything its top level draws: atlas, hulls (the map layouts), voxel shapes, face atlas */
const pointerPx = { x: innerWidth / 2, y: innerHeight / 2 };      // where the mouse is: the tag follows it when there is no ship
// ---- loading, in the order you see it: space and the ship at once, then the clusters as flat shapes, then their colours,
// then the pictures near you. The bar by the ship says which step is running.
const progress = (() => {
  // drawn twice: inside the tag under the ship (HUD on), and as a bar of its own (HUD off); CSS shows one
  const el = $('progress'), tag = $('hudtag'), fills = [el.querySelector('i'), tag.querySelector('.p i')], labels = [el.querySelector('span'), tag.querySelector('.p span')]; let hideT = 0, last = -1;
  const show = on => { el.classList.toggle('show', on); tag.classList.toggle('loading', on); try { placeTag(); } catch { /* before the tag can be placed */ } };
  return { set(f, text) { if (f >= 1 && last >= 1) return; clearTimeout(hideT); if (f !== last) for (const x of fills) x.style.width = `${Math.round(f * 100)}%`; last = f; for (const x of labels) x.textContent = text; show(true); if (f >= 1) hideT = setTimeout(() => show(false), 900); },
    get shown() { return el.classList.contains('show'); } };
})();
document.body.classList.toggle('hud', state.hud);
const ship = createShip({ camera, scene }); ship.setVisible(state.ship);
let booting = true;
(function spin() { if (!booting) return; stage.renderOnce(); requestAnimationFrame(spin); })();      // space and the ship, while the world is fetched
progress.set(0.04, 'space');
const mark = window.loadMarks = (n => { (mark.t ||= []).push([n, Math.round(performance.now())]); });      // when each step of the first load finished (ms since navigation)
async function loadAll(name) {
  let got = 0; const step = what => { mark(what); progress.set(0.08 + 0.42 * Math.min(1, ++got / 5), 'cluster shapes'); };
  mark('start'); progress.set(0.08, 'cluster shapes'); const w = await loadWorld(name); step('top.json');
  let type = null;
  await Promise.all([loadHulls(w).then(() => step('hulls')), loadShapes(w).then(() => step('shapes')), loadNames(w).then(() => step('names')), loadTextAssets().then(x => { type = x; step('type'); })]);
  return { w, a: flatAtlas(w), type };
}
try { ({ w: world, a: atlas, type: assets } = await loadAll(state.world)); }
catch (err) { $('loading').textContent = `could not load ${state.world}: ${err.message}`; throw err; }
const source = createTextSource(world);                  // titles and passages (the pack track's text tiles)
// icons: the icons track's final picks on the real names, from its bitmap atlases, addressed through build_iconpicks.py's
// small tables. Fetched only when an option draws icons: one 32 px atlas of every cluster's icon for the medallions
// (drawn at 22 to 48 px), and per region a 64 px atlas of its cells' icons, on entering a cluster there.
const ICONS = `/hunt-lab/data/text/icons/atlas/${world.dataset}/`, PICKS = `/hunt-lab/data/text/proto/iconpicks/${world.dataset}/`, iconSet = { outside: null }, regionIcons = new Map();
const table = url => fetch(url).then(r => { if (!r.ok) throw new Error(`icon picks: HTTP ${r.status}`); return r.json(); });
async function needIcons(where, top = -1) {
  try {
    if (where === 'outside') { if (!iconSet.outside) { const t = await table(PICKS + 'sub.json'); iconSet.outside = await loadBitmapIcons(ICONS + 'all/bitmap32.png', 32, id => t.icons[id] ?? -1, 'cluster icons'); } }
    else if (!regionIcons.has(top)) { const t = await table(`${PICKS}region/${top}.json`); regionIcons.set(top, await loadBitmapIcons(`${ICONS}region/${top}/bitmap64.png`, 64, fine => t.icons[fine - t.start] ?? -1, `icons of region ${top}`)); }
  } catch (err) { console.warn(`icons unavailable (${err.message}): monograms instead`); }
}
// no picked icon: nothing is drawn (a monogram or the name alone takes its place), never a symbol that means nothing
const noIcons = { font: assets.icons.font, name: 'none', glyphOf: () => null };
const assetsFor = (where, top = -1) => ({ font: assets.font, icons: (where === 'outside' ? iconSet.outside : regionIcons.get(top)) || noIcons });
if (state.outside === 'medallion') await needIcons('outside');
const noun = world.noun;                                 // ['work', 'works'] | ['passage', 'passages']

function setCrumb() {
  // the trail: world › region / cluster. The first part is the way back out (tap it).
  $('crumb-top-name').textContent = `${BUNDLE_SHORT[world.name] || world.name} · ${fmt(world.count)} clusters`;
  $('crumb-mid').hidden = true;
  $('legend').replaceChildren(...legend(world, state.palette).map(([col, name]) => { const s = document.createElement('span'), i = document.createElement('i'); i.style.background = col; s.append(i, name); return s; }));
}
setCrumb();

// ---- top level: every cluster, from the first frame ---------------------------------------------------------
let top = null, topDirty = false, builtSpread = state.spread, builtLayout = null, builtSpacer = null;
const hover = { global: -1, item: -1, leaf: -1, kin: null, ndc: new THREE.Vector2(0, 0), dirty: true };
function buildTop() {

  if (top) { worldRoot.remove(top.object); top.dispose(); }
  top = createTop({ world, atlas, state, assets: assetsFor('outside'), onError: (what, err) => console.warn(`${what} unavailable`, err.message) });
  worldRoot.add(top.object);
  if (builtSpread !== state.spread) { camera.position.multiplyScalar(state.spread / builtSpread); builtSpread = state.spread; }
  if (builtLayout !== state.layout || builtSpacer !== state.spacer) { builtLayout = state.layout; builtSpacer = state.spacer; startPose(); }

  topDirty = false; hover.global = -1; hover.dirty = true;


}
// start outside the whole constellation, looking at its centre of gravity
const centroid = new THREE.Vector3();
function startPose() {
  let w = 0; centroid.set(0, 0, 0);
  for (const it of top.items) { centroid.addScaledVector(new THREE.Vector3(...it.position), it.count); w += it.count; } centroid.divideScalar(w);
  // far enough to take in the whole constellation: 1.5 x its extent (sorted, ignoring the farthest 5% of shapes)
  const far = top.items.map(it => Math.hypot(it.position[0] - centroid.x, it.position[1] - centroid.y, it.position[2] - centroid.z) + it.reach).sort((a, b) => a - b);
  const extent = Math.max(state.spread * 0.9, far[Math.floor(far.length * 0.95)] || 0);
  camera.position.copy(centroid).add(new THREE.Vector3(0.42, 0.3, 1.82).normalize().multiplyScalar(extent * 1.7 * (innerWidth < innerHeight ? 1.3 : 1))); camera.lookAt(centroid);
  fly?.sync();
}
let fly = null;
mark('before buildTop'); buildTop(); mark('buildTop');

// ---- flight, aiming, entering ---------------------------------------------------------------------------------
let hop = -1;                           // top-level index of a cluster to fly into as soon as we are back outside
let live = null;                        // while inside: how to rebuild this cluster's interior and rescale it (knobs apply at once)
let transition = null, cell = null, savedPose = null, exitViaWall = false, glide = null, entryBytes = 0;
const raycaster = new THREE.Raycaster();

const isInside = () => transition?.state === 'inside';
fly = createFlyControls({ camera, domElement: canvas, speed: state.speed, onTap(ndc) {
  dismissHelp();
  if (sheet.open || glide) return;
  aimRay(ndc);                                         // with the ship, a click acts on what the laser points at
  if (!transition) { const hit = top.pick(raycaster.ray); if (hit) enter(hit); }
  else if (isInside() && cell) { const hit = cell.pick(raycaster.ray); if (hit) openLeaf(hit.leaf);
    else if (top.wrap) { const far = top.pick(raycaster.ray); if (far) { hop = far.global; toast(`flying to ${far.cluster.label}`); leave(); } } }
} });
fly.sync(); camera.near = 1; camera.far = 60000; camera.updateProjectionMatrix();     // the world is tens of km across once sized by population; outside nothing is nearer than a metre: a tighter depth range stops distant faces flickering
canvas.addEventListener('pointermove', e => { if (e.pointerType !== 'mouse') return; const r = canvas.getBoundingClientRect();
  hover.ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1); hover.dirty = true; });

/** Where to stop when going into a shell: on the line from where you are through the point you aimed at, one cube past
 *  the wall of its room. So you come in the way you were flying and the contents are still ahead of you. Root-local. */
function arrivalFor(hit) {
  const C = hit.containers, it = hit.item; if (!C.contains || !it.vox) return null;
  const start = worldRoot.worldToLocal(camera.position.clone()), E = worldRoot.worldToLocal(hit.point.clone()), dir = E.clone().sub(start), far = dir.length() + 2.5 * it.size; dir.normalize();
  const cellW = 2 * it.size / it.vox.g, u = new THREE.Vector3(), P = new THREE.Vector3(...it.position);
  for (let t = 0; t <= far; t += cellW / 4) if (C.contains(hit.index, u.copy(start).addScaledVector(dir, t).sub(P).divideScalar(it.size))) return start.addScaledVector(dir, t + (t === 0 ? 0.5 : 1) * cellW);
  return null;
}
function enter(hit) {
  if (transition || glide) return;

  const c = hit.cluster, g = c.interior.grid, round = hit.containers.round >= 0.5;
  camera.near = 0.15; camera.updateProjectionMatrix();
  // a hull's interior is the ball inscribed in it (item.inner), so nothing pokes through a thin side
  const inner = hit.item.inner ?? 0.86, C = hit.containers;
  const shell = C.contains ? { contains: (u, m) => C.contains(hit.index, u, m),
    // where the wall is along a direction from the centre: the shape's own answer, or (voxel shells) a short march until it is left
    wallAt: (u, out) => { if (C.wallAt) return C.wallAt(hit.index, u, out);
      let t = 0.02; const p = new THREE.Vector3(); while (t < 1.8 && C.contains(hit.index, p.copy(u).multiplyScalar(t))) t += 0.02;
      return out.copy(u).multiplyScalar(Math.max(0.05, t - 0.1)); } } : null;
  // leaf spacing knob: the world grows until one leaf cell is `spacing` metres, so every cell has the same grain
  if (shell && hit.item.vox?.pad) {
    // arrive just inside the skin: march from the hit toward the centre until the shell is entered, then 2 cells more (through the skin, into the middle of the air around the leaves)
    const cellU = 2 / hit.item.vox.g, dir = hit.local.clone().normalize().negate(), p = new THREE.Vector3(); let t = 0;
    while (t < 2 && !shell.contains(p.copy(hit.local).addScaledVector(dir, t))) t += cellU / 4;
    hit.depth = Math.min(hit.local.length() * 0.9, t + 2.0 * cellU);
    if (hit.item.vox.room) hit.depth = t + 1.0 * cellU;             // a tight shell with a room around it: one cube inside the room's wall, in its air, short of the cubes
  }
  const scaleFor = () => Math.max(1.5, Math.max(state.spacing * 3.5, state.spacing * g / 2) / (hit.item.size * inner)), scale = scaleFor();
  roomSpan = 2 * scale * hit.item.size * inner;
  // names, icon keys and preview lines of its cells: one request, alongside the interior (and the icon atlas, the first time icons are wanted)
  const texts = Promise.all([source.cells(c), state.cells !== 'title' ? needIcons('inside', c.container) : null]).then(([tx]) => tx);
  texts.catch(err => console.warn(`text of ${c.label} unavailable`, err.message));
  const build = () => createCell({ world, cluster: c, knobs: state, round, inner, shell, assets: () => assetsFor('inside', c.container) }).then(made => { texts.then(tx => {
    // a cell's own line (celltext.js), its monogram (drawn when its fine node's pick is marked fallback), and its icon key: its fine node
    const terms = distinctTerms(made.leaves, tx.preview, tx.name);
    made.texts = { ...tx, term: l => terms[l], mono: l => monogram(tx.name(l)), icon: l => made.leaves[l].fine ?? -1,
      face: l => ((state.celltext === 'auto' ? world.dataset === 'openalex' : state.celltext === 'term') ? [tx.name(l), terms[l]].filter(Boolean).join(': ') : shorten(tx.preview(l)[0]) || tx.name(l)) };
    made.setTexts(made.texts); hover.dirty = true; if (cell === made) syncCard(); }, () => {}); return made; });
  live = { scaleFor, build, span: s => 2 * s * hit.item.size * inner };
  savedPose = { position: camera.position.clone(), quaternion: camera.quaternion.clone() };
  entryBytes = net.data; exitViaWall = false; top.setAim(-1);
  let failed = false;
  const t = createEnterTransition({
    stage, containers: hit.containers, hit, treatment: state.treatment, duration: Number(state.duration), scale, keepOutside: !!(shell && top.wrap), keepHeading: true, exitBack: true, late: true, exitFactor: 0.85, arrive: arrivalFor(hit),
    interior: () => build().then(r => { cell = r; return r; }, err => {
      // the interior could not load: say so and back out; the top level keeps working
      console.error(`cluster ${c.id} interior failed to load`, err); toast(`${c.label} would not open (${err.message})`);
      failed = true; t.reverse(); return new Promise(() => {});
    }),
  });
  transition = t; t.cluster = c; t.global = hit.global;
  document.body.classList.add('travelling');
  t.onState(s => {
    document.body.classList.toggle('inside', s === 'inside');
    if (s === 'inside') { fly.sync(); fly.speed = state.speedIn; cell?.setShipRange(state.ship ? ship.reach + 4 : 0); top.fogScale.value = 7; net.marks[`cluster ${c.id}`] = net.data - entryBytes;
      setTimeout(() => { if (transition === t) net.marks[`cluster ${c.id} with text`] = net.data - entryBytes; }, 2500); }
    if (s === 'outside') {
      const c0 = camera.position.clone();
      top.fogScale.value = 1; top.setAim(-1); hover.beyond = -1;
      t.dispose(); transition = null; leftAt = performance.now(); cell = null; live = null; camera.near = 1; camera.updateProjectionMatrix(); hover.item = -1; hover.leaf = -1; hover.kin = null;
      document.body.classList.remove('travelling');
      const centre = new THREE.Vector3(...hit.item.position), out = c0.clone().sub(centre).normalize();
      // you backed straight out, facing the way you were facing: stay there
      fly.sync(); if (topDirty) buildTop(); hover.dirty = true;
      if (hop >= 0 && !failed) {                 // a cluster seen through the wall was clicked: carry straight on into it
        const g = hop; hop = -1; glide = null; transition = null;
        setTimeout(() => { if (!transition && top.items[g]) enter(top.hitFor(g, worldRoot.worldToLocal(camera.position.clone()), worldRoot)); }, 0);
      }
      if (pending && !failed) { const f = pending; pending = null; glide = null; setTimeout(f, 0); }
    }
    refreshPlace();
  });
  t.play(); refreshPlace();
}
function leave(viaWall = false) { if (!isInside()) return; card.hide(); sheet.close(); exitViaWall = viaWall; cell?.setHover(-1); if (viaWall) easeFrom = performance.now(); transition.reverse({ stay: viaWall }); if (viaWall) fly.sync(); }
let easeFrom = -1e9;                    // when you last flew out through a wall: your speed eases from the inside speed up to the open-space one
$('exit').onclick = () => { if (isInside()) leave(); };
// the trail: its first part is the way back out
$('crumb-top').onclick = () => { if (isInside()) leave(); };

let pending = null;                     // a world switch asked for while inside a cell: runs once we are back outside
function approachCluster(id, radii = 4, from = [0.3, 0.2, 1]) {
  const g = top.indexOf(id); if (g === undefined) return false;
  const it = top.items[g], c = new THREE.Vector3(...it.position);
  glide = null; camera.position.copy(c).addScaledVector(new THREE.Vector3(...from).normalize(), it.reach * radii); camera.lookAt(c); fly.sync(); hover.dirty = true; return true;
}
addEventListener('keydown', e => {
  if (e.target?.tagName === 'INPUT' || e.target?.tagName === 'SELECT') return;
  dismissHelp();
  if (e.code === 'Escape') { if (sheet.open) sheet.close(); else if (isInside()) leave(); }

  if (e.code === 'Enter') {
    if (sheet.open || glide) return;
    if (!transition && hover.global >= 0) { aimRay(hover.ndc); const hit = top.pick(raycaster.ray); if (hit) enter(hit); }
    else if (isInside() && hover.leaf >= 0) openLeaf(hover.leaf);
  }
  if (e.code === 'KeyT') { const o = Object.keys(OUTSIDE); knobs.set('outside', o[(o.indexOf(state.outside) + 1) % o.length]); toast(`outside: ${OUTSIDE[state.outside]}`); }
  if (e.code === 'KeyY') { const o = ['icon', 'title', 'both']; knobs.set('cells', o[(o.indexOf(state.cells) + 1) % o.length]); toast(`cells show: ${{ icon: 'icon only', title: 'title on the cube face', both: 'icon far, title near' }[state.cells]}`); }
  if (e.code === 'KeyK') { knobs.setOpen(!$('knobs').classList.contains('open')); syncKnobClass(); }
  if (e.code === 'KeyP') knobs.set('stats', !state.stats);
  if (e.code === 'KeyL') knobs.set('lines', !state.lines);

  const n = ['Digit1', 'Digit2'].indexOf(e.code);
  if (n >= 0 && !transition) knobs.set('world', Object.keys(BUNDLES)[n]);
});

// ---- leaves ------------------------------------------------------------------------------------------------------
const sheet = createSheet({ root: $('sheet'), source, noun, onClose: () => { hover.dirty = true; document.body.classList.remove('sheet-open'); } });
const card = createCard({ root: $('peek'), source, noun });
function openLeaf(l) { if (!cell) return; card.hide(); const c = cell.cluster; sheet.show(cell, l, { title: cell.texts?.name(l) || c.label, sub: [BUNDLE_SHORT[world.name], c.region?.label, c.label].filter(Boolean).join(' › ') }); document.body.classList.add('sheet-open'); }
function syncCard() {
  if (state.peek && isInside() && cell && hover.leaf >= 0 && !sheet.open && !glide) card.show(cell, hover.leaf, cell.texts || null); else card.hide();
}


// ---- knob reactions ----------------------------------------------------------------------------------------------
knobs.onChange((key) => {
  if (key === 'world') { $('loading').textContent = `travelling to ${BUNDLE_SHORT[state.world] || state.world}…`; $('loading').classList.remove('gone'); setTimeout(() => location.reload(), 60); return; }
  if (['shape', 'spread', 'size', 'sizing', 'gap', 'layout', 'spacer', 'expand', 'palette', 'outside', 'regions', 'terms', 'tint'].includes(key)) {
    if (key === 'outside' && state.outside === 'medallion' && !iconSet.outside) { needIcons('outside').then(() => { if (transition) topDirty = true; else buildTop(); }); return; }
    if (transition) { topDirty = true; toast('the outside changes once you are back out'); } else buildTop();
    if (key === 'palette') setCrumb();
  }
  if (key === 'cells' || key === 'celltext') { const c0 = cell; (c0 && state.cells !== 'title' ? needIcons('inside', c0.cluster.container) : Promise.resolve()).then(() => { if (cell === c0) cell?.setTexts(); }); }
  if (['rim', 'glow', 'lines', 'glass'].includes(key)) { top.applyKnobs(); hover.dirty = true; if (key === 'lines') top.setAim(hover.global); }
  if (key === 'pointSize') { cell?.setPointSize(); hover.dirty = true; }
  if (key === 'draw') stage.setMood(stage.mood.value);
  if (key === 'stats') $('stats').hidden = !state.stats;
  if (key === 'peek') syncCard();
  if (key === 'hud') { document.body.classList.toggle('hud', state.hud); top.setAim(hover.global); refreshAim(); }
  if (key === 'ship') { ship.setVisible(state.ship); hover.dirty = true; cell?.setShipRange(state.ship ? ship.reach + 4 : 0); placeTag(); }
  if (key === 'bigLeaf') { cell?.setField(); hover.dirty = true; }
  if (key === 'speedIn' && isInside()) fly.speed = state.speedIn;


  if (['treatment', 'duration'].includes(key) && transition) toast('applies the next time you go in');
  if (isInside() && live) {
    if (key === 'spacing') { const sc = live.scaleFor(); transition.setScale(sc); roomSpan = live.span(sc); stage.setMood(1); fly.sync(); }

  }

  if (key === 'layout') refreshPlace();
});
$('stats').hidden = !state.stats;

// ---- sense of place ----------------------------------------------------------------------------------------------
function refreshPlace() {
  const c = transition?.cluster, crumb = $('crumb-block');
  crumb.hidden = !c; $('crumb-top').classList.toggle('link', isInside());
  if (c) {
    crumb.textContent = c.region ? `${c.region.label} / ${c.label}` : c.label;
    const lv = c.interior.leaves;
    $('place-detail').textContent = `${fmt(c.count)} ${noun[1]} in ${fmt(lv)} cell${lv === 1 ? '' : 's'}${transition.held ? ' · opening…' : ''}${c.long && c.long !== c.label ? ` · ${c.long}` : ''}`;
  } else $('place-detail').textContent = `${BUNDLES[world.name] || world.name} · ${world.nameSource}`;
  refreshAim();
}
function refreshAim() {
  const aim = $('aim'); let text = '';
  // the tag under the ship: the short name, how much is in it and where it belongs, then the long line
  const tag = $('hudtag'); let t = '', n = '', d = '';
  if (!transition && hover.global >= 0) { const c = top.items[hover.global].cluster; t = c.label; n = `${fmt(c.count)} ${noun[1]}${c.region ? ` · ${c.region.label}` : ''}`; d = c.long && c.long !== c.label ? c.long : ''; text = `${t} · ${n}`; }
  else if (isInside() && cell && hover.leaf >= 0) { const k = cell.leaves[hover.leaf].count; t = cell.texts?.name(hover.leaf) || 'a cell'; n = `${k} ${k === 1 ? noun[0] : noun[1]} · click to open the list`; text = `${t} · ${n}`; }
  else if (isInside() && cell && hover.beyond >= 0) { const o = top.items[hover.beyond].cluster; t = o.label; n = `${fmt(o.count)} ${noun[1]} · click to fly there`; d = o.long && o.long !== o.label ? o.long : ''; text = `through the wall: ${t} · ${n}`; }
  aim.textContent = text;
  tag.children[0].textContent = t; tag.children[1].textContent = n; tag.children[2].textContent = d; tag.classList.toggle('on', !!t); placeTag();
}
function placeTag() {
  const tag = $('hudtag'); if (!tag.classList.contains('on') && !tag.classList.contains('loading')) return;
  const w = tag.offsetWidth, h = tag.offsetHeight;
  if (state.ship) {                                    // with the ship: a fixed place just under it, wherever the pointer is
    const below = (2.1 / 11) / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * innerHeight / 2;
    const hull = (1.25 / 11) / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * innerHeight / 2;      // from the ship's middle to under its engines, on screen
    tag.style.transform = `translate(${Math.round(innerWidth / 2 - w / 2)}px, ${Math.round(Math.min(innerHeight - h - 8, innerHeight / 2 + below + hull + 10))}px)`; return;
  }
  const x = touch ? innerWidth / 2 : pointerPx.x, y = touch ? innerHeight / 2 : pointerPx.y;
  // beside and below the pointer; on a phone, centred under the reticle so it does not cover what you aim at
  tag.style.transform = `translate(${Math.round(Math.max(8, Math.min(innerWidth - w - 8, touch ? x - w / 2 : x + 20)))}px, ${Math.round(Math.max(62, Math.min(innerHeight - h - 8, y + (touch ? 64 : 24))))}px)`;
}
addEventListener('pointermove', e => { if (e.pointerType === 'mouse') { pointerPx.x = e.clientX; pointerPx.y = e.clientY; placeTag(); } });
function updateHover() {
  hover.dirty = false;
  if (touch) hover.ndc.set(0, 0);                      // on a phone the reticle at screen centre is the aim
  aimRay(hover.ndc);                                   // with the ship: wherever its laser points, not the pointer
  let global = -1, item = -1, leaf = -1, kin = null, beyond = -1, at = null;      // at: the place in the world that is aimed at
  if (!sheet.open && !glide) {
    if (!transition) { const hit = top.pick(raycaster.ray, 2400); if (hit) { global = hit.global; at = hit.point; } }
    else if (isInside() && cell) { const hit = cell.pick(raycaster.ray);
      if (hit) { item = hit.index; leaf = hit.leaf; at = raycaster.ray.origin.clone().addScaledVector(raycaster.ray.direction, hit.distance); }      // exactly where the ray meets the cube: the laser stays straight
      else { if (state.kin) kin = cell.pickKin(raycaster.ray); if (!kin && top.wrap) { const far = top.pick(raycaster.ray); if (far) { beyond = far.global; at = far.point; } } } }
  }
  if (state.ship) { ship.setLaser(at); if (at) hover.ndc.copy(at.clone().project(camera)); }      // the pictures of a leaf fly out from where the laser lands
  if (beyond !== (hover.beyond ?? -1)) { hover.beyond = beyond; top.setAim(beyond); refreshAim(); }
  if (global === hover.global && item === hover.item && kin === hover.kin) return;
  if (global !== hover.global && !transition) top.setAim(global);
  hover.global = global; hover.item = item; hover.leaf = leaf;

  if (cell) {
    cell.setHover(item);
  }
  hover.kin = kin;
  syncCard();
  refreshAim();
}


// ---- name tags: a few quiet labels so the constellation can be read (outside) and the kin found (inside) ------------
const tagPool = Array.from({ length: 10 }, () => { const el = document.createElement('div'); el.className = 'tag'; $('tags').append(el); return { el, key: null }; });
const proj = new THREE.Vector3(), fwd = new THREE.Vector3();
function updateTags(pxPerUnit) {
  // outside, names are signposts in the scene (signposts.js, owned by top.js); the flat tags below are for inside a cluster
  if (!transition) { for (const t of tagPool) if (t.key) { t.key = null; t.el.style.opacity = 0; } return; }
  const want = [], W = innerWidth, H = innerHeight;
  const place = (key, world3, radiusPx, text, cls) => {
    proj.copy(world3).project(camera); if (proj.z > 1 || proj.z < -1) return;
    const x = (proj.x + 1) / 2 * W, y = (1 - proj.y) / 2 * H + radiusPx + 5;
    if (x < 30 || x > W - 30 || y < 70 || y > H - 40) return;
    for (const o of want) if (Math.abs(o.x - x) < 110 && Math.abs(o.y - y) < 18) return;
    want.push({ key, x, y, text, cls });
  };
  if (state.tags && !sheet.open && !glide) {
    if (!transition) {
      camera.getWorldDirection(fwd);
      const kinSet = hover.global >= 0 && state.lines ? new Set(top.items[hover.global].cluster.neighbours.map(id => top.indexOf(id))) : new Set();
      const cands = [];
      top.items.forEach((it, i) => {
        proj.set(it.position[0], it.position[1], it.position[2]).sub(camera.position);
        const depth = proj.dot(fwd); if (depth <= it.reach) return;
        const k = proj.length() / it.reach, pri = i === hover.global ? 0 : kinSet.has(i) ? 1 : 2;
        if (pri < 2 || k < (it.cluster.kind === 'mote' ? 4 : 7.5)) cands.push({ i, k, pri, depth });
      });
      cands.sort((a, b) => a.pri - b.pri || a.k - b.k);
      for (const c of cands.slice(0, 14)) {
        if (want.length >= 7) break;
        const it = top.items[c.i];
        place('c' + c.i, proj.set(it.position[0], it.position[1], it.position[2]), Math.min(H * 0.45, it.reach / c.depth * pxPerUnit), it.cluster.label, c.pri === 0 ? 'aimed' : c.pri === 1 ? 'kin' : '');
      }
    } else if (isInside() && cell && state.kin) {
      cell.object.updateWorldMatrix(true, false);
      const scale = cell.object.matrixWorld.getMaxScaleOnAxis();
      for (const k of cell.kin) {
        proj.copy(k.at).applyMatrix4(cell.object.matrixWorld);
        const d = proj.distanceTo(camera.position);
        raycaster.set(camera.position, fwd.copy(proj).sub(camera.position).normalize());
        const block = cell.pick(raycaster.ray); if (block && block.distance < d) continue;      // a picture is in the way
        place('k' + k.global, proj, k.radius * scale / Math.max(1, d) * pxPerUnit, k.cluster.label, k === hover.kin || k.uniforms.uWarm.value > 0 ? 'kin' : '');
      }
    }
  }
  const keys = new Set(want.map(w => w.key));
  for (const t of tagPool) if (t.key && !keys.has(t.key)) { t.key = null; t.el.style.opacity = 0; }
  for (const w of want) {
    let t = tagPool.find(p => p.key === w.key) || tagPool.find(p => !p.key); if (!t) break;
    if (t.key !== w.key) { t.key = w.key; t.el.textContent = w.text; }
    t.el.className = 'tag ' + w.cls; t.el.style.opacity = w.cls ? 1 : 0.72;
    t.el.style.transform = `translate(${w.x.toFixed(1)}px, ${w.y.toFixed(1)}px) translate(-50%, 0)`;
  }
}

// phone: rise / descend buttons feed the shared fly controls the keys they already understand
for (const b of $('lift').children) {
  const send = type => dispatchEvent(new KeyboardEvent(type, { code: b.dataset.code }));
  const up = () => { b.classList.remove('down'); send('keyup'); };
  b.addEventListener('pointerdown', e => { e.preventDefault(); b.setPointerCapture?.(e.pointerId); b.classList.add('down'); dismissHelp(); send('keydown'); });
  b.addEventListener('pointerup', up); b.addEventListener('pointercancel', up); b.addEventListener('lostpointercapture', up);
}

// ---- help ----------------------------------------------------------------------------------------------------------
const help = $('help');
help.textContent = touch ? 'Drag to look. Lower-left: move; ▲ ▼ rise and descend. Tap a cluster to shrink into it; tap a cell inside to open its list. The gear has the text options.'
  : 'Drag to look · WASD to fly (Space / Shift up / down, Ctrl fast) · click a cluster to shrink into it, a cell to open its list · T outside text: sign / band / medallion / face · Y cells: icon / title / both · K settings · 1, 2 world · Esc back out';
let helpGone = false; function dismissHelp() { if (helpGone) return; helpGone = true; setTimeout(() => help.classList.add('gone'), 5000); }

/** the ray that aims: from the ship's nose straight ahead when the ship is on, otherwise through a point on the screen */
function aimRay(ndc) { if (state.ship) ship.aim(raycaster.ray); else raycaster.setFromCamera(ndc, camera); return raycaster.ray; }

// ---- no page zoom, no selection ----------------------------------------------------------------------------------
// Safari's pinch (gesture events), a trackpad pinch or Ctrl + wheel, Ctrl + plus / minus / 0, and a double tap all zoom the
// page; none of them should here. Scrolling inside the photo sheet and typing in the search box are left alone.
for (const ev of ['gesturestart', 'gesturechange', 'gestureend']) document.addEventListener(ev, e => e.preventDefault(), { passive: false });
addEventListener('wheel', e => { if (e.ctrlKey || e.metaKey) e.preventDefault(); }, { passive: false });
addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && ['Equal', 'Minus', 'Digit0', 'NumpadAdd', 'NumpadSubtract'].includes(e.code)) e.preventDefault(); });
document.addEventListener('touchmove', e => { if (e.touches.length > 1) e.preventDefault(); }, { passive: false });          // two fingers never pinch the page
{ let last = 0; document.addEventListener('touchend', e => { const t = performance.now(); if (t - last < 320 && !e.target.closest('input, #sheet')) e.preventDefault(); last = t; }, { passive: false }); }      // nor does a double tap
document.addEventListener('selectstart', e => { if (!e.target.closest?.('input, textarea')) e.preventDefault(); });

// ---- a link to exactly this view (for showing someone, or reporting something that looks wrong) -----------------------
// `copy view link` in the settings (key V) copies the page address with where you are and which way you face; opening
// it puts you there, at the top level of that world.
function viewLink() {
  const p = camera.position, q = camera.quaternion, h = new URLSearchParams(location.hash.slice(1));
  h.set('world', world.name); h.set('view', [p.x, p.y, p.z].map(v => v.toFixed(1)).concat([q.x, q.y, q.z, q.w].map(v => v.toFixed(4))).join(','));
  return `${location.origin}${location.pathname}${location.search}#${h.toString().replace(/%2C/g, ',').replace(/%2F/g, '/')}`;
}
{ const b = Object.assign(document.createElement('button'), { type: 'button', className: 'pill', textContent: 'copy view link', title: 'A link that opens on exactly this view (key V)' });
  b.style.cssText = 'margin: 10px 0 4px; width: 100%;';
  b.onclick = async () => { const url = viewLink(); try { await navigator.clipboard.writeText(url); toast('view link copied'); } catch { prompt('Copy this link', url); } };
  $('knobs').append(b); addEventListener('keydown', e => { if (e.code === 'KeyV' && !e.ctrlKey && !e.metaKey) b.click(); });
  const v = (new URLSearchParams(location.hash.slice(1)).get('view') || '').split(',').map(Number);
  if (v.length === 7 && v.every(Number.isFinite) && !world.top.parent) { camera.position.set(v[0], v[1], v[2]); camera.quaternion.set(v[3], v[4], v[5], v[6]).normalize(); fly.sync(); }
}

// ---- HUD and ship ---------------------------------------------------------------------------------------------------
let leftAt = 0;                         // when you last came out of something: the ship does not breach again at once
const shipRay = new THREE.Ray(), lastShipPos = new THREE.Vector3().copy(camera.position);
/** the ship breaches what its nose touches while you are flying forwards */
function shipContact(dt) {
  const moved = forward.copy(camera.position).sub(lastShipPos); lastShipPos.copy(camera.position);
  if (!state.ship || transition || glide || sheet.open || performance.now() - leftAt < 1500 || dt <= 0) return;
  camera.getWorldDirection(shipRay.direction); if (moved.dot(shipRay.direction) / dt < 4) return;            // only when moving forwards
  shipRay.origin.copy(camera.position); const hit = top.pick(shipRay, ship.reach); if (hit) enter(hit);
}

// ---- frame -----------------------------------------------------------------------------------------------------------
const local = new THREE.Vector3(), forward = new THREE.Vector3(), lastCam = new THREE.Vector3(), lastQuat = new THREE.Quaternion();
let frame = 0, fpsFrames = 0, fpsTime = 0, fps = 0, wasHeld = false;
stage.onFrame((dt, time) => {
  frame++;
  const busy = transition ? transition.update(dt, time) : false;
  if (glide) {
    glide.t = Math.min(1, glide.t + dt / glide.time); const e = glide.t * glide.t * (3 - 2 * glide.t);
    camera.position.lerpVectors(glide.p0, glide.position, e); camera.quaternion.slerpQuaternions(glide.q0, glide.quaternion, e);
    if (glide.t >= 1) { glide = null; fly.sync(); hover.dirty = true; }
  }
  fly.enabled = !busy && !glide && !sheet.open;
  if (!transition) {
    // outside, speed follows the room you have: `speed` beside a cluster, up to 8x that in open space
    let gap = Infinity;
    for (const it of top.items) gap = Math.min(gap, Math.hypot(it.position[0] - camera.position.x, it.position[1] - camera.position.y, it.position[2] - camera.position.z) - it.reach);
    const open = state.speed * Math.min(8, Math.max(1, gap / (state.spread * 0.12))), e = Math.min(1, (performance.now() - easeFrom) / 3500);
    fly.speed = state.speedIn + (open - state.speedIn) * e * e * (3 - 2 * e);
  }
  fly.update(dt);
  ship.update(dt, time); shipContact(dt);
  const pxPerUnit = stage.renderer.domElement.height / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2));
  top.update(dt, time, camera, pxPerUnit, worldRoot);
  if (transition && transition.held !== wasHeld) { wasHeld = transition.held; refreshPlace(); }

  if (isInside() && cell && cell.outside(cell.cameraLocal(camera, local))) leave(true);      // flew out through the membrane

  if (!camera.position.equals(lastCam) || !camera.quaternion.equals(lastQuat)) { hover.dirty = true; lastCam.copy(camera.position); lastQuat.copy(camera.quaternion); }
  if (hover.dirty && frame % 3 === 0) updateHover();
  if (frame % 2 === 0) updateTags(pxPerUnit / stage.renderer.getPixelRatio());

  fpsFrames++; fpsTime += dt;
  if (fpsTime >= 0.5) {
    fps = fpsFrames / fpsTime; fpsFrames = 0; fpsTime = 0;
    if (state.stats) {
      const ts = top.posts.stats, cs = cell?.textStats;
      const lines = [`${fps.toFixed(0)} fps · ${stage.stats.frameMs.toFixed(1)} ms cpu · ${stage.stats.calls} draws · ${fmt(stage.stats.triangles)} tris`,
        `${fly.speed.toFixed(0)} m/s · outside text: ${top.posts.mode}, ${top.posts.shown} labels on screen, ${fmt(ts.glyphs)} glyphs in ${fmt(ts.strings)} strings (${kb(ts.bytes)})${cs ? ` · cells: ${fmt(cs.glyphs)} glyphs` : ''}`,
        `loaded ${kb(net.data)} of data (+ ${kb(Math.max(0, net.body - net.data))} page code) in ${net.requests} requests · text tiles ${kb(source.stats.bytes)} in ${source.stats.requests}`, `before flight ${kb(net.topData)} of data`];
      if (transition?.cluster) lines.push(`this cluster ${kb(Math.max(0, net.data - entryBytes))} with its text`);
      $('stats').textContent = lines.join('\n');
    }
  }
});
refreshPlace();
booting = false; stage.start();
// two frames so the atlas is uploaded and drawn, then count what the top level cost and lift the curtain
// the bar after the clusters are up: colours, then the pictures near you; it comes back while more pictures are being fetched
setInterval(() => {
  if (!top || !$('loading').classList.contains('gone')) return;
  const t = world.tiles; if (!t) { if (progress.shown) progress.set(1, 'ready'); return; }
  if (!t.ready.colour || !t.ready.far) return progress.set(0.6, 'colours');
  const p = t.progress(top.object.worldToLocal(camera.position.clone()));
  if (p.done < p.total) progress.set(0.7 + 0.3 * p.done / Math.max(1, p.total), `pictures ${p.done} of ${p.total}`);
  else if (progress.shown) { if (!mark.done) { mark('pictures'); mark.done = true; } progress.set(1, 'ready'); }
}, 150);
requestAnimationFrame(() => requestAnimationFrame(() => { mark('first frame'); progress.set(0.55, 'clusters'); net.top = bytesNow(); net.topData = net.data; net.marks.top = net.topData; $('loading').classList.add('gone'); }));

// ---- handles for scripted flights / measurements (visualizer/world3d/tools/shots.mjs) ---------------------------------------------
window.proto = {
  stage, state, knobs, get world() { return world; }, net, fly, sheet, card, source, get top() { return top; }, approachCluster, get transition() { return transition; }, get cell() { return cell; }, get fps() { return fps; }, get hover() { return hover; },

  /** Enter cluster `id` from the side facing the camera. */
  enterCluster(id) {
    const global = top.indexOf(id); if (global === undefined) return false;
    enter(top.hitFor(global, worldRoot.worldToLocal(camera.position.clone()), worldRoot)); return true;
  },
  /** Stand `radii` cluster-radii from cluster `id`, on the side given by `from` (a direction), looking at it. */
  approach(id, radii = 4, from = [0.3, 0.2, 1]) {
    const it = top.items[top.indexOf(id)], c = new THREE.Vector3(...it.position);
    glide = null;
    camera.position.copy(c).addScaledVector(new THREE.Vector3(...from).normalize(), it.reach * radii); camera.lookAt(c); fly.sync();
  },
  lookFrom(pos, at) { glide = null; camera.position.set(...pos); camera.lookAt(...at); fly.sync(); },
  leave, openLeaf,
};
