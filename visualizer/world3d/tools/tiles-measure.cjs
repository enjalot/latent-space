// Tiles measurements on studio (Chrome on Metal). node tiles-measure.cjs <url> <outdir> <tag> [phone]
// Desktop: 1440x900. phone: 412x915 at DPR 2.625, touch, CPU throttled 4x, network ~ "fast 4G" (9 Mb/s down, 150 ms).
// Records bytes before flight (every response body, cache disabled), then flies a fixed 60 s route through 12 clusters and
// records bytes, tile pages, near surfaces, tile texture bytes on the GPU and frame-rate samples. Prints one JSON line.
const pw = require('../../../tools/playwright.cjs'), { chromium } = pw;      // PLAYWRIGHT=<folder with node_modules/playwright-core> const fs = require('fs');
(async () => {
  const [url, out, tag, phone] = process.argv.slice(2); fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist'] });
  const ctx = await browser.newContext(phone ? { viewport: { width: 412, height: 915 }, deviceScaleFactor: 2.625, hasTouch: true, isMobile: true } : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage(); const cdp = await ctx.newCDPSession(page); const errors = []; let bytes = 0, requests = 0;
  await cdp.send('Network.enable'); await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
  if (phone) { await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 }); await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 150, downloadThroughput: 9e6 / 8, uploadThroughput: 1.5e6 / 8 }); }
  const urls = new Map(), per = new Map(); cdp.on('Network.requestWillBeSent', e => urls.set(e.requestId, e.request.url));
  cdp.on('Network.loadingFinished', e => { bytes += e.encodedDataLength; requests++; const u = (urls.get(e.requestId) || '?').replace(/.*\/hunt-lab\//, '').replace(/\/near\/\d+\.ktx2/, '/near/*.ktx2').replace(/\/mid-\d+\.ktx2/, '/mid-*.ktx2').replace(/\/clusters\/\d+\./, '/clusters/*.').replace(/\/refs\/\d+\.bin/, '/refs/*.bin').replace(/\/atlas\/[\d-]+\.webp/, '/atlas/*.webp').replace(/v\/\d+\//, 'v/*/'); per.set(u, (per.get(u) || 0) + e.encodedDataLength); });
  const topFiles = () => [...per.entries()].sort((a, b) => b[1] - a[1]).slice(0, 14).map(([u, b]) => [u, +(b / 1e6).toFixed(2)]);
  page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errors.push(m.text().slice(0, 200)); });
  page.on('pageerror', e => errors.push('PAGEERROR ' + String(e).slice(0, 300)));
  const t0 = Date.now(); await page.goto(url, { waitUntil: 'load' });
  await page.waitForFunction('window.proto && document.getElementById("loading").classList.contains("gone")', null, { timeout: 180000 }).catch(() => errors.push('never ready'));
  const readyMs = Date.now() - t0;
  const snap = async () => page.evaluate(() => ({ fps: Math.round(proto.fps), tiles: window.tilesStats ? { bytes: tilesStats.bytes, pages: tilesStats.pages, pagesTotal: tilesStats.pagesTotal, near: tilesStats.near, gpuMB: +(tilesStats.gpuBytes / 1e6).toFixed(1), format: tilesStats.format, transcodeMsMedian: tilesStats.transcodeMs.length ? tilesStats.transcodeMs.slice().sort((a, b) => a - b)[tilesStats.transcodeMs.length >> 1] : null } : null,
    clusters: proto.world.clusters.length, spacing: proto.top.spacing && proto.top.spacing.mode, heap: performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1e6) : null }));
  const before = { bytes, requests, readyMs, ...(await snap()), files: topFiles() }; await page.waitForTimeout(5000); const settled = { bytes, ...(await snap()) }; await page.screenshot({ path: `${out}/${tag}-before.png` });
  // the route: 12 clusters spread over the world (every 1/12th of the list sorted by x), 5 s at each
  const ids = await page.evaluate(() => { const it = [...proto.top.solidItems].sort((a, b) => a.position[0] - b.position[0]); return Array.from({ length: 12 }, (_, k) => it[Math.floor((k + .5) * it.length / 12)].cluster.id); });
  const fps = [];
  for (const id of ids) {
    await page.evaluate(id => proto.approach(id, 3.5), id);
    for (let s = 0; s < 5; s++) { await page.waitForTimeout(1000); fps.push(await page.evaluate(() => Math.round(proto.fps))); }
  }
  const after = { bytes, requests, ...(await snap()), files: topFiles() }; await page.screenshot({ path: `${out}/${tag}-after.png` });
  fps.sort((a, b) => a - b);
  console.log(JSON.stringify({ tag, url, phone: !!phone, before, settled5s: settled, after, fpsDuringFlight: { min: fps[0], p10: fps[Math.floor(fps.length * .1)], median: fps[fps.length >> 1] }, route: ids, errors: [...new Set(errors)].slice(0, 10) }));
  await browser.close();
})();
