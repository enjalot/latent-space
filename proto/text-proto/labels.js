/** labels: what is written OUTSIDE the clusters, and at which distance. Replaces the picture prototype's signposts.
 *  Three distance levels, measured in a cluster's own radius so big and small clusters behave alike:
 *    far    only the region labels: the 139 / 143 containers of the hierarchy, one large label over each group of clusters
 *    mid    a cluster's short name on a small camera-facing sign (or, with medallions, its icon alone)
 *    near   the option under test (settings: "outside a cluster"):
 *             sign       the camera-facing sign, growing as you approach
 *             band       the name wrapped around the shell on a dark belt
 *             medallion  an icon on a disc with the name over it
 *             face       the name written large on the shell's biggest flat faces
 *  Camera-facing labels never overlap: every few frames the nearest ones claim their place on screen first (declutter).
 *  All text goes through textlayer.js. Does not own the names (world.js) or what "aimed" means (main.js). */
import * as THREE from 'three';
import { createTextLayer, declutter, INK, HOT } from './textlayer.js';

const MID = 15, NEAR = 5.5;             // in cluster radii: signs appear inside MID, the near treatment inside NEAR
export const OUTSIDE = { sign: 'camera-facing sign', band: 'band of text around the shell', medallion: 'icon medallion plus name', face: 'name large on the biggest face' };

export function createLabels({ world, items, state, assets }) {
  const object = new THREE.Group(), mode = OUTSIDE[state.outside] ? state.outside : 'sign';
  const near = createTextLayer(assets, { depthTest: true, glyphs: 32768, strings: 4096 });         // text that lies on the shells: bands, names on faces
  const signs = createTextLayer(assets, { depthTest: false, glyphs: 32768, strings: 2048 });      // camera-facing signs and medallions: never half-hidden; the declutter leaves out what is behind a shell
  const far = createTextLayer(assets, { depthTest: false, glyphs: 8192, strings: 256 });        // region labels are drawn over everything: they name what is behind them too
  far.object.traverse(o => { if (o.isMesh) o.renderOrder += 20; });
  object.add(near.object, signs.object, far.object);
  const labels = [], byItem = items.map(() => ({ labels: [], solid: [] }));
  const made = { sign: 0, band: 0, bandFallback: 0, medallion: 0, face: 0, faceFallback: 0, region: 0 };

  items.forEach((it, i) => {
    const c = it.cluster, r = it.reach, name = c.label || '—', rec = byItem[i];
    let topY = it.position[1] + r;
    if (it.vox) { let my = 0; for (let k = 1; k < it.vox.cells.length; k += 4) my = Math.max(my, it.vox.cells[k]); topY = it.position[1] + ((my + 1) / it.vox.g * 2 - 1) * it.size; }
    const at = [it.position[0], topY + r * 0.08, it.position[2]], P = new THREE.Vector3(...at);
    const sign = (range, lift = 0, sub = '') => { const h = signs.addSign({ text: name, sub, at, size: r * 0.2, px: [11, 24], maxWidth: 12, maxLines: 2, lift });
      const L = { handle: h, layer: signs, at: P, range, priority: 2, item: i, weight: 1 - 0.2 * (it.glow || 0) }; labels.push(L); rec.labels.push(L); made.sign++; return L; };
    if (mode === 'band') {
      sign([NEAR * 1.05 * r, MID * r]);                   // the belt itself is built only while you are near (see update)
    } else if (mode === 'face') {
      const h = near.addFaceName({ item: it, text: name, fade: [NEAR * 2 * r, NEAR * 2.4 * r] });
      if (h) { rec.solid.push(h); made.face++; sign([NEAR * 2.1 * r, MID * r]); } else { made.faceFallback++; sign([0, MID * r]); }
    } else if (mode === 'medallion') {
      const ih = signs.addIcon({ key: c.iconKey ?? c.index, at, size: r * 0.4, px: [22, 48], medallion: true, color: HOT });
      if (!ih) { made.noIcon = (made.noIcon || 0) + 1; sign([0, MID * r], 0, state.terms ? c.terms || '' : ''); return; }                 // no icon was picked for it: its name alone
      const icon = { handle: ih, layer: signs, at: P, range: [0, MID * 1.5 * r], priority: 2, item: i }; labels.push(icon); rec.labels.push(icon); made.medallion++;
      const L = sign([0, NEAR * 1.6 * r], 3.3); L.priority = 3; L.after = icon;         // the name stands on the medallion (an icon em is twice a name em)
    } else if (state.terms && c.terms) { sign([0, NEAR * 1.3 * r], 0, c.terms); sign([NEAR * 1.3 * r, MID * r]); }      // key terms only on the signs nearest you: two lines everywhere would crowd the mid distance
    else sign([0, MID * r]);
  });

  // region labels: one per container of the hierarchy, over the middle of its clusters
  const regions = [];
  if (state.regions) for (const g of world.containers || []) {
    const mem = items.filter(it => it.cluster.container === g.id); if (!mem.length) continue;
    const mid = new THREE.Vector3(); let w = 0; for (const it of mem) { mid.x += it.position[0] * it.count; mid.y += it.position[1] * it.count; mid.z += it.position[2] * it.count; w += it.count; } mid.divideScalar(w);
    let R = 0; for (const it of mem) R = Math.max(R, Math.hypot(it.position[0] - mid.x, it.position[1] - mid.y, it.position[2] - mid.z) + it.reach);
    const h = far.addSign({ text: g.label || '—', at: mid.toArray(), size: R * 0.15, px: [14, 21], maxWidth: 15, maxLines: 2, plate: false, halo: 0.055, weight: 0.02, upper: true, tracking: 0.05 });
    const L = { handle: h, layer: far, at: mid, range: [R * 3, Infinity], priority: 0, region: g.id, R }; labels.push(L); regions.push(L); made.region++;
  }

  let hot = -1, tick = 0, shown = 0, visible = true, wasInside = false;
  // belts: only for the clusters you are near (inside 1.3 x the distance at which a belt shows, at most 40). The set is
  // looked at twice a second; when it changes the belt layer is emptied and rebuilt (a few milliseconds), so leaving frees them.
  let beltKey = '', beltTick = 0; const cl = new THREE.Vector3(), hiddenItems = new Set();
  function belts(camera) {
    object.updateWorldMatrix(true, false); object.worldToLocal(cl.copy(camera.position)); const list = [];
    items.forEach((it, i) => { const d = Math.hypot(it.position[0] - cl.x, it.position[1] - cl.y, it.position[2] - cl.z); if (d < NEAR * 1.3 * it.reach && !hiddenItems.has(i)) list.push([d, i]); });
    list.sort((a, b) => a[0] - b[0]); const ids = list.slice(0, 40).map(x => x[1]).sort((a, b) => a - b), key = ids.join(','); if (key === beltKey) return;
    beltKey = key; near.clear(); made.band = 0;
    for (const i of ids) { const it = items[i]; if (near.addBand({ item: it, text: it.cluster.label || '—', fade: [NEAR * it.reach, NEAR * 1.25 * it.reach] })) made.band++; }
  }
  const setPriority = (i, p) => { if (i < 0) return; for (const L of byItem[i].labels) { L.priority = L.after ? p + 1 : p; signs.tint(L.handle, p < 2 ? HOT : INK); } };
  return {
    object, mode, made, regions, labels, get shown() { return shown; }, get stats() { const s = { glyphs: 0, strings: 0, bytes: 0, draws: 0, made }; for (const l of [near, signs, far]) { const a = l.stats; s.glyphs += a.glyphs; s.strings += a.strings; s.bytes += a.bytes; s.draws += a.draws; } return s; },
    /** the aimed cluster's sign wins its place over its neighbours and warms */
    setHot(i) { if (i === hot) return; setPriority(hot, 2); hot = i; setPriority(hot, 1); tick = 0; },
    /** a cluster that is being entered loses its outside text with its shell */
    setHidden(i, v) { for (const L of byItem[i].labels) L.off = v; for (const h of byItem[i].solid) near.show(h, !v); if (v) hiddenItems.add(i); else hiddenItems.delete(i); beltKey = ''; beltTick = 0; tick = 0; },
    setVisible(v) { visible = v; object.visible = v; },
    /** inside: you are in a cluster; only the name of what you aim at through its wall is shown */
    update(dt, camera, root, inside = false) {
      if (!visible) return;
      const H = innerHeight, pxPerUnit = H / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2));
      if (mode === 'band' && beltTick-- <= 0) { beltTick = 30; belts(camera); }
      if (inside !== wasInside) { wasInside = inside; tick = 0; if (inside) for (const L of labels) L.layer.show(L.handle, false); }
      if (tick-- <= 0) { tick = 5; shown = declutter(inside ? labels.filter(L => hot >= 0 && L.item === hot) : labels, { camera, root: object, width: innerWidth, height: H, pxPerUnit, occluders: items }); }
      near.update(camera, H); signs.update(camera, H); far.update(camera, H);
    },
    dispose() { near.dispose(); signs.dispose(); far.dispose(); },
  };
}
