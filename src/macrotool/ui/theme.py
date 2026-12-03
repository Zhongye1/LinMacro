"""Theme: plain Fusion style with a palette chosen per mode.

There is no custom stylesheet. The mode selects which palette Fusion gets:

- system  the desktop's light/dark preference
- light   a light Fusion palette
- dark    a dark Fusion palette

Tray badge colors come from the matching token set so the icons stay readable.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

LIGHT = {
    "window": "#f3f5f8",
    "surface": "#ffffff",
    "surface_alt": "#eef1f5",
    "input": "#ffffff",
    "border": "#dde2e8",
    "border_strong": "#c3cad3",
    "text": "#1e242c",
    "muted": "#66707c",
    "faint": "#98a2ae",
    "accent": "#2f6fe0",
    "accent_hover": "#2a63c8",
    "accent_soft": "#e8f0fe",
    "on_accent": "#ffffff",
    "success": "#187a43",
    "success_hover": "#136638",
    "success_soft": "#e4f4eb",
    "danger": "#bd3a27",
    "danger_hover": "#a23120",
    "danger_soft": "#fdecea",
}

DARK = {
    "window": "#171a1f",
    "surface": "#1f242b",
    "surface_alt": "#262c35",
    "input": "#1b2027",
    "border": "#333b45",
    "border_strong": "#48525f",
    "text": "#e6eaf0",
    "muted": "#9aa5b1",
    "faint": "#6c7682",
    "accent": "#6f9dff",
    "accent_hover": "#88adff",
    "accent_soft": "#25324a",
    "on_accent": "#0e1420",
    "success": "#4cc27a",
    "success_hover": "#62d18d",
    "success_soft": "#1e3329",
    "danger": "#f0786a",
    "danger_hover": "#f78f83",
    "danger_soft": "#3a2422",
}

THEME_MODES = ("system", "light", "dark")
THEME_LABELS = {"system": "Follow system", "light": "Light", "dark": "Dark"}


def normalize_mode(mode: str | None) -> str:
    mode = (mode or "").strip().lower()
    return mode if mode in THEME_MODES else "system"


def is_dark(app, mode: str = "system") -> bool:
    """Use an explicit choice, else follow the desktop and then the palette."""
    mode = normalize_mode(mode)
    if mode == "dark":
        return True
    if mode == "light":
        return False
    try:
        scheme = app.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    except (AttributeError, RuntimeError):
        pass
    return app.palette().color(QPalette.Window).lightness() < 128


def colors(app, mode: str = "system") -> dict[str, str]:
    """Badge/palette tokens for the tray."""
    return DARK if is_dark(app, mode) else LIGHT


def _palette(t: dict[str, str]) -> QPalette:
    p = QPalette()
    roles = {
        QPalette.Window: t["window"],
        QPalette.WindowText: t["text"],
        QPalette.Base: t["surface"],
        QPalette.AlternateBase: t["surface_alt"],
        QPalette.ToolTipBase: t["text"],
        QPalette.ToolTipText: t["window"],
        QPalette.Text: t["text"],
        QPalette.Button: t["surface"],
        QPalette.ButtonText: t["text"],
        QPalette.BrightText: "#ffffff",
        QPalette.Link: t["accent"],
        QPalette.Highlight: t["accent"],
        QPalette.HighlightedText: t["on_accent"],
        QPalette.PlaceholderText: t["muted"],
        QPalette.Light: t["surface"],
        QPalette.Midlight: t["border"],
        QPalette.Mid: t["border"],
        QPalette.Dark: t["border_strong"],
        QPalette.Shadow: "#000000",
    }
    for role, value in roles.items():
        p.setColor(role, QColor(value))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(t["faint"]))
    for role in (QPalette.Base, QPalette.Button, QPalette.Window):
        p.setColor(QPalette.Disabled, role, QColor(t["surface_alt"]))
    p.setColor(QPalette.Disabled, QPalette.Highlight, QColor(t["border"]))
    return p


def apply_theme(app: QApplication, mode: str = "system"):
    """Fusion style with the palette the mode calls for; no stylesheet."""
    mode = normalize_mode(mode)
    app.setStyle("Fusion")
    app.setStyleSheet("")
    if is_dark(app, mode):
        p = _palette(DARK)
    elif mode == "light":
        p = _palette(LIGHT)
    else:
        p = app.style().standardPalette()
    app.setPalette(p)
    return colors(app, mode)
