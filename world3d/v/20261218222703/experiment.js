/** experiment: controls for an experimental world, made from its own data file (build_experiment.py).
 *
 *  A world may come with proto-aux/experiment/<world>/experiment.json: a title, a note, and named groups of clusters
 *  ("original clusters", "new rooms", one per arriving collection, ...). When it does, the settings panel gets one row per
 *  group with two controls: how solid the group is drawn (a slider down to see-through) and whether it is lit up.
 *  The page knows nothing about any particular experiment: a new kind of experiment writes the same file and gets the
 *  same controls. A world without the file gets no section.
 *
 *  What is set is kept in the URL (#exp=original~0.25;new~1~h), so a view of an experiment can be sent as a link. */
import { AUX_ROOT } from './world.js';
import { HAS_EXPERIMENT } from './config.js';

export async function loadExperiment(world) {
  if (!HAS_EXPERIMENT(world.name)) return null;
  try { const r = await fetch(`${AUX_ROOT}experiment/${world.name}/experiment.json`); if (!r.ok) return null; const e = await r.json(); return Array.isArray(e.groups) ? e : null; }
  catch { return null; }
}

const fmt = n => n.toLocaleString('en-US');
const read = () => { const out = {}; for (const part of (new URLSearchParams(location.hash.slice(1)).get('exp') || '').split(';')) { const [k, a, h] = part.split('~'); if (k) out[k] = { alpha: Math.min(1, Math.max(0, Number(a))) || 0, hi: h === 'h' }; } return out; };

/** @param exp   the file's contents   @param count clusters in the world
 *  @param apply (Float32Array of 2 per cluster: how solid 0..1, lit 0|1) => void, called now and on every change
 *  @returns the section element to put in the settings panel */
export function createExperiment({ exp, count, apply }) {
  const saved = read(), st = Object.fromEntries(exp.groups.map(g => [g.key, { alpha: 1, hi: false, ...(saved[g.key] || {}) }]));
  const fx = new Float32Array(count * 2);
  function push() {
    for (let i = 0; i < count; i++) { fx[i * 2] = 1; fx[i * 2 + 1] = 0; }
    for (const g of exp.groups) { const s = st[g.key]; for (const i of g.clusters) { if (i >= count) continue; fx[i * 2] = Math.min(fx[i * 2], s.alpha); if (s.hi) fx[i * 2 + 1] = 1; } }
    for (let i = 0; i < count; i++) if (fx[i * 2 + 1]) fx[i * 2] = Math.max(fx[i * 2], 0.999);       // a lit cluster is never see-through
    apply(fx);
    const q = new URLSearchParams(location.hash.slice(1)), v = exp.groups.filter(g => st[g.key].alpha < 1 || st[g.key].hi).map(g => `${g.key}~${+st[g.key].alpha.toFixed(2)}${st[g.key].hi ? '~h' : ''}`).join(';');
    if (v) q.set('exp', v); else q.delete('exp');
    const hash = q.toString().replace(/%7E/g, '~').replace(/%3B/g, ';').replace(/%3A/g, ':'); history.replaceState(null, '', hash ? '#' + hash : location.pathname + location.search);
  }
  const el = document.createElement('section'); el.className = 'exp';
  const head = document.createElement('h3'); head.textContent = `Experiment · ${exp.title}`; el.append(head);
  if (exp.note) { const p = document.createElement('p'); p.className = 'exp-note'; p.textContent = exp.note; el.append(p); }
  for (const g of exp.groups) {
    const row = document.createElement('div'); row.className = 'exp-row' + (g.parent ? ' sub' : '') + (g.clusters.length ? '' : ' none');
    const name = document.createElement('div'); name.className = 'exp-name';
    name.innerHTML = `<b></b><small>${g.clusters.length ? `${fmt(g.clusters.length)} cluster${g.clusters.length === 1 ? '' : 's'} · ${fmt(g.images)} images${g.added ? ` · ${fmt(g.added)} new` : ''}` : 'none in this world'}</small>`;
    name.firstChild.textContent = g.label; row.append(name);
    const s = st[g.key], ctl = document.createElement('div'); ctl.className = 'exp-ctl';
    const slider = Object.assign(document.createElement('input'), { type: 'range', min: 0, max: 1, step: 0.05, value: s.alpha, title: 'how solid this group is drawn: left is see-through' });
    const lit = Object.assign(document.createElement('button'), { type: 'button', textContent: 'light up', className: 'exp-lit' }); lit.setAttribute('aria-pressed', s.hi);
    slider.disabled = lit.disabled = !g.clusters.length;
    slider.addEventListener('input', () => { s.alpha = Number(slider.value); push(); });
    lit.onclick = () => { s.hi = !s.hi; lit.setAttribute('aria-pressed', s.hi); push(); };
    ctl.append(slider, lit); row.append(ctl); el.append(row);
  }
  const reset = Object.assign(document.createElement('button'), { type: 'button', textContent: 'show everything as normal', className: 'exp-reset' });
  reset.onclick = () => { for (const g of exp.groups) Object.assign(st[g.key], { alpha: 1, hi: false }); el.querySelectorAll('input[type=range]').forEach(x => { x.value = 1; }); el.querySelectorAll('.exp-lit').forEach(x => x.setAttribute('aria-pressed', false)); push(); };
  el.append(reset);
  push();
  return { el, reapply: () => apply(fx), dispose: () => el.remove() };
}
