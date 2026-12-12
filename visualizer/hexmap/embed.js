/** embed: the map alone in a frame (#embed=1), driven by its host page through window.postMessage. Loaded only in embed
 *  mode (main.js imports it on demand), so the normal page pays nothing for it. The contract is in README.md, "Embedding".
 *
 *  Host -> map (source 'hexmap-host'): track {id, keyframes: [{t, x, y, w}]}, seek {t}, play {rate?}, pause, camera
 *  {x, y, w}, mode {mode}. Map -> host (source 'hexmap'): ready, time, at, loading, ended. x, y: map coordinates (the hash's
 *  x= and y=); w: hexagon width in CSS px (the page's zoom: w = sqrt(3) * px per map unit).
 *
 *  A track is played by the map itself, every frame, from its own clock: position along a monotone cubic in time through
 *  the keyframes (per axis, Fritsch-Carlson: C1, so speed is continuous at keyframes, and no overshoot between them), including
 *  log width so the zoom speed is continuous too. */
const SQ3 = Math.sqrt(3);

/** a camera track: per-axis monotone cubic Hermite in time for x, y and log width */
export function makeTrack(keyframes) {
  const K = (keyframes || []).filter(k => Number.isFinite(k?.t) && Number.isFinite(k?.x) && Number.isFinite(k?.y) && k.w > 0);
  const n = K.length; if (!n) return null;
  for (let i = 1; i < n; i++) if (!(K[i].t > K[i - 1].t)) throw new Error(`keyframe ${i}: t must increase (${K[i - 1].t} then ${K[i].t})`);
  const T = Float64Array.from(K, k => k.t), X = Float64Array.from(K, k => k.x), Y = Float64Array.from(K, k => k.y), L = Float64Array.from(K, k => Math.log(k.w));
  const slopes = V => {      // Fritsch-Carlson tangents
    const m = new Float64Array(n); if (n < 2) return m;
    const d = new Float64Array(n - 1); for (let i = 0; i < n - 1; i++) d[i] = (V[i + 1] - V[i]) / (T[i + 1] - T[i]);
    m[0] = d[0]; m[n - 1] = d[n - 2];
    for (let i = 1; i < n - 1; i++) {
      if (d[i - 1] * d[i] <= 0) { m[i] = 0; continue; }
      const h0 = T[i] - T[i - 1], h1 = T[i + 1] - T[i], w1 = 2 * h1 + h0, w2 = h1 + 2 * h0;
      m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i]);      // weighted harmonic mean: monotone, C1
    }
    return m;
  };
  const MX = slopes(X), MY = slopes(Y), ML = slopes(L);
  let last = 0;
  const seg = t => { let i = Math.min(last, n - 2); if (T[i] > t || T[i + 1] < t) { let lo = 0, hi = n - 2; while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (T[mid] <= t) lo = mid; else hi = mid - 1; } i = lo; } return (last = i); };
  const herm = (V, Mv, i, u, h) => { const u2 = u * u, u3 = u2 * u; return (2 * u3 - 3 * u2 + 1) * V[i] + (u3 - 2 * u2 + u) * h * Mv[i] + (-2 * u3 + 3 * u2) * V[i + 1] + (u3 - u2) * h * Mv[i + 1]; };
  return {
    n, t0: T[0], t1: T[n - 1],
    /** the camera at time t: { x, y, w } */
    at(t) {
      if (n === 1 || t <= T[0]) return { x: X[0], y: Y[0], w: Math.exp(L[0]) };
      if (t >= T[n - 1]) return { x: X[n - 1], y: Y[n - 1], w: Math.exp(L[n - 1]) };
      const i = seg(t), h = T[i + 1] - T[i], u = (t - T[i]) / h;
      return { x: herm(X, MX, i, u, h), y: herm(Y, MY, i, u, h), w: Math.exp(herm(L, ML, i, u, h)) };
    },
  };
}

/** the embed controller: M is window.hexmap; hooks give it what main.js keeps to itself */
export function createEmbed(M, hooks) {
  const E = { track: null, id: null, t: 0, playing: false, rate: 1, lastNow: 0, lastTime: 0, region: -2, pending: 0, host: null, ready: false };
  const post = msg => { const to = E.host || (window.parent !== window ? window.parent : null); if (to) try { to.postMessage({ source: 'hexmap', ...msg }, '*'); } catch {} };
  let months = [];
  const setCam = c => {
    if (months.length) {
      const cue = months.findLast(m => m.t <= E.t);
      if (cue) hooks.setMonth?.(cue.tm);
    }
    hooks.setCamera(c.x, c.y, c.w / SQ3);
  };
  const sendTime = () => { E.lastTime = performance.now(); post({ type: 'time', t: E.t, playing: E.playing }); };
  addEventListener('message', ev => {
    const d = ev.data; if (!d || typeof d !== 'object' || d.source !== 'hexmap-host' || typeof d.type !== 'string') return;
    if (window.parent !== window && ev.source !== window.parent) return;
    E.host = ev.source || E.host;
    try {
      if (d.type === 'layout') {
        const {x,y,w}=d.camera || {};
        if (!M.shuffle || ![x,y,w].every(Number.isFinite) || w<=0) throw Error('Invalid layout request');
        E.playing=false;
        const grid=d.layout==='grid';
        M.shuffle.change(grid,null,{cx:x,cy:y,k:Math.min(w,256)/SQ3}).then(()=>{
          E.region=-2;
          if(M.shuffle.active===grid) E.announce();
          else post({type:'error',for:'layout',message:'Could not load the requested layout'});
        });
      }
      else if (d.type === 'track') {
        months = Array.isArray(d.months) ? d.months.filter(m => Number.isFinite(m?.t) && Number.isInteger(m.tm)) : [];
        E.track = makeTrack(d.keyframes); E.id = d.id ?? null; E.t = E.track ? Math.max(E.track.t0, Math.min(E.t, E.track.t1)) : 0; if (E.track) setCam(E.track.at(E.t)); hooks.onTrack?.(E); sendTime(); }
      else if (d.type === 'seek') { if (!E.track) return; E.t = Math.max(E.track.t0, Math.min(+d.t || 0, E.track.t1)); setCam(E.track.at(E.t)); hooks.onSeek?.(E); sendTime(); }
      else if (d.type === 'play') { if (!E.track) return; if (d.rate > 0) E.rate = +d.rate; if (E.t >= E.track.t1) E.t = E.track.t0; E.playing = true; E.lastNow = 0; sendTime(); }
      else if (d.type === 'pause') { E.playing = false; sendTime(); }
      else if (d.type === 'camera') { E.playing = false; setCam({ x: +d.x, y: +d.y, w: +d.w }); }
      else if (d.type === 'mode') hooks.setMode(d.mode);
    } catch (e) { post({ type: 'error', message: String(e.message || e), for: d.type }); }
  });
  /** every frame, before drawing: advance the clock and place the camera */
  E.tick = now => {
    if (!E.playing || !E.track) return;
    const dt = E.lastNow ? Math.min(0.1, (now - E.lastNow) / 1000) : 0; E.lastNow = now;      // a hidden tab does not jump ahead
    E.t = Math.min(E.track.t1, E.t + dt * E.rate); setCam(E.track.at(E.t));
    if (now - E.lastTime > 100) sendTime();
    if (E.t >= E.track.t1) { E.playing = false; sendTime(); post({ type: 'ended', id: E.id }); }
  };
  /** after each frame: the region under the view's centre (for captions) and whether the view is all drawn */
  E.after = () => {
    const B = M.B, G = M.G, cam = M.cam;
    if (B && G && !M.shuffle?.moving) {
      const gridCell = M.shuffle?.active ? M.shuffle.at(cam.cx,cam.cy) : null;
      const r = gridCell === null ? G.clusterAt(cam.cx, cam.cy) : gridCell >= 0 ? B.cells.cluster[gridCell] : -1;
      if (r !== E.region) {
        E.region = r; const cl = r >= 0 ? B.byId.get(r) : null, f = cl ? B.famById.get(cl.family) : null, c = gridCell ?? G.cellAt(cam.cx, cam.cy);
        const cell = c >= 0 && B.cells.have[c] ? { count: B.cells.count[c], ...(hooks.cellTitle?.(c) ? { title: hooks.cellTitle(c) } : {}) } : undefined;
        post({ type: 'at', t: E.t, region: cl ? { id: cl.id, name: cl.name, n: cl.n } : null, family: f ? { id: f.id, name: f.name } : null, ...(cell ? { cell } : {}) });
      }
    }
    const p = hooks.pending();
    if (E.ready && (p > 0) !== (E.pending > 0)) post({ type: 'loading', pending: p });      // on the change between something pending and nothing
    E.pending = p;
  };
  /** the views of the next seconds of the track at the current rate (wall seconds 0.4 to `horizon`, every 0.4), soonest
   *  first, for look-ahead loading; none unless playing (a paused or seeked map loads its own view first) */
  E.ahead = (W, H, horizon = 5) => {
    if (!E.playing || !E.track) return [];
    const out = [];
    for (let s = 0.4; s <= horizon + 1e-9; s += 0.4) {
      const t = E.t + s * E.rate; if (t > E.track.t1 + 0.4 * E.rate) break;
      const c = E.track.at(Math.min(t, E.track.t1)), k = c.w / SQ3, hw = W / 2 / k, hh = H / 2 / k;
      out.push({ x0: c.x - hw, x1: c.x + hw, y0: c.y - hh, y1: c.y + hh, cx: c.x, cy: c.y, k });
    }
    return out;
  };
  E.announce = () => { E.ready = true; post({ type: 'ready', layout:M.shuffle?.active?'grid':'hex', map: hooks.mapId(), bounds: hooks.bounds?.() ?? M.B.manifest.bounds, limits: hooks.limits() }); };
  return E;
}
