/** picker: the map chooser in the header. A button with the current map's thumbnail and title opens a panel (a sheet at
 *  the bottom of a phone screen) with one card per map: its baked thumbnail on the mode's water colour, title, how many
 *  items and what kind (pictures, text, audio); the current map is marked. Keyboard: arrows move, Home / End, Enter or
 *  Space choose, Esc closes; Tab stays inside while it is open. A choice closes it.
 *  Thumbnails: the bundle's own for the current mode (manifest.design.thumb, docs/hexmap-format.md "Picker thumbnails"),
 *  land on a transparent ground shown on the mode's water; a bundle without one gets a placeholder drawn from its id. Every manifest is fetched once, verified as JSON and
 *  retried twice (the LAN server drops connections under load). */

const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const about = n => (n >= 1e9 ? `${(n / 1e9).toPrecision(3)} billion` : n >= 1e6 ? `${(n / 1e6).toPrecision(n >= 1e8 ? 3 : n >= 1e7 ? 3 : 2)} million` : n >= 1e4 ? `${Math.round(n / 1000).toLocaleString('en-US')} thousand` : Math.round(n).toLocaleString('en-US'));
const sleep = ms => new Promise(r => setTimeout(r, ms));

/** a placeholder: a little archipelago of hexagons seeded by the map's id, in the picker colours of the mode */
function placeholder(id, P) {
  let h = 2166136261; for (const ch of id) { h ^= ch.charCodeAt(0); h = Math.imul(h, 16777619); }
  const rnd = () => ((h = Math.imul(h ^ (h >>> 15), 2246822507) ^ Math.imul(h ^ (h >>> 13), 3266489909)) >>> 0) / 4294967296;
  const cells = new Set(), S = 7, R = 4.2;
  const grow = (q, r, n) => { for (let i = 0; i < n; i++) { cells.add(`${q},${r}`); const d = [[1, 0], [0, 1], [-1, 1], [-1, 0], [0, -1], [1, -1]][Math.floor(rnd() * 6)]; q = Math.max(-S, Math.min(S, q + d[0])); r = Math.max(-4, Math.min(4, r + d[1])); } };
  const blobs = 2 + Math.floor(rnd() * 3); for (let b = 0; b < blobs; b++) grow(Math.floor(rnd() * 9) - 4, Math.floor(rnd() * 5) - 2, 40 + Math.floor(rnd() * 50));
  let path = '';
  for (const k of cells) {
    const [q, r] = k.split(',').map(Number), x = 60 + R * Math.sqrt(3) * (q + r / 2), y = 40 + R * 1.5 * r;
    path += 'M' + Array.from({ length: 6 }, (_, c) => { const a = Math.PI / 180 * (60 * c - 30); return `${(x + R * 0.94 * Math.cos(a)).toFixed(1)} ${(y + R * 0.94 * Math.sin(a)).toFixed(1)}`; }).join('L') + 'Z';
  }
  return `<svg viewBox="0 0 120 80" aria-hidden="true" preserveAspectRatio="xMidYMid meet"><path d="${path}" fill="${P.land}" stroke="${P.line}" stroke-width="0.4" stroke-opacity="0.6"/></svg>`;
}

export function createPicker({ button, root, getMaps, manifestUrl, thumbUrl, getCurrent, choose, colours, nounOf }) {
  const list = root.querySelector('.pk-list'), info = new Map();
  let open = false;
  const P = { refresh, close: () => setOpen(false), get open() { return open; }, info };

  async function getJSON(url) {
    let err;
    for (let i = 0; i < 3; i++) {
      try { const r = await fetch(url, { cache: 'no-cache' }); if (!r.ok) throw new Error(`${r.status}`); return await r.json(); } catch (e) { err = e; await sleep(400 * (i + 1)); }
    }
    throw err;
  }
  /** what a card shows about a map, from its manifest (fetched once) */
  function infoOf(m) {
    if (!info.has(m.id)) info.set(m.id, getJSON(manifestUrl(m.bundle)).then(j => {
      const kind = j.baked?.audio_opus ? 'audio' : j.kind === 'text' ? 'text' : 'pictures';
      return { title: m.label || j.title || m.bundle, full: j.title || m.bundle, n: j.n_rows || 0, kind, noun: nounOf(m, j, kind), j };
    }).catch(() => ({ title: m.label || m.bundle, full: m.bundle, n: 0, kind: '', noun: '', thumb: null, failed: true })));
    return info.get(m.id);
  }
  const KIND = { pictures: 'pictures', text: 'text', audio: 'audio' };
  function thumbHTML(m, I) {
    const ph = placeholder(m.id, colours()), thumb = I.j ? thumbUrl(m.bundle, I.j) : null;      // per mode: asked each time
    return thumb ? `<img alt="" src="${esc(thumb)}" decoding="async" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'pk-ph',innerHTML:this.dataset.ph}))" data-ph="${esc(ph)}">` : `<span class="pk-ph">${ph}</span>`;
  }
  async function refresh() {
    const maps = getMaps(), cur = getCurrent(); if (!cur) return;
    button.hidden = false; root.dataset.n = maps.length;
    const I0 = await infoOf(cur);
    button.querySelector('.pk-cur-thumb').innerHTML = thumbHTML(cur, I0);
    button.setAttribute('aria-label', `Map: ${I0.title}. Choose another map`);
    button.classList.toggle('single', maps.length < 2);
    const all = await Promise.all(maps.map(infoOf));
    list.replaceChildren(...maps.map((m, i) => {
      const I = all[i], b = document.createElement('button'), on = m === cur || m.id === cur.id;
      b.type = 'button'; b.className = 'pk-card' + (on ? ' on' : ''); b.setAttribute('role', 'option'); b.setAttribute('aria-selected', on); b.tabIndex = on ? 0 : -1; b.dataset.id = m.id;
      b.innerHTML = `<span class="pk-th">${thumbHTML(m, I)}${on ? '<span class="pk-badge">Current</span>' : ''}</span><span class="pk-t">${esc(I.title)}</span>`
        + `<span class="pk-m">${I.failed ? 'details could not be loaded' : `${about(I.n)} ${esc(I.noun)}`}${I.kind ? ` · <span class="pk-k ${I.kind}">${KIND[I.kind]}</span>` : ''}</span>`;
      b.title = I.full;
      b.onclick = () => { setOpen(false); if (m !== getCurrent()) choose(m); };
      return b;
    }));
  }
  const cards = () => [...list.querySelectorAll('.pk-card')];
  function setOpen(v) {
    if (v === open) return; open = v; root.hidden = !v; button.setAttribute('aria-expanded', v); document.body.classList.toggle('picker-open', v);
    if (v) { const c = cards(), on = c.find(b => b.classList.contains('on')) || c[0]; on?.focus({ preventScroll: true }); on?.scrollIntoView({ block: 'nearest' }); }
    else if (root.contains(document.activeElement) || document.activeElement === document.body) button.focus({ preventScroll: true });
  }
  button.addEventListener('click', () => { if (getMaps().length > 1 || open) setOpen(!open); });
  root.querySelector('.pk-scrim').addEventListener('click', () => setOpen(false));
  root.querySelector('.pk-x').addEventListener('click', () => setOpen(false));
  root.addEventListener('keydown', e => {
    const c = cards(), i = c.indexOf(document.activeElement), cols = Math.max(1, Math.round(list.clientWidth / Math.max(1, c[0]?.offsetWidth || 1)));
    const go = j => { j = Math.max(0, Math.min(c.length - 1, j)); c.forEach((b, k) => { b.tabIndex = k === j ? 0 : -1; }); c[j]?.focus(); e.preventDefault(); };
    if (e.key === 'Escape') { setOpen(false); e.preventDefault(); e.stopPropagation(); }
    else if (e.key === 'ArrowRight') go(i + 1); else if (e.key === 'ArrowLeft') go(i - 1);
    else if (e.key === 'ArrowDown') go(i + cols); else if (e.key === 'ArrowUp') go(i - cols);
    else if (e.key === 'Home') go(0); else if (e.key === 'End') go(c.length - 1);
    else if (e.key === 'Tab') {      // focus stays inside the open picker
      const f = [...root.querySelectorAll('button')].filter(b => b.offsetParent !== null && (b.tabIndex >= 0)), k = f.indexOf(document.activeElement);
      if (f.length) { (e.shiftKey ? f[(k - 1 + f.length) % f.length] : f[(k + 1) % f.length]).focus(); e.preventDefault(); }
    }
  });
  addEventListener('keydown', e => { if (open && e.key === 'Escape') setOpen(false); });
  return P;
}
