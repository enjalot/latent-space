/** How a cluster gets its shape, shown on several clusters side by side (British Library, Leiden over 65,536 centroids).
 *  Every image has two places: where it sits in the original map, and where it sits in its cluster's own interior
 *  (the refined per-cluster layout the prototype flies through). The sequence:
 *    0 on the map   1 each image moves to its interior place   2 the interior grid: one cube per occupied cell (a leaf)
 *    3 the shrinkwrap: a closed one-cell skin around the cubes   4 sized so volume follows the image count
 *  Data: the bundle's clusters/<id>.{json,bin} (interior places, leaves), proto-aux/members (map places, build_members.py),
 *  proto-aux/shapes wrap.bin (the skin, build_shapes.py), proto-aux/map/points.i16.bin (a sample of the whole map).
 *  One WebGL canvas behind the page; each panel is a scissored viewport with its own camera. */
import * as THREE from 'three';
import { loadWorld, loadShapes, loadNames, applyNaming, DATA_ROOT, AUX_ROOT } from './world.js';

const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('en-US');
const q = new URLSearchParams(location.hash.slice(1));
const WORLD = q.get('world') || 'world-v2-cleiden65k';
const CONTEXT = 90000;                 // points of the whole map drawn behind each cluster at the start (a uniform sample)
const SPAN = 1.2;                      // at the start, 90% of a cluster's images sit within this radius (the interior cube is 1)
const ss = (a, b, x) => { const v = Math.min(1, Math.max(0, (x - a) / (b - a))); return v * v * (3 - 2 * v); };
const bin = async url => { const r = await fetch(url); if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`); return r.arrayBuffer(); };

const STAGES = [
  { name: 'on the map', say: 'Each panel is zoomed to one cluster in the original map. Bright marks are its images, grey is everything else nearby. Most clusters are a tight knot with a long tail.' },
  { name: 'into its own space', say: 'Every image moves from its place on the map to its place inside the cluster. The inside starts from the map positions and is then re-laid out using only this cluster’s images, so the knot opens up.' },
  { name: 'cells', say: 'The inside is cut into a grid sized so a cell holds about 74 images. Each cell that holds images becomes a cube, bigger when it holds more. These cubes are the leaves you find inside.' },
  { name: 'shrinkwrap', say: 'The shape you see from outside is a skin around those cubes: gaps between pieces are closed, holes filled, two cells of air left, and the one-cell layer around that is kept.' },
  { name: 'sized by images', say: 'Each shell is scaled so its volume follows its image count. The panels now share one scale, so a small cluster is drawn small.' },
];
const MODES = [['points', 'points'], ['cubes', 'cubes'], ['both', 'both']];
let mode = q.get('draw') || 'points', s = 0, playing = true, hold = 0;

let world, gallery, context;
try {
  world = await loadWorld(WORLD);
  [gallery, context] = await Promise.all([
    fetch(`${AUX_ROOT}members/${WORLD}/gallery.json`).then(r => { if (!r.ok) throw new Error(`gallery.json: HTTP ${r.status}`); return r.json(); }),
    fetch(`${AUX_ROOT}map/points.i16.bin`, { headers: { Range: `bytes=0-${CONTEXT * 6 - 1}` } }).then(r => r.arrayBuffer()).then(b => new Int16Array(b, 0, Math.min(CONTEXT, b.byteLength / 6 | 0) * 3)),
    loadShapes(world), loadNames(world).then(() => applyNaming(world, 'places'), () => {}),
  ]);
} catch (err) { $('loading').textContent = `could not load ${WORLD}: ${err.message}`; throw err; }

const canvas = $('c');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(2, devicePixelRatio)); renderer.setClearColor(0x000000, 0);
const INK = new THREE.Color('#f3e6c8'), AMBER = new THREE.Color('#f6b25e');

// ---- shared pieces -------------------------------------------------------------------------------------------------------
const ctxGeo = new THREE.BufferGeometry();
{ const p = new Float32Array(context.length); for (let i = 0; i < context.length; i++) p[i] = context[i] / 32767; ctxGeo.setAttribute('position', new THREE.BufferAttribute(p, 3)); }
const U = { uT: { value: 0 }, uPx: { value: 1 } };            // the same clock for every panel
const ctxMat = new THREE.ShaderMaterial({ transparent: true, depthWrite: false, uniforms: { uFade: { value: 1 }, uPx: U.uPx },
  vertexShader: `uniform float uPx; void main(){ vec4 v = modelViewMatrix * vec4(position, 1.); gl_Position = projectionMatrix * v; gl_PointSize = clamp(uPx * 9. / -v.z, 1., 4.); }`,
  fragmentShader: `uniform float uFade; void main(){ if (uFade < .01) discard; gl_FragColor = vec4(.55, .6, .7, .34 * uFade); }` });
const pointMat = () => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, uniforms: { uT: U.uT, uPx: U.uPx, uAlpha: { value: 1 }, uColor: { value: INK } },
  vertexShader: `attribute vec3 aMap, aIn; attribute float aSeed; uniform float uT, uPx; varying float vT;
    void main(){ float t = clamp(uT * 1.45 - aSeed * .45, 0., 1.); t = t * t * (3. - 2. * t); vT = t;
      vec4 v = modelViewMatrix * vec4(mix(aMap, aIn, t), 1.); gl_Position = projectionMatrix * v; gl_PointSize = clamp(uPx * 16. / -v.z, 1.5, 8.); }`,
  fragmentShader: `uniform float uAlpha; uniform vec3 uColor; varying float vT;
    void main(){ if (uAlpha < .01) discard; vec2 d = gl_PointCoord - .5; if (dot(d, d) > .25) discard; gl_FragColor = vec4(uColor, uAlpha * .8); }` });
const box = new THREE.BoxGeometry(1, 1, 1);
const cubeMat = () => new THREE.ShaderMaterial({ uniforms: { uMove: { value: 1 }, uGrow: { value: 1 }, uDim: { value: 0 } },
  vertexShader: `attribute vec3 aStart, aEnd; attribute vec2 aSize; attribute float aFull, aSeed; uniform float uMove, uGrow; varying vec3 vN; varying float vFull; varying vec2 vUv;
    void main(){ float t = clamp(uMove * 1.45 - aSeed * .45, 0., 1.); t = t * t * (3. - 2. * t);
      float g = clamp(uGrow * 1.5 - aSeed * .5, 0., 1.); vN = normalMatrix * normal; vFull = aFull; vUv = uv;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(mix(aStart, aEnd, t) + position * mix(aSize.x, aSize.y, t) * g, 1.); }`,
  fragmentShader: `uniform float uDim; varying vec3 vN; varying float vFull; varying vec2 vUv;
    void main(){ float l = .5 + .5 * max(dot(normalize(vN), normalize(vec3(-.35, .7, .6))), 0.);
      vec2 e = min(vUv, 1. - vUv); float edge = 1. - smoothstep(.0, .06, min(e.x, e.y));
      vec3 c = mix(vec3(.62, .57, .47), vec3(.98, .92, .78), vFull) * l + edge * .12;
      gl_FragColor = vec4(c * (1. - .45 * uDim), 1.);
      #include <colorspace_fragment>
    }` });
const skinMat = () => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, uniforms: { uWrap: { value: 0 }, uColor: { value: AMBER } },
  vertexShader: `attribute vec3 aStart, aEnd; attribute float aSeed, aSize; uniform float uWrap; varying vec2 vUv; varying vec3 vN;
    void main(){ float t = clamp(uWrap * 1.4 - aSeed * .4, 0., 1.); t = t * t * (3. - 2. * t); vUv = uv; vN = normalMatrix * normal;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(mix(aStart, aEnd, t) + position * aSize * min(1., uWrap * 3.), 1.); }`,
  fragmentShader: `uniform vec3 uColor; uniform float uWrap; varying vec2 vUv; varying vec3 vN;
    void main(){ vec2 e = min(vUv, 1. - vUv); float edge = 1. - smoothstep(.0, .07, min(e.x, e.y));
      float l = .6 + .4 * abs(dot(normalize(vN), normalize(vec3(-.35, .7, .6))));
      gl_FragColor = vec4(uColor * l, (.09 + .42 * edge) * min(1., uWrap * 2.5)); }` });

// ---- one panel per picked cluster ---------------------------------------------------------------------------------------
const most = Math.max(...gallery.picks.map(p => gallery.clusters[p.index].count));
const tiles = [];
async function build(pick) {
  const c = world.clusters[pick.index], rec = gallery.clusters[pick.index], wrap = world.wraps[pick.index];
  const [meta, raw, mraw] = await Promise.all([fetch(world.base + c.interior.meta).then(r => r.json()), bin(world.base + c.interior.bin), bin(`${AUX_ROOT}members/${WORLD}/${c.id}.i16.bin`)]);
  const n = meta.count, g = meta.grid, xin = new Int16Array(raw, n * 4, n * 3), xmap = new Int16Array(mraw, 0, n * 3);
  // the map, zoomed and centred on this cluster: its median place at the origin, 90% of its images within SPAN
  const med = [0, 1, 2].map(a => { const v = Float32Array.from({ length: n }, (_, i) => xmap[i * 3 + a] / 32767).sort(); return v[n >> 1]; });
  const K = SPAN / Math.max(1e-4, rec.spread * 2);                    // rec.spread is in map widths; scene units span 2
  const aMap = new Float32Array(n * 3), aIn = new Float32Array(n * 3), aSeed = new Float32Array(n);
  for (let i = 0; i < n; i++) { for (let a = 0; a < 3; a++) { aMap[i * 3 + a] = (xmap[i * 3 + a] / 32767 - med[a]) * K; aIn[i * 3 + a] = xin[i * 3 + a] / 32767; } aSeed[i] = (i * 0.61803398875) % 1; }
  const scene = new THREE.Scene(), root = new THREE.Group(); scene.add(root);
  const ctx = new THREE.Points(ctxGeo, ctxMat); ctx.scale.setScalar(K); ctx.position.set(-med[0] * K, -med[1] * K, -med[2] * K); ctx.frustumCulled = false; scene.add(ctx);
  const pg = new THREE.BufferGeometry(); pg.setAttribute('position', new THREE.BufferAttribute(aIn, 3)); pg.setAttribute('aMap', new THREE.BufferAttribute(aMap, 3)); pg.setAttribute('aIn', new THREE.BufferAttribute(aIn, 3)); pg.setAttribute('aSeed', new THREE.BufferAttribute(aSeed, 1));
  const points = new THREE.Points(pg, pointMat()); points.frustumCulled = false; root.add(points);
  // one cube per leaf: from the mean map place of its images to its cell of the interior grid
  const L = meta.leaves.length, cell = 2 / g, st = new Float32Array(L * 3), en = new Float32Array(L * 3), size = new Float32Array(L * 2), full = new Float32Array(L), seed = new Float32Array(L);
  const top = meta.leaves.map(l => l.count).sort((a, b) => a - b)[Math.floor(L * 0.95)] || 1;
  meta.leaves.forEach((l, j) => {
    for (let i = l.start; i < l.start + l.count; i++) for (let a = 0; a < 3; a++) st[j * 3 + a] += aMap[i * 3 + a] / l.count;
    for (let a = 0; a < 3; a++) en[j * 3 + a] = -1 + (l.cell[a] + 0.5) * cell;
    full[j] = Math.min(1, l.count / top); size[j * 2 + 1] = cell * (0.5 + 0.42 * Math.cbrt(full[j])); size[j * 2] = size[j * 2 + 1] * 0.55; seed[j] = (j * 0.61803398875) % 1;
  });
  const cg = new THREE.InstancedBufferGeometry().copy(box); cg.instanceCount = L;
  for (const [k, arr, w] of [['aStart', st, 3], ['aEnd', en, 3], ['aSize', size, 2], ['aFull', full, 1], ['aSeed', seed, 1]]) cg.setAttribute(k, new THREE.InstancedBufferAttribute(arr, w));
  const cubes = new THREE.Mesh(cg, cubeMat()); cubes.frustumCulled = false; root.add(cubes);
  // the skin: each of its cells starts on the nearest leaf cube and moves out to its place
  const m = wrap.cells.length / 4, ws = new Float32Array(m * 3), we = new Float32Array(m * 3), wseed = new Float32Array(m), wsize = new Float32Array(m).fill(cell * 0.97);
  for (let k = 0; k < m; k++) { let best = 0, bd = Infinity;
    for (let a = 0; a < 3; a++) we[k * 3 + a] = -1 + (wrap.cells[k * 4 + a] - wrap.pad + 0.5) * cell;
    for (let j = 0; j < L; j++) { const d = (en[j * 3] - we[k * 3]) ** 2 + (en[j * 3 + 1] - we[k * 3 + 1]) ** 2 + (en[j * 3 + 2] - we[k * 3 + 2]) ** 2; if (d < bd) { bd = d; best = j; } }
    for (let a = 0; a < 3; a++) ws[k * 3 + a] = en[best * 3 + a]; wseed[k] = (k * 0.61803398875) % 1; }
  const sg = new THREE.InstancedBufferGeometry().copy(box); sg.instanceCount = m;
  for (const [k, arr, w] of [['aStart', ws, 3], ['aEnd', we, 3], ['aSize', wsize, 1], ['aSeed', wseed, 1]]) sg.setAttribute(k, new THREE.InstancedBufferAttribute(arr, w));
  const skin = new THREE.Mesh(sg, skinMat()); skin.frustumCulled = false; skin.renderOrder = 2; root.add(skin);
  const frameEdges = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(2, 2, 2)), new THREE.LineBasicMaterial({ color: 0xf6c98b, transparent: true, opacity: 0 })); root.add(frameEdges);

  const el = document.createElement('section'); el.className = 'tile';
  el.innerHTML = `<div class="head"><div><div class="why"></div><div class="name"></div></div><button class="big" type="button" title="Fill the window with this panel">expand</button></div><div class="view"></div><div class="foot"></div>`;
  el.querySelector('.why').textContent = pick.why; el.querySelector('.name').textContent = c.label;
  const camera = new THREE.PerspectiveCamera(32, 1, 0.05, 400);
  const t = { el, view: el.querySelector('.view'), foot: el.querySelector('.foot'), scene, root, camera, points, cubes, skin, ctx, frameEdges, rec, c, g, L, m, wrap, K,
    theta: 0.6 + tiles.length * 0.7, phi: 0.32, outer: 1 + 2 * (wrap.pad + 1) / g, final: Math.cbrt(rec.count / most), drag: null, idle: 0 };
  el.querySelector('.big').onclick = () => { const on = !el.classList.contains('focus'); document.querySelectorAll('.tile.focus').forEach(x => x.classList.remove('focus')); el.classList.toggle('focus', on); document.body.classList.toggle('focused', on); el.querySelector('.big').textContent = on ? 'back to all' : 'expand'; if (on) document.body.style.setProperty('--bar', $('bar').offsetHeight + 'px'); };
  t.view.addEventListener('pointerdown', e => { t.drag = { x: e.clientX, y: e.clientY }; t.view.setPointerCapture(e.pointerId); });
  t.view.addEventListener('pointermove', e => { if (!t.drag) return; t.theta -= (e.clientX - t.drag.x) * 0.008; t.phi = Math.max(-1.3, Math.min(1.3, t.phi + (e.clientY - t.drag.y) * 0.006)); t.drag = { x: e.clientX, y: e.clientY }; t.idle = 0; });
  for (const ev of ['pointerup', 'pointercancel']) t.view.addEventListener(ev, () => { t.drag = null; });
  return t;
}
for (const t of await Promise.all(gallery.picks.map(build))) { tiles.push(t); $('grid').append(t.el); }
$('loading').remove();

// ---- the sequence ---------------------------------------------------------------------------------------------------------
function foot(t) {
  const r = t.rec, pct = v => (v * 100 < 10 ? (v * 100).toFixed(1) : Math.round(v * 100)) + '%', i = Math.min(4, Math.round(s));
  if (i === 0) return `${fmt(r.count)} images. Half of them sit within ${pct(r.core)} of the map’s width, 90% within ${pct(r.spread)}. Shown at ${Math.round(t.K)}× the map’s scale.`;
  if (i === 1) return `${fmt(r.count)} images in their own space. The frame is the cluster’s interior, the room you enter in the prototype.`;
  if (i === 2) return `A ${r.grid}×${r.grid}×${r.grid} grid: ${fmt(r.leaves)} of ${fmt(r.grid ** 3)} cells hold images, in ${r.pieces} separate piece${r.pieces === 1 ? '' : 's'}.`;
  if (i === 3) return `A skin of ${fmt(t.m)} cells around ${fmt(r.leaves)} leaves.`;
  return `${fmt(r.count)} images: ${Math.round(t.final * 100)}% of the width of the largest cluster here.`;
}
function apply() {
  const T = Math.min(1, s), cellsIn = ss(1, 2, s), wrapIn = Math.min(1, Math.max(0, s - 2)), sized = ss(3, 4, s);
  U.uT.value = T; ctxMat.uniforms.uFade.value = 1 - ss(0.15, 0.8, s);
  for (const t of tiles) {
    const showPts = mode !== 'cubes', travel = mode !== 'points';
    t.points.visible = showPts; t.points.material.uniforms.uAlpha.value = 1 - (mode === 'both' ? 0.55 : 0.72) * cellsIn - 0.2 * wrapIn;
    t.cubes.material.uniforms.uMove.value = travel ? T : 1; t.cubes.material.uniforms.uGrow.value = travel ? 1 : cellsIn; t.cubes.visible = travel || cellsIn > 0.001;
    t.cubes.material.uniforms.uDim.value = wrapIn * 0.5;
    t.skin.visible = wrapIn > 0.001; t.skin.material.uniforms.uWrap.value = wrapIn;
    t.frameEdges.material.opacity = 0.35 * ss(0.6, 1, s) * (1 - 0.6 * wrapIn);
    t.root.scale.setScalar(1 + (t.final - 1) * sized);
    t.reach = 1.75 + (t.outer * 1.5 - 1.75) * ss(2, 2.6, s);        // how much the camera must take in
    t.foot.textContent = foot(t);
  }
  const i = Math.min(4, Math.round(s));
  $('caption').textContent = STAGES[i].say; $('scrub').value = s;
  for (const b of $('steps').children) b.setAttribute('aria-checked', Number(b.dataset.i) === i);
}
STAGES.forEach((st, i) => { const b = Object.assign(document.createElement('button'), { type: 'button', className: 'pill', textContent: `${i + 1} · ${st.name}` }); b.setAttribute('role', 'radio'); b.dataset.i = i; b.onclick = () => { target = i; playing = false; sync(); }; $('steps').append(b); });
MODES.forEach(([k, label]) => { const b = Object.assign(document.createElement('button'), { type: 'button', className: 'pill', textContent: label }); b.setAttribute('role', 'radio'); b.dataset.k = k; b.onclick = () => { mode = k; syncMode(); apply(); }; $('modes').append(b); });
const syncMode = () => { for (const b of $('modes').children) b.setAttribute('aria-checked', b.dataset.k === mode); };
const sync = () => $('play').setAttribute('aria-pressed', playing);
let target = null;                                    // a stage the sequence is travelling to after a pill was pressed
$('play').onclick = () => { playing = !playing; target = null; hold = 0; if (playing && s >= 3.999) s = 0; sync(); };
$('scrub').oninput = e => { s = Number(e.target.value); playing = false; target = null; sync(); apply(); };
addEventListener('keydown', e => { const k = ['Digit1', 'Digit2', 'Digit3', 'Digit4', 'Digit5'].indexOf(e.code); if (k >= 0) { target = k; playing = false; sync(); }
  if (e.code === 'Space') { e.preventDefault(); $('play').click(); } if (e.code === 'KeyP') { mode = MODES[(MODES.findIndex(m => m[0] === mode) + 1) % 3][0]; syncMode(); apply(); } });

const clock = new THREE.Clock(), still = matchMedia('(prefers-reduced-motion: reduce)').matches;
function frame() {
  requestAnimationFrame(frame);
  const dt = Math.min(0.05, clock.getDelta());
  if (target !== null) { const d = target - s, v = dt * 1.1; if (Math.abs(d) <= v) { s = target; target = null; } else s += Math.sign(d) * v; apply(); }
  else if (playing) {
    if (hold > 0) { hold -= dt; if (hold <= 0 && s >= 4) { s = 0; hold = 1.2; } }           // pause on each stage; after the last, start over
    else { const next = Math.floor(s + 1e-6) + 1; s += dt * 0.3; if (s >= next) { s = next; hold = s >= 4 ? 4 : 1.6; } }
    apply();
  }
  const w = innerWidth, h = innerHeight; if (canvas.width !== Math.floor(w * renderer.getPixelRatio()) || canvas.height !== Math.floor(h * renderer.getPixelRatio())) renderer.setSize(w, h, false);
  renderer.setScissorTest(false); renderer.clear(); renderer.setScissorTest(true);
  for (const t of tiles) {
    if (document.body.classList.contains('focused') && !t.el.classList.contains('focus')) continue;
    const r = t.view.getBoundingClientRect(); if (r.bottom < 0 || r.top > h || r.width < 2) continue;
    t.idle += dt; if (!t.drag && !still && t.idle > 1.5) t.theta += dt * 0.12;
    const dist = t.reach / Math.tan(THREE.MathUtils.degToRad(16)) / Math.min(1, r.width / r.height);
    t.camera.position.set(Math.sin(t.theta) * Math.cos(t.phi), Math.sin(t.phi), Math.cos(t.theta) * Math.cos(t.phi)).multiplyScalar(dist); t.camera.lookAt(0, 0, 0);
    t.camera.aspect = r.width / r.height; t.camera.updateProjectionMatrix();
    U.uPx.value = r.height * renderer.getPixelRatio() / 420;       // marks keep their size on the panel whatever its pixels
    renderer.setViewport(r.left, h - r.bottom, r.width, r.height); renderer.setScissor(r.left, h - r.bottom, r.width, r.height);
    renderer.render(t.scene, t.camera);
  }
}
syncMode(); sync(); apply(); frame();
window.shapes = { tiles, get s() { return s; }, set s(v) { s = v; playing = false; target = null; sync(); apply(); }, set mode(k) { mode = k; syncMode(); apply(); } };
