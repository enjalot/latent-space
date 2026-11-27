/** cell (text worlds): the inside of one cluster. A leaf of the bundle is a "cell": about 75 works or passages, drawn
 *  as one cube at its grid cell (leaf.cell, not its rows' own positions: the worlds track moved crowded leaves apart).
 *  No pictures: a cube is a dark tile with a frame in its colour (OpenAlex: its majority field; Wikipedia: one colour),
 *  lit and haloed in proportion to how many items it holds. What is written on it (settings: "cells show") is an icon,
 *  its title, or the icon from far and the title from near; all of that text goes through textlayer.js.
 *  Wraps an empty shared interior (for the drifting motes and the uniforms the shared enter-transition drives).
 *  Everything hangs off one Group, so it inherits the transition's transforms.
 *  assets: a function returning { font, icons } as they are now (the icon set may arrive after the cell is built). */
import * as THREE from 'three';
import { createInterior } from 'shared/interior.js';
import { loadInterior, fieldColour, flatAtlas } from './world.js';
import { createTextLayer, INK } from './textlayer.js';

export async function createCell({ world, cluster, knobs, inner: INNER = 0.86, shell = null, assets, round = false }) {
  const WALL = 1 / INNER;
  const D = await loadInterior(world, cluster);
  const { meta, rows } = D, leaves = meta.leaves, g = meta.grid, L = leaves.length, cellSize = 2 / g;
  const positions = new Float32Array(L * 3);
  leaves.forEach((leaf, l) => { for (let a = 0; a < 3; a++) positions[l * 3 + a] = -1 + (leaf.cell[a] + 0.5) * cellSize; });

  const object = new THREE.Group();
  const lead = createInterior({ positions: new Float32Array(0), atlas: flatAtlas(world), size: cellSize, inner: INNER, motes: 160 + Math.min(240, L) }), U = lead.uniforms;
  object.add(lead.object);
  const extras = new THREE.Group(); object.add(extras);

  // ---- one cube per cell ------------------------------------------------------------------------------------------
  const sorted = leaves.map(l => l.count).sort((a, b) => a - b), ref = Math.max(1, sorted[Math.floor(sorted.length * 0.95)]);
  const side0 = Math.min(cellSize, 2 / 7) * 0.9, grow = () => Math.min(knobs.pointSize / 0.45, 1.1);
  const cubeSide = new Float32Array(L), hoverLeaf = { value: -1 }, nearField = { value: knobs.bigLeaf ?? 0.9 }, shipRange = { value: 0 }, uGrow = { value: grow() };
  const centre = positions, sz = new Float32Array(L), full = new Float32Array(L), leafId = new Float32Array(L), colour = new Float32Array(L * 3);
  const mode = world.dataset === 'openalex' && knobs.palette !== 'mono' ? 'field' : 'mono';
  leaves.forEach((leaf, l) => {
    const f = Math.min(1, leaf.count / ref); cubeSide[l] = side0 * Math.max(0.5, Math.cbrt(f)); sz[l] = cubeSide[l]; full[l] = f; leafId[l] = l;
    colour.set(fieldColour(world, leaf.field ?? cluster.field, mode), l * 3);
  });
  const box = new THREE.BoxGeometry(1, 1, 1), geo = new THREE.InstancedBufferGeometry().copy(box); box.dispose();
  for (const [name, arr, w] of [['aCentre', centre, 3], ['aSide', sz, 1], ['aFull', full, 1], ['aLeaf', leafId, 1], ['aColor', colour, 3]]) geo.setAttribute(name, new THREE.InstancedBufferAttribute(arr, w));
  geo.instanceCount = L;
  const mat = new THREE.ShaderMaterial({
    fog: true, uniforms: { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), uReveal: U.uReveal, uTime: U.uTime, uGrow, uHoverLeaf: hoverLeaf, uNear: nearField, uShip: shipRange },
    vertexShader: /* glsl */`attribute vec3 aCentre, aColor; attribute float aSide, aFull, aLeaf; uniform float uReveal, uGrow, uHoverLeaf, uTime, uNear, uShip;
      varying vec2 vUv; varying vec3 vN, vWorld, vColor; varying float vViewZ, vFull, vHover; flat varying float vSolid;
      void main(){ vUv = uv; vN = normalize(mat3(modelMatrix) * normal); vFull = aFull; vColor = aColor; vHover = step(abs(aLeaf - uHoverLeaf), .5);
        float grow = smoothstep(.45, 1., uReveal - .25 * fract(aLeaf * .618));
        // too close: a cube thins out and vanishes as its height on screen passes uNear of the screen's height, so you see past it
        float dist = max(1e-4, length((modelViewMatrix * vec4(aCentre, 1.)).xyz)), sw = aSide * uGrow * length(modelViewMatrix[0].xyz);
        vSolid = 1. - smoothstep(uNear * .7, uNear, sw * projectionMatrix[1][1] / (2. * dist));
        if (uShip > 0.) vSolid *= smoothstep(uShip * .85, uShip * 1.25, dist - .5 * sw);        // and nothing where the ship is
        vec4 world = modelMatrix * vec4(aCentre + position * aSide * uGrow * grow * (1. + .05 * vHover), 1.); vWorld = world.xyz;
        vec4 view = viewMatrix * world; vViewZ = -view.z; gl_Position = projectionMatrix * view; }`,
    fragmentShader: /* glsl */`uniform vec3 fogColor; uniform float fogNear, fogFar, uTime; varying vec2 vUv; varying vec3 vN, vWorld, vColor; varying float vViewZ, vFull, vHover; flat varying float vSolid;
      void main(){ if (vSolid < fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715)))) + .001) discard;
        vec3 N = normalize(vN), V = normalize(cameraPosition - vWorld), Lk = normalize(vec3(-.45, .75, .35));
        vec2 e = min(vUv, 1. - vUv); float d = min(e.x, e.y), frame = 1. - smoothstep(.035, .06, d);
        float diff = max(dot(N, Lk), 0.), fres = pow(1. - max(dot(N, V), 0.), 3.);
        // a dark tile (so light text reads on it) in a frame of the cell's colour; fuller cells are lit more from their edges
        vec3 tile = vColor * (.13 + .1 * diff) + vec3(.012, .014, .02);
        vec3 col = mix(tile, vColor * (.55 + .5 * diff), frame);
        col += vColor * vFull * (exp(-d * 9.) * .22 + fres * .18);
        col += vec3(1., .78, .5) * vHover * (exp(-d * 7.) * (.7 + .3 * sin(uTime * 4.)) + .05);
        col = mix(col, fogColor, smoothstep(fogNear, fogFar, vViewZ) * .85);
        gl_FragColor = vec4(col, 1.);
        #include <colorspace_fragment>
      }`,
  });
  const cubes = new THREE.Mesh(geo, mat); cubes.frustumCulled = false; extras.add(cubes);
  // the halo: one soft round sprite behind each cell, as wide and as bright as the cell is full (glow = count)
  const billboard = new THREE.PlaneGeometry(1, 1), hg = new THREE.InstancedBufferGeometry().copy(billboard);
  for (const [name, arr, w] of [['aCentre', centre, 3], ['aSide', sz, 1], ['aFull', full, 1], ['aColor', colour, 3]]) hg.setAttribute(name, new THREE.InstancedBufferAttribute(arr, w));
  hg.instanceCount = L;
  const hmat = new THREE.ShaderMaterial({ transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, uniforms: { uReveal: U.uReveal, uNear: nearField },
    vertexShader: `attribute vec3 aCentre, aColor; attribute float aSide, aFull; uniform float uReveal, uNear; varying vec2 vP; varying float vA; varying vec3 vColor;
      void main(){ vec4 view = modelViewMatrix * vec4(aCentre, 1.); float solid = 1. - smoothstep(uNear * .7, uNear, aSide * length(modelViewMatrix[0].xyz) * projectionMatrix[1][1] / (2. * max(1e-4, length(view.xyz)))); view.xy += position.xy * aSide * (2.1 + 1.6 * aFull) * length(modelMatrix[0].xyz); view.z -= aSide * .6 * length(modelMatrix[0].xyz);
        vP = position.xy * 2.; vA = aFull * smoothstep(.7, 1., uReveal) * solid; vColor = aColor; gl_Position = projectionMatrix * view; }`,
    fragmentShader: `varying vec2 vP; varying float vA; varying vec3 vColor; void main(){ float r = length(vP); if (r > 1.) discard; float a = pow(1. - r, 2.2) * .4 * vA; gl_FragColor = vec4(vColor * a, a);
      #include <colorspace_fragment>
    }` });
  const halo = new THREE.Mesh(hg, hmat); halo.frustumCulled = false; halo.renderOrder = 1; extras.add(halo);

  // ---- what is written on the cubes --------------------------------------------------------------------------------
  let texts = null, handles = [], info = null, nextText = 0;
  function buildTexts() {
    if (texts) { extras.remove(texts.object); texts.dispose(); texts = null; handles = []; }
    if (!info || !assets) return;
    texts = createTextLayer(assets(), { depthTest: true, glyphs: 16384, strings: 1024 });
    const show = { icon: 'icon', title: 'title', both: 'both' }[knobs.cells] || 'both', k = uGrow.value;
    for (let l = 0; l < L; l++) { const s = cubeSide[l] * k;
      handles.push(texts.addCellTitle({ centre: [positions[l * 3], positions[l * 3 + 1], positions[l * 3 + 2]], side: s, text: (info.face ? info.face(l) : info.name(l)) || '', icon: info.icon(l), mono: info.mono ? info.mono(l) : '', show, swap: s * 11, color: INK, iconColor: INK })); }
    extras.add(texts.object);
  }

  const local = new THREE.Vector3(), inv = new THREE.Matrix4(), camL = new THREE.Vector3(); let haveCam = false, viewK = 1.43;
  function cameraLocal(camera, out) {
    viewK = camera.projectionMatrix.elements[5]; camL.copy(camera.position).applyMatrix4(inv); haveCam = true;
    object.updateWorldMatrix(true, false); inv.copy(object.matrixWorld).invert();
    return out.copy(camera.position).applyMatrix4(inv);
  }
  /** is cell l faded out of the way (too large on screen, or where the ship is)? the same numbers as the shader's fade */
  function faded(l, eye, metres) {
    const q = l * 3, far = Math.hypot(positions[q] - eye.x, positions[q + 1] - eye.y, positions[q + 2] - eye.z), s = cubeSide[l] * uGrow.value;
    return s > nearField.value * 2 / viewK * far || (shipRange.value > 0 && (far - s / 2) * metres < shipRange.value * 0.85);
  }
  const ray = { o: new THREE.Vector3(), d: new THREE.Vector3(), p: new THREE.Vector3() };
  const cell = {
    // --- what the shared enter-transition needs ---
    object, inner: INNER, count: L, positions,
    uniforms: { uShellRound: U.uShellRound, uReveal: U.uReveal, uSize: U.uSize },
    setReveal(t) { lead.setReveal(t); },
    setHit(v) { lead.setHit(v); },
    update(dt, time, camera, renderer) {
      lead.update(dt, time, camera, renderer);
      if (!texts || !camera) return;
      texts.object.visible = U.uReveal.value > 0.9;
      if (time >= nextText) {                               // a cube that has faded out of your way takes its text with it
        nextText = time + 0.12; cameraLocal(camera, local); const metres = object.matrixWorld.getMaxScaleOnAxis();
        for (let l = 0; l < L; l++) texts.show(handles[l], !faded(l, local, metres));
      }
      texts.update(camera, innerHeight);
    },
    dispose() { texts?.dispose(); geo.dispose(); mat.dispose(); hg.dispose(); hmat.dispose(); billboard.dispose(); lead.dispose(); },
    // --- extras ---
    cluster, data: D, meta, rows, g, L, cellSize, leaves, kin: [], wall: WALL, round,
    bytes: { get interior() { return D.bytes.meta + D.bytes.bin; }, sharpCount: 0 },
    get textStats() { return texts ? texts.stats : null; },
    cameraLocal,
    /** names and icons of the cells have arrived (textsource.js): { name(l), icon(l) }. Called again when the option changes. */
    setTexts(next) { if (next) info = next; buildTexts(); },
    leafBox: l => ({ centre: Array.from(positions.subarray(l * 3, l * 3 + 3)), side: cubeSide[l] * uGrow.value }),
    /** has an interior-space point left through the membrane? */
    outside: p => (shell ? !shell.contains(ray.p.copy(p).multiplyScalar(INNER), 1.03) : Math.max(Math.abs(p.x), Math.abs(p.y), Math.abs(p.z)) > WALL + 0.02),
    /** World ray -> { index, leaf, distance }: the nearest cube the ray enters */
    pick(worldRay) {
      let best = null;
      object.updateWorldMatrix(true, false); inv.copy(object.matrixWorld).invert();
      ray.o.copy(worldRay.origin).applyMatrix4(inv); ray.d.copy(worldRay.origin).add(worldRay.direction).applyMatrix4(inv).sub(ray.o);
      const metres = object.matrixWorld.getMaxScaleOnAxis(), eye = haveCam ? camL : ray.o;
      for (let l = 0; l < L; l++) {
        const h = cubeSide[l] * uGrow.value / 2; if (faded(l, eye, metres)) continue; let t0 = -Infinity, t1 = Infinity;
        for (let a = 0; a < 3; a++) {
          const o = ray.o.getComponent(a) - positions[l * 3 + a], d = ray.d.getComponent(a);
          if (Math.abs(d) < 1e-12) { if (Math.abs(o) > h) { t0 = Infinity; break; } continue; }
          let u = (-h - o) / d, v = (h - o) / d; if (u > v) [u, v] = [v, u]; t0 = Math.max(t0, u); t1 = Math.min(t1, v);
        }
        if (t0 > t1 || t0 <= 0 || (best && t0 >= best.distance)) continue;
        best = { index: l, leaf: l, distance: t0 };
      }
      return best;
    },
    pickKin: () => null,
    setHover(index) { hoverLeaf.value = index; },
    setField() { nearField.value = knobs.bigLeaf ?? 0.9; },
    /** cells nearer than this many metres are cleared away (0: none): room for the ship flown ahead of you */
    setShipRange(v) { shipRange.value = v; },
    setPointSize() { uGrow.value = grow(); buildTexts(); },
    leafPosition: (l, out = new THREE.Vector3()) => out.set(positions[l * 3], positions[l * 3 + 1], positions[l * 3 + 2]),
  };
  return cell;
}
