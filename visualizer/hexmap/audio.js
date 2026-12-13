/** audio.js — Acoustic waveform glyphs + instant spatial-tiled Opus hover/click/crosshair-loop player.
 *  Activates ONLY when `manifest.baked.audio_opus` is present (zero overhead on picture/text maps).
 *
 *  Features:
 *    - audio-opus-2 (spatial 16×16 tile shards prefetched per viewport -> 0ms network RTT on hover/pan)
 *    - audio-opus-1 legacy fallback
 *    - Universal iOS Safari support: silent-buffer WebAudio unlock + lazy 115KB WASM Ogg/Opus fallback
 *      (loaded ONLY if native decodeAudioData rejects Ogg/Opus — 0 bytes on Chrome/Firefox/Android)
 *    - Top-level Crosshair Center-Loop mode: full-screen crosshair, lights up center hex, loops audio while panning
 *    - Details drawer player hooks: playCell (one-shot or loop), waveform data, nearest audio hex, clip metadata
 */
import { SQ3 } from './bundle.js';

export function centroidColor(u8, alpha = 0.88) {
  // 0 (bass ~100Hz) -> warm amber; 128 (mid ~900Hz) -> mint; 255 (bright ~8kHz) -> sky cyan
  const t = (u8 ?? 128) / 255;
  let r, g, b;
  if (t < 0.5) {
    const s = t * 2;
    r = Math.round(245 + (52 - 245) * s);
    g = Math.round(158 + (211 - 158) * s);
    b = Math.round(11 + (153 - 11) * s);
  } else {
    const s = (t - 0.5) * 2;
    r = Math.round(52 + (56 - 52) * s);
    g = Math.round(211 + (189 - 211) * s);
    b = Math.round(153 + (248 - 153) * s);
  }
  return `rgba(${r},${g},${b},${alpha})`;
}

async function gunzipBuf(ab) {
  if (typeof DecompressionStream === 'undefined') return new Uint8Array(ab);
  const ds = new DecompressionStream('gzip');
  const stream = new Blob([ab]).stream().pipeThrough(ds);
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

// Lazy WASM Ogg/Opus fallback for iOS Safari / browsers whose decodeAudioData rejects Ogg containers
let wasmScriptPromise = null;
let wasmDecoder = null;
let wasmQueue = Promise.resolve();

function loadWasmDecoder() {
  if (wasmDecoder) return Promise.resolve(wasmDecoder);
  if (!wasmScriptPromise) {
    wasmScriptPromise = new Promise((resolve, reject) => {
      if (window['ogg-opus-decoder']?.OggOpusDecoder) { resolve(window['ogg-opus-decoder']); return; }
      const s = document.createElement('script');
      s.src = new URL('./ogg-opus-decoder.min.js', import.meta.url).href;
      s.async = true;
      s.onload = () => {
        const mod = window['ogg-opus-decoder'];
        if (mod?.OggOpusDecoder) resolve(mod);
        else reject(new Error('ogg-opus-decoder global missing'));
      };
      s.onerror = () => reject(new Error('failed to load ogg-opus-decoder.min.js'));
      document.head.appendChild(s);
    }).then(async (mod) => {
      const dec = new mod.OggOpusDecoder();
      await dec.ready;
      wasmDecoder = dec;
      return dec;
    });
  }
  return wasmScriptPromise;
}

function decodeViaWasm(bytes, ctx) {
  const job = wasmQueue.then(async () => {
    const dec = await loadWasmDecoder();
    const res = await dec.decodeFile(bytes);
    try { await dec.reset(); } catch {}
    if (!res?.channelData?.length || !res.samplesDecoded) {
      throw new Error('WASM Ogg/Opus decoded 0 samples');
    }
    const sr = res.sampleRate || 48000;
    const ch = res.channelData.length;
    const abuf = ctx.createBuffer(ch, res.samplesDecoded, sr);
    for (let c = 0; c < ch; c++) abuf.copyToChannel(res.channelData[c], c);
    return abuf;
  });
  wasmQueue = job.catch(() => {});
  return job;
}

function traceHex(ctx, cx, cy, r) {
  ctx.beginPath();
  for (let k = 0; k < 6; k++) {
    const an = (Math.PI / 180) * (60 * k - 30);
    const px = cx + r * Math.cos(an), py = cy + r * Math.sin(an);
    if (k) ctx.lineTo(px, py); else ctx.moveTo(px, py);
  }
  ctx.closePath();
}

export function createAudio(B, onDirty = () => {}, opts = {}) {
  const cfg = B.manifest?.baked?.audio_opus;
  if (!cfg) return null;

  const phone = matchMedia('(pointer: coarse)').matches;
  const onStateChange = opts.onStateChange || (() => {});
  const getLabel = opts.getLabel || (() => '');
  const isDrawerOpen = opts.isDrawerOpen || (() => false);

  const base = B.base;
  const stride = cfg.waveform_stride || 33;
  const nBins = cfg.n_bins || 32;
  const hoverDur = cfg.hover_duration_s || 2.0;
  const fullDur = cfg.duration_s || 3.0;
  const isV2 = cfg.version === 'audio-opus-2' || !!cfg.tiles;
  const TS = cfg.tile_size || 16;

  const fillPat = (pat, s) => pat.replace(/\{shard(?::0?(\d+)d)?\}/, (_, w) => (w ? String(s).padStart(+w, '0') : String(s)));
  const tileShardPat = isV2 ? base + cfg.tile_shard_pattern : '';
  const legacyCellsUrl = cfg.cells ? base + cfg.cells : '';
  const legacyShardPat = cfg.shard_pattern ? base + cfg.shard_pattern : '';

  let wf = null;                   // Uint8Array(total_cells * 33) once loaded
  let theme = {};                  // the mode's clip and playing layers (main.js passes them each frame)
  let tileIndex = null;            // Map<"tq_tr", { shard, count, len, off }> for v2
  let metaMap = null;              // lazy-loaded opus_meta.json.gz (cellId -> { aid, l1, cap, lic, attr })
  let metaPromise = null;
  let disposed = false;
  let hoverEnabled = !phone;       // hover preview: on from the start on a desktop (owner, 2026-12-13); a browser plays nothing before the first click or key
  let crosshairEnabled = false;    // center-screen crosshair + center-hex looping mode
  let useWasmDecoder = false;      // flips true automatically if native decodeAudioData rejects Ogg/Opus (iOS Safari)
  let actx = null;
  let unlocked = false;
  let curVoice = null;             // { src, gain, loop }
  let curCell = -1;
  let curLoop = false;
  let curLoading = false;
  let curError = '';
  let hoverTimer = null;
  let lastHoverCell = -1;
  let hoverLoopCell = -1;          // the cell whose clip is looping because the pointer rests on it
  let crosshairTimer = null;
  let crosshairClearTimer = null;
  let lastCrosshairTarget = -1;
  let playStartT = 0;
  let playDur = hoverDur;
  let playSeq = 0;
  let hoverG = null;               // the block manager, as last drawn (hover looks around the pointer with it)

  // Caches
  const tileCache = new Map();     // "tq_tr" -> Map<cellId, Uint8Array> (LRU cap 64 tiles ~10-15 MB)
  const tileInflight = new Map();  // "tq_tr" -> Promise<Map|null>
  const idxCache = new Map();      // legacy v1
  const audioCache = new Map();    // cell -> AudioBuffer (LRU, AUDIO_CAP)
  const AUDIO_CAP = phone ? 160 : 400;          // a 3 s clip decoded is 0.6 MB mono, 1.2 MB stereo
  const decodeInflight = new Map();            // cell -> Promise<AudioBuffer|null>
  const noClip = new Set();                    // cells whose tile holds no clip after all
  const cellQR = new Map();                    // cell -> [q, r] of cells seen near the focus (their tile is found without the cell table)
  let wanted = [];                             // audio cells nearest the focus (crosshair centre or hovered cell), nearest first: decoded ahead of need
  const MAX_DECODE = phone ? 3 : 4;            // decodes running ahead at once (a clip decodes in about 2 ms; the clip under the crosshair never waits for a slot)
  const NEAR_RINGS = phone ? 5 : 7;            // how far around the focus clips are decoded ahead
  const NEAR_MAX = phone ? 18 : 36;            // clips kept decoded around the focus and ahead of the pan
  let velX = 0, velY = 0, lastCamX = NaN, lastCamY = NaN, lastCamT = 0;      // pan velocity, map units per ms (smoothed)
  const SNAP_MIN = 3, SNAP_MAX = 12;           // the crosshair plays the nearest clip within a third of the screen of the centre: between this many hexagons
  let snapRings = SNAP_MIN;
  const MIN_SWITCH_MS = 30;                    // while panning fast, at most one new clip this often
  let lastStartT = 0, switchTimer = null;
  const T = { tiles: 0, tileMs: 0, tileBytes: 0, decodes: 0, decodeMs: 0, instant: 0, waited: 0, waitMs: 0 };      // timings (getState().timing)
  const ctrlMap = new Map();       // legacy v1 abort controllers

  const MAX_PREFETCH_INFLIGHT = 6;
  const HOVER_DEBOUNCE_MS = 35;
  const CROSSHAIR_MIN_WHEX = 5;    // active from regions/clusters zoom onward

  // Floating audio HUD pill (bottom-center, unobtrusive & mobile-friendly)
  const pill = document.createElement('div');
  pill.id = 'audio-hud';
  pill.style.cssText = [
    'position:fixed', 'bottom:14px', 'left:50%', 'transform:translateX(-50%)',
    'z-index:26', 'display:flex', 'align-items:center', 'gap:8px',
    'max-width:calc(100vw - 20px)',
    'padding:6px 12px', 'border-radius:999px',
    'background:var(--panel, rgba(15,18,28,0.9))', 'backdrop-filter:blur(10px)',
    'border:1px solid var(--line, rgba(255,255,255,0.16))', 'color:var(--text, #e8ecf4)',
    'font:500 12.5px/1.2 system-ui,-apple-system,sans-serif',
    'box-shadow:0 6px 24px var(--shadow, rgba(0,0,0,0.42))', 'user-select:none',
  ].join(';');

  const btn = document.createElement('button');
  btn.type = 'button';
  btn.title = phone ? 'Toggle audio playback' : 'Toggle hover audio: a clip loops while the pointer stays on its cell (shortcut: M)';
  btn.style.cssText = [
    'border:none', 'background:rgb(var(--accent-rgb, 240 194 90) / 0.18)', 'color:var(--accent, #f6d67a)',
    'border-radius:999px', 'padding:5px 10px', 'cursor:pointer', 'flex:none',
    'font:600 12px/1 system-ui,sans-serif', 'white-space:nowrap',
  ].join(';');

  const statusEl = document.createElement('span');
  statusEl.style.cssText = 'max-width:min(280px,46vw);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--dim, #cbd5e1);';

  const defaultStatus = () => {
    if (crosshairEnabled) return 'Pan to center a waveform hex';
    return phone
      ? 'Tap a hex or enable Crosshair loop'
      : `${(cfg.cells_packed || 0).toLocaleString()} hover previews`;
  };

  function emitState() {
    onStateChange(A.getState());
  }

  function updatePill(msg) {
    if (crosshairEnabled) {
      btn.textContent = curVoice ? '🎯 Loop: ON' : '🎯 Crosshair: ON';
      btn.style.background = 'rgb(var(--ok-rgb, 52 211 153) / 0.22)';
      btn.style.color = 'var(--ok, #6ee7b7)';
    } else if (hoverEnabled) {
      btn.textContent = phone ? '🔊 Audio: ON' : '🔊 Hover: ON (M)';
      btn.style.background = 'rgb(var(--ok-rgb, 52 211 153) / 0.22)';
      btn.style.color = 'var(--ok, #6ee7b7)';
    } else {
      btn.textContent = phone ? '🔇 Audio' : '🔇 Audio: OFF (M)';
      btn.style.background = 'rgb(var(--accent-rgb, 240 194 90) / 0.18)';
      btn.style.color = 'var(--accent, #f6d67a)';
    }
    if (msg !== undefined) statusEl.textContent = msg;
    else if (!statusEl.textContent) statusEl.textContent = defaultStatus();
  }
  updatePill(hoverEnabled ? 'Hover a waveform hex to loop its clip · click once for sound' : undefined);

  /** Synchronously create/resume AudioContext + silent buffer unlock (critical for iOS Safari!). */
  function ensureCtx() {
    if (!actx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) actx = new AC();
    }
    if (!actx) return null;
    if (actx.state === 'suspended') {
      actx.resume().catch(() => {});
    }
    if (!unlocked) {
      try {
        const buf = actx.createBuffer(1, 1, 22050);
        const s = actx.createBufferSource();
        s.buffer = buf;
        s.connect(actx.destination);
        s.start(0);
        unlocked = true;
      } catch {}
    }
    return actx;
  }

  function setCrosshair(on) {
    const next = !!on;
    if (next === crosshairEnabled) return;
    crosshairEnabled = next;
    clearTimeout(crosshairTimer);
    clearTimeout(crosshairClearTimer);
    lastCrosshairTarget = -1;
    if (crosshairEnabled) {
      ensureCtx();
      updatePill('Zoom to a region & pan to loop center hex');
    } else {
      if (curLoop) fadeOutCurrent(0.08);
      updatePill(hoverEnabled ? 'Hover any waveform hex to loop its clip' : defaultStatus());
    }
    emitState();
    onDirty();
  }

  function toggleAudio() {
    if (crosshairEnabled) {
      setCrosshair(false);
      return;
    }
    hoverEnabled = !hoverEnabled;
    if (hoverEnabled) ensureCtx();
    else fadeOutCurrent(0.06);
    updatePill(hoverEnabled
      ? (phone ? 'Tap any waveform hex or open details' : 'Hover any waveform hex to loop its clip')
      : 'Audio muted');
    emitState();
    onDirty();
  }

  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    toggleAudio();
  });

  const onKey = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const tag = document.activeElement?.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || document.activeElement?.isContentEditable) return;
    if (e.key === 'm' || e.key === 'M') {
      e.preventDefault();
      toggleAudio();
    } else if (e.key === 'c' || e.key === 'C') {
      e.preventDefault();
      setCrosshair(!crosshairEnabled);
    }
  };
  window.addEventListener('keydown', onKey);
  // a phone suspends the audio context when the page is hidden or interrupted: any touch brings it back
  // also the first click or key of a visit: with hover on from the start, it is what lets the browser play sound
  const wake = (e) => { if (!(hoverEnabled || crosshairEnabled)) return; if (!actx) { if (e?.type !== 'visibilitychange') { ensureCtx(); if (statusEl.textContent.includes('click once')) updatePill('Hover any waveform hex to loop its clip'); } } else if (actx.state !== 'running') actx.resume().catch(() => {}); };
  window.addEventListener('pointerdown', wake, true); window.addEventListener('touchend', wake, true); window.addEventListener('keydown', wake, true);
  document.addEventListener('visibilitychange', wake);

  pill.append(btn, statusEl);
  document.body.appendChild(pill);

  // Lazily load waveforms.bin.gz in background
  fetch(base + cfg.waveforms)
    .then(r => (r.ok ? r.arrayBuffer() : null))
    .then(ab => (ab && !disposed ? gunzipBuf(ab) : null))
    .then(u8 => {
      if (!u8 || disposed) return;
      wf = u8;
      emitState();
      onDirty();
    })
    .catch(() => {});

  // Lazily load audio_tiles.bin.gz (~58 KiB) for v2 spatial tile lookup
  if (isV2 && cfg.tiles) {
    fetch(base + cfg.tiles)
      .then(r => (r.ok ? r.arrayBuffer() : null))
      .then(ab => (ab && !disposed ? gunzipBuf(ab) : null))
      .then(u8 => {
        if (!u8 || disposed) return;
        const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
        const n = Math.floor(u8.byteLength / 20);
        const map = new Map();
        for (let i = 0; i < n; i++) {
          const o = i * 20;
          const tq = dv.getInt16(o, true);
          const tr = dv.getInt16(o + 2, true);
          const shard = dv.getUint16(o + 4, true);
          const count = dv.getUint16(o + 6, true);
          const len = dv.getUint32(o + 8, true);
          const lo = dv.getUint32(o + 12, true);
          const hi = dv.getUint32(o + 16, true);
          map.set(`${tq}_${tr}`, { shard, count, len, off: hi * 4294967296 + lo });
        }
        tileIndex = map;
        onDirty();
      })
      .catch(() => {});
  }

  function loadMetaMap() {
    if (metaMap) return Promise.resolve(metaMap);
    if (!cfg.meta) return Promise.resolve(null);
    if (!metaPromise) {
      metaPromise = fetch(base + cfg.meta)
        .then(r => (r.ok ? r.arrayBuffer() : null))
        .then(ab => (ab && !disposed ? gunzipBuf(ab) : null))
        .then(u8 => {
          if (!u8 || disposed) return null;
          metaMap = JSON.parse(new TextDecoder().decode(u8));
          return metaMap;
        })
        .catch(() => null);
    }
    return metaPromise;
  }

  const metaTiles = new Map();
  async function loadMeta(cell) {
    if (!cfg.meta_tile_pattern || !B.cells.have[cell]) return (await loadMetaMap())?.[String(cell)] || null;
    const tq = Math.floor(B.cells.q[cell] / 16), tr = Math.floor(B.cells.r[cell] / 16), key = `${tq}_${tr}`;
    let promise = metaTiles.get(key);
    if (!promise) {
      const url = base + cfg.meta_tile_pattern.replace('{tq}', tq).replace('{tr}', tr);
      promise = fetch(url).then(r => { if (!r.ok) throw new Error(`metadata: ${r.status}`); return r.arrayBuffer(); })
        .then(gunzipBuf).then(buf => JSON.parse(new TextDecoder().decode(buf)))
        .catch(() => { metaTiles.delete(key); return null; });
      metaTiles.set(key, promise);
      if (metaTiles.size > 24) metaTiles.delete(metaTiles.keys().next().value);
    }
    return (await promise)?.[String(cell)] || null;
  }

  function fadeOutCurrent(fadeSec = 0.085) {
    const v = curVoice;
    curVoice = null;
    curCell = -1;
    curLoop = false;
    curLoading = false;
    if (v && actx) {
      try {
        const now = actx.currentTime;
        v.gain.gain.cancelScheduledValues(now);
        const curG = Math.max(0.0001, v.gain.gain.value);
        v.gain.gain.setValueAtTime(curG, now);
        v.gain.gain.exponentialRampToValueAtTime(0.0001, now + fadeSec);
        v.src.stop(now + fadeSec + 0.015);
      } catch {
        try { v.src.stop(); } catch {}
        try { v.src.disconnect(); } catch {}
      }
    }
    emitState();
    onDirty();
  }

  function touchLru(map, key, val, cap) {
    if (map.has(key)) map.delete(key);
    else if (map.size >= cap) map.delete(map.keys().next().value);
    map.set(key, val);
  }

  function loadTile(key) {
    if (!tileIndex) return Promise.resolve(null);
    const cached = tileCache.get(key);
    if (cached) {
      touchLru(tileCache, key, cached, 64);
      return Promise.resolve(cached);
    }
    if (tileInflight.has(key)) return tileInflight.get(key);
    const info = tileIndex.get(key);
    if (!info || !info.len) return Promise.resolve(null);

    const url = fillPat(tileShardPat, info.shard), tt0 = performance.now();
    const p = fetch(url, { headers: { Range: `bytes=${info.off}-${info.off + info.len - 1}` } })
      .then(r => (r.ok || r.status === 206 ? r.arrayBuffer() : null))
      .then(ab => {
        if (!ab || disposed || ab.byteLength < 4) return null;
        const dv = new DataView(ab);
        const count = dv.getUint16(0, true);
        const payloadBase = 4 + count * 12;
        if (payloadBase > ab.byteLength) return null;
        const clips = new Map();
        for (let j = 0; j < count; j++) {
          const eOff = 4 + j * 12;
          const cid = dv.getUint32(eOff, true);
          const rel = dv.getUint32(eOff + 4, true);
          const ln = dv.getUint32(eOff + 8, true);
          if (payloadBase + rel + ln <= ab.byteLength) {
            clips.set(cid, new Uint8Array(ab, payloadBase + rel, ln));
          }
        }
        touchLru(tileCache, key, clips, 64); T.tiles++; T.tileMs += performance.now() - tt0; T.tileBytes += ab.byteLength;
        return clips;
      })
      .catch(() => null)
      .finally(() => { tileInflight.delete(key); });

    tileInflight.set(key, p);
    return p;
  }

  /** fetch the clip tiles around the view's centre, nearest first (a wide view no longer means no prefetch at all) */
  function prefetchVisible(G, cam, W, H) {
    if (!isV2 || (!hoverEnabled && !crosshairEnabled) || !tileIndex) return;
    if (tileInflight.size >= MAX_PREFETCH_INFLIGHT) return;
    const rc = cam.cy / 1.5, qc = cam.cx / SQ3 - rc / 2, tqc = qc / TS - 0.5, trc = rc / TS - 0.5;
    const spanQ = Math.min(4, Math.ceil(W / (2 * cam.k * SQ3 * TS)) + 1), spanR = Math.min(4, Math.ceil(H / (2 * cam.k * 1.5 * TS)) + 1);
    const cands = [];
    for (let tr = Math.floor(trc - spanR); tr <= Math.ceil(trc + spanR); tr++) {
      for (let tq = Math.floor(tqc - spanQ); tq <= Math.ceil(tqc + spanQ); tq++) {
        const key = `${tq}_${tr}`;
        if (!tileIndex.has(key) || tileCache.has(key) || tileInflight.has(key)) continue;
        cands.push([key, (tq - tqc) ** 2 + (tr - trc) ** 2]);
      }
    }
    if (!cands.length) return;
    cands.sort((a, b) => a[1] - b[1]);
    const avail = MAX_PREFETCH_INFLIGHT - tileInflight.size;
    for (let i = 0; i < Math.min(avail, cands.length); i++) loadTile(cands[i][0]);
  }

  /** axial (q, r) of the hexagon holding map point (x, y) */
  function axialAt(x, y) {
    const rf = y / 1.5, qf = x / SQ3 - rf / 2, sf = -qf - rf;
    let q = Math.round(qf), r = Math.round(rf); const s = Math.round(sf);
    const dq = Math.abs(q - qf), dr = Math.abs(r - rf), ds = Math.abs(s - sf);
    if (dq > dr && dq > ds) q = -r - s; else if (dr > ds) r = -q - s;
    return [q, r];
  }

  /** the cells with a clip within `rings` hexagons of map point (x, y), nearest first (at most `max`): a walk over the
   *  hexagons around the point, not over every cell on screen */
  function audioNear(G, x, y, rings, max) {
    if (!wf || !G?.at) return [];
    const [qc, rc] = axialAt(x, y), out = [];
    for (let dr = -rings; dr <= rings; dr++) {
      for (let dq = Math.max(-rings, -dr - rings); dq <= Math.min(rings, -dr + rings); dq++) {
        const o = G.at(qc + dq, rc + dr); if (!o) continue;
        const cell = o - 1; if (!hasWaveform(cell) || noClip.has(cell)) continue;
        const q = qc + dq, r = rc + dr, cx = SQ3 * (q + r / 2), cy = 1.5 * r;
        out.push({ cell, q, r, x: cx, y: cy, d2: (cx - x) ** 2 + (cy - y) ** 2 });
      }
    }
    out.sort((a, b) => a.d2 - b.d2); if (out.length > max) out.length = max;
    if (cellQR.size > 6000) cellQR.clear();
    for (const c of out) cellQR.set(c.cell, [c.q, c.r]);
    return out;
  }

  /** the clip's bytes from its spatial tile (fetched if need be), or null */
  async function clipBytes(cell) {
    let qr = cellQR.get(cell);
    if (!qr) {
      if (!B.cells?.have?.[cell] && B.cellRecord) { try { await B.cellRecord(cell); } catch {} }
      if (!B.cells?.have?.[cell]) return null;
      qr = [B.cells.q[cell], B.cells.r[cell]];
    }
    const clips = await loadTile(`${Math.floor(qr[0] / TS)}_${Math.floor(qr[1] / TS)}`);
    if (!clips) return null;
    const bytes = clips.get(cell); if (!bytes?.byteLength) { noClip.add(cell); return null; }
    return bytes;
  }

  /** the decoded clip of a cell: from the cache, or fetched and decoded once however many callers ask */
  function ensureDecoded(cell) {
    const hit = audioCache.get(cell);
    if (hit) { touchLru(audioCache, cell, hit, AUDIO_CAP); return Promise.resolve(hit); }
    let p = decodeInflight.get(cell); if (p) return p;
    const ctx = actx; if (!ctx || disposed) return Promise.resolve(null);
    p = (async () => {
      const bytes = await clipBytes(cell); if (!bytes || disposed) return null;
      const td0 = performance.now(), abuf = await decodeOpusBytes(bytes, ctx); if (disposed) return null; T.decodes++; T.decodeMs += performance.now() - td0;
      touchLru(audioCache, cell, abuf, AUDIO_CAP); return abuf;
    })().catch(() => null).finally(() => { decodeInflight.delete(cell); });
    decodeInflight.set(cell, p); return p;
  }

  /** decode the wanted clips ahead of need, nearest the focus first, a few at a time */
  function pump() {
    if (!actx || disposed || !tileIndex) return;
    for (const c of wanted) {
      if (decodeInflight.size >= MAX_DECODE) break;
      if (audioCache.has(c.cell) || decodeInflight.has(c.cell) || noClip.has(c.cell)) continue;
      ensureDecoded(c.cell).then(() => { if (!disposed) { pump(); onDirty(); } });
    }
  }

  async function decodeOpusBytes(bytes, ctx) {
    if (!useWasmDecoder) {
      try {
        return await ctx.decodeAudioData(bytes.slice().buffer);
      } catch {
        // Safari/iOS rejects Ogg container in native decodeAudioData -> switch cleanly to lazy WASM decoder
        useWasmDecoder = true;
      }
    }
    return decodeViaWasm(bytes, ctx);
  }

  async function fetchLegacyCellEntry(cell) {
    if (idxCache.has(cell)) return idxCache.get(cell);
    const off0 = cell * 16;
    const r = await fetch(legacyCellsUrl, { headers: { Range: `bytes=${off0}-${off0 + 15}` } });
    if (!r.ok && r.status !== 206) { idxCache.set(cell, null); return null; }
    const ab = await r.arrayBuffer();
    if (ab.byteLength < 16) { idxCache.set(cell, null); return null; }
    const dv = new DataView(ab);
    const shard = dv.getUint16(0, true);
    const len = dv.getUint32(4, true);
    const lo = dv.getUint32(8, true), hi = dv.getUint32(12, true);
    const entry = len > 0 ? { shard, len, off: hi * 4294967296 + lo } : null;
    if (idxCache.size > 4096) idxCache.clear();
    idxCache.set(cell, entry);
    return entry;
  }

  async function getAudioBuffer(cell, ctx, seq) {
    let abuf = audioCache.get(cell);
    if (abuf) {
      touchLru(audioCache, cell, abuf, AUDIO_CAP);
      return abuf;
    }

    if (isV2 && tileIndex) {
      abuf = await ensureDecoded(cell);
      if (abuf || !legacyCellsUrl) return abuf && seq === playSeq && !disposed ? abuf : null;
    }

    if (!legacyCellsUrl) return null;
    for (const c of ctrlMap.values()) c.abort();
    ctrlMap.clear();
    const ctrl = new AbortController();
    ctrlMap.set(cell, ctrl);
    try {
      const entry = await fetchLegacyCellEntry(cell);
      if (!entry || ctrl.signal.aborted || seq !== playSeq || disposed) return null;
      const url = fillPat(legacyShardPat, entry.shard);
      const r = await fetch(url, {
        headers: { Range: `bytes=${entry.off}-${entry.off + entry.len - 1}` },
        signal: ctrl.signal,
      });
      if (!r.ok && r.status !== 206) return null;
      const raw = await r.arrayBuffer();
      if (ctrl.signal.aborted || seq !== playSeq || disposed) return null;
      abuf = await decodeOpusBytes(new Uint8Array(raw), ctx);
      touchLru(audioCache, cell, abuf, AUDIO_CAP);
      return abuf;
    } finally {
      ctrlMap.delete(cell);
    }
  }

  /** start a decoded clip now (the previous one fades under it) */
  function startVoice(cell, abuf, ctx, loop, maxDur, labelHint) {
    fadeOutCurrent(0.04);
    const dur = loop ? (abuf.duration || fullDur) : Math.min(abuf.duration || hoverDur, maxDur || abuf.duration || hoverDur);
    const src = ctx.createBufferSource();
    src.buffer = abuf;
    if (loop) { src.loop = true; src.loopStart = 0; src.loopEnd = abuf.duration || fullDur; }
    const gain = ctx.createGain();
    const now = ctx.currentTime;
    gain.gain.setValueAtTime(0.001, now);
    gain.gain.linearRampToValueAtTime(0.9, now + 0.012);
    if (!loop && dur > 0.12) {
      gain.gain.setValueAtTime(0.9, now + dur - 0.08);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + dur);
    }
    src.connect(gain);
    gain.connect(ctx.destination);

    const voice = { src, gain, loop };
    src.onended = () => {
      if (curVoice === voice) { curVoice = null; curCell = -1; curLoop = false; emitState(); onDirty(); }
    };
    curVoice = voice; curCell = cell; curLoop = loop; curLoading = false; curError = '';
    playStartT = performance.now(); lastStartT = playStartT;
    playDur = dur;
    if (loop) src.start(now, 0); else src.start(now, 0, dur);
    const title = labelHint || getLabel(cell) || `Hex #${cell}`;
    updatePill(`${loop ? '🔁' : '▶'} ${title} (${dur.toFixed(1)}s)`);
    emitState();
    onDirty();
  }

  async function playCell(cell, labelHint = '', playOpts = {}) {
    if (disposed || cell < 0) return false;
    const loop = !!playOpts.loop;
    const maxDur = playOpts.maxDur ?? (loop ? fullDur : hoverDur);
    if (cell === curCell && curVoice && curLoop === loop && (loop || maxDur <= playDur)) return true;

    const ctx = ensureCtx();
    if (!ctx) return false;

    const seq = ++playSeq;
    const ready = audioCache.get(cell);
    if (ready) { T.instant++; startVoice(cell, ready, ctx, loop, maxDur, labelHint); return true; }      // decoded ahead: no wait at all
    curLoading = true;
    curError = '';
    emitState();
    const tw0 = performance.now();

    try {
      const abuf = await getAudioBuffer(cell, ctx, seq);
      if (!abuf || seq !== playSeq || disposed) {
        if (seq === playSeq) { curLoading = false; emitState(); }
        return false;
      }
      T.waited++; T.waitMs += performance.now() - tw0;
      startVoice(cell, abuf, ctx, loop, maxDur, labelHint);
      return true;
    } catch (err) {
      if (seq === playSeq && err?.name !== 'AbortError') {
        curLoading = false;
        curError = err?.message || 'Decode error';
        updatePill(`⚠ Audio error: ${curError}`);
        emitState();
      }
      return false;
    }
  }

  function hasWaveform(cell) {
    if (!wf || cell < 0) return false;
    const o = cell * stride;
    if (o + stride > wf.length) return false;
    for (let i = 0; i < nBins; i++) if (wf[o + i] > 0) return true;
    return false;
  }

  const detailWaves = new WeakMap();
  function getWaveform(cell) {
    if (!hasWaveform(cell)) return null;
    const o = cell * stride;
    let bins = wf.subarray(o, o + nBins);
    const buffer = audioCache.get(cell);
    if (buffer) {
      let detail = detailWaves.get(buffer);
      if (!detail) {
        const pcm = buffer.getChannelData(0), n = 192; detail = new Uint8Array(n); const peaks = new Float32Array(n); let max = 0;
        for (let b = 0; b < n; b++) { let peak = 0; for (let i = Math.floor(b * pcm.length / n); i < Math.floor((b + 1) * pcm.length / n); i++) peak = Math.max(peak, Math.abs(pcm[i])); peaks[b] = peak; max = Math.max(max, peak); }
        for (let b = 0; b < n; b++) detail[b] = Math.round(peaks[b] / (max || 1) * 255);
        detailWaves.set(buffer, detail);
      }
      bins = detail;
    }
    const centroid = wf[o + nBins];
    return { bins, centroid, color: centroidColor(centroid, 0.92) };
  }

  /** Find nearest audio-bearing cell in loaded blocks to map coords (mx, my) within maxDistMap units. */
  function findNearestAudioAt(G, mx, my, maxDistMap = Infinity) {
    if (!wf || !G?.ready) return null;
    let best = -1, bestD2 = maxDistMap * maxDistMap;
    const blocks = G.visible?.length ? G.visible : G.ready();
    for (const blk of blocks) {
      if (blk.state !== 'ready' || !blk.orig) continue;
      const n = blk.n, qr = blk.qr, orig = blk.orig;
      for (let i = 0; i < n; i++) {
        const cid = orig[i];
        const off = cid * stride;
        if (off + stride > wf.length) continue;
        if (!hasWaveform(cid)) continue;
        const q = qr[i * 2], r = qr[i * 2 + 1];
        const cx = SQ3 * (q + r / 2), cy = 1.5 * r;
        const dx = cx - mx, dy = cy - my;
        const d2 = dx * dx + dy * dy;
        if (d2 < bestD2) { bestD2 = d2; best = cid; }
      }
    }
    return best >= 0 ? { cell: best, dist: Math.sqrt(bestD2) } : null;
  }

  const share = Math.max(1, Math.round((cfg.total_cells || 1) / Math.max(1, cfg.cells_packed || 1)));      // one hexagon in this many has a clip
  function scheduleCrosshairTarget(targetCell) {
    if (isDrawerOpen()) return;
    if (targetCell === lastCrosshairTarget) return;
    lastCrosshairTarget = targetCell;
    clearTimeout(crosshairTimer);
    clearTimeout(crosshairClearTimer);
    clearTimeout(switchTimer);
    if (targetCell < 0) {
      crosshairClearTimer = setTimeout(() => {
        if (crosshairEnabled && lastCrosshairTarget < 0 && !isDrawerOpen()) {
          if (curLoop) fadeOutCurrent(0.12);
          updatePill(`No clip within ${snapRings} hexagons (1 in ${share} has one)`);
        }
      }, 140);
      return;
    }
    const go = () => { if (crosshairEnabled && lastCrosshairTarget === targetCell && !isDrawerOpen()) playCell(targetCell, getLabel(targetCell), { loop: true }); };
    const wait = MIN_SWITCH_MS - (performance.now() - lastStartT);
    if (wait > 0) switchTimer = setTimeout(go, wait); else go();
  }

  function drawCrosshairOverlay(ctx, G, cam, W, H, O, wHex) {
    const cx0 = W / 2, cy0 = H / 2;
    const activeZoom = wHex >= CROSSHAIR_MIN_WHEX;
    const gap = Math.max(14, Math.min(44, wHex * 0.72));

    // Full-screen crosshair hairlines with subtle dark backing for contrast on any map color
    ctx.save();
    // colours from the mode (themes/: playing): hairlines in its cross colour on a contrasting backing, the clip in its accent
    const PL = theme.PL || {}, hex = (c, a) => { const h = (c || '#ffffff').slice(1); return `rgba(${parseInt(h.slice(0, 2), 16)},${parseInt(h.slice(2, 4), 16)},${parseInt(h.slice(4, 6), 16)},${a})`; };
    const lineCol = hex(PL.cross || '#f0e2c2', activeZoom ? 0.5 : 0.25), back = hex(PL.backing || '#080b0e', 0.5), hot = PL.color || '#6ee7b7';
    const drawCross = (stroke, lw) => {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = lw;
      ctx.beginPath();
      // Horizontal
      ctx.moveTo(0, cy0); ctx.lineTo(cx0 - gap, cy0);
      ctx.moveTo(cx0 + gap, cy0); ctx.lineTo(W, cy0);
      // Vertical
      ctx.moveTo(cx0, 0); ctx.lineTo(cx0, cy0 - gap);
      ctx.moveTo(cx0, cy0 + gap); ctx.lineTo(cx0, H);
      ctx.stroke();
    };
    drawCross(back, 3);
    drawCross(lineCol, 1);

    // Center reticle circle
    ctx.beginPath();
    ctx.arc(cx0, cy0, gap, 0, Math.PI * 2);
    ctx.strokeStyle = back;
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.strokeStyle = activeZoom ? hex(hot, 0.8) : hex(PL.cross || '#f0e2c2', 0.35);
    ctx.lineWidth = 1.25;
    ctx.stroke();

    if (!activeZoom) {
      if (lastCrosshairTarget >= 0) scheduleCrosshairTarget(-1);
      ctx.restore();
      return;
    }

    // The camera's centre is the crosshair, in the same coordinates as the cells (the origin O is the renderer's only)
    const mapX = cam.cx, mapY = cam.cy;
    const centerCell = G.cellAt(mapX, mapY);
    // few cells hold a clip that may be redistributed, so the nearest one within about a third of the screen plays: zoomed
    // out to a region that reaches many hexagons, zoomed in to cells only the neighbours
    snapRings = Math.max(SNAP_MIN, Math.min(SNAP_MAX, Math.round(0.33 * Math.min(W, H) / Math.max(1e-6, wHex))));
    const near = audioNear(G, mapX, mapY, Math.max(NEAR_RINGS, snapRings + 1), NEAR_MAX);
    // decode ahead of need: the clips nearest the crosshair, then those the pan is heading for (where the centre will be
    // in about 0.2 s and 0.45 s at the current speed), so a steady pan finds its next clips already decoded
    const tNow = performance.now(), dtv = tNow - lastCamT;
    if (lastCamX === lastCamX && dtv > 0 && dtv < 250) { const a = Math.min(1, dtv / 120); velX += (((mapX - lastCamX) / dtv) - velX) * a; velY += (((mapY - lastCamY) / dtv) - velY) * a; }
    else if (dtv >= 250) { velX = 0; velY = 0; }
    if (mapX !== lastCamX || mapY !== lastCamY || dtv >= 250) { lastCamX = mapX; lastCamY = mapY; lastCamT = tNow; }
    const speed = Math.hypot(velX, velY) * 200;              // map units covered in 0.2 s
    if (speed > 0.6 * SQ3) {
      const seen = new Set(), list = [];
      const add = (arr, k) => { for (const c of arr.slice(0, k)) if (!seen.has(c.cell)) { seen.add(c.cell); list.push(c); } };
      add(near, 3);
      add(audioNear(G, mapX + velX * 200, mapY + velY * 200, 3, 8), 8);
      add(audioNear(G, mapX + velX * 450, mapY + velY * 450, 3, 8), 8);
      add(near, NEAR_MAX); if (list.length > NEAR_MAX) list.length = NEAR_MAX;
      wanted = list;
    } else wanted = near;
    pump();
    const snap2 = (snapRings * SQ3 + 0.01) ** 2;
    const hit = near.length && near[0].d2 <= snap2 ? near[0] : null, audioTarget = hit ? hit.cell : -1;
    const scr = (x, y) => [(x - cam.cx) * cam.k + cx0, (y - cam.cy) * cam.k + cy0];

    // Light up the dead-center hex cell
    if (centerCell >= 0) {
      const [q, r] = axialAt(mapX, mapY), [sx, sy] = scr(SQ3 * (q + r / 2), 1.5 * r);
      const isDirectAudio = (centerCell === audioTarget);
      traceHex(ctx, sx, sy, cam.k);
      ctx.fillStyle = isDirectAudio ? hex(hot, 0.2) : hex(PL.cross || '#f0c25a', 0.12);
      ctx.fill();
      ctx.lineWidth = isDirectAudio ? 2.8 : 2;
      ctx.strokeStyle = isDirectAudio ? hot : hex(PL.cross || '#f0c25a', 0.8);
      ctx.stroke();
    }

    // The clip that plays when the centre has none: its hexagon lit, tethered to the centre
    if (hit && audioTarget !== centerCell) {
      const [ax, ay] = scr(hit.x, hit.y);
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(cx0, cy0); ctx.lineTo(ax, ay);
      ctx.strokeStyle = hex(hot, 0.7);
      ctx.lineWidth = 1.4;
      ctx.stroke();
      ctx.restore();

      traceHex(ctx, ax, ay, cam.k);
      ctx.fillStyle = hex(hot, 0.2);
      ctx.fill();
      ctx.lineWidth = 2.6;
      ctx.strokeStyle = hot;
      ctx.stroke();
    }

    ctx.restore();
    scheduleCrosshairTarget(audioTarget);
  }

  const A = {
    hasWaveform,
    getWaveform,
    loadMetaMap,
    loadMeta,
    findNearestAudio(cell, G) {
      if (!B.cells?.have?.[cell]) return null;
      return findNearestAudioAt(G, B.cells.x[cell], B.cells.y[cell], 12 * SQ3);
    },
    playCell,
    stop: () => { ++playSeq; clearTimeout(hoverTimer); clearTimeout(switchTimer); clearTimeout(crosshairTimer); clearTimeout(crosshairClearTimer); fadeOutCurrent(0.06); },
    setCrosshair,
    toggleCrosshair: () => setCrosshair(!crosshairEnabled),
    isCrosshair: () => crosshairEnabled,
    unlock: ensureCtx,
    getState() {
      const playing = !!(curVoice && curCell >= 0);
      let progress = 0;
      if (playing && playDur > 0) {
        const elapsed = (performance.now() - playStartT) / 1000;
        progress = curLoop ? ((elapsed % playDur) / playDur) : Math.min(1, elapsed / playDur);
      }
      return {
        playing,
        cell: curCell,
        loop: curLoop,
        loading: curLoading,
        error: curError,
        hoverEnabled,
        crosshairEnabled,
        progress,
        duration: playDur,
        wfReady: !!wf,
        timing: { ...T, cached: audioCache.size, decoding: decodeInflight.size, tilesCached: tileCache.size },
      };
    },
    /** Draw each clip cell's mark in the mode's style (themes/: clip, playing): a dot from 5 px, an 8/16/32-bar waveform
     *  from 44 px under the label, with a detailed waveform and the
     *  clip list being in the panel a click opens; the clip that plays fills its bars to the playhead and gets a ring in
     *  the accent. Prefetch spatial tiles; draw the crosshair when Crosshair mode is on. th = { CP, PL, upper, Ri } */
    draw(ctx, G, cam, W, H, O, th = {}) {
      if (!G?.visible) return;
      hoverG = G; theme = th;
      const wHex = SQ3 * cam.k, CP = th.CP || { opacity: 1, content: wHex >= 44 ? 'mini' : 'dot', dotFrom: 5, color: '#e6fbff' }, PL = th.PL || { opacity: 1, color: '#ffb547', ring: 2 };

      // Prefetch spatial audio tiles in view whenever hover or crosshair audio is active
      if (wHex >= (crosshairEnabled ? CROSSHAIR_MIN_WHEX : 22)) {
        prefetchVisible(G, cam, W, H);
      }

      if (wf && CP.opacity > 0.01 && wHex >= (CP.dotFrom || 5)) {
        const cx0 = W / 2, cy0 = H / 2, Ri = th.Ri || cam.k, mini = CP.content !== 'dot';
        let playFrac = -1;
        if (curCell >= 0 && playDur > 0) { const elapsed = (performance.now() - playStartT) / 1000; playFrac = curLoop ? ((elapsed % playDur) / playDur) : Math.min(1, elapsed / playDur); }
        const ink = CP.color || '#e6fbff', hot = PL.color || '#ffb547';
        const rad = Math.max(1.2, Math.min(4.5, wHex * 0.13)), miniN = wHex < 80 ? 8 : wHex < 140 ? 16 : nBins, span = wHex * 0.66, step = span / miniN, bw = Math.max(1, step * 0.62);
        const maxH = Math.min(wHex * 0.26, 46), yShift = th.upper ? Ri * 0.22 : Ri * 0.05;
        ctx.save(); ctx.globalAlpha = CP.opacity; ctx.fillStyle = ink;
        let playing = null;
        if (!mini) ctx.beginPath();
        for (const blk of G.visible) {
          if (blk.state !== 'ready' || !blk.orig) continue;
          const n = blk.n, qr = blk.qr, orig = blk.orig;
          for (let i = 0; i < n; i++) {
            const cid = orig[i], off = cid * stride;
            if (off + stride > wf.length || !hasWaveform(cid)) continue;
            const q = qr[i * 2], r = qr[i * 2 + 1], sx = (SQ3 * (q + r / 2) - cam.cx) * cam.k + cx0, sy = (1.5 * r - cam.cy) * cam.k + cy0;
            if (sx < -wHex || sx > W + wHex || sy < -wHex || sy > H + wHex) continue;
            if (cid === curCell) { playing = [sx, sy, off]; continue; }
            if (!mini) { ctx.moveTo(sx + rad, sy); ctx.arc(sx, sy, rad, 0, 6.2832); continue; }
            for (let m = 0; m < miniN; m++) {
              const amp = wavePeak(wf, off, nBins, m, miniN) / 255, h = Math.max(1.5, amp * maxH);
              ctx.fillRect(sx - span / 2 + m * step + (step - bw) / 2, sy + yShift - h / 2, bw, h);
            }
          }
        }
        if (!mini) ctx.fill();
        if (playing) {      // the clip under way: accent bars up to the playhead, a ring inside its hexagon
          const [sx, sy, off] = playing;
          if (!mini) { ctx.fillStyle = hot; ctx.beginPath(); ctx.arc(sx, sy, rad * 1.25, 0, 6.2832); ctx.fill(); }
          else for (let m = 0; m < miniN; m++) {
            const amp = wavePeak(wf, off, nBins, m, miniN) / 255, h = Math.max(1.5, amp * maxH);
            ctx.globalAlpha = CP.opacity * (playFrac < 0 || m / miniN <= playFrac ? 1 : 0.4); ctx.fillStyle = hot;
            ctx.fillRect(sx - span / 2 + m * step + (step - bw) / 2, sy + yShift - h / 2, bw, h);
          }
          if (PL.opacity > 0.01 && wHex >= 8) { const ring = PL.ring || 2; ctx.globalAlpha = PL.opacity; traceHex(ctx, sx, sy, Math.max(2, Ri - ring / 2)); ctx.lineWidth = ring; ctx.strokeStyle = hot; ctx.stroke(); }
        }
        ctx.restore();
      }

      if (crosshairEnabled) {
        drawCrosshairOverlay(ctx, G, cam, W, H, O, wHex);
      }

      if (curCell >= 0 && curVoice) requestAnimationFrame(onDirty);
    },
    hover(cell, labelHint = '') {
      if (!hoverEnabled || crosshairEnabled) return;
      if (isDrawerOpen()) { clearTimeout(hoverTimer); lastHoverCell = -1; hoverLoopCell = -1; return; }      // a cell's details are open: the pointer passing over other cells plays nothing
      if (cell === lastHoverCell) return;
      lastHoverCell = cell;
      clearTimeout(hoverTimer);
      if (cell >= 0 && B.cells?.have?.[cell] && hoverG) { wanted = audioNear(hoverG, B.cells.x[cell], B.cells.y[cell], NEAR_RINGS, NEAR_MAX); pump(); }
      // the clip loops for as long as the pointer stays on its cell (as under the crosshair) and fades when it leaves
      if (cell < 0 || !hasWaveform(cell)) { if (hoverLoopCell >= 0 && curLoop && curCell === hoverLoopCell) fadeOutCurrent(0.12); hoverLoopCell = -1; return; }
      const go = () => { hoverLoopCell = cell; playCell(cell, labelHint, { loop: true }); };
      if (audioCache.has(cell)) { go(); return; }      // decoded ahead: no debounce
      hoverTimer = setTimeout(go, HOVER_DEBOUNCE_MS);
    },
    click(cell, labelHint = '') {
      if (cell < 0 || !hasWaveform(cell)) return;
      ensureCtx();
      if (!hoverEnabled && !phone && !crosshairEnabled) {
        hoverEnabled = true;
        updatePill();
        emitState();
      }
      playCell(cell, labelHint, { loop: false, maxDur: fullDur });
    },
    dispose() {
      disposed = true;
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('pointerdown', wake, true); window.removeEventListener('touchend', wake, true); window.removeEventListener('keydown', wake, true); document.removeEventListener('visibilitychange', wake);
      clearTimeout(switchTimer); decodeInflight.clear(); wanted = [];
      clearTimeout(hoverTimer);
      clearTimeout(crosshairTimer);
      clearTimeout(crosshairClearTimer);
      fadeOutCurrent(0.03);
      for (const c of ctrlMap.values()) c.abort();
      ctrlMap.clear();
      tileCache.clear();
      tileInflight.clear();
      audioCache.clear();
      if (actx) { actx.close().catch(() => {}); actx = null; }
      pill.remove();
    },
  };
  return A;
}

/** Peak aggregation retains short transients at each display resolution. */
export function wavePeak(wf, off, n, bar, bars) {
  let peak = 0;
  for (let i = Math.floor(bar * n / bars); i < Math.floor((bar + 1) * n / bars); i++) peak = Math.max(peak, wf[off + i]);
  return peak;
}
