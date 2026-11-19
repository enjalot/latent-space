/** peek: point at a leaf cube and about ten of its pictures pop out of it into a ring on the screen; look away and they
 *  drop back in. Meant to be immediate: the first pictures are drawn at once from the interior atlas the cell already
 *  holds (64 px tiles), and each is replaced by its full thumbnail as it arrives. Nothing here is clickable, so a tap
 *  still opens the leaf. DOM only; does not own what "pointing at" means. */
import { fetchThumb, thumbRef } from './world.js';

const COUNT = 10, OUT_MS = 230, IN_MS = 120, KEEP = 24;

export function createPeek({ root, world }) {
  let now = null, seq = 0;
  const cache = new Map();                              // "cluster:leaf" -> { urls: [blob url or null] }, a few leaves so going back to one is instant

  /** which images of a leaf to show: its own samples first (nearest its centre), then others spread through it */
  function pick(leaf) {
    const out = leaf.sample.slice(0, COUNT), have = new Set(out), more = COUNT - out.length;
    if (more > 0 && leaf.count > out.length) { const step = leaf.count / (more + 1);
      for (let k = 1; k <= more * 3 && out.length < Math.min(COUNT, leaf.count); k++) { const i = leaf.start + Math.min(leaf.count - 1, Math.floor(k * step / 3)); if (!have.has(i)) { have.add(i); out.push(i); } } }
    return out;
  }
  function hide() {
    if (!now) return; const was = now; now = null; seq++;
    was.abort.abort(); was.el.classList.remove('out'); was.el.style.setProperty('--ms', IN_MS + 'ms');
    setTimeout(() => was.el.remove(), IN_MS + 40);
  }
  /** @param cell from createCell()  @param leaf leaf index  @param anchor { x, y } in pixels: where the cube is on screen */
  function show(cell, leaf, anchor) {
    if (now && now.cell === cell && now.leaf === leaf) return;
    hide();
    const L = cell.leaves[leaf], ids = pick(L), id = `${cell.cluster.id}:${leaf}`, W = innerWidth, H = innerHeight, short = Math.min(W, H);
    const size = Math.round(Math.max(76, Math.min(190, short * 0.19))), R = Math.max(size * 1.05, Math.min(W / 2 - size * 0.58, H / 2 - size * 0.58, short * 0.4));
    // the ring sits around the middle of the screen, pulled a little toward the cube
    const cx = W / 2 + (anchor.x - W / 2) * 0.18, cy = H / 2 + (anchor.y - H / 2) * 0.18;
    const el = document.createElement('div'); el.className = 'peek-ring'; el.style.setProperty('--ms', OUT_MS + 'ms');
    const ia = world.top.interiorAtlas, per = ia.tilesPerSide, page = per * per, abort = new AbortController(), mine = ++seq;
    const held = cache.get(id) || { urls: [] }; cache.delete(id); cache.set(id, held);
    while (cache.size > KEEP) { const [k, v] = cache.entries().next().value; for (const u of v.urls) if (u) URL.revokeObjectURL(u); cache.delete(k); }
    ids.forEach((i, k) => {
      const a = -Math.PI / 2 + (k / ids.length) * Math.PI * 2, card = document.createElement('div'); card.className = 'peek-card';
      card.style.cssText = `width:${size}px;height:${size}px;--x0:${anchor.x - size / 2}px;--y0:${anchor.y - size / 2}px;--x:${cx + Math.cos(a) * R - size / 2}px;--y:${cy + Math.sin(a) * R * (H < W ? 1 : 1.08) - size / 2}px;--d:${k * 14}ms;--tilt:${((k * 37) % 9) - 4}deg`;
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
    root.append(el); now = { cell, leaf, el, abort };
    void el.offsetWidth; el.classList.add('out');           // start at the cube, then fly out
  }
  return { show, hide, get leaf() { return now ? now.leaf : -1; } };
}
