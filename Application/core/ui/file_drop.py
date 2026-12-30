"""The area a file is dropped on, and how files are described."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRectF, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QDragEnterEvent, QDropEvent, QFont, QPainter, QPen
from PyQt6.QtWidgets import QFileDialog, QVBoxLayout, QWidget

from core.ui.drawing import _brush, _font, _pen
from core.ui.icons import icon_pm
from core.ui.theme import C


_FILE_ICONS = {
    "image":   ("image",      "#00d4ff"),
    "video":   ("video",      "#ff6b5e"),
    "audio":   ("audio",      "#cc6bff"),
    "pdf":     ("file-text",  "#ff5a5a"),
    "word":    ("file-text",  "#5a8bff"),
    "excel":   ("table",      "#44bb66"),
    "code":    ("code",       "#e5c44a"),
    "archive": ("archive",    "#ff9a44"),
    "pptx":    ("presentation", "#ff7a3d"),
    "text":    ("file-text",  "#b0b4ba"),
    "data":    ("database",   "#66ccf0"),
    "unknown": ("file",       "#9aa0a6"),
}
_EXT_TO_CAT = {
    **dict.fromkeys(["jpg","jpeg","png","gif","webp","bmp","tiff","svg","ico"], "image"),
    **dict.fromkeys(["mp4","avi","mov","mkv","wmv","flv","webm","m4v"],         "video"),
    **dict.fromkeys(["mp3","wav","ogg","m4a","aac","flac","wma","opus"],        "audio"),
    **dict.fromkeys(["pdf"],                                                     "pdf"),
    **dict.fromkeys(["doc","docx"],                                              "word"),
    **dict.fromkeys(["xls","xlsx","ods"],                                        "excel"),
    **dict.fromkeys(["ppt","pptx"],                                              "pptx"),
    **dict.fromkeys(["py","js","ts","jsx","tsx","html","css","java","c","cpp",
                     "cs","go","rs","rb","php","swift","kt","sh","sql","lua"],   "code"),
    **dict.fromkeys(["zip","rar","tar","gz","7z","bz2","xz"],                   "archive"),
    **dict.fromkeys(["txt","md","rst","log"],                                    "text"),
    **dict.fromkeys(["csv","tsv","json","xml"],                                  "data"),
}


def _file_category(path: Path) -> str:
    return _EXT_TO_CAT.get(path.suffix.lower().lstrip("."), "unknown")


def _fmt_size(size: int) -> str:
    if   size < 1024:    return f"{size} B"
    elif size < 1024**2: return f"{size/1024:.1f} KB"
    elif size < 1024**3: return f"{size/1024**2:.1f} MB"
    else:                return f"{size/1024**3:.1f} GB"


class FileDropZone(QWidget):
    file_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(92)
        self._current_file: str | None = None
        self._hovering  = False
        self._drag_over = False
        self._dash_offset = 0.0
        self._anim_tmr = QTimer(self)
        self._anim_tmr.timeout.connect(self._animate)
        self._anim_tmr.start(80)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._canvas = _DropCanvas(self)
        layout.addWidget(self._canvas)

    def _animate(self):
        # same visual dash speed at half the frame rate
        self._dash_offset = (self._dash_offset + 1.6) % 20
        self._canvas.update()

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag_over = True; self._canvas.update()

    def dragLeaveEvent(self, e):
        self._drag_over = False; self._canvas.update()

    def dropEvent(self, e: QDropEvent):
        self._drag_over = False
        urls = e.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if Path(path).is_file():
                self._set_file(path)
        self._canvas.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._browse()

    def enterEvent(self, e):
        self._hovering = True; self._canvas.update()

    def leaveEvent(self, e):
        self._hovering = False; self._canvas.update()

    def current_file(self) -> str | None:
        return self._current_file

    def clear_file(self):
        self._current_file = None; self._canvas.update()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select a file for AURON", str(Path.home()),
            "All Files (*.*);;"
            "Images (*.jpg *.jpeg *.png *.gif *.webp *.bmp *.svg);;"
            "Documents (*.pdf *.docx *.txt *.md *.pptx);;"
            "Data (*.csv *.xlsx *.json *.xml);;"
            "Code (*.py *.js *.ts *.html *.css *.java *.cpp *.go);;"
            "Audio (*.mp3 *.wav *.ogg *.m4a *.aac *.flac);;"
            "Video (*.mp4 *.avi *.mov *.mkv *.wmv *.webm);;"
            "Archives (*.zip *.rar *.tar *.gz *.7z)",
        )
        if path:
            self._set_file(path)

    def _set_file(self, path: str):
        self._current_file = path
        self._canvas.update()
        self.file_selected.emit(path)


class _DropCanvas(QWidget):
    def __init__(self, zone: FileDropZone):
        super().__init__(zone)
        self._z = zone

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        z    = self._z
        W, H = self.width(), self.height()
        R    = 16
        pad  = 3
        rect = QRectF(pad, pad, W - pad * 2, H - pad * 2)

        # glass fill
        if z._drag_over:
            fill_a, border_a = 30, 95
        elif z._hovering:
            fill_a, border_a = 150, 60
        else:
            fill_a, border_a = 120, 20
        p.setBrush(_brush(C.GLASS, fill_a))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(rect, R, R)

        # dashed hairline border
        if z._current_file:   bc = C.GREEN
        elif z._drag_over:    bc = C.BLUE
        elif z._hovering:     bc = C.BLUE
        else:                 bc = C.WHITE
        pen = QPen(_pen(bc, 1.0, border_a))
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setDashOffset(z._dash_offset)
        p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, R, R)

        if z._current_file:   self._paint_file(p, W, H)
        elif z._drag_over:    self._paint_drag_over(p, W, H)
        else:                 self._paint_idle(p, W, H, z._hovering)

    def _paint_idle(self, p, W, H, hover):
        cx, cy = W / 2, H / 2 - 4
        col = C.PRI if hover else C.MUTED
        pm = icon_pm("upload", col, 20)
        p.drawPixmap(int(cx - 10), int(cy - 24), pm)

        p.setFont(_font(9, QFont.Weight.DemiBold))
        p.setPen(_pen(C.TEXT if hover else C.SECONDARY, 1))
        p.drawText(QRectF(0, cy + 4, W, 14), Qt.AlignmentFlag.AlignCenter,
                   "Drop file or click to browse")
        p.setFont(_font(8))
        p.setPen(_pen(C.MUTED, 1))
        p.drawText(QRectF(0, cy + 22, W, 12), Qt.AlignmentFlag.AlignCenter,
                   "Images · Video · Audio · PDF · Docs · Code")

    def _paint_drag_over(self, p, W, H):
        cx, cy = W / 2, H / 2
        pm = icon_pm("upload", C.BLUE, 26)
        p.drawPixmap(int(cx - 13), int(cy - 40), pm)
        p.setFont(_font(12, QFont.Weight.Bold))
        p.setPen(_pen(C.BLUE, 1))
        p.drawText(QRectF(0, cy - 6, W, 18), Qt.AlignmentFlag.AlignCenter, "DROP")
        p.setFont(_font(9))
        p.drawText(QRectF(0, cy + 16, W, 14), Qt.AlignmentFlag.AlignCenter,
                   "Release to load")

    def _paint_file(self, p, W, H):
        path = Path(self._z._current_file)
        cat  = _file_category(path)
        icon_name, icon_col = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        try:
            size_str = _fmt_size(path.stat().st_size)
        except OSError:
            size_str = "--"          # file vanished after selection — never crash in paint
        ext_str  = path.suffix.upper().lstrip(".") or "FILE"

        pm = icon_pm(icon_name, icon_col, 22)
        p.drawPixmap(int(16), int((H - 22) / 2), pm)

        tx = 50
        tw = W - tx - 40

        p.setFont(_font(10, QFont.Weight.DemiBold))
        p.setPen(_pen(C.TEXT, 1))
        name = path.name if len(path.name) <= 26 else path.name[:23] + "..."
        p.drawText(QRectF(tx, H * 0.16, tw, 14),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)

        p.setFont(_font(8))
        p.setPen(_pen(C.MUTED, 1))
        p.drawText(QRectF(tx, H * 0.16 + 17, tw, 12),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{ext_str}  ·  {size_str}")

        # remove button
        xpm = icon_pm("x", C.MUTED, 12)
        p.drawPixmap(int(W - 26), int((H - 12) / 2), xpm)

    def mousePressEvent(self, e):
        z = self._z
        if z._current_file and e.pos().x() > self.width() - 34:
            z.clear_file()
        else:
            z.mousePressEvent(e)
