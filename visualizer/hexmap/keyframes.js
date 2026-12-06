/** keyframes: zoom-driven values of the design system (themes/), the same rules as the design study
 *  (experiments/hexmap-design/keyframes.js), so a theme written there reads the same here.
 *
 *  Zoom is the hexagon's width on screen in CSS px (w). A property is a constant or a keyframe list [[at, value], ...]:
 *  `at` is a number (px), a named stop of the theme ('thumb') or a stop times a factor ('thumb*1.2'). Values interpolate
 *  linearly in log(w) between keyframes and hold flat outside them. Numbers and colours ('#rrggbb', '#rrggbbaa')
 *  interpolate; anything else (a string, a boolean, an array) is held until the next keyframe (a swap). */

export const isKF = v => Array.isArray(v) && v.length > 0 && Array.isArray(v[0]) && v[0].length >= 2 && (typeof v[0][0] === 'number' || typeof v[0][0] === 'string');
const REF = /^([A-Za-z_]\w*)(?:\s*\*\s*([0-9.]+))?$/;
/** the px value of a keyframe position */
export function atW(theme, at) {
  if (typeof at === 'number') return at;
  const m = REF.exec(at); if (!m) throw new Error(`bad keyframe position "${at}"`);
  const s = theme.stops?.[m[1]]; if (s === undefined) throw new Error(`theme ${theme.id}: no stop "${m[1]}"`);
  return (typeof s === 'object' ? s.w : s) * (m[2] ? +m[2] : 1);
}
const hex = s => { const h = s.slice(1); const n = h.length === 3 || h.length === 4 ? h.split('').map(c => parseInt(c + c, 16)) : h.match(/../g).map(c => parseInt(c, 16)); if (n.length === 3) n.push(255); return n; };
const isCol = v => typeof v === 'string' && v[0] === '#' && (v.length === 7 || v.length === 9 || v.length === 4);
const toHex = a => '#' + a.map(x => Math.round(Math.max(0, Math.min(255, x))).toString(16).padStart(2, '0')).join('');
export function lerp(a, b, t) {
  if (typeof a === 'number' && typeof b === 'number') return a + (b - a) * t;
  if (isCol(a) && isCol(b)) { const A = hex(a), B = hex(b); return toHex(A.map((x, i) => x + (B[i] - x) * t)); }
  return t < 1 ? a : b;
}
// resolved, sorted points per keyframe list (a theme object is never edited in place once built: themes/index.js copies)
const PTS = new WeakMap();
export function points(theme, kf) {
  let p = PTS.get(kf); if (p && p.theme === theme) return p.v;
  const v = kf.map((q, i) => ({ w: atW(theme, q[0]), lw: 0, v: q[1], i })).sort((a, b) => a.w - b.w || a.i - b.i);
  for (const q of v) q.lw = Math.log(q.w);
  PTS.set(kf, { theme, v }); return v;
}
/** a property's value at zoom w */
export function value(theme, v, w) {
  if (!isKF(v)) return v;
  const P = points(theme, v);
  if (w <= P[0].w) return P[0].v;
  const last = P[P.length - 1]; if (w >= last.w) return last.v;
  const lw = Math.log(w);
  for (let i = 0; i < P.length - 1; i++) {
    const a = P[i], b = P[i + 1];
    if (w >= a.w && w < b.w) { if (b.w === a.w) return b.v; return lerp(a.v, b.v, (lw - a.lw) / (b.lw - a.lw)); }
  }
  return last.v;
}
/** every layer of the theme resolved at w: { layerName: { prop: value } } (opacity defaults to 1) */
export function resolve(theme, w) {
  const out = {};
  for (const [name, L] of Object.entries(theme.layers || {})) {
    const o = {}; for (const [k, v] of Object.entries(L)) o[k] = (k === 'rule' || k === 'port') ? v : value(theme, v, w);
    if (o.opacity === undefined) o.opacity = 1;
    out[name] = o;
  }
  return out;
}

// ---- colour helpers ---------------------------------------------------------------------------------------------------
/** '#rrggbb[aa]' -> [r, g, b, a] 0..255 */
export const rgb = s => hex(s);
/** '#rrggbb' -> [r, g, b] 0..1 (shader uniforms) */
export const rgb1 = s => { const c = hex(s); return [c[0] / 255, c[1] / 255, c[2] / 255]; };
/** CSS colour with an alpha multiplier */
export const css = (s, a = 1) => { const [r, g, b, A] = hex(s); return `rgba(${r},${g},${b},${+((A / 255) * a).toFixed(3)})`; };
export const smooth = (a, b, x) => { const t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
/** a colour ramp [[pos 0..1, '#hex'], ...] at t, 0..255 rgb */
export function ramp(stops, t) {
  t = Math.max(0, Math.min(1, t));
  for (let i = 0; i < stops.length - 1; i++) {
    const [p0, c0] = stops[i], [p1, c1] = stops[i + 1];
    if (t <= p1) { const u = p1 > p0 ? (t - p0) / (p1 - p0) : 1, A = hex(c0), B = hex(c1); return [0, 1, 2].map(j => A[j] + (B[j] - A[j]) * u); }
  }
  return hex(stops[stops.length - 1][1]).slice(0, 3);
}
