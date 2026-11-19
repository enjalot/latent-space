/** peek: point at a leaf cube and about ten of its pictures pop out of it into a ring on the screen; look away and they
 *  drop back in. Meant to be immediate: the first pictures are drawn at once from the interior atlas the cell already
 *  holds (64 px tiles), and each is replaced by its full thumbnail as it arrives. Nothing here is clickable, so a tap
 *  still opens the leaf. DOM only; does not own what "pointing at" means. */
import { fetchThumb, thumbRef } from './world.js';

const COUNT = 10, OUT_MS = 230, IN_MS = 120, KEEP = 24;

/** n places along a rounded rectangle just inside the screen edges, evenly spaced along it, starting at 3 o'clock and
 *  going clockwise on screen. (A superellipse: square-ish sides, round corners.) */
function ringPlaces(n, cx, cy, a, b) {
  const P = 360, pts = [], len = [0];
  for (let i = 0; i <= P; i++) { const t = i / P * Math.PI * 2, c = Math.cos(t), s = Math.sin(t); pts.push([cx + a * Math.sign(c) * Math.abs(c) ** 0.5, cy + b * Math.sign(s) * Math.abs(s) ** 0.5]);
    if (i) len.push(len[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])); }
  const out = []; let j = 0;
  for (let k = 0; k < n; k++) { const want = k / n * len[P]; while (j < P && len[j + 1] < want) j++; out.push(pts[j]); }
  return out;
}

export function createPeek({ root, world, onOpen }) {
  let now = null, seq = 0;
  const cache = new Map();                              // "cluster:leaf" -> { urls: [blob url or null] }, a few leaves so going back to one is instant

  /** which images of a leaf to show: its own samples first (nearest its centre), then others spread through it */
  function pick(leaf, count) {
    const out = leaf.sample.slice(0, count), have = new Set(out), more = count - out.length;
    if (more > 0 && leaf.count > out.length) { const step = leaf.count / (more + 1);
      for (let k = 1; k <= more * 3 && out.length < Math.min(count, leaf.count); k++) { const i = leaf.start + Math.min(leaf.count - 1, Math.floor(k * step / 3)); if (!have.has(i)) { have.add(i); out.push(i); } } }
    return out;
  }
  function hide() {
    if (!now) return; const was = now; now = null; seq++;
    was.abort.abort(); was.el.classList.remove('out'); was.el.style.setProperty('--ms', IN_MS + 'ms');
    setTimeout(() => was.el.remove(), IN_MS + 40);
  }
  /** @param cell from createCell()  @param leaf leaf index  @param anchor { x, y } in pixels: where the cube is on screen
   *  @param more where the "and N more" stack goes when the leaf holds more than is shown: 'cube' (on the cube) or 'three' (at 3 o'clock) */
  function show(cell, leaf, anchor, more = 'cube') {
    if (now && now.cell === cell && now.leaf === leaf && now.more === more) return;
    hide();
    const L = cell.leaves[leaf], extra = L.count > COUNT, shown = extra ? COUNT - 1 : Math.min(COUNT, L.count), ids = pick(L, shown), id = `${cell.cluster.id}:${leaf}`, W = innerWidth, H = innerHeight, short = Math.min(W, H);
    const size = Math.round(Math.max(76, Math.min(190, short * 0.19)));
    // the pictures sit along a rounded rectangle near the edges of the screen, clear of the middle
    const top = 64, side = size * 0.62 + 6, slots = extra && more === 'three' ? shown + 1 : shown;
    const places = ringPlaces(slots, W / 2, top / 2 + H / 2, W / 2 - side, (H - top) / 2 - side);
    const el = document.createElement('div'); el.className = 'peek-ring'; el.style.setProperty('--ms', OUT_MS + 'ms');
    const ia = world.top.interiorAtlas, per = ia.tilesPerSide, page = per * per, abort = new AbortController(), mine = ++seq;
    const held = cache.get(id) || { urls: [] }; cache.delete(id); cache.set(id, held);
    while (cache.size > KEEP) { const [k, v] = cache.entries().next().value; for (const u of v.urls) if (u) URL.revokeObjectURL(u); cache.delete(k); }
    const place = (card, x, y, k) => { card.style.cssText = `width:${size}px;height:${size}px;--x0:${anchor.x - size / 2}px;--y0:${anchor.y - size / 2}px;--x:${x - size / 2}px;--y:${y - size / 2}px;--d:${k * 14}ms;--tilt:${((k * 37) % 9) - 4}deg`; };
    ids.forEach((i, k) => {
      const card = document.createElement('div'); card.className = 'peek-card'; const at = places[extra && more === 'three' ? k + 1 : k]; place(card, at[0], at[1], k);
      const s = L.sample.indexOf(i);
      if (s >= 0 && s < L.tiles) {                       // at once: this picture's tile of the interior atlas, already in the browser's cache
        const t = L.tile + s, inner = size - 10, tile = t % page;
        const low = document.createElement('i'); low.style.cssText = `background-image:url(${world.base}${ia.pattern.replace('<id>', cell.cluster.id).replace('<page>', Math.floor(t / page))});background-size:${per * inner}px ${per * inner}px;background-position:${-(tile % per) * inner}px ${-Math.floor(tile / per) * inner}px`;
        card.append(low);
      }
      const img = document.createElement('img'); img.alt = ''; card.append(img);
      const put = url => { img.onload = () => card.classList.add('sharp'); img.src = url; };
      if (held.urls[k]) put(held.urls[k]);
      else cell.refsReady.then(refs => refs ? fetchThumb(thumbRef(refs, i), abort.signal) : null).then(blob => { if (!blob) return; const url = URL.createObjectURL(blob); held.urls[k] = url; if (mine === seq) put(url); }, () => {});
      el.append(card);
    });
    if (extra) {                                         // the rest of the leaf: a small stack of photos you can press to open it
      const b = document.createElement('button'); b.type = 'button'; b.className = 'peek-card peek-more'; b.title = 'Open this leaf';
      const at = more === 'three' ? places[0] : [anchor.x, anchor.y]; place(b, at[0], at[1], shown); b.style.setProperty('--tilt', '0deg');
      b.innerHTML = `<span class="stack"><i></i><i></i><i></i></span><span class="n">and <b>${(L.count - shown).toLocaleString('en-US')}</b> more</span>`;
      b.onclick = e => { e.stopPropagation(); onOpen?.(leaf); };
      el.append(b);
    }
    root.append(el); now = { cell, leaf, el, abort, more };
    void el.offsetWidth; el.classList.add('out');           // start at the cube, then fly out
  }
  return { show, hide, get leaf() { return now ? now.leaf : -1; } };
}
