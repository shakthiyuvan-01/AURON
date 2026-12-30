"""Checking a code project."""
import shutil

import pytest

from actions.project_check import project_check


@pytest.fixture
def project(tmp_path):
    (tmp_path / "requirements.txt").write_text("Flask>=3\npytest\n")
    (tmp_path / "app.py").write_text("def total(a, b):\n    return a + b\n")
    (tmp_path / "test_app.py").write_text("from app import total\n\n\ndef test_total():\n    assert total(1, 2) == 3\n")
    return tmp_path


def test_a_healthy_project(project):
    said = project_check({"path": str(project), "run_tests": True})
    assert "Python with Flask" in said and "no syntax or static problems" in said and "all passed" in said


def test_failing_tests_are_named(project):
    (project / "app.py").write_text("def total(a, b):\n    return a - b\n")
    assert "test_app.py::test_total" in project_check({"path": str(project), "run_tests": True})


@pytest.mark.parametrize("name, text, said", [
    ("bad.py", "def f(:\n", "line 1"), ("twice.py", "def f(): pass\ndef f(): pass\n", "replaces the one on line 1"),
    ("data.json", "{oops", "data.json"), ("merge.py", "a = 1\n<<<<<<< HEAD\n", "line 2: an unfinished merge"),
])
def test_problems_are_found_without_running_anything(project, name, text, said):
    (project / name).write_text(text)
    assert said in project_check({"path": str(project)})


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_javascript(project):
    (project / "ok.js").write_text("import x from 'x';\nexport default x;\n")
    (project / "bad.js").write_text("const a = ;\n")
    said = project_check({"path": str(project)})
    assert "bad.js: line 1" in said and "ok.js" not in said
