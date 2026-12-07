// Fast pure-Node unit tests for hexmap pure modules (credits.js, colour.js, facets.js).
//   node test/unit.mjs [HEXMAP_DATA]
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { parseLinkedText, buildCreditModel, cleanNamesNote } from '../credits.js';
import { simulate, setPalette } from '../colour.js';
import { rangeText, parseNumber } from '../facets.js';

let passed = 0;
function test(name, fn) {
  fn();
  console.log(`ok   ${name}`);
  passed++;
}

const hrefsOf = s => parseLinkedText(s).filter(p => p.href).map(p => [p.label, p.href]);

test('parseLinkedText hot-links HuggingFace datasets, models, DOIs, arXiv, bioRxiv, SMR, and URLs', () => {
  const sample = 'From jasperai/monet (arXiv 2605.21272), mwalmsley/gz2, laion/laion-audio-xl-embeddings + laion/laion-audio-xl, maximerivest/openalex-denseon-embeddings with lightonai/DenseOn, ScienceMadeReadable, doi:10.5281/zenodo.1214456, bioRxiv 2023.02.07.527350, https://github.com/enjalot.';
  const links = new Map(hrefsOf(sample));
  assert.equal(links.get('jasperai/monet'), 'https://huggingface.co/datasets/jasperai/monet');
  assert.equal(links.get('arXiv 2605.21272'), 'https://arxiv.org/abs/2605.21272');
  assert.equal(links.get('mwalmsley/gz2'), 'https://huggingface.co/datasets/mwalmsley/gz2');
  assert.equal(links.get('laion/laion-audio-xl-embeddings'), 'https://huggingface.co/datasets/laion/laion-audio-xl-embeddings');
  assert.equal(links.get('laion/laion-audio-xl'), 'https://huggingface.co/datasets/laion/laion-audio-xl');
  assert.equal(links.get('maximerivest/openalex-denseon-embeddings'), 'https://huggingface.co/datasets/maximerivest/openalex-denseon-embeddings');
  assert.equal(links.get('lightonai/DenseOn'), 'https://huggingface.co/lightonai/DenseOn');
  assert.equal(links.get('ScienceMadeReadable'), 'https://sciencemadereadable.com');
  assert.equal(links.get('doi:10.5281/zenodo.1214456'), 'https://doi.org/10.5281/zenodo.1214456');
  assert.equal(links.get('bioRxiv 2023.02.07.527350'), 'https://doi.org/10.1101/2023.02.07.527350');
  assert.equal(links.get('github.com/enjalot'), 'https://github.com/enjalot');
});

test('parseLinkedText does not double-link slugs already inside a full URL', () => {
  const parts = parseLinkedText('See https://huggingface.co/datasets/jasperai/monet for details.');
  const links = parts.filter(p => p.href);
  assert.equal(links.length, 1);
  assert.equal(links[0].href, 'https://huggingface.co/datasets/jasperai/monet');
});

test('buildCreditModel consolidates OpenAlex Live monthly collections, credits SMR, and notes Nov+ embeddings', () => {
  const months = Array.from({ length: 11 }, (_, i) => ({
    id: i + 1,
    key: `2026-${String(i + 1).padStart(2, '0')}`,
    name: `OpenAlex 2026-${String(i + 1).padStart(2, '0')}`,
    n: 300000,
    kind: 'near',
    licence: 'CC0 (OpenAlex data)',
    credit: 'OpenAlex API & maximerivest/openalex-denseon-embeddings',
  }));
  const B = {
    collections: [
      { id: 0, key: 'openalex_base', name: 'OpenAlex <= 2025 base', n: 122048642, kind: 'base', licence: 'CC0 (OpenAlex data)', home: 'https://openalex.org/' },
      ...months,
    ],
    info: { collections: {} },
    manifest: {
      names_note: 'Base <=2025 regions keep DeepSeek V4 Flash names; 2026 emerging clusters named from OpenAlex topics.',
      baked: { work_locate: 'baked/work_locate/index.json', ids: { links: [{ label: 'SMR', url: 'https://sciencemadereadable.com/?work=W{id}' }] } },
      design: { names: { file: 'baked/design/names.json' } },
    },
  };
  const model = buildCreditModel(B, { hasTimeline: true, hasSearch: true });
  assert.equal(model.entries.length, 2, 'only OpenAlex consolidated entry + ScienceMadeReadable');
  assert.ok(!model.entries.some(e => /2026-01|2026-05/.test(e.name)), 'does not list individual months');
  assert.match(model.entries[0].name, /November 2026/);
  assert.match(model.entries[0].description, /through October 2026/);
  assert.match(model.entries[0].description, /November 2026 onward/);
  assert.match(model.entries[0].description, /ScienceMadeReadable/);
  assert.ok(model.entries[0].links.some(l => l.href === 'https://huggingface.co/datasets/maximerivest/openalex-denseon-embeddings'));
  assert.ok(model.entries[0].links.some(l => l.href === 'https://huggingface.co/lightonai/DenseOn'));
  assert.ok(model.entries.some(e => /ScienceMadeReadable/.test(e.name) && e.links.some(l => l.href === 'https://ask.sciencemadereadable.com')));
  assert.match(model.namesNote, /refined with an LLM/);
});

test('cleanNamesNote strips internal pipeline path and name_old jargon', () => {
  const raw = 'Names from the pictures (2026-12-03, pipeline/hexmap/visionnames.py): regions by Claude. The earlier automatic names are kept as name_old.';
  const clean = cleanNamesNote(raw);
  assert.ok(!clean.includes('visionnames.py'));
  assert.ok(!clean.includes('name_old'));
  assert.match(clean, /Names from the pictures: regions by Claude\./);
});

test('colour.js simulate("grey") works without ReferenceError', () => {
  const g = simulate([220, 110, 40], 'grey');
  assert.equal(g.length, 3);
  assert.ok(Math.abs(g[0] - g[1]) < 1e-6 && Math.abs(g[1] - g[2]) < 1e-6);
  assert.ok(g[0] > 100 && g[0] < 200);
  const pal = setPalette({ ordered: false, groups: [{ label: 'A', n: 10 }, { label: 'B', n: 20 }] }, 'dark', ['#04070b']);
  assert.equal(pal.hex.length, 2);
});

test('facets.js rangeText and parseNumber handle arbitrary labels', () => {
  const f = { label: 'Duration', lo: i => (i === 0 ? -Infinity : i * 10), hi: i => (i === 2 ? Infinity : (i + 1) * 10) };
  assert.equal(rangeText(f, 0, 2), 'any duration');
  assert.equal(rangeText(f, 0, 0), 'up to 9');
  assert.equal(rangeText(f, 2, 2), '20 and later');
  assert.equal(parseNumber('Published 1894 (London)'), 1894);
  assert.equal(parseNumber('no year here'), null);
});

// If real bundles exist on disk, verify every single map's credits produce expected HF links!
const DATA = process.argv[2] || '/data2/hunt-lab/hexmap';
const realBundles = [
  ['monet104-plus8', ['https://huggingface.co/datasets/jasperai/monet', 'https://huggingface.co/datasets/mwalmsley/gz2']],
  ['bl1m', ['https://www.flickr.com/photos/britishlibrary/']],
  ['openalex125m', ['https://huggingface.co/datasets/maximerivest/openalex-denseon-embeddings', 'https://huggingface.co/lightonai/DenseOn', 'https://sciencemadereadable.com']],
  ['live/openalex/bundles/2026-11', ['https://huggingface.co/datasets/maximerivest/openalex-denseon-embeddings', 'https://huggingface.co/lightonai/DenseOn', 'https://sciencemadereadable.com']],
  ['treeoflife233m', ['https://huggingface.co/datasets/imageomics/TreeOfLife-200M-Embeddings', 'https://huggingface.co/imageomics/bioclip-2']],
  ['audioxl365m', ['https://huggingface.co/datasets/laion/laion-audio-xl-embeddings', 'https://huggingface.co/datasets/laion/laion-audio-xl']],
  ['relaion514m', ['https://huggingface.co/datasets/andropar/relaion2b-natural-embeddings']],
  ['fineweb2b-plus-openalex', ['https://huggingface.co/datasets/Qdrant/FineWeb-10B', 'https://huggingface.co/datasets/HuggingFaceFW/fineweb', 'https://huggingface.co/Alibaba-NLP/gte-multilingual-base']],
];

for (const [rel, wantUrls] of realBundles) {
  let p = join(DATA, rel, 'manifest.json');
  if (!existsSync(p) && rel.endsWith('2026-11')) p = join(DATA, rel + '.pre-tier2', 'manifest.json');
  if (!existsSync(p)) continue;
  test(`real manifest credits: ${rel}`, () => {
    const manifest = JSON.parse(readFileSync(p, 'utf8'));
    const B = { collections: manifest.collections || [], info: manifest.baked?.info || null, manifest };
    const model = buildCreditModel(B, { hasTimeline: !!manifest.design?.timeline, hasSearch: !!manifest.baked?.work_locate });
    const allUrls = new Set();
    for (const e of model.entries) {
      for (const l of e.links || []) allUrls.add(l.href);
      for (const field of [e.description, e.licence, e.credit]) {
        for (const [, href] of hrefsOf(field || '')) allUrls.add(href);
      }
    }
    for (const u of wantUrls) assert.ok(allUrls.has(u), `${rel}: missing hotlink ${u} (got: ${[...allUrls].join(', ')})`);
    if (rel.includes('2026-11')) {
      assert.ok(model.entries.length <= 3, `OpenAlex Live should consolidate months, got ${model.entries.length} entries`);
    }
    if (rel === 'fineweb2b-plus-openalex') {
      const fw2 = model.entries.find(e => /Seg 2/.test(e.name));
      assert.ok(fw2 && !/data\/00\.\.09/.test(fw2.description), 'fineweb2 description does not say data/00..09');
    }
  });
}

console.log(`all ${passed} unit tests passed`);
