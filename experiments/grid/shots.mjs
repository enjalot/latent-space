// Scripted flights for the grid prototype: node shots.mjs '<json list of jobs>'
// job = { url, width?, height?, touch?, slow?, fail?, steps: [{ eval?, wait?, waitFor?, out?, key?, click?: [x,y] }] }
// Headless chrome-headless-shell with SwiftShader (software GL on the CPU): not a phone, not a GPU.
import { createRequire } from 'node:module';
import { readdirSync } from 'node:fs';
const require = createRequire('/home/enjalot/code/latent-basemap/web/');      // playwright-core borrowed, nothing installed here
const { chromium } = require('playwright-core');
const cache = `${process.env.HOME}/.cache/ms-playwright`;
const dir = readdirSync(cache).filter(d => d.startsWith('chromium_headless_shell')).sort().pop();
const executablePath = `${cache}/${dir}/chrome-headless-shell-linux64/chrome-headless-shell`;
const jobs = JSON.parse(process.argv[2]);
const browser = await chromium.launch({ executablePath, args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const results = [];
for (const job of jobs) {
  const context = await browser.newContext({ viewport: { width: job.width || 1280, height: job.height || 720 }, deviceScaleFactor: job.dpr || 1, hasTouch: !!job.touch, isMobile: !!job.touch });
  const page = await context.newPage();
  const errors = [], values = [];
  page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errors.push(m.text().slice(0, 300)); });
  page.on('pageerror', e => errors.push('PAGEERROR ' + String(e).slice(0, 300)));
  page.on('requestfailed', r => errors.push('REQUESTFAILED ' + r.url().slice(-80) + ' ' + (r.failure()?.errorText || '')));
  // job.slow = { match: 'blocks/', ms: 4000 } delays matching requests; job.fail = 'blocks/' aborts them
  if (job.slow) await page.route(u => u.href.includes(job.slow.match), async r => { await new Promise(res => setTimeout(res, job.slow.ms)); await r.continue(); });
  if (job.fail) await page.route(u => u.href.includes(job.fail), r => r.abort());
  await page.goto(job.url, { waitUntil: 'load' });
  await page.waitForFunction('window.proto && document.getElementById("loading").classList.contains("gone")', null, { timeout: 60000 }).catch(e => errors.push('never ready: ' + e.message.slice(0, 80)));
  for (const step of job.steps || []) {
    if (step.eval) values.push(await page.evaluate(step.eval));
    if (step.key) await page.keyboard.press(step.key);
    if (step.click) await page.mouse.click(...step.click);
    if (step.tap) await page.touchscreen.tap(...step.tap);
    if (step.move) await page.mouse.move(...step.move);
    if (step.waitFor) await page.waitForFunction(step.waitFor, null, { timeout: step.timeout || 60000 }).catch(e => errors.push(`waitFor ${step.waitFor}: ${e.message.slice(0, 60)}`));
    if (step.wait) await page.waitForTimeout(step.wait);
    if (step.out) await page.screenshot({ path: step.out });
  }
  results.push({ url: job.url, values, errors: errors.slice(0, 10) });
  await context.close();
}
await browser.close();
console.log(JSON.stringify(results, null, 1));
