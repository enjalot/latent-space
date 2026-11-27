/** scale: the stress test. 2,000 signs and 100,000 titles as instanced glyphs, with levels of detail by distance:
 *    a title   near: its text on a card that faces you · further: the bare card · far: nothing
 *    a sign    near: its name on a plate · further: its icon · far: nothing
 *  Two ways to hold the titles: one batch for all of them (one draw call; the vertex shader throws away what is too far)
 *  or 64 batches by region of space (the CPU skips whole regions that are out of reading range).
 *  Numbers on the right are measured in this browser. window.lab.bench() runs every arm and returns the table. */
import * as THREE from 'three';
import { $, fmt, createState, pagesNav } from './common.js';
import { loadFontAtlas, createTextBatch, layoutText, plateOf } from './lib/index.js';

$('nav').innerHTML = pagesNav('scale.html');
const WORLD = 450, EM = 1.0, SIGN_EM = 2.6, GRID = 4, PAPER = '#e9e0cc', INK = '#191510', LIGHT = '#f4ead8', AMBER = '#f6c98b';
const S = createState({ titles: 100000, signs: 2000, hold: 'regions', lod: 1, near: 70, fly: 0.7, face: 'plexcond-regular' }, (K, key) => (key === 'fly' || key === 'near' || key === 'lod' || key === 'hold' ? apply() : rebuild()));
const k1 = $('knobs');
S.pills(k1, 'titles', 'titles', [[0, 'none'], [10000, '10,000'], [100000, '100,000']]);
S.pills(k1, 'signs', 'signs', [[0, 'none'], [500, '500'], [2000, '2,000']]);
S.pills(k1, 'titles held as', 'hold', [['one', 'one batch'], ['regions', '64 regions']]);
S.pills(k1, 'levels of detail', 'lod', [[1, 'on'], [0, 'off (draw everything)']]);
S.slider(k1, 'reading range', 'near', 30, 200, 5, v => v + ' u', 'How far from the camera a title is still drawn as text (world units; a title’s capitals are 0.7 units tall)');
S.slider(k1, 'fly in', 'fly', 0, 1, 0.01, v => Math.round(v * 100) + '%', 'From outside the whole map to deep inside a dense region');

const canvas = $('c'), view = $('stage');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: true }); renderer.setPixelRatio(1); renderer.setClearColor(0x000000, 0);
const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(50, 1, 0.5, 4000), root = new THREE.Group(); scene.add(root);
let font, iconFont, raw, signsData, built = null, dirty = true, theta = 0.4, phi = 0.18;
const target = new THREE.Vector3(), far0 = new THREE.Vector3();

function titleAt(i) { return raw.dec.decode(raw.bytes.subarray(raw.off[i], raw.off[i + 1])); }

async function rebuild() {
  const K = S.K; lab.ready = false; $('hud').textContent = 'building…'; await new Promise(r => setTimeout(r, 30));
  if (built) { for (const b of built.all) { root.remove(b.object); b.dispose(); } }
  const t0 = performance.now(), N = K.titles, all = [];
  // ---- titles: text batches (one, and 64 by region) + one batch of bare cards -------------------------------------------
  const one = createTextBatch(font, { glyphs: Math.max(1024, N * 48), strings: Math.max(16, N) }), cards = createTextBatch(font, { glyphs: 16, strings: Math.max(16, N) });
  const regions = Array.from({ length: GRID ** 3 }, () => null), regionOf = i => { const g = a => Math.min(GRID - 1, Math.floor(raw.xyz[i * 3 + a] * GRID)); return g(0) + GRID * (g(1) + GRID * g(2)); };
  let chars = 0, shown = 0, tLayout = 0;
  for (let i = 0; i < N; i++) {
    const text = titleAt(i), l0 = performance.now(), lay = layoutText(font, text, { maxWidth: 11, maxLines: 4 }); tLayout += performance.now() - l0;
    chars += text.length; shown += lay.shown;
    const p = [raw.xyz[i * 3] * WORLD, raw.xyz[i * 3 + 1] * WORLD, raw.xyz[i * 3 + 2] * WORLD], plate = plateOf(lay.bounds, 0.5, 0.45);
    const rec = { glyphs: lay, origin: p, mode: 'billboard', size: EM, color: INK, fade: [56, 70] };
    one.add(rec); const r = regionOf(i); (regions[r] ||= createTextBatch(font, { glyphs: 4096, strings: 256 })).add(rec);
    cards.add({ origin: p, mode: 'billboard', size: EM, plate, plateColor: PAPER, plateOpacity: 1, fade: [200, 260] });
  }
  cards.plateMaterial.uniforms.uRadius.value = 0.3; cards.plateMaterial.depthWrite = true;
  const tTitles = performance.now() - t0;
  // ---- signs: names on plates within about 55 units (more than that and the plates of neighbours cover each other), icons beyond that until they are smaller than 9 pixels ---------------------------------------------------------------------
  const t1 = performance.now(), M = K.signs, names = createTextBatch(font, { glyphs: Math.max(1024, M * 40), strings: Math.max(16, M), depthTest: false }), icons = createTextBatch(iconFont, { glyphs: Math.max(16, M), strings: Math.max(16, M), depthTest: false });
  const keys = [...iconFont.glyphs.keys()];
  const real = signsData.filter(s => s.n > 0);
  for (let k = 0; k < M; k++) { const s = real[Math.floor(k * real.length / M)], p = [s.p[0] * WORLD, s.p[1] * WORLD + 6, s.p[2] * WORLD], lay = layoutText(font, s.name.toUpperCase(), { maxWidth: 16, maxLines: 2, tracking: 0.03 });
    names.add({ glyphs: lay, origin: p, mode: 'billboard', size: SIGN_EM, color: LIGHT, plate: plateOf(lay.bounds, 0.6, 0.5), plateColor: '#0b0f16', plateOpacity: 0.92, fade: [48, 62], px: [0, 20] });
    const g = iconFont.glyphs.get(keys[k % keys.length]); icons.add({ glyphs: { n: 1, x: [-(g.l + g.r) / 2], y: [-(g.b + g.t) / 2], id: [g.i] }, origin: p, mode: 'billboard', size: SIGN_EM * 2.2, color: AMBER, fade: [62, 48] }); }
  const tSigns = performance.now() - t1;
  const live = regions.filter(Boolean);
  for (const b of [cards, one, ...live, icons, names]) { b.commit(); root.add(b.object); all.push(b); }
  names.object.renderOrder = 30; icons.object.renderOrder = 29;
  // centres of the regions, for skipping them
  const centre = regions.map((b, r) => new THREE.Vector3(((r % GRID) + 0.5) / GRID * WORLD, ((Math.floor(r / GRID) % GRID) + 0.5) / GRID * WORLD, (Math.floor(r / GRID / GRID) + 0.5) / GRID * WORLD));
  const sum = bs => bs.reduce((a, b) => { const s = b.stats; a.glyphs += s.glyphs; a.strings += s.strings; a.bytes += s.glyphBytes + s.stringBytes; return a; }, { glyphs: 0, strings: 0, bytes: 0 });
  built = { all, one, cards, regions, live, centre, names, icons, N, M, chars, shown, tLayout, tTitles, tSigns, buildMs: performance.now() - t0,
    titleStats: sum([one]), regionStats: sum(live), cardStats: sum([cards]), signStats: sum([names, icons]) };
  // where to fly: from outside everything to the fullest sign away from the frame's faces (clipped points pile up there)
  if (N || M) { const inner = signsData.filter(s => s.p.every(v => v > 0.12 && v < 0.88)), s = inner.reduce((a, b) => (b.n > a.n ? b : a)); target.set(s.p[0] * WORLD, s.p[1] * WORLD, s.p[2] * WORLD); } else target.set(WORLD / 2, WORLD / 2, WORLD / 2);
  apply(); lab.ready = true;
}

function apply() {
  if (!built) return; const K = S.K, B = built, lod = K.lod > 0;
  // titles: text out to the reading range, the bare card out to 4.5 times that, then nothing
  for (const b of [B.one, ...B.live]) { b.farScale = 1; b.material.uniforms.uFarScale.value = lod ? K.near / 70 : 1e6; }
  B.cards.plateMaterial.uniforms.uFarScale.value = lod ? K.near / 70 : 1e6;
  B.one.object.visible = K.hold === 'one'; for (const b of B.live) b.object.visible = K.hold === 'regions';
  B.names.material.uniforms.uFarScale.value = B.names.plateMaterial.uniforms.uFarScale.value = lod ? 1 : 1e6; B.icons.material.uniforms.uFarScale.value = lod ? 1 : 1e-6;
  B.icons.minPx = lod ? 9 : 0; dirty = true;
}

function place() {
  const K = S.K, r = view.getBoundingClientRect(), w = innerWidth, h = innerHeight;
  if (canvas.width !== w || canvas.height !== h) renderer.setSize(w, h, false);
  const d = 900 * Math.pow(1 - K.fly, 2.2) + 26, dir = new THREE.Vector3(Math.sin(theta) * Math.cos(phi), Math.sin(phi), Math.cos(theta) * Math.cos(phi));
  const look = new THREE.Vector3(WORLD / 2, WORLD / 2, WORLD / 2).lerp(target, Math.min(1, K.fly * 1.6));
  camera.position.copy(look).addScaledVector(dir, d); camera.lookAt(look); camera.aspect = r.width / r.height; camera.near = Math.max(0.5, d * 0.02); camera.far = 5000; camera.updateProjectionMatrix(); camera.updateMatrixWorld();
  for (const b of built.all) b.view(camera, r.height);
  // skip whole regions that cannot hold readable text: nearest point of the region further than the reading range
  let drawn = 0;
  if (K.hold === 'regions') { const half = WORLD / GRID / 2, reach = K.lod > 0 ? K.near : 1e9;
    built.regions.forEach((b, i) => { if (!b) return; const c = built.centre[i], dx = Math.max(0, Math.abs(camera.position.x - c.x) - half), dy = Math.max(0, Math.abs(camera.position.y - c.y) - half), dz = Math.max(0, Math.abs(camera.position.z - c.z) - half);
      b.object.visible = Math.hypot(dx, dy, dz) < reach; if (b.object.visible) drawn += b.stats.glyphs; }); }
  else drawn = built.one.stats.glyphs;
  renderer.setScissorTest(true); renderer.setViewport(r.left, h - r.bottom, r.width, r.height); renderer.setScissor(r.left, h - r.bottom, r.width, r.height);
  return { r, drawn };
}
function draw() { if (!built) return; const { drawn } = place(); renderer.render(scene, camera); lab.last = { calls: renderer.info.render.calls, triangles: renderer.info.render.triangles, submitted: drawn }; hud(); }
function time(n = 6) { const gl = renderer.getContext(), px = new Uint8Array(4); place(); renderer.render(scene, camera); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
  const t0 = performance.now(); for (let i = 0; i < n; i++) { renderer.render(scene, camera); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); } return (performance.now() - t0) / n; }

const MB = b => (b / 1e6).toFixed(b < 1e7 ? 2 : 1) + ' MB';
function hud() {
  const B = built, L = lab.last, K = S.K, held = K.hold === 'one' ? B.titleStats : B.regionStats;
  $('hud').textContent = [
    `titles   ${fmt(B.N).padStart(9)}   glyphs ${fmt(held.glyphs).padStart(10)}`,
    `signs    ${fmt(B.M).padStart(9)}   glyphs ${fmt(B.signStats.glyphs).padStart(10)}`,
    `buffers  titles ${MB(held.bytes)}, cards ${MB(B.cardStats.bytes)}`,
    `         signs ${MB(B.signStats.bytes)}`,
    `built    ${(B.buildMs / 1000).toFixed(1)} s (of which layout ${(B.tLayout / 1000).toFixed(1)} s)`,
    `draws    ${String(L.calls).padStart(3)} calls, ${fmt(L.submitted + B.signStats.glyphs)} glyphs sent`,
    `frame    ${lab.ms ? lab.ms.toFixed(0) + ' ms  (' + (1000 / lab.ms).toFixed(1) + ' a second)' : '…'}`,
    `titles show ${Math.round(B.shown / Math.max(1, B.chars) * 100)}% of their characters`,
  ].join('\n');
}

const lab = window.lab = { ready: false, K: S.K, ms: 0, set(o) { lab.ready = false; const p = S.set(o); if (!('titles' in o) && !('signs' in o) && !('face' in o)) lab.ready = true; return p; }, time, draw,
  /** every arm at three places along the flight; @returns rows of { arm, fly, ms, calls, glyphsSent } */
  bench(n = 3, all = false) { const rows = [], keep = { ...S.K };
    const arms = [['one batch, levels of detail in the shader', { hold: 'one', lod: 1 }], ['64 regions, levels of detail + regions skipped', { hold: 'regions', lod: 1 }]];
    if (all || built.N <= 20000) arms.unshift(['one batch, no levels of detail', { hold: 'one', lod: 0 }]);          // at 100,000 titles this arm takes minutes a frame in software
    for (const fly of [0, 0.7, 0.86]) for (const [arm, o] of arms) {
      Object.assign(S.K, o, { fly }); apply(); const ms = time(o.lod ? n : 1); draw(); rows.push({ arm, fly, ms: Math.round(ms * 10) / 10, calls: lab.last.calls, glyphsSent: lab.last.submitted + built.signStats.glyphs }); }
    Object.assign(S.K, keep); apply(); S.sync(); draw(); lab.benchRows = rows; table(rows); return rows; } };
function table(rows) {
  const flies = [...new Set(rows.map(r => r.fly))], arms = [...new Set(rows.map(r => r.arm))], name = { 0: 'outside the map', 0.7: 'among the signs', 0.86: 'inside a dense region' };
  $('bench').innerHTML = `<table class="num"><tr><th>titles held as</th>${flies.map(f => `<th>${name[f]}</th>`).join('')}</tr>` + arms.map(a => `<tr><td>${a}</td>${flies.map(f => { const r = rows.find(x => x.arm === a && x.fly === f); return `<td>${r.ms.toFixed(0)} ms · ${r.calls} draws · ${fmt(r.glyphsSent)} glyphs</td>`; }).join('')}</tr>`).join('') + '</table>';
}

(async () => {
  const [f, ic, sg, offs, bytes, xyz] = await Promise.all([loadFontAtlas(`./atlas/${S.K.face}.json`), loadFontAtlas('./atlas/icons-placeholder.json'), fetch('./data/scale/signs.json').then(r => r.json()),
    fetch('./data/scale/titles.offsets.u32').then(r => r.arrayBuffer()), fetch('./data/scale/titles.utf8.bin').then(r => r.arrayBuffer()), fetch('./data/scale/xyz.f32').then(r => r.arrayBuffer())]);
  font = f; iconFont = ic; signsData = sg.signs; raw = { off: new Uint32Array(offs), bytes: new Uint8Array(bytes), xyz: new Float32Array(xyz), dec: new TextDecoder() };
  $('loading').remove(); S.sync(); await rebuild();
  let drag = null;
  view.addEventListener('pointerdown', e => { drag = { x: e.clientX, y: e.clientY }; view.setPointerCapture(e.pointerId); });
  view.addEventListener('pointermove', e => { if (!drag) return; theta -= (e.clientX - drag.x) * 0.006; phi = Math.max(-1.3, Math.min(1.3, phi + (e.clientY - drag.y) * 0.005)); drag = { x: e.clientX, y: e.clientY }; dirty = true; });
  for (const ev of ['pointerup', 'pointercancel']) view.addEventListener(ev, () => { drag = null; });
  addEventListener('scroll', () => { dirty = true; }, { passive: true }); addEventListener('resize', () => { dirty = true; });
  $('measure').onclick = () => { $('bench').textContent = 'measuring…'; setTimeout(() => lab.bench(), 30); };
  (function loop() { requestAnimationFrame(loop); if (!dirty || !built) return; dirty = false; const t0 = performance.now(), gl = renderer.getContext(); draw(); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4)); lab.ms = performance.now() - t0; hud(); })();        // reading a pixel back makes the browser wait for the frame, so this is the true cost
  $('caption').textContent = 'Drag to look around; “fly in” moves from outside the whole map to inside its densest region. Positions are the first 100,000 rows of the OpenAlex 2M map sample; the 2,000 signs are k-means centres of those positions named by their commonest topic.';
})();
