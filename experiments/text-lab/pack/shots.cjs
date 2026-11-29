// node shots.cjs <out dir>   Loads the page in headless Chromium (software GL), clicks through the demo, checks for layout shift, saves screenshots.
const pw = require('../../../tools/playwright.cjs'), { chromium } = pw;      // PLAYWRIGHT=<folder with node_modules/playwright-core> const fs = require('fs'); const os = require('os');
(async () => {
  const out = process.argv[2]; fs.mkdirSync(out, { recursive: true });
  const dir = fs.readdirSync(os.homedir() + '/.cache/ms-playwright').filter((d) => d.startsWith('chromium_headless_shell')).sort().pop();
  const b = await chromium.launch({ executablePath: `${os.homedir()}/.cache/ms-playwright/${dir}/chrome-headless-shell-linux64/chrome-headless-shell`, args: ['--no-sandbox'] });
  const errors = []; const res = {};
  for (const [name, vp] of [['desktop', { width: 1440, height: 1000 }], ['phone', { width: 390, height: 844 }]]) {
    const p = await b.newPage({ viewport: vp }); p.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); }); p.on('pageerror', (e) => errors.push(e.message)); p.on('requestfailed', (r) => errors.push('failed ' + r.url()));
    await p.goto('http://gsv.local:8800/hunt-lab/text-lab/pack/index.html', { waitUntil: 'load' }); await p.waitForFunction('window.demoReady', null, { timeout: 60000 });
    await p.waitForSelector('#cells .cell'); await p.waitForTimeout(600);
    const box = () => p.evaluate(() => ['bar', 'demo', 'readout', 'report'].map((id) => { const r = document.getElementById(id).getBoundingClientRect(); return [Math.round(r.top + scrollY), Math.round(r.height)]; }));
    const b0 = await box(); await p.screenshot({ path: `${out}/${name}-1-loaded.png` });
    await p.click('#cells .cell:nth-child(3)'); await p.waitForSelector('#peek .row'); await p.waitForTimeout(300);
    await p.click('#peek .row:nth-child(2)'); await p.waitForSelector('#rec .rec'); await p.waitForTimeout(300); const b1 = await box(); await p.screenshot({ path: `${out}/${name}-2-opened.png` });
    res[name] = { openalex: await p.evaluate('window.demoStats'), shiftAfterClicks: JSON.stringify(b0) !== JSON.stringify(b1), boxes: [b0, b1] };
    for (const w of await p.$$eval('#g-world button:not(:disabled)', (bs) => bs.map((x) => x.dataset.world))) {
      if (w === 'world-openalex-v1') continue;
      await p.click(`#g-world button[data-world="${w}"]`); await p.waitForFunction((w) => window.tt && window.tt.base.includes('/' + w + '/') && document.querySelector('#cells .cell'), w, { timeout: 30000 }); await p.waitForTimeout(500);
      await p.click('#cells .cell:nth-child(2)'); await p.waitForSelector('#peek .row'); await p.waitForTimeout(300); await p.click('#peek .row:nth-child(3)'); await p.waitForSelector('#rec .rec'); await p.waitForTimeout(400);
      res[name][w] = await p.evaluate('window.demoStats'); res[name][w + ' shift'] = JSON.stringify(await box()) !== JSON.stringify(b0); await p.screenshot({ path: `${out}/${name}-3-${w}.png` });
    }
    if (name === 'desktop') { await p.click('#g-tier button[data-tier="range"]'); await p.waitForTimeout(1500); res.rangeTier = await p.evaluate('window.demoStats'); await p.screenshot({ path: `${out}/${name}-4-range-tier.png` }); }
    await p.screenshot({ path: `${out}/${name}-full.png`, fullPage: true }); await p.close();
  }
  console.log(JSON.stringify({ res, errors })); await b.close();
})();
