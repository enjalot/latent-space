// How every headless harness in this repository finds Playwright. Nothing is installed in the repository.
//   PLAYWRIGHT=<folder holding node_modules/playwright-core>     the one setting (PLAYWRIGHT_DIR is read too);
//                                                                 NODE_PATH=<.../node_modules> also works
//   PLAYWRIGHT_BROWSERS_PATH=<folder>                            browsers (default ~/.cache/ms-playwright); the newest
//                                                                 chromium_headless_shell-* in it is used
// Install once anywhere outside the repository:  npm i --prefix <folder> playwright-core && npx --prefix <folder> playwright install chromium-headless-shell
//   const pw = require('../../tools/playwright.cjs');            (from .mjs: import pw from '../../tools/playwright.cjs')
//   const browser = await pw.launch();                           headless shell, software GL (SwiftShader), no sandbox
//   pw.chromium, pw.headlessShell()                              for anything else
const { createRequire } = require('node:module');
const { readdirSync } = require('node:fs');
const path = require('node:path'), os = require('node:os');

let core;
function load() {
  if (core) return core;
  const dir = process.env.PLAYWRIGHT || process.env.PLAYWRIGHT_DIR;
  try {
    core = (dir ? createRequire(path.join(path.resolve(dir), 'noop.js')) : require)('playwright-core');
  } catch (e) {
    throw new Error(`playwright-core not found${dir ? ` under ${dir}` : ''}: set PLAYWRIGHT=<folder holding node_modules/playwright-core> (tools/playwright.cjs)`);
  }
  return core;
}

function headlessShell() {
  const cache = process.env.PLAYWRIGHT_BROWSERS_PATH || path.join(os.homedir(), '.cache/ms-playwright');
  const dir = readdirSync(cache).filter(d => d.startsWith('chromium_headless_shell')).sort().pop();
  if (!dir) throw new Error(`no chromium_headless_shell-* in ${cache}`);
  return path.join(cache, dir, 'chrome-headless-shell-linux64/chrome-headless-shell');
}

const SOFTWARE_GL = ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'];

module.exports = {
  get chromium() { return load().chromium; },
  headlessShell,
  SOFTWARE_GL,
  launch: (opts = {}) => load().chromium.launch({ executablePath: headlessShell(), args: SOFTWARE_GL, ...opts }),
};
