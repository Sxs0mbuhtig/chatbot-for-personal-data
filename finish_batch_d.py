#!/usr/bin/env python3
"""Remediate remaining Batch D inconsistencies across km_expressive_engine.py and main.py."""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

ENGINE_FUNCS = [
    "clean_text",
    "strip_lek_to",
    "generate_phonetic_variants",
    "detect_register_and_etymology",
    "digest_input",
    "build_typesense_payload",
]


def _replace_defs(source: str, replacements: dict[str, str]) -> str:
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    spans: list[tuple[int, int, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in replacements:
            start_line = node.decorator_list[0].lineno if node.decorator_list else node.lineno
            end_line = getattr(node, "end_lineno", node.lineno)
            spans.append((start_line - 1, end_line, replacements[node.name]))

    spans.sort(key=lambda item: item[0], reverse=True)
    for start, end, repl in spans:
        lines[start:end] = [repl]

    updated = "".join(lines)
    ast.parse(updated)
    return updated


def patch_km_expressive_engine(path: Path, apply: bool) -> bool:
    if not path.exists():
        return False
    source = path.read_text(encoding="utf-8")
    aliases = ",\n    ".join(f"{name} as _svc_{name}" for name in ENGINE_FUNCS)
    header = f"from services.expressive_engine import (\n    {aliases},\n)\n\n"
    replacements = {
        name: f"def {name}(*args, **kwargs):\n    return _svc_{name}(*args, **kwargs)\n"
        for name in ENGINE_FUNCS
    }
    updated = _replace_defs(source, replacements)
    if "from services.expressive_engine import" not in updated:
        updated = header + updated
        ast.parse(updated)
    if apply and updated != source:
        path.write_text(updated, encoding="utf-8")
    return updated != source


def patch_main(path: Path, apply: bool) -> bool:
    if not path.exists():
        return False
    source = path.read_text(encoding="utf-8")
    replacements = {
        "lifespan": (
            "async def lifespan(app: FastAPI):\n"
            "    async with _telemetry_lifespan(app) as state:\n"
            "        yield state\n"
        ),
        "get_all_translations": (
            "async def get_all_translations(*args, **kwargs):\n"
            "    return _get_all_translations(*args, **kwargs)\n"
        ),
        "export_traces_to_disk": (
            "def export_traces_to_disk(*args, **kwargs):\n"
            "    return _export_traces_to_disk(*args, **kwargs)\n"
        ),
    }
    updated = _replace_defs(source, replacements)
    needed_imports = []
    if "_telemetry_lifespan" in updated and "_telemetry_lifespan" not in source:
        needed_imports.append("from lifecycle.telemetry_lifespan import lifespan as _telemetry_lifespan")
    if "_get_all_translations" in updated and "_get_all_translations" not in source:
        needed_imports.append("from services.multilingual_lexicon import get_all_translations as _get_all_translations")
    if "_export_traces_to_disk" in updated and "_export_traces_to_disk" not in source:
        needed_imports.append("from routers.debug_telemetry import export_traces_to_disk as _export_traces_to_disk")

    if needed_imports:
        updated = "\n".join(needed_imports) + "\n\n" + updated
        ast.parse(updated)
    if apply and updated != source:
        path.write_text(updated, encoding="utf-8")
    return updated != source


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Finish Batch D remediation cleanly.")
    parser.add_argument("root", nargs="?", default=".", help="Repository root")
    parser.add_argument("--apply", action="store_true", help="Write changes to disk")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    root = Path(args.root).resolve()
    mode = "APPLY" if args.apply else "DRY-RUN"

    for label, changed in [
        ("km_expressive_engine.py", patch_km_expressive_engine(root / "km_expressive_engine.py", args.apply)),
        ("main.py", patch_main(root / "main.py", args.apply)),
    ]:
        print(f"[{mode}] {label}: {'modified' if changed else 'no changes needed'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
