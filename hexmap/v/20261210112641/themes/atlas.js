/** Atlas: the light mode of the design system (themes/system.js), in the manner of Apple Maps and Google Maps: pale
 *  water stepping lighter toward every coast, neutral land, white space between cells, the type doing the work.
 *  Everything about WHEN things appear is in system.js; this file is palette and character. */
import { system } from './system.js';

const TEXT = '#2d3134', ACCENT = '#1a73e8';
const SANS = "'Source Sans 3', -apple-system, 'SF Pro Text', 'Segoe UI', Roboto, 'DejaVu Sans', sans-serif";

export default system({
  id: 'atlas', name: 'Atlas', short: 'light', mode: 'light', accent: ACCENT,
  fonts: { family: SANS, region: SANS, tag: SANS, cell: SANS },
  palette: {
    select: '#1a73e8', hover: '#1a73e8', water: '#c3d9e6', land: '#f3f0e9', space: '#fcfbf8', ink: TEXT, inkMuted: '#5f6368', accent: ACCENT, line: '#a2977f', coast: '#a2977f',
    contour: '#d9e8f0', familyLine: '#9a8f80', district: '#d2c8b6', wash: '#f6f4ef', families: ['#f3f0e9', '#f3f0e9', '#f3f0e9'],
  },
  chrome: {
    '--bg': '#c3d9e6', '--water': '#c3d9e6', '--panel': 'rgba(255, 255, 255, 0.95)', '--sheet': '#ffffff', '--line': 'rgba(60, 64, 67, 0.15)',
    '--text': TEXT, '--strong': '#202124', '--dim': '#5f6368', '--fg-rgb': '45 49 52', '--accent': ACCENT, '--accent-rgb': '26 115 232',
    '--signal': ACCENT, '--signal-rgb': '26 115 232', '--link': '#1a62c9', '--fam': '#6f665a', '--head': 'rgba(255, 255, 255, 0.95)',
    '--shadow': 'rgba(60, 64, 67, 0.18)', '--font-ui': SANS, '--font-label': SANS, '--fam-case': 'uppercase', '--fam-track': '0.12em', '--plate-rule': 'transparent',
    '--on-text': '#174ea6', '--tip': 'rgba(255, 255, 255, 0.98)', '--ok': '#137333', '--ok-rgb': '19 115 51', '--card': '#f1f3f4', 'color-scheme': 'light',
  },
  picker: { water: '#c3d9e6', land: '#dca468', line: '#a2977f' },
  sets: { band: [0.45, 0.75], grounds: ['#c3d9e6', '#f3f0e9', '#fcfbf8'], dimTo: '#f3f0e9', dimMix: 0.55 },
  // shared density, light: L* 96 to 72, so dark type (#2d3134) has 6:1 or more on every cell
  ramp: [[0, '#f6f3ec'], [0.25, '#f3e9d5'], [0.5, '#eed6ab'], [0.75, '#e6bd85'], [1, '#dca468']],
  rampCheck: 'L* 96 / 93 / 87 / 79 / 71; dark type on the densest cell 6.0:1.',
  highlightLabel: 'Lit cells tinted blue far out, outlined blue near in; dimmed cells washed into the land',
  highlightStyle: 'wash', highlightDim: 0.3,
  waterTexture: { texture: 'none' },
  contourStyle: 'band', contourAlpha: 0.38,
  familyBorderOpacity: 0.7, familyBorderWidth: 0.9,
  regionBorderOpacity: [[0.5, 0.75], [20, 0.8], [80, 0.55]],
  radius: [['thumb', 0.6], [40, 3], [120, 6], [320, 10]],
  edge: { opacity: 0, width: 0, color: '#000000', rule: 'No line around cells: the white space is the edge.' },
  thumb: { inset: 0, matColor: '#fcfbf8', saturation: 1, radius: [['thumb', 0.6], [40, 3], [120, 6], [320, 10]], frame: [[14, 0.5], [60, 0.75]], frameColor: '#9f9686', frameOpacity: 0.55,
    paleFrame: [[15, 1], [60, 1.4]], paleColor: '#8c8273', paleOpacity: 0.95 },
  familyLabel: { size: [[0.5, 11.5], [4, 13]], weight: 600, upper: true, tracking: 0.16, color: '#6f665a', halo: 3, haloColor: '#f3f0e9d9', plate: 0,
    readout: 0, readoutSize: 9, readoutColor: '#6f665a' },
  regionLabel: { size: [[5, 14], [14, 15.5]], weight: 600, color: TEXT, halo: [['pills*0.85', 3], ['pills', 0]], haloColor: '#ffffffeb',
    plate: [['pills*0.85', 0], ['pills', 0.95]], plateColor: '#ffffff', plateRadius: 11, padX: 9, padY: 3 },
  districtLabel: { size: 11.5, weight: 600, color: '#4a4f55', halo: 2.5, haloColor: '#ffffffd9', plate: 0, padX: 4, padY: 1 },
  cellLabel: { readingSize: 13, minSize: 10.5, sizeStep: 0.5, weight: 600, color: TEXT, lineHeight: 1.18 },
  pill: { color: '#3c4043', plateColor: '#ffffff', plateLine: 0.6, plateLineColor: '#c9c2b5', weight: 600 },
  clip: { color: '#3c4043' },
  playing: { color: ACCENT, ring: 2, cross: '#1a73e8', backing: '#ffffff' },
  pictureVariant: {
    'layers.fill.source': 'mean', 'layers.fill.saturation': 0.8, 'layers.fill.lumCeil': 0.72, 'layers.fill.tint': '#f3f0e9', 'layers.fill.tintMix': 0.1,
    // count is never in a picture map's fill (owner, 2026-12-06): it reads from the pill or the glow
    'layers.density.fade': 0,
    'density.label': 'One colour per cell, tuned for the mode; count is not in the fill',
    // names over pictures and pale tuned colours: a soft paper plate behind each (a halo alone was hard to read, owner
    // 2026-12-06); padding in em so names at 88% keep their proportions; radius as the count pill
    'layers.regionLabel.plate': 0.84, 'layers.regionLabel.plateColor': '#fbfaf6', 'layers.regionLabel.plateRadius': 8, 'layers.regionLabel.plateSoft': 3,
    'layers.regionLabel.padEm': [0.55, 0.16], 'layers.regionLabel.halo': 0,
    'layers.familyLabel.plate': 0.78, 'layers.familyLabel.plateColor': '#fbfaf6', 'layers.familyLabel.plateRadius': 8, 'layers.familyLabel.plateSoft': 3,
    'layers.familyLabel.padEm': [0.6, 0.2], 'layers.familyLabel.halo': 0,
  },
});
