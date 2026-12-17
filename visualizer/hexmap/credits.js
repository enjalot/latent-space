/** credits: source attribution, dataset hot-linking, and collection info formatting for hexmap bundles.
 *  Pure helpers (parseLinkedText, buildCreditModel) run in Node as well as the browser. */

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const SMR_HOME = 'https://sciencemadereadable.com';
const SMR_ASK = 'https://ask.sciencemadereadable.com';
const OA_HOME = 'https://openalex.org';
const OA_LIC_URL = 'https://docs.openalex.org/additional-help/faq#how-is-openalex-licensed';

/** Known HuggingFace datasets, models, and project names to hot-link inline whenever mentioned in copy. */
const NAMED_LINKS = [
  // HuggingFace datasets (longer slugs first so prefixes never shadow longer names)
  ['maximerivest/openalex-denseon-embeddings', 'https://huggingface.co/datasets/maximerivest/openalex-denseon-embeddings'],
  ['imageomics/TreeOfLife-200M-Embeddings', 'https://huggingface.co/datasets/imageomics/TreeOfLife-200M-Embeddings'],
  ['TreeOfLife-200M-Embeddings', 'https://huggingface.co/datasets/imageomics/TreeOfLife-200M-Embeddings'],
  ['laion/laion-audio-xl-embeddings', 'https://huggingface.co/datasets/laion/laion-audio-xl-embeddings'],
  ['laion/laion-audio-xl', 'https://huggingface.co/datasets/laion/laion-audio-xl'],
  ['andropar/relaion2b-natural-embeddings', 'https://huggingface.co/datasets/andropar/relaion2b-natural-embeddings'],
  ['Qdrant/FineWeb-10B', 'https://huggingface.co/datasets/Qdrant/FineWeb-10B'],
  ['Qdrant FineWeb-10B', 'https://huggingface.co/datasets/Qdrant/FineWeb-10B'],
  ['HuggingFaceFW/fineweb', 'https://huggingface.co/datasets/HuggingFaceFW/fineweb'],
  ['HuggingFaceFW FineWeb', 'https://huggingface.co/datasets/HuggingFaceFW/fineweb'],
  ['jasperai/monet', 'https://huggingface.co/datasets/jasperai/monet'],
  ['mwalmsley/gz2', 'https://huggingface.co/datasets/mwalmsley/gz2'],
  ['biglam/historical-newspaper-photographs', 'https://huggingface.co/datasets/biglam/historical-newspaper-photographs'],
  ['biglam/press-cuttings', 'https://huggingface.co/buckets/biglam/press-cuttings'],
  // HuggingFace models
  ['Alibaba-NLP/gte-multilingual-base', 'https://huggingface.co/Alibaba-NLP/gte-multilingual-base'],
  ['lightonai/DenseOn', 'https://huggingface.co/lightonai/DenseOn'],
  ['BioCLIP 2', 'https://huggingface.co/imageomics/bioclip-2'],
  ['google/embeddinggemma-2', 'https://huggingface.co/google/embeddinggemma-2'],
  // Projects
  ['ScienceMadeReadable', SMR_HOME],
];

/** The Hugging Face repository each collection's pictures or vectors were read from, when its record (home, credit,
 *  licence) does not already link one. `mirror: true` marks a community copy of data whose home is elsewhere. */
export const HF_SOURCES = {
  bl: [{ repo: 'biglam/british-library-book-images' }],
  rxrx3: [{ repo: 'recursionpharma/rxrx3-core' }],
  gz2: [{ repo: 'mwalmsley/gz2' }],
  nct_crc: [{ repo: 'DykeF/NCTCRCHE100K', mirror: true }],
  nih_cxr: [{ repo: 'BahaaEldin0/NIH-Chest-Xray-14', mirror: true }],
  monet: [{ repo: 'jasperai/monet' }],
  treeoflife: [{ repo: 'imageomics/TreeOfLife-200M-Embeddings' }],
  relaion: [{ repo: 'andropar/relaion2b-natural-embeddings' }],
  audioxl: [{ repo: 'laion/laion-audio-xl-embeddings' }, { repo: 'laion/laion-audio-xl' }],
  newspapers: [{ repo: 'biglam/historical-newspaper-photographs' }],
};

const escRe = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const NAMED_MAP = new Map(NAMED_LINKS);
const LINK_RE = new RegExp([
  '(https?:\\/\\/[^\\s<>"\'()]+)',
  '(doi:10\\.\\d{4,9}\\/[^\\s,;)"\']+)',
  '(arXiv[:\\s]\\d{4}\\.\\d{4,5}(?:v\\d+)?)',
  '(bioRxiv\\s+\\d{4}\\.\\d{2}\\.\\d{2}\\.\\d+)',
  ...NAMED_LINKS.map(([k]) => `(?<![\\w/-])${escRe(k)}(?![\\w/-])`),
].join('|'), 'g');

const shortHost = u => String(u).replace(/^https?:\/\//i, '').replace(/\/$/, '');
const fmtMonth = ym => {
  const m = /^(\d{4})-(\d\d)$/.exec(String(ym || ''));
  return m ? `${MONTHS[+m[2] - 1]} ${m[1]}` : String(ym || '');
};

/** Split plain text into alternating plain strings and { label, href } link tokens. */
export function parseLinkedText(text) {
  const s = String(text || '');
  if (!s) return [];
  const out = [];
  let at = 0;
  LINK_RE.lastIndex = 0;
  for (const m of s.matchAll(LINK_RE)) {
    const idx = m.index;
    let tok = m[0];
    let trail = '';
    if (m[1]) {
      const trimmed = tok.replace(/[.,;:!?]+$/, '');
      trail = tok.slice(trimmed.length);
      tok = trimmed;
    }
    if (idx > at) out.push({ text: s.slice(at, idx) });
    let href = null;
    if (m[1]) href = tok;
    else if (m[2]) href = 'https://doi.org/' + tok.slice(4);
    else if (m[3]) href = 'https://arxiv.org/abs/' + tok.replace(/^arXiv[:\s]+/i, '');
    else if (m[4]) href = 'https://doi.org/10.1101/' + tok.replace(/^bioRxiv\s+/i, '');
    else href = NAMED_MAP.get(tok) || null;
    if (href) out.push({ label: m[1] ? shortHost(tok) : tok, href });
    else out.push({ text: tok });
    if (trail) out.push({ text: trail });
    at = idx + m[0].length;
  }
  if (at < s.length) out.push({ text: s.slice(at) });
  return out;
}

/** Build a DocumentFragment with safe, hot-linked <a> elements from plain text. */
export function linkify(text, doc = document) {
  const frag = doc.createDocumentFragment();
  for (const part of parseLinkedText(text)) {
    if (part.href) {
      const a = doc.createElement('a');
      a.href = part.href;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      a.textContent = part.label;
      frag.append(a);
    } else {
      frag.append(doc.createTextNode(part.text));
    }
  }
  return frag;
}

/** Clean up internal pipeline details (file paths, internal column names) in naming notes for public UI display. */
export function cleanNamesNote(note, hasDesignNames = false) {
  if (!note) return '';
  let s = String(note)
    .replace(/\(\d{4}-\d{2}-\d{2},\s*pipeline\/[^)]+\)/g, '')
    .replace(/\s*The earlier automatic names are kept as name_old\.?/gi, '')
    .replace(/\s{2,}/g, ' ')
    .replace(/\s+([.,;:])/g, '$1')
    .trim();
  if (hasDesignNames && /2026 emerging clusters named from OpenAlex topics/i.test(s)) {
    s = s.replace(/2026 emerging clusters named from OpenAlex topics\.?/i, '2026 emerging regions named from OpenAlex topics and refined with an LLM.');
  }
  return s;
}

const isMonthColl = c => /^\d{4}-\d\d$/.test(c?.key || '');

/** Normalize a single collection's display metadata (merges manifest.collections with baked.info.collections). */
export function collectionMeta(B, c) {
  const ic = B.info?.collections?.[c.key] || {};
  const m = { ...ic };
  for (const k of ['name', 'description', 'home', 'licence', 'licence_url', 'credit', 'commercial_ok']) {
    if (c[k] !== undefined && c[k] !== null && c[k] !== '') m[k] = c[k];
  }
  // fineweb2 in baked.info accidentally carried fineweb1's data/00..09 description; prefer accurate segment copy
  if (c.key === 'fineweb2' && /data\/00\.\.09/.test(m.description || '')) {
    m.description = 'Additional English web documents from Qdrant/FineWeb-10B (data/10..19), embedded with Alibaba-NLP/gte-multilingual-base (768d).';
  }
  return m;
}

/** Build the structured list of credit entries for a bundle (pure data, easy to test). */
export function buildCreditModel(B, { hasTimeline = false, hasSearch = false } = {}) {
  const entries = [];
  const colls = B.collections || [];
  const monthly = colls.filter(isMonthColl);
  const nonMonthly = colls.filter(c => !isMonthColl(c));
  const isOpenAlexLive = monthly.length > 0 && nonMonthly.some(c => /openalex/i.test(c.key || c.name || ''));

  if (isOpenAlexLive) {
    const base = nonMonthly.find(c => /openalex/i.test(c.key || c.name || '')) || nonMonthly[0];
    const bm = collectionMeta(B, base);
    const sortedM = monthly.slice().sort((a, b) => a.key.localeCompare(b.key));
    const latestKey = sortedM[sortedM.length - 1]?.key;
    const latestLabel = fmtMonth(latestKey);
    const hasNovOnwards = sortedM.some(c => c.key >= '2026-11');
    const embedNote = hasNovOnwards
      ? 'Embeddings through October 2026 come from maximerivest/openalex-denseon-embeddings (Maxime Rivest / ScienceMadeReadable); from November 2026 onward, new works are fetched from the OpenAlex API and embedded locally with lightonai/DenseOn.'
      : 'Embeddings come from maximerivest/openalex-denseon-embeddings (Maxime Rivest / ScienceMadeReadable), built with lightonai/DenseOn.';
    entries.push({
      name: `OpenAlex scholarly works (through ${latestLabel})`,
      description: `Searchable scholarly works from OpenAlex, updated monthly (${sortedM.length} monthly releases added to the pre-2026 base). ${embedNote}`,
      licence: bm.licence || 'CC0 (OpenAlex data)',
      licenceUrl: bm.licence_url || OA_LIC_URL,
      credit: 'OpenAlex · Maxime Rivest / ScienceMadeReadable (maximerivest/openalex-denseon-embeddings) · lightonai/DenseOn',
      links: [
        { label: 'openalex.org', href: OA_HOME },
        { label: 'maximerivest/openalex-denseon-embeddings (Hugging Face)', href: 'https://huggingface.co/datasets/maximerivest/openalex-denseon-embeddings' },
        { label: 'lightonai/DenseOn (Hugging Face)', href: 'https://huggingface.co/lightonai/DenseOn' },
      ],
    });
    for (const c of nonMonthly) {
      if (c === base) continue;
      entries.push(entryFromCollection(B, c));
    }
  } else if (hasTimeline && monthly.length > 1) {
    for (const c of nonMonthly) entries.push(entryFromCollection(B, c));
    const sortedM = monthly.slice().sort((a, b) => a.key.localeCompare(b.key));
    const sample = collectionMeta(B, sortedM[sortedM.length - 1]);
    entries.push({
      name: `Monthly updates (${fmtMonth(sortedM[0].key)} – ${fmtMonth(sortedM[sortedM.length - 1].key)})`,
      description: `${sortedM.length} monthly update collections.`,
      licence: sample.licence || '',
      licenceUrl: sample.licence_url || '',
      credit: sample.credit || '',
      links: sample.home ? [{ label: shortHost(sample.home), href: sample.home }] : [],
    });
  } else {
    for (const c of colls) entries.push(entryFromCollection(B, c));
  }

  // Search & external service credits (manifest.search_credits, plus automatic SMR credit when search/SMR links exist)
  const searchCredits = B.manifest?.search_credits || [];
  const hasSmrCredit = searchCredits.some(s => /sciencemadereadable/i.test(`${s.name || ''} ${s.home || ''}`));
  const hasSmrLink = (B.manifest?.baked?.ids?.links || []).some(l => /sciencemadereadable/i.test(l.url || ''));
  for (const s of searchCredits) {
    const links = [s.home, s.api].filter(Boolean).map(u => ({ label: shortHost(u), href: u }));
    entries.push({
      name: s.name,
      description: s.description || '',
      licence: s.licence || '',
      licenceUrl: s.licence_url || '',
      credit: s.credit || '',
      links,
    });
  }
  if (!hasSmrCredit && (hasSearch || hasSmrLink || isOpenAlexLive)) {
    const smrHome = B.manifest?.search?.smr_home || SMR_HOME;
    const smrAsk = B.manifest?.search?.smr_ask || SMR_ASK;
    entries.push({
      name: 'ScienceMadeReadable (Ask Science)',
      description: 'Semantic and keyword paper search, similar-paper lookup, plain-language paper views, and field maps over OpenAlex + lightonai/DenseOn.',
      credit: 'Built and operated by Maxime Rivest (ScienceMadeReadable).',
      links: [
        { label: shortHost(smrHome), href: smrHome },
        { label: shortHost(smrAsk), href: smrAsk },
      ],
    });
  }

  const namesNote = cleanNamesNote(B.manifest?.names_note || B.manifest?.naming_note || '', !!B.manifest?.design?.names);
  const contact = B.manifest?.credits_contact || 'Contact: https://github.com/enjalot';
  return { entries, namesNote, contact };
}

function entryFromCollection(B, c) {
  const m = collectionMeta(B, c);
  const links = [];
  const addLink = (href, label) => {
    if (!href || links.some(l => l.href === href)) return;
    links.push({ label: label || shortHost(href), href });
  };
  if (m.home) addLink(m.home, /huggingface\.co\/datasets\//i.test(m.home) ? `${m.home.replace(/^https?:\/\/huggingface\.co\/datasets\//i, '').replace(/\/$/, '')} (Hugging Face)` : shortHost(m.home));
  // Ensure OpenAlex static bundles also surface the Hugging Face embeddings link directly
  if (/maximerivest\/openalex-denseon-embeddings/.test(`${m.description || ''} ${m.credit || ''}`)) {
    addLink('https://huggingface.co/datasets/maximerivest/openalex-denseon-embeddings', 'maximerivest/openalex-denseon-embeddings (Hugging Face)');
  }
  if (m.licence_url && m.licence_url !== m.home && /huggingface\.co\/datasets\//i.test(m.licence_url)) {
    addLink(m.licence_url, `${m.licence_url.replace(/^https?:\/\/huggingface\.co\/datasets\//i, '').replace(/\/$/, '')} (Hugging Face)`);
  }
  for (const h of HF_SOURCES[c.key] || []) addLink(`https://huggingface.co/datasets/${h.repo}`, `${h.repo} (Hugging Face${h.mirror ? ' copy' : ''})`);
  return {
    name: m.name || c.name || c.key,
    description: m.description || '',
    licence: m.licence || '',
    licenceUrl: m.licence_url || '',
    commercialOk: m.commercial_ok,
    credit: m.credit || '',
    links,
  };
}

/** Render one collection's details (for both the collection info popover and credits). */
export function renderEntryNodes(entry, doc = document) {
  const out = [];
  const addDiv = (frag, cls) => {
    const d = doc.createElement('div');
    if (cls) d.className = cls;
    d.append(frag);
    out.push(d);
  };
  if (entry.description) addDiv(linkify(entry.description, doc));
  if (entry.licence) {
    const f = doc.createDocumentFragment();
    f.append(doc.createTextNode('License: '));
    f.append(linkify(entry.licence, doc));
    if (entry.commercialOk === false) f.append(doc.createTextNode(' · non-commercial use only'));
    if (entry.licenceUrl && !entry.links?.some(l => l.href === entry.licenceUrl)) {
      f.append(doc.createTextNode(' ('));
      const a = doc.createElement('a');
      a.href = entry.licenceUrl;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      a.textContent = 'terms';
      f.append(a, doc.createTextNode(')'));
    }
    addDiv(f);
  }
  if (entry.credit) addDiv(linkify(entry.credit, doc));
  if (entry.links?.length) {
    const d = doc.createElement('div');
    d.className = 'cr-links';
    entry.links.forEach((lk, i) => {
      if (i) d.append(doc.createTextNode(' · '));
      const a = doc.createElement('a');
      a.href = lk.href;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      a.textContent = lk.label;
      d.append(a);
    });
    out.push(d);
  }
  if (!out.length) addDiv(doc.createTextNode('No details for this collection.'));
  return out;
}

/** Render a single collection's inline "about" box (used by the i button on each collection row). */
export function aboutNodesForCollection(B, c, doc = document) {
  return renderEntryNodes(entryFromCollection(B, c), doc);
}

/** Populate the #credits container with all sources, dataset links, region naming note, and contact. */
export function renderCredits(box, B, opts = {}, doc = document) {
  box.replaceChildren();
  const { entries, namesNote, contact } = buildCreditModel(B, opts);
  for (const entry of entries) {
    const sec = doc.createElement('div');
    sec.className = 'cr-item';
    const b = doc.createElement('b');
    b.textContent = entry.name;
    sec.append(b);
    for (const node of renderEntryNodes(entry, doc)) sec.append(node);
    box.append(sec);
  }
  if (namesNote) {
    const sec = doc.createElement('div');
    sec.className = 'cr-item';
    const b = doc.createElement('b');
    b.textContent = 'Region naming';
    sec.append(b);
    const d = doc.createElement('div');
    d.append(linkify(namesNote, doc));
    sec.append(d);
    box.append(sec);
  }
  if (contact) {
    const sec = doc.createElement('div');
    sec.className = 'cr-item cr-contact';
    sec.append(linkify(contact, doc));
    box.append(sec);
  }
}
