// Pack page: the live demo (real tiles through texttiles.js) and the report (tables and charts from data.js).
import { TextTiles } from './texttiles.js';
import { report } from './report.js';

const DATA = '/hunt-lab/data/text/pack/tiles/';
const WORLDS = [
  { id: 'world-openalex-v1', label: 'OpenAlex, official bundle' },
  { id: 'openalex-interim', label: 'OpenAlex, larger cells' },
  { id: 'world-wikipedia-v1', label: 'Wikipedia, official bundle' },
  { id: 'wikipedia-standin', label: 'Wikipedia, stand-in cut' },
];
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
export const fmtB = (b) => (b == null ? '' : b < 1000 ? `${Math.round(b)} B` : b < 1e6 ? `${(b / 1e3).toFixed(b < 1e4 ? 2 : 1)} KB` : b < 1e9 ? `${(b / 1e6).toFixed(b < 1e7 ? 2 : 1)} MB` : `${(b / 1e9).toFixed(2)} GB`);
const HUES = [38, 12, 200, 160, 280, 330, 90, 230];
const iconColor = (id) => `hsl(${HUES[id % HUES.length]} 38% ${38 + (id * 7) % 18}%)`;

const KINDS = ['manifest.json', 'cells', 'previews', 'titles', 'labels.json', 'records', 'passage index', 'passages'];
const KIND_LABEL = { 'manifest.json': 'before flight: names of containers', cells: 'enter: the container\'s cells', previews: 'approach: preview lines (by range)', titles: 'peek: a cell\'s items', 'labels.json': 'label names (once)', records: 'open: records of a cell', 'passage index': 'open: passage index page', passages: 'open: passage block' };
let tt, man, world, top, tier = 'whole', counters, built = [], sel = { cell: -1, item: -1 }, token = 0;

function resetCounters() { counters = Object.fromEntries(KINDS.map((k) => [k, { n: 0, bytes: 0, ms: null }])); drawCounters(); $('log').tBodies[0].innerHTML = Array(6).fill('<tr><td>&nbsp;</td><td></td><td></td><td></td><td></td></tr>').join(''); }
function drawCounters() {
  let n = 0, b = 0; const rows = KINDS.filter((k) => man ? (man.kind === 'passages' ? k !== 'records' : !k.startsWith('passage')) : true).slice(0, 7).map((k) => { const c = counters[k]; n += c.n; b += c.bytes; return `<tr><td>${KIND_LABEL[k]}</td><td class="r">${c.n}</td><td class="r">${c.n ? fmtB(c.bytes) : ''}</td><td class="r">${c.ms == null ? '' : c.ms.toFixed(0)}</td></tr>`; });
  while (rows.length < 6) rows.push('<tr><td>&nbsp;</td><td></td><td></td><td></td></tr>');
  rows.push(`<tr><td style="color:var(--amber)">total</td><td class="r">${n}</td><td class="r">${fmtB(b)}</td><td></td></tr>`); $('counters').tBodies[0].innerHTML = rows.join('');
  window.demoStats = { requests: n, bytes: b };
}
function onfetch(e) {
  const c = counters[e.what] || (counters[e.what] = { n: 0, bytes: 0, ms: null }); c.n++; c.bytes += e.bytes; c.ms = e.ms; drawCounters();
  const tb = $('log').tBodies[0]; tb.deleteRow(0); const r = tb.insertRow(); r.innerHTML = `<td>${esc(e.what)}</td><td>${esc(e.path)}</td><td class="r">${e.range ? e.range[0] + '–' + (e.range[1] - 1) : 'whole'}</td><td class="r">${fmtB(e.bytes)}</td><td class="r">${e.ms.toFixed(0)}</td>`;
}

async function setWorld(w) {
  world = w; for (const b of $('g-world').querySelectorAll('button')) b.setAttribute('aria-pressed', b.dataset.world === w.id);
  tt = new TextTiles(DATA + w.id + '/', { previews: tier }); tt.onfetch = onfetch; man = null; resetCounters(); window.tt = tt;
  man = await tt.open(); built = man.tops.pv.map((v, i) => (v == null ? -1 : i)).filter((i) => i >= 0); drawCounters();
  await setTop(built.includes(75) ? 75 : built[0]);
}
async function setTop(t) {
  top = t; sel = { cell: -1, item: -1 }; const my = ++token; const T = man.tops;
  $('topname').textContent = `${t}. ${T.name[t]}`; $('h-cells').textContent = `${T.name[t]}`; $('peek').innerHTML = '<div class="empty">Click a cell on the left: its items arrive as one byte range of the container\'s titles pack.</div>'; $('rec').innerHTML = '<div class="empty">Click an item in the list: the rest of its record arrives as one more range.</div>'; $('h-peek').textContent = 'click a cell'; $('h-rec').textContent = 'click an item';
  $('caption').textContent = `${man.dataset}: ${man.items.toLocaleString()} items, ${man.counts.top} containers, ${man.counts.sub.toLocaleString()} sub-containers, ${man.counts.cell.toLocaleString()} cells. This container: ${T.items[t].toLocaleString()} items in ${T.cells[t].toLocaleString()} cells; previews ${fmtB(T.pv[t])}, titles pack ${fmtB(T.tt[t])}${T.rc[t] ? ', records pack ' + fmtB(T.rc[t]) : ''}.`;
  const c = await tt.container(t); if (my !== token) return;
  const html = [];
  for (let s = 0; s < c.preview.length; s++) {
    html.push(`<div class="subhd">${esc(man.subs.name[c.subId(s)])} · ${(c.subStart[s + 1] - c.subStart[s])} cells</div><div class="cells" data-sub="${s}">`);
    for (let i = c.subStart[s]; i < c.subStart[s + 1]; i++) html.push(`<button class="cell" data-cell="${i}" aria-pressed="false"><div class="n"><span class="ic" style="background:${iconColor(c.icon[i])}"></span><b>${esc(c.name[i])}</b><i>${c.count[i]}</i></div><div class="l"></div><div class="l"></div><div class="l"></div></button>`);
    html.push('</div>');
  }
  $('cells').innerHTML = html.join(''); $('cells').scrollTop = 0;
  const fill = async (s) => { const lines = await tt.previews(t, s); if (my !== token) return; const el = $('cells').querySelector(`.cells[data-sub="${s}"]`); if (!el || el.dataset.done) return; el.dataset.done = 1; [...el.children].forEach((b, k) => { const ls = b.querySelectorAll('.l'); (lines[k] || []).forEach((x, j) => { if (ls[j]) ls[j].textContent = x; }); }); };
  if (tier === 'whole') for (let s = 0; s < c.preview.length; s++) fill(s);
  else { const io = new IntersectionObserver((es) => { for (const e of es) if (e.isIntersecting) { io.unobserve(e.target); fill(+e.target.dataset.sub); } }, { root: $('cells'), rootMargin: '200px' }); for (const el of $('cells').querySelectorAll('.cells')) io.observe(el); }
}
async function peek(cell) {
  const my = ++token; sel = { cell, item: -1 }; for (const b of $('cells').querySelectorAll('.cell[aria-pressed="true"]')) b.setAttribute('aria-pressed', 'false');
  const btn = $('cells').querySelector(`.cell[data-cell="${cell}"]`); if (btn) btn.setAttribute('aria-pressed', 'true');
  const c = await tt.container(top); const [list, L] = await Promise.all([tt.titles(top, cell), tt.labels()]); if (my !== token) return;
  $('h-peek').textContent = `${c.name[cell]} · ${list.n} items`; const html = [];
  for (let i = 0; i < list.n; i++) html.push(list.kind === 'titles'
    ? `<button class="row" data-item="${i}" aria-pressed="false"><div class="a">${esc(list.title[i] || '(no title)')}</div><div class="b">${list.year(i) || ''} · ${esc(L.topic[list.topic(i)])}</div></button>`
    : `<button class="row" data-item="${i}" aria-pressed="false"><div class="a"><b>${esc(list.title(i))}</b> ${esc(list.snippet[i])}</div><div class="b">passage ${list.chunk[i] + 1} of the article</div></button>`);
  $('peek').innerHTML = html.join(''); $('peek').scrollTop = 0;
}
async function openItem(i) {
  const my = ++token; for (const b of $('peek').querySelectorAll('.row[aria-pressed="true"]')) b.setAttribute('aria-pressed', 'false');
  const btn = $('peek').querySelector(`.row[data-item="${i}"]`); if (btn) btn.setAttribute('aria-pressed', 'true');
  const r = await tt.record(top, sel.cell, i); if (my !== token) return; $('h-rec').textContent = r.title || '(no title)';
  $('rec').innerHTML = r.passage == null
    ? `<div class="rec"><h4>${esc(r.title || '(no title)')}</h4><dl><dt>year</dt><dd>${r.year || 'unknown'}</dd><dt>type</dt><dd>${esc(r.type)}</dd><dt>field</dt><dd>${esc(r.field)}</dd><dt>subfield</dt><dd>${esc(r.subfield)}</dd><dt>topic</dt><dd>${esc(r.topic)}</dd><dt>link</dt><dd>${r.link ? `<a href="${esc(r.link)}" target="_blank" rel="noopener">${esc(r.doi)}</a>` : 'no DOI on record'}</dd></dl></div>`
    : `<div class="rec"><h4>${esc(r.title)}</h4><dl><dt>passage</dt><dd>${r.chunk + 1} of the article</dd><dt>link</dt><dd><a href="${esc(r.link)}" target="_blank" rel="noopener">${esc(decodeURIComponent(r.link.split('/wiki/')[1]))}</a></dd></dl><div class="ctx">${esc(r.before.slice(-700))}<mark>${esc(r.own)}</mark><mark class="tail">${esc(r.tail)}</mark>${esc(r.after.slice(r.tail.length, r.tail.length + 700))}</div></div>`;
  $('rec').scrollTop = 0; const m = $('rec').querySelector('mark'); if (m && r.before) $('rec').scrollTop = Math.max(0, m.offsetTop - 150);
}

$('cells').addEventListener('click', (e) => { const b = e.target.closest('.cell'); if (b) peek(+b.dataset.cell); });
$('peek').addEventListener('click', (e) => { const b = e.target.closest('.row'); if (b) openItem(+b.dataset.item); });
$('prev').onclick = () => setTop(built[(built.indexOf(top) - 1 + built.length) % built.length]);
$('next').onclick = () => setTop(built[(built.indexOf(top) + 1) % built.length]);
$('reset').onclick = () => setWorld(world);
for (const b of $('g-tier').querySelectorAll('button')) b.onclick = () => { tier = b.dataset.tier; for (const x of $('g-tier').querySelectorAll('button')) x.setAttribute('aria-pressed', x === b); setWorld(world); };

report($('report'), window.PACK || {}, fmtB);
// worlds that exist on the server get a pill
(async () => {
  const have = WORLDS.filter((w) => ((window.PACK || {}).worlds || []).includes(w.id));   // worlds on disk when the page was deployed
  for (const b of $('g-world').querySelectorAll('button')) { const w = have.find((x) => x.id === b.dataset.world); if (w) { b.disabled = false; b.onclick = () => setWorld(w); } }
  if (have.length) await setWorld(have[0]); else $('caption').textContent = 'no built world found under ' + DATA;
  window.demoReady = true;
})();
window.demo = { peek, openItem, setTop, setWorld: (id) => setWorld(WORLDS.find((w) => w.id === id)) };
