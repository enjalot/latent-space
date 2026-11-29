// Mobile tier, three levels: descend into the largest container in phone emulation and fly its sub-containers.
// node tiles-descend.cjs <url> <outdir> <tag> [phone]   (run on studio, as tiles-measure.cjs)
const pw = require('../../../tools/playwright.cjs'), { chromium } = pw;      // PLAYWRIGHT=<folder with node_modules/playwright-core> const fs = require('fs');
(async () => {
  const [url, out, tag, phone] = process.argv.slice(2); fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist'] });
  const ctx = await browser.newContext(phone ? { viewport: { width: 412, height: 915 }, deviceScaleFactor: 2.625, hasTouch: true, isMobile: true } : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage(); const cdp = await ctx.newCDPSession(page); let bytes = 0; const errors = [];
  await cdp.send('Network.enable'); await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
  if (phone) { await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 }); await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 150, downloadThroughput: 9e6 / 8, uploadThroughput: 1.5e6 / 8 }); }
  cdp.on('Network.loadingFinished', e => { bytes += e.encodedDataLength; });
  const urls = new Map(); cdp.on('Network.requestWillBeSent', e => urls.set(e.requestId, e.request.url)); cdp.on('Network.responseReceived', e => { if (e.response.status >= 400) errors.push(e.response.status + ' ' + e.response.url.replace(/.*hunt-lab\//, '')); });
  page.on('pageerror', e => errors.push('PAGEERROR ' + String(e).slice(0, 300)));
  await page.goto(url, { waitUntil: 'load' });
  await page.waitForFunction('window.proto && document.getElementById("loading").classList.contains("gone")', null, { timeout: 180000 });
  const snap = () => page.evaluate(() => ({ world: proto.world.name, clusters: proto.world.clusters.length, fps: Math.round(proto.fps), tiles: { bytes: tilesStats.bytes, pages: tilesStats.pages, pagesTotal: tilesStats.pagesTotal, near: tilesStats.near, gpuMB: +(tilesStats.gpuBytes / 1e6).toFixed(1) } }));
  const top = { bytes, ...(await snap()) };
  const big = await page.evaluate(() => [...proto.world.clusters].sort((a, b) => b.count - a.count)[0].id);
  const t0 = Date.now(); await page.evaluate(id => proto.descend(proto.world.clusters.find(c => c.id === id)), big);
  await page.waitForFunction('proto.world.name.includes("/sub/") && document.getElementById("loading").classList.contains("gone")', null, { timeout: 120000 });
  const inMs = Date.now() - t0; await page.waitForTimeout(4000); const inside = { bytes, inMs, ...(await snap()) }; await page.screenshot({ path: `${out}/${tag}-inside.png` });
  const ids = await page.evaluate(() => proto.top.solidItems.slice(0, 6).map(it => it.cluster.id)); const fps = [];
  for (const id of ids) { await page.evaluate(id => proto.approach(id, 3.5), id); for (let s = 0; s < 4; s++) { await page.waitForTimeout(1000); fps.push(await page.evaluate(() => Math.round(proto.fps))); } }
  const after = { bytes, ...(await snap()) }; await page.screenshot({ path: `${out}/${tag}-inside-after.png` }); fps.sort((a, b) => a - b);
  console.log(JSON.stringify({ tag, top, container: big, inside, after, fps: { min: fps[0], median: fps[fps.length >> 1] }, errors: [...new Set(errors)].slice(0, 10) }));
  await browser.close();
})();
