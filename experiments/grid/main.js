/** Track GRID prototype: a coarse grid of image-filled blocks; shrink into one and arrive in its own finer map.
 *  This file is the whole journey in one place: top level → aim → enter (shared transition) → room → leaf → exit.
 *  Rendering primitives come from visualizer/world3d/shared (not edited here); data from world.js; the room from room.js. */
import * as THREE from 'three';
import { createStage, NIGHT } from 'shared/stage.js';
import { createContainers } from 'shared/containers.js';
import { createEnterTransition } from 'shared/enter-transition.js';
import { createFlyControls } from 'shared/fly-controls.js';
import { loadWorld, loadTopAtlas, WORLDS } from './world.js';
import { createRoom } from './room.js';
import { createKnobs } from './knobs.js';
import { createSheet } from './sheet.js';
import { createHunt } from './hunt.js';
import { patchSharedMaterial } from './shared-fixes.js';

const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('en-US');
const kb = b => (b >= 1048576 ? (b / 1048576).toFixed(2) + ' MB' : Math.round(b / 1024) + ' KB');
const touch = matchMedia('(pointer: coarse)').matches;
document.body.classList.toggle('touch', touch);

// ---- bytes on the wire (Resource Timing; same origin, so sizes are exposed) ------------------------------
const net = { wire: 0, body: 0, requests: 0, top: 0, marks: {} };
new PerformanceObserver(list => { for (const e of list.getEntries()) { net.wire += e.transferSize || 0; net.body += e.encodedBodySize || 0; net.requests++; } })
  .observe({ type: 'resource', buffered: true });
const bytesNow = () => (net.wire || net.body);          // cached reloads report 0 on the wire: fall back to body bytes

// ---- knobs + stage ---------------------------------------------------------------------------------------
const knobs = createKnobs({ panel: $('knobs'), toggle: $('knob-toggle'), startOpen: innerWidth >= 1000 && !touch });
const state = knobs.state;
const syncKnobClass = () => document.body.classList.toggle('knobs-open', $('knobs').classList.contains('open'));
$('knob-toggle').addEventListener('click', syncKnobClass); syncKnobClass();

const canvas = $('c');
const stage = createStage({ canvas });
const { camera, worldRoot, scene } = stage;
// fog / draw distance knob: the shared stage owns the mood palette; scale its fog range after every mood change
// and, inside a block, fit the fog to the room (far wall just visible) so depth reads and the leaves do not merge into a wall
const baseMood = stage.setMood;
let roomSpan = 0;                       // edge of the room being entered, in player metres
stage.setMood = m => {
  baseMood(m);
  if (roomSpan) { scene.fog.near = NIGHT.fogNear + (roomSpan * 0.1 - NIGHT.fogNear) * m; scene.fog.far = NIGHT.fogFar + (roomSpan * 1.25 - NIGHT.fogFar) * m; }
  scene.fog.near *= state.draw; scene.fog.far *= state.draw;
};
stage.setMood(0);

function toast(text, ms = 2600) { const t = $('toast'); t.textContent = text; t.classList.add('show'); clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.remove('show'), ms); }

// ---- world -----------------------------------------------------------------------------------------------
let world;
try { world = await loadWorld(state.world); }
catch (err) { $('loading').textContent = `could not load ${state.world}: ${err.message}`; throw err; }
let atlas = await loadTopAtlas(world, usableMosaic(state.mosaic));
$('crumb-top-name').textContent = `Meadow · ${fmt(world.count)} blocks`;

function usableMosaic(d) {
  if (String(d) === '8' && stage.renderer.capabilities.maxTextureSize < world.top.atlasSide * 256) { toast('8×8 atlas is larger than this GPU allows: showing 4×4'); return 4; }
  return d;
}

// meadow floor: a dim glow far below, so "down" exists and the mass floats over something
const floor = new THREE.Mesh(new THREE.CircleGeometry(900, 48), new THREE.ShaderMaterial({
  transparent: true, depthWrite: false, uniforms: { uFade: { value: 1 } },
  vertexShader: `varying vec2 vP; void main(){ vP = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }`,
  fragmentShader: `uniform float uFade; varying vec2 vP; float h(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
    void main(){ float r = length(vP) / 900.; vec2 c = floor(vP / 26.); float f = h(c); vec2 q = fract(vP / 26.) - .5 - (vec2(h(c + 3.), h(c + 7.)) - .5) * .6;
      float flower = smoothstep(.09, .0, length(q)) * step(.82, f);
      vec3 col = mix(vec3(.012, .045, .04), vec3(.01, .02, .035), smoothstep(0., .7, r)) + vec3(1., .78, .42) * flower * .22;
      gl_FragColor = vec4(col, (1. - smoothstep(.2, .95, r)) * .8 * uFade);
      #include <colorspace_fragment>
    }` }));
floor.rotation.x = -Math.PI / 2; floor.position.y = -world.cell * world.top.dims[1] / 2 - 46; floor.renderOrder = -5; worldRoot.add(floor);

// ---- top level: every block, one draw call ------------------------------------------------------------------
let containers = null, items = [], topDirty = false;
function blockHalf(b) { return (world.cell / 2) * state.fill * (1 - state.bySize * 0.5 * (1 - b.fullness)); }
function buildTop() {
  if (containers) { worldRoot.remove(containers.object); containers.dispose(); }
  items = world.blocks.map(b => ({ id: String(b.id), position: world.centre(b).toArray(), size: blockHalf(b), count: b.count, color: b.linear, block: b }));
  containers = createContainers({ items, atlas, shape: 'cube', look: state.look });
  patchSharedMaterial(containers.mesh.material);          // see shared-fixes.js / SHARED-NOTES.md
  worldRoot.add(containers.object);
  applyLook(); topDirty = false; hover.block = -1;
}
function applyLook() {
  containers.uniforms.uRim.value = state.rim;
  containers.uniforms.uTintLod.value = Math.log2(atlas.blockPx) + 0.5 - state.tint * 6;      // lower = the cluster colour takes over sooner
}
const hover = { block: -1, leaf: -1, portal: null, ndc: new THREE.Vector2(0, 0), dirty: true };
buildTop();

const outline = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(2, 2, 2)), new THREE.LineBasicMaterial({ color: 0xffd08a, transparent: true, opacity: 0.9, fog: false }));
outline.visible = false; worldRoot.add(outline);

// start beside the mass, looking at its centre of gravity
const centroid = new THREE.Vector3(); { let w = 0; for (const b of world.blocks) { centroid.addScaledVector(world.centre(b), b.count); w += b.count; } centroid.divideScalar(w); }
camera.position.copy(centroid).add(new THREE.Vector3(70, 46, 250)); camera.lookAt(centroid);

// ---- flight, aiming, entering ---------------------------------------------------------------------------------
let transition = null, room = null, savedPose = null, exitViaWall = false, glide = null, entryBytes = 0;
const raycaster = new THREE.Raycaster();
const isInside = () => transition?.state === 'inside';
const fly = createFlyControls({ camera, domElement: canvas, speed: state.speed, onTap(ndc) {
  dismissHelp();
  if (sheet.open || glide) return;
  raycaster.setFromCamera(ndc, camera);
  if (!transition) { const hit = containers.pick(raycaster.ray); if (hit) enter(hit); }
  else if (isInside() && room) { const hit = room.pick(raycaster.ray); if (hit) openLeaf(hit.index); }
} });
fly.sync();
canvas.addEventListener('pointermove', e => { if (e.pointerType !== 'mouse') return; const r = canvas.getBoundingClientRect();
  hover.ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1); hover.dirty = true; });

function enter(hit) {
  if (transition || glide) return;
  const block = hit.item.block, g = block.interior.g;
  // leaf spacing knob: the world grows until one leaf cell is `spacing` metres, so every room has the same grain
  const half = Math.max(9, state.spacing * g / 2), scale = Math.max(1.5, half / (hit.item.size * 0.86));
  roomSpan = 2 * scale * hit.item.size * 0.86;
  savedPose = { position: camera.position.clone(), quaternion: camera.quaternion.clone() };
  entryBytes = bytesNow(); exitViaWall = false; outline.visible = false;
  let failed = false;
  const t = createEnterTransition({
    stage, containers, hit, treatment: state.treatment, duration: Number(state.duration), scale,
    interior: () => createRoom({ world, block, topAtlas: atlas, knobs: state }).then(r => { room = r; return r; }, err => {
      // the interior could not load: say so and back out; the top level keeps working
      console.error(`block ${block.id} interior failed to load`, err); toast(`block ${block.id} would not open (${err.message})`);
      failed = true; t.reverse(); return new Promise(() => {});
    }),
  });
  transition = t;
  t.onState(s => {
    document.body.classList.toggle('inside', s === 'inside');
    if (s === 'inside') { fly.sync(); fly.speed = 6; hunt.entered(); net.marks[`block ${block.id}`] = bytesNow() - entryBytes; }
    if (s === 'outside') {
      const c0 = camera.position.clone();
      t.dispose(); transition = null; room = null; hover.leaf = -1; hover.portal = null;
      // Esc / button exit through the side you came in by: carry on back to where you were standing
      const centre = world.centre(block);
      if (!failed && !exitViaWall && savedPose && c0.clone().sub(centre).normalize().dot(savedPose.position.clone().sub(centre).normalize()) > 0.3) {
        const d = c0.distanceTo(savedPose.position);
        if (d > 0.5) glide = { t: 0, time: Math.min(1.1, 0.35 + d / 160), p0: c0, q0: camera.quaternion.clone(), ...savedPose };
      } else if (!failed) {
        // The shared exit stops 2.6 block-sizes out, which on a lattice is inside the next block. Settle instead in
        // the gap just outside the wall you left by (the cell boundary), still facing the block.
        const out = c0.clone().sub(centre), a = [Math.abs(out.x), Math.abs(out.y), Math.abs(out.z)], k = a.indexOf(Math.max(...a));
        const n = new THREE.Vector3().setComponent(k, Math.sign(out.getComponent(k)));
        const q = new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().lookAt(n, new THREE.Vector3(), new THREE.Vector3(0, 1, 0).applyAxisAngle(new THREE.Vector3(1, 0, 0), k === 1 ? 0.01 : 0)));
        glide = { t: 0, time: 0.45, p0: c0, q0: camera.quaternion.clone(), position: centre.clone().addScaledVector(n, Math.max(world.cell / 2, hit.item.size * 1.3)), quaternion: q };
      }
      fly.sync(); if (topDirty) buildTop(); hover.dirty = true;
    }
    refreshPlace();
  });
  t.block = block;
  t.play(); refreshPlace();
}
function leave(viaWall = false) { if (!isInside()) return; sheet.close(); exitViaWall = viaWall; room?.setHover(-1); transition.reverse(); }
$('exit').onclick = () => leave(); $('crumb-top').onclick = () => leave();
addEventListener('keydown', e => {
  if (e.target?.tagName === 'INPUT' || e.target?.tagName === 'SELECT') return;
  dismissHelp();
  if (e.code === 'Escape') { if (sheet.open) sheet.close(); else leave(); }
  if (e.code === 'Enter') {
    if (sheet.open || glide) return;
    if (!transition && hover.block >= 0) { raycaster.setFromCamera(hover.ndc, camera); const hit = containers.pick(raycaster.ray); if (hit) enter(hit); }
    else if (isInside() && hover.leaf >= 0) openLeaf(hover.leaf);
  }
  if (e.code === 'KeyH') knobs.set('hunt', !state.hunt);
  if (e.code === 'KeyK') { knobs.setOpen(!$('knobs').classList.contains('open')); syncKnobClass(); }
  if (e.code === 'KeyP') knobs.set('stats', !state.stats);
});

// ---- leaves ------------------------------------------------------------------------------------------------------
const sheet = createSheet({ root: $('sheet'), world, onClose: () => { hover.dirty = true; }, onPick({ row, card }) {
  if (!hunt.active) return;
  if (hunt.pick(row)) { card.classList.add('hit'); toast('that is the one ✦', 3200); } else { card.classList.remove('miss'); void card.offsetWidth; card.classList.add('miss'); }
} });
function openLeaf(l) { if (!room) return; hunt.opened(); sheet.show(room, l); }

// ---- hunt ----------------------------------------------------------------------------------------------------------
const targets = await fetch('./targets.json').then(r => r.json()).then(j => j[world.name] || [], err => { console.warn('targets.json unavailable', err.message); return []; });
const hunt = createHunt({ world, targets, onChange: refreshPlace,
  ui: { root: $('hunt'), img: $('hunt-img'), note: $('hunt-note'), timer: $('hunt-timer'), done: $('hunt-next'), word: $('ember-word'), ember: $('ember'), toast } });
function syncHunt() {
  $('hunt-toggle').setAttribute('aria-pressed', state.hunt); document.body.classList.toggle('hunting', state.hunt);
  if (state.hunt) hunt.start(state.target); else hunt.stop();
}
$('hunt-toggle').onclick = () => knobs.set('hunt', !state.hunt);
$('hunt-next').onclick = () => { sheet.close(); knobs.set('target', (hunt.index + 1) % Math.max(1, targets.length)); };
syncHunt();

// ---- knob reactions ----------------------------------------------------------------------------------------------
let atlasLoading = 0;
knobs.onChange(async (key) => {
  if (key === 'world') { setTimeout(() => location.reload(), 220); return; }       // after the hash is written
  if (key === 'fill' || key === 'bySize' || key === 'look') { if (transition) topDirty = true; else buildTop(); }
  if (key === 'rim' || key === 'tint') applyLook();
  if (key === 'mosaic') {
    const ticket = ++atlasLoading, next = await loadTopAtlas(world, usableMosaic(state.mosaic));
    if (ticket !== atlasLoading || transition) { if (transition) toast('face mosaic changes after you are back outside'); next.dispose(); return; }
    const old = atlas; atlas = next; buildTop(); old.dispose();
  }
  if (key === 'leafSize') room?.setLeafSize(state.leafSize);
  if (key === 'draw') stage.setMood(stage.mood.value);
  if (key === 'stats') $('stats').hidden = !state.stats;
  if (key === 'hunt' || key === 'target') syncHunt();
  if (['spacing', 'placement', 'tilePx', 'treatment', 'duration'].includes(key) && transition) toast('applies the next time you go in');
});
$('stats').hidden = !state.stats;

// ---- sense of place ----------------------------------------------------------------------------------------------
function refreshPlace() {
  const b = transition?.block, crumb = $('crumb-block');
  crumb.hidden = !b;
  if (b) {
    crumb.textContent = `Block ${b.id + 1} of ${fmt(world.count)}`;
    const label = world.label(b);
    $('place-detail').textContent = `${fmt(b.count)} images in ${fmt(b.interior.leaves)} lea${b.interior.leaves === 1 ? 'f' : 'ves'}${label ? ' · ' + label.toLowerCase() : ''}${transition.held ? ' · opening…' : ''}`;
  } else $('place-detail').textContent = `${fmt(world.top.n)} British Library images · ${WORLDS[world.name] || world.name}`;
  refreshAim();
}
function refreshAim() {
  const aim = $('aim'); let text = '', cue = '';
  if (!transition && hover.block >= 0) {
    const b = world.blocks[hover.block], label = world.label(b);
    text = `Block ${b.id + 1} · ${fmt(b.count)} images${label ? ' · ' + label.toLowerCase() : ''}`; cue = hunt.probeBlock(b);
  } else if (isInside() && room) {
    if (hover.leaf >= 0) { text = `a leaf of ${room.counts[hover.leaf]} image${room.counts[hover.leaf] === 1 ? '' : 's'}`; cue = hunt.probeLeaf(room, hover.leaf); }
    else if (hover.portal) text = `beyond this wall: Block ${hover.portal.block.id + 1} · ${fmt(hover.portal.block.count)} images`;
  }
  aim.textContent = text; if (cue) { const s = document.createElement('span'); s.className = 'cue'; s.textContent = cue; aim.append(s); }
}
function updateHover() {
  hover.dirty = false;
  if (touch) hover.ndc.set(0, 0);                      // on a phone the reticle at screen centre is the aim
  raycaster.setFromCamera(hover.ndc, camera);
  let block = -1, leaf = -1, portal = null;
  if (!sheet.open && !glide) {
    if (!transition) { const hit = containers.pick(raycaster.ray, 900); if (hit) block = hit.index; }
    else if (isInside() && room) { const hit = room.pick(raycaster.ray); if (hit) leaf = hit.index; else if (state.portals) portal = room.pickPortal(raycaster.ray); }
  }
  if (block === hover.block && leaf === hover.leaf && portal === hover.portal) return;
  hover.block = block; hover.leaf = leaf;
  if (room) { room.setHover(leaf); for (const p of room.portals) p.uniforms.uHover.value = p === portal ? 1 : 0; }
  hover.portal = portal;
  outline.visible = block >= 0;
  if (block >= 0) { outline.position.fromArray(items[block].position); outline.scale.setScalar(items[block].size * 1.02); }
  refreshAim();
}

// ---- help ----------------------------------------------------------------------------------------------------------
const help = $('help');
help.textContent = touch ? 'Drag to look. Lower-left: move. Tap a block to shrink into it; tap a picture inside to open its leaf.'
  : 'Drag to look · WASD to fly (Space / Shift up / down, Ctrl fast) · click a block to shrink into it · click a picture inside to open its leaf · H hunt · K knobs';
let helpGone = false; function dismissHelp() { if (helpGone) return; helpGone = true; setTimeout(() => help.classList.add('gone'), 5000); }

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
    // outside, speed follows the room you have: `speed` beside a block, up to 8x that in open space
    let gap = Infinity, size = 1;
    for (const it of items) { const d = Math.hypot(it.position[0] - camera.position.x, it.position[1] - camera.position.y, it.position[2] - camera.position.z) - it.size * 1.5; if (d < gap) { gap = d; size = it.size; } }
    fly.speed = state.speed * Math.min(8, Math.max(1, gap / (size * 3)));
  }
  fly.update(dt);
  containers.uniforms.uTime.value = time;
  floor.material.uniforms.uFade.value = 1 - stage.mood.value;
  if (transition && transition.held !== wasHeld) { wasHeld = transition.held; refreshPlace(); }
  if (isInside() && room) {
    room.cameraLocal(camera, local);
    if (Math.max(Math.abs(local.x), Math.abs(local.y), Math.abs(local.z)) > room.wall + 0.02) leave(true);      // flew out through a wall
  }
  if (!camera.position.equals(lastCam) || !camera.quaternion.equals(lastQuat)) { hover.dirty = true; lastCam.copy(camera.position); lastQuat.copy(camera.quaternion); }
  if (hover.dirty && frame % 3 === 0) updateHover();
  if (hunt.active && frame % 4 === 0) {
    camera.getWorldDirection(forward);
    if (!transition) hunt.cueOutside(camera.position, forward);
    else if (isInside() && room) hunt.cueInside(room, room.cameraLocal(camera, local), forward);
    hunt.tick();
  }
  fpsFrames++; fpsTime += dt;
  if (fpsTime >= 0.5) {
    fps = fpsFrames / fpsTime; fpsFrames = 0; fpsTime = 0;
    if (state.stats) {
      const lines = [`${fps.toFixed(0)} fps · ${stage.stats.frameMs.toFixed(1)} ms cpu · ${stage.stats.calls} draws · ${fmt(stage.stats.triangles)} tris`,
        `loaded ${kb(bytesNow())} in ${net.requests} requests${net.wire ? '' : ' (cached)'}`, `top level before flight ${kb(net.top)}`];
      if (transition?.block) lines.push(`this block ${kb(Math.max(0, bytesNow() - entryBytes))}${room ? ` · ${room.bytes.sharpCount} sharp thumbs` : ''}`);
      $('stats').textContent = lines.join('\n');
    }
  }
});
refreshPlace();
stage.start();
// two frames so the atlas is uploaded and drawn, then count what the top level cost and lift the curtain
requestAnimationFrame(() => requestAnimationFrame(() => { net.top = bytesNow(); net.marks.top = net.top; $('loading').classList.add('gone'); }));

// ---- handles for scripted flights / measurements (experiments/grid/shots.mjs) ---------------------------------------------
window.proto = {
  stage, state, knobs, world, net, fly, hunt, sheet, get transition() { return transition; }, get room() { return room; }, get containers() { return containers; }, get fps() { return fps; }, get idle() { return !transition && !glide; },
  /** Enter block `id` from the side facing the camera. */
  enterBlock(id) {
    const index = world.blocks.findIndex(b => b.id === id), item = items[index], c = new THREE.Vector3(...item.position);
    const u = camera.position.clone().sub(c).normalize(); u.multiplyScalar(1 / Math.max(Math.abs(u.x), Math.abs(u.y), Math.abs(u.z)));
    const point = c.clone().addScaledVector(u, item.size);
    enter({ index, id: item.id, item, local: u, point, distance: camera.position.distanceTo(point) });
  },
  lookFrom(pos, at) { camera.position.set(...pos); camera.lookAt(...at); fly.sync(); },
  leave, openLeaf,
};
