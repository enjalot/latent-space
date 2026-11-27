// Quick look at the page in headless Chromium (software GL): prints every console message as it happens, then
// runs the given steps.  node probe.mjs '<url>' '<json steps>'   step = { eval?, key?, wait?, waitFor?, timeout?, out? }
import { createRequire } from 'node:module';
import { readdirSync } from 'node:fs';
const require = createRequire('/home/enjalot/code/latent-basemap/web/');
const { chromium } = require('playwright-core');
const cache = `${process.env.HOME}/.cache/ms-playwright`, dir = readdirSync(cache).filter(d => d.startsWith('chromium_headless_shell')).sort().pop();
const browser = await chromium.launch({ executablePath: `${cache}/${dir}/chrome-headless-shell-linux64/chrome-headless-shell`, args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const [url, stepsJson = '[]', w = '1280', h = '720'] = process.argv.slice(2);
const page = await (await browser.newContext({ viewport: { width: +w, height: +h } })).newPage();
let problems = 0;
page.on('console', m => { const t = m.type(); if (t === 'error' || t === 'warning') problems++; if (t !== 'log' && t !== 'debug') console.log(`[${t}]`, m.text().slice(0, 400)); });
page.on('pageerror', e => { problems++; console.log('[pageerror]', String(e.stack || e).slice(0, 600)); });
page.on('requestfailed', r => { problems++; console.log('[requestfailed]', r.url().slice(-90), r.failure()?.errorText); });
page.on('response', r => { if (r.status() >= 400) { problems++; console.log('[http]', r.status(), r.url().slice(-90)); } });
await page.goto(url, { waitUntil: 'load' });
await page.waitForFunction('window.proto && document.getElementById("loading").classList.contains("gone")', null, { timeout: 60000 }).catch(e => console.log('NEVER READY', e.message.slice(0, 80)));
for (const s of JSON.parse(stepsJson)) {
  if (s.eval) console.log('=>', JSON.stringify(await page.evaluate(s.eval).catch(e => 'EVAL ERROR ' + String(e).slice(0, 300))));
  if (s.key) await page.keyboard.press(s.key);
  if (s.move) await page.mouse.move(...s.move);
  if (s.click) await page.mouse.click(...s.click);
  if (s.waitFor) await page.waitForFunction(s.waitFor, null, { timeout: s.timeout || 60000 }).catch(e => console.log(`waitFor ${s.waitFor}: ${e.message.slice(0, 60)}`));
  if (s.wait) await page.waitForTimeout(s.wait);
  // a first, small capture makes the page draw a frame; CSS fades started in that frame are then given time to end
  if (s.out) { await page.screenshot({ clip: { x: 0, y: 0, width: 8, height: 8 }, timeout: 300000 }).catch(() => {}); await page.waitForTimeout(450);
    const t0 = Date.now(); await page.screenshot({ path: s.out, timeout: 300000 }).catch(e => console.log('SHOT FAILED', e.message.slice(0, 80))); console.log('shot ms', Date.now() - t0, s.out.split('/').pop()); }
}
console.log('problems:', problems);
await browser.close();
