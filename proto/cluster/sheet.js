/** sheet: an opened leaf (same behaviour as proto/grid/sheet.js). A loose spread of the leaf's images (real
 *  256 px thumbnails, fetched by byte range as they scroll into view); tap one to hold it up large.
 *  Owns only its DOM; main.js decides what a pick means. */
import { fetchThumb, thumbRef } from './world.js';

export function createSheet({ root, onPick, onClose }) {
  let open = null;
  // the tap that opens a leaf ends with a click that lands on this overlay: ignore clicks for a moment after opening
  let openedAt = 0;
  root.addEventListener('click', e => { if ((e.target === root || e.target.classList.contains('spread')) && performance.now() - openedAt > 400) close(); });
  function close() {
    if (!open) return;
    open.abort.abort(); open.observer.disconnect(); for (const u of open.urls) URL.revokeObjectURL(u);
    root.classList.remove('open'); root.replaceChildren(); const was = open; open = null; onClose?.(was);
  }
  /** @param cell from createCell()  @param leaf leaf index  @param found optional: position (in the cluster's interior file) of an image to point out */
  function show(cell, leaf, found = -1) {
    close();
    const { start, count } = cell.leaves[leaf], a = start, b = start + count;
    const abort = new AbortController(), urls = [];
    const head = document.createElement('header');
    head.innerHTML = `<span><b>${count}</b> image${count === 1 ? '' : 's'} in this leaf</span>`;
    const x = Object.assign(document.createElement('button'), { type: 'button', textContent: 'close', className: 'pill' }); x.onclick = close; head.append(x);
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
        }, err => { if (err.name !== 'AbortError') { en.target.classList.add('missing'); console.warn('thumbnail unavailable', cell.rows[i], err.message); } });
      }
    }, { root: spread, rootMargin: '300px' });
    for (let i = a; i < b; i++) {
      const card = document.createElement('button'); card.type = 'button'; card.className = 'card'; card.dataset.i = i; card.dataset.row = cell.rows[i];
      card.style.setProperty('--tilt', `${(((i * 2654435761) >>> 0) % 900) / 100 - 4.5}deg`);
      card.append(document.createElement('img'));
      card.onclick = () => {
        if (card.classList.contains('held')) { card.classList.remove('held'); spread.classList.remove('holding'); return; }
        spread.querySelectorAll('.held').forEach(c => c.classList.remove('held'));
        card.classList.add('held'); spread.classList.add('holding');
        onPick?.({ row: cell.rows[i], index: i, leaf, card });
      };
      if (i === found) card.classList.add('found');
      spread.append(card); observer.observe(card);
    }
    root.append(head, spread); root.classList.add('open');
    open = { cell, leaf, abort, observer, urls, stats }; openedAt = performance.now();
    spread.querySelector('.found')?.scrollIntoView({ block: 'center' });
  }
  return { show, close, get open() { return open; } };
}
