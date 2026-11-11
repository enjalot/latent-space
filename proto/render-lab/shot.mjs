// Headless screenshots / evaluation: node shot.mjs '<json list of {url, out?, wait?, eval?, width?, height?}>'
// Software GL (SwiftShader) in chrome-headless-shell; playwright-core is borrowed from another checkout.
import { createRequire } from 'node:module';
import { readdirSync } from 'node:fs';
const require = createRequire('/home/enjalot/code/latent-basemap/web/');
const { chromium } = require('playwright-core');
const cache = `${process.env.HOME}/.cache/ms-playwright`;
const dir = readdirSync(cache).filter(d => d.startsWith('chromium_headless_shell')).sort().pop();
const executablePath = `${cache}/${dir}/chrome-headless-shell-linux64/chrome-headless-shell`;
const jobs = JSON.parse(process.argv[2]);
const browser = await chromium.launch({ executablePath, args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const results = [];
for (const job of jobs) {
  const page = await browser.newPage({ viewport: { width: job.width || 1280, height: job.height || 720 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') errors.push(m.text().slice(0, 400)); });
  page.on('pageerror', e => errors.push('PAGEERROR ' + String(e).slice(0, 400)));
  await page.goto(job.url, { waitUntil: 'load' });
  await page.waitForTimeout(job.wait ?? 2500);
  let value;
  for (const step of [].concat(job.steps || (job.eval ? [{ eval: job.eval }] : []))) {
    if (step.eval) value = await page.evaluate(step.eval);
    if (step.wait) await page.waitForTimeout(step.wait);
    if (step.out) await page.screenshot({ path: step.out });
  }
  if (job.out) await page.screenshot({ path: job.out });
  results.push({ url: job.url, value, errors: errors.slice(0, 8) });
  await page.close();
}
await browser.close();
console.log(JSON.stringify(results, null, 1));
