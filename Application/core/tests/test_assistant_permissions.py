"""Social accounts, self-repair and adopted features: what runs at once, what asks first, what comes back."""
import asyncio
import sys
from types import SimpleNamespace as NS

import pytest

import assistant_kit
from core import confirm, main
from core.assistant import tool_declarations


@pytest.fixture()
def live(monkeypatch, private_files):
    return assistant_kit.make(monkeypatch, private_files)


@pytest.fixture()
def dialog(monkeypatch):
    """The confirmation window: remembers what was asked; ``answer(yes)`` presses a button."""
    shown = []
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "threading", NS(Thread=lambda target, **k: NS(start=target)))
    logged = []
    confirm.bind(lambda title, detail: shown.append((title, detail)), lambda: None, logged.append)
    return NS(shown=shown, answer=confirm.resolve, logged=logged)


def call(live, name, **args):
    response = asyncio.run(live._execute_tool(NS(id="7", name=name, args=args)))
    assert response.id == "7" and response.name
    return response.response


def result(live, name, **args):
    return call(live, name, **args)["result"]


# ── social accounts ──

@pytest.fixture()
def youtube(monkeypatch):
    from actions import social_youtube
    monkeypatch.setattr(social_youtube, "is_write", lambda a: a.get("action") in ("upload", "reply"))
    monkeypatch.setattr(social_youtube, "youtube_account", lambda parameters, player: "Comments:\nNice!")
    monkeypatch.setattr(social_youtube, "describe_write", lambda a: ("Upload?", f"File {a.get('path')}"))
    monkeypatch.setattr(social_youtube, "run_write", lambda a, progress: (progress("half"), "Uploaded.")[1])
    return social_youtube


def test_reading_an_account_shows_the_list(live, youtube):
    assert result(live, "youtube_account", action="comments").startswith("Comments:")
    assert live.ui.shown == [("YOUTUBE", "Comments:\nNice!")]
    result(live, "youtube_account", action="connect")
    assert live.ui.said("sign in to YouTube")


def test_uploading_takes_the_copied_path_and_asks(live, youtube, dialog, monkeypatch, tmp_path):
    video = tmp_path / "v.mp4"
    video.touch()
    monkeypatch.setitem(sys.modules, "pyperclip", NS(paste=lambda: f'"{video}"'))
    result(live, "youtube_account", action="upload")
    assert dialog.shown[0][1] == f"File {video}"
    dialog.answer(True)
    assert live.ui.said("SYS: half") and live.ui.said("Uploaded.") and live.spoken == ["Uploaded."]


@pytest.mark.parametrize("error, text", [(ValueError("Which video?"), "Which video?"), (OSError("x"), "YouTube reply failed: x")])
def test_a_post_that_cannot_be_prepared_asks_nothing(live, youtube, dialog, monkeypatch, error, text):
    def fail(args):
        raise error
    monkeypatch.setattr(youtube, "describe_write", fail)
    assert result(live, "youtube_account", action="reply") == text and dialog.shown == []


# ── repairing AURON and adopting features ──

def test_iris_protocol_reports_and_asks_before_fixing(live, monkeypatch, dialog):
    from core import iris_protocol
    seen = []
    monkeypatch.setattr(iris_protocol, "iris_protocol", lambda args, names, progress: (seen.append(args), progress("checking"), "All good")[2])
    assert result(live, "iris_protocol") == "All good" and live.ui.said("SYS: checking")
    result(live, "iris_protocol", apply=True)
    assert seen == [{}]
    assert "already waiting" in result(live, "iris_protocol", apply=True)
    dialog.answer(True)
    assert seen[-1] == {"apply": True} and live.spoken == ["All good"]


def test_features_are_scanned_first_and_added_after_a_yes(live, monkeypatch, dialog, tmp_path):
    from actions import ingested
    from core import feature_ingest
    monkeypatch.setattr(feature_ingest, "find_folder_path", lambda text: str(tmp_path) if text == "there" else "")
    monkeypatch.setattr(feature_ingest, "scan", lambda path: {"ok": True, "path": path})
    monkeypatch.setattr(feature_ingest, "describe_scan", lambda r: f"found 2 in {r['path']}")
    assert "Which folder" in result(live, "feature_ingest", action="scan") and live._awaiting_folder
    assert asyncio.run(live._dispatch_open_command("there")) == f"found 2 in {tmp_path}" and not live._awaiting_folder
    monkeypatch.setattr(feature_ingest, "add", lambda names, include_review: {"names": names, "all": include_review})
    monkeypatch.setattr(feature_ingest, "describe_add", lambda r: f"added {r['names']}")
    monkeypatch.setattr(ingested, "registry", lambda refresh=False: {})
    monkeypatch.setattr(ingested, "errors", {"bad": "x"})
    monkeypatch.setattr(main, "_load_ingested_tools", lambda: [])
    result(live, "feature_ingest", action="add", names="a,b")
    assert "already waiting" in result(live, "feature_ingest", action="add")
    dialog.answer(True)
    assert live.spoken == ["added ['a', 'b'] Could not load: bad."]


def test_adopted_tools_are_declared_once(monkeypatch):
    from actions import ingested
    declared = [{"name": "open_app"}, {"name": "brand_new"}]
    monkeypatch.setattr(tool_declarations, "TOOL_DECLARATIONS", [{"name": "open_app"}])
    monkeypatch.setattr(ingested, "declarations", lambda: declared)
    monkeypatch.setattr(ingested, "errors", {"broken": "x"})
    assert tool_declarations._load_ingested_tools() == ["brand_new"]
    assert tool_declarations._load_ingested_tools() == []
