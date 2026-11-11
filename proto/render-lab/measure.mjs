// Frame-time + draw-call measurements for every study variant at 200 and 2,000 containers.
// Headless Chromium, SwiftShader software GL, 1280x720, DPR 1. node measure.mjs > ../../studies/render/measurements.json
import { execFileSync } from 'node:child_process';
const STUDY_VARIANTS = { 'cube-mosaic': 9, 'cube-glass': 2, 'cube-interior': 3, 'cluster-shapes': 8, 'lod': 2 };
const out = {};
for (const [s, n] of Object.entries(STUDY_VARIANTS)) {
  const jobs = [];
  for (let vi = 0; vi < n; vi++) for (const count of [200, 2000])
    jobs.push({ url: `http://localhost:8800/hunt-lab/render-gallery/render-lab/study.html?s=${s}&vi=${vi}&count=${count}&bench=1`, wait: 3500,
      eval: `(async () => { for (let i = 0; i < 100 && !window.bench; i++) await new Promise(r => setTimeout(r, 200)); return { name: document.querySelector('.chip.on').textContent, ...window.bench() }; })()` });
  const res = JSON.parse(execFileSync('node', [new URL('./shot.mjs', import.meta.url).pathname, JSON.stringify(jobs)], { encoding: 'utf8', maxBuffer: 1 << 26 }));
  for (const r of res) {
    const count = +new URL(r.url).searchParams.get('count');
    if (!r.value) { console.error('FAILED', r.url, r.errors); continue; }
    const { name, ...m } = r.value; out[`${s}|${name}|${count}`] = m;
    console.error(s, name, count, m.ms, 'ms', m.calls, 'calls', m.triangles, 'tris', r.errors.length ? r.errors : '');
  }
}
console.log(JSON.stringify(out, null, 1));
