/** The themes offered on the page, in order. To add one: write themes/<id>.js (see THEMES.md) and list its id here. */
export const THEME_IDS = ['current', 'deep-field', 'board', 'atlas', 'atlas-dark'];
/** load (or reload, with a cache-busting stamp) a theme module */
export const loadTheme = (id, stamp = '') => import(`./${id}.js${stamp ? `?v=${stamp}` : ''}`).then(m => m.default);
