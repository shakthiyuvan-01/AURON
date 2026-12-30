"""The assistant's parts stay separate (see core/assistant/__init__.py)."""
import ast
import re
import unittest
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
PARTS = {"speech": "Speech", "listening": "Listening", "chat": "Chat", "background": "Background"}


def _class(path: Path, name: str) -> ast.ClassDef:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)


def _methods(cls: ast.ClassDef) -> set[str]:
    return {n.name for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


CLASSES = {part: _class(CORE / "assistant" / f"{part}.py", name) for part, name in PARTS.items()}
HOST = _class(CORE / "main.py", "JarvisLive")


class AssistantParts(unittest.TestCase):
    def test_no_method_is_defined_twice(self):
        """A second definition would silently replace the first one."""
        seen: dict[str, str] = {}
        for owner, cls in {**CLASSES, "main": HOST}.items():
            for name in _methods(cls):
                self.assertNotIn(name, seen, f"{name} is in both {owner} and {seen.get(name)}")
                seen[name] = owner

    def test_parts_do_not_import_each_other_or_main(self):
        banned = {f"core.assistant.{p}" for p in PARTS} | {"core.main"}
        for part in [*PARTS, "context", "tool_declarations"]:
            tree = ast.parse((CORE / "assistant" / f"{part}.py").read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    names = {node.module, *(f"{node.module}.{a.name}" for a in node.names)}
                elif isinstance(node, ast.Import):
                    names = {a.name for a in node.names}
                else:
                    continue
                self.assertFalse(names & banned, f"{part}.py line {node.lineno}")

    def test_needs_lists_exactly_what_a_part_borrows(self):
        everything = set().union(_methods(HOST), *map(_methods, CLASSES.values()))
        for part, cls in CLASSES.items():
            used = {n.attr for n in ast.walk(cls) if isinstance(n, ast.Attribute)
                    and isinstance(n.value, ast.Name) and n.value.id == "self"}
            borrowed = (used & everything) - _methods(cls)
            needs = re.search(r"Needs:(.*?)\.(?:\s|$)", ast.get_docstring(cls), re.S).group(1)
            listed = set() if needs.strip() == "nothing" else set(re.findall(r"\w+", needs))
            self.assertEqual(listed, borrowed, f"the docstring of {cls.name} is out of date")


if __name__ == "__main__":
    unittest.main()
