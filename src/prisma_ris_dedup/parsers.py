"""Parsers for RIS (.ris), PubMed MEDLINE (.nbib / .txt), and bibliographic CSV exports."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Dict, List, Optional

from .models import ReferenceRecord
from .normalizers import normalize_doi, normalize_pmid

_RIS_TAG_RE = re.compile(r"^([A-Z0-9]{2})\s{2}-\s?(.*)$")
_NBIB_TAG_RE = re.compile(r"^([A-Z]{2,4})\s*-\s(.*)$")
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")


def _extract_year(raw: Optional[str]) -> Optional[int]:
    if not raw:
        return None
    m = _YEAR_RE.search(str(raw))
    return int(m.group(1)) if m else None


def _infer_source_label(path: Path, explicit_label: Optional[str] = None) -> str:
    if explicit_label:
        return explicit_label
    stem = path.stem.lower()
    for known in ("pubmed", "medline", "scopus", "embase", "cochrane", "wos", "cinahl"):
        if known in stem:
            return known.capitalize() if known != "wos" else "Web of Science"
    return path.stem


def parse_ris(text: str, *, source_file: str, source_database: str) -> List[ReferenceRecord]:
    """Parse standard RIS records exported from Scopus, Embase, Cochrane, WoS, or Zotero."""
    cleaned = text.lstrip("\ufeff")
    records: List[ReferenceRecord] = []
    current_tags: Dict[str, List[str]] = {}
    last_tag: Optional[str] = None
    idx = 0

    def _flush() -> None:
        nonlocal idx, current_tags, last_tag
        if not current_tags:
            return
        title = " ".join(
            current_tags.get("TI")
            or current_tags.get("T1")
            or current_tags.get("CT")
            or []
        ).strip()
        if not title and not current_tags.get("DO"):
            current_tags = {}
            last_tag = None
            return

        idx += 1
        authors = [a.strip() for a in (current_tags.get("AU") or current_tags.get("A1") or []) if a.strip()]
        year_str = " ".join(
            current_tags.get("PY") or current_tags.get("Y1") or current_tags.get("DA") or []
        )
        journal = " ".join(
            current_tags.get("JO")
            or current_tags.get("JF")
            or current_tags.get("T2")
            or current_tags.get("JA")
            or []
        ).strip()
        volume = " ".join(current_tags.get("VL") or []).strip()
        issue = " ".join(current_tags.get("IS") or []).strip()
        sp = " ".join(current_tags.get("SP") or []).strip()
        ep = " ".join(current_tags.get("EP") or []).strip()
        pages = f"{sp}-{ep}" if sp and ep and ep not in sp else sp

        doi = ""
        for cand in (current_tags.get("DO") or []) + (current_tags.get("DI") or []) + (current_tags.get("UR") or []):
            doi = normalize_doi(cand)
            if doi:
                break

        pmid = ""
        for cand in (current_tags.get("PM") or []) + (current_tags.get("C2") or []):
            pmid = normalize_pmid(cand)
            if pmid:
                break
        if not pmid:
            db_val = " ".join(current_tags.get("DB") or []).lower()
            if "medline" in db_val or "pubmed" in db_val or source_database.lower() in {"pubmed", "medline"}:
                for cand in current_tags.get("AN") or []:
                    pmid = normalize_pmid(cand)
                    if pmid:
                        break

        abstract = " ".join(current_tags.get("AB") or current_tags.get("N2") or []).strip()
        keywords = [k.strip() for k in (current_tags.get("KW") or []) if k.strip()]
        issn = " ".join(current_tags.get("SN") or []).strip()
        url = (current_tags.get("UR") or [""])[0].strip()

        ty_vals = " ".join(current_tags.get("TY") or []).upper()
        m3_vals = " ".join((current_tags.get("M3") or []) + (current_tags.get("N1") or [])).lower()
        pub_type = "journal"
        if any(tok in ty_vals for tok in ("CONF", "CPAPER", "ABST")) or "conference abstract" in m3_vals or "meeting abstract" in m3_vals:
            pub_type = "conference"

        records.append(
            ReferenceRecord(
                record_id=f"{source_database}:{idx}",
                source_file=source_file,
                source_database=source_database,
                title=title,
                authors=authors,
                year=_extract_year(year_str),
                journal=journal,
                volume=volume,
                issue=issue,
                pages=pages,
                doi=doi,
                pmid=pmid,
                abstract=abstract,
                keywords=keywords,
                issn=issn,
                url=url,
                publication_type=pub_type,
                merged_sources=[source_database],
            )
        )
        current_tags = {}
        last_tag = None

    for raw_line in cleaned.splitlines():
        line = raw_line.rstrip("\r")
        if not line.strip():
            continue
        m = _RIS_TAG_RE.match(line)
        if m:
            tag, val = m.group(1), m.group(2).strip()
            if tag == "ER":
                _flush()
            else:
                current_tags.setdefault(tag, []).append(val)
                last_tag = tag
        elif last_tag is not None and current_tags.get(last_tag):
            current_tags[last_tag][-1] = f"{current_tags[last_tag][-1]} {line.strip()}".strip()

    _flush()
    return records


def parse_nbib(text: str, *, source_file: str, source_database: str) -> List[ReferenceRecord]:
    """Parse PubMed MEDLINE / .nbib exports."""
    cleaned = text.lstrip("\ufeff")
    records: List[ReferenceRecord] = []
    current: Dict[str, List[str]] = {}
    last_tag: Optional[str] = None
    idx = 0

    def _flush() -> None:
        nonlocal idx, current, last_tag
        if not current:
            return
        title = " ".join(current.get("TI") or current.get("BTI") or []).strip()
        pmid = normalize_pmid((current.get("PMID") or [""])[0])
        if not title and not pmid:
            current = {}
            last_tag = None
            return

        idx += 1
        authors = [a.strip() for a in (current.get("FAU") or current.get("AU") or []) if a.strip()]
        year = _extract_year(" ".join(current.get("DP") or current.get("DEP") or []))
        journal = " ".join(current.get("JT") or current.get("TA") or []).strip()
        volume = " ".join(current.get("VI") or []).strip()
        issue = " ".join(current.get("IP") or []).strip()
        pages = " ".join(current.get("PG") or []).strip()

        doi = ""
        for cand in (current.get("LID") or []) + (current.get("AID") or []):
            if "[doi]" in cand.lower() or cand.strip().startswith("10."):
                doi = normalize_doi(cand)
                if doi:
                    break

        abstract = " ".join(current.get("AB") or []).strip()
        keywords = [k.strip() for k in (current.get("MH") or []) + (current.get("OT") or []) if k.strip()]
        issn = (current.get("IS") or [""])[0].strip()
        pt_joined = " ".join(current.get("PT") or []).lower()
        pub_type = "conference" if ("meeting abstract" in pt_joined or "congress" in pt_joined) else "journal"
        url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else ""

        records.append(
            ReferenceRecord(
                record_id=f"{source_database}:{idx}",
                source_file=source_file,
                source_database=source_database,
                title=title,
                authors=authors,
                year=year,
                journal=journal,
                volume=volume,
                issue=issue,
                pages=pages,
                doi=doi,
                pmid=pmid,
                abstract=abstract,
                keywords=keywords,
                issn=issn,
                url=url,
                publication_type=pub_type,
                merged_sources=[source_database],
            )
        )
        current = {}
        last_tag = None

    for raw_line in cleaned.splitlines():
        line = raw_line.rstrip("\r")
        if not line.strip():
            _flush()
            continue
        m = _NBIB_TAG_RE.match(line)
        if m:
            tag, val = m.group(1).strip(), m.group(2).strip()
            if tag == "PMID" and current.get("PMID"):
                _flush()
            current.setdefault(tag, []).append(val)
            last_tag = tag
        elif line.startswith("  ") and last_tag is not None and current.get(last_tag):
            current[last_tag][-1] = f"{current[last_tag][-1]} {line.strip()}".strip()

    _flush()
    return records


def parse_csv_records(text: str, *, source_file: str, source_database: str) -> List[ReferenceRecord]:
    """Parse bibliographic CSV exports from Scopus, PubMed, Cochrane, or Rayyan."""
    cleaned = text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned))
    records: List[ReferenceRecord] = []

    def _pick(row_lc: Dict[str, str], *keys: str) -> str:
        for k in keys:
            val = row_lc.get(k)
            if val and val.strip():
                return val.strip()
        return ""

    for idx, row in enumerate(reader, start=1):
        row_lc = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        title = _pick(row_lc, "title", "document title", "article title", "item title")
        doi = normalize_doi(_pick(row_lc, "doi", "digital object identifier"))
        pmid = normalize_pmid(_pick(row_lc, "pmid", "pubmed id", "pubmed_id"))
        if not title and not doi and not pmid:
            continue

        raw_authors = _pick(row_lc, "authors", "author", "author(s)")
        sep = ";" if ";" in raw_authors else ("," if raw_authors.count(",") > 1 else ";")
        authors = [a.strip() for a in raw_authors.split(sep) if a.strip()]

        year = _extract_year(_pick(row_lc, "year", "publication year", "pub year", "date"))
        journal = _pick(row_lc, "source title", "journal", "journal/book", "publication title")
        volume = _pick(row_lc, "volume", "vol")
        issue = _pick(row_lc, "issue")
        pages = _pick(row_lc, "pages", "page range")
        if not pages:
            sp = _pick(row_lc, "page start", "start page")
            ep = _pick(row_lc, "page end", "end page")
            pages = f"{sp}-{ep}" if sp and ep else sp

        abstract = _pick(row_lc, "abstract")
        kw_raw = ";".join(
            filter(None, [_pick(row_lc, "author keywords"), _pick(row_lc, "index keywords"), _pick(row_lc, "keywords")])
        )
        keywords = [k.strip() for k in kw_raw.replace(",", ";").split(";") if k.strip()]
        issn = _pick(row_lc, "issn")
        url = _pick(row_lc, "link", "url")
        doc_type = _pick(row_lc, "document type", "publication type", "type").lower()
        pub_type = "conference" if ("conference" in doc_type or "meeting abstract" in doc_type) else "journal"

        records.append(
            ReferenceRecord(
                record_id=f"{source_database}:{idx}",
                source_file=source_file,
                source_database=source_database,
                title=title,
                authors=authors,
                year=year,
                journal=journal,
                volume=volume,
                issue=issue,
                pages=pages,
                doi=doi,
                pmid=pmid,
                abstract=abstract,
                keywords=keywords,
                issn=issn,
                url=url,
                publication_type=pub_type,
                merged_sources=[source_database],
            )
        )

    return records


def load_reference_file(path: Path, *, source_database: Optional[str] = None) -> List[ReferenceRecord]:
    """Auto-detect file format (.ris, .nbib/.txt MEDLINE, or .csv) and return ReferenceRecords."""
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")
    text = path.read_text(encoding="utf-8", errors="replace")
    db_name = _infer_source_label(path, source_database)
    suffix = path.suffix.lower()

    if suffix == ".csv":
        return parse_csv_records(text, source_file=path.name, source_database=db_name)
    if suffix in {".nbib", ".medline"}:
        return parse_nbib(text, source_file=path.name, source_database=db_name)
    if suffix == ".ris":
        return parse_ris(text, source_file=path.name, source_database=db_name)

    # Content-based fallback for .txt exports
    head = text.lstrip("\ufeff")[:1000]
    if re.search(r"^PMID-\s*\d+", head, flags=re.MULTILINE):
        return parse_nbib(text, source_file=path.name, source_database=db_name)
    if re.search(r"^TY\s{2}-\s", head, flags=re.MULTILINE):
        return parse_ris(text, source_file=path.name, source_database=db_name)
    return parse_csv_records(text, source_file=path.name, source_database=db_name)
