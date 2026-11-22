# audit_db_references.py
import os
import ast
import re
from pathlib import Path
from typing import Dict, Set, List, Tuple

class DatabaseEcosystemAuditor(ast.NodeVisitor):
    """AST Visitor that extracts database connection strings and SQL table references from Python code."""

    def __init__(self, filepath: str):
        self.filepath = filepath
        self.db_connections: Set[str] = set()
        self.table_references: Set[str] = set()
        self.sql_keywords_pattern = re.compile(
            r'\b(?:FROM|INTO|UPDATE|JOIN|TABLE)\s+([a-zA-Z_][a-zA-Z0-9_]*)',
            re.IGNORECASE
        )

    def visit_Call(self, node: ast.Call):
        """Detect database connection calls like sqlite3.connect(...) or aiosqlite.connect(...)."""
        if isinstance(node.func, ast.Attribute):
            if node.func.attr == 'connect':
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        self.db_connections.add(arg.value)
                    elif isinstance(arg, ast.Name):
                        self.db_connections.add(f"Variable: {arg.id}")
                for keyword in node.keywords:
                    if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                        self.db_connections.add(keyword.value.value)

        # Also inspect string arguments in general function calls for SQL statements
        for arg in node.args:
            self._extract_tables_from_node(arg)
        for keyword in node.keywords:
            self._extract_tables_from_node(keyword.value)

        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant):
        """Extract table names from standalone string constants containing SQL syntax."""
        if isinstance(node.value, str):
            self._extract_sql_tables(node.value)
        self.generic_visit(node)

    def visit_JoinedStr(self, node: ast.JoinedStr):
        """Extract table names from f-strings containing SQL queries."""
        raw_sql_parts = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                raw_sql_parts.append(value.value)
        combined_sql = "".join(raw_sql_parts)
        if combined_sql:
            self._extract_sql_tables(combined_sql)
        self.generic_visit(node)

    def _extract_sql_tables(self, sql_text: str):
        """Apply regex pattern matching to identify table names following SQL operational keywords."""
        matches = self.sql_keywords_pattern.findall(sql_text)
        for match in matches:
            clean_table = match.lower()
            # Filter out common SQL keywords captured accidentally
            if clean_table not in ('select', 'where', 'set', 'values', 'as', 'on', 'and', 'or', 'not', 'in'):
                self.table_references.add(clean_table)

    def _extract_tables_from_node(self, node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            self._extract_sql_tables(node.value)


def audit_ecosystem():
    workspace = Path.cwd()
    py_files = list(workspace.glob("**/*.py"))

    ecosystem_report: Dict[str, dict] = {}

    print(f"Scanning {len(py_files)} Python source files for database and table references...\n" + "="*70)

    for py_file in py_files:
        # Skip virtual environments or cache folders
        if any(part in py_file.parts for part in ['.venv', 'venv', '__pycache__', '.git', 'genai_py312']):
            continue

        try:
            code_content = py_file.read_text(encoding="utf-8")
            tree = ast.parse(code_content, filename=str(py_file))

            auditor = DatabaseEcosystemAuditor(str(py_file))
            auditor.visit(tree)

            if auditor.db_connections or auditor.table_references:
                rel_path = py_file.relative_to(workspace)
                ecosystem_report[str(rel_path)] = {
                    "connections": sorted(list(auditor.db_connections)),
                    "tables": sorted(list(auditor.table_references))
                }
        except Exception as e:
            # Ignore syntax errors in external or generated scripts
            continue

    # Display structured ecosystem audit results
    for module_path, details in sorted(ecosystem_report.items()):
        print(f"\nModule: {module_path}")
        print(f"  • Database Connections: {details['connections'] if details['connections'] else 'None detected'}")
        print(f"  • Referenced Tables:    {details['tables'] if details['tables'] else 'None detected'}")
    print("\n" + "="*70 + "\nEcosystem Database Reference Audit Complete.")

if __name__ == "__main__":
    audit_ecosystem()
