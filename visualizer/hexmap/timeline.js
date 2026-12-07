/** timeline: a map that grows month by month, shown from one bundle (OpenAlex Live: the base to the end of 2025, then
 *  one collection per month of 2026). The manifest's design data declares it (a set with `timeline: true`, groups = the
 *  base and the months in order, per-cell works by month by block). As of month m:
 *  - a cell exists once its first works have arrived (its birth month), fading in as that month arrives; region names
 *    likewise (a new region's birth is its dominant month); far out, a texel exists as of its dominant collection's month;
 *  - arrivals are lit: this month's works in the strong accent, earlier 2026 months in a quieter tone, or "2026 so far"
 *    in the accent; a cell is lit by the arrivals' share of its works as of m, against a ramp around the map's own share
 *    that month (the above-average rule: a thin month spread over a big base lights only where it concentrates);
 *  - counts (pills, the trail's total) are as of m.
 *  Everything is driven by uniforms and per-cell counts uploaded once per block (gl.js iTL0..2): stepping or playing
 *  rebuilds nothing. The time bar (bottom of the map) steps, plays (a month a second, eased), and keeps its state in the
 *  hash (tm=<month index>, tmm=1 for the year so far). */
import { rgb1 } from './keyframes.js';

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const BACKOFF = [1000, 3000, 10000, 30000];
const fmt = n => Math.round(n).toLocaleString('en-US');
const short = n => (n >= 1e9 ? (n / 1e9).toPrecision(3) + 'B' : n >= 1e6 ? (n / 1e6).toPrecision(4) + 'M' : n >= 1e4 ? Math.round(n / 1e3) + 'K' : fmt(n));

export function createTimeline(B, R, D, G, opts = {}) {
  const set = D.timeline; if (!set) return null;
  const NG = set.groups.length, last = NG - 1, BS = B.baked.block;
  const meta = D.timelineMeta, mm0 = meta?.months || set.timeline?.groups || null;
  const months = set.groups.map((g, i) => {
    const key = mm0?.[i]?.key || B.collections[i]?.key || g.label, mm = /^(\d{4})-(\d\d)$/.exec(mm0?.[i]?.date || key);
    return { i, key, label: i === 0 ? (mm0?.[0]?.label || 'Before 2026') : mm ? `${MONTHS[+mm[2] - 1]} ${mm[1]}` : g.label, short: i === 0 ? 'Base' : mm ? MONTHS[+mm[2] - 1].slice(0, 3) : g.label, added: g.n };
  });
  const tlYear = months.find(m => /^\d{4}-\d\d$/.test(m.key))?.key.slice(0, 4) || '2026';
  let run = 0; for (const m of months) { run += m.added; m.total = run; }
  const data = new Map(); let inflight = 0, anim = null, playT = 0, disposed = false, indexCtrl = null, ro = null;
  const T = { m: last, mf: last, mode: 0, playing: false, months, last, set, index: null, onChange: () => {}, onStep: () => {}, stats: { blocks: 0 } };
  // timeline.json (timeline-1): regions' and families' birth and works by month, and each month's numbers, new regions and
  // the regions where most works landed; fetched once, retried, verified as JSON
  if (meta?.index) (async () => {
    for (let i = 0; i < 4 && !disposed; i++) {
      try {
        indexCtrl = new AbortController();
        const r = await fetch(D.base + meta.index, { cache: 'no-cache', signal: indexCtrl.signal });
        if (!r.ok) throw new Error(r.status);
        const j = await r.json();
        if (disposed) return;
        T.index = j; T.onChange(); T.onIndex?.(); return;
      } catch (e) {
        if (disposed || e?.name === 'AbortError') return;
        await new Promise(r => setTimeout(r, BACKOFF[i]));
      }
    }
  })();

  // ---- per-cell works by month, by block ---------------------------------------------------------------------------
  function ingest(blk, c) {
    const n = blk.n, p = [new Uint16Array(n * 4), new Uint16Array(n * 4), new Uint16Array(n * 4)], born = new Int8Array(n).fill(99);
    for (let i = 0; i < n; i++) for (let k = 0; k < NG && k < 12; k++) {
      const v = c[i * (NG + 1) + k]; p[k >> 2][i * 4 + (k & 3)] = Math.min(65535, v); if (v > 0 && born[i] === 99) born[i] = k;
    }
    const d = data.get(blk.id); Object.assign(d, { state: 'ready', c, p, born });
    if (blk.set) R.updateTL(blk.set, p); T.stats.blocks++;
  }
  /** fetch the month counts of the blocks being drawn; returns how many are missing */
  T.update = blocks => {
    let want = 0; const now = performance.now();
    for (const blk of blocks) {
      let d = data.get(blk.id); if (!d) data.set(blk.id, d = { state: 'none', tries: 0 });
      if (d.state === 'ready') continue; want++;
      if (d.state === 'loading' || (d.state === 'retry' && now < d.next) || inflight >= 3) continue;
      d.state = 'loading'; inflight++; d.ctrl = new AbortController();
      D.blockCounts(set.key, blk, d.ctrl.signal).then(c => { if (blk.state !== 'ready') { data.delete(blk.id); return; } ingest(blk, c); })
        .catch(e => { if (e.name === 'AbortError') { data.delete(blk.id); return; } d.tries++; d.state = 'retry'; d.next = performance.now() + BACKOFF[Math.min(d.tries - 1, 3)]; setTimeout(() => T.onChange(), BACKOFF[Math.min(d.tries - 1, 3)] + 20); })
        .finally(() => { inflight--; T.onChange(); });
    }
    return want;
  };
  T.addBlock = blk => { const d = data.get(blk.id); if (d?.state === 'ready' && blk.set) R.updateTL(blk.set, d.p); };
  T.removeBlock = blk => { const d = data.get(blk.id); d?.ctrl?.abort(); data.delete(blk.id); };
  T.pending = () => inflight + (anim ? 1 : 0);
  T.dispose = () => { disposed = true; indexCtrl?.abort(); ro?.disconnect(); T.pause(); for (const d of data.values()) d.ctrl?.abort(); data.clear(); bar?.remove(); document.body.style.removeProperty('--tb-h'); };
  const slotOf = (b, i) => data.get(b.id);
  /** cell i of block b: does it exist as of the current month (null: not known yet) */
  T.bornOf = (b, i) => { const d = slotOf(b, i); return d?.state === 'ready' ? d.born[i] : null; };
  T.hidden = (b, i) => { const k = T.bornOf(b, i); return k !== null && k > T.m; };
  /** works in cell i of block b as of the current month (its final count until its data is in) */
  T.countOf = (b, i) => { const d = slotOf(b, i); if (d?.state !== 'ready') return b.count[i]; let s = 0; for (let k = 0; k <= T.m; k++) s += d.c[i * (NG + 1) + k]; return s; };
  /** a cell's works by month [base, m1, ...] (null until its block's data is in) */
  T.cellMonths = (b, i) => { const d = slotOf(b, i); return d?.state === 'ready' ? Array.from(d.c.subarray(i * (NG + 1), i * (NG + 1) + NG)) : null; };
  /** a region's birth month: the base, or for a region made by the 2026 arrivals the month that dominates it */
  T.clusterBorn = c => (!c ? 0 : T.index?.clusters?.birth ? T.index.clusters.birth[c.id] ?? 0 : c.state === 'new' && c.collection > 0 ? c.collection : 0);
  /** works of region (or family, kind 'families') id as of the current month; null without timeline.json */
  T.worksOf = (id, kind = 'clusters') => { const cs = T.index?.[kind]?.counts?.[id]; if (!cs) return null; let s = 0; for (let k = 0; k <= T.m && k < cs.length; k++) s += cs[k]; return s; };
  T.monthInfo = () => T.index?.months?.[T.m] || null;
  T.total = () => months[T.m].total;

  // ---- what the shaders get ----------------------------------------------------------------------------------------
  T.uniforms = theme => {
    const M = months[T.m], A = M.added / Math.max(1, M.total), Y = (M.total - months[0].total) / Math.max(1, M.total), acc = theme.palette.accent;
    const a1 = rgb1(acc), ground = rgb1(theme.mode === 'light' ? theme.palette.land : theme.palette.space), a2 = a1.map((v, j) => v * 0.55 + ground[j] * 0.45);
    return { m: T.m, mf: T.mf, mode: T.coloured || T.quiet ? 2 : T.mode, last, r: [A * 0.8, A * 4], r2: [Y * 0.6, Math.min(0.95, Y * 3)], acc: a1, acc2: a2 };
  };
  /** step the eased month; true while a transition runs (the frame loop keeps drawing) */
  T.tick = now => {
    if (!anim) return false;
    const u = Math.min(1, (now - anim.t0) / anim.ms), e = u < 0.5 ? 2 * u * u : 1 - (-2 * u + 2) ** 2 / 2;
    T.mf = anim.a + (anim.b - anim.a) * e; if (u >= 1) { T.mf = anim.b; anim = null; } return true;
  };

  // ---- moving in time ----------------------------------------------------------------------------------------------
  T.go = (m, animate = true) => {
    m = Math.max(0, Math.min(last, m)); if (m === T.m && !anim) return;
    T.m = m; anim = animate ? { a: T.mf, b: m, t0: performance.now(), ms: 600 } : null; if (!animate) T.mf = m;
    sync(); T.onStep(m); T.onChange();
  };
  T.setMode = mode => { T.mode = mode; sync(); T.onChange(); T.onStep(T.m); };
  T.play = () => { if (T.m >= last) T.go(1, false); T.playing = true; sync(); clearInterval(playT); playT = setInterval(() => { if (T.m >= last) { T.pause(); return; } T.go(T.m + 1); if (T.m >= last) T.pause(); }, opts.stepMs ?? 1000); };
  T.pause = () => { T.playing = false; clearInterval(playT); sync(); };

  // ---- the time bar -------------------------------------------------------------------------------------------------
  const bar = document.createElement('div'); bar.id = 'timebar'; bar.setAttribute('role', 'group'); bar.setAttribute('aria-label', 'Months');
  bar.innerHTML = `<button class="tb-play" aria-label="Play the months">▶</button><button class="tb-prev" aria-label="Previous month">‹</button>
    <div class="tb-track" role="slider" tabindex="0" aria-label="Month" aria-valuemin="0" aria-valuemax="${last}">${months.map(m => `<span class="tb-step" data-i="${m.i}" title="${m.label}: +${fmt(m.added)}"><i></i><b>${m.short}</b></span>`).join('')}</div>
    <button class="tb-next" aria-label="Next month">›</button>
    <div class="tb-read"><span class="tb-month"></span><span class="tb-n"></span></div>
    <div class="tb-mode"><button data-mode="0" title="Works added in this month">This month</button><button data-mode="1" title="All works added in ${tlYear} through this month">${tlYear} so far</button></div>`;
  document.body.append(bar); document.body.classList.add('has-timeline');
  const $ = s => bar.querySelector(s), track = $('.tb-track');
  function sync() {
    const M = months[T.m];
    $('.tb-month').textContent = M.label;
    $('.tb-n').textContent = T.m === 0 ? `${short(M.total)} works` : `+${fmt(M.added)} · ${short(M.total)} total`;
    $('.tb-play').textContent = T.playing ? '❚❚' : '▶'; $('.tb-play').setAttribute('aria-label', T.playing ? 'Pause' : 'Play the months'); $('.tb-play').classList.toggle('on', T.playing);
    for (const s of track.children) { const i = +s.dataset.i; s.classList.toggle('on', i === T.m); s.classList.toggle('past', i < T.m); }
    track.setAttribute('aria-valuenow', T.m); track.setAttribute('aria-valuetext', M.label);
    for (const b of bar.querySelectorAll('.tb-mode button')) { const on = +b.dataset.mode === T.mode; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); }
    $('.tb-prev').disabled = T.m <= 0; $('.tb-next').disabled = T.m >= last;
  }
  const stepAt = x => { const r = track.getBoundingClientRect(); return Math.round((x - r.left) / r.width * months.length - 0.5); };
  let drag = false;
  track.addEventListener('pointerdown', e => { drag = true; track.setPointerCapture(e.pointerId); T.pause(); T.go(stepAt(e.clientX)); });
  track.addEventListener('pointermove', e => { if (drag) T.go(stepAt(e.clientX)); });
  track.addEventListener('pointerup', () => { drag = false; }); track.addEventListener('pointercancel', () => { drag = false; });
  track.addEventListener('keydown', e => {
    const k = e.key; let m = null;
    if (k === 'ArrowLeft' || k === 'ArrowDown') m = T.m - 1; else if (k === 'ArrowRight' || k === 'ArrowUp') m = T.m + 1; else if (k === 'Home') m = 0; else if (k === 'End') m = last;
    else if (k === ' ') { e.preventDefault(); T.playing ? T.pause() : T.play(); return; } else return;
    e.preventDefault(); e.stopPropagation(); T.pause(); T.go(m);
  });
  $('.tb-prev').onclick = () => { T.pause(); T.go(T.m - 1); }; $('.tb-next').onclick = () => { T.pause(); T.go(T.m + 1); };
  $('.tb-play').onclick = () => (T.playing ? T.pause() : T.play());
  bar.querySelector('.tb-mode').addEventListener('click', e => { const b = e.target.closest('button'); if (b) T.setMode(+b.dataset.mode); });
  T.bar = bar; sync();
  // the legend and other bottom-left things keep above the bar, one row or two
  if (typeof ResizeObserver !== 'undefined') { ro = new ResizeObserver(() => document.body.style.setProperty('--tb-h', `${bar.offsetHeight}px`)); ro.observe(bar); }
  return T;
}
