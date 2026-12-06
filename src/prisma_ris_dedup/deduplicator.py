"""Four-stage deterministic and guarded-fuzzy reference deduplication with Golden Record synthesis.

References:
- Page MJ, McKenzie JE, Bossuyt PM, et al. The PRISMA 2020 statement: an updated
  guideline for reporting systematic reviews. BMJ. 2021;372:n71.
- Bramer WM, Giustini D, de Jonge GB, Holland L, Bekhuis T. De-duplication of database
  search results for systematic reviews in EndNote. J Med Libr Assoc. 2016;104(3):240-243.
- McKeown S, Mir ZM. Considerations for conducting systematic reviews: evaluating the
  performance of different methods for de-duplicating references. Syst Rev. 2021;10:38.
- Hair K, Bahor Z, Macleod M, Liao J, Sena ES. The Automated Systematic Search
  Deduplicator (ASySD). BMC Biol. 2023;21:189.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Dict, List, Set, Tuple

from .models import BorderlinePair, DeduplicationResult, DuplicateMatch, ReferenceRecord
from .normalizers import (
    extract_first_author_surname,
    extract_notice_markers,
    has_conflicting_markers,
    normalize_doi,
    normalize_pmid,
    normalize_title,
    title_similarity,
    years_compatible,
)


def _merge_into_golden(primary: ReferenceRecord, secondary: ReferenceRecord) -> None:
    """Enrich surviving primary record with missing fields from duplicate secondary record."""
    if not primary.doi and secondary.doi:
        primary.doi = secondary.doi
    if not primary.pmid and secondary.pmid:
        primary.pmid = secondary.pmid
    if len(secondary.abstract) > len(primary.abstract):
        primary.abstract = secondary.abstract
    if not primary.authors and secondary.authors:
        primary.authors = list(secondary.authors)
    if not primary.journal and secondary.journal:
        primary.journal = secondary.journal
    if not primary.volume and secondary.volume:
        primary.volume = secondary.volume
    if not primary.issue and secondary.issue:
        primary.issue = secondary.issue
    if not primary.pages and secondary.pages:
        primary.pages = secondary.pages
    if primary.year is None and secondary.year is not None:
        primary.year = secondary.year
    if not primary.issn and secondary.issn:
        primary.issn = secondary.issn
    if not primary.url and secondary.url:
        primary.url = secondary.url

    existing_kw = {k.lower() for k in primary.keywords}
    for kw in secondary.keywords:
        if kw.lower() not in existing_kw:
            primary.keywords.append(kw)
            existing_kw.add(kw.lower())

    for src in secondary.merged_sources or [secondary.source_database]:
        if src not in primary.merged_sources:
            primary.merged_sources.append(src)


def _conference_mismatch(rec_a: ReferenceRecord, rec_b: ReferenceRecord, keep_conference_distinct: bool) -> bool:
    if not keep_conference_distinct:
        return False
    return (rec_a.publication_type == "conference") != (rec_b.publication_type == "conference")


def deduplicate_records(
    records: List[ReferenceRecord],
    *,
    fuzzy_threshold: float = 0.94,
    review_threshold: float = 0.88,
    keep_conference_distinct: bool = True,
) -> DeduplicationResult:
    """Run 4-stage deduplication while conserving exact PRISMA 2020 record counts.

    Stages:
        1. exact_doi: Canonical DOI match (guarded against erratum/retraction notices).
        2. exact_pmid: Canonical PubMed ID match.
        3. exact_title_year_author: Normalized title + compatible year (+/-1) + first-author
           surname match, guarded against multi-part ('Part I' vs 'Part II') and conference mismatches.
        4. fuzzy_title_guarded: Sequence similarity >= fuzzy_threshold with compatible year (+/-1),
           compatible first-author surname, and part/notice/conference guards. Pairs scoring in
           [review_threshold, fuzzy_threshold) are retained and logged to borderline_pairs.
    """
    if not (0.50 <= review_threshold <= fuzzy_threshold <= 1.0):
        raise ValueError("Require 0.50 <= review_threshold <= fuzzy_threshold <= 1.0.")

    per_source_counts: Dict[str, int] = {}
    working: List[ReferenceRecord] = []
    for r in records:
        per_source_counts[r.source_database] = per_source_counts.get(r.source_database, 0) + 1
        clone = deepcopy(r)
        clone.doi = normalize_doi(clone.doi)
        clone.pmid = normalize_pmid(clone.pmid)
        if not clone.merged_sources:
            clone.merged_sources = [clone.source_database]
        working.append(clone)

    # Order descending by metadata completeness so the richest citation becomes the Golden Record
    ordered_indices = sorted(
        range(len(working)),
        key=lambda i: (-working[i].completeness_score(), i),
    )

    removed_set: Set[int] = set()
    duplicates: List[DuplicateMatch] = []
    stage_counts: Dict[str, int] = {
        "exact_doi": 0,
        "exact_pmid": 0,
        "exact_title_year_author": 0,
        "fuzzy_title_guarded": 0,
    }
    borderline_pairs: List[BorderlinePair] = []

    norm_titles = [normalize_title(r.title) for r in working]
    surnames = [extract_first_author_surname(r.authors) for r in working]

    def _record_merge(kept_idx: int, rem_idx: int, stage: str, sim: float) -> None:
        kept_rec = working[kept_idx]
        rem_rec = working[rem_idx]
        _merge_into_golden(kept_rec, rem_rec)
        removed_set.add(rem_idx)
        stage_counts[stage] += 1
        duplicates.append(
            DuplicateMatch(
                removed_record_id=rem_rec.record_id,
                kept_record_id=kept_rec.record_id,
                removed_source=rem_rec.source_database,
                kept_source=kept_rec.source_database,
                stage=stage,
                similarity=round(sim, 4),
                title=rem_rec.title,
            )
        )

    # Stage 1: Exact canonical DOI
    doi_index: Dict[str, int] = {}
    for idx in ordered_indices:
        rec = working[idx]
        if not rec.doi:
            continue
        if rec.doi in doi_index:
            kept_idx = doi_index[rec.doi]
            kept_rec = working[kept_idx]
            if extract_notice_markers(rec.title) == extract_notice_markers(kept_rec.title) and not _conference_mismatch(
                kept_rec, rec, keep_conference_distinct
            ):
                _record_merge(kept_idx, idx, "exact_doi", 1.0)
                continue
        else:
            doi_index[rec.doi] = idx

    # Stage 2: Exact canonical PMID
    pmid_index: Dict[str, int] = {}
    for idx in ordered_indices:
        if idx in removed_set:
            continue
        rec = working[idx]
        if not rec.pmid:
            continue
        if rec.pmid in pmid_index:
            kept_idx = pmid_index[rec.pmid]
            kept_rec = working[kept_idx]
            if extract_notice_markers(rec.title) == extract_notice_markers(kept_rec.title):
                _record_merge(kept_idx, idx, "exact_pmid", 1.0)
                continue
        else:
            pmid_index[rec.pmid] = idx

    # Stage 3: Exact normalized title + compatible year (+/-1) + compatible first-author surname
    seen_borderline: Set[Tuple[str, str]] = set()
    title_buckets: Dict[str, List[int]] = {}
    for idx in ordered_indices:
        if idx in removed_set:
            continue
        nt = norm_titles[idx]
        if len(nt) < 15:
            continue
        matched_stage3 = False
        for kept_idx in title_buckets.get(nt, []):
            kept_rec = working[kept_idx]
            cand_rec = working[idx]
            if has_conflicting_markers(kept_rec.title, cand_rec.title):
                continue
            if _conference_mismatch(kept_rec, cand_rec, keep_conference_distinct):
                pair_key = (kept_rec.record_id, cand_rec.record_id)
                if pair_key not in seen_borderline:
                    seen_borderline.add(pair_key)
                    borderline_pairs.append(
                        BorderlinePair(
                            record_a_id=kept_rec.record_id,
                            record_b_id=cand_rec.record_id,
                            source_a=kept_rec.source_database,
                            source_b=cand_rec.source_database,
                            similarity=1.0,
                            title_a=kept_rec.title,
                            title_b=cand_rec.title,
                            reason="Identical normalized title across conference abstract and journal article (kept distinct per Cochrane guidance).",
                        )
                    )
                continue
            if not years_compatible(kept_rec.year, cand_rec.year, max_diff=1):
                continue
            s_a, s_b = surnames[kept_idx], surnames[idx]
            if s_a and s_b and s_a != s_b:
                continue
            _record_merge(kept_idx, idx, "exact_title_year_author", 1.0)
            matched_stage3 = True
            break
        if not matched_stage3:
            title_buckets.setdefault(nt, []).append(idx)

    # Stage 4: Guarded fuzzy title matching among surviving records
    surviving = [idx for idx in ordered_indices if idx not in removed_set]

    for pos_i, kept_idx in enumerate(surviving):
        if kept_idx in removed_set:
            continue
        nt_kept = norm_titles[kept_idx]
        if len(nt_kept) < 20:
            continue
        kept_rec = working[kept_idx]
        s_kept = surnames[kept_idx]

        for cand_idx in surviving[pos_i + 1 :]:
            if cand_idx in removed_set:
                continue
            nt_cand = norm_titles[cand_idx]
            if len(nt_cand) < 20:
                continue
            cand_rec = working[cand_idx]

            # If both records have valid DOIs and they differ, only consider borderline review (do not auto-delete)
            distinct_dois = bool(kept_rec.doi and cand_rec.doi and kept_rec.doi != cand_rec.doi)

            if not years_compatible(kept_rec.year, cand_rec.year, max_diff=1):
                continue
            s_cand = surnames[cand_idx]
            if s_kept and s_cand and s_kept != s_cand:
                continue

            sim = title_similarity(nt_kept, nt_cand)
            if sim < review_threshold:
                continue

            if has_conflicting_markers(kept_rec.title, cand_rec.title):
                pair_key = (kept_rec.record_id, cand_rec.record_id)
                if pair_key not in seen_borderline:
                    seen_borderline.add(pair_key)
                    borderline_pairs.append(
                        BorderlinePair(
                            record_a_id=kept_rec.record_id,
                            record_b_id=cand_rec.record_id,
                            source_a=kept_rec.source_database,
                            source_b=cand_rec.source_database,
                            similarity=round(sim, 4),
                            title_a=kept_rec.title,
                            title_b=cand_rec.title,
                            reason="High title similarity but distinct multi-part or erratum/retraction marker.",
                        )
                    )
                continue

            if _conference_mismatch(kept_rec, cand_rec, keep_conference_distinct) or distinct_dois:
                pair_key = (kept_rec.record_id, cand_rec.record_id)
                if pair_key not in seen_borderline:
                    seen_borderline.add(pair_key)
                    reason = (
                        "Conference vs. journal publication type mismatch."
                        if _conference_mismatch(kept_rec, cand_rec, keep_conference_distinct)
                        else "High title similarity with distinct DOIs (possible preprint vs. published version)."
                    )
                    borderline_pairs.append(
                        BorderlinePair(
                            record_a_id=kept_rec.record_id,
                            record_b_id=cand_rec.record_id,
                            source_a=kept_rec.source_database,
                            source_b=cand_rec.source_database,
                            similarity=round(sim, 4),
                            title_a=kept_rec.title,
                            title_b=cand_rec.title,
                            reason=reason,
                        )
                    )
                continue

            if sim >= fuzzy_threshold:
                _record_merge(kept_idx, cand_idx, "fuzzy_title_guarded", sim)
            else:
                pair_key = (kept_rec.record_id, cand_rec.record_id)
                if pair_key not in seen_borderline:
                    seen_borderline.add(pair_key)
                    borderline_pairs.append(
                        BorderlinePair(
                            record_a_id=kept_rec.record_id,
                            record_b_id=cand_rec.record_id,
                            source_a=kept_rec.source_database,
                            source_b=cand_rec.source_database,
                            similarity=round(sim, 4),
                            title_a=kept_rec.title,
                            title_b=cand_rec.title,
                            reason=f"Title similarity ({sim:.3f}) between review ({review_threshold}) and auto-merge ({fuzzy_threshold}) thresholds.",
                        )
                    )

    unique_records = [working[i] for i in range(len(working)) if i not in removed_set]

    return DeduplicationResult(
        total_input_records=len(working),
        per_source_counts=per_source_counts,
        unique_records=unique_records,
        duplicates_removed=duplicates,
        stage_counts=stage_counts,
        borderline_pairs=borderline_pairs,
    )
