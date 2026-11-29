/** Shared by the four text pages: one WebGL canvas over the page with one scissored viewport per panel (as the cluster
 *  galleries do), a control bar whose state lives in the address (so a screenshot script can ask for any setting), and
 *  drawing only when something changed (software GL is slow; nothing here animates on its own). */
import * as THREE from 'three';

export const $ = id => document.getElementById(id);
export const fmt = n => Number(n).toLocaleString('en-US');
export const kb = n => (n >= 1e6 ? (n / 1e6).toFixed(2) + ' MB' : Math.round(n / 1e3) + ' KB');

/** K: the page's settings, read from #a=1&b=x and written back on every change */
export function createState(defaults, onChange) {
  const K = { ...defaults }, q = new URLSearchParams(location.hash.slice(1));
  for (const [k, v] of q) if (k in K) K[k] = typeof defaults[k] === 'number' ? Number(v) : v;
  const write = () => { const p = new URLSearchParams(); for (const k in K) if (K[k] !== defaults[k]) p.set(k, K[k]); history.replaceState(null, '', '#' + p.toString()); };
  const set = (k, v) => { if (typeof k === 'object') Object.assign(K, k); else K[k] = v; write(); sync(); return onChange(K, k); };
  const syncs = [], sync = () => syncs.forEach(f => f());
  /** a row of pills for one setting: options = [[value, label], ...] */
  const pills = (parent, label, key, options, title) => {
    const g = document.createElement('div'); g.className = 'group'; g.setAttribute('role', 'group'); if (title) g.title = title; g.innerHTML = `<span class="lbl">${label}</span>`;
    const bs = options.map(([v, text]) => { const b = document.createElement('button'); b.type = 'button'; b.className = 'pill'; b.textContent = text; b.onclick = () => set(key, v); g.append(b); return [v, b]; });
    syncs.push(() => bs.forEach(([v, b]) => b.setAttribute('aria-pressed', String(K[key]) === String(v)))); parent.append(g); return g;
  };
  const slider = (parent, label, key, min, max, step, show = v => v, title) => {
    const g = document.createElement('div'); g.className = 'group'; if (title) g.title = title; g.innerHTML = `<span class="lbl">${label}</span><input type="range" min="${min}" max="${max}" step="${step}" aria-label="${label}"><output class="wide"></output>`;
    const i = g.querySelector('input'), o = g.querySelector('output'); i.oninput = () => set(key, Number(i.value));
    syncs.push(() => { i.value = K[key]; o.textContent = show(K[key]); }); parent.append(g); return g;
  };
  const select = (parent, label, key, options) => {
    const g = document.createElement('div'); g.className = 'group'; g.innerHTML = `<span class="lbl">${label}</span><select aria-label="${label}"></select>`;
    const s = g.querySelector('select'); for (const [v, text] of options) s.append(new Option(text, v)); s.onchange = () => set(key, typeof defaults[key] === 'number' ? Number(s.value) : s.value);
    syncs.push(() => { s.value = K[key]; }); parent.append(g); return g;
  };
  return { K, set, pills, slider, select, sync };
}

export function createGallery({ canvas = $('c'), grid = $('grid'), pixelRatio = Math.min(2, devicePixelRatio) } = {}) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(pixelRatio); renderer.setClearColor(0x000000, 0);
  const tiles = []; let dirty = true, frames = 0;
  /** a panel: { el, view, foot, scene, camera, before(rect, dpr) } ; set `.name`/`.why` text through the returned elements */
  function addTile({ why = '', name = '', foot = '', viewClass = '', fov = 32 } = {}) {
    const el = document.createElement('section'); el.className = 'tile';
    el.innerHTML = `<div class="head"><div><div class="why"></div><div class="name"></div></div><button class="big" type="button" title="Fill the window with this panel">expand</button></div><div class="view ${viewClass}"></div><div class="foot"></div>`;
    el.querySelector('.why').textContent = why; el.querySelector('.name').textContent = name; el.querySelector('.foot').innerHTML = foot;
    const t = { el, view: el.querySelector('.view'), foot: el.querySelector('.foot'), nameEl: el.querySelector('.name'), whyEl: el.querySelector('.why'), scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(fov, 1, 0.05, 4000), before: null, theta: 0, phi: 0, orbit: false };
    el.querySelector('.big').onclick = () => { const on = !el.classList.contains('focus'); document.querySelectorAll('.tile.focus').forEach(x => x.classList.remove('focus')); el.classList.toggle('focus', on); document.body.classList.toggle('focused', on);
      el.querySelector('.big').textContent = on ? 'back to all' : 'expand'; if (on) document.body.style.setProperty('--bar', $('bar').offsetHeight + 'px'); invalidate(); };
    let drag = null;
    t.view.addEventListener('pointerdown', e => { if (!t.orbit) return; drag = { x: e.clientX, y: e.clientY }; t.view.setPointerCapture(e.pointerId); });
    t.view.addEventListener('pointermove', e => { if (!drag) return; t.theta -= (e.clientX - drag.x) * 0.008; t.phi = Math.max(-1.4, Math.min(1.4, t.phi + (e.clientY - drag.y) * 0.006)); drag = { x: e.clientX, y: e.clientY }; invalidate(); });
    for (const ev of ['pointerup', 'pointercancel']) t.view.addEventListener(ev, () => { drag = null; });
    tiles.push(t); grid.append(el); invalidate(); return t;
  }
  const invalidate = () => { dirty = true; };
  function draw() {
    const w = innerWidth, h = innerHeight, dpr = renderer.getPixelRatio();
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) renderer.setSize(w, h, false);
    renderer.setScissorTest(false); renderer.clear(); renderer.setScissorTest(true);
    for (const t of tiles) {
      if (document.body.classList.contains('focused') && !t.el.classList.contains('focus')) continue;
      const r = t.view.getBoundingClientRect(); if (r.bottom < 0 || r.top > h || r.width < 2) continue;
      t.camera.aspect = r.width / r.height; t.before?.(r, dpr); t.camera.updateProjectionMatrix();
      renderer.setViewport(r.left, h - r.bottom, r.width, r.height); renderer.setScissor(r.left, h - r.bottom, r.width, r.height);
      renderer.render(t.scene, t.camera);
    }
    frames++;
  }
  function loop() { requestAnimationFrame(loop); if (!dirty) return; dirty = false; draw(); }
  addEventListener('scroll', invalidate, { passive: true }); addEventListener('resize', invalidate);
  loop();
  /** time `n` draws of one panel's scene at its own size (forces the GPU to finish each); @returns milliseconds per draw */
  function timeTile(t, n = 12) {
    const r = t.view.getBoundingClientRect(), h = innerHeight, gl = renderer.getContext(), px = new Uint8Array(4);
    renderer.setScissorTest(true); renderer.setViewport(r.left, h - r.bottom, r.width, r.height); renderer.setScissor(r.left, h - r.bottom, r.width, r.height);
    t.before?.(r, renderer.getPixelRatio()); t.camera.updateProjectionMatrix();
    renderer.render(t.scene, t.camera); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    const t0 = performance.now(); for (let i = 0; i < n; i++) { renderer.render(t.scene, t.camera); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); }
    const ms = (performance.now() - t0) / n; invalidate(); return ms;
  }
  return { renderer, tiles, addTile, invalidate, draw, timeTile, get frames() { return frames; } };
}

export const pagesNav = here => `<nav class="pages">${[['index.html', 'overview'], ['techniques.html', '1 techniques'], ['signs.html', '2 signs outside'], ['cells.html', '3 cells inside'], ['scale.html', '4 scale']].map(([h, t]) => `<a href="./${h}"${h === here ? ' aria-current="page"' : ''}>${t}</a>`).join('')}</nav>`;
