// Open the built hexagon map (<site>/hexmap/) in headless Chromium and check it against the live R2 release: every zoom
// rung is reached, a book opens with pictures, a picture's information shows, the toggle switches bundles at the same view.
//   node deploy/check-hexmap.mjs            the page from the build folder (DIST) at the GitHub Pages address, data from R2
//   node deploy/check-hexmap.mjs --site     the page from the live site (after publish-pages.sh --push)
// Env: DIST (built site, default /data2/hunt-lab/pages-dist), OUT (screenshots), PLAYWRIGHT (folder with
// node_modules/playwright-core; tools/playwright.cjs). Prints one line per check; exits 1 on a failed check, request or page error
// (requests to the analytics hosts googletagmanager.com and google-analytics.com are not counted; the number ignored is printed).
import { existsSync, mkdirSync } from 'node:fs';
import pw from '../tools/playwright.cjs';      // PLAYWRIGHT=<folder holding node_modules/playwright-core>
const DIST = process.env.DIST || '/data2/hunt-lab/pages-dist', OUT = process.env.OUT || '/data2/hunt-lab/deploy/check', site = process.argv.includes('--site');
const SITE = 'https://enjalot.github.io/latent-space/';
const TYPES = { html: 'text/html', js: 'text/javascript', css: 'text/css', json: 'application/json', webp: 'image/webp', png: 'image/png', svg: 'image/svg+xml' };
mkdirSync(OUT, { recursive: true });
const browser = await pw.launch();
const page = await (await browser.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
const errors = [], failed = [], hosts = {}; let requests = 0; let monetThumbs = 0, release = 0;
const ANALYTICS = /(^|\.)(googletagmanager|google-analytics)\.com$/; let ignored = 0;      // page analytics: not data, never counted
const skip = u => ANALYTICS.test(new URL(u).host) && ++ignored;
page.on('pageerror', e => errors.push(String(e.message).slice(0, 200)));
page.on('response', r => { requests++; const u = new URL(r.url()); hosts[u.host] = (hosts[u.host] || 0) + 1; if (u.pathname.startsWith('/monet/thumbs/full-128-20260908a/')) monetThumbs++; if (u.pathname.startsWith('/hunt/')) release++; if (r.status() >= 400 && !skip(r.url())) failed.push(`${r.status()} ${r.url()}`); });      // any 4xx/5xx fails: the page asks only for files the bundle lists
page.on('requestfailed', r => { const t = r.failure()?.errorText || ''; if (!/ABORTED/.test(t) && r.method() !== 'HEAD' && !skip(r.url())) failed.push(`${t} ${r.url()}`); });
if (!site) await page.route(SITE + '**', route => {
  const p = new URL(route.request().url()).pathname.replace('/latent-space/', '').replace(/\/$/, '/index.html') || 'index.html', f = `${DIST}/${p}`;
  return existsSync(f) ? route.fulfill({ path: f, contentType: TYPES[p.split('.').pop()] || 'application/octet-stream' }) : route.fulfill({ status: 404, body: 'not found' });
});
let bad = 0; const check = (ok, what) => { console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}`); if (!ok) bad++; };
const idle = () => page.waitForFunction('window.hexmap && hexmap.idle()', null, { timeout: 120000 });
const shot = name => page.screenshot({ path: `${OUT}/hexmap-${site ? 'live' : 'dist'}-${name}.png`, timeout: 120000 }).catch(() => {});
try {
  await page.goto(SITE + 'hexmap/', { waitUntil: 'load' });
  await page.waitForFunction('window.hexmap && hexmap.state.ready', null, { timeout: 120000 }); await idle(); await shot('whole');
  const first = await page.evaluate(() => hexmap.bundle); check(!!first, `opens ${first}`);
  const rungs = await page.evaluate(() => [...document.querySelectorAll('#ladder .rung')].map(b => b.textContent.trim()));
  check(rungs.length >= 4, `zoom ladder: ${rungs.join(', ')}`);
  for (let i = 0; i < rungs.length; i++) {
    await page.evaluate(i => document.querySelectorAll('#ladder .rung')[i].click(), i); await page.waitForTimeout(1200); await idle();
    const here = await page.evaluate(() => [...document.querySelectorAll('#ladder .rung')].findIndex(b => b.classList.contains('here')));
    check(here === i || (i === rungs.length - 1 && here >= i - 1), `rung ${i} (${rungs[i]}) reached`); await shot(`rung${i}`);
  }
  // open water at several zooms: the corners just outside the land, from the whole map down to cell size
  for (const w of [0.5, 3, 12, 40]) for (const [fx, fy] of [[-0.15, -0.15], [1.15, -0.1], [-0.1, 1.15], [1.1, 1.1], [0.5, -0.2]]) {
    await page.evaluate(([w, fx, fy]) => { const L = hexmap.B.fits.land; hexmap.setHexW(w, L[0] + fx * (L[2] - L[0]), L[1] + fy * (L[3] - L[1])); }, [w, fx, fy]);
    await page.waitForTimeout(300); await idle();
  }
  check(true, 'panned over open water at 4 zooms, 5 places each');
  await page.evaluate(() => hexmap.flyTo(hexmap.fitBox(hexmap.B.fits.land, 1.04))); await page.waitForTimeout(1500); await idle();
  await page.evaluate(() => hexmap.setHexW(40)); await idle();
  const cell = await page.evaluate(() => { for (const b of hexmap.G.ready()) return b.orig[0]; return -1; });
  check(cell >= 0, 'cells loaded');
  await page.evaluate(c => hexmap.openBook(c), cell);
  await page.waitForFunction(() => document.querySelectorAll('#book .card img, #book .card').length > 0, null, { timeout: 60000 }).catch(() => {});
  await page.waitForTimeout(4000); await shot('book');
  check(await page.evaluate(() => document.querySelectorAll('#book .card').length) > 0, 'book opens with pictures');
  await page.evaluate(() => document.querySelector('#book .card').click());
  await page.waitForFunction(() => hexmap.infoShown?.shown?.length > 0, null, { timeout: 60000 }).catch(() => {});
  const info = await page.evaluate(() => hexmap.infoShown); await shot('picture');
  check(!!info?.shown?.length, `picture information: ${info?.shown?.join(', ') || 'none'}`);
  await page.evaluate(() => { document.querySelector('#book .viewer .v-x')?.click(); document.querySelector('#book .b-x')?.click(); });
  const before = await page.evaluate(() => ({ ...hexmap.cam }));
  const other = await page.evaluate(b => [...document.querySelectorAll('#version button')].findIndex(x => !x.classList.contains('on')), first);
  await page.evaluate(i => document.querySelectorAll('#version button')[i].click(), other);
  await page.waitForFunction(f => hexmap.bundle !== f, first, { timeout: 60000 }).catch(() => {}); await page.waitForTimeout(1500);
  const after = await page.evaluate(() => ({ b: hexmap.bundle, ...hexmap.cam }));
  check(after.b !== first && Math.abs(after.cx - before.cx) < 1e-6 && Math.abs(after.k - before.k) < 1e-9, `toggle opens ${after.b} at the same view`);
  check(release > 0, `bundle and stores read from the R2 release (${release} requests)`);
  // every map of the chooser opens at its whole-map fit, and says so in the hash
  const maps = await page.evaluate(() => hexmap.maps.map(m => m.id));
  for (const id of maps.slice(1).concat(maps[0])) {
    await page.evaluate(id => hexmap.switchMap(id), id); await page.waitForTimeout(1500); await idle(); await shot(`map-${id}`);
    const st = await page.evaluate(() => ({ b: hexmap.bundle, k: hexmap.cam.k, hash: location.hash, toggle: !document.getElementById('g-version').hidden, adds: !document.getElementById('g-show').hidden }));
    check(st.hash.includes(`map=${id}`), `map ${id} opens ${st.b} (toggle ${st.toggle ? 'shown' : 'hidden'}, additions controls ${st.adds ? 'shown' : 'hidden'})`);
    for (const w of [0.5, 12]) { await page.evaluate(w => { const L = hexmap.B.fits.land; hexmap.setHexW(w, L[0] - 0.1 * (L[2] - L[0]), L[1] - 0.1 * (L[3] - L[1])); }, w); await page.waitForTimeout(300); await idle(); }
  }
  check(monetThumbs > 0, `MONET thumbnails read through the rewrite from the existing store (${monetThumbs} requests)`);
} catch (e) { check(false, 'unexpected: ' + e.message.split('\n')[0]); }
check(errors.length === 0, `no page errors${errors.length ? ': ' + errors.slice(0, 3).join(' | ') : ''}`);
check(failed.length === 0, `no failed requests${failed.length ? ': ' + failed.slice(0, 4).join(' | ') : ''}`);
if (ignored) console.log(`note analytics requests failing, not counted: ${ignored}`);
console.log(JSON.stringify({ requests, failed: failed.length, analytics_failures_ignored: ignored, hosts }));
await browser.close(); process.exit(bad ? 1 : 0);
