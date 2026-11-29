// E3 worlds check on studio (Chrome on Metal): top level, the largest and the smallest container, a sub-container opened,
// names and signs, frame rate, bytes. node e3-check.cjs <url> <outdir> <tag> [phone]
const pw = require('../../../tools/playwright.cjs'), { chromium } = pw;      // PLAYWRIGHT=<folder with node_modules/playwright-core> const fs = require('fs');
(async () => {
  const [url, out, tag, phone] = process.argv.slice(2); fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist'] });
  const ctx = await browser.newContext(phone ? { viewport: { width: 412, height: 915 }, deviceScaleFactor: 2.625, hasTouch: true, isMobile: true } : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage(); const cdp = await ctx.newCDPSession(page); let bytes = 0; const errors = [];
  await cdp.send('Network.enable'); await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
  if (phone) { await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 }); await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 150, downloadThroughput: 9e6 / 8, uploadThroughput: 1.5e6 / 8 }); }
  cdp.on('Network.loadingFinished', e => { bytes += e.encodedDataLength; });
  cdp.on('Network.responseReceived', e => { if (e.response.status >= 400) errors.push(e.response.status + ' ' + e.response.url.replace(/.*hunt-lab\//, '')); });
  page.on('pageerror', e => errors.push('PAGEERROR ' + String(e).slice(0, 300)));
  const ready = () => page.waitForFunction('window.proto && document.getElementById("loading").classList.contains("gone") && !proto.transition', null, { timeout: 180000 });
  const fpsFor = async (s) => { const f = []; for (let i = 0; i < s; i++) { await page.waitForTimeout(1000); f.push(await page.evaluate(() => Math.round(proto.fps))); } f.sort((a, b) => a - b); return { min: f[0], median: f[f.length >> 1] }; };
  const snap = () => page.evaluate(() => ({ world: proto.world.name, clusters: proto.world.clusters.length, named: proto.world.clusters.filter(c => c.label && !/^cluster \d+$/.test(c.label)).length,
    sampleNames: proto.world.clusters.slice(0, 3).map(c => c.label), signs: document.querySelectorAll('.sign, .tag, [class*="sign"]').length,
    tiles: window.tilesStats ? { pages: tilesStats.pages, near: tilesStats.near, gpuMB: +(tilesStats.gpuBytes / 1e6).toFixed(1) } : null }));
  const t0 = Date.now(); await page.goto(url, { waitUntil: 'load' }); await ready(); const r = { tag, url, phone: !!phone };
  r.top = { readyMs: Date.now() - t0, bytesBeforeFlight: bytes, ...(await snap()) }; r.top.fps = await fpsFor(5); await page.screenshot({ path: `${out}/${tag}-top.png` });
  const ids = await page.evaluate(() => { const s = [...proto.world.clusters].sort((a, b) => b.count - a.count); return { big: s[0].id, bigN: s[0].count, small: s[s.length - 1].id, smallN: s[s.length - 1].count, levels: proto.world.top.levels }; });
  r.ids = ids;
  for (const which of ['big', 'small']) {
    const b0 = bytes, t1 = Date.now();
    if (ids.levels === 3) { await page.evaluate(id => proto.descend(proto.world.clusters.find(c => c.id === id)), ids[which]); await page.waitForFunction('proto.world.name.includes("/sub/")', null, { timeout: 120000 }); await ready(); }
    else { await page.evaluate(id => proto.approach(id, 3.0), ids[which]); await page.waitForTimeout(1500); }
    const s = { ms: Date.now() - t1, ...(await snap()) }; s.fps = await fpsFor(4); await page.screenshot({ path: `${out}/${tag}-${which}.png` });
    // open a sub-container (level 3: inside the sub-world; flat: the container itself)
    const sub = await page.evaluate(() => { const it = proto.top.solidItems[0]; return it && it.cluster.id; });
    const t2 = Date.now(); const ok = await page.evaluate(id => proto.enterCluster(id), sub); await page.waitForTimeout(3500);
    s.opened = { id: sub, ok, ms: Date.now() - t2, cell: await page.evaluate(() => !!proto.cell) }; s.opened.fps = await fpsFor(3); await page.screenshot({ path: `${out}/${tag}-${which}-inside.png` });
    await page.evaluate(() => proto.leave && proto.leave()); await page.waitForTimeout(1500);
    if (ids.levels === 3) { await page.evaluate(() => proto.ascend()); await page.waitForFunction('!proto.world.name.includes("/sub/")', null, { timeout: 120000 }); await ready(); }
    s.bytes = bytes - b0; r[which] = s;
  }
  r.totalBytes = bytes; r.errors = [...new Set(errors)].slice(0, 10); console.log(JSON.stringify(r)); await browser.close();
})();
