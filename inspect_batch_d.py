#!/usr/bin/env python3
"""Helper script to inspect and plan Batch D (expressive engine, wiretapper, lifespan, routes) duplicates."""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

BATCH_D_NAMES = {
    "clean_text",
    "strip_lek_to",
    "generate_phonetic_variants",
    "detect_register_and_etymology",
    "digest_input",
    "build_typesense_payload",
    "trace_calls",
    "dispatch",
    "export_traces_to_disk",
    "get_all_translations",
    "lifespan",
}


def scan_batch_d(root: Path) -> dict[str, list[tuple[str, int, str]]]:
    found: dict[str, list[tuple[str, int, str]]] = {name: [] for name in sorted(BATCH_D_NAMES)}
    for py_file in sorted(root.rglob("*.py")):
        if any(part.startswith(".") or part in {"_scratch_quarantine", "venv", ".venv", "__pycache__"} for part in py_file.parts):
            continue
        source = py_file.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(source, filename=str(py_file))
        except SyntaxError:
            continue
        rel = str(py_file.relative_to(root))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in BATCH_D_NAMES:
                kind = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                found[node.name].append((rel, node.lineno, kind))
    return {k: v for k, v in found.items() if len(v) > 1}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect Batch D cross-module function duplicates.")
    parser.add_argument("root", nargs="?", default=".", help="Repository root")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    matches = scan_batch_d(Path(args.root).resolve())
    for name, locs in matches.items():
        print(f"=== {name} ({len(locs)}) ===")
        for rel, line, kind in locs:
            print(f"  {rel}:{line} ({kind})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
