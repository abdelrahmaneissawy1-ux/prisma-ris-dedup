"""Identifier canonicalization, title normalization, and false-positive safety guards.

References:
- Bramer WM, Giustini D, de Jonge GB, Holland L, Bekhuis T. De-duplication of database
  search results for systematic reviews in EndNote. J Med Libr Assoc. 2016;104(3):240-243.
- Hair K, Bahor Z, Macleod M, Liao J, Sena ES. The Automated Systematic Search
  Deduplicator (ASySD). BMC Biol. 2023;21:189.
"""

from __future__ import annotations

import html
import re
import unicodedata
from difflib import SequenceMatcher
from typing import List, Optional, Set

_DOI_PREFIX_RE = re.compile(
    r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*|doi\.org/)",
    flags=re.IGNORECASE,
)
_DOI_VALID_RE = re.compile(r"^10\.\d{4,9}/\S+$")
_PMID_URL_RE = re.compile(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d{4,10})")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_TRANSLATED_SUFFIX_RE = re.compile(
    r"\s*\[(?:article in [^\]]+|translated from [^\]]+)\]\s*\.?$",
    flags=re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_ROMAN_MAP = {
    "i": "1",
    "ii": "2",
    "iii": "3",
    "iv": "4",
    "v": "5",
    "vi": "6",
}

_PART_RE = re.compile(
    r"\b(part|phase|study|trial|section|paper)\s+(i{1,3}|iv|vi?|v|\d+)\b",
    flags=re.IGNORECASE,
)

_NOTICE_RE = re.compile(
    r"\b(erratum|corrigendum|retraction|retracted|withdrawn|comment on|reply to|author response)\b",
    flags=re.IGNORECASE,
)


def strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_doi(raw: Optional[str]) -> str:
    """Return canonical lowercase DOI ('10.xxxx/...') or empty string if invalid."""
    if not raw:
        return ""
    cleaned = raw.strip()
    cleaned = re.sub(r"\s*\[doi\]\s*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = _DOI_PREFIX_RE.sub("", cleaned).strip()
    cleaned = cleaned.rstrip(".,;)>] ")
    cleaned = cleaned.lower()
    if " " in cleaned:
        cleaned = cleaned.split()[0].rstrip(".,;)")
    return cleaned if _DOI_VALID_RE.match(cleaned) else ""


def normalize_pmid(raw: Optional[str]) -> str:
    """Extract canonical numeric PubMed ID or return empty string."""
    if not raw:
        return ""
    text = str(raw).strip()
    url_match = _PMID_URL_RE.search(text)
    if url_match:
        return url_match.group(1)
    text = re.sub(r"^pmid\s*:\s*", "", text, flags=re.IGNORECASE).strip()
    return text if re.fullmatch(r"\d{4,10}", text) else ""


def normalize_title(raw: Optional[str]) -> str:
    """Normalize citation title for cross-database comparison across PubMed/Scopus/Embase."""
    if not raw:
        return ""
    text = html.unescape(raw).strip()
    text = _HTML_TAG_RE.sub(" ", text)
    text = _TRANSLATED_SUFFIX_RE.sub("", text).strip()
    if text.startswith("[") and text.endswith("]") and len(text) > 2:
        text = text[1:-1]
    text = strip_diacritics(text).lower()
    text = _NON_ALNUM_RE.sub(" ", text).strip()
    return text


def extract_part_markers(raw_title: str) -> Set[str]:
    """Identify normalized multi-part markers (e.g. 'part 1' vs 'part 2', 'phase 2' vs 'phase 3')."""
    cleaned = strip_diacritics(html.unescape(raw_title or "")).lower()
    markers: Set[str] = set()
    for match in _PART_RE.finditer(cleaned):
        label = match.group(1).lower()
        num = match.group(2).lower()
        num_norm = _ROMAN_MAP.get(num, num)
        markers.add(f"{label}:{num_norm}")
    return markers


def extract_notice_markers(raw_title: str) -> Set[str]:
    """Detect errata, corrigenda, retractions, or comment/reply titles."""
    cleaned = strip_diacritics(html.unescape(raw_title or "")).lower()
    return {m.group(1).lower() for m in _NOTICE_RE.finditer(cleaned)}


def has_conflicting_markers(title_a: str, title_b: str) -> bool:
    """Return True if titles differ in multi-part numbering or erratum/retraction status."""
    parts_a = extract_part_markers(title_a)
    parts_b = extract_part_markers(title_b)
    if parts_a != parts_b and (parts_a or parts_b):
        return True

    notices_a = extract_notice_markers(title_a)
    notices_b = extract_notice_markers(title_b)
    if notices_a != notices_b:
        return True
    return False


def extract_first_author_surname(authors: List[str]) -> str:
    """Extract normalized surname of first listed author across 'Last, First' and 'First Last'."""
    if not authors:
        return ""
    first = strip_diacritics(authors[0]).strip()
    if not first:
        return ""
    if "," in first:
        surname = first.split(",", 1)[0].strip()
    else:
        tokens = [t.strip(".,") for t in first.split() if t.strip(".,")]
        if not tokens:
            return ""
        if len(tokens) >= 2 and re.fullmatch(r"[A-Z]{1,3}", tokens[-1]):
            surname = tokens[0]
        else:
            surname = tokens[-1]
    return _NON_ALNUM_RE.sub("", surname.lower())


def years_compatible(year_a: Optional[int], year_b: Optional[int], max_diff: int = 1) -> bool:
    """Allow +/-1 year tolerance for Epub-ahead-of-print versus print issue discrepancies."""
    if year_a is None or year_b is None:
        return True
    return abs(year_a - year_b) <= max_diff


def title_similarity(norm_a: str, norm_b: str) -> float:
    """Compute character-sequence similarity with fast length-bound pruning."""
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 1.0
    len_a, len_b = len(norm_a), len(norm_b)
    upper_bound = (2.0 * min(len_a, len_b)) / (len_a + len_b)
    if upper_bound < 0.80:
        return upper_bound
    return SequenceMatcher(None, norm_a, norm_b).ratio()
