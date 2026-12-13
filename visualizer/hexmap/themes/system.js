/** The design system of the map (approved 2026-12-06, from experiments/hexmap-design/themes/system.js round 2): one
 *  structure in two modes, Deep field (dark, deep-field.js) and Atlas (light, atlas.js). The same stops, layers, keyframe
 *  positions and hierarchy in both; a mode supplies only palette and character (type, plates or halos, texture, frames,
 *  the page's chrome). To change WHEN something happens, edit this file and both modes follow; to change how it LOOKS in
 *  one mode, edit that mode's file. Token reference: experiments/hexmap-design/THEMES.md, plus what this page adds:
 *  `chrome` (CSS custom properties of the header, panels, book, list, picker), `sets` (the colour-by palette band and
 *  grounds) and `picker` (the map chooser's cards).
 *
 *  Kinds of map: pictures (the default below), text and audio (`kinds`, applied by themes/index.js). Picture maps use
 *  `variants.picture` (one colour per cell, tuned for the mode: the owner's choice far out); `variants.raw` is kept for
 *  comparison. Zoom `w` = a hexagon's width in CSS px. */

/** shared density scale: position = (log count - log lo) / (log hi - log lo), lo and hi each map's own 2nd (or the
 *  closest the manifest gives) and 99.5th percentile of count per cell */
export const SCALE_NOTE = 'Position = (log count - log lo) / (log hi - log lo), clipped to 0..1; lo, hi = the map\'s own low and 99.5th percentile counts per cell.';

/** coast contours: a nested set at fixed map distances, each level half the last, from 24 hexagon radii to 1/170 */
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
  max: { w: 256, note: 'the deepest zoom on every map; a click opens a cell\'s details (book, list, clips)' },
};

/** count pill: bottom centre, centre at 0.66 R, height at most 0.3 R, abbreviated (999, 1.2K, 12K, 1.2M), opaque with a
 *  hairline in the other tone; the count only */
const PILL = { position: 'bottom', format: 'short', plate: 0.92, plateRadius: 8, padX: 5, padY: 1.2, size: [[64, 10.5], [300, 12]] };

/** one colour per cell, raw (production's far view): kept as an option, not the default */
const RAW = {
  'layers.fill.source': 'mean', 'layers.fill.saturation': 1, 'layers.fill.lumFloor': 0, 'layers.fill.lumCeil': 0, 'layers.fill.tintMix': 0,
  'layers.density.light': 0, 'layers.density.fade': 0, 'layers.density.fill': 0,
};

export function system(M) {
  const P = M.palette;
  return {
    id: M.id, name: M.name, short: M.short, mode: M.mode, accent: M.accent,
    stops: JSON.parse(JSON.stringify(STOPS)),
    fonts: M.fonts,
    palette: P,
    chrome: M.chrome,
    picker: M.picker,
    sets: M.sets,
    density: { scale: 'map', scaleNote: SCALE_NOTE, label: 'Pictures, works or clips per cell (shared scale)', stops: M.ramp, check: M.rampCheck },
    highlight: { label: M.highlightLabel, lit: P.accent },
    layers: {
      water: { color: P.water, ...M.waterTexture },
      coast: { opacity: 1, contours: CONTOURS, contourStyle: M.contourStyle, contourColor: P.contour, contourAlpha: M.contourAlpha, contourWidth: 0.8,
        contourMinPx: 5, contourMaxPx: 44,
        rule: 'A nested set at fixed distances from the coast in map units, each level half the last: a level shows while 5 to 44 px from the coast, so two or three lines stay near it at every zoom; the same weight on screen; nothing slides.' },
      familyBorder: { opacity: [[0.5, M.familyBorderOpacity], ['regions', M.familyBorderOpacity * 0.8], ['thumb', 0]], width: M.familyBorderWidth, color: P.familyLine },
      far: { opacity: [['full', 1], ['full*1.04', 0]] },
      land: { opacity: [['hand', 0], ['full', 1]], color: P.space },
      fill: { opacity: [['hand', 0], ['full', 1]], source: 'density', radius: M.radius },
      gap: { width: [['space*0.75', 0], ['space', 0.8], [16, 1.4], [40, 2.6], [120, 4], [300, 6]], color: 'land',
        rule: 'Space between cells from 6 px (0.8 px at 8 px), growing to 6 px: never a sub-pixel grid, which shimmers.' },
      edge: M.edge,
      regionBorder: { opacity: M.regionBorderOpacity || [[0.5, 0.85], [20, 0.8], [80, 0.55]], width: [[0.5, 0.6], [10, 0.9], [60, 1.2]], color: P.coast },
      districtBorder: { opacity: [['districts*0.8', 0], ['districts', 1]], width: [[20, 1], [60, 1.4], [150, 2]], color: P.district },
      density: { opacity: 1, fill: 0, light: 0, fade: 0 },
      highlight: { opacity: 1, style: M.highlightStyle, dim: M.highlightDim, washColor: P.wash, glow: [[0.5, 0.8], ['thumb', 0.65], ['thumb*1.6', 0]],
        edge: [['space*0.75', 0], ['space', 1.1], [40, 1.8], [120, 2.4]], litColor: P.accent, labelColor: P.accent },
      thumb: { opacity: [['thumb', 0], ['thumb*1.2', 1]], countLight: 0, ...M.thumb,
        rule: 'Pictures fade in quickly, from 15 to 18 px; a pale picture gets a darker edge so it reads as a tile, not a hole.' },
      familyLabel: { opacity: 1, ...M.familyLabel },
      regionLabel: { opacity: 1, ...M.regionLabel },
      districtLabel: { opacity: 0 },
      cellLabel: { opacity: 0 },
      clip: { opacity: 0 },
      playing: { opacity: 0 },
      cellTag: { opacity: [['tag*0.8', 0], ['tag', 1]], ...PILL, ...M.pill,
        rule: 'From 64 px a count pill at the foot of each cell (abbreviated: 1.2K); it never reaches the middle third of the picture.' },
      select: { color: P.select, casing: P.water, hover: P.hover },
    },
    // what a text or an audio map changes: no pictures, the cell's words and count are the picture
    kinds: {
      text: {
        // district names stay until the cells' own words are fully in, then cross-fade out: no zoom level without names
        'layers.districtLabel': { opacity: [['districts*0.85', 0], ['districts', 1], ['label*1.15', 1], ['label*1.5', 0]], ...M.districtLabel },
        'layers.cellLabel': { opacity: [['label', 0], ['label*1.15', 1]], content: 'full', keyUntil: 'wrap', ...M.cellLabel,
          rule: 'A stable label prefix from 44 px, wrapped at a fixed 13 px reading size. More text is revealed as the hexagon grows; overflow uses an ellipsis.' },
        'layers.cellTag.opacity': [['tagText*0.8', 0], ['tagText', 1]],
        'layers.thumb.opacity': 0,
        'layers.fill.source': 'density',
      },
      audio: {
        // audio cells get their words later (wrap), so district names hold until then
        'layers.districtLabel': { opacity: [['districts*0.85', 0], ['districts', 1], ['wrap', 1], ['wrap*1.3', 0]], ...M.districtLabel },
        'layers.cellLabel': { opacity: [['wrap*0.85', 0], ['wrap', 1]], content: 'full', position: 'upper', ...M.cellLabel },
        'layers.clip': { opacity: 1, content: [[0.5, 'dot'], ['label', 'mini']], dotFrom: 5, ...M.clip,
          rule: 'Cells holding a playable clip: a dot from 5 px, a peak-preserving waveform from 44 px: 8, 16 and 32 bins as cells grow.' },
        'layers.playing': { opacity: [[5, 0], [8, 1]], ...M.playing },
        'layers.cellTag.opacity': [['tagText*0.8', 0], ['tagText', 1]],
        'layers.thumb.opacity': 0,
        'layers.fill.source': 'density',
      },
    },
    variants: { picture: M.pictureVariant, raw: RAW },
  };
}
