# ecosystem_mapper.py
import ast
import json
from pathlib import Path


class DependencyAnalyzer(ast.NodeVisitor):
    def __init__(self, filepath):
        self.filepath = filepath
        self.imports = set()
        self.calls = set()

    def visit_Import(self, node):
        for alias in node.names:
            self.imports.add(alias.name)
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        if node.module:
            self.imports.add(node.module)
        self.generic_visit(node)

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name):
            self.calls.add(node.func.id)
        elif isinstance(node.func, ast.Attribute):
            self.calls.add(node.func.attr)
        self.generic_visit(node)


def scan_ecosystem(root_dir):
    graph = {}
    root_path = Path(root_dir)
    for py_file in root_path.glob("**/*.py"):
        if ".venv" in py_file.parts or "build" in py_file.parts:
            continue
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            analyzer = DependencyAnalyzer(py_file)
            analyzer.visit(tree)
            graph[str(py_file.relative_to(root_path))] = {
                "imports": list(analyzer.imports),
                "calls": list(analyzer.calls),
            }
        except (SyntaxError, UnicodeDecodeError, OSError) as e:
            print(f"Error parsing {py_file}: {e}")
    return graph


if __name__ == "__main__":
    dependency_map = scan_ecosystem(".")
    Path("ecosystem_map.json").write_text(json.dumps(dependency_map, indent=2))
    print("Ecosystem mapping complete. Saved to ecosystem_map.json")
