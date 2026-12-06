"""Command-line interface for multi-database systematic review reference deduplication."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .deduplicator import deduplicate_records
from .exporters import export_prisma_markdown, export_rayyan_csv, export_ris
from .models import ReferenceRecord
from .parsers import load_reference_file


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prisma-dedup",
        description="Deduplicate PubMed (.nbib/.csv), Scopus (.ris/.csv), Embase (.ris), and Cochrane exports for Rayyan and PRISMA 2020.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Deduplicate two or more bibliographic export files.")
    run_p.add_argument(
        "inputs",
        nargs="+",
        type=Path,
        help="Input bibliographic files (.ris, .nbib, .medline, .csv, .txt). Optionally pass LABEL=path to name a source explicitly.",
    )
    run_p.add_argument("--rayyan-csv", type=Path, help="Output path for Rayyan-compatible CSV.")
    run_p.add_argument("--ris-out", type=Path, help="Output path for unified deduplicated RIS file.")
    run_p.add_argument("--prisma-report", type=Path, help="Output path for PRISMA 2020 Markdown report.")
    run_p.add_argument("--audit-json", type=Path, help="Output path for full audit log JSON.")
    run_p.add_argument(
        "--fuzzy-threshold",
        type=float,
        default=0.94,
        help="Minimum normalized title similarity for guarded Stage 4 merge (default: 0.94).",
    )
    run_p.add_argument(
        "--review-threshold",
        type=float,
        default=0.88,
        help="Similarity threshold for flagging borderline pairs without deleting (default: 0.88).",
    )
    run_p.add_argument(
        "--merge-conferences",
        action="store_true",
        help="Allow merging conference abstracts into journal articles when identifiers/titles match (default keeps them distinct per Cochrane guidance).",
    )
    return parser


def _parse_input_arg(raw_arg: Path) -> tuple[Path, Optional[str]]:
    raw_str = str(raw_arg)
    if "=" in raw_str:
        label, path_part = raw_str.split("=", 1)
        cand = Path(path_part)
        if label.strip():
            return cand, label.strip()
    return raw_arg, None


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "run":
            all_records: List[ReferenceRecord] = []
            for raw_item in args.inputs:
                file_path, explicit_db = _parse_input_arg(raw_item)
                loaded = load_reference_file(file_path, source_database=explicit_db)
                all_records.extend(loaded)

            result = deduplicate_records(
                all_records,
                fuzzy_threshold=args.fuzzy_threshold,
                review_threshold=args.review_threshold,
                keep_conference_distinct=not args.merge_conferences,
            )

            if args.rayyan_csv is not None:
                export_rayyan_csv(result.unique_records, args.rayyan_csv)
            if args.ris_out is not None:
                export_ris(result.unique_records, args.ris_out)
            if args.prisma_report is not None:
                export_prisma_markdown(result, args.prisma_report)
            if args.audit_json is not None:
                args.audit_json.parent.mkdir(parents=True, exist_ok=True)
                payload = {
                    "summary": result.summary_dict(),
                    "duplicates_removed": [d.to_dict() for d in result.duplicates_removed],
                    "borderline_pairs": [b.to_dict() for b in result.borderline_pairs],
                }
                args.audit_json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

            print(json.dumps(result.summary_dict(), indent=2))
            return 0
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
