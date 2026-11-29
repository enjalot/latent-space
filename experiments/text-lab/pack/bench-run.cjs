// node bench-run.cjs <url> <out.json>   (NODE_PATH must reach playwright-core)
const pw = require('../../../tools/playwright.cjs'), { chromium } = pw;      // PLAYWRIGHT=<folder with node_modules/playwright-core> const fs = require('fs'); const os = require('os');
(async () => {
  const dir = fs.readdirSync(os.homedir() + '/.cache/ms-playwright').filter((d) => d.startsWith('chromium_headless_shell')).sort().pop();
  const b = await chromium.launch({ executablePath: `${os.homedir()}/.cache/ms-playwright/${dir}/chrome-headless-shell-linux64/chrome-headless-shell`, args: ['--no-sandbox'] });
  const p = await b.newPage(); p.on('console', (m) => console.log('console:', m.text())); p.on('pageerror', (e) => console.log('pageerror:', e.message));
  await p.goto(process.argv[2], { waitUntil: 'load' }); await p.waitForFunction('window.BENCH', null, { timeout: 180000 });
  const r = await p.evaluate('window.BENCH'); r.chromium = b.version(); fs.writeFileSync(process.argv[3], JSON.stringify(r, null, 1)); console.log(JSON.stringify(r.encodings, null, 1), JSON.stringify(r.decompressionStream)); for (const f of r.flights) console.log(JSON.stringify(f.error || f.steps));
  await b.close();
})();
