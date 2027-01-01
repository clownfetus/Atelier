# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Shared, stable suite inventory for isolated regression runners."""
from pathlib import Path


def discover_test_suites(tests_root: Path) -> dict[str, Path]:
    """Find test scripts recursively, retaining basename IDs and their order.

    Basenames are public selectors and part of cached CI receipts. Reject
    duplicates (including case-only duplicates) before running any suites.
    """
    result = {}
    by_folded_name = {}
    for path in sorted(tests_root.rglob("test_*.py")):
        if not path.is_file():
            continue
        key = path.name.casefold()
        if key in by_folded_name:
            other = by_folded_name[key]
            raise ValueError(f"Duplicate test suite names: {other.relative_to(tests_root)} and {path.relative_to(tests_root)}")
        by_folded_name[key] = path
        result[path.name] = path
    return dict(sorted(result.items()))
