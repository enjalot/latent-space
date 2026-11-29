// Screenshot check of the naming gallery in headless Chromium (software GL; the page has no WebGL).
//   PLAYWRIGHT=<folder holding node_modules/playwright-core> node shot.cjs [url] [outdir]      (tools/playwright.cjs)
// Defaults: url TEXT_NAMING_PAGE_URL, outdir TEXT_NAMING/shots; each from configs/text.toml when not set.
const pw = require('../../../tools/playwright.cjs'), { chromium } = pw; const { execFileSync } = require('node:child_process'); const path = require('node:path');
const setting = (k) => process.env['TEXT_' + k.toUpperCase()] || execFileSync('python3', [path.join(__dirname, '../../settings.py'), 'text', 'get', k], { encoding: 'utf8' }).trim();
const url = process.argv[2] || setting('naming_page_url'), out = process.argv[3] || setting('naming') + '/shots';
(async () => {
  const b = await chromium.launch({ executablePath: pw.headlessShell(), args: ['--no-sandbox'] });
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
