// ShuffleSnap companion viewer: gigapixel image pyramid + native Range reads + HexMap cell book & lightbox.
import { createPages } from './pages.js';
import config from './config.js';
import { renderCredits } from './credits.js';
import { createBorders } from './borders.js';      // region borders over the pictures (a setting, off by default)      // the hexmap's own module (a symlink here; deploy.sh copies the file)
import { createMetadataClient, hexWorldPos, imgUrlCandidates, labelOf, shortUrl } from './metadata.js';

const hosted = window.parent !== window && new URLSearchParams(location.search).get('atlas') === '1';
document.documentElement.classList.toggle('in-atlas', hosted);
const DATA_BASE = config.dataBase;
const HEXMAP_BASE = config.hexmapUrl;
const MAPS_BY_ID = new Map(config.maps.map(m => [m.id, m]));
const DEFAULT_MAP = config.defaultMap || config.maps[0].id;
const mapDataBase = (cfg = MAPS_BY_ID.get(state.mapId)) => cfg?.dataBase || DATA_BASE;
const mapHexBase = (cfg = MAPS_BY_ID.get(state.mapId)) => cfg?.hexDataBase || config.hexDataBase;

const DEFAULT_MAX_TILE_PX = 256;
const DEFAULT_NATIVE_THRESHOLD_PX = 42;
const NATIVE_MAX_VISIBLE = 560;
const RANGE_CHUNK_COLS = 64;
const MiB = 1024 * 1024;
const smallScreen = matchMedia('(max-width: 800px)').matches;
const PYR_CACHE_MAX = (smallScreen ? 112 : 224) * MiB;
const HIRES_CACHE_MAX = (smallScreen ? 48 : 128) * MiB;
const PYR_CONCURRENCY = 10;
const HIRES_CONCURRENCY = 6;

const $ = id => document.getElementById(id);
const canvas = $('stage');
const ctx = canvas.getContext('2d', { alpha: false });
const panelBtn = $('panel-btn');
const mapTitleEl = $('map-title');
const hudScaleEl = $('hud-scale');
const hudDimsEl = $('hud-dims');
const mapListEl = $('map-list');
const homeBtn = $('btn-home');
const screensaverBtn = $('btn-screensaver');
const copyBtn = $('btn-copy');
const linkHexmap = $('link-hexmap');
const linkArticle = $('link-article');
const barNoteEl = $('bar-note');
const toastEl = $('toast');

const inspEl = $('inspector');
const inspOpenFull = $('insp-open-full');
const inspThumb = $('insp-thumb');
const inspThumbCtx = inspThumb.getContext('2d');
const inspRes = $('insp-res');
const inspFamily = $('insp-family');
const inspCluster = $('insp-cluster');
const inspMeta = $('insp-meta');
const inspSnippet = $('insp-snippet');
const inspFullscreen = $('insp-fullscreen');
const inspHexmap = $('insp-hexmap');
const inspZoomMax = $('insp-zoom-max');
const inspClose = $('insp-close');

const bookEl = $('book');
const bookPath = $('book-path');
const bookCount = $('book-count');
const bookHexmap = $('book-hexmap');
const bookPrev = $('book-prev');
const bookNext = $('book-next');
const bookClose = $('book-close');
const bookGrid = $('book-grid');

const lbEl = $('lightbox');
const lbClose = $('lb-close');
const lbPrev = $('lb-prev');
const lbNext = $('lb-next');
const lbImg = $('lb-img');
const lbCaption = $('lb-caption');
const lbInfo = $('lb-info');
const lbHexmap = $('lb-hexmap');
const lbOrig = $('lb-orig');

const REWRITE = config.rewrite || [];
function rewriteUrl(url) {
  for (const [from, to] of REWRITE) {
    if (url.startsWith(from)) return to + url.slice(from.length);
  }
  return url;
}

const borders = createBorders({ onChange: () => { state.dirty = true; } });
const metadataClient = createMetadataClient(config.hexDataBase, REWRITE);

class LRU {
  constructor(max, onEvict = null) {
    this.max = max;
    this.used = 0;
    this.onEvict = onEvict;
    this.map = new Map();
  }
  get(k) {
    const v = this.map.get(k);
    if (v === undefined) return undefined;
    this.map.delete(k);
    this.map.set(k, v);
    return v;
  }
  peek(k) { return this.map.get(k); }
  has(k) { return this.map.has(k); }
  cost(v) {
    if (!this.onEvict) return 1;
    const bmp = v.bmp || v;
    return bmp.width * bmp.height * 4;
  }
  set(k, v) {
    const old = this.map.get(k);
    if (old) {
      this.used -= this.cost(old);
      if (old !== v) this.onEvict?.(old);
      this.map.delete(k);
    }
    this.used += this.cost(v);
    this.map.set(k, v);
    while (this.used > this.max) {
      const oldestKey = this.map.keys().next().value;
      const oldestVal = this.map.get(oldestKey);
      this.used -= this.cost(oldestVal);
      this.map.delete(oldestKey);
      if (this.onEvict) this.onEvict(oldestVal);
    }
  }
  clear() {
    if (this.onEvict) {
      for (const v of this.map.values()) this.onEvict(v);
    }
    this.used = 0;
    this.map.clear();
  }
}

const state = {
  mapId: DEFAULT_MAP,
  manifest: null,
  storesById: new Map(),
  names: null,
  cx: 0,
  cy: 0,
  tilePx: 1,
  viewW: window.innerWidth,
  viewH: window.innerHeight,
  dpr: Math.min(window.devicePixelRatio || 1, 2),
  dirty: true,
  anim: null,
  selected: null,   // { gx, gy }
  selectedInfo: null,
  hover: null,      // { gx, gy }
  lightboxOpen: false,
  lightboxMode: 'grid', // 'grid' (MONET individual photo) | 'book' (member inside cell book)
  bookOpen: false,
  book: null,       // { gx, gy, q, r, family, cluster, hexUrl, data, recs, made, memberIdx }
  epoch: 0,
  metaEpoch: 0,
  metaAbort: null,
  bookEpoch: 0,
  bookAbort: null,
  lbObjectUrl: null,
};

// Pinned coarse overview tiles (z=0, and small z=1) never evict from LRU so zooming out never flashes blank.
const pinnedPyrCache = new Map();
const pyrCache = new LRU(PYR_CACHE_MAX, bmp => bmp?.close?.());
const pyrInFlight = new Map(); // key -> { ctrl, z, tx, ty }
const pyrFailed = new Set();
let pyrActive = 0;

const hiResCache = new LRU(HIRES_CACHE_MAX, entry => entry?.bmp?.close?.());
const hiResInFlight = new Map();
const hiResFailed = new Set();
let hiResActive = 0;

const thumbChunkCache = new LRU(1024);
const thumbChunkInFlight = new Map();
const metaChunkCache = new LRU(256);
const metaChunkInFlight = new Map();

function isPinnedLevel(z) {
  const lv = state.manifest?.pyramid?.levels?.[z];
  if (!lv) return false;
  return z === 0 || (z === 1 && lv.nx * lv.ny <= 4);
}

function getPyrTile(key, touch = true) {
  const pinned = pinnedPyrCache.get(key);
  if (pinned) return pinned;
  return touch ? pyrCache.get(key) : pyrCache.peek(key);
}

function hasPyrTile(key) {
  return pinnedPyrCache.has(key) || pyrCache.has(key);
}

function setPyrTile(z, key, bmp) {
  if (isPinnedLevel(z)) {
    const old = pinnedPyrCache.get(key);
    if (old && old !== bmp) old.close?.();
    pinnedPyrCache.set(key, bmp);
  } else {
    pyrCache.set(key, bmp);
  }
}

function clearPinnedPyr() {
  for (const bmp of pinnedPyrCache.values()) bmp?.close?.();
  pinnedPyrCache.clear();
}

function formatBlobUrl(tpl, shard) {
  return rewriteUrl(tpl.replace('{shard:04d}', String(shard).padStart(4, '0')));
}

function showToast(msg) {
  toastEl.textContent = msg;
  toastEl.classList.add('show');
  clearTimeout(showToast.t);
  showToast.t = setTimeout(() => toastEl.classList.remove('show'), 1800);
}

// ---------------- Theme & Settings Sidebar ----------------

const darkMedia = matchMedia('(prefers-color-scheme: dark)');

function applyAppearance(pref) {
  const mode = pref === 'auto' ? (darkMedia.matches ? 'dark' : 'light') : pref === 'light' ? 'light' : 'dark';
  document.documentElement.dataset.mode = mode;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', mode === 'light' ? '#c3d9e6' : '#04070b');
  document.querySelectorAll('#appearance button').forEach(b => {
    b.classList.toggle('on', b.dataset.ap === pref);
    b.setAttribute('aria-pressed',String(b.dataset.ap === pref));
  });
  state.dirty = true;
}

function initAppearance() {
  let pref = 'dark';
  try { pref = localStorage.getItem('hexmap.appearance') || 'dark'; } catch {}
  applyAppearance(pref);
  document.querySelectorAll('#appearance button').forEach(btn => {
    btn.addEventListener('click', () => {
      const next = btn.dataset.ap;
      try { localStorage.setItem('hexmap.appearance', next); } catch {}
      applyAppearance(next);
    });
  });
  darkMedia.addEventListener('change', () => {
    let cur = 'dark';
    try { cur = localStorage.getItem('hexmap.appearance') || 'dark'; } catch {}
    if (cur === 'auto') applyAppearance('auto');
  });
}

function setPanelOpen(open) {
  document.body.classList.toggle('panel-closed', !open);
  resizeCanvas();
  panelBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
  try { localStorage.setItem('shufflesnap.panel', open ? '1' : '0'); } catch {}
}

function initPanel() {
  if (hosted) return;
  let open = false;
  try {
    const saved = localStorage.getItem('shufflesnap.panel');
    if (saved !== null) open = saved === '1';
  } catch {}
  if (smallScreen) open = false;
  document.body.classList.toggle('panel-closed', !open);
  panelBtn.setAttribute('aria-expanded',String(open));
  panelBtn.addEventListener('click', () => {
    setPanelOpen(document.body.classList.contains('panel-closed'));
  });
}

function buildMapList() {
  mapListEl.replaceChildren();
  for (const m of config.maps) {
    if (m.kind === 'cells') {
      const a = document.createElement('a');
      a.className = 'map-card';
      a.dataset.map = m.id;
      a.href = HEXMAP_BASE + '#' + new URLSearchParams({ map: m.hexmapId, bundle: m.hexBundle, layout: 'grid' });
      a.target = '_blank';
      a.rel = 'noopener';
      a.title = 'Open this layout in HexMap (new tab)';
      a.innerHTML = `<span class="mc-title">${m.label} ↗</span><span class="mc-sub">${m.subtitle}</span>`;
      mapListEl.append(a);
      continue;
    }
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'map-card';
    btn.dataset.map = m.id;
    btn.innerHTML = `<span class="mc-title">${m.label}</span><span class="mc-sub">${m.subtitle}</span>`;
    btn.addEventListener('click', () => {
      if (m.id !== state.mapId) loadMap(m.id);
      if (smallScreen) setPanelOpen(false);
    });
    mapListEl.append(btn);
  }
  if (config.articleUrl) linkArticle.href = config.articleUrl;
}

// ---------------- Camera & Coordinate Transforms ----------------

function maxTilePx() {
  return MAPS_BY_ID.get(state.mapId)?.maxTilePx || DEFAULT_MAX_TILE_PX;
}

function isCellMap() {
  return MAPS_BY_ID.get(state.mapId)?.kind === 'cells';
}

function hexmapCellUrl(q, r) {
  const mapCfg = MAPS_BY_ID.get(state.mapId);
  const hid = mapCfg?.hexmapId || state.manifest?.hexmapId || '';
  const p = new URLSearchParams();
  if (hid) p.set('map', hid);
  if (mapCfg?.hexBundleParam) p.set('bundle', mapCfg.hexBundleParam);
  if (Number.isFinite(q) && Number.isFinite(r)) {
    const { x, y } = hexWorldPos(q, r);
    p.set('x', x.toFixed(3));
    p.set('y', y.toFixed(3));
    p.set('z', '5.320');
  }
  return `${HEXMAP_BASE}#${p.toString()}`;
}

function minTilePx() {
  if (!state.manifest) return 0.25;
  return Math.min(Math.max(1,state.viewW-state.left-24)/state.manifest.gridW,
    Math.max(1,state.viewH-state.top-24)/state.manifest.gridH)*0.96;
}

function clampCamera() {
  if (!state.manifest) return;
  const minTp = minTilePx();
  state.tilePx = Math.max(minTp, Math.min(maxTilePx(), state.tilePx));
  const halfW = (state.viewW-state.left) / (2 * state.tilePx);
  const halfH = (state.viewH-state.top) / (2 * state.tilePx);
  // Both axes unlock continuously from the same fitted scale. Switching
  // from a forced center to a free camera when the photo grid filled one
  // axis used to release the entire wheel/pinch displacement in one frame.
  function limit(center, size, half) {
    const mid = size / 2;
    const radius = Math.max(0, Math.min(mid, half * (state.tilePx / minTp - 1)));
    return Math.max(mid - radius, Math.min(mid + radius, center));
  }
  state.cx = limit(state.cx, state.manifest.gridW, halfW);
  state.cy = limit(state.cy, state.manifest.gridH, halfH);
}

function screenToWorld(sx, sy) {
  return {
    wx: state.cx + (sx - state.centerX) / state.tilePx,
    wy: state.cy + (sy - state.centerY) / state.tilePx,
  };
}

function worldToScreen(wx, wy) {
  return {
    sx: (wx - state.cx) * state.tilePx + state.centerX,
    sy: (wy - state.cy) * state.tilePx + state.centerY,
  };
}

function parseHash() {
  const raw = location.hash.replace(/^#/, '');
  const p = new URLSearchParams(raw);
  return {
    map: p.get('map'),
    cx: p.has('cx') ? parseFloat(p.get('cx')) : null,
    cy: p.has('cy') ? parseFloat(p.get('cy')) : null,
    tp: p.has('tp') ? parseFloat(p.get('tp')) : null,
  };
}

let hashTimer = null;
function scheduleHashUpdate() {
  clearTimeout(hashTimer);
  hashTimer = setTimeout(() => {
    if (!state.manifest) return;
    if (hosted) { window.dispatchEvent(new Event('gridchange')); return; }
    const h = `#map=${encodeURIComponent(state.mapId)}&cx=${state.cx.toFixed(2)}&cy=${state.cy.toFixed(2)}&tp=${state.tilePx.toFixed(5)}`;
    if (location.hash !== h) history.replaceState(null, '', h);
  }, 180);
}

function animateTo(targetCx, targetCy, targetTp, durationMs = 340) {
  if (!state.manifest) return;
  const clampedTp = Math.max(minTilePx(), Math.min(maxTilePx(), targetTp));
  state.anim = {
    t0: performance.now(),
    dur: durationMs,
    cx0: state.cx,
    cy0: state.cy,
    l0: Math.log(state.tilePx),
    cx1: targetCx,
    cy1: targetCy,
    l1: Math.log(clampedTp),
  };
  state.dirty = true;
}

function resizeCanvas() {
  const fitted = state.manifest && state.tilePx <= minTilePx()*1.001;
  state.left = !hosted && innerWidth>760 && !document.body.classList.contains('panel-closed') ? $('bar').offsetWidth : 0;
  state.top = hosted ? 0 : $('top').offsetHeight;
  state.centerX = (innerWidth + state.left)/2;
  state.centerY = (innerHeight + state.top)/2;
  state.viewW = window.innerWidth;
  state.viewH = window.innerHeight;
  state.dpr = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(state.viewW * state.dpr);
  canvas.height = Math.round(state.viewH * state.dpr);
  if (fitted) state.tilePx = minTilePx();
  if (state.manifest) scheduleHashUpdate();
  clampCamera();
  state.dirty = true;
}

// ---------------- Map Loading ----------------

async function loadMap(mapId, initialView = null) {
  for (const job of pyrInFlight.values()) job.ctrl.abort();
  pyrInFlight.clear();
  for (const requests of [hiResInFlight, thumbChunkInFlight, metaChunkInFlight]) {
    for (const ctrl of requests.values()) ctrl.abort();
    requests.clear();
  }
  state.pages?.dispose();
  state.pages = null;
  state.pageMiss = new Set();
  state.metaEpoch++;
  state.metaAbort?.abort();
  state.hover = null;
  state.previous = null;
  state.hud = null;
  state.epoch += 1;
  const myEpoch = state.epoch;
  state.mapId = mapId;
  state.manifest = null;
  state.names = null;
  state.selected = null;
  state.selectedInfo = null;
  state.anim = null;
  stopScreensaver(false);
  closeLightbox();
  closeCellBook();
  inspEl.hidden = true;
  clearPinnedPyr();
  pyrCache.clear();
  pyrFailed.clear();
  hiResCache.clear();
  hiResFailed.clear();
  thumbChunkCache.clear();
  metaChunkCache.clear();

  const mapCfg = MAPS_BY_ID.get(mapId) || config.maps[0];
  mapTitleEl.textContent = mapCfg.label;
  hudScaleEl.textContent = 'Loading…';
  hudDimsEl.textContent = '';
  linkHexmap.href = `${HEXMAP_BASE}#map=${encodeURIComponent(mapCfg.hexmapId)}${mapCfg.hexBundleParam ? `&bundle=${encodeURIComponent(mapCfg.hexBundleParam)}` : ''}`;
  if (screensaverBtn) screensaverBtn.hidden = hosted || mapId !== 'monet104m';

  const cap = maxTilePx();
  document.querySelectorAll('#zoom-presets button').forEach(btn => {
    const z = btn.dataset.zoom;
    btn.hidden = z !== 'fit' && Number(z) > cap;
  });
  inspZoomMax.textContent = `${cap}px`;
  if (barNoteEl) {
    barNoteEl.textContent = mapCfg.kind === 'cells'
      ? `Tap any cell to open its HexMap-style ${mapCfg.noun?.[1] || 'images'} sheet, inspect individual items, or jump to that cell in 2D HexMap.`
      : `Tap any picture to inspect its metadata and open full screen. Scroll or pinch to zoom down to 1:1 (${cap}px/photo).`;
  }

  document.querySelectorAll('.map-card').forEach(btn => {
    const active = btn.dataset.map === mapId;
    btn.classList.toggle('on', active);
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
  });

  // Sources and credits: the same panel as the hexmap, from the hex bundle's own manifest (collections, licenses, links)
  const creditsEl = $('credits');
  if (creditsEl) {
    creditsEl.replaceChildren();
    fetch(`${String(mapHexBase(mapCfg)).replace(/\/$/, '')}/${mapCfg.hexBundle}/manifest.json`).then(r => (r.ok ? r.json() : null)).then(hm => {
      if (!hm || state.epoch !== myEpoch) return;
      renderCredits(creditsEl, { collections: hm.collections || [], manifest: hm, info: { collections: hm.baked?.info?.collections || {} } });
    }).catch(() => {});
  }

  const base = `${mapDataBase(mapCfg)}/${mapId}`;
  const manifest = await fetch(`${base}/manifest.json`, { cache: 'no-cache' }).then(r => {
    if (!r.ok) throw new Error(`manifest HTTP ${r.status}`);
    return r.json();
  });
  if (state.epoch !== myEpoch) return;

  if (mapId === 'monet104m' && new URLSearchParams(location.search).get('pages') === '1') {
    const root = base + '/pilot-v1';
    const index = await fetch(root+'/index.json').then(r=>r.ok ? r.json() : null).catch(()=>null);
    if (state.epoch !== myEpoch) return;
    if (index?.format === 'SSP1' && index.grid === mapId && Array.isArray(index.regions))
      state.pages = createPages(root,readRange,index);
  }
  state.manifest = manifest;
  state.storesById = new Map(manifest.stores.map(s => [s.id, s]));

  if (initialView && Number.isFinite(initialView.cx) && Number.isFinite(initialView.cy) && Number.isFinite(initialView.tp)) {
    state.cx = initialView.cx;
    state.cy = initialView.cy;
    state.tilePx = initialView.tp;
  } else {
    state.cx = manifest.gridW / 2;
    state.cy = manifest.gridH / 2;
    state.tilePx = minTilePx();
  }
  clampCamera();

  // Immediately pin and prefetch z=0 (and small z=1) so zooming out always has a warm overview base.
  requestPyrTile(0, 0, 0);
  const lv1 = manifest.pyramid.levels[1];
  if (lv1 && lv1.nx * lv1.ny <= 4) {
    for (let ty = 0; ty < lv1.ny; ty++) for (let tx = 0; tx < lv1.nx; tx++) requestPyrTile(1, tx, ty);
  }

  state.dirty = true;
  scheduleHashUpdate();

  fetch(`${base}/names.json`)
    .then(r => r.ok ? r.json() : null)
    .then(names => {
      if (state.epoch !== myEpoch || !names) return;
      state.names = names;
      loadBorders();
      if (state.selected && !isCellMap() && !state.bookOpen) updateInspector(state.selected.gx, state.selected.gy);
    })
    .catch(() => {});
}

// ---------------- Region borders ----------------
state.borderStyle = (() => { try { const v = localStorage.getItem('ss-borders'); return v === 'lines' || v === 'color' ? v : 'off'; } catch { return 'off'; } })();
function loadBorders() {
  if (state.borderStyle === 'off' || !state.manifest || !state.names) return;
  borders.load(`${mapDataBase()}/${state.mapId}`, state.names).then(ok => { if (ok) state.dirty = true; else if (ok === false) showToast('No region borders for this grid yet'); });
}
function setBorderStyle(v) {
  state.borderStyle = v; try { localStorage.setItem('ss-borders', v); } catch {}
  document.querySelectorAll('#borders button').forEach(b => { const on = b.dataset.rb === v; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); });
  loadBorders(); state.dirty = true;
}

// ---------------- Pyramid Tile Fetching ----------------

function requestPyrTile(z, tx, ty) {
  const key = `${state.mapId}:${z}:${tx}:${ty}`;
  if (hasPyrTile(key) || pyrInFlight.has(key) || pyrFailed.has(key)) return;
  if (pyrActive >= PYR_CONCURRENCY && !isPinnedLevel(z)) return;
  const myEpoch = state.epoch;
  const ctrl = new AbortController();
  pyrInFlight.set(key, { ctrl, z, tx, ty });
  pyrActive += 1;

  const pattern = state.manifest?.pyramid?.tile_pattern || 'tiles/{z}/{tx}_{ty}.jpg';
  const rel = pattern.replace('{z}', z).replace('{tx}', tx).replace('{ty}', ty);
  const url = `${mapDataBase()}/${state.mapId}/${rel}`;
  fetch(url, { signal: ctrl.signal })
    .then(r => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.blob();
    })
    .then(blob => {
      if (ctrl.signal.aborted || state.epoch !== myEpoch) return null;      // no longer wanted: do not decode it
      return createImageBitmap(blob);
    })
    .then(bmp => {
      if (!bmp) return;
      if (ctrl.signal.aborted || state.epoch !== myEpoch) { bmp.close?.(); return; }
      setPyrTile(z, key, bmp);
      state.dirty = true;
    })
    .catch(() => {
      if (!ctrl.signal.aborted && state.epoch === myEpoch) pyrFailed.add(key);
    })
    .finally(() => {
      if (pyrInFlight.get(key)?.ctrl === ctrl) pyrInFlight.delete(key);
      pyrActive = Math.max(0, pyrActive - 1);
      state.dirty = true;
    });
}

// ---------------- Native 256px/128px Range Fetching ----------------

async function readRange(url, start, end, signal) {
  const r = await fetch(url, { headers: { Range: `bytes=${start}-${end}` }, signal });
  const range = r.headers.get('content-range');
  if (r.status !== 206 || (range && !range.startsWith(`bytes ${start}-${end}/`))) {
    await r.body?.cancel();
    throw new Error('Expected a partial response');
  }
  const blob = await r.blob();
  if (blob.size !== end - start + 1) throw new Error('Incomplete response');
  return blob;
}

async function readRangeFile(fileSpec, baseUrl, start, end, signal) {
  if (typeof fileSpec === 'string') {
    const u = /^(\/|[a-z][a-z0-9+.-]*:)/i.test(fileSpec) ? rewriteUrl(fileSpec) : `${baseUrl}/${fileSpec}`;
    return readRange(u, start, end, signal);
  }
  const parts = [];
  let at = 0;
  for (const s of fileSpec.shards) {
    const a = Math.max(start, at);
    const z = Math.min(end, at + s.bytes - 1);
    if (a <= z) {
      const u = /^(\/|[a-z][a-z0-9+.-]*:)/i.test(s.url) ? rewriteUrl(s.url) : `${baseUrl}/${s.url}`;
      parts.push(await readRange(u, a - at, z - at, signal));
    }
    at += s.bytes;
    if (at > end) break;
  }
  return parts.length === 1 ? parts[0] : new Blob(parts);
}

async function requestChunk(gy, chunkX, meta = false) {
  const key = `${state.mapId}:${gy}:${chunkX}`;
  const cache = meta ? metaChunkCache : thumbChunkCache;
  const jobs = meta ? metaChunkInFlight : thumbChunkInFlight;
  if (cache.has(key) || jobs.has(key) || jobs.size >= 6 || !state.manifest) return;
  const ctrl = new AbortController();
  jobs.set(key, ctrl);
  const width = state.manifest.gridW, stride = meta ? 8 : 12;
  const x = chunkX * RANGE_CHUNK_COLS;
  const start = (gy * width + x) * stride;
  const end = start + Math.min(width - x, RANGE_CHUNK_COLS) * stride - 1;
  try {
    const fileSpec = meta ? (state.manifest.files?.meta || 'meta.bin') : (state.manifest.files?.thumbs || 'thumbs.bin');
    const blob = await readRangeFile(fileSpec, `${mapDataBase()}/${state.mapId}`, start, end, ctrl.signal);
    const buf = await blob.arrayBuffer();
    if (ctrl.signal.aborted) return;
    cache.set(key, new DataView(buf));
    const sel = state.selected;
    if (sel && !isCellMap() && !state.bookOpen && sel.gy === gy && Math.floor(sel.gx / RANGE_CHUNK_COLS) === chunkX) {
      if (meta) updateInspector(sel.gx, gy);
      else {
        requestHiResCell(sel.gx, gy);
        if (metaChunkCache.get(key)) fetchRichMetadata(sel.gx, gy);
      }
    }
  } catch {
    if (!ctrl.signal.aborted) cache.set(key, false);
  } finally {
    if (jobs.get(key) === ctrl) jobs.delete(key);
    state.dirty = true;
  }
}

function getCellThumbRef(gx, gy) {
  if (!state.manifest) return null;
  if (gx < 0 || gy < 0 || gx >= state.manifest.gridW || gy >= state.manifest.gridH) return null;
  const chunkX = Math.floor(gx / RANGE_CHUNK_COLS);
  const dv = thumbChunkCache.get(`${state.mapId}:${gy}:${chunkX}`);
  if (dv === false) return null;
  if (!dv) {
    requestChunk(gy, chunkX);
    return 'pending';
  }
  const off = (gx - chunkX * RANGE_CHUNK_COLS) * 12;
  const byteOffset = dv.getUint32(off, true);
  const byteLength = dv.getUint32(off + 4, true);
  const shard = dv.getUint16(off + 8, true);
  const storeId = dv.getUint16(off + 10, true);
  if (byteLength === 0) return null;
  const store = state.storesById.get(storeId);
  if (!store) return null;
  return { byteOffset, byteLength, shard, store };
}

function getCellMeta(gx, gy, request = true) {
  if (!state.manifest) return null;
  const chunkX = Math.floor(gx / RANGE_CHUNK_COLS);
  const dv = metaChunkCache.get(`${state.mapId}:${gy}:${chunkX}`);
  if (dv === undefined) {
    if (request) requestChunk(gy, chunkX, true);
    return 'pending';
  }
  if (!dv) return null;
  const off = (gx - chunkX * RANGE_CHUNK_COLS) * 8;
  return {
    q: dv.getInt16(off, true),
    r: dv.getInt16(off + 2, true),
    cid: dv.getUint16(off + 4, true),
    count: dv.getUint16(off + 6, true),
  };
}

async function ensureCellMeta(gx, gy, signal) {
  // The book reads a single record on a miss. Avoid starting a duplicate row request.
  const existing = getCellMeta(gx, gy, false);
  if (existing && existing !== 'pending') return existing;
  if (!state.manifest) return null;
  const off = (gy * state.manifest.gridW + gx) * 8;
  const fileSpec = state.manifest.files?.meta || 'meta.bin';
  const blob = await readRangeFile(fileSpec, `${mapDataBase()}/${state.mapId}`, off, off + 7, signal);
  const dv = new DataView(await blob.arrayBuffer());
  return {
    q: dv.getInt16(0, true),
    r: dv.getInt16(2, true),
    cid: dv.getUint16(4, true),
    count: dv.getUint16(6, true),
  };
}

function requestHiResCell(gx, gy, dense = false) {
  const key = `${state.mapId}:${gx}:${gy}`;
  if (hiResCache.has(key) || hiResInFlight.has(key) || hiResFailed.has(key)) return;
  if (hiResActive >= HIRES_CONCURRENCY) return;
  const page = dense && !state.pageMiss.has(key) && state.pages?.get(gx,gy);
  const ref = page ? null : getCellThumbRef(gx, gy);
  if (ref === 'pending') return;
  if (!page && !ref) { hiResFailed.add(key); return; }

  const myEpoch = state.epoch;
  const ctrl = new AbortController();
  hiResInFlight.set(key, ctrl);
  hiResActive += 1;

  const direct = async () => {
    const url = formatBlobUrl(ref.store.blob, ref.shard);
    const end = ref.byteOffset + ref.byteLength - 1;
    return { blob: await readRange(url, ref.byteOffset, end, ctrl.signal) };
  };
  (page || direct())
    .then(async image => {
      if (!image || ctrl.signal.aborted || state.epoch !== myEpoch) return null;
      return { ...image, bmp: await createImageBitmap(image.blob) };
    })
    .then(image => {
      if (!image) {
        if (!ctrl.signal.aborted && page) state.pageMiss.add(key);
        return;
      }
      const { bmp, blob } = image;
      if (ctrl.signal.aborted || state.epoch !== myEpoch) { bmp.close?.(); return; }
      const px = ref?.store.px ?? 128;
      hiResCache.set(key, { bmp, blob, px, ref:image.ref, t:null });
      state.dirty = true;
      if (state.selected && state.selected.gx === gx && state.selected.gy === gy) {
        drawInspectorThumb(bmp, px);
        if (state.lightboxOpen && !lbImg.dataset.extLoaded) {
          setLightboxBlob(blob);
        }
      }
    })
    .catch(() => {
      if (!ctrl.signal.aborted && state.epoch === myEpoch) (page ? state.pageMiss : hiResFailed).add(key);
    })
    .finally(() => {
      if (hiResInFlight.get(key) === ctrl) hiResInFlight.delete(key);
      hiResActive = Math.max(0, hiResActive - 1);
      state.dirty = true;
    });
}

function drawSquareBitmap(targetCtx, bmp, dx, dy, dw, dh) {
  const bw = bmp.width;
  const bh = bmp.height;
  const s = Math.min(bw, bh);
  const sx = (bw - s) * 0.5;
  const sy = (bh - s) * 0.5;
  targetCtx.drawImage(bmp, sx, sy, s, s, dx, dy, dw, dh);
}

// ---------------- Inspector & Full-Screen Lightbox ----------------

function drawInspectorThumb(bmp, px) {
  inspThumbCtx.clearRect(0, 0, inspThumb.width, inspThumb.height);
  inspThumbCtx.imageSmoothingEnabled = true;
  inspThumbCtx.imageSmoothingQuality = 'high';
  drawSquareBitmap(inspThumbCtx, bmp, 0, 0, inspThumb.width, inspThumb.height);
  inspRes.textContent = `${px}px`;
}

function setLightboxBlob(blob) {
  if (!blob) return;
  if (state.lbObjectUrl) URL.revokeObjectURL(state.lbObjectUrl);
  state.lbObjectUrl = URL.createObjectURL(blob);
  lbImg.src = state.lbObjectUrl;
}

function renderMetadataPanel(container, infoRes) {
  container.replaceChildren();
  container.classList.remove('loading');
  if (!infoRes) return;
  const coll = infoRes.collection;
  const meta = infoRes.collectionMeta;
  const fields = infoRes.fields || [];
  const rec = infoRes.rec;

  const head = document.createElement('div');
  head.className = 'src';
  const nm = document.createElement('span');
  nm.textContent = meta?.name || coll?.name || state.manifest?.label || '';
  head.append(nm);
  if (coll?.commercial_ok === false) {
    const nc = document.createElement('span');
    nc.className = 'nc';
    nc.textContent = 'non-commercial';
    head.append(nc);
  }
  container.append(head);

  if (!rec) return;
  const dl = document.createElement('dl');
  for (const f of fields) {
    const v = rec[f.key];
    if (v === undefined || v === null || v === '') continue;
    const dt = document.createElement('dt');
    dt.textContent = f.label || f.key;
    const dd = document.createElement('dd');
    const text = Array.isArray(v) ? v.join(', ') : String(v);
    if (f.link && /^https?:\/\//i.test(text)) {
      const a = document.createElement('a');
      a.href = text;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      a.textContent = shortUrl(text);
      dd.append(a);
    } else {
      const sp = document.createElement('span');
      sp.className = 'v';
      sp.textContent = text;
      sp.title = text;
      dd.append(sp);
    }
    dl.append(dt, dd);
  }
  container.append(dl);
  for (const sp of dl.querySelectorAll('.v')) {
    if (sp.scrollHeight > sp.clientHeight + 1) sp.classList.add('cut');
  }
}

function formatSnippet(infoRes) {
  const rec = infoRes?.rec;
  if (!rec) return '';
  if (rec.t || rec.sn) return rec.t || rec.sn;
  const parts = [];
  if (rec.s) parts.push(rec.s);
  if (rec.w && rec.h) parts.push(`${rec.w}×${rec.h}`);
  if (rec.a !== undefined && rec.a !== null) parts.push(`aesthetic ${rec.a}`);
  return parts.join(' · ');
}

function upgradeLightboxWithExternal(rec, epoch) {
  const urls = imgUrlCandidates(rec, 'viewer');
  if (urls.length) {
    lbOrig.href = urls.at(-1);
    lbOrig.hidden = false;
  } else {
    lbOrig.hidden = true;
  }
  if (!urls.length) return;
  let idx = 0;
  const tryNext = () => {
    if (idx >= urls.length || state.metaEpoch !== epoch || !state.lightboxOpen) return;
    const probe = new Image();
    probe.referrerPolicy = 'no-referrer';
    probe.decoding = 'async';
    probe.onload = () => {
      if (state.metaEpoch !== epoch || !state.lightboxOpen) return;
      lbImg.dataset.extLoaded = '1';
      lbImg.src = probe.src;
    };
    probe.onerror = () => { idx++; tryNext(); };
    probe.src = urls[idx];
  };
  tryNext();
}

async function fetchRichMetadata(gx, gy) {
  const mapCfg = MAPS_BY_ID.get(state.mapId);
  if (!mapCfg?.hexBundle) return;
  const meta = getCellMeta(gx, gy);
  const thumbRef = getCellThumbRef(gx, gy);
  if (!meta || meta === 'pending' || thumbRef === 'pending') return;

  state.metaAbort?.abort();
  const ctrl = new AbortController();
  state.metaAbort = ctrl;
  const myMetaEpoch = ++state.metaEpoch;

  if (state.lightboxOpen) {
    lbInfo.replaceChildren();
    lbInfo.classList.add('loading');
    lbOrig.hidden = true;
  }

  try {
    const infoRes = await metadataClient.lookup({
      bundleName: mapCfg.hexBundle,
      hexDataBase: mapHexBase(mapCfg),
      q: meta.q,
      r: meta.r,
      thumbRef: thumbRef || null,
      isFullPhotos: !isCellMap(),
      signal: ctrl.signal,
    });
    if (ctrl.signal.aborted || state.metaEpoch !== myMetaEpoch) return;
    state.selectedInfo = infoRes;
    const snippet = formatSnippet(infoRes);
    inspSnippet.textContent = snippet;
    inspSnippet.hidden = !snippet;
    if (state.lightboxOpen) {
      renderMetadataPanel(lbInfo, infoRes);
      upgradeLightboxWithExternal(infoRes?.rec, myMetaEpoch);
    }
  } catch {
    if (!ctrl.signal.aborted && state.metaEpoch === myMetaEpoch && state.lightboxOpen) {
      lbInfo.classList.remove('loading');
    }
  }
}

function updateInspector(gx, gy) {
  if (!state.manifest) return;
  if (gx < 0 || gy < 0 || gx >= state.manifest.gridW || gy >= state.manifest.gridH) return;
  const changed = !state.selected || state.selected.gx !== gx || state.selected.gy !== gy;
  state.selected = { gx, gy };
  if (changed) {
    state.metaAbort?.abort();
    state.metaEpoch++;
    if (state.lightboxOpen) { lbInfo.replaceChildren(); lbOrig.hidden = true; }
    state.selectedInfo = null;
    inspSnippet.textContent = '';
    inspSnippet.hidden = true;
  }
  inspEl.hidden = false;

  const key = `${state.mapId}:${gx}:${gy}`;
  const cached = hiResCache.get(key);
  if (cached) {
    drawInspectorThumb(cached.bmp, cached.px);
  } else {
    inspThumbCtx.fillStyle = '#0c151b';
    inspThumbCtx.fillRect(0, 0, inspThumb.width, inspThumb.height);
    inspRes.textContent = '…';
    requestHiResCell(gx, gy);
  }

  const mapCfg = MAPS_BY_ID.get(state.mapId);
  let family = mapCfg?.label || state.manifest.label;
  let cluster = `Cell (${gx}, ${gy})`;
  let metaText = `grid (${gx}, ${gy})`;
  let hexUrl = `${HEXMAP_BASE}#map=${encodeURIComponent(state.manifest.hexmapId)}`;

  const meta = getCellMeta(gx, gy);
  if (meta && meta !== 'pending') {
    hexUrl = hexmapCellUrl(meta.q, meta.r);
    if (state.names) {
      cluster = state.names.clusters[meta.cid] || `Cluster ${meta.cid}`;
      const fid = state.names.clusterFamily[meta.cid] ?? 0;
      family = state.names.families[fid] || family;
    }
    metaText = !isCellMap()
      ? `Source hex · ${meta.count.toLocaleString()} photos · grid (${gx}, ${gy})`
      : `${meta.count.toLocaleString()} ${state.manifest.noun} · grid (${gx}, ${gy})`;
    if (changed || !state.selectedInfo) fetchRichMetadata(gx, gy);
  }

  inspFamily.textContent = family;
  inspCluster.textContent = cluster;
  inspMeta.textContent = metaText;
  inspHexmap.href = hexUrl;

  if (state.lightboxOpen) {
    lbCaption.textContent = `${family} › ${cluster} · grid (${gx}, ${gy})`;
    lbHexmap.href = hexUrl;
    lbImg.dataset.extLoaded = '';
    if (cached?.blob) setLightboxBlob(cached.blob);
    else lbImg.removeAttribute('src');
    if (state.selectedInfo) {
      renderMetadataPanel(lbInfo, state.selectedInfo);
      upgradeLightboxWithExternal(state.selectedInfo.rec, state.metaEpoch);
    }
  }
  state.dirty = true;
}

function openLightbox() {
  if (!state.selected || !state.manifest) return;
  state.lightboxMode = 'grid';
  state.lightboxOpen = true;
  lbEl.hidden = false;
  lbImg.dataset.extLoaded = '';
  const { gx, gy } = state.selected;
  const cached = hiResCache.get(`${state.mapId}:${gx}:${gy}`);
  if (cached?.blob) setLightboxBlob(cached.blob);
  else {
    lbImg.removeAttribute('src');
    requestHiResCell(gx, gy);
  }
  lbCaption.textContent = `${inspFamily.textContent} › ${inspCluster.textContent} · grid (${gx}, ${gy})`;
  lbHexmap.href = inspHexmap.href;
  lbOrig.hidden = true;
  if (state.selectedInfo) {
    renderMetadataPanel(lbInfo, state.selectedInfo);
    upgradeLightboxWithExternal(state.selectedInfo.rec, state.metaEpoch);
  } else {
    lbInfo.replaceChildren();
    lbInfo.classList.add('loading');
    fetchRichMetadata(gx, gy);
  }
}

function closeLightbox() {
  if (!state.lightboxOpen) return;
  state.lightboxOpen = false;
  lbEl.hidden = true;
  if (state.lbObjectUrl) {
    URL.revokeObjectURL(state.lbObjectUrl);
    state.lbObjectUrl = null;
  }
  lbImg.removeAttribute('src');
}

function stepSelection(dx, dy) {
  if (!state.selected || !state.manifest) return;
  const nx = Math.max(0, Math.min(state.manifest.gridW - 1, state.selected.gx + dx));
  const ny = Math.max(0, Math.min(state.manifest.gridH - 1, state.selected.gy + dy));
  if (nx === state.selected.gx && ny === state.selected.gy) return;
  updateInspector(nx, ny);
  if (state.tilePx >= 32) {
    state.cx = nx + 0.5;
    state.cy = ny + 0.5;
    clampCamera();
    state.dirty = true;
    scheduleHashUpdate();
  }
}

// ---------------- HexMap-Style Cell Book (TreeOfLife 233M, ReLAION 514M) ----------------

const BOOK_STEP = 120;
let bookGen = 0;
let bookBusy = 0;
const bookQueue = [];

const bookNear = el => {
  const g = bookGrid.getBoundingClientRect();
  const r = el.getBoundingClientRect();
  return r.bottom > g.top - 600 && r.top < g.bottom + 600;
};

function setBookCardCaption(card, rec) {
  if (!card || !rec) return;
  const lbl = labelOf(rec);
  if (!lbl) return;
  let el = card.querySelector('.card-lbl');
  if (!el) {
    el = document.createElement('span');
    el.className = 'card-lbl';
    card.append(el);
  }
  el.textContent = lbl;
  card.title = lbl;
}

function loadExternalImg(img, urls, { onOk, onFail } = {}) {
  let idx = 0;
  const next = () => {
    if (idx >= urls.length) {
      img.onload = img.onerror = null;
      img.removeAttribute('src');
      onFail?.();
      return;
    }
    img.referrerPolicy = 'no-referrer';
    img.decoding = 'async';
    img.onload = () => { img.onload = img.onerror = null; onOk?.(); };
    img.onerror = () => { idx++; next(); };
    img.src = urls[idx];
  };
  next();
}

function releaseBookJobs() {
  bookBusy = 0;
  for (const img of bookGrid.querySelectorAll('img')) {
    img.releaseJob?.();
    img.onload = img.onerror = null;
    img.removeAttribute('src');
  }
}

function pumpBookQueue() {
  while (bookBusy < 8 && bookQueue.length) {
    const j = bookQueue.pop();
    if (j.gen !== bookGen || !state.bookOpen || !state.book?.data) continue;
    const card = j.img.parentNode;
    if (card && !bookNear(card)) {
      card.dataset.loaded = '';
      continue;
    }
    bookBusy++;
    card?.classList.add('wait');
    let finished = false;
    const done = () => {
      if (finished) return;
      finished = true;
      j.img.releaseJob = null;
      if (j.img.src.startsWith('blob:')) URL.revokeObjectURL(j.img.src);
      if (j.gen !== bookGen) return;
      bookBusy--;
      card?.classList.remove('wait');
      pumpBookQueue();
    };
    j.img.releaseJob = done;
    const bk = state.book;
    const tryExternal = async () => {
      if (j.gen !== bookGen || !state.bookOpen || state.book !== bk) return done();
      let recs = bk.recs;
      if (!recs && bk.data.recsPromise) recs = await bk.data.recsPromise.catch(() => null);
      if (j.gen !== bookGen || !state.bookOpen || state.book !== bk) return done();
      const rec = recs?.[j.k];
      setBookCardCaption(card, rec);
      const urls = imgUrlCandidates(rec, 'card');
      if (!urls.length) {
        card?.classList.add('noimg');
        return done();
      }
      loadExternalImg(j.img, urls, {
        onOk: () => {
          if (j.gen === bookGen) {
            card?.classList.remove('noimg');
            card?.classList.add('in', 'ext');
          }
          done();
        },
        onFail: () => {
          if (j.gen === bookGen) card?.classList.add('noimg');
          done();
        },
      });
    };

    if (j.local) {
      bk.data.fetchThumb(j.ref).then(blob => {
        if (j.gen !== bookGen || !state.bookOpen || state.book !== bk) return done();
        if (bk.recs?.[j.k]) setBookCardCaption(card, bk.recs[j.k]);
        if (blob) {
          const u = URL.createObjectURL(blob);
          j.img.onload = () => {
            card?.classList.add('in', 'local');
            URL.revokeObjectURL(u);
            done();
          };
          j.img.onerror = () => {
            URL.revokeObjectURL(u);
            tryExternal();
          };
          j.img.src = u;
        } else {
          tryExternal();
        }
      }).catch(() => tryExternal());
    } else {
      tryExternal();
    }
  }
}

const bookFarIo = new IntersectionObserver(entries => {
  for (const e of entries) {
    if (!e.isIntersecting) {
      const img = e.target.querySelector('img');
      if (img?.src) {
        img.releaseJob?.();
        img.onload = img.onerror = null;
        img.removeAttribute('src');
        e.target.classList.remove('in');
        e.target.dataset.loaded = '';
      }
    }
  }
}, { root: bookGrid, rootMargin: '2500px' });

const bookIo = new IntersectionObserver(entries => {
  for (const e of entries) {
    if (e.isIntersecting && !e.target.dataset.loaded) {
      e.target.dataset.loaded = '1';
      bookQueue.push({
        ref: Number(e.target.dataset.ref),
        k: Number(e.target.dataset.k),
        local: e.target.dataset.local === '1',
        img: e.target.querySelector('img'),
        gen: bookGen,
      });
      pumpBookQueue();
    }
  }
}, { root: bookGrid, rootMargin: '320px' });

function appendMoreBookCards() {
  const bk = state.book;
  if (!bk?.data) return;
  const items = bk.data.items;
  const to = Math.min(items.length, bk.made + BOOK_STEP);
  const frag = document.createDocumentFragment();
  for (let i = bk.made; i < to; i++) {
    const it = items[i];
    const card = document.createElement('div');
    card.className = 'b-card' + (it.local ? ' has-local' : '');
    card.dataset.idx = String(i);
    card.dataset.ref = String(it.ref);
    card.dataset.k = String(it.k);
    card.dataset.local = it.local ? '1' : '0';
    const img = document.createElement('img');
    img.alt = '';
    card.append(img);
    if (bk.recs?.[it.k]) setBookCardCaption(card, bk.recs[it.k]);
    card.addEventListener('click', () => openBookMemberLightbox(i));
    frag.append(card);
    bookIo.observe(card);
    bookFarIo.observe(card);
  }
  bookGrid.append(frag);
  bk.made = to;
}

bookGrid.addEventListener('scroll', () => {
  if (state.book?.data && bookGrid.scrollTop + bookGrid.clientHeight > bookGrid.scrollHeight - 700) {
    appendMoreBookCards();
  }
});

async function openCellBook(gx, gy) {
  if (!state.manifest) return;
  if (gx < 0 || gy < 0 || gx >= state.manifest.gridW || gy >= state.manifest.gridH) return;
  const mapCfg = MAPS_BY_ID.get(state.mapId);
  if (!mapCfg?.hexBundle) return;

  closeLightbox();
  inspEl.hidden = true;
  state.selected = { gx, gy };
  state.dirty = true;

  const g = ++bookGen;
  releaseBookJobs();
  bookQueue.length = 0;
  bookIo.disconnect();
  bookFarIo.disconnect();
  state.bookAbort?.abort();
  const ctrl = new AbortController();
  state.bookAbort = ctrl;

  state.bookOpen = true;
  bookEl.hidden = false;
  bookGrid.replaceChildren();
  bookGrid.scrollTop = 0;
  const loading = document.createElement('div');
  loading.className = 'b-empty';
  loading.textContent = 'Loading cell images…';
  bookGrid.append(loading);

  bookPath.textContent = `Cell (${gx}, ${gy})`;
  bookCount.textContent = 'Resolving HexMap cell…';
  bookHexmap.href = hexmapCellUrl();
  bookPrev.disabled = gx <= 0 && gy <= 0;
  bookNext.disabled = gx >= state.manifest.gridW - 1 && gy >= state.manifest.gridH - 1;

  try {
    const meta = await ensureCellMeta(gx, gy, ctrl.signal);
    if (ctrl.signal.aborted || g !== bookGen || !state.bookOpen) return;

    let family = mapCfg.label;
    let cluster = `Cell (${gx}, ${gy})`;
    if (state.names && meta) {
      cluster = state.names.clusters[meta.cid] || `Cluster ${meta.cid}`;
      const fid = state.names.clusterFamily[meta.cid] ?? 0;
      family = state.names.families[fid] || family;
    }
    const hexUrl = meta ? hexmapCellUrl(meta.q, meta.r) : hexmapCellUrl();
    bookPath.innerHTML = '';
    const famSpan = document.createElement('span');
    famSpan.className = 'fam';
    famSpan.textContent = family;
    const sep = document.createElement('span');
    sep.className = 'sep';
    sep.textContent = '›';
    const clSpan = document.createElement('span');
    clSpan.textContent = cluster;
    bookPath.append(famSpan, sep, clSpan);
    bookHexmap.href = hexUrl;

    const nounMany = mapCfg.noun?.[1] || state.manifest.noun || 'items';
    const nounOne = mapCfg.noun?.[0] || 'item';
    const countLabel = meta
      ? `${meta.count.toLocaleString()} ${meta.count === 1 ? nounOne : nounMany} · hex (${meta.q}, ${meta.r}) · grid (${gx}, ${gy})`
      : `grid (${gx}, ${gy})`;
    bookCount.textContent = countLabel;

    if (!meta) {
      loading.textContent = 'No cell metadata available for this grid position.';
      return;
    }

    const data = await metadataClient.openCellBook({
      bundleName: mapCfg.hexBundle,
      hexDataBase: mapHexBase(mapCfg),
      q: meta.q,
      r: meta.r,
      signal: ctrl.signal,
    });
    if (ctrl.signal.aborted || g !== bookGen || !state.bookOpen) return;

    if (!data || !data.n) {
      loading.textContent = 'No individual records found for this cell.';
      return;
    }

    const bk = {
      gx, gy,
      q: meta.q, r: meta.r,
      family, cluster, hexUrl,
      data,
      recs: null,
      made: 0,
      memberIdx: 0,
    };
    state.book = bk;

    const totalStr = `${data.n.toLocaleString()} ${data.n === 1 ? nounOne : nounMany}`;
    const localStr = data.localCount > 0 ? ` · ${data.localCount} local thumbnails` : '';
    bookCount.textContent = `${totalStr}${localStr} · hex (${meta.q}, ${meta.r})`;

    bookGrid.replaceChildren();
    appendMoreBookCards();

    data.recsPromise.then(recs => {
      if (g !== bookGen || !state.bookOpen || state.book !== bk) return;
      bk.recs = recs;
      for (const card of bookGrid.children) {
        const rec = recs?.[Number(card.dataset.k)];
        if (rec) setBookCardCaption(card, rec);
      }
      if (state.lightboxOpen && state.lightboxMode === 'book') {
        refreshBookMemberLightbox();
      }
    }).catch(() => {});
  } catch (err) {
    if (!ctrl.signal.aborted && g === bookGen && state.bookOpen) {
      loading.textContent = `Could not load cell: ${err?.message || 'unknown error'}`;
    }
  }
}

function closeCellBook() {
  if (!state.bookOpen) return;
  bookGen++;
  releaseBookJobs();
  bookQueue.length = 0;
  bookIo.disconnect();
  bookFarIo.disconnect();
  state.bookAbort?.abort();
  state.bookOpen = false;
  state.book = null;
  bookEl.hidden = true;
  bookGrid.replaceChildren();
}

function stepBookCell(delta) {
  if (!state.bookOpen || !state.manifest || !state.selected) return;
  const idx = state.selected.gy * state.manifest.gridW + state.selected.gx + delta;
  const total = state.manifest.gridW * state.manifest.gridH;
  if (idx < 0 || idx >= total) return;
  const nx = idx % state.manifest.gridW;
  const ny = Math.floor(idx / state.manifest.gridW);
  openCellBook(nx, ny);
}

async function openBookMemberLightbox(memberIdx) {
  const bk = state.book;
  if (!bk?.data) return;
  const items = bk.data.items;
  if (memberIdx < 0 || memberIdx >= items.length) return;
  bk.memberIdx = memberIdx;
  state.lightboxMode = 'book';
  state.lightboxOpen = true;
  lbEl.hidden = false;
  lbImg.dataset.extLoaded = '';
  lbImg.removeAttribute('src');
  lbOrig.hidden = true;
  const myMetaEpoch = ++state.metaEpoch;

  const it = items[memberIdx];
  const mapCfg = MAPS_BY_ID.get(state.mapId);
  const nounOne = mapCfg?.noun?.[0] || 'item';
  lbCaption.textContent = `${bk.family} › ${bk.cluster} · ${nounOne} ${(memberIdx + 1).toLocaleString()} of ${items.length.toLocaleString()}`;
  lbHexmap.href = bk.hexUrl;
  lbHexmap.textContent = 'Open cell in HexMap ↗';

  if (it.local) {
    bk.data.fetchThumb(it.ref).then(blob => {
      if (state.metaEpoch !== myMetaEpoch || !state.lightboxOpen) return;
      if (blob && !lbImg.dataset.extLoaded) setLightboxBlob(blob);
    }).catch(() => {});
  }

  if (bk.recs) {
    refreshBookMemberLightbox(myMetaEpoch);
  } else {
    lbInfo.replaceChildren();
    lbInfo.classList.add('loading');
    bk.data.recsPromise.then(() => {
      if (state.metaEpoch === myMetaEpoch && state.lightboxOpen && state.lightboxMode === 'book') {
        refreshBookMemberLightbox(myMetaEpoch);
      }
    }).catch(() => {
      if (state.metaEpoch === myMetaEpoch) lbInfo.classList.remove('loading');
    });
  }
}

function refreshBookMemberLightbox(epoch = state.metaEpoch) {
  const bk = state.book;
  if (!bk?.data || !state.lightboxOpen || state.lightboxMode !== 'book') return;
  const it = bk.data.items[bk.memberIdx];
  const rec = bk.recs?.[it.k] ?? null;
  const source = bk.data.sourceFor(it.coll);
  renderMetadataPanel(lbInfo, {
    rec,
    collection: source.coll,
    collectionMeta: source.collMeta,
    fields: source.fields,
  });
  upgradeLightboxWithExternal(rec, epoch);
}

function stepLightbox(delta) {
  if (state.lightboxMode === 'book' && state.book?.data) {
    const n = state.book.data.items.length;
    if (!n) return;
    const next = (state.book.memberIdx + delta + n) % n;
    openBookMemberLightbox(next);
  } else {
    stepSelection(delta, 0);
  }
}

// Tap clamped metadata values in lightbox to expand full text (matches HexMap book.js)
lbInfo.addEventListener('click', e => {
  const v = e.target.closest('.v.cut');
  const pop = lbInfo.querySelector('.pop');
  e.stopPropagation();
  if (pop) {
    pop.remove();
    if (!v || pop.dataset.for === v.textContent) return;
  }
  if (!v) return;
  const p = document.createElement('div');
  p.className = 'pop';
  p.textContent = v.textContent;
  p.dataset.for = v.textContent;
  lbInfo.append(p);
});

// ---------------- Main Render Loop (Zoom-Out Flicker Fixed) ----------------

function pickPyramidLevel(target) {
  const { levels, tile_size: size } = state.manifest.pyramid;
  let best = levels[0];
  for (const l of levels) {
    const span = size * state.tilePx / l.tile_px;
    const nx = Math.min(l.nx, 1 + Math.ceil(state.viewW / span));
    const ny = Math.min(l.ny, 1 + Math.ceil(state.viewH / span));
    if ((nx * ny + 1) * size * size * 4 > PYR_CACHE_MAX) break;
    best = l;
    if (l.tile_px * Math.SQRT2 >= target) break;
  }
  return best;
}

function drawTileRegion(bmp, srcX, srcY, srcW, srcH, worldX, worldY, worldW, worldH) {
  const p = worldToScreen(worldX, worldY);
  const q = worldToScreen(worldX + worldW, worldY + worldH);
  const snap = n => Math.round(n * state.dpr) / state.dpr;
  const left = snap(p.sx);
  const top = snap(p.sy);
  const dstW = snap(q.sx) - left;
  const dstH = snap(q.sy) - top;
  if (dstW <= 0 || dstH <= 0) return;
  ctx.drawImage(bmp, srcX, srcY, srcW, srcH, left, top, dstW, dstH);
}

// Paint any cached finer child tiles at cz covering [x0, x1] x [y0, y1] (prevents blurry/blank flash on zoom-out).
function drawCachedChildren(cz, x0, y0, x1, y1) {
  const { tile_size: size, levels } = state.manifest.pyramid;
  if (cz >= levels.length) return 0;
  const cl = levels[cz];
  const cSpan = size / cl.tile_px;
  const cx0 = Math.max(0, Math.floor(x0 / cSpan));
  const cy0 = Math.max(0, Math.floor(y0 / cSpan));
  const cx1 = Math.min(cl.nx - 1, Math.floor((x1 - 1e-6) / cSpan));
  const cy1 = Math.min(cl.ny - 1, Math.floor((y1 - 1e-6) / cSpan));
  let hits = 0;
  for (let cy = cy0; cy <= cy1; cy++) {
    for (let cx = cx0; cx <= cx1; cx++) {
      const bmp = getPyrTile(`${state.mapId}:${cz}:${cx}:${cy}`, false);
      if (!bmp) continue;
      const rx0 = Math.max(x0, cx * cSpan);
      const ry0 = Math.max(y0, cy * cSpan);
      const rx1 = Math.min(x1, (cx + 1) * cSpan);
      const ry1 = Math.min(y1, (cy + 1) * cSpan);
      const rw = rx1 - rx0;
      const rh = ry1 - ry0;
      if (rw <= 0 || rh <= 0) continue;
      drawTileRegion(
        bmp,
        (rx0 - cx * cSpan) * cl.tile_px,
        (ry0 - cy * cSpan) * cl.tile_px,
        rw * cl.tile_px,
        rh * cl.tile_px,
        rx0,
        ry0,
        rw,
        rh,
      );
      hits++;
    }
  }
  return hits;
}

function drawPyramidLevel(level, vx0, vy0, vx1, vy1, dx, dy) {
  const { tile_size: size, levels } = state.manifest.pyramid;
  const { gridW, gridH } = state.manifest;
  const span = size / level.tile_px;
  const tx0 = Math.max(0, Math.floor(vx0 / span));
  const ty0 = Math.max(0, Math.floor(vy0 / span));
  const tx1 = Math.min(level.nx - 1, Math.floor(vx1 / span));
  const ty1 = Math.min(level.ny - 1, Math.floor(vy1 / span));

  const wanted = new Set();
  const queue = [];
  let drawn = 0;
  let total = 0;

  function enqueue(z, tx, ty, d2) {
    const key = `${state.mapId}:${z}:${tx}:${ty}`;
    wanted.add(key);
    queue.push({ z, tx, ty, d2 });
  }

  // Always keep z=0 requested if not yet loaded
  if (!hasPyrTile(`${state.mapId}:0:0:0`)) enqueue(0, 0, 0, -1);

  for (let ty = ty0; ty <= ty1; ty++) {
    for (let tx = tx0; tx <= tx1; tx++) {
      total++;
      const x = tx * span;
      const y = ty * span;
      const w = Math.min(span, gridW - x);
      const h = Math.min(span, gridH - y);
      const exactKey = `${state.mapId}:${level.z}:${tx}:${ty}`;
      const exactBmp = getPyrTile(exactKey, true);

      if (exactBmp) {
        drawTileRegion(exactBmp, 0, 0, w * level.tile_px, h * level.tile_px, x, y, w, h);
        drawn++;
        continue;
      }

      // Target tile not yet cached: queue it, paint best cached ancestor as seamless base,
      // then overpaint any cached finer children (z+1, z+2) so zooming out never flashes blurry/blank!
      enqueue(level.z, tx, ty, (x + span / 2 - state.cx) ** 2 + (y + span / 2 - state.cy) ** 2);

      for (let z = level.z - 1; z >= 0; z--) {
        const scale = levels[z].tile_px;
        const ax = Math.floor((x * scale) / size);
        const ay = Math.floor((y * scale) / size);
        const abmp = getPyrTile(`${state.mapId}:${z}:${ax}:${ay}`, true);
        if (!abmp) continue;
        drawTileRegion(abmp, x * scale - ax * size, y * scale - ay * size, w * scale, h * scale, x, y, w, h);
        break;
      }

      // Paint sharper children on top (deepest cached first -> z+2 then z+1 so z+1 takes precedence)
      if (level.z + 2 < levels.length) drawCachedChildren(level.z + 2, x, y, x + w, y + h);
      if (level.z + 1 < levels.length) drawCachedChildren(level.z + 1, x, y, x + w, y + h);
    }
  }

  // Prefetch one leading edge when panning smoothly and current view is complete
  if (drawn === total && Math.max(Math.abs(dx), Math.abs(dy)) > 0.01) {
    if (Math.abs(dx) > Math.abs(dy)) {
      const x = dx > 0 ? tx1 + 1 : tx0 - 1;
      if (x >= 0 && x < level.nx) for (let y = ty0; y <= ty1; y++) enqueue(level.z, x, y, Infinity);
    } else {
      const y = dy > 0 ? ty1 + 1 : ty0 - 1;
      if (y >= 0 && y < level.ny) for (let x = tx0; x <= tx1; x++) enqueue(level.z, x, y, Infinity);
    }
  }

  // Only abort in-flight requests that are stale (>1 level away or outside view); never abort pinned root tiles.
  for (const [key, job] of pyrInFlight) {
    if (wanted.has(key) || isPinnedLevel(job.z)) continue;
    if (Math.abs(job.z - level.z) > 1) {
      job.ctrl.abort();
      continue;
    }
    const jSpan = size / levels[job.z].tile_px;
    const jx0 = job.tx * jSpan, jy0 = job.ty * jSpan;
    // a tile within one tile of the view is left to finish (it is about to be needed, or just was): only far ones stop
    if (jx0 + 2 * jSpan < vx0 || jx0 - jSpan > vx1 || jy0 + 2 * jSpan < vy0 || jy0 - jSpan > vy1) {
      job.ctrl.abort();
    }
  }

  queue.sort((a, b) => a.d2 - b.d2);
  for (const job of queue) {
    if (pyrActive >= PYR_CONCURRENCY || (job.d2 === Infinity && pyrActive >= 2)) break;
    requestPyrTile(job.z, job.tx, job.ty);
  }
  return { drawn, total };
}

let flight = null;
async function attachFlight() {
  // Use the same clock, interpolation, rate, seeking and loading protocol as
  // HexMap. The tour encodes grid positions in units of sqrt(3) per square.
  const {createEmbed} = await import(import.meta.url.includes('/grid/') ? '../embed.js' : '../hexmap/embed.js');
  const pitch = Math.sqrt(3);
  const {gridW,gridH} = state.manifest;
  flight = createEmbed({}, {
    setCamera(x,y,k) {
      if (![x,y,k].every(Number.isFinite) || k<=0) return;
      state.cx=x/pitch;
      state.cy=y/pitch;
      state.tilePx=Math.max(minTilePx(),Math.min(maxTilePx(),k*pitch));
      state.dirty=true;
    },
    mapId: () => MAPS_BY_ID.get(state.mapId).hexmapId,
    bounds: () => [0,0,gridW*pitch,gridH*pitch],
    limits: () => ({ wMin:minTilePx(), wMax:maxTilePx() }),
    pending: () => pyrInFlight.size+hiResActive+thumbChunkInFlight.size,
    setMode: applyAppearance,
  });
  applyAppearance(new URLSearchParams(location.hash.slice(1)).get('mode'));
  flight.announce();
}

// ---------------- Screensaver Mode (MONET 104M Slow Family Tour) ----------------

const SCREENSAVER_TILE_PX = 96;        // crisp individual photos under 128px cap
const SCREENSAVER_SPEED_PX_S = 108;    // calm 1x pan speed (~1.1 photos/sec)
let monetTourCache = null;

function buildClosedSpline(stops, gridW, gridH) {
  const n = stops.length;
  const SAMPLES_PER_SEG = 36;
  const pts = [];
  const stopArc = new Float64Array(n);
  const clampX = x => Math.max(24, Math.min(gridW - 24, x));
  const clampY = y => Math.max(24, Math.min(gridH - 24, y));

  function catmullPoint(p0, p1, p2, p3, u) {
    const d01 = Math.max(1e-3, Math.hypot(p1.gx - p0.gx, p1.gy - p0.gy));
    const d12 = Math.max(1e-3, Math.hypot(p2.gx - p1.gx, p2.gy - p1.gy));
    const d23 = Math.max(1e-3, Math.hypot(p3.gx - p2.gx, p3.gy - p2.gy));
    const t0 = 0;
    const t1 = t0 + Math.sqrt(d01);
    const t2 = t1 + Math.sqrt(d12);
    const t3 = t2 + Math.sqrt(d23);
    const t = t1 + (t2 - t1) * u;
    const lerp = (a, b, ta, tb) => {
      const f = (t - ta) / (tb - ta);
      return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
    };
    const A1 = lerp([p0.gx, p0.gy], [p1.gx, p1.gy], t0, t1);
    const A2 = lerp([p1.gx, p1.gy], [p2.gx, p2.gy], t1, t2);
    const A3 = lerp([p2.gx, p2.gy], [p3.gx, p3.gy], t2, t3);
    const B1 = lerp(A1, A2, t0, t2);
    const B2 = lerp(A2, A3, t1, t3);
    const C = lerp(B1, B2, t1, t2);
    return [clampX(C[0]), clampY(C[1])];
  }

  for (let i = 0; i < n; i++) {
    const p0 = stops[(i - 1 + n) % n];
    const p1 = stops[i];
    const p2 = stops[(i + 1) % n];
    const p3 = stops[(i + 2) % n];
    for (let k = 0; k < SAMPLES_PER_SEG; k++) {
      const [x, y] = catmullPoint(p0, p1, p2, p3, k / SAMPLES_PER_SEG);
      pts.push({ x, y, stopIdx: k < SAMPLES_PER_SEG * 0.5 ? i : (i + 1) % n });
    }
  }

  const m = pts.length;
  const cum = new Float64Array(m + 1);
  for (let i = 0; i < m; i++) {
    const a = pts[i];
    const b = pts[(i + 1) % m];
    cum[i + 1] = cum[i] + Math.hypot(b.x - a.x, b.y - a.y);
  }
  for (let i = 0; i < n; i++) stopArc[i] = cum[i * SAMPLES_PER_SEG];
  return { pts, cum, totalLen: cum[m], stops, stopArc };
}

function sampleSpline(spline, dist) {
  const { pts, cum, totalLen } = spline;
  const m = pts.length;
  let s = dist % totalLen;
  if (s < 0) s += totalLen;
  let lo = 0, hi = m;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >>> 1;
    if (cum[mid] <= s) lo = mid;
    else hi = mid;
  }
  const segLen = Math.max(1e-6, cum[lo + 1] - cum[lo]);
  const f = (s - cum[lo]) / segLen;
  const a = pts[lo];
  const b = pts[(lo + 1) % m];
  return {
    x: a.x + (b.x - a.x) * f,
    y: a.y + (b.y - a.y) * f,
    stopIdx: a.stopIdx,
  };
}

async function loadMonetTour() {
  if (monetTourCache) return monetTourCache;
  const url = new URL('./monet-families-tour.json', import.meta.url);
  const data = await fetch(url).then(r => {
    if (!r.ok) throw new Error(`tour HTTP ${r.status}`);
    return r.json();
  });
  monetTourCache = buildClosedSpline(data.stops, data.gridW, data.gridH);
  return monetTourCache;
}

function updateScreensaverHud(stopIdx, phase) {
  const ss = state.screensaver;
  if (!ss) return;
  const st = ss.spline.stops[stopIdx];
  const key = `${phase}:${stopIdx}`;
  if (ss.lastHudKey === key) return;
  ss.lastHudKey = key;
  hudScaleEl.textContent = st ? st.name : 'MONET 104M';
  hudDimsEl.textContent = phase === 'zoom'
    ? `Zooming into ${st?.name || 'MONET'} · 1× family tour`
    : `Family ${stopIdx + 1} of ${ss.spline.stops.length} · 1× screensaver · click or Esc to exit`;
}

async function startScreensaver() {
  if (!state.manifest || state.mapId !== 'monet104m') return;
  if (state.screensaver) { stopScreensaver(true); return; }
  const myEpoch = state.epoch;
  let spline;
  try {
    spline = await loadMonetTour();
  } catch (err) {
    showToast('Could not load family tour');
    return;
  }
  if (state.epoch !== myEpoch || state.mapId !== 'monet104m') return;

  // Hide all UI except the top bar
  const wasPanelOpen = !document.body.classList.contains('panel-closed');
  if (wasPanelOpen) setPanelOpen(false);
  closeLightbox();
  closeCellBook();
  state.selected = null;
  state.selectedInfo = null;
  state.hover = null;
  inspEl.hidden = true;
  state.anim = null;

  document.body.classList.add('screensaver');
  if (screensaverBtn) {
    screensaverBtn.classList.add('on');
    screensaverBtn.textContent = 'Stop tour';
  }
  resizeCanvas();

  // Start at the stop closest to the current view (or stop 0 near center when zoomed out)
  const fitted = state.tilePx <= minTilePx() * 1.35;
  let startStop = 0;
  if (!fitted) {
    let bestD = Infinity;
    for (let i = 0; i < spline.stops.length; i++) {
      const s = spline.stops[i];
      const d = Math.hypot(s.gx - state.cx, s.gy - state.cy);
      if (d < bestD) { bestD = d; startStop = i; }
    }
  }
  const startArc = spline.stopArc[startStop];
  const targetPt = sampleSpline(spline, startArc);
  const targetTp = Math.min(maxTilePx(), SCREENSAVER_TILE_PX);
  const zoomRatio = Math.abs(Math.log(targetTp / Math.max(0.01, state.tilePx)));
  const zoomDur = Math.max(1600, Math.min(6000, zoomRatio * 820));

  state.screensaver = {
    spline,
    phase: 'zoom',
    t0: performance.now(),
    lastNow: performance.now(),
    zoomDur,
    cx0: state.cx,
    cy0: state.cy,
    l0: Math.log(state.tilePx),
    tx: targetPt.x,
    ty: targetPt.y,
    l1: Math.log(targetTp),
    targetTp,
    arc: startArc,
    stopIdx: startStop,
    wasPanelOpen,
    lastHudKey: '',
  };
  updateScreensaverHud(startStop, 'zoom');
  state.dirty = true;
  if (state.idle) { state.idle = false; requestAnimationFrame(render); }
}

function stopScreensaver(restoreHud = true) {
  const ss = state.screensaver;
  if (!ss) return;
  state.screensaver = null;
  document.body.classList.remove('screensaver');
  if (screensaverBtn) {
    screensaverBtn.classList.remove('on');
    screensaverBtn.textContent = 'Screensaver';
  }
  resizeCanvas();
  if (restoreHud) {
    state.hud = null;
    state.dirty = true;
    scheduleHashUpdate();
  }
}

function stepScreensaver(now) {
  const ss = state.screensaver;
  if (!ss || !state.manifest) return;
  const dt = Math.min(0.1, Math.max(0, (now - ss.lastNow) / 1000));
  ss.lastNow = now;

  if (ss.phase === 'zoom') {
    const u = Math.max(0, Math.min(1, (now - ss.t0) / ss.zoomDur));
    // Smooth cubic ease-in-out for a gentle zoom-in
    const e = u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2;
    state.cx = ss.cx0 + (ss.tx - ss.cx0) * e;
    state.cy = ss.cy0 + (ss.ty - ss.cy0) * e;
    state.tilePx = Math.exp(ss.l0 + (ss.l1 - ss.l0) * e);
    clampCamera();
    state.dirty = true;
    if (u >= 1) {
      ss.phase = 'pan';
      ss.lastNow = now;
      updateScreensaverHud(ss.stopIdx, 'pan');
    }
    return;
  }

  // Continuous 1x slow pan along the closed ShuffleSnap family spline (no jumps)
  const cellsPerSec = SCREENSAVER_SPEED_PX_S / ss.targetTp;
  ss.arc = (ss.arc + cellsPerSec * dt) % ss.spline.totalLen;
  const pt = sampleSpline(ss.spline, ss.arc);
  state.cx = pt.x;
  state.cy = pt.y;
  state.tilePx = ss.targetTp;
  ss.stopIdx = pt.stopIdx;
  clampCamera();
  updateScreensaverHud(pt.stopIdx, 'pan');
  state.dirty = true;
}

function render(now) {
  if (flight) { flight.tick(now); flight.after(); }
  if (state.paused) { state.idle = true; return; }
  if (state.screensaver) {
    stepScreensaver(now);
  } else if (state.anim?.wheel) {
    // A wheel zoom chases its target by the time since the last frame, never by the time since the last wheel event.
    // A browser delivers wheel events in step with frames, just before this callback, and the event's clock
    // (performance.now) is then later than this frame's timestamp: an animation restarted by every event stood at
    // t = 0 for the whole gesture and only moved once the fingers stopped (seen on a trackpad; opening the dev tools
    // changed the timing and hid it).
    const a = state.anim, dt = Math.max(1, Math.min(50, now - (state.lastFrameAt || now - 16.7)));
    const l = Math.log(state.tilePx), k = 1 - Math.exp(-dt / 35), next = l + (a.l1 - l) * k;
    const done = Math.abs(a.l1 - next) < 0.0005;
    state.tilePx = Math.exp(done ? a.l1 : next);
    state.cx = a.wheel.wx - a.wheel.x / state.tilePx;
    state.cy = a.wheel.wy - a.wheel.y / state.tilePx;
    clampCamera();
    state.dirty = true;
    if (done) { state.anim = null; scheduleHashUpdate(); }
  } else if (state.fling) {
    // After a drag is let go the grid keeps sliding and slows down, like a heavy board that was pushed: the speed decays
    // with a time constant of 0.42 s, by the time between frames.
    const f = state.fling, dt = Math.max(1, Math.min(50, now - (state.lastFrameAt || now - 16.7)));
    const bx = state.cx, by = state.cy;
    state.cx -= f.vx * dt / 1000 / state.tilePx; state.cy -= f.vy * dt / 1000 / state.tilePx;
    clampCamera();
    if (Math.abs(state.cx - bx) < 1e-9) f.vx = 0;      // stopped by an edge
    if (Math.abs(state.cy - by) < 1e-9) f.vy = 0;
    const k = Math.exp(-dt / 420); f.vx *= k; f.vy *= k;
    state.dirty = true;
    if (Math.hypot(f.vx, f.vy) < 14) { state.fling = null; scheduleHashUpdate(); }
  } else if (state.anim) {
    const a = state.anim;
    const t = Math.max(0, Math.min(1, (now - a.t0) / a.dur));
    const e = 1 - Math.pow(1 - t, 3);
    state.cx = a.cx0 + (a.cx1 - a.cx0) * e;
    state.cy = a.cy0 + (a.cy1 - a.cy0) * e;
    state.tilePx = Math.exp(a.l0 + (a.l1 - a.l0) * e);
    clampCamera();
    state.dirty = true;
    if (t >= 1) {
      state.anim = null;
      scheduleHashUpdate();
    }
  }
  state.lastFrameAt = now;

  if (!state.dirty || !state.manifest) {
    requestAnimationFrame(render);
    return;
  }
  state.dirty = false;

  const { viewW, viewH, dpr, tilePx, manifest } = state;
  const isLight = document.documentElement.dataset.mode === 'light';
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = isLight ? '#c3d9e6' : '#04070b';
  ctx.fillRect(0, 0, viewW, viewH);

  const tl = screenToWorld(state.left, state.top);
  const br = screenToWorld(viewW, viewH);
  const vx0 = Math.max(0, tl.wx);
  const vy0 = Math.max(0, tl.wy);
  const vx1 = Math.min(manifest.gridW, br.wx);
  const vy1 = Math.min(manifest.gridH, br.wy);

  const pMin = worldToScreen(0, 0);
  const pMax = worldToScreen(manifest.gridW, manifest.gridH);
  ctx.fillStyle = isLight ? '#c5d3de' : '#0b1118';
  ctx.fillRect(pMin.sx, pMin.sy, pMax.sx - pMin.sx, pMax.sy - pMin.sy);

  const prev = state.previous;
  const dx = prev ? state.cx - prev.cx : 0;
  const dy = prev ? state.cy - prev.cy : 0;
  if (prev && (Math.abs(Math.log(tilePx / prev.tilePx)) > 0.001 || Math.hypot(dx, dy) * tilePx > 22)) {
    state.settleAt = now + 90;
  }
  state.previous = { cx: state.cx, cy: state.cy, tilePx };
  const settling = now < state.settleAt;
  if (settling) state.dirty = true;

  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'low';
  const targetLevel = pickPyramidLevel(tilePx * dpr);
  // The leading-edge prefetch is for pans only. A zoom about a point off-center also moves the center a little every
  // frame, in a direction that keeps changing: prefetching then asked for a row or column outside the view, dropped it on
  // the next frame, and asked again, decoding the same 1024 px tiles dozens of times a second.
  const zooming = !!prev && Math.abs(Math.log(tilePx / prev.tilePx)) > 0.001;
  drawPyramidLevel(targetLevel, vx0, vy0, vx1, vy1, zooming ? 0 : dx, zooming ? 0 : dy);

  // Native 128px/256px Range-fetched layer with smooth zoom-out fade band
  const gx0 = Math.max(0, Math.floor(vx0));
  const gy0 = Math.max(0, Math.floor(vy0));
  const gx1 = Math.min(manifest.gridW - 1, Math.floor(vx1));
  const gy1 = Math.min(manifest.gridH - 1, Math.floor(vy1));
  const visibleCells = Math.max(0, (gx1 - gx0 + 1) * (gy1 - gy0 + 1));

  const nativeThresh = manifest.nativeThresholdPx || DEFAULT_NATIVE_THRESHOLD_PX;
  const nativeFadeLow = nativeThresh * 0.72;
  const cellBudget = Math.min(NATIVE_MAX_VISIBLE, Math.floor(HIRES_CACHE_MAX / (4 * manifest.maxNativePx ** 2)) - 1);
  const wantNativeFetch = tilePx >= nativeThresh && visibleCells <= cellBudget;
  const drawNativeCached = tilePx >= nativeFadeLow && visibleCells <= cellBudget * 1.6;
  const zoomFade = tilePx >= nativeThresh ? 1 : Math.max(0, (tilePx - nativeFadeLow) / (nativeThresh - nativeFadeLow));
  let anyFading = false;

  if (drawNativeCached) {
    ctx.imageSmoothingEnabled = true;
    let newImages = 0;
    const missing = [];
    for (let gy = gy0; gy <= gy1; gy++) {
      for (let gx = gx0; gx <= gx1; gx++) {
        const key = `${state.mapId}:${gx}:${gy}`;
        const entry = hiResCache.get(key);
        if (entry) {
          if (entry.t === null) {
            if (!wantNativeFetch) continue;
            if (newImages >= 4) { anyFading = true; continue; }
            entry.t = now;
            newImages++;
          }
          const p = worldToScreen(gx, gy);
          const fadeIn = Math.max(0, Math.min(1, (now - entry.t) / 140));
          const alpha = fadeIn * zoomFade;
          if (fadeIn < 1) anyFading = true;
          if (alpha < 1) ctx.globalAlpha = alpha;
          const x = Math.round(p.sx * dpr), y = Math.round(p.sy * dpr);
          drawSquareBitmap(
            ctx,
            entry.bmp,
            x / dpr,
            y / dpr,
            (Math.round((p.sx + tilePx) * dpr) - x) / dpr,
            (Math.round((p.sy + tilePx) * dpr) - y) / dpr,
          );
          if (alpha < 1) ctx.globalAlpha = 1;
        } else if (wantNativeFetch && !hiResFailed.has(key)) {
          const d2 = (gx + 0.5 - state.cx) ** 2 + (gy + 0.5 - state.cy) ** 2;
          missing.push({ gx, gy, d2 });
        }
      }
    }
    if (wantNativeFetch && missing.length && !settling) {
      missing.sort((a, b) => a.d2 - b.d2);
      const cap = Math.min(HIRES_CONCURRENCY, hiResActive + 4);
      for (const m of missing) {
        if (hiResActive >= cap) break;
        requestHiResCell(m.gx, m.gy, true);
      }
    }
  }

  // region borders over the pictures: vector paths at a steady weight at every zoom (a raster stand-in far out)
  if (state.borderStyle !== 'off') { const o = worldToScreen(0, 0); borders.draw(ctx, state.borderStyle, isLight, { ox: o.sx, oy: o.sy, tp: tilePx, x0: vx0, y0: vy0, x1: vx1, y1: vy1 }); }

  const sel = state.selected;
  for (const [key, ctrl] of hiResInFlight) {
    const [, x, y] = key.split(':').map(Number);
    if (sel && sel.gx === x && sel.gy === y) continue;
    if (!wantNativeFetch || x < gx0 || x > gx1 || y < gy0 || y > gy1) ctrl.abort();
  }
  if (sel) requestHiResCell(sel.gx, sel.gy);
  if (anyFading) state.dirty = true;

  // Hover & selection rings
  if (state.hover && tilePx >= 20) {
    const p = worldToScreen(state.hover.gx, state.hover.gy);
    ctx.strokeStyle = isLight ? 'rgba(26, 115, 232, 0.65)' : 'rgba(255, 255, 255, 0.55)';
    ctx.lineWidth = 1.5;
    ctx.strokeRect(p.sx + 0.75, p.sy + 0.75, tilePx - 1.5, tilePx - 1.5);
  }
  if (state.selected) {
    const p = worldToScreen(state.selected.gx, state.selected.gy);
    ctx.strokeStyle = isLight ? '#1a73e8' : '#5fd3e6';
    ctx.lineWidth = Math.max(2, Math.min(4, tilePx * 0.04));
    ctx.strokeRect(p.sx + 1, p.sy + 1, Math.max(4, tilePx - 2), Math.max(4, tilePx - 2));
  }

  // Quiet top-bar scale readout (only updates when zoom actually changes, never chatters on tile loads)
  if (!state.screensaver && state.hud !== tilePx) {
    state.hud = tilePx;
    const effW = Math.round(manifest.gridW * tilePx);
    const effH = Math.round(manifest.gridH * tilePx);
    const effGP = (effW * effH) / 1e9;
    const scaleLabel = effGP >= 1 ? `${effGP.toFixed(1)} GP` : `${Math.round((effW * effH) / 1e6)} MP`;
    const tpLabel = tilePx < 0.1 ? tilePx.toPrecision(2) : tilePx < 10 ? tilePx.toFixed(1) : Math.round(tilePx);
    hudScaleEl.textContent = `${tpLabel} px/${isCellMap() ? 'cell' : 'photo'}`;
    hudDimsEl.textContent = `${manifest.nCells.toLocaleString()} ${isCellMap() ? 'cells' : 'photos'} (${manifest.gridW.toLocaleString()}×${manifest.gridH.toLocaleString()}) · ${scaleLabel} eq.`;
    document.querySelectorAll('#zoom-presets button').forEach(btn => {
      const z = btn.dataset.zoom;
      const isAct =
        (z === 'fit' && Math.abs(tilePx - minTilePx()) / minTilePx() < 0.12) ||
        (z !== 'fit' && Math.abs(tilePx - Number(z)) / Number(z) < 0.12);
      btn.classList.toggle('on', isAct);
    });
  }

  requestAnimationFrame(render);
}

// ---------------- Pointer / Wheel / Touch / Keyboard ----------------

const pointers = new Map();
let dragStart = null;
let lastClick = { t: 0, x: 0, y: 0 };
let pinchStart = null;

canvas.addEventListener('pointerdown', e => {
  if (state.screensaver) {
    stopScreensaver(true);
    return;
  }
  canvas.setPointerCapture(e.pointerId);
  state.anim = null;
  state.fling = null;      // a hand on the board stops it
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });

  if (pointers.size === 1) {
    canvas.classList.add('dragging');
    dragStart = { x: e.clientX, y: e.clientY, cx: state.cx, cy: state.cy, moved: false, trail: [[e.timeStamp || performance.now(), e.clientX, e.clientY]] };
    pinchStart = null;
  } else if (pointers.size === 2) {
    const pts = [...pointers.values()];
    const dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
    const midX = (pts[0].x + pts[1].x) * 0.5;
    const midY = (pts[0].y + pts[1].y) * 0.5;
    const w = screenToWorld(midX, midY);
    pinchStart = { dist: Math.max(1, dist), tp: state.tilePx, wx: w.wx, wy: w.wy };
    dragStart = null;
  }
});

canvas.addEventListener('pointermove', e => {
  if (!state.manifest) return;
  if (pointers.has(e.pointerId)) {
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  }

  if (pointers.size === 2 && pinchStart) {
    const pts = [...pointers.values()];
    const dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
    const midX = (pts[0].x + pts[1].x) * 0.5;
    const midY = (pts[0].y + pts[1].y) * 0.5;
    const nextTp = Math.max(minTilePx(), Math.min(maxTilePx(), pinchStart.tp * (dist / pinchStart.dist)));
    state.tilePx = nextTp;
    state.cx = pinchStart.wx - (midX - state.centerX) / state.tilePx;
    state.cy = pinchStart.wy - (midY - state.centerY) / state.tilePx;
    clampCamera();
    state.dirty = true;
    return;
  }

  if (pointers.size === 1 && dragStart) {
    const dx = e.clientX - dragStart.x;
    const dy = e.clientY - dragStart.y;
    if (Math.abs(dx) > 4 || Math.abs(dy) > 4) dragStart.moved = true;
    if (dragStart.trail) { const tr = dragStart.trail, t = e.timeStamp || performance.now(); tr.push([t, e.clientX, e.clientY]); while (tr.length > 2 && t - tr[0][0] > 160) tr.shift(); }
    state.cx = dragStart.cx - dx / state.tilePx;
    state.cy = dragStart.cy - dy / state.tilePx;
    clampCamera();
    state.dirty = true;
    return;
  }

  if (state.tilePx >= 20) {
    const { wx, wy } = screenToWorld(e.clientX, e.clientY);
    const gx = Math.floor(wx);
    const gy = Math.floor(wy);
    if (gx >= 0 && gy >= 0 && gx < state.manifest.gridW && gy < state.manifest.gridH) {
      if (!state.hover || state.hover.gx !== gx || state.hover.gy !== gy) {
        state.hover = { gx, gy };
        state.dirty = true;
      }
    } else if (state.hover) {
      state.hover = null;
      state.dirty = true;
    }
  } else if (state.hover) {
    state.hover = null;
    state.dirty = true;
  }
});

function finishPointer(e) {
  const wasSingleClick = e.type === 'pointerup' && pointers.size === 1 && dragStart && !dragStart.moved;
  pointers.delete(e.pointerId);
  if (pointers.size === 1 && pinchStart) {
    const [pt] = pointers.values();
    dragStart = { ...pt, cx: state.cx, cy: state.cy, moved: true };
    pinchStart = null;
  }
  if (pointers.size === 0) {
    canvas.classList.remove('dragging');
    // Inertia: the speed over the last 100 ms of the drag carries on. Times are the events' own (when the pointer
    // moved, not when the page got round to hearing of it, which bunches up on a busy frame). A short stillness before
    // letting go (a trackpad click, a careful hand) keeps most of the speed; a real stop (140 ms) keeps none. It also
    // runs when the system asks for reduced motion: like scrolling momentum, which systems keep under that setting, it
    // only continues a movement the hand started. Not after a pinch or a click.
    const tr = e.type === 'pointerup' && dragStart?.moved ? dragStart.trail : null;
    if (tr && tr.length >= 2) {
      const b = tr[tr.length - 1]; let i = tr.length - 2; while (i > 0 && b[0] - tr[i - 1][0] <= 100) i--;
      const a = tr[i], n = tr.length - i, dt = Math.max(b[0] - a[0], (n - 1) * 4, 8);      // a floor: clocks some browsers round coarsely must not make an infinite speed
      const gap = Math.max(0, (e.timeStamp || performance.now()) - b[0]), keep = gap <= 40 ? 1 : gap >= 140 ? 0 : 1 - (gap - 40) / 100;
      const vx = (b[1] - a[1]) / dt * 1000 * keep, vy = (b[2] - a[2]) / dt * 1000 * keep, sp = Math.hypot(vx, vy), cap = 5000;
      if (sp > 120) { const g = Math.min(1, cap / sp); state.fling = { vx: vx * g, vy: vy * g }; state.dirty = true; if (state.idle) { state.idle = false; requestAnimationFrame(render); } }
    }
    dragStart = null;
    pinchStart = null;
    scheduleHashUpdate();
  }
  if (wasSingleClick && state.manifest) {
    const now = performance.now();
    const isDbl = (now - lastClick.t) < 320 && Math.hypot(e.clientX - lastClick.x, e.clientY - lastClick.y) < 16;
    lastClick = { t: now, x: e.clientX, y: e.clientY };
    const { wx, wy } = screenToWorld(e.clientX, e.clientY);
    const gx = Math.floor(wx);
    const gy = Math.floor(wy);
    if (gx >= 0 && gy >= 0 && gx < state.manifest.gridW && gy < state.manifest.gridH) {
      if (isCellMap()) {
        if (isDbl && state.tilePx < 16) {
          animateTo(gx + 0.5, gy + 0.5, 48);
        } else {
          openCellBook(gx, gy);
        }
      } else {
        const sameCell = state.selected && state.selected.gx === gx && state.selected.gy === gy;
        if (isDbl && state.tilePx < 48) {
          const nextTp = state.tilePx < 16 ? 48 : maxTilePx();
          animateTo(gx + 0.5, gy + 0.5, nextTp);
          updateInspector(gx, gy);
        } else if (sameCell && state.tilePx >= 48) {
          openLightbox();
        } else {
          updateInspector(gx, gy);
        }
      }
    }
  }
}

canvas.addEventListener('pointerup', finishPointer);
canvas.addEventListener('pointercancel', finishPointer);

canvas.addEventListener('wheel', e => {
  e.preventDefault();
  if (!state.manifest) return;
  if (state.screensaver) stopScreensaver(true);
  const wheelTarget = state.anim?.wheel ? Math.exp(state.anim.l1) : state.tilePx;
  state.anim = null;
  state.fling = null;
  const { wx, wy } = screenToWorld(e.clientX, e.clientY);
  const delta = e.deltaMode === 1 ? e.deltaY * 18 : e.deltaY;
  const factor = Math.exp(-delta * (e.ctrlKey ? 0.008 : 0.0022));
  const nextTp = Math.max(minTilePx(), Math.min(maxTilePx(), wheelTarget * factor));
  if (!e.ctrlKey && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    animateTo(wx - (e.clientX - state.centerX) / nextTp, wy - (e.clientY - state.centerY) / nextTp, nextTp, 105);
    state.anim.wheel = { wx, wy, x: e.clientX - state.centerX, y: e.clientY - state.centerY };
    return;
  }
  state.tilePx = nextTp;
  state.cx = wx - (e.clientX - state.centerX) / state.tilePx;
  state.cy = wy - (e.clientY - state.centerY) / state.tilePx;
  clampCamera();
  state.dirty = true;
  scheduleHashUpdate();
}, { passive: false });

// Lightbox swipe + backdrop click
{
  let sx = 0, sy = 0;
  lbEl.addEventListener('pointerdown', e => { sx = e.clientX; sy = e.clientY; });
  lbEl.addEventListener('pointerup', e => {
    const dx = e.clientX - sx, dy = e.clientY - sy;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy)) stepLightbox(dx < 0 ? 1 : -1);
    else if (Math.abs(dy) > 90) closeLightbox();
  });
}
lbEl.addEventListener('click', e => { if (e.target === lbEl) closeLightbox(); });
lbClose.addEventListener('click', closeLightbox);
lbPrev.addEventListener('click', e => { e.stopPropagation(); stepLightbox(-1); });
lbNext.addEventListener('click', e => { e.stopPropagation(); stepLightbox(1); });

bookEl.addEventListener('click', e => { if (e.target === bookEl) closeCellBook(); });
bookClose.addEventListener('click', closeCellBook);
bookPrev.addEventListener('click', () => stepBookCell(-1));
bookNext.addEventListener('click', () => stepBookCell(1));

inspOpenFull.addEventListener('click', openLightbox);
inspFullscreen.addEventListener('click', openLightbox);
inspZoomMax.addEventListener('click', () => {
  if (state.selected) animateTo(state.selected.gx + 0.5, state.selected.gy + 0.5, maxTilePx());
});
inspClose.addEventListener('click', () => {
  state.selected = null;
  state.selectedInfo = null;
  inspEl.hidden = true;
  closeLightbox();
  state.dirty = true;
});

homeBtn.addEventListener('click', () => {
  if (state.manifest) animateTo(state.manifest.gridW / 2, state.manifest.gridH / 2, minTilePx());
});

if (screensaverBtn) {
  screensaverBtn.addEventListener('click', () => {
    if (state.screensaver) stopScreensaver(true);
    else startScreensaver();
  });
}

document.querySelectorAll('#zoom-presets button').forEach(btn => {
  btn.addEventListener('click', () => {
    if (!state.manifest) return;
    const z = btn.dataset.zoom;
    if (z === 'fit') {
      animateTo(state.manifest.gridW / 2, state.manifest.gridH / 2, minTilePx());
    } else {
      const tx = state.selected ? state.selected.gx + 0.5 : state.cx;
      const ty = state.selected ? state.selected.gy + 0.5 : state.cy;
      animateTo(tx, ty, Number(z));
    }
    if (smallScreen) setPanelOpen(false);
  });
});

copyBtn?.addEventListener('click', async () => {
  scheduleHashUpdate();
  const h = `#map=${encodeURIComponent(state.mapId)}&cx=${state.cx.toFixed(2)}&cy=${state.cy.toFixed(2)}&tp=${state.tilePx.toFixed(5)}`;
  const url = `${location.origin}${location.pathname}${location.search}${h}`;
  try {
    await navigator.clipboard.writeText(url);
    showToast('Link copied');
  } catch {
    location.hash = h;
    showToast('Updated URL hash');
  }
});

window.addEventListener('keydown', e => {
  if (!state.manifest || e.metaKey || e.ctrlKey || e.altKey) return;
  if (state.lightboxOpen) {
    if (e.key === 'Escape') closeLightbox();
    else if (e.key === 'ArrowRight') stepLightbox(1);
    else if (e.key === 'ArrowLeft') stepLightbox(-1);
    else if (state.lightboxMode === 'grid' && e.key === 'ArrowDown') stepSelection(0, 1);
    else if (state.lightboxMode === 'grid' && e.key === 'ArrowUp') stepSelection(0, -1);
    else return;
    e.preventDefault();
    return;
  }
  if (state.bookOpen) {
    if (e.key === 'Escape') closeCellBook();
    else if (e.key === 'ArrowRight' || e.key === ']') stepBookCell(1);
    else if (e.key === 'ArrowLeft' || e.key === '[') stepBookCell(-1);
    else return;
    e.preventDefault();
    return;
  }
  if (state.screensaver) {
    if (e.key === 'Escape' || e.key === 's' || e.key === 'S' || e.key === ' ') {
      stopScreensaver(true);
      e.preventDefault();
    }
    return;
  }
  if (e.key === 's' || e.key === 'S') {
    if (state.mapId === 'monet104m' && !hosted) {
      startScreensaver();
      e.preventDefault();
    }
    return;
  }
  if (e.key === '+' || e.key === '=') animateTo(state.cx, state.cy, state.tilePx * 1.8, 200);
  else if (e.key === '-' || e.key === '_') animateTo(state.cx, state.cy, state.tilePx / 1.8, 200);
  else if (e.key === '0') animateTo(state.manifest.gridW / 2, state.manifest.gridH / 2, minTilePx());
  else if (e.key === '1') animateTo(state.cx, state.cy, 32);
  else if (e.key === '2') animateTo(state.cx, state.cy, 64);
  else if (e.key === '3') animateTo(state.cx, state.cy, 128);
  else if (e.key === '4') animateTo(state.cx, state.cy, maxTilePx());
  else if (e.key === 'Escape') {
    state.selected = null;
    state.selectedInfo = null;
    inspEl.hidden = true;
    state.dirty = true;
  }
});

window.addEventListener('hashchange', () => {
  const h = parseHash();
  const nextMap = MAPS_BY_ID.has(h.map) ? h.map : state.mapId;
  if (nextMap !== state.mapId) {
    loadMap(nextMap, h);
  } else if (state.manifest && Number.isFinite(h.cx) && Number.isFinite(h.cy) && Number.isFinite(h.tp)) {
    state.cx = h.cx;
    state.cy = h.cy;
    state.tilePx = h.tp;
    clampCamera();
    state.dirty = true;
  }
});

window.addEventListener('resize', resizeCanvas);

// Expose test hooks for headless verification
window.shufflesnap = {
  state,
  applyAppearance,
  home: () => homeBtn.click(),
  fit: minTilePx,
  pause(value) {
    if (state.idle && !value) { state.idle = false; requestAnimationFrame(render); }
    state.paused = value;
  },
  openLightbox,
  closeLightbox,
  startScreensaver,
  stopScreensaver: () => stopScreensaver(true),
  openCellBook,
  closeCellBook,
  openBookMember: idx => openBookMemberLightbox(idx),
  selectCell: (gx, gy) => updateInspector(gx, gy),
  setView: (cx, cy, tp) => { state.anim = null; state.cx = cx; state.cy = cy; state.tilePx = tp; clampCamera(); state.dirty = true; },
  stats: () => ({
    mapId: state.mapId,
    tilePx: state.tilePx,
    maxTilePx: maxTilePx(),
    pinned: pinnedPyrCache.size,
    pyrCached: pyrCache.map.size,
    hiResCached: hiResCache.map.size,
    pages: state.pages?.stats,
    active: hiResActive,
    failed: hiResFailed.size,
    selected: state.selected,
    hasInfo: !!state.selectedInfo?.rec,
    bookOpen: state.bookOpen,
    bookCards: bookGrid.children.length,
    bookHexHref: bookHexmap.getAttribute('href'),
    lightboxOpen: state.lightboxOpen,
    lightboxMode: state.lightboxMode,
    screensaver: state.screensaver ? {
      phase: state.screensaver.phase,
      stopIdx: state.screensaver.stopIdx,
      family: state.screensaver.spline.stops[state.screensaver.stopIdx]?.name,
      arc: state.screensaver.arc,
    } : null,
  }),
};

initAppearance();
initPanel();
buildMapList();
resizeCanvas();

const init = parseHash();
const knownInit = MAPS_BY_ID.has(init.map);
const startMap = knownInit ? init.map : DEFAULT_MAP;
const loading = loadMap(startMap, knownInit || !init.map ? init : null);
if (hosted && new URLSearchParams(location.search).get('flight') === '1') {
  loading.then(attachFlight).catch(error => parent.postMessage({
    source:'hexmap', type:'error', message:String(error)
  }, '*'));
}
requestAnimationFrame(render);

{ // Sources and credits toggle
  const btn = $('credits-btn'), box = $('credits');
  if (btn && box) btn.addEventListener('click', () => { box.hidden = !box.hidden; btn.setAttribute('aria-expanded', String(!box.hidden)); btn.textContent = box.hidden ? 'Sources and credits' : 'Hide sources and credits'; });
}

if (config.homeUrl) for (const id of ['home-link', 'home-icon']) { const h = $(id); if (h) { h.href = config.homeUrl; h.hidden = false; } }      // the site's index of maps (public build)

{ // Region borders setting
  document.querySelectorAll('#borders button').forEach(b => b.addEventListener('click', () => setBorderStyle(b.dataset.rb)));
  setBorderStyle(state.borderStyle);
}
