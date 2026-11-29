/** hunt: the tiny two-level hot/cold test. One target image; the ember (wand tip) and a one-word cue say how
 *  warm you are — toward the target's block while outside, toward its leaf once inside that block, and "not in
 *  here" (with the wall toward the target glowing) inside any other block. Aiming at a block or a leaf probes it.
 *  Owns the hunt state and its HUD elements; reads the world, never moves the camera. */
import * as THREE from 'three';
import { fetchThumb } from './world.js';

const WORDS = ['cold', 'cool', 'warm', 'hot', 'burning'];
const level = (d, steps) => { let i = 4; for (const s of steps) { if (d < s) return i; i--; } return 0; };

export function createHunt({ world, targets, ui, onChange }) {
  let active = false, index = 0, target = null, t0 = 0, found = false, url = null, lastWord = '';
  const tally = { blocks: 0, leaves: 0 };
  const centre = new THREE.Vector3(), v = new THREE.Vector3();
  function start(i = index) {
    if (!targets.length) { ui.toast('no hunt targets for this world'); return; }
    index = ((i % targets.length) + targets.length) % targets.length; target = targets[index]; target.blockRef = world.blocks[target.block];
    active = true; found = false; t0 = performance.now(); tally.blocks = 0; tally.leaves = 0; lastWord = '';
    ui.root.classList.add('on'); ui.root.classList.remove('found'); ui.done.hidden = true;
    ui.img.removeAttribute('src');
    fetchThumb(world, target).then(blob => { if (url) URL.revokeObjectURL(url); url = URL.createObjectURL(blob); ui.img.src = url; },
      err => { ui.toast('target image unavailable'); console.warn('hunt target thumbnail', err.message); });
    ui.note.textContent = `find this image · ${index + 1} of ${targets.length}`;
    onChange?.();
  }
  function stop() { active = false; target = null; ui.root.classList.remove('on', 'found'); onChange?.(); }
  function show(heat, facing, word) {
    ui.ember.style.setProperty('--heat', heat.toFixed(3));
    ui.ember.style.setProperty('--hue', facing > 0.45 ? '34' : facing < -0.25 ? '215' : '48');
    ui.ember.style.setProperty('--sat', facing > 0.45 ? '100%' : facing < -0.25 ? '70%' : '18%');
    ui.ember.style.setProperty('--beat', `${(1.6 - 1.25 * heat).toFixed(2)}s`);
    if (word !== lastWord) { ui.word.textContent = word; lastWord = word; ui.ember.classList.remove('flare'); void ui.ember.offsetWidth; ui.ember.classList.add('flare'); }
  }
  const api = {
    get active() { return active && !found; }, get target() { return target; }, get index() { return index; }, tally,
    start, stop, next() { start(index + 1); },
    /** Outside: camera position/direction in world metres (root-local). */
    cueOutside(pos, dir) {
      if (!api.active) return;
      world.centre(target.blockRef, centre); v.copy(centre).sub(pos);
      const d = v.length() / world.cell, facing = v.normalize().dot(dir);
      const lv = level(d, [1.3, 2.4, 3.8, 5.8]);
      show(Math.min(1, Math.max(0.04, 1 - (d - 0.8) / 7.5)), facing, WORDS[lv]);
    },
    /** Inside a block: camera position/direction in the room's interior units. */
    cueInside(room, pos, dir) {
      if (!api.active) return;
      for (const p of room.portals) p.uniforms.uWarm.value = 0;
      if (room.block.id !== target.block) {
        const away = world.cellsApart(room.block, target.blockRef);
        let best = null, score = 0;
        for (const p of room.portals) { const s = (target.blockRef.ijk[p.axis] - room.block.ijk[p.axis]) * p.dir; if (s > score) { score = s; best = p; } }
        if (best) best.uniforms.uWarm.value = 1;
        show(0.06, -1, `not in here · ${away} block${away === 1 ? '' : 's'} away`);
        return;
      }
      room.leafPosition(target.leaf, centre); v.copy(centre).sub(pos);
      const cells = v.length() / room.cellSize, facing = v.normalize().dot(dir), g = Math.max(4, room.g);
      const lv = level(cells, [Math.max(1.6, g * 0.12), Math.max(2.6, g * 0.25), Math.max(3.8, g * 0.45), Math.max(5, g * 0.7)]);
      show(Math.min(1, Math.max(0.08, 1 - (cells - 0.8) / (g * 0.9))), facing, WORDS[lv]);
    },
    /** What aiming at a block says about it (coarse on purpose: the hot zone is the block and everything touching it). */
    probeBlock(b) { if (!api.active) return ''; const d = world.cellsApart(b, target.blockRef); return WORDS[d <= 1 ? 3 : d <= 2 ? 2 : d <= 4 ? 1 : 0]; },
    probeLeaf(room, l) {
      if (!api.active || room.block.id !== target.block) return '';
      const d = room.leafCells(l, target.leaf); return WORDS[d <= 1 ? 3 : d <= 2 ? 2 : d <= Math.max(3, room.g / 2) ? 1 : 0];
    },
    entered() { if (api.active) tally.blocks++; }, opened() { if (api.active) tally.leaves++; },
    /** Did the player pick the target? */
    pick(row) {
      if (!api.active) return false;
      if (row !== target.row) return false;
      found = true; const s = Math.round((performance.now() - t0) / 1000);
      ui.root.classList.add('found');
      ui.note.textContent = `found in ${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} · ${tally.blocks} block${tally.blocks === 1 ? '' : 's'} entered · ${tally.leaves} lea${tally.leaves === 1 ? 'f' : 'ves'} opened`;
      ui.word.textContent = 'found'; ui.ember.style.setProperty('--heat', '1'); ui.done.hidden = false;
      onChange?.();
      return true;
    },
    tick() {
      if (!api.active) return;
      const s = Math.floor((performance.now() - t0) / 1000); ui.timer.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
    },
  };
  return api;
}
