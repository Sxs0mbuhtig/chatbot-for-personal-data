#!/usr/bin/env python3
"""Granular scanner for actionable duplicate Python function/method definitions.

Capabilities:
1. Walks AST with scope tracking (module-level functions, class methods, nested
   functions/methods) and records exact start/end line spans, signature/args,
   decorator context, and `file:line:col` coordinates.
2. Filters noisy/boilerplate names (`__init__`, `main`, and configurable names)
   and excludes scratch/build/archive directories.
3. Classifies duplicate definitions into actionable categories:
   - `SAME_FILE_SHADOW`: later def in same file/scope overwrites an earlier one
     (just like `record_breaker_success` being overwritten in `circuit_breaker.py`).
   - `CROSS_MODULE_DRIFT`: same symbol name defined across multiple modules.
   - `SCRATCH_DRIFT`: involves root-level scratch/prototype/assertion scripts.
4. Supports JSON output (`--json`), line-range/sed-friendly filtering (`--shadow-only`,
   `--min-count`, `--category`, `--name-pattern`), and optional `sed` / `grep`
   remediation hints (`--show-hints`).
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import re
import sys
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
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


@dataclass(frozen=True)
class DefOccurrence:
    name: str
    kind: str  # "def" | "async_def" | "method" | "async_method" | "nested_def" | "nested_async_def"
    file: str
    line: int
    end_line: int
    col: int
    scope: str
    signature: str
    decorators: tuple[str, ...]
    is_scratch: bool

    @property
    def loc_colon(self) -> str:
        return f"{self.file}:{self.line}"

    @property
    def span_colon(self) -> str:
        return f"{self.file}:{self.line}-{self.end_line}"

    @property
    def coords(self) -> str:
        return f"{self.file}:{self.line}:{self.col}"


def is_root_scratch_script(rel_path: str) -> bool:
    p = Path(rel_path)
    if len(p.parts) != 1:
        return False
    name = p.name
    return name.startswith(SCRATCH_PREFIXES) or name.endswith(SCRATCH_SUFFIXES)


def iter_py_files(root: Path, exclude_dirs: set[str]) -> Iterable[Path]:
    for p in root.rglob("*.py"):
        if any(part in exclude_dirs for part in p.parts):
            continue
        if p.name.endswith(".log"):
            continue
        yield p


def _format_arg(arg: ast.arg) -> str:
    if arg.annotation is not None:
        return f"{arg.arg}: {ast.unparse(arg.annotation)}"
    return arg.arg


def _format_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args = node.args
    parts: list[str] = []

    pos_only = [_format_arg(a) for a in args.posonlyargs]
    if pos_only:
        parts.extend(pos_only)
        parts.append("/")

    regular = [_format_arg(a) for a in args.args]
    defaults = list(args.defaults)
    num_defaults = len(defaults)
    for idx, arg_str in enumerate(regular):
        default_idx = idx - (len(regular) - num_defaults)
        if default_idx >= 0 and defaults[default_idx] is not None:
            parts.append(f"{arg_str}={ast.unparse(defaults[default_idx])}")
        else:
            parts.append(arg_str)

    if args.vararg is not None:
        parts.append(f"*{_format_arg(args.vararg)}")
    elif args.kwonlyargs:
        parts.append("*")

    for kw_arg, kw_default in zip(args.kwonlyargs, args.kw_defaults):
        kw_str = _format_arg(kw_arg)
        if kw_default is not None:
            parts.append(f"{kw_str}={ast.unparse(kw_default)}")
        else:
            parts.append(kw_str)

    if args.kwarg is not None:
        parts.append(f"**{_format_arg(args.kwarg)}")

    prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
    ret = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    return f"{prefix}{node.name}({', '.join(parts)}){ret}"


def _extract_decorators(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> tuple[str, ...]:
    out: list[str] = []
    for dec in node.decorator_list:
        try:
            out.append(f"@{ast.unparse(dec)}")
        except (AttributeError, RecursionError, TypeError, ValueError):
            out.append("@<decorator>")
    return tuple(out)


class _ScopedDefVisitor(ast.NodeVisitor):
    def __init__(
        self, rel_path: str, is_scratch: bool, ignored_names: set[str]
    ) -> None:
        self.rel_path = rel_path
        self.is_scratch = is_scratch
        self.ignored_names = ignored_names
        self.scope_stack: list[tuple[str, str]] = []  # (kind, name)
        self.occurrences: list[DefOccurrence] = []

    def _current_scope(self) -> str:
        if not self.scope_stack:
            return "<module>"
        return ".".join(name for _, name in self.scope_stack)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope_stack.append(("class", node.name))
        self.generic_visit(node)
        self.scope_stack.pop()

    def _handle_func(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef, is_async: bool
    ) -> None:
        parent_kind = self.scope_stack[-1][0] if self.scope_stack else "module"
        if parent_kind == "class":
            kind = "async_method" if is_async else "method"
        elif parent_kind in ("function", "async_function"):
            kind = "nested_async_def" if is_async else "nested_def"
        else:
            kind = "async_def" if is_async else "def"

        if node.name not in self.ignored_names:
            scope = self._current_scope()
            end_line = node.end_lineno if node.end_lineno is not None else node.lineno
            self.occurrences.append(
                DefOccurrence(
                    name=node.name,
                    kind=kind,
                    file=self.rel_path,
                    line=node.lineno,
                    end_line=end_line,
                    col=node.col_offset + 1,
                    scope=scope,
                    signature=_format_signature(node),
                    decorators=_extract_decorators(node),
                    is_scratch=self.is_scratch,
                )
            )

        func_kind = "async_function" if is_async else "function"
        self.scope_stack.append((func_kind, node.name))
        self.generic_visit(node)
        self.scope_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._handle_func(node, is_async=False)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._handle_func(node, is_async=True)


def collect_defs(
    root: Path,
    exclude_dirs: set[str],
    ignored_names: set[str],
    include_scratch: bool,
) -> dict[str, list[DefOccurrence]]:
    grouped_by_name: dict[str, list[DefOccurrence]] = defaultdict(list)
    for py_file in sorted(iter_py_files(root, exclude_dirs)):
        rel = str(py_file.relative_to(root))
        scratch = is_root_scratch_script(rel)
        if not include_scratch and scratch:
            continue
        try:
            source = py_file.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(source, filename=str(py_file))
        except SyntaxError:
            continue

        visitor = _ScopedDefVisitor(
            rel_path=rel,
            is_scratch=scratch,
            ignored_names=ignored_names,
        )
        visitor.visit(tree)
        for occ in visitor.occurrences:
            grouped_by_name[occ.name].append(occ)

    return {name: occs for name, occs in grouped_by_name.items() if len(occs) > 1}


def classify_group(occs: list[DefOccurrence]) -> str:
    by_file_scope: dict[tuple[str, str], list[DefOccurrence]] = defaultdict(list)
    for occ in occs:
        by_file_scope[(occ.file, occ.scope)].append(occ)

    has_same_scope_shadow = any(len(items) > 1 for items in by_file_scope.values())
    has_scratch = any(occ.is_scratch for occ in occs)

    if has_same_scope_shadow:
        return "SAME_FILE_SHADOW"
    if has_scratch:
        return "SCRATCH_DRIFT"
    return "CROSS_MODULE_DRIFT"


def _matches_filter(
    name: str,
    occs: list[DefOccurrence],
    category: str,
    min_count: int,
    shadow_only: bool,
    name_glob: str | None,
    name_regex: re.Pattern[str] | None,
    file_glob: str | None,
) -> bool:
    if len(occs) < min_count:
        return False
    group_cat = classify_group(occs)
    if category != "ALL" and group_cat != category:
        return False
    if shadow_only and group_cat != "SAME_FILE_SHADOW":
        return False
    if name_glob and not fnmatch.fnmatchcase(name, name_glob):
        return False
    if name_regex and not name_regex.search(name):
        return False
    return not (
        file_glob and not any(fnmatch.fnmatchcase(o.file, file_glob) for o in occs)
    )


def _print_remediation_hints(name: str, occs: list[DefOccurrence]) -> None:
    by_file_scope: dict[tuple[str, str], list[DefOccurrence]] = defaultdict(list)
    for occ in occs:
        by_file_scope[(occ.file, occ.scope)].append(occ)

    for (rel_file, scope), items in by_file_scope.items():
        if len(items) > 1:
            earlier = items[:-1]
            latest = items[-1]
            earlier_lines = ", ".join(f"{o.line}-{o.end_line}" for o in earlier)
            print(
                f"      [shadow] {rel_file} ({scope}): lines {earlier_lines} shadowed by "
                f"line {latest.line}-{latest.end_line}"
            )
            print(
                f"      [sed-check] sed -n '{earlier[0].line},{latest.end_line}p' {rel_file}"
            )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Granular scanner for duplicate Python function/method definitions."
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
        "--category",
        choices=("ALL", "SAME_FILE_SHADOW", "CROSS_MODULE_DRIFT", "SCRATCH_DRIFT"),
        default="ALL",
        help="Filter duplicate groups by category (default: ALL)",
    )
    parser.add_argument(
        "--shadow-only",
        action="store_true",
        help="Show only groups where a definition shadows an earlier definition in the same file/scope",
    )
    parser.add_argument(
        "--min-count",
        type=int,
        default=2,
        help="Minimum number of occurrences required to report a duplicate name (default: 2)",
    )
    parser.add_argument(
        "--name-glob",
        default=None,
        help="Filter definition names with a glob pattern (e.g. 'record_*' or 'test_*')",
    )
    parser.add_argument(
        "--name-regex",
        default=None,
        help="Filter definition names with a regular expression",
    )
    parser.add_argument(
        "--file-glob",
        default=None,
        help="Filter groups that have at least one occurrence matching file glob (e.g. 'app/*.py')",
    )
    parser.add_argument(
        "--show-hints",
        action="store_true",
        help="Print line spans and sed inspection commands for same-file shadow definitions",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit structured JSON report for batch scripting",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 if any matching duplicate definitions are found",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    root = Path(args.root).resolve()
    exclude_dirs = set(DEFAULT_EXCLUDE_DIRS) | set(args.exclude_dir)
    ignored_names = set() if args.include_ignored_names else set(DEFAULT_IGNORED_NAMES)
    name_regex = re.compile(args.name_regex) if args.name_regex else None

    raw_dups = collect_defs(
        root=root,
        exclude_dirs=exclude_dirs,
        ignored_names=ignored_names,
        include_scratch=args.include_scratch,
    )

    filtered_dups: dict[str, list[DefOccurrence]] = {
        name: occs
        for name, occs in raw_dups.items()
        if _matches_filter(
            name=name,
            occs=occs,
            category=args.category,
            min_count=args.min_count,
            shadow_only=args.shadow_only,
            name_glob=args.name_glob,
            name_regex=name_regex,
            file_glob=args.file_glob,
        )
    }

    scratch_candidates = [
        str(p.relative_to(root))
        for p in sorted(iter_py_files(root, exclude_dirs))
        if is_root_scratch_script(str(p.relative_to(root)))
    ]

    grouped: dict[str, list[tuple[str, list[DefOccurrence]]]] = defaultdict(list)
    for name, occs in sorted(
        filtered_dups.items(), key=lambda item: (-len(item[1]), item[0])
    ):
        grouped[classify_group(occs)].append((name, occs))

    if args.as_json:
        payload = {
            "root": str(root),
            "total_duplicate_symbols": len(filtered_dups),
            "categories": {
                cat: [
                    {
                        "name": name,
                        "count": len(occs),
                        "occurrences": [asdict(o) for o in occs],
                    }
                    for name, occs in items
                ]
                for cat, items in grouped.items()
            },
            "root_scratch_candidates": scratch_candidates
            if not args.include_scratch
            else [],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        category_order = (
            ("SAME_FILE_SHADOW", "CROSS_MODULE_DRIFT", "SCRATCH_DRIFT")
            if args.category == "ALL"
            else (args.category,)
        )
        for category in category_order:
            items = grouped.get(category, [])
            if not items:
                continue
            print(f"================ {category} ({len(items)}) ================")
            for name, occs in items:
                print(f"=== Duplicate def ({len(occs)}): {name} ===")
                for occ in occs:
                    dec_prefix = (
                        f"{' '.join(occ.decorators)} " if occ.decorators else ""
                    )
                    print(
                        f"  {occ.file}:{occ.line}-{occ.end_line} (col {occ.col}) "
                        f"[{occ.kind} in {occ.scope}] {dec_prefix}{occ.signature}"
                    )
                if args.show_hints:
                    _print_remediation_hints(name, occs)

        if (
            scratch_candidates
            and not args.include_scratch
            and args.category in ("ALL", "SCRATCH_DRIFT")
        ):
            print(
                f"================ ROOT_SCRATCH_CANDIDATES ({len(scratch_candidates)}) ================"
            )
            for rel in scratch_candidates:
                print(f"  {rel}")

    if args.strict and filtered_dups:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
