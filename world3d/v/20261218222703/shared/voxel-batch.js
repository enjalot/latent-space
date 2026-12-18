/** Static outer shells. Keep one 16-byte record per exposed square and one
 * row of parameters per room. Animated breach shells use the full geometry.
 * Group by room and normal so visibility changes only require copying ranges. */
import * as THREE from 'three';

export const BATCH_VERT = /* glsl */`
attribute vec4 aFace;
uniform sampler2D uRooms;
void main() {
  int item = int(aFace.z), face = int(aFace.y) % 8;
  vec4 room = texelFetch(uRooms, ivec2(item, 0), 0);
  vec4 paint = texelFetch(uRooms, ivec2(item, 1), 0);
  vec4 style = texelFetch(uRooms, ivec2(item, 2), 0);
  vec3 n = vec3(0.);
  n[face / 2] = (face % 2 == 0) ? 1. : -1.;
  vec3 tx = abs(n.y) > .5 ? vec3(1., 0., 0.) : cross(vec3(0., 1., 0.), n);
  vec3 corner = n * .5 + tx * position.x + cross(n, tx) * position.y;
  vec3 cell = mod(floor(aFace.x / vec3(65536., 256., 1.)), 256.);
  vec3 p = room.xyz + (cell + .5 - style.x * .5 + corner * uShrink) * room.w;
  vec4 world = modelMatrix * vec4(p, 1.);
  vWorld = world.xyz; vN = normalize(mat3(modelMatrix) * n); vUv = uv;
  vTile = style.y; vFull = floor(aFace.y / 8.) / 255.; vGlow = paint.a; vColor = paint.rgb;
  vFx = style.zw; vHot = step(abs(aFace.z - uHot), .5); vEdgeGlow = 0.;
  float f = dot(n, vec3(1., 2., 3.)) + 3.;
  vSub = floor(fract(sin(aFace.w * 91.7 + f * 13.1) * 43758.5453) * 4096.);
  vec4 view = viewMatrix * world; vViewZ = -view.z; gl_Position = projectionMatrix * view;
}`;

export function createVoxelBatch(items, atlas, tileOf, geometry, hidden) {
  const n = items.length, rooms = new Float32Array(n * 12);
  const texture = new THREE.DataTexture(rooms, n, 3, THREE.RGBAFormat, THREE.FloatType);
  texture.needsUpdate = true;
  const ranges = new Array(n * 6);
  let count = 0;
  items.forEach((it, i) => {
    const { cells, g } = it.vox, tile = tileOf(it, i);
    rooms.set([...it.position, 2 * it.size / g], i * 4);
    rooms.set([...it.color, it.glow], (n + i) * 4);
    rooms.set([g, atlas.firstBlock(tile), ...(it.fx || [1, 0])], (2 * n + i) * 4);
    // A one-cell empty border removes the need for six boundary tests.
    const w = g + 2, occupied = new Uint8Array(w ** 3);
    const index = k => ((cells[k] + 1) * w + cells[k + 1] + 1) * w + cells[k + 2] + 1;
    for (let k = 0; k < cells.length; k += 4) occupied[index(k)] = 1;
    const delta = [w*w, -w*w, w, -w, 1, -1];
    const faces = delta.map(() => []);
    for (let k = 0; k < cells.length; k += 4) {
      const at = index(k), xyz = cells[k] * 65536 + cells[k+1] * 256 + cells[k+2];
      const seed = ((k / 4 + it.seed * 131) * 0.61803398875) % 1;
      for (let f = 0; f < 6; f++) if (!occupied[at + delta[f]]) {
        faces[f].push(xyz, cells[k+3] * 8 + f, i, seed);
        count++;
      }
    }
    for (let f = 0; f < 6; f++) ranges[i * 6 + f] = new Float32Array(faces[f]);
  });
  const attr = new THREE.InstancedBufferAttribute(new Float32Array(count * 4), 4);
  geometry.setAttribute('aFace', attr.setUsage(THREE.DynamicDrawUsage));
  geometry.instanceCount = 0;
  const frustum = new THREE.Frustum(), matrix = new THREE.Matrix4(), eye = new THREE.Vector3(), sphere = new THREE.Sphere();
  const visible = new Uint8Array(n);
  return {
    texture, count,
    setFx(i, alpha, lit) {
      const k = (2 * n + i) * 4;
      rooms[k + 2] = alpha; rooms[k + 3] = lit; texture.needsUpdate = true;
    },
    update(camera, object, sharp) {
      object.updateWorldMatrix(true, false);
      eye.copy(camera.position).applyMatrix4(matrix.copy(object.matrixWorld).invert());
      matrix.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse).multiply(object.matrixWorld);
      frustum.setFromProjectionMatrix(matrix);
      let dirty = false;
      for (let i = 0; i < n; i++) {
        const it = items[i], p = it.position;
        sphere.center.fromArray(p); sphere.radius = it.bound;
        const show = !hidden[i] && it.fx?.[0] !== 0 && frustum.intersectsSphere(sphere);
        const replacement = sharp.get(i);
        if (replacement) replacement.object.visible = show;
        let mask = 0;
        if (show && !replacement) {
          // Outside an axis slab, all faces pointing away are back-facing.
          for (let a = 0; a < 3; a++) {
            const d = eye.getComponent(a) - p[a];
            mask |= (d > it.size ? 1 : d < -it.size ? 2 : 3) << (2 * a);
          }
        }
        if (mask !== visible[i]) { visible[i] = mask; dirty = true; }
      }
      if (!dirty) return;
      let end = 0;
      for (let i = 0; i < n; i++) if (visible[i]) {
        for (let f = 0; f < 6; f++) if (visible[i] & (1 << f)) {
          const range = ranges[i * 6 + f];
          attr.array.set(range, end); end += range.length;
        }
      }
      geometry.instanceCount = end / 4;
      if (end) { attr.clearUpdateRanges(); attr.addUpdateRange(0, end); attr.needsUpdate = true; }
    },
  };
}
