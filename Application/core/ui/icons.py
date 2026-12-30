"""The outline icon set, rendered to pixmaps on demand."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

from core.ui.theme import C


_ICON_SVG: dict[str, str] = {
    "activity":    '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    "archive":     '<rect x="2" y="3" width="20" height="5" rx="1"/>'
                   '<path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"/>'
                   '<path d="M10 12h4"/>',
    "arrow-right": '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
    "arrow-up":    '<path d="m5 12 7-7 7 7"/><path d="M12 19V5"/>',
    "audio":       '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/>'
                   '<circle cx="18" cy="16" r="3"/>',
    "battery":     '<rect x="2" y="7" width="16" height="10" rx="2"/>'
                   '<line x1="22" x2="22" y1="11" y2="13"/>'
                   '<line x1="6" x2="6" y1="11" y2="13"/>',
    "bell":        '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/>'
                   '<path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
    "bot":         '<path d="M12 8V4H8"/>'
                   '<rect width="16" height="12" x="4" y="8" rx="2"/>'
                   '<path d="M2 14h2"/><path d="M20 14h2"/>'
                   '<path d="M15 13v2"/><path d="M9 13v2"/>',
    "calendar":    '<rect x="3" y="4" width="18" height="18" rx="2"/>'
                   '<line x1="16" x2="16" y1="2" y2="6"/>'
                   '<line x1="8" x2="8" y1="2" y2="6"/>'
                   '<line x1="3" x2="21" y1="10" y2="10"/>',
    "check":       '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/>'
                   '<polyline points="22 4 12 14.01 9 11.01"/>',
    "chip":        '<rect x="5" y="5" width="14" height="14" rx="2"/>'
                   '<rect x="9" y="9" width="6" height="6"/>'
                   '<path d="M9 2v2"/><path d="M15 2v2"/>'
                   '<path d="M9 20v2"/><path d="M15 20v2"/>'
                   '<path d="M2 9h2"/><path d="M2 15h2"/>'
                   '<path d="M20 9h2"/><path d="M20 15h2"/>',
    "clock":       '<circle cx="12" cy="12" r="10"/>'
                   '<polyline points="12 6 12 12 16 14"/>',
    "code":        '<polyline points="16 18 22 12 16 6"/>'
                   '<polyline points="8 6 2 12 8 18"/>',
    "cpu":         '<rect x="4" y="4" width="16" height="16" rx="2"/>'
                   '<rect x="9" y="9" width="6" height="6"/>'
                   '<path d="M9 2v2"/><path d="M15 2v2"/>'
                   '<path d="M9 20v2"/><path d="M15 20v2"/>'
                   '<path d="M2 9h2"/><path d="M2 15h2"/>'
                   '<path d="M20 9h2"/><path d="M20 15h2"/>',
    "download":    '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
                   '<polyline points="7 10 12 15 17 10"/>'
                   '<line x1="12" x2="12" y1="15" y2="3"/>',
    "refresh":     '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/>'
                   '<path d="M21 3v5h-5"/>'
                   '<path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/>'
                   '<path d="M8 16H3v5"/>',
    "database":    '<ellipse cx="12" cy="5" rx="9" ry="3"/>'
                   '<path d="M3 5V19A9 3 0 0 0 21 19V5"/>'
                   '<path d="M3 12A9 3 0 0 0 21 12"/>',
    "eye":         '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/>'
                   '<circle cx="12" cy="12" r="3"/>',
    "file":        '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
                   '<path d="M14 2v4a2 2 0 0 0 2 2h4"/>',
    "file-text":   '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
                   '<path d="M14 2v4a2 2 0 0 0 2 2h4"/>'
                   '<path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    "folder":      '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
    "gauge":       '<path d="m12 14 4-4"/>'
                   '<path d="M3.34 19a10 10 0 1 1 17.32 0"/>',
    "globe":       '<circle cx="12" cy="12" r="10"/>'
                   '<path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/>'
                   '<path d="M2 12h20"/>',
    "hand":        '<path d="M11 12V5a2 2 0 0 1 4 0v7"/>'
                   '<path d="M15 12V4a2 2 0 0 1 4 0v8"/>'
                   '<path d="M19 12V6a2 2 0 0 1 4 0v6a7 7 0 0 1-7 7h-2a7 7 0 0 1-5-2L4.2 13.8a2 2 0 0 1 2.83-2.83L11 15"/>',
    "hand-control": '<path d="M18 11V6a2 2 0 0 0-2-2 2 2 0 0 0-2 2"/>'
                   '<path d="M14 10V4a2 2 0 0 0-2-2 2 2 0 0 0-2 2v2"/>'
                   '<path d="M10 10.5V6a2 2 0 0 0-2-2 2 2 0 0 0-2 2v8"/>'
                   '<path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.8-2.2L3 17.6a2 2 0 0 1 3-2.7L7 17"/>',
    "camera":      '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/>'
                   '<circle cx="12" cy="13" r="3"/>',
    "layout-template": '<rect width="18" height="7" x="3" y="3" rx="1"/>'
                       '<rect width="9" height="7" x="3" y="14" rx="1"/>'
                       '<rect width="5" height="7" x="16" y="14" rx="1"/>',
    "hash":        '<line x1="4" x2="20" y1="9" y2="9"/>'
                   '<line x1="4" x2="20" y1="15" y2="15"/>'
                   '<line x1="10" x2="8" y1="3" y2="21"/>'
                   '<line x1="16" x2="14" y1="3" y2="21"/>',
    "home":        '<path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
                   '<polyline points="9 22 9 12 15 12 15 22"/>',
    "image":       '<rect x="3" y="3" width="18" height="18" rx="2"/>'
                   '<circle cx="9" cy="9" r="2"/>'
                   '<path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
    "layout":      '<rect x="3" y="3" width="18" height="18" rx="2"/>'
                   '<line x1="3" x2="21" y1="9" y2="9"/>'
                   '<line x1="9" x2="9" y1="21" y2="9"/>',
    "list":        '<line x1="8" x2="21" y1="6" y2="6"/>'
                   '<line x1="8" x2="21" y1="12" y2="12"/>'
                   '<line x1="8" x2="21" y1="18" y2="18"/>'
                   '<line x1="3" x2="3.01" y1="6" y2="6"/>'
                   '<line x1="3" x2="3.01" y1="12" y2="12"/>'
                   '<line x1="3" x2="3.01" y1="18" y2="18"/>',
    "mail":        '<rect x="2" y="4" width="20" height="16" rx="2"/>'
                   '<path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>',
    "maximize":    '<path d="M8 3H5a2 2 0 0 0-2 2v3"/>'
                   '<path d="M21 8V5a2 2 0 0 0-2-2h-3"/>'
                   '<path d="M3 16v3a2 2 0 0 0 2 2h3"/>'
                   '<path d="M16 21h3a2 2 0 0 0 2-2v-3"/>',
    "message":     '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
    "message-sq":  '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    "mic":         '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/>'
                   '<path d="M19 10v2a7 7 0 0 1-14 0v-2"/>'
                   '<line x1="12" x2="12" y1="19" y2="22"/>',
    "mic-off":     '<line x1="2" x2="22" y1="2" y2="22"/>'
                   '<path d="M18.89 13.23A7.12 7.12 0 0 0 19 12v-2"/>'
                   '<path d="M5 10v2a7 7 0 0 0 12 5"/>'
                   '<path d="M15 9.34V5a3 3 0 0 0-5.68-1.33"/>'
                   '<path d="M9 9v3a3 3 0 0 0 5.12 2.12"/>'
                   '<line x1="12" x2="12" y1="19" y2="22"/>',
    "monitor":     '<rect x="2" y="3" width="20" height="14" rx="2"/>'
                   '<line x1="8" x2="16" y1="21" y2="21"/>'
                   '<line x1="12" x2="12" y1="17" y2="21"/>',
    "music":       '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/>'
                   '<circle cx="18" cy="16" r="3"/>',
    "newspaper":   '<path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2Zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"/>'
                   '<path d="M18 14h-8"/><path d="M15 18h-5"/>'
                   '<path d="M10 6h8v4h-8V6Z"/>',
    "palette":     '<circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/>'
                   '<circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/>'
                   '<circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/>'
                   '<circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/>'
                   '<path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.93 0 1.65-.75 1.65-1.69 0-.44-.18-.84-.44-1.13-.29-.29-.44-.65-.44-1.13a1.64 1.64 0 0 1 1.67-1.67h2c3.05 0 5.56-2.5 5.56-5.55C21.97 6.01 17.46 2 12 2z"/>',
    "pen":         '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    "pie":         '<path d="M21.21 15.89A10 10 0 1 1 8 2.83"/>'
                   '<path d="M22 12A10 10 0 0 0 12 2v10z"/>',
    "plane":       '<path d="M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z"/>',
    "presentation": '<path d="M2 3h20"/><path d="M21 3v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V3"/>'
                    '<path d="m7 21 5-5 5 5"/>',
    "rss":         '<path d="M4 11a9 9 0 0 1 9 9"/><path d="M4 4a16 16 0 0 1 16 16"/>'
                   '<circle cx="5" cy="19" r="1"/>',
    "mouse-pointer": '<path d="M4.04 4.25a.5.5 0 0 1 .65-.65l16 6.5a.5.5 0 0 1-.06.95l-6.13 1.58a2 2 0 0 0-1.44 1.44l-1.58 6.13a.5.5 0 0 1-.95.06Z"/>',
    "search":      '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    "send":        '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
    "server":      '<rect x="2" y="2" width="20" height="8" rx="2"/>'
                   '<rect x="2" y="14" width="20" height="8" rx="2"/>'
                   '<line x1="6" x2="6.01" y1="6" y2="6"/>'
                   '<line x1="6" x2="6.01" y1="18" y2="18"/>',
    "settings":    '<circle cx="12" cy="12" r="3"/>'
                   '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    "smartphone":  '<rect x="5" y="2" width="14" height="20" rx="2"/>'
                   '<line x1="12" x2="12.01" y1="18" y2="18"/>',
    "sparkles":    '<path d="M12 3l1.9 5.8a2 2 0 0 0 1.3 1.3L21 12l-5.8 1.9a2 2 0 0 0-1.3 1.3L12 21l-1.9-5.8a2 2 0 0 0-1.3-1.3L3 12l5.8-1.9a2 2 0 0 0 1.3-1.3Z"/>',
    "stop":        '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "sunrise":     '<path d="M12 2v8"/><path d="m4.93 10.93 1.41 1.41"/>'
                   '<path d="M2 18h2"/><path d="M20 18h2"/>'
                   '<path d="m19.07 10.93-1.41 1.41"/>'
                   '<path d="M22 22H2"/><path d="m8 6 4-4 4 4"/>'
                   '<path d="M16 18a4 4 0 0 0-8 0"/>',
    "table":       '<rect x="3" y="3" width="18" height="18" rx="2"/>'
                   '<path d="M3 9h18"/><path d="M3 15h18"/><path d="M12 3v18"/>',
    "terminal":    '<polyline points="4 17 10 11 4 5"/>'
                   '<line x1="12" x2="20" y1="19" y2="19"/>',
    "thermometer": '<path d="M14 4v10.54a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0Z"/>',
    "timer":       '<line x1="10" x2="14" y1="2" y2="2"/>'
                   '<line x1="12" x2="15" y1="14" y2="11"/>'
                   '<circle cx="12" cy="14" r="8"/>',
    "upload":      '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
                   '<polyline points="17 8 12 3 7 8"/>'
                   '<line x1="12" x2="12" y1="3" y2="15"/>',
    "users":       '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/>'
                   '<circle cx="9" cy="7" r="4"/>'
                   '<path d="M22 21v-2a4 4 0 0 0-3-3.87"/>'
                   '<path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    "video":       '<polygon points="23 7 16 12 23 17 23 7"/>'
                   '<rect x="1" y="5" width="15" height="14" rx="2"/>',
    "waveform":    '<path d="M2 10v3"/><path d="M6 7v7"/><path d="M10 4v13"/>'
                   '<path d="M14 6v9"/><path d="M18 8v6"/><path d="M22 10v3"/>',
    "wallet":      '<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/>'
                   '<path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>',
    "wifi":        '<path d="M5 13a10 10 0 0 1 14 0"/><path d="M8.5 16.5a5 5 0 0 1 7 0"/>'
                   '<path d="M2 8.82a15 15 0 0 1 20 0"/>'
                   '<line x1="12" x2="12.01" y1="20" y2="20"/>',
    "x":           '<line x1="18" x2="6" y1="6" y2="18"/>'
                   '<line x1="6" x2="18" y1="6" y2="18"/>',
    "youtube":     '<path d="M2.5 17a24.12 24.12 0 0 1 0-10 2 2 0 0 1 1.4-1.4 49.56 49.56 0 0 1 16.2 0A2 2 0 0 1 21.5 7a24.12 24.12 0 0 1 0 10 2 2 0 0 1-1.4 1.4 49.55 49.55 0 0 1-16.2 0A2 2 0 0 1 2.5 17"/>'
                   '<path d="m10 15 5-3-5-3z"/>',
    "zap":         '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
    "circle":      '<circle cx="12" cy="12" r="8"/>',
    "gamepad":     '<line x1="6" y1="12" x2="10" y2="12"/><line x1="8" y1="10" x2="8" y2="14"/>'
                   '<line x1="15" y1="13" x2="15.01" y2="13"/><line x1="18" y1="11" x2="18.01" y2="11"/>'
                   '<rect x="2" y="6" width="20" height="12" rx="2"/>',
    "book":        '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>',
    "cake":        '<path d="M20 21v-8a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8"/>'
                   '<path d="M4 16s.5-1 2-1 2.5 2 4 2 2.5-2 4-2 2.5 2 4 2 2-1 2-1"/>'
                   '<path d="M2 21h20"/><path d="M7 8v3"/><path d="M12 8v3"/>'
                   '<path d="M17 8v3"/><path d="M7 4h.01"/><path d="M12 4h.01"/>'
                   '<path d="M17 4h.01"/>',
    "eye-off":     '<path d="M9.88 9.88a3 3 0 1 0 4.24 4.24"/>'
                   '<path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/>'
                   '<path d="M6.61 6.61A13.526 13.526 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/>'
                   '<line x1="2" x2="22" y1="2" y2="22"/>',
    "heart":       '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/>',
    "key":         '<path d="m21 2-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0 3 3L22 7l-3-3m-3.5 3.5L19 4"/>',
    "map-pin":     '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>',
    "shield":      '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
    "lock":        '<rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "speaker":     '<path d="M12 2a3 3 0 0 1 3 3v7a3 3 0 0 1-6 0V5a3 3 0 0 1 3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/>',
    "volume-2":    '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14M15.54 8.46a5 5 0 0 1 0 7.07"/>',
    "volume-x":    '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="22" x2="16" y1="9" y2="15"/><line x1="16" x2="22" y1="9" y2="15"/>',
    "play":        '<polygon points="6 3 20 12 6 21 6 3"/>',
    "keyboard":    '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="M6 8h.01"/><path d="M10 8h.01"/>'
                   '<path d="M14 8h.01"/><path d="M18 8h.01"/><path d="M8 12h.01"/><path d="M12 12h.01"/>'
                   '<path d="M16 12h.01"/><path d="M7 16h10"/>',
    "pause":       '<rect x="14" y="4" width="4" height="16" rx="1"/><rect x="6" y="4" width="4" height="16" rx="1"/>',
    "user":        '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    "fan":         '<path d="M10.827 16.379a6.082 6.082 0 0 1-8.618-7.002l5.412 1.45a6.082 6.082 0 0 1 7.002-8.618l-1.45 5.412a6.082 6.082 0 0 1 8.618 7.002l-5.412-1.45a6.082 6.082 0 0 1-7.002 8.618l1.45-5.412Z"/><path d="M12 12v.01"/>',
    "plug":        '<path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/>',
    "lightbulb":   '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>',
    "tv":          '<rect width="20" height="15" x="2" y="7" rx="2" ry="2"/><polyline points="17 2 12 7 7 2"/>',
    "snowflake":   '<line x1="2" x2="22" y1="12" y2="12"/><line x1="12" x2="12" y1="2" y2="22"/><path d="m20 16-4-4 4-4"/><path d="m4 8 4 4-4 4"/><path d="m16 4-4 4-4-4"/><path d="m8 20 4-4 4 4"/>',
    "radio":       '<path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9"/><path d="M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5"/><circle cx="12" cy="12" r="2"/><path d="M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5"/><path d="M19.1 4.9C23 8.8 23 15.2 19.1 19.1"/>',
}
_ICON_PM: dict = {}


def icon_pm(name: str, color: str = C.TEXT, size: int = 16,
            weight: float = 1.8) -> QPixmap:
    """Return a cached, crisp (2×) outline-icon pixmap."""
    key = (name, color, size, round(weight, 2))
    pm = _ICON_PM.get(key)
    if pm is not None:
        return pm
    body = _ICON_SVG.get(name)
    if not body:
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
    else:
        scale = 2
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
               f'fill="none" stroke="{color}" stroke-width="{weight}" '
               f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
        pm = QPixmap(int(size * scale), int(size * scale))
        pm.fill(Qt.GlobalColor.transparent)
        r = QSvgRenderer()
        r.load(svg.encode("utf-8"))
        if r.isValid():
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r.render(p, QRectF(0, 0, size * scale, size * scale))
            p.end()
        pm.setDevicePixelRatio(scale)
    _ICON_PM[key] = pm
    return pm
