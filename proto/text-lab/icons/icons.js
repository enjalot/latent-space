// Icons gallery for the text worlds study. Static: reads data/page.json (built by pipeline/icons/build_page.py) and the
// baked atlas under atlas/. No network beyond this folder.
import * as THREE from 'three';

const $ = (s, el = document) => el.querySelector(s), $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const INK = '#efe6d2', DIM = '#a9a394', AMBER = '#f6c98b';
const DOM = { Physical: '#7fa6c9', Life: '#8fb58a', Health: '#d98f7a', Social: '#c9a45c' };   // the only four hues on the page besides ink and amber
const PER_PAGE = 6;
const state = { rds: 'openalex', rlv: 'sub', level: 'l1', filter: 'all', page: 0, arm: 'dedupe.pool', atlas: 'msdf', turn: 35 };
let D, manifest, R;

const icon = (i, px, color = INK) => i == null || i < 0 ? '' : `<svg viewBox="0 0 1000 1000" width="${px}" height="${px}" aria-hidden="true"><path fill="${color}" d="${D.icons[i].d}"/></svg>`;
const pct = v => v == null ? '' : Math.round(100 * v) + '%';

// ---------- previews that need no drawing (all 84 x 50) ----------
const STOP = new Set(['and', 'of', 'the', 'in', 'for', 'to', 'on', 'a', 'an', 'with', 'by', 'from', 'at']);
function initials(name) {
  const w = name.split(/[^A-Za-z0-9]+/).filter(x => x && !STOP.has(x.toLowerCase()));
  return (w.length === 1 ? w[0].slice(0, 2) : w.slice(0, 3).map(x => x[0]).join('')).replace(/^./, c => c.toUpperCase());
}
const hash = s => { let h = 2166136261; for (const ch of s) h = Math.imul(h ^ ch.charCodeAt(0), 16777619); return h >>> 0; };
const svg = body => `<svg viewBox="0 0 84 50" aria-hidden="true">${body}</svg>`;
function monogram(c) {
  const t = initials(c.name), col = DOM[c.dom];
  return svg(`<rect x="0" y="46" width="84" height="4" fill="${col}"/><text x="42" y="35" text-anchor="middle" font-family="Georgia, serif" font-size="${t.length > 2 ? 26 : 30}" fill="${INK}" letter-spacing="1">${esc(t)}</text>`);
}
let pid = 0;
function swatch(c) {   // colour = one of four domains; pattern family = the field; pattern scale and angle = the largest subfield
  const col = DOM[c.dom], f = hash(c.field) % 4, h = hash(c.sh[0]?.[0] || c.name), s = 5 + (h % 3) * 2.5, a = [0, 30, 60, 90, 120, 150][(h >>> 3) % 6], id = 'p' + (pid++);
  const shape = [`<path d="M0 0H${s}" stroke="${col}" stroke-width="${s * .45}"/>`, `<circle cx="${s / 2}" cy="${s / 2}" r="${s * .26}" fill="${col}"/>`,
    `<path d="M0 0H${s}M0 0V${s}" stroke="${col}" stroke-width="${s * .3}"/>`, `<path d="M0 ${s / 2}Q${s / 4} 0 ${s / 2} ${s / 2}T${s} ${s / 2}" stroke="${col}" stroke-width="${s * .22}" fill="none"/>`][f];
  return svg(`<defs><pattern id="${id}" width="${s}" height="${s}" patternUnits="userSpaceOnUse" patternTransform="rotate(${a})">${shape}</pattern></defs><rect width="84" height="50" fill="url(#${id})"/><rect x="0" y="0" width="7" height="50" fill="${col}"/>`);
}
function ring(c) {
  let a0 = -Math.PI / 2, out = `<circle cx="42" cy="25" r="17" fill="none" stroke="#ffffff14" stroke-width="9"/>`;
  c.sh.slice(0, 4).forEach(([, share], i) => {
    const a1 = a0 + share * 2 * Math.PI - .05, p = a => [42 + 17 * Math.cos(a), 25 + 17 * Math.sin(a)], [x0, y0] = p(a0), [x1, y1] = p(a1);
    if (share > .02) out += `<path d="M${x0.toFixed(1)} ${y0.toFixed(1)}A17 17 0 ${share > .5 ? 1 : 0} 1 ${x1.toFixed(1)} ${y1.toFixed(1)}" fill="none" stroke="${AMBER}" stroke-opacity="${[1, .68, .44, .28][i]}" stroke-width="9"/>`;
    a0 += share * 2 * Math.PI;
  });
  return svg(out + `<text x="42" y="29" text-anchor="middle" font-size="10" fill="${INK}" font-family="Georgia, serif">${Math.round(100 * (c.sh[0]?.[1] || 0))}</text>`);
}
function bars(c) {
  const m = Math.max(.01, c.sh[0]?.[1] || 0);
  return svg(c.sh.slice(0, 5).map(([, share], i) => `<rect x="6" y="${5 + i * 8.6}" width="${(72 * share / m).toFixed(1)}" height="5.4" rx="1" fill="${AMBER}" fill-opacity="${[1, .7, .5, .36, .26][i]}"/>`).join(''));
}
function wordshape(c) {   // each letter becomes a block: tall for ascenders and capitals, low for descenders. The silhouette of the name, readable as a shape when the letters are not
  const words = c.name.split(/\s+/).slice(0, 6), lines = [[]]; let w = 0;
  for (const wd of words) { if (w + wd.length > 13 && lines[lines.length - 1].length && lines.length < 3) { lines.push([]); w = 0; } lines[lines.length - 1].push(wd); w += wd.length + 1; }
  const u = Math.min(5.4, 76 / Math.max(...lines.map(l => l.join(' ').length))), lh = 46 / lines.length; let out = '';
  lines.forEach((l, li) => { let x = 4; const base = (li + .72) * lh + 2, xh = Math.min(8, lh * .42);
    for (const ch of l.join(' ')) { if (ch !== ' ') { const up = /[A-Zbdfhklt0-9]/.test(ch), down = /[gjpqy]/.test(ch); out += `<rect x="${x.toFixed(1)}" y="${(base - xh - (up ? xh * .7 : 0)).toFixed(1)}" width="${(u * .82).toFixed(1)}" height="${(xh + (up ? xh * .7 : 0) + (down ? xh * .6 : 0)).toFixed(1)}" rx=".8" fill="${INK}" fill-opacity=".86"/>`; } x += u; } });
  return svg(out);
}
function toc(c) {   // the names of what is inside, as five very small lines with a tick for their share
  return svg(c.toc.slice(0, 5).map(([t, share], i) => `<rect x="3" y="${4.6 + i * 9}" width="${Math.max(1.5, 12 * share / Math.max(.01, c.toc[0][1])).toFixed(1)}" height="4" fill="${AMBER}" fill-opacity=".8"/><text x="18" y="${8.6 + i * 9}" font-size="6.2" fill="${INK}" font-family="Helvetica, Arial, sans-serif">${esc(t.slice(0, 24))}</text>`).join(''));
}
// a typographic sign of the field, for fields with no object to draw
const FIELD_GLYPH = { 'Mathematics': '∑', 'Economics, Econometrics and Finance': '%', 'Arts and Humanities': '¶', 'Social Sciences': '§', 'Business, Management and Accounting': '¤', 'Decision Sciences': 'σ', 'Psychology': 'ψ', 'Computer Science': 'λ', 'Physics and Astronomy': 'ℏ', 'Chemistry': '⇌', 'Engineering': '∠', 'Medicine': '℞' };
function fieldglyph(c) {
  const g = FIELD_GLYPH[c.field] || '·', t = initials(c.name);
  return svg(`<text x="24" y="37" text-anchor="middle" font-family="Georgia, 'Times New Roman', serif" font-size="34" fill="${DOM[c.dom]}">${esc(g)}</text><text x="60" y="34" text-anchor="middle" font-family="Georgia, serif" font-size="20" fill="${INK}">${esc(t)}</text>`);
}
const REPS = [['monogram', monogram], ['field swatch', swatch], ['share ring', ring], ['share bars', bars], ['word shape', wordshape], ['contents', toc]];

// ---------- cards ----------
const clustersNow = () => { const L = D.levels[state.level]; return L.clusters.filter(c => state.filter === 'all' || (state.filter === 'abstract' ? c.abs : L.failIds.includes(c.id))); };
function cell(c, arm, label) {
  const p = c.p[arm];
  if (!p) return `<div class="cell"><div class="ic"></div><i class="na"></i><span>${esc(label)}</span></div>`;
  return `<div class="cell${arm === state.arm ? ' sel' : ''}" title="${esc(D.armLabels[arm] || arm)}: ${esc(p[1] >= 0 ? D.icons[p[1]].name + ' + ' : '')}${esc(D.icons[p[0]].name)}"><div class="ic">${icon(p[0], 30)}${p[1] >= 0 ? `<span class="m">${icon(p[1], 15, AMBER)}</span>` : ''}</div><i class="${p[5] === 1 ? 'ok' : p[5] === 0 ? '' : 'na'}"></i><span>${esc(label)}</span></div>`;
}
function card(c) {
  const p = c.p[state.arm];
  const face = p ? icon(p[0], 96) + (p[1] >= 0 ? `<span class="mod">${icon(p[1], 30, AMBER)}</span>` : '') : `<span style="color:${DIM};font-size:13px">no pick</span>`;
  const picked = p ? `${esc(p[1] >= 0 ? D.icons[p[1]].name + ' + ' : '')}${esc(D.icons[p[0]].name)} · ${esc(D.icons[p[0]].src)} · judge: relevance ${p[3] >= 0 ? p[3] : '–'}/3, ${p[5] === 1 ? 'guessed' : p[5] === 0 ? 'missed' : 'not asked'} among siblings` : '';
  return `<div class="card"><div class="why">${esc(c.field)} · ${c.size.toLocaleString()} works</div><div class="name">${esc(c.name)}</div><div class="terms">${esc(c.terms.join(' · '))}</div>
<div class="top"><div class="face">${face}</div><div class="reps">${REPS.map(([n, f]) => `<div class="rep">${f(c)}<span>${n}</span></div>`).join('')}</div></div>
<div class="picked">${picked}</div>
<div class="rowlbl">every source, picked by embedding similarity</div><div class="strip">${D.srcArms.map(([a, l]) => cell(c, a, l)).join('')}</div>
<div class="rowlbl">picking methods</div><div class="strip">${D.methodArms.map(([a, l]) => cell(c, a, l)).join('')}</div></div>`;
}
function renderCards() {
  const all = clustersNow(), pages = Math.max(1, Math.ceil(all.length / PER_PAGE)); state.page = Math.min(state.page, pages - 1);
  const shown = all.slice(state.page * PER_PAGE, (state.page + 1) * PER_PAGE);   // a short last page is padded with empty cards so nothing below moves
  $('#grid').innerHTML = shown.map(card).join('') + '<div class="card" style="visibility:hidden"></div>'.repeat(PER_PAGE - shown.length);
  $('#pageno').textContent = `${state.page + 1} / ${pages}`; $('#loading').style.display = 'none';
  const s = D.scores[state.level], r = s.arms[state.arm] || {};
  $('#caption').textContent = `${D.levels[state.level].label}: ${all.length} of ${s.n} shown. Large preview: ${D.armLabels[state.arm] || state.arm}. Relevant icon for ${pct(r.coverage)} of clusters; ${pct(r.differs)} differ from all 5 nearest siblings; ${r.icons ?? '–'} distinct icons; guessed from the icon's name ${pct(r.guess_random)} against random clusters, ${pct(r.guess_sibling)} against siblings (chance 20%).`;
  if (world) world.setClusters(all.slice(state.page * PER_PAGE, state.page * PER_PAGE + 4));
}

// ---------- tables ----------
function renderScores() {
  const s = D.scores[state.level], rows = Object.entries(s.arms).sort((a, b) => (b[1].guess_sibling ?? -1) - (a[1].guess_sibling ?? -1));
  $('#scores-note').textContent = `Level: ${D.levels[state.level].label}, N = ${s.n} clusters, same clusters for every row. Coverage = share with an icon the judge rated 2 or 3 out of 3. Differs = share whose icon is not used by any of its 5 nearest siblings. Guess = the judge (Haiku) sees only the icon's name and five cluster names; random = four random others, sibling = four neighbours; chance is 20%. Seen = the judge is shown the drawing itself (fewer clusters, N in brackets). The judge reads names, so a set whose icon names are the subject words themselves (Material's "cardiology") scores higher here than its drawings deserve.`;
  $('#score-table').innerHTML = `<tr><th>source · method</th><th>coverage</th><th>relevance 0–3</th><th>differs from 5 nearest</th><th>distinct icons</th><th>guess, random</th><th>guess, sibling</th><th>abstract fields</th><th>other fields</th><th>seen (drawing)</th></tr>` +
    rows.map(([a, r]) => `<tr class="${a === state.arm ? 'best' : ''}"><td>${esc(D.armLabels[a] || a)}</td><td>${pct(r.coverage)}</td><td>${r.relevance ?? ''}</td><td>${pct(r.differs)}</td><td>${r.icons}</td><td>${pct(r.guess_random)}</td><td><span class="bar" style="width:${Math.round(60 * (r.guess_sibling || 0))}px"></span>${pct(r.guess_sibling)}</td><td>${pct(r.guess_sibling_abstract)}</td><td>${pct(r.guess_sibling_concrete)}</td><td>${r.seen != null ? pct(r.seen) + ' (' + r.seen_n + ')' : ''}</td></tr>`).join('');
  const bf = s.by_field[state.arm] || s.by_field['dedupe.pool'] || {}, fr = Object.entries(bf).sort((a, b) => a[1].guess_sibling - b[1].guess_sibling);
  $('#fails-note').textContent = D.failText;
  $('#field-table').innerHTML = `<tr><th>majority field of the cluster</th><th>clusters</th><th>guess, sibling</th><th>relevance 0–3</th></tr>` + fr.map(([f, r]) => `<tr><td>${esc(f)}</td><td>${r.n}</td><td><span class="bar" style="width:${Math.round(60 * r.guess_sibling)}px"></span>${pct(r.guess_sibling)}</td><td>${r.relevance}</td></tr>`).join('');
  const L = D.levels[state.level], by = new Map(L.clusters.map(c => [c.id, c]));
  $('#fail-grid').innerHTML = D.failures[state.level].slice(0, 12).map(f => { const c = by.get(f.id); return `<div class="fail"><div class="ic">${icon(f.icon, 44)}</div><div class="tx"><b>${esc(c.name)}</b>icon: “${esc(D.icons[f.icon].name)}” · relevance ${f.relevance}/3 · ${f.guess_random ? 'guessed' : 'missed'} vs random<br><span class="t1">${esc(c.terms[0] || '')}</span></div><div class="alt">${fieldglyph(c)}${swatch(c)}</div></div>`; }).join('');
}
function renderStatic() {
  const A = D.atlas;
  $('#atlas-note').textContent = A.note;
  $('#atlas-table').innerHTML = `<tr><th>atlas for</th><th>uses</th><th>distinct icons</th><th>distance field PNG</th><th>bitmap 64 PNG</th><th>bitmap 32 PNG</th><th>manifest JSON (gzip)</th><th>icon font</th></tr>` + A.sets.map(s => `<tr><td>${esc(s.label)}</td><td>${s.uses.toLocaleString()}</td><td>${s.distinct.toLocaleString()}</td><td>${kb(s.msdf)} · ${s.msdf_px}²</td><td>${kb(s.b64)}</td><td>${kb(s.b32)}</td><td>${kb(s.manifest)} (${kb(s.manifest_gz)})</td><td>${kb(s.font)}</td></tr>`).join('');
  $('#atlas-imgs').innerHTML = [['msdf.png', 'distance field atlas (three channels)'], ['bitmap64.png', 'bitmap atlas, 64 px cells']].map(([f, t]) => `<figure><img src="atlas/${A.shown}/${f}" alt="${t}" width="300" height="300"><figcaption>${t}</figcaption></figure>`).join('');
  const cov = D.coverage, S = D.survey;
  $('#source-table').innerHTML = `<tr><th>set</th><th>kind</th><th>icons</th><th>licence</th><th class="l">what the licence asks</th><th>OpenAlex subfields with a match</th><th>topics with a match</th><th>Wikipedia vital 1,000 with a match</th></tr>` +
    Object.entries(S).map(([k, s]) => `<tr><td>${esc(s.title)}</td><td>${esc(s.kind)}</td><td>${s.icons.toLocaleString()}</td><td>${esc(s.licence)}</td><td class="l">${esc(s.duty)}</td><td>${pct(cov['openalex subfields'][k]?.ge70)}</td><td>${pct(cov['openalex topics'][k]?.ge70)}</td><td>${pct(cov['wikipedia vital 1,000'][k]?.ge70)}</td></tr>`).join('');
  const C = D.concepts;
  $('#concepts').innerHTML = `<div></div>` + C.terms.map(t => `<div class="h">${esc(t)}</div>`).join('') + C.rows.map(r => `<div>${esc(r.title)}</div>` + r.cells.map(x => `<div class="ic" title="${esc(x.name)}">${x.img ? `<img src="${x.img}" alt="${esc(x.name)}" width="44" height="44" loading="lazy">` : icon(x.i, 38)}</div>`).join('')).join('');
  $('#credits').textContent = D.credits;
}
const kb = b => b >= 1048576 ? (b / 1048576).toFixed(1) + ' MB' : Math.round(b / 1024) + ' KB';

// ---------- real names ----------
function renderReal() {
  if (!R) return;
  const LV = { top: 'containers', sub: 'sub-containers', fine: 'fine nodes' }, rows = [];
  for (const [ds, X] of Object.entries(R.datasets)) for (const lv of ['top', 'sub', 'fine']) {
    const s = X.scores[lv], m = X.meta[lv];
    rows.push(`<tr class="${ds === state.rds && lv === state.rlv ? 'best' : ''}"><td>${ds} · ${LV[lv]}</td><td>${s.nodes.toLocaleString()}</td><td>${(m.by_method.model || 0).toLocaleString()} / ${((m.by_method.hint || 0) + (m.by_method['name match'] || 0)).toLocaleString()}</td><td>${s.panel}</td><td>${pct(s.coverage)}</td><td>${s.relevance}</td><td>${pct(m.collided_with_a_sibling_before / m.nodes)}</td><td>${pct(s.differs_all)}</td><td>${s.distinct_icons_all.toLocaleString()}</td><td>${pct(s.seen_sibling)} (${s.seen_n})</td><td>${s.model.seen_n ? pct(s.model.seen_sibling) + ' (' + s.model.seen_n + ')' : ''}</td><td>${s.hint.seen_n ? pct(s.hint.seen_sibling) + ' (' + s.hint.seen_n + ')' : ''}</td><td>${pct(s.fallback_all)}</td></tr>`);
  }
  $('#real-table').innerHTML = `<tr><th>dataset · level</th><th>nodes</th><th>picked by model / by hint</th><th>panel N</th><th>relevant icon</th><th>relevance 0–3</th><th>collided before de-duplication</th><th>differs from 5 nearest siblings (all nodes)</th><th>distinct icons</th><th>guessed from the drawing vs 4 siblings</th><th>… model picks</th><th>… hint picks</th><th>marked fallback</th></tr>` + rows.join('');
  $('#real-atlas').innerHTML = `<tr><th>atlas</th><th>icons</th><th>bitmap 64</th><th>bitmap 32</th><th>distance field</th><th>manifest (gzip)</th><th>containers-only: 64 / 32</th><th>one container's region, median (largest): 64</th><th>… 32, median</th></tr>` +
    Object.entries(R.datasets).map(([ds, X]) => { const a = X.sizes.all, t = X.sizes.top, g = X.sizes.region; return `<tr><td>${ds}, whole dataset</td><td>${a.icons.toLocaleString()}</td><td>${kb(a.bitmap64)}</td><td>${kb(a.bitmap32)}</td><td>${kb(a.msdf)}</td><td>${kb(a.manifest)} (${kb(a.manifest_gz)})</td><td>${kb(t.bitmap64)} / ${kb(t.bitmap32)} · ${t.icons} icons</td><td>${kb(g.bitmap64_median)} (${kb(g.bitmap64_max)}) · ${g.icons_median} icons</td><td>${kb(g.bitmap32_median)}</td></tr>`; }).join('');
  $('#real-note').textContent = `Icons for every node of the worlds track's hierarchy, from the naming track's final names. Containers and OpenAlex sub-containers were picked by the model from a shortlist built from the name's icon_hint words; the budget ran out after the 180 largest Wikipedia sub-containers, so the other 1,672 and every fine node use the free hint match (the hint word matched to an icon name). Siblings are de-duplicated at every level. Scores are on a fixed panel (every container; about 300 sub-containers and 300 fine nodes as whole families); "guessed" = the judge sees the drawing and five sibling names, chance 20%. Below: the first 48 panel nodes of the dataset and level chosen in the bar; a dot is filled when the judge guessed it, a dashed frame marks a fallback pick.`;
  const X = R.datasets[state.rds]; if (!X) return;
  const ic = (i, px) => `<svg viewBox="0 0 1000 1000" width="${px}" height="${px}" aria-hidden="true"><path fill="${INK}" d="${R.icons[i].d}"/></svg>`;
  const items = X.levels[state.rlv];
  $('#real-grid').innerHTML = items.map(n => `<div class="rn${n.fb ? ' fb' : ''}"><div class="ic">${ic(n.i, 44)}</div><div class="tx"><b>${esc(n.name)}</b><span>${esc(n.long)}</span><span>hints: ${esc(n.hints.join(', '))}</span><span><i>${n.seen === 1 ? '●' : n.seen === 0 ? '○' : ' '}</i> ${esc(R.icons[n.i].name)} · ${esc(n.method)} · ${n.rel >= 0 ? n.rel + '/3' : ''}</span></div></div>`).join('') + '<div class="rn" style="visibility:hidden"></div>'.repeat(Math.max(0, 48 - items.length));
}

// ---------- WebGL ----------
const VERT = `varying vec2 vUv; uniform vec4 rect; void main(){ vUv = vec2(rect.x + uv.x * rect.z, rect.y + (1.0 - uv.y) * rect.w); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;
const FRAG = `precision highp float; varying vec2 vUv; uniform sampler2D map; uniform float mode; uniform float pxRange; uniform vec2 texSize; uniform vec3 color;
void main(){ float a; if (mode < 0.5) { vec3 s = texture2D(map, vUv).rgb; float sd = max(min(s.r, s.g), min(max(s.r, s.g), s.b)); vec2 st = vec2(1.0) / fwidth(vUv); float spr = max(0.5 * dot(vec2(pxRange) / texSize, st), 1.0); a = clamp(spr * (sd - 0.5) + 0.5, 0.0, 1.0); }
 else { a = texture2D(map, vUv).r; } if (a < 0.01) discard; gl_FragColor = vec4(color, a); }`;
const tex = {};
function loadTextures(dir) {
  const L = new THREE.TextureLoader(), mk = (f, mip) => { const t = L.load(`${dir}/${f}`, () => { glDirty = true; }); t.flipY = false; t.generateMipmaps = mip; t.minFilter = mip ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter; t.magFilter = THREE.LinearFilter; t.anisotropy = mip ? 8 : 1; t.colorSpace = THREE.NoColorSpace; return t; };
  tex.msdf = mk('msdf.png', false); tex.b64 = mk('bitmap64.png', true); tex.b32 = mk('bitmap32.png', true);
}
const quad = new THREE.PlaneGeometry(1, 1);
function iconMesh(id, kind, color = INK) {   // a unit-square icon; scale the returned group to size it
  const g = new THREE.Group(), m = manifest.icons[id], M = manifest.meta;
  const mat = new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG, transparent: true, depthWrite: false, side: THREE.DoubleSide, uniforms: { map: { value: null }, mode: { value: 0 }, pxRange: { value: M.msdf.distance_range_px }, texSize: { value: new THREE.Vector2() }, rect: { value: new THREE.Vector4() }, color: { value: new THREE.Color(color) } } });
  const mesh = new THREE.Mesh(quad, mat); g.add(mesh);
  g.userData.set = k => {
    const u = mat.uniforms; u.map.value = tex[k]; u.mode.value = k === 'msdf' ? 0 : 1;
    if (!m) { mesh.visible = false; return; }
    if (k === 'msdf') { const [x, y, w, h] = m.msdf, [W, H] = M.msdf.size, [l, b, r, t] = m.plane; u.rect.value.set(x / W, y / H, w / W, h / H); u.texSize.value.set(W, H); mesh.scale.set(r - l, t - b, 1); mesh.position.set((l + r) / 2 - .5, (b + t) / 2 - .5, 0); }
    else { const R = k === 'b64' ? m.b64 : m.b32, [W, H] = (k === 'b64' ? M.bitmap64 : M.bitmap32).size; u.rect.value.set(R[0] / W, R[1] / H, R[2] / W, R[3] / H); mesh.scale.set(1, 1, 1); mesh.position.set(0, 0, 0); }
  };
  g.userData.set(kind); return g;
}
function label(text, w, h, px, opts = {}) {   // a name drawn with canvas text: a stand-in for the render track's real text
  const s = 2, c = document.createElement('canvas'); c.width = w * s; c.height = h * s; const x = c.getContext('2d'); x.scale(s, s);
  if (opts.bg) { x.fillStyle = opts.bg; x.fillRect(0, 0, w, h); }
  x.fillStyle = opts.color || INK; x.font = `${px}px Georgia, serif`; x.textAlign = opts.align || 'center'; x.textBaseline = 'middle';
  const words = String(text).split(' '), lines = []; let cur = '';
  for (const wd of words) { const t = cur ? cur + ' ' + wd : wd; if (x.measureText(t).width > w - 8 && cur) { lines.push(cur); cur = wd; } else cur = t; } lines.push(cur);
  const L = lines.slice(0, opts.lines || 2); L.forEach((l, i) => x.fillText(l, opts.align === 'left' ? 4 : w / 2, h / 2 + (i - (L.length - 1) / 2) * px * 1.15));
  const t = new THREE.CanvasTexture(c); t.anisotropy = 8; t.colorSpace = THREE.SRGBColorSpace; return t;
}
let glDirty = true, world = null;
function makeRenderer(canvas) { const r = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false }); r.setPixelRatio(Math.min(2, devicePixelRatio)); r.setSize(canvas.width, canvas.height, false); canvas.style.width = canvas.width + 'px'; canvas.style.height = canvas.height + 'px'; r.setClearColor(0x0b101a); return r; }

function sizesPanel(ids) {
  const cv = $('#gl-sizes'), W = cv.width, H = cv.height, r = makeRenderer(cv), scene = new THREE.Scene(), cam = new THREE.OrthographicCamera(0, W, H, 0, -500, 500);
  const bg = document.createElement('canvas'); bg.width = W * 2; bg.height = H * 2; const x = bg.getContext('2d'); x.scale(2, 2); x.fillStyle = '#0b101a'; x.fillRect(0, 0, W, H);
  const sizes = [12, 16, 24, 32, 48], kinds = [['msdf', 'distance field'], ['b64', 'bitmap 64'], ['b32', 'bitmap 32']], rowH = (H - 40) / 3;
  x.fillStyle = DIM; x.font = '12px Georgia, serif'; x.fillText('facing the camera · size in pixels below', 112, 16); x.fillText('tilted 55°', 372, 16);
  kinds.forEach(([k, name], ri) => {
    const y0 = H - 34 - ri * rowH; x.fillStyle = AMBER; x.font = '13px Georgia, serif'; x.fillText(name, 10, 34 + ri * rowH + rowH / 2);
    [0, 1].forEach(tilt => { let cx = tilt ? 372 : 112;
      sizes.forEach(s => { [0, 1].forEach(j => { const g = iconMesh(ids[(j + ri * 0) % ids.length], k); g.scale.set(s, s, 1); g.position.set(Math.round(cx + s / 2), Math.round(y0 - 34 - j * 58), 0); if (tilt) { g.rotation.y = 55 * Math.PI / 180; g.rotation.x = -.2; } scene.add(g); });
        if (ri === 2) { x.fillStyle = DIM; x.font = '11px Georgia, serif'; x.textAlign = 'center'; x.fillText(String(s), cx + s / 2, H - 6); x.textAlign = 'left'; } cx += s + 14; }); });
  });
  const t = new THREE.CanvasTexture(bg); t.colorSpace = THREE.SRGBColorSpace; const plane = new THREE.Mesh(new THREE.PlaneGeometry(W, H), new THREE.MeshBasicMaterial({ map: t })); plane.position.set(W / 2, H / 2, -100); scene.add(plane);
  return () => r.render(scene, cam);
}
function worldPanel() {
  const cv = $('#gl-world'), r = makeRenderer(cv), scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(36, cv.width / cv.height, .1, 200); cam.position.set(0, 0, 0);
  const dist = [4.2, 8, 15, 28], slot = [-.6, -.06, .4, .74], group = new THREE.Group(); scene.add(group); let cubes = [];
  const boxG = new THREE.BoxGeometry(1, 1, 1), edgeG = new THREE.EdgesGeometry(boxG), disc = new THREE.CircleGeometry(.5, 48), ringG = new THREE.RingGeometry(.47, .5, 64);
  function setClusters(cs) {
    group.clear(); cubes = [];
    cs.forEach((c, i) => {
      const p = c.p['dedupe.pool'] || c.p[state.arm]; if (!p) return; const id = D.icons[p[0]].id, d = dist[i], x = slot[i] * d * Math.tan(18 * Math.PI / 180) * cam.aspect, y = -.2 * d;
      const cube = new THREE.Group(); cube.position.set(x, y, -d);
      cube.add(new THREE.Mesh(boxG, new THREE.MeshBasicMaterial({ color: 0x141c2a }))); cube.add(new THREE.LineSegments(edgeG, new THREE.LineBasicMaterial({ color: 0xf3c98b, transparent: true, opacity: .35 })));
      const ic = iconMesh(id, state.atlas); ic.scale.set(.56, .56, 1); ic.position.set(0, .16, .501); cube.add(ic);
      const nm = new THREE.Mesh(new THREE.PlaneGeometry(.94, .3), new THREE.MeshBasicMaterial({ map: label(c.name, 300, 96, 24), transparent: true })); nm.position.set(0, -.3, .501); cube.add(nm);
      // the side face carries the same pair so a turned cube still shows it
      const ic2 = iconMesh(id, state.atlas, AMBER); ic2.scale.set(.56, .56, 1); ic2.position.set(.501, .08, 0); ic2.rotation.y = Math.PI / 2; cube.add(ic2);
      group.add(cube); cubes.push({ cube, icons: [ic, ic2] });
      const med = new THREE.Group(); med.position.set(x, y + 1.35, -d); med.add(new THREE.Mesh(disc, new THREE.MeshBasicMaterial({ color: 0x141c2a }))); const rg = new THREE.Mesh(ringG, new THREE.MeshBasicMaterial({ color: 0xf6c98b })); rg.position.z = .001; med.add(rg);
      const im = iconMesh(id, state.atlas); im.scale.set(.6, .6, 1); im.position.z = .002; med.add(im); med.scale.setScalar(.8);
      const ml = new THREE.Mesh(new THREE.PlaneGeometry(1.5, .34), new THREE.MeshBasicMaterial({ map: label(c.name, 330, 76, 22, { lines: 2 }), transparent: true })); ml.position.set(0, -.72, 0); med.add(ml);
      group.add(med); cubes.push({ icons: [im] });
    });
    apply();
  }
  function apply() { cubes.forEach(o => { if (o.cube) o.cube.rotation.y = -state.turn * Math.PI / 180; o.icons.forEach(g => g.userData.set(state.atlas)); }); glDirty = true; }
  return { setClusters, apply, render: () => r.render(scene, cam) };
}

// ---------- wiring ----------
function sync() {
  for (const k of ['level', 'filter', 'atlas', 'rds', 'rlv']) $$(`[data-${k}]`).forEach(b => b.setAttribute('aria-pressed', String(b.dataset[k] === state[k])));
  $('#turn-v').textContent = state.turn + '°'; $('#arm').value = state.arm;
}
async function main() {
  D = await (await fetch('data/page.json')).json(); manifest = await (await fetch(`atlas/${D.atlas.shown}/manifest.json`)).json();
  $('#arm').innerHTML = D.methodArms.concat(D.srcArms).map(([a]) => `<option value="${a}">${esc(D.armLabels[a] || a)}</option>`).join('');
  for (const k of ['level', 'filter', 'atlas']) $$(`[data-${k}]`).forEach(b => b.addEventListener('click', () => { state[k] = b.dataset[k]; if (k !== 'atlas') { state.page = 0; renderCards(); renderScores(); } else world.apply(); sync(); }));
  for (const k of ['rds', 'rlv']) $$(`[data-${k}]`).forEach(b => b.addEventListener('click', () => { state[k] = b.dataset[k]; renderReal(); sync(); }));
  try { R = await (await fetch('data/names.json')).json(); } catch (e) { R = null; }
  renderReal();
  $('#prev').addEventListener('click', () => { state.page = Math.max(0, state.page - 1); renderCards(); });
  $('#next').addEventListener('click', () => { state.page++; renderCards(); });
  $('#arm').addEventListener('change', e => { state.arm = e.target.value; renderCards(); renderScores(); });
  $('#turn').addEventListener('input', e => { state.turn = +e.target.value; sync(); world.apply(); });
  renderStatic(); loadTextures(`atlas/${D.atlas.shown}`);
  const drawSizes = sizesPanel(D.atlas.sample); world = worldPanel(); sync(); renderCards(); renderScores();
  const loop = () => { if (glDirty) { glDirty = false; drawSizes(); world.render(); } requestAnimationFrame(loop); }; loop();
  window.__ready = true;
}
main();
