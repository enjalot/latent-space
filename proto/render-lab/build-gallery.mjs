// Shoot every study + transition, then write gallery/index.html and gallery-data.json.
// node build-gallery.mjs [shots|html]   (needs the pages deployed and measurements.json present)
import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync, mkdirSync, existsSync } from 'node:fs';
const here = new URL('.', import.meta.url).pathname, B = 'http://localhost:8800/hunt-lab/render-gallery/render-lab';
const tmp = process.env.SHOT_TMP || '/data2/hunt-lab/render/work/shots';
const img = here + 'gallery/img'; mkdirSync(img, { recursive: true }); mkdirSync(tmp, { recursive: true });
const shot = jobs => JSON.parse(execFileSync('node', [here + 'shot.mjs', JSON.stringify(jobs)], { encoding: 'utf8', maxBuffer: 1 << 26 }));
const STUDIES = { 'cube-mosaic': 9, 'cube-glass': 2, 'cube-interior': 3, 'cluster-shapes': 8 };
const TREATMENTS = ['breach', 'peel', 'dive', 'tunnel'], TRACKS = ['cube', 'cluster'];
const slug = s => s.replace(/[^a-z0-9]+/gi, '-').toLowerCase();
const mode = process.argv[2] || 'all';
const dataPath = here + 'gallery-data.json';
let data = existsSync(dataPath) ? JSON.parse(readFileSync(dataPath, 'utf8')) : { variants: [] };

if (mode === 'all' || mode === 'shots') {
  data = { variants: [] };
  for (const [s, n] of Object.entries(STUDIES)) {
    const jobs = []; for (let vi = 0; vi < n; vi++) jobs.push({ url: `${B}/study.html?s=${s}&vi=${vi}&near&clean`, width: 640, height: 400, wait: 3500, steps: [{ eval: 'window.lab.info()' }, { out: `${tmp}/${s}-${vi}.png` }] });
    shot(jobs).forEach((r, vi) => { data.variants.push({ study: s, vi, ...r.value, img: `${s}-${vi}` }); if (r.errors.length) console.error(r.url, r.errors); });
  }
  shot(['cluster · 4×4', 'cluster · 8×8', 'grid block · 4×4', 'grid block · 8×8'].map((v, i) => ({ url: `${B}/sampling.html?v=${encodeURIComponent(v)}&i=${i < 2 ? 3 : 8}&clean`, width: 900, height: 380, wait: 3500, out: `${tmp}/sampling-${i}.png` })));
  // transitions: frame strips (t = 0, .25, .38, .5, .75, 1; .38 is mid-tear) + loop frames
  const loopT = [...Array.from({ length: 22 }, (_, i) => i / 21), 1, 1, 1, 1, ...Array.from({ length: 12 }, (_, i) => 1 - (i + 1) / 12), 0, 0];
  for (const track of TRACKS) for (const tr of TREATMENTS) {
    shot([{ url: `${B}/enter.html?clean&track=${track}&treatment=${tr}`, width: 640, height: 360, wait: 4500,
      steps: [0, 0.25, 0.38, 0.5, 0.75, 1].flatMap((t, i) => [{ eval: `window.scrub(${t})` }, { wait: 50 }, { out: `${tmp}/strip-${track}-${tr}-${i}.png` }]) }]);
    if (!process.env.ONLY_STUDIES) shot([{ url: `${B}/enter.html?clean&track=${track}&treatment=${tr}`, width: 400, height: 225, wait: 4500,
      steps: loopT.flatMap((t, i) => [{ eval: `window.scrub(${t})` }, { out: `${tmp}/loop-${track}-${tr}-${String(i).padStart(2, '0')}.png` }]) }]);
    console.error('transition', track, tr);
  }
  if (!process.env.ONLY_STUDIES) {
  // LOD strips: far / mid / near / opening
  for (const vi of [0, 1]) shot([{ url: `${B}/study.html?s=lod&vi=${vi}&clean&d=0`, width: 480, height: 300, wait: 3500,
    steps: [0.0, 0.42, 0.72, 0.9, 1].flatMap((d, i) => [{ eval: `window.setLod(${d})` }, { wait: 500 }, { out: `${tmp}/lod-${vi}-${i}.png` }]) }]);
  shot([{ url: `${B}/minimal.html?track=cluster`, width: 900, height: 420, wait: 4000, out: `${tmp}/minimal.png` }]);
  }
  execFileSync('uv', ['run', '--with', 'pillow', 'python', here + 'gallery-images.py', tmp, img], { stdio: 'inherit', env: { ...process.env, UV_CACHE_DIR: '/data/cache/uv' } });   // uv cache must stay off /
  writeFileSync(dataPath, JSON.stringify(data, null, 1));
}

if (mode === 'all' || mode === 'html') {
  const meas = JSON.parse(readFileSync(here + '../../studies/render/measurements.json', 'utf8'));
  const fmt = b => b >= 1048576 ? (b / 1048576).toFixed(1) + ' MB' : Math.round(b / 1024) + ' KB';
  const TITLES = { 'cube-mosaic': 'Cube mosaic', 'cube-glass': 'Glass block', 'cube-interior': 'Interior mapping', 'cluster-shapes': 'Cluster shape' };
  const PICK = { 'cube-interior|0': 'recommended · grid', 'cube-mosaic|5': 'fallback · grid', 'cluster-shapes|1': 'recommended · cluster', 'cluster-shapes|7': 'worth a second look' };
  const card = v => {
    const a = meas[`${v.study}|${v.name}|200`], b = meas[`${v.study}|${v.name}|2000`], at = v.atlas, tag = PICK[`${v.study}|${v.vi}`];
    return `<a class="card${tag ? ' pick' : ''}" href="render-lab/study.html?s=${v.study}&vi=${v.vi}&near">
      <img loading="lazy" src="img/${v.img}.webp" alt="">
      <div class="body">${tag ? `<span class="tag">${tag}</span>` : ''}<h3><small>${TITLES[v.study]}</small>${v.name}</h3>
      <p class="cost">${a ? `<b>${a.calls - 2}</b> draw${a.calls - 2 > 1 ? 's' : ''} · <b>${(a.triangles).toLocaleString()}</b> tris at 200` : ''}<br>
      atlas ${at.width}² · <b>${fmt(at.bytes.webp)}</b> WebP${at.bytes.ktx2 ? ` · <b>${fmt(at.bytes.ktx2)}</b> KTX2` : ''} · ${fmt(at.gpuBytes.etc2_mips)} on GPU<br>
      ${a ? `<b>${a.ms}</b> ms at 200 · <b>${b ? b.ms : '–'}</b> ms at 2,000 <i>(software GL)</i>` : ''}</p></div></a>`;
  };
  const T = {
    breach: ['Membrane breach', 'recommended', 'The wall bulges toward you, ripples, then tears open with a hot rim. You see the inside through the hole before you pass.', 'Single pass. +3 draws (shell, inner wall, interior). Loading hides behind the rippling bulge: the timeline holds before the tear.', 'Comfort: motion is forward-only with the target centred; the bulge is small. Fine at 1.5 s; 0.6 s is abrupt.'],
    peel: ['Tile peel', 'teaches the mechanic', 'The mosaic tiles let go from where you touched; the thumbnails lift off the shell and fly to their places in the new map. The outside pictures are the inside things.', 'Single pass. +3 draws. Loading hides before the first tile lifts; needs the interior to exist, so the hold shows nothing new (pair with a ripple).', 'Comfort: many small things moving at once. Best at 1.5–3 s; too busy at 0.6 s.'],
    dive: ['Scale dive', 'fallback', 'No surface effect: the world grows until the block is a landscape and its shell dithers away as you pass.', 'Single pass. +3 draws. Hides nothing: if the interior is late you arrive in an empty room.', 'Comfort: the gentlest moving treatment. Good at 0.6 s as the “quick re-entry” variant.'],
    tunnel: ['Tunnel', 'if loading is slow', 'A streaked passage closes around you between the two spaces and can hold as long as it must.', 'Single pass. +4 draws (the tube is drawn over the scene, no render target). Hides any load time, and also hides the breakthrough.', 'Comfort: radial streaks plus a 26° FOV kick are the most provoking thing here. Never under reduced motion.'],
  };
  const tcard = (track, tr) => `<a class="card wide${tr === 'breach' ? ' pick' : ''}" href="render-lab/enter.html?track=${track}&treatment=${tr}">
      <div class="duo"><img loading="lazy" src="img/loop-${track}-${tr}.webp" alt=""><img loading="lazy" class="strip" src="img/strip-${track}-${tr}.webp" alt="frames at t = 0, .25, .38, .5, .75, 1"></div>
      <div class="body"><span class="tag">${T[tr][1]}</span><h3><small>${track === 'cube' ? 'grid block' : 'cluster cell'}</small>${T[tr][0]}</h3>
      <p>${T[tr][2]} <i>Frames: t = 0, .25, .38, .5, .75, 1.</i></p><p class="cost">${T[tr][3]}<br>${T[tr][4]}</p></div></a>`;
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Getting small — render studies</title>
<style>
:root{--bg:#0e1828;--ink:#ebe4d2;--dim:#b3b9c6;--amber:#f3c98b;--card:#152238;--line:#f3c98b33}
*{box-sizing:border-box}html{background:var(--bg)}
body{margin:0 auto;max-width:1360px;padding:28px 16px 80px;color:var(--ink);font:16px/1.55 "Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif}
h1{font-size:clamp(30px,5vw,46px);font-weight:500;margin:0 0 6px;letter-spacing:-.01em;text-wrap:balance}
h2{font-size:26px;font-weight:500;margin:54px 0 4px;color:var(--amber)}
p.lede{max-width:780px;color:var(--dim);margin:6px 0 14px}
a{color:var(--amber)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:14px;margin-top:16px}
.card{display:block;background:var(--card);border:1px solid #ffffff12;border-radius:10px;overflow:hidden;color:inherit;text-decoration:none;transition:transform .15s,border-color .15s}
.card:hover{transform:translateY(-2px);border-color:var(--amber)}
.card.pick{border-color:#f3c98b99;box-shadow:0 0 0 1px #f3c98b44,0 8px 30px #f3c98b14}
.card img{display:block;width:100%;height:auto;background:#0a1220}
.card .body{padding:10px 13px 13px}
.card h3{margin:0 0 4px;font-size:17px;font-weight:600;line-height:1.25}
.card h3 small{display:block;font-weight:400;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim)}
.card p{margin:4px 0;font-size:14px;color:#d6cfbd}
.cost{font:12px/1.55 ui-monospace,Menlo,Consolas,monospace!important;color:var(--dim)!important}
.cost b{color:#f6dcae;font-weight:600}.cost i{opacity:.7}
.tag{float:right;font:11px/1 ui-monospace,Menlo,monospace;color:#1b1408;background:var(--amber);border-radius:999px;padding:4px 8px;margin-left:8px}
.card:not(.pick) .tag{background:#ffffff1c;color:var(--dim)}
.wide{grid-column:span 2}.duo{display:block;background:#0a1220}.duo img:first-child{width:50%;margin:0 auto}
.duo .strip{width:100%}
.band{display:block;margin-top:16px;border-radius:10px;overflow:hidden;border:1px solid #ffffff12;background:var(--card);color:inherit;text-decoration:none}
.band img{display:block;width:100%}.band .body{padding:10px 13px 13px}.band h3{margin:0;font-size:17px}.band p{margin:4px 0;font-size:14px;color:#d6cfbd;max-width:900px}
.note{border-left:2px solid var(--amber);padding:2px 0 2px 14px;margin:18px 0;max-width:820px;color:#d6cfbd;font-size:15px}
@media(max-width:700px){.wide{grid-column:span 1}.duo img:first-child{width:100%}}
</style></head><body>
<h1>Getting small</h1>
<p class="lede">Rendering studies for the two-level Latent Hunt world: what a big container of images looks like from outside, and what it feels like to shrink and go in. Everything here is real British Library data (1,080,814 images; 165 grid blocks and 150 clusters cut for testing) drawn with the game’s posture: one pass, instanced draws, no post-processing. Every card opens a live demo you can fly around in.</p>
<p class="lede"><a href="render-lab/minimal.html">Minimal example: fly, click, enter, exit</a> · <a href="shared/README.md">shared module API</a> · frame times are headless Chromium on SwiftShader (software GL on a desktop CPU, 1280×720) — useful for ranking techniques, not a phone number.</p>

<h2>What a container looks like</h2>
<p class="lede">The whole top level is one texture atlas and one or two draw calls. The question is what to put on the surface so you can guess what is inside.</p>
<div class="grid">${data.variants.map(card).join('\n')}</div>

${[0, 1].map(vi => `<a class="band" href="render-lab/study.html?s=lod&vi=${vi}"><img loading="lazy" src="img/lod-${vi}.webp" alt=""><div class="body"><h3>Level of detail · ${vi ? 'cluster cells' : 'grid blocks'}</h3>
<p>Far to touching: flat tint → low-mip mosaic → sharp thumbnails → the shell dithers open on warm inner walls and floating pictures. Size (clusters), rim glow and mote count all grow with log(count), so a 50,000-image container reads differently from a 300-image one. ${(() => { const k = Object.keys(meas).find(k => k.startsWith('lod|') && k.endsWith('|200') && (vi ? k.includes('cluster') : k.includes('grid'))); const m = meas[k], m2 = meas[k?.replace('|200', '|2000')]; return m ? `<span class="cost"><b>${m.calls - 2}</b> draws · <b>${m.ms}</b> ms at 200 · <b>${m2?.ms}</b> ms at 2,000 (software GL)</span>` : ''; })()}</p></div></a>`).join('\n')}

${[0, 2].map(i => `<a class="band" href="render-lab/sampling.html?v=${encodeURIComponent(i ? 'grid block · 4×4' : 'cluster · 4×4')}"><img loading="lazy" src="img/sampling-${i}.webp" alt=""><div class="body"><h3>Which thumbnails? · ${i ? 'grid block' : 'cluster'}, 16 shown</h3>
<p>Same container, three sampling policies. Coverage is the mean best cosine between everything inside and the pictures shown. Density (medoids of k-means modes) wins at every size on both tracks; farthest-point “diverse” is worse than random once you show 16 or more, because it spends its tiles on oddities.</p></div></a>`).join('\n')}

<h2>Going inside</h2>
<p class="lede">Shrink, breach, reveal. In every treatment the player stays put and the world scales up around them, so the target grows from object to landscape to sky while fog turns its neighbours into fading giants. The interior is real geometry sitting inside the shell, so a hole in the wall shows it with ordinary depth testing: no stencil, no render target, no second pass. Each demo has enter / exit, a scrub slider, 0.6 / 1.5 / 3 s durations, a slow-load switch and a reduced-motion switch. The exit is the same timeline run backwards at 0.6× the time, from wherever you have flown to.</p>
<div class="grid">${TREATMENTS.flatMap(tr => TRACKS.map(track => tcard(track, tr))).join('\n')}</div>
<p class="note">Reduced motion: the <a href="render-lab/enter.html?treatment=breach">demos</a> have a switch that replaces any treatment with a 0.3 s warm dip and no travel. The game’s reduced-motion mode should always take that path.</p>
</body></html>`;
  mkdirSync(here + 'gallery', { recursive: true });
  writeFileSync(here + 'gallery/index.html', html);
  writeFileSync(here + 'measurements.json', JSON.stringify(meas));
  const rows = data.variants.map(v => { const a = meas[`${v.study}|${v.name}|200`] || {}, b = meas[`${v.study}|${v.name}|2000`] || {}, at = v.atlas;
    return `| ${TITLES[v.study]} | ${v.name} | ${at.width}² | ${fmt(at.bytes.webp)} | ${at.bytes.ktx2 ? fmt(at.bytes.ktx2) : '–'} | ${fmt(at.gpuBytes.etc2_mips)} / ${fmt(at.gpuBytes.rgba8_mips)} | ${a.calls - 2} | ${(a.triangles || 0).toLocaleString()} | ${a.ms ?? '–'} | ${(b.triangles || 0).toLocaleString()} | ${b.ms ?? '–'} |`; });
  for (const k of Object.keys(meas).filter(k => k.startsWith('lod|') && k.endsWith('|200'))) { const a = meas[k], b = meas[k.replace('|200', '|2000')] || {};
    rows.push(`| LOD stack | ${k.split('|')[1]} | 4096² | (same atlas) | | | ${a.calls - 2} | ${a.triangles.toLocaleString()} | ${a.ms} | ${(b.triangles || 0).toLocaleString()} | ${b.ms ?? '–'} |`); }
  writeFileSync(here + '../../studies/render/table.md', `| study | variant | atlas | WebP | KTX2 | GPU (ETC2 / RGBA8, with mips) | draws | tris @200 | ms @200 | tris @2,000 | ms @2,000 |\n|---|---|---|---|---|---|---|---|---|---|---|\n${rows.join('\n')}\n`);
  console.error('gallery written');
}
