"""core/ui stays a set of small modules (see core/ui/__init__.py). Reads the source; needs no Qt."""
import ast
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2]
UI = APP / "core" / "ui"
FILES = sorted(UI.rglob("*.py"))
MAX_LINES = 450
WIDGETS = {"HudCanvas": UI / "hud" / "canvas.py", "SettingsOverlay": UI / "settings" / "overlay.py",
           "MainWindow": UI / "window" / "main_window.py"}
QT_EVENTS = {"paintEvent", "resizeEvent", "eventFilter", "closeEvent", "enterEvent", "leaveEvent"}


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


CLASSES = {n.name: n for f in FILES for n in _tree(f).body if isinstance(n, ast.ClassDef)}


def _methods(cls: ast.ClassDef) -> set[str]:
    return {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}


def _parts(widget: str) -> list[str]:
    return [b.id for b in CLASSES[widget].bases if b.id in CLASSES]


def _imports(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.ImportFrom):
            found |= {node.module, *(f"{node.module}.{a.name}" for a in node.names)}
        elif isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
    return found


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(UI).as_posix())
def test_no_module_grows_back_into_a_monolith(path):
    lines = len(path.read_text(encoding="utf-8").splitlines())
    assert lines <= MAX_LINES, f"{path.name} has {lines} lines: split it by responsibility"
    assert ast.get_docstring(_tree(path)), f"{path.name} does not say what it is for"


@pytest.mark.parametrize("widget", WIDGETS)
def test_no_method_is_defined_twice(widget):
    """A second definition would silently replace the first one."""
    seen = {}
    for owner in [widget, *_parts(widget)]:
        for name in _methods(CLASSES[owner]):
            assert name not in seen, f"{name} is in both {owner} and {seen.get(name)}"
            seen[name] = owner


@pytest.mark.parametrize("widget", WIDGETS)
def test_needs_lists_exactly_what_a_part_borrows(widget):
    everything = set().union(*(_methods(CLASSES[c]) for c in [widget, *_parts(widget)]))
    assert _parts(widget)
    for part in _parts(widget):
        cls = CLASSES[part]
        used = {n.attr for n in ast.walk(cls) if isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name) and n.value.id == "self"}
        needs = re.search(r"Needs:(.*?)\.(?:\s|$)", ast.get_docstring(cls), re.S).group(1)
        listed = set() if needs.strip() == "nothing" else set(re.findall(r"\w+", needs))
        assert listed == (used & everything) - _methods(cls), f"the docstring of {part} is out of date"


@pytest.mark.parametrize("widget", WIDGETS)
def test_parts_stay_plain_classes_that_do_not_know_each_other(widget):
    folder = WIDGETS[widget].parent
    own = {f"core.ui.{folder.name}.{f.stem}" for f in folder.glob("*.py")}
    for part in _parts(widget):
        path = next(f for f in FILES if part in {getattr(n, "name", "") for n in _tree(f).body})
        assert not CLASSES[part].bases, f"{part} must not be a widget itself"
        assert not _methods(CLASSES[part]) & QT_EVENTS, f"Qt events belong on {widget}, not {part}"
        assert not _imports(path) & own, f"{path.name} imports another part of {widget}"


def test_only_the_app_module_makes_the_application():
    makers = [f.name for f in FILES for n in ast.walk(_tree(f))
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "QApplication"]
    assert makers == ["app.py"]


def test_everything_imported_from_core_ui_is_there():
    """The names other modules take from the package, however the package is arranged inside."""
    exported = {a.asname or a.name for n in _tree(UI / "__init__.py").body
                if isinstance(n, ast.ImportFrom) for a in n.names}
    for path in APP.rglob("*.py"):
        if UI in path.parents or "tests" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "core.ui":
                missing = {a.name for a in node.names} - exported
                assert not missing, f"{path.relative_to(APP)} line {node.lineno}: {missing}"
