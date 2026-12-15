from __future__ import annotations

import argparse
import ast
import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("km_lexicon.audit_db_references")

_SQL_TABLE_RE = re.compile(
    r"\b(?:FROM|INTO|UPDATE|JOIN|TABLE)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
    re.IGNORECASE,
)

_SQL_NOISE_KEYWORDS: frozenset[str] = frozenset(
    {
        "select",
        "where",
        "set",
        "values",
        "as",
        "on",
        "and",
        "or",
        "not",
        "in",
        "null",
        "true",
        "false",
        "exists",
    },
)

_IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "genai_py312",
        "__pycache__",
        ".ruff_cache",
        ".pytest_cache",
        ".mypy_cache",
        "node_modules",
        "dist",
        "build",
    },
)


@dataclass(frozen=True)
class ModuleAuditEntry:
    """Extracted database connections and SQL table references for a single module."""

    connections: list[str]
    tables: list[str]

    def to_dict(self) -> dict[str, list[str]]:
        return {
            "connections": self.connections,
            "tables": self.tables,
        }


class DatabaseEcosystemAuditor(ast.NodeVisitor):
    """AST visitor that extracts database connection targets and SQL table references."""

    def __init__(self, filepath: str) -> None:
        self.filepath = filepath
        self.db_connections: set[str] = set()
        self.table_references: set[str] = set()

    def visit_Call(self, node: ast.Call) -> None:
        """Detect database connection calls and SQL strings in call arguments."""
        if isinstance(node.func, ast.Attribute) and node.func.attr == "connect":
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    self.db_connections.add(arg.value)
                elif isinstance(arg, ast.Name):
                    self.db_connections.add(f"Variable: {arg.id}")
            for keyword in node.keywords:
                if isinstance(keyword.value, ast.Constant) and isinstance(
                    keyword.value.value,
                    str,
                ):
                    self.db_connections.add(keyword.value.value)

        for arg in node.args:
            self._extract_tables_from_node(arg)
        for keyword in node.keywords:
            self._extract_tables_from_node(keyword.value)

        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        """Extract table names from standalone string constants containing SQL syntax."""
        if isinstance(node.value, str):
            self._extract_sql_tables(node.value)
        self.generic_visit(node)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        """Extract table names from f-strings containing SQL queries."""
        raw_sql_parts = [
            value.value
            for value in node.values
            if isinstance(value, ast.Constant) and isinstance(value.value, str)
        ]
        if raw_sql_parts:
            self._extract_sql_tables("".join(raw_sql_parts))
        self.generic_visit(node)

    def _extract_sql_tables(self, sql_text: str) -> None:
        """Identify candidate table names following SQL operational keywords."""
        for match in _SQL_TABLE_RE.findall(sql_text):
            clean_table = match.lower()
            if clean_table not in _SQL_NOISE_KEYWORDS:
                self.table_references.add(clean_table)

    def _extract_tables_from_node(self, node: ast.AST) -> None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            self._extract_sql_tables(node.value)


def _iter_python_files(root: Path) -> list[Path]:
    """Collect Python files under `root` while pruning ignored directories in-place."""
    collected: list[Path] = []
    for current_dir, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if d not in _IGNORED_DIRS and not d.startswith(".tox")
        )
        for filename in sorted(filenames):
            if filename.endswith(".py"):
                collected.append(Path(current_dir) / filename)
    return collected


def audit_ecosystem(
    root_dir: Path | None = None,
    *,
    emit_report: bool = True,
) -> dict[str, dict[str, list[str]]]:
    """Scan Python source files in the workspace for DB connections and SQL tables."""
    workspace = (root_dir or Path.cwd()).resolve()
    py_files = _iter_python_files(workspace)
    ecosystem_report: dict[str, dict[str, list[str]]] = {}

    if emit_report:
        logger.info(
            "Scanning %d Python source files for database and table references...",
            len(py_files),
        )

    for py_file in py_files:
        try:
            code_content = py_file.read_text(encoding="utf-8")
            tree = ast.parse(code_content, filename=str(py_file))
        except (SyntaxError, UnicodeDecodeError, OSError) as err:
            logger.debug("Skipping unreadable or non-AST file '%s': %s", py_file, err)
            continue

        auditor = DatabaseEcosystemAuditor(str(py_file))
        auditor.visit(tree)

        if auditor.db_connections or auditor.table_references:
            rel_path = py_file.relative_to(workspace).as_posix()
            entry = ModuleAuditEntry(
                connections=sorted(auditor.db_connections),
                tables=sorted(auditor.table_references),
            )
            ecosystem_report[rel_path] = entry.to_dict()

    if emit_report:
        for module_path, details in sorted(ecosystem_report.items()):
            conns = details["connections"] or "None detected"
            tables = details["tables"] or "None detected"
            logger.info("Module: %s", module_path)
            logger.info("  • Database Connections: %s", conns)
            logger.info("  • Referenced Tables:    %s", tables)
        logger.info("Ecosystem Database Reference Audit Complete.")

    return ecosystem_report


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Audit Python modules for DB connections and SQL table references.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Repository root directory to scan (defaults to current working directory).",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write the JSON audit report.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    report = audit_ecosystem(root_dir=args.root, emit_report=True)

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        logger.info("Wrote JSON audit report to %s", args.json_out)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
