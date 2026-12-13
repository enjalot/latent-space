/** Source URLs and clip timing. Never infer a precise preview offset from a source segment. */
export function seconds(value) {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value); if (Number.isFinite(n) && n >= 0) return n;
  const s = String(value), m = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?$/.exec(s);
  return m && m[0] ? (+m[1] || 0) * 3600 + (+m[2] || 0) * 60 + (+m[3] || 0) : null;
}
export function timeLabel(n) {
  if (n === null || !Number.isFinite(n)) return 'unknown';
  const rounded = Math.round(n * 10) / 10;
  const h = Math.floor(rounded / 3600), m = Math.floor(rounded / 60) % 60;
  const sec = rounded % 60, s = sec.toFixed(sec % 1 > 0.001 ? 1 : 0).padStart(sec % 1 > 0.001 ? 4 : 2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}
export function audioSource(record = {}) {
  let url; try { url = new URL(record.u); } catch { return null; }
  if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return null;
  const host = url.hostname.replace(/^www\./, ''), path = url.pathname;
  const start = seconds(record.source_start_s) ?? seconds(url.searchParams.get('start')) ?? seconds(url.searchParams.get('t')) ?? seconds(url.hash.replace(/^#t=/, ''));
  const end = seconds(record.source_end_s);
  const out = { href: url.href, provider: host, start, end: end !== null && end > (start ?? 0) ? end : null, kind: 'link', src: null };
  let id;
  if (['youtube.com', 'm.youtube.com', 'youtube-nocookie.com', 'youtu.be'].includes(host)) {
    id = host === 'youtu.be' ? path.slice(1).split('/')[0] : url.searchParams.get('v') || /^\/(?:embed|shorts|live)\/([^/]+)/.exec(path)?.[1];
    if (/^[\w-]{11}$/.test(id || '')) {
      out.provider = 'YouTube'; out.kind = 'iframe';
      out.src = `https://www.youtube-nocookie.com/embed/${id}?playsinline=1&start=${Math.floor(start || 0)}`;
    }
  } else if (/\.(mp3|wav|ogg|opus|m4a|aac|flac|mp4|webm)(?:$)/i.test(path)) {
    out.kind = /\.(mp4|webm)$/i.test(path) ? 'video' : 'audio';
    out.src = url.href;
  } else if (host === 'p.scdn.co' && path.startsWith('/mp3-preview/')) {
    out.kind = 'audio'; out.src = url.href; out.provider = 'Spotify preview';
  } else if (host === 'freesound.org' && (id = /\/sounds\/(\d+)/.exec(path)?.[1])) {
    out.provider = 'Freesound'; out.kind = 'iframe'; out.src = `https://freesound.org/embed/sound/iframe/${id}/simple/medium/`;
  } else if (host === 'archive.org' && (id = /^\/details\/([\w.-]+)/.exec(path)?.[1])) {
    out.provider = 'Internet Archive'; out.kind = 'iframe'; out.src = `https://archive.org/embed/${id}`;
  } else if ((host === 'jamendo.com' && (id = /\/track\/(\d+)/.exec(path)?.[1])) || (host.endsWith('.storage.jamendo.com') && /^\d+$/.test(id = url.searchParams.get('trackid') || ''))) {
    out.provider = 'Jamendo'; out.href = `https://www.jamendo.com/track/${id}`; out.kind = 'iframe'; out.src = `https://widgets.jamendo.com/v3/track/${id}?autoplay=0`;
  } else if (host === 'soundcloud.com' && path.split('/').filter(Boolean).length >= 2) {
    out.provider = 'SoundCloud'; out.kind = 'iframe'; out.src = `https://w.soundcloud.com/player/?url=${encodeURIComponent(url.href)}&auto_play=false`;
  }
  return out;
}

/** A source player in a given element. External media loads on request: the load button, or at once with autoLoad
 *  when the request was the click that opened it (a row's Inspect recording). */
export function createSourcePlayer(root, beforePlay) {
  let media = null, reload = null;
  function stop() { if (media) { const slot = media.parentNode; media.remove(); media = null; if (slot && reload) slot.replaceChildren(reload); } }
  function show(record, context = 'Selected recording', { autoLoad = false, caption: showCaption = true } = {}) {
    stop(); reload = null; root.replaceChildren();
    const source = audioSource(record);
    if (context) { const title = document.createElement('div'); title.className = 'l-source-title'; title.textContent = context; root.append(title); }
    const caption = document.createElement('p'); caption.className = 'l-source-caption'; caption.textContent = record.cap || record.t || record.l3 || record.l1 || 'Audio recording'; if (showCaption) root.append(caption);
    if (!source) { const note = document.createElement('p'); note.textContent = 'No source URL is available for this recording.'; root.append(note); return; }
    const slot = document.createElement('div'); slot.className = 'l-source-slot'; root.append(slot);
    if (source.src) {
      const load = document.createElement('button'); load.type = 'button'; load.className = 'l-source-load';
      load.textContent = `Load ${source.provider === 'YouTube' ? 'YouTube video' : 'source player'}${source.start !== null && (source.provider === 'YouTube' || source.kind !== 'iframe') ? ` at ${timeLabel(source.start)}` : ''}`;
      load.onclick = () => {
        beforePlay(); stop();
        media = document.createElement(source.kind); media.title = `${source.provider}: ${caption.textContent}`;
        if (source.kind === 'iframe') { media.allow = 'encrypted-media; fullscreen; picture-in-picture'; media.allowFullscreen = true; media.referrerPolicy = 'strict-origin-when-cross-origin'; }
        else { const player = media; player.controls = true; player.preload = 'metadata'; player.onplay = beforePlay; player.onloadedmetadata = () => { if (source.start !== null) player.currentTime = source.start; }; media.onerror = () => { fallback.textContent = 'This media could not load. Open the source below.'; }; }
        media.src = source.src; slot.replaceChildren(media);
      };
      reload = load; slot.append(load);
      if (autoLoad) load.onclick();      // the visitor already asked for this recording (Inspect recording): no second click
    }
    const timing = document.createElement('div'); timing.className = 'l-source-timing';
    const duration = source.end !== null && source.start !== null ? source.end - source.start : null;
    timing.textContent = source.start !== null ? `Source clip: ${timeLabel(source.start)}${source.end !== null ? ` – ${timeLabel(source.end)} (${timeLabel(duration)} long)` : ' · end unknown'}` : 'Source clip timing unavailable';
    root.append(timing);
    if (duration) {
      const track = document.createElement('div'); track.className = 'l-source-track'; track.title = 'Source clip duration; highlighted portion is the stored preview when its exact offset is known.';
      const ps = seconds(record.preview_start_s), pd = seconds(record.preview_duration_s);
      if (ps !== null && pd !== null) { const mark = document.createElement('span'); mark.style.left = `${Math.min(100, Math.max(0, (ps - source.start) / duration * 100))}%`; mark.style.width = `${Math.max(0, Math.min(pd, source.end - ps) / duration * 100)}%`; track.append(mark); }
      root.append(track);
    }
    if (record.preview_duration_s !== undefined) {
      const note = document.createElement('div'); note.className = 'l-source-timing';
      note.textContent = `${record.preview_duration_s}s stored preview · ${seconds(record.preview_start_s) !== null ? `starts at ${timeLabel(+record.preview_start_s)}` : 'exact preview offset was not recorded'}`; root.append(note);
    }
    const fallback = document.createElement('div'); fallback.className = 'l-source-fallback';
    fallback.textContent = source.src ? 'If playback is unavailable here, open the source.' : 'This source has no supported embedded player.';
    const link = document.createElement('a'); link.href = source.href; link.target = '_blank'; link.rel = 'noopener noreferrer'; link.textContent = `Open ${source.provider} ↗`; root.append(fallback, link);
  }
  return { show, stop, clear() { stop(); root.replaceChildren(); } };
}
