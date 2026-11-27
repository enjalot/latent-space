// Open the built public site in headless Chromium at a GitHub Pages style address and report what broke.
//   node deploy/check-site.mjs            before the upload: R2 addresses are answered from the LAN copy of the data, with the CORS headers R2 sends,
//                                         so the page really runs cross-origin (textures, range reads, gzip sidecars)
//   node deploy/check-site.mjs --live     after the upload: nothing rerouted, the page reads the real bucket
// Env: DIST (built site), OUT (screenshots), WORLDS (comma list). Prints one JSON line per world; exits 1 on any failed request or page error.
import { createRequire } from 'node:module';
import { readdirSync, readFileSync, existsSync, mkdirSync } from 'node:fs';
const require = createRequire('/home/enjalot/code/latent-basemap/web/');      // playwright-core borrowed, as proto/cluster/shots.mjs does
const { chromium } = require('playwright-core');
const cache = `${process.env.HOME}/.cache/ms-playwright`, dir = readdirSync(cache).filter(d => d.startsWith('chromium_headless_shell')).sort().pop();
const DIST = process.env.DIST || '/data2/hunt-lab/pages-dist', OUT = process.env.OUT || '/data2/hunt-lab/deploy/check', live = process.argv.includes('--live');
const SITE = 'https://enjalot.github.io/latent-space/', LAN = 'http://127.0.0.1:8800/hunt-lab/data/';
const cfg = readFileSync(`${DIST}/v/${readdirSync(`${DIST}/v`).sort().pop()}/config.js`, 'utf8');
const DATA = cfg.match(/DATA = '([^']+)'/)[1], MONET = cfg.match(/MONET_THUMBS = '([^']+)'/)[1];
const TYPES = { html: 'text/html', js: 'text/javascript', css: 'text/css', json: 'application/json', wasm: 'application/wasm', glb: 'model/gltf-binary', webp: 'image/webp', png: 'image/png', svg: 'image/svg+xml' };
mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ executablePath: `${cache}/${dir}/chrome-headless-shell-linux64/chrome-headless-shell`, args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
let bad = 0;
const OPTIONAL = /\.gz$|\/experiment\.json$|\/wrap2\.json$/;      // the page asks for these and carries on without them
for (const world of (process.env.WORLDS || 'world-v3-voronoi,world-monet-104m-voronoi-flat').split(',')) {
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 720 } })).newPage();
  const failed = [], errors = [], hosts = {}; let rerouted = 0;
  page.on('pageerror', e => errors.push(String(e.message).slice(0, 200)));
  page.on('console', m => { if (m.type() === 'error' && !/status of 404/.test(m.text())) errors.push(m.text().slice(0, 200)); });   // 404s are judged per address below
  page.on('response', r => { const u = new URL(r.url()); hosts[u.host] = (hosts[u.host] || 0) + 1; if (r.status() >= 400 && !OPTIONAL.test(u.pathname) && r.request().method() !== 'HEAD') failed.push(`${r.status()} ${r.url()}`); });
  page.on('requestfailed', r => r.method() !== 'HEAD' && failed.push(`${r.failure()?.errorText} ${r.url()}`));
  await page.route(SITE + '**', route => {                         // the site itself comes from the build folder
    const p = new URL(route.request().url()).pathname.replace('/latent-space/', '') || 'index.html', f = `${DIST}/${p}`;
    return existsSync(f) ? route.fulfill({ path: f, contentType: TYPES[p.split('.').pop()] || 'application/octet-stream' }) : route.fulfill({ status: 404, body: 'not found' });
  });
  if (!live) await page.route(u => u.href.startsWith(DATA) || u.href.startsWith(MONET), async route => {
    const u = route.request().url(), to = u.startsWith(MONET) ? LAN + 'monet-thumbs256/' + u.slice(MONET.length) : LAN + u.slice(DATA.length); rerouted++;
    const cors = { 'access-control-allow-origin': '*', 'access-control-expose-headers': 'Content-Range,Content-Length,Accept-Ranges,ETag,Content-Encoding' };
    try { const r = await route.fetch({ url: to }); await route.fulfill({ response: r, headers: { ...r.headers(), ...cors } }); } catch (e) { await route.abort().catch(() => {}); }
  });
  const shot = name => page.screenshot({ path: `${OUT}/${world}-${name}.png`, timeout: 120000 }).catch(e => errors.push(`screenshot ${name}: ${e.message.split('\n')[0]}`));   // software GL is slow on the big world
  await page.goto(`${SITE}#world=${world}`, { waitUntil: 'load' });
  const t0 = Date.now();
  const ready = await page.waitForFunction(() => window.proto?.top?.items?.length > 0, null, { timeout: 120000 }).then(() => true, () => false);
  await page.waitForTimeout(15000); await shot('top');
  let inside = null;
  if (ready) {
    inside = await page.evaluate(() => { const id = window.proto.world.clusters[0].id; window.proto.approach(id, 3); return window.proto.enterCluster(id); });
    await page.waitForFunction(() => !!window.proto.cell, null, { timeout: 60000 }).catch(() => { inside = 'never arrived'; });
    await page.waitForTimeout(8000); await shot('inside');
  }
  const info = await page.evaluate(() => ({ clusters: window.proto?.world?.clusters?.length, tier: window.tilesStats?.tier, tileBytes: window.tilesStats?.bytes, pages: window.tilesStats?.pages, search: !document.getElementById('find-toggle')?.hidden })).catch(e => ({ error: String(e) }));
  bad += failed.length + errors.length + !ready;
  console.log(JSON.stringify({ world, ready, seconds: (Date.now() - t0) / 1000, inside, ...info, rerouted, hosts, failed: failed.slice(0, 12), errors: errors.slice(0, 8) }));
  await page.context().close();
}
await browser.close(); process.exit(bad ? 1 : 0);
