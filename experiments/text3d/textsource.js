/** textsource: every title and passage the prototype shows, behind one small interface, so where text comes from can
 *  change in one place. Today: the pack track's text tiles (./texttiles.js, kept in this folder since 2026-11-29;
 *  the pack lab page links to it), one ranged request per player action. The tiles are the pack track's builder run again with the
 *  naming track's names (jobs/tiles.sh): /data2/hunt-lab/text/proto/tiles/<world>/.
 *    cells(cluster)             entering a cluster: every cell's name, icon id and up to 3 preview lines
 *    titles(cluster, leaf)      aiming at / opening a cell: its full list
 *    passage(cluster, leaf, i)  Wikipedia: the passage itself, original case
 *  A cell = a leaf of the world bundle (clusters/<id>.json leaves[leaf]). */
import { TextTiles } from './texttiles.js';
import { wordStart } from './celltext.js';

export function createTextSource(world) {
  const tt = new TextTiles(`/hunt-lab/data/text/proto/tiles/${world.name}/`, { previews: 'whole' });
  const where = new Map();
  /** { top, base, box }: the cluster's container in the tiles, and the index of its first cell there */
  const locate = c => { if (!where.has(c.id)) where.set(c.id, (async () => { const { top, cell } = await tt.locate(c.id, 0), box = await tt.container(top); return { top, base: cell, box, s: c.id - tt.manifest.tops.sub_start[top] }; })().catch(err => { where.delete(c.id); throw err; })); return where.get(c.id); };
  return {
    kind: world.dataset === 'wikipedia' ? 'passages' : 'titles', tiles: tt,
    /** OpenAlex: Map(topic name -> topic id), from the tiles' label table (a cell is named after its majority topic) */
    topicIds() { return this._topics ||= tt.labels().then(Lb => new Map((Lb.topic || []).map((n, i) => [n, i]))); },
    get stats() { return tt.stats; },
    async cells(c) {
      const w = await locate(c), pv = await tt.previews(w.top, w.s);
      return { name: l => w.box.name[w.base + l], icon: l => w.box.icon[w.base + l], count: l => w.box.count[w.base + l], preview: l => pv[l] || [] };
    },
    /** @returns [{ title, meta, snippet, link }] in the cell's own order. OpenAlex: meta = "year · field", link = DOI.
     *  Wikipedia: title = article, snippet = how the passage starts, link = the article. */
    async titles(c, leaf) {
      const w = await locate(c), cell = w.base + leaf, list = await tt.titles(w.top, cell), Lb = await tt.labels(), out = [];
      if (list.kind === 'passages') {
        for (let i = 0; i < list.n; i++) { const title = list.title(i); out.push({ title, meta: list.chunk[i] ? `passage ${list.chunk[i] + 1} of the article` : 'opening of the article', snippet: wordStart(list.snippet[i], !list.chunk[i]), link: Lb.link.replace('{title_}', encodeURIComponent(title.replace(/ /g, '_'))) }); }
        return out;
      }
      const first = list.n ? await tt.record(w.top, cell, 0).catch(() => null) : null;       // one request brings the whole cell's DOIs
      for (let i = 0; i < list.n; i++) { const r = first ? await tt.record(w.top, cell, i) : null, tp = list.topic(i), sf = Lb.topic_subfield[tp];
        out.push({ title: list.title[i] || '(untitled)', meta: [list.year(i), Lb.field[Lb.subfield_field[sf]], Lb.topic[tp]].filter(Boolean).join(' · '), snippet: '', link: r?.link || null, type: r?.type || '' }); }
      return out;
    },
    /** the list without the links (no second request): what the aim card shows */
    async quick(c, leaf, n = 8) {
      const w = await locate(c), list = await tt.titles(w.top, w.base + leaf), out = [];
      for (let i = 0; i < Math.min(n, list.n); i++) out.push(list.kind === 'passages' ? { title: list.title(i), snippet: wordStart(list.snippet[i], !list.chunk[i]) } : { title: list.title[i] || '(untitled)', year: list.year(i) });
      return { n: list.n, items: out };
    },
    async passage(c, leaf, i) { const w = await locate(c); return tt.record(w.top, w.base + leaf, i); },
  };
}
