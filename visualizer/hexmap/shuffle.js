import { SQ3, hexX, hexY } from './bundle.js';

const $ = id => document.getElementById(id);
const supported = new Set(['monet104-plus8', 'treeoflife233m', 'relaion514m']);
const next = () => new Promise(requestAnimationFrame);
const smooth = t => t*t*(3-2*t);

// One vertex per retained cell. The grid position is implicit in the row order.
// Peel back to the overview first at high magnification so points neither
// flood the fragment stage nor fly through the viewport at thousands of px/frame.
function createFlight(bytes, cols, {W,H,left,top,cam,home}, grid, fit) {
  const canvas = document.createElement('canvas');
  canvas.id = 'snap-flight';
  const ratio = Math.min(devicePixelRatio, 2);
  canvas.width = W*ratio;
  canvas.height = H*ratio;
  const gl = canvas.getContext('webgl2', { alpha:false, antialias:false, depth:false });
  if (!gl) return null;
  const program = gl.createProgram();
  function shader(type, src) {
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    gl.attachShader(program,s);
    gl.deleteShader(s);
  }
  shader(gl.VERTEX_SHADER, `#version 300 es
    layout(location=0) in vec2 qr;
    layout(location=1) in vec3 rgb;
    uniform int cols;
    uniform vec3 hexCam, gridCam;
    uniform vec2 size, offset;
    uniform float t, ratio;
    out vec3 colour;
    void main() {
      vec2 h = vec2(1.7320508*(qr.x+0.5*qr.y),1.5*qr.y);
      vec2 g = vec2(gl_VertexID % cols,gl_VertexID / cols)+0.5;
      vec2 pos = mix((h-hexCam.xy)*hexCam.z,(g-gridCam.xy)*gridCam.z+offset,t);
      gl_Position = vec4(pos*vec2(2.,-2.)/size,0.,1.);
      gl_PointSize = max(1.,ratio*mix(2.*hexCam.z,gridCam.z,t));
      colour = rgb;
    }`);
  shader(gl.FRAGMENT_SHADER, `#version 300 es
    precision highp float;
    in vec3 colour;
    out vec4 pixel;
    uniform float t;
    void main() {
      vec2 p=abs(gl_PointCoord-0.5);
      float hex=max(p.x,dot(p,vec2(0.5,0.8660254)))-0.4330127;
      if(mix(hex,max(p.x,p.y)-0.5,t)>0.) discard;
      pixel=vec4(colour,1.);
    }`);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    console.warn(gl.getProgramInfoLog(program));
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    return null;
  }
  gl.useProgram(program);
  const buf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER,buf);
  gl.bufferData(gl.ARRAY_BUFFER,bytes,gl.STATIC_DRAW);
  gl.vertexAttribPointer(0,2,gl.SHORT,false,8,0);
  gl.vertexAttribPointer(1,3,gl.UNSIGNED_BYTE,true,8,4);
  gl.enableVertexAttribArray(0);
  gl.enableVertexAttribArray(1);
  const loc = key => gl.getUniformLocation(program,key);
  gl.uniform2f(loc('size'),W,H);
  gl.uniform2f(loc('offset'),left/2,top/2);
  gl.uniform1f(loc('ratio'),ratio);
  gl.uniform1i(loc('cols'),cols);
  const hc = loc('hexCam'), gc = loc('gridCam'), time = loc('t');
  if (document.documentElement.dataset.mode === 'light') gl.clearColor(.765,.85,.90,1);
  else gl.clearColor(.016,.027,.043,1);
  const deep = cam.k > 3*home.k || grid.tilePx > 3*fit;
  const margin = deep ? .28 : 0;
  canvas.style.opacity = 0;
  document.body.append(canvas);
  return {
    draw(u) {
      const t = smooth(Math.min(1,Math.max(0,(u-margin)/(1-2*margin))));
      const a = deep ? smooth(Math.min(1,u/margin)) : 0;
      const b = deep ? smooth(Math.min(1,(1-u)/margin)) : 0;
      const k = cam.k * (home.k/cam.k)**a;
      const tp = grid.tilePx * (fit/grid.tilePx)**b;
      gl.uniform3f(hc,cam.cx+(home.cx-cam.cx)*a,cam.cy+(home.cy-cam.cy)*a,k);
      gl.uniform3f(gc,grid.cx+(cols/2-grid.cx)*b,grid.cy+(grid.manifest.gridH/2-grid.cy)*b,tp);
      gl.uniform1f(time,t);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.drawArrays(gl.POINTS,0,bytes.byteLength/8);
      canvas.style.opacity = Math.min(1,8*u,8*(1-u));
    },
    dispose() {
      canvas.remove();
      gl.deleteBuffer(buf);
      gl.deleteProgram(program);
      gl.getExtension('WEBGL_lose_context')?.loseContext();
    },
  };
}

export function createShuffle({root, view, prepare, setCam, changed, toast}) {
  let bundle, frame, api, bytes, controller, entry;
  let active = false, busy = false;
  const toggle = $('snap-toggle'), hex = $('snap-hex'), grid = $('snap-grid');
  function sync() {
    document.body.classList.toggle('snap-grid',active);
    toggle.textContent = busy ? 'Loading…' : active ? 'Hexes ⇄' : 'Grid ⇄';
    toggle.title = active ? 'Return to the hex map' : 'Switch to the ShuffleSnap grid';
    toggle.disabled = grid.disabled = hex.disabled = busy;
    for (const btn of [grid,hex]) {
      const on = (btn === grid) === active;
      btn.classList.toggle('on',on);
      btn.setAttribute('aria-pressed',on);
    }
    $('snap-note').textContent = active
      ? api.state.manifest.nCells.toLocaleString('en-US')+' cells with photos. Zoom in and tap a square to see its members. Filters apply in hex view.'
      : 'ShuffleSnap arranges one photo per available cell in a continuous grid.';
  }
  function resize() {
    if (!frame) return;
    const {left,top,W,H} = view();
    Object.assign(frame.style,{left:left+'px',top:top+'px',width:(W-left)+'px',height:(H-top)+'px'});
  }
  function clear() {
    controller?.abort();
    frame?.remove();
    frame = api = bytes = entry = null;
    busy = active = false;
  }
  async function load(signal) {
    const f = frame = document.createElement('iframe');
    f.id = 'snap-frame';
    f.title = 'ShuffleSnap photo grid';
    f.inert = true;
    f.style.opacity = 0;
    resize();
    const dir = import.meta.url.includes('/v/') ? './grid/' : '../shufflesnap/';
    f.src = new URL(dir+'index.html?atlas=1#map='+bundle, import.meta.url);
    document.body.append(f);
    const data = await fetch(root+'shufflesnap/tiled/'+bundle+'/overview-v1.bin.gz',{signal});
    if (!data.ok) throw new Error('Layout unavailable');
    const raw = await new Response(data.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
    signal.throwIfAborted();
    while (!f.contentWindow.shufflesnap?.state.manifest || !f.contentWindow.shufflesnap.stats().pinned) {
      await next();
      signal.throwIfAborted();
    }
    api = f.contentWindow.shufflesnap;
    const m = api.state.manifest;
    if (m.gridW*m.gridH*8 !== raw.byteLength || api.stats().mapId !== bundle) throw new Error('Layout mismatch');
    bytes = raw;
    f.contentWindow.addEventListener('gridchange', () => { if (active) changed(); });
    f.contentDocument.getElementById('book-hexmap').addEventListener('click', e => {
      if (e.metaKey || e.ctrlKey || e.shiftKey) return;
      e.preventDefault();
      change(false,null,api.state.selected);
    });
  }
  function enter(h, {cam,home,left,top}) {
    const {gridW:w,gridH:hgt} = api.state.manifest;
    if (h && [+h.gx,+h.gy,+h.tp].every(Number.isFinite) && +h.tp>0) {
      api.setView(+h.gx,+h.gy,+h.tp);
    } else if (cam.k <= 1.6*home.k) {
      api.setView(w/2,hgt/2,api.fit());
    } else {
      // Find the closest included cell to the centre of the unobstructed map.
      const x = cam.cx + left/(2*cam.k), y = cam.cy + top/(2*cam.k);
      const qr = new Int16Array(bytes);
      let best = Infinity, id = 0;
      for (let i=0; i<qr.length; i+=4) {
        const d = (hexX(qr[i],qr[i+1])-x)**2+(hexY(qr[i+1])-y)**2;
        if (d < best) { best = d; id = i/4; }
      }
      api.setView(id%w+.5,Math.floor(id/w)+.5,cam.k*SQ3);
    }
    const {cx,cy,tilePx} = api.state;
    entry = h ? null : {cx,cy,tilePx};
  }
  function leave(cell, {home,left,top}) {
    const {cx,cy,tilePx,manifest} = api.state;
    if (!cell && cx===entry?.cx && cy===entry.cy && tilePx===entry.tilePx) return;
    if (!cell && tilePx <= api.fit()*1.05) return setCam(home);
    const i = (cell?.gy ?? Math.floor(cy))*manifest.gridW + (cell?.gx ?? Math.floor(cx));
    const [q,r] = new Int16Array(bytes,i*8,2);
    const k = (cell ? Math.max(72,tilePx) : tilePx)/SQ3;
    setCam({cx:hexX(q,r)-left/(2*k),cy:hexY(r)-top/(2*k),k});
  }
  async function change(toGrid,h,cell) {
    if (!supported.has(bundle) || busy || active===toGrid) return;
    busy = true;
    sync();
    prepare();
    const op = controller = new AbortController();
    const timeout = setTimeout(() => op.abort(),30000);
    let flight;
    try {
      if (!frame) await load(op.signal);
      clearTimeout(timeout);
      op.signal.throwIfAborted();
      prepare();
      frame.inert = true;
      api.applyAppearance(view().pref);
      api.pause(false);
      if (toGrid) enter(h,view());
      else {
        api.closeLightbox();
        api.closeCellBook();
        api.state.anim = null;
        leave(cell,view());
      }
      if (!h && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
        flight = createFlight(bytes,api.state.manifest.gridW,view(),api.state,api.fit());
        if (flight) {
          const start = await next();
          for (let t=start; t<start+1150; t=await next()) {
            op.signal.throwIfAborted();
            const u = (t-start)/1150;
            flight.draw(toGrid ? u : 1-u);
            if (u>=.5) frame.style.opacity = Number(toGrid);
          }
        }
      }
      op.signal.throwIfAborted();
      active = toGrid;
      frame.style.opacity = Number(active);
      frame.inert = !active;
      api.pause(!active);
      if (active) frame.focus();
      else toggle.focus({preventScroll:true});
    } catch (error) {
      if (controller !== op) return;
      clear();
      console.warn('ShuffleSnap',error);
      toast('Could not open the grid. Please try again.');
    } finally {
      clearTimeout(timeout);
      flight?.dispose();
      if (controller === op) { busy = false; sync(); changed(); }
    }
  }
  toggle.onclick = () => change(!active);
  hex.onclick = () => change(false);
  grid.onclick = () => change(true);
  return {
    get active() { return active || busy; },
    reset(name) {
      if (name===bundle) return;
      clear();
      controller = null;
      bundle = name;
      toggle.hidden = $('g-layout').hidden = !supported.has(name);
      $('snap-full').hidden = name!=='monet104-plus8';
      sync();
    },
    open: h => change(true,h),
    home: () => { if (!busy) api?.home(); },
    theme: pref => api?.applyAppearance(pref),
    resize,
    write(p) {
      if (!active) return;
      const {cx,cy,tilePx} = api.state;
      p.set('layout','grid');
      p.set('gx',cx.toFixed(3));
      p.set('gy',cy.toFixed(3));
      p.set('tp',tilePx.toFixed(4));
    },
  };
}
