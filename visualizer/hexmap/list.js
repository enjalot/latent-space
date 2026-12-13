/** list: a text map's cell opened as a list of its works (the book's place on a picture map). Every record of the
 *  cell (baked/info, one range request), one row each: the title, then the collection's other fields with the labels
 *  from manifest.baked.info.collections, link fields as links. A panel at the right on a wide screen (the map stays
 *  usable beside it, and a click on another cell swaps the list), the whole screen on a phone. Closes with ×, Esc or
 *  Back (it adds one history entry). */

import { centroidColor } from './audio.js';
import { createSourcePlayer } from './audio-source.js';

/** the source ids of a cell's works (manifest.baked.ids: 5-byte unsigned integers in members order, sharded), or null */
export async function cellIdsOf(B, cell, n) {
const I = B.manifest?.baked?.ids; if (!I?.shards?.length || !n) return null;
const st = await B.memberStart(cell), rb = I.record_bytes || 5, out = new Array(n); let a = st * rb, end = (st + n) * rb, k = 0, base = 0, parts = [];
for (const sh of I.shards) {
  const lo = Math.max(a, base), hi = Math.min(end, base + sh.bytes);
  if (lo < hi) parts.push(fetch(B.base + sh.file, { headers: { Range: `bytes=${lo - base}-${hi - base - 1}` } }).then(r => { if (r.status !== 206) throw new Error(`ids: HTTP ${r.status}`); return r.arrayBuffer(); }));
  base += sh.bytes;
}
const bufs = await Promise.all(parts), all = new Uint8Array(n * rb); let o = 0; for (const b of bufs) { all.set(new Uint8Array(b), o); o += b.byteLength; }
if (o !== n * rb) return null;
for (; k < n; k++) { const p = k * rb; out[k] = all[p] + all[p + 1] * 256 + all[p + 2] * 65536 + all[p + 3] * 16777216 + all[p + 4] * 4294967296; }
return out;
}

export function createList({ root, getB, describe, onClose, getFacet = () => null, getAudio = () => null, getG = () => null, onJumpCell = null, rowsOf = () => null }) {
  let open = null, gen = 0, ours = 0, audioRaf = 0;
  root.innerHTML = `<div class="l-sheet" role="dialog" aria-label="Items in this cell">
    <header><div class="l-where"><div class="l-title"></div><div class="l-path"></div><div class="l-count"></div><button class="l-only small" hidden>Only these</button></div>
      <button class="l-x icon" aria-label="Close">×</button></header>
    <div class="l-body"><div class="l-preview"><div class="l-audio" hidden></div><section class="l-source" hidden></section></div><div class="l-group" hidden></div>
    <ol class="l-rows"></ol></div></div>`;
  const $ = s => root.querySelector(s), rows = $('.l-rows'), audioBox = $('.l-audio');
  const sourceBox = $('.l-source');
  // the cell's preview (top card) and one recording opened inline in its own row: only one of them plays at a time
  const rowBox = document.createElement('section'); rowBox.className = 'l-source l-source-inline';
  let rowPlayer = null, rowBtn = null;
  const sourcePlayer = createSourcePlayer(sourceBox, () => { getAudio()?.stop(); rowPlayer?.stop(); });
  rowPlayer = createSourcePlayer(rowBox, () => { getAudio()?.stop(); sourcePlayer.stop(); });
  function closeRow() { rowPlayer.clear(); rowBox.remove(); rows.querySelectorAll('.l-selected').forEach(el => el.classList.remove('l-selected')); if (rowBtn) { rowBtn.textContent = 'Inspect recording'; rowBtn.setAttribute('aria-expanded', 'false'); rowBtn = null; } }
  $('.l-x').onclick = () => close();
  $('.l-only').onclick = () => { only = !only; if (open) head(open.cell); };
  addEventListener('keydown', e => { if (open && e.key === 'Escape') { close(); e.preventDefault(); } });
  addEventListener('popstate', () => { if (ours > 0) { ours--; return; } if (open) close(true); });

  let audioCell = -1, audioWaveCanvas = null, audioPlayBtn = null, audioLoopBtn = null, audioMetaEl = null;

  function drawAudioWave() {
    cancelAnimationFrame(audioRaf); audioRaf = 0;
    const AUD = getAudio();
    if (!open || !AUD || !audioWaveCanvas || audioCell < 0) return;
    const wfd = AUD.getWaveform(audioCell);
    if (!wfd) return;
    const st = AUD.getState();
    const isThis = st.playing && st.cell === audioCell;
    const dpr = Math.min(devicePixelRatio || 1, 2);
    const cw = Math.max(120, Math.round(audioWaveCanvas.clientWidth || 260));
    const ch = Math.max(32, Math.round(audioWaveCanvas.clientHeight || 42));
    if (audioWaveCanvas.width !== cw * dpr || audioWaveCanvas.height !== ch * dpr) {
      audioWaveCanvas.width = cw * dpr; audioWaveCanvas.height = ch * dpr;
    }
    const ctx = audioWaveCanvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cw, ch);
    const bins = wfd.bins, n = bins.length;
    const step = cw / n, bw = Math.max(1, step * 0.68);
    const midY = ch / 2, maxH = ch * 0.84;
    for (let i = 0; i < n; i++) {
      const h = Math.max(3, (bins[i] / 255) * maxH);
      const passed = isThis && (i / n) <= st.progress;
      ctx.fillStyle = isThis
        ? (passed ? '#f8fafc' : centroidColor(wfd.centroid, 0.45))
        : centroidColor(wfd.centroid, 0.86);
      ctx.fillRect(i * step + (step - bw) / 2, midY - h / 2, bw, h);
    }
    if (isThis) {
      const px = st.progress * cw;
      ctx.fillStyle = '#6ee7b7';
      ctx.fillRect(px - 1, 2, 2, ch - 4);
      audioRaf = requestAnimationFrame(drawAudioWave);
    }
  }

  function syncAudioButtons() {
    const AUD = getAudio();
    if (!open || !AUD || audioCell < 0) return;
    const st = AUD.getState();
    const isThis = st.playing && st.cell === audioCell;
    const isLoopThis = isThis && st.loop;
    if (audioPlayBtn) {
      audioPlayBtn.textContent = st.loading && !isThis ? 'Loading…' : isThis ? '⏹ Stop' : '▶ Play preview';
      audioPlayBtn.classList.toggle('playing', isThis);
    }
    if (audioLoopBtn) {
      audioLoopBtn.classList.toggle('on', isLoopThis);
      audioLoopBtn.setAttribute('aria-pressed', String(isLoopThis));
    }
    drawAudioWave();
  }

  function renderAudioCard(cell) {
    cancelAnimationFrame(audioRaf); audioRaf = 0;
    audioCell = -1; audioWaveCanvas = null; audioPlayBtn = null; audioLoopBtn = null; audioMetaEl = null;
    const AUD = getAudio();
    if (!AUD) { audioBox.hidden = true; audioBox.replaceChildren(); return; }
    audioBox.hidden = false;

    const hasOwn = AUD.hasWaveform(cell);
    const near = hasOwn ? null : AUD.findNearestAudio(cell, getG());
    const target = hasOwn ? cell : (near ? near.cell : -1);

    if (target < 0) {
      audioBox.innerHTML = `<div class="l-aud-empty">No stored preview near this cell. Inspect a recording below to play it from its source.</div>`;
      return;
    }

    audioCell = target;
    const label = hasOwn ? (describe(cell).title || '') : `Nearest preview (hex #${target})`;
    audioBox.innerHTML = `
      <div class="l-source-title">${hasOwn ? "Cell’s browsing preview" : "Neighboring cell’s preview"}</div>
      <div class="l-aud-row">
        <button type="button" class="l-aud-play">▶ Play preview</button>
        <button type="button" class="l-aud-loop" aria-pressed="false" title="Loop this audio preview">🔁 Loop</button>
        ${!hasOwn && onJumpCell ? `<button type="button" class="l-aud-jump" title="Open the nearest cell that has audio">Nearest hex →</button>` : ''}
      </div>
      <canvas class="l-aud-wave" aria-label="Audio waveform"></canvas>
      <div class="l-aud-meta">${hasOwn ? 'Stored preview · hovering its cell loops it' : 'Preview from a neighboring cell · not a sample of this group'}</div>`;

    audioPlayBtn = audioBox.querySelector('.l-aud-play');
    audioLoopBtn = audioBox.querySelector('.l-aud-loop');
    audioWaveCanvas = audioBox.querySelector('.l-aud-wave');
    audioMetaEl = audioBox.querySelector('.l-aud-meta');
    const jumpBtn = audioBox.querySelector('.l-aud-jump');

    const triggerPlay = (loop) => {
      sourcePlayer.stop(); rowPlayer.stop();
      AUD.unlock();
      const st = AUD.getState();
      if (st.playing && st.cell === target && (!loop || st.loop)) {
        AUD.stop();
      } else {
        AUD.playCell(target, label, { loop, maxDur: 3.0 });
      }
      syncAudioButtons();
    };
    audioPlayBtn.onclick = () => triggerPlay(false);
    audioLoopBtn.onclick = () => triggerPlay(true);
    audioWaveCanvas.onclick = () => triggerPlay(false);
    if (jumpBtn && onJumpCell) jumpBtn.onclick = () => onJumpCell(target);

    syncAudioButtons();

    // Lazily enrich with exact clip caption + license + attribution + clickable source link from opus_meta.json.gz
    const gNow = gen;
    AUD.loadMeta(target).then(m => {
      if (gNow !== gen || !open || !audioMetaEl) return;
      if (!m) return;
      { sourceBox.hidden = false; sourcePlayer.show(m, hasOwn ? 'Preview recording' : 'Preview from a neighboring cell'); }
      const parts = [];
      if (!hasOwn) parts.push('Nearest playable clip:');
      if (m.preview_duration_s) parts.push(`${m.preview_duration_s}s stored preview`);
      if (m.cap) parts.push(m.cap);
      else if (m.l1) parts.push(m.l1);
      if (m.lic) parts.push(m.lic);
      audioMetaEl.replaceChildren();
      if (parts.length) audioMetaEl.append(parts.join(' · '));
      const href = m.u ? linkOf(m.u) : null;
      if (href) {
        if (audioMetaEl.childNodes.length) audioMetaEl.append(' · ');
        const a = document.createElement('a');
        a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer';
        const srcLabel = (m.attr || shortLink(href).split('/')[0]).replace(/\s*\(bulk\)\s*$/i, '').trim() || 'Source';
        a.textContent = `${srcLabel} ↗`;
        audioMetaEl.append(a);
      }
      if (m.attr) audioMetaEl.title = m.attr;
    }).catch(() => {});
  }

  const linkOf = v => { const s = String(v).trim(); return /^https?:\/\//i.test(s) ? s : /^10\.\d{4,9}\//.test(s) ? 'https://doi.org/' + s : /^doi:/i.test(s) ? 'https://doi.org/' + s.slice(4).trim() : null; };
  const shortLink = u => u.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '');
  const STEP = 150; let made = 0;
  const cellIds = (cell, n) => cellIdsOf(getB(), cell, n);
  function more() {
    if (!open?.recs) return;
    const B = getB(), F = [], seenF = new Set();
    for (const c of (B.collections || [])) {
      for (const f of (B.info?.collections?.[c?.key]?.fields || [])) {
        if (!seenF.has(f.key)) { seenF.add(f.key); F.push(f); }
      }
    }
    const tf = F.find(f => f.key === 't') || F.find(f => !f.link) || { key: 't' }, end = Math.min(open.recs.length, made + STEP), frag = document.createDocumentFragment();
    const fa = getFacet();
    for (let i = made; i < end; i++) {
      const r = open.recs[i] || {}, li = document.createElement('li'), t = document.createElement('div'); t.className = 'l-t';
      if (fa && !fa.inRange(r)) li.className = 'out';
      t.textContent = r[tf.key] ? String(r[tf.key]) : 'Untitled'; if (!r[tf.key]) t.classList.add('none'); li.append(t);
      const m = document.createElement('div'); m.className = 'l-m';
      // When a row has both a Source label (`ds`) and a URL (`u`), link the Source text directly (e.g. "YouTube ↗")
      const dsHref = (r.ds && r.u) ? linkOf(r.u) : null;
      for (const f of F) {
        if (f === tf) continue;
        if (dsHref && f.key === 'u') continue;      // already attached to the Source (`ds`) label
        const v = r[f.key]; if (v === undefined || v === null || v === '') continue;
        const text = Array.isArray(v) ? v.join(', ') : String(v), it = document.createElement('span'); it.className = 'l-f';
        const k = document.createElement('span'); k.className = 'k'; k.textContent = f.label || f.key; it.append(k, ' ');
        const href = (f.key === 'ds' && dsHref) ? dsHref : (f.link ? linkOf(text) : null);
        if (href) {
          const a = document.createElement('a'); a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer';
          if (f.key === 'ds' && dsHref) {
            a.textContent = `${text.replace(/\s*\(bulk\)\s*$/i, '').trim()} ↗`;
            a.title = href;
          } else {
            a.textContent = shortLink(href).replace(/^doi\.org\//, '');
          }
          it.append(a);
          const smrHome = B.manifest?.search?.smr_home;
          if (smrHome && !open.ids && /^https?:\/\/doi\.org\//i.test(href)) {      // with ids every work gets its links on the line below
            const doi = href.replace(/^https?:\/\/doi\.org\//i, '');
            const sa = document.createElement('a'); sa.href = `${smrHome}/?work=${encodeURIComponent(doi)}`; sa.target = '_blank'; sa.rel = 'noopener noreferrer'; sa.textContent = 'SMR ↗'; sa.title = 'Open on ScienceMadeReadable';
            it.append(' · ', sa);
          }
        }
        else it.append(text);
        m.append(it);
      }
      if (m.childNodes.length) li.append(m);
      const id = open.ids?.[i], LK = B.manifest?.baked?.ids?.links || [];
      if (id && LK.length) {                                  // a line of links for every work, whether or not it has a DOI
        const ln = document.createElement('div'); ln.className = 'l-m l-links';
        for (const k of LK) { const a = document.createElement('a'); a.href = k.url.replace('{id}', id); a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = `${k.label} ↗`; if (k.title) a.title = k.title; ln.append(a); }
        li.append(ln);
      }
      if (getAudio()) {
        const inspect = document.createElement('button'); inspect.type = 'button'; inspect.className = 'l-inspect'; inspect.textContent = 'Inspect recording';
        inspect.onclick = () => {
          if (rowBtn === inspect) { closeRow(); return; }      // a second click closes it
          closeRow(); getAudio().stop(); sourcePlayer.stop();
          rowBtn = inspect; inspect.textContent = 'Close recording'; inspect.setAttribute('aria-expanded', 'true');
          li.classList.add('l-selected'); li.append(rowBox);
          rowPlayer.show(r, '', { autoLoad: true, caption: false });      // opens in its row and loads the player at once
          rowBox.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
        }; li.append(inspect);
      }
      frag.append(li);
    }
    rows.append(frag); made = end;
  }
  $('.l-body').addEventListener('scroll', () => { if (open && made < (open.recs?.length || 0) && $('.l-body').scrollTop + $('.l-body').clientHeight > $('.l-body').scrollHeight - 800) more(); }, { passive: true });

  /** with a filter on: how many of the cell's works are inside it, and a switch to list only those */
  let only = false;
  function head(cell) {
    const d = describe(cell), fa = getFacet(), hits = fa && open?.recs ? open.recs.filter(r => fa.inRange(r)).length : null;
    $('.l-title').textContent = d.title; $('.l-title').title = getAudio() ? 'Group label derived from taxonomy, languages and representative captions; not the title of the preview.' : ''; $('.l-path').replaceChildren(...d.path);
    $('.l-count').textContent = fa && hits !== null ? `${hits.toLocaleString('en-US')} of ${d.count} in ${fa.text}` : d.count;
    $('.l-only').hidden = !fa || hits === null; $('.l-only').classList.toggle('on', only); root.classList.toggle('only', only && !!fa);
    window.hexmap && (window.hexmap.listFacet = fa && hits !== null ? { n: hits, total: open.recs.length } : null);
  }
  /** focus ({ wid, via }): a work to scroll to and mark (a search result); via: it is on the map as another version */
  async function show(cell, focus = null) {
    const g = ++gen; head(cell);
    rows.replaceChildren(); rows.scrollTop = 0; made = 0;
    const note = document.createElement('li'); note.className = 'l-note'; note.textContent = 'Loading…'; rows.append(note);
    if (!open) { root.classList.add('open'); root.setAttribute('aria-hidden', 'false'); history.pushState({ hex: 'list' }, '', location.hash); }
    open = { cell, recs: null };
    closeRow(); sourcePlayer.clear(); sourceBox.hidden = true; $('.l-group').hidden = true; $('.l-body').scrollTop = 0;
    renderAudioCard(cell);
    let recs;
    const recsP = getB().cellInfo(cell);
    const idsP = recsP.then(r => cellIds(cell, r?.length || 0)).catch(() => null);
    try { recs = await recsP; } catch (e) { if (g === gen) note.textContent = 'Could not load this cell: ' + e.message; return; }
    if (g !== gen || !open) return;
    if (!recs?.length) { note.textContent = 'No records for this cell.'; return; }
    let ids = await idsP; if (g !== gen) return;
    const keep = await rowsOf(cell); if (g !== gen) return;      // a timeline map: only the works arrived by its month
    if (keep) { recs = keep(recs); ids = ids && keep(ids); if (!recs.length) { note.textContent = 'No works here yet.'; return; } }
    // On audio maps (no per-work ids array), hoist rows with rich captions & source links to the top
    if (!ids && recs.some(r => r && r.u)) {
      const rankRow = r => {
        if (!r) return 3;
        const hasU = !!r.u;
        const richCap = r.t && (!r.l3 || !String(r.t).startsWith(String(r.l3)));
        return hasU && richCap ? 0 : hasU ? 1 : richCap ? 2 : 3;
      };
      recs = recs.map((r, i) => [rankRow(r), i, r]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(x => x[2]);
    }
    const group = $('.l-group'); group.hidden = !getAudio();
    if (getAudio()) {
      const counts = new Map(); for (const r of recs) { const k = String(r.l3 || r.l1 || '').split('/').pop().trim(); if (k) counts.set(k, (counts.get(k) || 0) + 1); }
      const evidence = [...counts].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k, n]) => `${k} (${n})`).join(' · ');
      const basis = getB().manifest?.naming_v3
        ? 'Group labels describe sounds repeated across representative captions and supported language tags. Earlier labels remain where evidence is insufficient.'
        : 'Group label: taxonomy, language and representative caption phrases.';
      group.textContent = basis + ' Region names are generated summaries. A preview is one recording, not a description of the whole cell.' + (evidence ? ` Frequent classes in these records: ${evidence}.` : '');
    }
    open.recs = recs; open.ids = ids; rows.replaceChildren(); more(); head(cell);        // the header again: the cell's text may have arrived meanwhile
    const k = focus?.wid && ids ? ids.indexOf(focus.wid) : -1;
    if (k >= 0) {
      while (made <= k) more();
      const li = rows.children[k]; li.classList.add('l-focus');
      if (focus.via) { const n = document.createElement('div'); n.className = 'l-via'; n.textContent = `Matched via its ${recs[k]?.ty || 'alternate version'} on this map.`; li.prepend(n); }
      li.scrollIntoView({ block: 'center' });
    }
    window.hexmap && (window.hexmap.listFocus = k >= 0 ? { k, via: !!focus.via, note: rows.children[k].querySelector('.l-via')?.textContent || null } : null);
    window.hexmap && (window.hexmap.listShown = { cell, n: recs.length, rows: made });
  }
  function close(fromHistory = false) {
    if (!open) return; const was = open.cell; open = null; gen++;
    cancelAnimationFrame(audioRaf); audioRaf = 0; audioCell = -1;
    closeRow(); sourcePlayer.clear(); getAudio()?.stop();
    root.classList.remove('open'); root.setAttribute('aria-hidden', 'true'); window.hexmap && (window.hexmap.listShown = null);
    if (!fromHistory) { ours++; history.back(); }
    onClose?.(was);
  }
  /** the header again (the cell's text arrived); rows = true: the filter changed, so mark the rows again too */
  const refresh = (rowsToo = false) => { if (!open) return; if (rowsToo && open.recs) { const fa = getFacet(); [...rows.children].forEach((li, i) => li.classList.toggle('out', !!fa && !fa.inRange(open.recs[i] || {}))); } head(open.cell); };
  const syncAudio = () => {
    if (!open) return;
    const AUD = getAudio();
    if (AUD && audioCell < 0 && AUD.getState().wfReady) renderAudioCard(open.cell);
    else syncAudioButtons();
  };
  return { show, close: () => close(), refresh, syncAudio, get open() { return open; } };
}
