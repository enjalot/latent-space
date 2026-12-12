// Studio only. Measure RAF spacing separately from browser screencast delivery.
// No frames are saved or sent outside this browser session.
const {chromium} = require('playwright-core');
const assert = require('node:assert/strict');
const capture = process.argv.includes('--capture');
(async () => {
  const browser = await chromium.launch({channel:'chrome',args:['--use-angle=metal','--enable-gpu']});
  try {
    for (const map of ['monet104','treeoflife','relaion']) {
      const p = await browser.newPage(map==='treeoflife' ?
        {viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true} :
        {viewport:{width:1350,height:850}});
      const errors = [];
      p.on('pageerror', e=>errors.push(e.message));
      await p.goto('https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/#map='+map);
      await p.waitForSelector('#snap-toggle:visible');
      const renderer = await p.evaluate(()=>{
        const gl = document.querySelector('#map').getContext('webgl2');
        return gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL);
      });
      assert.match(renderer,/Metal/);
      const cdp = await p.context().newCDPSession(p);
      let frames = 0;
      if (capture) {
        cdp.on('Page.screencastFrame', ({sessionId})=>{
          frames++;
          cdp.send('Page.screencastFrameAck',{sessionId}).catch(()=>{});
        });
        await cdp.send('Page.startScreencast',{format:'jpeg', quality:80, everyNthFrame:1});
      }
      for (const direction of ['grid','hex']) {
        await p.waitForTimeout(950);
        const start = frames;
        const intervals = await p.evaluate(async()=>{
          const button = document.querySelector('#snap-toggle');
          const ticks = [];
          button.click();
          while (button.disabled) {
            const t = await new Promise(requestAnimationFrame);
            if (document.querySelector('#snap-flight')) ticks.push(t);
          }
          return ticks.slice(1).map((t,i)=>t-ticks[i]).sort((a,b)=>a-b);
        });
        assert.equal(await p.locator('body.snap-grid').count(),Number(direction==='grid'));
        assert.ok(intervals.length>0);
        const fmt = v => +v.toFixed(1);
        console.log(JSON.stringify({map,direction,capture,intervals:intervals.length,
          p95ms:fmt(intervals[Math.floor(.95*intervals.length)]),maxMs:fmt(intervals.at(-1)),
          over25ms:intervals.filter(t=>t>25).length, screencastFramesDuringSwitch:frames-start}));
      }
      if (capture) await cdp.send('Page.stopScreencast');
      assert.deepEqual(errors,[]);
      await p.close();
    }
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
