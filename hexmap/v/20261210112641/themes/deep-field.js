/** Deep field: the dark mode of the design system (themes/system.js). The map as a ship's tactical display: a near-black
 *  field with a faint map-anchored graticule, luminous thin lines, names as instrument readouts. Everything about WHEN
 *  things appear is in system.js; this file is palette and character. Values from experiments/hexmap-design (round 2). */
import { system } from './system.js';

const CYAN = '#5fd3e6', ICE = '#e6fbff', SIGNAL = '#ffb547', SPACE = '#04070b';
const MONO = "'Source Code Pro', 'DejaVu Sans Mono', ui-monospace, Menlo, Consolas, monospace";
const SANS = "'Source Sans 3', -apple-system, 'SF Pro Text', 'Segoe UI', Roboto, 'DejaVu Sans', sans-serif";

export default system({
  id: 'deep-field', name: 'Deep field', short: 'dark', mode: 'dark', accent: CYAN,
  fonts: { family: MONO, region: MONO, tag: MONO, cell: SANS },
  palette: {
    select: '#e6fbff', hover: SIGNAL, water: SPACE, land: '#0b171e', space: '#010306', ink: ICE, inkMuted: '#b9dbe3', accent: SIGNAL, line: CYAN, coast: '#8fe6f5',
    contour: CYAN, familyLine: CYAN, district: '#3d97a8', wash: '#0a0f13', families: ['#0c3442', '#1a2846', '#2e1f3e'],
  },
  // the page around the map (style.css reads these as custom properties)
  chrome: {
    '--bg': SPACE, '--water': SPACE, '--panel': 'rgba(5, 10, 14, 0.93)', '--sheet': '#070d12', '--line': 'rgba(95, 211, 230, 0.17)',
    '--text': ICE, '--strong': '#ffffff', '--dim': '#88aab3', '--fg-rgb': '230 251 255', '--accent': CYAN, '--accent-rgb': '95 211 230',
    '--signal': SIGNAL, '--signal-rgb': '255 181 71', '--link': '#9fe8f5', '--fam': '#cfeff6', '--head': 'rgba(4, 8, 11, 0.94)',
    '--shadow': 'rgba(0, 0, 0, 0.5)', '--font-ui': SANS, '--font-label': MONO, '--fam-case': 'uppercase', '--fam-track': '0.16em', '--plate-rule': CYAN,
    '--on-text': '#ffffff', '--tip': 'rgba(4, 9, 13, 0.97)', '--ok': '#6ee7b7', '--ok-rgb': '110 231 183', '--card': '#0c151b', 'color-scheme': 'dark',
  },
  picker: { water: SPACE, land: '#1f7186', line: CYAN },
  // colour by a set: categorical colours sit in this OKLCH lightness band (experiments/hexmap-color/colour.js BAND), kept
  // apart from these grounds; the quiet ground under groups is the density ramp at a third of its chroma
  sets: { band: [0.56, 0.88], grounds: [SPACE, '#0b171e', '#010306'], dimTo: '#010306', dimMix: 0.5 },
  // shared density, dark: L* 7 to 43, so ice type (#e6fbff) has 5.2:1 or more on every cell
  ramp: [[0, '#0b171e'], [0.25, '#0d2833'], [0.5, '#11414f'], [0.75, '#185d70'], [1, '#1f7186']],
  rampCheck: 'L* 7 / 15 / 25 / 36 / 44; ice type on the densest cell 5.2:1.',
  highlightLabel: 'Lit cells: amber light far out, amber frame near in; dimmed cells: a dark grey of their own colour',
  highlightStyle: 'grey', highlightDim: 0.22,
  waterTexture: { texture: 'grid', ticks: true, gridPx: 120, textureColor: CYAN, textureStrength: [[0.5, 0.07], [10, 0.07], [40, 0.045], [120, 0]] },
  contourStyle: 'line', contourAlpha: 0.2,
  familyBorderOpacity: 0.6, familyBorderWidth: 1,
  radius: 0,
  edge: { opacity: [['space*0.85', 0], ['space*1.2', 0.7], [30, 0.75], [120, 0.6]], width: [[8, 0.6], [40, 0.9], [200, 1.2]], color: CYAN, byDensity: true,
    rule: 'A thin cyan frame inside each cell from 8 px, its brightness the cell\'s count.' },
  thumb: { inset: [['thumb', 0.8], [60, 1.6], [200, 2.5]], matColor: '#010306', saturation: [['thumb', 0.7], [40, 0.9], [90, 1]], radius: 0,
    paleFrame: [[15, 0.8], [60, 1.2]], paleColor: '#5fd3e6', paleOpacity: 0.55, frame: 0 },
  familyLabel: { size: [[0.5, 11], [4, 12.5]], weight: 600, upper: true, tracking: 0.26, color: ICE, halo: 0, plate: 0.72, plateColor: '#03080ce6', plateRadius: 1, padX: 8, padY: 4,
    readout: 0.9, readoutSize: 9, readoutColor: CYAN },
  regionLabel: { size: 11, weight: 600, upper: true, tracking: 0.06, color: ICE, halo: 0, plate: 0.86, plateColor: '#03080ce6', plateRadius: 1, plateRule: 2, plateLineColor: CYAN, padX: 7, padY: 3 },
  districtLabel: { size: 9.5, weight: 600, upper: true, tracking: 0.05, color: '#cfeff6', halo: 0, plate: 0.8, plateColor: '#03080cdd', plateRadius: 1, plateRule: 1.5, plateLineColor: '#3d97a8', padX: 5, padY: 2 },
  cellLabel: { readingSize: 13, minSize: 10.5, sizeStep: 0.5, weight: 600, color: ICE, lineHeight: 1.18 },
  pill: { color: ICE, plateColor: '#03080c', plateLine: 0.7, plateLineColor: '#3d97a8', weight: 600 },
  clip: { color: ICE },
  playing: { color: SIGNAL, ring: 2, cross: ICE, backing: '#000000' },
  pictureVariant: {
    'layers.fill.source': 'mean', 'layers.fill.lumFloor': 0.3, 'layers.fill.saturation': 0.92,
    // count is never in a picture map's fill (owner, 2026-12-06): it reads from the frame, the pill or the glow
    'layers.density.light': 0,
    'density.label': 'One colour per cell, tuned for the mode; count is not in the fill',
  },
});
