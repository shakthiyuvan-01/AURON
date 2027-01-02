"""The area a file is dropped on, and how files are described."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRectF, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import QFileDialog, QWidget

from core.ui.drawing import _brush, _font, _pen
from core.ui.icons import icon_pm
from core.ui.theme import C

# kind: (icon, icon colour, name in the file dialog, extensions)
_KINDS = {
    "image": ("image", "#00d4ff", "Images", "bmp gif ico jpeg jpg png svg tiff webp"),
    "video": ("video", "#ff6b5e", "Video", "avi flv m4v mkv mov mp4 webm wmv"),
    "audio": ("audio", "#cc6bff", "Audio", "aac flac m4a mp3 ogg opus wav wma"),
    "pdf": ("file-text", "#ff5a5a", "PDF", "pdf"),
    "word": ("file-text", "#5a8bff", "Word", "doc docx"),
    "excel": ("table", "#44bb66", "Spreadsheets", "ods xls xlsx"),
    "pptx": ("presentation", "#ff7a3d", "Presentations", "ppt pptx"),
    "text": ("file-text", "#b0b4ba", "Text", "log md rst txt"),
    "data": ("database", "#66ccf0", "Data", "csv json tsv xml"),
    "code": ("code", "#e5c44a", "Code",
             "c cpp cs css go html java js jsx kt lua php py rb rs sh sql swift ts tsx"),
    "archive": ("archive", "#ff9a44", "Archives", "7z bz2 gz rar tar xz zip"),
}
_UNKNOWN_ICON = ("file", "#9aa0a6")
_KIND_OF = {ext: kind for kind, (*_look, exts) in _KINDS.items() for ext in exts.split()}


def _file_category(path: Path) -> str:
    return _KIND_OF.get(path.suffix[1:].lower(), "unknown")


def _file_icon(path: Path) -> tuple[str, str]:
    """The icon for a file, and its colour."""
    kind = _KINDS.get(_file_category(path))
    return kind[:2] if kind else _UNKNOWN_ICON


def _fmt_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    amount, unit = float(size), "B"
    for unit in ("KB", "MB", "GB"):
        amount /= 1024
        if amount < 1024:
            break
    return f"{amount:.1f} {unit}"


def _size_of(path: Path) -> str:
    """A file's size in words, or dashes when it has gone since it was picked."""
    try:
        return _fmt_size(path.stat().st_size)
    except OSError:
        return "--"


def _dialog_filter() -> str:
    kinds = (f"{name} ({' '.join('*.' + ext for ext in exts.split())})"
             for _icon, _color, name, exts in _KINDS.values())
    return ";;".join(["All files (*)", *kinds])


def _dropped_file(mime) -> str | None:
    """The first real file in what is being dragged. Folders and web links do not count."""
    paths = (url.toLocalFile() for url in mime.urls() if url.isLocalFile())
    return next((path for path in paths if Path(path).is_file()), None)


class FileDropZone(QWidget):
    """Drop a file, or click to pick one. The cross on the right lets go of it."""

    file_selected = pyqtSignal(str)
    _CROSS_W = 34

    def __init__(self, parent=None):
        super().__init__(parent)
        self._file: Path | None = None
        self._size = ""
        self._dragging = False
        self._dash = 0.0
        self.setFixedHeight(92)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)       # repaint when the pointer comes or goes
        self.setAccessibleName("File upload")
        # The outline only moves while a file is held over it.
        self._march = QTimer(self, interval=40)
        self._march.timeout.connect(self._advance)

    def current_file(self) -> str | None:
        return str(self._file) if self._file else None

    def clear_file(self) -> None:
        self._file = None
        self.update()

    def choose(self, path: str) -> None:
        self._file = Path(path)
        self._size = _size_of(self._file)
        self.update()
        self.file_selected.emit(str(self._file))        # with backslashes on Windows, where Qt gives slashes

    # ── Dragging and clicking ───────────────────────────────────────────────

    def _set_dragging(self, on: bool) -> None:
        self._dragging = on
        if on:
            self._march.start()
        else:
            self._march.stop()
        self.update()

    def _advance(self) -> None:
        self._dash = (self._dash + 0.8) % 20
        self.update()

    def dragEnterEvent(self, event) -> None:
        if _dropped_file(event.mimeData()):
            event.acceptProposedAction()
            self._set_dragging(True)

    def dragLeaveEvent(self, _event) -> None:
        self._set_dragging(False)

    def dropEvent(self, event) -> None:
        self._set_dragging(False)
        path = _dropped_file(event.mimeData())
        if path:
            event.acceptProposedAction()
            self.choose(path)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._file and event.position().x() > self.width() - self._CROSS_W:
            self.clear_file()
            return
        path, _kind = QFileDialog.getOpenFileName(
            self, "Choose a file for AURON", str(Path.home()), _dialog_filter())
        if path:
            self.choose(path)

    # ── Painting ────────────────────────────────────────────────────────────

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        lit = self._dragging or self.underMouse()
        edge = C.GREEN if self._file else C.BLUE if lit else C.WHITE
        outline = QPen(_pen(edge, 1.0, 95 if self._dragging else 60 if lit else 20))
        outline.setStyle(Qt.PenStyle.DashLine)
        outline.setDashOffset(self._dash)
        p.setPen(outline)
        p.setBrush(_brush(C.GLASS, 150 if lit else 120))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(3, 3, -3, -3), 16, 16)
        if self._dragging:
            self._paint_invitation(p, C.BLUE, "Let go to add this file", "")
        elif self._file:
            self._paint_file(p)
        else:
            self._paint_invitation(p, C.BLUE if lit else C.MUTED,
                                   "Drop a file here, or click to choose one",
                                   "Pictures, video, sound, documents and code")

    def _paint_invitation(self, p: QPainter, color: str, first: str, second: str) -> None:
        icon = 22
        top = (self.height() - (56 if second else 42)) / 2
        p.drawPixmap(int((self.width() - icon) / 2), int(top), icon_pm("upload", color, icon))
        line = QRectF(0, top + icon + 4, self.width(), 16)
        p.setPen(_pen(C.SECONDARY))
        p.setFont(_font(11, QFont.Weight.DemiBold))
        p.drawText(line, Qt.AlignmentFlag.AlignCenter, first)
        p.setPen(_pen(C.MUTED))
        p.setFont(_font(9))
        p.drawText(line.translated(0, 16), Qt.AlignmentFlag.AlignCenter, second)

    def _paint_file(self, p: QPainter) -> None:
        middle = self.height() / 2
        name, color = _file_icon(self._file)
        p.drawPixmap(16, int(middle - 11), icon_pm(name, color, 22))
        p.drawPixmap(self.width() - 26, int(middle - 6), icon_pm("x", C.MUTED, 12))

        font = _font(12, QFont.Weight.DemiBold)
        room = QRectF(50, middle - 18, self.width() - 50 - self._CROSS_W, 18)
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        p.setFont(font)
        p.setPen(_pen(C.TEXT))
        p.drawText(room, left, QFontMetrics(font).elidedText(
            self._file.name, Qt.TextElideMode.ElideMiddle, int(room.width())))
        p.setFont(_font(10))
        p.setPen(_pen(C.MUTED))
        kind = self._file.suffix[1:].upper() or "FILE"
        p.drawText(room.translated(0, 18), left, f"{kind}  ·  {self._size}")
