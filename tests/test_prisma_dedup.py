"""Unit and end-to-end integration tests for prisma-ris-dedup."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from prisma_ris_dedup import (
    ReferenceRecord,
    deduplicate_records,
    load_reference_file,
)
from prisma_ris_dedup.cli import main as cli_main
from prisma_ris_dedup.normalizers import (
    extract_first_author_surname,
    has_conflicting_markers,
    normalize_doi,
    normalize_pmid,
    normalize_title,
)


class TestNormalizersAndGuards(unittest.TestCase):
    def test_doi_and_pmid_canonicalization(self) -> None:
        self.assertEqual(
            normalize_doi("https://dx.doi.org/10.1038/S41556-023-01091-2. [doi]"),
            "10.1038/s41556-023-01091-2",
        )
        self.assertEqual(normalize_doi("not-a-doi"), "")
        self.assertEqual(normalize_pmid("https://pubmed.ncbi.nlm.nih.gov/36747081/"), "36747081")
        self.assertEqual(normalize_pmid("PMID: 39100201"), "39100201")
        self.assertEqual(normalize_pmid("ABC123"), "")

    def test_title_normalization_and_author_extraction(self) -> None:
        raw = "[<i>Actin</i> cytoskeleton vulnerability to disulfide stress] [Article in English]."
        self.assertEqual(
            normalize_title(raw),
            "actin cytoskeleton vulnerability to disulfide stress",
        )
        self.assertEqual(extract_first_author_surname(["Teleb, Mohamed"]), "teleb")
        self.assertEqual(extract_first_author_surname(["Teleb M"]), "teleb")
        self.assertEqual(extract_first_author_surname(["Mohamed Teleb"]), "teleb")

    def test_multipart_and_erratum_guards(self) -> None:
        t1 = "Targeting ferroptosis in breast cancer: Part I preclinical screening"
        t2 = "Targeting ferroptosis in breast cancer: Part 2 preclinical screening"
        self.assertTrue(has_conflicting_markers(t1, t2))

        t1_arabic = "Targeting ferroptosis in breast cancer: Part 1 preclinical screening"
        self.assertFalse(has_conflicting_markers(t1, t1_arabic))

        orig = "Disulfidptosis in renal cell carcinoma"
        retract = "Retraction: Disulfidptosis in renal cell carcinoma"
        self.assertTrue(has_conflicting_markers(orig, retract))


class TestDeduplicationAndGoldenMerge(unittest.TestCase):
    def test_golden_record_enrichment_across_databases(self) -> None:
        pubmed_rec = ReferenceRecord(
            record_id="PubMed:1",
            source_file="p.nbib",
            source_database="PubMed",
            title="Disulfidptosis mechanisms in SLC7A11-high tumors.",
            authors=["Liu, Xiaoguang"],
            year=2025,
            journal="Nature Cell Biology",
            pmid="36747081",
            abstract="Short abstract.",
            keywords=["Cell Death"],
        )
        scopus_rec = ReferenceRecord(
            record_id="Scopus:1",
            source_file="s.ris",
            source_database="Scopus",
            title="Disulfidptosis mechanisms in SLC7A11-high tumors",
            authors=["Liu, X."],
            year=2026,
            journal="Nature Cell Biology",
            doi="10.1038/s41556-023-01091-2",
            abstract="Much longer and more detailed Scopus abstract covering NADPH depletion and GLUT inhibition.",
            keywords=["Disulfidptosis", "SLC7A11"],
        )
        res = deduplicate_records([pubmed_rec, scopus_rec])
        self.assertEqual(len(res.unique_records), 1)
        golden = res.unique_records[0]
        self.assertEqual(golden.pmid, "36747081")
        self.assertEqual(golden.doi, "10.1038/s41556-023-01091-2")
        self.assertIn("NADPH depletion", golden.abstract)
        self.assertEqual(set(golden.merged_sources), {"PubMed", "Scopus"})
        self.assertIn("Cell Death", golden.keywords)
        self.assertIn("SLC7A11", golden.keywords)

    def test_conference_vs_journal_kept_distinct_by_default(self) -> None:
        journal_rec = ReferenceRecord(
            record_id="Scopus:1",
            source_file="s.ris",
            source_database="Scopus",
            title="Metabolic vulnerabilities of SLC7A11-high renal cell carcinoma to GLUT inhibitors",
            authors=["Wang, Jun"],
            year=2026,
            publication_type="journal",
        )
        conf_rec = ReferenceRecord(
            record_id="Embase:1",
            source_file="e.ris",
            source_database="Embase",
            title="Metabolic vulnerabilities of SLC7A11-high renal cell carcinoma to GLUT inhibitors",
            authors=["Wang, Jun"],
            year=2025,
            publication_type="conference",
        )
        res_strict = deduplicate_records([journal_rec, conf_rec], keep_conference_distinct=True)
        self.assertEqual(len(res_strict.unique_records), 2)
        self.assertEqual(len(res_strict.borderline_pairs), 1)

        res_merged = deduplicate_records([journal_rec, conf_rec], keep_conference_distinct=False)
        self.assertEqual(len(res_merged.unique_records), 1)


class TestEndToEndCLIAndPRISMA(unittest.TestCase):
    def test_sample_multi_database_workflow(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        ex = repo_root / "examples"
        inputs = [
            str(ex / "pubmed_sample.nbib"),
            str(ex / "scopus_sample.ris"),
            str(ex / "embase_sample.ris"),
            str(ex / "cochrane_sample.csv"),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            rayyan_csv = tmp / "rayyan.csv"
            ris_out = tmp / "dedup.ris"
            prisma_md = tmp / "prisma.md"
            audit_json = tmp / "audit.json"

            rc = cli_main(
                [
                    "run",
                    *inputs,
                    "--rayyan-csv",
                    str(rayyan_csv),
                    "--ris-out",
                    str(ris_out),
                    "--prisma-report",
                    str(prisma_md),
                    "--audit-json",
                    str(audit_json),
                ]
            )
            self.assertEqual(rc, 0)

            audit = json.loads(audit_json.read_text(encoding="utf-8"))
            summary = audit["summary"]
            # Total input: 4 (PubMed) + 3 (Scopus) + 3 (Embase) + 2 (Cochrane) = 12
            self.assertEqual(summary["total_input_records"], 12)
            self.assertTrue(summary["prisma_conservation_check"])
            # Expected merges:
            # - Liu 2023 appears 3 times (PubMed, Scopus, Embase) => 2 removed via exact_doi
            # - Zhang 2025 Part I appears twice (PubMed, Cochrane) => 1 removed via exact_doi
            # - Hassan & Teleb 2025/2026 ('tumors' vs 'tumours' + comma) => 1 removed via fuzzy_title_guarded
            # While Part I vs Part II AND Wang 2026 journal vs Wang 2025 conference remain distinct!
            self.assertEqual(summary["duplicates_removed_total"], 4)
            self.assertEqual(summary["unique_records_retained"], 8)

            # Verify Rayyan CSV rows and RIS round-trip parsing
            with rayyan_csv.open("r", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
                self.assertEqual(len(rows), 8)
                self.assertIn("Sources:", rows[0]["notes"])

            reparsed_ris = load_reference_file(ris_out)
            self.assertEqual(len(reparsed_ris), 8)
            self.assertIn("PRISMA 2020", prisma_md.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
