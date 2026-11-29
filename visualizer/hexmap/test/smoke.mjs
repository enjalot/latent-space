// Smoke test: load a synthetic baked bundle headless and check the page reaches each zoom rung, opens a book and
// shows a picture's information.
//   HEXMAP_DATA=<folder holding test-synth/> PLAYWRIGHT=<folder with node_modules/playwright-core> [HEXMAP_SWEEP=<real bundles>] npm test
// Make the bundles with tools/make_test_map.py <folder> <latent-basemap checkout> (the pipeline's own CLI). A static server with range requests is started on
// 127.0.0.1 (random port) for the page and the data; config.js is replaced by one pointing at it.
import { createServer } from 'node:http';
import { createReadStream, existsSync, readdirSync, statSync } from 'node:fs';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';

const PAGE = fileURLToPath(new URL('..', import.meta.url)), DATA = process.env.HEXMAP_DATA, BUNDLE = process.env.HEXMAP_BUNDLE || 'test-plus2', OTHER = process.env.HEXMAP_OTHER || 'test-base';
if (!DATA || !existsSync(join(DATA, BUNDLE, 'manifest.json'))) { console.error(`no bundle at ${DATA}/${BUNDLE}: run tools/make_test_map.py first`); process.exit(2); }
import pw from '../../../tools/playwright.cjs'; const { chromium } = pw;
import { sweep } from '../tools/sweep.mjs';      // PLAYWRIGHT=<folder with node_modules/playwright-core>

const TYPES = { '.js': 'text/javascript', '.mjs': 'text/javascript', '.html': 'text/html', '.css': 'text/css', '.json': 'application/json', '.webp': 'image/webp' };
const CONFIG = `export default { dataRoot: '/data/', defaultBundle: '${BUNDLE}', toggle: [{ bundle: '${OTHER}' }, { bundle: '${BUNDLE}' }], rewrite: [] };`;
const server = createServer((req, res) => {
  const url = decodeURIComponent(req.url.split('?')[0]);
  if (url === '/page/config.js') { res.writeHead(200, { 'content-type': 'text/javascript' }); return res.end(CONFIG); }
  const [root, rest] = url.startsWith('/data/') ? [DATA, url.slice(6)] : url.startsWith('/page/') ? [PAGE, url.slice(6) || 'index.html'] : [null];
  const file = root && normalize(join(root, rest));
  if (!file || !file.startsWith(normalize(root)) || !existsSync(file) || statSync(file).isDirectory()) { res.writeHead(404); return res.end(); }
  const size = statSync(file).size, type = TYPES[extname(file)] || 'application/octet-stream', m = /bytes=(\d+)-(\d*)/.exec(req.headers.range || '');
  if (m) { const a = +m[1], b = m[2] ? Math.min(+m[2], size - 1) : size - 1;
    res.writeHead(206, { 'content-type': type, 'content-range': `bytes ${a}-${b}/${size}`, 'content-length': b - a + 1, 'accept-ranges': 'bytes' });
    return req.method === 'HEAD' ? res.end() : createReadStream(file, { start: a, end: b }).pipe(res); }
  res.writeHead(200, { 'content-type': type, 'content-length': size, 'accept-ranges': 'bytes' });
  req.method === 'HEAD' ? res.end() : createReadStream(file).pipe(res);
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const base = `http://127.0.0.1:${server.address().port}/page/`;

const cache = process.env.PLAYWRIGHT_BROWSERS_PATH || `${process.env.HOME}/.cache/ms-playwright`;
const shell = readdirSync(cache).filter(d => d.startsWith('chromium_headless_shell')).sort().pop();
const browser = await chromium.launch({ executablePath: `${cache}/${shell}/chrome-headless-shell-linux64/chrome-headless-shell`,
  args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
const errors = []; page.on('pageerror', e => errors.push(String(e)));
const bad = []; page.on('response', r => { if (r.status() >= 400) bad.push(`${r.status()} ${r.url().replace(base, '')}`); });   // the page asks only for files the bundle lists
let failed = 0; const check = (ok, what) => { console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}`); if (!ok) failed++; };
const idle = () => page.waitForFunction('window.hexmap && hexmap.idle()', null, { timeout: 60000 });
try {
  await page.goto(base + 'index.html', { waitUntil: 'load' });
  await page.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 60000 }); await idle();
  check(await page.evaluate(() => hexmap.bundle) === BUNDLE, `opens ${BUNDLE}`);
  check(await page.evaluate(() => document.getElementById('ladder-box').hidden), 'zoom guide hidden by default');
  check(await page.evaluate(() => document.querySelectorAll('#show button').length) === 2, 'two show buttons (Everything, Light the additions)');
  check(await page.evaluate(() => document.getElementById('top').offsetHeight) <= 56, 'one-row header');
  const panelOpen = () => page.evaluate(() => !document.body.classList.contains('panel-closed'));
  const p0 = await panelOpen(); await page.evaluate(() => document.getElementById('panel-btn').click());
  check((await panelOpen()) !== p0, 'header button collapses / expands the options'); await page.evaluate(() => document.getElementById('panel-btn').click());
  await page.evaluate(() => document.querySelectorAll('#zoomguide button')[1].click()); await page.waitForTimeout(500);
  check(await page.evaluate(() => !document.getElementById('ladder-box').hidden && location.hash.includes('zg=1')), 'Zoom guide switch shows the ladder (kept in the hash)');
  const rungs = await page.evaluate(() => [...document.querySelectorAll('#ladder .rung')].map(b => b.textContent.trim()));
  check(rungs.length >= 4, `zoom ladder has ${rungs.length} rungs: ${rungs.join(', ')}`);
  for (let i = 0; i < rungs.length; i++) {
    await page.evaluate(i => document.querySelectorAll('#ladder .rung')[i].click(), i);
    await page.waitForTimeout(900); await idle();
    const here = await page.evaluate(() => [...document.querySelectorAll('#ladder .rung')].findIndex(b => b.classList.contains('here')));
    check(here === i || (i === rungs.length - 1 && here >= i - 1), `rung ${i} (${rungs[i]}) reached (ladder shows ${here})`);
  }
  for (const w of [0.5, 3, 12, 40]) for (const [fx, fy] of [[-0.2, -0.2], [1.2, -0.1], [-0.1, 1.2], [1.1, 1.1]]) {     // open water at several zooms
    await page.evaluate(([w, fx, fy]) => { const L = hexmap.B.fits.land; hexmap.setHexW(w, L[0] + fx * (L[2] - L[0]), L[1] + fy * (L[3] - L[1])); }, [w, fx, fy]);
    await page.waitForTimeout(200); await idle();
  }
  await page.evaluate(() => { const L = hexmap.B.fits.land; hexmap.setHexW(40, (L[0] + L[2]) / 2, (L[1] + L[3]) / 2); }); await idle();
  const cell = await page.evaluate(() => { for (const b of hexmap.G.ready()) return b.orig[0]; return -1; });
  check(cell >= 0, 'cells loaded at cell zoom');
  await page.evaluate(c => hexmap.openBook(c), cell);
  await page.waitForFunction(() => document.querySelectorAll('#book .card').length > 0, null, { timeout: 30000 }).catch(() => {});
  check(await page.evaluate(() => document.querySelectorAll('#book .card').length) > 0, 'book opens with pictures');
  await page.evaluate(() => document.querySelector('#book .card').click());
  await page.waitForFunction(() => hexmap.infoShown?.shown?.length > 0, null, { timeout: 30000 }).catch(() => {});
  const info = await page.evaluate(() => hexmap.infoShown);
  check(!!info?.shown?.length, `picture information shown (${info?.shown?.join(', ') || 'none'})`);
  await page.evaluate(() => { document.querySelector('#book .viewer .v-x')?.click(); document.querySelector('#book .b-x')?.click(); });
  const before = await page.evaluate(() => ({ ...hexmap.cam }));
  await page.evaluate(() => document.querySelectorAll('#version button')[0].click());
  await page.waitForFunction(o => hexmap.bundle === o, OTHER, { timeout: 30000 }).catch(() => {}); await page.waitForTimeout(500);
  const after = await page.evaluate(() => ({ b: hexmap.bundle, ...hexmap.cam }));
  check(after.b === OTHER && Math.abs(after.cx - before.cx) < 1e-6 && Math.abs(after.k - before.k) < 1e-9, `toggle opens ${OTHER} at the same view`);
  await page.evaluate(() => { location.hash = location.hash.replace(/show=\d/, '') + '&show=2'; });
  await page.reload({ waitUntil: 'load' }); await page.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 60000 });
  check(await page.evaluate(() => hexmap.state.mode) === 0, 'an old show=2 link falls back to Everything');
  check(errors.length === 0, `no page errors${errors.length ? ': ' + errors.slice(0, 3).join(' | ') : ''}`);
  check(bad.length === 0, `no 4xx/5xx responses (water panned at 4 zooms)${bad.length ? ': ' + bad.slice(0, 4).join(' | ') : ''}`);
} catch (e) { check(false, 'unexpected: ' + e.message); }
// Zoom-sweep stability at device scale 2 with far tiles arriving late: no frame may jump (level switches, glow around
// coasts). Mean luminance change between scale-compensated frames over the centre crop (tools/sweep.mjs). The synthetic
// bundle is flat; HEXMAP_SWEEP=<bundle>,<bundle> (folders under HEXMAP_DATA) also sweeps real maps, which is where the
// old level-switch flicker measured 11-13 against 2-5 now.
for (const name of [BUNDLE, ...(process.env.HEXMAP_SWEEP || '').split(',').filter(Boolean)]) try {
  const hi = await browser.newPage({ viewport: { width: 600, height: 600 }, deviceScaleFactor: 2 });
  hi.on('pageerror', e => errors.push(String(e)));
  await hi.route('**/baked/far/**', r => setTimeout(() => r.continue().catch(() => {}), 150));
  await hi.goto(base + 'index.html#bundle=' + name, { waitUntil: 'load' });
  await hi.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 60000 });
  const sw = await sweep(hi, { w0: 1.0, w1: 5, steps: 40 });
  const means = sw.map(s => s.mean).sort((a, b) => a - b), med = means[means.length >> 1], max = means[means.length - 1];
  check(max < 8 && max < 3 * med + 3, `${name}: zoom sweep at DPR 2 is steady (median ${med.toFixed(2)}, max ${max.toFixed(2)}; limit 8 and 3x median + 3)`);
  await hi.close();
} catch (e) { check(false, `${name}: zoom sweep: ${e.message}`); }
check(errors.length === 0, `no page errors after the sweep${errors.length ? ': ' + errors.slice(0, 3).join(' | ') : ''}`);
await browser.close(); server.close();
console.log(failed ? `${failed} check(s) failed` : 'all checks passed');
process.exit(failed ? 1 : 0);
