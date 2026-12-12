// Run with Node and playwright-core on Studio. Use the published review copy.
const {chromium} = require('playwright-core');
const assert = require('node:assert/strict');
const base = 'https://hexmap.lab.enjalot.org';
const atlas = base+'/hunt-lab/hexmap-next/';
(async () => {
  const browser = await chromium.launch({channel:'chrome', args:['--use-angle=metal','--enable-gpu']});
  try {
    for (const map of ['relaion','treeoflife','monet104']) {
      const mobile = map==='treeoflife';
      const p = await browser.newPage(mobile ?
        {viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2} :
        {viewport:{width:1350,height:850}});
      const errors = [];
      p.on('pageerror',e=>errors.push(e.message));
      await p.route('**/*', r => r.request().url().startsWith(base+'/') ? r.continue() : r.abort());
      await p.goto(atlas+'#map='+map+'&layout=grid&gx=601.5&gy=510.5&tp=96');
      await p.waitForSelector('.snap-grid #snap-toggle:enabled',{timeout:45000});
      const frame = p.frames()[1];
      const pos = () => frame.evaluate(()=> {
        const {cx,cy,tilePx} = shufflesnap.state;
        return [cx,cy,tilePx];
      });
      assert.deepEqual(await pos(),[601.5,510.5,96]);
      await frame.evaluate(()=>shufflesnap.openCellBook(601,510));
      await frame.waitForFunction(()=>shufflesnap.state.book?.data?.n>0);
      const xy = await frame.evaluate(()=>{
        const u = new URL(document.querySelector('#book-hexmap').href);
        const params = new URLSearchParams(u.hash.slice(1));
        return [+params.get('x'),+params.get('y')];
      });
      await frame.click('#book-hexmap');
      await p.waitForSelector('body:not(.snap-grid) #snap-toggle:enabled');
      const center = await p.evaluate(()=>hexmap.toMap(innerWidth/2+(innerWidth>760?160:0),innerHeight/2+(innerWidth>760?26:24)));
      console.log(map, {xy,center});
      assert.ok(Math.hypot(xy[0]-center[0],xy[1]-center[1])<.1);
      await p.click('#snap-toggle');
      await p.waitForSelector('.snap-grid #snap-toggle:enabled');
      const [x,y] = await pos();
      assert.deepEqual([x,y],[601.5,510.5]);
      await frame.evaluate(()=>shufflesnap.setView(571.5,520.5,64));
      await p.click('#copy',{timeout:1500}).catch(()=>p.evaluate(()=>document.querySelector('#copy').click()));
      assert.ok(p.url().includes('gx=571.500&gy=520.500&tp=64.0000'));
      assert.deepEqual(errors,[]);
      await p.close();
    }
    const p = await browser.newPage({reducedMotion:'reduce'});
    await p.route('**/overview-v1.bin.gz', r=>r.fulfill({status:503,body:''}),{times:1});
    await p.goto(atlas+'#map=monet104');
    await p.click('#snap-toggle');
    await p.waitForSelector('#toast.show');
    assert.equal(await p.locator('#snap-frame').count(),0);
    await p.click('#snap-toggle');
    await p.waitForSelector('.snap-grid #snap-toggle:enabled');
    await p.goto(base+'/shufflesnap/#map=monet104m&cx=4992&cy=4992&tp=128');
    await p.waitForFunction(()=>window.shufflesnap?.stats().pinned);
    await p.evaluate(()=>shufflesnap.selectCell(4992,4992));
    await p.waitForFunction(()=>shufflesnap.stats().hasInfo);
    await p.click('#panel-btn');
    await p.click('[data-map="relaion514m"]');
    await p.waitForSelector('.snap-grid #snap-toggle:enabled');
    assert.match(p.url(),/map=relaion/);
    console.log('PASS');
  } finally { await browser.close(); }
})().catch(e=>{ console.error(e); process.exitCode=1; });
