// Legibility measurement for techniques.html, in two passes around tools/ocr_rectify.py:
//   node ocr-run.mjs capture   photograph every panel at every setting -> ocr/shots/<config>/<technique>.png + ocr/rows.json
//   (python ocr_rectify.py     flatten each row back to face-on and enlarge it -> ocr/crops/*.png + ocr/crops.json)
//   node ocr-run.mjs read      Tesseract (tesseract.js, English, one text line per image) on every crop -> ocr/read.json
// Headless Chromium, software GL, device pixel ratio 1.
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';
import { mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { launch, BASE } from './shot.mjs';
// the render track's data folder: TEXT_RENDER, else `render` in configs/text.toml; tesseract.js is installed in <render>/node/
const RENDER = process.env.TEXT_RENDER || execFileSync('python3', [new URL('../../../../pipeline/settings.py', import.meta.url).pathname, 'text', 'get', 'render'], { encoding: 'utf8' }).trim();
const require = createRequire(`${RENDER}/node/`);
const OUT = `${RENDER}/ocr/`;
const CONFIGS = [];
for (const [tilt, axis] of [[0, 'turn'], [30, 'turn'], [60, 'turn'], [75, 'turn'], [60, 'lean']]) for (const ground of ['dark', 'light']) for (const set of [0, 1, 2]) CONFIGS.push({ tilt, axis, ground, set });

if (process.argv[2] === 'capture') {
  const extra = process.argv[3] ? JSON.parse(process.argv[3]) : {}, tag = process.argv[4] || 'base';
  // optional filters in the extra settings: { views: ['turn0', 'turn60'], grounds: ['busy'] } (grounds replaces dark / light)
  const views = extra.views, grounds = extra.grounds; delete extra.views; delete extra.grounds;
  const configs = (grounds ? CONFIGS.filter(c => c.ground === 'dark').flatMap(c => grounds.map(g => ({ ...c, ground: g }))) : CONFIGS).filter(c => !views || views.includes(c.axis + c.tilt));
  const browser = await launch(), page = await (await browser.newContext({ viewport: { width: 1500, height: 1000 }, deviceScaleFactor: 1 })).newPage();
  await page.goto(BASE + 'techniques.html', { waitUntil: 'load' }); await page.waitForFunction('window.lab && lab.ready && lab.measured', null, { timeout: 120000 });
  const all = [];
  for (const c of configs) {
    const name = `${tag}-${c.axis}${c.tilt}-${c.ground}-${c.set}`; mkdirSync(`${OUT}shots/${name}`, { recursive: true });
    await page.evaluate(k => lab.set(k), { ...c, ...extra }); await page.waitForFunction('lab.ready', null, { timeout: 60000 });
    const rows = await page.evaluate('lab.rows()');
    for (const t of rows) {
      await page.evaluate(id => { const t = lab.tiles.find(t => t.tech.id === id); t.view.scrollIntoView({ block: 'center' }); lab.gallery.draw(); }, t.id);
      await page.waitForTimeout(60);
      await page.locator('.tile .view').nth(rows.indexOf(t)).screenshot({ path: `${OUT}shots/${name}/${t.id}.png` });
      all.push({ config: name, ...c, tag, id: t.id, rows: t.rows });
    }
    console.log(name);
  }
  writeFileSync(`${OUT}rows-${tag}.json`, JSON.stringify(all)); await browser.close();
} else if (process.argv[2] === 'read') {
  const tag = process.argv[3] || 'base';
  const { createWorker } = require('tesseract.js'), crops = JSON.parse(readFileSync(`${OUT}crops-${tag}.json`, 'utf8')), N = 6;
  const workers = await Promise.all(Array.from({ length: N }, async () => { const w = await createWorker('eng', 1, { cachePath: `${RENDER}/node/tessdata` }); await w.setParameters({ tessedit_pageseg_mode: '7' }); return w; }));
  let next = 0, done = 0; const out = new Array(crops.length);
  await Promise.all(workers.map(async w => { while (next < crops.length) { const i = next++, c = crops[i]; const { data } = await w.recognize(OUT + c.file); out[i] = { ...c, read: data.text.trim(), confidence: data.confidence }; if (++done % 200 === 0) console.log(done, '/', crops.length); } }));
  writeFileSync(`${OUT}read-${tag}.json`, JSON.stringify(out)); await Promise.all(workers.map(w => w.terminate()));
}
