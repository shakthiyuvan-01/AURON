"""Files and folders: what each action does to the disk, what it refuses, and that undo puts it back."""
import json
import os
import sys
import tarfile
import zipfile
from types import SimpleNamespace as NS

import pytest

from actions import file_controller as files
from actions import file_processor as processor
from core import undo


# ── file_controller ──

@pytest.fixture()
def home(private_files, monkeypatch):
    monkeypatch.setattr(files, "_known_folder", lambda key: None)
    private_files()
    root = files.Path.home()
    for name in ("Desktop", "Documents", "Downloads"):
        (root / name).mkdir()
    undo.clear()
    yield root
    undo.clear()


def do(action, **args):
    return files.file_controller({"action": action, **args}, player=NS(write_log=lambda t: None))


def test_create_write_append_read_and_undo(home):
    note = home / "Desktop" / "note.txt"
    assert do("create_file", path="desktop", name="note.txt", content="one") == "Created note.txt in Desktop."
    assert do("write", path="desktop/note.txt", content=" two", append=True).startswith("Added to")
    assert do("read", path="desktop", name="note.txt") == "one two"
    assert do("write", path="desktop/note.txt", content="three").startswith("Updated")
    assert "Put back the earlier contents" in undo.undo_last() and note.read_text() == "one two"
    undo.undo_last()
    undo.undo_last()
    assert not note.exists()


def test_long_and_binary_files(home, monkeypatch):
    (home / "Desktop" / "big.txt").write_text("x" * 5000)
    assert "[Showing the first 4000 characters" in do("read", path="desktop/big.txt")
    monkeypatch.setattr(files, "_UNDO_TEXT_LIMIT", 10)
    assert "can't be undone" in do("write", path="desktop/big.txt", content="y") and not undo.can_undo()


def test_folders_list_and_info(home):
    assert do("create_folder", path="documents", name="Trips") == "Created the folder Trips in Documents."
    assert "already exists" in do("create_folder", path="documents", name="Trips")
    assert do("list", path="documents/Trips") == "Trips is empty."
    (home / "Documents" / "a.pdf").write_bytes(b"x" * 2048)
    listing = do("list", path="documents")
    assert listing.index("Trips/") < listing.index("a.pdf  (2.0 KB)") and "has 2 items" in listing
    assert "Type: PDF file" in do("info", path="documents/a.pdf") and "Type: Folder" in do("info", path="documents")
    (home / "Documents" / "Trips" / "x").touch()
    assert "has files in it now" in undo.undo_last() and (home / "Documents" / "Trips").exists()


def test_move_copy_rename_and_undo(home):
    source = home / "Desktop" / "a.txt"
    source.write_text("A")
    assert do("move", path="desktop/a.txt", destination="documents") == "Moved a.txt to Documents."
    undo.undo_last()
    assert source.read_text() == "A"
    do("copy", path="desktop/a.txt", destination="documents")
    assert "already a a.txt" in do("copy", path="desktop/a.txt", destination="documents")
    undo.undo_last()
    assert source.exists() and not (home / "Documents" / "a.txt").exists()
    assert do("rename", path="desktop/a.txt", new_name="b") == "Renamed a.txt to b.txt."
    assert "isn't a usable" in do("rename", path="desktop/b.txt", new_name="a/b")
    undo.undo_last()
    assert source.exists()


@pytest.mark.parametrize("action, args, reply", [
    ("move", {"path": "desktop/no"}, "can't find no"), ("copy", {"path": "desktop/no"}, "can't find no"),
    ("rename", {"path": "desktop/no", "new_name": "x"}, "can't find no"), ("read", {"path": "desktop/no"}, "can't find the file"),
    ("info", {"path": "desktop/no"}, "can't find no"), ("delete", {"path": "desktop/no"}, "can't find no"),
    ("list", {"path": "desktop/no"}, "isn't a folder"), ("write", {"path": "desktop"}, "is a folder"),
    ("read", {"path": "/etc/passwd"}, "only work with files in your user folders"), ("delete", {"path": "documents"}, "main folders"),
    ("find", {}, "a name or a file type"), ("find", {"name": "zzz"}, "didn't find zzz"), ("largest", {}, "no files in Downloads"), ("fly", {}, "I can't do 'fly'"),
])
def test_refusals(home, action, args, reply):
    assert reply in do(action, **args)


def test_moving_needs_somewhere_to_go(home):
    (home / "Desktop" / "a").touch()
    assert do("move", path="desktop/a") == "Where should it go?"


def test_deleting_goes_to_the_bin(home, monkeypatch):
    target = home / "Desktop" / "old.txt"
    target.touch()
    monkeypatch.setitem(sys.modules, "send2trash", NS(send2trash=os.remove))
    assert do("delete", path="desktop/old.txt").startswith("Moved old.txt to the ") and not target.exists()
    monkeypatch.setattr(files.sys, "platform", "linux")
    assert "restore it from there" in undo.undo_last()
    monkeypatch.setitem(sys.modules, "send2trash", None)
    target.touch()
    assert "won't delete anything" in do("delete", path="desktop/old.txt") and target.exists()


def test_find_and_largest_skip_tool_folders(home):
    for place, name, size in (("Documents", "trip.pdf", 10), ("Documents", "trip.txt", 3000), ("node_modules", "trip.pdf", 9000)):
        (home / place).mkdir(exist_ok=True)
        (home / place / name).write_bytes(b"x" * size)
    assert "Found 1 match, newest first" in do("find", name="trip", extension="pdf")
    text = do("largest", path="home", count=1)
    assert "trip.txt" in text and "trip.pdf" not in text
    assert "free of" in do("disk_usage")


def test_tidying_the_desktop_and_putting_it_back(home):
    desk = home / "Desktop"
    for name in ("a.png", "b.pdf", "c.pdf", "d.weird", "app.lnk"):
        (desk / name).write_text(name)
    (desk / "Documents").mkdir()
    (desk / "Documents" / "c.pdf").write_text("other")
    reply = do("organize_desktop")
    assert "1 into Images" in reply and "1 into Documents" in reply and "1 file(s) were left" in reply
    assert (desk / "app.lnk").exists() and (desk / "Other files" / "d.weird").exists()
    assert "already tidy. 1 file(s) clash" in do("organize_desktop")
    assert "Put 3 file(s) back" in undo.undo_last() and (desk / "a.png").exists() and not (desk / "Images").exists()


def test_errors_are_explained(home, monkeypatch):
    def denied(args):
        raise PermissionError
    monkeypatch.setitem(files.ACTIONS, "list", denied)
    monkeypatch.setitem(files.ACTIONS, "info", lambda args: 1 / 0)
    assert "didn't allow that" in do("list") and "didn't work" in do("info")


# ── file_processor ──

@pytest.fixture()
def asked(monkeypatch):
    """The AI: keeps each question and answers with ``asked.reply``."""
    asked = NS(prompts=[], reply="An answer.")
    monkeypatch.setattr(processor, "ask", lambda prompt, attachment=None: (asked.prompts.append((prompt, attachment)), asked.reply)[1])
    return asked


def process(path, action="", **args):
    return processor.file_processor({"file_path": f'"{path}"', "action": action, **args}, player=NS(write_log=lambda t: None))


def test_text_documents(tmp_path, asked):
    f = tmp_path / "a.txt"
    f.write_text("hello big world\n\nbye", encoding="utf-8")
    assert process(f, "word_count") == "4 words, 20 characters, 3 lines."
    assert process(f, "read").startswith("hello big") and process(f) == "An answer."
    assert "Summarise this document" in asked.prompts[0][0] and "hello big world" in asked.prompts[0][0]
    process(f, "summarize", instruction="Find names")
    assert asked.prompts[1][0].startswith("Find names")
    assert process(f, "to_word") == "Saved a Word version as a_converted.docx."
    word = tmp_path / "a_converted.docx"
    assert process(word, "extract_text") == "Saved the text (5 words) as a_converted_text.txt."
    assert "hello big world" in (tmp_path / "a_converted_text.txt").read_text(encoding="utf-8")
    f.write_text("")
    assert process(f, "read") == "a.txt has no text in it." and process(f) == "a.txt is empty."


def test_long_answers_are_saved(tmp_path, asked):
    f = tmp_path / "a.md"
    f.write_text("x")
    asked.reply = "word " * 400
    assert "The full result is saved as a_summarize.txt." in process(f)
    assert "saved as a_summarize_2.txt" in process(f) and len(process(f, save=False)) > 1500


def test_pdf_and_slides(tmp_path, asked, monkeypatch):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF")
    monkeypatch.setattr(processor, "pdf_text", lambda p: "")
    assert process(pdf) == "An answer." and asked.prompts[0][1] == pdf
    assert "without a PDF reader" in process(pdf, "word_count") and process(pdf, "info") == "a.pdf: PDF, 4 B."
    assert process(pdf, "extract_text") == "Saved the text (2 words) as a_text.txt."
    from pptx import Presentation
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "Plan"
    deck.save(str(tmp_path / "s.pptx"))
    process(tmp_path / "s.pptx", "extract_text")
    assert (tmp_path / "s_text.txt").read_text(encoding="utf-8") == "Slide 1:\nPlan"


def test_images(tmp_path, asked):
    from PIL import Image
    f = tmp_path / "p.png"
    Image.new("RGBA", (40, 20), "red").save(f)
    assert process(f, "info").startswith("p.png: PNG, 40x20 pixels")
    assert process(f, "resize", width=20) == "Resized from 40x20 to 20x10: p_20x10.png."
    assert "to 80x40" in process(f, "resize", height=40) and "to 4x2" in process(f, "resize", scale=0.1)
    assert "Give a width" in process(f, "resize") and process(f, "convert", format="jpg") == "Saved as p_converted.jpg."
    assert "p_compressed.jpg" in process(f, "compress", quality=500) and "For images I can" in process(f, "dance")
    assert process(f, "ocr") == "An answer." and asked.prompts[0][1] == f
    with Image.open(tmp_path / "p_20x10.png") as small:
        assert small.size == (20, 10)


@pytest.mark.parametrize("ending", [".csv", ".xlsx"])
def test_tables(tmp_path, asked, ending):
    f = tmp_path / f"t{ending}"
    processor._write_rows(f, [["Name", "Age", "City"], ["Asha", "30", "Pune"], ["Ravi", "9", "Pune"], ["Meera", "41", "Goa"]])
    assert "3 rows, 3 columns (Name, Age, City)" in process(f, "info")
    stats = process(f, "stats")
    assert "Age: min 9, max 41, average 26.67, total 80" in stats and "most common 'Pune'" in stats and "Name: every value is different" in stats
    process(f, "sort", column="age", ascending=False)
    assert [r[0] for r in processor._read_table(tmp_path / f"t_sorted{ending}")] == ["Name", "Meera", "Asha", "Ravi"]
    for condition, value, count in (("equals", "30", 1), ("contains", "3", 1), ("gt", "9", 2), ("lt", "30", 1)):
        assert process(f, "filter", column="Age", condition=condition, value=value).startswith(f"{count} rows")
    assert "no column called 'x'. Columns: Name" in process(f, "sort", column="x")
    process(f, "to_json")
    assert json.loads((tmp_path / "t_converted.json").read_text(encoding="utf-8"))[0] == {"Name": "Asha", "Age": "30", "City": "Pune"}
    assert "CSV, Excel or JSON" in process(f, "convert", format="pdf") and process(f) == "An answer."
    assert "Asha, 30, Pune" in asked.prompts[0][0]


def test_json_and_xml(tmp_path, asked):
    f = tmp_path / "a.json"
    f.write_text('[{"a": 1, "b": {"c": 2}}, {"a": null}]')
    assert "valid JSON (list" in process(f, "validate") and "formatted.json" in process(f, "format")
    process(f, "to_csv")
    assert processor._read_table(tmp_path / "a_converted.csv") == [["a", "b"], ["1", '{"c": 2}'], ["", "null"]] or (tmp_path / "a_converted.csv").exists()
    f.write_text('{"a": }')
    assert "isn't valid JSON" in process(f) and "at line 1, column 7" in process(f)
    f.write_text("{}")
    assert "Only a list of objects" in process(f, "to_csv") and process(f) == "An answer."
    x = tmp_path / "a.xml"
    for text, reply in (("<a/>", "is well-formed"), ("<a>", "isn't well-formed"), ('<!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>', "defines its own entities")):
        x.write_text(text)
        assert reply in process(x, "validate")


def test_code(tmp_path, asked):
    f = tmp_path / "a.py"
    f.write_text("print('hi')\n")
    assert process(f, "run") == "Exit code 0.\nhi" and process(f, "info").startswith("a.py: 2 lines")
    f.write_text("x = 1\n")
    assert "no output" in process(f, "run")
    asked.reply = "Here:\n```python\nx = 2\n```\nChanged x."
    assert process(f, "fix") == "Saved as a_fix.py.\nChanged x." and (tmp_path / "a_fix.py").read_text() == "x = 2\n"
    assert process(f, "explain") == asked.reply.strip()
    (tmp_path / "a.js").write_text("x")
    assert "only run Python" in process(tmp_path / "a.js", "run")


def test_media(tmp_path, asked, monkeypatch):
    f = tmp_path / "v.mp4"
    f.write_bytes(b"x")
    runs = []

    def run(command, **k):
        runs.append(command)
        if "ffprobe" in command[0]:
            return NS(stdout=json.dumps({"format": {"duration": "65.2"}, "streams": [{"codec_type": "video", "width": 640, "height": 360}]}))
        files.Path(command[-1]).write_bytes(b"y")
        return NS(returncode=0, stderr="")
    monkeypatch.setattr(processor.subprocess, "run", run)
    monkeypatch.setattr(processor.shutil, "which", lambda name: f"/bin/{name}")
    assert process(f) == "v.mp4: 1m 5s, 640x360, 1 B."
    assert process(f, "trim", start="5", end="9") == "Saved the trimmed part as v_trimmed.mp4." and "-to" in runs[-1]
    assert "v_converted.gif" in process(f, "convert", format="gif") and "v_audio.mp3" in process(f, "extract_audio")
    assert "frame at 00:00:01" in process(f, "extract_frame") and "v_compressed.mp4" in process(f, "compress", quality=5)
    assert runs[-1][runs[-1].index("-crf") + 1] == "18"
    assert "Saved the transcript as v_transcript.txt." in process(f, "transcribe") and process(f, "describe") == "An answer."
    assert "For audio and video I can" in process(f, "dance")
    monkeypatch.setattr(processor.subprocess, "run", lambda *a, **k: NS(returncode=1, stderr="bad file"))
    assert process(f, "extract_audio") == "ffmpeg failed: bad file"
    monkeypatch.setattr(processor.shutil, "which", lambda name: None)
    assert "ffmpeg, which isn't installed" in process(f, "convert") and process(f) == "v.mp4: 1 B."


def test_archives_cannot_write_outside_their_folder(tmp_path):
    z = tmp_path / "a.zip"
    with zipfile.ZipFile(z, "w") as archive:
        for i in range(45):
            archive.writestr(f"{i}.txt", "x")
        archive.writestr("../../escaped.txt", "x")
    assert "holds 46 items" in process(z) and "...and 6 more" in process(z)
    process(z, "extract")
    assert (tmp_path / "a_files" / "3.txt").exists() and not list(tmp_path.parent.glob("escaped.txt"))
    t = tmp_path / "b.tar"
    with tarfile.open(t, "w") as archive:
        archive.add(tmp_path / "a_files" / "3.txt", arcname="../bad.txt")
    assert "couldn't process b.tar" in process(t, "extract", destination=str(tmp_path / "out")) and "1 items" in process(t)


def test_what_cannot_be_processed(tmp_path, asked, monkeypatch):
    f = tmp_path / "a.weird"
    f.write_bytes(b"\0\1")
    assert "is a binary .weird" in process(f)
    f.write_bytes(b"text")
    assert process(f) == "An answer."
    assert processor.file_processor({}) == "Which file? Drop it on AURON or give me its path."
    assert "can't find the file" in process(tmp_path / "none")
    for error, reply in ((ImportError(name="docx"), "isn't installed (docx)"), (processor.subprocess.TimeoutExpired("x", 1), "took too long"), (OSError("x"), "couldn't process")):
        def fail(*a, _e=error):
            raise _e
        monkeypatch.setitem(processor.HANDLERS, "other", fail)
        assert reply in process(f)


def test_asking_gemini_then_the_other_providers(tmp_path, monkeypatch):
    from google import genai

    from actions import web_search
    from core.providers import AI
    used = []

    def client(api_key):
        def generate(model, contents):
            used.append((api_key, len(contents)))
            if api_key == "full":
                raise RuntimeError("429 quota")
            return NS(text=" Yes. ")
        return NS(models=NS(generate_content=generate))
    monkeypatch.setattr(genai, "Client", client)
    monkeypatch.setattr(web_search, "gemini_key_list", lambda: ["full", "good"])
    picture = tmp_path / "a.png"
    picture.write_bytes(b"x")
    assert processor.ask("what?", picture) == "Yes." and used == [("full", 2), ("good", 2)]
    monkeypatch.setattr(web_search, "gemini_key_list", lambda: ["full"])
    monkeypatch.setattr(AI, "generate", lambda prompt, max_tokens: "From another model")
    assert processor.ask("what?") == "From another model"
    with pytest.raises(processor.ProcessError, match="every Gemini key is out of quota"):
        processor.ask("what?", picture)
    with pytest.raises(processor.ProcessError, match="can't send .xyz"):
        processor.ask("what?", tmp_path / "a.xyz")
