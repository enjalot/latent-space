// Capture the spaced layout a world gets in the page (positions after spacing, the knobs it depends on, spacing stats),
// for build-time precomputation (top.json tilesLayout). node tiles-capture.cjs <url> > layout.json
const pw = require('../../../tools/playwright.cjs'), { chromium } = pw;      // PLAYWRIGHT=<folder with node_modules/playwright-core>
(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist'] });
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  await page.goto(process.argv[2], { waitUntil: 'load' });
  await page.waitForFunction('window.proto && document.getElementById("loading").classList.contains("gone")', null, { timeout: 180000 });
  const out = await page.evaluate(() => { const s = proto.state, sp = proto.top.spacing || {};
    return { layout: s.layout, spacer: s.spacer, gap: s.gap, expand: s.expand ?? 1, spread: s.spread, size: s.size, sizing: s.sizing, shape: s.shape,
             stats: { mode: sp.mode, nn5: sp.nn5, rho: sp.rho, disp: sp.disp, scale: sp.scale, surfOv: sp.surfOv, ms: sp.ms },
             world: proto.world.name, positions: proto.top.solidItems.map(it => it.position.map(v => +v.toFixed(4))) }; });
  process.stdout.write(JSON.stringify(out)); await browser.close();
})();
