#!/usr/bin/env python3
"""Quarantine root-level scratch/prototype/assertion scripts into _scratch_quarantine/."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT_SCRATCH_CANDIDATES = [
    "assert_cognate_fields_on_permitted_payload.py",
    "assert_payloads_missing_outcome_field.py",
    "assert_permitted_payload_shape.py",
    "assert_valid_permitted_entry_headwords.py",
    "asserting_cognate_entries_missing_language_related-form-note_rejected.py",
    "asserting_duplicate_and_blank_headword_check.py",
    "asserting_duplicate_headwords_and_assert_rejection.py",
    "asserting_empty_whitespace-only-sanitized-query_values_rejected.py",
    "asserting_fixture_coverage_check.py",
    "asserting_missing-headword_heck.py",
    "asserting_missing_non-string_blank-outcome_value.py",
    "asserting_missing_non-string_blank-reason_value.py",
    "asserting_non-List_container_check.py",
    "asserting_non-kebab-case_fixture_filenames.py",
    "asserting_non-object_entry_item_check.py",
    "asserting_non-object_items_inside_cognate.py",
    "asserting_non-object_items_inside_permitted_payload_entries_rejected.py",
    "asserting_non-object_json_top-level_value.py",
    "asserting_non-string-sanitized-query_value.py",
    "asserting_non-string_cognate_check.py",
    "asserting_non-string_eadword_check.py",
    "asserting_non-string_or_blank_reason_values.py",
    "asserting_permitted_cognate_check.py",
    "asserting_permitted_guard-refused_and_rate-limited_fixture.py",
    "asserting_permitted_headword_check.py",
    "asserting_permitted_payloads_entries_not-a-list_rejected.py",
    "asserting_reason_resence_heck.py",
    "asserting_unique_json_fixture_filenames.py",
    "fixtures_outcome_coverage_check.py",
    "query_router.py",
    "reference_python_extractor.py",
    "reference_python_loader.py",
    "reference_python_reader.py",
    "reference_python_validation_module.py",
    "search_router.py",
    "validate_fixture_payload.py",
    "validate_language_related-form-note_entries_permitted_fixtures.py",
    "verify_permitted_fixtures_including_sanitized_query_and_entries.py",
]


def quarantine_scripts(root: Path, dest_name: str, dry_run: bool) -> dict[str, list[str]]:
    quarantine_dir = root / dest_name
    moved: list[str] = []
    missing: list[str] = []

    if not dry_run:
        quarantine_dir.mkdir(parents=True, exist_ok=True)
        readme = quarantine_dir / "README.md"
        if not readme.exists():
            readme.write_text(
                "# Quarantined Root Scratch Scripts\n\n"
                "Root-level assertion, fixture validation, reference prototype, and router "
                "scratch scripts moved out of the active repository root to prevent "
                "accidental import/collection and reduce duplicate helper definitions.\n",
                encoding="utf-8",
            )

    for rel_name in ROOT_SCRATCH_CANDIDATES:
        src = root / rel_name
        dst = quarantine_dir / rel_name
        if not src.exists():
            missing.append(rel_name)
            continue
        moved.append(rel_name)
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))

    manifest = {
        "quarantine_dir": dest_name,
        "moved_count": len(moved),
        "missing_count": len(missing),
        "moved": moved,
        "missing": missing,
    }
    if not dry_run:
        (quarantine_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Quarantine root-level scratch scripts into _scratch_quarantine."
    )
    parser.add_argument("root", nargs="?", default=".", help="Repository root path")
    parser.add_argument(
        "--dest",
        default="_scratch_quarantine",
        help="Quarantine directory name under root (default: _scratch_quarantine)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview moves without modifying files",
    )
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    result = quarantine_scripts(Path(args.root).resolve(), args.dest, args.dry_run)
    print(f"Dry-run: {args.dry_run} | Moved: {result['moved_count']} | Missing: {result['missing_count']}")
    for name in result["moved"]:
        print(f"  MOVE {name} -> {result['quarantine_dir']}/{name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
