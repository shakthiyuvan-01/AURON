"""Runs a program an agent wrote. core/tasks/program.py starts this in a process of its own.

Everything the program may use is imported first. Then an audit hook goes in, which Python
consults before it opens a file, starts a program, uses the network, loads a module or calls
into the system. It refuses whatever is not on a short list, and cannot be taken out again.

Usage: program_child.py FOLDER, with FOLDER/request.json. The answer goes to FOLDER/result.json.
"""
import abc, array, ast, base64, bisect, builtins, calendar, cmath, collections, collections.abc  # noqa: E401
import contextlib, copy, csv, dataclasses, datetime, decimal, enum, fractions, functools  # noqa: E401
import hashlib, heapq, io, itertools, json, math, numbers, operator, pprint, random, re  # noqa: E401
import statistics, string, sys, textwrap, time, types, typing, unicodedata, warnings  # noqa: E401
import __future__
import _strptime
import encodings.ascii, encodings.cp1252, encodings.idna, encodings.latin_1, encodings.utf_8_sig  # noqa: E401,F401

MODULES = {m.__name__: m for m in (
    abc, array, base64, bisect, calendar, cmath, collections, collections.abc, contextlib, copy, csv, dataclasses,
    datetime, decimal, enum, fractions, functools, hashlib, heapq, io, itertools, json, math, numbers, operator,
    pprint, random, re, statistics, string, textwrap, time, types, typing, unicodedata, __future__,
    _strptime)}                                        # datetime.strptime imports it through the program
_MISSING = {"open", "eval", "exec", "compile", "input", "breakpoint", "help", "exit", "quit", "__import__"}
_EVENTS = frozenset({"compile", "exec", "builtins.id", "time.sleep", "array.__new__", "sys._getframe",
                     "sys._getframemodulename", "object.__getattr__", "sys.excepthook", "sys.unraisablehook"})
_HIDDEN = re.compile(r"__(globals|builtins|subclasses|bases|base|mro|code|closure|loader|spec|dict|getattribute|"
                     r"traceback|import)__|(f|tb|gi|cr|ag)_(back|frame|globals|locals|builtins|code|next)")
MAX_OUTPUT = 20_000
REFUSED = "not available: a program runs here without files, network or other programs"


class NotHere(Exception):
    """The program needs something this place does not offer. That says nothing about the program."""


class _Output(io.StringIO):
    def write(self, text):
        if self.tell() + len(text) > MAX_OUTPUT:
            raise NotHere(f"it printed more than {MAX_OUTPUT} characters")
        return super().write(text)


def _guard() -> None:
    # Everything the hook uses is a default argument. A program that gets hold of the hook's
    # frame, from the traceback of a refusal, can then change nothing the next call will use.
    def hook(event, args, allowed=_EVENTS, kind=type, text=str, error=PermissionError,
             reason=REFUSED):
        if event in allowed:
            return
        # dataclass and namedtuple set a name, a docstring or the defaults of what they make.
        if event == "object.__setattr__" and kind(args[1]) is text and args[1] != "__code__":
            return
        raise error(reason)
    for name in [n for n in sys.modules if n.split(".")[0] in ("ctypes", "_ctypes", "_posixsubprocess")]:
        del sys.modules[name]                          # the packaged app loads ctypes before this file runs
    for name in ("create_builtin", "create_dynamic", "exec_builtin", "exec_dynamic"):
        vars(sys.modules["_imp"]).pop(name, None)      # the first loads a module without an audit event
    sys.addaudithook(hook)


class Trail:
    """The lines of the program that one call went through."""
    LIMIT = 200

    def __init__(self, sources: dict[str, str]):
        self.lines = {f"{name}.py": text.splitlines() for name, text in sources.items()}
        self.seen: dict[tuple, None] = {}
        self.on = False

    def __call__(self, frame, event, _arg):
        where = frame.f_code.co_filename
        if not self.on or where not in self.lines or len(self.seen) >= self.LIMIT:
            return None
        if event == "line":
            self.seen[(where, frame.f_lineno)] = None
        return self

    def told(self) -> str:
        if not 0 < len(self.seen) <= 15:
            return ""
        return "\n   It went through these lines only:" + "".join(
            f"\n   {number}: {self.lines[where][number - 1].strip()}" for where, number in self.seen)


class Runner:
    def __init__(self, sources: dict[str, str]):
        self.trail = Trail(sources)
        sys.settrace(self.trail)                       # not allowed any more once the guard is in
        self.sources = sources
        self.loaded: dict[str, types.ModuleType] = {}
        self.names = {k: v for k, v in vars(builtins).items() if k not in _MISSING}
        self.names["__import__"] = self._import
        for name in _MISSING - {"__import__", "exit", "quit"}:
            self.names[name] = functools.partial(self._missing, name)

    @staticmethod
    def _missing(name, *_args, **_kwargs):
        raise NotHere(f"{name}() is {REFUSED}")

    def _import(self, name, globals_=None, locals_=None, fromlist=(), level=0):
        if name in self.sources:
            return self.load(name)
        if level or name not in MODULES:
            raise NotHere(f"the module {name or '.'} is {REFUSED}")
        return MODULES[name] if fromlist else MODULES[name.split(".")[0]]

    def parse(self, text: str, where: str) -> ast.Module:
        tree = ast.parse(text, where)
        for node in ast.walk(tree):
            name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""
            if _HIDDEN.fullmatch(name):
                raise NotHere(f"{name} is {REFUSED}")
        return tree

    def load(self, name: str) -> types.ModuleType:
        if name not in self.loaded:
            module = self.loaded[name] = types.ModuleType(name)
            sys.modules[name] = module                 # dataclasses look their module up
            module.__dict__["__builtins__"] = self.names
            where = f"{name}.py"
            exec(compile(self.parse(self.sources[name], where), where, "exec"), module.__dict__)  # nosec B102  # nosemgrep: exec-detected
        return self.loaded[name]

    def compare(self, code: str, node: ast.Compare, space: dict) -> None:
        """For a line like total(2, 50) == 80: what was given, next to what was expected."""
        sides = [node.left, node.comparators[0]]
        self.trail.seen, self.trail.on = {}, True
        try:
            got = eval(compile(ast.Expression(sides[0]), "code", "eval"), space)  # nosec B307  # nosemgrep: eval-detected
        finally:
            self.trail.on = False
        want = eval(compile(ast.Expression(sides[1]), "code", "eval"), space)  # nosec B307  # nosemgrep: eval-detected
        same = math.isclose(got, want) if isinstance(got, float) and isinstance(want, (int, float)) else got == want
        call, expected = (ast.get_source_segment(code, side) for side in sides)
        print(f"{call}  gives  {got!r}, " + ("as expected" if same else f"NOT the expected {expected}{self.trail.told()}"))

    def try_out(self, code: str, space: dict) -> list[str]:
        """Runs each statement by itself, shows what every expression gives, and
        returns the errors. One that fails does not stop the ones after it."""
        errors = []
        for node in self.parse(code, "code").body:
            shown = (ast.get_source_segment(code, node) or "").strip()
            try:
                if isinstance(node, ast.Expr) and isinstance(node.value, ast.Compare) \
                        and len(node.value.ops) == 1 and isinstance(node.value.ops[0], ast.Eq):
                    self.compare(code, node.value, space)
                elif isinstance(node, ast.Expr):
                    value = eval(compile(ast.Expression(node.value), "code", "eval"), space)  # nosec B307  # nosemgrep: eval-detected
                    if value is not None:
                        print(f"{shown}  gives  {value!r}")
                else:
                    exec(compile(ast.Module([node], []), "code", "exec"), space)  # nosec B102  # nosemgrep: exec-detected
            except NotHere:
                raise
            except PermissionError as error:
                raise NotHere(str(error)) from None
            except BaseException as error:  # noqa: BLE001  the program may raise anything
                errors.append(describe(error))
                print(f"{shown.splitlines()[0] if shown else 'It'}  fails: {errors[-1]}")
        return errors


def describe(error: BaseException) -> str:
    place, trace = "", error.__traceback__
    while trace:
        name = trace.tb_frame.f_code.co_filename
        if name.endswith(".py") and "/" not in name and "\\" not in name:
            place = f" ({name}, line {trace.tb_lineno})"
        trace = trace.tb_next
    if isinstance(error, SyntaxError):
        return f"SyntaxError: {error.msg} ({error.filename}, line {error.lineno})"
    return f"{type(error).__name__}: {error}{place}"[:500]


def main(folder: str) -> None:
    with open(f"{folder}/request.json", encoding="utf-8") as file:
        request = json.load(file)
    warnings.simplefilter("ignore")
    sys.setrecursionlimit(1000)
    output = sys.stdout = sys.stderr = _Output()
    answer = {"status": "ok", "error": ""}
    with open(f"{folder}/result.json", "w", encoding="utf-8") as result:
        runner = Runner(request["sources"])
        _guard()
        try:
            space = runner.load(request["name"]).__dict__
            errors = runner.try_out(request["code"], space) if request["code"] else []
            if errors:
                answer = {"status": "failed", "error": errors[0]}
        except SystemExit:
            pass
        except (NotHere, PermissionError) as error:
            answer = {"status": "unavailable", "error": str(error)}
        except BaseException as error:  # noqa: BLE001
            answer = {"status": "failed", "error": describe(error)}
        json.dump({**answer, "output": output.getvalue()}, result)


if __name__ == "__main__":
    main(sys.argv[1])
