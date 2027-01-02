"""What a background agent may do: read, search, calculate, and write in its own folder.

An agent gets the tools its profile names and no others. None of them reaches the
user's computer: run_python gives a program no files, network or other programs. And an agent that can read the web never gets the user's memory,
because a page could talk it into passing that on.

Every call goes through core/tool_registry.py, which checks the arguments,
applies the timeout and writes one line per call to the task's tool_log.jsonl.
"""
from __future__ import annotations

from importlib import import_module
from pathlib import Path

from core import outcome
from core.safe_paths import inside as _inside
from core.tasks import data
from core.tool_registry import READ, WORKSPACE, ToolRegistry, ToolSpec

_WEB_TOOLS = {"search_web", "web_search", "fetch_page"}
# Tools of the live assistant that are safe here too: the module that holds each.
_SHARED = {"web_search": "actions.web_search", "file_processor": "actions.file_processor"}
_MAX_FILE = 2_000_000
# Small models that are told to inform the user do just that, and give up the task.
_TRY_AGAIN = "It did not happen, and only you see this message. Correct the call, or do it another way."

_CORRECT_IT = ("\nYou wrote the expected values yourself, so they can be wrong too. Say in one sentence what the task's "
               "rules give. If an expected value is wrong, run it again with the right one. If the program is wrong "
               "and is yours, call write_file now with all of it, corrected.")

# name: (risk, timeout in seconds, retries)
_POLICY = {
    "search_web": (READ, 60, 1), "web_search": (READ, 120, 1), "fetch_page": (READ, 120, 1),
    "recall_memory": (READ, 30, 0), "read_file": (READ, 30, 0), "list_files": (READ, 30, 0),
    "table_query": (READ, 60, 0), "calculate": (READ, 10, 0), "run_python": (READ, 60, 0),
    "notes": (WORKSPACE, 30, 0), "write_file": (WORKSPACE, 30, 0), "file_processor": (WORKSPACE, 300, 0),
}

_DECLS = {
    "search_web": {
        "name": "search_web",
        "description": ("Search the web. Gives titles, addresses and short extracts. An extract is only a hint: "
                        "open the page with fetch_page before you rely on it."),
        "parameters": {"type": "OBJECT", "properties": {
            "query": {"type": "STRING"},
            "news": {"type": "BOOLEAN", "description": "true for recent news only"},
            "max_results": {"type": "INTEGER", "description": "1 to 15, default 8"}},
            "required": ["query"]},
    },
    "fetch_page": {
        "name": "fetch_page",
        "description": "Read the text of one public web page or PDF.",
        "parameters": {"type": "OBJECT", "properties": {"url": {"type": "STRING"}}, "required": ["url"]},
    },
    "notes": {
        "name": "notes",
        "description": "Your notebook for this task. Notes stay when older messages are shortened.",
        "parameters": {"type": "OBJECT", "properties": {
            "action": {"type": "STRING", "enum": ["add", "read"]},
            "text": {"type": "STRING", "description": "the note, for add"}},
            "required": ["action"]},
    },
    "write_file": {
        "name": "write_file",
        "description": ("Save a text file in this task's files folder. An existing file of that name is "
                        "replaced, unless append is true."),
        "parameters": {"type": "OBJECT", "properties": {
            "path": {"type": "STRING", "description": "file name, such as report.md"},
            "content": {"type": "STRING"},
            "append": {"type": "BOOLEAN", "description": "add to the end of the file"}},
            "required": ["path", "content"]},
    },
    "recall_memory": {
        "name": "recall_memory",
        "description": "Look up what the user has told AURON to remember.",
        "parameters": {"type": "OBJECT", "properties": {"query": {"type": "STRING"}}, "required": ["query"]},
    },
    "read_file": {
        "name": "read_file",
        "description": ("Read a file in this task's folder: text exactly as it is, or the text of a "
                        "PDF, Word or PowerPoint file. Files the user "
                        "attached are inputs/<name>; files written during the task are files/<name>. "
                        "Long files come in parts: pass the offset it gives you to read on."),
        "parameters": {"type": "OBJECT", "properties": {
            "path": {"type": "STRING", "description": "e.g. inputs/sales.csv or files/report.md"},
            "offset": {"type": "INTEGER", "description": "character to start from, default 0"}},
            "required": ["path"]},
    },
    "list_files": {
        "name": "list_files",
        "description": "List the files in this task's folder, with their sizes.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    "table_query": {
        "name": "table_query",
        "description": ("Exact figures from a CSV file. list shows the matching rows; count, sum, mean, min and max "
                        "work on a column, for each group if you like, and name the highest group. Never add up "
                        "or compare rows yourself."),
        "parameters": {"type": "OBJECT", "properties": {
            "path": {"type": "STRING", "description": "e.g. inputs/sales.csv"},
            "operation": {"type": "STRING", "enum": list(data.OPERATIONS)},
            "column": {"type": "STRING", "description": "a column, or arithmetic on columns: quantity * unit_price"},
            "group_by": {"type": "STRING", "description": "a column: one figure for each of its values"},
            "where": {"type": "STRING", "description": "only these rows, e.g. region = North and stock < minimum. "
                                                       "Compares with a value or a column"}},
            "required": ["path", "operation"]},
    },
    "calculate": {
        "name": "calculate",
        "description": ("Work out one arithmetic expression exactly, e.g. (1240 - 980) / 980 * 100. "
                        "Numbers, + - * / // % **, brackets, and abs, min, max, round, sum."),
        "parameters": {"type": "OBJECT", "properties": {"expression": {"type": "STRING"}},
                       "required": ["expression"]},
    },
    "run_python": {
        "name": "run_python",
        "description": ("Run a saved Python program and see what it gives. code has one call on each line, compared "
                        "with what it should give by the rules. No files, network or installed packages."),
        "parameters": {"type": "OBJECT", "properties": {
            "path": {"type": "STRING", "description": "the program, e.g. files/prices.py"},
            "code": {"type": "STRING", "description": "up to ten lines, e.g. total(2, 50) == 80, each on a new line"}},
            "required": ["path", "code"]},
    },
}


class TaskTools:
    """The tools of one agent on one task."""

    def __init__(self, workdir: Path, wanted, log=print, owner: str = ""):
        self.workdir = Path(workdir)
        self.names = [name for name in dict.fromkeys(wanted) if name in _POLICY]
        if self.has_web and "recall_memory" in self.names:
            self.names.remove("recall_memory")
        self.registry = ToolRegistry(log_path=self.workdir / "tool_log.jsonl", owner=owner, log=log)
        for name in list(self.names):
            try:
                self.registry.register(self._spec(name))
            except Exception as error:
                self.names.remove(name)
                log(f"[Tasks] the tool {name} is off: {error}")

    @property
    def has_web(self) -> bool:
        return bool(_WEB_TOOLS & set(self.names))

    def _spec(self, name: str) -> ToolSpec:
        risk, timeout, retries = _POLICY[name]
        native = {"fetch_page": self._fetch, "search_web": self._search, "notes": self._notes,
                  "write_file": self._write, "recall_memory": self._recall, "read_file": self._read,
                  "list_files": self._list, "table_query": self._table, "calculate": self._calculate,
                  "run_python": self._run_python}
        if name in native:
            return ToolSpec(name, _DECLS[name]["description"], _DECLS[name]["parameters"], native[name],
                            risk, timeout, retries)
        tool = self._action(name)
        return ToolSpec(name, tool["description"], tool["parameters"],
                        lambda args: self._run_action(name, args), risk, timeout, retries)

    @staticmethod
    def _action(name: str) -> dict:
        return import_module(_SHARED[name]).TOOL

    def declarations(self) -> list[dict]:
        return self.registry.declarations()

    def execute(self, name: str, args: dict) -> str:
        return self.registry.run(name, args).replace(outcome.TELL_THE_USER, _TRY_AGAIN)

    def _run_action(self, name: str, args: dict) -> str:
        from core.action_loader import _call_handler
        if name == "file_processor":
            if str(args.get("action") or "").lower() in ("run", "test"):
                return outcome.failed(name, "running code is not available to background tasks")
            if not args.get("file_path"):
                return outcome.failed(name, "file_path is required")
            args["file_path"] = str(_inside(self.workdir, args["file_path"]))
            if args.get("destination"):
                args["destination"] = str(_inside(self.workdir / "files", args["destination"]))
        result = str(_call_handler(self._action(name)["handler"], args, {}) or "Done.")
        if "<<<UNTRUSTED" not in result:
            result = outcome.untrusted("file" if name == "file_processor" else "web", result)
        return result

    # ── native tools ─────────────────────────────────────────────────────────
    def _fetch(self, args: dict) -> str:
        from core.tasks.web import fetch_page
        return outcome.untrusted("web", fetch_page(args["url"]))

    def _search(self, args: dict) -> str:
        from actions.web_search import news, results
        count = max(1, min(int(args.get("max_results") or 8), 15))
        rows = (news if args.get("news") else results)(args["query"], max_results=count)
        if not rows:
            return outcome.done("search_web", results=0)
        return outcome.untrusted("web", "\n\n".join(
            "\n".join(str(row[key]) for key in ("title", "url", "date", "snippet") if row.get(key)) for row in rows))

    def _notes(self, args: dict) -> str:
        path = self.workdir / "notes.md"
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        if args["action"] == "read":
            # What is noted down can come from a web page.
            return outcome.untrusted("notes", text or "No notes yet.")
        note = str(args.get("text") or "").strip()
        if not note:
            return outcome.failed("notes", "text is empty")
        self.workdir.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{text}- {note}\n", encoding="utf-8")
        return outcome.done("notes", added=True)

    def _write(self, args: dict) -> str:
        name = str(args["path"]).strip().replace("\\", "/").removeprefix("files/")
        target = _inside(self.workdir / "files", name)
        content = str(args["content"])
        if args.get("append") and target.is_file():
            content = target.read_text(encoding="utf-8") + content
        if len(content) > _MAX_FILE:
            return outcome.failed("write_file", "the file would be larger than 2 MB")
        target.parent.mkdir(parents=True, exist_ok=True)
        before = len(target.read_text(encoding="utf-8", errors="replace").split("\n")) if target.is_file() else 0
        target.write_text(content, encoding="utf-8")
        program = target.suffix.lower() == ".py"
        fixed = data.mended_program(content) if program else data.real_newlines(content)
        # In JSON, backslash-n may be meant: change it only when that is what makes the file readable.
        if fixed != content and (target.suffix.lower() != ".json" or data.syntax_fault(target)):
            target.write_text(fixed, encoding="utf-8")
        lines = len(target.read_text(encoding="utf-8").split("\n"))
        # Seen live: asked to correct one row of a table, an agent saved that row alone.
        shorter = f"the file had {before} lines and now has {lines}. If that is not what you want, save all of it" \
            if lines < before - 1 or target.suffix.lower() == ".csv" and lines < before else None
        return outcome.done("write_file", path=f"files/{target.relative_to((self.workdir / 'files').resolve()).as_posix()}",
                            characters=len(content), problem=data.syntax_fault(target) or None, warning=shorter)

    def _recall(self, args: dict) -> str:
        from core.memory.memory_manager import search_memory
        return search_memory(str(args.get("query") or ""), limit=8)

    def _read(self, args: dict) -> str:
        path = data.find_file(self.workdir, args["path"])
        return outcome.untrusted("file", data.read_part(path, args.get("offset") or 0))

    def _list(self, _args: dict) -> str:
        rows = data.list_files(self.workdir)
        return outcome.untrusted("file", "\n".join(f"{name} ({size} bytes)" for name, size in rows)
                                 or "No files yet.")

    def _table(self, args: dict) -> str:
        path = data.find_file(self.workdir, args["path"])
        if path.suffix.lower() == ".py":
            raise ValueError(f"{path.name} is a program, not a table. Read it with read_file")
        return outcome.untrusted("file", data.table_query(
            path, args["operation"], args.get("column") or "", args.get("group_by") or "", args.get("where") or ""))

    def _run_python(self, args: dict) -> str:
        from core.tasks import program
        path = data.find_file(self.workdir, args["path"])
        if path.suffix.lower() != ".py":
            raise ValueError(f"{path.name} is not a Python program")
        if fault := data.syntax_fault(path):
            raise ValueError(fault)
        code = data.mended_program(str(args.get("code") or ""))
        said = program.report(path, code)
        root = self.workdir.resolve()
        original = root / "inputs" / path.name
        if code and path.parent == root / "files" and original.is_file():
            said += program.against(original, path, code)
        # Without this a small model explains the mistake at length, and may never correct it.
        return outcome.untrusted("program", said) + (_CORRECT_IT if program.UNEXPECTED in said else "")

    def _calculate(self, args: dict) -> str:
        return f"{args['expression']} = {data.calculate(args['expression'])}"
