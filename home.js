// The home page. The list of maps (sections.js) is written by deploy/build-pages.sh next to the viewer configs it mirrors.
// Two compositions of the same list: the default "hive" (hexagon maps as a honeycomb around a large featured map) and
// "?layout=b" (one large stage that plays each map in turn, beside an index). Previews are short pre-rendered loops
// (visualizer/home/tools/previews.mjs); they play only on screen, pause when the tab is hidden, and wait for a hover or
// a tap when the reader prefers reduced motion. No layout work runs per frame: positions are set on resize only.
import sections from './sections.js?v=20261218222703';

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const LAYOUT = new URLSearchParams(location.search).get('layout') === 'b' ? 'b' : 'a';
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)');
document.body.classList.add('layout-' + LAYOUT);

// ---- previews: a muted, inline, lazily loaded loop per card ---------------------------------------------------------
const videos = new Set();
function preview(m, { loop = true } = {}) {
  const box = el('div', 'media');
  const still = new Image(); still.alt = ''; still.decoding = 'async'; still.loading = 'lazy'; still.className = 'still';
  still.src = m.poster || m.thumb || ''; still.onerror = () => still.remove(); box.append(still);
  if (!m.preview) return box;
  const v = el('video');
  v.muted = true; v.defaultMuted = true; v.playsInline = true; v.loop = loop; v.preload = 'none';
  v.setAttribute('muted', ''); v.setAttribute('playsinline', ''); v.setAttribute('aria-hidden', 'true'); v.disablePictureInPicture = true;
  if (m.poster) v.poster = m.poster;
  v.dataset.src = m.preview;
  v.addEventListener('playing', () => box.classList.add('live'), { once: true });
  box.append(v); videos.add(v);
  return box;
}
const want = new WeakMap();            // video -> should it play now (on screen, motion allowed or asked for)
function load(v) { if (!v.src && v.dataset.src) { v.src = v.dataset.src; } }
function sync(v) {
  const on = want.get(v) && !document.hidden;
  if (on) { load(v); const p = v.play(); if (p) p.catch(() => {}); } else if (!v.paused) v.pause();
}
const seen = new IntersectionObserver(entries => {
  for (const e of entries) {
    const v = e.target.querySelector('video'); if (!v) continue;
    v._visible = e.isIntersecting;
    if (e.isIntersecting) load(v);               // fetch when near; play only if motion is welcome or asked for
    want.set(v, e.isIntersecting && (!REDUCED.matches || v._asked) && !v._held);
    sync(v);
  }
}, { rootMargin: '120px 0px' });
document.addEventListener('visibilitychange', () => { for (const v of videos) sync(v); });
REDUCED.addEventListener?.('change', () => { for (const v of videos) { want.set(v, v._visible && (!REDUCED.matches || v._asked) && !v._held); sync(v); } });
/** reduced motion: the still shows; hovering, focusing or tapping the preview button plays it */
function askable(card, v) {
  if (!v) return;
  const ask = on => { v._asked = on; want.set(v, v._visible && (on || !REDUCED.matches) && !v._held); sync(v); if (!on && REDUCED.matches) v.currentTime = 0; };
  card.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse') ask(true); });
  card.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') ask(false); });
  card.addEventListener('focus', () => ask(true)); card.addEventListener('blur', () => ask(false));
  const b = el('button', 'play-preview', 'play preview'); b.type = 'button';
  b.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); ask(!v._asked); b.textContent = v._asked ? 'stop preview' : 'play preview'; });
  card.append(b);
}

// ---- counts ---------------------------------------------------------------------------------------------------------
const UNIT = { K: 1e3, M: 1e6, B: 1e9 };
const value = c => { const m = /^([\d.]+)\s*([KMB])?$/.exec(String(c || '').trim()); return m ? +m[1] * (UNIT[m[2]] || 1) : 0; };
const short = n => n >= 1e9 ? (n / 1e9).toFixed(2).replace(/0$/, '') + ' billion' : n >= 1e6 ? Math.round(n / 1e6) + ' million' : String(n);

// ---- a card ---------------------------------------------------------------------------------------------------------
function card(m, cls) {
  const a = el('a', 'card ' + cls); a.href = m.href;
  a.setAttribute('aria-label', `${m.name}${m.count ? ', ' + m.count : ''}${m.note ? '. ' + m.note : ''}`);
  const frame = el('div', 'frame'); const media = preview(m); frame.append(media); a.append(frame);
  const label = el('div', 'label');
  if (m.count) label.append(el('span', 'count', m.count));
  label.append(el('span', 'name', m.name));
  if (m.note) label.append(el('span', 'note', m.note));
  a.append(label);
  askable(a, media.querySelector('video'));
  seen.observe(a);
  return a;
}

/** text with [label](https://…) links, set as nodes (never as HTML) */
function linked(node, text) {
  let at = 0;
  for (const m of String(text).matchAll(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g)) {
    node.append(text.slice(at, m.index)); const a = el('a', null, m[1]); a.href = m[2]; a.target = '_blank'; a.rel = 'noopener'; node.append(a); at = m.index + m[0].length;
  }
  node.append(text.slice(at)); return node;
}

// ---- section headings -----------------------------------------------------------------------------------------------
function head(s) {
  const h = el('div', 'kind-head');
  const total = s.maps.reduce((t, m) => t + value(m.count), 0);
  h.append(el('h2', null, s.title));
  // the line beside the heading: the hexagon maps say their range (smallest to largest map, so it grows with the list),
  // the photo grids say nothing about counts (owner, 2026-12-15), the 3D worlds keep the plain tally
  const sizes = s.maps.map(m => value(m.count)).filter(Boolean);
  const line = s.kind === 'hex' ? (sizes.length ? `from ${short(Math.min(...sizes))} to ${short(Math.max(...sizes))}` : '')
    : s.kind === 'grid' ? '' : `${s.maps.length} ${s.maps.length === 1 ? 'map' : 'maps'}${total ? ` · ${short(total)} items` : ''}`;
  if (line) h.append(el('p', 'tally', line));
  if (s.note) h.append(linked(el('p', 'kind-note'), s.note));
  return h;
}

// ---- layout A: the hive ---------------------------------------------------------------------------------------------
const SQ = 2 / Math.sqrt(3);          // pointy-top hexagon: height = width * 2/sqrt(3)
function hive(s) {
  const sec = el('section', 'kind kind-hex'); sec.append(head(s));
  const maps = [...s.maps]; const fi = Math.max(0, maps.findIndex(m => m.featured)); const featured = maps.splice(fi, 1)[0];
  const field = el('div', 'hive');
  const big = card(featured, 'hex featured'); field.append(big);
  const cells = maps.map(m => { const c = card(m, 'hex'); field.append(c); return c; });
  sec.append(field);
  // positions: the featured hexagon on the left, as tall as three honeycomb rows; the others fill the honeycomb beside
  // it column by column (6, 7 or 8 maps all close into one cluster). Narrow screens: featured on top, two per row below.
  const place = () => {
    const CW = field.clientWidth; if (!CW) return;
    const g = CW < 560 ? 6 : 10, n = cells.length;
    if (CW < 700) {
      // Narrow screens: one tessellation, nothing overlapping. The featured hexagon is exactly two small hexagons wide,
      // so the first row of two nests flush under its lower edges; then rows of one (centered) and two alternate.
      const BW = Math.min(CW, 460), x0 = (CW - BW) / 2, W = (BW - g) / 2, H = W * SQ, FW = BW, FH = FW * SQ;
      Object.assign(big.style, { left: x0 + 'px', top: '0px', width: FW + 'px', height: FH + 'px' });
      const step = 0.75 * H + g * 0.866, y0 = 0.875 * FH + g * 0.866;
      let i = 0, r = 0, bottom = FH;
      while (i < n) {
        const two = r % 2 === 0, k = Math.min(two ? 2 : 1, n - i), top = y0 + r * step;
        for (let j = 0; j < k; j++, i++) Object.assign(cells[i].style, { left: (x0 + (two ? j * (W + g) : (W + g) / 2)) + 'px', top: top + 'px', width: W + 'px', height: H + 'px' });
        bottom = top + H; r++;
      }
      field.style.height = bottom + 'px';
      return;
    }
    // featured: three rows tall, so its width is 2.5 W + 1.5 g; then the columns, the middle row offset by half
    const rows = 3, cols = Math.ceil(n / rows);
    const W = Math.min(340, (CW - g * (cols + 2)) / (cols + 3)), H = W * SQ;
    const FH = 2.5 * H + 2 * g * 0.866, FW = FH / SQ;
    const used = FW + g + cols * (W + g) + (n > 1 ? (W + g) / 2 : 0) - g, left = Math.max(0, (CW - used) / 2);
    Object.assign(big.style, { left: left + 'px', top: '0px', width: FW + 'px', height: FH + 'px' });
    const x0 = left + FW + g;
    // the honeycomb fills column by column (so it stays one cluster), but the maps are read row by row
    const spots = cells.map((_, i) => ({ col: Math.floor(i / rows), r: i % rows })).sort((p, q) => p.r - q.r || p.col - q.col);
    cells.forEach((c, i) => { const { col, r } = spots[i];
      Object.assign(c.style, { left: (x0 + col * (W + g) + (r % 2) * (W + g) / 2) + 'px', top: (r * (0.75 * H + g * 0.866)) + 'px', width: W + 'px', height: H + 'px' }); });
    field.style.height = FH + 'px';
  };
  new ResizeObserver(() => requestAnimationFrame(place)).observe(field);
  return sec;
}

// ---- layout B: a stage that plays each map in turn, beside an index --------------------------------------------------
function stage(s) {
  const sec = el('section', 'kind kind-hex kind-stage'); sec.append(head(s));
  const wrap = el('div', 'stage-wrap');
  const screen = el('a', 'stage card'); const media = el('div', 'media');
  const still = new Image(); still.alt = ''; still.className = 'still'; media.append(still);
  const v = el('video'); v.muted = true; v.defaultMuted = true; v.playsInline = true; v.preload = 'none';
  v.setAttribute('muted', ''); v.setAttribute('playsinline', ''); v.setAttribute('aria-hidden', 'true'); media.append(v); videos.add(v);
  const frame = el('div', 'frame'); frame.append(media); screen.append(frame);
  const cap = el('div', 'label'); const cCount = el('span', 'count'), cName = el('span', 'name'), cNote = el('span', 'note'); cap.append(cCount, cName, cNote); screen.append(cap);
  const list = el('ol', 'index');
  let cur = -1, held = false;
  const show = (i, autoplay = true) => {
    if (i === cur) return; cur = i; const m = s.maps[i];
    screen.href = m.href; screen.setAttribute('aria-label', `${m.name}, ${m.count}. ${m.note || ''}`);
    still.src = m.poster || m.thumb; v.poster = m.poster || ''; v.dataset.src = m.preview || ''; v.removeAttribute('src'); v.load();
    if (v._visible || autoplay) { v.src = v.dataset.src; }
    cCount.textContent = m.count || ''; cName.textContent = m.name; cNote.textContent = m.note || '';
    [...list.children].forEach((li, k) => li.classList.toggle('on', k === i));
    want.set(v, v._visible && !REDUCED.matches && !held); sync(v);
  };
  s.maps.forEach((m, i) => {
    const li = el('li'); const a = el('a', 'row'); a.href = m.href;
    const pic = new Image(); pic.alt = ''; pic.loading = 'lazy'; pic.src = m.poster || m.thumb; pic.className = 'chip';
    const t = el('span', 'row-text'); t.append(el('span', 'name', m.name)); if (m.note) t.append(el('span', 'note', m.note));
    a.append(pic, t, el('span', 'count', m.count || ''));
    a.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse') { held = true; show(i); } });
    a.addEventListener('focus', () => { held = true; show(i); });
    li.append(a); list.append(li);
  });
  list.addEventListener('pointerleave', () => { held = false; want.set(v, v._visible && !REDUCED.matches); sync(v); });
  v.addEventListener('ended', () => { if (!held) show((cur + 1) % s.maps.length); });     // one loop each, then the next map
  wrap.append(screen, list); sec.append(wrap);
  seen.observe(screen);
  askable(screen, v);
  const fi = Math.max(0, s.maps.findIndex(m => m.featured)); show(fi, false);
  return sec;
}

// ---- photo grids and 3D worlds --------------------------------------------------------------------------------------
function tiles(s, cls) {
  const sec = el('section', 'kind ' + cls); sec.append(head(s));
  const row = el('div', 'tiles'); for (const m of s.maps) row.append(card(m, cls === 'kind-world' ? 'wide world' : 'square'));
  sec.append(row);
  if (cls === 'kind-world') for (const c of row.children) scrubbable(c);
  return sec;
}
/** a 3D sway loop: the pointer (or a sideways drag on touch) turns it; letting go resumes the sway */
function scrubbable(cardEl) {
  const v = cardEl.querySelector('video'); if (!v) return;
  const hint = el('span', 'hint', 'move across to turn'); cardEl.querySelector('.frame').append(hint);
  let pending = null, resume = 0;
  const seekTo = x => {      // x 0..1 -> the frame whose sway angle matches: angle = A sin(2 pi t / T)
    const T = v.duration; if (!T) return;
    const a = Math.max(-1, Math.min(1, 2 * x - 1)), t = (Math.asin(a) / (2 * Math.PI) + 1) % 1 * T;
    pending = t;
    if (!seekTo.raf) seekTo.raf = requestAnimationFrame(() => { seekTo.raf = 0; if (pending != null) { v.fastSeek ? v.fastSeek(pending) : (v.currentTime = pending); pending = null; } });
  };
  const hold = on => { v._held = on; want.set(v, v._visible && !on && (!REDUCED.matches || v._asked)); sync(v); };
  const media = cardEl.querySelector('.frame');
  media.addEventListener('pointermove', e => {
    if (e.pointerType === 'touch' && !e.isPrimary) return;
    if (e.pointerType === 'mouse' || e.buttons) { load(v); hold(true); const r = media.getBoundingClientRect(); seekTo((e.clientX - r.left) / r.width); clearTimeout(resume); }
  });
  media.addEventListener('pointerleave', () => { clearTimeout(resume); resume = setTimeout(() => hold(false), 600); });
  media.addEventListener('pointerup', e => { if (e.pointerType !== 'mouse') { clearTimeout(resume); resume = setTimeout(() => hold(false), 1500); } });
}

// ---- the page -------------------------------------------------------------------------------------------------------
const root = document.getElementById('sections');
for (const s of sections) {
  if (s.kind === 'hex') root.append(LAYOUT === 'b' ? stage(s) : hive(s));
  else root.append(tiles(s, s.kind === 'world' ? 'kind-world' : 'kind-grid'));
}
{ // the other layout, one link away while the owner compares them
  const sw = document.getElementById('layout-switch');
  if (sw) { sw.href = LAYOUT === 'b' ? location.pathname : '?layout=b'; sw.textContent = LAYOUT === 'b' ? 'layout A: the hive' : 'layout B: stage and index'; }
}
