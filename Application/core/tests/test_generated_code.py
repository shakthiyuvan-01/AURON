"""Running a script the AI wrote."""
import pytest

from core import generated_code
from core.providers import AI


@pytest.fixture
def reply(monkeypatch):
    def use(text):
        monkeypatch.setattr(AI, "generate", lambda *a, **k: text)
    return use


def test_output_of_the_script_comes_back(reply):
    reply("Here:\n```python\nprint(6 * 7)\n```\nDone.")
    assert generated_code.run_generated_code("x") == "42"


def test_a_failing_script_is_reported(reply):
    reply("raise ValueError('nope')")
    result = generated_code.run_generated_code("x")
    assert result.startswith("The code failed.") and "nope" in result


def test_invalid_python_is_not_run(reply, monkeypatch):
    monkeypatch.setattr(generated_code, "run_script", lambda code: pytest.fail("ran"))
    reply("Sorry, I can't do that.")
    assert "not valid Python" in generated_code.run_generated_code("x")


def test_the_script_does_not_see_keys(reply, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "secret-value")
    reply("import os; print(os.environ.get('GEMINI_API_KEY'))")
    assert generated_code.run_generated_code("x") == "None"


def test_a_script_that_never_ends_is_stopped(reply, monkeypatch):
    monkeypatch.setattr(generated_code, "TIMEOUT_S", 1)
    reply("while True: pass")
    assert "stopped it" in generated_code.run_generated_code("x")
