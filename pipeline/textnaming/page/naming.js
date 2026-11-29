// The naming gallery: one page, static data. State lives in S; every render writes into boxes of fixed size.
const S = { ds: null, lv: 'fine', top: 0, sub: 0, sel: null, arms: new Set(), data: {} };
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const pct = (x, d = 0) => (x == null ? '·' : (100 * x).toFixed(d));
const DSNAME = { openalex: 'OpenAlex (paper titles)', wikipedia: 'Wikipedia (passages)' };
const LVNAME = { fine: 'Fine nodes', sub: 'Sub-containers', top: 'Containers' };
const DEFAULT = ['B0T', 'B1', 'B2', 'B3', 'B3mix', 'B4', 'FINAL'];

function pills(el, items, cur, on, multi) {
  const lbl = el.querySelector('.lbl'); el.textContent = ''; el.appendChild(lbl);
  for (const [k, text, title] of items) {
    const b = document.createElement('button'); b.className = 'pill'; b.textContent = text; if (title) b.title = title;
    b.setAttribute('aria-pressed', multi ? cur.has(k) : cur === k); b.onclick = () => on(k); el.appendChild(b);
  }
}

function col(D) {
  const cands = [D.arms.find((a) => a.key === 'FINAL'), D.arms.find((a) => a.key === 'B3'), D.arms.find((a) => a.key === 'B2'), D.arms[0]].filter(Boolean);
  return cands[0].key;
}

function bar() {
  const D = S.data[S.ds];
  pills($('g-ds'), Object.keys(S.data).map((k) => [k, DSNAME[k]]), S.ds, (k) => { S.ds = k; S.top = 0; S.sub = 0; S.sel = null; pickArms(); render(); });
  pills($('g-lv'), Object.keys(LVNAME).map((k) => [k, LVNAME[k]]), S.lv, (k) => { S.lv = k; render(); });
  pills($('g-arm'), D.arms.map((a) => [a.key, a.key, a.label]), S.arms, (k) => { S.arms.has(k) ? S.arms.delete(k) : S.arms.add(k); render(); }, true);
  const ref = col(D);
  pills($('g-top'), D.tree.map((t, i) => [i, (D.names[ref].top[t.id] || ['?'])[0], `${t.size.toLocaleString()} items`]), S.top, (k) => { S.top = k; S.sub = 0; S.sel = null; render(); });
}

function pickArms() { const D = S.data[S.ds]; S.arms = new Set(D.arms.map((a) => a.key).filter((k) => DEFAULT.includes(k))); }

function scores() {
  const D = S.data[S.ds], sc = D.scores.arms || {}, lv = S.lv;
  const cols = [
    ['Picked right, sign', (r) => r.judge_name && r.judge_name.accuracy, 1, 'hi'], ['Picked right, long line', (r) => r.judge_long && r.judge_long.accuracy, 1, 'hi'], ['Picked right, sign + key terms', (r) => r.judge_kw && r.judge_kw.accuracy, 1, 'hi'],
    ['Reads as a name', (r) => r.readable && r.readable.yes, 0, 'hi'], ['Label: same', (r) => r.label_agree && r.label_agree.same, 0, 'hi'], ['Label: same or related', (r) => r.label_agree && r.label_agree.related_or_same, 0, 'hi'],
    ['Same as a sibling', (r) => r.dup_sibling_exact, 1, 'lo'], ['Near a sibling', (r) => r.dup_sibling_near, 1, 'lo'], ['Repeated anywhere', (r) => r.dup_overall_exact, 1, 'lo'],
    ['Equals parent', (r) => r.parent_equal, 1, 'lo'], ['Holds parent words', (r) => r.parent_contained, 1, 'lo'], ['Over 24 chars', (r) => r.over24, 1, 'lo'],
  ];
  let h = '<table><tr><th>Arm</th>' + cols.map((c) => `<th>${c[0]} %</th>`).join('') + '<th>Chars median</th><th>Words mean</th><th>Calls / 1,000</th><th>Tokens in / 1,000</th><th>$ / 1,000</th><th>Call s / 1,000</th></tr>';
  const rows = D.arms.filter((a) => sc[a.key] && sc[a.key][lv]);
  const best = cols.map((c) => { const v = rows.map((a) => c[1](sc[a.key][lv])).filter((x) => x != null); return v.length ? (c[3] === 'hi' ? Math.max(...v) : Math.min(...v)) : null; });
  for (const a of rows) {
    const r = sc[a.key][lv], c = (r.cost || {}).per_1000_nodes || {};
    h += `<tr><td title="${esc(a.label)}">${esc(a.label)}</td>` + cols.map((cdef, i) => { const v = cdef[1](r); return `<td class="${v != null && v === best[i] ? 'best' : ''}">${pct(v, cdef[2])}</td>`; }).join('')
      + `<td>${r.chars_median}</td><td>${r.words_mean}</td><td class="dimv">${c.calls ?? '·'}</td><td class="dimv">${c.tokens_in != null ? Math.round(c.tokens_in / 1000) + 'K' : '·'}</td><td>${c.usd != null ? c.usd.toFixed(3) : '·'}</td><td class="dimv">${c.call_seconds ?? '·'}</td></tr>`;
  }
  const ce = (D.scores.ceiling || {})[lv];
  if (ce) h += `<tr><td class="dimv" title="each held-out item sent to the option whose mean vector is nearest: no names involved">vectors alone (no names)</td><td class="dimv">${pct(ce.accuracy, 1)}</td>` + '<td class="dimv">·</td>'.repeat(cols.length + 5) + '</tr>';
  $('scores').innerHTML = h + '</table>';
  const n = (D.scores.nodes || {})[lv], j = rows.length && sc[rows[0].key][lv].judge_name;
  $('score-note').textContent = `${LVNAME[lv].toLowerCase()}: ${n ? n.toLocaleString() : '?'} nodes in 12 containers; judge panel ${j ? j.n.toLocaleString() : '?'} held-out items, chance 20%, one standard error about 1.4 points`;
  const st = D.scores.stability || {};
  $('stab').textContent = Object.keys(st).length ? 'Stability (fine nodes renamed from a second sample of titles): ' + Object.entries(st).map(([k, v]) => `${k}: ${pct(v.identical)}% identical, ${pct(v.same_meaning)}% same meaning by the judge (${v.n} nodes)`).join('; ') + '.' : '';
}

function grid(el, rows, lv, first, onClick, selId) {
  const D = S.data[S.ds], armsShown = D.arms.filter((a) => S.arms.has(a.key));
  let h = `<div class="grid" style="grid-template-columns: 150px repeat(${armsShown.length}, minmax(0, 1fr))"><div class="hd">${first}</div>` + armsShown.map((a) => `<div class="hd" title="${esc(a.label)}">${esc(a.label)}</div>`).join('');
  for (const n of rows) {
    const on = selId === n.id ? ' on' : '';
    h += `<div class="row0${on}" data-id="${n.id}"><b>#${n.id}</b><br>${n.size.toLocaleString()} items</div>`;
    for (const a of armsShown) {
      const v = (D.names[a.key][lv] || {})[n.id];
      h += v ? `<div class="${on}" data-id="${n.id}"><div class="nm${v[0].length > 24 ? ' over' : ''}" title="${esc(v[0])}${v[3] ? ' (before the top-down pass: ' + esc(v[3]) + ')' : ''}">${esc(v[0])}</div><div class="lg" title="${esc(v[1])}">${esc(v[1])}</div></div>` : `<div class="${on}" data-id="${n.id}"><div class="lg">(no name)</div></div>`;
    }
  }
  el.innerHTML = h + '</div>';
  el.querySelectorAll('[data-id]').forEach((d) => { d.onclick = () => onClick(+d.dataset.id); });
}

function tree() {
  const D = S.data[S.ds], t = D.tree[S.top], sub = t.subs[S.sub] || t.subs[0];
  grid($('toprow'), [t], 'top', 'Container', () => { S.sel = ['top', t]; sel(); }, null);
  grid($('subs'), t.subs, 'sub', 'Sub-container', (id) => { S.sub = t.subs.findIndex((s) => s.id === id); S.sel = ['sub', t.subs[S.sub]]; tree(); }, sub.id);
  grid($('fine'), sub.fine, 'fine', 'Fine node', (id) => { S.sel = ['fine', sub.fine.find((f) => f.id === id)]; tree(); }, S.sel && S.sel[0] === 'fine' ? S.sel[1].id : null);
  $('tree-note').textContent = `container #${t.id}: ${t.size.toLocaleString()} items, ${t.subs.length} sub-containers, ${t.subs.reduce((a, s) => a + s.fine.length, 0)} fine nodes. A wavy underline marks a sign over 24 characters.`;
  $('fine-note').textContent = `of sub-container #${sub.id}: ${sub.fine.length}`;
  if (!S.sel) S.sel = ['sub', sub];
  sel();
}

function sel() {
  const D = S.data[S.ds], [lv, n] = S.sel;
  $('sel-note').textContent = `${LVNAME[lv].toLowerCase().replace(/s$/, '')} #${n.id}, ${n.size.toLocaleString()} items: sample ${S.ds === 'openalex' ? 'titles' : 'passages'}, then each arm's sign, long line and icon hint`;
  const names = D.arms.filter((a) => S.arms.has(a.key)).map((a) => { const v = (D.names[a.key][lv] || {})[n.id]; return `<span class="k">${esc(a.label)}</span><span class="v" title="${v ? esc(v[1]) : ''}">${v ? `${esc(v[0])} <i>· ${esc(v[1])}${v[2] && v[2].length ? ' · icons: ' + esc(v[2].join(', ')) : ''}</i>` : '·'}</span>`; }).join('');
  $('sel').innerHTML = `<ul>${(n.titles || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul><div class="a">${names}</div>`;
}

function render() {
  bar(); scores(); tree();
  const D = S.data[S.ds], f = D.final, fa = D.scores.full && D.scores.full.arms && D.scores.full.arms.FINAL;
  let t = f ? `Delivered names: ${f.note}.` : 'The full-hierarchy run is not finished; the columns above are the comparison subtree only.';
  if (fa) t += ' Judged on a panel over the whole hierarchy, sign picked right: ' + ['fine', 'sub', 'top'].map((lv) => fa[lv] && fa[lv].judge_name ? `${LVNAME[lv].toLowerCase()} ${pct(fa[lv].judge_name.accuracy, 1)}%` : '').filter(Boolean).join(', ') + '.';
  $('foot').textContent = t;
}

(async () => {
  const list = await (await fetch('datasets.json')).json();
  for (const ds of list) S.data[ds] = await (await fetch(`data-${ds}.json`)).json();
  S.ds = list[0]; pickArms(); render();
})();
