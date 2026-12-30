"""PDF documents."""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFError, TTFont
from reportlab.platypus import (HRFlowable, ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from core.documents.markup import Block, runs

_INK, _ACCENT, _SOFT = HexColor("#22262B"), HexColor("#1F4E79"), HexColor("#EEF3F8")

# Regular, bold, italic, bold italic. The PDF's built-in Helvetica only has
# Western European letters, so a system font is used when there is one.
_FONT_SETS = (
    ("C:/Windows/Fonts", ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf")),
    ("/System/Library/Fonts/Supplemental", ("Arial.ttf", "Arial Bold.ttf", "Arial Italic.ttf",
                                            "Arial Bold Italic.ttf")),
    ("/usr/share/fonts/truetype/dejavu", ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans-Oblique.ttf",
                                          "DejaVuSans-BoldOblique.ttf")),
)
_FACES = ("AuronText", "AuronText-Bold", "AuronText-Italic", "AuronText-BoldItalic")


def _font() -> tuple[str, str]:
    """Names of the normal and the bold font."""
    if _FACES[0] in pdfmetrics.getRegisteredFontNames():
        return _FACES[0], _FACES[1]
    for folder, files in _FONT_SETS:
        try:
            for face, file in zip(_FACES, files):
                pdfmetrics.registerFont(TTFont(face, str(Path(folder) / file)))
        except (OSError, TTFError):
            continue
        pdfmetrics.registerFontFamily(_FACES[0], *_FACES)
        return _FACES[0], _FACES[1]
    return "Helvetica", "Helvetica-Bold"


def _rich(text: str) -> str:
    """AURON's emphasis as the tags reportlab understands."""
    parts = []
    for run in runs(text):
        piece = escape(run.text)
        parts.append(f"<b>{piece}</b>" if run.bold else f"<i>{piece}</i>" if run.italic else piece)
    return "".join(parts)


def _styles() -> dict[str, ParagraphStyle]:
    normal, bold = _font()
    text = ParagraphStyle("text", fontName=normal, fontSize=10.5, leading=15.5, textColor=_INK,
                          spaceAfter=8, alignment=TA_LEFT)
    styles = {"text": text,
              "title": ParagraphStyle("title", text, fontName=bold, fontSize=24, leading=29, textColor=_ACCENT),
              "byline": ParagraphStyle("byline", text, textColor=HexColor("#66707A")),
              "quote": ParagraphStyle("quote", text, leftIndent=16, textColor=HexColor("#4A545E")),
              "cell": ParagraphStyle("cell", text, fontSize=9.5, leading=12.5, spaceAfter=0),
              "head": ParagraphStyle("head", text, fontName=bold, fontSize=9.5, leading=12.5, spaceAfter=0,
                                     textColor=white)}
    for level, size in ((1, 16), (2, 13), (3, 11.5)):
        styles[f"h{level}"] = ParagraphStyle(f"h{level}", text, fontName=bold, fontSize=size, leading=size * 1.3,
                                             textColor=_ACCENT, spaceBefore=10, spaceAfter=5, keepWithNext=1)
    return styles


def _table(block: Block, styles, width: float) -> Table:
    rows = [[Paragraph(_rich(cell), styles["head" if index == 0 else "cell"]) for cell in row]
            for index, row in enumerate(block.rows)]
    table = Table(rows, colWidths=[width / len(rows[0])] * len(rows[0]), repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), _ACCENT),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [white, _SOFT]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, HexColor("#CBD5DF")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return table


def save(path: Path, title: str, blocks: list[Block], author: str = "") -> None:
    styles = _styles()
    page = SimpleDocTemplate(str(path), pagesize=A4, title=title, author=author or "AURON",
                             leftMargin=2.2 * cm, rightMargin=2.2 * cm, topMargin=2 * cm, bottomMargin=2 * cm)
    flow = [Paragraph(escape(title), styles["title"])]
    if author:
        flow.append(Paragraph(f"By {escape(author)}", styles["byline"]))
    flow.append(HRFlowable(width="100%", color=_ACCENT, thickness=1.2, spaceBefore=4, spaceAfter=14))

    for block in blocks:
        if block.kind == "heading":
            flow.append(Paragraph(escape(block.text), styles[f"h{min(max(block.level - 1, 1), 3)}"]))
        elif block.kind in ("bullets", "numbers"):
            entries = [ListItem(Paragraph(_rich(item), styles["text"])) for item in block.items]
            look = {"bulletType": "bullet", "start": "•"} if block.kind == "bullets" else {"bulletType": "1"}
            flow.append(ListFlowable(entries, leftIndent=16, **look))
        elif block.kind == "table":
            flow += [_table(block, styles, page.width), Spacer(1, 10)]
        elif block.kind == "rule":
            flow.append(HRFlowable(width="100%", color=HexColor("#CBD5DF"), spaceBefore=6, spaceAfter=10))
        else:
            flow.append(Paragraph(_rich(block.text), styles["quote" if block.kind == "quote" else "text"]))

    def number(canvas, _document) -> None:
        canvas.saveState()
        canvas.setFont(_font()[0], 8.5)
        canvas.setFillColor(HexColor("#7A848E"))
        canvas.drawCentredString(A4[0] / 2, 1.1 * cm, str(canvas.getPageNumber()))
        canvas.restoreState()

    page.build(flow, onFirstPage=number, onLaterPages=number)
