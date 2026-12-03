/** keyframes: zoom-driven values, read by the renderer and the timeline alike (one source, so they cannot drift).
 *
 *  Zoom is the hexagon's width on screen in CSS px (w). A property is either a constant or a keyframe list
 *  [[at, value], ...]: `at` is a number (px), a named stop of the theme ('thumb'), or a stop times a factor
 *  ('thumb*1.2'). Values are interpolated linearly in log(w) between keyframes and held flat outside them.
 *  Numbers interpolate; colours ('#rrggbb' or '#rrggbbaa') interpolate per channel; anything else (a string, a
 *  boolean, an array) is held until the next keyframe (a swap). */

export const W_MIN = 0.5, W_MAX = 400, SQ3 = Math.sqrt(3);
const LMIN = Math.log(W_MIN), LMAX = Math.log(W_MAX);
/** w (px) to 0..1 along the log zoom axis, and back */
export const toU = w => (Math.log(w) - LMIN) / (LMAX - LMIN);
export const fromU = u => Math.exp(LMIN + u * (LMAX - LMIN));

export const isKF = v => Array.isArray(v) && v.length > 0 && Array.isArray(v[0]) && v[0].length >= 2 && (typeof v[0][0] === 'number' || typeof v[0][0] === 'string');

const REF = /^([A-Za-z_]\w*)(?:\s*\*\s*([0-9.]+))?$/;
/** the px value of a keyframe position */
export function atW(theme, at) {
  if (typeof at === 'number') return at;
  const m = REF.exec(at); if (!m) throw new Error(`bad keyframe position "${at}"`);
  const s = theme.stops?.[m[1]]; if (s === undefined) throw new Error(`theme ${theme.id}: no stop "${m[1]}"`);
  return (typeof s === 'object' ? s.w : s) * (m[2] ? +m[2] : 1);
}
/** the stop a keyframe position refers to, if any: { name, factor } */
export function refOf(at) { if (typeof at !== 'string') return null; const m = REF.exec(at); return m ? { name: m[1], factor: m[2] ? +m[2] : 1 } : null; }

const hex = s => { const h = s.slice(1); const n = h.length === 3 || h.length === 4 ? h.split('').map(c => parseInt(c + c, 16)) : h.match(/../g).map(c => parseInt(c, 16)); if (n.length === 3) n.push(255); return n; };
const isCol = v => typeof v === 'string' && v[0] === '#' && (v.length === 7 || v.length === 9 || v.length === 4);
const toHex = a => '#' + a.map(x => Math.round(Math.max(0, Math.min(255, x))).toString(16).padStart(2, '0')).join('');
export function lerp(a, b, t) {
  if (typeof a === 'number' && typeof b === 'number') return a + (b - a) * t;
  if (isCol(a) && isCol(b)) { const A = hex(a), B = hex(b); return toHex(A.map((x, i) => x + (B[i] - x) * t)); }
  return t < 1 ? a : b;
}
/** the sorted, resolved points of a keyframe list */
export function points(theme, kf) { return kf.map((p, i) => ({ w: atW(theme, p[0]), v: p[1], i, at: p[0] })).sort((a, b) => a.w - b.w || a.i - b.i); }
/** a property's value at zoom w */
export function value(theme, v, w) {
  if (!isKF(v)) return v;
  const P = points(theme, v);
  if (w <= P[0].w) return P[0].v;
  const last = P[P.length - 1]; if (w >= last.w) return last.v;
  for (let i = 0; i < P.length - 1; i++) {
    const a = P[i], b = P[i + 1];
    if (w >= a.w && w < b.w) { if (b.w === a.w) return b.v; return lerp(a.v, b.v, (Math.log(w) - Math.log(a.w)) / (Math.log(b.w) - Math.log(a.w))); }
  }
  return last.v;
}
/** every layer of the theme resolved at w: { layerName: { prop: value } }; a layer missing from the theme is off */
export function resolve(theme, w) {
  const out = {};
  for (const [name, L] of Object.entries(theme.layers || {})) {
    const o = {}; for (const [k, v] of Object.entries(L)) o[k] = (k === 'rule' || k === 'port' || k === 'why') ? v : value(theme, v, w);
    if (o.opacity === undefined) o.opacity = 1;
    out[name] = o;
  }
  return out;
}

/** colour helpers for the renderer */
export const rgb = s => hex(s);
export const css = (s, a = 1) => { const [r, g, b, A] = hex(s); return `rgba(${r},${g},${b},${(A / 255) * a})`; };
export const mixRGB = (A, B, t) => [A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t, A[2] + (B[2] - A[2]) * t];
/** a colour ramp [[pos 0..1, '#hex'], ...] at t */
export function ramp(stops, t) {
  t = Math.max(0, Math.min(1, t));
  for (let i = 0; i < stops.length - 1; i++) {
    const [p0, c0] = stops[i], [p1, c1] = stops[i + 1];
    if (t <= p1) { const u = p1 > p0 ? (t - p0) / (p1 - p0) : 1; return mixRGB(hex(c0), hex(c1), u); }
  }
  return hex(stops[stops.length - 1][1]).slice(0, 3);
}
export const smooth = (a, b, x) => { const t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t); };

/** a short plain-language description of a keyframed property, for the timeline's hover */
export function describe(theme, v, unit = '') {
  if (!isKF(v)) return typeof v === 'number' ? `${+v.toFixed(2)}${unit} at every zoom` : `${v} at every zoom`;
  const P = points(theme, v), f = x => (typeof x === 'number' ? `${+x.toFixed(2)}${unit}` : String(x));
  return P.map(p => `${f(p.v)} at ${+p.w.toFixed(p.w < 10 ? 2 : 0)} px${typeof p.at === 'string' ? ` (${p.at})` : ''}`).join(', then ');
}
