// Smoke test: load a synthetic baked bundle headless and check the page reaches each zoom rung, opens a book and
// shows a picture's information.
//   HEXMAP_DATA=<folder holding test-synth/> PLAYWRIGHT=<folder with node_modules/playwright-core> [HEXMAP_SWEEP=<real bundles>] [HEXMAP_FACETS=<bundles with facets>] [HEXMAP_TEXT=<text bundles>] [HEXMAP_DESIGN=<bundles with design data>] [HEXMAP_TIMELINE=<a timeline bundle folder>] [HEXMAP_ADDITIONS=<bundles with a collection set>] npm test
// Make the bundles with tools/make_test_map.py <folder> <latent-basemap checkout> (the pipeline's own CLI). A static server with range requests is started on
// 127.0.0.1 (random port) for the page and the data; config.js is replaced by one pointing at it.
import { createServer } from 'node:http';
import { createReadStream, existsSync, readdirSync, statSync } from 'node:fs';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';

const PAGE = fileURLToPath(new URL('..', import.meta.url)), DATA = process.env.HEXMAP_DATA, BUNDLE = process.env.HEXMAP_BUNDLE || 'test-plus2', OTHER = process.env.HEXMAP_OTHER || 'test-base';
if (!DATA || !existsSync(join(DATA, BUNDLE, 'manifest.json'))) { console.error(`no bundle at ${DATA}/${BUNDLE}: run tools/make_test_map.py first`); process.exit(2); }
import pw from '../../../tools/playwright.cjs'; const { chromium } = pw;
import { sweep } from '../tools/sweep.mjs';
import { decodeRGB } from './png.mjs';      // PLAYWRIGHT=<folder with node_modules/playwright-core>

const TYPES = { '.js': 'text/javascript', '.mjs': 'text/javascript', '.html': 'text/html', '.css': 'text/css', '.json': 'application/json', '.webp': 'image/webp' };
const CONFIG = `export default { dataRoot: '/data/', defaultBundle: '${BUNDLE}', toggle: [{ bundle: '${OTHER}' }, { bundle: '${BUNDLE}' }], rewrite: [] };`;
// the same page at /hidden/ with hidden maps (config maps[].hidden): one listed map, two hidden ones
const HIDDEN = `export default { dataRoot: '/data/', maps: [{ id: 'shown', label: 'Shown', bundle: '${BUNDLE}' }, { id: 'secret', label: 'Secret', bundle: '${OTHER}', hidden: true },
  { id: 'secret2', label: 'Secret two', bundle: 'no-such-bundle', hidden: true }], defaultMap: 'shown', rewrite: [] };`;
// a timeline map (HEXMAP_TIMELINE=<bundle folder>, e.g. OpenAlex Live 2026-11): the page at /pagetl/ with a config naming it
const TLB = (process.env.HEXMAP_TIMELINE || '').replace(/\/+$/, ''), TLROOT = TLB ? TLB.split('/').slice(0, -1).join('/') : '', TLNAME = TLB ? TLB.split('/').pop() : '';
const CONFIG_TL = `export default { dataRoot: '/tl/', maps: [{ id: 'live', bundle: '${TLNAME}', noun: ['work', 'works'] }], defaultMap: 'live', rewrite: [] };`;
const server = createServer((req, res) => {
  const url = decodeURIComponent(req.url.split('?')[0]);
  if (url === '/page/config.js') { res.writeHead(200, { 'content-type': 'text/javascript' }); return res.end(CONFIG); }
  if (url === '/hidden/config.js') { res.writeHead(200, { 'content-type': 'text/javascript' }); return res.end(HIDDEN); }
  if (url === '/pagetl/config.js') { res.writeHead(200, { 'content-type': 'text/javascript' }); return res.end(CONFIG_TL); }
  const [root, rest] = url.startsWith('/data/') ? [DATA, url.slice(6)] : url.startsWith('/page/') ? [PAGE, url.slice(6) || 'index.html'] : url.startsWith('/hidden/') ? [PAGE, url.slice(8) || 'index.html'] : url.startsWith('/pagetl/') ? [PAGE, url.slice(8) || 'index.html'] : url.startsWith('/tl/') && TLROOT ? [TLROOT, url.slice(4)] : [null];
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
  // the deepest zoom is a 256 px hexagon on every map (a deeper link opens there, the wheel stops there), and a click on a
  // cell opens its book directly (there is no in-cell view of its pictures)
  const lim = await page.evaluate(() => { hexmap.setHexW(1000); return Math.sqrt(3) * hexmap.cam.k; });
  await page.mouse.move(640, 420); for (let i = 0; i < 5; i++) await page.mouse.wheel(0, -200); await page.waitForTimeout(300);
  const lim2 = await page.evaluate(() => Math.sqrt(3) * hexmap.cam.k);
  check(Math.abs(lim - 256) < 0.5 && Math.abs(lim2 - 256) < 0.5, `the deepest zoom is a 256 px hexagon (a deeper setting opens at ${lim.toFixed(1)} px, the wheel stops at ${lim2.toFixed(1)} px)`);
  await page.evaluate(c => { const C = hexmap.B.cells; hexmap.setHexW(40, C.x[c], C.y[c]); }, cell); await idle();
  const at = await page.evaluate(c0 => { const c = hexmap.G.nearCell(hexmap.cam.cx, hexmap.cam.cy, 4), C = hexmap.B.cells, k = hexmap.cam.k; return { c, x: innerWidth / 2 + (C.x[c] - hexmap.cam.cx) * k, y: innerHeight / 2 + (C.y[c] - hexmap.cam.cy) * k }; }, cell);
  await page.mouse.click(at.x, at.y); await page.waitForFunction(() => document.getElementById('book').classList.contains('open'), null, { timeout: 5000 }).catch(() => {});
  check(await page.evaluate(c => document.getElementById('book').classList.contains('open') && hexmap.bookCell === c, at.c), 'a click on a cell opens its book directly');
  await page.evaluate(() => document.querySelector('#book .b-x')?.click()); await page.waitForTimeout(400);
  await page.evaluate(() => { const L = hexmap.B.fits.land; hexmap.setHexW(40, (L[0] + L[2]) / 2, (L[1] + L[3]) / 2); }); await idle();      // back to the view the toggle check expects (inside both bundles' bounds)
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
  check(after.b === OTHER && Math.abs(after.cx - before.cx) < 1e-6 && Math.abs(after.k - before.k) < 1e-9, `toggle opens ${OTHER} at the same view${after.b === OTHER && Math.abs(after.k - before.k) < 1e-9 ? "" : ` (${JSON.stringify(before)} -> ${JSON.stringify(after)})`}`);
  await page.evaluate(() => { location.hash = location.hash.replace(/show=\d/, '') + '&show=2'; });
  await page.reload({ waitUntil: 'load' }); await page.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 60000 });
  check(await page.evaluate(() => hexmap.state.mode) === 0, 'an old show=2 link falls back to Everything');
  check(errors.length === 0, `no page errors${errors.length ? ': ' + errors.slice(0, 3).join(' | ') : ''}`);
  check(bad.length === 0, `no 4xx/5xx responses (water panned at 4 zooms)${bad.length ? ': ' + bad.slice(0, 4).join(' | ') : ''}`);
} catch (e) { check(false, 'unexpected: ' + e.message); }
// The design system: with no stored choice the page opens dark on a light or dark system (owner, 2026-12-07), before the
// first paint; Light is remembered; Auto follows the system and is remembered too; the page's colours follow; the map
// chooser opens from the header, moves with the arrow keys, Esc closes it.
try {
  for (const scheme of ['light', 'dark']) {
    const ctx = await browser.newContext({ viewport: { width: 1000, height: 700 }, colorScheme: scheme }), mp = await ctx.newPage(), merr = []; mp.on('pageerror', e => merr.push(String(e)));
    await mp.goto(base + 'index.html', { waitUntil: 'commit' });
    const first = await mp.waitForFunction(() => document.documentElement.dataset.mode, null, { timeout: 30000 }).then(h => h.jsonValue());      // set by index.html before the stylesheet
    await mp.waitForLoadState('load'); await mp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 60000 });
    const m0 = await mp.evaluate(() => ({ html: document.documentElement.dataset.mode, theme: hexmap.theme.mode, pref: hexmap.appearance.pref, on: [...document.querySelectorAll('#appearance button')].map(b => b.dataset.ap + (b.classList.contains('on') ? '*' : '')).join(' '), bg: getComputedStyle(document.getElementById('top')).backgroundColor }));
    check(first === 'dark' && m0.html === 'dark' && m0.theme === 'dark' && m0.pref === 'dark' && m0.on === 'dark* light auto', `system ${scheme}: the page opens dark before the first paint (${first}; theme ${m0.theme}, header ${m0.bg}; Appearance ${m0.on})`);
    await mp.evaluate(() => document.querySelector('#appearance [data-ap="light"]').click()); await mp.waitForTimeout(200);
    await mp.reload({ waitUntil: 'load' }); await mp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 60000 });
    const m1 = await mp.evaluate(() => ({ html: document.documentElement.dataset.mode, pref: hexmap.appearance.pref, on: document.querySelector('#appearance .on')?.dataset.ap }));
    check(m1.html === 'light' && m1.pref === 'light' && m1.on === 'light', `system ${scheme}: choosing Light is remembered after a reload (${JSON.stringify(m1)})`);
    await mp.evaluate(() => document.querySelector('#appearance [data-ap="auto"]').click());
    check(await mp.evaluate(() => document.documentElement.dataset.mode) === scheme, `system ${scheme}: Auto follows the system`);
    await mp.reload({ waitUntil: 'load' }); await mp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 60000 });
    const m2 = await mp.evaluate(() => ({ html: document.documentElement.dataset.mode, pref: hexmap.appearance.pref }));
    check(m2.html === scheme && m2.pref === 'auto', `system ${scheme}: Auto is remembered after a reload (${JSON.stringify(m2)})`);
    if (scheme === 'light') {
      await mp.waitForFunction(() => document.querySelector('.pk-card'), null, { timeout: 10000 }).catch(() => {});
      const single = await mp.evaluate(() => hexmap.maps.length < 2);
      if (single) check(await mp.evaluate(() => !document.getElementById('picker-btn').hidden && document.getElementById('picker-btn').classList.contains('single')), 'one map in the config: the header shows it, with no chooser to open');
      else {
        await mp.evaluate(() => document.getElementById('picker-btn').click()); await mp.waitForTimeout(300);
        const pk = await mp.evaluate(() => ({ open: hexmap.picker.open, cards: document.querySelectorAll('.pk-card').length, cur: document.querySelector('.pk-card.on')?.getAttribute('aria-selected'), focus: document.activeElement?.classList.contains('pk-card') }));
        await mp.keyboard.press('Escape'); const closed = await mp.evaluate(() => !hexmap.picker.open && document.getElementById('picker').hidden);
        check(pk.open && pk.cards >= 2 && pk.cur === 'true' && pk.focus && closed, `the map chooser opens with ${pk.cards} cards, the current one marked and focused; Esc closes it`);
      }
      check(await mp.evaluate(() => !document.querySelector('.col-btn')), 'a bundle without design data offers no Colour switch');
      check(await mp.evaluate(() => !document.getElementById('timebar') && !hexmap.TL), 'no time bar on a map without a timeline');
    }
    check(merr.length === 0, `system ${scheme}: no page errors${merr.length ? ': ' + merr.slice(0, 2).join(' | ') : ''}`);
    await ctx.close();
  }
} catch (e) { check(false, 'design system: ' + e.message); }
// Hidden maps (config maps[].hidden): not in the chooser, open by their link, and while one is open the chooser lists it
// as the current map but not the other hidden ones
try {
  const hp = await browser.newPage({ viewport: { width: 1000, height: 700 } }), herr = [], hbad = []; hp.on('pageerror', e => herr.push(String(e)));
  hp.on('response', r => { if (r.status() >= 400) hbad.push(`${r.status()} ${r.url()}`); });
  const hb = base.replace(/page\/$/, 'hidden/'), cards = () => hp.evaluate(() => [...document.querySelectorAll('.pk-card')].map(b => b.dataset.id + (b.classList.contains('on') ? '*' : '')).join(','));
  await hp.goto(hb + 'index.html', { waitUntil: 'load' }); await hp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 60000 }); await hp.waitForTimeout(500);
  const c0 = await cards();
  check(await hp.evaluate(() => hexmap.bundle) === BUNDLE && c0 === 'shown*' && await hp.evaluate(() => document.getElementById('picker-btn').classList.contains('single')), `hidden maps are not in the chooser (cards: ${c0})`);
  await hp.goto(hb + 'index.html#map=secret', { waitUntil: 'load' }); await hp.reload({ waitUntil: 'load' });
  await hp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 60000 }); await hp.waitForTimeout(500);
  const c1 = await cards(), h1 = await hp.evaluate(() => ({ b: hexmap.bundle, hash: location.hash }));
  check(h1.b === OTHER && c1 === 'shown,secret*' && /map=secret(&|$)/.test(h1.hash), `a hidden map opens by its link (#map=secret: ${h1.b}); the chooser lists it as current, not the other hidden one (cards: ${c1})`);
  await hp.evaluate(() => document.querySelector('.pk-card[data-id="shown"]').click()); await hp.waitForFunction(b => hexmap.bundle === b, BUNDLE, { timeout: 30000 }).catch(() => {}); await hp.waitForTimeout(500);
  const c2 = await cards();
  check(c2 === 'shown*', `choosing a listed map drops the hidden one from the chooser (cards: ${c2})`);
  check(herr.length === 0 && hbad.length === 0, `hidden maps: no page errors or 4xx/5xx${herr.length + hbad.length ? ': ' + [...herr, ...hbad].slice(0, 3).join(' | ') : ''}`);
  await hp.close();
} catch (e) { check(false, 'hidden maps: ' + e.message); }
// A picture map keeps one tuned colour per cell from the whole-map view until pictures take over (15 px): the colour at the
// centres of the same cells, read at six zooms through the far-tile hand-over and the cell layer (1 to 13 px), stays that
// of the far view, never the density ramp. Compared per zoom against the far view: a hue histogram weighted by chroma and
// the mean colour of the samples (the space between cells and Deep field's count frame are not sampled), in both modes.
try {
  for (const scheme of ['dark', 'light']) {
    const ctx = await browser.newContext({ viewport: { width: 700, height: 600 }, colorScheme: scheme }); await ctx.addInitScript(m => { try { localStorage.setItem('hexmap.appearance', m); } catch {} }, scheme); const cp = await ctx.newPage();      // the mode by its stored choice: the page opens dark otherwise
    await ctx.addInitScript(() => { try { localStorage.setItem('hexmap.panel', '0'); } catch {} });
    await cp.goto(base + 'index.html', { waitUntil: 'load' }); await cp.waitForFunction('window.hexmap && hexmap.state.ready && hexmap.idle()', null, { timeout: 60000 });
    // cells near the fullest region's middle (loaded at 6 px), as map points
    const pts = await cp.evaluate(async () => { const c = hexmap.B.clusters.slice().sort((a, b) => b.n_cells - a.n_cells)[0], x = (c.box[0] + c.box[2]) / 2, y = (c.box[1] + c.box[3]) / 2;
      hexmap.setHexW(6, x, y); await new Promise(r => { const t = () => (hexmap.idle() ? r() : setTimeout(t, 100)); setTimeout(t, 200); });
      const out = []; for (const b of hexmap.G.ready()) for (let i = 0; i < b.n; i += 3) { const q = b.qr[i * 2], r = b.qr[i * 2 + 1], px = Math.sqrt(3) * (q + r / 2), py = 1.5 * r; if (Math.abs(px - x) < 40 && Math.abs(py - y) < 34) out.push([px, py, 0.3 * b.col[i * 4] + 0.59 * b.col[i * 4 + 1] + 0.11 * b.col[i * 4 + 2], Math.log(1 + b.count[i])]); }
      return { x, y, out: out.slice(0, 1500) }; });
    const stats = [];
    for (const w of [1.0, 1.6, 2.4, 3.5, 6, 9, 13]) {
      await cp.evaluate(([w, x, y]) => hexmap.setHexW(w, x, y), [w, pts.x, pts.y]); await cp.waitForTimeout(150); await cp.waitForFunction('hexmap.idle()', null, { timeout: 60000 });
      const cam = await cp.evaluate(() => ({ ...hexmap.cam, W: innerWidth, H: innerHeight }));
      const { W, rgb } = decodeRGB(await cp.screenshot());
      const hist = new Float64Array(12), mean = [0, 0, 0], corr = []; let n = 0, wsum = 0;
      for (const [px, py, sl, lc] of pts.out) {
        const sx = Math.round((px - cam.cx) * cam.k + cam.W / 2), sy = Math.round((py - cam.cy) * cam.k + cam.H / 2); if (sx < 2 || sy < 60 || sx > cam.W - 3 || sy > cam.H - 3) continue;
        const o = (sy * W + sx) * 3, r = rgb[o], g = rgb[o + 1], b = rgb[o + 2]; n++; mean[0] += r; mean[1] += g; mean[2] += b; corr.push([0.3 * r + 0.59 * g + 0.11 * b, sl, lc]);
        const mx = Math.max(r, g, b), mn = Math.min(r, g, b), c = mx - mn; if (c < 8) continue;
        let h = mx === r ? ((g - b) / c) % 6 : mx === g ? (b - r) / c + 2 : (r - g) / c + 4; h = (h + 6) % 6; hist[Math.floor(h * 2) % 12] += c; wsum += c;
      }
      stats.push({ w, n, corr, mean: mean.map(v => v / Math.max(1, n)), hist: [...hist].map(v => v / Math.max(1, wsum)) });
    }
    const ref = stats[0]; let worst = 0, worstMean = 0, at2 = '';
    for (const st of stats.slice(1)) { const dh = st.hist.reduce((a, v, i) => a + Math.abs(v - ref.hist[i]), 0), dm = Math.hypot(...st.mean.map((v, i) => v - ref.mean[i])); if (dh > worst) { worst = dh; at2 = `${st.w} px`; } worstMean = Math.max(worstMean, dm); }
    if (worst >= 0.6 || worstMean >= 45) console.log(JSON.stringify(stats.map(s => [s.w, s.n, s.mean.map(Math.round)])));
    check(ref.n > 50 && worst < 0.6 && worstMean < 45, `${scheme}: a picture map's cells keep the far view's colours from 1 to 13 px (${ref.n} cell centres; hue histogram distance at most ${worst.toFixed(2)}${at2 ? ' at ' + at2 : ''}, limit 0.6; mean colour moves at most ${worstMean.toFixed(1)}, limit 45: far texels average several cells before tuning)`);
    // count is not in the fill: at 9 px a drawn cell's brightness follows its count no more than its stored colour does
    const cc = (A, i, j) => { const n = A.length, ma = A.reduce((s, a) => s + a[i], 0) / n, mb = A.reduce((s, a) => s + a[j], 0) / n; let sab = 0, saa = 0, sbb = 0; for (const a of A) { sab += (a[i] - ma) * (a[j] - mb); saa += (a[i] - ma) ** 2; sbb += (a[j] - mb) ** 2; } return sab / Math.sqrt(saa * sbb || 1); };
    const c9 = stats.find(st => st.w === 9).corr, drawn = cc(c9, 0, 2), stored = cc(c9, 1, 2);
    check(Math.abs(drawn - stored) < 0.15, `${scheme}: count is not in a picture map's fill (brightness-count correlation drawn ${drawn.toFixed(2)}, stored colours ${stored.toFixed(2)})`);
    await ctx.close();
  }
} catch (e) { check(false, 'picture colours through the zoom: ' + e.message); }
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
// Filters on picture maps: HEXMAP_FACETS=<bundle>,<bundle> (e.g. bl1m). The middle two bins of each number facet are chosen:
// the lit count equals the manifest's totals, the trail says "in range", the book counts its pictures in range, Clear restores.
for (const name of (process.env.HEXMAP_FACETS || '').split(',').filter(Boolean)) try {
  const fp = await browser.newPage({ viewport: { width: 1280, height: 800 } }); const ferr = []; fp.on('pageerror', e => ferr.push(String(e)));
  await fp.goto(base + 'index.html#bundle=' + name, { waitUntil: 'load' });
  await fp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 90000 }); await fp.waitForFunction('hexmap.idle()', null, { timeout: 90000 });
  const r = await fp.evaluate(async () => { const f = hexmap.FC.list.find(x => x.kind === 'number'); if (!f) return null; const a = Math.floor(f.nb / 2); await hexmap.FC.set(f.key, a, a + 1); const A = hexmap.FC.active;
    return { key: f.key, total: A.total, want: f.totals[a] + f.totals[a + 1], text: A.text, hash: hexmap.FC.hash(), far: !!A.far }; });
  await fp.waitForTimeout(400); await fp.waitForFunction('hexmap.idle()', null, { timeout: 90000 });
  const st = await fp.evaluate(() => ({ fam: document.getElementById('h-fam-n').textContent, cellA: hexmap.level.cellA, held: hexmap.G.stats.cellsHeld, n: hexmap.B.manifest.n_cells }));
  check(!!r && r.total === r.want && /in range/.test(st.fam), `${name}: ${r?.key} ${r?.text} lights ${r?.total} pictures (the manifest's totals ${r?.want}); trail: ${st.fam}`);
  check(st.held === st.n && !r.far, `${name}: every cell drawn while the filter is on (${st.held} of ${st.n}), no share picture`);
  const cell = await fp.evaluate(() => { const A = hexmap.FC.active; let best = -1; for (let i = 0; i < A.inr.length; i++) if (A.inr[i] > 2 && A.inr[i] < hexmap.B.cells.count[i] && (best < 0 || hexmap.B.cells.count[i] < hexmap.B.cells.count[best])) best = i; return best; });
  await fp.evaluate(c => hexmap.openBook(c), cell);
  await fp.waitForFunction(() => hexmap.bookFacet, null, { timeout: 30000 }).catch(() => {});
  const bf = await fp.evaluate(c => ({ ...hexmap.bookFacet, inr: hexmap.FC.active.inr[c] }), cell);
  check(bf.n === bf.inr && bf.total > bf.n, `${name}: the book counts ${bf.n} of ${bf.total} pictures in range (the table says ${bf.inr})`);
  await fp.evaluate(() => { document.querySelector('#book .b-x')?.click(); return hexmap.setFacet(null, null, null, true); });
  check(await fp.evaluate(() => hexmap.FC.active === null && !location.hash.includes('fc=') || hexmap.FC.active === null), `${name}: Clear removes the filter`);
  check(ferr.length === 0, `${name}: no page errors with a filter${ferr.length ? ': ' + ferr.slice(0, 3).join(' | ') : ''}`);
  await fp.close();
} catch (e) { check(false, `${name}: filters: ${e.message}`); }
// Text maps (manifest.kind = "text"): HEXMAP_TEXT=<bundle>,<bundle> (folders under HEXMAP_DATA). Every rung is reached,
// nothing about pictures is requested, district names and cell text are drawn, a hover shows titles, a click lists the works.
for (const name of (process.env.HEXMAP_TEXT || '').split(',').filter(Boolean)) try {
  const tp = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  const terr = [], tbad = [], urls = [];
  tp.on('pageerror', e => terr.push(String(e))); tp.on('request', r => urls.push(r.url().replace(base, '')));
  tp.on('response', r => { if (r.status() >= 400) tbad.push(`${r.status()} ${r.url().replace(base, '')}`); });
  const tidle = () => tp.waitForFunction('window.hexmap && hexmap.idle()', null, { timeout: 90000 });
  await tp.goto(base + 'index.html#bundle=' + name + '&zg=1', { waitUntil: 'load' });
  await tp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 90000 }); await tidle();
  check(await tp.evaluate(() => !!hexmap.B.text && hexmap.B.manifest.kind === 'text'), `${name}: opens as a text map`);
  check(await tp.evaluate(() => ['g-previews', 'g-show'].every(id => document.getElementById(id).hidden) && document.getElementById('to3d').hidden), `${name}: picture controls hidden (previews, additions, 3D link)`);
  const legend = await tp.evaluate(() => ({ shown: !document.getElementById('legend').hidden, ticks: hexmap.legend, title: document.getElementById('lg-t').textContent }));
  check(legend.shown && legend.ticks?.length >= 2 && legend.ticks[0] === '1', `${name}: density legend "${legend.title}" with ticks ${legend.ticks?.join(', ')}`);
  const rungs = await tp.evaluate(() => [...document.querySelectorAll('#ladder .rung')].map(b => b.textContent.trim()));
  check(rungs.join(',') === 'Whole map,Families,Regions,Districts,Cells', `${name}: rungs are ${rungs.join(', ')}`);
  // aim at the fullest region so that every rung has land under the centre
  await tp.evaluate(() => { const c = hexmap.B.clusters.slice().sort((a, b) => b.n_cells - a.n_cells)[0], l = hexmap.B.labels.find(l => l.kind === 'cluster' && l.id === c.id);      // its name's anchor is on its own land
    window.aim = [l ? l.x : c.label[0], l ? l.y : c.label[1]]; }); await tidle();
  const seen = {}, tiny = await tp.evaluate(() => hexmap.fitBox(hexmap.B.cells.land, 1.04).k * Math.sqrt(3) >= 2.2);      // a map so small that the whole-map view already is the Families rung
  for (let i = 0; i < rungs.length; i++) {
    await tp.evaluate(i => { if (i) hexmap.setView(aim[0], aim[1], Math.log2(hexmap.cam.k)); document.querySelectorAll('#ladder .rung')[i].click(); }, i);      // the whole-map rung recentres
    await tp.waitForTimeout(900); await tidle();
    const st = await tp.evaluate(() => ({ here: [...document.querySelectorAll('#ladder .rung')].findIndex(b => b.classList.contains('here')), names: hexmap.namesShown, districts: hexmap.districtsShown, cells: hexmap.cellTextShown, edges: hexmap.districtEdges || 0, cut: hexmap.TXT.stats.cut, hud: hexmap.hud,
      trail: [...document.querySelectorAll('#hud .part:not([hidden]) button')].map(b => b.textContent).filter(Boolean).join(' › ') }));
    seen[rungs[i]] = st;
    check(st.here === i || (tiny && i <= 1 && st.here <= 1), `${name}: rung ${i} (${rungs[i]}) reached (ladder shows ${st.here}; names ${st.names}, districts ${st.districts}, cell texts ${st.cells}; trail: ${st.trail})`);
  }
  check(seen.Districts.districts > 0 && seen.Districts.cells === 0 && !!seen.Districts.hud.district, `${name}: district names drawn at the Districts rung (${seen.Districts.districts}), district in the trail (${seen.Districts.hud.district})`);
  check(seen.Districts.edges > 0 && seen.Cells.edges > 0, `${name}: district borders drawn (${seen.Districts.edges} edges at the Districts rung, ${seen.Cells.edges} at Cells)`);
  check(seen.Cells.cells > 0 && seen.Cells.districts === 0 && !!seen.Cells.hud.cell, `${name}: cell text drawn at the Cells rung (${seen.Cells.cells} cells, ${seen.Cells.cut} cut short), cell text in the trail (${seen.Cells.hud.cell})`);
  // hover the cell under the middle of the free area: its tooltip carries the cell's text and its first titles
  const at = await tp.evaluate(() => { const c = hexmap.G.nearCell(hexmap.cam.cx, hexmap.cam.cy, 4), C = hexmap.B.cells, k = hexmap.cam.k; return { c, n: C.count[c], x: innerWidth / 2 + (C.x[c] - hexmap.cam.cx) * k, y: innerHeight / 2 + (C.y[c] - hexmap.cam.cy) * k }; });
  await tp.mouse.move(at.x - 3, at.y - 3); await tp.mouse.move(at.x, at.y);
  await tp.waitForFunction(c => hexmap.tip?.cell === c && hexmap.tip.titles?.length > 0, at.c, { timeout: 30000 }).catch(() => {});
  const tip = await tp.evaluate(() => ({ ...hexmap.tip, shown: !document.getElementById('tip').hidden, lines: document.querySelectorAll('#tip .tp-l li').length, meta: document.querySelector('#tip .tp-m')?.textContent }));
  check(tip.shown && tip.cell === at.c && tip.lines >= Math.min(3, at.n) && tip.lines <= 5 && !!tip.titles?.[0], `${name}: tooltip shows "${tip.text}" · ${tip.meta} · ${tip.lines} titles (first: ${String(tip.titles?.[0]).slice(0, 60)})`);
  await tp.mouse.click(at.x, at.y);
  await tp.waitForFunction(c => hexmap.listShown?.cell === c, at.c, { timeout: 30000 }).catch(() => {});
  const list = await tp.evaluate(() => ({ ...hexmap.listShown, li: document.querySelectorAll('#list .l-rows li .l-t').length, title: document.querySelector('#list .l-title')?.textContent, links: document.querySelectorAll('#list .l-rows a[href^="http"]').length,
    labels: [...new Set([...document.querySelectorAll('#list .l-rows .k')].map(k => k.textContent))], tipHidden: document.getElementById('tip').hidden }));
  check(list.cell === at.c && list.n === at.n && list.li === Math.min(at.n, 150), `${name}: list opens with the cell's ${at.n} works ("${list.title}", ${list.li} rows made, fields ${list.labels.join(', ')}, ${list.links} links)`);
  await tp.keyboard.press('Escape'); await tp.waitForTimeout(300);
  check(await tp.evaluate(() => !document.getElementById('list').classList.contains('open') && hexmap.listShown === null), `${name}: Esc closes the list`);
  for (const w of [0.5, 3, 12, 40, 120]) for (const [fx, fy] of [[-0.2, -0.2], [1.2, -0.1], [-0.1, 1.2], [1.1, 1.1]]) {     // open water at several zooms
    await tp.evaluate(([w, fx, fy]) => { const L = hexmap.B.fits.land; hexmap.setHexW(w, L[0] + fx * (L[2] - L[0]), L[1] + fy * (L[3] - L[1])); }, [w, fx, fy]);
    await tp.waitForTimeout(150); await tidle();
  }
  // filters (when the bundle has facets): a category and a range, alone and together, the far share picture of a map
  // over the cell budget, the hash, the list's marking
  const facets = await tp.evaluate(() => hexmap.FC.list.map(f => ({ key: f.key, kind: f.kind, labels: f.labels, totals: f.totals })));
  if (facets.length) {
    await tp.evaluate(() => { hexmap.flyTo(hexmap.fitBox(hexmap.B.cells.land, 1.04), 0); }); await tp.waitForTimeout(300); await tidle();
    const big = await tp.evaluate(() => hexmap.B.manifest.n_cells > 700000);
    const cat = facets.find(f => f.kind === 'category'), num = facets.find(f => f.kind === 'number');
    if (cat) {
      const r = await tp.evaluate(async ([k, l]) => { await hexmap.setFacetValues(k, [l]); const A = hexmap.FC.active; return { total: A.total, text: A.text, far: !!A.far || !!hexmap.FC.active, hash: location.hash, on: document.querySelectorAll('.fx-val.on').length, fam: document.getElementById('h-fam-n').textContent }; }, [cat.key, cat.labels[0]]);
      await tidle();
      check(r.total === cat.totals[0] && r.on === 1, `${name}: ${cat.key} = ${cat.labels[0]} lights ${r.total} works (the manifest's total ${cat.totals[0]}); trail: ${r.fam}`);
    }
    if (num) {
      const r = await tp.evaluate(async k => { const f = hexmap.FC.list.find(x => x.key === k), a = Math.floor(f.nb / 2); hexmap.FC.sel.clear(); await hexmap.FC.set(k, a, a + 1); const A = hexmap.FC.active; return { total: A.total, want: f.totals[a] + f.totals[a + 1], text: A.text }; }, num.key);
      await tidle();
      check(r.total === r.want, `${name}: ${num.key} ${r.text} lights ${r.total} works (the manifest's totals ${r.want})`);
    }
    if (cat && num) {
      const r = await tp.evaluate(async ([k, l]) => { await hexmap.setFacetValues(k, [l]); await new Promise(r => setTimeout(r, 400)); const A = hexmap.FC.active; return { n: A.parts.length, est: A.estimated, total: A.total, text: A.text, hash: hexmap.FC.hash() }; }, [cat.key, cat.labels[0]]);
      await tidle();
      const jointOn = await tp.evaluate(() => !!hexmap.FC.joint);
      check(r.n === 2 && r.est === !jointOn && r.total > 0 && r.total < cat.totals[0], `${name}: both filters together (${r.text}: ${jointOn ? 'exactly' : 'about'} ${r.total} works); hash fc=${r.hash}`);
      const tp2 = await browser.newPage({ viewport: { width: 900, height: 700 } });
      await tp2.goto(base + 'index.html#bundle=' + name + '&fc=' + encodeURIComponent(r.hash), { waitUntil: 'load' });
      await tp2.waitForFunction('window.hexmap && hexmap.state.ready && hexmap.FC.active', null, { timeout: 90000 }).catch(() => {});
      const back = await tp2.evaluate(() => ({ text: hexmap.FC.active?.text, total: hexmap.FC.active?.total, share: !!hexmap.FC.active }));
      check(back.text === r.text && back.total === r.total, `${name}: a link with fc= opens the same filters (${back.text})`); await tp2.close();
    }
    if (big) {
      // the far view of a map over the cell budget: lit pixels with the filter differ from the unfiltered view, and no cells are drawn
      const lum = () => tp.evaluate(() => new Promise(done => { hexmap.afterFrame = (gl, cv) => { hexmap.afterFrame = null; const w = cv.width, h = cv.height, px = new Uint8Array(w * h * 4); gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px); let s = 0; for (let i = 0; i < px.length; i += 4) s += px[i] + px[i + 1] + px[i + 2]; done(s / (w * h * 3)); }; hexmap.setView(hexmap.cam.cx, hexmap.cam.cy, Math.log2(hexmap.cam.k)); }));
      const withF = await lum(), level = await tp.evaluate(() => hexmap.level.cellA);
      await tp.evaluate(() => hexmap.setFacet(null, null, null, true)); await tidle(); const without = await lum();
      check(level === 0 && without - withF > 0.8,      // most of the frame is water, so the difference is small in the mean
      `${name}: far view is lit from the share picture (mean brightness ${withF.toFixed(2)} with the filters, ${without.toFixed(2)} without; no cells drawn)`);
    }
    // Facets counted together (joint-1): the owner's case, a year range up to 2000 with one field. The map-wide total equals
    // an independent sum over the far table read here; at cell zoom a lit cell always holds a matching work and an unlit
    // one never does (the cell's own records, the ones its list shows); the per-facet tables and cells.bin are not fetched.
    if (cat && num && await tp.evaluate(() => !!hexmap.FC.joint)) {
      const J = await tp.evaluate(() => hexmap.B.manifest.baked.facets_joint);
      const pick = await tp.evaluate(([nk, ck]) => { const nf = hexmap.FC.list.find(f => f.key === nk), cf = hexmap.FC.list.find(f => f.key === ck); let z = Math.floor(nf.nb / 2); for (let i = 0; i < nf.nb; i++) if (nf.hi(i) === 2000) z = i;
        const ci = Math.max(0, cf.labels.indexOf('Computer Science')); return { z, ci, label: cf.labels[ci] }; }, [num.key, cat.key]);
      const sel = await tp.evaluate(async ([nk, ck, p]) => { hexmap.FC.sel.clear(); await hexmap.FC.set(nk, 0, p.z); await hexmap.setFacetValues(ck, [p.label]); document.getElementById('home').click(); const A = hexmap.FC.active;      // the whole-map view: with a filter on, the trail speaks for the whole map
        return { total: A.total, text: A.text, est: A.estimated }; }, [num.key, cat.key, pick]);
      await tp.waitForTimeout(1100); await tidle();
      const trail = await tp.evaluate(() => document.getElementById('h-fam-n').textContent);
      const { gunzipSync } = await import('node:zlib'), { readFileSync } = await import('node:fs');
      const fb = gunzipSync(readFileSync(join(DATA, name, J.far.file + '.gz'))), dv = new DataView(fb.buffer, fb.byteOffset, fb.byteLength), g = dv.getUint32(0, true), np = dv.getUint32(4, true);
      const ki = J.keys.indexOf(num.key), kc = J.keys.indexOf(cat.key), mult = [1]; for (let k = 1; k < J.radix.length; k++) mult[k] = mult[k - 1] * J.radix[k - 1];
      let want = 0; const co = 16 + 10 * g, no = co + 2 * np;
      for (let i = 0; i < np; i++) { const c = dv.getUint16(co + 2 * i, true); if (Math.floor(c / mult[ki]) % J.radix[ki] <= pick.z && Math.floor(c / mult[kc]) % J.radix[kc] === pick.ci) want += dv.getUint32(no + 4 * i, true); }
      check(sel.total === want && !sel.est && trail.includes(want.toLocaleString('en-US')) && !/about/.test(trail), `${name}: ${sel.text}: ${sel.total} works, the far table's own sum is ${want}; trail: ${trail}`);
      // cell zoom on the region with most matches
      await tp.evaluate(() => { const A = hexmap.FC.active, id = [...A.byCluster.entries()].sort((a, b) => b[1] - a[1])[0][0], l = hexmap.B.labels.find(l => l.kind === 'cluster' && l.id === id); hexmap.setHexW(90, l.x, l.y); });
      await tp.waitForTimeout(400); await tidle();
      const probe = await tp.evaluate(async () => {
        const A = hexmap.FC.active, k = hexmap.cam.k, lit = [], unlit = []; let nLit = 0, nUn = 0, exact = true;
        for (const b of hexmap.G.visible) { if (!b.facInr || b.facExact !== true) { exact = false; continue; }
          for (let i = 0; i < b.n; i++) { const c = b.orig[i], C = hexmap.B.cells, sx = (C.x[c] - hexmap.cam.cx) * k, sy = (C.y[c] - hexmap.cam.cy) * k; if (Math.abs(sx) > innerWidth / 2 || Math.abs(sy) > innerHeight / 2) continue;
            if (b.facInr[i] > 0) { nLit++; if ((b.facShare[i] > 0) !== true) exact = false; lit.push([c, b.facInr[i], C.count[c]]); } else { nUn++; if (b.facShare[i] !== 0) exact = false; unlit.push([c, 0, C.count[c]]); } } }
        const some = (a, n) => a.sort((p, q) => p[2] - q[2]).filter((_, i) => i % Math.max(1, Math.floor(a.length / n)) === 0).slice(0, n), out = [];
        for (const [c, said, count] of [...some(lit, 8), ...some(unlit.filter(u => u[2] >= 5), 8)]) { const recs = await hexmap.B.cellInfo(c); out.push({ c, said, count, found: recs.filter(r => A.inRange(r)).length, n: recs.length }); }
        return { nLit, nUn, exact, out };
      });
      const bad = probe.out.filter(o => o.found !== o.said || o.n !== o.count), litS = probe.out.filter(o => o.said > 0), unS = probe.out.filter(o => o.said === 0);
      check(probe.exact && probe.nLit > 0 && probe.nUn > 0 && litS.length >= 3 && unS.length >= 3 && bad.length === 0 && litS.every(o => o.found >= 1) && unS.every(o => o.found === 0),
        `${name}: at cell zoom ${probe.nLit} cells lit, ${probe.nUn} unlit; ${litS.length} lit cells sampled hold ${litS.map(o => `${o.found}/${o.n}`).join(', ')} matching works (as the table says), ${unS.length} unlit cells hold ${unS.map(o => `${o.found}/${o.n}`).join(', ')}${bad.length ? '; WRONG: ' + JSON.stringify(bad.slice(0, 3)) : ''}`);
      const tables = urls.filter(u => new RegExp(`facets/(${facets.map(f => f.key).join('|')})\\.bin|${name}/cells\\.bin`).test(u));
      check(tables.length === 0, `${name}: no per-facet table and no cells.bin fetched for filtering${tables.length ? ': ' + tables.slice(0, 3).join(' | ') : ''}`);
      await tp.evaluate(() => hexmap.setFacet(null, null, null, true)); await tidle();
    }
    // the list marks works outside the filter
    if (num) {
      await tp.evaluate(async ([k, c]) => { const f = hexmap.FC.list.find(x => x.key === k); await hexmap.FC.set(k, f.nb - 3, f.nb - 2); await hexmap.openList(c); }, [num.key, at.c]);
      await tp.waitForFunction(() => hexmap.listFacet, null, { timeout: 30000 }).catch(() => {});
      const lf = await tp.evaluate(() => ({ ...hexmap.listFacet, out: document.querySelectorAll('#list .l-rows li.out').length, count: document.querySelector('#list .l-count').textContent }));
      check(lf.total === at.n && lf.out === lf.total - lf.n, `${name}: the list marks works outside the filter (${lf.count}; ${lf.out} dimmed)`);
      await tp.keyboard.press('Escape'); await tp.evaluate(() => hexmap.setFacet(null, null, null, true)); await tidle();
    }
  }
  const pics = urls.filter(u => /\/atlas\/|\/lod\d|far-meta|far-add|members|\.blob|stores\//.test(u));
  check(pics.length === 0, `${name}: nothing about pictures requested (${urls.length} requests)${pics.length ? ': ' + pics.slice(0, 3).join(' | ') : ''}`);
  check(await tp.evaluate(() => hexmap.cam.k * Math.sqrt(3)) <= 256.5 && await tp.evaluate(() => { hexmap.setHexW(999); return hexmap.cam.k * Math.sqrt(3); }) >= 255.5, `${name}: zoom stops at 256 px hexagons`);
  check(tbad.length === 0, `${name}: no 4xx/5xx responses${tbad.length ? ': ' + tbad.slice(0, 4).join(' | ') : ''}`);
  check(terr.length === 0, `${name}: no page errors${terr.length ? ': ' + terr.slice(0, 3).join(' | ') : ''}`);
  await tp.close();
} catch (e) { check(false, `${name}: text map: ${e.message}`); }
// Design data (manifest.design, design-1): HEXMAP_DESIGN=<bundle>,<bundle> (folders under HEXMAP_DATA). Coast contours
// drawn from the distance field, "Colour by" offers the bundle's sets (none chosen at first), choosing one draws outlines
// near in and the set's far tiles far out, a legend row isolates its group on hover and keeps it on a click, the hover
// card shows the cell's breakdown, the fill toggle and the hash round-trip, and the picker shows the baked thumbnail.
for (const name of (process.env.HEXMAP_DESIGN || '').split(',').filter(Boolean)) try {
  const dp = await browser.newPage({ viewport: { width: 1280, height: 800 } }), derr = [], dbad = [];
  dp.on('pageerror', e => derr.push(String(e))); dp.on('response', r => { if (r.status() >= 400 && !r.url().includes('/stores/')) dbad.push(`${r.status()} ${r.url().replace(base, '')}`); });
  const didle = () => dp.waitForFunction('window.hexmap && hexmap.idle()', null, { timeout: 120000 });
  await dp.goto(base + 'index.html#bundle=' + name, { waitUntil: 'load' }); await dp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 90000 }); await didle();
  const d0 = await dp.evaluate(() => ({ ok: hexmap.DS.ok, sets: hexmap.SETS.available().map(s => s.key), key: hexmap.SETS.key, buttons: document.querySelectorAll('.col-btn').length, contours: hexmap.contours || 0 }));
  check(d0.ok && d0.key === null && d0.buttons === d0.sets.length, `${name}: design data read; a Colour switch on each colourable field (${d0.sets.join(', ')}); none on at first`);
  await dp.evaluate(() => { const c = hexmap.B.clusters.slice().sort((a, b) => b.n_cells - a.n_cells)[0]; hexmap.setHexW(6, c.box[0], (c.box[1] + c.box[3]) / 2); }); await dp.waitForTimeout(300); await didle();
  check(await dp.evaluate(() => hexmap.contours || 0) > 0, `${name}: coast contours drawn at a region's edge (${await dp.evaluate(() => hexmap.contours)} levels)`);
  if (d0.sets.length) {
    const key = d0.sets[0];
    await dp.evaluate(k => document.querySelector(`.col-btn[data-key="${k}"]`).click(), key); await dp.waitForFunction(k => hexmap.SETS.key === k && hexmap.SETS.ix, key, { timeout: 30000 });
    await dp.evaluate(() => hexmap.setHexW(1.2)); await dp.waitForTimeout(300); await didle();
    const far = await dp.evaluate(k => hexmap.DS.setTiles(k)?.stats.tiles || 0, key);
    check(far > 0, `${name}: ${key}: the set's far tiles load (${far})`);
    await dp.evaluate(() => { const c = hexmap.B.clusters.slice().sort((a, b) => b.n_cells - a.n_cells)[0]; hexmap.setHexW(24, (c.box[0] + c.box[2]) / 2, (c.box[1] + c.box[3]) / 2); }); await dp.waitForTimeout(300); await didle();
    const near = await dp.evaluate(() => ({ segs: hexmap.G.visible.reduce((a, b) => a + (hexmap.SETS.lines(b)?.n || 0), 0), rows: document.querySelectorAll('#set-legend .sl-row').length, groups: hexmap.SETS.set.groups.length, hash: location.hash }));
    check(near.segs > 0 && near.rows === near.groups, `${name}: ${key}: outlines near in (${near.segs} segments), a legend row per group (${near.rows})`);
    const row = await dp.locator('#set-legend .sl-row').nth(1).boundingBox();
    await dp.mouse.move(row.x + 30, row.y + row.height / 2); await dp.waitForTimeout(200);
    const iso = await dp.evaluate(() => [...(hexmap.SETS.iso || [])]);
    await dp.mouse.click(row.x + 30, row.y + row.height / 2); await dp.mouse.move(5, 790); await dp.waitForTimeout(200);
    const lock = await dp.evaluate(() => ({ iso: [...(hexmap.SETS.iso || [])], lock: [...hexmap.SETS.lock] }));
    check(iso.join() === '1' && lock.iso.join() === '1' && lock.lock.join() === '1', `${name}: hovering a legend row isolates its group (${iso}); a click keeps it after the pointer leaves (${lock.iso})`);
    const fill0 = await dp.evaluate(() => hexmap.state.setFill);      // outlines and the fill by largest group are both on by default
    await dp.evaluate(() => { document.getElementById('set-fill').click(); }); await dp.waitForTimeout(400);
    const at = await dp.evaluate(() => { const c = hexmap.G.nearCell(hexmap.cam.cx, hexmap.cam.cy, 4), C = hexmap.B.cells, k = hexmap.cam.k; return { x: innerWidth / 2 + (C.x[c] - hexmap.cam.cx) * k, y: innerHeight / 2 + (C.y[c] - hexmap.cam.cy) * k }; });
    await dp.mouse.move(at.x - 2, at.y - 2); await dp.mouse.move(at.x, at.y); await dp.waitForTimeout(800);
    const tip = await dp.evaluate(() => ({ rows: document.querySelectorAll('#tip .tp-sr').length, fill: hexmap.state.setFill, hash: location.hash }));
    check(fill0 && tip.rows > 0 && !tip.fill && /cb=/.test(tip.hash) && /sv=0/.test(tip.hash) && /iso=1/.test(tip.hash), `${name}: the fill is on by default; the hover card shows the cell's ${key} breakdown (${tip.rows} rows); fill switched off; the link carries it (${tip.hash.match(/cb=[^&]*|sv=0|iso=[^&]*/g)?.join(' ')})`);
    await dp.evaluate(() => localStorage.removeItem('hexmap.setopts'));      // the link alone, not the remembered choice
    await dp.reload({ waitUntil: 'load' }); await dp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 90000 });
    const back = await dp.evaluate(() => ({ key: hexmap.SETS.key, fill: hexmap.state.setFill, lock: [...hexmap.SETS.lock].join() }));
    check(back.key === key && !back.fill && back.lock === '1', `${name}: a link with cb= opens the same colouring (${JSON.stringify(back)})`);
  }
  await dp.waitForFunction(() => document.querySelector('.pk-cur-thumb img')?.naturalWidth > 0, null, { timeout: 15000 }).catch(() => {});
  const th = await dp.evaluate(() => document.querySelector('.pk-cur-thumb img')?.naturalWidth || 0);
  check(th > 0, `${name}: the picker shows the baked thumbnail (${th} px wide)`);
  check(derr.length === 0 && dbad.length === 0, `${name}: no page errors and no 4xx/5xx with design data${derr.length + dbad.length ? ': ' + [...derr, ...dbad].slice(0, 3).join(' | ') : ''}`);
  await dp.close();
} catch (e) { check(false, `${name}: design data: ${e.message}`); }
// Tuned far tiles (design far_tuned, picture maps in HEXMAP_DESIGN): far tiles and cells agree at the hand-over. The colour
// at the same cell centres just before it (far tiles only) and just after (cells only), at device scale 2, in both modes:
// mean difference per channel under 4 of 255 (the bake measures 0.25; the far tiles tuned in the shader were 3 to 8).
for (const name of (process.env.HEXMAP_DESIGN || '').split(',').filter(Boolean)) try {
  for (const scheme of ['dark', 'light']) {
    const ctx = await browser.newContext({ viewport: { width: 700, height: 600 }, deviceScaleFactor: 2, colorScheme: scheme }); await ctx.addInitScript(m => { try { localStorage.setItem('hexmap.appearance', m); } catch {} }, scheme); const hp = await ctx.newPage();
    await ctx.addInitScript(() => { try { localStorage.setItem('hexmap.panel', '0'); } catch {} });
    await hp.goto(base + 'index.html#bundle=' + name, { waitUntil: 'load' }); await hp.waitForFunction('window.hexmap && hexmap.state.ready && hexmap.idle()', null, { timeout: 90000 });
    if (!(await hp.evaluate(() => hexmap.hand?.tuned))) { check(false, `${name} ${scheme}: tuned far tiles not used`); await ctx.close(); continue; }
    const pts = await hp.evaluate(async () => { const c = hexmap.B.clusters.slice().sort((a, b) => b.n_cells - a.n_cells)[0], x = (c.box[0] + c.box[2]) / 2, y = (c.box[1] + c.box[3]) / 2;
      hexmap.setHexW(6, x, y); await new Promise(r => { const t = () => (hexmap.idle() ? r() : setTimeout(t, 100)); setTimeout(t, 200); });
      const out = []; for (const b of hexmap.G.ready()) for (let i = 0; i < b.n; i++) { const q = b.qr[i * 2], r = b.qr[i * 2 + 1]; out.push([Math.sqrt(3) * (q + r / 2), 1.5 * r]); }
      return { x, y, out, hand: hexmap.hand }; });
    const grab = async w => { await hp.evaluate(([w, x, y]) => hexmap.setHexW(w, x, y), [w, pts.x, pts.y]); await hp.waitForTimeout(200); await hp.waitForFunction('hexmap.idle()', null, { timeout: 60000 });
      const cam = await hp.evaluate(() => ({ ...hexmap.cam, W: innerWidth, H: innerHeight })), img = decodeRGB(await hp.screenshot()), out = new Map();
      for (const [px, py] of pts.out) { const sx = Math.round(2 * ((px - cam.cx) * cam.k + cam.W / 2)), sy = Math.round(2 * ((py - cam.cy) * cam.k + cam.H / 2)); if (sx < 4 || sy < 130 || sx > img.W - 5 || sy > img.H - 5) continue; const o = (sy * img.W + sx) * 3; out.set(`${px},${py}`, [img.rgb[o], img.rgb[o + 1], img.rgb[o + 2]]); }
      return out; };
    const far = await grab(pts.hand.wHand * 0.92), cells = await grab(pts.hand.wFull * 1.08);
    let d = 0, n = 0; for (const [k, a] of far) { const b = cells.get(k); if (!b) continue; d += (Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]) + Math.abs(a[2] - b[2])) / 3; n++; }
    check(n > 200 && d / n < 4, `${name} ${scheme}: tuned far tiles and cells agree at the hand-over (${n} cell centres, mean difference ${(d / Math.max(1, n)).toFixed(2)} per channel, limit 4)`);
    await ctx.close();
  }
} catch (e) { check(false, `${name}: hand-over: ${e.message}`); }
// A timeline map (HEXMAP_TIMELINE): the time bar appears; stepping the months raises the total monotonically; a cell born in a
// later month is absent before it and present from it; tm= / tmm= round-trip through a reload; play stops at the last month.
if (TLB) try {
  const tbase = base.replace('/page/', '/pagetl/'), tp = await browser.newPage({ viewport: { width: 1280, height: 800 } }), terr = [];
  tp.on('pageerror', e => terr.push(String(e)));
  await tp.goto(tbase + 'index.html', { waitUntil: 'load' }); await tp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 120000 });
  const t0 = await tp.evaluate(() => ({ bar: !!document.getElementById('timebar'), steps: document.querySelectorAll('#timebar .tb-step').length, m: hexmap.TL?.m, last: hexmap.TL?.last }));
  check(t0.bar && t0.steps === t0.last + 1 && t0.m === t0.last, `timeline: the time bar shows ${t0.steps} steps, opening on the latest month`);
  const tot = await tp.evaluate(() => { const T = hexmap.TL, out = []; for (let m = 0; m <= T.last; m++) { T.go(m, false); out.push(T.total()); } return out; });
  check(tot.every((v, i) => !i || v >= tot[i - 1]) && tot[tot.length - 1] > tot[0], `timeline: the total rises month by month (${tot.map(v => (v / 1e6).toFixed(2) + 'M').join(', ')})`);
  const born = await tp.evaluate(async () => {
    const T = hexmap.TL; await new Promise(r => { const t = () => (T.index ? r() : setTimeout(t, 100)); t(); });
    const c = hexmap.B.clusters.find(c => T.clusterBorn(c) >= 2); if (!c) return null;
    hexmap.setHexW(20, (c.box[0] + c.box[2]) / 2, (c.box[1] + c.box[3]) / 2); T.go(T.last, false);
    await new Promise(r => { const t = () => (hexmap.idle() ? r() : setTimeout(t, 100)); setTimeout(t, 300); });
    for (const b of hexmap.G.visible) for (let i = 0; i < b.n; i++) { const k = T.bornOf(b, i); if (k >= 2 && k < 99) { T.go(k - 1, false); const before = T.hidden(b, i); T.go(k, false); const after = T.hidden(b, i); T.go(T.last, false); return { k, before, after, region: c.name }; } }
    return { none: true };
  });
  check(born && !born.none && born.before === true && born.after === false, `timeline: a cell born in month ${born?.k} is absent the month before and drawn from it (near ${born?.region})`);
  await tp.evaluate(() => { hexmap.TL.go(3, false); hexmap.TL.setMode(1); }); await tp.waitForTimeout(500);
  const h1 = await tp.evaluate(() => location.hash); await tp.reload({ waitUntil: 'load' }); await tp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 120000 });
  const back = await tp.evaluate(() => ({ m: hexmap.TL.m, mode: hexmap.TL.mode, label: document.querySelector('#timebar .tb-month').textContent }));
  check(/tm=3/.test(h1) && /tmm=1/.test(h1) && back.m === 3 && back.mode === 1, `timeline: the link keeps the month and the mode (${back.label}, ${back.mode ? '2026 so far' : 'this month'})`);
  await tp.evaluate(() => { hexmap.TL.go(hexmap.TL.last - 2, false); hexmap.TL.play(); });
  await tp.waitForFunction(() => !hexmap.TL.playing, null, { timeout: 8000 }).catch(() => {});
  const end = await tp.evaluate(() => ({ m: hexmap.TL.m, last: hexmap.TL.last, playing: hexmap.TL.playing }));
  check(end.m === end.last && !end.playing, `timeline: play advances to the last month and stops (${end.m} of ${end.last})`);
  check(terr.length === 0, `timeline: no page errors${terr.length ? ': ' + terr.slice(0, 2).join(' | ') : ''}`);
  await tp.close();
} catch (e) { check(false, 'timeline: ' + e.message); }
// Light the additions with one collection selected (HEXMAP_ADDITIONS=<bundle with a collection set>, e.g. monet104-plus8):
// for each added collection alone, the cells near its first Find place are lit exactly when the baked counts (the
// collection set's table, cells.bin order) give them at least one item of it, and the book of a lit cell counts exactly its
// items of that collection.
for (const name of (process.env.HEXMAP_ADDITIONS || '').split(',').filter(Boolean)) try {
  const { readFileSync } = await import('node:fs');
  const man = JSON.parse(readFileSync(join(DATA, name, 'manifest.json'), 'utf8')), set = man.design.sets.find(x => x.key === 'collection'), G1 = set.groups.length + 1;
  const ix = JSON.parse(readFileSync(join(DATA, name, 'baked/design/sets.json'), 'utf8')).sets.collection;
  const raw = readFileSync(join(DATA, name, set.files.table)), tab = set.dtype === '<u4' ? new Uint32Array(raw.buffer, raw.byteOffset, raw.byteLength / 4) : new Uint16Array(raw.buffer, raw.byteOffset, raw.byteLength / 2);
  const added = man.collections.filter(c => c.kind !== 'base');
  for (const c0 of [added.find(c => c.key === 'prelinger'), ...added.slice(0, 2)].filter(Boolean)) {      // the owner's case first
    const ap = await browser.newPage({ viewport: { width: 1100, height: 760 } }), aerr = []; ap.on('pageerror', e => aerr.push(String(e)));
    const off = added.filter(c => c.key !== c0.key).map(c => c.key).join(',');
    await ap.goto(`${base}index.html#bundle=${name}&show=1&off=${off}`, { waitUntil: 'load' }); await ap.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 90000 });
    const r = await ap.evaluate(async key => { const f = hexmap.B.find[key][0]; hexmap.setView(f[2], f[3], Math.log2(30 / Math.sqrt(3)));
      await new Promise(r => { const t = () => (hexmap.idle() ? r() : setTimeout(t, 150)); setTimeout(t, 400); });
      const out = []; for (const b of hexmap.G.visible) for (let i = 0; i < b.n; i += 3) { const c = b.orig[i], s = hexmap.selCount(c); if (s) out.push([c, s[0], s[1]]); } return out; }, c0.key);
    const g = ix.columns[c0.id]; let agree = 0, lit = 0, wrong = [];
    for (const [c, k, t] of r) { const want = tab[c * G1 + g]; if ((k > 0) === (want > 0) && k === want) agree++; else wrong.push([c, k, want]); if (k > 0) lit++; }
    check(r.length > 200 && !wrong.length && lit > 0, `${name}: ${c0.name} alone: ${lit} of ${r.length} sampled cells lit, each exactly where the baked counts hold it${wrong.length ? ` (disagree: ${JSON.stringify(wrong.slice(0, 3))})` : ''}`);
    const litCell = r.find(x => x[1] > 0)?.[0];
    if (litCell !== undefined) {
      await ap.evaluate(c => hexmap.openBook(c), litCell);
      await ap.waitForFunction(() => hexmap.bookSel, null, { timeout: 30000 }).catch(() => {});
      const bs = await ap.evaluate(() => ({ ...hexmap.bookSel, text: document.querySelector('#book .b-adds-t')?.textContent, only: document.querySelector('#book .b-only')?.textContent }));
      check(bs.n === tab[litCell * G1 + g] && (bs.by?.[c0.key] || 0) === bs.n && Object.keys(bs.by || {}).length === 1, `${name}: ${c0.name} alone: the book says "${bs.text}" (baked: ${tab[litCell * G1 + g]}), button "${bs.only}"`);
    }
    // far out (presence-1): at the whole map a texel is lit exactly when the collection's bit is set in the presence tile
    // under it; sampled at screen points whose 3 x 3 texel neighbourhood agrees (no edge cases), from a screenshot
    if (man.design.presence?.sets?.collection) {
      await ap.keyboard.press('Escape'); await ap.waitForTimeout(300);
      // far out around its first place: level-0 presence texels about 4 px (cells under 2 px, so the far view is drawn)
      await ap.evaluate(key => { const f = hexmap.B.find[key][0], fg = hexmap.B.baked.farGeom; hexmap.setView(f[2], f[3], Math.log2(4 * 1024 / fg.side)); }, c0.key);
      await ap.waitForFunction(() => hexmap.idle() && hexmap.presence?.add && hexmap.presence.mask > 0 && hexmap.presence.zt !== null, null, { timeout: 90000 });
      await ap.waitForTimeout(800);
      const pts = await ap.evaluate(async g => {
        const fg = hexmap.B.baked.farGeom, M = hexmap.B.manifest.design, P = M.presence.sets.collection, lv = hexmap.presence.zt;      // the level the page draws
        // the presence tiles under the view and the far tiles drawn there, decoded once; then each land texel's centre (its
        // own pixel: texels are about a pixel here). Only texels the far tile draws as solid land (alpha 250 or more) are
        // compared: a presence texel on a coast is land for a sliver of cell and drawn mostly as water, so its pixel shows
        // the water, not the lighting (about 10% of the texels with the bit; under 0.01% once the coast is left out)
        const W = innerWidth, H = innerHeight, S = fg.side / 2 ** lv, tiles = [], out = [], c0 = hexmap.toMap(360, 90), c1 = hexmap.toMap(W - 20, H - 40);
        const img = async u => { const r = await fetch(u); if (!r.ok) return null; const bm = await createImageBitmap(await r.blob()), c = new OffscreenCanvas(bm.width, bm.height), x = c.getContext('2d'); x.drawImage(bm, 0, 0); return x.getImageData(0, 0, bm.width, bm.height).data; };
        for (let ty = Math.floor((c0[1] - fg.origin[1]) / S); ty <= Math.floor((c1[1] - fg.origin[1]) / S); ty++) for (let tx = Math.floor((c0[0] - fg.origin[0]) / S); tx <= Math.floor((c1[0] - fg.origin[0]) / S); tx++) {
          if (!M.present['presence:collection'][lv]?.includes(ty * 2 ** lv + tx)) continue;
          const d = await img(hexmap.B.base + P.file.replace('{t}', lv).replace('{x}', tx).replace('{y}', ty)), L = await img(hexmap.B.base + `baked/far/${lv}/${tx}_${ty}.webp`);
          if (d && L) tiles.push([tx, ty, d, L]);
        }
        const p0 = hexmap.toMap(0, 0), p1 = hexmap.toMap(1, 1), sx = p1[0] - p0[0], sy = p1[1] - p0[1]; let nOff = 0;
        for (const [tx, ty, d, L] of tiles) for (let v = 0; v < 1024; v++) for (let u = 0; u < 1024; u++) {
          const i = (v * 1024 + u) * 4; if (d[i + 3] === 0 || L[i + 3] < 250) continue;
          const x = Math.floor((fg.origin[0] + (tx + (u + .5) / 1024) * S - p0[0]) / sx), y = Math.floor((fg.origin[1] + (ty + (v + .5) / 1024) * S - p0[1]) / sy);
          if (x < 360 || x >= W - 20 || y < 90 || y >= H - 40) continue;
          if (((d[i] | d[i + 1] << 8) >> g) & 1) out.push([x, y, 1]); else if (nOff++ % 7 === 0) out.push([x, y, 0]);
        }
        return { lv, out };
      }, ix.columns[c0.id]);
      await ap.evaluate(() => { document.getElementById('overlay').style.visibility = 'hidden'; });
      const { decodeRGB } = await import('./png.mjs'), img = decodeRGB(await ap.screenshot()), px3 = (x, y) => { const i = (y * img.W + x) * 3; return [img.rgb[i], img.rgb[i + 1], img.rgb[i + 2]]; };
      // distance from the typical unlit colour (names and pills hidden for the screenshot, so only the map is compared)
      const offc = pts.out.filter(p => p[2] === 0).map(p => px3(p[0], p[1])), med = [0, 1, 2].map(j => offc.map(c => c[j]).sort((a, b) => a - b)[offc.length >> 1] ?? 0), lum = (x, y) => { const c = px3(x, y); return Math.hypot(c[0] - med[0], c[1] - med[1], c[2] - med[2]); };
      const on = pts.out.filter(p => p[2] === 1).map(p => lum(p[0], p[1])), offv = pts.out.filter(p => p[2] === 0).map(p => lum(p[0], p[1])).sort((a, b) => a - b);
      const cut = offv[Math.floor(offv.length * 0.98)] ?? 0, litOn = on.filter(v => v > cut).length;
      check(on.length >= 20 && offv.length > 50 && litOn >= on.length * 0.99, `${name}: ${c0.name} alone far out (presence level ${pts.lv}, solid-land texels with its bit): ${litOn} of ${on.length} points over its bit lit (farther from the unlit colour than 98% of ${offv.length} points without it)`);
    }
    check(aerr.length === 0, `${name}: ${c0.name} alone: no page errors${aerr.length ? ': ' + aerr.slice(0, 2).join(' | ') : ''}`);
    await ap.close();
  }
} catch (e) { check(false, `${name}: additions selection: ${e.message}`); }
// Pictures on their way and pictures that cannot load, on a picture map (HEXMAP_ADDITIONS or HEXMAP_DESIGN). The test's
// server holds no thumbnail stores or source pictures, so both are played in the page: each picture's record gets a title
// and a link to another site, stored thumbnails come from a canvas. The hover card shows its shimmer while thumbnails and
// links are slowed (1.5 s), at the size it keeps, then the pictures; in the book, every stored thumbnail fails and every
// link is refused, so each card falls back from the store to the source and then to its text: its title, "Picture
// unavailable" with the source's site, no shimmer; its large view shows the same in the frame.
for (const name of [...new Set([...(process.env.HEXMAP_ADDITIONS || '').split(','), ...(process.env.HEXMAP_DESIGN || '').split(',')].filter(Boolean))].slice(0, 1)) try {
  const fp = await browser.newPage({ viewport: { width: 1100, height: 760 } }), ferr = []; fp.on('pageerror', e => ferr.push(String(e)));
  let refuse = false;
  const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAHElEQVR42mNk+M9Qz0AEYBxVSF+FAGQpAk0AAJcfAhGQb9q9AAAAAElFTkSuQmCC', 'base64');
  await fp.route(u => !u.host.startsWith('127.'), async r => { if (refuse) return r.abort(); await new Promise(z => setTimeout(z, 1500)); r.fulfill({ status: 200, contentType: 'image/png', body: PNG }); });
  await fp.goto(`${base}index.html#bundle=${name}`, { waitUntil: 'load' }); await fp.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 90000 });
  const cell = await fp.evaluate(async () => {
    const B = hexmap.B, cl = B.clusters[Math.floor(B.clusters.length / 3)], bx = cl.box; hexmap.setHexW(30, (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2);
    await new Promise(r => { const t = () => (hexmap.idle() ? r() : setTimeout(t, 150)); setTimeout(t, 300); });
    B.info ||= { collections: {} };
    B.cellInfo = async c => { const m = await B.members(c); return Array.from({ length: m.n }, (_, k) => ({ t: `Test picture ${c}-${k}`, u: `https://pictures.example.org/${c}/${k}.jpg` })); };
    B.cellInfoCached = () => true;
    const cv = document.createElement('canvas'); cv.width = cv.height = 32; cv.getContext('2d').fillStyle = '#7a8'; cv.getContext('2d').fillRect(0, 0, 32, 32);
    const blob = await new Promise(r => cv.toBlob(r, 'image/png'));
    window.__thumb = 'slow'; B.fetchThumb = async () => { if (window.__thumb === 'fail') throw new Error('test: the thumbnail store fails'); await new Promise(z => setTimeout(z, 1500)); return blob; };
    let best = -1, n = 0; for (const b of hexmap.G.visible) for (let i = 0; i < b.n; i++) { const c = b.orig[i], k = B.cells.count[c]; if (k > n && k < 150) { n = k; best = c; } } return best; });
  const at = await fp.evaluate(c => { const C = hexmap.B.cells; hexmap.setView(C.x[c], C.y[c], Math.log2(30 / Math.sqrt(3))); return { x: innerWidth / 2, y: innerHeight / 2 }; }, cell);
  await fp.waitForTimeout(800); await fp.mouse.move(at.x - 2, at.y - 2); await fp.mouse.move(at.x, at.y); await fp.waitForTimeout(700);
  const tip = () => fp.evaluate(() => ({ wait: document.querySelectorAll('#tip .tp-thumb.wait').length, in: document.querySelectorAll('#tip .tp-thumb.in').length, fail: document.querySelectorAll('#tip .tp-thumb.fail').length, h: document.getElementById('tip').offsetHeight }));
  const t0 = await tip(); await fp.waitForTimeout(4000); const t1 = await tip();
  check(t0.wait > 0 && t0.in === 0 && t1.in > 0 && t1.wait === 0 && t1.h === t0.h, `${name}: the hover card shows a shimmer while its pictures are on the way (${t0.wait} slots), then the pictures (${t1.in} in, ${t1.fail} failed), at one size (${t0.h} / ${t1.h} px)`);
  refuse = true; await fp.evaluate(() => { window.__thumb = 'fail'; }); await fp.mouse.move(5, 750);
  await fp.evaluate(c => hexmap.openBook(c), cell); await fp.waitForTimeout(800);
  await fp.waitForFunction(() => { const cs = [...document.querySelectorAll('#book .card[data-loaded="1"]')]; return cs.length > 0 && cs.every(c => c.classList.contains('noimg') || c.classList.contains('in')); }, null, { timeout: 40000 }).catch(() => {});
  const bk = await fp.evaluate(() => { const cs = [...document.querySelectorAll('#book .card[data-loaded="1"]')], f = cs.filter(c => c.classList.contains('noimg')), txt = c => c.querySelector('.card-fail')?.textContent || '';
    return { n: cs.length, failed: f.length, titled: f.filter(c => /Test picture/.test(txt(c))).length, host: f.filter(c => /Picture unavailable · pictures\.example\.org/.test(txt(c))).length, shimmer: cs.filter(c => c.classList.contains('wait')).length, sample: f[0] && txt(f[0]) }; });
  check(bk.failed > 0 && bk.titled === bk.failed && bk.host === bk.failed && bk.shimmer === 0, `${name}: failed pictures in the book show their text and no shimmer (${bk.failed} of ${bk.n} failed; ${bk.titled} titled, ${bk.host} name the source's site, ${bk.shimmer} shimmering; e.g. "${bk.sample}")`);
  await fp.locator('#book .card.noimg').first().click(); await fp.waitForTimeout(2500);
  const vw = await fp.evaluate(() => ({ shown: !document.querySelector('#book .viewer .vfail')?.hidden, text: document.querySelector('#book .viewer .vfail')?.textContent }));
  check(vw.shown && /Test picture/.test(vw.text || '') && /Picture unavailable/.test(vw.text || ''), `${name}: the large view of a failed picture shows its title and the note in the frame ("${vw.text}")`);
  check(ferr.length === 0, `${name}: pictures on their way and failed: no page errors${ferr.length ? ': ' + ferr.slice(0, 2).join(' | ') : ''}`);
  await fp.close();
} catch (e) { check(false, `${name}: pictures on their way and failed: ${e.message}`); }
// Embed mode (README "Embedding"): the test bundle in a cross-origin frame plays a synthetic track: 'ready' arrives, 'time'
// advances monotonically while playing, a seek (paused) lands on the track's camera, and 'ended' fires at the end.
try {
  const ep = await browser.newPage({ viewport: { width: 900, height: 600 } }), eerr = [];
  ep.on('pageerror', e => eerr.push(String(e)));
  await ep.setContent(`<body style="margin:0"><iframe id=f src="${base}index.html#bundle=${BUNDLE}&embed=1&mode=dark" style="width:800px;height:500px;border:0"></iframe><script>
    window.msgs = []; addEventListener('message', e => { if (e.data && e.data.source === 'hexmap') msgs.push({ ...e.data, at: performance.now() }); });
    window.send = m => document.getElementById('f').contentWindow.postMessage({ source: 'hexmap-host', ...m }, '*');</script></body>`);
  await ep.waitForFunction(() => msgs.some(m => m.type === 'ready'), null, { timeout: 90000 });
  const rd = await ep.evaluate(() => msgs.find(m => m.type === 'ready')), bd = rd.bounds, fr = ep.frames().find(f => f.url().includes('embed=1'));
  const cx = (bd[0] + bd[2]) / 2, cy = (bd[1] + bd[3]) / 2, dx = (bd[2] - bd[0]) / 6;
  const kf = [{ t: 0, x: cx - dx, y: cy, w: 8 }, { t: 1, x: cx, y: cy + dx / 4, w: 20 }, { t: 2, x: cx + dx, y: cy, w: 8 }];
  await ep.evaluate(kf => { send({ type: 'track', id: 'synthetic', keyframes: kf }); send({ type: 'play', rate: 1 }); }, kf);
  await ep.waitForFunction(() => msgs.some(m => m.type === 'ended'), null, { timeout: 15000 }).catch(() => {});
  const tm = await ep.evaluate(() => msgs.filter(m => m.type === 'time').map(m => m.t)), ended = await ep.evaluate(() => msgs.some(m => m.type === 'ended' && m.id === 'synthetic'));
  check(tm.length >= 8 && tm.every((t, i) => !i || t >= tm[i - 1]) && tm[tm.length - 1] === 2 && ended, `embed: 'ready' (${rd.map}, w ${rd.limits.wMin.toFixed(2)}-${rd.limits.wMax}); a 2 s track plays: ${tm.length} 'time' messages, increasing to ${tm[tm.length - 1]}; 'ended' ${ended ? 'fired' : 'missing'}`);
  await ep.evaluate(() => { send({ type: 'pause' }); send({ type: 'seek', t: 1 }); }); await ep.waitForTimeout(300);
  const cam = await fr.evaluate(() => ({ x: hexmap.cam.cx, y: hexmap.cam.cy, w: Math.sqrt(3) * hexmap.cam.k }));
  const err = Math.hypot(cam.x - kf[1].x, cam.y - kf[1].y) * cam.w / Math.sqrt(3);      // CSS px
  check(err < 1 && Math.abs(Math.log(cam.w / kf[1].w)) < 0.01, `embed: a seek to a keyframe lands on its camera (${err.toFixed(2)} px off, w ${cam.w.toFixed(2)} for ${kf[1].w})`);
  check(eerr.length === 0, `embed: no page errors${eerr.length ? ': ' + eerr.slice(0, 2).join(' | ') : ''}`);
  await ep.close();
} catch (e) { check(false, `embed: ${e.message}`); }
await browser.close(); server.close();
console.log(failed ? `${failed} check(s) failed` : 'all checks passed');
process.exit(failed ? 1 : 0);
