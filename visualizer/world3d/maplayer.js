/** maplayer: the original map of all 1,080,814 images under the clusters, in the same coordinates as the hulls
 *  (layout 'map'). Two layers, each one draw, each loaded only when first switched on:
 *    points   every image as a dot (or a uniform sample: the file is in random order, so a prefix is a sample)
 *    grid     the game's 160^3 grid: one small cube per occupied voxel, brighter where it holds more images
 *  Both take their colour from one palette row per cluster, and the cluster under the aim lights up, which is how
 *  you see where a cluster's images really are compared with its hull. Does not own picking. */
import * as THREE from 'three';
import { loadMapPoints, loadMapGrid } from './world.js';

export function createMapLayers({ world, state, colors, mono, scale, onError }) {
  const object = new THREE.Group();
  const K = world.clusters.length, pal = new Float32Array(K * 4);
  const ink = [0.86, 0.84, 0.8];
  colors.forEach((c, i) => pal.set(mono ? [...ink, 1] : [...c, 1], i * 4));
  const palTex = new THREE.DataTexture(pal, K, 1, THREE.RGBAFormat, THREE.FloatType); palTex.needsUpdate = true;
  const shared = { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), uPal: { value: palTex }, uHot: { value: -1 }, uPx: { value: 800 }, uFade: { value: 1 } };
  let points = null, grid = null, wantPoints = false, wantGrid = false, disposed = false;

  function buildPoints(d) {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(d.xyz, 3, true));          // normalised int16 -> [-1, 1]
    g.setAttribute('aLabel', new THREE.BufferAttribute(d.label, 1));
    const mat = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, fog: true,
      uniforms: { ...shared, uSize: { value: 1 }, uAlpha: { value: 0.5 } },
      vertexShader: /* glsl */`attribute float aLabel; uniform sampler2D uPal; uniform float uHot, uPx, uSize; varying vec3 vColor; varying float vHot, vViewZ;
        void main(){ vec4 view = modelViewMatrix * vec4(position, 1.); vViewZ = -view.z;
          vHot = step(abs(aLabel - uHot), .5);
          vColor = texelFetch(uPal, ivec2(int(aLabel + .5), 0), 0).rgb;
          float w = uSize * length(modelMatrix[0].xyz) * .0016;                    // a dot is 1/1250 of the map wide
          gl_PointSize = clamp(w * uPx / max(.1, -view.z), 1.2, 7.) * (1. + .5 * vHot);
          gl_Position = projectionMatrix * view; }`,
      fragmentShader: /* glsl */`uniform float uAlpha, uHot, uFade; uniform vec3 fogColor; uniform float fogNear, fogFar; varying vec3 vColor; varying float vHot, vViewZ;
        void main(){ float r = length(gl_PointCoord - .5) * 2.; if (r > 1.) discard;
          float dim = uHot >= 0. ? mix(.35, 1., vHot) : 1.;                           // aiming at a cluster quiets the rest
          vec3 c = mix(vColor, vec3(1., .72, .36), vHot);
          float a = (1. - r * r) * uAlpha * uFade * dim * (1. + 1.5 * vHot) * (1. - .35 * smoothstep(fogNear, fogFar, vViewZ));
          gl_FragColor = vec4(c * a, a);
          #include <colorspace_fragment>
        }`,
    });
    const mesh = new THREE.Points(g, mat); mesh.frustumCulled = false; mesh.scale.setScalar(scale); mesh.renderOrder = 1;
    return { mesh, mat, n: d.n, dispose() { g.dispose(); mat.dispose(); } };
  }

  function buildGrid(d) {
    const g = new THREE.InstancedBufferGeometry().copy(new THREE.BoxGeometry(1, 1, 1));
    const centre = new Float32Array(d.m * 3), full = new Float32Array(d.m), label = new Float32Array(d.m);
    let top = 1; for (let i = 0; i < d.m; i++) top = Math.max(top, d.count[i]);
    for (let i = 0; i < d.m; i++) {
      for (let a = 0; a < 3; a++) centre[i * 3 + a] = (d.xyz[i * 3 + a] + 0.5) / 160 * 2 - 1;
      full[i] = Math.log(1 + d.count[i]) / Math.log(1 + top); label[i] = d.label[i];
    }
    g.setAttribute('aCentre', new THREE.InstancedBufferAttribute(centre, 3)); g.setAttribute('aFull', new THREE.InstancedBufferAttribute(full, 1));
    g.setAttribute('aLabel', new THREE.InstancedBufferAttribute(label, 1)); g.instanceCount = d.m;
    const mat = new THREE.ShaderMaterial({
      fog: true, uniforms: { ...shared, uCell: { value: 2 / 160 } },
      vertexShader: /* glsl */`attribute vec3 aCentre; attribute float aFull, aLabel; uniform sampler2D uPal; uniform float uHot, uCell, uFade; varying vec3 vColor, vN; varying float vHot, vViewZ, vFull;
        void main(){ vHot = step(abs(aLabel - uHot), .5); vFull = aFull; vN = normal;
          vColor = texelFetch(uPal, ivec2(int(aLabel + .5), 0), 0).rgb;
          vec4 view = modelViewMatrix * vec4(aCentre + position * uCell * (.45 + .5 * aFull) * smoothstep(0., 1., clamp(uFade * 1.5 - .5 * fract(aCentre.x * 37.7 + aCentre.y * 91.3), 0., 1.)), 1.); vViewZ = -view.z;   // fuller voxels are bigger
          gl_Position = projectionMatrix * view; }`,
      fragmentShader: /* glsl */`uniform float uHot; uniform vec3 fogColor; uniform float fogNear, fogFar; varying vec3 vColor, vN; varying float vHot, vViewZ, vFull;
        void main(){ float l = .62 + .38 * max(dot(normalize(vN), normalize(vec3(-.45, .75, .35))), 0.);
          float dim = uHot >= 0. ? mix(.45, 1., vHot) : 1.;
          vec3 c = mix(vColor * (.25 + .75 * vFull), vec3(1., .72, .36), vHot) * l * dim;
          gl_FragColor = vec4(mix(c, fogColor, smoothstep(fogNear, fogFar, vViewZ)), 1.);
          #include <colorspace_fragment>
        }`,
    });
    const mesh = new THREE.Mesh(g, mat); mesh.frustumCulled = false; mesh.scale.setScalar(scale);
    return { mesh, mat, m: d.m, dispose() { g.dispose(); mat.dispose(); } };
  }

  const api = {
    object,
    get pointsShown() { return points && points.mesh.visible ? points.mesh.geometry.drawRange.count : 0; },
    get voxels() { return grid && grid.mesh.visible ? grid.m : 0; },
    /** read the knobs: which layers are on, how many points */
    apply() {
      const share = { off: 0, '100k': 100000, '300k': 300000, all: Infinity }[state.points] ?? 0;
      if (share && !points && !wantPoints) { wantPoints = true;
        loadMapPoints(world).then(d => { if (disposed) return; points = buildPoints(d); object.add(points.mesh); api.apply(); }, err => onError?.('map points', err)); }
      if (state.grid && !grid && !wantGrid) { wantGrid = true;
        loadMapGrid(world).then(d => { if (disposed) return; grid = buildGrid(d); object.add(grid.mesh); api.apply(); }, err => onError?.('map grid', err)); }
      if (points) {
        const n = Math.min(points.n, share); points.mesh.visible = n > 0; points.mesh.geometry.setDrawRange(0, n);
        // fewer points are drawn larger and brighter so the map keeps the same weight on screen
        const k = Math.sqrt(points.n / Math.max(1, n)); points.mat.uniforms.uSize.value = Math.min(2.2, 0.8 * Math.sqrt(k)) * state.dot; points.mat.uniforms.uAlpha.value = Math.min(0.9, 0.32 * Math.sqrt(k));
      }
      if (grid) grid.mesh.visible = state.grid;
    },
    setHot(i) { shared.uHot.value = i; },
    /** 1 = fully shown, 0 = gone (points fade, grid cubes shrink away) */
    setFade(v) { shared.uFade.value = v; object.visible = v > 0.002; },
    update(pxPerUnit) { shared.uPx.value = pxPerUnit; },
    dispose() { disposed = true; points?.dispose(); grid?.dispose(); palTex.dispose(); },
  };
  return api;
}
