// Studio Metal. Compare the same 15x9 physical positions with cold browser contexts.
const {chromium}=require('playwright-core'), assert=require('node:assert/strict'), crypto=require('node:crypto');
const url='https://hexmap.lab.enjalot.org/shufflesnap/';
(async()=>{
 const b=await chromium.launch({channel:'chrome',args:['--use-angle=metal','--enable-gpu']});
 try{
  for(const [x,y] of [[4965,4966],[5061,5062],[2021,8006],[8005,2022]]){
   let expected;
   for(const mode of [0,1,...(x===4965?['fail']:[])]){
    const p=await b.newPage({viewport:{width:1918,height:1150},deviceScaleFactor:1});
    const ranges=[],errors=[];
    p.on('pageerror',e=>errors.push(e.message));
    if(mode==='fail')await p.route('**/pilot-v1/*.bin',r=>r.fulfill({status:200,body:'no-range'}));
    p.on('response',r=>{
      if(r.status()===206) ranges.push([r.url().split('/').at(-1),+r.headers()['content-length']]);
    });
    const start=Date.now();
    await p.goto(url+'?pages='+Number(!!mode)+'#map=monet104m&tp=128&cx='+(x+7.5)+'&cy='+(y+4.5));
    await p.waitForFunction(()=>window.shufflesnap?.stats().hiResCached===135,null,{timeout:12000});
    const ms=Date.now()-start;
    const stats=await p.evaluate(()=>{
      const gl=document.createElement('canvas').getContext('webgl2');
      return [gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL),shufflesnap.stats()];
    });
    assert.match(stats[0],/Metal/);
    await p.waitForTimeout(850);
    const hash=crypto.createHash('sha256').update(await p.screenshot({clip:{x:1,y:60,width:1916,height:1086}})).digest('hex');
    expected??=hash;
    console.log(JSON.stringify({x,y,mode,ms,reads:ranges.length,bytes:ranges.reduce((n,r)=>n+r[1],0),same:expected===hash,pages:stats[1].pages,errors}));
    assert.equal(expected,hash);
    assert.equal(errors.length,0);
    if(mode===1)assert.ok(stats[1].pages.reads && ranges.length<20);
    await p.close();
   }
  }
 }finally{await b.close()}
})();
