/** cell: the inside of one cluster. Wraps the shared createInterior (one per atlas page) so the shared
 *  enter-transition can drive it, and adds what this track needs:
 *    - the cluster's own map: every sampled thumbnail (up to 8 per leaf) at its place in the cluster's fresh UMAP
 *      (or one face per leaf); the bundle's cube is mapped onto a ball so nothing pokes through a round membrane
 *    - sharp cards: real 256 px BL thumbnails range-fetched for the nearest pictures
 *    - landmarks: a soft glow where each kind of image lives (the bundle's interior sub-clusters)
 *    - kin windows: on the membrane, toward each most-similar cluster, a faint window showing that cluster
 *    - hover ring + leaf halo, picking helpers
 *  Everything hangs off one Group, so it inherits the transition's transforms. */
import * as THREE from 'three';
import { createInterior } from 'shared/interior.js';
import { itemMatrix } from 'shared/containers.js';
import { ATLAS_GLSL } from 'shared/thumb-atlas.js';
import { loadInterior, loadRefs, fetchThumb, thumbRef, fetchInfo } from './world.js';

const SHARP_SLOTS = 16, SHARP_CACHE = 72, SHARP_PARALLEL = 4;

/**
 * @param {object} o
 * @param {World} o.world      from loadWorld()
 * @param {object} o.cluster   top.json cluster
 * @param {object} o.item      the top-level item (position, size, axes, basis) the cell sits in
 * @param {Top} o.top          createTop() api (kin lookups)
 * @param {Atlas} o.topAtlas   kin windows sample the neighbours' cells from it
 * @param {boolean} o.round    true when the container is a sphere / ellipsoid
 * @param {object} o.knobs     { inside, pointSize, sharp, kin }
 */
export async function createCell({ world, cluster, item, top, topAtlas, round, knobs, inner: INNER = 0.86, shell = null }) {
  // INNER: interior radius as a fraction of the container (a hull passes the ball inscribed in it); WALL: the
  // container's circumradius in interior units. `shell` (hulls) answers where the real wall is.
  const WALL = 1 / INNER;
  const D = await loadInterior(world, cluster);
  const { meta, xyz, rows } = D, leaves = meta.leaves, g = meta.grid, L = leaves.length, cellSize = 2 / g;
  const refs = { data: null, error: null };
  const refsReady = loadRefs(world, cluster, D.n).then(r => { refs.data = r; return r; }, err => { refs.error = err; console.warn('thumbnail refs unavailable', err.message); return null; });

  // bundle cube -> ball (keeps directions, pulls the corners in) when the membrane is round
  const place = (x, y, z, out, o = 0) => {
    if (round) { const m = Math.max(Math.abs(x), Math.abs(y), Math.abs(z)), len = Math.hypot(x, y, z); const k = len > 1e-6 ? m / len : 1; x *= k; y *= k; z *= k; }
    out[o] = x; out[o + 1] = y; out[o + 2] = z; return out;
  };
  const placeBin = (i, out, o = 0) => place(xyz[i * 3] / 32767, xyz[i * 3 + 1] / 32767, xyz[i * 3 + 2] / 32767, out, o);

  // ---- pictures: which images are shown, where ---------------------------------------------------------------
  const cubes = knobs.inside === 'cubes', faces = knobs.inside === 'leaves' || cubes;
  const itemBin = [], itemLeaf = [], itemTile = [];
  leaves.forEach((leaf, l) => {
    const k = faces ? Math.min(1, leaf.sample.length) : leaf.sample.length;
    for (let j = 0; j < k; j++) { itemBin.push(leaf.sample[j]); itemLeaf.push(l); itemTile.push(leaf.tile + j); }
  });
  const n = itemBin.length, positions = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) placeBin(itemBin[i], positions, i * 3);
  // cubes: a leaf is a cell of the cluster's grid, so its cube sits at the cell's centre
  const leafItem = new Int32Array(leaves.length).fill(-1); itemLeaf.forEach((l, i) => { if (leafItem[l] < 0) leafItem[l] = i; });
  if (cubes) for (let i = 0; i < n; i++) { const cl = leaves[itemLeaf[i]].cell; place(-1 + (cl[0] + 0.5) * cellSize, -1 + (cl[1] + 0.5) * cellSize, -1 + (cl[2] + 0.5) * cellSize, positions, i * 3); }
  // picture size follows the leaf cell, but coarse grids (small clusters, motes: 3³–6³) would give posters: cap the cell at 1/7 of the map
  // Pictures of one leaf sit almost on top of each other in the UMAP (a pile, not a place). Ease them apart until
  // neighbours are about a picture-width from each other; nothing moves further than 1.5 widths from its true spot.
  function easeApart(minDist) {
    const home = positions.slice(), cellOf = v => Math.floor((v + 2) / minDist), grid = new Map();
    for (let pass = 0; pass < 6; pass++) {
      grid.clear();
      for (let i = 0; i < n; i++) { const k = `${cellOf(positions[i * 3])},${cellOf(positions[i * 3 + 1])},${cellOf(positions[i * 3 + 2])}`; (grid.get(k) || grid.set(k, []).get(k)).push(i); }
      for (let i = 0; i < n; i++) {
        const cx = cellOf(positions[i * 3]), cy = cellOf(positions[i * 3 + 1]), cz = cellOf(positions[i * 3 + 2]);
        for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) for (let c = -1; c <= 1; c++) {
          const list = grid.get(`${cx + a},${cy + b},${cz + c}`); if (!list) continue;
          for (const j of list) {
            if (j <= i) continue;
            let dx = positions[j * 3] - positions[i * 3], dy = positions[j * 3 + 1] - positions[i * 3 + 1], dz = positions[j * 3 + 2] - positions[i * 3 + 2];
            let d = Math.hypot(dx, dy, dz); if (d >= minDist) continue;
            if (d < 1e-5) { dx = ((i * 7 + j) % 13) - 6; dy = ((i * 5 + j * 3) % 11) - 5; dz = ((i + j * 7) % 7) - 3; d = Math.hypot(dx, dy, dz) || 1; dx /= d; dy /= d; dz /= d; d = 1e-5; } else { dx /= d; dy /= d; dz /= d; }
            const push = (minDist - d) * 0.5;
            positions[i * 3] -= dx * push; positions[i * 3 + 1] -= dy * push; positions[i * 3 + 2] -= dz * push;
            positions[j * 3] += dx * push; positions[j * 3 + 1] += dy * push; positions[j * 3 + 2] += dz * push;
          }
        }
      }
      for (let i = 0; i < n; i++) {                       // leash
        const dx = positions[i * 3] - home[i * 3], dy = positions[i * 3 + 1] - home[i * 3 + 1], dz = positions[i * 3 + 2] - home[i * 3 + 2], d = Math.hypot(dx, dy, dz), max = minDist * 1.5;
        if (d > max) { const k = max / d; positions[i * 3] = home[i * 3] + dx * k; positions[i * 3 + 1] = home[i * 3 + 1] + dy * k; positions[i * 3 + 2] = home[i * 3 + 2] + dz * k; }
      }
    }
  }
  const baseSize = () => Math.min(cellSize, 2 / 7) * knobs.pointSize * (faces ? 1.7 : 1);

  if (!faces && knobs.ease) easeApart(baseSize() * 0.92);

  const object = new THREE.Group();
  const parts = [];                          // one shared interior per atlas page
  for (let p = 0; p < D.pages.length; p++) {
    const idx = []; for (let i = 0; i < n; i++) if (Math.floor(itemTile[i] / D.perPage) === p) idx.push(i);
    if (!idx.length) { D.pages[p].dispose(); continue; }
    const pos = new Float32Array(idx.length * 3), tiles = new Float32Array(idx.length);
    idx.forEach((i, k) => { pos.set(positions.subarray(i * 3, i * 3 + 3), k * 3); tiles[k] = itemTile[i] % D.perPage; });
    const interior = createInterior({ positions: pos, atlas: D.pages[p], tiles, size: baseSize(), inner: INNER, motes: parts.length ? 0 : 160 + Math.min(240, L) });
    object.add(interior.object); parts.push({ interior, idx });
  }
  const lead = parts[0].interior, U = lead.uniforms;
  const extras = new THREE.Group(); object.add(extras);
  const billboard = new THREE.PlaneGeometry(1, 1);

  // ---- leaves as cubes: one cube per leaf; its size is the cube root of its image count (so volume = count), and its
  // edges glow in proportion to the count. Up to six of the leaf's sampled pictures, one per face.
  const cubeSide = new Float32Array(L), cubeMeshes = [], hoverLeaf = { value: -1 }, nearField = { value: knobs.bigLeaf ?? 0.5 }, shipRange = { value: 0 };   // a cube taller than this share of the screen fades away (see uNear)
  if (cubes) {
    for (const p of parts) p.interior.object.children[0].visible = false;        // the billboards; motes stay
    const sorted = leaves.map(l => l.count).sort((a, b) => a - b), ref = Math.max(1, sorted[Math.floor(sorted.length * 0.95)]);
    const side0 = Math.min(cellSize, 2 / 7) * 0.9;
    const box = new THREE.BoxGeometry(1, 1, 1);
    for (let p = 0; p < D.pages.length; p++) {
      const ids = []; leaves.forEach((leaf, l) => { if (leaf.sample.length && Math.floor(leaf.tile / D.perPage) === p) ids.push(l); });
      if (!ids.length) continue;
      const g = new THREE.InstancedBufferGeometry().copy(box), m = ids.length;
      const centre = new Float32Array(m * 3), sz = new Float32Array(m), tile = new Float32Array(m), k = new Float32Array(m), full = new Float32Array(m), leafId = new Float32Array(m);
      ids.forEach((l, j) => {
        const leaf = leaves[l], f = Math.min(1, leaf.count / ref);
        cubeSide[l] = side0 * Math.max(0.34, Math.cbrt(f));
        centre.set(positions.subarray(leafItem[l] * 3, leafItem[l] * 3 + 3), j * 3); sz[j] = cubeSide[l]; full[j] = f;
        leafId[j] = l; tile[j] = leaf.tile % D.perPage; k[j] = Math.max(1, Math.min(leaf.sample.length, 6, D.perPage - tile[j]));
      });
      for (const [name, arr, w] of [['aCentre', centre, 3], ['aSide', sz, 1], ['aTile', tile, 1], ['aFaces', k, 1], ['aFull', full, 1], ['aLeaf', leafId, 1]]) g.setAttribute(name, new THREE.InstancedBufferAttribute(arr, w));
      g.instanceCount = m;
      // A leaf is a small lit object, not a picture in a frame: bevelled edges that catch a key light, a specular glint,
      // light that spills inward from the edges in proportion to the leaf's image count, and a soft halo behind it.
      const mat = new THREE.ShaderMaterial({
        fog: true, uniforms: { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), ...D.pages[p].uniforms, uReveal: U.uReveal, uTime: U.uTime, uGrow: { value: knobs.pointSize / 0.45 }, uHoverLeaf: hoverLeaf, uNear: nearField, uShip: shipRange },
        vertexShader: /* glsl */`attribute vec3 aCentre; attribute float aSide, aTile, aFaces, aFull, aLeaf; uniform float uReveal, uGrow, uHoverLeaf, uTime, uNear, uShip;
          varying vec2 vUv; varying vec3 vN, vWorld; varying float vViewZ, vFull, vHover; flat varying float vTile, vSolid;
          void main(){ vec3 n = normal; float f = n.x > .5 ? 0. : n.x < -.5 ? 1. : n.y > .5 ? 2. : n.y < -.5 ? 3. : n.z > .5 ? 4. : 5.;
            vTile = aTile + mod(f, aFaces); vUv = uv; vN = normalize(mat3(modelMatrix) * n); vFull = aFull; vHover = step(abs(aLeaf - uHoverLeaf), .5);
            float grow = smoothstep(.45, 1., uReveal - .25 * fract(aTile * .618));
            // too close: a cube thins out and vanishes as its height on screen passes uNear of the screen's height, so you see past it.
            // share = its side / the height of the view at its distance (projectionMatrix[1][1] is 1 / tan(half the field of view))
            float share = aSide * min(uGrow, 1.25) * length(modelViewMatrix[0].xyz) * projectionMatrix[1][1] / (2. * max(1e-4, length((modelViewMatrix * vec4(aCentre, 1.)).xyz)));
            vSolid = 1. - smoothstep(uNear * .7, uNear, share);
            // and nothing where the ship is: a cube whose near side is within uShip metres of you is out of the way
            if (uShip > 0.) vSolid *= smoothstep(uShip * .85, uShip * 1.25, length((modelViewMatrix * vec4(aCentre, 1.)).xyz) - .5 * aSide * min(uGrow, 1.25) * length(modelViewMatrix[0].xyz));
            vec4 world = modelMatrix * vec4(aCentre + position * aSide * min(uGrow, 1.25) * grow * (1. + .07 * vHover), 1.); vWorld = world.xyz;
            vec4 view = viewMatrix * world; vViewZ = -view.z; gl_Position = projectionMatrix * view; }`,
        fragmentShader: /* glsl */`uniform vec3 fogColor; uniform float fogNear, fogFar, uTime; varying vec2 vUv; varying vec3 vN, vWorld; varying float vViewZ, vFull, vHover; flat varying float vTile, vSolid;
          ${ATLAS_GLSL}
          void main(){ if (vSolid < fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715)))) + .001) discard;
            vec2 uv = vec2(vUv.x, 1. - vUv.y); float lod; vec3 pic = atlasBlock(vTile, uv, dFdx(uv), dFdy(uv), lod).rgb;
            vec3 N = normalize(vN), V = normalize(cameraPosition - vWorld), L = normalize(vec3(-.45, .75, .35));
            // tangent frame of the face from derivatives, then tilt the normal outward near an edge: a bevel
            vec3 dpx = dFdx(vWorld), dpy = dFdy(vWorld); vec2 dux = dFdx(vUv), duy = dFdy(vUv);
            vec3 T = normalize(dpx * duy.y - dpy * dux.y), B = normalize(dpy * dux.x - dpx * duy.x);
            vec2 e = min(vUv, 1. - vUv); float d = min(e.x, e.y), bev = 1. - smoothstep(0., .075, d);
            vec3 outward = e.x < e.y ? T * sign(vUv.x - .5) : B * sign(vUv.y - .5);
            vec3 Nb = normalize(N + outward * bev * 1.25);
            float diff = max(dot(Nb, L), 0.), spec = pow(max(dot(reflect(-L, Nb), V), 0.), 28.) * (.25 + .75 * bev), fres = pow(1. - max(dot(N, V), 0.), 3.);
            vec3 col = pic * (.66 + .42 * diff) + vec3(1., .93, .8) * spec * .5;
            col = mix(col, col * vec3(.5, .42, .36) + vec3(.03, .02, .012), bev * (1. - diff) * .7);            // shadowed bevels go dark, lit ones stay bright
            vec3 warm = vec3(1., .66, .3);
            col += warm * vFull * (exp(-d * 16.) * .48 + fres * .25);                                           // light spilling in from the edges: more images, more light
            col += warm * vHover * (exp(-d * 7.) * (.7 + .3 * sin(uTime * 4.)) + .08);
            col = mix(col, fogColor, smoothstep(fogNear, fogFar, vViewZ) * .85);
            gl_FragColor = vec4(col, 1.);
            #include <colorspace_fragment>
          }`,
      });
      // the halo: one soft round sprite behind each leaf, as wide and as bright as the leaf is full
      const hg = new THREE.InstancedBufferGeometry().copy(billboard);
      hg.setAttribute('aCentre', new THREE.InstancedBufferAttribute(centre, 3)); hg.setAttribute('aSide', new THREE.InstancedBufferAttribute(sz, 1)); hg.setAttribute('aFull', new THREE.InstancedBufferAttribute(full, 1)); hg.instanceCount = m;
      const hmat = new THREE.ShaderMaterial({ transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, uniforms: { uReveal: U.uReveal, uNear: nearField },
        vertexShader: `attribute vec3 aCentre; attribute float aSide, aFull; uniform float uReveal, uNear; varying vec2 vP; varying float vA;
          void main(){ vec4 view = modelViewMatrix * vec4(aCentre, 1.); float solid = 1. - smoothstep(uNear * .7, uNear, aSide * length(modelViewMatrix[0].xyz) * projectionMatrix[1][1] / (2. * max(1e-4, length(view.xyz)))); view.xy += position.xy * aSide * (2.1 + 1.6 * aFull) * length(modelMatrix[0].xyz); view.z -= aSide * .6 * length(modelMatrix[0].xyz);
            vP = position.xy * 2.; vA = aFull * smoothstep(.7, 1., uReveal) * solid; gl_Position = projectionMatrix * view; }`,
        fragmentShader: `varying vec2 vP; varying float vA; void main(){ float r = length(vP); if (r > 1.) discard; float a = pow(1. - r, 2.2) * .5 * vA; gl_FragColor = vec4(vec3(1., .62, .28) * a, a);
          #include <colorspace_fragment>
        }` });
      const hmesh = new THREE.Mesh(hg, hmat); hmesh.frustumCulled = false; hmesh.renderOrder = 1; extras.add(hmesh); cubeMeshes.push({ mesh: hmesh, g: hg, mat: hmat });
      const mesh = new THREE.Mesh(g, mat); mesh.frustumCulled = false; extras.add(mesh); cubeMeshes.push({ mesh, g, mat });
    }
    box.dispose();
  }
  const ringSize = { value: 0.1 };

  // ---- leaves: centre, extent, integer cell ---------------------------------------------------------------------
  const leafCentre = new Float32Array(L * 3), leafReach = new Float32Array(L), leafN = new Uint16Array(L);
  for (let i = 0; i < n; i++) { const l = itemLeaf[i]; for (let k = 0; k < 3; k++) leafCentre[l * 3 + k] += positions[i * 3 + k]; leafN[l]++; }
  for (let l = 0; l < L; l++) for (let k = 0; k < 3; k++) leafCentre[l * 3 + k] /= Math.max(1, leafN[l]);
  for (let i = 0; i < n; i++) { const l = itemLeaf[i]; leafReach[l] = Math.max(leafReach[l], Math.hypot(positions[i * 3] - leafCentre[l * 3], positions[i * 3 + 1] - leafCentre[l * 3 + 1], positions[i * 3 + 2] - leafCentre[l * 3 + 2])); }

  // ---- landmarks: where each kind of image lives -------------------------------------------------------------------
  const marks = (meta.landmarks || []).map(lm => {
    const p = place(lm.pos[0], lm.pos[1], lm.pos[2], [0, 0, 0]);
    const mat = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      uniforms: { uRadius: { value: Math.max(0.12, Math.min(0.42, lm.spread * 0.75)) }, uReveal: U.uReveal, uTime: U.uTime, uSeed: { value: lm.count % 17 } },
      vertexShader: `uniform float uRadius; varying vec2 vP; void main(){ vec4 view = modelViewMatrix * vec4(0., 0., 0., 1.);
        view.xy += position.xy * 2. * uRadius * length(modelMatrix[0].xyz); vP = position.xy * 2.; gl_Position = projectionMatrix * view; }`,
      fragmentShader: `uniform float uReveal, uTime, uSeed; varying vec2 vP; void main(){ float r = length(vP); if (r > 1.) discard;
        float a = pow(1. - r, 2.4) * .2 * smoothstep(.6, 1., uReveal) * (.85 + .15 * sin(uTime * .6 + uSeed));
        gl_FragColor = vec4(vec3(1., .62, .34) * a, a);
        #include <colorspace_fragment>
      }`,
    });
    const mesh = new THREE.Mesh(billboard, mat); mesh.position.fromArray(p); mesh.frustumCulled = false; mesh.renderOrder = 1; extras.add(mesh);
    return { mesh, mat, count: lm.count, row: lm.row };
  });

  // ---- kin windows on the membrane ------------------------------------------------------------------------------------
  const kin = [];
  {
    const Minv = itemMatrix(item).invert(), centre = new THREE.Vector3(...item.position), here = top.indexOf(cluster.id);
    const geo = new THREE.PlaneGeometry(2, 2), R = 0.2, zAxis = new THREE.Vector3(), xAxis = new THREE.Vector3(), yAxis = new THREE.Vector3();
    for (const id of (shell && top.wrap ? [] : cluster.neighbours)) {       // a shell's walls are see-through: the real neighbours are out there
      const gi = top.indexOf(id); if (gi === undefined || gi === here) continue;
      const other = top.items[gi];
      const dir = new THREE.Vector3(...other.position).sub(centre).normalize().multiplyScalar(item.size * 50).add(centre).applyMatrix4(Minv).normalize();   // unit-space direction
      const k = round ? 1 : 1 / Math.max(Math.abs(dir.x), Math.abs(dir.y), Math.abs(dir.z));
      const at = shell ? shell.wallAt(dir, new THREE.Vector3()).multiplyScalar(0.96 / INNER) : dir.clone().multiplyScalar(k * (WALL - 0.035));
      const material = new THREE.ShaderMaterial({
        transparent: true, depthWrite: false, side: THREE.DoubleSide,
        uniforms: { ...topAtlas.uniforms, uTile: { value: other.cluster.id }, uTint: { value: new THREE.Color(...other.color) }, uReveal: U.uReveal, uTime: U.uTime,
          uWarm: { value: 0 }, uHover: { value: 0 } },
        vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }`,
        fragmentShader: /* glsl */`uniform float uTile, uReveal, uTime, uWarm, uHover; uniform vec3 uTint; varying vec2 vUv; ${ATLAS_GLSL}
          void main(){ vec2 uv = vec2(vUv.x, 1. - vUv.y); float lod; vec2 q = (vUv - .5) * 2.; float r = length(q); if (r > 1.) discard;
            vec3 col = atlasBlock(uTile, uv * .7 + .15, dFdx(uv) * .7, dFdy(uv) * .7, lod).rgb;
            float body = 1. - smoothstep(.55, .86, r);
            float rim = smoothstep(.5, .8, r) * (1. - smoothstep(.8, 1., r));
            col = mix(col * uTint * 1.5, col, .45) * (.75 + .3 * uHover);
            vec3 glow = mix(mix(uTint, vec3(.7, .78, 1.), .35), vec3(1., .66, .28), uWarm) * (.5 + .5 * uWarm * (.75 + .25 * sin(uTime * 3.)));
            col += glow * rim * (1.1 + uHover);
            float a = (body * (.5 + .25 * uHover + .2 * uWarm) + rim * (.55 + .4 * uWarm)) * smoothstep(.75, 1., uReveal);
            gl_FragColor = vec4(col, a);
            #include <colorspace_fragment>
          }`,
      });
      const mesh = new THREE.Mesh(geo, material); mesh.frustumCulled = false; mesh.renderOrder = 5;
      zAxis.copy(dir).negate(); xAxis.crossVectors(Math.abs(zAxis.y) > 0.98 ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 1, 0), zAxis).normalize(); yAxis.crossVectors(zAxis, xAxis);
      mesh.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(xAxis, yAxis, zAxis)); mesh.position.copy(at); mesh.scale.setScalar(R);
      extras.add(mesh);
      kin.push({ cluster: other.cluster, global: gi, dir, at, radius: R, mesh, uniforms: material.uniforms, geo });
    }
  }

  // ---- sharp cards: real thumbnails for the nearest pictures -------------------------------------------------------
  const cardMat = () => new THREE.ShaderMaterial({
    uniforms: { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), uMap: { value: null }, uAspect: { value: 1 }, uSize: U.uSize },
    fog: true, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -6,
    vertexShader: /* glsl */`uniform float uSize; varying vec2 vUv; varying float vViewZ;
      void main(){ vec4 view = modelViewMatrix * vec4(0., 0., 0., 1.);
        view.xy += position.xy * uSize * 1.06 * length(modelMatrix[0].xyz); vUv = uv; vViewZ = -view.z;
        gl_Position = projectionMatrix * view; }`,
    fragmentShader: /* glsl */`uniform sampler2D uMap; uniform float uAspect; uniform vec3 fogColor; uniform float fogNear, fogFar; varying vec2 vUv; varying float vViewZ;
      void main(){ vec2 q = abs(vUv - .5) - .42; if (length(max(q, 0.)) > .08) discard;
        vec2 uv = vUv - .5; if (uAspect > 1.) uv.y *= uAspect; else uv.x /= uAspect;       // letterbox: the whole picture, true shape
        vec2 e = abs(uv); vec3 paper = vec3(.62, .56, .43);
        vec3 col = (e.x < .46 && e.y < .46) ? texture2D(uMap, uv / .92 + .5).rgb : paper;
        float edge = max(abs(vUv.x - .5), abs(vUv.y - .5));
        col = mix(col, vec3(1., .72, .4), smoothstep(.465, .5, edge) * .4);
        col = mix(col, fogColor, smoothstep(fogNear, fogFar, vViewZ) * .85);
        gl_FragColor = vec4(col, 1.);
        #include <colorspace_fragment>
      }`,
  });
  const slots = Array.from({ length: SHARP_SLOTS }, () => { const m = new THREE.Mesh(billboard, cardMat()); m.frustumCulled = false; m.visible = false; extras.add(m); return { mesh: m, item: -1 }; });
  const cache = new Map();            // item -> { texture, aspect, used } | { pending: true }
  const abort = new AbortController();
  let inflight = 0, sharpBytes = 0, sharpCount = 0, disposed = false, clock = 0, nextScan = 0;
  async function loadSharp(i) {
    cache.set(i, { pending: true }); inflight++;
    try {
      const blob = await fetchThumb(thumbRef(refs.data, itemBin[i]), abort.signal);
      const bmp = await createImageBitmap(blob, { imageOrientation: 'flipY' });
      if (disposed) { bmp.close?.(); return; }
      const texture = new THREE.Texture(bmp); texture.flipY = false; texture.colorSpace = THREE.SRGBColorSpace;
      texture.generateMipmaps = true; texture.minFilter = THREE.LinearMipmapLinearFilter; texture.needsUpdate = true;
      cache.set(i, { texture, aspect: bmp.width / bmp.height, used: clock }); sharpBytes += blob.size; sharpCount++;
      if (cache.size > SHARP_CACHE) {                                         // drop the least recently shown
        let old = -1, t = Infinity; for (const [k, v] of cache) if (v.texture && v.used < t && !slots.some(s => s.item === k)) { old = k; t = v.used; }
        if (old >= 0) { cache.get(old).texture.dispose(); cache.delete(old); }
      }
    } catch (err) { cache.delete(i); if (err.name !== 'AbortError') console.warn('sharp thumbnail unavailable', rows[itemBin[i]], err.message); }
    finally { inflight--; }
  }
  const local = new THREE.Vector3(), inv = new THREE.Matrix4(), near = [];
  const camL = new THREE.Vector3(); let haveCam = false;      // where the camera was, in interior space, last frame: fading is measured from the camera, wherever a ray starts
  let viewK = 1.43;                     // 1 / tan(half the field of view), kept from the last frame for pick()
  function cameraLocal(camera, out) {
    viewK = camera.projectionMatrix.elements[5]; camL.copy(camera.position).applyMatrix4(inv); haveCam = true;
    object.updateWorldMatrix(true, false); inv.copy(object.matrixWorld).invert();
    return out.copy(camera.position).applyMatrix4(inv);
  }
  function scanSharp(camera, pxPerUnit) {
    if (!refs.data) return;
    cameraLocal(camera, local);
    const reach = U.uSize.value * pxPerUnit / 72;       // distance (interior units) inside which a picture is over 72 px on screen
    near.length = 0;
    for (let i = 0; i < n; i++) {
      const d = Math.hypot(positions[i * 3] - local.x, positions[i * 3 + 1] - local.y, positions[i * 3 + 2] - local.z);
      if (d < reach) near.push([d, i]);
    }
    near.sort((a, b) => a[0] - b[0]); near.length = Math.min(near.length, SHARP_SLOTS);
    const want = new Set(near.map(x => x[1]));
    for (const s of slots) if (s.item >= 0 && !want.has(s.item)) { s.item = -1; s.mesh.visible = false; }
    for (const [, i] of near) {
      const c = cache.get(i);
      if (!c) { if (inflight < SHARP_PARALLEL) loadSharp(i); continue; }
      if (!c.texture) continue;
      c.used = clock;
      if (slots.some(s => s.item === i)) continue;
      const s = slots.find(x => x.item < 0); if (!s) break;
      s.item = i; s.mesh.position.set(positions[i * 3], positions[i * 3 + 1], positions[i * 3 + 2]);
      const u = s.mesh.material.uniforms; u.uMap.value = c.texture; u.uAspect.value = c.aspect; s.mesh.visible = true;
    }
  }

  // ---- hover: a ring on the picture, a halo over its leaf -------------------------------------------------------------
  const ring = new THREE.Mesh(billboard, new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, depthTest: false, uniforms: { uSize: ringSize, uTime: U.uTime, uColor: { value: new THREE.Color(1, 0.78, 0.45) } },
    vertexShader: `uniform float uSize; varying vec2 vUv; void main(){ vec4 view = modelViewMatrix * vec4(0., 0., 0., 1.);
      view.xy += position.xy * uSize * 1.5 * length(modelMatrix[0].xyz); vUv = uv; gl_Position = projectionMatrix * view; }`,
    fragmentShader: `uniform float uTime; uniform vec3 uColor; varying vec2 vUv; void main(){ vec2 q = abs(vUv - .5) * 3.; float d = max(q.x, q.y);
      float a = smoothstep(.98, 1.06, d) * (1. - smoothstep(1.1, 1.32, d)) * (.7 + .3 * sin(uTime * 4.)); if (a < .01) discard; gl_FragColor = vec4(uColor, a);
      #include <colorspace_fragment>
    }`,
  }));
  ring.frustumCulled = false; ring.visible = false; ring.renderOrder = 7; extras.add(ring);
  const halo = new THREE.Mesh(billboard, new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending, uniforms: { uRadius: { value: 0.1 }, uWarm: { value: 0 } },
    vertexShader: `uniform float uRadius; varying vec2 vP; void main(){ vec4 view = modelViewMatrix * vec4(0., 0., 0., 1.);
      view.xy += position.xy * 2. * uRadius * length(modelMatrix[0].xyz); vP = position.xy * 2.; gl_Position = projectionMatrix * view; }`,
    fragmentShader: `uniform float uWarm; varying vec2 vP; void main(){ float r = length(vP); if (r > 1.) discard;
      float a = (.1 + .16 * smoothstep(.8, .97, r)) * (1. - smoothstep(.97, 1., r)); gl_FragColor = vec4(mix(vec3(.9, .8, .62), vec3(1., .6, .25), uWarm) * a, a);
      #include <colorspace_fragment>
    }`,
  }));
  halo.frustumCulled = false; halo.visible = false; halo.renderOrder = 6; extras.add(halo);

  const ray = { o: new THREE.Vector3(), d: new THREE.Vector3(), p: new THREE.Vector3() };
  const cell = {
    // --- what the shared enter-transition needs ---
    object, inner: INNER, count: n, positions,
    uniforms: { uShellRound: { get value() { return U.uShellRound.value; }, set value(v) { for (const p of parts) p.interior.uniforms.uShellRound.value = v; } }, uReveal: U.uReveal, uSize: U.uSize },
    setReveal(t) { for (const p of parts) p.interior.setReveal(t); },
    setHit(v) { for (const p of parts) p.interior.setHit(v); },
    update(dt, time, camera, renderer) {
      for (const p of parts) p.interior.update(dt, time, camera, renderer); clock = time;
      if (knobs.sharp && !cubes && camera && time >= nextScan && U.uReveal.value > 0.99) { nextScan = time + 0.2; scanSharp(camera, U.uPxPerUnit.value); }
      if (!knobs.sharp || cubes) for (const s of slots) { s.item = -1; s.mesh.visible = false; }
      for (const k of kin) k.mesh.visible = knobs.kin;
    },
    dispose() {
      disposed = true; abort.abort();
      for (const c of cache.values()) c.texture?.dispose();
      for (const s of slots) s.mesh.material.dispose();
      for (const k of kin) k.mesh.material.dispose(); kin[0]?.geo.dispose();
      for (const m of marks) m.mat.dispose();
      billboard.dispose(); ring.material.dispose(); halo.material.dispose(); for (const c of cubeMeshes) { c.g.dispose(); c.mat.dispose(); }
      for (const p of parts) p.interior.dispose();
    },
    // --- extras ---
    cluster, data: D, meta, rows, refs, refsReady, info: (i, signal) => fetchInfo(world, cluster, i, signal), g, L, cellSize, leaves, kin, marks, wall: WALL, round, itemLeaf, itemBin,
    bytes: { get interior() { return D.bytes.meta + D.bytes.bin; }, get refs() { return refs.data ? refs.data.bytes : 0; }, get sharp() { return sharpBytes; }, get sharpCount() { return sharpCount; } },
    cameraLocal,
    /** the aimed leaf's cube in interior space ({ centre: [x, y, z], side }), or null when leaves are not drawn as cubes */
    leafBox: l => (cubes && cubeSide[l] > 0 ? { centre: Array.from(positions.subarray(leafItem[l] * 3, leafItem[l] * 3 + 3)), side: cubeSide[l] * Math.min(knobs.pointSize / 0.45, 1.25) * 1.07 } : null),      // as drawn while aimed at (the size knob, and the 7% it swells)
    /** the image of the interior atlas page that holds tile `t`, and the tile's place on it in pixels */
    tileImage: t => { const pg = D.pages[Math.floor(t / D.perPage)], k = t % D.perPage, px = pg.blockPx; return { image: pg.texture.image, x: (k % pg.cols) * px, y: Math.floor(k / pg.cols) * px, px }; },
    object,
    /** has an interior-space point left through the membrane? */
    outside: p => (shell ? !shell.contains(ray.p.copy(p).multiplyScalar(INNER), 1.03) : (round ? p.length() : Math.max(Math.abs(p.x), Math.abs(p.y), Math.abs(p.z))) > WALL + 0.02),
    /** World ray -> { index (picture), leaf, distance } */
    pick(worldRay) {
      let best = null;
      if (cubes) {                                          // ray against each leaf's cube (slabs), in interior units
        object.updateWorldMatrix(true, false); inv.copy(object.matrixWorld).invert();
        ray.o.copy(worldRay.origin).applyMatrix4(inv); ray.d.copy(worldRay.origin).add(worldRay.direction).applyMatrix4(inv).sub(ray.o);
        const metres = object.matrixWorld.getMaxScaleOnAxis();
        const tooBig = nearField.value * 2 / (viewK * Math.min(knobs.pointSize / 0.45, 1.25));        // side / distance at which a cube has faded out completely: only then can it no longer be aimed at (the same numbers as the shader's fade)
        for (let l = 0; l < L; l++) {
          const h = cubeSide[l] / 2; if (!h) continue; let t0 = -Infinity, t1 = Infinity;
          const q = leafItem[l] * 3, eye = haveCam ? camL : ray.o, far = Math.hypot(positions[q] - eye.x, positions[q + 1] - eye.y, positions[q + 2] - eye.z); if (cubeSide[l] > tooBig * far || (shipRange.value > 0 && (far - cubeSide[l] * Math.min(knobs.pointSize / 0.45, 1.25) / 2) * metres < shipRange.value * 0.85)) continue;
          for (const a of ['x', 'y', 'z']) {
            const c = positions[leafItem[l] * 3 + (a === 'x' ? 0 : a === 'y' ? 1 : 2)], o = ray.o[a] - c, d = ray.d[a];
            if (Math.abs(d) < 1e-12) { if (Math.abs(o) > h) { t0 = Infinity; break; } continue; }
            let u = (-h - o) / d, v = (h - o) / d; if (u > v) [u, v] = [v, u]; t0 = Math.max(t0, u); t1 = Math.min(t1, v);
          }
          if (t0 > t1 || t0 <= 0 || (best && t0 >= best.distance)) continue;
          best = { index: leafItem[l], leaf: l, distance: t0 };
        }
        return best;
      }
      for (const p of parts) { const h = p.interior.pick(worldRay); if (h && (!best || h.distance < best.distance)) best = { index: p.idx[h.index], distance: h.distance }; }
      if (best) best.leaf = itemLeaf[best.index];
      return best;
    },
    /** the kin window a world ray lands on, if any */
    pickKin(worldRay) {
      object.updateWorldMatrix(true, false); inv.copy(object.matrixWorld).invert();
      ray.o.copy(worldRay.origin).applyMatrix4(inv); ray.d.copy(worldRay.origin).add(worldRay.direction).applyMatrix4(inv).sub(ray.o);
      let best = null, bt = Infinity;
      for (const k of kin) {
        const dn = ray.d.dot(k.dir); if (dn <= 1e-6) continue;
        const t = ray.p.copy(k.at).sub(ray.o).dot(k.dir) / dn; if (t <= 0 || t >= bt) continue;
        if (ray.p.copy(ray.o).addScaledVector(ray.d, t).distanceTo(k.at) < k.radius * 1.15) { best = k; bt = t; }
      }
      return best;
    },
    setHover(index) {
      ring.visible = index >= 0 && !cubes; halo.visible = index >= 0 && !faces; hoverLeaf.value = cubes && index >= 0 ? itemLeaf[index] : -1;   // a hovered cube lights up itself
      if (index < 0) return;
      ring.position.set(positions[index * 3], positions[index * 3 + 1], positions[index * 3 + 2]);
      ringSize.value = cubes ? cubeSide[itemLeaf[index]] * 1.05 : U.uSize.value;
      const l = itemLeaf[index]; halo.position.set(leafCentre[l * 3], leafCentre[l * 3 + 1], leafCentre[l * 3 + 2]);
      halo.material.uniforms.uRadius.value = leafReach[l] + U.uSize.value * 0.85;
    },
    setHaloWarm(v) { halo.material.uniforms.uWarm.value = v; },
    /** the see-through field follows the leaf spacing knob */
    setField() { nearField.value = knobs.bigLeaf ?? 0.5; },
    /** leaves nearer than this many metres are cleared away (0: none): room for the ship flown ahead of you */
    setShipRange(v) { shipRange.value = v; },
    setPointSize() { const s = baseSize(); for (const p of parts) { p.interior.uniforms.uSize.value = s; p.interior.uniforms.uSizeStart.value = s * 1.6; } },
    leafPosition: (l, out = new THREE.Vector3()) => out.set(leafCentre[l * 3], leafCentre[l * 3 + 1], leafCentre[l * 3 + 2]),
    /** where image i (index into the cluster's points) sits, in interior units */
    pointPosition(i, out = new THREE.Vector3()) {
      const shown = itemBin.indexOf(i);                     // a pictured image is where its picture was eased to
      if (shown >= 0) return out.set(positions[shown * 3], positions[shown * 3 + 1], positions[shown * 3 + 2]);
      const a = placeBin(i, [0, 0, 0]); return out.set(a[0], a[1], a[2]);
    },
    /** Chebyshev distance between two leaves' grid cells */
    leafCells: (a, b) => Math.max(Math.abs(leaves[a].cell[0] - leaves[b].cell[0]), Math.abs(leaves[a].cell[1] - leaves[b].cell[1]), Math.abs(leaves[a].cell[2] - leaves[b].cell[2])),
  };
  return cell;
}
