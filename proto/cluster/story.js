/** The cluster world told as one animated sequence on the British Library images (Leiden over 65,536 centroids, refined interiors):
 *    1 the map as the game's fine grid          2 each grid cell coloured by the cluster most of its images belong to
 *    3 the cells fly into their cluster's shape  4 each cluster shrinkwrapped        5 spaced apart       6 pictures on, colours off
 *  Nothing is rebuilt between stages. The grid cells are one instanced layer that interpolates between "where it is in
 *  the map" and "a voxel of its cluster's shape"; the two voxel layers grow in and out through a uniform each; clusters
 *  move through a per-cluster offset texture; colour against pictures is one uniform. Fly-only; the full prototype has entering. */
import * as THREE from 'three';
import { createStage } from 'shared/stage.js';
import { createFlyControls } from 'shared/fly-controls.js';
import { loadWorld, loadTopAtlas, loadHulls, loadShapes, loadFaceAtlas, loadMapGrid, AUX_ROOT } from './world.js';
import { createTop } from './top.js';
import { SCHEMA } from './knobs.js';
import { outerFaces, faceQuad } from './membrane.js';

const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('en-US');
const WORLD = new URLSearchParams(location.hash.slice(1)).get('world') || 'world-v2-cleiden65k';
const DURATION = { 2: 3.6, 3: 3.4 };             // seconds for the change INTO a stage (default 2.2); the flight of the cells is slower

const STAGES = [
  { name: 'the map', move: 0, tint: 0, loose: 0, shell: 0, paint: 1, layout: 'map', say: (n, k, m) => `Every image where it sits in the original map: ${fmt(n)} images in the ${fmt(m)} occupied cells of the game's fine grid. A bigger, brighter cell holds more images.` },
  { name: 'coloured by cluster', move: 0, tint: 1, loose: 0, shell: 0, paint: 1, layout: 'map', say: (n, k) => `Each cell takes the colour of the cluster most of its images belong to. There are ${k} clusters; neighbours in the map are often, not always, the same cluster.` },
  { name: 'cells become clusters', move: 1, tint: 1, loose: 1, shell: 0, paint: 1, layout: 'map', say: () => 'Each cell splits, and every part flies to the place its images hold inside their cluster. A cluster is drawn at its densest spot in the map, shaped by the cells its own inside occupies, with a volume equal to its image count.' },
  { name: 'shrinkwrapped', move: 1, tint: 1, loose: 0, shell: 1, paint: 1, layout: 'map', say: () => 'Each cluster wrapped in one closed shell: squares of glass that start on its cubes and swell out like a balloon. In their true places the shells overlap.',
    tight: () => 'Each cluster wrapped in a membrane that lies exactly on its cubes. The lines of its squares keep the cluster’s colour.' },
  { name: 'spaced apart', move: 1, tint: 1, loose: 0, shell: 1, paint: 1, layout: 'spaced', say: () => 'Pushed apart from their map places until none touch.' },
  { name: 'pictures', move: 1, tint: 1, loose: 0, shell: 1, paint: 0, layout: 'spaced', say: () => 'The glass gives way to the images: every square of a shell shows one picture from its cluster.',
    tight: () => 'The pictures fade in where the membrane is: every square shows one image from its cluster, inside lines of the cluster’s colour.' },
];

const base = {}; for (const it of SCHEMA) if (it.key) base[it.key] = it.def;
Object.assign(base, { world: WORLD, lines: false, glow: 0, surface: 'atlas', look: 'mosaic', sizing: 'population', palette: 'many', points: 'off', grid: false });

const canvas = $('c');
const stage = createStage({ canvas, night: { background: '#080c14', fog: '#0b1019' } });
const { camera, worldRoot, scene } = stage;
camera.near = 1; camera.far = 60000; camera.updateProjectionMatrix();
scene.fog.near = base.spread * 2.5; scene.fog.far = base.spread * 14;

let world, atlas, faceAtlas, grid, partsRaw;
try {
  world = await loadWorld(WORLD); atlas = await loadTopAtlas(world);
  await Promise.all([loadHulls(world), loadShapes(world)]); [faceAtlas, grid, partsRaw] = await Promise.all([loadFaceAtlas(world), loadMapGrid(world), fetch(`${AUX_ROOT}map/${WORLD}/grid-parts.bin`).then(r => { if (!r.ok) throw new Error(`grid-parts.bin: HTTP ${r.status}`); return r.arrayBuffer(); })]);
} catch (err) { $('loading').textContent = `could not load ${WORLD}: ${err.message}`; throw err; }

// one clearly different colour per cluster: hues stepped by the golden angle, three lightness bands
world.clusters.forEach((c, i) => { c.linear = new THREE.Color().setHSL((i * 0.61803398875) % 1, 0.62, [0.5, 0.64, 0.4][i % 3]).toArray(); });

// the shrinkwrap starts on the squares it wraps: every shell voxel's start place is the nearest cell of the cluster's own shape
world.wraps.forEach((w, c) => {
  const sh = world.shapes[c], G = w.g, m = w.cells.length / 4, from = new Float32Array(m * 3);
  for (let k = 0; k < m; k++) {
    const x = w.cells[k * 4] - w.pad, y = w.cells[k * 4 + 1] - w.pad, z = w.cells[k * 4 + 2] - w.pad; let best = 0, bd = Infinity;
    for (let j = 0; j < sh.cells.length; j += 4) { const d = (sh.cells[j] - x) ** 2 + (sh.cells[j + 1] - y) ** 2 + (sh.cells[j + 2] - z) ** 2; if (d < bd) { bd = d; best = j; } }
    for (let a = 0; a < 3; a++) from[k * 3 + a] = (sh.cells[best + a] + w.pad + 0.5) / G * 2 - 1;
  }
  w.from = from;
});

const make = over => createTop({ world, atlas, faceAtlas, state: { ...base, ...over }, onError: (what, err) => console.warn(what, err.message) });
const loose = make({ shape: 'voxels', layout: 'map' });
const shell = make({ shape: 'wrap', layout: 'map' });
const n = shell.solidItems.length;
const grab = t => { const a = new Float32Array(n * 3); t.solidItems.forEach((it, i) => a.set(it.position, i * 3)); return a; };
const places = { map: grab(shell) };
{ const t = make({ shape: 'wrap', layout: 'spaced' }); places.spaced = grab(t); t.dispose(); }
const reach = shell.solidItems.map(it => it.bound ?? it.reach);
worldRoot.add(loose.solid.object, shell.solid.object);

// ---- the shrinkwrap as glass ------------------------------------------------------------------------------------------
// The cells of a cluster are solid cubes; its shrinkwrap is drawn differently so the two can be told apart: only the
// outward squares of the shell, as tinted glass with bright edges in the cluster's colour. Every square starts on the
// face of the nearest cube and they all swell out together. The picture shell (`shell`) takes over at the last stage.
const glass = (() => {
  const pos = [], start = [], nor = [], uv = [], col = [], delta = [], idx = []; let faces = 0;
  const DIR = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];
  world.wraps.forEach((w, c) => {
    const it = shell.solidItems[c]; if (!it) return;
    const G = w.g, E = G + 2, m = w.cells.length / 4, cell = 2 * it.size / G, at = (x, y, z) => (x + 1) + E * ((y + 1) + E * (z + 1));
    const inShell = new Uint8Array(E * E * E); for (let k = 0; k < m; k++) inShell[at(w.cells[k * 4], w.cells[k * 4 + 1], w.cells[k * 4 + 2])] = 1;
    const open = new Uint8Array(E * E * E), queue = [0]; open[0] = 1;                    // the open space around the shape, flooded from a corner
    while (queue.length) { const id = queue.pop(), x = id % E, y = Math.floor(id / E) % E, z = Math.floor(id / E / E);
      for (const [dx, dy, dz] of DIR) { const X = x + dx, Y = y + dy, Z = z + dz; if (X < 0 || Y < 0 || Z < 0 || X >= E || Y >= E || Z >= E) continue; const j = X + E * (Y + E * Z); if (!open[j] && !inShell[j]) { open[j] = 1; queue.push(j); } } }
    const tint = it.color, d = [0, 1, 2].map(a => places.spaced[c * 3 + a] - places.map[c * 3 + a]);
    for (let k = 0; k < m; k++) {
      const cc = [w.cells[k * 4], w.cells[k * 4 + 1], w.cells[k * 4 + 2]];
      const ctr = cc.map((v, a) => places.map[c * 3 + a] + ((v + 0.5) / G * 2 - 1) * it.size), from = [0, 1, 2].map(a => places.map[c * 3 + a] + w.from[k * 3 + a] * it.size);
      for (const [dx, dy, dz] of DIR) {
        if (!open[at(cc[0] + dx, cc[1] + dy, cc[2] + dz)]) continue;
        const nrm = [dx, dy, dz], ax = nrm.findIndex(v => v !== 0), u = (ax + 1) % 3, v2 = (ax + 2) % 3, base = pos.length / 3;
        for (const [a, b] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) { const p = ctr.slice(); p[ax] += nrm[ax] * cell / 2; p[u] += a * cell / 2; p[v2] += b * cell / 2;
          pos.push(...p); for (let q = 0; q < 3; q++) start.push(from[q] + (p[q] - ctr[q]) * 0.96); nor.push(...nrm); uv.push((a + 1) / 2, (b + 1) / 2); col.push(...tint); delta.push(...d); }
        idx.push(base, base + 1, base + 2, base, base + 2, base + 3); faces++;
      }
    }
  });
  const g = new THREE.BufferGeometry(); g.setIndex(idx);
  for (const [k, arr, w] of [['position', pos, 3], ['aStart', start, 3], ['normal', nor, 3], ['uv', uv, 2], ['aColor', col, 3], ['aDelta', delta, 3]]) g.setAttribute(k, new THREE.Float32BufferAttribute(arr, w));
  const uniforms = { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), uWrap: { value: 0 }, uSpace: { value: 0 }, uAlpha: { value: 1 } };
  const mat = new THREE.ShaderMaterial({ uniforms, fog: true, transparent: true, depthWrite: false, side: THREE.DoubleSide,
    vertexShader: /* glsl */`attribute vec3 aStart, aColor, aDelta; uniform float uWrap, uSpace; varying vec2 vUv; varying vec3 vN, vV, vColor; varying float vT, vViewZ;
      void main(){ vT = smoothstep(0., .28, uWrap); float t = smoothstep(.25, 1., uWrap); t = t + sin(t * 3.14159) * .05; vUv = uv; vN = normalMatrix * normal; vColor = aColor;
        vec4 v = modelViewMatrix * vec4(mix(aStart, position, t) + aDelta * uSpace, 1.); vV = -v.xyz; vViewZ = -v.z; gl_Position = projectionMatrix * v; }`,
    fragmentShader: /* glsl */`uniform vec3 fogColor; uniform float fogNear, fogFar, uAlpha; varying vec2 vUv; varying vec3 vN, vV, vColor; varying float vT, vViewZ;
      void main(){ float show = vT * uAlpha; if (show < .01) discard; vec2 e = min(vUv, 1. - vUv); float edge = 1. - smoothstep(.0, .07, min(e.x, e.y));
        vec3 n = normalize(vN); float l = .55 + .45 * abs(dot(n, normalize(vec3(-.45, .75, .35)))); float fres = pow(1. - abs(dot(n, normalize(vV))), 2.);
        vec3 c = mix(vColor, vec3(1.), .25 * edge) * l * (1. + .6 * edge);
        gl_FragColor = vec4(mix(c, fogColor, smoothstep(fogNear, fogFar, vViewZ)), min(.9, (.1 + .62 * edge + .2 * fres) * show));
        #include <colorspace_fragment>
      }` });
  const mesh = new THREE.Mesh(g, mat); mesh.frustumCulled = false; mesh.renderOrder = 3; worldRoot.add(mesh);
  return { mesh, uniforms, faces };
})();

// ---- the grid cells -----------------------------------------------------------------------------------------------------
// Two instanced layers of cubes with one shader. `cells`: one cube per occupied cell of the map grid, where it is in the map.
// `parts`: when the flight starts each cell splits into its parts, one per (cluster, interior cell) that at least 3 of its
// images belong to (proto-aux/map/<bundle>/grid-parts.bin, build_members.py), and each part flies to that interior cell of
// that cluster's shape. So a cube lands where its images really are inside the cluster.
function cubeLayer({ m, start, end, size, color, full, seed }) {
  const g = new THREE.InstancedBufferGeometry().copy(new THREE.BoxGeometry(1, 1, 1));
  for (const [name, arr, w] of [['aStart', start, 3], ['aEnd', end, 3], ['aSize', size, 2], ['aColor', color, 3], ['aFull', full, 1], ['aSeed', seed, 1]]) g.setAttribute(name, new THREE.InstancedBufferAttribute(arr, w));
  g.instanceCount = m;
  const uniforms = { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), uMove: { value: 0 }, uTint: { value: 0 }, uGone: { value: 0 }, uShow: { value: 1 } };
  const mat = new THREE.ShaderMaterial({ uniforms, fog: true,
    vertexShader: /* glsl */`attribute vec3 aStart, aEnd, aColor; attribute vec2 aSize; attribute float aFull, aSeed; uniform float uMove, uTint, uGone, uShow;
      varying vec3 vColor, vN; varying float vViewZ;
      void main(){ float t = clamp(uMove * 1.5 - aSeed * .5, 0., 1.); t = t * t * (3. - 2. * t);       // cubes leave one after another
        vec3 p = mix(aStart, aEnd, t); p += normalize(aEnd - aStart + vec3(1e-4)).yzx * sin(t * 3.14159) * .12 * distance(aStart, aEnd);   // a small arc on the way
        float s = mix(aSize.x, aSize.y, t) * (1. - uGone) * uShow;
        vColor = mix(vec3(.86, .84, .8) * (.25 + .75 * aFull), aColor * (.55 + .45 * aFull + .45 * t * (1. - aFull)), uTint); vN = normal;
        vec4 view = modelViewMatrix * vec4(p + position * s, 1.); vViewZ = -view.z; gl_Position = projectionMatrix * view; }`,
    fragmentShader: /* glsl */`uniform vec3 fogColor; uniform float fogNear, fogFar; varying vec3 vColor, vN; varying float vViewZ;
      void main(){ float l = .7 + .3 * max(dot(normalize(vN), normalize(vec3(-.45, .75, .35))), 0.);
        gl_FragColor = vec4(mix(vColor * l, fogColor, smoothstep(fogNear, fogFar, vViewZ)), 1.);
        #include <colorspace_fragment>
      }` });
  const mesh = new THREE.Mesh(g, mat); mesh.frustumCulled = false; worldRoot.add(mesh);
  return { mesh, uniforms, m };
}
const S0 = base.spread, CELL = 2 / 160 * S0;
let topCount = 1; for (let i = 0; i < grid.m; i++) topCount = Math.max(topCount, grid.count[i]);
const mapPlace = (i, a) => ((grid.xyz[i * 3 + a] + 0.5) / 160 * 2 - 1) * S0;
const cells = (() => {
  const m = grid.m, start = new Float32Array(m * 3), size = new Float32Array(m * 2), color = new Float32Array(m * 3), full = new Float32Array(m), seed = new Float32Array(m);
  for (let i = 0; i < m; i++) {
    for (let a = 0; a < 3; a++) start[i * 3 + a] = mapPlace(i, a);
    full[i] = Math.log(1 + grid.count[i]) / Math.log(1 + topCount); size[i * 2] = size[i * 2 + 1] = CELL * (0.45 + 0.5 * full[i]); seed[i] = (i * 0.61803398875) % 1;
    if (grid.label[i] < n) color.set(loose.solidItems[grid.label[i]].color, i * 3);
  }
  return cubeLayer({ m, start, end: start, size, color, full, seed });
})();
const parts = (() => {
  const dv = new DataView(partsRaw), m = partsRaw.byteLength / 10;
  const start = new Float32Array(m * 3), end = new Float32Array(m * 3), size = new Float32Array(m * 2), color = new Float32Array(m * 3), full = new Float32Array(m), seed = new Float32Array(m);
  // how many images land in each interior cell, so parts sharing a cell share its room
  const landed = new Map(), key = (c, o) => c * 16777216 + dv.getUint8(o + 4) * 65536 + dv.getUint8(o + 5) * 256 + dv.getUint8(o + 6);
  for (let k = 0; k < m; k++) { const o = k * 10, id = key(dv.getUint16(o + 2, true), o); landed.set(id, (landed.get(id) || 0) + dv.getUint16(o + 8, true)); }
  for (let k = 0; k < m; k++) {
    const o = k * 10, v = dv.getUint16(o, true), c = dv.getUint16(o + 2, true), count = dv.getUint16(o + 8, true), it = loose.solidItems[c]; if (!it) continue;
    const g = it.vox.g, edge = 2 * it.size / g, share = count / landed.get(key(c, o)), r = (k * 0.61803398875) % 1;
    for (let a = 0; a < 3; a++) {
      start[k * 3 + a] = mapPlace(v, a) + (((k * (a + 2) * 0.7548776662) % 1) - 0.5) * CELL * 0.5;          // parts of one cell start spread through it
      end[k * 3 + a] = it.position[a] + ((dv.getUint8(o + 4 + a) + 0.5) / g * 2 - 1) * it.size;
    }
    full[k] = Math.log(1 + grid.count[v]) / Math.log(1 + topCount);
    size[k * 2] = CELL * (0.45 + 0.5 * full[k]) * Math.max(0.3, Math.cbrt(count / Math.max(1, grid.count[v])));
    size[k * 2 + 1] = edge * 0.93 * Math.max(0.35, Math.cbrt(share)); color.set(it.color, k * 3); seed[k] = r;
  }
  return cubeLayer({ m, start, end, size, color, full, seed });
})();

// where to stand to take in a layout: its centre of mass and the distance that holds 95% of it
function frameOf(pos) {
  const c = new THREE.Vector3(); let w = 0;
  shell.solidItems.forEach((it, i) => { c.x += pos[i * 3] * it.count; c.y += pos[i * 3 + 1] * it.count; c.z += pos[i * 3 + 2] * it.count; w += it.count; }); c.divideScalar(w);
  const far = reach.map((r, i) => Math.hypot(pos[i * 3] - c.x, pos[i * 3 + 1] - c.y, pos[i * 3 + 2] - c.z) + r).sort((a, b) => a - b);
  return { centre: c, extent: far[Math.floor(far.length * 0.95)] };
}
const frames = { map: frameOf(places.map), spaced: frameOf(places.spaced) };

// ---- the tight shrinkwrap: a membrane lying exactly on each cluster's cubes -----------------------------------------
// One mesh for all clusters: the outward faces of every cluster's cells, as a light translucent surface with the grid
// of squares drawn in the cluster's colour. With pictures on, each square's picture fades in where it is (from the
// cluster's face atlas); the coloured lines stay.
const skin = (() => {
  const pos = [], nor = [], uv = [], pic = [], col = [], delta = [], idx = []; let faces = 0;
  const F = world.faces, bu = F.cellPx / F.width, bv = F.cellPx / F.height, span = F.span > 1 ? F.span : 1, T = F.tiles;
  const quads = [0, 1, 2, 3, 4, 5].map(faceQuad);
  world.shapes.forEach((sh, c) => {
    const it = loose.solidItems[c]; if (!it) return;
    const g = sh.g, cell = 2 * it.size / g, d = [0, 1, 2].map(a => places.spaced[c * 3 + a] - places.map[c * 3 + a]);
    for (const [k, dir] of outerFaces(sh.cells, 4, g)) {
      const ctr = [0, 1, 2].map(a => places.map[c * 3 + a] + ((sh.cells[k * 4 + a] + 0.5) / g * 2 - 1) * it.size), base = pos.length / 3;
      // which picture: one of the cluster's blocks, one tile of it, fixed for this square
      const h = (k * 7 + dir * 13 + c * 31) >>> 0, block = c * span + (h % span), tile = (h * 2654435761 >>> 8) % (T * T), x0 = (block % F.cols) * bu + (tile % T) * bu / T, y0 = Math.floor(block / F.cols) * bv + Math.floor(tile / T) * bv / T;
      for (const q of quads[dir]) { pos.push(ctr[0] + q[0] * cell, ctr[1] + q[1] * cell, ctr[2] + q[2] * cell); nor.push(...[[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]][dir]);
        uv.push(q[3], q[4]); pic.push(x0 + (0.02 + q[3] * 0.96) * bu / T, y0 + (0.02 + q[4] * 0.96) * bv / T); col.push(...it.color); delta.push(...d); }
      idx.push(base, base + 1, base + 2, base, base + 2, base + 3); faces++;
    }
  });
  const g = new THREE.BufferGeometry(); g.setIndex(idx);
  for (const [k, arr, w] of [['position', pos, 3], ['normal', nor, 3], ['uv', uv, 2], ['aPic', pic, 2], ['aColor', col, 3], ['aDelta', delta, 3]]) g.setAttribute(k, new THREE.Float32BufferAttribute(arr, w));
  const uniforms = { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), uShow: { value: 0 }, uPics: { value: 0 }, uSpace: { value: 0 }, uMap: { value: faceAtlas.texture } };
  const mat = new THREE.ShaderMaterial({ uniforms, fog: true, transparent: true, depthWrite: false, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
    vertexShader: /* glsl */`attribute vec3 aColor, aDelta; attribute vec2 aPic; uniform float uSpace; varying vec2 vUv, vPic; varying vec3 vN, vV, vColor; varying float vViewZ;
      void main(){ vUv = uv; vPic = aPic; vN = normalMatrix * normal; vColor = aColor;
        vec4 v = modelViewMatrix * vec4(position + aDelta * uSpace, 1.); vV = -v.xyz; vViewZ = -v.z; gl_Position = projectionMatrix * v; }`,
    fragmentShader: /* glsl */`uniform vec3 fogColor; uniform float fogNear, fogFar, uShow, uPics; uniform sampler2D uMap; varying vec2 vUv, vPic; varying vec3 vN, vV, vColor; varying float vViewZ;
      void main(){ if (uShow < .01) discard; vec2 e = min(vUv, 1. - vUv); float line = 1. - smoothstep(.02, .06, min(e.x, e.y));
        vec3 n = normalize(vN); float l = .62 + .38 * abs(dot(n, normalize(vec3(-.45, .75, .35)))); float fres = pow(1. - abs(dot(n, normalize(vV))), 2.);
        vec3 glass = mix(vColor, vec3(1.), .55) * l;                                  // a light film tinted by the cluster
        vec3 picture = texture2D(uMap, vPic).rgb * (.8 + .2 * l);
        vec3 c = mix(mix(glass, picture, uPics), vColor * (1.05 + .25 * l), line);    // the lines of the squares keep the cluster's colour
        float a = mix(.2 + .22 * fres, 1., uPics); a = mix(a, max(a, .85), line);
        gl_FragColor = vec4(mix(c, fogColor, smoothstep(fogNear, fogFar, vViewZ)), a * uShow);
        #include <colorspace_fragment>
      }` });
  const mesh = new THREE.Mesh(g, mat); mesh.frustumCulled = false; mesh.renderOrder = 3; mesh.visible = false; worldRoot.add(mesh);
  return { mesh, mat, uniforms, faces };
})();
let wrapStyle = new URLSearchParams(location.hash.slice(1)).get('wrap') === 'balloon' ? 'balloon' : 'tight';

const KEYS = ['move', 'tint', 'loose', 'shell', 'paint', 'space'];
const cur = { move: 0, tint: 0, loose: 0, shell: 0, paint: 1, space: 0, pos: places.map.slice() };
let from = null, to = null, t = 1, index = 0, duration = 2.2, pictures = null;   // pictures: null = follow the stage, true / false = the button's override
const off = new Float32Array(n * 3), ss = (a, b, x) => { const v = Math.min(1, Math.max(0, (x - a) / (b - a))); return v * v * (3 - 2 * v); };
function apply() {
  const paint = pictures === null ? cur.paint : pictures ? 0 : 1;
  // the split: as the flight starts each map cell gives way to its parts, which then travel
  const split = ss(0, 0.08, cur.move);
  cells.uniforms.uTint.value = cur.tint; cells.uniforms.uGone.value = split; cells.mesh.visible = split < 0.999;
  parts.uniforms.uMove.value = ss(0.06, 1, cur.move) * cur.move; parts.uniforms.uTint.value = cur.tint; parts.uniforms.uShow.value = split;
  // hand-over: the parts arrive, then the cluster's own voxels grow in where they landed and the parts shrink away
  const arrived = ss(0.72, 1, cur.move); parts.uniforms.uGone.value = Math.max(arrived, ss(0, 0.4, cur.shell)); parts.mesh.visible = split > 0.001 && parts.uniforms.uGone.value < 0.999;
  const wrapped = ss(0.9, 1, cur.shell), tight = wrapStyle === 'tight';
  if (tight) {
    // tight: the membrane fades in on the cubes; with pictures on they fade in where they are, the cubes stay underneath
    const pics = (1 - paint) * wrapped;
    loose.solid.uniforms.uGrow.value = Math.min(arrived, Math.min(1, cur.loose + cur.shell)); loose.solid.object.visible = loose.solid.uniforms.uGrow.value > 0.002 && pics < 0.995;
    skin.uniforms.uShow.value = ss(0, 0.8, cur.shell); skin.uniforms.uPics.value = pics; skin.uniforms.uSpace.value = cur.space; skin.mat.depthWrite = pics > 0.5; skin.mesh.visible = cur.shell > 0.002;
    glass.mesh.visible = false; shell.solid.object.visible = false; shell.solid.uniforms.uGrow.value = 0;
    loose.solid.uniforms.uPaint.value = cur.shell > 0.5 ? 1 : paint;               // before there is a membrane, the pictures button paints the cubes themselves
  } else {
    // balloon: glass squares appear on the cubes, then swell out together; the cubes stay inside it.
    // Only with pictures on does the picture shell replace both.
    const pics = (1 - paint) * wrapped, cubesShown = Math.min(1, cur.loose + cur.shell) * (1 - pics);
    loose.solid.uniforms.uGrow.value = Math.min(arrived, cubesShown); loose.solid.object.visible = loose.solid.uniforms.uGrow.value > 0.002;
    glass.uniforms.uWrap.value = cur.shell; glass.uniforms.uSpace.value = cur.space; glass.uniforms.uAlpha.value = 1 - pics; glass.mesh.visible = cur.shell > 0.002 && pics < 0.998;
    shell.solid.uniforms.uGrow.value = pics; shell.solid.uniforms.uWrap.value = 1; shell.solid.object.visible = pics > 0.002;
    loose.solid.uniforms.uPaint.value = paint; shell.solid.uniforms.uPaint.value = paint; skin.mesh.visible = false;
  }
  for (let i = 0; i < n * 3; i++) off[i] = cur.pos[i] - places.map[i];
  loose.solid.setOffsets(off); shell.solid.setOffsets(off);
}
function settle() {                                   // picking reads item positions: move them to where the clusters now are
  for (const top of [loose, shell]) top.solidItems.forEach((it, i) => { it.position[0] = cur.pos[i * 3]; it.position[1] = cur.pos[i * 3 + 1]; it.position[2] = cur.pos[i * 3 + 2]; });
}
function go(i, instant = false) {
  index = Math.max(0, Math.min(STAGES.length - 1, i)); const s = STAGES[index];
  from = { ...Object.fromEntries(KEYS.map(k => [k, cur[k]])), pos: cur.pos.slice() }; to = { ...Object.fromEntries(KEYS.map(k => [k, s[k]])), space: s.layout === 'spaced' ? 1 : 0, pos: places[s.layout] };
  t = instant ? 1 : 0; duration = DURATION[index] ?? 2.2; pictures = null; syncPictures();
  $('caption').textContent = (wrapStyle === 'tight' && s.tight ? s.tight : s.say)(world.top.n, n, cells.m);
  for (const b of $('steps').children) b.setAttribute('aria-checked', Number(b.dataset.i) === index);
  if (instant) step(0);
}
function step(dt) {
  if (!to) return;
  t = Math.min(1, t + dt / duration); const e = t * t * (3 - 2 * t);
  for (const k of KEYS) cur[k] = from[k] + (to[k] - from[k]) * (k === 'move' ? t : e);        // the flight eases per cell, so its clock runs straight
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
const syncWrap = () => { $('wrap').textContent = wrapStyle === 'tight' ? 'wrap: tight' : 'wrap: balloon'; };
$('wrap').onclick = () => { wrapStyle = wrapStyle === 'tight' ? 'balloon' : 'tight'; syncWrap(); $('caption').textContent = (wrapStyle === 'tight' && STAGES[index].tight ? STAGES[index].tight : STAGES[index].say)(world.top.n, n, cells.m); apply(); };
syncWrap();
$('pictures').onclick = () => { const on = pictures === null ? STAGES[index].paint === 0 : pictures; pictures = !on; syncPictures(); apply(); };

const raycaster = new THREE.Raycaster(), ndc = new THREE.Vector2(), touch = matchMedia('(pointer: coarse)').matches;
let hoverDirty = false;
const fly = createFlyControls({ camera, domElement: canvas, speed: 80 });
canvas.addEventListener('pointermove', e => { const r = canvas.getBoundingClientRect(); ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1); hoverDirty = true; });
addEventListener('keydown', e => {
  const k = ['Digit1', 'Digit2', 'Digit3', 'Digit4', 'Digit5', 'Digit6'].indexOf(e.code);
  if (k >= 0) { playing = false; sync(); go(k); }
  if (e.code === 'BracketRight' || e.code === 'KeyN') { playing = false; sync(); go(index + 1); }
  if (e.code === 'BracketLeft' || e.code === 'KeyP') { playing = false; sync(); go(index - 1); }
  if (e.code === 'KeyT') $('pictures').click();
  if (e.code === 'KeyB') $('wrap').click();
});
$('help').textContent = touch ? 'Tap a stage below. Drag to look; lower-left to move.' : 'Keys 1–6 or [ ] change stage · T pictures on / off · R reframe · drag to look · WASD to fly (Ctrl fast) · the camera stays where you put it';
setTimeout(() => $('help').classList.add('gone'), 9000);
$('place-detail').textContent = `${fmt(world.top.n)} British Library images · ${n} clusters`;

function updateHover() {
  hoverDirty = false; if (to) return;
  const layer = cur.shell > 0.5 ? (shell.solid.object.visible ? shell : null) : cur.loose > 0.5 ? loose : null; let hit = null;
  if (layer) { raycaster.setFromCamera(ndc, camera); hit = layer.solid.pick(raycaster.ray); }
  loose.solid.setHot(hit && layer === loose ? hit.index : -1); shell.solid.setHot(hit && layer === shell ? hit.index : -1);
  $('aim').textContent = hit ? `${hit.item.cluster.label} · ${fmt(hit.item.count)} images` : '';
}

let frame = 0;
stage.onFrame((dt, time) => {
  frame++;
  step(dt);
  // the camera is the viewer's throughout: stage changes never move it, so you can sit in the middle and watch
  fly.speed = 80 * Math.max(1, Math.min(8, camera.position.distanceTo(frames[STAGES[index].layout].centre) / (base.spread * 1.2))); fly.update(dt);
  loose.solid.uniforms.uTime.value = time; shell.solid.uniforms.uTime.value = time;
  if (hoverDirty && frame % 3 === 0) updateHover();
  if (playing && !to) { wait += dt; if (wait > 2.6) { wait = 0; if (index < STAGES.length - 1) go(index + 1); else { playing = false; sync(); } } }
});
/** Stand back far enough to take in the current layout (only on request, and once at the start). */
function reframe() {
  const f = frames[STAGES[index].layout], dir = new THREE.Vector3(0.42, 0.3, 1.82).normalize();
  camera.position.copy(f.centre).addScaledVector(dir, f.extent * (innerWidth < innerHeight ? 2.6 : 1.9)); camera.lookAt(f.centre); fly.sync();
}
$('frame').onclick = reframe;
addEventListener('keydown', e => { if (e.code === 'KeyR') reframe(); });
go(0, true); reframe();
stage.start();
requestAnimationFrame(() => requestAnimationFrame(() => $('loading').classList.add('gone')));
window.story = { stage, go, get index() { return index; }, get busy() { return !!to; }, cur, loose, shell, cells, parts, glass, skin, get wrap() { return wrapStyle; } };
