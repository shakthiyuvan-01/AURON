"""Self-repair, the Iris health check, and downloading and installing updates."""
import base64
import json
import os
import sys
import urllib.error
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.append(str(Path(__file__).resolve().parents[1]))      # some tools import "config" from core/

from core import iris_protocol, self_repair, update_apply, update_history, updater  # noqa: E402

# ── Self-repair ──────────────────────────────────────────────────────────────

BROKEN = "def half(n):\n    return n / 0\n"


@pytest.fixture()
def patient(tmp_path, monkeypatch):
    """A tiny copy of AURON with one bug; the AI's answer is ``patient.reply``."""
    import core.providers
    from core.self_improve import agent, journal
    root = tmp_path / "Application"
    (root / "actions").mkdir(parents=True)
    bug = root / "actions" / "maths.py"
    bug.write_text(BROKEN, encoding="utf-8")
    for module in (self_repair, agent, journal):
        if hasattr(module, "APP_ROOT"):
            monkeypatch.setattr(module, "APP_ROOT", root)
        for name, value in list(vars(module).items()):
            if isinstance(value, Path) and value != root and value.is_relative_to(Path(self_repair.__file__).parents[1]):
                monkeypatch.setattr(module, name, root / value.relative_to(Path(self_repair.__file__).parents[1]))
    monkeypatch.setattr(self_repair, "_last_error", None)
    me = NS(root=root, file=bug, prompts=[],
            reply={"explanation": "Divide by two", "find": "n / 0", "replace": "n / 2"},
            error=f'Traceback (most recent call last):\n  File "{bug}", line 2, in half\n    return n / 0\n'
                  "ZeroDivisionError: division by zero\n")

    def generate_json(prompt, **_):
        me.prompts.append(prompt)
        if isinstance(me.reply, Exception):
            raise me.reply
        return me.reply
    monkeypatch.setattr(core.providers, "AI", NS(generate_json=generate_json, last_used="test"))
    return me


def test_a_bug_is_fixed_listed_and_undone(patient):
    said = []
    assert self_repair.auto_heal("history") == "I haven't repaired any of my own code yet."
    assert self_repair.auto_heal({"action": "diagnose", "error": patient.error}) == "Divide by two"
    assert patient.file.read_text(encoding="utf-8") == BROKEN                 # only proposed
    assert self_repair.auto_heal({"action": "heal", "error": patient.error}, speak=said.append) == (
        "Fixed actions/maths.py: Divide by two")
    assert "n / 2" in patient.file.read_text(encoding="utf-8") and said == ["Let me look at that error."]
    assert "ZeroDivisionError: division by zero" in patient.prompts[0] and "def half(n)" in patient.prompts[0]
    assert "Divide by two" in self_repair.auto_heal({"action": "history"})
    assert self_repair.auto_heal({"action": "undo"}).startswith("Undid ")
    assert patient.file.read_text(encoding="utf-8") == BROKEN


@pytest.mark.parametrize("reply, says", [
    (RuntimeError("x"), "No AI model could write a fix (RuntimeError)"),
    ("words", "didn't return a usable fix"),
    ({"find": "missing", "replace": ""}, "didn't match the code exactly."),
    ({"find": "n", "replace": "m"}, "matched more than one place"),
    ({"find": "n / 0", "replace": "n / ("}, "The fix had errors"),
])
def test_a_bad_fix_is_never_written(patient, reply, says):
    patient.reply = reply
    assert says in self_repair.auto_heal({"action": "fix", "error": patient.error})
    assert patient.file.read_text(encoding="utf-8") == BROKEN


def test_which_errors_are_looked_at(patient):
    assert "don't have a recent error" in self_repair.auto_heal({"action": "heal"})
    (patient.root / "FATAL_CRASH.log").write_text('File "/usr/lib/x.py", line 1\nValueError: x')
    assert "doesn't come from code I'm allowed to edit" in self_repair.auto_heal({"action": "heal"})
    self_repair.record_error(patient.error.replace("ZeroDivisionError: division by zero", "KeyboardInterrupt"))
    assert "normal shutdown" in self_repair.auto_heal({"action": "heal"})
    found = self_repair.locate(patient.error)
    assert (found.rel, found.line, found.function, found.exc_type) == ("actions/maths.py", 2, "half", "ZeroDivisionError")
    assert self_repair.locate("") is None and "Choose heal" in self_repair.auto_heal({"action": "dance"})
    assert self_repair._excerpt("def broken(:\n  x\n", 2) == "def broken(:\n  x"


# ── Iris protocol ────────────────────────────────────────────────────────────

Check = iris_protocol.Check


@pytest.fixture()
def iris(patient, monkeypatch):
    monkeypatch.setattr(iris_protocol, "APP_DIR", patient.root)
    monkeypatch.setattr(iris_protocol, "AUDIT_DIR", patient.root / "audit")
    monkeypatch.setattr(iris_protocol, "_web_notes", lambda query, audit, report: "")
    rounds = []
    monkeypatch.setattr(iris_protocol, "run_checks", lambda names: rounds.pop(0) if len(rounds) > 1 else rounds[0])
    patient.rounds = rounds
    patient.bug = Check("import actions.maths", False, "division", traceback=patient.error, healable=True)
    patient.good = Check("import actions.maths", True)
    return patient


def test_a_dry_run_only_proposes(iris):
    iris.rounds.append([iris.bug, Check("internet", False, "offline", advice="Plug it in.")])
    steps = []
    said = iris_protocol.iris_protocol({"web": "false"}, progress=steps.append)
    assert "(dry run): 0 of 2 checks passed after 1 round(s)" in said
    assert "- internet: offline Suggested: Plug it in." in said
    assert "Fix proposed in maths.py: Divide by two" in said and "apply Iris protocol fixes" in said
    assert iris.file.read_text(encoding="utf-8") == BROKEN and steps[-1] == "Diagnosing import actions.maths..."
    assert "+    return n / 2" in next((iris.root / "audit").glob("*.diff")).read_text(encoding="utf-8")


def test_an_applied_fix_that_works_is_kept(iris):
    iris.rounds += [[iris.bug], [iris.good]]
    said = iris_protocol.iris_protocol({"apply": True})
    assert "(applied fixes): 1 of 1 checks passed after 2 round(s)" in said and "Fix applied" in said
    assert "n / 2" in iris.file.read_text(encoding="utf-8")


def test_an_applied_fix_that_breaks_the_tests_is_undone(iris):
    iris.rounds += [[iris.bug], [iris.good, Check("unit tests", False, "1 failed", healable=True)]]
    assert "Fix rolled back" in iris_protocol.iris_protocol({"apply": True})
    assert iris.file.read_text(encoding="utf-8") == BROKEN


def test_the_web_helps_a_second_try(iris, monkeypatch):
    replies = [{"find": ""}, {"explanation": "Halve it", "find": "n / 0", "replace": "n / 2"}]

    def next_reply(prompt, **_):
        iris.prompts.append(prompt)
        return replies.pop(0)
    import core.providers
    monkeypatch.setattr(core.providers.AI, "generate_json", next_reply)
    monkeypatch.setattr(iris_protocol, "_web_notes", lambda query, audit, report: "Never divide by zero.")
    iris.rounds.append([iris.bug])
    assert "Halve it (used a web lookup)" in iris_protocol.iris_protocol({})
    assert "Never divide by zero." in iris.prompts[1]


def test_no_fix_is_tried_outside_auron(iris):
    iris.bug.traceback = 'File "/usr/lib/python3/json.py", line 1\nValueError: x'
    iris.rounds.append([iris.bug])
    report = iris_protocol.run_protocol([], apply=True)
    assert report.fixes == [] and iris.prompts == []


def test_the_web_suggests_advice_for_other_problems(iris, monkeypatch):
    import core.providers
    monkeypatch.setattr(iris_protocol, "_web_notes", lambda *a: "notes")
    core.providers.AI.generate = lambda *a, **k: " Restart the router. "
    iris.rounds.append([Check("internet", False, "offline")])
    assert "Suggested: Restart the router." in iris_protocol.iris_protocol({})


def test_settings_files_are_checked(iris):
    def results():
        return {c.name: c.ok for c in iris_protocol.check_config()}
    assert results()[".env file"] is False and results()["api_keys.json"] is True
    config = iris.root / "core" / "config"
    config.mkdir(parents=True)
    (config / "api_keys.json").write_text("{broken")
    (iris.root / ".env").write_text("A=1")
    (iris.root / ".gitignore").write_text(".env\ncore/config/api_keys.json\n")
    assert results() == {".env file": True, "api_keys.json": False, "secrets ignored by Git": True,
                         "asset core/prompt.txt": False, "asset assets/globe/index.html": False}


def test_modules_that_do_not_load_are_explained(iris, monkeypatch):
    (iris.root / "actions" / "__init__.py").write_text("")
    answers = {"actions.maths": "Traceback\nSyntaxError: bad"}
    monkeypatch.setattr(iris_protocol, "_run_python", lambda code, timeout=0: (
        0, "noise @@RESULT@@" + json.dumps({"core.tts": "ModuleNotFoundError: No module named 'kokoro'", **answers})))
    found = {c.name: c for c in iris_protocol.check_imports()}
    assert found["import actions.maths"].healable and found["import actions.maths"].detail == "SyntaxError: bad"
    assert found["import core.tts"].advice == "Install it with: pip install kokoro"
    monkeypatch.setattr(iris_protocol, "_run_python", lambda code, timeout=0: (1, "crash"))
    assert "import scan failed" in iris_protocol.check_imports()[0].detail


@pytest.mark.parametrize("code, output, ok, detail", [
    (0, "Ran 12 tests in 1s\nOK\n", True, "Ran 12 tests, all passed"),
    (1, "Ran 12 tests in 1s\nFAILED (failures=1)\n", False, "Ran 12 tests, FAILED (failures=1)"),
    (1, "", False, "no output")])
def test_the_unit_test_check(monkeypatch, code, output, ok, detail):
    monkeypatch.setattr(iris_protocol, "_run_python", lambda script, timeout: (code, output))
    check = iris_protocol.check_unit_tests()[0]
    assert (check.ok, check.detail) == (ok, detail)


def test_tools_without_a_handler_are_reported():
    good, = iris_protocol.check_tool_wiring(["web_search"])
    assert good.ok
    wiring, names = iris_protocol.check_tool_wiring(["web_search", "web_search", "juggle"])
    assert "no handler for: juggle" in wiring.detail and names.detail == "declared twice: web_search"


def test_providers_are_checked(monkeypatch):
    from core.providers import manager

    def crash():
        raise RuntimeError("x")
    ready = {"gemini": lambda: True, "ollama": lambda: False, "groq": crash}
    monkeypatch.setattr(manager, "provider_order", lambda: list(ready))
    monkeypatch.setattr(manager, "get_provider", lambda name: NS(available=ready[name], default_model="tiny"))
    checks = {c.name: c for c in iris_protocol.check_providers()}
    assert checks["provider gemini"].ok and checks["provider ollama"].advice.endswith("ollama pull tiny")
    assert "groq API key" in checks["provider groq"].advice
    assert checks["provider chain"].detail == "1 of 3 providers ready (gemini > ollama > groq)"


def test_one_crashing_check_does_not_stop_the_rest(monkeypatch):
    def crash():
        raise RuntimeError("boom")
    crash.__name__ = "check_config"
    monkeypatch.setattr(iris_protocol, "check_config", crash)
    for name in ("check_providers", "check_imports", "check_services", "check_unit_tests"):
        monkeypatch.setattr(iris_protocol, name, lambda: [Check("fine", True)])
    results = iris_protocol.run_checks([])
    assert results[0].detail == "check crashed: boom" and len(results) == 6


# ── Finding and downloading an update ────────────────────────────────────────

@pytest.fixture()
def up(tmp_path, monkeypatch):
    """The updater on a private folder. ``up.web`` maps the end of an address to its JSON."""
    root = tmp_path / "AURON"
    runtime = root / "Runtime"
    monkeypatch.setattr(updater, "ROOT_DIR", root)
    monkeypatch.setattr(updater, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(updater, "UPDATES_DIR", runtime / "updates")
    monkeypatch.setattr(updater, "STATE_FILE", runtime / "auron_version.json")
    monkeypatch.setattr(updater, "APP_VERSION_FILE", root / "Application" / "version.json")
    monkeypatch.setattr(updater, "UI_SETTINGS", root / "ui_settings.json")
    monkeypatch.setattr(updater, "FROZEN", False)
    monkeypatch.setattr(updater, "IS_MAC", False)
    monkeypatch.setattr(updater, "UPDATE_SIGN_PUBKEY", "")
    monkeypatch.delenv("AURON_NO_AUTO_UPDATE", raising=False)
    history, started, web = [], [], {}
    monkeypatch.setattr(update_history, "record", lambda event, ok, **k: history.append((event, ok, k["detail"])))
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **k: started.append(args))
    monkeypatch.setattr(updater.subprocess, "DETACHED_PROCESS", 8, raising=False)

    def get(url):
        for ending, answer in web.items():
            if url.endswith(ending):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        raise urllib.error.HTTPError(url, 404, "not found", {}, None)
    monkeypatch.setattr(updater, "_get_json", get)
    (runtime / "updates").mkdir(parents=True)
    return NS(root=root, runtime=runtime, history=history, started=started, web=web)


def package(folder, *names, content="x"):
    path = folder / "build.zip"
    with zipfile.ZipFile(path, "w") as z:
        for name in names or ("AURON-1/Application/core/main.py",):
            z.writestr(name, content)
    return path


def build(path, **changes):
    return updater.UpdateInfo(**{"sha": "a" * 40, "version": "1.0.9", "url": path.as_uri(), **changes})


def test_what_build_is_installed(up):
    assert updater.installed_label() == "unknown build"
    git = up.root / ".git"
    git.mkdir()
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "packed-refs").write_text("# pack\nabcdef1234 refs/heads/main\n")
    assert updater.installed_label() == "build abcdef1" and updater.is_git_checkout()
    (git / "HEAD").write_text("1234567890")
    assert updater.installed_version()["sha"] == "1234567890"
    updater.STATE_FILE.write_text('{"sha": "s", "version": "1.0.4"}')
    assert updater.installed_label() == "v1.0.4"


def test_automatic_updates_can_be_turned_off(up, monkeypatch):
    assert updater.auto_update_enabled()
    updater.UI_SETTINGS.write_text('{"auto_update": false}')
    assert not updater.auto_update_enabled()
    updater.UI_SETTINGS.write_text('{"auto_update": true}')
    monkeypatch.setenv("AURON_NO_AUTO_UPDATE", "1")
    assert not updater.auto_update_enabled()


def test_the_newest_release_or_else_the_newest_commit(up, monkeypatch):
    up.web["/commits/" + updater.BRANCH] = {"sha": "c" * 40, "commit": {"message": " Fix ", "committer": {"date": "today"}}}
    newest = updater.check_for_update()
    assert (newest.label, newest.notes, newest.source) == ("build ccccccc", "Fix", "commit")

    up.web["/releases/latest"] = {"tag_name": "build-9", "body": "News", "assets": [
        {"name": "version.json", "browser_download_url": "x/version.json"},
        {"name": updater.SETUP_ASSET, "browser_download_url": "x/setup"}]}
    up.web["x/version.json"] = {"version": "1.0.9", "commit": "d" * 40,
                                "sha256": {"source_zip": "AB", updater.SETUP_ASSET: "CD"},
                                "signatures": {"source_zip": "sig"}}
    newest = updater.check_for_update()
    assert (newest.label, newest.sha256, newest.signature) == ("v1.0.9", "ab", "sig") and newest.url.endswith("d" * 40)
    updater.STATE_FILE.write_text(json.dumps({"sha": "d" * 40}))
    assert updater.check_for_update() is None

    monkeypatch.setattr(updater, "FROZEN", True)
    packaged = updater.latest_build()
    assert (packaged.url, packaged.sha256) == ("x/setup", "cd")
    del up.web["/releases/latest"]
    assert updater.check_for_update() is None                  # the packaged app only installs releases
    up.web["/releases/latest"] = urllib.error.HTTPError("x", 403, "limit", {}, None)
    with pytest.raises(urllib.error.HTTPError):
        updater.latest_build()


def test_a_signed_update_must_have_the_right_signature(up, tmp_path, monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(updater, "UPDATE_SIGN_PUBKEY", base64.b64encode(key.public_key().public_bytes_raw()).decode())
    path = package(tmp_path)
    info = build(path)
    with pytest.raises(RuntimeError, match="missing Ed25519 signature"):
        updater.download(info)
    info.signature = base64.b64encode(b"0" * 64).decode()
    with pytest.raises(RuntimeError, match="signature verification failed"):
        updater.download(info)
    assert not list(updater.UPDATES_DIR.iterdir())
    info.signature = base64.b64encode(key.sign(f"{info.sha}:1.0.9:{updater._file_sha256(path)}".encode())).decode()
    assert (updater.download(info) / "Application").is_dir()


def test_a_download_is_kept_and_older_ones_removed(up, tmp_path):
    (updater.UPDATES_DIR / "older").mkdir()
    (updater.UPDATES_DIR / "backup-1").mkdir()
    progress = []
    info = build(package(tmp_path, content="x" * 1000))
    folder = updater.download(info, progress.append)
    assert progress[-1] == 1.0 and {p.name for p in updater.UPDATES_DIR.iterdir()} == {"a" * 12, "backup-1"}
    again = build(tmp_path / "gone.zip")
    assert updater.download(again) == folder                   # no second download


@pytest.mark.parametrize("names, says", [
    (("AURON/../../../evil.py",), "unsafe path"), (("readme.txt",), "does not contain AURON's Application")])
def test_a_wrong_download_is_refused(up, tmp_path, names, says):
    with pytest.raises(RuntimeError, match=says):
        updater.download(build(package(tmp_path, *names)))
    assert not (tmp_path / "evil.py").exists() and updater.staged_update() is None


def test_the_installer_is_started_the_right_way(up, tmp_path, monkeypatch):
    info = build(tmp_path)
    with pytest.raises(RuntimeError, match="not been downloaded"):
        updater.launch_apply(info)
    info.staged_dir = tmp_path
    monkeypatch.setattr(updater, "FROZEN", True)
    updater.launch_apply(info)
    assert up.started[-1][:2] == [str(tmp_path / updater.SETUP_ASSET), "/SILENT"]
    monkeypatch.setattr(updater, "IS_MAC", True)
    updater.launch_apply(info)
    assert up.started[-1][0] == "open"
    monkeypatch.setattr(updater, "_mac_app_bundle", lambda: Path("/Applications/AURON.app"))
    updater.launch_apply(info, wait_pid=42)
    shell, _, script = up.started[-1]
    assert shell == "/bin/sh" and "kill -0 42" in script and "AURON.app" in script


def test_the_background_check_downloads_and_tells_the_window(up, tmp_path, monkeypatch):
    events = []
    service = updater.UpdateService(lambda *event: events.append(event))
    info = build(package(tmp_path))
    monkeypatch.setattr(updater, "check_for_update", lambda: info)
    service._check(manual=False)
    assert [e[0] for e in events] == ["available", "progress", "ready"] and service.ready is info
    assert [h[:2] for h in up.history] == [("check", True), ("download", True)]
    service._check(manual=True)
    assert events[-1] == ("ready", info, None)
    service.apply_on_exit()
    assert "--relaunch" not in up.started[0] and info.sha in up.started[0]
    assert (updater.UPDATES_DIR / "update_apply.py").is_file()


def test_the_background_check_when_there_is_nothing_or_no_network(up, monkeypatch):
    events = []
    service = updater.UpdateService(lambda *event: events.append(event))
    monkeypatch.setattr(updater, "check_for_update", lambda: None)
    service._check(manual=True)

    def offline():
        raise OSError("offline")
    monkeypatch.setattr(updater, "check_for_update", offline)
    service._check(manual=False)
    service._check(manual=True)
    (up.root / ".git").mkdir()
    service._check(manual=True)
    assert [e[0] for e in events] == ["uptodate", "error", "uptodate"]
    assert up.history[1] == ("check", False, "offline")
    service.stop()
    service._loop(0)


def test_a_failed_download_is_reported_once(up, tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(updater, "check_for_update", lambda: build(tmp_path / "missing.zip"))
    updater.UpdateService(lambda *event: events.append(event[0]))._check(manual=True)
    assert events == ["available", "error"] and [h[:2] for h in up.history] == [("check", True), ("download", False)]


def test_updating_from_the_command_line(up, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(updater, "check_for_update", lambda: None)
    assert updater._cli([]) == 0 and "already up to date" in capsys.readouterr().out
    info = build(package(tmp_path))
    monkeypatch.setattr(updater, "check_for_update", lambda: info)
    assert updater._cli(["--no-relaunch"]) == 0 and "100%" in capsys.readouterr().out
    assert "--relaunch" not in up.started[-1]
    monkeypatch.setattr(updater, "check_for_update", lambda: 1 / 0)
    assert updater._cli([]) == 1
    (up.root / ".git").mkdir()
    assert updater._cli([]) == 0 and "git checkout" in capsys.readouterr().out


# ── Installing it ────────────────────────────────────────────────────────────

@pytest.fixture()
def setup(tmp_path, monkeypatch):
    dest, src = tmp_path / "AURON", tmp_path / "new"
    for root, text in ((dest, "old"), (src, "new")):
        (root / "Application" / "core").mkdir(parents=True)
        (root / "Application" / "core" / "main.py").write_text(text)
        (root / "Application" / "requirements.txt").write_text(text)
    ran = []
    monkeypatch.setattr(update_apply, "LOG", None)
    monkeypatch.setattr(update_apply, "wait_for_exit", lambda pid: True)
    monkeypatch.setattr(update_apply.subprocess, "run", lambda args, **k: (ran.append(args), NS(returncode=0))[1])
    monkeypatch.setattr(update_apply.subprocess, "Popen", lambda args, **k: ran.append(args))
    python = dest / "Runtime" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("")

    def go(*extra):
        return update_apply.main(["--pid", "1", "--src", str(src), "--dest", str(dest), "--sha", "s", *extra])
    return NS(go=go, src=src, dest=dest, ran=ran, updates=dest / "Runtime" / "updates",
              result=lambda: json.loads((dest / "Runtime" / "updates" / "last_result.json").read_text()))


def test_an_update_installs_packages_restarts_and_cleans_up(setup):
    download = setup.updates / "download"
    download.mkdir(parents=True)
    for old in ("backup-1", "backup-2", "backup-3"):
        (setup.updates / old).mkdir()
    (setup.dest / "Runtime" / "ira_version.json").write_text("{}")
    assert setup.go("--relaunch", "--cleanup", str(download)) == 0
    assert (setup.dest / "Application" / "core" / "main.py").read_text() == "new"
    assert "pip" in setup.ran[0] and any("main.py" in str(part) for part in setup.ran[1]) and setup.result()["ok"]
    assert not download.exists() and len(list(setup.updates.glob("backup-*"))) == 2
    assert not (setup.dest / "Runtime" / "ira_version.json").exists()


def test_an_update_that_cannot_start_changes_nothing(setup, monkeypatch):
    (setup.src / "Application" / "core" / "main.py").unlink()
    assert setup.go("--relaunch") == 1 and setup.result()["error"] == "The downloaded update was incomplete."
    assert len(setup.ran) == 1                                  # the old AURON starts again
    monkeypatch.setattr(update_apply, "wait_for_exit", lambda pid: False)
    assert setup.go() == 1 and setup.result()["error"] == "AURON was still running."
    assert (setup.dest / "Application" / "core" / "main.py").read_text() == "old"
    assert len(json.loads((setup.updates / "history.json").read_text())) == 2


def test_a_locked_file_is_tried_again(setup, monkeypatch):
    real, tries = update_apply.shutil.copy2, []

    def locked_twice(src, dst):
        tries.append(dst)
        if len(tries) < 3:
            raise PermissionError("in use")
        return real(src, dst)
    monkeypatch.setattr(update_apply.shutil, "copy2", locked_twice)
    monkeypatch.setattr(update_apply.time, "sleep", lambda s: None)
    target = setup.dest / "copy.py"
    update_apply._copy(setup.src / "Application" / "core" / "main.py", target)
    assert target.read_text() == "new" and len(tries) == 3
    tries.clear()
    with pytest.raises(PermissionError):
        update_apply._copy(setup.src / "Application" / "core" / "main.py", target, tries=2)


def test_waiting_for_auron_to_close(monkeypatch):
    monkeypatch.setattr(update_apply.time, "sleep", lambda s: None)
    assert update_apply._pid_alive(os.getpid()) and not update_apply._pid_alive(0)
    alive = iter([True, True, False])
    monkeypatch.setattr(update_apply, "_pid_alive", lambda pid: next(alive))
    assert update_apply.wait_for_exit(1)
    monkeypatch.setattr(update_apply, "_pid_alive", lambda pid: True)
    assert not update_apply.wait_for_exit(1, timeout=0.01)
