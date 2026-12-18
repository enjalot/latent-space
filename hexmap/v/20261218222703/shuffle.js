import { SQ3, hexX, hexY } from './bundle.js'
import { createGridTiles } from './grid-tiles.js'

const $ = (id) => document.getElementById(id)
const supported = new Set(['monet104-plus8', 'treeoflife233m', 'relaion514m', 'bl1m', 'newspapers1m'])
const smooth = (u) => {
  const t = Math.min(1, Math.max(0, u))
  return t * t * (3 - 2 * t)
}
const same = (a, b) => b && a.cx === b.cx && a.cy === b.cy && a.k === b.k
const interpolate = (a, b, t) => {
  const k = a.k * (b.k / a.k) ** t
  const f = Math.abs(a.k - b.k) < 1e-7 ? t : (((k - a.k) / (b.k - a.k)) * b.k) / k
  return { cx: a.cx + (b.cx - a.cx) * f, cy: a.cy + (b.cy - a.cy) * f, k }
}

// Source identity is independent of which atlas blocks happen to be resident.
// The assignment never changes the hex coordinates in B.cells.
function indexLayout(B, manifest, raw) {
  const { gridW: w, gridH: h } = manifest,
    n = w * h
  if (raw.byteLength !== 20 * n || manifest.id !== B.name || !n) throw Error('Grid and bundle disagree')
  const qr = new Int16Array(raw, 0, 2 * n),
    meta = new Uint16Array(raw, 4 * n, 2 * n)
  const refs = new Uint32Array(raw, 8 * n, n),
    colors = new Uint8Array(raw, 12 * n, 4 * n)
  const ids = new Uint32Array(raw, 16 * n, n),
    reverse = new Int32Array(B.cells.n).fill(-1)
  const regionNames = new Map(),
    familyNames = new Map()
  const regions = new Map(),
    families = new Map(),
    bounds = [0, 0, SQ3 * w, SQ3 * h]
  for (const cl of B.clusters) {
    if (!families.has(cl.family)) families.set(cl.family, [Infinity, Infinity, -Infinity, -Infinity])
    regions.set(cl.id, [Infinity, Infinity, -Infinity, -Infinity])
  }
  for (let i = 0; i < n; i++) {
    const id = ids[i],
      box = regions.get(meta[2 * i])
    if (id >= reverse.length || reverse[id] !== -1 || !box) throw Error('Invalid grid cell')
    reverse[id] = i
    const x = i % w,
      y = Math.floor(i / w)
    const flag = colors[i * 4 + 3]
    if (flag & 1) regionNames.set(meta[2 * i], [(x + 0.5) * SQ3, (y + 0.5) * SQ3])
    if (flag & 2) familyNames.set(B.byId.get(meta[2 * i]).family, [(x + 0.5) * SQ3, (y + 0.5) * SQ3])
    if (x < box[0]) box[0] = x
    if (y < box[1]) box[1] = y
    if (x + 1 > box[2]) box[2] = x + 1
    if (y + 1 > box[3]) box[3] = y + 1
  }
  for (const [cid, box] of regions) {
    if (!Number.isFinite(box[0])) continue
    const f = families.get(B.byId.get(cid).family)
    for (let j = 0; j < 4; j++) {
      box[j] *= SQ3
      f[j] = j < 2 ? Math.min(f[j], box[j]) : Math.max(f[j], box[j])
    }
  }
  function at(x, y) {
    const col = Math.floor(x / SQ3),
      row = Math.floor(y / SQ3)
    if (!Number.isFinite(col + row) || col < 0 || col >= w || row < 0 || row >= h) return -1
    const i = row * w + col,
      id = ids[i],
      C = B.cells
    if (!C.have[id]) {
      const q = qr[i * 2],
        r = qr[i * 2 + 1]
      C.q[id] = q
      C.r[id] = r
      C.x[id] = hexX(q, r)
      C.y[id] = hexY(r)
      C.cluster[id] = meta[i * 2]
      C.count[id] = meta[i * 2 + 1]
      C.have[id] = 1
    }
    return id
  }
  function point(id) {
    const i = reverse[id]
    return i >= 0 ? [((i % w) + 0.5) * SQ3, (Math.floor(i / w) + 0.5) * SQ3] : null
  }
  function nearest(x, y) {
    let best = Infinity,
      slot = 0
    for (let i = 0; i < n; i++) {
      const dx = hexX(qr[2 * i], qr[2 * i + 1]) - x,
        dy = hexY(qr[2 * i + 1]) - y
      const d = dx * dx + dy * dy
      if (d < best) {
        best = d
        slot = i
        if (d < 1e-6) break
      }
    }
    return point(ids[slot])
  }
  function label(l) {
    if (l.kind === 'cluster') return regionNames.get(l.id)
    if (l.kind === 'family') return familyNames.get(l.id)
    return null
  }
  function visible(v, visit) {
    const x0 = Math.max(0, Math.floor(v.x0 / SQ3)),
      x1 = Math.min(w, Math.ceil(v.x1 / SQ3))
    const y0 = Math.max(0, Math.floor(v.y0 / SQ3)),
      y1 = Math.min(h, Math.ceil(v.y1 / SQ3))
    for (let y = y0; y < y1; y++)
      for (let x = x0; x < x1; x++) {
        visit((x + 0.5) * SQ3, (y + 0.5) * SQ3, meta[2 * (y * w + x) + 1])
      }
  }
  return { manifest, bounds, qr, refs, colors, regions, families, at, point, nearest, label, visible }
}

export function createShuffle({ root, R, cam, view, prepare, repaint, changed, toast, fitBox, hexHome, phone }) {
  let B, layout, tiles, op, motion, hexPose, entry, previousHome
  let active = false,
    hi = null // the highlights to draw (main.js litPicture), or null
  const toggle = $('snap-toggle'),
    hex = $('snap-hex'),
    grid = $('snap-grid')
  const home = () => fitBox(layout.bounds, 1.04)
  const center = (c = cam) => {
    const { dx, dy } = view()
    return [c.cx + dx / c.k, c.cy + dy / c.k]
  }
  const pose = ([x, y], k) => {
    const { dx, dy } = view()
    return { cx: x - dx / k, cy: y - dy / k, k }
  }
  function sync() {
    document.body.classList.toggle('snap-grid', active)
    toggle.textContent = active ? 'Hexes ⇄' : 'Grid ⇄'
    toggle.title = active ? 'Return to the hex map' : 'Switch to the ShuffleSnap grid'
    toggle.disabled = grid.disabled = hex.disabled = !!op
    toggle.setAttribute('aria-busy', String(!!op))
    for (const btn of [grid, hex]) {
      btn.classList.toggle('on', (btn === grid) === active)
      btn.setAttribute('aria-pressed', (btn === grid) === active)
    }
    $('snap-note').textContent =
      op && !layout
        ? 'Loading cell positions…'
        : active
          ? layout.manifest.nCells.toLocaleString('en-US') +
            ' cells with photos. Select a square to inspect its pictures. Filters, collections and colors light the squares; set outlines and region previews show in the hex view.'
          : 'ShuffleSnap arranges one photo per available cell in a continuous grid.'
    // filters, collections and colors stay live in the grid (main.js draws their highlights there); region previews are hex only
    $('g-previews').inert = active
  }
  function reset(bundle) {
    if (B === bundle) return
    op?.abort()
    motion?.done()
    tiles?.dispose()
    layout = tiles = op = motion = entry = hexPose = previousHome = null
    active = false
    B = bundle
    toggle.hidden = $('g-layout').hidden = !supported.has(B.name)
    $('snap-full').hidden = B.name !== 'monet104-plus8'
    sync()
  }
  async function load(signal) {
    const r0 = typeof root === 'function' ? root(B) : root
    const base = r0 + 'shufflesnap/tiled/' + B.name + '/'
    const get = async (file) => {
      const res = await fetch(base + file, { signal })
      if (!res.ok) throw Error('Grid inaccessible: ' + file)
      return res
    }
    const [manifest, raw] = await Promise.all([
      get('manifest.json').then((r) => r.json()),
      get('layout-v2.bin.gz').then((r) =>
        new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer(),
      ),
    ])
    signal.throwIfAborted()
    const data = indexLayout(B, manifest, raw)
    const renderer = createGridTiles(R, B, data, base, repaint, phone)
    try {
      await renderer.prime(signal)
      signal.throwIfAborted()
      layout = data
      tiles = renderer
    } catch (error) {
      renderer.dispose()
      throw error
    }
  }
  function enter(h) {
    if (h && [+h.gx, +h.gy, +h.tp].every(Number.isFinite) && +h.tp > 0) {
      const k = Math.max(home().k * 0.6, Math.min(+h.tp / SQ3, 256 / SQ3))
      const { gridW, gridH } = layout.manifest
      return pose([Math.max(0, Math.min(gridW, +h.gx)) * SQ3, Math.max(0, Math.min(gridH, +h.gy)) * SQ3], k)
    }
    if (cam.k <= hexHome().k * 1.6) return home()
    return pose(layout.nearest(...center()), cam.k)
  }
  function leave() {
    if (same(cam, entry)) return hexPose
    if (cam.k <= home().k * 1.05) return hexHome()
    const id = layout.at(...center())
    if (id < 0) return hexHome()
    return pose([B.cells.x[id], B.cells.y[id]], cam.k)
  }
  function finish(target, end) {
    active = target
    Object.assign(cam, end)
    if (!active) tiles.cancel()
    else previousHome = home()
    motion?.done()
    motion = op = null
    sync()
    changed()
  }
  async function change(target, h, destination) {
    if (!B || !supported.has(B.name) || op || active === target) return
    prepare()
    const task = (op = new AbortController())
    sync()
    const timer = setTimeout(() => task.abort(), 45000)
    try {
      if (!layout) await load(task.signal)
      task.signal.throwIfAborted()
      prepare()
      if (target) {
        hexPose = { ...cam }
        entry = destination || enter(h)
      }
      const end = destination || (target ? entry : leave())
      if (h) entry = null
      if (h || matchMedia('(prefers-reduced-motion: reduce)').matches) {
        finish(target, end)
        return
      }
      const a = target ? { ...cam } : end,
        b = target ? end : { ...cam }
      const deep = Math.max(a.k, b.k) > 1.6
      return new Promise((done) => {
        motion = { a, b, from: deep ? hexHome() : a, to: deep ? home() : b, deep, target, end, start: null, done }
        repaint()
      })
    } catch (error) {
      if (op !== task) return
      op = null
      sync()
      console.warn('ShuffleSnap', error)
      toast('Could not open the grid. Please try again.')
    } finally {
      clearTimeout(timer)
    }
  }
  // Part of the atlas frame loop. At high zoom, pull back using the normal
  // photo renderer before moving millions of points, then dive to the same cell.
  function step(now) {
    const m = motion
    if (!m) return
    m.start ??= now
    const u = (now - m.start) / (m.deep ? 1550 : 960)
    if (u >= 1) {
      finish(m.target, m.end)
      return
    }
    const phase = m.target ? u : 1 - u
    const pad = m.deep ? 0.3 : 0
    const progress = (phase - pad) / (1 - 2 * pad)
    const a = m.deep ? interpolate(m.a, m.from, smooth(phase / pad)) : m.a
    const b = m.deep ? interpolate(m.b, m.to, smooth((1 - phase) / pad)) : m.b
    active = phase >= 0.5
    Object.assign(cam, active ? b : a)
    m.t = smooth(progress)
    m.alpha = smooth(Math.min(progress, 1 - progress) * 7)
    repaint()
  }
  function drawMotion(W, H) {
    if (!motion) return
    const { from, to, t, alpha } = motion
    if (alpha > 0) tiles.morph(from, to, t, alpha, W, H, hi)
    repaint()
  }
  function write(p) {
    if (!active || motion) return
    const [x, y] = center()
    p.set('layout', 'grid')
    p.set('gx', (x / SQ3).toFixed(3))
    p.set('gy', (y / SQ3).toFixed(3))
    p.set('tp', (cam.k * SQ3).toFixed(4))
    // Keep the original hex view meaningful to readers of older URLs.
    p.set('x', hexPose.cx.toFixed(3))
    p.set('y', hexPose.cy.toFixed(3))
    p.set('z', Math.log2(hexPose.k).toFixed(3))
  }
  toggle.onclick = () => change(!active)
  hex.onclick = () => change(false)
  grid.onclick = () => change(true)
  return {
    get active() {
      return active
    },
    get moving() {
      return !!motion
    },
    get opaque() {
      return motion?.alpha === 1
    },
    get bounds() {
      return layout.bounds
    },
    home,
    reset,
    write,
    step,
    drawMotion,
    change,
    open: (h) => change(true, h),
    label: (l) => layout.label(l),
    visible: (v, fn) => layout.visible(v, fn),
    centerCell: () => layout.at(...center()),
    at: (x, y) => layout.at(x, y),
    point: (id) => layout.point(id),
    region: (cl) => layout.regions.get(cl.id),
    family: (f) => layout.families.get(f.id),
    draw: (v, W, H, now) => tiles.draw(v, W, H, now, hi),
    setHighlights(h) {
      hi = h
    },
    get layoutReady() {
      return !!tiles
    },
    pending: () => tiles?.pending() || 0,
    stats: () => tiles?.stats(),
    resize() {
      if (!active || motion) return
      if (same(cam, previousHome)) Object.assign(cam, home())
      previousHome = home()
      changed()
    },
  }
}
