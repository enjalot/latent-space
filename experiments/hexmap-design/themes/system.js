/** The design system behind the two modes (round 2, 2026-12-04): Deep field is the dark mode, Atlas the light mode.
 *  One structure: the same stops, layers, keyframe positions, hierarchy and controls; a mode supplies only its palette
 *  and its character (type, plates or halos, texture, frames). So switching light and dark at the same view shows the
 *  same map: the same things appear, change and leave at the same zooms.
 *
 *  Kinds of map: pictures (MONET, British Library), text (OpenAlex) and audio (LAION-Audio-XL). Everything below is the
 *  picture map; `kinds` holds what a text or audio map changes (applied by the page when such a fixture is open), and
 *  `variants.picture` the "pictures' own colour" option for picture maps (the tweak panel's Colour source switch). */

/** shared density: one ramp per mode for every kind of map, over each map's own count range (see `density.scale`) */
export const SCALE_NOTE = 'Position = (log count - log lo) / (log hi - log lo), clipped to 0..1, where lo and hi are the map\'s own 2nd and 99.5th percentile of count per cell (production\'s text-map rule, now for every map). So a map of 1M cells and one of 16K cells both use the whole ramp for their own typical range; the legend prints each map\'s real counts at the stops.';

/** coast contours: a nested set, each level half the distance of the last, from 24 hexagon radii down to 1/170 */
const CONTOURS = Array.from({ length: 13 }, (_, i) => +(24 / 2 ** i).toPrecision(4));

const STOPS = {
  hand: { w: 1.92, note: 'far raster hands over to real cells (production; 2x screen)' },
  full: { w: 2.69, note: 'cells fully drawn' },
  regions: { w: 4.8, note: 'region names start; family names cross-fade out' },
  space: { w: 8, note: 'space opens between cells' },
  thumb: { w: 15, note: 'pictures fade in (picture maps)' },
  pills: { w: 18, note: 'region names move onto plates or pills' },
  districts: { w: 20, note: 'district names (text and audio maps)' },
  label: { w: 44, note: 'text cells show one or two key words; audio cells a small waveform' },
  tag: { w: 64, note: 'picture cells carry a count pill' },
  wrap: { w: 72, note: 'text cells show their whole label, wrapped to the hexagon' },
  tagText: { w: 120, note: 'text and audio cells carry a count pill under the label' },
  open: { w: 230, note: 'a picture cell opens into its pictures (text and audio cells open on click, in a panel)' },
};

/** count pill: shared rules, mode colours. Shown from `tag` (pictures) or `tagText` (text, audio); bottom centre, its
 *  centre at 0.66 of the circumradius below the middle, height at most 0.3 of the circumradius (so its top stays below
 *  half way: it never covers the middle of a picture); abbreviated 999, 1.2K, 12K, 1.2M; an opaque pill with a hairline
 *  in the opposite tone, so it reads the same over light and dark pictures. */
const PILL = { position: 'bottom', format: 'short', plate: 0.92, plateRadius: 8, padX: 5, padY: 1.2, size: [[64, 10.5], [300, 12]] };

/** one colour per cell, raw: the representative picture's stored mean colour, nothing lifted, capped, desaturated or
 *  faded by count; only the highlight changes it. Drawn as crisp hexagons at every zoom (no smoothed far raster), with
 *  no gap until hexagons are large enough for one (6 px). */
const RAW = {
  'layers.fill.source': 'mean', 'layers.fill.saturation': 1, 'layers.fill.lumFloor': 0, 'layers.fill.lumCeil': 0, 'layers.fill.tintMix': 0,
  'layers.density.light': 0, 'layers.density.fade': 0, 'layers.density.fill': 0,
  'layers.far.opacity': 0, 'layers.fill.opacity': 1, 'layers.land.opacity': 1,
  'layers.fill.rule': 'One colour per cell, raw: each cell is its representative picture\'s stored mean colour, exactly as production\'s far view draws it, as a crisp hexagon at every zoom (one pixel per cell when a hexagon is a pixel). Count is not in the fill.',
  'density.label': 'One colour per cell (raw): the fill carries no count',
};

export function system(M) {
  const P = M.palette;
  return {
    id: M.id, name: M.name, short: M.short, accent: M.accent, mode: M.mode, intent: M.intent, rationale: M.rationale,
    stops: JSON.parse(JSON.stringify(STOPS)),
    fonts: M.fonts,
    palette: P,
    density: {
      scale: 'map', scaleNote: SCALE_NOTE,
      label: 'Pictures, works or clips per cell (shared scale)',
      stops: M.ramp, legendCounts: 'quantiles',
      check: M.rampCheck,
    },
    highlight: { label: M.highlightLabel, lit: P.accent, check: M.highlightCheck },
    layers: {
      water: { color: P.water, ...M.waterTexture, rule: M.waterRule },
      coast: { opacity: 1, width: M.coastGlow ? [[0.5, 2], [20, 3]] : 0, color: P.line, alpha: M.coastGlow || 0,
        contours: CONTOURS, contourStyle: M.contourStyle, contourColor: P.contour, contourAlpha: M.contourAlpha, contourWidth: 0.8,
        contourMinPx: 5, contourMaxPx: 44,
        rule: `${M.contourRule} A nested set at fixed distances from the coast in map units, each level half the last (24 hexagon radii down to 1/170 of one): a level shows while it is 5 to 44 px from the coast on screen, so as you zoom in the outer lines spread and leave while finer ones fade in near the coast. Two or three lines at every zoom, the same weight and opacity on screen, and nothing slides along or across the water.`,
        port: 'Needs the distance to the coast in map units. Far and middle zoom: a baked distance texture per far tile or per block (the finest level shown at 8 px hexagons is about 0.6 map units, so 0.15-unit texels suffice). Near in the finest levels reach 0.02 map units (5 px at 400 px hexagons): too fine for a texture, so compute it in the water shader from the few coast edges in view (each block\'s baked border segments), which is exact and cheap at those zooms.' },
      familyArea: { opacity: M.familyArea ? [[0.5, M.familyArea], [5, M.familyArea * 0.6], ['thumb', 0]] : 0, fill: 'family',
        rule: M.familyArea ? 'Each family\'s sector (its land grown four cells into the water) as a faint wash, gone as pictures arrive.' : 'No family fill.' },
      familyBorder: { opacity: [[0.5, M.familyBorderOpacity], ['regions', M.familyBorderOpacity * 0.8], ['thumb', 0]], width: M.familyBorderWidth, color: P.familyLine, dash: M.familyDash,
        casing: M.familyCasing || 0, casingColor: P.water, casingOpacity: 0.6, mapDash: true,
        rule: 'Family boundaries at sea, dashed; the dashes are fixed lengths in map units (stepping between powers of two with a cross-fade), counted from the start of each line, so they never crawl while zooming.',
        port: 'Needs a running length (map units) per vertex of each baked family border; the dash is a step of that length in the line shader.' },
      far: { opacity: [['full', 1], ['full*1.04', 0]], rule: 'Pre-rendered far raster of the same cell colour (as production\'s far tiles).' },
      land: { opacity: [['hand', 0], ['full', 1]], color: P.space, rule: 'Under the cells: the space between them.' },
      fill: { opacity: [['hand', 0], ['full', 1]], source: 'density', radius: M.radius,
        rule: 'Every cell coloured by its count on the mode\'s ramp (or, with Colour source = pictures, by its pictures\' own mean colour).' },
      gap: { width: [['space*0.75', 0], ['space', 0.8], [16, 1.4], [40, 2.6], [120, 4], [300, 6]], color: 'land',
        rule: 'Space between cells from 6 px (0.8 px at 8 px), growing to 6 px: never a sub-pixel grid, which shimmers.' },
      edge: M.edge,
      regionBorder: { opacity: [[0.5, 0.85], [20, 0.8], [80, 0.55]], width: [[0.5, 0.6], [10, 0.9], [60, 1.2]], color: P.coast,
        rule: M.coastRule },
      density: { opacity: 1, fill: 0, light: 0, fade: 0, ring: 0, markers: 0,
        rule: 'Count is the cell\'s colour on the shared ramp until pictures cover it; then the count pill.' },
      highlight: { opacity: 1, style: M.highlightStyle, dim: M.highlightDim, washColor: P.wash, glow: [[0.5, 0.8], ['thumb', 0.65], ['thumb*1.6', 0]],
        edge: [['space*0.75', 0], ['space', 1.1], [40, 1.8], [120, 2.4]], litColor: P.accent, labelColor: P.accent,
        rule: `Lit cells tinted ${M.accentName} far out and outlined from 8 px; dimmed cells ${M.highlightStyle === 'grey' ? 'drop to a dark grey of their own colour' : 'wash into the land'}.` },
      thumb: { opacity: [['thumb', 0], ['thumb*1.2', 1]], countLight: 0, ...M.thumb,
        rule: `Pictures fade in quickly, from 15 to 18 px (a slow fade left half-transparent pictures that read as empty cells)${M.thumbRule}; a pale picture (mostly white paper) gets a darker edge so it reads as a tile, not a hole.` },
      pictures: { opacity: [['open*0.999', 0], ['open', 1]], gap: 2.5, radius: M.pictureRadius, bg: P.space,
        rule: 'From 230 px a cell opens into its own pictures (cells of 91 or fewer; 8 per fixture here).' },
      familyLabel: { opacity: [[0.5, 1], [3.8, 1], ['regions*1.15', 0]], useBaked: false, ...M.familyLabel,
        rule: 'Family names until region names arrive (a cross-fade over 4.6 to 5.5 px: something is always named).' },
      regionLabel: { opacity: [['regions*0.85', 0], ['regions', 1], [26, 1], [34, 0]], useBaked: true, ...M.regionLabel,
        rule: 'Region names from 4.8 px, onto plates or pills from 18 px, leaving by 34 px.' },
      districtLabel: { opacity: 0, rule: 'District names: text and audio maps only.' },
      cellLabel: { opacity: 0, rule: 'A cell\'s own words: text and audio maps only.' },
      cellTitles: { opacity: 0, rule: 'A cell\'s first titles: text and audio maps only.' },
      clip: { opacity: 0, rule: 'Clip marks: audio maps only.' },
      playing: { opacity: 0, rule: 'The clip under the crosshair: audio maps only.' },
      cellTag: { opacity: [['tag*0.8', 0], ['tag', 1]], ...PILL, ...M.pill,
        rule: 'From 64 px a count pill at the foot of each cell (abbreviated: 1.2K); it never reaches the middle third of the picture.' },
    },
    // what a text or an audio map changes: no pictures, the cell's words and count are the picture
    kinds: {
      text: {
        'layers.regionLabel.opacity': [['regions*0.85', 0], ['regions', 1], [22, 1], [30, 0]],
        'layers.districtLabel': { opacity: [['districts*0.85', 0], ['districts', 1], ['label*0.85', 1], ['label', 0]], ...M.districtLabel,
          rule: 'District names (about 30 cells each, baked anchors and thinning) from 20 px, styled like region names but smaller; they hand over to the cells\' own words at 37 to 44 px (never both at full strength).' },
        'layers.cellLabel': { opacity: [['label', 0], ['label*1.15', 1]], content: [['label', 'key'], ['wrap', 'full']], ...M.cellLabel,
          rule: 'The cell\'s label: one or two key words from 44 px, the whole label wrapped to the hexagon from 72 px (lines shorter near the tips, never hyphenated). Size: the largest of 13, 12.5 ... 10.5 px at which the whole label fits uncut; it grows with the hexagon only until it fits at 13 px (the reading size) and then stays at 13 px; below 10.5 px nothing is set smaller, the label is cut with an ellipsis instead.' },
        'layers.cellTitles': { opacity: 0, rule: 'Nothing is listed inside a cell at any zoom: a click opens its works in a side panel (round 2b, the owner: "I\'d prefer someone just click in to see details").' },
        'layers.cellTag.opacity': [['tagText*0.8', 0], ['tagText', 1]],
        'layers.cellTag.rule': 'From 120 px the count pill under the label (abbreviated: 1.2K).',
        'layers.thumb.opacity': 0, 'layers.pictures.opacity': 0,
      },
      audio: {
        'layers.regionLabel.opacity': [['regions*0.85', 0], ['regions', 1], [22, 1], [30, 0]],
        'layers.districtLabel': { opacity: [['districts*0.85', 0], ['districts', 1], ['label*0.85', 1], ['label', 0]], ...M.districtLabel,
          rule: 'District names from 20 px, handing over to the cells at 37 to 44 px.' },
        'layers.cellLabel': { opacity: [['wrap*0.85', 0], ['wrap', 1]], content: 'full', position: 'upper', ...M.cellLabel,
          rule: 'The cell\'s label (its sound terms) from 72 px, above the waveform; sized like a text cell\'s (10.5 px up to the 13 px reading size, fixed once it fits).' },
        'layers.cellTitles': { opacity: 0, rule: 'No captions inside a cell at any zoom: a click opens the cell\'s clips in a side panel.' },
        'layers.clip': { opacity: 1, content: [[0.5, 'dot'], ['label', 'mini']], dotFrom: 5, ...M.clip,
          rule: 'Cells holding a playable clip (7.6% on the whole map): a dot from 5 px, a small 6-bar waveform from 44 px, and no larger: the full waveform and the clip list are in the panel a click opens. Cells without a clip show no mark.' },
        'layers.playing': { opacity: [[5, 0], [8, 1]], ...M.playing,
          rule: 'The clip under the crosshair: a ring in the accent colour, the small waveform filled up to the playhead. Motion: the playhead sweeps the bars over 3 s and the ring breathes once per loop; nothing else moves.' },
        'layers.cellTag.opacity': [['tagText*0.8', 0], ['tagText', 1]],
        'layers.thumb.opacity': 0, 'layers.pictures.opacity': 0,
      },
    },
    // picture maps' colour source: 'picture' = one colour per cell tuned for the mode (round 2), 'raw' = one colour per
    // cell exactly as stored (production's far view: the map reads as a tiny image, one pixel per cell)
    variants: { picture: M.pictureVariant, raw: RAW },
    tweaks: [
      { label: 'Gap width', path: 'layers.gap.width', kind: 'scale', min: 0, max: 3, step: 0.05 },
      { label: 'Coast contours', path: 'layers.coast.contourAlpha', kind: 'number', min: 0, max: 0.6, step: 0.01 },
      { label: 'Coast line', path: 'layers.regionBorder.width', kind: 'scale', min: 0, max: 3, step: 0.05 },
      { label: 'Region name size', path: 'layers.regionLabel.size', kind: 'scale', min: 0.7, max: 1.6, step: 0.02 },
      { label: 'Label reading size', path: 'layers.cellLabel.readingSize', kind: 'number', min: 10, max: 18, step: 0.5, kinds: ['text', 'audio'] },
      { label: 'Label minimum size', path: 'layers.cellLabel.minSize', kind: 'number', min: 8, max: 14, step: 0.5, kinds: ['text', 'audio'] },
      { label: 'Highlight outline', path: 'layers.highlight.edge', kind: 'scale', min: 0, max: 3, step: 0.05 },
      { label: 'Pictures from', path: 'stops.thumb', kind: 'stop', min: 8, max: 60, step: 0.5, kinds: ['pictures'] },
      { label: 'Key words from', path: 'stops.label', kind: 'stop', min: 20, max: 120, step: 1, kinds: ['text', 'audio'] },
      { label: 'Whole label from', path: 'stops.wrap', kind: 'stop', min: 40, max: 200, step: 1, kinds: ['text', 'audio'] },
      { label: 'Count pill from', path: 'stops.tag', kind: 'stop', min: 30, max: 200, step: 1, kinds: ['pictures'] },
    ],
  };
}
