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
import { loadWorld, loadTopAtlas, loadMosaic, loadHulls, loadShapes, loadFaceAtlas, loadNames, applyNaming, BUNDLES, BUNDLE_SHORT, MONET_WORLDS, bundleOf } from './world.js';
import { createTop } from './top.js';
import { createCell } from './cell.js';
import { createKnobs } from './knobs.js';
import { createSheet } from './sheet.js';
import { loadExperiment, createExperiment } from './experiment.js';
import { createPeek } from './peek.js';
import { createHunt } from './hunt.js';
import { createShip } from './ship.js';
import { TIER, initTiles, loadTiles } from './tiles.js';
import { DATA, MONET_THUMBS, SEARCH } from './config.js';

const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('en-US');
const kb = b => (b >= 1048576 ? (b / 1048576).toFixed(2) + ' MB' : Math.round(b / 1024) + ' KB');
const touch = matchMedia('(pointer: coarse)').matches;
document.body.classList.toggle('touch', touch);

// ---- bytes on the wire (Resource Timing; same origin, so sizes are exposed) ------------------------------
// `data` = world bundle + thumbnails (what a game would stream); the rest is this page's code (three.js and modules).
const net = { wire: 0, body: 0, data: 0, requests: 0, top: 0, topData: 0, marks: {} };
new PerformanceObserver(list => { for (const e of list.getEntries()) { net.wire += e.transferSize || 0; net.body += e.encodedBodySize || 0; net.requests++;
  if (e.name.includes(DATA) || e.name.includes(MONET_THUMBS)) net.data += e.encodedBodySize || 0; } })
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
  b.setAttribute('role', 'radio'); b.setAttribute('aria-checked', key === bundleOf(state.world)); b.dataset.world = key;
  b.onclick = () => knobs.set('world', key);
  $('bundles').append(b);
}

const canvas = $('c');
// darker, neutral air than the shared default: fog fades things to night instead of to milk, so pictures keep their contrast
const stage = createStage({ canvas, adaptive: touch, night: { background: '#060b18', fog: '#112447' }, warm: { background: '#120c0b', fog: '#1a1210' } });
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
let world, atlas, faceAtlas = null;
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
  if (TIER) initTiles(stage.renderer);
  let got = 0; const step = what => { mark(what); progress.set(0.08 + 0.42 * Math.min(1, ++got / 5), 'cluster shapes'); };
  mark('start'); progress.set(0.08, 'cluster shapes'); const w = await loadWorld(name); let fa = null; step('top.json');
  // in a tier the tiles come first and their far atlas stands in for the top atlas (3.5 MB of WebP for the flat world)
  if (TIER) fa = await loadTiles(w).catch(err => { console.warn('tiles unavailable', err.message); return null; });
  step('tiles'); const a = fa && w.tiles ? w.tiles.farAtlas : await loadTopAtlas(w);
  await Promise.all([loadHulls(w).then(() => step('hulls'), err => console.warn('hull shapes unavailable', err.message)), loadShapes(w).then(() => step('shapes'), err => console.warn('voxel shapes unavailable', err.message)),
    (fa ? Promise.resolve(fa) : loadFaceAtlas(w)).then(x => { fa = x; }, err => console.warn('face atlas unavailable', err.message)),
    loadNames(w).catch(() => {}), loadExperiment(w).then(e => { w.experiment = e; })]);                    // place names exist for the British Library bundles only
  step('names');
  applyNaming(w, state.naming);
  return { w, a, fa };
}
try { ({ w: world, a: atlas, fa: faceAtlas } = await loadAll(state.world)); }
catch (err) { $('loading').textContent = `could not load ${state.world}: ${err.message}`; throw err; }
const isMonet = () => world.top.thumbs === 'monet';
/** what the images are, for the status line: a local-surgery world is MONET plus rows from other image sets, so no single name */
const corpus = () => (isMonet() ? (bundleOf(world.name).startsWith('surgery-') ? '' : 'MONET ') : 'British Library ');
// MONET worlds open in the spaced map layout unless the URL says otherwise
if (isMonet() && !new URLSearchParams(location.hash.slice(1)).has('layout')) knobs.set('layout', 'spaced', { silent: true });
let syncFind = null;                    // set by the search section further down
function setCrumb() {
  const par = world.top.parent;
  const things = world.kinds.mote ? `${fmt(world.kinds.cluster)} clusters, ${fmt(world.kinds.mote)} motes` : `${fmt(world.count)} ${par ? 'sub-containers' : world.top.levels === 3 ? 'containers' : 'clusters'}`;
  // the trail: Basemap › container › sub-container. Every part before the last is a way back out (tap it).
  // the counts sit in their own span (.n) so a narrow header can drop them before the names truncate (fitTrail)
  const count = t => Object.assign(document.createElement('span'), { className: 'n', textContent: ` · ${t}` });
  $('crumb-top-name').replaceChildren('Basemap', ...(par ? [] : [count(things)]));
  const mid = $('crumb-mid'); mid.hidden = !par; if (par) mid.replaceChildren(par.label, count(things));
  knobs.row('wild')?.classList.toggle('off', !world.kinds.mote);
  document.body.classList.toggle('nested', !!par);          // level 2 of a three-level world: `grow back out` shows, as it does inside a cluster
  syncFind?.(); fitTrail();
}
setCrumb();

// ---- top level: every cluster, from the first frame ---------------------------------------------------------
let top = null, topDirty = false, builtSpread = state.spread, builtLayout = null, builtSpacer = null;
let backdrop = null, hopTop = -1, arrivedAt = 0;        // level 2 of a three-level world: see dropBackdrop
const hover = { global: -1, item: -1, leaf: -1, kin: null, ndc: new THREE.Vector2(0, 0), dirty: true };
function dropBackdrop() {
  if (!backdrop) return; const b = backdrop; backdrop = null;
  worldRoot.remove(b.group); worldRoot.remove(b.wall.object); b.wall.dispose(); b.top.dispose();
}
// an experimental world's own controls (experiment.js): one section in the settings panel, built from the world's data file
let experiment = null;
function setupExperiment() {
  experiment?.dispose(); experiment = null; if (!world.experiment) return;
  experiment = createExperiment({ exp: world.experiment, count: world.clusters.length, apply: fx => { top?.setFx(fx); } });
  knobs.row('world').after(experiment.el);
}
function buildTop() {
  dropBackdrop();
  if (top) { worldRoot.remove(top.object); top.dispose(); }
  top = createTop({ world, atlas, faceAtlas, state, onError: (what, err) => console.warn(`${what} unavailable`, err.message) });
  worldRoot.add(top.object);
  if (builtSpread !== state.spread) { camera.position.multiplyScalar(state.spread / builtSpread); builtSpread = state.spread; }
  if (builtLayout !== state.layout || builtSpacer !== state.spacer) { builtLayout = state.layout; builtSpacer = state.spacer; startPose(); }
  if (world.tiles && !world.tiles.ready.colour) {       // flat cluster colours until the colour ring is in, then half a second of fade
    const u = top.uniforms.uPaint, mine = top; u.value = 1;
    world.tiles.coloursReady.then(() => { const t0 = performance.now(); mark('colours'); (function fade() { const k = Math.min(1, (performance.now() - t0) / 500); u.value = 1 - k; if (k < 1 && top === mine) requestAnimationFrame(fade); })(); });
  }
  experiment?.reapply();
  topDirty = false; hover.global = -1; hover.dirty = true;
  for (const k of ['hulls', 'points', 'dot', 'grid']) knobs.row(k)?.classList.toggle('off', !top.mapped);
  $('layout-toggle')?.setAttribute('aria-pressed', state.layout !== 'packed'); if ($('layout-toggle')) $('layout-toggle').textContent = { packed: 'packed', spaced: 'spaced', map: 'map' }[state.layout];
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
mark('before buildTop'); buildTop(); mark('buildTop'); setupExperiment();

// ---- flight, aiming, entering ---------------------------------------------------------------------------------
let hop = -1;                           // top-level index of a cluster to fly into as soon as we are back outside
let live = null;                        // while inside: how to rebuild this cluster's interior and rescale it (knobs apply at once)
let transition = null, cell = null, savedPose = null, exitViaWall = false, glide = null, entryBytes = 0;
const raycaster = new THREE.Raycaster();
const NEXT_LAYOUT = { packed: 'spaced', spaced: 'map', map: 'packed' };
const isInside = () => transition?.state === 'inside';
fly = createFlyControls({ camera, domElement: canvas, speed: state.speed, onStick(x, y) {
  const k = 18 / Math.max(1, Math.hypot(x, y));
  $('stick').style.setProperty('--dx', x * k + 'px');
  $('stick').style.setProperty('--dy', y * k + 'px');
}, onTap(ndc) {
  dismissHelp();
  if (sheet.open || glide) return;
  aimRay(ndc);                                         // with the ship, a click acts on what the laser points at
  if (!transition) { const hit = top.pick(raycaster.ray); if (hit) enter(hit);
    else if (backdrop) {                                              // through the wall: another container of the world outside
      const o = raycaster.ray.origin.clone().sub(backdrop.group.position).divideScalar(backdrop.sigma), far = backdrop.top.pick(new THREE.Ray(o, raycaster.ray.direction.clone()));
      if (far && far.global !== backdrop.global) { hopTop = far.global; toast(`flying to ${far.cluster.label}`); ascend(); }
    } }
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
  if (hit.cluster.subworld) { enterContainer(hit); return; }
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
  const build = () => createCell({ world, cluster: c, item: hit.item, top, topAtlas: atlas, round, knobs: state, inner, shell });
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
    if (s === 'inside') { fly.sync(); fly.speed = state.speedIn; cell?.setShipRange(state.ship ? ship.reach + 4 : 0); top.fogScale.value = 7; hunt.entered(); net.marks[`cluster ${c.id}`] = net.data - entryBytes;
      if (wanted && wanted.cluster === c.index) { const f = wanted; wanted = null; setTimeout(() => showFound(f), 500); } }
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
function leave(viaWall = false) { if (!isInside()) return; peek?.hide(); stack.hide(); sheet.close(); exitViaWall = viaWall; cell?.setHover(-1); if (viaWall) easeFrom = performance.now(); transition.reverse({ stay: viaWall }); if (viaWall) fly.sync(); }
let easeFrom = -1e9;                    // when you last flew out through a wall: your speed eases from the inside speed up to the open-space one
$('exit').onclick = () => { if (isInside()) leave(); else if (!transition && world.top.parent) ascend(); };
// the trail: the first part goes all the way out, the middle part (a container's name) goes out of the sub-container you are in
$('crumb-top').onclick = () => { if (isInside()) { if (world.top.parent) pending = () => ascend(); leave(); } else if (!transition && world.top.parent) ascend(); };
$('crumb-mid').onclick = () => { if (isInside()) leave(); };

// ---- three levels (MONET v1): a container opens its sub-world; Esc at a sub-world's top goes back up ----------------
let pending = null;                     // a world switch asked for while inside a cell: runs once we are back outside
async function switchWorld(name, text) {
  if (transition || glide) return false;
  $('loading').textContent = text || `travelling to ${name}…`; $('loading').classList.remove('gone');
  try { ({ w: world, a: atlas, fa: faceAtlas } = await loadAll(name)); }
  catch (err) { toast(`could not open ${name} (${err.message})`); $('loading').classList.add('gone'); return false; }
  knobs.set('world', name, { silent: true });
  for (const b of $('bundles').children) b.setAttribute('aria-checked', b.dataset.world === bundleOf(name));
  builtLayout = null; buildTop(); setupExperiment(); setCrumb(); refreshPlace();
  requestAnimationFrame(() => requestAnimationFrame(() => $('loading').classList.add('gone')));
  return true;
}
const descend = c => switchWorld(c.subworld, `into ${c.label} · ${fmt(c.subCount || 0)} sub-containers…`);       // no flight: for scripts and direct links

// Going into a container is the same breach as going into a cluster: the wall tears open on its sub-containers, which are
// the sub-world's own top level drawn small inside the shell. On arrival that top level becomes the world, at the size
// and place it already appears, so nothing jumps. Going back up is the same thing run backwards.
function frameOfTop(t) {
  const c = new THREE.Vector3(); let w = 0;
  for (const it of t.items) { c.x += it.position[0] * it.count; c.y += it.position[1] * it.count; c.z += it.position[2] * it.count; w += it.count; } c.divideScalar(w || 1);
  const far = t.items.map(it => Math.hypot(it.position[0] - c.x, it.position[1] - c.y, it.position[2] - c.z) + it.reach).sort((a, b) => a - b);
  return { centre: c, extent: Math.max(state.spread * 0.5, far[Math.floor(far.length * 0.95)] || far[far.length - 1] || 1) };
}
const SUB_FILL = 0.6;                    // how much of a container's shell its sub-containers span while seen from outside
function asInterior(subTop) {
  const { centre, extent } = frameOfTop(subTop), k = SUB_FILL / extent, object = new THREE.Group();
  object.scale.setScalar(k); object.position.copy(centre).multiplyScalar(-k); object.add(subTop.object);
  let kept = false;
  return { object, k, centre, inner: 1, uniforms: { uShellRound: { value: 0 } }, setHit() {}, setReveal() {},
    update(dt, time) { subTop.solid.uniforms.uTime.value = time; },
    keep() { kept = true; object.remove(subTop.object); },
    dispose() { if (!kept) { object.remove(subTop.object); subTop.dispose(); } } };
}
function adoptWorld(r, newTop) {         // make an already built top level the world (what buildTop + switchWorld do, without building)
  if (top && top !== newTop) { worldRoot.remove(top.object); top.dispose(); }
  ({ w: world, a: atlas, fa: faceAtlas } = r); top = newTop; worldRoot.add(top.object);
  topDirty = false; hover.global = -1; hover.dirty = true; builtLayout = state.layout;
  for (const k of ['hulls', 'points', 'dot', 'grid']) knobs.row(k)?.classList.toggle('off', !top.mapped);
  knobs.set('world', world.name, { silent: true });
  for (const b of $('bundles').children) b.setAttribute('aria-checked', b.dataset.world === bundleOf(world.name));
  setCrumb();
}
// Level 2 stays nested: once you are among a container's sub-containers, the world you came from is still around you,
// scaled up, behind the container's glass wall (`backdrop`). The sub-world is the world at scale 1, so going into a
// sub-container is the ordinary transition, and everything outside rides along with it.
/** where the camera is inside the container you are in, in its unit space (level 2 only) */
const inContainer = (out = new THREE.Vector3()) => out.copy(camera.position).multiplyScalar(backdrop.k).add(backdrop.off);
/** The room you are in at level 2: one convex space around every sub-container that is drawn, two cubes of air beyond
 *  them, with a glass wall of squares. Convex, so nothing of the wall can come between two sub-containers, and built
 *  from the sub-containers as they are laid out, so none can be left outside it. (The container's own shell comes from
 *  a different picture of the same things, its grid, and does not fit their layout.)
 *  Inside = for each of 102 directions, no farther out than the farthest sub-container in that direction, plus the air. */
function convexRoom(subTop, anyAtlas) {
  const dirs = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], N = 96;
  for (let i = 0; i < N; i++) { const y = 1 - 2 * (i + 0.5) / N, r = Math.sqrt(1 - y * y), a = i * 2.399963229728653; dirs.push([Math.cos(a) * r, y, Math.sin(a) * r]); }
  const h = new Float64Array(dirs.length).fill(-Infinity), lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const it of subTop.items) { const r = it.bound ?? it.reach;         // a sub-container is a ball here: its support in direction d is d·centre + r
    dirs.forEach((d, k) => { h[k] = Math.max(h[k], d[0] * it.position[0] + d[1] * it.position[1] + d[2] * it.position[2] + r); });
    for (let a = 0; a < 3; a++) { lo[a] = Math.min(lo[a], it.position[a] - r); hi[a] = Math.max(hi[a], it.position[a] + r); } }
  const AIR = 2, extent = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]), cell = extent / 20, G = 20 + 2 * (AIR + 2), air = AIR * cell;
  const mid = [0, 1, 2].map(a => (lo[a] + hi[a]) / 2), origin = mid.map(m => m - G * cell / 2);
  const inside = (x, y, z, more = 0) => { for (let k = 0; k < dirs.length; k++) if (dirs[k][0] * x + dirs[k][1] * y + dirs[k][2] * z > h[k] + air + more) return false; return true; };
  const solid = new Uint8Array(G * G * G), at = (x, y, z) => (x * G + y) * G + z;
  for (let x = 0; x < G; x++) for (let y = 0; y < G; y++) for (let z = 0; z < G; z++) if (inside(origin[0] + (x + .5) * cell, origin[1] + (y + .5) * cell, origin[2] + (z + .5) * cell)) solid[at(x, y, z)] = 1;
  const cells = [];                                                    // the wall: the one-cell skin around that space
  for (let x = 0; x < G; x++) for (let y = 0; y < G; y++) for (let z = 0; z < G; z++) { if (solid[at(x, y, z)]) continue; let touch = false;
    for (let dx = -1; dx <= 1 && !touch; dx++) for (let dy = -1; dy <= 1 && !touch; dy++) for (let dz = -1; dz <= 1; dz++) { const X = x + dx, Y = y + dy, Z = z + dz; if (X >= 0 && Y >= 0 && Z >= 0 && X < G && Y < G && Z < G && solid[at(X, Y, Z)]) { touch = true; break; } }
    if (touch) cells.push(x, y, z, 128); }
  const item = { id: 'room', position: mid, size: G * cell / 2, count: 1, color: [0.5, 0.45, 0.4], glow: 0, seed: 0, vox: { g: G, cells: Uint8Array.from(cells), pad: 1 } };
  const wall = createVoxels({ items: [item], atlas: anyAtlas, tileOf: () => 0, offset: 2, glass: true }); wall.uniforms.uShrink.value = 1;       // one continuous wall, no gaps between its squares
  wall.uniforms.uInside.value = 1; wall.uniforms.uRim.value = 0; wall.uniforms.uTintLod.value = 99; wall.uniforms.uGlass.value = state.glass; wall.uniforms.uFogScale.value = 7;
  wall.uniforms.uWallDark.value.setRGB(0.012, 0.008, 0.007); wall.uniforms.uWallLight.value.setRGB(0.05, 0.036, 0.028);
  // out of the room: past the wall as well (one cell more than the air)
  return { object: wall.object, uniforms: wall.uniforms, cells: cells.length / 4, cell, span: G * cell, mid: new THREE.Vector3(...mid), contains: p => inside(p.x, p.y, p.z, cell), dispose() { wall.dispose(); } };
}
const topError = (what, err) => console.warn(`${what} unavailable`, err.message);
// a container's sub-world is fetched as soon as you aim at it, so the breach does not have to wait for it
const subLoads = new Map();
const loadSub = name => { if (!subLoads.has(name)) subLoads.set(name, loadAll(name).catch(err => { subLoads.delete(name); throw err; })); return subLoads.get(name); };
function enterContainer(hit) {
  const c = hit.cluster, C = hit.containers;
  camera.near = 0.15; camera.updateProjectionMatrix();
  if (C.contains && hit.item.vox?.pad) {                              // arrive just inside the skin, as for a cluster
    const cellU = 2 / hit.item.vox.g, dir = hit.local.clone().normalize().negate(), p = new THREE.Vector3(); let d = 0;
    while (d < 2 && !C.contains(hit.index, p.copy(hit.local).addScaledVector(dir, d))) d += cellU / 4;
    hit.depth = Math.min(hit.local.length() * 0.9, d + 2.0 * cellU);
    if (hit.item.vox.room) hit.depth = d + 1.0 * cellU;
  }
  savedPose = { position: camera.position.clone(), quaternion: camera.quaternion.clone() }; top.setAim(-1); entryBytes = net.data;
  let sub = null;
  const t = createEnterTransition({
    stage, containers: C, hit, treatment: state.treatment, duration: Number(state.duration), scale: 6, keepOutside: false, keepHeading: true, exitBack: true, late: true, exitFactor: 0.85, arrive: arrivalFor(hit), innerWall: false,
    interior: () => loadSub(c.subworld).then(r => {
      subLoads.delete(c.subworld);
      const subTop = createTop({ world: r.w, atlas: r.a, faceAtlas: r.fa, state, onError: topError }), it = asInterior(subTop);
      // the room is built now, around the sub-containers, and shown with them through the tear: you fly straight to a
      // place one cube inside ITS wall, on the line you were flying (or toward its middle, if that line misses it)
      const room = convexRoom(subTop, r.a); it.object.add(room.object);
      const P = new THREE.Vector3(...hit.item.position), size = hit.item.size, off = it.object.position;
      const toSub = X => X.clone().sub(P).divideScalar(size).sub(off).divideScalar(it.k), toRoot = x => x.clone().multiplyScalar(it.k).add(off).multiplyScalar(size).add(P);
      const from = toSub(savedPose.position), aim = toSub(worldRoot.worldToLocal(hit.point.clone())), p = new THREE.Vector3(); let stop = null;
      for (const target of [aim, room.mid]) { const dir = target.clone().sub(from), far = dir.length() + room.span * 2; dir.normalize();
        for (let d = 0; d < far && !stop; d += room.cell / 2) if (room.contains(p.copy(from).addScaledVector(dir, d))) stop = from.clone().addScaledVector(dir, d + room.cell);
        if (stop) break; }
      if (stop) t.setArrive(toRoot(stop));
      sub = { r, it, subTop, room }; t.setScale(1 / (it.k * hit.item.size));          // so the sub-containers end at their real size
      return it;
    }, err => { console.error(`container ${c.id} failed to open`, err); toast(`${c.label} would not open (${err.message})`); t.reverse(); return new Promise(() => {}); }),
  });
  transition = t; t.cluster = c; t.global = hit.global; t.level = 2;
  document.body.classList.add('travelling');
  t.onState(s => {
    if (s === 'inside') setTimeout(() => {                             // after the transition's own last frame
      if (transition !== t || !sub) return;
      worldRoot.updateWorldMatrix(true, true);
      const here = sub.subTop.object.worldToLocal(camera.position.clone());    // where you are, in the sub-world's own coordinates
      const wall0 = sub.room; sub.it.object.remove(wall0.object);
      sub.it.keep(); t.dispose(); transition = null;
      worldRoot.position.set(0, 0, 0); worldRoot.scale.setScalar(1);
      // the world you came from stays, drawn around the sub-world: the same picture as the last frame of the breach
      const sigma = 1 / (sub.it.k * hit.item.size), group = new THREE.Group(), parentTop = top, parentRec = { w: world, a: atlas, fa: faceAtlas };
      group.scale.setScalar(sigma); group.position.copy(sub.it.centre).addScaledVector(new THREE.Vector3(...hit.item.position), -sigma);
      worldRoot.remove(parentTop.object); group.add(parentTop.object); C.setHidden(hit.index, true);
      parentTop.posts?.setVisible(false); parentTop.setAim(-1); parentTop.fogScale.value = Math.max(7, sigma * 1.5);
      if (sub.r.w.top.parent) sub.r.w.top.parent.label = c.label;
      top = null; adoptWorld(sub.r, sub.subTop); worldRoot.add(group);
      const wall = wall0; worldRoot.add(wall.object);          // the room, already built around the sub-containers
      backdrop = { group, top: parentTop, r: parentRec, wall, containers: C, index: hit.index, global: hit.global, sigma, k: sub.it.k, off: sub.it.object.position.clone(), entered: true };
      arrivedAt = performance.now();
      camera.position.copy(here); camera.near = 1; camera.updateProjectionMatrix(); fly.sync();
      document.body.classList.remove('travelling', 'inside'); net.marks[`container ${c.id}`] = net.data - entryBytes; refreshPlace();
    }, 0);
    if (s === 'outside') {                                            // only when it would not open
      if (sub?.room) { sub.it.object.remove(sub.room.object); sub.room.dispose(); }
      t.dispose(); transition = null; leftAt = performance.now(); camera.near = 1; camera.updateProjectionMatrix(); document.body.classList.remove('travelling'); fly.sync(); hover.dirty = true;
    }
    refreshPlace();
  });
  t.play(); refreshPlace();
}
async function ascend() {
  const par = world.top.parent; if (!par || transition || glide) return;
  let r, upTop;
  if (backdrop) {                                                     // the world outside is already here: put it back at scale 1
    const b = backdrop; backdrop = null; worldRoot.remove(b.group); b.group.remove(b.top.object); worldRoot.remove(b.wall.object); b.wall.dispose();
    b.containers.setHidden(b.index, false); b.top.fogScale.value = 1; r = b.r; upTop = b.top;
  } else {                                                            // arrived by a direct link: build it
    try { r = await loadAll(par.world); } catch (err) { toast(`could not go back up (${err.message})`); return; }
    if (transition || glide) return;
    upTop = createTop({ world: r.w, atlas: r.a, faceAtlas: r.fa, state, onError: topError });
  }
  const g = upTop.indexOf(par.id);
  if (g === undefined) { upTop.dispose(); if (await switchWorld(par.world)) approachCluster(par.id, 3.2); return; }
  const here = camera.position.clone(), look = camera.quaternion.clone();
  const it = asInterior(top); top = null;                             // the sub-world's top level becomes the inside of its container
  adoptWorld(r, upTop);
  const item = top.items[g], C = new THREE.Vector3(...item.position);
  const unit = here.multiplyScalar(it.k).add(it.object.position), local = C.clone().addScaledVector(unit, item.size);   // the same spot, inside the container
  const dir = unit.lengthSq() > 1e-8 ? unit.clone().normalize() : new THREE.Vector3(0.3, 0.2, 1).normalize();
  const from = C.clone().addScaledVector(dir, item.reach * 3), S = 1 / (it.k * item.size);
  camera.position.copy(from); camera.near = 0.15; camera.updateProjectionMatrix();
  const hit = top.hitFor(g, from, worldRoot);
  const t = createEnterTransition({ stage, containers: hit.containers, hit, treatment: state.treatment, duration: Number(state.duration), scale: S, keepOutside: true, keepHeading: true, exitBack: true, late: true, exitFactor: 0.85, innerWall: false, interior: it });
  transition = t; t.cluster = world.byId(par.id); t.global = g; t.level = 2;
  t.scrub(1);
  camera.quaternion.copy(look); worldRoot.scale.setScalar(S); worldRoot.position.copy(camera.position).addScaledVector(local, -S);
  document.body.classList.add('travelling');
  t.onState(s => {
    if (s === 'outside') {
      const c0 = camera.position.clone();
      t.dispose(); transition = null; leftAt = performance.now(); camera.near = 1; camera.updateProjectionMatrix(); document.body.classList.remove('travelling', 'inside');
      // carry on back to a place where the whole container is in view
      const stand = C.clone().addScaledVector(c0.clone().sub(C).normalize(), item.reach * 3.2), m = new THREE.Matrix4().lookAt(stand, C, new THREE.Vector3(0, 1, 0));
      if (hopTop >= 0 && top.items[hopTop]) {                           // a container seen through the wall was tapped: carry straight on into it
        const g2 = hopTop; hopTop = -1; setTimeout(() => { if (!transition) enter(top.hitFor(g2, worldRoot.worldToLocal(camera.position.clone()), worldRoot)); }, 0);
      } else hopTop = -1;                                             // you backed straight out: stay there
      fly.sync(); hover.dirty = true;
    }
    refreshPlace();
  });
  t.reverse(); refreshPlace();
}
function approachCluster(id, radii = 4, from = [0.3, 0.2, 1]) {
  const g = top.indexOf(id); if (g === undefined) return false;
  const it = top.items[g], c = new THREE.Vector3(...it.position);
  glide = null; camera.position.copy(c).addScaledVector(new THREE.Vector3(...from).normalize(), it.reach * radii); camera.lookAt(c); fly.sync(); hover.dirty = true; return true;
}
/** the cluster you are looking at, else the nearest one */
function nearestCluster() {
  if (hover.global >= 0) return top.items[hover.global].cluster;
  let best = null, bd = Infinity; for (const it of top.items) { const d = Math.hypot(it.position[0] - camera.position.x, it.position[1] - camera.position.y, it.position[2] - camera.position.z) - it.reach; if (d < bd) { bd = d; best = it.cluster; } }
  return best;
}
/** where you are, in terms every MONET world shares: a container (v1) or cluster (v0), and the sub-container you are in */
function monetPlace() {
  const b = bundleOf(world.name), par = world.top.parent, inId = transition?.cluster?.id;
  if (par) return { bundle: b, container: par.id, twins: par.twins || {}, sub: inId ?? null };
  const c = inId != null ? world.byId(inId) : nearestCluster();
  return { bundle: b, container: c?.id, twins: c?.twins || {}, inside: inId != null, top: true };
}
async function goMonet(target) {
  const here = monetPlace(); if (here.container == null || target === here.bundle) return;
  const run = async () => {
    const leafPair = /^world-monet-v1-leaf1[68]$/;   // leaf16 / leaf18 share container ids; every other pair goes by twins
    const cid = leafPair.test(here.bundle) && leafPair.test(target) ? here.container : here.twins[target];
    if (cid == null) { if (await switchWorld(target, `to ${BUNDLE_SHORT[target] || target}…`)) toast('no matching place in that world: starting at its top'); return; }
    if (target === 'world-monet-v0') {
      if (await switchWorld(target, `to ${BUNDLE_SHORT[target]}…`)) { if (here.sub != null || here.inside) proto.enterCluster(cid); else approachCluster(cid, 3.2); }
    } else if (here.top && !here.inside) {
      if (await switchWorld(target, `to ${BUNDLE_SHORT[target]}…`)) approachCluster(cid, 3.2);
    } else if (await switchWorld(`${target}/sub/${cid}`, `to ${BUNDLE_SHORT[target]}…`) && here.sub != null) {
      setTimeout(() => { if (!proto.enterCluster(here.sub)) toast('that sub-container is not in this world'); }, 120);
    }
  };
  if (isInside()) { pending = run; leave(); } else if (!transition) run();
}
addEventListener('keydown', e => {
  if (e.target?.tagName === 'INPUT' || e.target?.tagName === 'SELECT') return;
  dismissHelp();
  if (e.code === 'Escape') { if (sheet.open) sheet.close(); else if (isInside()) leave(); else if (!transition && world.top.parent) ascend(); }
  if (e.code === 'KeyN' && isMonet()) { const i = MONET_WORLDS.indexOf(bundleOf(world.name)); goMonet(MONET_WORLDS[(i + 1) % MONET_WORLDS.length]); }
  if (e.code === 'KeyJ' && isMonet() && world.top.parent) { const bw = bundleOf(world.name); const pair = { 'world-monet-v1-leaf16': 'world-monet-v1-leaf18', 'world-monet-v1-leaf18': 'world-monet-v1-leaf16', 'world-monet-104m-leaf18': 'world-monet-104m-leaf20', 'world-monet-104m-leaf20': 'world-monet-104m-leaf18' }; if (pair[bw]) goMonet(pair[bw]); }
  if (e.code === 'Enter') {
    if (sheet.open || glide) return;
    if (!transition && hover.global >= 0) { aimRay(hover.ndc); const hit = top.pick(raycaster.ray); if (hit) enter(hit); }
    else if (isInside() && hover.leaf >= 0) openLeaf(hover.leaf);
  }
  if (e.code === 'KeyH') knobs.set('hunt', !state.hunt);
  if (e.code === 'KeyK') { knobs.setOpen(!$('knobs').classList.contains('open')); syncKnobClass(); }
  if (e.code === 'KeyP') knobs.set('stats', !state.stats);
  if (e.code === 'KeyL') knobs.set('lines', !state.lines);
  if (e.code === 'KeyM') knobs.set('layout', NEXT_LAYOUT[state.layout]);
  if (e.code === 'KeyC') knobs.set('hulls', !state.hulls);
  if (e.code === 'KeyG') knobs.set('grid', !state.grid);
  if (e.code === 'KeyO') knobs.set('points', state.points === 'off' ? '300k' : state.points === '300k' ? 'all' : 'off');
  if (e.code === 'KeyB') knobs.set('inside', state.inside === 'cubes' ? 'pictures' : 'cubes');
  const n = ['Digit1', 'Digit2', 'Digit3', 'Digit4', 'Digit5', 'Digit6', 'Digit7', 'Digit8', 'Digit9', 'Digit0'].indexOf(e.code);
  if (n >= 0 && !transition) knobs.set('world', Object.keys(BUNDLES)[n]);
});

// ---- leaves ------------------------------------------------------------------------------------------------------
const sheet = createSheet({ root: $('sheet'), onClose: () => { hover.dirty = true; document.body.classList.remove('sheet-open'); }, onPick({ row, card }) {
  if (!hunt.active) return;
  if (hunt.pick(row)) { card.classList.add('hit'); toast('that is the one ✦', 3200); } else { card.classList.remove('miss'); void card.offsetWidth; card.classList.add('miss'); }
} });
function openLeaf(l, found = -1) { if (!cell) return; peek?.hide(); stack.hide(); hunt.opened(); sheet.show(cell, l, found); document.body.classList.add('sheet-open'); }

// ---- search (British Library worlds): describe an image, get the nearest ones, go to where one lives ----------------
// The service (pipeline/search/server.py, port 8812) embeds the text with SigLIP 2 and looks it up in the release's FAISS
// index; for this world it also says which cluster and leaf each result is in.
let wanted = null, findSeq = 0, findOnly = -1;
const showFound = f => { if (cell && transition?.cluster?.index === f.cluster && f.leaf >= 0) openLeaf(f.leaf, f.at); };
function goToResult(r) {
  if (r.cluster < 0) { toast('that image is not in this world'); return; }
  const c = world.clusters[r.cluster], g = top.indexOf(c.id); if (g === undefined || glide) return;
  if (isInside() && transition.cluster === c) { showFound(r); return; }
  if (transition && !isInside()) return;
  wanted = r; toast(`flying to ${c.label}`);
  if (isInside()) { hop = g; leave(); return; }
  approachCluster(c.id, 3); enter(top.hitFor(g, worldRoot.worldToLocal(camera.position.clone()), worldRoot));
}
function renderFound(res) {
  const where = new Map(); for (const r of res.results) if (r.cluster >= 0) where.set(r.cluster, (where.get(r.cluster) || 0) + 1);
  const order = [...where].sort((a, b) => b[1] - a[1]);
  $('find-note').textContent = res.results.length ? `${res.results.length} nearest images to “${res.query}”, in ${order.length} cluster${order.length === 1 ? '' : 's'} · tap a picture to fly to it` : 'nothing found';
  const chips = order.map(([ci, k]) => { const b = Object.assign(document.createElement('button'), { type: 'button', textContent: `${world.clusters[ci].label} · ${k}` }); b.setAttribute('aria-pressed', findOnly === ci);
    b.onclick = () => { findOnly = findOnly === ci ? -1 : ci; renderFound(res); if (!transition) top.setAim(findOnly >= 0 ? top.indexOf(world.clusters[findOnly].id) : -1); }; return b; });
  $('find-where').replaceChildren(...chips);
  $('find-results').replaceChildren(...res.results.map(r => {
    const b = Object.assign(document.createElement('button'), { type: 'button', title: r.cluster >= 0 ? world.clusters[r.cluster].label : '' }); if (findOnly >= 0 && r.cluster !== findOnly) b.className = 'off';
    b.append(Object.assign(document.createElement('img'), { loading: 'lazy', alt: '', src: `${SEARCH}/api/thumb?row=${r.row}&s=176` }));
    b.onmouseenter = () => { if (!transition && r.cluster >= 0) top.setAim(top.indexOf(world.clusters[r.cluster].id)); };
    b.onclick = () => goToResult(r); return b; }));
}
async function runSearch(q) {
  const seq = ++findSeq; findOnly = -1; $('find-note').textContent = 'searching…';
  try {
    const res = await fetch(`${SEARCH}/api/search?q=${encodeURIComponent(q)}&world=${encodeURIComponent(bundleOf(world.name))}&k=48`).then(r => r.json());
    if (seq !== findSeq) return; if (res.error) throw new Error(res.error);
    renderFound(res);
  } catch (err) { if (seq === findSeq) $('find-note').textContent = `search is not available (${err.message})`; }
}
function setFind(open) { $('find').hidden = !open; $('find-toggle').setAttribute('aria-expanded', open); if (open) $('find-q').focus(); else $('find-q').blur(); }
$('find-toggle').onclick = () => setFind($('find').hidden); $('find-close').onclick = () => setFind(false);
$('find-form').onsubmit = e => { e.preventDefault(); const q = $('find-q').value.trim(); if (q) { runSearch(q); if (touch) $('find-q').blur(); } };
// typing in the box must not fly the camera or switch worlds
for (const ev of ['keydown', 'keyup', 'keypress']) $('find-q').addEventListener(ev, e => { if (ev === 'keydown' && e.code === 'Escape') setFind(false); e.stopPropagation(); });
addEventListener('keydown', e => { if (e.key === '/' && !$('find-toggle').hidden) { e.preventDefault(); setFind(true); } });
syncFind = () => { const ok = !!SEARCH && world.top.thumbs !== 'monet'; $('find-toggle').hidden = !ok; if (!ok) setFind(false); }; syncFind();

// ---- hunt ----------------------------------------------------------------------------------------------------------
const targets = await fetch('./targets.json').then(r => r.json()).then(j => j[world.name] || [], err => { console.warn('targets.json unavailable', err.message); return []; });
const hunt = createHunt({ world, targets, onChange: refreshPlace, present: c => top.indexOf(c.id) !== undefined,
  ui: { root: $('hunt'), img: $('hunt-img'), note: $('hunt-note'), timer: $('hunt-timer'), done: $('hunt-next'), word: $('ember-word'), ember: $('ember'), toast } });
function syncHunt() {
  document.body.classList.toggle('hunting', state.hunt);
  if (state.hunt) hunt.start(state.target); else hunt.stop();
}
$('hunt-next').onclick = () => { sheet.close(); knobs.set('target', (hunt.index + 1) % Math.max(1, targets.length)); };
syncHunt();

// ---- knob reactions ----------------------------------------------------------------------------------------------
knobs.onChange((key) => {
  if (key === 'world') { $('loading').textContent = `travelling to ${BUNDLE_SHORT[state.world]}…`; $('loading').classList.remove('gone'); setTimeout(() => location.reload(), 60); return; }
  if (['shape', 'look', 'spread', 'size', 'sizing', 'gap', 'wild', 'layout', 'spacer', 'expand', 'palette'].includes(key)) {
    if ((key === 'spacer' || key === 'expand') && state.layout === 'map') { knobs.set('layout', 'spaced'); return; }
    if (transition) { topDirty = true; toast('the meadow changes once you are back outside'); }
    else {
      buildTop();
      if ((key === 'spacer' || key === 'expand') && top.spacing) {
        const sp = top.spacing;
        toast(`${sp.mode} · map 5-NN ${Math.round(sp.nn5 * 100)}% · ρ ${sp.rho.toFixed(3)} · disp ${sp.disp.toFixed(2)}R · scale ${sp.scale.toFixed(2)}× (${sp.ms} ms)`);
      }
    }
  }
  if (['rim', 'tint', 'glow', 'lines', 'surface', 'hulls', 'points', 'dot', 'grid', 'glass'].includes(key)) { top.applyKnobs(); hover.dirty = true; if (key === 'lines') top.setAim(hover.global); }
  if (key === 'pointSize') cell?.setPointSize();
  if (key === 'draw') stage.setMood(stage.mood.value);
  if (key === 'stats') $('stats').hidden = !state.stats;
  if (key === 'peek') syncPeek();
  if (key === 'hud') { document.body.classList.toggle('hud', state.hud); fitTrail(); top.setAim(hover.global); refreshAim(); }
  if (key === 'ship') { ship.setVisible(state.ship); hover.dirty = true; cell?.setShipRange(state.ship ? ship.reach + 4 : 0); placeTag(); }
  if (key === 'bigLeaf') { cell?.setField(); hover.dirty = true; }
  if (key === 'speedIn' && isInside()) fly.speed = state.speedIn;
  if (key === 'naming') { applyNaming(world, state.naming); for (const t of tagPool) t.key = null; refreshPlace(); if (transition) topDirty = true; else buildTop(); }
  if (key === 'hunt' || key === 'target') syncHunt();
  if (['treatment', 'duration'].includes(key) && transition) toast('applies the next time you go in');
  if (isInside() && live) {
    if (key === 'spacing') { const sc = live.scaleFor(); transition.setScale(sc); roomSpan = live.span(sc); stage.setMood(1); fly.sync(); }
    if (key === 'inside' || key === 'ease') { const t = transition; sheet.close(); cell?.setHover(-1); hover.item = -1; hover.leaf = -1;
      live.build().then(next => { if (transition !== t || !isInside()) { next.dispose(); return; } cell = next; t.replaceInterior(next); hover.dirty = true; }, err => toast(`could not rebuild the inside (${err.message})`)); }
  }
  if (key === 'inside' && !transition) toast(state.inside === 'cubes' ? 'leaves will be cubes inside the next cluster' : `inside shows ${state.inside}`);
  if (key === 'layout') refreshPlace();
});
$('stats').hidden = !state.stats;

// ---- sense of place ----------------------------------------------------------------------------------------------
const kindWord = c => (c.kind === 'mote' ? 'Mote' : 'Cluster');
function ordinal(c) {
  const same = world.clusters.filter(o => o.kind === c.kind);
  return `${kindWord(c)} ${same.indexOf(c) + 1} of ${fmt(same.length)}`;
}
function refreshPlace() {
  const c = transition?.cluster, crumb = $('crumb-block'), par0 = world.top.parent;
  crumb.hidden = !c;
  // which parts of the trail lead somewhere
  $('crumb-top').classList.toggle('link', !!par0 || isInside()); $('crumb-mid').classList.toggle('link', isInside());
  if (c && transition.level === 2) {
    crumb.textContent = c.label;
    $('place-detail').textContent = `${fmt(c.count)} images in ${fmt(c.subCount || 0)} sub-containers${transition.held ? ' · opening…' : ''}`;
  } else if (c) {
    crumb.textContent = c.label;
    const lv = c.interior.leaves;
    $('place-detail').textContent = `${ordinal(c)} · ${fmt(c.count)} images in ${fmt(lv)} lea${lv === 1 ? 'f' : 'ves'}${c.kind === 'mote' ? ' · wilderness' : ''}${transition.held ? ' · opening…' : ''}` + (state.naming === 'places' && c.places?.length ? ` · places inside: ${c.places.filter(p => p.share >= 0.05).slice(0, 3).map(p => `${p.name} ${Math.round(p.share * 100)}%`).join(', ') || 'none over 5%'}` : '');
  } else {
    const hs = world.hullStats;
    const par = world.top.parent;
    const base = par ? `${fmt(world.top.n)} MONET images in ${par.label} · ${fmt(world.count)} sub-containers · tap the trail above (or Esc) to go back up${world.top.leafLevel ? ` · leaves from 2^${world.top.leafLevel} centroids (J switches)` : ''}`
      : `${fmt(world.top.n)} ${corpus()}images · ${BUNDLES[world.name] || world.name}${world.top.levels === 3 ? ' · a container opens its sub-containers' : ''}`;
    $('place-detail').textContent = top?.mapped
      ? `${fmt(world.top.n)} ${corpus()}images in their original map · ${top.hull && hs ? `each hull wraps the densest ${Math.round(hs.keep * 100)}% of a cluster` : 'each cluster drawn at its densest spot'}; aim at one to light up all of its images`
      : state.layout === 'spaced' ? base + ' · placed as in the original map, then spaced apart' : base;
  }
  refreshAim(); fitTrail();
}
/** Phone console bar: one row, buttons on the right, the trail in the rest. When the trail does not fit it gives way in
 *  order: tighter spacing, the counts (.n), then the earlier parts shrink to their mark (still tappable to go back out), then the search
 *  button keeps only its icon; only then does the last part truncate. Desktop is left as it is. */
function fitTrail() {
  const b = document.body, place = $('place'), crumbs = place.querySelector('.crumbs');
  b.classList.remove('fit-0', 'fit-1', 'fit-2', 'fit-3'); b.classList.toggle('trail-deep', !$('crumb-mid').hidden || !$('crumb-block').hidden);
  if (!matchMedia('(max-width: 700px), (pointer: coarse) and (max-height: 510px)').matches || !b.classList.contains('hud')) { place.style.right = ''; return; }
  const cut = () => [...crumbs.children].some(e => !e.hidden && e.scrollWidth > e.clientWidth + 1);
  const room = () => { place.style.right = `${innerWidth - $('buttons').getBoundingClientRect().left + 4}px`; };
  room();
  for (const step of ['fit-0', 'fit-1', 'fit-2', 'fit-3']) { if (!cut()) break; b.classList.add(step); room(); }
}
addEventListener('resize', () => { fitTrail(); placeTag(); hover.dirty = true; });
function refreshAim() {
  const aim = $('aim'); let text = '', cue = '';
  if (!transition && hover.global >= 0) {
    const c = top.items[hover.global].cluster;
    const h = top.mapped && top.hull && world.hulls?.[c.index];
    const where = state.naming === 'places' && c.blurb ? ` — ${c.blurb}` : '';
    text = `${c.label} · ${fmt(c.count)} images${where}${c.kind === 'mote' ? ' · wilderness mote' : ''}${h ? ` · ${Math.round(h.purity * 100)}% of the images inside this hull are its own` : ''}`; cue = hunt.probeCluster(c);
  } else if (isInside() && cell) {
    if (hover.leaf >= 0) { const k = cell.leaves[hover.leaf].count; text = `a leaf of ${k} image${k === 1 ? '' : 's'}`; cue = hunt.probeLeaf(cell, hover.leaf); }
    else if (hover.kin) text = `beyond the membrane: ${hover.kin.cluster.label} · ${fmt(hover.kin.cluster.count)} images`;
    else if (hover.beyond >= 0) { const o = top.items[hover.beyond].cluster; text = `through the wall: ${o.label} · ${fmt(o.count)} images · click to fly there`; }
  }
  aim.textContent = text; if (cue) { const s = document.createElement('span'); s.className = 'cue'; s.textContent = cue; aim.append(s); }
  // HUD: the same thing as a tag under the pointer: name, count, and the sentence about it
  const tag = $('hudtag'); let t = '', n = '', d = '';
  if (!transition && hover.global >= 0) { const c = top.items[hover.global].cluster; t = c.label; n = `${fmt(c.count)} images${c.subCount ? ` · ${fmt(c.subCount)} groups inside` : ''}`; d = state.naming === 'places' ? (c.blurb || '') : ''; }
  else if (isInside() && cell && hover.leaf < 0 && (hover.kin || hover.beyond >= 0)) { const o = hover.kin ? hover.kin.cluster : top.items[hover.beyond].cluster; t = o.label; n = `${fmt(o.count)} images · ${hover.kin ? 'beyond the wall' : 'click to fly there'}`; }
  const more = $('more');
  if (tag.children[0].textContent !== t) more.setAttribute('aria-expanded', 'false');
  more.hidden = !touch || !d;
  tag.children[0].textContent = t; tag.children[1].textContent = n + (cue ? ` · ${cue}` : ''); tag.children[2].textContent = d; tag.classList.toggle('on', !!t); placeTag();
}
$('more').onclick = e => {
  const button = e.currentTarget;
  button.setAttribute('aria-expanded', button.getAttribute('aria-expanded') !== 'true');
};
function placeTag() {
  const tag = $('hudtag'); if (!tag.classList.contains('on') && !tag.classList.contains('loading')) return;
  if (touch) return; // touch layouts reserve space for the tag in CSS
  const w = tag.offsetWidth, h = tag.offsetHeight;
  if (state.ship) {                                    // with the ship: a fixed place just under it, wherever the pointer is
    const below = (2.1 / 11) / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * innerHeight / 2;
    const hull = (1.25 / 11) / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * innerHeight / 2;      // from the ship's middle to under its engines, on screen
    tag.style.transform = `translate(${Math.round(innerWidth / 2 - w / 2)}px, ${Math.round(Math.min(innerHeight - h - 8, innerHeight / 2 + below + hull + 10))}px)`; return;
  }
  const { x, y } = pointerPx;
  tag.style.transform = `translate(${Math.round(Math.max(8, Math.min(innerWidth - w - 8, x + 20)))}px, ${Math.round(Math.max(62, Math.min(innerHeight - h - 8, y + 24)))}px)`;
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
  if (global !== hover.global && !transition) { top.setAim(global); if (!world.tiles && state.surface === 'sharp' && global >= 0) loadMosaic(world, top.items[global].cluster).catch(() => {}); }
  hover.global = global; hover.item = item; hover.leaf = leaf;
  if (!transition && global >= 0) { const sw = top.items[global].cluster.subworld; if (sw) setTimeout(() => { if (hover.global === global && !transition) loadSub(sw).catch(() => {}); }, 180); }
  if (cell) {
    cell.setHover(item); for (const k of cell.kin) k.uniforms.uHover.value = k === kin ? 1 : 0;
    cell.setHaloWarm(leaf >= 0 && hunt.probeLeaf(cell, leaf) === 'hot' ? 1 : 0);
  }
  hover.kin = kin;
  syncPeek();
  refreshAim();
}

// ---- peek: the leaf you point at shows what is in it -----------------------------------------------------------------
let peek = null;
function syncPeek() {
  if (!peek || peek.world !== world) { peek?.hide(); peek = Object.assign(createPeek({ root: $('peek'), world }), { world }); }
  if (state.peek && isInside() && cell && hover.leaf >= 0 && !sheet.open && !glide)
    { peek.show(cell, hover.leaf, { x: (hover.ndc.x + 1) / 2 * innerWidth, y: (1 - hover.ndc.y) / 2 * innerHeight }); stack.show(cell, hover.leaf); }
  else { peek.hide(); stack.hide(); }
}
// The rest of the leaf, on the leaf: a little stack of its own pictures and "and N more", drawn on the face of the cube
// that looks at you. It is part of the scene, not a button: pressing the cube opens the leaf, as it always did.
const stack = (() => {
  const SIZE = 384, canvas = Object.assign(document.createElement('canvas'), { width: SIZE, height: SIZE }), ctx = canvas.getContext('2d');
  const tex = new THREE.CanvasTexture(canvas); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 4;
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, fog: false, polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4 }));
  mesh.renderOrder = 6; mesh.visible = false; mesh.frustumCulled = false;
  let at = null; const m4 = new THREE.Matrix4(), cam = new THREE.Vector3(), r = new THREE.Vector3(), up = new THREE.Vector3(), n = new THREE.Vector3();
  function draw(c, L, shown) {
    ctx.clearRect(0, 0, SIZE, SIZE);
    ctx.fillStyle = 'rgba(18, 13, 11, .62)'; ctx.fillRect(0, 0, SIZE, SIZE);                    // the plate covers the whole face
    const pics = L.sample.slice(0, Math.min(L.tiles, 6)).slice(-3), fan = [[-0.2, -46, 6], [0.15, 46, 0], [-0.03, 0, -8]];          // three of the leaf's own pictures, fanned
    pics.forEach((_, k) => { const t = c.tileImage(L.tile + (L.sample.indexOf(pics[k]))), [rot, dx, dy] = fan[k + (3 - pics.length)];
      ctx.save(); ctx.translate(SIZE / 2 + dx, 150 + dy); ctx.rotate(rot); ctx.shadowColor = 'rgba(0,0,0,.55)'; ctx.shadowBlur = 14; ctx.fillStyle = '#f4ead6'; ctx.fillRect(-82, -82, 164, 164); ctx.shadowBlur = 0;
      ctx.drawImage(t.image, t.x, t.y, t.px, t.px, -74, -74, 148, 148); ctx.restore(); });
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillStyle = '#f6c98b'; ctx.font = '600 58px Georgia, serif'; ctx.fillText(`+${(L.count - shown).toLocaleString('en-US')}`, SIZE / 2, 286);
    ctx.fillStyle = '#efe6d2'; ctx.font = '30px Georgia, serif'; ctx.fillText('more images', SIZE / 2, 334);
    tex.needsUpdate = true;
  }
  return {
    show(c, leaf) {
      const L = c.leaves[leaf], box = c.leafBox?.(leaf), shown = Math.min(10, L.count);
      if (!box || L.count <= shown) { this.hide(); return; }
      if (at && at.c === c && at.leaf === leaf) return;
      draw(c, L, shown); if (mesh.parent !== c.object) c.object.add(mesh); at = { c, leaf, box }; mesh.visible = true; this.place();
    },
    hide() { if (!at) return; at = null; mesh.visible = false; mesh.parent?.remove(mesh); },
    /** keep it on the face of the cube that looks at the camera, upright */
    place() {
      if (!at) return; const { c, box } = at; c.cameraLocal(camera, cam); cam.x -= box.centre[0]; cam.y -= box.centre[1]; cam.z -= box.centre[2];
      const ax = Math.abs(cam.x) > Math.abs(cam.y) ? (Math.abs(cam.x) > Math.abs(cam.z) ? 0 : 2) : (Math.abs(cam.y) > Math.abs(cam.z) ? 1 : 2), sign = Math.sign(cam.getComponent(ax)) || 1;
      n.set(0, 0, 0).setComponent(ax, sign);
      if (ax === 1) { up.set(0, 0, -sign); r.set(1, 0, 0); } else { up.set(0, 1, 0); r.set(n.z, 0, -n.x); }
      m4.makeBasis(r, up, n); mesh.quaternion.setFromRotationMatrix(m4); mesh.scale.setScalar(box.side);                  // exactly the face: it grows and shrinks with the cube as you move
      mesh.position.set(box.centre[0], box.centre[1], box.centre[2]).addScaledVector(n, box.side * 0.502);
    } };
})();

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
help.textContent = touch ? 'Drag to look\nTap to enter'
  : 'Drag to look · WASD to fly · Click to enter · Esc to exit';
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
{ let last = 0; document.addEventListener('touchend', e => { const t = performance.now(); if (t - last < 320 && !e.target.closest('input, button, #sheet')) e.preventDefault(); last = t; }, { passive: false }); }      // nor does a double tap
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
  stack.place();
  if (isInside() && cell && cell.outside(cell.cameraLocal(camera, local))) leave(true);      // flew out through the membrane
  if (backdrop) {
    if (backdrop.wall.uniforms.uTime) backdrop.wall.uniforms.uTime.value = time;
    // flew out through the container's wall: breach back out (not in the first second, while you are still arriving)
    // flew out through the room's wall: breach back out (only once you have been in it)
    if (!transition && !glide && frame % 6 === 0) { const inRoom = backdrop.wall.contains(camera.position); if (inRoom) backdrop.entered = true; else if (backdrop.entered && performance.now() - arrivedAt > 1000) ascend(); }
  }
  if (!camera.position.equals(lastCam) || !camera.quaternion.equals(lastQuat)) { hover.dirty = true; lastCam.copy(camera.position); lastQuat.copy(camera.quaternion); }
  if (hover.dirty && frame % 3 === 0) updateHover();
  if (frame % 2 === 0) updateTags(pxPerUnit / stage.renderer.getPixelRatio());
  if (hunt.active && frame % 4 === 0) {
    camera.getWorldDirection(forward);
    if (!transition) hunt.cueOutside(camera.position, forward, state.spread);
    else if (isInside() && cell) hunt.cueInside(cell, cell.cameraLocal(camera, local), forward);
    hunt.tick();
  }
  fpsFrames++; fpsTime += dt;
  if (fpsTime >= 0.5) {
    fps = fpsFrames / fpsTime; fpsFrames = 0; fpsTime = 0;
    if (state.stats) {
      const sp = top.spacing ? ` · ${top.spacing.mode} (5-NN ${Math.round(top.spacing.nn5 * 100)}%, ρ ${top.spacing.rho.toFixed(3)}, disp ${top.spacing.disp.toFixed(2)}R, ${top.spacing.scale.toFixed(2)}×, ov ${top.spacing.surfOv})` : '';
      const lines = [`${fps.toFixed(0)} fps · ${stage.stats.frameMs.toFixed(1)} ms cpu · ${stage.stats.calls} draws · ${fmt(stage.stats.triangles)} tris`,
        `${fly.speed.toFixed(0)} m/s${sp}${top.map ? ` · ${fmt(top.map.pointsShown)} map points · ${fmt(top.map.voxels)} voxels` : ''}`,
        `loaded ${kb(net.data)} of world data (+ ${kb(Math.max(0, net.body - net.data))} page code) in ${net.requests} requests`, `top level before flight ${kb(net.topData)} of data`];
      if (transition?.cluster) lines.push(`this cluster ${kb(Math.max(0, net.data - entryBytes))}${cell ? ` · ${cell.bytes.sharpCount} sharp thumbs` : ''}`);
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
  stage, state, knobs, get world() { return world; }, net, fly, hunt, sheet, get top() { return top; }, switchWorld, descend, ascend, goMonet, approachCluster, get transition() { return transition; }, get cell() { return cell; }, get fps() { return fps; }, get hover() { return hover; },
  /** level 2: is every sub-container wholly inside the room (centre and six points on its bound), and are you? */
  backdropInfo() { if (!backdrop) return null; const w = backdrop.wall, v = new THREE.Vector3(); let out = 0;
    for (const it of top.items) { const r = it.bound ?? it.reach; for (const [x, y, z] of [[0, 0, 0], [1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]]) if (!w.contains(v.set(it.position[0] + x * r, it.position[1] + y * r, it.position[2] + z * r))) { out++; break; } }
    return { subContainers: top.items.length, notContained: out, wallCells: w.cells, youInside: w.contains(camera.position) }; },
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
