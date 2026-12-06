"""Data structures for bibliographic records, duplicate matches, and PRISMA 2020 counts."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional


@dataclass
class ReferenceRecord:
    """Standardized bibliographic citation across RIS, MEDLINE/NBIB, and CSV exports."""

    record_id: str
    source_file: str
    source_database: str
    title: str
    authors: List[str] = field(default_factory=list)
    year: Optional[int] = None
    journal: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""
    doi: str = ""
    pmid: str = ""
    abstract: str = ""
    keywords: List[str] = field(default_factory=list)
    issn: str = ""
    url: str = ""
    publication_type: str = "journal"
    merged_sources: List[str] = field(default_factory=list)

    def completeness_score(self) -> float:
        score = 0.0
        if self.doi:
            score += 4.0
        if self.pmid:
            score += 3.0
        if self.abstract:
            score += 4.0 + min(len(self.abstract) / 1000.0, 2.0)
        if self.authors:
            score += 2.0
        if self.journal:
            score += 1.5
        if self.year is not None:
            score += 1.0
        if self.keywords:
            score += 1.0
        if self.publication_type != "conference":
            score += 0.5
        return score

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class DuplicateMatch:
    """Audit record documenting why a duplicate citation was merged."""

    removed_record_id: str
    kept_record_id: str
    removed_source: str
    kept_source: str
    stage: str
    similarity: float
    title: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class BorderlinePair:
    """Near-duplicate pair retained for human verification rather than auto-deleted."""

    record_a_id: str
    record_b_id: str
    source_a: str
    source_b: str
    similarity: float
    title_a: str
    title_b: str
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DeduplicationResult:
    """Complete output of multi-source deduplication with PRISMA 2020 accounting."""

    total_input_records: int
    per_source_counts: Dict[str, int]
    unique_records: List[ReferenceRecord]
    duplicates_removed: List[DuplicateMatch]
    stage_counts: Dict[str, int]
    borderline_pairs: List[BorderlinePair]

    def summary_dict(self) -> dict:
        return {
            "total_input_records": self.total_input_records,
            "per_source_counts": self.per_source_counts,
            "duplicates_removed_total": len(self.duplicates_removed),
            "duplicates_by_stage": self.stage_counts,
            "unique_records_retained": len(self.unique_records),
            "borderline_pairs_flagged_for_review": len(self.borderline_pairs),
            "prisma_conservation_check": (
                self.total_input_records == len(self.unique_records) + len(self.duplicates_removed)
            ),
        }
