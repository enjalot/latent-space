"""Fast On-the-Fly Markdown H1/Snippet Cleaner & 12-Sector Web Domain Classifier for Atlantic-CC.

Designed for zero-disk-write streaming inside `build_a1_hexmap.py` and `build_1b_hexmap.py`:
  - `clean_h1_and_snippet(h1, snippet, url, domain)`: >= 150,000 rows/s in Python
  - `classify_domain(domain)`: cached O(1) lookup across 15,000+ registered domains + TLD/pattern rules
  - `build_domain_sector_lookup(domains)`: fast pre-built mapping for vectorized Parquet facet accumulation
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import unquote

DOMAIN_REGISTRY_PATH = Path("/data/atlantic-cc/assets_v1/domain_registry.json")

SECTOR_VOCAB = [
    "Academic & Science",
    "Software & Developer",
    "Medicine & Health",
    "Government, Law & Civic",
    "Encyclopedias & Reference",
    "News & Journalism",
    "Forums, Q&A & Communities",
    "Blogs & Personal Publishing",
    "Commerce, Products & Reviews",
    "Arts, Culture, Entertainment & Sports",
    "Education & Tutorials",
    "Directories, Portals & Syndicated",
]
SECTOR_TO_ID = {s: i for i, s in enumerate(SECTOR_VOCAB)}

_REGISTRY_DOMAINS: dict[str, tuple[int, str]] = {}  # domain -> (sector_id, brand_label)
_REGISTRY_LOADED = False


def _ensure_registry(path: Path = DOMAIN_REGISTRY_PATH) -> None:
    global _REGISTRY_LOADED, _REGISTRY_DOMAINS
    if _REGISTRY_LOADED:
        return
    if path.exists():
        data = json.loads(path.read_text())
        raw = data.get("domains", {})
        for dom, val in raw.items():
            if isinstance(val, (list, tuple)) and len(val) >= 2:
                sec, brand = val[0], val[1]
            elif isinstance(val, dict):
                sec, brand = val.get("sector", ""), val.get("brand_label", dom)
            else:
                continue
            sid = SECTOR_TO_ID.get(sec, -1)
            if sid >= 0:
                _REGISTRY_DOMAINS[dom.lower()] = (sid, str(brand)[:24])
    _REGISTRY_LOADED = True


# ---- Programmatic TLD & pattern fallback rules for unseen long-tail domains ----
_EDU_SUFFIXES = (".edu", ".ac.uk", ".ac.jp", ".ac.in", ".ac.kr", ".ac.cn", ".edu.au", ".edu.cn", ".edu.br", ".edu.tw")
_GOV_SUFFIXES = (".gov", ".mil", ".gov.uk", ".gov.au", ".gov.ca", ".gc.ca", ".gob.mx", ".gov.in", ".gouv.fr", ".bund.de", ".europa.eu")


@lru_cache(maxsize=131072)
def classify_domain(domain: str | None) -> tuple[int, str, str]:
    """Return `(sector_idx, sector_label, brand_label)` for any domain (`-1` if unmatched long-tail)."""
    _ensure_registry()
    d = (domain or "").strip().lower()
    if d.startswith("www."):
        d = d[4:]
    if not d:
        return (-1, "Other", "")

    hit = _REGISTRY_DOMAINS.get(d)
    if hit is not None:
        sid, brand = hit
        return (sid, SECTOR_VOCAB[sid], brand)

    # Check parent domain (e.g. sub.en.wikipedia.org -> wikipedia.org)
    parts = d.split(".")
    if len(parts) >= 3:
        for start in range(1, len(parts) - 1):
            par = ".".join(parts[start:])
            hit = _REGISTRY_DOMAINS.get(par)
            if hit is not None:
                sid, brand = hit
                return (sid, SECTOR_VOCAB[sid], brand)

    # TLD & subdomain rules
    if d.endswith(_EDU_SUFFIXES) or ".edu." in d or ".ac." in d:
        return (0, SECTOR_VOCAB[0], parts[-2].title()[:22] if len(parts) >= 2 else d[:22])
    if d.endswith(_GOV_SUFFIXES) or ".gov." in d or ".gob." in d:
        return (3, SECTOR_VOCAB[3], parts[-2].upper()[:22] if len(parts) >= 2 else d[:22])
    if "wikipedia.org" in d or "wikimedia.org" in d or "wiktionary.org" in d:
        return (4, SECTOR_VOCAB[4], "Wikipedia" if "wikipedia" in d else "Wikimedia")
    if d.endswith((".fandom.com", ".wikia.com", ".wikidot.com")):
        return (4, SECTOR_VOCAB[4], parts[0].title()[:22])
    if d.endswith((".github.io", ".readthedocs.io", ".gitlab.io", ".netlify.app", ".vercel.app")) or "stackexchange.com" in d:
        return (1, SECTOR_VOCAB[1], parts[0][:22])
    if d.endswith((".blogspot.com", ".wordpress.com", ".tumblr.com", ".substack.com", ".livejournal.com", ".typepad.com", ".medium.com")) or d.startswith("blog."):
        return (7, SECTOR_VOCAB[7], parts[0].title()[:22])
    if d.startswith(("forum.", "forums.", "community.", "discuss.")) or "phpbb" in d:
        return (6, SECTOR_VOCAB[6], parts[1].title()[:22] if len(parts) >= 2 else d[:22])
    if "arxiv" in d or "scholar" in d or "pubmed" in d or "biorxiv" in d:
        return (0, SECTOR_VOCAB[0], parts[-2].title()[:22])
    if any(k in d for k in ("news", "times", "herald", "tribune", "gazette", "chronicle", "journal", "post.", "daily", "observer", "dispatch", "press")):
        return (5, SECTOR_VOCAB[5], parts[-2].title()[:22] if len(parts) >= 2 else d[:22])
    if any(k in d for k in ("health", "med", "clinic", "hospital", "pharma", "doctor", "nih.gov")):
        return (2, SECTOR_VOCAB[2], parts[-2].title()[:22] if len(parts) >= 2 else d[:22])
    if any(k in d for k in ("shop", "store", "amazon.", "ebay.", "etsy.", "shopify", "deal", "review", "price")):
        return (8, SECTOR_VOCAB[8], parts[-2].title()[:22] if len(parts) >= 2 else d[:22])
    if any(k in d for k in ("edu", "learn", "course", "tutorial", "academy", "school", "study", "quiz")):
        return (10, SECTOR_VOCAB[10], parts[-2].title()[:22] if len(parts) >= 2 else d[:22])
    if any(k in d for k in ("sport", "game", "music", "movie", "film", "anime", "art", "comic", "lyric")):
        return (9, SECTOR_VOCAB[9], parts[-2].title()[:22] if len(parts) >= 2 else d[:22])

    return (-1, "Other", "")


# ---- Precompiled fast regexes for clean_h1_and_snippet ----
_RE_MD_BADGE = re.compile(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)")
_RE_MD_IMG = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_RE_MD_LINK = re.compile(r"\[([^\]]{1,120})\]\([^)]*\)")
_RE_MD_HEAD = re.compile(r"(?:^|\s)#{1,6}\s+")
_RE_MD_INLINE = re.compile(r"[*_`~]{1,3}")
_RE_WS = re.compile(r"\s+")
_RE_DATE = re.compile(
    r"^(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s*)?"
    r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{2,4})?|"
    r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}[./-]\d{1,2}(?:[./-]\d{1,2})?)$",
    re.I,
)
_RE_DATE_ONLY_MONTH = re.compile(
    r"^(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{4}$",
    re.I,
)
_RE_BYLINE_COMMENTS = re.compile(
    r"\b\d{1,2}/\d{1,2}/\d{2,4}\b.*\b(?:comments?|jump to|reply)\b",
    re.I,
)
_RE_SEP_SPLIT = re.compile(r"\s+(?:\||»|::|—|–|-)\s+")
_RE_NUM_PUNCT = re.compile(r"^[\d\s.,:/|+_=-]+$")
_RE_FILED_UNDER = re.compile(r"\*\*(?:filed under|tags?|categories?):?\*\*", re.I)
_RE_COPY_WATERMARK = re.compile(r"©\s*\S+(?:\s*/\s*\S+)?")
_RE_SENT_END = re.compile(r"[.!?](?:\s|$)")

_CHROME_EXACT = frozenset({
    "install", "login", "log in", "sign in", "signin", "sign up", "signup",
    "register", "menu", "home", "homepage", "search", "skip to content",
    "skip navigation", "skip to main content", "cookie", "cookies",
    "cookie policy", "privacy policy", "subscribe", "newsletter",
    "untitled", "loading", "404", "error", "page not found", "not found",
    "filed under", "filed under:", "share", "print", "email", "more",
    "read more", "table of contents", "contents", "navigation", "main menu",
    "welcome", "index", "archive", "archives", "blog", "news", "forum",
    "contact", "contact us", "about", "about us", "faq", "help",
    "top", "back to top", "next", "previous", "prev", "comments",
    "all rights reserved", "advertisement", "sponsored",
})

_CHROME_SUBSTR = (
    "skip to ", "skip navigation", "log in", "sign in", "sign up",
    "jump to last", "cookie policy", "javascript is required",
    "enable cookies", "page not found", "404 error", "access denied",
)

_SLUG_SKIP = frozenset({
    "index", "index.html", "index.php", "default", "article", "articles",
    "news", "post", "posts", "blog", "story", "stories", "page", "pages",
    "view", "detail", "details", "show", "item", "doc", "wiki", "p", "a",
    "en", "us", "uk", "html", "php", "aspx", "jsp", "htm", "archive",
})


def _strip_md(s: str) -> str:
    if "[" in s:
        if "[![" in s:
            s = _RE_MD_BADGE.sub(" ", s)
        if "![" in s:
            s = _RE_MD_IMG.sub(" ", s)
        s = _RE_MD_LINK.sub(r"\1", s)
    if "#" in s:
        s = _RE_MD_HEAD.sub(" ", s)
    if "*" in s or "_" in s or "`" in s or "~" in s:
        s = _RE_MD_INLINE.sub("", s)
    if "\n" in s or "\t" in s or "  " in s or "\r" in s:
        s = _RE_WS.sub(" ", s)
    return s.strip(" |#>-=_~•·:\t\n\r")


def _is_junk_h1(h: str, dom_root: str) -> bool:
    n = len(h)
    if n <= 3:
        return True
    hl = h.lower()
    if hl in _CHROME_EXACT:
        return True
    if dom_root and (hl == dom_root or hl == f"www.{dom_root}"):
        return True
    # Only run numeric/date/byline regexes when length or digits suggest it
    if n <= 60:
        if _RE_NUM_PUNCT.match(h):
            return True
        if any(c.isdigit() for c in h):
            if _RE_DATE.match(h) or _RE_DATE_ONLY_MONTH.match(h) or _RE_BYLINE_COMMENTS.search(h):
                return True
        for sub in _CHROME_SUBSTR:
            if sub in hl:
                return True
    if "|" in h:
        parts = [p.strip() for p in h.split("|") if p.strip()]
        if not parts or all(p.lower() in _CHROME_EXACT or len(p) <= 2 for p in parts):
            return True
    if n < 16 and sum(ch.isalnum() for ch in h) < 3:
        return True
    return False


def _strip_site_suffix(h: str, dom_root: str) -> str:
    if " | " not in h and " - " not in h and " :: " not in h and " » " not in h and " — " not in h:
        return h
    parts = _RE_SEP_SPLIT.split(h)
    if len(parts) < 2:
        return h
    # Drop trailing site/chrome/location segments if left head is substantive
    while len(parts) >= 2:
        tail = parts[-1].strip()
        head = " - ".join(parts[:-1]).strip()
        tail_l = tail.lower()
        is_site_or_chrome = (
            (dom_root and dom_root.split(".")[0] in tail_l and len(dom_root.split(".")[0]) >= 3)
            or tail_l in _CHROME_EXACT
            or (len(tail) <= 28 and len(head) >= 16)
        )
        if is_site_or_chrome and len(head) >= 12 and not _is_junk_h1(head, dom_root):
            parts.pop()
        else:
            break
    # Also drop leading chrome segment if first is e.g. "Home" or "Blog"
    while len(parts) >= 2 and (parts[0].strip().lower() in _CHROME_EXACT or len(parts[0].strip()) <= 2):
        parts.pop(0)
    return " - ".join(parts).strip() if parts else h


def _slug_from_url(url: str) -> str:
    if not url:
        return ""
    # Strip scheme, domain, query, fragment
    q_pos = url.find("?")
    if q_pos != -1:
        url = url[:q_pos]
    f_pos = url.find("#")
    if f_pos != -1:
        url = url[:f_pos]
    p_pos = url.find("://")
    path = url[p_pos + 3 :] if p_pos != -1 else url
    sl_pos = path.find("/")
    if sl_pos == -1:
        return ""
    segs = [s for s in path[sl_pos + 1 :].split("/") if s]
    for seg in reversed(segs):
        sl = seg.lower()
        for ext in (".html", ".htm", ".php", ".aspx", ".jsp"):
            if sl.endswith(ext):
                seg = seg[: -len(ext)]
                sl = seg.lower()
                break
        if not seg or sl in _SLUG_SKIP or seg.isdigit() or (len(seg) == 4 and seg.startswith(("19", "20"))):
            continue
        if re.match(r"^\d{4}[_-]\d{2}(?:[_-]\d{2})?(?:[_-]archive)?$", sl):
            continue
        if re.match(r"^[0-9a-f]{12,}$", sl):
            continue
        clean = unquote(seg).replace("_", " ").replace("-", " ").strip()
        clean = _RE_WS.sub(" ", clean)
        if len(clean) >= 6 and any(c.isalpha() for c in clean) and not clean.isdigit():
            # Title case if all lowercase
            if clean.islower():
                clean = clean.title()
            return clean[:115]
    return ""


def _truncate_clean(s: str, max_len: int) -> str:
    if len(s) <= max_len:
        return s
    cut = s[:max_len]
    sp = cut.rfind(" ")
    if sp >= max_len // 2:
        return cut[:sp].rstrip(" ,;:-")
    return cut.rstrip()


def _promote_from_snippet(sn: str, dom_root: str) -> str:
    if not sn:
        return ""
    # Take first substantive sentence or clause
    m = _RE_SENT_END.search(sn)
    cand = sn[: m.start()].strip() if m and m.start() >= 14 else sn
    if _is_junk_h1(cand, dom_root) and m and m.end() < len(sn):
        rest = sn[m.end() :].strip()
        m2 = _RE_SENT_END.search(rest)
        cand = rest[: m2.start()].strip() if m2 and m2.start() >= 14 else rest
    cand = _truncate_clean(cand, 115)
    if _is_junk_h1(cand, dom_root):
        return ""
    return cand


def clean_h1_and_snippet(h1: str | None, snippet: str | None, url: str = "", domain: str = "") -> tuple[str, str]:
    """Clean raw Markdown H1 + snippet at >150K rows/s in pure Python.

    Returns `(clean_h1 <= 120 chars, clean_snippet <= 220 chars)`.
    """
    raw_h1 = (h1 or "").strip()
    raw_sn = (snippet or "").strip()

    # Fast path for already-clean rows (~65% of real corpus rows!)
    lh = len(raw_h1)
    if 18 <= lh <= 120 and "[" not in raw_h1 and "#" not in raw_h1 and "*" not in raw_h1 and "|" not in raw_h1 and " - " not in raw_h1 and "\n" not in raw_h1 and "©" not in raw_h1 and "  " not in raw_h1 and raw_h1[0].isalpha():
        if (lh > 22 or raw_h1.lower() not in _CHROME_EXACT) and (lh > 35 or not raw_h1[-1].isdigit() or not _RE_DATE.match(raw_h1)):
            if raw_sn and "[" not in raw_sn and "#" not in raw_sn and "*" not in raw_sn and "\n" not in raw_sn and "©" not in raw_sn and raw_sn[:8].lower() != raw_h1[:8].lower():
                return raw_h1, (raw_sn if len(raw_sn) <= 220 else _truncate_clean(raw_sn, 220))

    dom_l = (domain or "").strip().lower()
    dom_root = dom_l[4:] if dom_l.startswith("www.") else dom_l

    # 1. Clean snippet: strip markdown headings, badges, links, copyright/filed-under chrome
    if "*" in raw_sn and ("filed under" in raw_sn.lower() or "tags" in raw_sn.lower() or "categories" in raw_sn.lower()):
        raw_sn = _RE_FILED_UNDER.sub("", raw_sn)
    sn_clean = _strip_md(raw_sn)
    if "©" in sn_clean:
        sn_clean = _RE_COPY_WATERMARK.sub("", sn_clean).strip()

    # 2. Clean raw h1
    h1_clean = _strip_md(raw_h1)
    if " | " in h1_clean or " - " in h1_clean or " :: " in h1_clean or " » " in h1_clean or " — " in h1_clean:
        h1_clean = _strip_site_suffix(h1_clean, dom_root)

    # Remove leading echo of raw_h1 / h1_clean from sn_clean
    if h1_clean and len(h1_clean) >= 8:
        hl_low = h1_clean.lower()
        sn_low = sn_clean.lower()
        if sn_low.startswith(hl_low):
            sn_clean = sn_clean[len(h1_clean) :].lstrip(" |:-–—•·")
        elif raw_h1 and sn_low.startswith(_strip_md(raw_h1).lower()):
            prefix_len = len(_strip_md(raw_h1))
            sn_clean = sn_clean[prefix_len:].lstrip(" |:-–—•·")

    # 3. Validate h1_clean; if junk, promote from snippet or URL slug
    if _is_junk_h1(h1_clean, dom_root):
        slug = _slug_from_url(url)
        prom = _promote_from_snippet(sn_clean, dom_root)
        # Prefer clean slug when snippet starts with nav/short fragments or slug is crisp & 12..80 chars
        if slug and (not prom or len(prom) < 15 or any(sub in prom.lower() for sub in _CHROME_SUBSTR)):
            h1_clean = slug
        elif prom:
            h1_clean = prom
        elif slug:
            h1_clean = slug
        else:
            _, _, brand = classify_domain(dom_root)
            h1_clean = brand or dom_root or "Web Document"

    h1_out = _truncate_clean(h1_clean, 120)
    sn_out = _truncate_clean(sn_clean, 220)
    return h1_out, sn_out


def build_domain_sector_lookup(domains: list[str] | set[str]) -> dict[str, int]:
    """Precompute `{domain: sector_idx}` for fast streaming Parquet facet accumulation."""
    out: dict[str, int] = {}
    for d in domains:
        if not d:
            continue
        sid, _, _ = classify_domain(d)
        if sid >= 0:
            out[d] = sid
    return out
