/** Night-meadow stage for prototypes: renderer, scene, camera, worldRoot, stars + fireflies, one frame owner.
 *  Matches the game's posture: one canvas, one scene submission, no post-processing, no render targets. */
import * as THREE from 'three';

export const NIGHT_DEFAULT = { background: '#101e32', fog: '#273750', fogNear: 40, fogFar: 480 };
export const WARM_DEFAULT = { background: '#1d0b12', fog: '#3a1518', fogNear: 20, fogFar: 300 };

export function createStage({ canvas, fov = 66, pixelRatio = Math.min(devicePixelRatio || 1, 1.75), stars = true, night = {}, warm = {} } = {}) {
  const NIGHT = { ...NIGHT_DEFAULT, ...night }, WARM = { ...WARM_DEFAULT, ...warm };
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false });
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.setPixelRatio(pixelRatio);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(NIGHT.background);
  scene.fog = new THREE.Fog(NIGHT.fog, NIGHT.fogNear, NIGHT.fogFar);
  const camera = new THREE.PerspectiveCamera(fov, 1, 0.08, 4000);
  camera.rotation.order = 'YXZ';
  scene.add(camera);
  /** Everything that belongs to the world goes in worldRoot: enter-transition scales and moves it. */
  const worldRoot = new THREE.Group();
  scene.add(worldRoot);
  const sky = stars ? createSky() : null;
  if (sky) scene.add(sky.object);
  let fogScale = 1;                    // draw-distance knob: multiplies fog near/far in every mood
  const mood = { value: 0 };           // 0 night (outside) .. 1 warm (inside a container)
  const cNight = new THREE.Color(NIGHT.background), cWarm = new THREE.Color(WARM.background);
  const fNight = new THREE.Color(NIGHT.fog), fWarm = new THREE.Color(WARM.fog);
  function setMood(m) {
    mood.value = m;
    scene.background.copy(cNight).lerp(cWarm, m);
    scene.fog.color.copy(fNight).lerp(fWarm, m);
    scene.fog.near = THREE.MathUtils.lerp(NIGHT.fogNear, WARM.fogNear, m) * fogScale;
    scene.fog.far = THREE.MathUtils.lerp(NIGHT.fogFar, WARM.fogFar, m) * fogScale;
    if (sky) sky.setFade(1 - m);
  }
  function resize() {
    const w = canvas.clientWidth || innerWidth, h = canvas.clientHeight || innerHeight;
    if (canvas.width !== Math.round(w * renderer.getPixelRatio()) || canvas.height !== Math.round(h * renderer.getPixelRatio())) {
      renderer.setSize(w, h, false);
      camera.aspect = w / h; camera.updateProjectionMatrix();
    }
  }
  const callbacks = [];
  const stats = { frameMs: 0, calls: 0, triangles: 0, frames: 0 };
  let last = 0, running = false, time = 0, rafId = 0;
  function frame(now) {
    if (!running) return;
    const dt = Math.min(0.05, last ? (now - last) / 1000 : 1 / 60); last = now; time += dt;
    resize();
    const t0 = performance.now();
    for (const cb of callbacks) cb(dt, time);
    if (sky) sky.update(time, camera, renderer.getPixelRatio());
    renderer.render(scene, camera);
    stats.frameMs += ((performance.now() - t0) - stats.frameMs) * 0.1;
    stats.calls = renderer.info.render.calls; stats.triangles = renderer.info.render.triangles; stats.frames++;
    rafId = requestAnimationFrame(frame);
  }
  return {
    renderer, scene, camera, worldRoot, stats, mood, setMood, resize,
    get fogScale() { return fogScale; }, setFogScale(v) { fogScale = v; setMood(mood.value); },
    /** cb(dt, time) runs before each render. */
    onFrame(cb) { callbacks.push(cb); return () => callbacks.splice(callbacks.indexOf(cb), 1); },
    start() { if (!running) { running = true; cancelAnimationFrame(rafId); rafId = requestAnimationFrame(frame); } },
    /** Stops the loop and cancels the frame already queued, so stop() + start() never leaves two loops running. */
    stop() { running = false; last = 0; cancelAnimationFrame(rafId); rafId = 0; },
    /** Render one frame synchronously (benchmarks, screenshots). */
    renderOnce(dt = 1 / 60) { resize(); time += dt; for (const cb of callbacks) cb(dt, time); if (sky) sky.update(time, camera, renderer.getPixelRatio()); renderer.render(scene, camera); },
  };
}

/** Stars + fireflies as two Points draws, camera-centred so they never scale with the world. */
function createSky() {
  const group = new THREE.Group();
  let seed = 20261009;
  const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
  function lights(count, stellar) {
    const pos = new Float32Array(count * 3), phase = new Float32Array(count);
    for (let i = 0; i < count; i++) {
      if (stellar) { const a = rnd() * 6.283, h = -0.25 + rnd() * 1.2, r = Math.sqrt(Math.max(0, 1 - h * h)) * 1900; pos.set([Math.sin(a) * r, h * 1900, Math.cos(a) * r], i * 3); }
      else pos.set([(rnd() - 0.5) * 260, (rnd() - 0.5) * 160, (rnd() - 0.5) * 260], i * 3);
      phase[i] = rnd() * 6.283;
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('phase', new THREE.BufferAttribute(phase, 1));
    const m = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, fog: false,
      uniforms: { time: { value: 0 }, pixelRatio: { value: 1 }, stellar: { value: stellar ? 1 : 0 }, fade: { value: 1 }, warm: { value: 0 } },
      vertexShader: `attribute float phase; uniform float time,pixelRatio,stellar; varying float glow;
        void main(){ vec3 p=position; p.x+=sin(time*.24+phase)*1.8*(1.-stellar); p.y+=sin(time*.4+phase)*1.3*(1.-stellar);
          vec4 view=modelViewMatrix*vec4(p,1.); gl_Position=projectionMatrix*view;
          gl_PointSize=pixelRatio*mix(clamp(150./max(2.,-view.z),1.5,5.),1.2+phase*.18,stellar);
          glow=mix(.55+.45*sin(time*.7+phase),.75+.2*sin(time*.3+phase),stellar); }`,
      fragmentShader: `uniform float stellar,fade,warm; varying float glow; void main(){ float r=length(gl_PointCoord-.5)*2.; if(r>1.)discard;
          vec3 c=mix(mix(vec3(1.,.74,.28),vec3(1.,.82,.7),warm),vec3(.76,.83,1.),stellar);
          gl_FragColor=vec4(c,(1.-smoothstep(.2,1.,r))*glow*mix(1.,fade,stellar)); }`,
    });
    const pts = new THREE.Points(g, m); pts.frustumCulled = false; pts.renderOrder = -10; group.add(pts); return pts;
  }
  const starPts = lights(1300, true), flies = lights(420, false);
  return {
    object: group,
    setFade(f) { starPts.material.uniforms.fade.value = f; flies.material.uniforms.warm.value = 1 - f; },
    update(time, camera, ratio) {
      group.position.copy(camera.position);
      for (const p of [starPts, flies]) { p.material.uniforms.time.value = time; p.material.uniforms.pixelRatio.value = ratio; }
    },
  };
}

export const NIGHT = NIGHT_DEFAULT, WARM = WARM_DEFAULT;
