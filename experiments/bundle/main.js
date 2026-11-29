// Latent Hunt desktop bundle (hunt tiles plan, step 6): the tiles prototype's desktop tier in Electron, assets on disk.
// Every request goes through the hunt:// scheme. A path that exists under <resources>/site is read from disk; anything else
// (leaf thumbnails from the 773 GB store, interior picture atlases and refs if they were left out of the bundle) is
// fetched from the LAN server (HUNT_REMOTE, default http://gsv.local:8800) at the same path.
const { app, BrowserWindow, protocol, net } = require('electron');
const path = require('path'), fs = require('fs'), { pathToFileURL } = require('url');

const SITE = process.env.HUNT_SITE || path.join(app.isPackaged ? process.resourcesPath : __dirname, 'site');
const REMOTE = (process.env.HUNT_REMOTE || 'http://gsv.local:8800').replace(/\/$/, '');
const START = process.env.HUNT_START || 'hunt://app/hunt-lab/tiles-proto-desktop/';
const stats = { local: 0, localBytes: 0, remote: 0, remoteFailed: 0, remotePaths: [] };

protocol.registerSchemesAsPrivileged([{ scheme: 'hunt', privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true, corsEnabled: true } }]);
app.commandLine.appendSwitch('ignore-gpu-blocklist');

app.whenReady().then(() => {
  protocol.handle('hunt', async req => {
    const u = new URL(req.url); let p = decodeURIComponent(u.pathname); if (p.endsWith('/')) p += 'index.html';
    const f = path.normalize(path.join(SITE, p));
    if (f.startsWith(SITE + path.sep)) {
      try {
        const st = fs.statSync(f);
        if (st.isFile()) { stats.local++; stats.localBytes += st.size; return net.fetch(pathToFileURL(f).toString()); }
      } catch { /* not in the bundle */ }
    }
    stats.remote++; if (stats.remotePaths.length < 40) stats.remotePaths.push(p.replace(/\/\d+(\.|-)/, '/N$1'));
    const headers = {}; for (const [k, v] of req.headers) if (k === 'range') headers[k] = v;
    try { return await net.fetch(REMOTE + p + u.search, { method: req.method, headers }); }
    catch (err) { stats.remoteFailed++; return new Response(`not in the bundle and the server is unreachable: ${p}`, { status: 504 }); }
  });
  const win = new BrowserWindow({ width: 1440, height: 900, backgroundColor: '#14100e', title: 'Latent Hunt', webPreferences: { backgroundThrottling: false } });
  win.loadURL(START);
  if (process.env.HUNT_SMOKE) {           // smoke test: wait for the world, print what the page and the scheme saw, quit
    const t0 = Date.now();
    const poll = setInterval(async () => {
      const r = await win.webContents.executeJavaScript(`(() => { const l = document.getElementById('loading'); return { ready: !!(window.proto && l && l.classList.contains('gone')), text: l && l.textContent, fps: window.proto ? Math.round(proto.fps) : null, maxTex: (() => { const g = document.querySelector('canvas')?.getContext('webgl2'); return g ? g.getParameter(g.MAX_TEXTURE_SIZE) : null; })(), tiles: window.tilesStats ? { pages: tilesStats.pages, pagesTotal: tilesStats.pagesTotal, near: tilesStats.near, gpuMB: +(tilesStats.gpuBytes / 1e6).toFixed(1), format: tilesStats.format } : null, gl: (() => { const c = document.querySelector('canvas'); const g = c && c.getContext('webgl2'); const d = g && g.getExtension('WEBGL_debug_renderer_info'); return d ? g.getParameter(d.UNMASKED_RENDERER_WEBGL) : null; })() }; })()`).catch(e => ({ error: String(e) }));
      if (r.ready || Date.now() - t0 > +(process.env.HUNT_SMOKE) * 1000) {
        clearInterval(poll); await new Promise(res => setTimeout(res, 8000));
        const r2 = await win.webContents.executeJavaScript(`({ fps: Math.round(proto.fps), tiles: window.tilesStats ? { pages: tilesStats.pages, near: tilesStats.near, gpuMB: +(tilesStats.gpuBytes / 1e6).toFixed(1), format: tilesStats.format } : null })`).catch(e => ({ error: String(e) }));
        await win.webContents.capturePage().then(shot => fs.writeFileSync(process.env.HUNT_SHOT || path.join(SITE, '..', 'smoke.png'), shot.toPNG())).catch(() => {});
        console.log(JSON.stringify({ readyMs: Date.now() - t0, ...r, after8s: r2, scheme: stats }));
        app.quit();
      }
    }, 500);
  }
});
app.on('window-all-closed', () => app.quit());
