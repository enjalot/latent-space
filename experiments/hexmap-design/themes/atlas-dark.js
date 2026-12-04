/** Atlas dark: the same map as atlas.js at night. Only colours change; every zoom rule is inherited. */
import atlas from './atlas-round1.js';      // the round-1 Atlas, frozen: this dark twin is a reference now

const clone = o => JSON.parse(JSON.stringify(o));
const t = clone(atlas);
const TEXT = '#e8eaed', ACCENT = '#8ab4f8';

Object.assign(t, {
  id: 'atlas-dark',
  name: 'Atlas dark',
  short: 'cartography, night',
  accent: ACCENT,
  intent: 'Atlas at night: the same rules and zoom behaviour, with dark slate water, charcoal land, an amber density tint '
    + 'and a light-blue accent. It is the version to compare with Current and Deep field, which are dark too.',
  palette: { water: '#1b242d', land: '#2a2e33', ink: TEXT, accent: ACCENT, space: '#1f2328', families: ['#2a2e33', '#2a2e33', '#2a2e33'] },
  density: { ...t.density, label: 'Pictures per cell: a quiet tint on the land, charcoal to amber',
    stops: [[0, '#2a2e33'], [0.55, '#2f3133'], [0.74, '#4a4336'], [0.88, '#8a6a3c'], [1, '#d9a95c']],
    check: 'Sequential, L* 20 / 29 / 47 / 72, monotonic, adjacent dE00 10.7 or more under the three simulations; adjacent stops apart under the three simulations. Light-blue accent vs amber ramp: opposite axes.' },
  highlight: { ...t.highlight, lit: ACCENT, label: 'Lit cells tinted light blue far out, outlined near in; dimmed cells sink into the land' },
});
const L = t.layers;
L.water.color = '#1b242d';
L.coast.color = '#212e39';
L.familyBorder.color = '#77706a'; L.familyBorder.casingColor = '#1b242d'; L.familyBorder.casingOpacity = 0.8;
L.land.color = '#1f2328';
L.regionBorder.color = '#4f565f';
L.highlight.washColor = '#24282d'; L.highlight.litColor = ACCENT; L.highlight.labelColor = ACCENT; L.highlight.dim = 0.32;
L.pictures.bg = '#1f2328';
L.thumb.frameColor = '#4f565f';
L.familyLabel.color = '#a69d90'; L.familyLabel.haloColor = '#1b242dd9';
L.regionLabel.color = TEXT; L.regionLabel.haloColor = '#1b242df0'; L.regionLabel.plateColor = '#2f3439';
L.cellTag.color = TEXT; L.cellTag.plateColor = '#2f3439'; L.cellTag.litColor = ACCENT;
export default t;
