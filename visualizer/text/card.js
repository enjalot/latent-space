/** card: aim at a cell and a readable card of its top titles appears (this replaces the picture prototype's ring of
 *  photos). Three lines are there at once (they came with the cluster's preview pack); the card then fills to eight
 *  from the cell's own list (one ranged request, after a short dwell). The card is a fixed size and stands in a fixed
 *  place, so nothing shifts as it fills or as you sweep across cells. Nothing in it is clickable: a click still opens the cell.
 *  DOM only; does not own what "aiming" means. */
const LINES = 8, DWELL = 140;

export function createCard({ root, source, noun }) {
  root.className = 'card-root'; root.innerHTML = `<div class="tcard"><div class="k"></div><div class="h"></div><ol>${'<li></li>'.repeat(LINES)}</ol><div class="f"></div></div>`;
  const el = root.firstChild, K = el.querySelector('.k'), Hd = el.querySelector('.h'), F = el.querySelector('.f'), rows = [...el.querySelectorAll('li')];
  let now = null, seq = 0, timer = 0;
  const fill = items => rows.forEach((li, k) => { const it = items[k]; li.className = it ? '' : 'empty'; li.replaceChildren();
    if (!it) return; const t = document.createElement('b'); t.textContent = it.snippet || !it.year ? it.title : `${it.title} (${it.year})`; li.append(t);      // a title alone takes both lines
    const extra = it.snippet || ''; if (extra) { const s = document.createElement('span'); s.textContent = extra; li.append(s); } });
  return {
    get leaf() { return now ? now.leaf : -1; },
    hide() { if (!now) return; now = null; seq++; clearTimeout(timer); el.classList.remove('on'); },
    /** @param cell from createCell()  @param leaf index  @param texts { name(l), preview(l) } once the cluster's names are in, else null */
    show(cell, leaf, texts) {
      if (now && now.cell === cell && now.leaf === leaf && now.had === !!texts) return;
      const mine = ++seq, L = cell.leaves[leaf]; now = { cell, leaf, had: !!texts }; clearTimeout(timer);
      K.textContent = `cell · ${L.count} ${L.count === 1 ? noun[0] : noun[1]}`; Hd.textContent = texts ? texts.name(leaf) || '' : '';
      fill(texts ? texts.preview(leaf).map(t => ({ title: t })) : []); F.textContent = 'click to open the whole list'; el.classList.add('on');
      timer = setTimeout(() => source.quick(cell.cluster, leaf, LINES).then(q => { if (mine !== seq) return; fill(q.items); F.textContent = q.n > LINES ? `and ${q.n - LINES} more · click to open the whole list` : 'click to open the list'; }, () => {}), DWELL);
    },
  };
}
