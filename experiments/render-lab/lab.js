/** Shared harness for the render-lab pages: variant chips, cost line, benchmark hook. */
import * as THREE from 'three';
import { loadAtlas } from '../shared/thumb-atlas.js';
import { TEST_DATA } from '../shared/test-world.js';

export const q = new URLSearchParams(location.search);
export const BENCH = q.has('bench');
const worlds = {}, atlases = {};
export async function world(track) { return (worlds[track] ||= await (await fetch(`${TEST_DATA}world-${track}.json`)).json()); }
export async function atlas(track, variant, format = q.get('format') || 'webp', renderer = null) {
  const w = await world(track);
  return (atlases[`${track}/${variant}/${format}`] ||= await loadAtlas(TEST_DATA + w.atlases[variant], { format, renderer }));
}

/** Repeat the items on a lattice until there are `count` of them (benchmark at 2,000). */
export function replicate(items, count) {
  const out = [], copies = Math.ceil(count / items.length), cols = Math.ceil(Math.sqrt(copies * 1.6));
  for (let c = 0; c < copies; c++) {
    const ox = ((c % cols) - (cols - 1) / 2) * 340, oy = (Math.floor(c / cols) - (Math.ceil(copies / cols) - 1) / 2) * 340;
    items.forEach((it, i) => { if (out.length < count) out.push({ ...it, position: [it.position[0] + ox, it.position[1] + oy, it.position[2]], _ai: i }); });
  }
  return out;
}
export const tileOf = (it, i) => it._ai ?? i;

export function chips(el, options, current, onPick) {
  el.innerHTML = '';
  for (const key of options) {
    const b = document.createElement('button'); b.className = 'chip' + (key === current ? ' on' : ''); b.textContent = key;
    b.onclick = () => onPick(key); el.appendChild(b);
  }
}

let measurements = null;
export async function measured(key) {
  if (measurements === null) measurements = await fetch('measurements.json').then(r => r.ok ? r.json() : {}).catch(() => ({}));
  return measurements[key];
}
export const fmtBytes = b => b >= 1048576 ? (b / 1048576).toFixed(1) + ' MB' : Math.round(b / 1024) + ' KB';

/** Synchronous benchmark: median ms per frame of render + glFinish over `frames` frames. */
export function runBench(stage, frames = 40) {
  const gl = stage.renderer.getContext(), px = new Uint8Array(4), times = [];
  for (let i = 0; i < 6; i++) { stage.renderOnce(); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); }
  for (let i = 0; i < frames; i++) {
    const t0 = performance.now(); stage.renderOnce(); gl.finish(); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    times.push(performance.now() - t0);
  }
  times.sort((a, b) => a - b);
  const info = stage.renderer.info;
  return { ms: +times[Math.floor(times.length / 2)].toFixed(2), p90: +times[Math.floor(times.length * 0.9)].toFixed(2), calls: info.render.calls, triangles: info.render.triangles, points: info.render.points,
    textures: info.memory.textures, geometries: info.memory.geometries, width: stage.renderer.domElement.width, height: stage.renderer.domElement.height,
    renderer: (() => { const e = gl.getExtension('WEBGL_debug_renderer_info'); return e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : 'unknown'; })() };
}
export { THREE };
