/** ship: a small craft you fly from behind (third person). It hangs in front of the camera, a little below the line of
 *  sight, banks into turns and tips with the nose, and its engines brighten with speed. It is drawn in the scene, so
 *  things nearer than it hide it. Does not own flight or what happens on contact: main.js asks `reach` how far ahead
 *  of the camera its nose is and breaches whatever that touches. */
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';


// The research vessel: generated with Tripo3D (text to model P2-20260801, 5,060 triangles;
// records in gsv:/data2/hunt-lab/ship/). Its long axis is x, nose toward +x, about 1 unit long.
const MODEL = new URL('./assets/research-ship-lite.glb', import.meta.url).href, LENGTH_M = 3.4;

export function createShip({ camera, scene }) {
  const group = new THREE.Group(), body = new THREE.Group(); group.add(body);
  const hull = new THREE.MeshLambertMaterial({ color: 0xcfd6dc, flatShading: true }), dark = new THREE.MeshLambertMaterial({ color: 0x39424d, flatShading: true }), trim = new THREE.MeshLambertMaterial({ color: 0xffa13a, flatShading: true });
  const add = (geo, mat, x, y, z, rx = 0, ry = 0, rz = 0) => { const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); m.rotation.set(rx, ry, rz); body.add(m); return m; };
  add(new THREE.ConeGeometry(0.42, 2.6, 6), hull, 0, 0, -0.5, -Math.PI / 2);                     // nose and fuselage, pointing away from you
  add(new THREE.BoxGeometry(0.62, 0.34, 1.5), hull, 0, 0, 0.75);
  add(new THREE.BoxGeometry(0.3, 0.2, 0.7), dark, 0, 0.24, 0.1);                                    // canopy
  for (const sx of [-1, 1]) {
    const wing = new THREE.Shape(); wing.moveTo(0, 0); wing.lineTo(1.9, 0.75); wing.lineTo(1.9, 1.15); wing.lineTo(0, 1.3); wing.closePath();
    const w = add(new THREE.ExtrudeGeometry(wing, { depth: 0.07, bevelEnabled: false }), hull, sx * 0.26, -0.03, 0.15, Math.PI / 2, 0, 0); w.scale.x = sx;
    add(new THREE.BoxGeometry(0.08, 0.5, 0.6), trim, sx * 2.05, 0.12, 1.15);                        // wing-tip fins
    add(new THREE.CylinderGeometry(0.16, 0.2, 0.9, 8), dark, sx * 0.5, -0.02, 1.35, Math.PI / 2);   // engines
  }
  const drawn = body.children.slice();                 // the built-in craft: shown until the model arrives, and if it never does
  // Soft exhaust seen down the nozzle. The core stays white as the plume
  // stretches on acceleration, without a full-frame bloom pass.
  const glowMat = new THREE.ShaderMaterial({
    transparent: true, blending: THREE.AdditiveBlending, depthWrite: false,
    uniforms: { power: { value: 0 } },
    vertexShader: `varying vec2 vUv;
      void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }`,
    fragmentShader: `varying vec2 vUv; uniform float power;
      void main() {
        vec2 p = vUv * 2. - 1.;
        float r2 = dot(p, p);
        float core = exp(-32. * r2);
        float haze = max(0., exp(-4.8 * r2) - .01);
        gl_FragColor = vec4(vec3(.18,.68,1.) * haze + vec3(.85,1.,1.) * core, .72 + .28 * power);
      }`,
  });
  const nozzle = new THREE.PlaneGeometry(1.5, 1.5);
  const flames = [-1, 1].map(sx => { const f = new THREE.Mesh(nozzle, glowMat); f.position.set(sx * .5, -.02, 1.85); body.add(f); return f; });
  const flameZ = { v: 1.8 };
  // The base-colour-only model keeps the same geometry at 316 KiB.
  new GLTFLoader().load(MODEL, g => {
    const m = g.scene, box = new THREE.Box3().setFromObject(m), size = box.getSize(new THREE.Vector3()), mid = box.getCenter(new THREE.Vector3());
    const holder = new THREE.Group(); m.position.sub(mid); holder.add(m); holder.rotation.y = Math.PI / 2; holder.scale.setScalar(LENGTH_M / size.x);      // +x (its nose) to -z (ahead of you)
    m.traverse(o => { if (o.isMesh) { o.frustumCulled = false; if (o.material?.map) o.material = new THREE.MeshBasicMaterial({ map: o.material.map, fog: false, color: new THREE.Color(1.15, 1.15, 1.15) });   /* drawn as painted, a touch brighter */ } });      // drawn as painted: its texture already carries its shading, and there is no environment here for a metal to reflect
    for (const d of drawn) d.visible = false; body.add(holder);
    // the engine nozzles, measured on the mesh: the stern ends of the two nacelles, at 0.39 of the length either side, 0.112 below the middle, radius 0.062
    flames.forEach((f, i) => { f.visible = true; f.position.x = (i ? 1 : -1) * LENGTH_M * 0.39; f.position.y = -LENGTH_M * 0.112; f.userData.wide = LENGTH_M * 0.062 / 0.15 * 0.9; }); flameZ.v = LENGTH_M * 0.485;
  }, undefined, err => console.warn('ship model unavailable, keeping the built-in craft', err?.message || err));
  // its own light, so it reads the same wherever you are (nothing else in the scene uses lights)
  const sun = new THREE.DirectionalLight(0xfff4e0, 2.2), sky = new THREE.HemisphereLight(0x9fd0ff, 0x1a1410, 1.1); sun.position.set(-2, 4, 3);
  const AHEAD = 11, BELOW = 2.1, LENGTH = 3;
  group.position.set(0, -BELOW, -AHEAD); group.visible = false; camera.add(group, sun); sun.target = group; scene.add(sky);
  // the laser: a beam from the nose to whatever the ship points at, drawn only while there is something there
  const beamMat = new THREE.MeshBasicMaterial({ color: 0xff7a3a, transparent: true, opacity: 0.95, blending: THREE.AdditiveBlending, depthWrite: false, fog: false });
  const haloMat = new THREE.MeshBasicMaterial({ color: 0xff4a1c, transparent: true, opacity: 0.28, blending: THREE.AdditiveBlending, depthWrite: false, fog: false });
  const unit = new THREE.CylinderGeometry(1, 1, 1, 6, 1, true); unit.rotateX(Math.PI / 2); unit.translate(0, 0, 0.5);             // from the origin, one unit along +z (the way lookAt points an object)
  const beam = new THREE.Group(), core = new THREE.Mesh(unit, beamMat), halo = new THREE.Mesh(unit, haloMat), spot = new THREE.Mesh(new THREE.SphereGeometry(1, 10, 8), beamMat);
  beam.add(core, halo); beam.visible = false; spot.visible = false; for (const m of [core, halo, spot]) { m.frustumCulled = false; m.renderOrder = 8; } camera.add(beam, spot);
  const NOSE = new THREE.Vector3(0, -2.1, -11 - 1.9), target = new THREE.Vector3(), local = new THREE.Vector3(); let lit = false;
  const last = new THREE.Quaternion().copy(camera.quaternion), lastPos = camera.position.clone(), d = new THREE.Quaternion(), e = new THREE.Euler(); let roll = 0, pitch = 0, yaw = 0, thrust = 0;
  return {
    object: group,
    /** how far ahead of the camera the nose is */
    reach: AHEAD + LENGTH * 0.6,
    setVisible(v) { group.visible = v; sun.visible = v; sky.visible = v; if (!v) { lit = false; beam.visible = spot.visible = false; } },
    /** where the laser leaves the ship (world), and the way it points: straight ahead */
    aim(ray) { camera.updateWorldMatrix(true, false); ray.origin.copy(NOSE).applyMatrix4(camera.matrixWorld); camera.getWorldDirection(ray.direction); return ray; },
    /** point the laser at a place in the world, or (null) switch it off */
    setLaser(point) { lit = !!point && group.visible; if (lit) target.copy(point); else beam.visible = spot.visible = false; },
    get visible() { return group.visible; },
    update(dt, time) {
      if (!group.visible || dt <= 0) return;
      d.copy(last).invert().multiply(camera.quaternion); e.setFromQuaternion(d, 'YXZ'); last.copy(camera.quaternion);          // how you turned this frame
      const speed = camera.position.distanceTo(lastPos) / dt; lastPos.copy(camera.position);
      const k = Math.min(1, dt * 7), turn = Math.max(-1, Math.min(1, e.y / dt * 0.55)), nose = Math.max(-1, Math.min(1, e.x / dt * 0.45));
      roll += (turn * 0.75 - roll) * k; yaw += (turn * 0.3 - yaw) * k; pitch += (nose * 0.4 - pitch) * k; thrust += (Math.min(1, speed / 240) - thrust) * Math.min(1, dt * 4);
      // Limit the wingspan in portrait while keeping the flight ray and contact range fixed.
      body.scale.setScalar(Math.min(1, camera.aspect * 1.42));
      body.rotation.set(pitch, yaw, roll);
      body.position.set(-yaw * 1.4, Math.sin(time * 1.3) * 0.05 + pitch * 0.8, 0);                 // it slides a little into the turn, and never sits quite still
      for (const f of flames) {
        const width = (f.userData.wide || 1) * (1 + .16 * thrust + .025 * Math.sin(time * 24 + f.position.x));
        f.scale.set(width, width * (1 + .75 * thrust), 1);
        f.position.z = flameZ.v + .08 + .55 * thrust;
      }
      glowMat.uniforms.power.value = thrust;
      if (lit) {                                           // redrawn every frame from the nose to the place, in the camera's own space
        camera.updateWorldMatrix(true, false); local.copy(target); camera.worldToLocal(local);
        const len = local.distanceTo(NOSE); beam.position.copy(NOSE); beam.lookAt(target); const flick = 0.85 + 0.15 * Math.sin(time * 47);        // (lookAt takes a place in the world)
        core.scale.set(0.021, 0.021, len); halo.scale.set(0.12 * flick, 0.12 * flick, len); beam.visible = len > 0.5;
        spot.position.copy(local); spot.scale.setScalar(Math.max(0.12, len * 0.006) * flick); spot.visible = beam.visible;
      }
    },
    dispose() { camera.remove(group, sun); scene.remove(sky); },
  };
}
