// Open the built public site in headless Chromium at a GitHub Pages style address and report what broke.
//   node deploy/check-site.mjs            before the upload: R2 addresses are answered from the LAN copy of the data, with the CORS headers R2 sends,
//                                         so the page really runs cross-origin (textures, range reads, gzip sidecars)
//   node deploy/check-site.mjs --live     after the upload: nothing rerouted, the page reads the real bucket
// Env: DIST (built site), OUT (screenshots), WORLDS (comma list), SHOT_TIMEOUT (ms, default 300000), PLAYWRIGHT (tools/playwright.cjs).
// Prints one JSON line per world; exits 1 on any failed request (analytics hosts googletagmanager.com and
// google-analytics.com are not counted, and the count of those ignored is printed), page error, a world that never loads or never enters a
// room, or a frame with nothing drawn. What is drawn is judged by reading the WebGL frame back (`drawn`: share of pixels
// that are not the sky colour), not by the screenshot: under software GL the 104M world takes 4-10 s per frame and the
// compositor can need longer than any sensible timeout to hand a screenshot over, so screenshots are taken when they come
// and a missing one is reported in `notes` without failing the check.
import { readdirSync, readFileSync, existsSync, mkdirSync } from 'node:fs';
import pw from '../tools/playwright.cjs'; const { chromium } = pw;      // PLAYWRIGHT=<folder with node_modules/playwright-core>
const DIST = process.env.DIST || '/data2/hunt-lab/pages-dist', OUT = process.env.OUT || '/data2/hunt-lab/deploy/check', live = process.argv.includes('--live');
const SITE = 'https://enjalot.github.io/latent-space/', LAN = 'http://127.0.0.1:8800/hunt-lab/data/';
const cfg = readFileSync(`${DIST}/v/${readdirSync(`${DIST}/v`).sort().pop()}/config.js`, 'utf8');
const DATA = cfg.match(/DATA = '([^']+)'/)[1], MONET = cfg.match(/MONET_THUMBS = '([^']+)'/)[1];
const TYPES = { html: 'text/html', js: 'text/javascript', css: 'text/css', json: 'application/json', wasm: 'application/wasm', glb: 'model/gltf-binary', webp: 'image/webp', png: 'image/png', svg: 'image/svg+xml' };
mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ executablePath: pw.headlessShell(), args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
let bad = 0;
const OPTIONAL = /\.gz$|\/experiment\.json$|\/wrap2\.json$/;      // the page asks for these and carries on without them
for (const world of (process.env.WORLDS || 'world-v3-voronoi,world-monet-104m-voronoi-flat').split(',')) {
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 720 } })).newPage();
  const failed = [], errors = [], notes = [], hosts = {}; let rerouted = 0, ignored = 0;
  const ANALYTICS = /(^|\.)(googletagmanager|google-analytics)\.com$/;      // page analytics: not data, never counted as failures
  const skip = u => ANALYTICS.test(new URL(u).host) && ++ignored;
  page.on('pageerror', e => errors.push(String(e.message).slice(0, 200)));
  page.on('console', m => { if (m.type() === 'error' && !/status of 404/.test(m.text())) errors.push(m.text().slice(0, 200)); });   // 404s are judged per address below
  page.on('response', r => { const u = new URL(r.url()); hosts[u.host] = (hosts[u.host] || 0) + 1; if (r.status() >= 400 && !OPTIONAL.test(u.pathname) && r.request().method() !== 'HEAD' && !skip(r.url())) failed.push(`${r.status()} ${r.url()}`); });
  page.on('requestfailed', r => r.method() !== 'HEAD' && !skip(r.url()) && failed.push(`${r.failure()?.errorText} ${r.url()}`));
  await page.route(SITE + '**', route => {                         // the site itself comes from the build folder
    const p = new URL(route.request().url()).pathname.replace('/latent-space/', '') || 'index.html', f = `${DIST}/${p}`;
    return existsSync(f) ? route.fulfill({ path: f, contentType: TYPES[p.split('.').pop()] || 'application/octet-stream' }) : route.fulfill({ status: 404, body: 'not found' });
  });
  if (!live) await page.route(u => u.href.startsWith(DATA), async route => {          // MONET thumbnails are already on R2: those are read for real
    const u = route.request().url(), to = LAN + u.slice(DATA.length); rerouted++;
    const cors = { 'access-control-allow-origin': '*', 'access-control-expose-headers': 'Content-Range,Content-Length,Accept-Ranges,ETag,Content-Encoding' };
    try { const r = await route.fetch({ url: to }); await route.fulfill({ response: r, headers: { ...r.headers(), ...cors } }); } catch (e) { await route.abort().catch(() => {}); }
  });
  const shot = name => page.screenshot({ path: `${OUT}/${world}-${name}.png`, timeout: +(process.env.SHOT_TIMEOUT || 300000) }).then(() => true, e => { notes.push(`screenshot ${name}: ${e.message.split('\n')[0]}`); return false; });
  // one frame rendered with the loop stopped, read back before it is composited: share of pixels that are not the sky, frames so far
  const frame = () => page.evaluate(() => {
    const s = window.proto.stage, gl = s.renderer.getContext(); s.stop(); s.renderOnce();
    const w = gl.drawingBufferWidth, h = gl.drawingBufferHeight, px = new Uint8Array(w * h * 4); gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
    const bg = [px[0], px[1], px[2]]; let lit = 0;
    for (let i = 0; i < px.length; i += 4) if (Math.abs(px[i] - bg[0]) + Math.abs(px[i + 1] - bg[1]) + Math.abs(px[i + 2] - bg[2]) > 24) lit++;
    s.start(); return { drawn: +(lit / (w * h)).toFixed(4), frames: s.stats.frames };
  }).catch(e => ({ error: String(e).slice(0, 120) }));
  await page.goto(`${SITE}world3d/#world=${world}`, { waitUntil: 'load' });
  const t0 = Date.now();
  const ready = await page.waitForFunction(() => window.proto?.top?.items?.length > 0, null, { timeout: 120000 }).then(() => true, () => false);
  await page.waitForTimeout(15000); const top = ready ? await frame() : null; const shots = { top: await shot('top') };
  let inside = null, room = null;
  if (ready) {
    inside = await page.evaluate(() => { const id = window.proto.world.clusters[0].id; window.proto.approach(id, 3); return window.proto.enterCluster(id); });
    await page.waitForFunction(() => !!window.proto.cell, null, { timeout: 60000 }).catch(() => { inside = 'never arrived'; });
    await page.waitForTimeout(8000); room = await frame(); shots.inside = await shot('inside');
  }
  const info = await page.evaluate(() => ({ clusters: window.proto?.world?.clusters?.length, tier: window.tilesStats?.tier, tileBytes: window.tilesStats?.bytes, pages: window.tilesStats?.pages, search: !document.getElementById('find-toggle')?.hidden })).catch(e => ({ error: String(e) }));
  const blank = f => !f || f.error || !(f.drawn > 0.005);
  bad += failed.length + errors.length + !ready + (inside !== true) + blank(top) + blank(room);
  console.log(JSON.stringify({ world, ready, seconds: (Date.now() - t0) / 1000, inside, top, room, shots, ...info, rerouted, hosts, failed: failed.slice(0, 12), analytics_failures_ignored: ignored, errors: errors.slice(0, 8), notes }));
  await page.context().close();
}
await browser.close(); process.exit(bad ? 1 : 0);
