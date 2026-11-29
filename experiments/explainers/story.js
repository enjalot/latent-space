/** The cluster world told as one animated sequence on the British Library images (Leiden over 65,536 centroids, refined interiors):
 *    1 the map as the game's fine grid          2 each cube coloured by its cluster
 *    3 the cubes fly into their cluster's shape  4 each cluster shrink-wrapped       5 spaced apart       6 pictures on the wrap
 *  One set of cubes from start to end (`cubes`): a cube per cell of every cluster's shape. Each starts in the map cell most
 *  of its images come from (several cubes can start in one dense cell) and flies to its own cell of the cluster; nothing
 *  is swapped or resized on the way except its own size, which goes straight from the map cell's to the cluster cell's.
 *  The shrink wrap (`wrapper`) is one surface per cluster around all its cubes, pieces bridged (build_hull.py); how far it
 *  sits from the cubes and how solid it looks are sliders. Per-cluster offsets stream via a 1-row Float DataTexture (`uOffsets`)
 *  so switching spacing methods (legacy / jacobi / shape-SAT / PRISM / cartogram) or tweaking gap/expand morphs smoothly in place. */
import * as THREE from 'three';
import { createStage } from 'shared/stage.js';
import { createFlyControls } from 'shared/fly-controls.js';
import { loadWorld, loadTopAtlas, loadHulls, loadShapes, loadFaceAtlas, loadMapGrid, AUX_ROOT } from 'world3d/world.js';
import { createTop } from 'world3d/top.js';
import { SCHEMA } from 'world3d/knobs.js';
import { hullOf, growShape, wrapSurface, DIRS } from './membrane.js';
import { spaceItems } from 'world3d/spacing.js';

const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('en-US');
const hash0 = new URLSearchParams(location.hash.slice(1));
const WORLD = hash0.get('world') || 'world-v2-cleiden65k';
const DURATION = { 2: 3.6, 3: 3.4 };             // seconds for the change INTO a stage (default 2.2); the flight of the cells is slower
const MODE_NAMES = { legacy: 'legacy spheres', jacobi: 'scale-first Jacobi', shape: 'shape-SAT', prism: 'PRISM 3D', cartogram: 'cartogram' };
const MODES = Object.keys(MODE_NAMES);

const spaceCfg = {
  mode: MODES.includes(hash0.get('spacer')) ? hash0.get('spacer') : 'shape',
  start: hash0.get('start') === 'packed' ? 'packed' : 'spaced',
  gap: Math.min(2.5, Math.max(0.6, Number(hash0.get('gap') ?? 1.3) || 1.3)),
  expand: Math.min(1.8, Math.max(0.5, Number(hash0.get('expand') ?? 1.0) || 1.0)),
};
let lastMetrics = null;

const STAGES = [
  { name: 'the map', move: 0, tint: 0, loose: 0, shell: 0, paint: 1, layout: 'map', say: (n, k, m) => `Every image where it sits in the original map: ${fmt(n)} images in the ${fmt(m)} occupied cells of the game's fine grid. A bigger, brighter cell holds more images.` },
  { name: 'coloured by cluster', move: 0, tint: 1, loose: 0, shell: 0, paint: 1, layout: 'map', say: (n, k) => `Each cube takes the colour of the cluster most of its images belong to. There are ${k} clusters; neighbours in the map are often, not always, the same cluster.` },
  { name: 'cells become clusters', move: 1, tint: 1, loose: 1, shell: 0, paint: 1, layout: 'map', say: () => 'The same cubes fly to where their images sit inside their cluster. A dense cell of the map holds many cubes, which come apart as they leave. A cluster is drawn at its densest spot in the map.' },
  { name: 'shrinkwrapped', move: 1, tint: 1, loose: 0, shell: 1, paint: 1, layout: 'map', say: () => 'Each cluster shrink-wrapped: one surface pulled around all its cubes, bridging its separate pieces. The sliders set how far it sits from the cubes and how solid it is.' },
  { name: 'spaced apart', move: 1, tint: 1, loose: 0, shell: 1, paint: 1, layout: 'spaced', say: () => {
    const sp = lastMetrics, fromWord = spaceCfg.start === 'packed' ? 'offline packed places' : 'map places';
    return sp ? `Spaced apart with ${MODE_NAMES[sp.mode]} from ${fromWord}: ${Math.round(sp.nn5 * 100)}% of 5-NN kept, distance ρ ${sp.rho.toFixed(3)}, mean shift ${sp.disp.toFixed(2)}R (${sp.scale.toFixed(2)}× scale).`
      : 'Pushed apart from their map places until none touch.';
  } },
  { name: 'pictures', move: 1, tint: 1, loose: 0, shell: 1, paint: 0, layout: 'spaced', say: () => 'The pictures fade in on the wrap: every square shows one image from its cluster, inside lines of the cluster’s colour.' },
];

const base = {}; for (const it of SCHEMA) if (it.key) base[it.key] = it.def;
Object.assign(base, { world: WORLD, lines: false, glow: 0, surface: 'atlas', look: 'mosaic', sizing: 'population', palette: 'many', points: 'off', grid: false });

const canvas = $('c');
const stage = createStage({ canvas, night: { background: '#080c14', fog: '#0b1019' } });
const { camera, worldRoot, scene } = stage;
camera.near = 1; camera.far = 60000; camera.updateProjectionMatrix();
scene.fog.near = base.spread * 2.5; scene.fog.far = base.spread * 14;

let world, atlas, faceAtlas, grid, source, dest, hullIndex, hullCells;
try {
  world = await loadWorld(WORLD); atlas = await loadTopAtlas(world);
  await Promise.all([loadHulls(world), loadShapes(world)]); const get = (path, kind = 'arrayBuffer') => fetch(AUX_ROOT + path).then(r => { if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`); return r[kind](); });
  [faceAtlas, grid, source, dest, hullIndex, hullCells] = await Promise.all([loadFaceAtlas(world), loadMapGrid(world), get(`map/${WORLD}/voxel-source.u16.bin`).then(b => new Uint16Array(b)), get(`map/${WORLD}/grid-dest.u8.bin`).then(b => new Uint8Array(b)),
    get(`shapes/${WORLD}/hull.json`, 'json'), get(`shapes/${WORLD}/hull.bin`).then(b => new Uint8Array(b))]);
} catch (err) { $('loading').textContent = `could not load ${WORLD}: ${err.message}`; throw err; }

// one clearly different colour per cluster: hues stepped by the golden angle, three lightness bands
world.clusters.forEach((c, i) => { c.linear = new THREE.Color().setHSL((i * 0.61803398875) % 1, 0.62, [0.5, 0.64, 0.4][i % 3]).toArray(); });

const make = over => createTop({ world, atlas, faceAtlas, state: { ...base, ...over }, onError: (what, err) => console.warn(what, err.message) });
const loose = make({ shape: 'voxels', layout: 'map' });
const shell = make({ shape: 'wrap', layout: 'map' });
const n = shell.solidItems.length;
const grab = t => { const a = new Float32Array(n * 3); t.solidItems.forEach((it, i) => a.set(it.position, i * 3)); return a; };
const places = { map: grab(shell), spaced: new Float32Array(n * 3) };
const mapStart = shell.solidItems.map(it => it.position.slice());
const packedStart = shell.solidItems.map(it => [it.cluster.pos[0] * base.spread, it.cluster.pos[1] * base.spread, it.cluster.pos[2] * base.spread]);
const reach = shell.solidItems.map(it => it.bound ?? it.reach);
// `loose` and `shell` are kept only for their layouts and for picking a cluster under the pointer; they are never drawn

// where to stand to take in a layout: its centre of mass and the distance that holds 95% of it
function frameOf(pos) {
  const c = new THREE.Vector3(); let w = 0;
  shell.solidItems.forEach((it, i) => { c.x += pos[i * 3] * it.count; c.y += pos[i * 3 + 1] * it.count; c.z += pos[i * 3 + 2] * it.count; w += it.count; }); c.divideScalar(w);
  const far = reach.map((r, i) => Math.hypot(pos[i * 3] - c.x, pos[i * 3 + 1] - c.y, pos[i * 3 + 2] - c.z) + r).sort((a, b) => a - b);
  return { centre: c, extent: far[Math.floor(far.length * 0.95)] };
}
const frames = { map: frameOf(places.map), spaced: null };

function computeSpaced() {
  const src = spaceCfg.start === 'packed' ? packedStart : mapStart;
  const list = shell.solidItems.map((it, i) => ({
    position: src[i].slice(), size: it.size, baseRadius: it.baseRadius, reach: it.reach, bound: it.bound, vox: it.vox, hull: it.hull, cluster: it.cluster,
  }));
  lastMetrics = spaceItems(list, { mode: spaceCfg.mode, gap: spaceCfg.gap, expand: spaceCfg.expand, mapHome: mapStart });
  for (let i = 0; i < n; i++) places.spaced.set(list[i].position, i * 3);
  frames.spaced = frameOf(places.spaced);
  const maxExt = Math.max(frames.map.extent, frames.spaced.extent);
  scene.fog.near = Math.max(base.spread * 2.5, maxExt * 1.4);
  scene.fog.far = Math.max(base.spread * 14, maxExt * 6.5);
  return lastMetrics;
}
computeSpaced();

// per-cluster animated offset texture (cur.pos - places.map): shared by cubes and wrapper for zero-rebuild morphing
const offsetData = new Float32Array(n * 4);
const offsetTex = new THREE.DataTexture(offsetData, n, 1, THREE.RGBAFormat, THREE.FloatType);
offsetTex.minFilter = THREE.NearestFilter; offsetTex.magFilter = THREE.NearestFilter; offsetTex.generateMipmaps = false; offsetTex.needsUpdate = true;

// ---- the cubes ---------------------------------------------------------------------------------------------------------
const S0 = base.spread, CELL = 2 / 160 * S0;
let topCount = 1; for (let i = 0; i < grid.m; i++) topCount = Math.max(topCount, grid.count[i]);
const mapPlace = (i, a) => ((grid.xyz[i * 3 + a] + 0.5) / 160 * 2 - 1) * S0, fullOf = v => Math.log(1 + grid.count[v]) / Math.log(1 + topCount);
scene.add(new THREE.HemisphereLight(0xdfe6ff, 0x1c1814, 1.15));
{ const key = new THREE.DirectionalLight(0xfff1dc, 2.4); key.position.set(-0.45, 0.75, 0.35); const fill = new THREE.DirectionalLight(0x8fa8ff, 0.5); fill.position.set(0.6, 0.1, -0.7); scene.add(key, fill); }
const U = { uMove: { value: 0 }, uTint: { value: 0 }, uOffsets: { value: offsetTex }, uCount: { value: n } };
const cubes = (() => {
  let total = 0; world.shapes.forEach(sh => { total += sh.cells.length / 4; });
  const fed = new Uint8Array(grid.m); for (let k = 0; k < total; k++) fed[source[k]] = 1;
  let orphans = 0; for (let v = 0; v < grid.m; v++) if (!fed[v] && grid.label[v] < n && dest[v * 3] !== 255) orphans++;
  const m = total + orphans, start = new Float32Array(m * 3), end = new Float32Array(m * 3), size = new Float32Array(m * 2), color = new Float32Array(m * 3), clusterId = new Float32Array(m), full = new Float32Array(m), seed = new Float32Array(m);
  const stacked = new Uint16Array(grid.m);
  const put = (k, v, c, cell3, first, endScale) => {
    const it = loose.solidItems[c], g = it.vox.g, edge = 2 * it.size / g, rank = first ? 0 : 1 + stacked[v]++;
    for (let a = 0; a < 3; a++) { start[k * 3 + a] = mapPlace(v, a); end[k * 3 + a] = places.map[c * 3 + a] + ((cell3[a] + 0.5) / g * 2 - 1) * it.size; }
    clusterId[k] = c; full[k] = fullOf(v); size[k * 2] = CELL * (0.45 + 0.5 * full[k]) * Math.max(0.5, 1 - rank * 0.03); size[k * 2 + 1] = edge * endScale; color.set(it.color, k * 3); seed[k] = (k * 0.61803398875) % 1;
  };
  for (const pass of [0, 1]) { let k = 0; const firstDone = pass ? null : new Uint8Array(grid.m);
    world.shapes.forEach((sh, c) => { for (let j = 0; j < sh.cells.length; j += 4, k++) { const v = source[k], major = grid.label[v] === c;
      if (pass === 0 && major && !firstDone[v]) { firstDone[v] = 1; put(k, v, c, sh.cells.subarray(j, j + 3), true, 0.985); size[k * 2] = -size[k * 2]; }
      else if (pass === 1 && size[k * 2] >= 0) put(k, v, c, sh.cells.subarray(j, j + 3), false, 0.985); } }); }
  for (let k = 0; k < total; k++) size[k * 2] = Math.abs(size[k * 2]);
  { let k = total; for (let v = 0; v < grid.m; v++) if (!fed[v] && grid.label[v] < n && dest[v * 3] !== 255) put(k++, v, grid.label[v], dest.subarray(v * 3, v * 3 + 3), true, 0.6); }
  // a cube with slightly rounded edges
  const r = 0.035, box = new THREE.BoxGeometry(1, 1, 1, 2, 2, 2), p = box.attributes.position, nr = box.attributes.normal, a = new THREE.Vector3(), b = new THREE.Vector3();
  for (let i = 0; i < p.count; i++) { a.fromBufferAttribute(p, i); b.set(Math.max(-0.5 + r, Math.min(0.5 - r, a.x)), Math.max(-0.5 + r, Math.min(0.5 - r, a.y)), Math.max(-0.5 + r, Math.min(0.5 - r, a.z)));
    const d = a.clone().sub(b); if (d.lengthSq() > 1e-10) { d.normalize(); a.copy(b).addScaledVector(d, r); nr.setXYZ(i, d.x, d.y, d.z); p.setXYZ(i, a.x, a.y, a.z); } }
  const g = new THREE.InstancedBufferGeometry().copy(box); g.instanceCount = m;
  for (const [name, arr, w] of [['aStart', start, 3], ['aEnd', end, 3], ['aSize', size, 2], ['aColor', color, 3], ['aCluster', clusterId, 1], ['aFull', full, 1], ['aSeed', seed, 1]]) g.setAttribute(name, new THREE.InstancedBufferAttribute(arr, w));
  const mat = new THREE.MeshStandardMaterial({ roughness: 0.62, metalness: 0 });
  mat.onBeforeCompile = sh => {
    Object.assign(sh.uniforms, U);
    sh.vertexShader = 'attribute vec3 aStart, aEnd, aColor; attribute vec2 aSize; attribute float aCluster, aFull, aSeed; uniform float uMove, uTint, uCount; uniform sampler2D uOffsets; varying vec3 vCube;\n' + sh.vertexShader.replace('#include <begin_vertex>',
      `float tt = clamp(uMove * 1.5 - aSeed * .5, 0., 1.); tt = tt * tt * (3. - 2. * tt);
       vec3 pp = mix(aStart, aEnd, tt); pp += normalize(aEnd - aStart + vec3(1e-4)).yzx * sin(tt * 3.14159) * .12 * distance(aStart, aEnd);
       vec3 cOff = texture2D(uOffsets, vec2((aCluster + .5) / uCount, .5)).xyz;
       vec3 transformed = position * mix(aSize.x, aSize.y, tt) + pp + cOff;
       vCube = mix(vec3(.72, .7, .66) * (.25 + .75 * aFull), aColor, uTint);`);
    sh.fragmentShader = 'varying vec3 vCube;\n' + sh.fragmentShader.replace('vec4 diffuseColor = vec4( diffuse, opacity );', 'vec4 diffuseColor = vec4( vCube, opacity );');
  };
  const mesh = new THREE.Mesh(g, mat); mesh.frustumCulled = false; worldRoot.add(mesh);
  return { mesh, m, total, orphans };
})();

// ---- the shrink wrap ------------------------------------------------------------------------------------------------------
const wrapper = (() => {
  const uniforms = { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), uShow: { value: 0 }, uPics: { value: 0 }, uOpacity: { value: 0.15 }, uMap: { value: faceAtlas.texture }, uOffsets: { value: offsetTex }, uCount: { value: n } };
  const mat = new THREE.ShaderMaterial({ uniforms, fog: true, transparent: true, depthWrite: false, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
    vertexShader: /* glsl */`attribute vec3 aColor; attribute vec2 aPic; attribute float aCluster; uniform sampler2D uOffsets; uniform float uCount; varying vec2 vUv, vPic; varying vec3 vN, vV, vColor; varying float vViewZ;
      void main(){ vUv = uv; vPic = aPic; vN = normalMatrix * normal; vColor = aColor;
        vec3 cOff = texture2D(uOffsets, vec2((aCluster + .5) / uCount, .5)).xyz;
        vec4 v = modelViewMatrix * vec4(position + cOff, 1.); vV = -v.xyz; vViewZ = -v.z; gl_Position = projectionMatrix * v; }`,
    fragmentShader: /* glsl */`uniform vec3 fogColor; uniform float fogNear, fogFar, uShow, uPics, uOpacity; uniform sampler2D uMap; varying vec2 vUv, vPic; varying vec3 vN, vV, vColor; varying float vViewZ;
      void main(){ if (uShow < .01) discard; vec2 e = min(vUv, 1. - vUv); float line = 1. - smoothstep(.02, .06, min(e.x, e.y));
        vec3 n = normalize(vN); float l = .62 + .38 * abs(dot(n, normalize(vec3(-.45, .75, .35)))); float fres = pow(1. - abs(dot(n, normalize(vV))), 2.);
        vec3 glass = mix(vColor, vec3(1.), .5) * l;
        vec3 picture = texture2D(uMap, vPic).rgb * (.8 + .2 * l);
        vec3 c = mix(mix(glass, picture, uPics), vColor * (1.05 + .25 * l), line);
        float a = mix(clamp(uOpacity + .2 * fres * uOpacity, 0., 1.), 1., uPics); a = mix(a, clamp(uOpacity * 1.6 + .2, a, 1.), line);
        gl_FragColor = vec4(mix(c, fogColor, smoothstep(fogNear, fogFar, vViewZ)), a * uShow);
        #include <colorspace_fragment>
      }` });
  const mesh = new THREE.Mesh(new THREE.BufferGeometry(), mat); mesh.frustumCulled = false; mesh.renderOrder = 3; mesh.visible = false; worldRoot.add(mesh);
  const F = world.faces, bu = F.cellPx / F.width, bv = F.cellPx / F.height, span = F.span > 1 ? F.span : 1, T = F.tiles;
  const closed = hullIndex.clusters.map(h => hullOf(hullCells.subarray(h.off * 4, (h.off + h.n) * 4), h.G, h.pad));
  const api = { mesh, mat, uniforms, faces: 0, dist: -1,
    setDist(d) {
      d = Math.max(0, Math.min(3, Math.round(d))); if (d === api.dist) return; api.dist = d;
      const pos = [], nor = [], uv = [], pic = [], col = [], cid = [], idx = []; let faces = 0;
      hullIndex.clusters.forEach((h, c) => {
        const it = loose.solidItems[c]; if (!it) return;
        const S = wrapSurface(growShape(closed[c], d)), g = h.g;
        for (let f = 0; f < S.faces; f++) {
          const base = pos.length / 3, hsh = (f * 7 + c * 31) >>> 0, block = c * span + (hsh % span), tile = (Math.imul(hsh, 2654435761) >>> 8) % (T * T), x0 = (block % F.cols) * bu + (tile % T) * bu / T, y0 = Math.floor(block / F.cols) * bv + Math.floor(tile / T) * bv / T;
          for (let k = 0; k < 4; k++) { const o = f * 12 + k * 3, u = S.uv[f * 8 + k * 2], v = S.uv[f * 8 + k * 2 + 1];
            for (let a = 0; a < 3; a++) pos.push(places.map[c * 3 + a] + (S.pos[o + a] / g * 2 - 1) * it.size);
            nor.push(...DIRS[S.dir[f]]); uv.push(u, v); pic.push(x0 + (0.02 + u * 0.96) * bu / T, y0 + (0.02 + v * 0.96) * bv / T); col.push(...it.color); cid.push(c); }
          idx.push(base, base + 1, base + 2, base, base + 2, base + 3); faces++;
        }
      });
      const g = new THREE.BufferGeometry(); g.setIndex(idx);
      for (const [k, arr, w] of [['position', pos, 3], ['normal', nor, 3], ['uv', uv, 2], ['aPic', pic, 2], ['aColor', col, 3], ['aCluster', cid, 1]]) g.setAttribute(k, new THREE.Float32BufferAttribute(arr, w));
      mesh.geometry.dispose(); mesh.geometry = g; api.faces = faces;
    } };
  api.setDist(0);
  return api;
})();

const KEYS = ['move', 'tint', 'loose', 'shell', 'paint'];
const cur = { move: 0, tint: 0, loose: 0, shell: 0, paint: 1, pos: places.map.slice() };
let from = null, to = null, t = 1, index = 0, duration = 2.2, pictures = null;
const ss = (a, b, x) => { const v = Math.min(1, Math.max(0, (x - a) / (b - a))); return v * v * (3 - 2 * v); };
function apply() {
  const paint = pictures === null ? cur.paint : pictures ? 0 : 1, pics = (1 - paint) * ss(0.9, 1, cur.shell);
  U.uMove.value = cur.move; U.uTint.value = cur.tint;
  wrapper.uniforms.uShow.value = ss(0, 0.9, cur.shell); wrapper.uniforms.uPics.value = pics;
  wrapper.mat.depthWrite = pics > 0.5 || wrapper.uniforms.uOpacity.value > 0.97; wrapper.mesh.visible = cur.shell > 0.002;
  for (let i = 0; i < n; i++) {
    offsetData[i * 4] = cur.pos[i * 3] - places.map[i * 3];
    offsetData[i * 4 + 1] = cur.pos[i * 3 + 1] - places.map[i * 3 + 1];
    offsetData[i * 4 + 2] = cur.pos[i * 3 + 2] - places.map[i * 3 + 2];
  }
  offsetTex.needsUpdate = true;
}
function settle() {
  for (const top of [loose, shell]) top.solidItems.forEach((it, i) => { it.position[0] = cur.pos[i * 3]; it.position[1] = cur.pos[i * 3 + 1]; it.position[2] = cur.pos[i * 3 + 2]; });
}
function syncKnobFocus() {
  $('k-wrap')?.classList.toggle('dim', index < 3);
  $('k-space')?.classList.toggle('dim', index < 4);
  $('space-expand-row')?.classList.toggle('off', spaceCfg.mode === 'legacy');
}
function syncHash() {
  const q = new URLSearchParams();
  if (WORLD !== 'world-v2-cleiden65k') q.set('world', WORLD);
  if (wrapper.dist !== 0) q.set('wrap-dist', String(wrapper.dist));
  if (Math.abs(wrapper.uniforms.uOpacity.value - 0.15) > 1e-3) q.set('wrap-alpha', wrapper.uniforms.uOpacity.value.toFixed(2));
  if (spaceCfg.mode !== 'shape') q.set('spacer', spaceCfg.mode);
  if (spaceCfg.start !== 'spaced') q.set('start', spaceCfg.start);
  if (Math.abs(spaceCfg.gap - 1.3) > 1e-3) q.set('gap', spaceCfg.gap.toFixed(2));
  if (Math.abs(spaceCfg.expand - 1.0) > 1e-3) q.set('expand', spaceCfg.expand.toFixed(2));
  const h = q.toString();
  history.replaceState(null, '', h ? '#' + h : location.pathname + location.search);
  // keep "full prototype" button synced to the spacing choices the viewer liked here
  const pq = new URLSearchParams();
  if (WORLD !== 'world-v2-cleiden65k') pq.set('world', WORLD);
  pq.set('layout', spaceCfg.start); pq.set('spacer', spaceCfg.mode);
  if (Math.abs(spaceCfg.gap - 1.3) > 1e-3) pq.set('gap', spaceCfg.gap.toFixed(2));
  if (Math.abs(spaceCfg.expand - 1.0) > 1e-3) pq.set('expand', spaceCfg.expand.toFixed(2));
  $('proto-link').href = `${$('proto-link').getAttribute('href').split('#')[0]}#${pq.toString()}`;
}
function syncMetricsUI() {
  const sp = lastMetrics;
  if (sp) $('space-metrics').textContent = `5-NN ${Math.round(sp.nn5 * 100)}% · ρ ${sp.rho.toFixed(3)} · shift ${sp.disp.toFixed(2)}R · ${sp.scale.toFixed(2)}×`;
  $('caption').textContent = STAGES[index].say(world.top.n, n, grid.m);
  syncKnobFocus();
  syncHash();
}
function go(i, instant = false) {
  index = Math.max(0, Math.min(STAGES.length - 1, i)); const s = STAGES[index];
  from = { ...Object.fromEntries(KEYS.map(k => [k, cur[k]])), pos: cur.pos.slice() };
  to = { ...Object.fromEntries(KEYS.map(k => [k, s[k]])), pos: places[s.layout].slice() };
  t = instant ? 1 : 0; duration = DURATION[index] ?? 2.2; pictures = null; syncPictures();
  $('caption').textContent = s.say(world.top.n, n, grid.m);
  for (const b of $('steps').children) b.setAttribute('aria-checked', Number(b.dataset.i) === index);
  syncKnobFocus();
  if (instant) step(0);
}
function morphSpaced(dur = 1.1) {
  computeSpaced();
  syncMetricsUI();
  if (STAGES[index].layout === 'spaced') {
    from = { ...Object.fromEntries(KEYS.map(k => [k, cur[k]])), pos: cur.pos.slice() };
    to = { ...Object.fromEntries(KEYS.map(k => [k, cur[k]])), pos: places.spaced.slice() };
    t = 0; duration = dur;
  }
}
function step(dt) {
  if (!to) return;
  t = Math.min(1, t + dt / duration); const e = t * t * (3 - 2 * t);
  for (const k of KEYS) cur[k] = from[k] + (to[k] - from[k]) * (k === 'move' ? t : e);
  for (let i = 0; i < n * 3; i++) cur.pos[i] = from.pos[i] + (to.pos[i] - from.pos[i]) * e;
  apply();
  if (t >= 1) { to = null; settle(); }
}

STAGES.forEach((s, i) => {
  const b = Object.assign(document.createElement('button'), { type: 'button', className: 'pill', textContent: `${i + 1} · ${s.name}` });
  b.setAttribute('role', 'radio'); b.dataset.i = i; b.onclick = () => { playing = false; sync(); go(i); };
  $('steps').append(b);
});
let playing = false, wait = 0;
const sync = () => $('play').setAttribute('aria-pressed', playing);
$('play').onclick = () => { playing = !playing; wait = 0; sync(); if (playing && index === STAGES.length - 1) go(0); };
const syncPictures = () => $('pictures').setAttribute('aria-pressed', pictures === null ? STAGES[index].paint === 0 : pictures);

// shrink-wrap sliders
{ const el = $('wrap-dist'), out = $('wrap-dist-v'), set = v => { wrapper.setDist(v); out.textContent = String(wrapper.dist); apply(); syncHash(); }; el.value = hash0.get('wrap-dist') ?? 0; el.oninput = () => set(Number(el.value)); set(Number(el.value)); }
{ const el = $('wrap-alpha'), out = $('wrap-alpha-v'), set = v => { wrapper.uniforms.uOpacity.value = v; out.textContent = v.toFixed(2); apply(); syncHash(); }; el.value = hash0.get('wrap-alpha') ?? 0.15; el.oninput = () => set(Number(el.value)); set(Number(el.value)); }

// spacing controls
{
  const modeEl = $('space-mode'), startEl = $('space-start'), gapEl = $('space-gap'), gapOut = $('space-gap-v'), expEl = $('space-expand'), expOut = $('space-expand-v');
  modeEl.value = spaceCfg.mode; startEl.value = spaceCfg.start;
  gapEl.value = spaceCfg.gap; gapOut.textContent = spaceCfg.gap.toFixed(2);
  expEl.value = spaceCfg.expand; expOut.textContent = spaceCfg.expand.toFixed(2) + '×';
  let sliderTimer = null;
  const deferMorph = () => { clearTimeout(sliderTimer); sliderTimer = setTimeout(() => morphSpaced(0.55), 55); };
  modeEl.onchange = () => { spaceCfg.mode = modeEl.value; morphSpaced(1.1); };
  startEl.onchange = () => { spaceCfg.start = startEl.value; morphSpaced(1.1); };
  gapEl.oninput = () => { spaceCfg.gap = Number(gapEl.value); gapOut.textContent = spaceCfg.gap.toFixed(2); deferMorph(); };
  expEl.oninput = () => { spaceCfg.expand = Number(expEl.value); expOut.textContent = spaceCfg.expand.toFixed(2) + '×'; deferMorph(); };
}
$('pictures').onclick = () => { const on = pictures === null ? STAGES[index].paint === 0 : pictures; pictures = !on; syncPictures(); apply(); };

const raycaster = new THREE.Raycaster(), ndc = new THREE.Vector2(), touch = matchMedia('(pointer: coarse)').matches;
let hoverDirty = false;
const fly = createFlyControls({ camera, domElement: canvas, speed: 80 });
canvas.addEventListener('pointermove', e => { const r = canvas.getBoundingClientRect(); ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1); hoverDirty = true; });
addEventListener('keydown', e => {
  if (e.target && ['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName)) return;
  const k = ['Digit1', 'Digit2', 'Digit3', 'Digit4', 'Digit5', 'Digit6'].indexOf(e.code);
  if (k >= 0) { playing = false; sync(); go(k); }
  if (e.code === 'BracketRight' || e.code === 'KeyN') { playing = false; sync(); go(index + 1); }
  if (e.code === 'BracketLeft' || e.code === 'KeyP') { playing = false; sync(); go(index - 1); }
  if (e.code === 'KeyT') $('pictures').click();
});
$('help').textContent = touch ? 'Tap a stage below. Drag to look; lower-left to move.' : 'Keys 1–6 or [ ] change stage · T pictures on / off · R reframe · drag to look · WASD to fly (Ctrl fast) · switch spacing method at stage 5 or 6 to watch them morph';
setTimeout(() => $('help').classList.add('gone'), 9000);
$('place-detail').textContent = `${fmt(world.top.n)} British Library images · ${n} clusters`;

function updateHover() {
  hoverDirty = false; if (to) return;
  const layer = cur.shell > 0.5 ? shell : cur.move > 0.95 ? loose : null; let hit = null;
  if (layer) { raycaster.setFromCamera(ndc, camera); hit = layer.solid.pick(raycaster.ray); }
  $('aim').textContent = hit ? `${hit.item.cluster.label} · ${fmt(hit.item.count)} images` : '';
}

let frame = 0;
stage.onFrame((dt) => {
  frame++;
  step(dt);
  const f = frames[STAGES[index].layout];
  fly.speed = 80 * Math.max(1, Math.min(10, camera.position.distanceTo(f.centre) / (base.spread * 1.2))); fly.update(dt);
  if (hoverDirty && frame % 3 === 0) updateHover();
  if (playing && !to) { wait += dt; if (wait > 2.6) { wait = 0; if (index < STAGES.length - 1) go(index + 1); else { playing = false; sync(); } } }
});
/** Stand back far enough to take in the current layout (only on request, and once at the start). */
function reframe() {
  const f = frames[STAGES[index].layout], dir = new THREE.Vector3(0.42, 0.3, 1.82).normalize();
  camera.position.copy(f.centre).addScaledVector(dir, f.extent * (innerWidth < innerHeight ? 2.6 : 1.9)); camera.lookAt(f.centre); fly.sync();
}
$('frame').onclick = reframe;
addEventListener('keydown', e => {
  if (e.target && ['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName)) return;
  if (e.code === 'KeyR') reframe();
});
const startStage = Math.min(STAGES.length - 1, Math.max(0, Number(hash0.get('stage') ?? 0) || 0));
go(startStage, true); syncMetricsUI(); reframe();
stage.start();
requestAnimationFrame(() => requestAnimationFrame(() => $('loading').classList.add('gone')));
window.story = { stage, go, reframe, morphSpaced, spaceCfg, get metrics() { return lastMetrics; }, get index() { return index; }, get busy() { return !!to; }, cur, loose, shell, cubes, wrapper };
