"""Bugs that were found by reading the code while testing it, each with the case that went wrong."""
import io
import json
import sys
import tarfile
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from actions import file_processor  # noqa: E402
from core.services import curator, eval_harness, self_optimize  # noqa: E402


def test_mail_that_was_handled_stays_handled(content_db):
    assert content_db.upsert_mail("1", subject="Bill", labels=["inbox"])
    assert not content_db.upsert_mail("1", subject="Bill (2)")                  # synced again before it was handled
    assert [m["subject"] for m in content_db.get_unprocessed_mail()] == ["Bill (2)"]
    content_db.mark_mail_processed("1")
    content_db.upsert_mail("1", subject="Bill (3)")
    assert content_db.get_unprocessed_mail() == [] and content_db.list_mail()[0]["processed"] == 1


def test_an_article_seen_before_is_itself_and_not_new(content_db):
    first = content_db.add_article("One", "http://a/1")
    content_db.add_article("Two", "http://a/2")
    again = content_db.add_article("One again", "http://a/1")
    assert (first["is_new"], again["is_new"], again["title"], again["id"]) == (True, False, "One", first["id"])


def test_a_tar_that_ends_with_a_zip_is_still_a_tar(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("inside.txt", "x")
    path = tmp_path / "backup.tar"
    with tarfile.open(path, "w") as t:
        for name, data in (("notes.txt", b"hello"), ("last.zip", inner.getvalue())):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    assert zipfile.is_zipfile(path)                                             # what misled AURON
    listing = file_processor.handle_archive(path, "list", {})
    assert "notes.txt" in listing and "last.zip" in listing and "inside.txt" not in listing
    plain = tmp_path / "plain.zip"
    plain.write_bytes(inner.getvalue())
    assert "inside.txt" in file_processor.handle_archive(plain, "list", {})


def test_the_curator_reads_a_merge_answer(tmp_path, monkeypatch):
    from core import llm_client
    from core.memory import memory_tool
    from core.memory.memory_engine import MemoryStore
    store = MemoryStore(memory_dir=tmp_path)
    monkeypatch.setattr(memory_tool, "_memory_store", store)
    for note in ("Likes tea", "Likes green tea", "Has a cat"):
        store.add("memory", note)
    answer = json.dumps([{"indices": [0, 1], "merged": "Drinks tea, mostly green"}])
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: f"Here you go: {answer}")
    assert curator.consolidate("memory") == {"suggested": 1, "applied": 2}
    assert sorted(store.memory_entries) == ["Drinks tea, mostly green", "Has a cat"]


@pytest.mark.parametrize("second", [{"overall": None, "details": []}, RuntimeError("offline")])
def test_an_unmeasured_prompt_change_is_taken_back(tmp_path, monkeypatch, second):
    import core.providers
    results = [{"overall": 60, "details": [{"area": "math", "score": 60}]}, second]

    def run_eval():
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(self_optimize, "CONFIG_PATH", tmp_path / "persona.json")
    monkeypatch.setattr(self_optimize, "LOG_PATH", tmp_path / "log.json")
    monkeypatch.setattr(eval_harness, "run_eval", run_eval)
    monkeypatch.setattr(core.providers, "AI", NS(generate=lambda *a, **k: "Check sums twice."))
    self_optimize._set_overlay("Be kind.")
    assert "second measurement" in self_optimize.run_cycle()["error"]
    assert self_optimize._get_overlay() == "Be kind."
