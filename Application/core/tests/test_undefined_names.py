"""Catch names that are used but never imported or defined (NameError at run time).

A missing import only fails when that line runs, and AURON's broad ``except``
blocks can hide it, so look for them in the source instead.
"""
import ast
import builtins
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2]
SKIP = {"tests", "__pycache__", "node_modules", ".venv"}
ALWAYS = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__", "__spec__", "__path__"}


def undefined_names(source: str) -> list[str]:
    """Names read somewhere in the file that nothing in the file ever binds."""
    bound, used = set(ALWAYS), {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load):
                used.setdefault(node.id, node.lineno)
            else:
                bound.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                if a.name == "*":
                    return []          # cannot tell what a star import brings in
                bound.add(a.asname or a.name.split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            bound.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bound.add(node.rest)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            bound.update(node.names)
    return [f"line {line}: {name}" for name, line in used.items() if name not in bound]


class UndefinedNames(unittest.TestCase):
    def test_checker_finds_a_missing_import(self):
        self.assertEqual(undefined_names("def f():\n    return re.sub('a', 'b', 'c')\n"), ["line 2: re"])

    def test_every_name_is_defined(self):
        problems = []
        for path in sorted(APP_ROOT.rglob("*.py")):
            rel = path.relative_to(APP_ROOT)
            if SKIP.intersection(rel.parts):
                continue
            problems += [f"{rel} {p}" for p in undefined_names(path.read_text(encoding="utf-8-sig"))]
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
