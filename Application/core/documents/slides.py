"""PowerPoint decks: a plan of slides, drawn with python-pptx on a blank deck.

A plan is a list of dicts: ``title``, ``points`` (short lines), and optionally
``layout`` (points, columns, statement or section) and ``notes``.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

from core.documents.markup import plain

LAYOUTS = ("points", "columns", "statement", "section")
_WIDTH, _HEIGHT = Inches(13.333), Inches(7.5)
_LEFT = Inches(0.9)
_TEXT_WIDTH = Emu(_WIDTH - 2 * _LEFT)


@dataclass(frozen=True)
class Theme:
    paper: str
    ink: str
    accent: str
    accent_ink: str
    font: str
    words: tuple[str, ...]      # what in a request picks this theme


THEMES = {
    "slate": Theme("F7F9FB", "1D2733", "255F85", "FFFFFF", "Calibri",
                   ("business", "corporate", "professional", "finance", "sales", "report")),
    "night": Theme("10151D", "E8EDF3", "35C2D6", "0B1016", "Segoe UI",
                   ("dark", "tech", "technology", "ai", "robot", "software", "cyber", "space", "gaming")),
    "leaf": Theme("F6F8F1", "24301F", "4B7F3A", "FFFFFF", "Calibri",
                  ("nature", "green", "environment", "climate", "health", "food", "farming", "biology")),
    "ember": Theme("FFF8F2", "33211A", "C4512D", "FFFFFF", "Trebuchet MS",
                   ("warm", "creative", "marketing", "art", "travel", "sport", "event", "festival")),
    "plain": Theme("FFFFFF", "202020", "444444", "FFFFFF", "Arial",
                   ("plain", "simple", "minimal", "clean", "school", "academic")),
}


def pick_theme(wanted: str, topic: str = "") -> Theme:
    """The theme named or described in ``wanted``, else the one that suits the topic."""
    for text in (wanted, topic):
        words = set("".join(c if c.isalnum() else " " for c in str(text or "").lower()).split())
        for name, theme in THEMES.items():
            if name in words or words & set(theme.words):
                return theme
    return THEMES["slate"]


def clean_plan(raw, limit: int) -> list[dict]:
    """The usable slides of an AI reply, each with a title and some text."""
    slides = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        points = entry.get("points") or []
        if isinstance(points, str):
            points = points.splitlines()
        points = [plain(str(point)).strip(" -•\t") for point in points if isinstance(point, (str, int, float))]
        points = [point for point in points if point][:8]
        title = plain(str(entry.get("title") or "")).strip()
        if title:
            layout = entry.get("layout") if entry.get("layout") in LAYOUTS else "points"
            slides.append({"title": title, "points": points, "layout": layout if points else "section",
                           "notes": str(entry.get("notes") or "").strip()})
    return slides[:limit]


class _Deck:
    def __init__(self, theme: Theme):
        self.theme = theme
        self.file = Presentation()
        self.file.slide_width, self.file.slide_height = _WIDTH, _HEIGHT

    def slide(self, background: str):
        # Layout 5 is "Title Only": the title stays a real title, so PowerPoint's
        # outline and screen readers can name the slide.
        slide = self.file.slides.add_slide(self.file.slide_layouts[5])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = RGBColor.from_string(background)
        return slide

    def bar(self, slide, left, top, width, height, color: str) -> None:
        shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, height)
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor.from_string(color)
        shape.line.fill.background()

    def fill(self, box, lines: list[str], size: float, color: str, *, bold: bool = False, bullet: bool = False,
             align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP) -> None:
        frame = box.text_frame
        frame.word_wrap, frame.vertical_anchor = True, anchor
        for index, line in enumerate(lines):
            paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            paragraph.alignment, paragraph.space_after = align, Pt(size * 0.55)
            run = paragraph.add_run()
            run.text = f"•  {line}" if bullet else line
            run.font.name, run.font.size, run.font.bold = self.theme.font, Pt(size), bold
            run.font.color.rgb = RGBColor.from_string(color)

    def title(self, slide, text: str, top, height, size: float, color: str, **how) -> None:
        box = slide.shapes.title
        box.left, box.top, box.width, box.height = _LEFT, top, _TEXT_WIDTH, height
        self.fill(box, [text], size, color, bold=True, **how)

    def text(self, slide, lines: list[str], left, top, width, height, size: float, color: str, **how) -> None:
        self.fill(slide.shapes.add_textbox(left, top, width, height), lines, size, color, **how)


def _points_size(lines: list[str], columns: int = 1) -> float:
    """A type size at which the lines fit the slide."""
    per_line = 78 // columns
    rows = sum(1 + len(line) // per_line for line in lines)
    return 24 if rows <= 6 else 20 if rows <= 9 else 17 if rows <= 12 else 14


def save(path: Path, title: str, subtitle: str, slides: list[dict], theme: Theme) -> None:
    deck = _Deck(theme)

    cover = deck.slide(theme.accent)
    deck.title(cover, title, Inches(2.2), Inches(2), 46 if len(title) < 45 else 34, theme.accent_ink,
               anchor=MSO_ANCHOR.BOTTOM)
    if subtitle:
        deck.text(cover, [subtitle], _LEFT, Inches(4.4), _TEXT_WIDTH, Inches(1.2), 22, theme.accent_ink)

    for number, entry in enumerate(slides, start=2):
        points, layout = entry["points"], entry["layout"]
        if layout == "section":
            slide = deck.slide(theme.accent)
            deck.title(slide, entry["title"], Inches(2.6), Inches(2.2), 38, theme.accent_ink,
                       anchor=MSO_ANCHOR.MIDDLE)
        else:
            slide = deck.slide(theme.paper)
            deck.bar(slide, Emu(0), Emu(0), Inches(0.28), _HEIGHT, theme.accent)
            deck.title(slide, entry["title"], Inches(0.5), Inches(1.1), 32, theme.accent, anchor=MSO_ANCHOR.MIDDLE)
            top, height = Inches(1.9), Inches(4.8)
            if layout == "statement":
                deck.text(slide, points[:1], _LEFT, top, _TEXT_WIDTH, Inches(2.6), 34, theme.ink,
                          anchor=MSO_ANCHOR.MIDDLE)
                if points[1:]:
                    deck.text(slide, points[1:], _LEFT, Inches(4.7), _TEXT_WIDTH, Inches(2), 18, theme.ink)
            elif layout == "columns" and len(points) > 1:
                half, gap = (len(points) + 1) // 2, Inches(0.5)
                width = Emu((_TEXT_WIDTH - gap) // 2)
                size = min(_points_size(points[:half], 2), _points_size(points[half:], 2))
                deck.text(slide, points[:half], _LEFT, top, width, height, size, theme.ink, bullet=True)
                deck.text(slide, points[half:], Emu(_LEFT + width + gap), top, width, height, size, theme.ink,
                          bullet=True)
            else:
                deck.text(slide, points, _LEFT, top, _TEXT_WIDTH, height, _points_size(points), theme.ink,
                          bullet=True)
            deck.text(slide, [str(number)], Inches(12.2), Inches(6.85), Inches(0.7), Inches(0.4), 12, theme.ink,
                      align=PP_ALIGN.RIGHT)
        if entry["notes"]:
            slide.notes_slide.notes_text_frame.text = entry["notes"]

    deck.file.core_properties.title = title
    deck.file.core_properties.author = "AURON"
    deck.file.save(str(path))
