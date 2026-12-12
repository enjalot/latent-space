/** enter-transition: shrink -> breach -> reveal as one scrubbable timeline (t: 0 outside .. 1 inside).
 *
 *  The player never moves during the transition: the *world* (stage.worldRoot) scales up and slides so the
 *  target grows from object to landscape to sky, while fog (in player units) turns its neighbours into
 *  giant fading silhouettes. The interior is real geometry sitting inside the shell, so a hole in the shell
 *  shows it through ordinary depth testing: no stencil, no render target, no second pass.
 *
 *  Treatments: 'breach' (membrane bulges, tears open around the entry point, rim light),
 *              'peel'   (mosaic tiles shrink away from the entry point while the interior's thumbnails lift
 *                        off the shell and fly to their places),
 *              'dive'   (no surface effect: the shell dithers away as you pass),
 *              'tunnel' (a streaked passage hides the swap; holds as long as loading needs),
 *              'fade'   (reduced motion: no travel, a short warm dip).
 */
import * as THREE from 'three';
import { itemMatrix } from './containers.js';

const ease = t => t * t * (3 - 2 * t);
const sstep = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
export const TREATMENTS = ['breach', 'peel', 'dive', 'tunnel', 'fade'];

/**
 * @param {object} o
 * @param {Stage} o.stage                 from createStage(): uses scene, camera, worldRoot, setMood
 * @param {Containers} o.containers       from createContainers(); its object must sit in worldRoot untransformed
 * @param {{index:number, point:THREE.Vector3, local:THREE.Vector3}} o.hit   from containers.pick()
 * @param {() => Promise<Interior>|Interior} o.interior   builder; the timeline holds before the reveal until it resolves
 * @param {'breach'|'peel'|'dive'|'tunnel'|'fade'} [o.treatment='breach']
 * @param {number} [o.duration=1.5]       seconds to enter; exit takes exitFactor * duration
 * @param {number} [o.exitDistance]     where the exit ends, in container half-sizes outside the wall. Default: 2.6, or the
 *                                        largest smaller step that is not inside (or within 8% of) a neighbouring container
 * @param {number} [o.scale=6]            how much bigger the world is once inside (the player is 1/scale as big)
 * @returns {{t, state, ready, play(), reverse(), scrub(t), update(dt, time), onState(cb), dispose()}}
 *   state: 'outside' | 'entering' | 'inside' | 'exiting'. Call update() every frame (before rendering).
 */
export function createEnterTransition({ stage, containers, hit, interior: buildInterior, treatment = 'breach', duration = 1.5, scale = 6, exitFactor = 0.6, exitDistance = null, heroAtlas = null, keepOutside = false, keepHeading = false, arrive = null, exitBack = false, innerWall = true, late = false }) {
  // late: the shell stays whole until you are at it. It opens in a short window around the moment you pass (no swelling
  // beforehand), what is inside is shown only from then, and on the way out it closes again as you pass back through.
  // innerWall false: do not draw the shell's inside wall (the caller draws its own room around what is inside).
  // keepHeading: go in facing the way you were facing (no turn toward the middle). arrive: where to stop, in root-local
  // coordinates (default: a set depth past the wall, toward the middle). exitBack: leave by flying straight backwards
  // from wherever you are, still facing the same way, until you are outside (needs containers.contains).
  const { camera, worldRoot, scene } = stage;
  const index = hit.index, item = containers.items[index];
  const M = itemMatrix(item), Minv = M.clone().invert();
  const isSphere = containers.round >= 0.5;
  // shells: outer hero (effects) and inner wall (warm inside face, visible through any hole and from inside)
  const outer = containers.hero(index, { segments: treatment === 'breach' ? 28 : 8, look: containers.look === 'membrane' ? 'mosaic' : containers.look, atlas: heroAtlas || containers.atlas });
  const inner = containers.hero(index, { segments: 8, look: 'mosaic', side: THREE.BackSide, atlas: heroAtlas || containers.atlas });
  inner.uniforms.uInside.value = 1; inner.uniforms.uRim.value = 0; inner.uniforms.uTintLod.value = 99;
  outer.uniforms.uTintLod.value = 99;
  worldRoot.add(outer.object, inner.object);
  containers.setHidden(index, true);
  let interior = null, ready = false, disposed = false;
  const holder = new THREE.Group(); holder.matrixAutoUpdate = false; worldRoot.add(holder);
  Promise.resolve(typeof buildInterior === 'function' ? buildInterior() : buildInterior).then(it => {
    if (disposed) { it.dispose?.(); return; }
    interior = it; ready = true;
    holder.matrix.copy(M).multiply(new THREE.Matrix4().makeScale(it.inner, it.inner, it.inner)); holder.matrixWorldNeedsUpdate = true;
    it.uniforms.uShellRound.value = isSphere ? 1 : 0; it.setHit(hitUnit);
    holder.add(it.object); apply();
  });
  // camera-attached helpers (one extra draw each, only while visible)
  const tunnel = treatment === 'tunnel' ? makeTunnel() : null; if (tunnel) camera.add(tunnel.mesh);
  const veil = treatment === 'fade' ? makeVeil() : null; if (veil) camera.add(veil.mesh);

  // path state (root-local coordinates). c0: outside point, c1: inside point, C: container centre
  const c0 = new THREE.Vector3(), c1 = new THREE.Vector3(), C = new THREE.Vector3(...item.position);
  const q0 = new THREE.Quaternion(), q1 = new THREE.Quaternion(), hitUnit = new THREE.Vector3();
  const camPlayer = new THREE.Vector3(), tmp = new THREE.Vector3(), look = new THREE.Matrix4(), UP = new THREE.Vector3(0, 1, 0);
  const baseFov = camera.fov, rootScale0 = worldRoot.scale.x;
  let tCross = 0.6;
  function setPath(outside, inside, qOut, qIn, hitLocalUnit) {
    c0.copy(outside); c1.copy(inside); q0.copy(qOut); q1.copy(qIn); hitUnit.copy(hitLocalUnit);
    for (const sh of [outer, inner]) sh.uniforms.uHit.value.copy(hitUnit);
    interior?.setHit(hitUnit);
    // where along t does the camera cross the shell? (bisection on the root-local distance to c1)
    const E = tmp.copy(hitUnit).applyMatrix4(M), dE = E.distanceTo(c1) / Math.max(1e-6, c0.distanceTo(c1));
    let lo = 0, hi = 1; for (let i = 0; i < 24; i++) { const mid = (lo + hi) / 2; (frac(mid) > dE ? (lo = mid) : (hi = mid)); }
    tCross = Math.min(0.9, Math.max(0.25, (lo + hi) / 2));
  }
  const frac = t => { const e = ease(t); return (1 - e) / Math.pow(scale, e); };   // root-local distance left, as a fraction
  {
    worldRoot.updateWorldMatrix(true, false);
    const start = worldRoot.worldToLocal(camera.position.clone());
    const E = worldRoot.worldToLocal(hit.point.clone()), nIn = C.clone().sub(E).normalize();
    const inside = arrive ? arrive.clone() : E.clone().addScaledVector(nIn, item.size * (hit.depth ?? item.entryDepth ?? 0.22));       // entryDepth: how far past the wall you arrive
    look.lookAt(inside, C, UP);
    setPath(start, inside, camera.quaternion.clone(), keepHeading ? camera.quaternion.clone() : new THREE.Quaternion().setFromRotationMatrix(look), hit.local);
    camPlayer.copy(camera.position);
  }

  let t = 0, dir = 0, state = 'outside', clock = 0, held = false, free = false;      // free: a way out during which the player keeps flying
  const listeners = [];
  const setState = s => { if (s !== state) { state = s; for (const cb of listeners) cb(s); } };
  const LEAD = 0.16;                    // late: how long before you pass the shell starts to open (in t)
  const gate = () => treatment === 'breach' ? tCross - (late ? LEAD + 0.02 : 0.42) : treatment === 'peel' ? tCross - 0.5 : treatment === 'fade' ? 0.45 : tCross - 0.08;

  function apply() {
    const moving = treatment !== 'fade';
    const e = moving ? ease(t) : (t >= 0.5 ? 1 : 0);
    const S = rootScale0 * Math.pow(scale, e), f = moving ? frac(t) : (t >= 0.5 ? 0 : 1);
    if (free) {                                                            // the world shrinks back around wherever the player now is; the camera is theirs
      worldRoot.updateWorldMatrix(true, false); tmp.copy(camera.position); worldRoot.worldToLocal(tmp);
      worldRoot.scale.setScalar(S); worldRoot.position.copy(camera.position).addScaledVector(tmp, -S);
    } else {
    tmp.copy(c0).sub(c1).multiplyScalar(f).add(c1);                       // camera in root-local space
    worldRoot.scale.setScalar(S);
    worldRoot.position.copy(camPlayer).addScaledVector(tmp, -S);
    camera.position.copy(camPlayer);
    camera.quaternion.slerpQuaternions(q0, q1, moving ? sstep(0, Math.max(0.3, tCross), t) : (t >= 0.5 ? 1 : 0));
    }
    const insideNow = t >= 1;
    const ou = outer.uniforms, mood = moving ? sstep(tCross - 0.12, tCross + 0.25, t) : (t >= 0.5 ? 1 : 0);
    ou.uTime.value = clock; ou.uBulge.value = 0; ou.uOpen.value = 0; ou.uPeel.value = 0; ou.uNearFade.value = 0;
    let reveal = 1;
    if (treatment === 'breach' && late) {
      ou.uOpen.value = sstep(tCross - LEAD, tCross + 0.06, t) * 0.34 + sstep(tCross, 1, t) * 0.8;
      reveal = 0.55 + 0.45 * sstep(tCross - LEAD, tCross + 0.15, t);
    } else if (treatment === 'breach') {
      ou.uBulge.value = sstep(0.02, Math.max(0.1, tCross - 0.38), t) * (1 - sstep(tCross - 0.2, tCross + 0.05, t)) * (1 + 0.25 * Math.sin(clock * 5));
      ou.uOpen.value = sstep(tCross - 0.42, tCross + 0.02, t) * 0.62 + sstep(tCross, 1, t) * 0.5;
      reveal = 0.55 + 0.45 * sstep(tCross - 0.42, tCross + 0.15, t);
    } else if (treatment === 'peel') {
      ou.uPeel.value = sstep(tCross - 0.5, tCross + 0.05, t);
      reveal = Math.min(1, Math.max(0, (t - (tCross - 0.5)) / (1 - (tCross - 0.5)) ));
      reveal = reveal * (2 - reveal);
    } else if (treatment === 'dive' || treatment === 'tunnel') {
      ou.uNearFade.value = 9;
    }
    if (tunnel) {
      const bell = sstep(tCross - 0.4, tCross - 0.1, t) * (1 - sstep(tCross + 0.12, Math.min(1, tCross + 0.42), t));
      tunnel.set(bell, clock); camera.fov = baseFov + 26 * bell; camera.updateProjectionMatrix();
    }
    if (veil) veil.set(1 - Math.abs(2 * t - 1) ** 2);
    stage.setMood(mood);
    const hidePeak = tunnel ? t >= tCross : veil ? t >= 0.5 : false;
    containers.object.visible = keepOutside || !(insideNow || hidePeak);       // keepOutside: the rest of the world stays visible through the walls
    outer.object.visible = !insideNow;
    const shown = late && treatment === 'breach' ? t > tCross - LEAD : t > 0.001;       // late: nothing of the inside before the shell starts to open
    inner.object.visible = innerWall && shown;
    if (interior) { interior.object.visible = shown; interior.setReveal(reveal); }
  }
  apply();

  const api = {
    get t() { return t; }, get state() { return state; }, get ready() { return ready; }, get held() { return held; }, get tCross() { return tCross; },
    treatment, item, index,
    get interior() { return interior; },
    /** Animate outside -> inside. */
    play() { dir = 1; setState('entering'); },
    /** Animate inside -> outside: backs out through the wall from wherever the player has flown to. */
    reverse({ stay = false } = {}) {       // stay: you are already through the wall and still flying: hand the world back where you are, without carrying you anywhere
      if (state === 'inside' || t >= 1) {
        // re-anchor the path on the player's current spot so the exit starts exactly here
        worldRoot.updateWorldMatrix(true, false);
        const now = worldRoot.worldToLocal(camera.position.clone());
        if (exitBack && containers.contains && containers.contains(index, now.clone().applyMatrix4(Minv))) {      // (already through the wall: the ordinary way out below)
          // straight backwards along the way you are facing, until you are out of the shell and a little beyond it
          const back = camera.getWorldDirection(new THREE.Vector3()).transformDirection(new THREE.Matrix4().copy(worldRoot.matrixWorld).invert()).negate();
          const p = now.clone(), u = new THREE.Vector3(), step = item.size * 0.03; let n = 0;
          while (n++ < 600 && containers.contains(index, u.copy(p).applyMatrix4(Minv))) p.addScaledVector(back, step);
          const hitU = u.clone(); let out = p.clone().addScaledVector(back, item.size * 0.6);
          if (containers.containerAt && containers.containerAt(out, 1.08, index) >= 0) out = p.clone().addScaledVector(back, item.size * 0.15);
          camPlayer.copy(camera.position);
          setPath(out, now, camera.quaternion.clone(), camera.quaternion.clone(), hitU);
          t = 1; dir = -1; setState('exiting'); return;
        }
        const nOut = now.clone().sub(C); if (nOut.lengthSq() < 1e-8) nOut.copy(c0).sub(C); nOut.normalize();
        const u = nOut.clone().transformDirection(Minv);                           // direction in unit space
        const k = isSphere ? 1 : 1 / Math.max(Math.abs(u.x), Math.abs(u.y), Math.abs(u.z));
        const hitU = containers.wallAt ? containers.wallAt(index, u, new THREE.Vector3()) : u.multiplyScalar(k), E = hitU.clone().applyMatrix4(M);
        // end outside the wall, but never inside a neighbour (on a lattice 2.6 half-sizes out is the next block)
        let out = null;
        for (const k of stay ? [0] : exitDistance != null ? [exitDistance] : [2.6, 2, 1.5, 1.1, 0.8, 0.55, 0.38, 0.26, 0.18, 0.12, 0.06]) {
          out = stay ? now.clone() : E.clone().addScaledVector(nOut, item.size * k);
          if (stay || exitDistance != null || !containers.containerAt || containers.containerAt(out, 1.08, index) < 0) break;
        }
        look.lookAt(out, C, UP);
        camPlayer.copy(camera.position);
        setPath(out, now, keepHeading ? camera.quaternion.clone() : new THREE.Quaternion().setFromRotationMatrix(look), camera.quaternion.clone(), hitU);      // keepHeading: flying out forwards, you keep facing forwards
        t = 1; free = stay;
      }
      dir = -1; setState('exiting');
    },
    /** Change where you will stop (root-local), while still on the way in: the place was not known when the transition began. */
    setArrive(p) { if (state === 'inside') return; setPath(c0.clone(), p.clone(), q0.clone(), q1.clone(), hitUnit.clone()); apply(); },
    /** Swap the interior while inside (a knob changed what the inside shows). */
    replaceInterior(it) {
      if (interior) { holder.remove(interior.object); interior.dispose?.(); }
      interior = it; ready = true;
      holder.matrix.copy(M).multiply(new THREE.Matrix4().makeScale(it.inner, it.inner, it.inner)); holder.matrixWorldNeedsUpdate = true;
      it.uniforms.uShellRound.value = isSphere ? 1 : 0; it.setHit(hitUnit); holder.add(it.object); apply();
    },
    /** Change how much bigger the world is while inside, keeping the player where they are in it. */
    setScale(v) {
      if (state !== 'inside') { scale = v; return; }
      worldRoot.updateWorldMatrix(true, false);
      const local = worldRoot.worldToLocal(camera.position.clone());
      scale = v; const S = rootScale0 * scale;
      worldRoot.scale.setScalar(S); worldRoot.position.copy(camera.position).addScaledVector(local, -S);
      c1.copy(local); camPlayer.copy(camera.position);
    },
    /** Jump to t in [0,1] and pause there (slider scrubbing). */
    scrub(v) { t = Math.min(1, Math.max(0, v)); dir = 0; setState(t >= 1 ? 'inside' : t <= 0 ? 'outside' : (state === 'exiting' ? 'exiting' : 'entering')); apply(); },
    /** Advance and apply. Returns true while the transition owns the camera (disable fly controls then). */
    update(dt, time = clock + dt) {
      clock = time;
      if (interior) interior.update(dt, time, camera, stage.renderer);
      if (state === 'inside' && dir === 0) { inner.uniforms.uTime.value = clock; return false; }
      if (state === 'outside' && dir === 0) return false;
      if (dir > 0) {
        const g = gate(); held = !ready && t >= g;
        if (!held) t = Math.min(1, t + dt / duration);
        if (t >= 1) { dir = 0; setState('inside'); }
      } else if (dir < 0) {
        t = Math.max(0, t - dt / (duration * exitFactor));
        if (t <= 0) {
          dir = 0; apply();
          if (free) { worldRoot.updateWorldMatrix(true, false); c0.copy(camera.position); worldRoot.worldToLocal(c0); free = false; }      // where the player has flown to
          // hand the world back at identity: same picture, simpler state
          camera.position.copy(c0); worldRoot.position.set(0, 0, 0); worldRoot.scale.setScalar(rootScale0); camPlayer.copy(c0);
          setState('outside'); return false;
        }
      }
      apply();
      return !free;                 // free: not busy, the fly controls stay on
    },
    onState(cb) { listeners.push(cb); },
    dispose() {
      disposed = true;
      containers.setHidden(index, false); containers.object.visible = true;
      worldRoot.remove(outer.object, inner.object, holder); outer.dispose(); inner.dispose(); interior?.dispose?.();
      if (tunnel) { camera.remove(tunnel.mesh); tunnel.dispose(); camera.fov = baseFov; camera.updateProjectionMatrix(); }
      if (veil) { camera.remove(veil.mesh); veil.dispose(); }
      stage.setMood(0); void scene;
    },
  };
  return api;
}

/** A streaked tube around the camera: reads as a passage and hides the world swap. One draw, no extra pass. */
function makeTunnel() {
  const g = new THREE.CylinderGeometry(1.6, 0.25, 40, 40, 1, true); g.rotateX(Math.PI / 2); g.translate(0, 0, -19);
  const m = new THREE.ShaderMaterial({
    side: THREE.BackSide, transparent: true, depthTest: false, depthWrite: false,
    uniforms: { uAmount: { value: 0 }, uTime: { value: 0 } },
    vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }`,
    fragmentShader: `uniform float uAmount, uTime; varying vec2 vUv;
      float h(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
      void main(){ float a = vUv.x * 90.; float lane = floor(a); float seed = h(vec2(lane, 3.));
        float along = fract(vUv.y * (1.5 + seed * 2.) + uTime * (1.4 + seed * 2.2) + seed * 7.);
        float streak = smoothstep(.0, .12, along) * smoothstep(.75, .12, along) * step(.45, seed) * (1. - abs(fract(a) - .5) * 1.6);
        vec3 base = mix(vec3(.42, .08, .12), vec3(.16, .04, .1), vUv.y);
        vec3 col = base + vec3(1., .62, .38) * streak * 1.3;
        gl_FragColor = vec4(col, uAmount * (.93 + .07 * streak));
        #include <colorspace_fragment>
      }`,
  });
  const mesh = new THREE.Mesh(g, m); mesh.renderOrder = 999; mesh.frustumCulled = false; mesh.visible = false;
  return { mesh, set(amount, time) { m.uniforms.uAmount.value = amount; m.uniforms.uTime.value = time; mesh.visible = amount > 0.002; }, dispose() { g.dispose(); m.dispose(); } };
}

function makeVeil() {
  const g = new THREE.PlaneGeometry(2, 2);
  const m = new THREE.ShaderMaterial({ transparent: true, depthTest: false, depthWrite: false, uniforms: { uAmount: { value: 0 } },
    vertexShader: `void main(){ gl_Position = vec4(position.xy, 0., 1.); }`,
    fragmentShader: `uniform float uAmount; void main(){ gl_FragColor = vec4(vec3(.22, .08, .1), uAmount);
      #include <colorspace_fragment>
    }` });
  const mesh = new THREE.Mesh(g, m); mesh.renderOrder = 999; mesh.frustumCulled = false; mesh.visible = false;
  return { mesh, set(a) { m.uniforms.uAmount.value = a; mesh.visible = a > 0.002; }, dispose() { g.dispose(); m.dispose(); } };
}
