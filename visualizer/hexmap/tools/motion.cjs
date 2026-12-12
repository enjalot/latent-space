// Studio Chrome/Metal. Run with NODE_PATH pointing at node_modules containing playwright-core.
// node motion.cjs before flight grid morph [or pass a subset]. Saves the raw intervals locally.
const {chromium}=require('playwright-core'), fs=require('node:fs'), assert=require('node:assert/strict');
const [label,...modes]=process.argv.slice(2);
const base='https://hexmap.lab.enjalot.org/shufflesnap/';
const capture=process.env.CAPTURE!=='0';
const urls={stop:'https://hexmap-tours.lab.enjalot.org/series-01-bl1m',flight:'https://flying-tour.lab.enjalot.org/',grid:base+'#map=monet104m&cx=5000&cy=5000&tp=32',morph:base+'morph.html'};
const summary=a=>{
  const v=a.slice().sort((a,b)=>a-b), n=v.length;
  return {n,p50:v[n>>1],p95:v[Math.floor(n*.95)],p99:v[Math.floor(n*.99)],max:v.at(-1),over25:v.filter(x=>x>25).length,over50:v.filter(x=>x>50).length};
};
async function run(browser,mode){
 const page=await browser.newPage({viewport:{width:+process.env.W||1440,height:+process.env.H||900},deviceScaleFactor:+process.env.DPR||2,colorScheme:'dark'});
 const cdp=await page.context().newCDPSession(page), errors=[], shots=[];
 page.on('pageerror',e=>errors.push(e.message));
 page.on('response',r=>{if(r.status()>=400)errors.push(r.status()+' '+r.url().split('/').pop())});
 // Compare versioned review copies without changing the served article.
 if(mode==='flight' && process.env.VERSION) {
   assert.match(process.env.VERSION,/^\d{14}$/);
   await page.route('**/hunt-lab/hexmap-next/',async route=>{
     const response=await route.fetch();
     await route.fulfill({response,body:(await response.text()).replace(/v\/\d{14}\/main.js/, 'v/'+process.env.VERSION+'/main.js')});
   });
 }
 // Expose only the camera of the two standalone experiments for this test.
 if(mode==='grid'||mode==='morph')await page.route('**/'+(mode==='grid'?'viewer':'morph')+'.js*',async route=>{
   const response=await route.fetch();
   await route.fulfill({response,body:(process.env.CANDIDATE?fs.readFileSync(mode==="grid"?"viewer.js":"morph.js","utf8"):await response.text())+'\nwindow.bench=state;window.counts=()=>typeof pyrCache==="undefined"?null:[pyrCache.map.size,hiResCache.map.size,pyrCache.used,hiResCache.used,hiResFailed.size,document.getElementById("status-text").textContent];'});
 });
 await page.goto(urls[mode],{waitUntil:'domcontentloaded'});
 let f=page;
 if(mode==='flight'){
  await page.waitForFunction(()=>window.__flyingTours?.length);
  await page.locator('.ft').first().scrollIntoViewIfNeeded();
  await page.waitForFunction(()=>window.__flyingTours[0].ready,null,{timeout:60000});
  await page.evaluate(()=>window.__flyingTours[0].sitBack(true));
  await page.waitForTimeout(700);
  await page.evaluate(start=>window.__flyingTours[0].seek(+start),process.env.START||24);
  f=page.frames().find(f=>f.url().includes('hexmap-next/'));
 }else if(mode==='stop'){
   const c=page.locator('figure:has(.tsx-root)').nth(1);
   await c.scrollIntoViewIfNeeded();
   await c.locator('canvas[data-s]').evaluate(cv=>window.stopMap=cv);
 }else await page.waitForFunction(()=>window.bench?.manifest);
 await page.waitForTimeout(3000);
 const gpu=await f.evaluate(()=>{
   const gl=document.createElement('canvas').getContext('webgl2');
   const s=gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL);
   gl.getExtension('WEBGL_lose_context').loseContext();return s;
 });
 assert.match(gpu,/Apple.*Metal/);
 console.log(mode,gpu,f.url());
 if(mode==='flight' && process.env.VERSION) assert.ok(await f.evaluate(v=>document.querySelector('script[src*="main.js"]').src.includes(v),process.env.VERSION));
 await f.evaluate(coverage=>{
  performance.setResourceTimingBufferSize(10000);window.samples=[];window.longs=[];
  new PerformanceObserver(l=>longs.push(...l.getEntries().map(e=>[e.startTime,e.duration]))).observe({type:'longtask'});
  const M=window.hexmap;
  if(M)M.afterFrame=()=>{
    // Optional census for picture maps. Keep it out of timing runs.
    let visible=0, blank=0, soft=0;
    if(coverage && M.N.thumbOn(M.level.w)){
      const {cx,cy,k}=M.cam;
      for(const b of M.G.visible)for(let i=0;i<b.n;i++){
        const q=b.qr[2*i],r=b.qr[2*i+1];
        if(Math.abs(1.5*r-cy)*k>innerHeight/2 || Math.abs(Math.sqrt(3)*(q+r/2)-cx)*k>innerWidth/2)continue;
        visible++;
        if(b.layers[i*2+1]<0){
          if(b.layers[i*2]<0)blank++;
          else if(M.N.bigSize())soft++;
        }
      }
    }
    samples.push([performance.now(),M.embed.t,M.level.w,M.G.visible.length,M.G.missing,M.N.pending(),M.N.stats.sheets[96]||0,M.cam.cx,M.cam.cy,M.cam.k,M.N.bigSize(),visible,blank,soft]);
  };
 },!!process.env.COVERAGE);
 if(mode==='flight'){
   const rate=+(process.env.RATE||1);
   await page.evaluate(rate=>window.__flyingTours[0].setRate(rate),rate);
   await page.waitForTimeout(100);
 }
 if(capture){
  cdp.on('Page.screencastFrame',e=>{shots.push(e.metadata.timestamp);cdp.send('Page.screencastFrameAck',{sessionId:e.sessionId}).catch(()=>{});});
  await cdp.send('Page.startScreencast',{format:'jpeg',quality:80,maxWidth:+process.env.CW||1920,maxHeight:+process.env.CH||1200,everyNthFrame:1});
 }
 if(mode==='flight'){
   const rate=+(process.env.RATE||1);
   await page.evaluate(()=>window.__flyingTours[0].play());
   await f.waitForFunction(rate=>window.hexmap.embed.rate===rate,rate);
 }
 await f.evaluate(d=>window.duration=+d,process.env.DURATION||22000);
 const result=await f.evaluate(async mode=>{
  const M=window.hexmap,s=window.bench,a=[];
  let t0=await new Promise(requestAnimationFrame),now=t0;
  if(M){M.cpu.length=0;M.frames.length=0}
  while(now-t0<(M?window.duration:12000)){
   const t=(now-t0)/1000;
   if(mode==='stop'){
     const cv=window.stopMap,b=cv.getBoundingClientRect();
     cv.dispatchEvent(new WheelEvent('wheel',{clientX:b.x+b.width*0.5,clientY:b.y+b.height*0.5,deltaY:-2*Math.sin(t*2),ctrlKey:true,cancelable:true}));
     samples.push([t,+cv.dataset.s]);
   }else if(mode==='grid'){
     s.anim=null;s.tilePx=t<3?32:t<7?32*2**((t-3)/2):t<10?128:128*2**(-(t-10)*4);
     s.cx=5000+t*5;s.cy=5000+Math.sin(t)*3;s.dirty=true;
   }else if(mode==='morph'){
     s.playing=false;s.morphAnim=s.camAnim=null;s.morph=(1-Math.cos(t))/2;s.cellPx=2**(3-3*Math.cos(t));s.dirty=true;
   }
   let n=await new Promise(requestAnimationFrame);a.push([+(n-now).toFixed(2),+t.toFixed(3),M?.embed?.t||s?.tilePx||s?.cellPx]);now=n;
  }
  return {a,samples,longs,t0,counts:window.counts?.(),cpu:M?.cpu,gl:M?.G.stats,near:M?.N.stats,bytes:performance.getEntriesByType('resource').reduce((a,e)=>a+e.transferSize,0)};
 },mode);
 if(capture)await cdp.send('Page.stopScreencast');
 fs.writeFileSync(label+'-'+mode+'.json',JSON.stringify({...result,shots,errors,gpu}));
 console.log(JSON.stringify({mode,raf:summary(result.a.map(a=>a[0])),capture:summary(shots.slice(1).map((s,i)=>Math.round((s-shots[i])*1000))),cpu:summary(result.cpu||[]),longs:result.longs.length,worst:result.a.sort((a,b)=>b[0]-a[0]).slice(0,6),updates:mode==='stop'?result.samples.filter((v,i,a)=>i&&v[1]!==a[i-1][1]).length:undefined,counts:result.counts,gl:result.gl,near:result.near,bytes:result.bytes,errors:errors.slice(0,3)}));
 await page.close();
}
(async()=>{const browser=await chromium.launch({channel:'chrome',args:['--use-angle=metal','--enable-gpu']});
try{for(const m of modes)await run(browser,m)}finally{await browser.close()}})();
