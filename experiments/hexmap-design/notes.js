/** notes: the page's closing sections (contact sheets, decisions for the owner). Plain data; edit freely. */
const SHOTS = new URL('../data/hexmap-design/shots/', location.href).href;
const THEMES = [['deep-field', 'Deep field (dark)'], ['atlas', 'Atlas (light)'], ['current', 'Current (production)']];
const FX = [['monet', 'photos'], ['bl1m', 'engravings'], ['openalex', 'text'], ['audio', 'audio']];

/** round 2: the direction (Deep field dark, Atlas light), the count pill's placement and the coastlines are decided */
export const QUESTIONS = [
  ['Picture maps far out: density, one colour per cell raw, or one colour per cell tuned, by default?', 'The header\'s Cell colour switch offers all three. Density reads as data and matches text and audio maps; raw is production\'s far view, faithful but carries no count; tuned keeps a weaker count signal and adjusts the colours to the mode.'],
  ['With pictures\' colour on, is brightness (dark) or fading into the land (light) enough to read count?', 'It is weaker than the density ramp on mixed colours. The alternative is the space between cells (a count-tinted gap, production\'s ring), which you disliked as a light fill.'],
  ['Key words on text cells at 44 to 72 px: is "the two longest words of the label" good enough?', 'Often right, sometimes odd ("York", "Life"). A short label per cell baked by the pipeline (2 words, chosen by the naming model) would be better and cheap to store.'],
  ['Is a side panel the right place for a text or audio cell\'s details?', 'Now: a click outlines the cell and opens a panel at the right (a bottom sheet on a phone). The alternatives: a small card next to the cell (keeps the eye on the map, but covers neighbours), or a full sheet (more room, loses the map).'],
  ['Audio waveforms: the mode\'s ink, or production\'s spectral-centroid colours (amber, mint, sky)?', 'Ink keeps few colours and reads with any density; centroid colour says something about the sound but adds a third palette on top of the density ramp.'],
  ['Is the dark ramp too quiet?', 'It is capped at a mid cyan so light type reads on every cell (5.2:1 at worst). Round 1\'s bright cores were more striking but would force dark type on dense cells, the switching you disliked.'],
  ['Coast contours: as subtle as now, and in both modes?', 'Deep field: sonar lines at 20% alpha; Atlas: tone bands. Both are anchored to the map and cannot crawl. Board\'s water-lines now follow the same rule.'],
  ['District names on text and audio maps (20 to 53 px): keep?', 'They carry the area between region names and cell labels, as in production; without them 30 to 44 px has no names at all.'],
];

const sheets = document.getElementById('sheets');
const fig = (src, cap, alt) => { const f = document.createElement('figure'); f.innerHTML = `<figcaption></figcaption><a href="${SHOTS}${src}" target="_blank"><img loading="lazy" src="${SHOTS}${src}" alt=""></a>`; f.querySelector('figcaption').textContent = cap; f.querySelector('img').alt = alt;
  f.querySelector('img').onerror = () => { f.querySelector('a').replaceWith(Object.assign(document.createElement('p'), { className: 'dim', textContent: 'Not generated yet.' })); }; sheets.append(f); };
for (const [fx, fxName] of FX) for (const [id, name] of THEMES) fig(`contact-${id}-${fx}.png`, `${name}, ${fxName}`, `${name} at six zooms on ${fxName}`);
for (const [fx, fxName] of FX.slice(0, 2)) for (const [id, name] of THEMES.slice(0, 2)) fig(`colour3-${id}-${fx}.png`, `${name}, ${fxName}: density (top row), one colour per cell raw (middle), one colour per cell tuned (bottom); whole patch, 2.7 and 9 px`, `${name} colour sources on ${fxName}`);
const ol = document.getElementById('qlist');
for (const [q, why] of QUESTIONS) { const li = document.createElement('li'); li.innerHTML = `<b></b> <span class="dim"></span>`; li.querySelector('b').textContent = q; li.querySelector('span').textContent = why; ol.append(li); }
