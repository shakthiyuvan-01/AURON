"""Word documents."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from core.documents.markup import Block, runs


@dataclass(frozen=True)
class Look:
    """How one type of document is set. ``brief`` tells the AI what to write."""
    brief: str
    font: str = "Calibri"
    size: float = 11
    accent: str = "1F4E79"
    margin_cm: float = 2.3
    centered: bool = False
    landscape: bool = False
    framed: bool = False
    show_title: bool = True
    page_numbers: bool = False


LOOKS = {
    "generic": Look("a clear, well organised document"),
    "letter": Look("the body of a letter, without the address, date, greeting or signature",
                   font="Cambria", show_title=False),
    "report": Look("a report with a short summary, findings, and recommendations", page_numbers=True),
    "resume": Look("a one page resume with a profile, experience, education and skills",
                   size=10.5, margin_cm=1.8),
    "invoice": Look("an invoice: who it is from and to, a table of items with quantity, price and "
                    "amount, the total, and how to pay", accent="2E5E4E"),
    "certificate": Look("the two or three sentences of a certificate: who receives it, for what, and when",
                        font="Georgia", size=16, accent="8A6D1D", centered=True, landscape=True, framed=True),
    "flyer": Look("a flyer: one strong line, a few short points, and what to do next",
                  size=15, accent="B3341F", centered=True),
    "story": Look("a short story", font="Georgia", size=12, page_numbers=True),
}


def _add_runs(paragraph, text: str) -> None:
    for run in runs(text):
        written = paragraph.add_run(run.text)
        written.bold = run.bold or None
        written.italic = run.italic or None


def _page_number(section) -> None:
    paragraph = section.footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    number = OxmlElement("w:fldSimple")
    number.set(qn("w:instr"), "PAGE")
    paragraph._p.append(number)


def _frame(section, color: str) -> None:
    borders = OxmlElement("w:pgBorders")
    borders.set(qn("w:offsetFrom"), "page")
    for side in ("top", "left", "bottom", "right"):
        edge = OxmlElement(f"w:{side}")
        for key, value in (("val", "double"), ("sz", "18"), ("space", "24"), ("color", color)):
            edge.set(qn(f"w:{key}"), value)
        borders.append(edge)
    # Word wants the border after the margins and before the columns.
    section._sectPr.find(qn("w:pgMar")).addnext(borders)


def _new(look: Look):
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    if look.landscape:
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = section.page_height, section.page_width
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Cm(look.margin_cm))
    if look.framed:
        _frame(section, look.accent)
    if look.page_numbers:
        _page_number(section)

    body = document.styles["Normal"]
    body.font.name, body.font.size = look.font, Pt(look.size)
    body.paragraph_format.space_after = Pt(look.size * 0.7)
    for name, scale in (("Title", 2.3), ("Heading 1", 1.55), ("Heading 2", 1.3), ("Heading 3", 1.1)):
        style = document.styles[name]
        style.font.name, style.font.size = look.font, Pt(look.size * scale)
        style.font.color.rgb = RGBColor.from_string(look.accent)
        fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
        for theme in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            fonts.attrib.pop(qn(f"w:{theme}"), None)   # the theme font would win over ours
    return document


def add_blocks(document, blocks: list[Block], centered: bool = False) -> None:
    def place(paragraph):
        if centered:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        return paragraph

    for block in blocks:
        if block.kind == "heading":
            place(document.add_heading(block.text, level=min(max(block.level - 1, 1), 3)))
        elif block.kind in ("bullets", "numbers"):
            style = "List Bullet" if block.kind == "bullets" else "List Number"
            for item in block.items:
                _add_runs(document.add_paragraph(style=style), item)
        elif block.kind == "table":
            table = document.add_table(rows=0, cols=len(block.rows[0]), style="Light Grid Accent 1")
            for row in block.rows:
                for cell, value in zip(table.add_row().cells, row):
                    _add_runs(cell.paragraphs[0], value)
            document.add_paragraph()
        elif block.kind == "rule":
            document.add_paragraph()
        else:
            _add_runs(place(document.add_paragraph(style="Quote" if block.kind == "quote" else None)), block.text)


def save(path: Path, title: str, blocks: list[Block], doc_type: str = "generic",
         author: str = "", recipient: str = "") -> None:
    look = LOOKS.get(doc_type, LOOKS["generic"])
    document = _new(look)
    document.core_properties.title = title
    document.core_properties.author = author or "AURON"

    if doc_type == "letter":
        document.add_paragraph(f"{date.today():%d %B %Y}")
        document.add_paragraph(f"Dear {recipient or 'Sir or Madam'},")
    if look.show_title:
        heading = document.add_paragraph(title, style="Title")
        if look.centered:
            heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if author and doc_type in ("report", "story"):
            document.add_paragraph(f"By {author}")
    add_blocks(document, blocks, look.centered)
    if doc_type == "letter":
        document.add_paragraph("Yours sincerely,")
        document.add_paragraph(f"\n{author or '[Your name]'}")
    document.save(str(path))


def paragraphs(path: Path) -> list[str]:
    return [paragraph.text for paragraph in Document(str(path)).paragraphs]


def revise(path: Path, replacements: dict[int, str], addition: list[Block]) -> int:
    """Rewrites paragraphs by number and adds blocks at the end; returns the number of changes."""
    document = Document(str(path))
    existing = document.paragraphs
    changed = 0
    for number, text in replacements.items():
        if 0 <= number < len(existing) and existing[number].text != text:
            existing[number].text = text     # keeps the paragraph's style
            changed += 1
    add_blocks(document, addition)
    document.save(str(path))
    return changed + len(addition)
