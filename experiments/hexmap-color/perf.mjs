// Frame times of the deployed page: flat and 2.5D, a fresh frame and a hover-only frame, per pane count.
//   PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node perf.mjs [--fx monet] [--n 2] [--w 9] [--gpu 1]
import pw from '../../tools/playwright.cjs';
const arg = (k, d) => { const i = process.argv.indexOf('--' + k); return i < 0 ? d : process.argv[i + 1]; };
const URL0 = arg('url', 'http://127.0.0.1:8800/hunt-lab/hexmap-color/');
const b = await pw.launch({ ...(arg('gpu', '0') === '1' ? { args: ['--no-sandbox', '--use-angle=vulkan', '--enable-gpu', '--ignore-gpu-blocklist'] } : {}) });
const p = await (await b.newContext({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 2 })).newPage();
const errs = []; p.on('pageerror', e => errs.push(String(e)));
const st = { fx: arg('fx', 'monet'), n: +arg('n', 2), mode: 'dark' };
await p.goto(`${URL0}?r=${Date.now()}#${encodeURIComponent(JSON.stringify(st))}`);
await p.waitForFunction('window.study && window.study.ready && window.study.S', null, { timeout: 60000 });
const out = await p.evaluate(async w => {
  const s = window.study, raf = () => new Promise(r => requestAnimationFrame(() => r()));
  s.setView({ w }); await raf();
  let lastProf = null; const time = async f => { const t = []; for (let k = 0; k < 20; k++) { f(k); const t0 = performance.now(); s.frameNow(); t.push(performance.now() - t0); lastProf = { ...s.PROF }; await raf(); } t.sort((a, b) => a - b); return +t[10].toFixed(1); };
  const cells = [...Array(20)].map((_, k) => Math.floor(s.F.n * (0.3 + 0.02 * k)));
  const r = {};
  r.flatFull = await time(k => s.setView({ cx: s.st.view.cx + 0.01 }));
  r.flatHover = await time(k => s.setHover(cells[k]));
  s.setTilt(true); await new Promise(r => setTimeout(r, 700)); await raf();
  r.tiltFull = await time(k => s.setView({ cx: s.st.view.cx + 0.01 }));
  r.prof = lastProf;
  r.tiltHover = await time(k => s.setHover(cells[k]));
  return r;
}, +arg('w', 9));
console.log(JSON.stringify({ fx: st.fx, panes: st.n, w: +arg('w', 9), medianMs: out }), errs.length ? errs : '');
await b.close();
