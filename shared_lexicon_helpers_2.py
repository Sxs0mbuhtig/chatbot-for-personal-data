#!/usr/bin/env python3
"""Consolidate remaining Batch B & C duplicate definitions onto shared_lexicon_helpers.py."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

TOP_LEVEL_REPLACEMENTS: dict[str, dict[str, str]] = {
    "ingest_omnisense.py": {
        "clean_khmer": (
            "from shared_lexicon_helpers import clean_khmer_text\n\n"
            "def clean_khmer(text: str) -> str:\n"
            "    return clean_khmer_text(text, strip_punctuation=False)\n"
        )
    },
    "ingest_typesense.py": {
        "clean_khmer": (
            "from shared_lexicon_helpers import clean_khmer_text\n\n"
            "def clean_khmer(text: str) -> str:\n"
            "    return clean_khmer_text(text, strip_punctuation=False)\n"
        )
    },
    "services/formatting.py": {
        "clean_khmer": (
            "from shared_lexicon_helpers import clean_khmer_text, format_lexicon_document\n\n"
            "def clean_khmer(text: str) -> str:\n"
            "    return clean_khmer_text(text, strip_punctuation=False)\n"
        ),
        "format_document": (
            "def format_document(doc: dict) -> dict:\n"
            "    return format_lexicon_document(doc)\n"
        ),
    },
    "utils/formatting.py": {
        "clean_khmer": (
            "from shared_lexicon_helpers import clean_khmer_text, format_lexicon_document\n\n"
            "def clean_khmer(text: str) -> str:\n"
            "    return clean_khmer_text(text, strip_punctuation=False)\n"
        ),
        "format_document": (
            "def format_document(doc: dict) -> dict:\n"
            "    return format_lexicon_document(doc)\n"
        ),
    },
    "khmer_normalizer.py": {
        "sanitize_khmer_punctuation": (
            "from shared_lexicon_helpers import (\n"
            "    normalize_khmer_orthography_canonical,\n"
            "    sanitize_khmer_punctuation_canonical,\n"
            ")\n\n"
            "def sanitize_khmer_punctuation(text: str) -> str:\n"
            "    return sanitize_khmer_punctuation_canonical(text)\n"
        ),
        "normalize_khmer_orthography": (
            "def normalize_khmer_orthography(text: str) -> str:\n"
            "    return normalize_khmer_orthography_canonical(text)\n"
        ),
    },
    "process_unmatched_logs.py": {
        "hash_user_ip": (
            "from shared_lexicon_helpers import hash_user_ip as _shared_hash_user_ip\n\n"
            "def hash_user_ip(ip: str) -> str:\n"
            "    return _shared_hash_user_ip(ip)\n"
        )
    },
    "query_telemetry.py": {
        "hash_user_ip": (
            "from shared_lexicon_helpers import (\n"
            "    hash_user_ip as _shared_hash_user_ip,\n"
            "    load_json_dict,\n"
            "    save_json_dict,\n"
            ")\n\n"
            "def hash_user_ip(ip: str) -> str:\n"
            "    return _shared_hash_user_ip(ip)\n"
        ),
        "_load_json": (
            "def _load_json(filepath):\n    return load_json_dict(filepath)\n"
        ),
        "_save_json": (
            "def _save_json(filepath, data):\n    save_json_dict(filepath, data)\n"
        ),
    },
}


def replace_top_level_defs(
    file_path: Path, func_replacements: dict[str, str], apply: bool
) -> list[str]:
    source = file_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(file_path))
    lines = source.splitlines(keepends=True)

    spans: list[tuple[int, int, str, str]] = []
    for node in tree.body:
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in func_replacements
        ):
            start = node.lineno - 1
            end = getattr(node, "end_lineno", node.lineno)
            spans.append((start, end, node.name, func_replacements[node.name]))

    if not spans:
        return []

    for start, end, _, replacement in sorted(
        spans, key=lambda item: item[0], reverse=True
    ):
        lines[start:end] = [replacement]

    updated = "".join(lines)
    ast.parse(updated, filename=str(file_path))
    if apply:
        file_path.write_text(updated, encoding="utf-8")
    return [f"{file_path}:{s + 1}-{e} ({name})" for s, e, name, _ in spans]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Replace duplicate top-level Batch B/C functions."
    )
    parser.add_argument("root", nargs="?", default=".", help="Repository root")
    parser.add_argument("--apply", action="store_true", help="Write changes to disk")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    root = Path(args.root).resolve()

    mode = "APPLY" if args.apply else "DRY-RUN"
    total = 0
    for rel_path, mapping in TOP_LEVEL_REPLACEMENTS.items():
        target = root / rel_path
        if not target.exists():
            print(f"[{mode}] SKIP (missing): {rel_path}")
            continue
        changed = replace_top_level_defs(target, mapping, apply=args.apply)
        for item in changed:
            total += 1
            print(f"[{mode}] REPLACED {item}")
    print(f"Summary ({mode}): {total} top-level function(s) processed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
