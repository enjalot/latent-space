/** signs: a cluster's name drawn as a floating ribbon that follows the cluster's outline as the camera sees it.
 *  For each labelled cluster the corners of its shape (its voxels, or a circle for the smooth shapes) are projected to
 *  the screen, the upper side of their convex outline is taken (the lower side when the top is off screen), pushed
 *  out a little, smoothed and used as the baseline of the text. A dark ribbon with a light rim sits under the letters,
 *  so the name reads on pictures, on glow and on empty sky alike. One SVG overlay, nothing in the WebGL scene.
 *  Owns which clusters get a sign (the aimed one, its kin, then the nearest). Does not own the names. */
import * as THREE from 'three';

const NS = 'http://www.w3.org/2000/svg', MAX = 7;
const el = (name, attrs = {}) => { const e = document.createElementNS(NS, name); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };

export function createSigns() {
  const svg = el('svg', { id: 'signs', 'aria-hidden': 'true' });
  svg.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:3;overflow:visible';
  const defs = el('defs');
  defs.innerHTML = '<filter id="sign-shadow" x="-20%" y="-60%" width="140%" height="220%"><feGaussianBlur in="SourceAlpha" stdDeviation="3.2"/><feOffset dy="3"/><feComponentTransfer><feFuncA type="linear" slope=".55"/></feComponentTransfer><feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge></filter>';
  svg.append(defs); document.body.append(svg);
  const pool = Array.from({ length: MAX }, (_, i) => {
    const g = el('g', { filter: 'url(#sign-shadow)' }); g.style.transition = 'opacity .25s'; g.style.opacity = 0;
    const path = el('path', { id: `sign-path-${i}`, fill: 'none' });
    const rim = el('use', { href: `#sign-path-${i}`, fill: 'none', 'stroke-linecap': 'round' });
    const band = el('use', { href: `#sign-path-${i}`, fill: 'none', 'stroke-linecap': 'round' });
    const stem = el('line', { 'stroke-width': 1.2 });
    const text = el('text', { 'text-anchor': 'middle' });
    text.style.cssText = 'font-family:Georgia,"Source Serif 4",serif;font-variant:small-caps;letter-spacing:.07em;paint-order:stroke;stroke-linejoin:round';
    const tp = el('textPath', { href: `#sign-path-${i}`, startOffset: '50%' }); text.append(tp);
    defs.append(path); g.append(stem, rim, band, text); svg.append(g);
    return { g, path, rim, band, stem, text, tp, key: null, label: '' };
  });
  const v = new THREE.Vector3(), fwd = new THREE.Vector3(), ray = new THREE.Ray();
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);

  /** screen outline (upper or lower side, left to right) of an item */
  function outline(it, camera, W, H, lower) {
    const pts = [];
    const push = (x, y, z) => { v.set(x, y, z).project(camera); if (v.z < 1 && v.z > -1) pts.push([(v.x + 1) / 2 * W, (1 - v.y) / 2 * H]); };
    if (it.vox) {
      const { g, cells } = it.vox, h = it.size / g;
      for (let k = 0; k < cells.length; k += 4) {
        const x = it.position[0] + ((cells[k] + .5) / g * 2 - 1) * it.size, y = it.position[1] + ((cells[k + 1] + .5) / g * 2 - 1) * it.size, z = it.position[2] + ((cells[k + 2] + .5) / g * 2 - 1) * it.size;
        push(x - h, y + (lower ? -h : h), z - h); push(x + h, y + (lower ? -h : h), z + h);
      }
    } else {
      camera.getWorldDirection(fwd); const right = new THREE.Vector3().crossVectors(fwd, camera.up).normalize(), up = new THREE.Vector3().crossVectors(right, fwd);
      for (let a = 0; a <= 24; a++) { const t = Math.PI * a / 24, c = Math.cos(t) * it.reach, s = Math.sin(t) * it.reach * (lower ? -1 : 1);
        push(it.position[0] + right.x * c + up.x * s, it.position[1] + right.y * c + up.y * s, it.position[2] + right.z * c + up.z * s); }
    }
    if (pts.length < 3) return null;
    pts.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const hull = [];
    for (const p of pts) { while (hull.length >= 2 && (lower ? cross(hull[hull.length - 2], hull[hull.length - 1], p) >= 0 : cross(hull[hull.length - 2], hull[hull.length - 1], p) <= 0)) hull.pop(); hull.push(p); }
    return hull;
  }
  /** resample a polyline to n points evenly by arc length; returns points and total length */
  function resample(line, n) {
    const acc = [0]; for (let i = 1; i < line.length; i++) acc.push(acc[i - 1] + Math.hypot(line[i][0] - line[i - 1][0], line[i][1] - line[i - 1][1]));
    const L = acc[acc.length - 1], out = []; let j = 1;
    for (let i = 0; i < n; i++) { const s = L * i / (n - 1); while (j < line.length - 1 && acc[j] < s) j++;
      const t = (s - acc[j - 1]) / Math.max(1e-6, acc[j] - acc[j - 1]); out.push([line[j - 1][0] + (line[j][0] - line[j - 1][0]) * t, line[j - 1][1] + (line[j][1] - line[j - 1][1]) * t]); }
    return { pts: out, L };
  }

  return {
    svg,
    /** which: [{ global, text, cls }] in priority order (at most MAX are drawn); items: top.items */
    update({ which, items, camera, time, pick }) {
      const W = innerWidth, H = innerHeight, used = new Set(), boxes = [];
      for (const w of which) {
        if (used.size >= MAX) break;
        const it = items[w.global]; if (!it) continue;
        v.fromArray(it.position).project(camera); if (v.z > 1 || v.z < -1) continue;
        const cx = (v.x + 1) / 2 * W, cy = (1 - v.y) / 2 * H; if (cx < -80 || cx > W + 80 || cy < -80 || cy > H + 80) continue;
        if (pick && w.cls !== 'aimed') {                           // a nearer cluster in front of this one: no sign through it
          ray.origin.copy(camera.position); ray.direction.fromArray(it.position).sub(camera.position); const d = ray.direction.length(); ray.direction.divideScalar(d);
          const hit = pick(ray, d - it.reach); if (hit && hit.global !== w.global) continue;
        }
        let hull = outline(it, camera, W, H, false); if (!hull) continue;
        let lower = false; const top = Math.min(...hull.map(p => p[1]));
        if (top < 96) { lower = true; hull = outline(it, camera, W, H, true); if (!hull) continue; }
        const spanPx = hull[hull.length - 1][0] - hull[0][0];
        const fs = Math.max(13, Math.min(24, spanPx * 0.085)) * (w.cls === 'aimed' ? 1.12 : 1), need = w.text.length * fs * 0.6 + fs * 2.2, pad = fs * (lower ? 1.5 : 0.85);
        // push the outline outward (up or down), keep the stretch nearest the outline's extreme point, as long as the text needs
        let { pts, L } = resample(hull.map(p => [p[0], p[1] + (lower ? pad : -pad)]), 40);
        const peak = pts.reduce((b, p, i) => ((lower ? p[1] > pts[b][1] : p[1] < pts[b][1]) ? i : b), 0);
        if (L > need * 1.15) { const half = Math.ceil(need / 2 / (L / 39)); let a = Math.max(0, peak - half), b = Math.min(39, peak + half); if (a === 0) b = Math.min(39, 2 * half); if (b === 39) a = Math.max(0, 39 - 2 * half); pts = pts.slice(a, b + 1); }
        else if (L < need) {                                         // a small or distant cluster: extend the ends straight out so the name fits
          const ext = (need - L) / 2 + 2, a = pts[0], a2 = pts[2], z = pts[pts.length - 1], z2 = pts[pts.length - 3];
          const ua = Math.hypot(a[0] - a2[0], a[1] - a2[1]) || 1, uz = Math.hypot(z[0] - z2[0], z[1] - z2[1]) || 1;
          pts = [[a[0] + (a[0] - a2[0]) / ua * ext, a[1] + (a[1] - a2[1]) / ua * ext * 0.35], ...pts, [z[0] + (z[0] - z2[0]) / uz * ext, z[1] + (z[1] - z2[1]) / uz * ext * 0.35]];
        }
        const bob = Math.sin(time * 0.9 + w.global) * 1.6;
        const mid = pts[pts.length >> 1], box = [mid[0] - need / 2, mid[1] - fs * 1.4, mid[0] + need / 2, mid[1] + fs * 1.4];
        if (box[2] < 20 || box[0] > W - 20 || box[1] < 60 || box[3] > H - 30) continue;
        if (boxes.some(b => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) continue;
        boxes.push(box);
        let d = `M${pts[0][0].toFixed(1)},${(pts[0][1] + bob).toFixed(1)}`;
        for (let i = 1; i < pts.length - 1; i++) { const mx = (pts[i][0] + pts[i + 1][0]) / 2, my = (pts[i][1] + pts[i + 1][1]) / 2 + bob; d += `Q${pts[i][0].toFixed(1)},${(pts[i][1] + bob).toFixed(1)} ${mx.toFixed(1)},${my.toFixed(1)}`; }
        d += `L${pts[pts.length - 1][0].toFixed(1)},${(pts[pts.length - 1][1] + bob).toFixed(1)}`;
        const key = 's' + w.global, s = pool.find(p => p.key === key) || pool.find(p => !p.key && !used.has(p)) || pool.find(p => !used.has(p)); if (!s) break;
        used.add(s); s.key = key;
        if (s.label !== w.text) { s.tp.textContent = w.text; s.label = w.text; }
        const aimed = w.cls === 'aimed', kin = w.cls === 'kin';
        s.path.setAttribute('d', d);
        s.band.setAttribute('stroke', aimed ? 'rgba(46,26,10,.9)' : 'rgba(14,12,11,.8)'); s.band.setAttribute('stroke-width', (fs * 1.75).toFixed(1));
        s.rim.setAttribute('stroke', aimed ? 'rgba(255,206,138,.95)' : kin ? 'rgba(255,206,138,.6)' : 'rgba(236,226,208,.38)'); s.rim.setAttribute('stroke-width', (fs * 1.75 + (aimed ? 3.2 : 2)).toFixed(1));
        s.text.setAttribute('font-size', fs.toFixed(1)); s.text.setAttribute('dy', (fs * 0.34).toFixed(1));
        s.text.setAttribute('fill', aimed ? '#ffd9a3' : kin ? '#f6c98b' : '#f1e8d9'); s.text.setAttribute('stroke', 'rgba(10,8,7,.85)'); s.text.setAttribute('stroke-width', (fs * 0.16).toFixed(1));
        // a short stem from the sign to the cluster: it is planted on the shape, not pasted on the screen
        const anchor = hull.reduce((b, p) => (Math.abs(p[0] - mid[0]) < Math.abs(b[0] - mid[0]) ? p : b), hull[0]);
        s.stem.setAttribute('x1', mid[0].toFixed(1)); s.stem.setAttribute('y1', (mid[1] + bob + (lower ? -fs * 0.9 : fs * 0.9)).toFixed(1)); s.stem.setAttribute('x2', anchor[0].toFixed(1)); s.stem.setAttribute('y2', anchor[1].toFixed(1));
        s.stem.setAttribute('stroke', aimed ? 'rgba(255,206,138,.8)' : 'rgba(236,226,208,.35)');
        s.g.style.opacity = aimed ? 1 : kin ? 0.95 : 0.86;
      }
      for (const s of pool) if (!used.has(s) && s.key) { s.key = null; s.g.style.opacity = 0; }
    },
    clear() { for (const s of pool) { s.key = null; s.g.style.opacity = 0; } },
  };
}
