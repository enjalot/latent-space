/** encodings: how a cell's counts per group become what is drawn. Each encoding is a small object:
 *
 *    { id, name, kinds (scenario kinds it is for), params: { name: { label, options: [[value, label]], value } },
 *      carries: { channel: 'what it carries' }, sacrifices, note,
 *      colour(i, S, E) -> [r, g, b]      the cell's flat colour (E: the environment below)
 *      groupColour(g, S, E) -> [r, g, b] a group's colour (legend, isolation, readout, glyphs)
 *      legend: 'list' | 'grid' | 'wheel' | 'ramp',  overlay?(ctx, frame, S, E) }
 *
 *  E = { mode, pal (group colours, 0..255 rgb), P (params), iso (Set of groups or null), neutral(i), dim(i), cw (density
 *  0..1 per cell), w (zoom) }. Write a new one in a few dozen lines: start from `dominant` below, add it to ENCODINGS. */
import { lch, toLch, rgbToOklab, oklabToRgb, hexToRgb } from './colour.js';
import { smooth } from './base/keyframes.js';

// ---- the scenario, prepared per cell ------------------------------------------------------------------------------------
/** S: n, G, cnt (n x G, Float32), rest, sum (in groups), tot, dom (-1: none), share (dominant / in groups),
 *  cover (in groups / everything), stats. `bins` (overlay scenarios): the period columns kept by the filter. */
export function prepare(F, sc, raw, bins = null) {
  const n = F.n, G = sc.groups.length, cnt = new Float32Array(n * G), rest = new Float32Array(n);
  if (sc.kind === 'overlay') {
    const B = sc.bins.length;
    for (let i = 0; i < n; i++) for (let g = 0; g < G; g++) { let s = 0; for (let b = 0; b < B; b++) if (!bins || bins[b]) s += raw.counts[(i * G + g) * B + b]; cnt[i * G + g] = s; }
    // what the filter leaves out is the cell's "rest": cells outside the range drop to the ground
    for (let i = 0; i < n; i++) { let all = 0; for (let k = 0; k < G * B; k++) all += raw.counts[i * G * B + k]; let s = 0; for (let g = 0; g < G; g++) s += cnt[i * G + g]; rest[i] = all - s; }
  } else { cnt.set(raw.counts); rest.set(raw.rest); }
  const sum = new Float32Array(n), tot = new Float32Array(n), dom = new Int16Array(n), share = new Float32Array(n), cover = new Float32Array(n), ng = new Uint8Array(n);
  const gtot = new Float64Array(G);
  for (let i = 0; i < n; i++) {
    let s = 0, b = -1, bv = 0, k = 0;
    for (let g = 0; g < G; g++) { const v = cnt[i * G + g]; s += v; gtot[g] += v; if (v > 0) k++; if (v > bv) { bv = v; b = g; } }
    sum[i] = s; tot[i] = s + rest[i]; dom[i] = b; share[i] = s > 0 ? bv / s : 0; cover[i] = tot[i] > 0 ? s / tot[i] : 0; ng[i] = k;
  }
  const S = { n, G, cnt, rest, sum, tot, dom, share, cover, ng, gtot, sc };
  S.stats = summary(S);
  return S;
}

function summary(S) {
  const { n, G, ng, share, gtot, cover } = S; let empty = 0, pure = 0, mixed = 0, weak = 0, thin = 0;
  for (let i = 0; i < n; i++) { if (ng[i] === 0) empty++; else if (ng[i] === 1) pure++; else mixed++; if (ng[i] > 1 && share[i] < 0.5) weak++; if (ng[i] && cover[i] < 0.05) thin++; }
  const sizes = Array.from(gtot), all = sizes.reduce((a, b) => a + b, 0), nz = sizes.filter(v => v > 0);
  const med = (() => { const v = Array.from(ng).filter(x => x > 0).sort((a, b) => a - b); return v.length ? v[v.length >> 1] : 0; })();
  return { n, G, empty, pure, mixed, weak, thin, medGroups: med, skew: nz.length ? Math.max(...nz) / Math.min(...nz) : 0,
    largest: all ? Math.max(...sizes) / all : 0, smallest: all && nz.length ? Math.min(...nz) / all : 0, total: all, sizes };
}

// ---- shared colour rules ---------------------------------------------------------------------------------------------------
/** Lightness for density (bivariate and the lightness option): Deep field sparse = dim, dense = bright; Atlas sparse =
 *  pale (near the land), dense = deep. Hue and chroma are kept (chroma clipped to the gamut at that lightness). */
export const densityL = (mode, cw) => (mode === 'light' ? 0.92 - 0.46 * cw : 0.36 + 0.52 * cw);
export const withL = (c, L, cmul = 1) => { const [, C, h] = toLch(c); return lch(L, C * cmul, h); };
export const withC = (c, cmul) => { const [L, C, h] = toLch(c); return lch(L, C * cmul, h); };
export const mix = (a, b, t) => { const A = rgbToOklab(a), B = rgbToOklab(b); return oklabToRgb([A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t, A[2] + (B[2] - A[2]) * t]); };
/** how strongly a cell shows its groups at all: production's rule for "Light the additions" (lit by smoothstep of 2%
 *  to 20% of the cell; any arrival at least 0.55). Cells whose items are all in the groups get 1. */
/** the tweak panel's numbers (copied as JSON with the encodings) */
export const TW = { floor: 0.55, litLo: 0.02, litHi: 0.2, chromaFloor: 0.25, purLo: 0.35, purHi: 0.9, ring: 0.11, patternPx: 9, outline: 2, glyphFrom: 26, ditherTo: 14 };
export const TW_SPEC = [
  ['floor', 'Any arrival lights to', 0, 1, 0.01], ['litLo', 'Lit from (share)', 0, 0.2, 0.005], ['litHi', 'Fully lit at (share)', 0.05, 0.6, 0.01],
  ['chromaFloor', 'Chroma of a mixed cell', 0, 1, 0.01], ['purLo', 'Mixed below (purity)', 0.1, 0.8, 0.01], ['purHi', 'Pure from (purity)', 0.5, 1, 0.01],
  ['ring', 'Ring width (of radius)', 0.04, 0.3, 0.01], ['patternPx', 'Pattern spacing px', 5, 20, 0.5], ['outline', 'Set outline px', 0.5, 5, 0.1],
  ['glyphFrom', 'Glyphs from (hex px)', 10, 80, 1], ['ditherTo', 'Dither up to (hex px)', 4, 40, 1]];
/** a cross-fade over a zoom range ending at `stop` (log scale), so nothing pops: 0 below stop / f, 1 from stop */
export const fade = (w, stop, f = 1.25) => smooth(Math.log(stop / f), Math.log(stop), Math.log(Math.max(1e-6, w)));
export const strength = c => (c <= 0 ? 0 : Math.max(TW.floor, smooth(TW.litLo, TW.litHi, c)));
/** purity of the dominant group as a 0..1 certainty: 0 when the top group holds under 35% of the cell, 1 from 90% */
export const purityT = s => smooth(TW.purLo, TW.purHi, s);

/** the isolation every encoding shares: a legend entry (or a brushed range) is hovered or locked; cells show their
 *  share of those groups in the encoding's own colour for them, everything else drops to the quiet ground */
export function isolated(i, S, E, groupColour) {
  const { G, cnt, tot } = S; let s = 0, b = -1, bv = 0;
  for (const g of E.iso) { const v = cnt[i * G + g]; s += v; if (v > bv) { bv = v; b = g; } }
  if (b < 0) return E.dim(i);
  return mix(E.dim(i), groupColour(b, S, E), strength(tot[i] ? s / tot[i] : 0));
}

// ---- the encodings ------------------------------------------------------------------------------------------------------
const DENSITY = { label: 'Density', options: [['off', 'not in the fill'], ['lightness', 'lightness'], ['suppress', 'suppress sparse'], ['edge', 'frame brightness']], value: 'off' };
const SHARE = { label: 'Mixed cells', options: [['chroma', 'greyer when mixed'], ['none', 'full colour']], value: 'chroma' };

export const dominant = {
  id: 'dominant', name: 'Dominant group as hue', kinds: ['unordered', 'ordered', 'cyclic', 'overlay'],
  params: { palette: { label: 'Palette', options: 'categorical', value: 'optimised' }, share: SHARE, density: DENSITY },
  carries: { hue: 'which group holds most of the cell', chroma: 'how pure the cell is (greyer = mixed)', fill: 'cells with none of the groups: the quiet ground' },
  sacrifices: 'Every minority group in a cell is invisible; a cell that is 40/35/25 looks like one that is 100/0/0 except for a little grey.',
  note: 'The default of every categorical map. Reads well when cells are mostly pure (the added collections, fields of study at the scale of a region); misleads where cells are mixed, because the eye reads the territory of a colour as all of that group.',
  legend: 'list',
  groupColour: (g, S, E) => E.pal[g],
  colour(i, S, E) {
    if (S.dom[i] < 0) return E.neutral(i);
    let c = E.pal[S.dom[i]];
    if (E.P.share === 'chroma') c = withC(c, TW.chromaFloor + (1 - TW.chromaFloor) * purityT(S.share[i]));
    if (E.P.density === 'lightness') c = withL(c, densityL(E.mode, E.cw[i]));
    else if (E.P.density === 'suppress') { const u = Math.min(1, 0.25 + E.cw[i]); c = mix(E.neutral(i), c, u); }
    return mix(E.neutral(i), c, strength(S.cover[i]));
  },
};

export const bivariate = {
  id: 'bivariate', name: 'Bivariate: hue = group, lightness = density', kinds: ['unordered', 'ordered', 'cyclic', 'overlay'],
  params: { palette: { label: 'Palette', options: 'categorical', value: 'optimised' }, steps: { label: 'Lightness', options: [['5', 'five steps'], ['cont', 'continuous']], value: '5' } },
  carries: { hue: 'the dominant group', lightness: 'items per cell (the shared density scale), in five steps', chroma: 'nothing (as much as the lightness allows)' },
  sacrifices: 'Purity. And hue loses distinctness at both ends of the lightness range: dark cells of any hue look alike on Deep field, pale ones on Atlas. With ten groups x five steps the legend has fifty cells and nobody reads it; the realistic use is "which group, and is it dense" at a glance.',
  note: 'The classic bivariate map (hue for a category, lightness for a quantity: Bertin\'s value and colour variables together). Works when there are few groups (4 to 6) and the density steps are few; breaks past eight groups because hue differences shrink as lightness moves away from the middle.',
  legend: 'grid',
  groupColour: (g, S, E) => E.pal[g],
  colour(i, S, E) {
    if (S.dom[i] < 0) return E.neutral(i);
    const cw = E.P.steps === 'cont' ? E.cw[i] : Math.min(4, Math.floor(E.cw[i] * 5)) / 4;
    return mix(E.neutral(i), withL(E.pal[S.dom[i]], densityL(E.mode, cw)), strength(S.cover[i]));
  },
};

/** Value-suppressing palette (Correll, Moritz and Heer 2018): as certainty falls, the palette collapses: colours of
 *  neighbouring values merge and lose chroma, so an uncertain cell cannot be read more precisely than it deserves. Here
 *  the certainty is the cell's purity times its density; ordered groups merge month -> quarter -> all (a tree, as in
 *  the paper's arc legend), unordered ones fade straight to the ground. */
export const vsup = {
  id: 'vsup', name: 'Value-suppressing (VSUP)', kinds: ['unordered', 'ordered', 'cyclic', 'overlay'],
  params: { palette: { label: 'Palette', options: 'auto', value: 'auto' }, by: { label: 'Certainty', options: [['both', 'purity x density'], ['purity', 'purity only'], ['density', 'density only']], value: 'both' } },
  carries: { hue: 'the group, only as precisely as the cell supports', chroma: 'certainty: pure and dense cells are saturated', lightness: 'certainty too (uncertain cells sink toward the ground)' },
  sacrifices: 'Exact group in mixed or sparse cells, on purpose. The map looks emptier: a thin sprinkle of a group is hidden, which is right for "where is it" and wrong for "where did anything arrive".',
  note: 'The answer to "density and hue fight for the fill": instead of giving density its own channel, let low density (and mixing) reduce what the colour claims. Three tiers: certain (full colour of the group), middle (the colour of its branch: the quarter for months, a muted version for unordered groups), low (the ground).',
  legend: 'arc',
  groupColour: (g, S, E) => E.pal[g],
  certainty(i, S, E) { const p = purityT(S.share[i]), d = smooth(0.1, 0.65, E.cw[i]); return E.P.by === 'purity' ? p : E.P.by === 'density' ? d : Math.min(p, d) ** 0.85; },
  colour(i, S, E) {
    if (S.dom[i] < 0) return E.neutral(i);
    const u = vsup.certainty(i, S, E), g = S.dom[i], G = S.G, ordered = S.sc.kind !== 'unordered';
    let c;
    if (u > 0.66) c = E.pal[g];
    else if (u > 0.33) {
      if (ordered) { const q = Math.floor(g * 4 / G), lo = Math.round(q * G / 4), hi = Math.round((q + 1) * G / 4); let A = [0, 0, 0]; for (let k = lo; k < hi; k++) { const o = rgbToOklab(E.pal[k]); A = A.map((v, j) => v + o[j] / (hi - lo)); } c = withC(oklabToRgb(A), 0.75); }
      else c = withC(E.pal[g], 0.45);
      c = mix(E.neutral(i), c, 0.8);
    } else c = mix(E.neutral(i), withC(E.pal[g], 0.2), 0.3);
    return mix(E.neutral(i), c, strength(S.cover[i]));
  },
};

/** Ordered groups (months, periods): the cell's dominant step, or its mean position on the ordered scale (circular mean
 *  for a cycle) with the spread as chroma. */
export const months = {
  id: 'months', name: 'Ordered palette (months, periods)', kinds: ['ordered', 'cyclic'],
  params: { palette: { label: 'Palette', options: 'ordered', value: 'stepped' }, stat: { label: 'Cell shows', options: [['dominant', 'its largest month'], ['mean', 'its mean time']], value: 'dominant' }, density: DENSITY },
  carries: { hue: 'when (the dominant month, or the mean time of the cell)', chroma: 'with "mean time": how spread the cell is in time (grey = spread over many months)', fill: 'cells with nothing added: the quiet ground' },
  sacrifices: 'With the dominant month: minority months. With the mean: a cell with half January and half July shows April, a month it may not hold; the grey for spread is the only warning.',
  note: 'Twelve ordered classes are past what hue alone separates on small marks (see the evidence below); each palette chooses what to keep: order (sequential), the cycle (wheel), neighbour separation (stepped), or a two-level reading (quarters).',
  legend: 'wheel',
  groupColour: (g, S, E) => E.pal[g],
  colour(i, S, E) {
    if (S.dom[i] < 0) return E.neutral(i);
    let c;
    if (E.P.stat === 'mean') {
      const G = S.G, cyc = S.sc.kind === 'cyclic'; let a = 0, b = 0, m = 0, s = 0;
      for (let g = 0; g < G; g++) { const v = S.cnt[i * G + g]; if (!v) continue; s += v; m += v * g; const t = 2 * Math.PI * g / G; a += v * Math.cos(t); b += v * Math.sin(t); }
      let pos, spread;
      if (cyc) { pos = ((Math.atan2(b, a) / (2 * Math.PI)) * G + G) % G; spread = 1 - Math.hypot(a, b) / s; }
      else { pos = m / s; let vv = 0; for (let g = 0; g < G; g++) vv += S.cnt[i * G + g] * (g - pos) ** 2; spread = Math.min(1, Math.sqrt(vv / s) / (G / 4)); }
      const g0 = Math.floor(pos) % G, g1 = cyc ? (g0 + 1) % G : Math.min(G - 1, g0 + 1), t = pos - Math.floor(pos);
      c = mix(E.pal[g0], E.pal[g1], t);
      c = withC(c, 1 - 0.85 * smooth(0.15, 0.7, spread));
    } else { c = E.pal[S.dom[i]]; }
    if (E.P.density === 'lightness') c = withL(c, densityL(E.mode, E.cw[i]));
    else if (E.P.density === 'suppress') c = mix(E.neutral(i), c, Math.min(1, 0.25 + E.cw[i]));
    return mix(E.neutral(i), c, strength(S.cover[i]));
  },
};

/** One subset against the rest: production's highlight, the baseline. Group 0 (or the isolated groups) lit in the
 *  mode's accent by its share of the cell; everything else dimmed. */
export const highlight = {
  id: 'highlight', name: 'Highlight (one subset, the baseline)', kinds: ['subset', 'unordered', 'ordered', 'cyclic', 'overlay'],
  params: { lit: { label: 'Lit group', options: 'groups', value: '0' }, density: { label: 'Density', options: [['off', 'not in the fill'], ['lightness', 'lightness of the lit colour']], value: 'off' } },
  carries: { 'accent colour': 'how much of the cell is in the subset (production rule: lit by 2% to 20%, any at all 0.55)', fill: 'everything else: the dimmed ground' },
  sacrifices: 'Everything but one group. Nothing is lost for the question "where is this subset".',
  note: 'Production\'s "Light the additions" and facet filter, unchanged: one hue, one question. The strongest encoding on this page by any measure; the others are judged against it.',
  legend: 'list',
  groupColour: (g, S, E) => E.accent,
  colour(i, S, E) {
    const g = +E.P.lit, s = S.tot[i] ? S.cnt[i * S.G + g] / S.tot[i] : 0;
    let lit = E.accent; if (E.P.density === 'lightness') lit = withL(lit, densityL(E.mode, E.cw[i]));
    return mix(E.dim(i), lit, strength(s));
  },
};


// ---- composition inside a cell, and what replaces it when cells are small ------------------------------------------------
const NB = [[1, 0], [0, 1], [-1, 1], [-1, 0], [0, -1], [1, -1]];
/** the groups of cell i as [[g, share], ...] in group order; `of` = 'cell' (shares of everything, the rest left as
 *  ground) or 'groups' (shares of the groups only) */
function parts(i, S, of) { const G = S.G, d = of === 'cell' ? S.tot[i] : S.sum[i], out = []; if (!d) return out; for (let g = 0; g < G; g++) { const v = S.cnt[i * G + g]; if (v > 0) out.push([g, v / d]); } return out; }
const rgbS = c => `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})`;

export const composition = {
  id: 'composition', name: 'Composition inside the cell', kinds: ['unordered', 'ordered', 'cyclic', 'overlay', 'subset'],
  params: { palette: { label: 'Palette', options: 'any', value: 'auto' }, glyph: { label: 'Glyph', options: [['wedges', 'wedges (a pie)'], ['bands', 'bands across'], ['bar', 'a small stacked bar'], ['pips', 'pips, one per group'], ['ring', 'a ring of arcs']], value: 'wedges' },
    of: { label: 'Shares of', options: [['groups', 'the groups only'], ['cell', 'the whole cell (rest left as ground)']], value: 'groups' } },
  carries: { 'glyph areas': 'every group\'s share of the cell (from the "Glyphs from" zoom)', hue: 'which group (each slice in its own colour)', fill: 'below that zoom: the dominant group, as in "Dominant group as hue"' },
  sacrifices: 'Needs room: a pie in a 20 px hexagon is a speck, and twelve slices are unreadable at any size beyond "many". Angles are read less exactly than lengths (the bar is better for comparing; the pie better for "about half").',
  note: 'Shows mixing instead of hiding it, at the zoom where there is room. Below that the cell falls back to its dominant group, so the map works at every zoom.',
  legend: 'list', quietFrom: () => TW.glyphFrom, ownsQuiet: true,
  groupColour: (g, S, E) => E.pal[g],
  colour: (i, S, E) => dominant.colour(i, S, { ...E, P: { ...E.P, share: 'chroma', density: 'off' } }),
  overlay(g, f, S, E) {
    const ga = fade(f.w, TW.glyphFrom); if (ga < 0.01) return;
    g.globalAlpha = ga; const R = f.Ri * 0.86, P = E.P;
    for (const i of f.vis) {
      const ps = parts(i, S, P.of); if (!ps.length) continue;
      const x = f.sx(E.F.x[i]), y = f.sy(E.F.y[i]);
      if (P.glyph === 'wedges') { let a = -Math.PI / 2; for (const [k, s] of ps) { g.fillStyle = rgbS(E.pal[k]); g.beginPath(); g.moveTo(x, y); g.arc(x, y, R * 0.8, a, a + s * 2 * Math.PI); g.closePath(); g.fill(); a += s * 2 * Math.PI; } }
      else if (P.glyph === 'bands') { g.save(); g.beginPath(); f.tilePath(g, x, y, f.Ri * 0.94, f.rad); g.clip(); let x0 = x - f.Ri * 0.87; const span = f.Ri * 1.74; for (const [k, s] of ps) { g.fillStyle = rgbS(E.pal[k]); g.fillRect(x0, y - f.Ri, span * s + 0.5, 2 * f.Ri); x0 += span * s; } g.restore(); }
      else if (P.glyph === 'bar') { const bw = f.Ri * 1.2, bh = Math.max(4, f.Ri * 0.18), by = y + f.Ri * 0.3; g.fillStyle = E.mode === 'light' ? '#ffffff' : '#03080c'; g.fillRect(x - bw / 2 - 1.5, by - 1.5, bw + 3, bh + 3); let x0 = x - bw / 2; for (const [k, s] of ps) { g.fillStyle = rgbS(E.pal[k]); g.fillRect(x0, by, bw * s + 0.3, bh); x0 += bw * s; } }
      else if (P.glyph === 'pips') { const r = Math.max(2, Math.min(6, f.Ri * 0.1)), n = ps.length, cols = Math.min(n, 6), step = r * 2.7; ps.forEach(([k], j) => { const cx = x + ((j % cols) - (cols - 1) / 2) * step, cy = y + Math.floor(j / cols) * step; g.fillStyle = E.mode === 'light' ? '#ffffff' : '#03080c'; g.beginPath(); g.arc(cx, cy, r + 1.3, 0, 7); g.fill(); g.fillStyle = rgbS(E.pal[k]); g.beginPath(); g.arc(cx, cy, r, 0, 7); g.fill(); }); }
      else if (P.glyph === 'ring') { const lw = Math.max(2.5, f.Ri * 0.16); g.lineWidth = lw; let a = -Math.PI / 2; for (const [k, s] of ps) { g.strokeStyle = rgbS(E.pal[k]); g.beginPath(); g.arc(x, y, f.Ri * 0.78 - lw / 2, a, a + s * 2 * Math.PI - 0.03); g.stroke(); a += s * 2 * Math.PI; } }
    }
    g.globalAlpha = 1;
  },
};

/** Mixed cells drawn by sampling. Every cell shows ONE group, chosen by a threshold that is fixed to the cell's place on
 *  the lattice (an R2 low-discrepancy sequence over q, r, which spreads like blue noise), against the cumulative shares
 *  of the cell and its six neighbours. Over an area the colours appear in proportion to the mix, so a region that is
 *  30% March reads as 30% March from a distance. Anchored to the lattice: zooming cannot make it crawl. */
export const dither = {
  id: 'dither', name: 'Mix by sampling (map-anchored dither)', kinds: ['unordered', 'ordered', 'cyclic', 'overlay', 'subset'],
  params: { palette: { label: 'Palette', options: 'any', value: 'auto' }, pool: { label: 'Sample from', options: [['neighbours', 'the cell and its six neighbours'], ['cell', 'the cell alone']], value: 'neighbours' } },
  carries: { 'hue frequency': 'each group\'s share of the area, read at a distance as a texture', hue: 'one group per cell, sampled', fill: 'above "Dither up to": the cell\'s own dominant group (so a close look is never a lie)' },
  sacrifices: 'Any single small cell: its colour is a sample, not its content. The map looks grainy (on purpose); a reader who points at one cell must use the readout.',
  note: 'Halftoning applied to categories. Dense mixtures become visible (a sprinkled month shows as a sprinkle) where "dominant" hides them entirely. Fixed thresholds on the lattice, not random per frame, so it never flickers or crawls.',
  legend: 'list', nearFrom: () => TW.ditherTo,
  groupColour: (g, S, E) => E.pal[g],
  near: (i, S, E) => dominant.colour(i, S, { ...E, P: { ...E.P, share: 'none', density: 'off' } }),
  colour(i, S, E) {
    const F = E.F, G = S.G, acc = new Float32Array(G + 1); let tot = 0;
    const add = (j, wt) => { for (let g = 0; g < G; g++) acc[g] += wt * S.cnt[j * G + g] / Math.max(1, S.tot[j]); acc[G] += wt * S.rest[j] / Math.max(1, S.tot[j]); tot += wt; };
    add(i, 1);
    if (E.P.pool === 'neighbours') for (const [dq, dr] of NB) { const j = F.at.get((F.q[i] + dq) * 65536 + F.r[i] + dr); if (j !== undefined) add(j, 0.6); }
    const q = F.q[i] + 32768, r = F.r[i] + 32768, t = ((q * 0.7548776662466927 + r * 0.5698402909980532) % 1 + 1) % 1;
    let c = 0, pick = G;
    for (let g = 0; g <= G; g++) { c += acc[g] / tot; if (t < c) { pick = g; break; } }
    return pick === G ? E.neutral(i) : E.pal[pick];
  },
};

/** Texture as a second channel: every group also has a pattern (stripes at four angles, dots, cross-hatch, grid,
 *  waves), as team markings in strategy games survive colour-blindness. Patterns are anchored in map units, their
 *  spacing a power of two cross-faded between levels (as the first study's dashes), so they scale with the map and
 *  never slide. */
const PATTERNS = ['none', 'diag', 'dots', 'anti', 'horiz', 'cross', 'vert', 'grid', 'ring', 'big', 'tri', 'dash'];
const tileCache = new Map();
function patternTile(kind, ink) {
  const key = kind + ink; if (tileCache.has(key)) return tileCache.get(key);
  const S = 32, cv = document.createElement('canvas'); cv.width = cv.height = S; const c = cv.getContext('2d'); c.strokeStyle = ink; c.fillStyle = ink; c.lineWidth = 3.2; c.lineCap = 'square';
  const line = (x0, y0, x1, y1) => { c.beginPath(); c.moveTo(x0, y0); c.lineTo(x1, y1); c.stroke(); };
  if (kind === 'diag') for (let k = -1; k <= 1; k++) line(k * S, S, k * S + S, 0);
  if (kind === 'anti') for (let k = -1; k <= 1; k++) line(k * S, 0, k * S + S, S);
  if (kind === 'horiz') line(0, S / 2, S, S / 2);
  if (kind === 'vert') line(S / 2, 0, S / 2, S);
  if (kind === 'cross') { for (let k = -1; k <= 1; k++) { line(k * S, S, k * S + S, 0); line(k * S, 0, k * S + S, S); } }
  if (kind === 'grid') { line(0, S / 2, S, S / 2); line(S / 2, 0, S / 2, S); }
  if (kind === 'dots') { c.beginPath(); c.arc(S / 2, S / 2, 5, 0, 7); c.fill(); }
  if (kind === 'big') { c.beginPath(); c.arc(S / 2, S / 2, 9, 0, 7); c.fill(); }
  if (kind === 'ring') { c.lineWidth = 2.5; c.beginPath(); c.arc(S / 2, S / 2, 8, 0, 7); c.stroke(); }
  if (kind === 'tri') { c.beginPath(); c.moveTo(S / 2, 7); c.lineTo(S - 8, S - 8); c.lineTo(8, S - 8); c.closePath(); c.fill(); }
  if (kind === 'dash') { line(5, S / 2, S / 2 - 2, S / 2); }
  tileCache.set(key, cv); return cv;
}
export const texture = {
  id: 'texture', name: 'Texture as a second channel', kinds: ['unordered', 'ordered', 'cyclic', 'overlay'],
  params: { palette: { label: 'Palette', options: 'any', value: 'auto' }, mode: { label: 'Fill', options: [['redundant', 'hue + pattern (redundant)'], ['pattern', 'pattern only, grey fill']], value: 'redundant' } },
  carries: { hue: 'the dominant group (unless "pattern only")', pattern: 'the dominant group again, readable without colour (from 6 px hexagons)', fill: 'cells with none: the ground' },
  sacrifices: 'Calm: patterns are busy, and at small sizes they turn into a grey shimmer of the fill (so they fade out below 6 px). Twelve patterns are as hard to learn as twelve hues; the gain is that two confusable hues no longer share a pattern.',
  note: 'Redundant coding for colour-vision deficiency and for print. Patterns fade in with zoom and are anchored to the map. Hover the legend: the pattern is in the swatch too.',
  legend: 'list', patterns: PATTERNS,
  groupColour: (g, S, E) => (E.P.mode === 'pattern' ? E.neutral(0) : E.pal[g]),
  colour(i, S, E) {
    if (S.dom[i] < 0) return E.neutral(i);
    const base = E.P.mode === 'pattern' ? withC(E.neutral(i), 0) : withC(E.pal[S.dom[i]], TW.chromaFloor + (1 - TW.chromaFloor) * purityT(S.share[i]));
    return mix(E.neutral(i), base, strength(S.cover[i]));
  },
  overlay(g, f, S, E) {
    const a0 = smooth(5, 9, f.w); if (a0 < 0.02) return;
    const F = E.F, ink = E.mode === 'light' ? 'rgba(40,36,30,0.62)' : 'rgba(0,0,0,0.6)', inkHi = 'rgba(255,255,255,0.55)';
    // spacing: the power of two in map units nearest TW.patternPx on screen, cross-faded with the next
    const k = f.k, l2 = Math.log2(TW.patternPx / k), n0 = Math.floor(l2), t = l2 - n0;
    const by = new Map(); for (const i of f.vis) { const d = S.dom[i]; if (d < 0) continue; if (!by.has(d)) by.set(d, []); by.get(d).push(i); }
    for (const [d, cells] of by) {
      const kind = PATTERNS[d % PATTERNS.length]; if (kind === 'none') continue;
      const L = toLch(E.pal[d])[0], useInk = E.P.mode === 'pattern' ? ink : (L > 0.62 ? ink : inkHi);
      g.save(); g.beginPath(); for (const i of cells) f.tilePath(g, f.sx(F.x[i]), f.sy(F.y[i]), f.Ri, f.rad); g.clip();
      for (const [lev, wt] of [[n0, 1 - t], [n0 + 1, t]]) {
        if (wt < 0.03) continue; const unit = 2 ** lev * k, sc = unit / 32, p = g.createPattern(patternTile(kind, useInk), 'repeat');
        p.setTransform(new DOMMatrix([sc, 0, 0, sc, f.sx(0), f.sy(0)])); g.globalAlpha = a0 * wt; g.fillStyle = p; g.fillRect(0, 0, f.W, f.H);
      }
      g.restore();
    }
    g.globalAlpha = 1;
  },
};

/** Set outlines and direct labels: each group's territory (the cells it dominates, or holds at least 10% of) is
 *  outlined in its colour, with its name written on its largest piece, so nobody has to look up a legend. In the manner
 *  of Bubble Sets, but on the lattice: the outline follows cell edges (no smoothing, so it never claims a cell it does
 *  not contain). */
export const outline = {
  id: 'outline', name: 'Set outlines and names on the map', kinds: ['unordered', 'ordered', 'cyclic', 'overlay', 'subset'],
  params: { palette: { label: 'Palette', options: 'any', value: 'auto' }, member: { label: 'A cell belongs if', options: [['dom', 'the group is its largest'], ['any', 'it holds 10% or more of it']], value: 'dom' }, fill: { label: 'Fill', options: [['quiet', 'the ground (density)'], ['tint', 'a light tint of the group']], value: 'tint' } },
  carries: { 'outline colour': 'the group\'s territory', 'name on the map': 'which group, without a legend', fill: 'density (the ground) or a pale tint' },
  sacrifices: 'Sprinkles: a group present as single scattered cells gets a ring around each and no name. With "10% or more", territories overlap and outlines cross; past four or five groups at once it is a tangle, so isolate one from the legend.',
  note: 'For "where is each group" rather than "what is in this cell". Labels go on the largest connected pieces (twelve cells or more, at most six names, never overlapping each other).',
  legend: 'list', ownsQuiet: true,
  groupColour: (g, S, E) => E.pal[g],
  member(i, g, S, E) { return E.P.member === 'any' ? (S.tot[i] > 0 && S.cnt[i * S.G + g] / S.tot[i] >= 0.1) : S.dom[i] === g && S.cover[i] >= 0.1; },
  colour(i, S, E) { if (E.P.fill === 'quiet' || S.dom[i] < 0 || S.cover[i] < 0.1) return E.neutral(i); return mix(E.neutral(i), E.pal[S.dom[i]], 0.35); },
  overlay(g, f, S, E) {
    const F = E.F, G = S.G, groups = E.iso ? [...E.iso] : [...Array(G).keys()], lw = TW.outline * (f.w < 4 ? 0.7 : 1), cas = E.mode === 'light' ? 'rgba(255,255,255,0.9)' : 'rgba(0,0,0,0.75)';
    const COSs = [], SINs = []; for (let c = 0; c < 6; c++) { const a = Math.PI / 180 * (60 * c - 30); COSs.push(Math.cos(a)); SINs.push(Math.sin(a)); }
    const R = f.k + 0.2;
    for (const pass of [0, 1]) for (const gg of groups) {
      g.beginPath();
      for (const i of f.vis) {
        if (!this.member(i, gg, S, E)) continue; const x = f.sx(F.x[i]), y = f.sy(F.y[i]);
        for (let e = 0; e < 6; e++) { const j = F.at.get((F.q[i] + NB[e][0]) * 65536 + F.r[i] + NB[e][1]); if (j !== undefined && this.member(j, gg, S, E)) continue; g.moveTo(x + R * COSs[e], y + R * SINs[e]); g.lineTo(x + R * COSs[(e + 1) % 6], y + R * SINs[(e + 1) % 6]); }
      }
      g.lineCap = 'round'; g.strokeStyle = pass ? rgbS(E.pal[gg]) : cas; g.lineWidth = pass ? lw : lw + 2; g.stroke();
    }
    // names on each group's largest piece
    const pieces = this._pieces(S, E);
    g.font = `600 ${E.mode === 'light' ? 12.5 : 11.5}px ${E.mode === 'light' ? "'Source Sans 3', sans-serif" : "'Source Code Pro', monospace"}`; g.textAlign = 'center'; g.textBaseline = 'middle';
    const placed = []; let shown = 0;
    for (const gg of groups.filter(q => pieces[q]).sort((a, b) => pieces[b].n - pieces[a].n)) {
      const p = pieces[gg]; if (p.n < 12 || shown >= 6) continue; const x = f.sx(p.x), y = f.sy(p.y); if (x < 20 || x > f.W - 20 || y < 30 || y > f.H - 12) continue;
      const t = S.sc.groups[gg].name, tw = g.measureText(t).width + 16, th = 19, bb = [x - tw / 2, y - th / 2, x + tw / 2, y + th / 2];
      if (placed.some(q => bb[0] < q[2] && bb[2] > q[0] && bb[1] < q[3] && bb[3] > q[1])) continue; placed.push(bb); shown++;
      g.fillStyle = E.mode === 'light' ? 'rgba(255,255,255,0.94)' : 'rgba(3,8,12,0.9)'; g.beginPath(); g.roundRect(x - tw / 2, y - th / 2, tw, th, E.mode === 'light' ? 9 : 1); g.fill();
      g.fillStyle = rgbS(E.pal[gg]); g.fillRect(x - tw / 2 + 4, y - 4, 8, 8); g.fillStyle = E.mode === 'light' ? '#2d3134' : '#e6fbff'; g.fillText(t, x + 5, y + 0.5);
    }
  },
  _pieces(S, E) {
    const key = S.key + E.P.member; if (this._pc?.key === key) return this._pc.v;
    const F = E.F, G = S.G, out = [];
    for (let gg = 0; gg < G; gg++) {
      const seen = new Uint8Array(F.n); let best = null;
      for (let i = 0; i < F.n; i++) {
        if (seen[i] || !this.member(i, gg, S, E)) continue; const st = [i]; seen[i] = 1; let n = 0, sx = 0, sy = 0; const cells = [];
        while (st.length) { const c = st.pop(); n++; sx += F.x[c]; sy += F.y[c]; cells.push(c); for (const [dq, dr] of NB) { const j = F.at.get((F.q[c] + dq) * 65536 + F.r[c] + dr); if (j !== undefined && !seen[j] && this.member(j, gg, S, E)) { seen[j] = 1; st.push(j); } } }
        if (!best || n > best.n) { const mx = sx / n, my = sy / n; let bc = cells[0], bd = Infinity; for (const c of cells) { const d = (F.x[c] - mx) ** 2 + (F.y[c] - my) ** 2; if (d < bd) { bd = d; bc = c; } } best = { n, x: F.x[bc], y: F.y[bc] }; }
      }
      out.push(best);
    }
    this._pc = { key, v: out }; return out;
  },
};

export const ENCODINGS = [dominant, months, bivariate, vsup, composition, dither, texture, outline, highlight];
export const byId = Object.fromEntries(ENCODINGS.map(e => [e.id, e]));
export { hexToRgb };
