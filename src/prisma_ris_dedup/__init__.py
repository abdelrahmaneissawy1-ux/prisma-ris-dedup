"""prisma-ris-dedup: Multi-database reference deduplication and PRISMA 2020 reporting."""

from .deduplicator import deduplicate_records
from .exporters import export_prisma_markdown, export_rayyan_csv, export_ris
from .models import BorderlinePair, DeduplicationResult, DuplicateMatch, ReferenceRecord
from .parsers import load_reference_file

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "ReferenceRecord",
    "DuplicateMatch",
    "BorderlinePair",
    "DeduplicationResult",
    "load_reference_file",
    "deduplicate_records",
    "export_rayyan_csv",
    "export_ris",
    "export_prisma_markdown",
]
