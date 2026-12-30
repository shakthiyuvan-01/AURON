"""The Word, PDF, PowerPoint and Excel tools, with a pretend AI and Desktop."""
import json

import pytest

from actions import docx_tools, office_builder, pdf_tools, ppt_builder
from core.documents import drafting, files, markup, sheets, slides


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr("core.user_paths.desktop_dir", lambda: tmp_path)
    monkeypatch.setattr(files, "show", lambda path: True)
    monkeypatch.setattr(drafting, "write", lambda *a, **k: "## First part\n\nSome **bold** text.\n\n- one\n- two")
    monkeypatch.setattr(drafting, "ask_json", lambda *a, **k: {})
    return tmp_path


def no_ai(*args, **kwargs):
    raise drafting.DraftFailed("offline")


# ── Markup ──────────────────────────────────────────────────────────────────

def test_markup_reads_every_kind_of_block():
    blocks = markup.parse("# Top\nline one\nline two\n\n- a\n- b\n1. x\n\n| H | I |\n|---|---|\n| 1 |\n\n> said\n---")
    assert [b.kind for b in blocks] == ["heading", "text", "bullets", "numbers", "table", "quote", "rule"]
    assert blocks[1].text == "line one line two"
    assert blocks[4].rows == [["H", "I"], ["1", ""]]


def test_emphasis_leaves_plain_asterisks_alone():
    assert markup.runs("2 * 3 * 4") == [markup.Run("2 * 3 * 4")]
    assert [r.bold for r in markup.runs("a **b** c")] == [False, True, False]
    assert markup.plain("*x* and **y**") == "x and y"


def test_a_fence_around_the_whole_reply_is_dropped():
    assert markup.parse("```markdown\n# Hi\n```")[0].text == "Hi"


# ── Where files go ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("title, name", [("a/b: c?", "a b c"), ("..", "Document"), ("CON", "CON file"), ("", "Document")])
def test_file_names_are_safe(title, name):
    assert files.file_name(title) == name


def test_existing_files_are_never_replaced(desk):
    first = files.destination("Plan", ".pdf")
    first.write_text("x")
    assert files.destination("Plan", ".pdf").name == "Plan (2).pdf"


def test_a_requested_folder_or_name_is_used(desk):
    (desk / "Work").mkdir()
    assert files.destination("Plan", ".pdf", "Work") == desk / "Work" / "Plan.pdf"
    assert files.destination("Plan", ".pdf", "Work/v1.2") == desk / "Work" / "v1.2.pdf"


# ── Word ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("doc_type", ["letter", "report", "resume", "invoice", "certificate", "flyer", "story",
                                      "generic", "made up"])
def test_every_word_type_opens_again(desk, doc_type):
    from docx import Document

    said = docx_tools.word_document({"title": "Trip", "doc_type": doc_type, "author": "Ada", "recipient": "Bo"})
    assert "Trip.docx" in said
    text = "\n".join(p.text for p in Document(str(desk / "Trip.docx")).paragraphs)
    assert "First part" in text and "Some bold text." in text
    assert ("Dear Bo," in text) == (doc_type == "letter")


def test_word_uses_the_users_own_text_when_it_is_finished(desk, monkeypatch):
    monkeypatch.setattr(drafting, "write", no_ai)
    docx_tools.word_document({"title": "Mine", "content": "One\n\nTwo\n\n| A | B |\n|---|---|\n| 1 | 2 |"})
    from docx import Document
    document = Document(str(desk / "Mine.docx"))
    assert document.tables[0].cell(1, 1).text == "2"


def test_word_says_when_no_ai_answered(desk, monkeypatch):
    monkeypatch.setattr(drafting, "write", no_ai)
    assert "couldn't write" in docx_tools.word_document({"title": "X"})
    assert not list(desk.iterdir())
    assert "No AI was reachable" in docx_tools.word_document({"title": "X", "content": "milk, eggs"})


def test_word_edit_changes_only_what_was_asked_and_keeps_a_copy(desk, monkeypatch):
    from docx import Document

    docx_tools.word_document({"title": "Note", "content": "First line\n\nSecond line\n\nThird line"})
    before = [p.text for p in Document(str(desk / "Note.docx")).paragraphs]
    at = before.index("Second line")
    monkeypatch.setattr(drafting, "ask_json", lambda *a, **k: {"replace": {str(at): "Changed", "99": "x"},
                                                              "append": "The end"})
    said = docx_tools.word_document({"action": "edit", "title": "Note", "content": "change line two"})
    after = [p.text for p in Document(str(desk / "Note.docx")).paragraphs]
    assert "2 changes" in said
    assert after == before[:at] + ["Changed"] + before[at + 1:] + ["The end"]
    assert [p.text for p in Document(str(desk / "Note (before edit).docx")).paragraphs] == before


def test_word_edit_that_the_ai_cannot_work_out_leaves_the_file(desk):
    docx_tools.word_document({"title": "Note", "content": "a\nb\nc\nd"})
    assert "as it was" in docx_tools.word_document({"action": "edit", "title": "Note", "content": "?"})
    assert "can't find" in docx_tools.word_document({"action": "edit", "title": "Nope", "content": "?"})
    assert len(list(desk.iterdir())) == 1


# ── PDF ─────────────────────────────────────────────────────────────────────

def test_pdf_is_written_with_every_kind_of_block(desk):
    text = "## A & B <c>\n\ntext **bold**\n\n- x\n\n1. y\n\n| H |  I |\n|---|---|\n| 1 | 2 |\n\n> q\n\n---\n\nend"
    assert "Guide.pdf" in pdf_tools.create_pdf({"title": "Guide <1>", "content": text, "output_path": "Guide"})
    assert (desk / "Guide.pdf").read_bytes().startswith(b"%PDF")


# ── Slides ──────────────────────────────────────────────────────────────────

PLAN = {"subtitle": "Sub", "slides": [
    {"title": "One", "layout": "points", "points": ["a", "b", "c"], "notes": "say this"},
    {"title": "Two", "layout": "columns", "points": ["a", "b", "c"]},
    {"title": "Three", "layout": "statement", "points": ["big", "small"]},
    {"title": "Four", "points": []}, {"points": ["no title"]}, "junk"]}


def test_a_deck_has_real_titles_and_notes(desk, monkeypatch):
    from pptx import Presentation

    monkeypatch.setattr(drafting, "ask_json", lambda *a, **k: PLAN)
    assert "5 slides" in office_builder.create_presentation({"title": "Bees", "theme": "nature"})
    deck = Presentation(str(desk / "Bees.pptx"))
    assert [s.shapes.title.text for s in deck.slides] == ["Bees", "One", "Two", "Three", "Four"]
    assert deck.slides[1].notes_slide.notes_text_frame.text == "say this"


def test_a_deck_never_has_more_slides_than_asked(desk, monkeypatch):
    from pptx import Presentation

    many = {"slides": [{"title": f"S{i}", "points": ["x"]} for i in range(40)]}
    monkeypatch.setattr(drafting, "ask_json", lambda *a, **k: many)
    ppt_builder.create_presentation({"topic": "Bees", "slides": 99})
    assert len(Presentation(str(desk / "Bees.pptx")).slides) == 15


def test_without_an_ai_the_outline_is_used(desk):
    assert "only has your outline" in office_builder.create_presentation({"title": "T", "outline": "# A\n- x\n# B\n- y"})
    assert "no AI provider" in office_builder.create_presentation({"title": "T"})
    assert "about?" in ppt_builder.create_presentation({})


def test_themes_follow_the_request_then_the_topic():
    assert slides.pick_theme("something dark") is slides.THEMES["night"]
    assert slides.pick_theme("", "climate change") is slides.THEMES["leaf"]
    assert slides.pick_theme("", "") is slides.THEMES["slate"]


# ── Spreadsheets ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("data, headers, rows", [
    ('[["a", 1], ["b", 2]]', ["N", "V"], [["a", 1], ["b", 2]]),
    ('[{"n": "a", "v": 1}, {"n": "b"}]', ["n", "v"], [["a", 1], ["b", None]]),
    ('{"headers": ["n"], "rows": [["a"]]}', ["n"], [["a"]]),
    ("n,v\na,1", ["n", "v"], [["a", "1"]]),
    ("a monthly budget, with rent", [], []),
])
def test_rows_are_read_from_json_and_csv(data, headers, rows):
    given = headers if data.startswith("[[") else []
    assert sheets.rows_from(data, given) == (headers, rows)


@pytest.mark.parametrize("text, value", [("1,200.50", 1200.5), ("42", 42), ("007", "007"), ("0.5", 0.5),
                                         ("4111111111111111", "4111111111111111"), ("x", "x"), (None, None)])
def test_only_real_amounts_become_numbers(text, value):
    assert sheets.cell_value(text) == value


def test_a_sheet_keeps_formulas_but_not_commands(desk):
    from openpyxl import load_workbook

    data = json.dumps([["rent", "900"], ["sum", "=SUM(B2:B2)"], ["bad", '=HYPERLINK("http://x","y")']])
    assert "3 rows" in office_builder.create_spreadsheet({"title": "Cost: [1]", "headers": ["Item", "Item"], "data": data})
    sheet = load_workbook(str(next(desk.glob("*.xlsx")))).active
    assert [c.value for c in sheet[1]] == ["Item", "Item 2"]
    assert sheet["B2"].value == 900
    assert sheet["B3"].data_type == "f"
    assert sheet["B4"].data_type == "s"


def test_a_described_sheet_is_drafted_and_says_so(desk, monkeypatch):
    monkeypatch.setattr(drafting, "ask_json", lambda *a, **k: {"headers": ["A"], "rows": [[1], [2]]})
    assert "AI filled them in" in office_builder.create_spreadsheet({"title": "B", "data": "a budget"})
    monkeypatch.setattr(drafting, "ask_json", lambda *a, **k: {})
    assert "couldn't turn that" in office_builder.create_spreadsheet({"title": "B", "data": "a budget"})
    assert "which columns" in office_builder.create_spreadsheet({"title": "B"})
