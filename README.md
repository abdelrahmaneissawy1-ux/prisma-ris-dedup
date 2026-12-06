# prisma-ris-dedup

[![CI](https://github.com/abdelrahmaneissawy1-ux/prisma-ris-dedup/actions/workflows/ci.yml/badge.svg)](https://github.com/abdelrahmaneissawy1-ux/prisma-ris-dedup/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](pyproject.toml)
[![DOI](https://zenodo.org/badge/github/1485999759.svg)](https://doi.org/10.5281/zenodo.24899310)

`prisma-ris-dedup` is a zero-dependency Python library and command-line tool that parses raw bibliographic exports from PubMed (`.nbib` / `.medline` / `.csv`), Scopus (`.ris` / `.csv`), Embase (`.ris`), and Cochrane CENTRAL (`.ris` / `.csv`), removes duplicate records through a 4-stage cascade, enriches surviving citations into a merged Golden Record, exports screening-ready files for Rayyan and Zotero/EndNote, and writes an exact PRISMA 2020 Identification report.

The tool was built to standardize multi-database oncology and cell-death systematic review pipelines where manual EndNote or spreadsheet deduplication either leaves substantial residual overlap or accidentally deletes multi-part trials.

## Four-stage deduplication cascade

| Stage | Rule | Guards applied | Primary rationale |
| :--- | :--- | :--- | :--- |
| **1. `exact_doi`** | Canonical lowercase DOI (`10.xxxx/...`) after stripping URL prefixes, `[doi]` tags, and trailing punctuation | Erratum/corrigendum/retraction mismatch guard; conference-vs-journal guard | Highest deterministic specificity across Crossref-indexed journals |
| **2. `exact_pmid`** | Canonical numeric PubMed ID across PubMed `.nbib`, Cochrane CSV, and MEDLINE-tagged `.ris` records | Erratum/retraction notice mismatch guard | Captures older or ahead-of-print MEDLINE citations lacking formatted DOIs |
| **3. `exact_title_year_author`** | Normalized alphanumeric title (HTML tags, diacritics, and `[Article in ...]` suffixes stripped) + year (`+/-1`) + first-author surname | Multi-part numbering (`Part I` vs `Part 2`), notice markers, and conference-vs-journal guard | Resolves Embase and Scopus records missing PMIDs or differing in punctuation (Bramer et al., *J Med Libr Assoc* 2016) |
| **4. `fuzzy_title_guarded`** | Sequence similarity `>= 0.94` (default) when year (`+/-1`) and first-author surname match | Distinct-DOI veto, multi-part/notice guards, and conference guard; pairs in `[0.88, 0.94)` are retained and logged for manual review | Captures British/American spelling variants (`tumors` vs `tumours`) without blind fuzzy deletion (Hair et al., *BMC Biol* 2023) |

When two records are merged, `prisma-ris-dedup` does not discard metadata from the secondary file. Instead, it retains the most complete citation and fills in missing `PMID`, `DOI`, longer `abstract`, unioned `keywords`/MeSH headings, and `Sources:` provenance notes so screeners in Rayyan see complete abstracts and database origins.

## Methodological trade-offs and opposing viewpoints

Published evaluations of reference deduplication disagree on where to set the sensitivity-versus-specificity boundary, and `prisma-ris-dedup` exposes explicit flags for both positions:

1. **Conservative deterministic matching versus aggressive automated fuzzy matching:** Default desktop reference-manager rules (`Author + Year + Exact Title`) achieve >99% specificity but miss 25% to 45% of true duplicates across Embase, Scopus, and PubMed due to Epub-ahead-of-print year shifts, bracketed non-English title annotations, and author-initial formatting (Kwon et al., *J Med Libr Assoc* 2015;103:184-188; Bramer et al., *J Med Libr Assoc* 2016;104:240-243). Conversely, benchmarking across EndNote, Covidence, Rayyan, and automated deduplicators shows that unguarded fuzzy title matching (`< 0.90` similarity) produces false-positive deletions of companion papers (`Part I` vs `Part II`), errata, and distinct dose cohorts (McKeown & Mir, *Syst Rev* 2021;10:38; Hair et al., *BMC Biol* 2023;21:189). By default, `prisma-ris-dedup` sets `--fuzzy-threshold 0.94` with mandatory author, year (`+/-1`), distinct-DOI, and Roman/Arabic part-number guards, while routing `0.88-0.94` pairs to a non-destructive manual review table.
2. **Pre-screening merging versus distinct retention of conference abstracts sharing a journal article's title:** Some review teams merge a conference supplement abstract directly into a subsequent full-text article of the same title before screening (`--merge-conferences`) to reduce screening workload. However, the Cochrane Handbook (Lefebvre et al., *Cochrane Handbook for Systematic Reviews of Interventions*, v6.4, 2023, Ch. 4) and PRISMA 2020 (Page et al., *BMJ* 2021;372:n71) distinguish *duplicate database records* of the same publication (removed before screening) from *multiple reports of a single study* (screened and linked at full-text eligibility, since conference abstracts and final papers frequently differ in sample size or follow-up duration). By default, `prisma-ris-dedup` keeps conference abstracts and journal articles distinct and lists the pair in the PRISMA audit report.

## Installation

```bash
git clone https://github.com/abdelrahmaneissawy1-ux/prisma-ris-dedup.git
cd prisma-ris-dedup
python3 -m pip install -e .
```

## Command-line usage

```bash
prisma-dedup run \
  examples/pubmed_sample.nbib \
  examples/scopus_sample.ris \
  examples/embase_sample.ris \
  examples/cochrane_sample.csv \
  --rayyan-csv output/rayyan_screening.csv \
  --ris-out output/deduplicated.ris \
  --prisma-report output/prisma_2020_identification.md \
  --audit-json output/dedup_audit.json
```

You can also assign custom database labels explicitly on the command line using `LABEL=path` syntax (for example, `PubMed=search_1.txt Embase=search_2.ris`).

## Python API

```python
from pathlib import Path
from prisma_ris_dedup import (
    deduplicate_records,
    export_prisma_markdown,
    export_rayyan_csv,
    load_reference_file,
)

records = (
    load_reference_file(Path("examples/pubmed_sample.nbib"))
    + load_reference_file(Path("examples/scopus_sample.ris"))
    + load_reference_file(Path("examples/embase_sample.ris"))
)

result = deduplicate_records(records, fuzzy_threshold=0.94, keep_conference_distinct=True)
export_rayyan_csv(result.unique_records, Path("rayyan_ready.csv"))
export_prisma_markdown(result, Path("prisma_identification.md"))
print(result.summary_dict())
```

## Running tests

```bash
python3 -m unittest discover -s tests -v
```

## License

Released under the MIT License.
