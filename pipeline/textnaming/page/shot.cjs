// Screenshot check of the naming gallery in headless Chromium (software GL; the page has no WebGL).
//   NODE_PATH=/data2/hunt-lab/cluster/shots/node_modules node shot.cjs [url] [outdir]
const { chromium } = require('playwright-core');
const url = process.argv[2] || 'http://127.0.0.1:8800/hunt-lab/text-lab/naming/', out = process.argv[3] || '/data2/hunt-lab/text/naming/shots';
(async () => {
  const b = await chromium.launch({ executablePath: process.env.HOME + '/.cache/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-linux64/chrome-headless-shell', args: ['--no-sandbox'] });
  const p = await b.newPage({ viewport: { width: 1500, height: 1900 } }); const errs = []; p.on('pageerror', (e) => errs.push(String(e))); p.on('console', (m) => m.type() === 'error' && errs.push(m.text()));
  await p.goto(url, { waitUntil: 'load' }); await p.waitForSelector('#scores table'); await p.screenshot({ path: out + '/page-1.png' });
  // document coordinates (the page scrolls when a row far down is clicked; the sticky bar is measured by size only)
  const box = async (id) => p.evaluate((q) => { const r = document.querySelector(q).getBoundingClientRect(); return q === '#bar' ? `${r.width}x${r.height}` : `${r.x},${Math.round(r.y + scrollY)},${r.width}x${r.height}`; }, id);
  const before = [await box('#scores'), await box('#subs'), await box('#fine'), await box('#sel'), await box('#bar')];
  await p.locator('#g-lv .pill').nth(2).click(); await p.locator('#g-top .pill').nth(5).click(); await p.locator('#subs .row0').nth(3).click(); await p.locator('#fine .row0').nth(2).click(); await p.locator('#g-arm .pill').nth(0).click();
  const ds = p.locator('#g-ds .pill'); if (await ds.count() > 1) await ds.nth(1).click();
  await p.waitForTimeout(300);
  const after = [await box('#scores'), await box('#subs'), await box('#fine'), await box('#sel'), await box('#bar')];
  await p.screenshot({ path: out + '/page-2.png' });
  await p.setViewportSize({ width: 430, height: 900 }); await p.screenshot({ path: out + '/page-phone.png' });
  console.log('layout unchanged after clicks:', JSON.stringify(before) === JSON.stringify(after), 'errors:', errs); if (JSON.stringify(before) !== JSON.stringify(after)) console.log(before, after);
  await b.close();
})();
