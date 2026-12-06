"""Exporters for Rayyan CSV, unified RIS, and PRISMA 2020 Identification reports."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterable, List

from .models import DeduplicationResult, ReferenceRecord

RAYYAN_COLUMNS = [
    "key",
    "title",
    "authors",
    "journal",
    "issn",
    "volume",
    "issue",
    "pages",
    "year",
    "publisher",
    "url",
    "abstract",
    "notes",
    "doi",
    "keywords",
]


def export_rayyan_csv(records: Iterable[ReferenceRecord], output_path: Path) -> int:
    """Write deduplicated citations in Rayyan's standard CSV import schema."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with output_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=RAYYAN_COLUMNS)
        writer.writeheader()
        for idx, rec in enumerate(records, start=1):
            notes_parts: List[str] = []
            if rec.merged_sources:
                notes_parts.append(f"Sources: {', '.join(rec.merged_sources)}")
            if rec.pmid:
                notes_parts.append(f"PMID: {rec.pmid}")
            if rec.publication_type == "conference":
                notes_parts.append("Type: Conference Abstract")

            writer.writerow(
                {
                    "key": f"REF-{idx:05d}",
                    "title": rec.title,
                    "authors": "; ".join(rec.authors),
                    "journal": rec.journal,
                    "issn": rec.issn,
                    "volume": rec.volume,
                    "issue": rec.issue,
                    "pages": rec.pages,
                    "year": rec.year if rec.year is not None else "",
                    "publisher": "",
                    "url": rec.url or (f"https://doi.org/{rec.doi}" if rec.doi else ""),
                    "abstract": rec.abstract,
                    "notes": " | ".join(notes_parts),
                    "doi": rec.doi,
                    "keywords": "; ".join(rec.keywords),
                }
            )
            count += 1
    return count


def export_ris(records: Iterable[ReferenceRecord], output_path: Path) -> int:
    """Write deduplicated citations as a standardized UTF-8 RIS file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []
    count = 0
    for rec in records:
        ty = "CONF" if rec.publication_type == "conference" else "JOUR"
        lines.append(f"TY  - {ty}")
        lines.append(f"ID  - {rec.record_id}")
        if rec.title:
            lines.append(f"TI  - {rec.title}")
        for au in rec.authors:
            lines.append(f"AU  - {au}")
        if rec.year is not None:
            lines.append(f"PY  - {rec.year}")
        if rec.journal:
            lines.append(f"JO  - {rec.journal}")
        if rec.volume:
            lines.append(f"VL  - {rec.volume}")
        if rec.issue:
            lines.append(f"IS  - {rec.issue}")
        if rec.pages:
            lines.append(f"SP  - {rec.pages}")
        if rec.issn:
            lines.append(f"SN  - {rec.issn}")
        if rec.doi:
            lines.append(f"DO  - {rec.doi}")
        if rec.pmid:
            lines.append(f"PM  - {rec.pmid}")
        if rec.url:
            lines.append(f"UR  - {rec.url}")
        if rec.abstract:
            lines.append(f"AB  - {rec.abstract}")
        for kw in rec.keywords:
            lines.append(f"KW  - {kw}")
        if rec.merged_sources:
            lines.append(f"N1  - Indexed in: {', '.join(rec.merged_sources)}")
        lines.append("ER  - ")
        lines.append("")
        count += 1

    output_path.write_text("\n".join(lines), encoding="utf-8")
    return count


def export_prisma_markdown(result: DeduplicationResult, output_path: Path) -> None:
    """Generate a PRISMA 2020 Identification accounting report in Markdown."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    total_dup = len(result.duplicates_removed)
    total_unique = len(result.unique_records)

    db_lines = "\n".join(
        f"| {db} | {cnt} |" for db, cnt in result.per_source_counts.items()
    )
    mermaid_db_list = "<br/>".join(
        f"{db} (n = {cnt})" for db, cnt in result.per_source_counts.items()
    )

    stage_labels = {
        "exact_doi": "Stage 1: Exact canonical DOI",
        "exact_pmid": "Stage 2: Exact canonical PMID",
        "exact_title_year_author": "Stage 3: Exact normalized title + year + first author",
        "fuzzy_title_guarded": "Stage 4: Guarded fuzzy title match",
    }
    stage_rows = "\n".join(
        f"| {stage_labels.get(k, k)} | {v} |" for k, v in result.stage_counts.items()
    )

    md = [
        "# PRISMA 2020 Identification and Deduplication Report",
        "",
        "Generated according to the PRISMA 2020 reporting guideline (Page et al., *BMJ* 2021;372:n71).",
        "",
        "## 1. Records identified per database",
        "",
        "| Database / source | Records retrieved (n) |",
        "| :--- | ---: |",
        db_lines,
        f"| **Total identified** | **{result.total_input_records}** |",
        "",
        "## 2. Duplicate records removed before screening",
        "",
        "| Deduplication stage | Records merged (n) |",
        "| :--- | ---: |",
        stage_rows,
        f"| **Total duplicate records removed** | **{total_dup}** |",
        f"| **Unique records advancing to title/abstract screening** | **{total_unique}** |",
        "",
        "## 3. PRISMA 2020 Identification flow diagram",
        "",
        "```mermaid",
        "flowchart TD",
        f'    A["Records identified from databases (n = {result.total_input_records}):<br/>{mermaid_db_list}"] --> B["Duplicate records removed before screening<br/>Automated tool: prisma-ris-dedup (n = {total_dup})"]',
        f'    A --> C["Unique records screened at title/abstract level<br/>(n = {total_unique})"]',
        "```",
        "",
    ]

    if result.borderline_pairs:
        md.extend(
            [
                "## 4. Borderline pairs retained for manual screening check",
                "",
                "These record pairs were intentionally preserved as distinct entries rather than silently deleted:",
                "",
                "| Record A | Record B | Similarity | Reason retained |",
                "| :--- | :--- | ---: | :--- |",
            ]
        )
        for bp in result.borderline_pairs:
            md.append(
                f"| `{bp.record_a_id}` ({bp.source_a}) | `{bp.record_b_id}` ({bp.source_b}) | {bp.similarity:.3f} | {bp.reason} |"
            )
        md.append("")

    output_path.write_text("\n".join(md) + "\n", encoding="utf-8")
