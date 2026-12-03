"""System tray icon that mirrors the macro state.

The icon is the app icon with a colored badge: grey when idle, blue while
triggers are armed (F9) or counting down, green while playing and red while
recording. The same pixmap is returned to the window so the taskbar entry
shows the state as well.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..i18n import tr

ICON = Path(__file__).resolve().parent.parent / "icon.png"

# state -> (token name, badge glyph)
STATE_STYLE = {
    "ready": ("muted", "pause"),
    "armed": ("accent", "play"),
    "playing": ("success", "play"),
    "recording": ("danger", "record"),
    "starting": ("accent", "dots"),
}


class StatusTray(QSystemTrayIcon):
    """A tray icon plus a small menu wired to the window's own actions."""

    show_window = Signal()
    toggle_play = Signal()
    toggle_record = Signal()
    stop_all = Signal()
    quit_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "ready"
        self._text = ""
        self._tokens: dict[str, str] = {}
        self._icons: dict[str, QIcon] = {}
        self.menu = QMenu(parent)
        self._labels: list[tuple[object, str]] = []

        def add(label: str, signal):
            action = self.menu.addAction(tr(label))
            action.triggered.connect(signal.emit)
            self._labels.append((action, label))
            return action

        self.show_action = add("Show window", self.show_window)
        self.play_action = add("Start / stop", self.toggle_play)
        self.record_action = add("Record", self.toggle_record)
        self.stop_action = add("Stop", self.stop_all)
        self.menu.addSeparator()
        self.quit_action = add("Quit", self.quit_requested)
        self.setContextMenu(self.menu)
        self.activated.connect(self._activated)
        self.setToolTip("LinMacro")

    # ------------------------------------------------------------ actions
    def _activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window.emit()

    def set_actions_enabled(self, play: bool, stop: bool, record: bool):
        self.play_action.setEnabled(play)
        self.stop_action.setEnabled(stop)
        self.record_action.setEnabled(record)

    def start(self, tokens: dict[str, str] | None = None):
        """Apply colors, then show the icon when the desktop has a tray."""
        self.refresh_theme(tokens)
        self.setIcon(self._make_icon(self._state))
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.show()

    def current_state(self) -> str:
        return self._state

    def retranslate(self):
        for action, label in self._labels:
            action.setText(tr(label))

    # ------------------------------------------------------------ picture
    def refresh_theme(self, tokens: dict[str, str] | None = None):
        if tokens is not None:
            self._tokens = tokens
            self._icons.clear()
            self.setIcon(self._make_icon(self._state))

    def set_state(self, state: str, text: str):
        if state not in STATE_STYLE:
            state = "ready"
        self._state = state
        self._text = text
        self.setIcon(self._make_icon(state))
        self.setToolTip(f"LinMacro\n{text}" if text else "LinMacro")

    def icon_for(self, state: str) -> QIcon:
        if state not in STATE_STYLE:
            state = "ready"
        return self._make_icon(state)

    def _make_icon(self, state: str) -> QIcon:
        if state in self._icons:
            return self._icons[state]
        tokens = self._tokens
        size = 64
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        source = QPixmap(str(ICON))
        if not source.isNull():
            painter.drawPixmap(QRectF(3, 3, 58, 58), source, QRectF(source.rect()))
        else:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(tokens.get("accent", "#2f6fe0")))
            painter.drawRoundedRect(QRectF(6, 6, 52, 52), 12, 12)
        token, glyph = STATE_STYLE[state]
        color = QColor(tokens.get(token, "#66707c"))
        badge = QRectF(40, 40, 21, 21)
        painter.setPen(QPen(QColor(tokens.get("surface", "#ffffff")), 3))
        painter.setBrush(color)
        painter.drawEllipse(badge)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#ffffff"))
        if glyph == "play":
            painter.drawPolygon([QPointF(47.5, 45.5), QPointF(47.5, 55.5), QPointF(55.0, 50.5)])
        elif glyph == "record":
            painter.drawEllipse(QRectF(46.5, 46.5, 8, 8))
        elif glyph == "dots":
            for x in (45.0, 50.0, 55.0):
                painter.drawEllipse(QRectF(x, 48.5, 3.0, 3.0))
        else:
            painter.drawRoundedRect(QRectF(47.0, 47.0, 7.0, 7.0), 2, 2)
        painter.end()
        icon = QIcon(pixmap)
        self._icons[state] = icon
        return icon

    def hide(self):
        self.setVisible(False)
