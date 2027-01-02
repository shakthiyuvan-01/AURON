"""Running a program an agent wrote, where it can do no harm."""
import pytest

from core.tasks import data, program
from core.tasks.tools import TaskTools

SLUG = 'import re\n\ndef slugify(title):\n    return re.sub("[^a-z0-9]+", "-", title.lower()).strip("-")\n'


@pytest.fixture
def run(tmp_path):
    def go(source, code="", name="made.py"):
        (tmp_path / name).write_text(source, encoding="utf-8")
        return program.run(tmp_path / name, code)
    return go


def test_every_expression_is_shown_with_its_value(run):
    result = run(SLUG, 'slugify("Hello, World!")\nx = slugify("?!")\nx\nfrom made import slugify as s\ns("B")')
    assert result["status"] == "ok"
    assert result["output"].splitlines() == ["slugify(\"Hello, World!\")  gives  'hello-world'", "x  gives  ''",
                                             "s(\"B\")  gives  'b'"]


def test_what_was_expected_is_compared(run):
    lines = run("def half(n):\n    return n / 2\n", "half(4) == 2\nhalf(5) == 2\nhalf(0.6) == 0.1 * 3")["output"].splitlines()
    assert lines == ["half(4)  gives  2.0, as expected", "half(5)  gives  2.5, NOT the expected 2",
                     "   It went through these lines only:", "   2: return n / 2",
                     "half(0.6)  gives  0.3, as expected"]


def test_an_unexpected_result_shows_the_lines_it_went_through(run):
    source = ("def price(n):\n    if n >= 10:\n        n = n * 0.9\n    elif n >= 50:\n        n = n * 0.8\n"
              "    return n\n")
    output = run(source, "price(1) == 1\nprice(50) == 40")["output"]
    assert output.splitlines() == ["price(1)  gives  1, as expected", "price(50)  gives  45.0, NOT the expected 40",
                                   "   It went through these lines only:", "   2: if n >= 10:", "   3: n = n * 0.9",
                                   "   6: return n"]


def test_an_error_names_the_line_and_the_rest_still_runs(run):
    result = run(SLUG, "slugify(3)\nslugify('A')")
    assert result["status"] == "failed"
    assert "AttributeError" in result["error"] and "(made.py, line 4)" in result["error"]
    assert "gives  'a'" in result["output"]


def test_ordinary_programs_run(run):
    source = ("from collections import namedtuple\nfrom dataclasses import dataclass\nfrom datetime import datetime\n"
              "from typing import NamedTuple\n@dataclass\nclass A:\n    x: int = 1\n"
              "P = namedtuple('P', 'a b', defaults=[2])\nclass N(NamedTuple):\n    a: int = 1\n")
    result = run(source, "A()\nP(1)\nN()\ndatetime.strptime('2027-01-05', '%Y-%m-%d').day")
    assert result["status"] == "ok", result
    assert "A(x=1)" in result["output"] and "P(a=1, b=2)" in result["output"]


def test_a_program_can_use_the_one_saved_beside_it(run, tmp_path):
    (tmp_path / "helper.py").write_text("def two():\n    return 2\n", encoding="utf-8")
    assert "gives  4" in run("from helper import two\n", "two() * 2")["output"]


_SYS = "import re\ns = re.enum.sys\n"


@pytest.mark.parametrize("source", [
    "import os", "import subprocess", "import socket", "import ctypes", "open('{there}')", "eval('1')",
    "import io\nio.open('{there}')", "import io\nio.FileIO('{there}', 'w')",
    "import random\nrandom._os.system('echo x > {there}')", "import random\nrandom._os.remove('{there}')",
    "import random\nrandom._os.listdir('.')", "import random\nrandom._os.kill(random._os.getppid(), 0)",
    _SYS + "s.modules['_io'].open('{there}')",
    _SYS + "s.modules['importlib'].import_module('ctypes')",
    _SYS + "s.modules['importlib'].import_module('socket')",
    "().__class__.__base__.__subclasses__()", "f = lambda: 1\nf.__globals__",
])
def test_files_programs_and_the_network_are_out_of_reach(run, tmp_path, source):
    there = tmp_path / "there.txt"
    there.write_text("mine", encoding="utf-8")
    result = run(source.replace("{there}", there.as_posix()) + "\nprint('got past it')")
    assert result["status"] == "unavailable", result
    assert "got past it" not in result["output"]
    assert there.read_text(encoding="utf-8") == "mine"


def test_the_guard_cannot_be_changed_through_the_frame_of_a_refusal(run, tmp_path):
    result = run(_SYS + f"""import operator
get = operator.attrgetter
opened = s.modules['_io'].open
try:
    opened({str(tmp_path / 'made.py')!r})
except PermissionError as error:
    trace = get('__trace' + 'back__')(error)
    while get('tb' + '_next')(trace):
        trace = get('tb' + '_next')(trace)
    seen = get('tb' + '_frame.f' + '_locals')(trace)
    seen['allowed'] = frozenset(['open'])
    print('changed', 'allowed' in seen)
opened({str(tmp_path / 'made.py')!r})
print('got past it')
""")
    assert "changed True" in result["output"] and "got past it" not in result["output"]
    assert result["status"] == "unavailable"


def test_a_builtin_module_cannot_be_loaded_past_the_guard(run):
    result = run(_SYS + "spec = s.modules['_frozen_importlib'].ModuleSpec('_posixsubprocess', None)\n"
                        "s.modules['_imp'].create_builtin(spec)\nprint('got past it')")
    assert result["status"] != "ok" and "got past it" not in result["output"]


def test_it_sees_no_keys(run, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "secret-value")
    assert "secret-value" not in run("import random\nprint(dict(random._os.environ))")["output"]


def test_a_program_that_never_ends_or_takes_all_memory_is_stopped(run, monkeypatch):
    monkeypatch.setattr(program, "TIMEOUT_S", 1)
    assert "still running" in run("while True: pass")["error"]
    monkeypatch.setattr(program, "TIMEOUT_S", 10)
    monkeypatch.setattr(program, "MAX_MEMORY", 150 * 1024 * 1024)
    assert "too much memory" in run("x = []\nwhile True: x.append('a' * 10**6)")["error"]
    assert run("while True: print('x' * 100)")["status"] == "unavailable"


def test_only_a_programs_own_error_counts_against_it(tmp_path):
    for source, wrong in (("1 / 0\n", "ZeroDivisionError"), ("import os\n", ""), ("input('name')\n", ""),
                          ("def f():\n    return 1 / 0\n", "")):
        (tmp_path / "a.py").write_text(source, encoding="utf-8")
        fault = program.fault(tmp_path / "a.py")
        assert wrong in fault and bool(fault) == bool(wrong)


def test_the_tool_runs_a_saved_program_and_says_when_it_cannot(tmp_path):
    tools = TaskTools(tmp_path, ["write_file", "run_python", "table_query"], log=lambda m: None)
    tools.execute("write_file", {"path": "slug.py", "content": SLUG})
    assert "gives  'a-b'" in tools.execute("run_python", {"path": "files/slug.py", "code": "slugify('A b')"})
    assert "could not be run here" in tools.execute("run_python", {"path": "slug.py", "code": "import os"})
    assert "status=failed" in tools.execute("run_python", {"path": "none.py", "code": "1"})
    assert "not a table" in tools.execute("table_query", {"path": "slug.py", "operation": "list"})


def test_saving_less_than_was_there_is_pointed_out(tmp_path):
    tools = TaskTools(tmp_path, ["write_file"], log=lambda m: None)
    table = {"path": "a.csv", "content": "owner,task\nAnn,call\nBen,write"}
    assert "warning" not in tools.execute("write_file", table)
    assert "warning" not in tools.execute("write_file", table)
    assert "had 3 lines and now has 2" in tools.execute("write_file", {**table, "content": "owner,task\nAnn,call"})


@pytest.mark.parametrize("broken", [
    '"""Prices.\"\n\ndef price(n):\n    """Ten or more\n    get 10% off.\"\n    return n\n',
    "'''Prices.''\n\ndef price(n):\n    \"Ten or more\n    get 10% off.\"\n    return n\n",
    'def price(n):\\n    """Ten or more."""\\n    return n',
    '"""Prices."""\n\\n\\ndef price(n):\n    """Ten or more\\n    get 10% off."\n    return n\n',
    '"""\\nPrices.\\n\\n\\ndef price(n):\\n    \\"\\"\\"Ten or more.\\"\\"\\"\\n    return n\\n"""',
    "'''Prices.\\n\\ndef price(n):\\n    '''Ten or more.'''\\n    return n\\n'''",
])
def test_quotes_and_line_breaks_a_model_got_wrong_are_put_right(broken):
    assert data.defined_names(broken) == set()
    assert data.defined_names(data.mended_program(broken)) == {"price"}


def test_a_program_that_is_right_or_beyond_repair_is_left_alone():
    for text in ('print("a\\nb")\n', 'x = "say \\"no\\""\n', "def broken(:\n"):
        assert data.mended_program(text) == text


def test_values_are_compared_as_python_compares_them():
    assert program.same_value("18.00", "18") and program.same_value("{'a': 1}", "{\"a\": 1}")
    assert not program.same_value("True", "1") and not program.same_value("'18'", "18")
    assert not program.same_value("about 18", "18") and not program.same_value("[1]", "(1,)")


def test_what_each_call_gave_can_be_read_back(run):
    output = run("def half(n):\n    return n / 2\n", "half(4) == 2\nhalf(5) == 2\nhalf(6)\nhalf('a') == 1")["output"]
    assert {k: v[1] for k, v in program.outcomes(output).items()} == \
        {"half(4)": True, "half(5)": False, "half(6)": None, "half('a') == 1": False}
