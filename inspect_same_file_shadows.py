#!/usr/bin/env python3
"""Inspect SAME_FILE_SHADOW targets in a repository to plan safe deduplication/renaming."""
from __future__ import annotations

import argparse
import ast
import sys
from collections import defaultdict
from pathlib import Path

SHADOW_TARGETS: dict[str, set[str]] = {
    "services/expressive_engine.py": {"register"},
    "app/repositories/lexicon_repository.py": {"search_entries", "upsert_entry"},
    "services/batch_evaluator.py": {"evaluate_batch"},
    "tests/test_fixtures_guard.py": {"test_shared_fixture_matches_openapi_schema"},
}


def inspect_file(path: Path, target_names: set[str]) -> dict[str, list[dict]]:
    source = path.read_text(encoding="utf-8", errors="replace")
    lines = source.splitlines()
    tree = ast.parse(source, filename=str(path))
    findings: dict[str, list[dict]] = defaultdict(list)

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in target_names:
            args = [a.arg for a in node.args.args]
            end_lineno = getattr(node, "end_lineno", node.lineno)
            preview = " | ".join(line.strip() for line in lines[node.lineno - 1 : min(end_lineno, node.lineno + 3)])
            findings[node.name].append(
                {
                    "kind": type(node).__name__,
                    "lineno": node.lineno,
                    "end_lineno": end_lineno,
                    "args": args,
                    "preview": preview[:180],
                }
            )
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect same-file shadowed functions/methods.")
    parser.add_argument("root", nargs="?", default=".", help="Repository root path")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    root = Path(args.root).resolve()

    for rel_file, names in SHADOW_TARGETS.items():
        fpath = root / rel_file
        print(f"=== {rel_file} ===")
        if not fpath.exists():
            print("  (file not found)")
            continue
        findings = inspect_file(fpath, names)
        for fname, occurrences in findings.items():
            print(f"  [{fname}] ({len(occurrences)} defs):")
            for occ in occurrences:
                print(
                    f"    - L{occ['lineno']}-L{occ['end_lineno']} ({occ['kind']}) "
                    f"args={occ['args']} -> {occ['preview']}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
