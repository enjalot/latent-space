// Run with Node and playwright-core on Studio against the published review copy.
const { chromium } = require('playwright-core')
const assert = require('node:assert/strict')
const base = 'https://hexmap.lab.enjalot.org'
const atlas = base + '/hunt-lab/hexmap-next/'

async function checkAtlas(browser, map) {
  const mobile = map === 'treeoflife'
  const p = await browser.newPage(
    mobile
      ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }
      : { viewport: { width: 1350, height: 850 } },
  )
  try {
    const errors = []
    p.on('pageerror', (e) => errors.push(e.message))
    p.setDefaultTimeout(45000)
    await p.goto(atlas + '#map=' + map + '&layout=grid&gx=601.5&gy=510.5&tp=96')
    await p.waitForSelector('.snap-grid #snap-toggle:enabled')
    await p.waitForFunction(() => hexmap.shuffle.stats()?.tiles > 1 && hexmap.idle())
    await p.evaluate(() => {
      window.originalMap = document.querySelector('#map')
      window.originalCamera = hexmap.cam
      window.gl = originalMap.getContext('webgl2')
      window.originalBook = document.getElementById('book')
    })
    async function checkFrame() {
      const info = await p.evaluate(() => {
        const r = originalMap.getBoundingClientRect()
        return {
          same:
            originalMap === document.querySelector('#map') &&
            originalCamera === hexmap.cam &&
            gl === originalMap.getContext('webgl2') &&
            originalBook === document.getElementById('book'),
          full:
            r.x === 0 &&
            r.y === 0 &&
            r.width === innerWidth &&
            r.height === innerHeight &&
            gl.drawingBufferWidth === originalMap.width &&
            gl.drawingBufferHeight === originalMap.height,
          gl: gl.getError(),
          foreign: document.querySelectorAll('iframe,#snap-flight').length,
          error: document.body.scrollWidth > innerWidth,
        }
      })
      assert.deepEqual(info, { same: true, full: true, gl: 0, foreign: 0, error: false })
    }
    await checkFrame()
    const center = async () =>
      p.evaluate(() => [
        innerWidth / 2 + (hexmap.state.panel && innerWidth > 760 ? 160 : 0),
        innerHeight / 2 + (innerWidth > 760 ? 26 : 24),
      ])
    const point = await center()
    const pos = () => p.evaluate(([x, y]) => hexmap.toMap(x, y).map((v) => +(v / Math.sqrt(3)).toFixed(3)), point)
    assert.deepEqual(await pos(), [601.5, 510.5])
    const hit = await p.evaluate(([x, y]) => {
      const id = hexmap.shuffle.at(...hexmap.toMap(x, y)),
        c = hexmap.B.cells
      return { id, x: c.x[id], y: c.y[id] }
    }, point)
    assert.ok(hit.id >= 0)
    if (mobile) await p.touchscreen.tap(...point)
    else await p.mouse.click(...point)
    await p.waitForSelector('#book.open')
    assert.equal(await p.evaluate(() => hexmap.bookCell), hit.id)
    await p.keyboard.press('Escape')
    await p.waitForSelector('#book.open', { state: 'hidden' })
    await p.click('#snap-toggle')
    await p.waitForSelector('body:not(.snap-grid) #snap-toggle:enabled')
    await checkFrame()
    const c = await p.evaluate(([x, y]) => hexmap.toMap(x, y), point)
    assert.ok(Math.hypot(c[0] - hit.x, c[1] - hit.y) < 0.01)
    await p.click('#snap-toggle')
    await p.waitForSelector('.snap-grid #snap-toggle:enabled')
    await checkFrame()
    assert.deepEqual(await pos(), [601.5, 510.5])
    await p.mouse.move(...point)
    await p.mouse.wheel(0, -110)
    await p.waitForTimeout(400)
    assert.deepEqual(await pos(), [601.5, 510.5])
    assert.ok(p.url().includes('gx=601.500&gy=510.500'))
    if (!mobile) await p.click('#panel-btn')
    await p.setViewportSize(mobile ? { width: 844, height: 390 } : { width: 1131, height: 771 })
    await p.waitForTimeout(430)
    await checkFrame()
    await p.click('#home')
    await p.waitForTimeout(850)
    await checkFrame()
    await p.waitForFunction(() => hexmap.idle())
    assert.deepEqual(errors, [])
    console.log(map, hit.id, 'same canvas, book, camera, zoom, hash and resize passed')
  } finally {
    await p.close()
  }
}

async function checkStandalone(p) {
  await p.goto(base + '/shufflesnap/#map=monet104m')
  await p.waitForFunction(() => window.shufflesnap?.stats().pinned)
  const result = await p.evaluate(async () => {
    const a = shufflesnap,
      s = a.state
    const x = s.centerX + 320,
      y = s.centerY - 100
    const world = () => [s.cx + (x - s.centerX) / s.tilePx, s.cy + (y - s.centerY) / s.tilePx]
    const [wx, wy] = world(),
      start = s.tilePx
    const frames = []
    document
      .querySelector('canvas')
      .dispatchEvent(new WheelEvent('wheel', { clientX: x, clientY: y, deltaY: -500, cancelable: true }))
    for (let i = 0; i < 20; i++) {
      await new Promise(requestAnimationFrame)
      const [xx, yy] = world()
      frames.push(Math.hypot(xx - wx, yy - wy) * s.tilePx)
    }
    return { start, end: s.tilePx, maxError: Math.max(...frames) }
  })
  console.log('cursor lock', result)
  assert.ok(result.start < 0.1 && result.end > 0.15 && result.maxError < 0.01)
  await p.goto(base + '/shufflesnap/#map=monet104m&cx=4992&cy=4992&tp=128')
  await p.waitForFunction(() => shufflesnap.state.tilePx === 128)
  await p.evaluate(() => shufflesnap.selectCell(4992, 4992))
  await p.waitForFunction(() => shufflesnap.stats().hasInfo)
  await p.click('#panel-btn')
  await p.click('[data-map="relaion514m"]')
  await p.waitForSelector('.snap-grid #snap-toggle:enabled')
  assert.match(p.url(), /map=relaion/)
}

;(async () => {
  const browser = await chromium.launch({ channel: 'chrome', args: ['--use-angle=metal', '--enable-gpu'] })
  try {
    for (const map of ['monet104', 'treeoflife', 'relaion']) await checkAtlas(browser, map)
    const p = await browser.newPage({ reducedMotion: 'reduce' })
    await p.route('**/layout-v2.bin.gz', (r) => r.fulfill({ status: 503, body: '' }), { times: 1 })
    await p.goto(atlas + '#map=monet104')
    await p.click('#snap-toggle')
    await p.waitForSelector('#toast.show')
    assert.equal(await p.locator('iframe').count(), 0)
    await p.click('#snap-toggle')
    await p.waitForSelector('.snap-grid #snap-toggle:enabled')
    await p.close()
    const full = await browser.newPage({ viewport: { width: 1350, height: 820 } })
    await checkStandalone(full)
    console.log('PASS')
  } finally {
    await browser.close()
  }
})().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
