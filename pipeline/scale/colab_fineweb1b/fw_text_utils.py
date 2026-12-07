"""Shared FineWeb text cleaning & registered-domain extraction (Section 1.3.D safeguards).

High-throughput C-string implementation (~30 us/doc single-threaded, ~5 us/doc across 6 processes):
  - Strips nav/menu/cookie/breadcrumb/timestamp boilerplate into:
      t   : clean headline (<= 110 chars), fallback to "domain · humanized URL slug"
      s   : clean body snippet immediately following headline (<= 220 chars)
      d   : registered domain (eTLD+1, e.g. wikipedia.org, reddit.com, nih.gov, bbc.co.uk)
      y   : crawl year (int16)
      tok : token-length bucket (uint8: 0=<250, 1=250-500, 2=500-1k, 3=1k-2k, 4=2k+)
      u   : URL (<= 160 chars)
"""
from __future__ import annotations

import re
from urllib.parse import unquote

_KEEP_ALPHA = str.maketrans("", "", "".join(chr(i) for i in range(128) if not chr(i).isalpha()))
_WS = re.compile(r"\s+")
_URL_RE = re.compile(r"https?://\S+", re.I)
_SENT = re.compile(r"[.!?]\s+")
_DATE_ONLY = re.compile(
    r"^(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{2,4}|\d{1,4}[-/\.]\d{1,2}[-/\.]\d{1,4}|\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]m)?)$",
    re.I,
)
_BOILER = re.compile(
    r"(?:cookie|privacy policy|terms of (?:use|service)|all rights reserved|sign in|log in|create account|"
    r"skip to (?:main|content|navigation)|subscribe now|newsletter|\bmenu\b|breadcrumb|share this|javascript is |©|copyright \d{4})",
    re.I,
)
_SLUG_EXT = re.compile(r"\.(?:html?|php|aspx?|jsp|cfm|cgi|shtml)$", re.I)
_TWO_PART_TLDS = frozenset({
    "co.uk", "org.uk", "gov.uk", "ac.uk", "me.uk", "net.uk",
    "com.au", "org.au", "gov.au", "edu.au", "net.au",
    "co.nz", "org.nz", "gov.nz", "ac.nz",
    "co.jp", "or.jp", "ne.jp", "ac.jp", "go.jp",
    "co.in", "org.in", "gov.in", "ac.in", "nic.in",
    "com.br", "org.br", "gov.br", "edu.br",
    "com.cn", "org.cn", "gov.cn", "edu.cn",
    "com.mx", "org.mx", "gob.mx",
    "co.za", "org.za", "gov.za", "ac.za",
    "co.kr", "or.kr", "go.kr", "ac.kr",
    "com.sg", "org.sg", "gov.sg", "edu.sg",
    "com.hk", "org.hk", "gov.hk", "edu.hk",
    "com.tw", "org.tw", "gov.tw", "edu.tw",
    "com.tr", "org.tr", "gov.tr", "edu.tr",
    "com.ar", "org.ar", "gov.ar",
    "com.pl", "net.pl", "org.pl",
    "gc.ca", "on.ca", "qc.ca", "bc.ca",
})

TOK_LABELS = ("<250", "250–500", "500–1k", "1k–2k", "2k+")


def registered_domain(url: str | None) -> str:
    if not url:
        return ""
    i = url.find("://")
    s = url[i + 3:] if i >= 0 else url
    j = s.find("/")
    h = s[:j] if j >= 0 else s
    k = h.find(":")
    if k >= 0:
        h = h[:k]
    h = h.lower().strip(".")
    if not h:
        return ""
    parts = h.split(".")
    n = len(parts)
    if n <= 2:
        return h[:48]
    last2 = parts[-2] + "." + parts[-1]
    if last2 in _TWO_PART_TLDS and n >= 3:
        return (parts[-3] + "." + last2)[:48]
    return last2[:48]


def humanized_url_title(url: str | None, dom: str) -> str:
    if not url:
        return dom[:110]
    try:
        i = url.find("://")
        s = url[i + 3:] if i >= 0 else url
        j = s.find("/")
        if j < 0:
            return dom[:110]
        path = s[j:]
        q = path.find("?")
        if q >= 0:
            path = path[:q]
        if "%" in path:
            path = unquote(path)
        segs = [seg for seg in path.split("/") if seg and not seg.isdigit() and len(seg) > 1]
        best = ""
        for seg in reversed(segs):
            clean = _SLUG_EXT.sub("", seg)
            clean = " ".join(clean.replace("-", " ").replace("_", " ").replace("+", " ").split())
            if len(clean.translate(_KEEP_ALPHA)) >= 4:
                best = clean
                break
        if best:
            best_t = best[0].upper() + best[1:] if best.islower() else best
            out = f"{dom} · {best_t}" if dom else best_t
            return out[:110]
    except Exception:
        pass
    return dom[:110]


def _clip(s: str, limit: int) -> str:
    if len(s) <= limit:
        return s
    cut = s[:limit].rsplit(" ", 1)[0]
    return (cut if len(cut) >= limit // 2 else s[:limit]).rstrip(" ,;:-") + "…"


def extract_headline_and_snippet(text: str | None, url: str | None) -> tuple[str, str, str]:
    """Return (headline <= 110, snippet <= 220, registered_domain)."""
    dom = registered_domain(url)
    if not text:
        return humanized_url_title(url, dom), "", dom

    head = text[:1000]
    clean_lines: list[str] = []
    tot_len = 0
    for ln in head.splitlines():
        s = " ".join(ln.split())
        ls = len(s)
        if ls < 14:
            continue
        if s.startswith("http://") or s.startswith("https://"):
            continue
        if ls < 120 and (s.count("|") + s.count("»") + s.count("›") + s.count("•") + s.count("·")) >= 2:
            continue
        if ls < 140 and _BOILER.search(s):
            continue
        if ls < 32 and _DATE_ONLY.match(s):
            continue
        # Fast C-level alpha check (non-ASCII UTF-8 letters preserved via translate since table only strips ASCII non-alpha)
        na = len(s.translate(_KEEP_ALPHA))
        if na < 8 or na * 5 < ls * 2:
            continue
        clean_lines.append(s)
        tot_len += ls
        if tot_len >= 340 or len(clean_lines) >= 5:
            break

    if not clean_lines:
        body = " ".join(_URL_RE.sub("", head[:380]).split())
        return humanized_url_title(url, dom), _clip(body, 220), dom

    first = clean_lines[0]
    if len(first) <= 110:
        headline = first
        rest_parts = clean_lines[1:]
    else:
        m = _SENT.search(first, 28, 115)
        if m:
            split_at = m.end()
            headline = first[:split_at].strip()
            rem = first[split_at:].strip()
            rest_parts = ([rem] if rem else []) + clean_lines[1:]
        else:
            headline = _clip(first, 110)
            rest_parts = ([first[95:].strip()] if len(first) > 130 else []) + clean_lines[1:]

    snippet = _clip(" ".join(rest_parts), 220) if rest_parts else ""
    if len(headline) < 6:
        headline = humanized_url_title(url, dom)
    return headline, snippet, dom


def extract_year(date_s: str | None) -> int:
    if date_s and len(date_s) >= 4:
        c0 = date_s[:4]
        if c0.isdigit():
            y = int(c0)
            if 1990 <= y <= 2030:
                return y
    return 0


def token_bucket(tc: int) -> int:
    if tc < 250:
        return 0
    if tc < 500:
        return 1
    if tc < 1000:
        return 2
    if tc < 2000:
        return 3
    return 4
