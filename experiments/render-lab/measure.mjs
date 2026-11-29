// Frame-time + draw-call measurements for study variants at 200 and 2,000 containers; merges into
// studies/render/measurements.json. Headless Chromium, SwiftShader software GL, 1280x720, DPR 1.
//   node measure.mjs [study ...]
import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
const STUDY_VARIANTS = { 'cube-mosaic': 9, 'cube-glass': 2, 'cube-interior': 3, 'cluster-shapes': 8, 'lod': 2 };
const path = new URL('../../studies/render/measurements.json', import.meta.url).pathname;
const out = existsSync(path) ? JSON.parse(readFileSync(path, 'utf8') || '{}') : {};
for (const s of process.argv.slice(2).length ? process.argv.slice(2) : Object.keys(STUDY_VARIANTS)) {
  for (let vi = 0; vi < STUDY_VARIANTS[s]; vi++) for (const count of [200, 2000]) {
    const job = { url: `http://localhost:8800/hunt-lab/render-gallery/render-lab/study.html?s=${s}&vi=${vi}&count=${count}&bench=1`, wait: 3000,
      eval: `(async () => { for (let i = 0; i < 300 && !window.bench; i++) await new Promise(r => setTimeout(r, 200)); if (!window.bench) return { error: 'not ready' }; return { name: document.querySelector('.chip.on')?.textContent, ...window.bench() }; })()` };
    for (let attempt = 0; attempt < 4; attempt++) {
      try {
        const [r] = JSON.parse(execFileSync('node', [new URL('./shot.mjs', import.meta.url).pathname, JSON.stringify([job])], { encoding: 'utf8', maxBuffer: 1 << 26 }));
        const bad = !r.value || r.value.error || r.value.ms < 1 || r.errors.some(e => /Shader Error|not valid|PAGEERROR/.test(e));
        if (bad) { console.error('RETRY', s, vi, count, attempt, JSON.stringify(r.value).slice(0, 80), r.errors.join(' ').slice(0, 160)); continue; }
        const { name, ...m } = r.value; out[`${s}|${name}|${count}`] = m;
        console.error(s, name, count, m.ms, 'ms', m.calls, 'calls', m.triangles, 'tris');
        break;
      } catch (e) { console.error('CRASH', s, vi, count, String(e.stderr || e).slice(0, 300)); }
    }
    writeFileSync(path, JSON.stringify(out, null, 1));
  }
}
