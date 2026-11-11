/** Container rendering studies. Each study: { title, blurb, track, variants: { name: (ctx) => Promise<{objects, update?, atlas, note?}> } }. */
import * as THREE from 'three';
import { createContainers, createSprites, createMotes, createImpostors } from '../shared/containers.js';
import { atlas, replicate, tileOf } from './lab.js';

const plain = it => ({ ...it, axes: undefined, basis: undefined });
const mosaic = (variant, shape = 'cube', look = 'mosaic', extra = {}) => async ctx => {
  const a = await atlas(ctx.track, variant, ctx.format, ctx.stage.renderer);
  const c = createContainers({ items: ctx.items, atlas: a, shape, look, tileOf, ...extra });
  return { objects: [c.object], atlas: a, containers: c, update: t => { c.uniforms.uTime.value = t; } };
};

export const STUDIES = {
  'cube-mosaic': {
    title: 'Cube faces as mosaics', track: 'cube',
    blurb: 'Every block is 12 triangles and one 256 px tile in a shared atlas. The tile holds n×n sampled thumbnails, so n trades how many images you see against how big each one is, at the same bytes. Far away, mipmaps melt the mosaic into the block’s average colour.',
    variants: {
      'n=2 · same on all faces': mosaic('same-random-n2'), 'n=4 · same on all faces': mosaic('same-random-n4'),
      'n=8 · same on all faces': mosaic('same-random-n8'), 'n=16 · same on all faces': mosaic('same-random-n16'),
      'n=4 · six different samples': mosaic('faces-random-n4'), 'n=4 · each face shows its side': mosaic('faces-nearest-n4'),
      'budget 2048² · n=4 at 32 px': mosaic('same-density-n4-b128'), 'budget 2048² · six faces, n=4 at 16 px': mosaic('faces-nearest-n4-b64'),
      'budget 2048² · six faces, n=2 at 32 px': mosaic('faces-nearest-n2-b64'),
    },
  },
  'cube-glass': {
    title: 'Glass block with floating thumbnails', track: 'cube',
    blurb: 'A translucent shell with a fresnel rim, and real billboards inside: two triangles each, all blocks in one draw. Honest depth and parallax, but it costs overdraw and the pictures are small.',
    variants: Object.fromEntries([['8 billboards per block', 8], ['20 billboards per block', 20]].map(([name, per]) => [name, async ctx => {
      const a = await atlas(ctx.track, 'same-density-n4', ctx.format, ctx.stage.renderer);
      const shell = createContainers({ items: ctx.items, atlas: a, shape: 'cube', look: 'membrane', tileOf });
      shell.uniforms.uShellAlpha.value = 0.1; shell.uniforms.uShellMosaic.value = 0.12; shell.uniforms.uRimColor.value.set(0.5, 0.68, 1.0);
      const sprites = createSprites({ items: ctx.items, atlas: a, perItem: per, size: per > 10 ? 0.24 : 0.32, tileOf });
      const motes = createMotes({ items: ctx.items, min: 4, max: 40, round: 0 });
      shell.object.renderOrder = 2;
      return { objects: [sprites.object, motes.object, shell.object], atlas: a, containers: shell, update: t => { sprites.uniforms.uTime.value = t; motes.uniforms.uTime.value = t; } };
    }])),
  },
  'cube-interior': {
    title: 'Interior mapping (the fake-room window)', track: 'cube',
    blurb: 'Still 12 triangles and the same atlas tile, but the fragment shader traces a ray into the box: back walls papered with the mosaic, and three depth planes of floating thumbnails. It parallaxes as you fly past, so the block reads as a room full of pictures. No extra geometry, no extra texture.',
    variants: { 'one tile per block': mosaic('same-density-n4', 'cube', 'interior'), 'six tiles (walls differ)': mosaic('faces-nearest-n4', 'cube', 'interior'),
      'budget 2048² tile': mosaic('same-density-n4-b128', 'cube', 'interior') },
  },
  'cluster-shapes': {
    title: 'Cluster shapes', track: 'cluster',
    blurb: 'One geometry family: a box blended toward a sphere, sized by the cube root of the cluster’s image count. The same atlas wraps it cubemap-style or triplanar; an impostor disc is the cheapest; the cell (membrane, motes, mosaic nucleus) fits the body-interior story best.',
    variants: {
      'sphere · cubemap mosaic': async ctx => mosaic('same-density-n4', 'sphere')({ ...ctx, items: ctx.items.map(plain) }),
      'sphere · six-face mosaic': async ctx => mosaic('faces-nearest-n4', 'sphere')({ ...ctx, items: ctx.items.map(plain) }),
      'sphere · triplanar': async ctx => { const r = await mosaic('same-density-n4', 'sphere', 'triplanar')({ ...ctx, items: ctx.items.map(plain) }); r.containers.uniforms.uTriScale.value = 0.9; return r; },
      'ellipsoid · cubemap mosaic': mosaic('same-density-n4', 'sphere'),
      'rounded cube': async ctx => mosaic('faces-nearest-n4', 'rounded')({ ...ctx, items: ctx.items.map(plain) }),
      'low-poly blob': async ctx => mosaic('same-density-n4', 'blob')({ ...ctx, items: ctx.items.map(plain) }),
      'impostor disc': async ctx => { const a = await atlas(ctx.track, 'same-density-n4', ctx.format, ctx.stage.renderer); const im = createImpostors({ items: ctx.items, atlas: a, tileOf }); return { objects: [im.object], atlas: a }; },
      'cell · membrane, motes, nucleus': async ctx => {
        const a = await atlas(ctx.track, 'same-density-n4', ctx.format, ctx.stage.renderer);
        const items = ctx.items.map(plain);
        const nucleus = createContainers({ items: items.map(it => ({ ...it, size: it.size * 0.56 })), atlas: a, shape: 'sphere', tileOf });
        nucleus.uniforms.uRim.value = 0.2;
        const shell = createContainers({ items, atlas: a, shape: 'sphere', look: 'membrane', tileOf });
        shell.uniforms.uShellAlpha.value = 0.05; shell.uniforms.uShellMosaic.value = 0; shell.uniforms.uRimColor.value.set(1.0, 0.55, 0.42); shell.object.renderOrder = 2;
        const motes = createMotes({ items, min: 5, max: 70, spread: 0.92 });
        return { objects: [nucleus.object, motes.object, shell.object], atlas: a, containers: shell, update: t => { motes.uniforms.uTime.value = t; } };
      },
    },
  },
  'lod': {
    title: 'Level of detail and density cues', track: 'cube',
    blurb: 'Drag the slider to travel from far to touching. Far: a flat tint, sized and rimmed by how much is inside. Mid: the mosaic at low mips. Near: sharp thumbnails. Closest: the shell dithers open on warm inner walls and floating thumbnails, an invitation to enter. Rim glow and mote count grow with log(count).',
    variants: Object.fromEntries(['cube', 'cluster'].map(track => [track === 'cube' ? 'grid blocks' : 'cluster cells', async ctx0 => {
      const ctx = { ...ctx0, track, items: ctx0.itemsFor ? await ctx0.itemsFor(track) : ctx0.items };
      const a = await atlas(track, track === 'cube' ? 'faces-nearest-n4' : 'same-density-n4', ctx.format, ctx.stage.renderer);
      const shape = track === 'cube' ? 'cube' : 'sphere', items = ctx.items.map(plain);
      const shell = createContainers({ items, atlas: a, shape, tileOf });
      const wall = createContainers({ items, atlas: a, shape, tileOf, side: THREE.BackSide });
      wall.uniforms.uInside.value = 1; wall.uniforms.uRim.value = 0;
      const sprites = createSprites({ items, atlas: a, perItem: 10, size: 0.2, spread: track === 'cube' ? 0.7 : 0.5, tileOf });
      const motes = createMotes({ items, min: 3, max: 40, spread: 0.6, round: track === 'cube' ? 0 : 1 });
      shell.uniforms.uNearFade.value = 13; shell.uniforms.uRim.value = 0.9;
      return { objects: [wall.object, sprites.object, motes.object, shell.object], atlas: a, containers: shell, lodTrack: track, update: t => { sprites.uniforms.uTime.value = t; motes.uniforms.uTime.value = t; } };
    }])),
  },
};
