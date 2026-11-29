// Screenshots of the text pages in headless Chromium with software GL (SwiftShader on the CPU: not a GPU, not a phone).
//   node shot.mjs '<json list of jobs>'   or a path to a .json file
// job = { url, width?, height?, dpr?, ready?, steps: [{ eval?, wait?, waitFor?, out?, clip?: selector, full? }] }
// Prints one JSON line per job: { url, values, errors }.
import { createRequire } from 'node:module';
import { readdirSync, readFileSync, existsSync } from 'node:fs';
const require = createRequire('/data2/hunt-lab/text/render/node/');
const { chromium } = require('playwright-core');
const cache = `${process.env.HOME}/.cache/ms-playwright`;
const dir = readdirSync(cache).filter(d => d.startsWith('chromium_headless_shell')).sort().pop();
export const launch = () => chromium.launch({ executablePath: `${cache}/${dir}/chrome-headless-shell-linux64/chrome-headless-shell`, args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
export const BASE = 'http://127.0.0.1:8800/hunt-lab/text-lab/render/';
if (process.argv[1].endsWith('shot.mjs')) {
  const arg = process.argv[2], jobs = JSON.parse(existsSync(arg) ? readFileSync(arg, 'utf8') : arg), browser = await launch();
  for (const job of jobs) {
    const context = await browser.newContext({ viewport: { width: job.width || 1500, height: job.height || 1000 }, deviceScaleFactor: job.dpr || 1 }), page = await context.newPage(), errors = [], values = [];
    page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errors.push(m.text().slice(0, 400)); });
    page.on('pageerror', e => errors.push('PAGEERROR ' + String(e).slice(0, 400)));
    page.on('requestfailed', r => errors.push('REQUESTFAILED ' + r.url().slice(-80)));
    await page.goto(job.url.startsWith('http') ? job.url : BASE + job.url, { waitUntil: 'load' });
    await page.waitForFunction(job.ready || 'window.lab && window.lab.ready', null, { timeout: 120000 }).catch(e => errors.push('never ready: ' + e.message.slice(0, 80)));
    for (const s of job.steps || []) {
      if (s.eval) values.push(await page.evaluate(s.eval).catch(e => 'EVAL ERROR ' + String(e).slice(0, 300)));
      if (s.waitFor) await page.waitForFunction(s.waitFor, null, { timeout: s.timeout || 120000 }).catch(e => errors.push(`waitFor ${s.waitFor}: ${e.message.slice(0, 60)}`));
      if (s.wait) await page.waitForTimeout(s.wait);
      if (s.out) { if (s.clip) await page.locator(s.clip).first().screenshot({ path: s.out, timeout: 180000 }); else await page.screenshot({ path: s.out, timeout: 180000 }); }
    }
    console.log(JSON.stringify({ url: job.url, values, errors: errors.slice(0, 12) }));
    await context.close();
  }
  await browser.close();
}
