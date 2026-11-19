/** How a cluster gets its shape, shown on several clusters side by side (British Library, Leiden over 65,536 centroids).
 *  Every image has two places: where it sits in the original map, and where it sits in its cluster's own interior
 *  (the refined per-cluster layout the prototype flies through). The sequence:
 *    0 on the map   1 each image moves to its interior place   2 the interior grid: one cube per occupied cell (a leaf)
 *    3 the shrinkwrap: the outward squares of the closed skin around the cubes   4 sized so volume follows the image count
 *  Data: the bundle's clusters/<id>.{json,bin} (interior places, leaves), proto-aux/members (map places, build_members.py),
 *  proto-aux/shapes wrap.bin (the skin, build_shapes.py), proto-aux/map/points.i16.bin (a sample of the whole map).
 *  One WebGL canvas behind the page; each panel is a scissored viewport with its own camera. */
import * as THREE from 'three';
import { loadWorld, loadShapes, loadNames, applyNaming, DATA_ROOT, AUX_ROOT } from './world.js';
import { outerFaces, faceQuad, DIRS as FACE_DIRS } from './membrane.js';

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
  { name: 'cells', say: 'The inside is cut into a grid sized so a cell holds about 74 images. Each cell that holds images becomes a cube, bigger and paler when it holds more. These cubes are the leaves you find inside.' },
  { name: 'shrinkwrap', say: 'The shape you see from outside is a skin around those cubes: gaps between pieces are closed, holes filled, two cells of air left, and the surface around that is kept.' },
  { name: 'sized by images', say: 'Each shell is scaled so its volume follows its image count. The panels now share one scale, so a small cluster is drawn small.' },
];
let s = 0, playing = true, hold = 0, wrapStyle = q.get('wrap') === 'balloon' ? 'balloon' : 'tight';
const TIGHT_SAY = 'The shape you see from outside is a membrane lying exactly on those cubes: every face of an occupied cell that looks onto open space.';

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
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap; renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.05;
const INK = new THREE.Color('#ffe9bd'), GOLD = new THREE.Color('#efc98e');

// ---- shared pieces -------------------------------------------------------------------------------------------------------
const ctxGeo = new THREE.BufferGeometry();
{ const p = new Float32Array(context.length); for (let i = 0; i < context.length; i++) p[i] = context[i] / 32767; ctxGeo.setAttribute('position', new THREE.BufferAttribute(p, 3)); }
const U = { uT: { value: 0 }, uPx: { value: 1 } };            // the same clock for every panel
const ctxMat = new THREE.ShaderMaterial({ transparent: true, depthWrite: false, uniforms: { uFade: { value: 1 }, uPx: U.uPx },
  vertexShader: `uniform float uPx; void main(){ vec4 v = modelViewMatrix * vec4(position, 1.); gl_Position = projectionMatrix * v; gl_PointSize = clamp(uPx * 9. / -v.z, 1., 4.); }`,
  fragmentShader: `uniform float uFade; void main(){ if (uFade < .01) discard; gl_FragColor = vec4(.5, .58, .74, .3 * uFade); }` });
// images: small soft discs that add up, so a dense knot glows and a stray image is still a visible dot
const pointMat = () => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, uniforms: { uT: U.uT, uPx: U.uPx, uAlpha: { value: 1 }, uColor: { value: INK } },
  vertexShader: `attribute vec3 aMap, aIn; attribute float aSeed; uniform float uT, uPx;
    void main(){ float t = clamp(uT * 1.45 - aSeed * .45, 0., 1.); t = t * t * (3. - 2. * t);
      vec4 v = modelViewMatrix * vec4(mix(aMap, aIn, t), 1.); gl_Position = projectionMatrix * v; gl_PointSize = clamp(uPx * 22. / -v.z, 2., 10.); }`,
  fragmentShader: `uniform float uAlpha; uniform vec3 uColor;
    void main(){ if (uAlpha < .01) discard; float d = length(gl_PointCoord - .5) * 2.; float a = smoothstep(1., .15, d);
      gl_FragColor = vec4(uColor * a * uAlpha * .5, 1.); }` });
// a cube with rounded edges: a subdivided box whose corners are pulled in onto a sphere of radius r
const cubeGeo = (() => { const r = 0.028, g = new THREE.BoxGeometry(1, 1, 1, 4, 4, 4), p = g.attributes.position, nrm = g.attributes.normal, v = new THREE.Vector3(), c = new THREE.Vector3();
  for (let i = 0; i < p.count; i++) { v.fromBufferAttribute(p, i); c.set(Math.max(-0.5 + r, Math.min(0.5 - r, v.x)), Math.max(-0.5 + r, Math.min(0.5 - r, v.y)), Math.max(-0.5 + r, Math.min(0.5 - r, v.z)));
    const d = v.clone().sub(c); if (d.lengthSq() > 1e-10) { d.normalize(); v.copy(c).addScaledVector(d, r); nrm.setXYZ(i, d.x, d.y, d.z); p.setXYZ(i, v.x, v.y, v.z); } }
  return g; })();
// leaves: matte, slightly warm, lit by one key light that casts shadows, a cool fill and the sky
const cubeMat = new THREE.MeshStandardMaterial({ roughness: 0.62, metalness: 0.0 });
// the skin: frosted glass squares with a brighter rim, lit from the same side as the cubes
const skinMat = () => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, uniforms: { uWrap: { value: 0 }, uSolid: { value: 0 }, uColor: { value: GOLD } },
  vertexShader: `attribute vec3 aStart; uniform float uWrap; varying vec2 vUv; varying vec3 vN, vV; varying float vT;
    // like a balloon: every square appears at once on the face of its nearest cube, then they all swell out together
    void main(){ vT = smoothstep(0., .28, uWrap); float t = smoothstep(.25, 1., uWrap); t = t + sin(t * 3.14159) * .05; vUv = uv; vN = normalMatrix * normal;
      vec4 v = modelViewMatrix * vec4(mix(aStart, position, t), 1.); vV = -v.xyz; gl_Position = projectionMatrix * v; }`,
  fragmentShader: `uniform vec3 uColor; uniform float uSolid; varying vec2 vUv; varying vec3 vN, vV; varying float vT;
    void main(){ if (vT < .01) discard; vec2 e = min(vUv, 1. - vUv); float edge = 1. - smoothstep(.0, .055, min(e.x, e.y));
      vec3 n = normalize(vN); float l = .45 + .55 * abs(dot(n, normalize(vec3(-.4, .75, .52)))); float fres = pow(1. - abs(dot(n, normalize(vV))), 2.);
      float a = (mix(.2, .62, uSolid) + .2 * edge + .22 * fres) * vT;
      gl_FragColor = vec4(uColor * l * (1. + .25 * edge), min(a, .95)); }` });

// the tight shrinkwrap: a light film on the faces of the occupied cells, with the lines of its squares drawn
const tightMat = () => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, uniforms: { uShow: { value: 0 }, uSolid: { value: 0 }, uColor: { value: GOLD } },
  vertexShader: `varying vec2 vUv; varying vec3 vN, vV; void main(){ vUv = uv; vN = normalMatrix * normal; vec4 v = modelViewMatrix * vec4(position, 1.); vV = -v.xyz; gl_Position = projectionMatrix * v; }`,
  fragmentShader: `uniform vec3 uColor; uniform float uShow, uSolid; varying vec2 vUv; varying vec3 vN, vV;
    void main(){ if (uShow < .01) discard; vec2 e = min(vUv, 1. - vUv); float line = 1. - smoothstep(.02, .06, min(e.x, e.y));
      vec3 n = normalize(vN); float l = .6 + .4 * abs(dot(n, normalize(vec3(-.4, .75, .52)))); float fres = pow(1. - abs(dot(n, normalize(vV))), 2.);
      vec3 c = mix(mix(uColor, vec3(1.), .5) * l, uColor * (1. + .3 * l), line);
      gl_FragColor = vec4(c, (mix(mix(.2, .55, uSolid) + .22 * fres, .9, line)) * uShow); }` });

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
  // lights: a warm key from the upper left that casts shadows, a cool fill from the other side, and the sky
  scene.add(new THREE.HemisphereLight(0xcfdcff, 0x2a2118, 0.85));
  const key = new THREE.DirectionalLight(0xfff0d8, 2.9); key.position.set(-3.2, 5.4, 4.2); key.castShadow = true; key.shadow.mapSize.set(1024, 1024);
  const reach0 = (1 + 2 * (wrap.pad + 1) / g) * 1.5; Object.assign(key.shadow.camera, { left: -reach0, right: reach0, top: reach0, bottom: -reach0, near: 0.5, far: 20 }); key.shadow.bias = -0.0006; key.shadow.normalBias = 0.02;
  const fill = new THREE.DirectionalLight(0x8fa8ff, 0.55); fill.position.set(4, 1.5, -3); scene.add(key, fill);
  // one cube per occupied cell of the interior grid (a leaf), bigger and paler with more images
  const L = meta.leaves.length, cell = 2 / g, en = new Float32Array(L * 3), edge = new Float32Array(L), seed = new Float32Array(L);
  const top = meta.leaves.map(l => l.count).sort((a, b) => a - b)[Math.floor(L * 0.95)] || 1;
  const cubes = new THREE.InstancedMesh(cubeGeo, cubeMat, L); cubes.castShadow = cubes.receiveShadow = true; cubes.frustumCulled = false; root.add(cubes);
  const lo = new THREE.Color('#8d7f6a'), hi = new THREE.Color('#fbf1dc'), col = new THREE.Color();
  meta.leaves.forEach((l, j) => {
    for (let a = 0; a < 3; a++) en[j * 3 + a] = -1 + (l.cell[a] + 0.5) * cell;
    const full = Math.min(1, l.count / top); edge[j] = cell * (0.5 + 0.44 * Math.cbrt(full)); seed[j] = (j * 0.61803398875) % 1;
    cubes.setColorAt(j, col.copy(lo).lerp(hi, Math.sqrt(full)));
  });
  const mtx = new THREE.Matrix4(); let grown = -1;
  const grow = v => { if (v === grown) return; grown = v;
    for (let j = 0; j < L; j++) { const q = Math.min(1, Math.max(0, v * 1.5 - seed[j] * 0.5)), e = edge[j] * q * q * (3 - 2 * q); mtx.makeScale(e, e, e).setPosition(en[j * 3], en[j * 3 + 1], en[j * 3 + 2]); cubes.setMatrixAt(j, mtx); }
    cubes.instanceMatrix.needsUpdate = true; };
  grow(0);
  // the skin: the outward faces of the shell cells (those that touch the open space around the shape), as squares.
  // Every square starts on the face of the nearest leaf cube; they all move out to their places together.
  const G = wrap.g, E = G + 2, inShell = new Uint8Array(E * E * E), at = (x, y, z) => (x + 1) + E * ((y + 1) + E * (z + 1));
  const m = wrap.cells.length / 4; for (let k = 0; k < m; k++) inShell[at(wrap.cells[k * 4], wrap.cells[k * 4 + 1], wrap.cells[k * 4 + 2])] = 1;
  const open = new Uint8Array(E * E * E), queue = [0]; open[0] = 1; const DIR = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];
  while (queue.length) { const id = queue.pop(), x = id % E, y = Math.floor(id / E) % E, z = Math.floor(id / E / E);
    for (const [dx, dy, dz] of DIR) { const X = x + dx, Y = y + dy, Z = z + dz; if (X < 0 || Y < 0 || Z < 0 || X >= E || Y >= E || Z >= E) continue; const j = X + E * (Y + E * Z); if (!open[j] && !inShell[j]) { open[j] = 1; queue.push(j); } } }
  const pos = [], start = [], nor = [], uv = [], sd = [], idx = []; let faces = 0;
  for (let k = 0; k < m; k++) {
    const cx = wrap.cells[k * 4], cy = wrap.cells[k * 4 + 1], cz = wrap.cells[k * 4 + 2], ctr = [cx, cy, cz].map(v => -1 + (v - wrap.pad + 0.5) * cell);
    let best = 0, bd = Infinity; for (let j = 0; j < L; j++) { const d = (en[j * 3] - ctr[0]) ** 2 + (en[j * 3 + 1] - ctr[1]) ** 2 + (en[j * 3 + 2] - ctr[2]) ** 2; if (d < bd) { bd = d; best = j; } }
    for (const [dx, dy, dz] of DIR) {
      if (!open[at(cx + dx, cy + dy, cz + dz)]) continue;
      const nrm = [dx, dy, dz], ax = nrm.findIndex(v => v !== 0), u = (ax + 1) % 3, w = (ax + 2) % 3, base = pos.length / 3, r = (faces * 0.61803398875) % 1;
      for (const [a, b] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) { const p = ctr.slice(); p[ax] += nrm[ax] * cell / 2; p[u] += a * cell / 2; p[w] += b * cell / 2;
        pos.push(...p); for (let q = 0; q < 3; q++) start.push(en[best * 3 + q] + (p[q] - ctr[q]) * (edge[best] / cell) * 1.03); nor.push(...nrm); uv.push((a + 1) / 2, (b + 1) / 2); sd.push(r); }
      idx.push(base, base + 1, base + 2, base, base + 2, base + 3); faces++;
    }
  }
  const sg = new THREE.BufferGeometry(); sg.setIndex(idx);
  for (const [k, arr, w] of [['position', pos, 3], ['aStart', start, 3], ['normal', nor, 3], ['uv', uv, 2], ['aSeed', sd, 1]]) sg.setAttribute(k, new THREE.Float32BufferAttribute(arr, w));
  const skin = new THREE.Mesh(sg, skinMat()); skin.frustumCulled = false; skin.renderOrder = 2; root.add(skin);
  // the tight version of the skin: the outward faces of the leaf cells themselves
  const lc = new Uint8Array(L * 3); meta.leaves.forEach((l, j) => lc.set(l.cell, j * 3));
  const tp = [], tn = [], tu = [], ti = [], quads = [0, 1, 2, 3, 4, 5].map(faceQuad); let tfaces = 0;
  for (const [k, d] of outerFaces(lc, 3, g)) { const base = tp.length / 3;
    for (const qd of quads[d]) { tp.push(en[k * 3] + qd[0] * cell, en[k * 3 + 1] + qd[1] * cell, en[k * 3 + 2] + qd[2] * cell); tn.push(...FACE_DIRS[d]); tu.push(qd[3], qd[4]); }
    ti.push(base, base + 1, base + 2, base, base + 2, base + 3); tfaces++; }
  const tg = new THREE.BufferGeometry(); tg.setIndex(ti); for (const [k, arr, w] of [['position', tp, 3], ['normal', tn, 3], ['uv', tu, 2]]) tg.setAttribute(k, new THREE.Float32BufferAttribute(arr, w));
  const tight = new THREE.Mesh(tg, tightMat()); tight.frustumCulled = false; tight.renderOrder = 2; tight.visible = false; root.add(tight);
  // a floor that only shows the shadow, so the shape sits on something
  const floor = new THREE.Mesh(new THREE.CircleGeometry(reach0 * 1.4, 48), new THREE.ShadowMaterial({ opacity: 0.38 })); floor.rotation.x = -Math.PI / 2; floor.position.y = -(1 + 2 * (wrap.pad + 1) / g) - 0.02; floor.receiveShadow = true; root.add(floor);
  const frameEdges = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(2, 2, 2)), new THREE.LineBasicMaterial({ color: 0xf6c98b, transparent: true, opacity: 0, depthWrite: false })); root.add(frameEdges);

  const el = document.createElement('section'); el.className = 'tile';
  el.innerHTML = `<div class="head"><div><div class="why"></div><div class="name"></div></div><button class="big" type="button" title="Fill the window with this panel">expand</button></div><div class="view"></div><div class="foot"></div>`;
  el.querySelector('.why').textContent = pick.why; el.querySelector('.name').textContent = c.label;
  const camera = new THREE.PerspectiveCamera(32, 1, 0.05, 400);
  const t = { el, view: el.querySelector('.view'), foot: el.querySelector('.foot'), scene, root, camera, points, cubes, grow, skin, tight, tfaces, floor, ctx, frameEdges, rec, c, g, L, m, faces, wrap, K,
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
  if (i === 3) return wrapStyle === 'tight' ? `A membrane of ${fmt(t.tfaces)} squares on ${fmt(r.leaves)} leaves.` : `A skin of ${fmt(t.faces)} squares around ${fmt(r.leaves)} leaves.`;
  return `${fmt(r.count)} images: ${Math.round(t.final * 100)}% of the width of the largest cluster here.`;
}
function apply() {
  const T = Math.min(1, s), cellsIn = Math.min(1, Math.max(0, s - 1)), wrapIn = Math.min(1, Math.max(0, s - 2)), sized = ss(3, 4, s);
  U.uT.value = T; ctxMat.uniforms.uFade.value = 1 - ss(0.15, 0.8, s);
  for (const t of tiles) {
    t.points.material.uniforms.uAlpha.value = 1 - 0.8 * cellsIn - 0.2 * wrapIn;
    t.grow(cellsIn); t.cubes.visible = cellsIn > 0.001; t.floor.visible = cellsIn > 0.001;
    const tightOn = wrapStyle === 'tight';
    t.skin.visible = !tightOn && wrapIn > 0.001; t.skin.material.uniforms.uWrap.value = wrapIn; t.skin.material.uniforms.uSolid.value = sized;
    t.tight.visible = tightOn && wrapIn > 0.001; t.tight.material.uniforms.uShow.value = ss(0, 0.8, wrapIn); t.tight.material.uniforms.uSolid.value = sized;
    t.frameEdges.material.opacity = 0.35 * ss(0.6, 1, s) * (1 - 0.6 * wrapIn);
    t.root.scale.setScalar(1 + (t.final - 1) * sized);
    t.reach = 1.75 + (wrapStyle === 'tight' ? 0 : (t.outer * 1.5 - 1.75) * ss(2, 2.6, s));        // how much the camera must take in
    t.foot.textContent = foot(t);
  }
  const i = Math.min(4, Math.round(s));
  $('caption').textContent = i === 3 && wrapStyle === 'tight' ? TIGHT_SAY : STAGES[i].say; $('scrub').value = s;
  for (const b of $('steps').children) { b.setAttribute('aria-checked', Number(b.dataset.i) === i); b.classList.toggle('done', Number(b.dataset.i) < i); }
}
STAGES.forEach((st, i) => { const b = Object.assign(document.createElement('button'), { type: 'button', innerHTML: `<b>${i + 1}</b>${st.name}` }); b.setAttribute('role', 'radio'); b.dataset.i = i; b.onclick = () => { target = i; playing = false; sync(); }; $('steps').append(b); });
const sync = () => $('play').setAttribute('aria-pressed', playing);
const syncWrap = () => { $('wrap').textContent = wrapStyle === 'tight' ? 'wrap: tight' : 'wrap: balloon'; };
$('wrap').onclick = () => { wrapStyle = wrapStyle === 'tight' ? 'balloon' : 'tight'; syncWrap(); apply(); }; syncWrap();
let target = null;                                    // a stage the sequence is travelling to after a pill was pressed
$('play').onclick = () => { playing = !playing; target = null; hold = 0; if (playing && s >= 3.999) s = 0; sync(); };
$('scrub').oninput = e => { s = Number(e.target.value); playing = false; target = null; sync(); apply(); };
addEventListener('keydown', e => { const k = ['Digit1', 'Digit2', 'Digit3', 'Digit4', 'Digit5'].indexOf(e.code); if (k >= 0) { target = k; playing = false; sync(); }
  if (e.code === 'Space') { e.preventDefault(); $('play').click(); } });

const clock = new THREE.Timer(), still = matchMedia('(prefers-reduced-motion: reduce)').matches;
function frame() {
  requestAnimationFrame(frame);
  clock.update(); const dt = Math.min(0.05, clock.getDelta());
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
sync(); apply(); frame();
window.shapes = { tiles, get s() { return s; }, set s(v) { s = v; playing = false; target = null; sync(); apply(); } };
