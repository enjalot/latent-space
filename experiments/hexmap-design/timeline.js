/** timeline: how rendering changes with zoom. x is the same log zoom scale as the slider (hexagon width in CSS px);
 *  one row per layer, the band's height is that layer's strength, read from the same keyframes the renderer reads.
 *  Labelled stops (draggable), keyframe dots (draggable), the current zoom as a cursor, pins as flags, and the
 *  production page's rungs along the top. Several themes stack for comparison. */
import { resolve, isKF, points, toU, fromU, describe, refOf, W_MIN, W_MAX, SQ3 } from './keyframes.js';

const clamp01 = x => Math.max(0, Math.min(1, x || 0));
export const ROWS = [
  { id: 'water', label: 'Water texture', s: (L) => clamp01((L.water?.texture && L.water.texture !== 'none' ? L.water.textureStrength : 0) / 0.12), props: ['textureStrength'] },
  { id: 'far', label: 'Far tiles', s: L => L.far?.opacity, props: ['opacity'] },
  { id: 'familyArea', label: 'Family area', s: L => clamp01((L.familyArea?.opacity || 0) / 0.4), props: ['opacity'] },
  { id: 'familyBorder', label: 'Family border', s: L => (L.familyBorder?.width > 0 ? L.familyBorder.opacity : 0), props: ['opacity', 'width', 'band', 'dash'] },
  { id: 'coast', label: 'Coast', s: L => ((L.coast?.ripples || L.coast?.width) ? L.coast.opacity : 0), props: ['opacity', 'width', 'rippleStart', 'rippleGap'] },
  { id: 'regionBorder', label: 'Region border', s: L => (L.regionBorder?.opacity || 0) * clamp01(((L.regionBorder?.width || 0) + (L.regionBorder?.band || 0)) / 2), props: ['opacity', 'width', 'band', 'color'] },
  { id: 'fill', label: 'Cell fill', s: L => (L.fill?.opacity || 0) * (1 - (L.thumb?.opacity || 0) * 0.85), props: ['opacity', 'source', 'radius'] },
  { id: 'gap', label: 'Gap between cells', s: L => clamp01((L.gap?.width || 0) / 4), props: ['width'] },
  { id: 'edge', label: 'Cell edge', s: L => (L.edge?.opacity || 0) * clamp01((L.edge?.width || 0) / 1.2), props: ['opacity', 'width'] },
  { id: 'density', label: 'Density shown', s: L => {
      const D = L.density || {}, o = D.opacity ?? 1, thumb = L.thumb?.opacity || 0;
      const ring = (D.ring || 0) * clamp01((L.gap?.width || 0) / 1.5), fillD = L.fill?.source === 'density' ? (L.fill.opacity || 0) * (1 - thumb) : 0;
      const tint = Math.max(D.fill || 0, D.tone || 0) * (1 - thumb), light = (D.light || 0) * 1.6, edge = L.edge?.byDensity ? (L.edge.opacity || 0) : 0;
      return clamp01(o * Math.max(ring, fillD, tint, light, D.markers || 0, edge));
    }, props: ['ring', 'fill', 'tone', 'light', 'markers'] },
  { id: 'highlight', label: 'Highlight (on)', s: L => L.highlight?.opacity, props: ['opacity', 'glow', 'edge', 'dim'] },
  { id: 'thumb', label: 'Thumbnail', s: L => L.thumb?.opacity, props: ['opacity', 'inset', 'saturation'] },
  { id: 'pictures', label: 'Pictures in cell', s: L => L.pictures?.opacity, props: ['opacity'] },
  { id: 'familyLabel', label: 'Family names', s: (L, w, th, F) => (L.familyLabel?.opacity || 0) * (L.familyLabel?.useBaked && F ? bakedFamilies(F, w) : 1), props: ['opacity', 'size', 'readout'] },
  { id: 'regionLabel', label: 'Region names', s: L => L.regionLabel?.opacity, props: ['opacity', 'size', 'halo', 'plate', 'readout'] },
  { id: 'districtLabel', label: 'District names', s: L => L.districtLabel?.opacity, props: ['opacity', 'size'] },
  { id: 'cellLabel', label: 'Cell label', s: L => L.cellLabel?.opacity, props: ['opacity', 'content', 'minSize', 'readingSize', 'size'] },
  { id: 'cellTitles', label: 'Cell titles', s: L => L.cellTitles?.opacity, props: ['opacity', 'size'] },
  { id: 'clip', label: 'Clip mark', s: L => L.clip?.opacity, props: ['opacity', 'content'] },
  { id: 'playing', label: 'Playing', s: L => L.playing?.opacity, props: ['opacity'] },
  { id: 'cellTag', label: 'Count pill', s: L => L.cellTag?.opacity, props: ['opacity', 'size', 'coords'] },
];
/** the strongest baked family-name envelope at w (the renderer's rule) */
function bakedFamilies(F, w) {
  let m = 0; const sm = (a, b, x) => { const t = clamp01((x - a) / (b - a)); return t * t * (3 - 2 * t); };
  for (const f of F.man.families) { if (!f.label.z) continue; const w0 = SQ3 * 2 ** f.label.z[0], w1 = SQ3 * 2 ** f.label.z[1]; m = Math.max(m, Math.min(sm(w0, w0 * 1.19, w), 1 - sm(w1 / 1.19, w1, w))); }
  return m;
}
export const RUNGS = [['World', 0.9], ['Families', 2.2], ['Regions', 5.5], ['Cells', 24], ['Pictures', 300]];
const TICKS = [0.5, 1, 2, 4, 8, 16, 32, 64, 128, 256];
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const fmtW = w => (w < 10 ? w.toFixed(w < 2 ? 2 : 1) : Math.round(w)) + ' px';

export function createTimeline(el, tip, cb) {
  const LW = 132, ROWH = 15, HEAD = 22, TOP = 40, N = 150;
  let st = null, drag = null, geom = null;
  const svgNS = 'http://www.w3.org/2000/svg';

  function render(s) {
    st = s; const W = Math.max(480, el.clientWidth), PW = W - LW - 14, X = u => LW + u * PW;
    const blocks = s.themes.map((t, b) => ({ t, y0: TOP + b * (HEAD + ROWS.length * ROWH + 10) }));
    const H = TOP + blocks.length * (HEAD + ROWS.length * ROWH + 10) + 4;
    geom = { LW, PW, X, blocks, W, H };
    let o = `<svg xmlns="${svgNS}" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" class="tl">`;
    // axis: production rungs and px ticks
    o += `<text class="ax-t" x="4" y="13">Production rungs</text><text class="ax-t" x="4" y="31">Hexagon width</text>`;
    for (const [name, w] of RUNGS) { const x = X(toU(w)); o += `<line class="rung" x1="${x}" x2="${x}" y1="17" y2="${H}"/><text class="rung-t" x="${x + 3}" y="13">${name}</text>`; }
    for (const w of TICKS) { const x = X(toU(w)); o += `<line class="tick" x1="${x}" x2="${x}" y1="22" y2="26"/><text class="tick-t" x="${x}" y="35" text-anchor="middle">${w}</text>`; }
    // pins (flags along the top; each theme's own pins also in its block header)
    for (const p of s.pins) { const x = X(toU(p.w)); o += `<g class="pin" data-pin="${esc(p.id)}"><line x1="${x}" x2="${x}" y1="17" y2="${H}" style="stroke:${p.colour}"/><path d="M${x},17 l7,3.5 l-7,3.5 z" style="fill:${p.colour}"/><title>${esc(p.title)}</title></g>`; }
    for (const { t, y0 } of blocks) {
      const ac = t.accent || '#888';
      o += `<rect class="blk" x="0" y="${y0}" width="${W}" height="${HEAD + ROWS.length * ROWH}"/>`;
      o += `<text class="th-t" x="4" y="${y0 + 15}" style="fill:${ac}">${esc(t.name)}</text>`;
      // stops: vertical guides and draggable handles with names (staggered)
      const stops = Object.entries(t.stops || {}).map(([n, v]) => ({ n, w: typeof v === 'object' ? v.w : v, note: typeof v === 'object' ? v.note : '' })).sort((a, b) => a.w - b.w);
      let lastX = -99, lane = 0;
      for (const sp of stops) {
        const x = X(toU(sp.w)); lane = x - lastX < 46 ? (lane + 1) % 2 : 0; lastX = x;
        o += `<line class="stop" x1="${x}" x2="${x}" y1="${y0 + HEAD - 4}" y2="${y0 + HEAD + ROWS.length * ROWH}"/>`;
        o += `<g class="sh" data-th="${t.id}" data-stop="${sp.n}"><path d="M${x - 4},${y0 + HEAD - 9} h8 l-4,6 z" style="fill:${ac}"/><text x="${x + 5}" y="${y0 + 8 + lane * 8}" class="stop-t">${sp.n}</text><rect x="${x - 6}" y="${y0}" width="12" height="${HEAD}" class="hit"/><title>${esc(sp.n)} · ${fmtW(sp.w)}${sp.note ? ' · ' + esc(sp.note) : ''} (drag to move)</title></g>`;
      }
      // rows
      const samples = []; for (let j = 0; j <= N; j++) { const w = fromU(j / N); samples.push([j / N, resolve(t, w), w]); }
      ROWS.forEach((r, ri) => {
        const y = y0 + HEAD + ri * ROWH, base = y + ROWH - 2, hgt = ROWH - 4;
        o += `<text class="row-t" x="${LW - 8}" y="${y + ROWH - 4}" text-anchor="end">${r.label}</text>`;
        o += `<line class="row-l" x1="${LW}" x2="${LW + PW}" y1="${base + 0.5}" y2="${base + 0.5}"/>`;
        let d = `M${X(0)},${base}`;
        for (const [u, L, w] of samples) d += ` L${X(u).toFixed(1)},${(base - hgt * clamp01(r.s(L, w, t, s.F))).toFixed(1)}`;
        d += ` L${X(1)},${base} Z`;
        o += `<path class="band" d="${d}" style="fill:${ac}" data-th="${t.id}" data-row="${r.id}"/>`;
        // keyframe dots: every keyframed property of the layer; a swap (non-number) as a diamond
        const layer = t.layers?.[r.id]; if (!layer) return;
        const seen = new Set();
        for (const [prop, v] of Object.entries(layer)) {
          if (!isKF(v)) continue;
          for (const p of points(t, v)) {
            if (p.w < W_MIN || p.w > W_MAX) continue;
            const x = X(toU(p.w)), key = Math.round(x) + (typeof p.v === 'number' ? 'n' : 's'); if (seen.has(key)) continue; seen.add(key);
            const ref = refOf(p.at), swap = typeof p.v !== 'number';
            const title = `${r.label} · ${prop} = ${typeof p.v === 'number' ? +p.v.toFixed(2) : Array.isArray(p.v) ? p.v.join(' ') : p.v} at ${fmtW(p.w)}${ref ? ` (stop "${ref.name}"${ref.factor !== 1 ? ' x ' + ref.factor : ''}: dragging moves the stop)` : ' (drag to move)'}`;
            o += `<g class="kf" data-th="${t.id}" data-layer="${r.id}" data-prop="${prop}" data-i="${p.i}">${swap ? `<path d="M${x},${base - 6} l3.5,3.5 l-3.5,3.5 l-3.5,-3.5 z"/>` : `<circle cx="${x}" cy="${base - 2.5}" r="2.4"/>`}<rect class="hit" x="${x - 4}" y="${y}" width="8" height="${ROWH}"/><title>${esc(title)}</title></g>`;
          }
        }
      });
    }
    o += `<line id="tl-cursor" x1="0" x2="0" y1="17" y2="${H}"/><text id="tl-cursor-t" x="0" y="22"></text></svg>`;
    el.innerHTML = o; cursor(s.w);
  }
  function cursor(w) {
    if (!geom) return; const x = geom.X(toU(w)), c = el.querySelector('#tl-cursor'), t = el.querySelector('#tl-cursor-t');
    if (c) { c.setAttribute('x1', x); c.setAttribute('x2', x); } if (t) { t.setAttribute('x', Math.min(x + 4, geom.W - 50)); t.textContent = fmtW(w); }
  }
  const wAt = clientX => { const r = el.querySelector('svg').getBoundingClientRect(); return fromU(Math.max(0, Math.min(1, (clientX - r.left - geom.LW) / geom.PW))); };

  el.addEventListener('pointerdown', e => {
    if (!geom) return; const g = e.target.closest('.sh, .kf, .pin');
    if (g?.classList.contains('pin')) { cb.onPin(g.dataset.pin); return; }
    if (g?.classList.contains('sh')) drag = { kind: 'stop', th: g.dataset.th, stop: g.dataset.stop };
    else if (g?.classList.contains('kf')) drag = { kind: 'kf', th: g.dataset.th, layer: g.dataset.layer, prop: g.dataset.prop, i: +g.dataset.i };
    else { const r = el.querySelector('svg').getBoundingClientRect(); if (e.clientX - r.left < geom.LW) return; drag = { kind: 'seek' }; cb.onSeek(wAt(e.clientX)); }
    el.setPointerCapture(e.pointerId); e.preventDefault();
  });
  el.addEventListener('pointermove', e => {
    if (drag) { const w = wAt(e.clientX); if (drag.kind === 'seek') cb.onSeek(w); else if (drag.kind === 'stop') cb.onStop(drag.th, drag.stop, w); else cb.onKey(drag.th, drag.layer, drag.prop, drag.i, w); return; }
    hover(e);
  });
  el.addEventListener('pointerup', () => { drag = null; });
  el.addEventListener('pointerleave', () => { tip.hidden = true; });

  function hover(e) {
    const band = e.target.closest('.band'); if (!band || !st) { tip.hidden = true; return; }
    const t = st.themes.find(x => x.id === band.dataset.th), row = ROWS.find(r => r.id === band.dataset.row), layer = t?.layers?.[row.id];
    const w = wAt(e.clientX), L = resolve(t, w)[row.id] || {};
    const vals = row.props.filter(p => L[p] !== undefined).map(p => `${p} ${typeof L[p] === 'number' ? +L[p].toFixed(2) : Array.isArray(L[p]) ? L[p].join('/') : L[p]}`).join(' · ');
    tip.innerHTML = `<b>${esc(t.name)} · ${esc(row.label)}</b><br>${esc(layer?.rule || 'Not used by this theme.')}<br><span class="dim">At ${fmtW(w)}: ${esc(vals || 'off')}</span>`;
    const r = el.getBoundingClientRect(); tip.hidden = false;
    tip.style.left = Math.min(r.width - 340, Math.max(0, e.clientX - r.left + 12)) + 'px'; tip.style.top = (e.clientY - r.top + 14) + 'px';
  }
  return { render, cursor };
}
