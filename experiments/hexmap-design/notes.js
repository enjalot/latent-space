/** notes: the page's closing sections (contact sheets, decisions for the owner). Plain data; edit freely. */
const SHOTS = new URL('../data/hexmap-design/shots/', location.href).href;
const THEMES = [['current', 'Current'], ['deep-field', 'Deep field'], ['board', 'Board'], ['atlas', 'Atlas'], ['atlas-dark', 'Atlas dark']];

export const QUESTIONS = [
  ['Far out, what colour is a cell?', 'Current: its pictures\' average colour (a speckle of many colours). Deep field: how many pictures it holds, as light. Board: its family\'s colour. Atlas: neutral land with a density tint. You asked for few colours; only Current has many.'],
  ['Is the space between cells empty, or does it carry the count?', 'Production makes the gap the count glow, which is also the light fill you disliked. The three directions keep the gap plain (black, grout, white) and show count elsewhere: as light (Deep field), print tone and pips (Board), a tint and a count pill (Atlas).'],
  ['Should brightness for count stay on the pictures?', 'Production darkens sparse cells\' thumbnails too. All three directions switch it off once pictures show.'],
  ['How should a highlighted cell look when its own pictures are grey?', 'Added Prelinger stills and engravings under the year filter are grey, so "lit keeps its colours" fails in production. Directions use an outline and a tint (amber, red ink, blue).'],
  ['Should something be named at every zoom?', 'Production leaves 4 to 5.5 px unnamed (family names end, region names not yet started). The directions cross-fade.'],
  ['When do pictures arrive, and in one step or gradually?', 'Production: all at once at 14 px, with region names ending at the same zoom. Directions: a fade over 14 to 26 px, names leaving later (24 to 34 px), Deep field entering desaturated.'],
  ['What should a cell\'s count look like near in?', 'Nothing (Current, Board until 90 px), pips (Board), a zero-padded readout with coordinates (Deep field), a small pill (Atlas).'],
  ['How do family borders look, if at all?', 'Production has none (switched off as too busy). Board draws national borders at sea, dashed with a band of each country\'s colour; Deep field dashed sector lines; Atlas a dashed administrative hairline. All three use the same baked shape: family land grown four cells, split at mid-water.'],
  ['Regions never touch on this map (one-cell straits at most). Is the coast the region border?', 'All directions treat it that way. If regions should touch one day, the region border needs its own style.'],
  ['One direction, or a mix?', 'For example Atlas typography and highlight with Board\'s tiles and borders, or Deep field\'s density light far out with Atlas near in. The tweak panel and theme files make a mix a short edit.'],
];

const sheets = document.getElementById('sheets');
for (const [id, name] of THEMES) for (const [fx, fxName] of [['monet', 'photos'], ['bl1m', 'engravings']]) {
  const f = document.createElement('figure');
  f.innerHTML = `<figcaption>${name}, ${fxName}</figcaption><a href="${SHOTS}contact-${id}-${fx}.png" target="_blank"><img loading="lazy" src="${SHOTS}contact-${id}-${fx}.png" alt="${name} at six zooms on ${fxName}"></a>`;
  f.querySelector('img').onerror = () => { f.querySelector('a').replaceWith(Object.assign(document.createElement('p'), { className: 'dim', textContent: 'Not generated yet.' })); };
  sheets.append(f);
}
const ol = document.getElementById('qlist');
for (const [q, why] of QUESTIONS) { const li = document.createElement('li'); li.innerHTML = `<b></b> <span class="dim"></span>`; li.querySelector('b').textContent = q; li.querySelector('span').textContent = why; ol.append(li); }
