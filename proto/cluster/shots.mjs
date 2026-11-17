// Scripted flights for the cluster prototype: node shots.mjs '<json list of jobs>'  (or a path to a .json file)
// Prints one JSON line per job: { url, values: [result of each step's eval], errors: [console errors / warnings] }.
// A step runs eval first, then key / click / tap, then waitFor, wait, and finally the screenshot (out).
// job = { url, width?, height?, touch?, dpr?, ready?, steps: [{ eval?, wait?, waitFor?, out?, key?, click?: [x,y], tap?: [x,y] }] }
// Headless chrome-headless-shell with SwiftShader (software GL on the CPU): not a phone, not a GPU.
import { createRequire } from 'node:module';
import { readdirSync, readFileSync, existsSync } from 'node:fs';
const require = createRequire('/home/enjalot/code/latent-basemap/web/');      // playwright-core borrowed, nothing installed here
const { chromium } = require('playwright-core');
const cache = `${process.env.HOME}/.cache/ms-playwright`;
const dir = readdirSync(cache).filter(d => d.startsWith('chromium_headless_shell')).sort().pop();
const executablePath = `${cache}/${dir}/chrome-headless-shell-linux64/chrome-headless-shell`;
const arg = process.argv[2];
const jobs = JSON.parse(existsSync(arg) ? readFileSync(arg, 'utf8') : arg);
const browser = await chromium.launch({ executablePath, args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const results = [];
for (const job of jobs) {
  const context = await browser.newContext({ viewport: { width: job.width || 1280, height: job.height || 720 }, deviceScaleFactor: job.dpr || 1, hasTouch: !!job.touch, isMobile: !!job.touch });
  const page = await context.newPage();
  const errors = [], values = [];
  page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errors.push(m.text().slice(0, 300)); });
  page.on('pageerror', e => errors.push('PAGEERROR ' + String(e).slice(0, 300)));
  page.on('requestfailed', r => errors.push('REQUESTFAILED ' + r.url().slice(-80) + ' ' + (r.failure()?.errorText || '')));
  await page.goto(job.url, { waitUntil: 'load' });
  const ready = job.ready || 'window.proto && document.getElementById("loading").classList.contains("gone")';
  await page.waitForFunction(ready, null, { timeout: 90000 }).catch(e => errors.push('never ready: ' + e.message.slice(0, 80)));
  for (const step of job.steps || []) {
    if (step.eval) values.push(await page.evaluate(step.eval).catch(e => 'EVAL ERROR ' + String(e).slice(0, 300)));
    if (step.key) await page.keyboard.press(step.key);
    if (step.down) await page.keyboard.down(step.down);
    if (step.up) await page.keyboard.up(step.up);
    if (step.click) await page.mouse.click(...step.click);
    if (step.tap) await page.touchscreen.tap(...step.tap);
    if (step.move) await page.mouse.move(...step.move);
    if (step.waitFor) await page.waitForFunction(step.waitFor, null, { timeout: step.timeout || 60000 }).catch(e => errors.push(`waitFor ${step.waitFor}: ${e.message.slice(0, 60)}`));
    if (step.wait) await page.waitForTimeout(step.wait);
    if (step.out) await page.screenshot({ path: step.out, timeout: 180000 });
  }
  results.push({ url: job.url, values, errors: errors.slice(0, 12) });
  console.log(JSON.stringify(results[results.length - 1]));        // one line per job, as it finishes
  await context.close();
}
await browser.close();
