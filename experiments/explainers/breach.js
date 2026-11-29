/** A cluster from outside and breached, on the eight clusters of the shapes page (British Library, 65K-centroid world).
 *  A place to judge the shrink-wrap displays and the breach before they go into the prototype:
 *    outside   the shrink wrap (build_hull.py) carrying the cluster's 128 pictures (the near strip of build_faces2.py),
 *              at any distance from the cubes (0 tight, 1 one cube, 3 the old balloon) and any opacity
 *    breach    as in the prototype: the wrap swells and ripples where you are heading, tears open with a hot rim so the
 *              inside shows before you pass, and closes behind you
 *    breached  the camera stops just inside the wrap; the leaves (cubes sized by image count, one of
 *              the leaf's pictures on each face) are always drawn at `room` of their real size about the middle, so there is
 *              air between them and the wall however tight the wrap is; from inside the wrap is plain glass
 *  One WebGL canvas behind the page, one scissored viewport per panel (as shapes.js). */
import * as THREE from 'three';
import { loadWorld, loadNames, applyNaming, AUX_ROOT } from 'world3d/world.js';
import { hullOf, growShape, wrapSurface, DIRS } from './membrane.js';
import { createShip } from 'world3d/ship.js';

const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('en-US');
const WORLD = new URLSearchParams(location.hash.slice(1)).get('world') || 'world-v3-voronoi';
const ss = (a, b, x) => { const v = Math.min(1, Math.max(0, (x - a) / (b - a))); return v * v * (3 - 2 * v); };
const get = (path, kind = 'arrayBuffer') => fetch(AUX_ROOT + path).then(r => { if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`); return r[kind](); });
const tex = url => new THREE.TextureLoader().loadAsync(url).then(t => { t.flipY = false; t.colorSpace = THREE.SRGBColorSpace; t.generateMipmaps = true; t.minFilter = THREE.LinearMipmapLinearFilter; t.anisotropy = 4; return t; });

let world, gallery, hullIndex, hullCells, facesInfo;
try {
  world = await loadWorld(WORLD);
  [gallery, hullIndex, hullCells, facesInfo] = await Promise.all([get(`members/${WORLD}/gallery.json`, 'json'), get(`shapes/${WORLD}/hull.json`, 'json'), get(`shapes/${WORLD}/hull.bin`).then(b => new Uint8Array(b)), get(`faces/${WORLD}/faces.json`, 'json'),
    loadNames(world).then(() => applyNaming(world, 'places'), () => {})]);
} catch (err) { $('loading').textContent = `could not load ${WORLD}: ${err.message}`; throw err; }

const canvas = $('c');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(2, devicePixelRatio)); renderer.setClearColor(0x000000, 0);
const K = { dist: 0, distIn: 2, alpha: 0.15, room: 0.5, pics: 1, breach: 0, tear: 'dither', ship: 1 };       // tear: how the picture wrap gives way     // dist: the wrap you see from outside; distIn: the wall once inside          // the shared knobs; breach 0 outside .. 1 inside
let going = 0;                                                               // where breach is heading

// One material for both wraps of a panel. The outer one carries the pictures and is torn away by the breach: a ragged hole
// of radius uOpen grows from uHit (where you pass) with a hot rim until nothing of it is left. The inner one (uPics 0) is
// plain glass with the lines of its squares, and fades in (uShow) as the outer one goes.
const wrapMat = (map, color) => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
  uniforms: { uOpacity: { value: 0.15 }, uPics: { value: 1 }, uShow: { value: 1 }, uMap: { value: map }, uColor: { value: color }, uHit: { value: new THREE.Vector3() }, uOpen: { value: 0 }, uHot: { value: 1 }, uCell: { value: 0.2 }, uDither: { value: 0 } },
  vertexShader: `attribute vec2 aPic; uniform vec3 uHit; varying vec2 vUv, vPic; varying vec3 vN, vV; varying float vD;
    void main(){ vUv = uv; vPic = aPic; vN = normalMatrix * normal; vD = distance(position, uHit); vec4 v = modelViewMatrix * vec4(position, 1.); vV = -v.xyz; gl_Position = projectionMatrix * v; }`,
  fragmentShader: `uniform sampler2D uMap; uniform vec3 uColor; uniform float uOpacity, uPics, uShow, uOpen, uHot, uCell, uDither; varying vec2 vUv, vPic; varying vec3 vN, vV; varying float vD;
    float bayer2(vec2 a){ a = floor(a); return fract(a.x / 2. + a.y * a.y * .75); }
    float bayer4(vec2 a){ return bayer2(.5 * a) * .25 + bayer2(a); }
    void main(){ if (uShow < .01) discard;
      // dither: the wrap thins out in a screen-door pattern as you come up to it, the way a game fades a thing you walk into.
      // uDither is the distance from you inside which it is gone; it is solid again at twice that.
      if (uDither > 0. && smoothstep(uDither, uDither * 2.2, length(vV)) < bayer4(gl_FragCoord.xy / 2.) + .03) discard; float edge = vD + uCell * .22 * sin(vUv.x * 9. + vD * 31.) * sin(vUv.y * 7. - vD * 17.);      // a ragged edge to the tear
      if (edge < uOpen) discard;
      vec2 e = min(vUv, 1. - vUv); float line = 1. - smoothstep(.02, .06, min(e.x, e.y));
      vec3 n = normalize(vN); float l = .62 + .38 * abs(dot(n, normalize(vec3(-.4, .75, .52)))); float fres = pow(1. - abs(dot(n, normalize(vV))), 2.);
      vec3 glass = mix(uColor, vec3(1.), .5) * l, picture = texture2D(uMap, vPic).rgb * (.82 + .18 * l);
      vec3 c = mix(mix(glass, picture, uPics), uColor * (1.05 + .25 * l), line);
      float a = mix(clamp(uOpacity + .2 * fres * uOpacity, 0., 1.), 1., uPics); a = mix(a, clamp(uOpacity * 1.6 + .2, a, 1.), line);
      float rim = uOpen > .001 ? pow(smoothstep(uOpen + uCell * .5, uOpen, edge), 2.) * uHot : 0.;                // the hot rim of the tear: a thin band
      c = mix(c, vec3(1., .6, .24) * 1.5, rim); a = max(a, rim * .95);
      gl_FragColor = vec4(c, a * uShow);
      #include <colorspace_fragment>
    }` });
// a leaf: a cube whose faces each show one of the leaf's pictures (tiles of the interior atlas), lit from the upper left
const leafMat = map => new THREE.ShaderMaterial({ uniforms: { uMap: { value: map }, uPer: { value: 32 } },
  vertexShader: `attribute vec3 aPos; attribute float aEdge, aTile, aTiles, aFull; uniform float uPer; varying vec2 vUv; varying vec3 vN; varying float vFull;
    void main(){ float f = normal.x > .5 ? 0. : normal.x < -.5 ? 1. : normal.y > .5 ? 2. : normal.y < -.5 ? 3. : normal.z > .5 ? 4. : 5.;
      float t = aTile + mod(f, max(1., aTiles)); vec2 ij = vec2(mod(t, uPer), floor(t / uPer));
      vUv = (ij + vec2(uv.x, 1. - uv.y) * .96 + .02) / uPer; vN = normalMatrix * normal; vFull = aFull;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(aPos + position * aEdge, 1.); }`,
  fragmentShader: `uniform sampler2D uMap; varying vec2 vUv; varying vec3 vN; varying float vFull;
    void main(){ float l = .55 + .5 * max(dot(normalize(vN), normalize(vec3(-.4, .75, .52))), 0.);
      gl_FragColor = vec4(texture2D(uMap, vUv).rgb * l * (.85 + .25 * vFull), 1.);
      #include <colorspace_fragment>
    }` });
const frameGeo = new THREE.EdgesGeometry(new THREE.BoxGeometry(2, 2, 2));

const tiles = [];
async function build(pick) {
  const c = world.clusters[pick.index], rec = gallery.clusters[pick.index], h = hullIndex.clusters[pick.index];
  const meta = await fetch(world.base + c.interior.meta).then(r => r.json()), g = meta.grid, cell = 2 / g, per = meta.tilesPerSide, page = per * per;
  const [near, ...pages] = await Promise.all([tex(`${AUX_ROOT}faces/${WORLD}/near/${c.id}.webp`), ...Array.from({ length: meta.atlasPages }, (_, p) => tex(`${world.base}atlas/${c.id}-${p}.webp`))]);
  const scene = new THREE.Scene(), root = new THREE.Group(), camera = new THREE.PerspectiveCamera(32, 1, 0.02, 400); scene.add(root, camera);
  const ship = createShip({ camera, scene }); ship.object.scale.setScalar(0.035); ship.object.position.set(0, -0.085, -0.5);      // the prototype's ship, at this page's scale: a little ahead of and below the eye
  // two wraps in the cluster's unit space (its interior cube is [-1, 1]³), each the closed shape grown by a whole number of
  // cubes, as flat unit squares: `outer` is what you see from outside (pictures), `inner` the wall once you are in (glass)
  const closed = hullOf(hullCells.subarray(h.off * 4, (h.off + h.n) * 4), h.G, h.pad), T = facesInfo.tiles, span = facesInfo.span || 1, tint = new THREE.Color().setHSL((pick.index * 0.61803398875) % 1, 0.62, 0.6);
  const layer = order => { const m = new THREE.Mesh(new THREE.BufferGeometry(), wrapMat(near, tint)); m.frustumCulled = false; m.renderOrder = order; m.material.uniforms.uCell.value = cell; root.add(m); return { mesh: m, now: closed, dist: -1, faces: 0 }; };
  const outer = layer(3), inner = layer(2); inner.mesh.material.uniforms.uPics.value = 0;
  const setDist = (L, d) => {
    d = Math.max(0, Math.min(3, Math.round(d))); if (d === L.dist) return; L.dist = d; L.now = growShape(closed, d);
    const S = wrapSurface(L.now), pos = new Float32Array(S.faces * 12), nor = new Float32Array(S.faces * 12), pic = new Float32Array(S.faces * 8), idx = [];
    for (let f = 0; f < S.faces; f++) { const hsh = (f * 7 + 13) >>> 0, block = hsh % span, tile = (Math.imul(hsh, 2654435761) >>> 8) % (T * T);
      for (let k = 0; k < 4; k++) { const o = f * 12 + k * 3; for (let a = 0; a < 3; a++) { pos[o + a] = S.pos[o + a] / g * 2 - 1; nor[o + a] = DIRS[S.dir[f]][a]; }
        pic[f * 8 + k * 2] = (block + ((tile % T) + 0.02 + S.uv[f * 8 + k * 2] * 0.96) / T) / span; pic[f * 8 + k * 2 + 1] = (Math.floor(tile / T) + 0.02 + S.uv[f * 8 + k * 2 + 1] * 0.96) / T; }
      idx.push(f * 4, f * 4 + 1, f * 4 + 2, f * 4, f * 4 + 2, f * 4 + 3); }
    const wg = new THREE.BufferGeometry(); wg.setIndex(idx);
    for (const [k, arr, w] of [['position', pos, 3], ['normal', nor, 3], ['uv', S.uv, 2], ['aPic', pic, 2]]) wg.setAttribute(k, new THREE.BufferAttribute(arr, w));
    L.mesh.geometry.dispose(); L.mesh.geometry = wg; L.faces = S.faces;
  };
  setDist(outer, K.dist); setDist(inner, K.distIn);
  // the leaves, one mesh per page of the interior atlas, in a group that is drawn smaller once you are inside
  const inside = new THREE.Group(); root.add(inside);
  const top = meta.leaves.map(l => l.count).sort((a, b) => a - b)[Math.floor(meta.leaves.length * 0.95)] || 1, centre = new THREE.Vector3(); let mass = 0;
  for (const l of meta.leaves) { for (let a = 0; a < 3; a++) centre.setComponent(a, centre.getComponent(a) + (-1 + (l.cell[a] + 0.5) * cell) * l.count); mass += l.count; } centre.divideScalar(mass);
  pages.forEach((map, p) => {
    const ls = meta.leaves.filter(l => l.tiles > 0 && Math.floor(l.tile / page) === p), n = ls.length; if (!n) return;
    const aPos = new Float32Array(n * 3), aEdge = new Float32Array(n), aTile = new Float32Array(n), aTiles = new Float32Array(n), aFull = new Float32Array(n);
    ls.forEach((l, j) => { for (let a = 0; a < 3; a++) aPos[j * 3 + a] = -1 + (l.cell[a] + 0.5) * cell - centre.getComponent(a);
      const full = Math.min(1, l.count / top); aFull[j] = full; aEdge[j] = cell * (0.5 + 0.44 * Math.cbrt(full)); aTile[j] = l.tile % page; aTiles[j] = Math.min(l.tiles, 6, page - aTile[j]); });
    const ig = new THREE.InstancedBufferGeometry().copy(new THREE.BoxGeometry(1, 1, 1)); ig.instanceCount = n;
    for (const [k, arr, w] of [['aPos', aPos, 3], ['aEdge', aEdge, 1], ['aTile', aTile, 1], ['aTiles', aTiles, 1], ['aFull', aFull, 1]]) ig.setAttribute(k, new THREE.InstancedBufferAttribute(arr, w));
    const mat = leafMat(map); mat.uniforms.uPer.value = per; const mesh = new THREE.Mesh(ig, mat); mesh.frustumCulled = false; inside.add(mesh);
  });
  inside.position.copy(centre);
  const frame = new THREE.LineSegments(frameGeo, new THREE.LineBasicMaterial({ color: 0xf6c98b, transparent: true, opacity: 0.12, depthWrite: false })); root.add(frame);
  // how far the wall is from the middle along a direction, in unit space: come in from outside until the shape is met
  const solidAt = (p, L) => { const { G, pad, solid } = L.now, x = Math.floor((p.x + 1) / cell + pad), y = Math.floor((p.y + 1) / cell + pad), z = Math.floor((p.z + 1) / cell + pad); return x >= 0 && y >= 0 && z >= 0 && x < G && y < G && z < G && solid[x + G * (y + G * z)]; };
  const probe = new THREE.Vector3(), wallAlong = (dir, L) => { let t = 6; for (; t > 0; t -= cell / 4) if (solidAt(probe.copy(centre).addScaledVector(dir, t), L)) break; return Math.max(0, t) + cell / 4; };      // the OUTERMOST wall on the way in: the middle of a cluster can be empty, so do not march out from it

  const el = document.createElement('section'); el.className = 'tile';
  el.innerHTML = `<div class="head"><div><div class="why"></div><div class="name"></div></div><button class="big" type="button" title="Fill the window with this panel">expand</button></div><div class="view"></div><div class="foot"></div>`;
  el.querySelector('.why').textContent = pick.why; el.querySelector('.name').textContent = c.label;
  const t = { el, view: el.querySelector('.view'), foot: el.querySelector('.foot'), scene, root, camera, ship, outer, inner, inside, frame, rec, h, c, g, cell, centre, wallAlong, setDist, leaves: meta.leaves.length,
    theta: 0.6 + tiles.length * 0.7, phi: 0.3, yaw: 0, pitch: 0, drag: null, idle: 0, reach: 1.9 };
  el.querySelector('.big').onclick = () => { const on = !el.classList.contains('focus'); document.querySelectorAll('.tile.focus').forEach(x => x.classList.remove('focus')); el.classList.toggle('focus', on); document.body.classList.toggle('focused', on); el.querySelector('.big').textContent = on ? 'back to all' : 'expand'; if (on) document.body.style.setProperty('--bar', $('bar').offsetHeight + 'px'); };
  t.view.addEventListener('pointerdown', e => { t.drag = { x: e.clientX, y: e.clientY }; t.view.setPointerCapture(e.pointerId); });
  // outside, dragging turns the cluster. Inside, you stand where you came in and dragging turns your head (yaw, pitch):
  // moving you along the wall instead would bring you nearer and farther as the wall's distance changes.
  t.view.addEventListener('pointermove', e => { if (!t.drag) return; const dx = e.clientX - t.drag.x, dy = e.clientY - t.drag.y; t.drag = { x: e.clientX, y: e.clientY }; t.idle = 0;
    if (K.breach > 0.9) { t.yaw += dx * 0.005; t.pitch = Math.max(-1.2, Math.min(1.2, t.pitch + dy * 0.004)); }
    else { t.theta -= dx * 0.008; t.phi = Math.max(-1.3, Math.min(1.3, t.phi + dy * 0.006)); } });
  for (const ev of ['pointerup', 'pointercancel']) t.view.addEventListener(ev, () => { t.drag = null; });
  return t;
}
for (const t of await Promise.all(gallery.picks.map(build))) { tiles.push(t); $('grid').append(t.el); }
$('loading').remove();

const STAGES = ['outside', 'breached'];
function apply() {
  const b = K.breach;
  for (const t of tiles) {
    t.setDist(t.outer, K.dist); t.setDist(t.inner, K.distIn);
    const uo = t.outer.mesh.material.uniforms, ui = t.inner.mesh.material.uniforms;
    uo.uOpacity.value = K.alpha; uo.uPics.value = K.pics; t.outer.mesh.material.depthWrite = K.pics > 0.5; ui.uOpacity.value = K.alpha; t.frame.material.opacity = 0.12 * (1 - b); t.ship.setVisible(K.ship > 0.5);       // the tear itself follows the camera: see frame()
    const br = t.h.bridges, state = b > 0.5 ? `Inside: ${fmt(t.leaves)} leaves${K.room < 0.99 ? ` drawn at ${Math.round(K.room * 100)}% of their size` : ''}, behind a glass wall ${K.distIn === 0 ? 'on the cubes' : `${K.distIn} cube${K.distIn === 1 ? '' : 's'} off`}.` : `Outside: ${fmt(t.outer.faces)} squares of wrap, each with one of ${facesInfo.tiles * facesInfo.tiles * (facesInfo.span || 1)} pictures.`;
    t.foot.textContent = `${fmt(t.rec.count)} images. ${state}${b <= 0.5 && br ? ` The wrap bridges ${t.h.pieces} separate pieces.` : ''}`;
  }
  const i = b > 0.5 ? 1 : 0;
  $('play').setAttribute('aria-pressed', K.breach !== going); $('scrub').value = b;
  for (const bt of $('steps').children) { bt.setAttribute('aria-checked', Number(bt.dataset.i) === i); bt.classList.toggle('done', Number(bt.dataset.i) < i); }
  $('pics').setAttribute('aria-pressed', K.pics > 0.5); $('ship').setAttribute('aria-pressed', K.ship > 0.5);
  for (const bt of document.querySelectorAll('[data-tear]')) bt.setAttribute('aria-pressed', bt.dataset.tear === K.tear);
  for (const k of ['alpha', 'room']) { $(k).value = K[k]; $(k + '-v').textContent = Number(K[k]).toFixed(2); }
  for (const bt of document.querySelectorAll('[data-dist]')) bt.setAttribute('aria-pressed', Number(bt.dataset.dist) === K.dist);
  for (const bt of document.querySelectorAll('[data-in]')) bt.setAttribute('aria-pressed', Number(bt.dataset.in) === K.distIn);
  $('caption').textContent = i ? 'Inside. The pictures went with the tear; the wall around you is glass. The leaves are cubes sized by how many images they hold, with a few of those images on their faces.'
    : `Outside. The wrap sits ${K.dist === 0 ? 'on the cubes' : K.dist === 1 ? 'one cube off the cubes' : `${K.dist} cubes off the cubes`}${K.pics > 0.5 ? ', each square showing one picture inside a line of the cluster’s colour' : ' as tinted glass, with the leaves visible through it'}. Press play to breach.`;
}
STAGES.forEach((name, i) => { const b = Object.assign(document.createElement('button'), { type: 'button', innerHTML: `<b>${i + 1}</b>${name}` }); b.setAttribute('role', 'radio'); b.dataset.i = i; b.onclick = () => { going = i; apply(); }; $('steps').append(b); });
$('play').onclick = () => { going = K.breach !== going ? K.breach : (K.breach > 0.5 ? 0 : 1); apply(); };       // play: go to the other side; while travelling: stop where you are
$('scrub').oninput = e => { K.breach = going = Number(e.target.value); apply(); };
$('pics').onclick = () => { K.pics = K.pics > 0.5 ? 0 : 1; apply(); };
$('ship').onclick = () => { K.ship = K.ship > 0.5 ? 0 : 1; apply(); };
for (const bt of document.querySelectorAll('[data-tear]')) bt.onclick = () => { K.tear = bt.dataset.tear; apply(); };
for (const k of ['alpha', 'room']) $(k).oninput = e => { K[k] = Number(e.target.value); apply(); };
for (const bt of document.querySelectorAll('[data-dist]')) bt.onclick = () => { K.dist = Number(bt.dataset.dist); apply(); };
for (const bt of document.querySelectorAll('[data-in]')) bt.onclick = () => { K.distIn = Number(bt.dataset.in); apply(); };
addEventListener('keydown', e => { if (e.code === 'Space') { e.preventDefault(); $('play').click(); } if (e.code === 'Digit1') { going = 0; apply(); } if (e.code === 'Digit2') { going = 1; apply(); } });

const clock = new THREE.Timer(), still = matchMedia('(prefers-reduced-motion: reduce)').matches, dir = new THREE.Vector3(), UP = new THREE.Vector3(0, 1, 0);
function frame() {
  requestAnimationFrame(frame);
  clock.update(); const dt = Math.min(0.05, clock.getDelta());
  if (K.breach !== going) { K.breach = going > K.breach ? Math.min(going, K.breach + dt / 2.4) : Math.max(going, K.breach - dt / 1.6); apply(); }
  const w = innerWidth, h = innerHeight; if (canvas.width !== Math.floor(w * renderer.getPixelRatio()) || canvas.height !== Math.floor(h * renderer.getPixelRatio())) renderer.setSize(w, h, false);
  renderer.setScissorTest(false); renderer.clear(); renderer.setScissorTest(true);
  const b = K.breach;
  for (const t of tiles) {
    if (document.body.classList.contains('focused') && !t.el.classList.contains('focus')) continue;
    const r = t.view.getBoundingClientRect(); if (r.bottom < 0 || r.top > h || r.width < 2) continue;
    t.idle += dt; if (!t.drag && !still && t.idle > 1.5) { if (b < 0.02) t.theta += dt * 0.12; else if (b > 0.98) t.yaw += dt * 0.05; }       // still while breaching, so the tear stays in front of you
    if (b < 0.9) { t.yaw *= Math.max(0, 1 - dt * 6); t.pitch *= Math.max(0, 1 - dt * 6); }                   // on the way out, face the way you came in again
    dir.set(Math.sin(t.theta) * Math.cos(t.phi), Math.sin(t.phi), Math.cos(t.theta) * Math.cos(t.phi));
    // One steady move from far enough to take the wrap in, to just within the inner wall. The tear follows the camera, not
    // the clock: it starts a set distance before where you will stop, is wide enough to pass half way there, and goes on
    // growing until none of the picture wrap is left as you arrive. So the hole is opening as you go through it.
    const reach = (1.9 + K.dist * t.cell * 1.6) / Math.tan(THREE.MathUtils.degToRad(16)) / Math.min(1, r.width / r.height), wall = t.wallAlong(dir, t.outer), wallIn = t.wallAlong(dir, t.inner);
    const rIn = Math.max(0.05, wallIn - t.cell * 1.0);                // one cube past the inner wall, as in the prototype
    const rCam = reach + (rIn - reach) * ss(0, 1, b), d = rCam - wall, pass = Math.max(t.cell * 2.4, 0.45);
    t.camera.position.copy(t.centre).addScaledVector(dir, rCam); t.camera.lookAt(t.centre);
    if (t.yaw || t.pitch) { t.camera.rotateOnWorldAxis(UP, -t.yaw); t.camera.rotateX(-t.pitch); }
    // how far through the breach you are: 0 when the tear starts (`lead` before where you stop), 1 where you stop. With a tight wrap
    // and a roomier wall you stop short of the old surface, so the tear has to finish on the way: wide enough to pass by
    // 0.55, then on across the whole picture wrap by the time you arrive.
    // (measured back from where you stop, in the cluster's own cubes, so a cluster of few large cubes tears as early as one of many small ones)
    const dEnd = rIn - wall, lead = Math.max(1.3, t.cell * 4.5), p = Math.min(1, Math.max(0, (dEnd + lead - d) / lead)), all = 3.6 + K.dist * t.cell * 3.5;
    const uo = t.outer.mesh.material.uniforms, open = p < 0.55 ? pass * Math.pow(p / 0.55, 1.3) : pass + (all - pass) * Math.pow((p - 0.55) / 0.45, 1.5);
    uo.uHit.value.copy(t.centre).addScaledVector(dir, wall);
    if (K.tear === 'dither') {                             // no hole: the wrap thins out around you, starting just ahead of the ship and spreading to all of it
      uo.uOpen.value = 0; uo.uDither.value = p <= 0 ? 0 : t.cell * 1.2 + (all * 1.6) * Math.pow(p, 2.2);
    } else { uo.uDither.value = 0; uo.uOpen.value = open; uo.uHot.value = 1 - ss(0.7, 0.95, p); }
    t.ship.update(dt, clock.getElapsed());
    t.outer.mesh.visible = p < 0.995; t.inner.mesh.material.uniforms.uShow.value = ss(0, 0.6, p); t.inner.mesh.visible = p > 0;
    t.inside.scale.setScalar(K.room);                  // the leaves are their inside size all along: nothing shrinks away from the wall as you come in
    t.camera.fov = 32 + 38 * ss(0.3, 1, p); t.camera.aspect = r.width / r.height; t.camera.updateProjectionMatrix();
    renderer.setViewport(r.left, h - r.bottom, r.width, r.height); renderer.setScissor(r.left, h - r.bottom, r.width, r.height);
    renderer.render(t.scene, t.camera);
  }
}
apply(); frame();
window.breachLab = { tiles, K, set(k, v) { K[k] = v; if (k === 'breach') going = v; apply(); }, go(v) { going = v; apply(); } };
