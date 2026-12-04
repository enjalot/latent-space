/** The themes offered on the page, in order. To add one: write themes/<id>.js (see THEMES.md) and list its id here. */
/** round 2: Deep field (dark) and Atlas (light) are the design system's two modes; Current is the baseline; Board and
 *  Atlas dark are round-1 references, no longer developed */
export const THEME_IDS = ['deep-field', 'atlas', 'current', 'board', 'atlas-dark'];
/** load (or reload, with a cache-busting stamp) a theme module */
export const loadTheme = (id, stamp = '') => import(`./${id}.js${stamp ? `?v=${stamp}` : ''}`).then(m => m.default);
