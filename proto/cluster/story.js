/** The cluster world told as one animated sequence on the British Library images (Leiden over centroids, refined interiors):
 *  the map as a fine grid  →  each cluster as the voxels its inside occupies  →  shrinkwrapped shells  →  spaced apart
 *  →  packed by similarity. Nothing is rebuilt between stages: the two voxel layers grow in and out through one
 *  uniform each, and clusters move through a per-cluster offset texture. Fly-only; the full prototype has entering. */
import * as THREE from 'three';
import { createStage } from 'shared/stage.js';
import { createFlyControls } from 'shared/fly-controls.js';
import { loadWorld, loadTopAtlas, loadHulls, loadShapes, loadFaceAtlas } from './world.js';
import { createTop } from './top.js';
import { SCHEMA } from './knobs.js';

const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('en-US');
const WORLD = new URLSearchParams(location.hash.slice(1)).get('world') || 'world-v1-cleiden-refine';
const DURATION = 2.2;                    // seconds per stage change

const STAGES = [
  { name: 'the map', map: 1, loose: 0, shell: 0, layout: 'map', say: n => `Every image where it sits in the original map: ${fmt(n)} images as the game's fine grid, each small cube sized by how many images it holds.` },
  { name: 'clusters as voxels', map: 0, loose: 1, shell: 0, layout: 'map', say: (n, k) => `The same images as ${k} clusters. Each is drawn at its densest spot in the map, shaped by the cells its own inside occupies, with a volume equal to its image count.` },
  { name: 'shrinkwrapped', map: 0, loose: 0, shell: 1, layout: 'map', say: () => 'Each cluster wrapped in one closed shell of squares. In their true places the shells overlap.' },
  { name: 'spaced apart', map: 0, loose: 0, shell: 1, layout: 'spaced', say: () => 'Pushed apart from their map places until none touch.' },
  { name: 'packed by similarity', map: 0, loose: 0, shell: 1, layout: 'packed', say: () => 'Placed by how similar the clusters are to each other, then spaced. This is the layout the full prototype opens with.' },
];

const base = {}; for (const it of SCHEMA) if (it.key) base[it.key] = it.def;
Object.assign(base, { world: WORLD, lines: false, glow: 0, surface: 'atlas', look: 'mosaic', sizing: 'population', palette: 'mono' });

const canvas = $('c');
const stage = createStage({ canvas, night: { background: '#080c14', fog: '#0b1019' } });
const { camera, worldRoot, scene } = stage;
camera.near = 1; camera.far = 60000; camera.updateProjectionMatrix();
scene.fog.near = base.spread * 2.5; scene.fog.far = base.spread * 14;

let world, atlas, faceAtlas;
try {
  world = await loadWorld(WORLD); atlas = await loadTopAtlas(world);
  await Promise.all([loadHulls(world), loadShapes(world)]); faceAtlas = await loadFaceAtlas(world);
} catch (err) { $('loading').textContent = `could not load ${WORLD}: ${err.message}`; throw err; }

const make = over => createTop({ world, atlas, faceAtlas, state: { ...base, ...over }, onError: (what, err) => console.warn(what, err.message) });
const loose = make({ shape: 'voxels', layout: 'map', points: 'off', grid: true });
const shell = make({ shape: 'wrap', layout: 'map', points: 'off', grid: false });
const n = shell.solidItems.length;
const grab = t => { const a = new Float32Array(n * 3); t.solidItems.forEach((it, i) => a.set(it.position, i * 3)); return a; };
const places = { map: grab(shell) };
for (const layout of ['spaced', 'packed']) { const t = make({ shape: 'wrap', layout, points: 'off', grid: false }); places[layout] = grab(t); t.dispose(); }
const reach = shell.solidItems.map(it => it.bound ?? it.reach);
worldRoot.add(loose.object, shell.object);

// where to stand to take in a layout: its centre of mass and the distance that holds 95% of it
function frameOf(pos) {
  const c = new THREE.Vector3(); let w = 0;
  shell.solidItems.forEach((it, i) => { c.x += pos[i * 3] * it.count; c.y += pos[i * 3 + 1] * it.count; c.z += pos[i * 3 + 2] * it.count; w += it.count; }); c.divideScalar(w);
  const far = reach.map((r, i) => Math.hypot(pos[i * 3] - c.x, pos[i * 3 + 1] - c.y, pos[i * 3 + 2] - c.z) + r).sort((a, b) => a - b);
  return { centre: c, extent: far[Math.floor(far.length * 0.95)] };
}
const frames = { map: frameOf(places.map), spaced: frameOf(places.spaced), packed: frameOf(places.packed) };

const cur = { map: 1, loose: 0, shell: 0, pos: places.map.slice() };
let from = null, to = null, t = 1, index = 0, camFrom = null, camTo = null, userMoved = false;
const off = new Float32Array(n * 3);
function apply() {
  loose.map?.setFade(cur.map); loose.solid.uniforms.uGrow.value = cur.loose; shell.solid.uniforms.uGrow.value = cur.shell;
  loose.solid.object.visible = cur.loose > 0.002; shell.solid.object.visible = cur.shell > 0.002;
  for (let i = 0; i < n * 3; i++) off[i] = cur.pos[i] - places.map[i];
  loose.solid.setOffsets(off); shell.solid.setOffsets(off);
}
function settle() {                                   // picking reads item positions: move them to where the clusters now are
  for (const top of [loose, shell]) top.solidItems.forEach((it, i) => { it.position[0] = cur.pos[i * 3]; it.position[1] = cur.pos[i * 3 + 1]; it.position[2] = cur.pos[i * 3 + 2]; });
}
function go(i, instant = false) {
  index = Math.max(0, Math.min(STAGES.length - 1, i)); const s = STAGES[index];
  from = { map: cur.map, loose: cur.loose, shell: cur.shell, pos: cur.pos.slice() }; to = { map: s.map, loose: s.loose, shell: s.shell, pos: places[s.layout] }; t = instant ? 1 : 0;
  // keep the direction the viewer is looking from, change only the distance and the point looked at
  const f = frames[s.layout], dir = userMoved ? camera.position.clone().sub(f.centre).normalize() : new THREE.Vector3(0.42, 0.3, 1.82).normalize();
  camFrom = { p: camera.position.clone(), q: camera.quaternion.clone() };
  const p = f.centre.clone().addScaledVector(dir, f.extent * (innerWidth < innerHeight ? 2.6 : 1.9)), m = new THREE.Matrix4().lookAt(p, f.centre, new THREE.Vector3(0, 1, 0));
  camTo = { p, q: new THREE.Quaternion().setFromRotationMatrix(m) };
  $('caption').textContent = s.say(world.top.n, n);
  for (const b of $('steps').children) b.setAttribute('aria-checked', Number(b.dataset.i) === index);
  if (instant) step(0);
}
function step(dt) {
  if (!to) return;
  t = Math.min(1, t + dt / DURATION); const e = t * t * (3 - 2 * t);
  for (const k of ['map', 'loose', 'shell']) cur[k] = from[k] + (to[k] - from[k]) * e;
  for (let i = 0; i < n * 3; i++) cur.pos[i] = from.pos[i] + (to.pos[i] - from.pos[i]) * e;
  camera.position.lerpVectors(camFrom.p, camTo.p, e); camera.quaternion.slerpQuaternions(camFrom.q, camTo.q, e);
  apply();
  if (t >= 1) { to = null; settle(); fly.sync(); }
}

STAGES.forEach((s, i) => {
  const b = Object.assign(document.createElement('button'), { type: 'button', className: 'pill', textContent: `${i + 1} · ${s.name}` });
  b.setAttribute('role', 'radio'); b.dataset.i = i; b.onclick = () => { playing = false; sync(); go(i); };
  $('steps').append(b);
});
let playing = false, wait = 0;
const sync = () => $('play').setAttribute('aria-pressed', playing);
$('play').onclick = () => { playing = !playing; wait = 0; sync(); if (playing && index === STAGES.length - 1) go(0); };

const raycaster = new THREE.Raycaster(), ndc = new THREE.Vector2(), touch = matchMedia('(pointer: coarse)').matches;
let hoverDirty = false;
const fly = createFlyControls({ camera, domElement: canvas, speed: 80 });
canvas.addEventListener('pointerdown', () => { userMoved = true; });
canvas.addEventListener('pointermove', e => { const r = canvas.getBoundingClientRect(); ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1); hoverDirty = true; });
addEventListener('keydown', e => {
  const k = ['Digit1', 'Digit2', 'Digit3', 'Digit4', 'Digit5'].indexOf(e.code);
  if (k >= 0) { playing = false; sync(); go(k); }
  if (e.code === 'BracketRight' || e.code === 'KeyN') { playing = false; sync(); go(index + 1); }
  if (e.code === 'BracketLeft' || e.code === 'KeyP') { playing = false; sync(); go(index - 1); }
  if (e.code.startsWith('Key') || e.code.startsWith('Arrow')) userMoved = true;
});
$('help').textContent = touch ? 'Tap a stage below. Drag to look; lower-left to move.' : 'Keys 1–5 or [ ] change stage · drag to look · WASD to fly (Ctrl fast) · play runs the sequence';
setTimeout(() => $('help').classList.add('gone'), 9000);
$('place-detail').textContent = `${fmt(world.top.n)} British Library images · ${n} clusters`;

function updateHover() {
  hoverDirty = false; if (to) return;
  const layer = cur.shell > 0.5 ? shell : cur.loose > 0.5 ? loose : null; let hit = null;
  if (layer) { raycaster.setFromCamera(ndc, camera); hit = layer.solid.pick(raycaster.ray); }
  loose.solid.setHot(hit && layer === loose ? hit.index : -1); shell.solid.setHot(hit && layer === shell ? hit.index : -1);
  $('aim').textContent = hit ? `${hit.item.cluster.label} · ${fmt(hit.item.count)} images` : '';
}

let frame = 0;
stage.onFrame((dt, time) => {
  frame++;
  step(dt);
  fly.enabled = !to; if (!to) { fly.speed = 80 * Math.max(1, Math.min(8, camera.position.distanceTo(frames[STAGES[index].layout].centre) / (base.spread * 1.2))); fly.update(dt); }
  const px = stage.renderer.domElement.height / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2));
  loose.update(dt, time, camera, px, worldRoot); shell.update(dt, time, camera, px, worldRoot);
  if (hoverDirty && frame % 3 === 0) updateHover();
  if (playing && !to) { wait += dt; if (wait > 2.6) { wait = 0; if (index < STAGES.length - 1) go(index + 1); else { playing = false; sync(); } } }
});
go(0, true);
stage.start();
requestAnimationFrame(() => requestAnimationFrame(() => $('loading').classList.add('gone')));
window.story = { stage, go, get index() { return index; }, get busy() { return !!to; }, cur, loose, shell };
