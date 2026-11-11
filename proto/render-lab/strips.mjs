// Transition frame sequences: node strips.mjs <outDir> [tracks] [treatments] [frames]
import { execFileSync } from 'node:child_process';
const BASE = process.env.BASE || 'http://localhost:8800/hunt-lab/render-gallery/render-lab';
const [out, tracks = 'cube,cluster', treatments = 'breach,peel,dive,tunnel', frames = '0,0.25,0.5,0.75,1'] = process.argv.slice(2);
const jobs = [];
for (const track of tracks.split(',')) for (const tr of treatments.split(',')) {
  jobs.push({ url: `${BASE}/enter.html?clean&track=${track}&treatment=${tr}`, width: 640, height: 360, wait: 4500,
    steps: frames.split(',').flatMap((t, i) => [{ eval: `window.scrub(${t})` }, { wait: 60 }, { out: `${out}/${track}-${tr}-${String(i).padStart(2, '0')}.png` }]) });
}
console.log(execFileSync('node', [new URL('./shot.mjs', import.meta.url).pathname, JSON.stringify(jobs)], { encoding: 'utf8', maxBuffer: 1 << 26 }));
