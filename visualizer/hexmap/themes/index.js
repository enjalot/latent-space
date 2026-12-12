/** themes: the two modes of the design system and which one is on.
 *  Appearance: 'dark' (the default with no stored choice, whatever the system says), 'light', or 'auto' (follow the
 *  system's prefers-color-scheme, live); a choice is kept in local storage ('hexmap.appearance', 'auto' stored too:
 *  absent means dark). index.html sets data-mode on <html> before anything paints (same rule), so the page
 *  never flashes the other mode. themeFor(kind) returns the mode's theme with a map kind applied (pictures: the tuned
 *  one-colour-per-cell variant; text; audio), built once per mode and kind. */
import deepField from './deep-field.js';
import atlas from './atlas.js';

export const MODES = { dark: deepField, light: atlas };
/** the per-cell tuning of picture maps, shared with the bake (tuning.json: pipeline/hexmap/design_far.py applies it per cell
 *  before averaging into baked/design/far-{mode}/), so cells and the tuned far tiles cannot drift; the mode files' values
 *  stand if the file cannot be read */
export const TUNING = await fetch(new URL('../tuning.json', import.meta.url)).then(r => (r.ok ? r.json() : null)).catch(() => null);
const KEY = 'hexmap.appearance';

function setPath(o, path, v) { const k = path.split('.'); let t = o; for (let i = 0; i < k.length - 1; i++) t = t[k[i]] ??= {}; t[k[k.length - 1]] = v; }
const built = new Map();
/** the theme of `mode` for a map of `kind` ('pictures' | 'text' | 'audio'); `variant` for picture maps ('picture' tuned, 'raw') */
export function themeFor(mode, kind, variant = 'picture') {
  const key = `${mode}|${kind}|${variant}`; if (built.has(key)) return built.get(key);
  const t = JSON.parse(JSON.stringify(MODES[mode]));
  if (kind !== 'pictures' && t.kinds?.[kind]) for (const [p, v] of Object.entries(t.kinds[kind])) setPath(t, p, v);
  if (kind === 'pictures' && t.variants?.[variant]) for (const [p, v] of Object.entries(t.variants[variant])) setPath(t, p, v);
  const tu = kind === 'pictures' && variant === 'picture' ? TUNING?.modes?.[mode] : null;
  if (tu) { setPath(t, 'layers.fill.saturation', tu.saturation); setPath(t, 'layers.fill.lumFloor', tu.lumFloor); setPath(t, 'layers.fill.lumCeil', tu.lumCeil); setPath(t, 'layers.fill.tint', tu.tint); setPath(t, 'layers.fill.tintMix', tu.tintMix); }
  t.kind = kind; t.key = key; delete t.kinds; delete t.variants;
  built.set(key, t); return t;
}

export function createAppearance() {
  const mq = matchMedia('(prefers-color-scheme: dark)');
  let pref = 'dark'; try { pref = localStorage.getItem(KEY) || 'dark'; } catch {}      // no choice yet: dark (owner, 2026-12-07)
  if (!['auto', 'light', 'dark'].includes(pref)) pref = 'dark';
  const A = { onChange: () => {} };
  const resolveMode = () => (pref === 'auto' ? (mq.matches ? 'dark' : 'light') : pref);
  let mode = resolveMode();
  function apply() {
    const html = document.documentElement, ch = MODES[mode].chrome;
    html.dataset.mode = mode;
    for (const [k, v] of Object.entries(ch)) { if (k === 'color-scheme') html.style.colorScheme = v; else html.style.setProperty(k, v); }
    const meta = document.querySelector('meta[name="theme-color"]'); if (meta) meta.content = ch['--head'].startsWith('rgba') ? ch['--bg'] : ch['--head'];
  }
  apply();
  const update = () => { const m = resolveMode(); if (m === mode) return; mode = m; apply(); A.onChange(mode); };
  mq.addEventListener?.('change', update);
  Object.defineProperties(A, { mode: { get: () => mode }, pref: { get: () => pref } });
  /** 'dark' | 'light' | 'auto'; every choice is stored, Auto included (no stored choice means dark) */
  A.set = (p, keep = true) => { pref = p; if (keep) try { localStorage.setItem(KEY, p); } catch {} update(); A.onPref?.(pref); };      // keep: remember it (an embedded map does not)
  return A;
}
