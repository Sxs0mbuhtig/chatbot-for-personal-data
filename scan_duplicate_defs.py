#!/usr/bin/env python3
"""Scan Python files for actionable duplicate function/method definitions.

Supports Steps 1-4 of ecosystem hygiene:
1. Filter noisy/boilerplate names (__init__, main) and exclude scratch/build/archive paths.
2. Flag root-level scratch/prototype/assertion scripts (assert*.py, validate_*.py,
   reference_python_*.py, *_router.py, etc.) so they can be quarantined/consolidated.
3. Highlight same-file shadowing (later defs overwriting earlier defs in the same file).
4. Highlight cross-module drift across app/, services/, routers/, and tests/.
"""
from __future__ import annotations

import argparse
import ast
import sys
from collections import defaultdict
from pathlib import Path

DEFAULT_EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "build",
    "dist",
    "target",
    "logs",
    "Audit_history",
    "node_modules",
    "_scratch_quarantine",
    "archive",
}

DEFAULT_IGNORED_NAMES = {"__init__", "main"}

SCRATCH_PREFIXES = (
    "assert",
    "asserting_",
    "validate_",
    "reference_python_",
    "verify_",
    "fixtures_",
)
SCRATCH_SUFFIXES = ("_router.py",)


def is_root_scratch_script(rel_path: str) -> bool:
    p = Path(rel_path)
    if len(p.parts) != 1:
        return False
    name = p.name
    return name.startswith(SCRATCH_PREFIXES) or name.endswith(SCRATCH_SUFFIXES)


def iter_py_files(root: Path, exclude_dirs: set[str]):
    for p in root.rglob("*.py"):
        if any(part in exclude_dirs for part in p.parts):
            continue
        if p.name.endswith(".log"):
            continue
        yield p


def collect_defs(
    root: Path,
    exclude_dirs: set[str],
    ignored_names: set[str],
    include_scratch: bool,
) -> dict[str, list[tuple[str, int]]]:
    defs: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for py_file in sorted(iter_py_files(root, exclude_dirs)):
        rel = str(py_file.relative_to(root))
        if not include_scratch and is_root_scratch_script(rel):
            continue
        try:
            tree = ast.parse(
                py_file.read_text(encoding="utf-8", errors="replace"),
                filename=str(py_file),
            )
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in ignored_names:
                    continue
                defs[node.name].append((rel, node.lineno))
    return {name: locs for name, locs in defs.items() if len(locs) > 1}


def classify_group(locs: list[tuple[str, int]]) -> str:
    by_file: dict[str, list[int]] = defaultdict(list)
    for rel, line in locs:
        by_file[rel].append(line)
    has_same_file_shadow = any(len(lines) > 1 for lines in by_file.values())
    has_scratch = any(is_root_scratch_script(rel) for rel, _ in locs)
    if has_same_file_shadow:
        return "SAME_FILE_SHADOW"
    if has_scratch:
        return "SCRATCH_DRIFT"
    return "CROSS_MODULE_DRIFT"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Find actionable duplicate Python function/method definitions."
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=".",
        help="Repository root path (default: '.')",
    )
    parser.add_argument(
        "--exclude-dir",
        action="append",
        default=[],
        help="Additional directory name to exclude (repeatable)",
    )
    parser.add_argument(
        "--include-ignored-names",
        action="store_true",
        help="Include __init__ and main in output",
    )
    parser.add_argument(
        "--include-scratch",
        action="store_true",
        help="Include root-level scratch/assertion/prototype scripts in duplicate scan",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 if any duplicate definitions are found",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    root = Path(args.root).resolve()
    exclude_dirs = set(DEFAULT_EXCLUDE_DIRS) | set(args.exclude_dir)
    ignored_names = set() if args.include_ignored_names else set(DEFAULT_IGNORED_NAMES)

    dups = collect_defs(
        root=root,
        exclude_dirs=exclude_dirs,
        ignored_names=ignored_names,
        include_scratch=args.include_scratch,
    )

    scratch_candidates = [
        str(p.relative_to(root))
        for p in sorted(iter_py_files(root, exclude_dirs))
        if is_root_scratch_script(str(p.relative_to(root)))
    ]

    grouped: dict[str, list[tuple[str, list[tuple[str, int]]]]] = defaultdict(list)
    for name, locs in sorted(dups.items(), key=lambda item: (-len(item[1]), item[0])):
        grouped[classify_group(locs)].append((name, locs))

    for category in ("SAME_FILE_SHADOW", "CROSS_MODULE_DRIFT", "SCRATCH_DRIFT"):
        items = grouped.get(category, [])
        if not items:
            continue
        print(f"================ {category} ({len(items)}) ================")
        for name, locs in items:
            print(f"=== Duplicate def ({len(locs)}): {name} ===")
            for rel, line in locs:
                print(f"  {rel}:{line}")

    if scratch_candidates and not args.include_scratch:
        print(f"================ ROOT_SCRATCH_CANDIDATES ({len(scratch_candidates)}) ================")
        for rel in scratch_candidates:
            print(f"  {rel}")

    if args.strict and dups:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
