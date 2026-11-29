/** sheet: a leaf opened as a contact sheet of its images (full 256 px thumbnails fetched by HTTP range as they scroll into view),
 *  and a viewer for one image at a time. Built for a phone first:
 *    the sheet    pull down from the top, tap outside the cards, the close button, Esc, or the browser's back
 *    the viewer   tap a card to open; swipe left / right (or arrow keys) for the next image; swipe up or down, tap
 *                 outside the picture, the × button, Esc or back to return to the sheet
 *  Back works because opening the sheet and opening the viewer each add a history entry. */
import { fetchThumb, thumbRef } from './world.js';

export function createSheet({ root, onPick, onClose }) {
  let open = null, depth = 0;                 // depth: history entries we have added (0, 1 sheet, 2 sheet + viewer)
  let ours = 0;                               // popstate events still to come from our own history.back() / go(): not the user's
  let openedAt = 0;                           // the tap that opens a leaf ends with a click that lands on this overlay: ignore clicks for a moment
  const fresh = () => performance.now() - openedAt < 500;
  root.addEventListener('click', e => { if ((e.target === root || e.target.classList.contains('spread')) && !fresh()) close(); });
  addEventListener('popstate', () => {          // the browser's back button or gesture
    if (ours > 0) { ours--; return; }
    if (!open || depth === 0) return;
    if (open.viewer) { depth = 1; closeViewer(true); } else { depth = 0; close(true); }
  });
  addEventListener('keydown', e => {
    if (!open?.viewer) return;
    if (e.code === 'ArrowRight') { step(1); e.stopPropagation(); } else if (e.code === 'ArrowLeft') { step(-1); e.stopPropagation(); }
    else if (e.code === 'Escape') { closeViewer(); e.stopImmediatePropagation(); }
  }, true);

  function close(fromHistory = false) {
    if (!open) return;
    const back = fromHistory ? 0 : depth; depth = 0;
    open.abort.abort(); open.observer.disconnect(); for (const u of open.urls) URL.revokeObjectURL(u);
    root.classList.remove('open'); root.style.transform = ''; root.style.opacity = ''; root.replaceChildren(); const was = open; open = null; onClose?.(was);
    if (back) { ours++; history.go(-back); }                  // drop the entries we added, so back does not land on a closed sheet
  }

  // ---- the viewer: one image, large -----------------------------------------------------------------------------------
  function openViewer(i) {
    if (!open) return;
    if (!open.viewer) {
      const v = document.createElement('div'); v.className = 'viewer';
      v.innerHTML = '<div class="frame card held"><img alt=""></div><div class="info"></div><div class="count"></div><button type="button" class="pill x" aria-label="Back to the sheet">×</button><button type="button" class="nav prev" aria-label="Previous image">‹</button><button type="button" class="nav next" aria-label="Next image">›</button>';
      v.querySelector('.x').onclick = () => closeViewer(); v.querySelector('.prev').onclick = () => step(-1); v.querySelector('.next').onclick = () => step(1);
      v.addEventListener('click', e => { if (e.target === v && !v.dragged) closeViewer(); });
      drag(v, v.querySelector('.frame'), {
        move(dx, dy, frame, axis) { frame.style.transition = 'none'; frame.style.transform = axis === 'x' ? `translate(calc(-50% + ${dx}px), -50%)` : `translate(-50%, calc(-50% + ${dy}px)) scale(${Math.max(0.6, 1 - Math.abs(dy) / 900)})`; if (axis === 'y') v.style.background = `rgba(8, 5, 10, ${Math.max(0.2, 0.93 - Math.abs(dy) / 500)})`; },
        end(dx, dy, frame, axis, fast) {
          frame.style.transition = ''; v.style.background = '';
          if (axis === 'y' && (Math.abs(dy) > 90 || fast)) return closeViewer();
          if (axis === 'x' && (Math.abs(dx) > 60 || fast) && step(dx < 0 ? 1 : -1, dx < 0 ? -1 : 1)) return;
          frame.style.transform = '';
        } });
      root.append(v); open.viewer = v; history.pushState({ hunt: 'viewer' }, ''); depth = 2;
    }
    showIn(i, 0);
  }
  function showIn(i, from) {
    open.ensure?.(i);
    const v = open.viewer, frame = v.querySelector('.frame'), img = frame.querySelector('img'), card = open.spread.querySelector(`.card[data-i="${i}"]`);
    open.at = i; frame.classList.remove('hit', 'miss'); v.querySelector('.count').textContent = `${i - open.a + 1} of ${open.b - open.a}`;
    v.querySelector('.prev').disabled = i <= open.a; v.querySelector('.next').disabled = i >= open.b - 1;
    const info = v.querySelector('.info'); info.replaceChildren();
    open.cell.info?.(i, open.abort.signal).then(d => { if (d && open?.at === i && open.viewer === v) info.replaceChildren(...caption(d)); }, () => {});
    const set = url => { if (open?.at === i) img.src = url; };
    img.removeAttribute('src');
    if (card?.querySelector('img').src) set(card.querySelector('img').src);
    else open.cell.refsReady.then(refs => refs && fetchThumb(thumbRef(refs, i), open.abort.signal)).then(blob => { if (blob && open) { const url = URL.createObjectURL(blob); open.urls.push(url); set(url); } }, () => {});
    if (from) { frame.style.transition = 'none'; frame.style.transform = `translate(calc(-50% + ${from * 60}vw), -50%)`; frame.style.opacity = 0; void frame.offsetWidth; frame.style.transition = ''; frame.style.transform = ''; frame.style.opacity = ''; }
    else frame.style.transform = '';
    open.spread.querySelectorAll('.card.at').forEach(c => c.classList.remove('at')); card?.classList.add('at');
    onPick?.({ row: open.cell.rows[i], index: i, leaf: open.leaf, card: frame });
  }
  // what is known about the open picture: up to three short lines under it (world.js fetchInfo; fields in build_info.py)
  const SOURCES = { laion: 'LAION', coyo: 'COYO', cc12m: 'CC12M', 'commoncatalog-cc-by': 'CommonCatalog CC-BY', megalith10m: 'Megalith-10M' };
  function caption(d) {
    const line = (cls, ...parts) => { const el = document.createElement('div'); el.className = cls; el.append(...parts.filter(Boolean).flatMap((p, k) => (k ? [' · ', p] : [p]))); return el; };
    const link = (href, text) => Object.assign(document.createElement('a'), { href, textContent: text, target: '_blank', rel: 'noopener noreferrer' });
    if (d.kind === 'bl') return [
      d.t && line('title', d.t),
      line('by', d.au, [d.pl, d.pub].filter(Boolean).join(': '), d.y && String(d.y)),
      line('ref', `British Library ${d.book}`, [d.vol && d.vol !== '0' && `vol. ${d.vol}`, d.p && `p. ${+d.p || d.p}`].filter(Boolean).join(', '), d.f && link(d.f, 'on Flickr')),
    ].filter(Boolean);
    let host = ''; try { host = d.u ? new URL(d.u).hostname.replace(/^www\./, '') : ''; } catch { host = ''; }
    const src = SOURCES[d.s] || (d.s?.startsWith('synthetic-') ? `Synthetic (${d.s.slice(10)})` : d.s);
    return [line('ref', src, d.w && d.h && `${d.w} × ${d.h}`, d.u && host && link(d.u, `original at ${host}`))];
  }
  /** the next (+1) or previous (-1) image; false at either end */
  function step(d, from = d) { if (!open?.viewer) return false; const i = open.at + d; if (i < open.a || i >= open.b) return false; showIn(i, from); return true; }
  function closeViewer(fromHistory = false) {
    if (!open?.viewer) return;
    const v = open.viewer; open.viewer = null; v.classList.add('going'); setTimeout(() => v.remove(), 180);
    open.spread.querySelector('.card.at')?.scrollIntoView({ block: 'nearest' });
    if (!fromHistory && depth === 2) { depth = 1; ours++; history.back(); } else depth = Math.min(depth, 1);
  }

  /** a drag on `el` that settles on one axis; reports to move / end with the travelled distance and whether it was a flick */
  function drag(el, target, { move, end, can = () => true }) {
    let s = null;
    el.addEventListener('pointerdown', e => { if (e.pointerType === 'mouse' && e.button !== 0) return; if (e.target.closest('button, a') || !can(e)) return; s = { x: e.clientX, y: e.clientY, t: performance.now(), axis: null, id: e.pointerId }; el.dragged = false; });
    el.addEventListener('pointermove', e => {
      if (!s || e.pointerId !== s.id) return; const dx = e.clientX - s.x, dy = e.clientY - s.y;
      if (!s.axis) { if (Math.hypot(dx, dy) < 8) return; s.axis = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y'; if (!can(e, s.axis, dy)) { s = null; return; } el.setPointerCapture(e.pointerId); el.dragged = true; }
      move(dx, dy, target, s.axis); e.preventDefault();
    });
    const up = e => { if (!s || e.pointerId !== s.id) return; const st = s; s = null; if (!st.axis) return; const dx = e.clientX - st.x, dy = e.clientY - st.y, ms = performance.now() - st.t;
      end(dx, dy, target, st.axis, ms < 260 && Math.hypot(dx, dy) > 40); setTimeout(() => { el.dragged = false; }, 0); };
    el.addEventListener('pointerup', up); el.addEventListener('pointercancel', up);
  }

  // pull the whole sheet down to put it away: from the header, or from the cards when they are scrolled to the top.
  // Touch events, so the pull can be claimed from the browser's own scrolling.
  { let s = null;
    root.addEventListener('touchstart', e => { s = null; if (!open || open.viewer || e.touches.length !== 1) return; const t = e.touches[0];
      if (!e.target.closest('header') && open.spread.scrollTop > 0) return; s = { x: t.clientX, y: t.clientY, t: performance.now(), on: false }; }, { passive: true });
    root.addEventListener('touchmove', e => { if (!s || !open) return; const t = e.touches[0], dx = t.clientX - s.x, dy = t.clientY - s.y;
      if (!s.on) { if (Math.hypot(dx, dy) < 8) return; if (dy <= 0 || Math.abs(dx) > Math.abs(dy)) { s = null; return; } s.on = true; root.dragged = true; }
      e.preventDefault(); const y = Math.max(0, dy); root.style.transition = 'none'; root.style.transform = `translateY(${y}px)`; root.style.opacity = String(Math.max(0.35, 1 - y / 700)); s.dy = y; }, { passive: false });
    const end = () => { if (!s) return; const st = s; s = null; if (!st.on) return; root.style.transition = ''; setTimeout(() => { root.dragged = false; }, 0);
      if (st.dy > 120 || (performance.now() - st.t < 260 && st.dy > 40)) close(); else { root.style.transform = ''; root.style.opacity = ''; } };
    root.addEventListener('touchend', end); root.addEventListener('touchcancel', end); }

  /** @param cell from createCell()  @param leaf leaf index  @param found optional: position (in the cluster's interior file) of an image to point out */
  function show(cell, leaf, found = -1) {
    close();
    const { start, count } = cell.leaves[leaf], a = start, b = start + count;
    const abort = new AbortController(), urls = [];
    const head = document.createElement('header');
    head.innerHTML = `<i class="grab" aria-hidden="true"></i><span><b>${count}</b> image${count === 1 ? '' : 's'} in this leaf</span>`;
    const x = Object.assign(document.createElement('button'), { type: 'button', textContent: 'close', className: 'pill' }); x.onclick = () => close(); head.append(x);
    const spread = document.createElement('div'); spread.className = 'spread';
    const stats = { bytes: 0, loaded: 0 };
    const observer = new IntersectionObserver(entries => {
      for (const en of entries) {
        if (!en.isIntersecting) continue;
        observer.unobserve(en.target);
        const i = +en.target.dataset.i;
        cell.refsReady.then(refs => {
          if (!refs) throw new Error('no thumbnail refs');
          return fetchThumb(thumbRef(refs, i), abort.signal);
        }).then(blob => {
          const url = URL.createObjectURL(blob); urls.push(url); stats.bytes += blob.size; stats.loaded++;
          const img = en.target.querySelector('img'); img.src = url; img.onload = () => en.target.classList.add('ready');
          if (open?.viewer && open.at === i) open.viewer.querySelector('.frame img').src = url;
        }, err => { if (err.name !== 'AbortError') { en.target.classList.add('missing'); console.warn('thumbnail unavailable', cell.rows[i], err.message); } });
      }
    }, { root: spread, rootMargin: '300px' });
    // cards are made a page at a time as the sheet is scrolled (a leaf of the 103.6M world can hold tens of thousands of images)
    const STEP = 600; let made = a;
    const more = n => { const end = Math.min(b, made + n); for (let i = made; i < end; i++) {
      const card = document.createElement('button'); card.type = 'button'; card.className = 'card'; card.dataset.i = i; card.dataset.row = cell.rows[i];
      card.style.setProperty('--tilt', `${(((i * 2654435761) >>> 0) % 900) / 100 - 4.5}deg`);
      card.append(document.createElement('img'));
      card.onclick = () => { if (!root.dragged && !fresh()) openViewer(i); };          // the tap that opened the leaf must not also open the picture now under the finger
      if (i === found) card.classList.add('found');
      spread.append(card); observer.observe(card);
    } made = end; };
    more(Math.max(STEP, found >= a ? found - a + 60 : 0));
    spread.addEventListener('scroll', () => { if (made < b && spread.scrollTop + spread.clientHeight > spread.scrollHeight - 1500) more(STEP); }, { passive: true });
    root.append(head, spread); root.classList.add('open');
    open = { cell, leaf, a, b, at: -1, spread, viewer: null, abort, observer, urls, stats, ensure: i => { while (i >= made && made < b) more(STEP); } }; openedAt = performance.now();
    history.pushState({ hunt: 'sheet' }, ''); depth = 1;
    spread.querySelector('.found')?.scrollIntoView({ block: 'center' });
  }
  return { show, close: () => close(), get open() { return open; } };
}
