// Scripted screenshots and readings of the hexmap page: node tools/shots.mjs '<json list of jobs>' (or a path to a .json file)
// One JSON line per job: { url, values: [result of each step's eval], errors }. One browser for all jobs.
// step order: eval, input, waitFor, wait, measure, out. Put readings taken after a change in `measure`, not `eval`.
// job = { url, width?, height?, touch?, dpr?, steps: [{ eval?, wheel?: [x,y,dy], drag?: [x0,y0,x1,y1,steps], tap?, click?, waitFor?, wait?, out? }] }
// Headless chrome-headless-shell with SwiftShader (software GL on the CPU): not a phone, not a GPU.
import { createRequire } from 'node:module';
import { readdirSync, readFileSync, existsSync } from 'node:fs';
// playwright-core lives outside the repository: PLAYWRIGHT_DIR is a folder with node_modules/playwright-core
const require = createRequire((process.env.PLAYWRIGHT_DIR || process.cwd()).replace(/\/?$/, '/'));
const { chromium } = require('playwright-core');
const cache = process.env.PLAYWRIGHT_BROWSERS_PATH || `${process.env.HOME}/.cache/ms-playwright`;
const dir = readdirSync(cache).filter(d => d.startsWith('chromium_headless_shell')).sort().pop();
const executablePath = `${cache}/${dir}/chrome-headless-shell-linux64/chrome-headless-shell`;
const arg = process.argv[2];
const jobs = JSON.parse(existsSync(arg) ? readFileSync(arg, 'utf8') : arg);
const browser = await chromium.launch({ executablePath, args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
for (const job of jobs) {
  const context = await browser.newContext({ viewport: { width: job.width || 1280, height: job.height || 800 }, deviceScaleFactor: job.dpr || 1, hasTouch: !!job.touch, isMobile: !!job.touch });
  const page = await context.newPage();
  const errors = [], values = [];
  page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errors.push(m.text().slice(0, 300)); });
  page.on('pageerror', e => errors.push('PAGEERROR ' + String(e).slice(0, 300)));
  page.on('requestfailed', r => { const t = r.failure()?.errorText || ''; if (!t.includes('ABORTED')) errors.push('REQUESTFAILED ' + r.url().slice(-80) + ' ' + t); });
  await page.goto(job.url, { waitUntil: 'load' });
  await page.waitForFunction('window.hexmap && window.hexmap.state.ready', null, { timeout: 90000 }).catch(e => errors.push('never ready: ' + e.message.slice(0, 80)));
  for (const step of job.steps || []) {
    if (step.eval) values.push(await page.evaluate(step.eval).catch(e => 'EVAL ERROR ' + String(e).slice(0, 300)));
    if (step.wheel) { await page.mouse.move(step.wheel[0], step.wheel[1]); for (let i = 0; i < (step.wheel[3] || 1); i++) { await page.mouse.wheel(0, step.wheel[2]); await page.waitForTimeout(16); } }
    if (step.drag) { const [a, b, c, d, n] = step.drag; await page.mouse.move(a, b); await page.mouse.down(); for (let i = 1; i <= (n || 20); i++) { await page.mouse.move(a + (c - a) * i / (n || 20), b + (d - b) * i / (n || 20)); await page.waitForTimeout(16); } await page.mouse.up(); }
    if (step.key) await page.keyboard.press(step.key);
    if (step.move) await page.mouse.move(...step.move, { steps: 3 });
    if (step.click) await page.mouse.click(...step.click);
    if (step.dblclick) { await page.mouse.click(...step.dblclick); await page.waitForTimeout(80); await page.mouse.click(...step.dblclick); }
    if (step.tap) await page.touchscreen.tap(...step.tap);
    if (step.waitFor) await page.waitForFunction(step.waitFor, null, { timeout: step.timeout || 60000 }).catch(e => errors.push(`waitFor ${step.waitFor.slice(0, 60)}: ${e.message.slice(0, 60)}`));
    if (step.wait) await page.waitForTimeout(step.wait);
    if (step.measure) values.push(await page.evaluate(step.measure).catch(e => 'EVAL ERROR ' + String(e).slice(0, 300)));   // after the waits (eval runs before them)
    if (step.out) await page.screenshot({ path: step.out, timeout: 180000 });
  }
  console.log(JSON.stringify({ url: job.url, values, errors: errors.slice(0, 12) }));
  await context.close();
}
await browser.close();
