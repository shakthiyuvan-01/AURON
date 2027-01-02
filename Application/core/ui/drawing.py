"""Cached brushes, pens, fonts and gradients, and the glass effects drawn with them."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QGraphicsDropShadowEffect

from core.ui.paths import _OS
from core.ui.theme import C


_BRUSHES: dict = {}
_PENS:    dict = {}
_FONTS:   dict = {}
_GRADS:   dict = {}


def _brush(hexc: str, alpha: int = 255) -> QBrush:
    key = (hexc, alpha)
    b = _BRUSHES.get(key)
    if b is None:
        c = QColor(hexc)
        if alpha < 255:
            c.setAlpha(alpha)
        b = QBrush(c)
        _BRUSHES[key] = b
    return b


def _pen(hexc: str, width: float = 1.0, alpha: int = 255,
         style=Qt.PenStyle.SolidLine) -> QPen:
    sv = getattr(style, "value", style)   # PyQt6 enums need .value
    key = (hexc, round(width, 2), alpha, sv)
    p = _PENS.get(key)
    if p is None:
        c = QColor(hexc)
        if alpha < 255:
            c.setAlpha(alpha)
        p = QPen(c)
        p.setWidthF(width)
        p.setStyle(style)
        _PENS[key] = p
    return p


_FONT_FAMILY: str | None = None


def _ff() -> str:
    """Pick the platform's premium UI font family once (no DB query)."""
    global _FONT_FAMILY
    if _FONT_FAMILY is None:
        if _OS == "Windows":
            _FONT_FAMILY = "Segoe UI Variable Text"
        elif _OS == "Darwin":
            _FONT_FAMILY = "SF Pro Display"
        else:
            _FONT_FAMILY = "Inter"
    return _FONT_FAMILY


def _font(px: int, weight=QFont.Weight.Normal, ls: float = 0.0) -> QFont:
    key = (px, weight, round(ls, 2))
    f = _FONTS.get(key)
    if f is None:
        f = QFont(_ff())
        f.setPixelSize(px)
        f.setWeight(weight)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, ls)
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        _FONTS[key] = f
    return f


def _radial(cx: float, cy: float, r: float, stops: list[tuple[float, QColor]]):
    """Cached radial gradient keyed by geometry + color stops."""
    key = (round(cx, 1), round(cy, 1), round(r, 1),
           tuple((round(s, 3), c.name(), c.alpha()) for s, c in stops))
    g = _GRADS.get(key)
    if g is None:
        g = QRadialGradient(cx, cy, max(r, 0.1))
        for s, c in stops:
            g.setColorAt(s, c)
        _GRADS[key] = g
    return g


def _linear(x1, y1, x2, y2, stops):
    key = (round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1),
           tuple((round(s, 3), c.name(), c.alpha()) for s, c in stops))
    g = _GRADS.get(key)
    if g is None:
        g = QLinearGradient(x1, y1, x2, y2)
        for s, c in stops:
            g.setColorAt(s, c)
        _GRADS[key] = g
    return g


def _add_glow(widget, color: str = C.BLUE, radius: int = 20):
    glow = QGraphicsDropShadowEffect()
    glow.setBlurRadius(radius)
    glow.setColor(QColor(color))
    glow.setOffset(0, 0)
    widget.setGraphicsEffect(glow)
    return widget


def _add_glass_shadow(widget, blur: int = 26, alpha: int = 120):
    """Ultra-soft floating shadow — panels appear to hover above the desk."""
    glow = QGraphicsDropShadowEffect()
    glow.setBlurRadius(blur)
    c = QColor(0, 0, 0)
    c.setAlpha(alpha)
    glow.setColor(c)
    glow.setOffset(0, 6)
    widget.setGraphicsEffect(glow)
    return widget


def _paint_glass(p: QPainter, rect: QRectF, radius: float,
                 fill: str = C.GLASS, fill_a: int = 170,
                 border_a: int = 24, border_col: str = "#FFFFFF"):
    """Draw a premium glass panel — dark fill, hairline border, top sheen."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(_brush(fill, fill_a))
    p.setPen(_pen(border_col, 1.0, border_a))
    p.drawRoundedRect(rect, radius, radius)
    # top edge highlight (soft reflection)
    hi = QRectF(rect.x() + 1, rect.y() + 1, rect.width() - 2, max(1.0, rect.height() * 0.35))
    g = _linear(hi.x(), hi.y(), hi.x(), hi.y() + hi.height(),
                [(0.0, QColor(255, 255, 255, 14)),
                 (1.0, QColor(255, 255, 255, 0))])
    p.setBrush(QBrush(g))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(hi, max(1.0, radius - 1), max(1.0, radius - 1))
