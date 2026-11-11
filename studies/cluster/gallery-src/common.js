// Shared helpers for the cluster gallery. Plain JS + canvas, no build step.
const DATA = '/hunt-lab/data/cluster/figures/json/';
const FIGS = '/hunt-lab/data/cluster/figures/';
const METHOD = {
  emeans: { name: 'e-means (2 epochs)', color: '#3987e5' },
  lloyd: { name: 'Lloyd k-means (25 it.)', color: '#d95926' },
  evoc: { name: 'EVoC', color: '#199e70' },
  twolevel: { name: 'two-level (4,096 micro → Ward)', color: '#c98500' },
  leiden: { name: 'Leiden on kNN graph (raw)', color: '#d55181' },
  balanced: { name: 'balanced variants (Leiden 171, e-means 153)', color: '#9085e9' },
};
const PAGES = [['index.html', 'Overview'], ['methods.html', 'Methods × k'], ['wall.html', 'Contact-sheet wall'], ['noise.html', 'EVoC noise'],
  ['layout.html', 'Layout & shape'], ['interiors.html', 'Interiors'], ['scale.html', 'Scale preview']];
function header() {
  const here = location.pathname.split('/').pop() || 'index.html';
  const h = document.createElement('header');
  h.innerHTML = '<b>Cluster track gallery</b><nav>' + PAGES.map(([u, n]) => `<a href="${u}" class="${u === here ? 'on' : ''}">${n}</a>`).join('') +
    '</nav><a href="../" style="margin-left:auto">hunt-lab hub</a>';
  document.body.prepend(h);
  const t = document.createElement('div'); t.id = 'tip'; document.body.append(t);
}
const fmt = (n) => n == null ? '–' : Math.abs(n) >= 1000 ? Math.round(n).toLocaleString('en-US') : (Number.isInteger(n) ? String(n) : n.toFixed(Math.abs(n) < 1 ? 3 : 1));
const pct = (x, d = 1) => x == null ? '–' : (x * 100).toFixed(d) + '%';
async function getJSON(name) { const r = await fetch(name.startsWith('/') ? name : DATA + name); if (!r.ok) throw new Error(name + ' ' + r.status); return r.json(); }
function tip(ev, html) { const t = document.getElementById('tip'); if (!html) { t.style.display = 'none'; return; } t.innerHTML = html; t.style.display = 'block';
  t.style.left = Math.min(ev.clientX + 14, innerWidth - t.offsetWidth - 8) + 'px'; t.style.top = Math.min(ev.clientY + 14, innerHeight - t.offsetHeight - 8) + 'px'; }
function el(tag, attrs = {}, html = '') { const e = document.createElement(tag); for (const k in attrs) e.setAttribute(k, attrs[k]); e.innerHTML = html; return e; }
function canvas(w, h) { const c = document.createElement('canvas'); const d = Math.min(devicePixelRatio || 1, 2); c.width = w * d; c.height = h * d; c.style.width = w + 'px'; c.style.height = h + 'px';
  const g = c.getContext('2d'); g.scale(d, d); return [c, g]; }
function table(cols, rows, pick) {
  return '<table><thead><tr>' + cols.map(c => `<th>${c[0]}</th>`).join('') + '</tr></thead><tbody>' +
    rows.map(r => `<tr class="${pick && pick(r) ? 'pick' : ''}">` + cols.map(c => `<td>${c[1](r)}</td>`).join('') + '</tr>').join('') + '</tbody></table>';
}
// Line chart with hover: series = [{name,color,points:[[x,y],...]}]
function lineChart(parent, { title, series, w = 330, h = 210, yfmt = fmt, xlabel = 'k', ymin = null, ymax = null }) {
  const box = el('div', { class: 'sm' }, `<div class="t">${title}</div>`); const [c, g] = canvas(w, h); box.append(c); parent.append(box);
  const m = { l: 46, r: 10, t: 8, b: 26 }; const xs = [...new Set(series.flatMap(s => s.points.map(p => p[0])))].sort((a, b) => a - b);
  const ys = series.flatMap(s => s.points.map(p => p[1])); let y0 = ymin ?? Math.min(...ys), y1 = ymax ?? Math.max(...ys); if (y0 === y1) { y1 += 1; } const pad = (y1 - y0) * .08; if (ymin == null) y0 -= pad; if (ymax == null) y1 += pad;
  const X = x => m.l + (xs.length < 2 ? .5 : (x - xs[0]) / (xs[xs.length - 1] - xs[0])) * (w - m.l - m.r), Y = y => h - m.b - (y - y0) / (y1 - y0) * (h - m.t - m.b);
  function draw(hx) {
    g.clearRect(0, 0, w, h); g.font = '11px system-ui'; g.fillStyle = '#898781'; g.strokeStyle = '#2c2c2a'; g.lineWidth = 1;
    for (let i = 0; i <= 4; i++) { const y = y0 + (y1 - y0) * i / 4; g.beginPath(); g.moveTo(m.l, Y(y)); g.lineTo(w - m.r, Y(y)); g.stroke(); g.textAlign = 'right'; g.fillText(yfmt(y), m.l - 5, Y(y) + 4); }
    g.textAlign = 'center'; xs.forEach(x => { if (xs.length <= 6 || x % 50 === 0) g.fillText(x, X(x), h - 8); });
    if (hx != null) { g.strokeStyle = '#555'; g.beginPath(); g.moveTo(X(hx), m.t); g.lineTo(X(hx), h - m.b); g.stroke(); }
    series.forEach(s => { g.strokeStyle = s.color; g.fillStyle = s.color; g.lineWidth = 2; g.beginPath(); s.points.forEach((p, i) => i ? g.lineTo(X(p[0]), Y(p[1])) : g.moveTo(X(p[0]), Y(p[1]))); g.stroke();
      s.points.forEach(p => { g.beginPath(); g.arc(X(p[0]), Y(p[1]), 3.5, 0, 7); g.fill(); }); });
  }
  draw(); box.append(el('div', { class: 's' }, 'x: ' + xlabel));
  c.onmousemove = ev => { const r = c.getBoundingClientRect(); const mx = ev.clientX - r.left; const hx = xs.reduce((a, b) => Math.abs(X(b) - mx) < Math.abs(X(a) - mx) ? b : a); draw(hx);
    tip(ev, `<b>${xlabel} = ${hx}</b><br>` + series.map(s => { const p = s.points.find(p => p[0] === hx); return p ? `<span class="sw" style="background:${s.color}"></span>${s.name}: ${yfmt(p[1])}` : ''; }).filter(Boolean).join('<br>')); };
  c.onmouseleave = () => { draw(); tip(); };
}
// Rotating 3D point/sphere viewer on a 2D canvas. items: [{p:[x,y,z], r, color, label}]
function viewer3d(parent, { w = 300, h = 300, items, title = '', sub = '', spin = true, dot = false, scale = 0.42 }) {
  const box = el('div', { class: 'sm' }, `<div class="t">${title}</div>`); const [c, g] = canvas(w, h); box.append(c); if (sub) box.append(el('div', { class: 's' }, sub)); parent.append(box);
  let yaw = 0.6, pitch = 0.35, drag = null, proj = []; if (location.search.includes('still')) spin = false;
  function draw() {
    g.clearRect(0, 0, w, h); const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch); const s = Math.min(w, h) * scale;
    proj = items.map((it, i) => { const [x, y, z] = it.p; const x1 = x * cy + z * sy, z1 = -x * sy + z * cy; const y1 = y * cp - z1 * sp, z2 = y * sp + z1 * cp; return { i, x: w / 2 + x1 * s, y: h / 2 - y1 * s, z: z2, r: (it.r || 0.01) * s, it }; });
    proj.sort((a, b) => a.z - b.z);
    for (const q of proj) { const sh = 0.55 + 0.45 * (q.z + 1) / 2; g.globalAlpha = dot ? 0.8 : 0.92; g.fillStyle = q.it.color; g.beginPath(); g.arc(q.x, q.y, Math.max(dot ? 1.1 : 1.5, q.r), 0, 7); g.fill();
      if (!dot) { g.globalAlpha = 1 - sh; g.fillStyle = '#000'; g.fill(); g.globalAlpha = .5; g.strokeStyle = '#0d0d0d'; g.lineWidth = 1; g.stroke(); } }
    g.globalAlpha = 1;
  }
  let raf; function tick() { if (spin && !drag && c.dataset.vis === '1') { yaw += 0.004; draw(); } raf = requestAnimationFrame(tick); }
  new IntersectionObserver(es => { c.dataset.vis = es[0].isIntersecting ? '1' : '0'; }).observe(c);
  c.onpointerdown = e => { drag = [e.clientX, e.clientY, yaw, pitch]; c.setPointerCapture(e.pointerId); };
  c.onpointermove = e => { if (drag) { yaw = drag[2] + (e.clientX - drag[0]) * .01; pitch = Math.max(-1.5, Math.min(1.5, drag[3] + (e.clientY - drag[1]) * .01)); draw(); }
    else if (!dot) { const r = c.getBoundingClientRect(); const mx = e.clientX - r.left, my = e.clientY - r.top; let hit = null; for (const q of proj) if ((q.x - mx) ** 2 + (q.y - my) ** 2 <= Math.max(q.r, 4) ** 2) hit = q; tip(e, hit && hit.it.label); } };
  c.onpointerup = () => { drag = null; }; c.onpointerleave = () => tip();
  draw(); tick(); return { redraw: draw, set(n) { items = n; draw(); } };
}
