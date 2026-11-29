// Scripted flights on studio (real GPU). node hunt-shots.cjs jobs.json outdir   -- same job format as visualizer/world3d/tools/shots.mjs
const pw = require('../../../tools/playwright.cjs'), { chromium } = pw;      // PLAYWRIGHT=<folder with node_modules/playwright-core> const fs = require('fs');
(async () => {
  const jobs = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), out = process.argv[3]; fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-webgpu'] });
  for (const job of jobs) {
    const context = await browser.newContext({ viewport: { width: job.width || 1280, height: job.height || 720 }, deviceScaleFactor: job.dpr || 1, hasTouch: !!job.touch, isMobile: !!job.touch });
    const page = await context.newPage(); const errors = [], values = [];
    page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errors.push(m.text().slice(0, 300)); });
    page.on('pageerror', e => errors.push('PAGEERROR ' + String(e).slice(0, 300)));
    await page.goto(job.url, { waitUntil: 'load' });
    await page.waitForFunction(job.ready || 'window.proto && document.getElementById("loading").classList.contains("gone")', null, { timeout: 60000 }).catch(e => errors.push('never ready'));
    for (const step of job.steps || []) {
      if (step.eval) values.push(await page.evaluate(step.eval).catch(e => 'EVAL ERROR ' + String(e).slice(0, 300)));
      if (step.key) await page.keyboard.press(step.key);
      if (step.down) await page.keyboard.down(step.down);
      if (step.up) await page.keyboard.up(step.up);
      if (step.move) await page.mouse.move(...step.move);
      if (step.click) await page.mouse.click(...step.click);
      if (step.waitFor) await page.waitForFunction(step.waitFor, null, { timeout: step.timeout || 30000 }).catch(e => errors.push('waitFor ' + step.waitFor));
      if (step.wait) await page.waitForTimeout(step.wait);
      if (step.out) await page.screenshot({ path: out + '/' + step.out });
    }
    console.log(JSON.stringify({ url: job.url.slice(-70), values, errors: errors.slice(0, 8) }));
    await context.close();
  }
  await browser.close();
})();
