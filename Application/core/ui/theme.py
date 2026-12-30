"""The design tokens every AURON window shares: colours, type, corners and spacing."""
from __future__ import annotations

from PyQt6.QtGui import QColor


def _hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _shade(h: str, k: float) -> str:
    """Darken a #RRGGBB colour by factor k (0..1)."""
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(v * k))) for v in _hex_rgb(h))


def _load_theme() -> dict:
    """Appearance/performance prefs saved from Settings (defaults on any error)."""
    defaults = {"accent": "#00AFFF", "accent2": "#00FF88", "ambient_glow": True,
                "hud_quality": "balanced", "hud_fps": "balanced",
                "hud_style": "reactor"}
    try:
        from core.settings_store import load_ui_prefs
        return {**defaults, **load_ui_prefs()}
    except Exception:
        return defaults


_THEME = _load_theme()


class C:
    """Premium palette — two accents (blue / green) + grayscale glass tones."""

    # Surfaces
    BG        = "#050505"   # deep matte black
    GLASS     = "#101214"   # glass fill
    PANEL     = "#14181F"   # panel fill
    PANEL2    = "#0C0E11"   # deeper glass base

    # Accents (the only two) — user-selectable in Settings › Appearance
    BLUE      = _THEME["accent"]
    GREEN     = _THEME["accent2"]
    BLUE_T    = _hex_rgb(BLUE)                       # (r, g, b)
    GREEN_T   = _hex_rgb(GREEN)
    BLUE_RGB  = ", ".join(map(str, BLUE_T))          # "r, g, b" for rgba() in QSS
    GREEN_RGB = ", ".join(map(str, GREEN_T))

    # Text hierarchy
    TEXT      = "#FFFFFF"
    WHITE     = "#FFFFFF"
    SECONDARY = "#B8BDC5"
    TEXT_MED  = "#B8BDC5"
    MUTED     = "#7A7F87"
    TEXT_DIM  = "#5E646B"

    # Hairline borders (one shared token — was previously undefined)
    BORDER    = "rgba(255, 255, 255, 0.06)"

    # Status
    SUCCESS   = GREEN
    WARN      = "#E0A13C"
    ERROR     = "#E05555"

    # Chat
    CHAT_AI   = BLUE
    CHAT_USER = "#EAF0F6"

    # Legacy compatibility aliases
    PRI       = BLUE
    PRI_DIM   = _shade(BLUE, 0.73)
    PRI_GHO   = _shade(BLUE, 0.09)
    SEC       = GREEN
    SEC_DIM   = _shade(GREEN, 0.67)
    WARN_     = WARN
    ERROR_    = ERROR
    MUTED_C   = ERROR
    BAR_BG    = BLUE
    ACC       = BLUE
    ACC2      = GREEN
    C_GREEN   = GREEN
    BORDER_B  = BLUE
    BORDER_G  = GREEN
    RED       = ERROR
    GLOW      = BLUE


def _mix(a: tuple, b: tuple, k: float) -> tuple[int, int, int]:
    """Blend colour a towards b by k (0..1)."""
    return tuple(int(x + (y - x) * k) for x, y in zip(a, b))


_WHITE_T = (255, 255, 255)
# Arc Reactor ring colour per state (idle cyan, listening blue, thinking
# violet, speaking gold; muted is a dim grey).
_REACTOR_COLORS = {
    "IDLE":      (34, 211, 238),
    "LISTENING": (47, 123, 255),
    "THINKING":  (168, 85, 247),
    "SPEAKING":  (251, 191, 36),
    "MUTED":     (110, 116, 124),
}


def _orb_tint(blend: float, eb: int) -> tuple[int, int, int]:
    """Orb particle colour: secondary accent -> primary accent by ``blend``,
    lifted on red with energy bucket ``eb`` (matches the original blue/green
    orb exactly with the default accents)."""
    (r2, g2, b2), (r1, g1, b1) = C.GREEN_T, C.BLUE_T
    r = r2 + (r1 - r2) * blend
    g = g2 + (g1 - g2) * blend
    b = b2 + (b1 - b2) * blend
    lift = 40 + int((eb + 0.5) / 3.0 * 60)
    return min(255, int(r) + lift), max(0, min(255, int(g))), max(0, min(255, int(b)))


class T:
    """Type scale (pixel sizes). Every text in the shell picks one of these."""
    MICRO   = 9     # tiny meta labels (stat captions, shortcut hints)
    CAPTION = 10    # timestamps, helper text, section labels
    SMALL   = 11    # secondary rows, nav items
    BODY    = 12    # chat, inputs, primary rows
    TITLE   = 14    # card titles
    H2      = 18    # overlay titles
    H1      = 24    # hero numbers / clock


class R:
    """Corner radii."""
    SM = 8      # chips, small buttons
    MD = 10     # inputs, nav items, buttons
    LG = 14     # cards, panels
    XL = 20     # overlays / dialogs


class S:
    """Spacing scale (4 px grid)."""
    XS, SM, MD, LG, XL = 4, 8, 12, 16, 24


_SCROLLBAR_QSS = """
    QScrollBar:vertical {
        background: transparent; width: 6px; margin: 4px 1px; border: none;
    }
    QScrollBar::handle:vertical {
        background: rgba(255, 255, 255, 0.10);
        border-radius: 3px; min-height: 24px;
    }
    QScrollBar::handle:vertical:hover { background: rgba(255, 255, 255, 0.22); }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
    QScrollBar:horizontal { height: 0; }
"""


def qcol(h: str, a: int = 255) -> QColor:
    c = QColor(h); c.setAlpha(a); return c
