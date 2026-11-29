/** The measured-legibility tables on techniques.html, from data/ocr-summary.json (tools/ocr_score.py). */
const VIEW = { turn0: 'face-on', turn30: 'turned 30°', turn60: 'turned 60°', turn75: 'turned 75°', lean60: 'leaned back 60°' };
const RUN = { base: 'plain dark and light grounds', 'busy-none': 'on pictures', 'busy-halo': 'pictures + halo', 'busy-plate': 'pictures + plate', 'dark-weight': 'dark, weight +0.02', 'dark-gamma': 'dark, gamma 1.6' };
export function render(j, el) {
  const names = Object.fromEntries((window.lab?.tiles || []).map(t => [t.tech.id, t.tech.name])), base = j.runs.base, cell = c => (c.smallest ? `${c.smallest} px` : 'over 24');
  let h = `<table class="num"><tr><th>smallest readable capitals</th>${base.views.map(v => `<th>${VIEW[v]}</th>`).join('')}<th>characters right at 6 / 8 / 10 px, turned 60°</th></tr>`;
  for (const id of base.techniques) { const t = base.table[id]; h += `<tr><td>${names[id] || id}</td>${base.views.map(v => `<td>${cell(t[v])}</td>`).join('')}<td>${['6', '8', '10'].map(c => Math.round(t.turn60.accuracy[c] * 100) + '%').join(' / ')}</td></tr>`; }
  h += `</table><p class="note">${base.rows_per_cell} rows behind every cell (3 title sets × dark and light ground), each row 40 to 110 characters. Reader: ${j.reader}. Threshold: ${Math.round(j.threshold * 100)}% of letters and digits right, at this size and every larger one.</p>`;
  const tricks = Object.keys(j.runs).filter(k => k !== 'base'), ids = ['canvas-44-mip', 'sdf-1', 'msdf-uniform', 'msdf-uniform-4', 'msdf-24'];
  h += `<h3 style="font-weight:normal">What the legibility tricks buy</h3><table class="num"><tr><th>technique</th>${tricks.map(k => `<th>${RUN[k] || k}</th>`).join('')}</tr>`;
  for (const id of ids) h += `<tr><td>${names[id] || id}</td>${tricks.map(k => { const t = j.runs[k].table[id]; return `<td>${cell(t.turn0)} · ${cell(t.turn60)}</td>`; }).join('')}</tr>`;
  h += `</table><p class="note">Each cell: smallest readable capitals face-on · turned 60°, ${j.runs[tricks[0]]?.rows_per_cell} rows behind each. For the dark ground without tricks see the first table (it mixes dark and light).</p>`;
  el.innerHTML = h;
}
