"""The main window."""

from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel,
    QByteArray,
    QEvent,
    QMimeData,
    QModelIndex,
    QSettings,
    QStandardPaths,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QKeySequence, QUndoCommand, QUndoStack
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..backends import Backend, session_type
from ..core import keys, model
from ..core.clicker import ClickerError
from ..core.engine import Player, Progress, Result
from ..core.keepawake import KeepAwake
from ..core.library import Library, LibraryError
from ..core.model import MAX_DELAY_MS, Macro, MacroError, Step
from ..core.trigger import MOUSE_LABELS
from ..i18n import LANGUAGES, apply_settings_language, current_language, set_language, subscribe, tr, tr_error
from ..runtime.hub import DEFAULT_HOTKEYS, HOTKEY_LABELS, InputHub
from ..runtime.trigger_runtime import TriggerRuntime
from . import picker
from .panels.library import LibraryPanel
from .panels.trigger import TriggerPanel
from .qt_language import install as install_qt_language
from .theme import THEME_LABELS, THEME_MODES, apply_theme, colors, normalize_mode
from .tray import StatusTray
from .widgets import DurationEdit, HotkeysDialog, KeyCapture, PointEdit, StepDialog

MIME = "application/x-macrotool-rows"
FILE_FILTER = "LinMacro files (*.json);;All files (*)"


def file_filter() -> str:
    return tr(FILE_FILTER)


def fmt_ms(ms: int) -> str:
    if ms <= 0:
        return ""
    if ms < 1000:
        return f"{ms} ms"
    if ms < 60_000:
        s = ms / 1000
        return f"{s:g} s" if s == int(s) or ms % 100 == 0 else f"{s:.2f} s"
    if ms < 3_600_000:
        m, s = divmod(ms // 1000, 60)
        return f"{m} min {s} s" if s else f"{m} min"
    h, rest = divmod(ms // 60_000, 60)
    return f"{h} h {rest} min" if rest else f"{h} h"


def fmt_elapsed(seconds: float) -> str:
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def config_dir() -> Path:
    path = Path(QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation))
    path.mkdir(parents=True, exist_ok=True)
    return path


class StepsModel(QAbstractTableModel):
    HEADERS = ["#", "Action", "Where", "Details", "Then wait"]
    moved = Signal(list, int)  # source rows, destination row
    toggled = Signal(int, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.steps: list[Step] = []
        self.current = -1

    def set_steps(self, steps: list[Step]):
        self.beginResetModel()
        self.steps = steps
        self.endResetModel()

    def set_current(self, row: int):
        old, self.current = self.current, row
        for r in (old, row):
            if 0 <= r < len(self.steps):
                self.dataChanged.emit(self.index(r, 0), self.index(r, len(self.HEADERS) - 1))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.steps)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return tr(self.HEADERS[section])
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        s = self.steps[index.row()]
        col = index.column()
        if role == Qt.DisplayRole:
            if col == 0:
                return str(index.row() + 1)
            action, where, details = s.describe()
            if col == 1:
                return action
            if col == 2:
                return where
            if col == 3:
                return details
            if col == 4:
                return fmt_ms(s.delay_ms) if s.kind != "wait" else fmt_ms(s.delay_ms) or "0 ms"
        if role == Qt.CheckStateRole and col == 0:
            return Qt.Checked if s.enabled else Qt.Unchecked
        if role == Qt.ForegroundRole and not s.enabled:
            return QApplication.palette().placeholderText()
        if role == Qt.FontRole and index.row() == self.current:
            f = QApplication.font()
            f.setBold(True)
            return f
        if role == Qt.TextAlignmentRole and col in (0, 4):
            return int(Qt.AlignRight | Qt.AlignVCenter) if col == 4 else int(Qt.AlignLeft | Qt.AlignVCenter)
        if role == Qt.ToolTipRole and col == 0:
            return tr("Untick to skip this step")
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role == Qt.CheckStateRole and index.column() == 0:
            on = Qt.CheckState(value) == Qt.Checked
            self.toggled.emit(index.row(), on)
            return True
        return False

    def flags(self, index):
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled
        if not index.isValid():
            return Qt.ItemIsDropEnabled
        if index.column() == 0:
            base |= Qt.ItemIsUserCheckable
        return base

    def supportedDropActions(self):
        return Qt.MoveAction

    def mimeTypes(self):
        return [MIME]

    def mimeData(self, indexes):
        rows = sorted({i.row() for i in indexes})
        data = QMimeData()
        data.setData(MIME, QByteArray(json.dumps(rows).encode()))
        return data

    def canDropMimeData(self, data, action, row, column, parent):
        return data.hasFormat(MIME)

    def dropMimeData(self, data, action, row, column, parent):
        if not data.hasFormat(MIME):
            return False
        rows = json.loads(bytes(data.data(MIME)).decode())
        if row < 0:
            row = parent.row() if parent.isValid() else len(self.steps)
        self.moved.emit(rows, row)
        return False  # the window rebuilds the list; Qt must not remove rows itself


class Snapshot(QUndoCommand):
    def __init__(self, window, before: list[Step], after: list[Step], text: str, select: list[int]):
        super().__init__(text)
        self.window = window
        self.before = [s.copy() for s in before]
        self.after = [s.copy() for s in after]
        self.select = select

    def redo(self):
        self.window._apply_steps([s.copy() for s in self.after], self.select)

    def undo(self):
        self.window._apply_steps([s.copy() for s in self.before], [])


class MainWindow(QMainWindow):
    progress_signal = Signal(object)
    finish_signal = Signal(object)
    variables_signal = Signal(object)

    def __init__(self, backend: Backend, pointer_note: str = "", settings: QSettings | None = None):
        super().__init__()
        self.backend = backend
        self.settings = settings or QSettings()
        # Adopt the stored language before anything creates user data or text.
        self._translations: list[tuple[object, str, str]] = []
        self._language_actions: dict[str, QAction] = {}
        self._theme_actions: dict[str, QAction] = {}
        self._theme_mode = normalize_mode(self.settings.value("ui/theme", "system"))
        self._window_icon_state = ""
        apply_settings_language(self.settings)
        subscribe(self._on_language_changed)
        self.hub = InputHub(backend, self)
        self.keepawake = KeepAwake()
        self.player: Player | None = None
        self.play_mode = ""
        self.file: Path | None = None
        self.dirty = False
        self.current_id = ""
        self._switching = False
        self._loading_clicker = False
        self._capture_suspended = False
        self._was_active = False
        self.library = Library(config_dir())
        self.library.load()
        self.trigger_runtime = TriggerRuntime(
            backend,
            self.library,
            can_start=self._trigger_can_start,
            keepawake=self.keepawake,
            grabber=self.hub,
            parent=self,
        )
        self.hub.triggerKey.connect(self.trigger_runtime.feed_key)
        self.hub.triggerButton.connect(self._on_trigger_button)
        self.trigger_runtime.changed.connect(self._on_trigger_changed)
        self.trigger_runtime.message.connect(lambda text: self.statusBar().showMessage(text, 8000))
        self.pointer_note = pointer_note
        self.undo = QUndoStack(self)
        self.macro = Macro()
        self._countdown_left = 0
        self._countdown = QTimer(self)
        self._countdown.setInterval(1000)
        self._countdown.timeout.connect(self._tick_countdown)
        self._record_started = 0.0
        self._record_mode = "replace"
        self._pending: Macro | None = None
        self._last_progress: Progress | None = None
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(500)
        self._status_timer.timeout.connect(self._refresh_status)
        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.setInterval(800)
        self._autosave.timeout.connect(self._save_session)

        self.setWindowTitle("LinMacro")
        self.setMinimumSize(840, 560)
        self._build_ui()
        self._build_menu()
        self._build_tray()
        self.progress_signal.connect(self._on_progress)
        self.finish_signal.connect(self._on_finish)
        self.variables_signal.connect(self._show_variables)
        self.trigger_runtime.variables.connect(self._show_variables)
        self.hub.hotkey.connect(self._on_hotkey)
        self.undo.cleanChanged.connect(self._on_clean_changed)
        self._load_settings()
        self._start_hub()
        self._sync_buttons()

    # ------------------------------------------------------------------ UI
    def _label(self, key: str, cls: str | None = None) -> QLabel:
        """A label that re-translates itself when the language changes."""
        label = QLabel(tr(key))
        if cls:
            label.setProperty("class", cls)
        self._translations.append((label, key, "setText"))
        return label

    def _bind(self, obj, key: str, attr: str = "setText"):
        self._translations.append((obj, key, attr))
        return obj

    def _build_ui(self):
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(14, 12, 14, 10)
        outer.setSpacing(12)

        toolbar = QFrame()
        toolbar.setObjectName("toolbar")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(12, 10, 12, 10)
        bar.setSpacing(8)
        self.play_btn = QPushButton()
        self.play_btn.setObjectName("play")
        self.stop_btn = QPushButton()
        self.stop_btn.setObjectName("stop")
        self.record_btn = QPushButton()
        self.record_btn.setObjectName("record")
        for b in (self.play_btn, self.stop_btn, self.record_btn):
            b.setMinimumHeight(34)
            b.setCursor(Qt.PointingHandCursor)
            bar.addWidget(b)
        self.record_btn.setToolTip(tr("Record into the macro editor; the window switches there"))
        self._translations.append(
            (self.record_btn, "Record into the macro editor; the window switches there", "setToolTip")
        )
        self.play_btn.clicked.connect(lambda: self.trigger_runtime.set_armed(True))
        self.stop_btn.clicked.connect(self.stop_all)
        self.record_btn.clicked.connect(lambda: self.toggle_recording(from_button=True))
        bar.addSpacing(10)
        self.state_label = QLabel()
        self.state_label.setObjectName("state")
        self.state_label.setProperty("state", "ready")
        self.state_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bar.addWidget(self.state_label)
        bar.addStretch(1)
        outer.addWidget(toolbar)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_clicker_tab(), tr("Auto clicker"))
        self.tabs.addTab(self._build_trigger_tab(), tr("Macro triggers"))
        self.tabs.addTab(self._build_macro_tab(), tr("Macro editor"))
        self.tabs.currentChanged.connect(lambda _: self._sync_buttons())
        outer.addWidget(self.tabs, 1)

        self.backend_label = QLabel()
        self.backend_label.setObjectName("backend")
        self.statusBar().addPermanentWidget(self.backend_label)
        self.statusBar().setSizeGripEnabled(True)

        self.var_dock = QDockWidget(tr("Variables"), self)
        self.var_table = QTableWidget(0, 2)
        self.var_table.setHorizontalHeaderLabels([tr("Name"), tr("Value")])
        self.var_table.verticalHeader().hide()
        self.var_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.var_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.var_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.var_dock.setWidget(self.var_table)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.var_dock)
        self.var_dock.hide()

    def _build_tray(self):
        self.tray = StatusTray(self)
        self.tray.show_window.connect(self._show_from_tray)
        self.tray.toggle_play.connect(self._tray_toggle_play)
        self.tray.toggle_record.connect(lambda: self.toggle_recording(from_button=False))
        self.tray.stop_all.connect(self.stop_all)
        self.tray.quit_requested.connect(self.close)
        self.tray.start(self._tokens())
        app = QApplication.instance()
        hints = app.styleHints() if app is not None else None
        if hints is not None and hasattr(hints, "colorSchemeChanged"):
            try:
                hints.colorSchemeChanged.connect(self._system_scheme_changed)
            except (TypeError, RuntimeError):
                pass

    def _tokens(self):
        app = QApplication.instance()
        return colors(app, self._theme_mode) if app is not None else {}

    def _system_scheme_changed(self, *_):
        if self._theme_mode == "system":
            self._apply_theme()

    def _choose_theme(self, mode: str):
        mode = normalize_mode(mode)
        self._theme_mode = mode
        self.settings.setValue("ui/theme", mode)
        self.settings.sync()
        self._apply_theme()
        self._theme_actions[mode].setChecked(True)

    def _apply_theme(self):
        app = QApplication.instance()
        if app is None:
            return
        tokens = apply_theme(app, self._theme_mode)
        tray = getattr(self, "tray", None)
        if tray is not None:
            tray.refresh_theme(tokens)
            self._window_icon_state = ""
            self.setWindowIcon(tray.icon_for(tray.current_state()))

    def _show_from_tray(self):
        self.showNormal()
        self.show()
        self.activateWindow()
        handle = self.windowHandle()
        if handle is not None:
            handle.requestActivate()

    def _tray_toggle_play(self):
        if self.is_busy or self.trigger_runtime.running_ids():
            self.stop_all()
        else:
            self.trigger_runtime.set_armed(True)

    def _build_clicker_tab(self):
        w = QWidget()
        outer = QHBoxLayout(w)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(8)
        left.addWidget(self._label("Profiles", "section"))
        self.clicker_list = QListWidget()
        self.clicker_list.setMinimumWidth(170)
        self.clicker_list.setMaximumWidth(260)
        self.clicker_list.currentItemChanged.connect(self._on_clicker_selected)
        left.addWidget(self.clicker_list, 1)
        row_btns = QHBoxLayout()
        self.clicker_new_btn = self._bind(QPushButton(tr("New")), "New")
        self.clicker_new_btn.clicked.connect(self._new_clicker)
        self.clicker_new_btn.setToolTip(tr("New profiles start with default settings"))
        self._translations.append((self.clicker_new_btn, "New profiles start with default settings", "setToolTip"))
        self.clicker_del_btn = self._bind(QPushButton(tr("Remove")), "Remove")
        self.clicker_del_btn.clicked.connect(self._delete_clicker)
        row_btns.addWidget(self.clicker_new_btn)
        row_btns.addWidget(self.clicker_del_btn)
        left.addLayout(row_btns)
        outer.addLayout(left)

        panel = QFrame()
        panel.setObjectName("card")
        grid = QGridLayout(panel)
        grid.setContentsMargins(18, 18, 18, 18)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(14)
        row = 0

        header = QHBoxLayout()
        self.clicker_title = QLabel()
        self.clicker_title.setProperty("class", "section")
        self.clicker_rename_btn = self._bind(QPushButton(tr("Rename")), "Rename")
        self.clicker_rename_btn.clicked.connect(self._rename_clicker)
        header.addWidget(self.clicker_title)
        header.addStretch(1)
        header.addWidget(self.clicker_rename_btn)
        grid.addLayout(header, row, 1)
        row += 1

        grid.addWidget(self._label("Wait after each click:"), row, 0, Qt.AlignRight)
        self.ac_interval = DurationEdit(100, maximum_ms=MAX_DELAY_MS)
        self.ac_interval.setAccessibleName(tr("Click interval"))
        grid.addWidget(self.ac_interval, row, 1)
        row += 1

        grid.addWidget(self._label("Randomize by:"), row, 0, Qt.AlignRight | Qt.AlignTop)
        jr = QVBoxLayout()
        self.ac_jitter = QSpinBox()
        self.ac_jitter.setRange(0, 60_000)
        self.ac_jitter.setSuffix(" ms")
        self.ac_jitter.setPrefix("± ")
        self.ac_jitter.setFixedWidth(300)
        self.ac_jitter.setAccessibleName(tr("Randomize interval"))
        self.ac_jitter_hint = QLabel()
        self.ac_jitter_hint.setProperty("class", "hint")
        self.ac_jitter_hint.setWordWrap(True)
        jr.addWidget(self.ac_jitter)
        jr.addWidget(self.ac_jitter_hint)
        grid.addLayout(jr, row, 1)
        row += 1

        grid.addWidget(self._label("Mouse button:"), row, 0, Qt.AlignRight)
        br = QHBoxLayout()
        self.ac_button = QComboBox()
        for b in model.BUTTONS:
            self.ac_button.addItem(tr(b), b)
        self.ac_clicks = QComboBox()
        self.ac_clicks.addItems([tr("Single click"), tr("Double click"), tr("Triple click")])
        self.ac_button.setMinimumWidth(140)
        self.ac_clicks.setMinimumWidth(150)
        br.addWidget(self.ac_button)
        br.addWidget(self.ac_clicks)
        br.addStretch()
        grid.addLayout(br, row, 1)
        row += 1

        grid.addWidget(self._label("Hold each press for:"), row, 0, Qt.AlignRight)
        hold_box = QVBoxLayout()
        self.ac_hold = DurationEdit(0, maximum_ms=600_000)
        self.ac_hold.setAccessibleName(tr("Hold each press for:"))
        self.ac_hold_hint = self._label(
            "0 ms means a tap: press and release at once. Double and triple clicks use it for every press.", "hint"
        )
        self.ac_hold_hint.setWordWrap(True)
        hold_box.addWidget(self.ac_hold)
        hold_box.addWidget(self.ac_hold_hint)
        grid.addLayout(hold_box, row, 1)
        row += 1

        grid.addWidget(self._label("Click at:"), row, 0, Qt.AlignRight | Qt.AlignTop)
        self.ac_point = PointEdit(None)
        self.ac_point.pick_requested.connect(self._pick_clicker_point)
        grid.addWidget(self.ac_point, row, 1)
        row += 1

        grid.addWidget(self._label("Trigger key:"), row, 0, Qt.AlignRight)
        key_box = QVBoxLayout()
        key_row = QHBoxLayout()
        self.ac_key = KeyCapture("", editable=True)
        self.ac_key.setIdlePlaceholder(tr("Type a key or shortcut"))
        self.ac_key.setMaximumWidth(300)
        self.ac_key.setToolTip(tr("Type a key name, or click Capture and press a key or mouse button"))
        self._translations.append(
            (self.ac_key, "Type a key name, or click Capture and press a key or mouse button", "setToolTip")
        )
        self.ac_key_capture = QToolButton()
        self.ac_key_capture.setText(tr("Capture"))
        self._translations.append((self.ac_key_capture, "Capture", "setText"))
        self.ac_key_capture.setToolTip(tr("Capture the next key or mouse press"))
        self._translations.append((self.ac_key_capture, "Capture the next key or mouse press", "setToolTip"))
        self.ac_key_capture.setCheckable(True)
        self.ac_key_capture.toggled.connect(self.ac_key.setCaptureMode)
        self.ac_key.captured.connect(lambda: self.ac_key_capture.setChecked(False))
        self.ac_key.captured.connect(self.ac_key.clearFocus)
        self.ac_key.invalid.connect(
            lambda _: self.statusBar().showMessage(tr("That isn't a key name. Use f13 or ctrl+shift+s."), 6000)
        )
        self.ac_key.editing.connect(self._on_key_capture_editing)
        self.ac_key.mouseCaptured.connect(self._on_mouse_trigger_captured)
        self.ac_key.captureModeChanged.connect(lambda _: self._sync_trigger_key_state())
        self.ac_key.captureModeChanged.connect(self._on_capture_mode_changed)
        self.ac_key_clear = QPushButton("×")
        self.ac_key_clear.setToolTip(tr("Clear"))
        self._translations.append((self.ac_key_clear, "Clear", "setToolTip"))
        self.ac_key_clear.setAccessibleName(tr("Clear"))
        self.ac_key_clear.setMaximumWidth(34)
        self.ac_key_clear.clicked.connect(lambda: self.ac_key.setCombo(""))
        self.ac_mode = QComboBox()
        self.ac_mode.setMinimumWidth(110)
        self.ac_mode.addItem(tr("Switch"), "toggle")
        self.ac_mode.addItem(tr("While held"), "hold")
        key_row.addWidget(self.ac_key)
        key_row.addWidget(self.ac_key_capture)
        key_row.addWidget(self.ac_key_clear)
        key_row.addWidget(self.ac_mode)
        key_row.addStretch(1)
        key_box.addLayout(key_row)
        self.ac_key_hint = QLabel()
        self.ac_key_hint.setProperty("class", "hint")
        self.ac_key_hint.setWordWrap(True)
        key_box.addWidget(self.ac_key_hint)
        grid.addLayout(key_box, row, 1)
        row += 1

        grid.addWidget(self._label("Repeat:"), row, 0, Qt.AlignRight | Qt.AlignTop)
        rr = QVBoxLayout()
        self.ac_forever = self._bind(QRadioButton(tr("Until stopped")), "Until stopped")
        self.ac_times_rb = self._bind(QRadioButton(tr("This many times:")), "This many times:")
        g = QButtonGroup(w)
        g.addButton(self.ac_forever)
        g.addButton(self.ac_times_rb)
        self.ac_times = QSpinBox()
        self.ac_times.setRange(1, 10_000_000)
        self.ac_times.setValue(100)
        self.ac_times.setEnabled(False)
        self.ac_forever.setChecked(True)
        count_row = QHBoxLayout()
        count_row.addWidget(self.ac_times_rb)
        count_row.addWidget(self.ac_times)
        count_row.addStretch()
        rr.addWidget(self.ac_forever)
        rr.addLayout(count_row)
        grid.addLayout(rr, row, 1)
        row += 1

        self.ac_rate = self._label("", "hint")
        self.ac_rate.setWordWrap(True)
        grid.addWidget(self.ac_rate, row, 1)
        row += 1
        grid.setRowStretch(row, 1)
        grid.setColumnStretch(1, 1)

        scroll = QScrollArea()
        scroll.setObjectName("clickerScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(panel)
        outer.addWidget(scroll, 1)
        self.ac_interval.changed.connect(self._clicker_changed)
        self.ac_interval.changed.connect(self._update_rate)
        self.ac_jitter.valueChanged.connect(self._clicker_changed)
        self.ac_jitter.valueChanged.connect(self._update_jitter_hint)
        self.ac_hold.changed.connect(self._clicker_changed)
        self.ac_hold.changed.connect(self._update_rate)
        self.ac_times.valueChanged.connect(self._clicker_changed)
        self.ac_button.currentIndexChanged.connect(self._clicker_changed)
        self.ac_clicks.currentIndexChanged.connect(self._clicker_changed)
        self.ac_clicks.currentIndexChanged.connect(self._update_rate)
        self.ac_forever.toggled.connect(self._clicker_changed)
        self.ac_times_rb.toggled.connect(self.ac_times.setEnabled)
        self.ac_times_rb.toggled.connect(self._clicker_changed)
        self.ac_key.changed.connect(self._on_trigger_key_changed)
        self.ac_mode.currentIndexChanged.connect(self._on_trigger_mode_changed)
        self.ac_point.x.valueChanged.connect(self._clicker_changed)
        self.ac_point.y.valueChanged.connect(self._clicker_changed)
        self.ac_point.fixed.toggled.connect(self._clicker_changed)
        self._update_jitter_hint()
        self._sync_trigger_key_state()
        return w

    def _on_trigger_key_changed(self, _=None):
        self._sync_trigger_key_state()
        self._clicker_changed()

    def _on_key_capture_editing(self, active: bool):
        """Pause triggers while the user types a trigger key name."""
        if active:
            self.hub.typing += 1
        else:
            self.hub.typing = max(0, self.hub.typing - 1)

    def _on_capture_mode_changed(self, on: bool):
        """While capturing a key, the global hotkeys must not fire either."""
        if on and not self._capture_suspended:
            self._capture_suspended = True
            self.hub.suspended += 1
        elif not on and self._capture_suspended:
            self._capture_suspended = False
            self.hub.suspended = max(0, self.hub.suspended - 1)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() != QEvent.ActivationChange:
            return
        active = self.isActiveWindow()
        key = getattr(self, "ac_key", None)
        if self._was_active and not active and key is not None:
            # A focused trigger-key field pauses every trigger. Once this
            # window is inactive the user can't be typing into it, so let go;
            # otherwise F9 and the mouse triggers silently stop working.
            if self._capture_suspended:
                self.ac_key_capture.setChecked(False)
            key.clearFocus()
        self._was_active = active

    def _on_mouse_trigger_captured(self, button: str):
        self.ac_key.setMouseButton(button, tr(MOUSE_LABELS[button]))

    def _on_trigger_mode_changed(self, _=None):
        self._sync_trigger_key_state()
        self._clicker_changed()

    def _sync_trigger_key_state(self):
        has_key = bool(self.ac_key.combo() or self.ac_key.mouseButton())
        self.ac_mode.setEnabled(has_key)
        if self.ac_key.capture_mode:
            hint = tr("Press a key, or click the field with a mouse button")
        elif not has_key:
            hint = tr("No trigger key set: add one to start this after F9 arms the triggers")
        elif self.ac_mode.currentData() == "hold":
            hint = tr("Hold: runs while the trigger key is down; releasing stops it")
        else:
            hint = tr("Switch: press once to start, press again to stop")
        self.ac_key_hint.setText(hint)
        self.ac_key.setIdlePlaceholder(tr("Type a key or shortcut"))

    def _update_jitter_hint(self):
        ms = self.ac_jitter.value()
        if ms:
            text = tr("Random within ±{ms} ms on each wait", ms=ms)
        else:
            text = tr("Fixed rhythm (±0 ms)")
        self.ac_jitter_hint.setText(text)

    def _build_trigger_tab(self):
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(12)
        self.library_panel = LibraryPanel(self.library)
        self.library_panel.selected.connect(self._on_library_selected)
        self.library_panel.changed.connect(self._on_library_changed)
        self.library_panel.triggerRequested.connect(self._focus_trigger_key)
        self.trigger_panel = TriggerPanel(self.library)
        self.trigger_panel.changed.connect(self._on_trigger_settings_changed)
        self.trigger_panel.keyChanged.connect(self.library_panel.refresh)
        self.trigger_panel.key.editing.connect(self._on_key_capture_editing)
        lay.addWidget(self.library_panel)
        lay.addWidget(self.trigger_panel, 1)
        return w

    def _focus_trigger_key(self, macro_id: str):
        self.library_panel.select(macro_id)
        self.trigger_panel.key.setFocus()

    def _build_macro_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)
        top = QHBoxLayout()

        self.steps_model = StepsModel(self)
        self.steps_model.moved.connect(self._drop_rows)
        self.steps_model.toggled.connect(self._toggle_step)
        self.table = QTableView()
        self.table.setModel(self.steps_model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setDragDropMode(QAbstractItemView.InternalMove)
        self.table.setDragEnabled(True)
        self.table.setAcceptDrops(True)
        self.table.setDropIndicatorShown(True)
        self.table.setDragDropOverwriteMode(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(26)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        hh.setHighlightSections(False)
        self.table.doubleClicked.connect(lambda _: self.edit_step())
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._sync_buttons())
        self.table.setAccessibleName(tr("Macro steps"))

        self.empty_label = self._label(
            "No steps yet.\n\nPress Record and do the task once, or use Add step to build it by hand.", "hint"
        )
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setWordWrap(True)

        stack = QVBoxLayout()
        stack.addWidget(self.table, 1)
        stack.addWidget(self.empty_label, 1)
        top.addLayout(stack, 1)

        side = QVBoxLayout()
        side.setSpacing(7)
        self.run_btn = self._bind(QPushButton(tr("Run this macro")), "Run this macro")
        self.run_btn.setToolTip(tr("Play this macro now, without waiting for its trigger key"))
        self._translations.append(
            (self.run_btn, "Play this macro now, without waiting for its trigger key", "setToolTip")
        )
        self.run_btn.clicked.connect(lambda: self.start_playing(from_button=True))
        self.add_btn = QToolButton()
        self.add_btn.setText(tr("Add step"))
        self._bind(self.add_btn, "Add step")
        self.add_btn.setPopupMode(QToolButton.InstantPopup)
        self.add_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        add_menu = QMenu(self)

        def add_item(key, slot):
            action = add_menu.addAction(tr(key), slot)
            self._translations.append((action, key, "setText"))
            return action

        add_item("Click at a point…", lambda: self.add_click(multi=False))
        add_item("Clicks at several points…", lambda: self.add_click(multi=True))
        add_item("Click wherever the pointer is", lambda: self.add_step(Step("click", delay_ms=100), edit=False))
        add_menu.addSeparator()
        add_item("Key or shortcut…", lambda: self.add_step(Step("key", key="enter", delay_ms=100)))
        add_item("Type text…", lambda: self.add_step(Step("text", text=" ", delay_ms=100)))
        add_item("Wait…", lambda: self.add_step(Step("wait", delay_ms=1000)))
        add_item("Scroll…", lambda: self.add_step(Step("scroll", dy=-3, delay_ms=100)))
        add_item("Move the pointer…", lambda: self.add_step(Step("move", x=0, y=0, delay_ms=100), pick_first=True))
        add_menu.addSeparator()
        add_item("Hold a key down…", lambda: self.add_step(Step("key_down", key="shift")))
        add_item("Release a key…", lambda: self.add_step(Step("key_up", key="shift")))
        add_item("Press a mouse button…", lambda: self.add_step(Step("mouse_down")))
        add_item("Release a mouse button…", lambda: self.add_step(Step("mouse_up")))
        add_menu.addSeparator()
        add_item("Loop…", lambda: self.add_step(Step("loop", expr="3")))
        add_item("End loop", lambda: self.add_step(Step("end_loop"), edit=False))
        add_item("If…", lambda: self.add_step(Step("if", expr="1")))
        add_item("Else", lambda: self.add_step(Step("else"), edit=False))
        add_item("End if", lambda: self.add_step(Step("end_if"), edit=False))
        add_menu.addSeparator()
        add_item("Set variable…", lambda: self.add_step(Step("set", var="n", expr="0")))
        add_item("Run macro…", lambda: self.add_step(Step("call", target="")))
        self.add_btn.setMenu(add_menu)
        self.add_btn.setSizePolicy(
            self.add_btn.sizePolicy().horizontalPolicy(), self.add_btn.sizePolicy().verticalPolicy()
        )

        self.edit_btn = self._bind(QPushButton(tr("Edit…")), "Edit…")
        self.edit_btn.clicked.connect(self.edit_step)
        self.dup_btn = self._bind(QPushButton(tr("Duplicate")), "Duplicate")
        self.dup_btn.clicked.connect(self.duplicate_steps)
        self.del_btn = self._bind(QPushButton(tr("Remove")), "Remove")
        self.del_btn.clicked.connect(self.remove_steps)
        self.up_btn = self._bind(QPushButton(tr("Move up")), "Move up")
        self.up_btn.clicked.connect(lambda: self.move_steps(-1))
        self.down_btn = self._bind(QPushButton(tr("Move down")), "Move down")
        self.down_btn.clicked.connect(lambda: self.move_steps(1))
        self.points_btn = self._bind(QPushButton(tr("Points on screen…")), "Points on screen…")
        self.points_btn.setToolTip(tr("See every click point on the screen and drag them to new places"))
        self._translations.append(
            (self.points_btn, "See every click point on the screen and drag them to new places", "setToolTip")
        )
        self.points_btn.clicked.connect(self.edit_points)
        for b in (
            self.run_btn,
            self.add_btn,
            self.edit_btn,
            self.dup_btn,
            self.del_btn,
            self.up_btn,
            self.down_btn,
        ):
            b.setMinimumWidth(140)
            side.addWidget(b)
        side.addSpacing(10)
        self.points_btn.setMinimumWidth(140)
        side.addWidget(self.points_btn)
        side.addStretch()
        top.addLayout(side)
        lay.addLayout(top, 1)

        opts = QGroupBox(tr("Playback"))
        self._bind(opts, "Playback", "setTitle")
        og = QGridLayout(opts)
        og.setHorizontalSpacing(12)
        og.setVerticalSpacing(10)
        self.m_forever = self._bind(QRadioButton(tr("Repeat until stopped")), "Repeat until stopped")
        self.m_times_rb = self._bind(QRadioButton(tr("Play")), "Play")
        g = QButtonGroup(w)
        g.addButton(self.m_forever)
        g.addButton(self.m_times_rb)
        self.m_times = QSpinBox()
        self.m_times.setRange(1, 10_000_000)
        self.m_times.setSuffix(" " + tr("time"))
        self.m_times.valueChanged.connect(lambda v: self.m_times.setSuffix(" " + tr("time" if v == 1 else "times")))
        self.m_times_rb.setChecked(True)
        self.m_times.setEnabled(self.m_times_rb.isChecked())
        self.m_times_rb.toggled.connect(self.m_times.setEnabled)
        rep = QHBoxLayout()
        rep.addWidget(self.m_times_rb)
        rep.addWidget(self.m_times)
        rep.addSpacing(16)
        rep.addWidget(self.m_forever)
        rep.addStretch()
        og.addLayout(rep, 0, 0, 1, 4)
        og.addWidget(self._label("Stop after:"), 1, 0)
        self.m_limit = DurationEdit(0, zero_text=tr("no limit"))
        self.m_limit.setValue(0)
        self.m_limit.unit.setCurrentText("min")
        og.addWidget(self.m_limit, 1, 1)
        og.addWidget(self._label("Speed:"), 1, 2)
        self.m_speed = QDoubleSpinBox()
        self.m_speed.setRange(0.1, 100)
        self.m_speed.setSingleStep(0.25)
        self.m_speed.setSuffix("×")
        self.m_speed.setValue(1.0)
        og.addWidget(self.m_speed, 1, 3)
        og.addWidget(self._label("Randomize waits:"), 2, 0)
        self.m_jitter_ms = QSpinBox()
        self.m_jitter_ms.setRange(0, 60_000)
        self.m_jitter_ms.setPrefix("± ")
        self.m_jitter_ms.setSuffix(" ms")
        og.addWidget(self.m_jitter_ms, 2, 1)
        og.addWidget(self._label("Randomize points:"), 2, 2)
        self.m_jitter_px = QSpinBox()
        self.m_jitter_px.setRange(0, 500)
        self.m_jitter_px.setPrefix("± ")
        self.m_jitter_px.setSuffix(" px")
        og.addWidget(self.m_jitter_px, 2, 3)
        self.m_moves = self._bind(
            QCheckBox(tr("Record mouse movement (needed for drags and hover menus)")),
            "Record mouse movement (needed for drags and hover menus)",
        )
        og.addWidget(self.m_moves, 3, 0, 1, 4)
        og.setColumnStretch(4, 1)
        for wdg in (self.m_times, self.m_speed, self.m_jitter_ms, self.m_jitter_px):
            wdg.valueChanged.connect(self._options_changed)
        self.m_limit.changed.connect(self._options_changed)
        self.m_forever.toggled.connect(self._options_changed)
        lay.addWidget(opts)
        return w

    def _build_menu(self):
        def menu(mb, key, *shortcut):
            m = mb.addMenu(tr(key))
            self._bind(m, key, "setTitle")
            return m

        def act(where, key, slot, *shortcut):
            a = where.addAction(tr(key), slot, *shortcut)
            self._bind(a, key)
            return a

        mb = self.menuBar()
        f = menu(mb, "&File")
        act(f, "&New macro", self.new_macro, QKeySequence.New)
        f.addSeparator()
        act(f, "&Import macro…", self.import_macro_dialog, QKeySequence.Open)
        act(f, "Save to the &library", self.save_to_library, QKeySequence.Save)
        act(f, "&Export macro…", self.export_macro_dialog, QKeySequence("Ctrl+Shift+S"))
        f.addSeparator()
        act(f, "&Quit", self.close, QKeySequence.Quit)

        e = menu(mb, "&Edit")
        self.undo_action = self.undo.createUndoAction(self, tr("&Undo"))
        self.undo_action.setShortcut(QKeySequence.Undo)
        self.redo_action = self.undo.createRedoAction(self, tr("&Redo"))
        self.redo_action.setShortcut(QKeySequence.Redo)
        e.addAction(self.undo_action)
        e.addAction(self.redo_action)
        e.addSeparator()
        self.act_edit = act(e, "&Edit step…", self.edit_step)
        self.act_dup = act(e, "D&uplicate", self.duplicate_steps, QKeySequence("Ctrl+D"))
        self.act_del = act(e, "Re&move", self.remove_steps, QKeySequence.Delete)
        self.act_del.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.table.addAction(self.act_del)
        act(e, "Select &all steps", self.table.selectAll)

        o = menu(mb, "&Options")
        act(o, "&Hotkeys…", self.edit_hotkeys)
        o.addSeparator()
        self.opt_countdown = QAction(tr("Count down 3 seconds when started with the button"), self, checkable=True)
        self.opt_minimize = QAction(tr("Minimize while playing or recording"), self, checkable=True)
        self.opt_awake = QAction(tr("Keep the screen awake while playing"), self, checkable=True)
        self.opt_ontop = QAction(tr("Keep this window on top"), self, checkable=True)
        self.opt_ontop.toggled.connect(self._set_on_top)
        for action, key in (
            (self.opt_countdown, "Count down 3 seconds when started with the button"),
            (self.opt_minimize, "Minimize while playing or recording"),
            (self.opt_awake, "Keep the screen awake while playing"),
            (self.opt_ontop, "Keep this window on top"),
        ):
            self._bind(action, key)
            o.addAction(action)
        o.addSeparator()
        language = menu(o, "Language")
        group = QActionGroup(self)
        group.setExclusive(True)
        for code, label in LANGUAGES.items():
            action = language.addAction(label)
            action.setCheckable(True)
            action.setChecked(current_language() == code)
            action.triggered.connect(lambda _=False, c=code: self._choose_language(c))
            group.addAction(action)
            self._language_actions[code] = action
        theme = menu(o, "Theme")
        theme_group = QActionGroup(self)
        theme_group.setExclusive(True)
        for mode in THEME_MODES:
            action = theme.addAction(tr(THEME_LABELS[mode]))
            action.setCheckable(True)
            action.setChecked(self._theme_mode == mode)
            action.triggered.connect(lambda _=False, m=mode: self._choose_theme(m))
            theme_group.addAction(action)
            self._bind(action, THEME_LABELS[mode])
            self._theme_actions[mode] = action

        h = menu(mb, "&Help")
        act(h, "How &input works on this system", self.show_input_help)
        act(h, "&About LinMacro", self.show_about)

    def _choose_language(self, code: str):
        self.settings.setValue("ui/language", code)
        self.settings.sync()
        set_language(code)
        install_qt_language(QApplication.instance())
        self._language_actions[code].setChecked(True)
        self.statusBar().showMessage(tr("Language: {name}", name=LANGUAGES[code]), 4000)

    def _on_language_changed(self, code: str):
        action = self._language_actions.get(code)
        if action is not None:
            action.setChecked(True)
        self._retranslate()

    def _retranslate(self):
        """Re-apply every registered translation after a language switch."""
        for obj, key, method in self._translations:
            try:
                getattr(obj, method)(tr(key))
            except RuntimeError:
                pass
        if hasattr(self, "tabs"):
            self.tabs.setTabText(0, tr("Auto clicker"))
            self.tabs.setTabText(1, tr("Macro triggers"))
            self.tabs.setTabText(2, tr("Macro editor"))
        if hasattr(self, "var_dock"):
            self.var_dock.setWindowTitle(tr("Variables"))
            self.var_table.setHorizontalHeaderLabels([tr("Name"), tr("Value")])
        if hasattr(self, "m_times"):
            self.m_times.setSuffix(" " + tr("time" if self.m_times.value() == 1 else "times"))
        if hasattr(self, "ac_button"):
            for index, name in enumerate(model.BUTTONS):
                self.ac_button.setItemText(index, tr(name))
            self.ac_clicks.setItemText(0, tr("Single click"))
            self.ac_clicks.setItemText(1, tr("Double click"))
            self.ac_clicks.setItemText(2, tr("Triple click"))
            self.ac_mode.setItemText(0, tr("Switch"))
            self.ac_mode.setItemText(1, tr("While held"))
        if hasattr(self, "m_limit"):
            self.m_limit.num.setSpecialValueText(tr("no limit"))
        if hasattr(self, "undo_action"):
            self.undo_action.setText(tr("&Undo"))
            self.redo_action.setText(tr("&Redo"))
        for mode, action in self._theme_actions.items():
            action.setChecked(mode == self._theme_mode)
        tray = getattr(self, "tray", None)
        if tray is not None:
            tray.retranslate()
        panel = getattr(self, "library_panel", None)
        if panel is not None:
            panel.retranslate()
        panel = getattr(self, "trigger_panel", None)
        if panel is not None:
            panel.retranslate()
        if hasattr(self, "steps_model"):
            rows = len(self.steps_model.steps)
            if rows:
                self.steps_model.dataChanged.emit(
                    self.steps_model.index(0, 0), self.steps_model.index(rows - 1, len(self.steps_model.HEADERS) - 1)
                )
            self.steps_model.headerDataChanged.emit(Qt.Horizontal, 0, len(self.steps_model.HEADERS) - 1)
        if hasattr(self, "ac_key_hint"):
            self._update_jitter_hint()
            self._sync_trigger_key_state()
            profile = self._current_clicker()
            if profile is not None:
                self.clicker_title.setText(tr("Current profile: {name}", name=profile.name))
            self._refresh_clicker_buttons()
        self._sync_buttons()
        self._refresh_status()
        self._update_title()
        self._update_rate()

    # ------------------------------------------------------------ settings
    def _load_settings(self):
        st = self.settings
        hk = {a: st.value(f"hotkeys/{a}", d) for a, d in DEFAULT_HOTKEYS.items()}
        try:
            self.hub.set_hotkeys(hk)
        except keys.KeyNameError:
            self.hub.set_hotkeys(dict(DEFAULT_HOTKEYS))
        self.opt_countdown.setChecked(st.value("options/countdown", True, bool))
        self.opt_minimize.setChecked(st.value("options/minimize", False, bool))
        self.opt_awake.setChecked(st.value("options/keep_awake", True, bool))
        self.opt_ontop.setChecked(st.value("options/on_top", False, bool))
        self.m_moves.setChecked(st.value("options/record_moves", True, bool))
        self._refresh_clickers()
        last_clicker = st.value("clicker/current", "")
        if last_clicker:
            self._select_clicker(last_clicker)
        if self.clicker_list.currentRow() < 0 and self.clicker_list.count():
            self.clicker_list.setCurrentRow(0)
        self._on_clicker_selected()
        tab = st.value("ui/tab", 0, int)
        self.tabs.setCurrentIndex(tab if 0 <= tab < self.tabs.count() else 0)
        geo = st.value("ui/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(860, 600)
        last = st.value("library/current", "")
        entry = self.library.entry(last) if last else None
        if entry is None and self.library.entries:
            entry = self.library.entries[0]
        if entry is None:
            entry = self._migrate_or_create()
        if self.library.error:
            self.statusBar().showMessage(self.library.error, 12000)
        self.library_panel.refresh()
        self._load_entry(entry.id)
        self._update_rate()
        self._update_title()

    def _save_settings(self):
        st = self.settings
        for a, c in self.hub.hotkeys.items():
            st.setValue(f"hotkeys/{a}", c)
        st.setValue("options/countdown", self.opt_countdown.isChecked())
        st.setValue("options/minimize", self.opt_minimize.isChecked())
        st.setValue("options/keep_awake", self.opt_awake.isChecked())
        st.setValue("options/on_top", self.opt_ontop.isChecked())
        st.setValue("options/record_moves", self.m_moves.isChecked())
        current_clicker = self._current_clicker()
        st.setValue("clicker/current", current_clicker.id if current_clicker else "")
        st.setValue("ui/tab", self.tabs.currentIndex())
        st.setValue("ui/theme", self._theme_mode)
        st.setValue("library/current", self.current_id)
        st.setValue("ui/geometry", self.saveGeometry())
        st.setValue("file/current", str(self.file) if self.file else "")
        st.setValue("file/dirty", self.dirty)
        st.sync()

    def _save_session(self):
        if not self.current_id:
            return
        if self.library.entry(self.current_id) is None:
            return
        was_dirty = self.dirty
        try:
            self.library.save_macro(self.current_id, self._macro_from_ui())
        except OSError:
            return
        if was_dirty:
            self.undo.setClean()
            self._set_dirty(False)
            self.statusBar().showMessage(tr("Saved to the library"), 2000)

    def save_to_library(self):
        """Flush the current macro and report it, for the Ctrl+S action."""
        self._save_session()
        if not self.dirty:
            self.statusBar().showMessage(tr("Saved to the library"), 4000)

    def _confirm_discard(self) -> bool:
        """Guard opening a file from a second instance while a run is active."""
        if self.is_busy:
            QMessageBox.information(self, tr("Busy"), tr("Stop the current run or recording first."))
            return False
        self._save_session()
        return True

    def _migrate_or_create(self):
        """First run: adopt a session.json left by Macro Tool, else start empty."""
        session = config_dir() / "session.json"
        if session.exists():
            try:
                macro = model.load(session)
                return self.library.add_macro(session.stem or "Session", macro=macro)
            except (OSError, MacroError, LibraryError):
                pass
        return self.library.add_macro(tr("Macro"))

    def _load_entry(self, macro_id: str) -> bool:
        entry = self.library.entry(macro_id)
        if entry is None:
            return False
        if self.current_id and self.current_id != macro_id:
            self._save_session()
        try:
            macro = self.library.load_macro(macro_id)
        except (OSError, MacroError) as e:
            QMessageBox.warning(self, tr("Can't open this macro"), tr("{name}: {error}.", name=entry.name, error=e))
            macro = Macro()
        self.current_id = macro_id
        self.file = None
        self._set_macro(macro, None)
        self.library_panel.select(macro_id)
        self.trigger_panel.set_entry(entry)
        self._update_title()
        return True

    def _on_library_selected(self, macro_id: str):
        if self._switching or macro_id == self.current_id:
            return
        self._switching = True
        try:
            self._load_entry(macro_id)
        finally:
            self._switching = False

    # ------------------------------------------------------------ triggers
    def _trigger_can_start(self) -> bool:
        return self.player is None and not self.hub.recording and not self._countdown.isActive()

    def _on_trigger_changed(self):
        self._sync_buttons()
        self._refresh_status()

    def _on_trigger_settings_changed(self):
        self.trigger_runtime.reload()
        conflicts = self.trigger_runtime.conflict_text()
        if conflicts:
            self.statusBar().showMessage(tr("Trigger key conflict: {conflicts}", conflicts=conflicts), 10000)
        self._sync_buttons()

    def _on_library_changed(self):
        self.trigger_runtime.reload()
        entry = self.library.entry(self.current_id) if self.current_id else None
        if entry is not None:
            self.trigger_panel.set_entry(entry)
        conflicts = self.trigger_runtime.conflict_text()
        if conflicts:
            self.statusBar().showMessage(tr("Trigger key conflict: {conflicts}", conflicts=conflicts), 10000)
        self._update_title()
        self._sync_buttons()

    # ------------------------------------------------------------ files
    def new_macro(self):
        if self.is_busy:
            return
        self.tabs.setCurrentIndex(2)
        self.library_panel.new_macro()

    def import_macro_dialog(self):
        if self.is_busy:
            return
        start = str(self.file.parent if self.file else Path.home())
        path, _ = QFileDialog.getOpenFileName(self, tr("Import a macro"), start, file_filter())
        if not path:
            return
        try:
            entry = self.library.import_macro(Path(path))
        except LibraryError as e:
            QMessageBox.warning(
                self, tr("Can't import this file"), tr("{name}: {error}.", name=Path(path).name, error=e)
            )
            return
        self.library_panel.refresh()
        self._load_entry(entry.id)
        self.tabs.setCurrentIndex(2)
        self.statusBar().showMessage(tr("Imported {name}", name=entry.name), 6000)

    def export_macro_dialog(self):
        if not self.current_id:
            return
        entry = self.library.entry(self.current_id)
        self._save_session()
        name = entry.name if entry else "macro"
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Export the macro"), str(Path.home() / f"{name}.json"), file_filter()
        )
        if not path:
            return
        p = Path(path)
        if not p.suffix:
            p = p.with_suffix(".json")
        self._write(p)

    def open_path(self, path: Path):
        """Load a macro file into the current library entry."""
        try:
            m = model.load(path)
        except OSError as e:
            QMessageBox.warning(
                self, tr("Can't open this file"), tr("{name}: {error}.", name=path.name, error=e.strerror or e)
            )
            return False
        except (MacroError, ValueError) as e:
            QMessageBox.warning(self, tr("Can't open this file"), tr("{name}: {error}.", name=path.name, error=e))
            return False
        self._set_macro(m, path)
        if self.current_id:
            self.library.save_macro(self.current_id, m)
        self.tabs.setCurrentIndex(2)
        self.statusBar().showMessage(tr("Opened {name}: {count} steps", name=path.name, count=len(m.steps)), 6000)
        return True

    def save(self) -> bool:
        if self.file is None:
            return self.save_as()
        return self._write(self.file)

    def save_as(self) -> bool:
        start = str(self.file if self.file else Path.home() / "macro.json")
        path, _ = QFileDialog.getSaveFileName(self, tr("Save the macro"), start, file_filter())
        if not path:
            return False
        p = Path(path)
        if not p.suffix:
            p = p.with_suffix(".json")
        return self._write(p)

    def _write(self, path: Path) -> bool:
        try:
            model.save(self._macro_from_ui(), path)
        except OSError as e:
            QMessageBox.warning(self, tr("Can't save"), f"{path}: {e.strerror or e}")
            return False
        self.file = path
        self.undo.setClean()
        self._set_dirty(False)
        self.statusBar().showMessage(tr("Saved {name}", name=path.name), 5000)
        return True

    # ------------------------------------------------------------ hub
    def _start_hub(self):
        ok = self.hub.start()
        parts = [tr("Input: {backend}", backend=self.backend.description)]
        if self.pointer_note:
            parts.append(self.pointer_note)
        if not ok:
            parts.append(tr("hotkeys off"))
        self.backend_label.setText("  ·  ".join(parts))
        if not ok or self.hub.error:
            QTimer.singleShot(
                300,
                lambda: QMessageBox.warning(
                    self,
                    tr("Hotkeys and recording are off"),
                    (self.hub.error or tr("Global input can't be read on this system."))
                    + "\n\n"
                    + tr("Playing is still possible; use the Stop button to stop."),
                ),
            )

    def _on_trigger_button(self, button: str, down: bool, device: str = ""):
        # A modal dialog must not start a run from a stray click, but releases
        # still go through so a run started before the dialog can stop.
        if down and QApplication.activeModalWidget() is not None:
            return
        self.trigger_runtime.feed_button(button, down, device)

    def _on_hotkey(self, action: str):
        if QApplication.activeModalWidget() is not None and not self.is_busy:
            return
        if action == "play":
            # F9 only arms the trigger table; it never starts a macro or the
            # clicker by itself.
            self.trigger_runtime.set_armed(True)
        elif action == "stop":
            self.trigger_runtime.set_armed(False)
            self.stop_all()
        elif action == "record":
            self.toggle_recording(from_button=False)

    # ------------------------------------------------------------ state
    @property
    def playing(self) -> bool:
        return self.player is not None

    @property
    def is_busy(self) -> bool:
        return self.playing or self.hub.recording or self._countdown.isActive()

    def _hk(self, action: str) -> str:
        c = self.hub.hotkeys.get(action)
        return f"   {keys.format_combo(c)}" if c else ""

    def _sync_buttons(self):
        busy = self.is_busy
        triggered = bool(self.trigger_runtime.running_ids())
        rec = self.hub.recording
        start_key = "Start" if self.tabs.currentIndex() == 0 else "Play"
        self.play_btn.setText(tr(start_key) + self._hk("play"))
        self.stop_btn.setText(tr("Stop") + self._hk("stop"))
        self.record_btn.setText(tr("Stop recording" if rec else "Record") + self._hk("record"))
        self.play_btn.setEnabled(not busy and not triggered and not self.trigger_runtime.armed)
        self.stop_btn.setEnabled(busy or triggered or self.trigger_runtime.armed)
        self.record_btn.setEnabled(
            (not self.playing and not triggered and not self._countdown.isActive()) and self.hub.active
        )
        if not self.hub.active:
            self.record_btn.setToolTip(tr("Recording needs global input access. See Help > How input works."))
        rows = self._selected_rows()
        editing = not busy
        has = bool(self.steps_model.steps)
        self.table.setVisible(has)
        self.empty_label.setVisible(not has)
        self.add_btn.setEnabled(editing)
        self.run_btn.setEnabled(not busy and not triggered)
        self.edit_btn.setEnabled(editing and len(rows) == 1)
        self.act_edit.setEnabled(editing and len(rows) == 1)
        for b in (self.dup_btn, self.del_btn, self.act_dup, self.act_del):
            b.setEnabled(editing and bool(rows))
        self.up_btn.setEnabled(editing and bool(rows) and rows[0] > 0)
        self.down_btn.setEnabled(editing and bool(rows) and rows[-1] < len(self.steps_model.steps) - 1)
        self.points_btn.setEnabled(editing and any(s.has_point for s in self.steps_model.steps))
        self.tabs.tabBar().setEnabled(not busy)
        self.tabs.widget(0).setEnabled(not busy)
        tray = getattr(self, "tray", None)
        if tray is not None:
            tray.set_actions_enabled(
                not busy and not triggered,
                busy or triggered or self.trigger_runtime.armed,
                (not self.playing and not triggered and not self._countdown.isActive()) and self.hub.active,
            )
        self._refresh_status()

    def _set_state(self, state: str):
        if self.state_label.property("state") != state:
            self.state_label.setProperty("state", state)
            self.state_label.style().unpolish(self.state_label)
            self.state_label.style().polish(self.state_label)

    def _refresh_status(self):
        if self._countdown.isActive():
            text = tr("Starting in {seconds}…", seconds=self._countdown_left)
            state = "starting"
        elif self.hub.recording:
            text = tr("Recording  ·  {elapsed}", elapsed=fmt_elapsed(time.monotonic() - self._record_started))
            state = "recording"
        elif self.player is not None:
            p = self._last_progress
            elapsed = fmt_elapsed(time.monotonic() - self.player.started) if self.player.started else "0:00"
            state = "playing"
            if self.play_mode == "clicker":
                n = p.actions if p else 0
                text = tr("Clicking  ·  {count:,} clicks  ·  {elapsed}", count=n, elapsed=elapsed)
            else:
                loop = p.loop if p else 1
                total = "" if self.player.macro.repeat == 0 else tr(" of {count:,}", count=self.player.macro.repeat)
                text = tr("Playing  ·  loop {loop:,}{total}  ·  {elapsed}", loop=loop, total=total, elapsed=elapsed)
        elif self.trigger_runtime.running_ids():
            text = self.trigger_runtime.status_text()
            state = "playing"
        elif not self.hub.active:
            text = tr("Ready · hotkeys unavailable")
            state = "ready"
        elif self.trigger_runtime.armed:
            text = tr("Triggers on")
            state = "armed"
        else:
            text = tr("Ready")
            state = "ready"
        self.state_label.setText(text)
        self._set_state(state)
        tray = getattr(self, "tray", None)
        if tray is not None:
            tray.set_state(state, text)
            if self._window_icon_state != state:
                self.setWindowIcon(tray.icon_for(state))
                self._window_icon_state = state

    def _on_clean_changed(self, clean: bool):
        self._set_dirty(not clean)

    def _set_dirty(self, dirty: bool):
        self.dirty = dirty
        self._update_title()

    def _update_title(self):
        entry = self.library.entry(self.current_id) if self.current_id else None
        name = entry.name if entry is not None else tr("Untitled")
        self.setWindowTitle(f"{'*' if self.dirty else ''}{name} - LinMacro")

    # ------------------------------------------------------------ auto clicker
    def _interval(self) -> int:
        return self.ac_interval.value()

    def _set_interval(self, ms: int):
        self.ac_interval.setValue(ms)

    def _cycle_ms(self) -> int:
        """One full click cycle: wait + every press + gaps between multi-clicks."""
        clicks = self.ac_clicks.currentIndex() + 1
        hold = self.ac_hold.value()
        gap = max(1, self._interval())
        return gap + clicks * hold + (clicks - 1) * 40

    def _update_rate(self):
        interval = self._interval()
        hold = self.ac_hold.value()
        clicks = self.ac_clicks.currentIndex() + 1
        cycle = self._cycle_ms()
        if interval == 0 and hold == 0 and clicks == 1:
            text = tr("As fast as possible, about 1,000 clicks a second. Some apps drop clicks this fast.")
        elif cycle < 1000:
            text = tr(
                "About {rate} clicks a second · cycle about {cycle}",
                rate=f"{1000 / cycle:,.1f}",
                cycle=fmt_ms(cycle),
            )
        else:
            per_min = 60_000 / cycle
            text = (
                tr(
                    "About {rate} clicks a minute · cycle about {cycle}",
                    rate=f"{per_min:,.1f}",
                    cycle=fmt_ms(cycle),
                )
                if per_min >= 1
                else tr("One click every {interval}", interval=fmt_ms(cycle))
            )
        if hold and hold >= interval:
            text += " · " + tr(
                "The hold time is longer than the wait between clicks; the real rhythm is mostly the hold time"
            )
        self.ac_rate.setText(text)

    def _clicker_macro(self) -> Macro:
        p = self.ac_point.point()
        step = Step(
            "click",
            button=self.ac_button.currentData(),
            clicks=self.ac_clicks.currentIndex() + 1,
            delay_ms=max(1, self._interval()),
            duration_ms=self.ac_hold.value(),
        )
        if p is not None:
            step.x, step.y = p
        return Macro(
            steps=[step],
            repeat=0 if self.ac_forever.isChecked() else self.ac_times.value(),
            jitter_ms=self.ac_jitter.value(),
        )

    # ---- clicker profiles
    @staticmethod
    def _trigger_text(trigger) -> str:
        if trigger.button:
            return tr(MOUSE_LABELS[trigger.button])
        return keys.format_combo(trigger.combo)

    def _current_clicker(self):
        item = self.clicker_list.currentItem()
        if item is None:
            return None
        return self.library.clicker(item.data(Qt.UserRole))

    def _refresh_clickers(self):
        self._loading_clicker = True
        try:
            current = self._current_clicker()
            current_id = current.id if current is not None else ""
            self.clicker_list.clear()
            for profile in self.library.clickers:
                item = QListWidgetItem(profile.name)
                item.setData(Qt.UserRole, profile.id)
                if profile.trigger.active:
                    item.setToolTip(tr("Trigger key: {combo}", combo=self._trigger_text(profile.trigger)))
                self.clicker_list.addItem(item)
            if current_id:
                self._select_clicker(current_id)
            elif self.clicker_list.count():
                self.clicker_list.setCurrentRow(0)
        finally:
            self._loading_clicker = False
        self._refresh_clicker_buttons()

    def _refresh_clicker_buttons(self):
        last = len(self.library.clickers) <= 1
        self.clicker_del_btn.setEnabled(not last)
        self.clicker_del_btn.setToolTip(tr("At least one profile must remain") if last else "")
        profile = self._current_clicker()
        if profile is not None:
            self.clicker_title.setText(tr("Current profile: {name}", name=profile.name))
        else:
            self.clicker_title.setText("")

    def _select_clicker(self, clicker_id: str):
        for i in range(self.clicker_list.count()):
            item = self.clicker_list.item(i)
            if item.data(Qt.UserRole) == clicker_id:
                self.clicker_list.setCurrentItem(item)
                return

    def _on_clicker_selected(self, *args):
        if getattr(self, "_loading_clicker", False):
            return
        profile = self._current_clicker()
        if profile is not None:
            self._set_clicker_widgets(profile)
        self._refresh_clicker_buttons()

    def _set_clicker_widgets(self, profile):
        self._loading_clicker = True
        try:
            self._set_interval(profile.interval_ms)
            self.ac_jitter.setValue(profile.jitter_ms)
            self.ac_button.setCurrentIndex(max(0, self.ac_button.findData(profile.button)))
            self.ac_clicks.setCurrentIndex(max(0, min(2, profile.clicks - 1)))
            self.ac_hold.setValue(profile.hold_ms)
            if profile.hold_ms == 0:
                self.ac_hold.unit.setCurrentIndex(0)
            if profile.x is None:
                self.ac_point.setPoint(None)
            else:
                self.ac_point.setPoint((profile.x, profile.y))
            if profile.count == 0:
                self.ac_forever.setChecked(True)
            else:
                self.ac_times_rb.setChecked(True)
                self.ac_times.setValue(profile.count)
            self.ac_times.setEnabled(self.ac_times_rb.isChecked())
            if profile.trigger.button:
                self.ac_key.setMouseButton(profile.trigger.button, tr(MOUSE_LABELS[profile.trigger.button]))
            else:
                self.ac_key.setCombo(profile.trigger.combo)
            mode = profile.trigger.mode if profile.trigger.mode in ("toggle", "hold") else "toggle"
            self.ac_mode.setCurrentIndex(max(0, self.ac_mode.findData(mode)))
            self.clicker_title.setText(tr("Current profile: {name}", name=profile.name))
            self._update_rate()
            self._update_jitter_hint()
            self._sync_trigger_key_state()
        finally:
            self._loading_clicker = False

    def _clicker_changed(self, *_):
        if getattr(self, "_loading_clicker", False):
            return
        profile = self._current_clicker()
        if profile is None:
            return
        try:
            profile.interval_ms = max(1, self._interval())
            profile.jitter_ms = self.ac_jitter.value()
            profile.button = self.ac_button.currentData() or "left"
            profile.clicks = self.ac_clicks.currentIndex() + 1
            profile.hold_ms = self.ac_hold.value()
            p = self.ac_point.point()
            profile.x, profile.y = p if p is not None else (None, None)
            profile.count = 0 if self.ac_forever.isChecked() else self.ac_times.value()
            profile.trigger.mode = self.ac_mode.currentData() or "toggle"
            profile.trigger.combo = self.ac_key.combo()
            profile.trigger.button = self.ac_key.mouseButton()
            self.library.save_clicker(profile)
        except Exception as e:
            self.statusBar().showMessage(tr_error(str(e)), 6000)
            return
        item = self.clicker_list.currentItem()
        if item is not None:
            item.setText(profile.name)
            item.setToolTip(
                tr("Trigger key: {combo}", combo=self._trigger_text(profile.trigger)) if profile.trigger.active else ""
            )
        self.trigger_runtime.reload()
        conflicts = self.trigger_runtime.conflict_text()
        if conflicts:
            self.statusBar().showMessage(tr("Trigger key conflict: {conflicts}", conflicts=conflicts), 10000)

    def _new_clicker(self):
        name, ok = QInputDialog.getText(self, tr("New clicker"), tr("Name"), text=tr("Clicks"))
        if not ok:
            return
        profile = self.library.add_clicker(name)
        self._refresh_clickers()
        self._select_clicker(profile.id)
        self._on_clicker_selected()

    def _rename_clicker(self):
        profile = self._current_clicker()
        if profile is None:
            return
        name, ok = QInputDialog.getText(self, tr("Rename profile"), tr("Name"), text=profile.name)
        if not ok or not name.strip():
            return
        try:
            profile.name = name.strip()
            self.library.save_clicker(profile)
        except (ClickerError, LibraryError) as e:
            QMessageBox.warning(self, tr("Can't rename this profile"), tr_error(str(e)))
            return
        self._refresh_clickers()
        self._select_clicker(profile.id)
        self._on_clicker_selected()

    def _delete_clicker(self):
        profile = self._current_clicker()
        if profile is None or len(self.library.clickers) <= 1:
            return
        if QMessageBox.question(self, tr("Remove clicker"), tr("Remove {name}?", name=profile.name)) != QMessageBox.Yes:
            return
        row = self.clicker_list.currentRow()
        self.library.remove_clicker(profile.id)
        self._refresh_clickers()
        if self.clicker_list.count():
            self.clicker_list.setCurrentRow(max(0, min(row, self.clicker_list.count() - 1)))
        self._on_clicker_selected()

    def _pick_clicker_point(self):
        p = self.ac_point.point()
        pts = self.pick("single", [p] if p else None)
        if pts:
            self.ac_point.setPoint(pts[0])

    # ------------------------------------------------------------ picking
    def pick(self, mode: str, points=None, labels=None, extra_hide=None):
        hide = [self] + [w for w in (extra_hide or []) if w is not None]
        self.hub.suspended += 1
        try:
            return picker.pick(mode, points, self.backend.native_pixels, labels, hide=hide)
        finally:
            self.hub.suspended -= 1

    def _dialog_pick(self, dialog, points):
        return self.pick("single", points, extra_hide=[dialog])

    # ------------------------------------------------------------ macro editing
    def _macro_from_ui(self) -> Macro:
        m = Macro(steps=[s.copy() for s in self.steps_model.steps])
        m.repeat = 0 if self.m_forever.isChecked() else self.m_times.value()
        m.stop_after_s = self.m_limit.value() / 1000.0
        m.speed = self.m_speed.value()
        m.jitter_ms = self.m_jitter_ms.value()
        m.jitter_px = self.m_jitter_px.value()
        return m

    def _set_macro(self, m: Macro, path: Path | None):
        self.undo.clear()
        self._apply_steps([s.copy() for s in m.steps], [])
        widgets = (
            self.m_times,
            self.m_speed,
            self.m_jitter_ms,
            self.m_jitter_px,
            self.m_forever,
            self.m_times_rb,
            self.m_limit,
        )
        for w in widgets:
            w.blockSignals(True)
        if m.repeat == 0:
            self.m_forever.setChecked(True)
        else:
            self.m_times_rb.setChecked(True)
            self.m_times.setValue(m.repeat)
        self.m_limit.setValue(int(m.stop_after_s * 1000))
        self.m_speed.setValue(m.speed)
        self.m_jitter_ms.setValue(m.jitter_ms)
        self.m_jitter_px.setValue(m.jitter_px)
        for w in widgets:
            w.blockSignals(False)
        self.m_times.setEnabled(self.m_times_rb.isChecked())
        self.file = path
        self._set_dirty(False)

    def _apply_steps(self, steps: list[Step], select: list[int]):
        self.steps_model.set_steps(steps)
        sel = self.table.selectionModel()
        sel.clearSelection()
        for r in select:
            if 0 <= r < len(steps):
                sel.select(self.steps_model.index(r, 0), sel.SelectionFlag.Select | sel.SelectionFlag.Rows)
        if select:
            self.table.scrollTo(self.steps_model.index(select[-1], 0))
            self.table.setCurrentIndex(self.steps_model.index(select[-1], 0))
        self._sync_buttons()
        self._autosave.start()

    def _change(self, new_steps: list[Step], text: str, select: list[int]):
        self.undo.push(Snapshot(self, self.steps_model.steps, new_steps, text, select))

    def _options_changed(self, *_):
        self.dirty = True
        self._update_title()
        self._autosave.start()

    def _selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self.table.selectionModel().selectedRows()})

    def _insert_at(self) -> int:
        rows = self._selected_rows()
        return rows[-1] + 1 if rows else len(self.steps_model.steps)

    def add_step(self, step: Step, edit=True, pick_first=False):
        if pick_first:
            pts = self.pick("single")
            if not pts:
                return
            step.x, step.y = pts[0]
        if edit:
            dlg = StepDialog(
                step,
                pick=self._dialog_pick,
                parent=self,
                full_unicode=self.backend.full_unicode,
                targets=self._macro_targets(),
            )
            if step.kind == "text":
                dlg.text.selectAll()
            if not dlg.exec():
                return
            step = dlg.step
        at = self._insert_at()
        steps = self.steps_model.steps[:at] + [step] + self.steps_model.steps[at:]
        self._change(steps, tr("Add {kind}", kind=tr(model.KINDS[step.kind]).lower()), [at])

    def add_click(self, multi: bool):
        pts = self.pick("multi" if multi else "single")
        if not pts:
            return
        new = [Step("click", x=x, y=y, delay_ms=300) for x, y in pts]
        at = self._insert_at()
        steps = self.steps_model.steps[:at] + new + self.steps_model.steps[at:]
        self._change(steps, tr("Add clicks" if len(new) > 1 else "Add click"), list(range(at, at + len(new))))

    def edit_step(self):
        rows = self._selected_rows()
        if len(rows) != 1 or self.is_busy:
            return
        r = rows[0]
        dlg = StepDialog(
            self.steps_model.steps[r],
            pick=self._dialog_pick,
            parent=self,
            full_unicode=self.backend.full_unicode,
            targets=self._macro_targets(),
        )
        if dlg.exec() and dlg.step != self.steps_model.steps[r]:
            steps = list(self.steps_model.steps)
            steps[r] = dlg.step
            self._change(steps, tr("Edit step"), [r])

    def duplicate_steps(self):
        rows = self._selected_rows()
        if not rows or self.is_busy:
            return
        steps = list(self.steps_model.steps)
        copies = [steps[r].copy() for r in rows]
        at = rows[-1] + 1
        steps[at:at] = copies
        self._change(steps, tr("Duplicate"), list(range(at, at + len(copies))))

    def remove_steps(self):
        rows = self._selected_rows()
        if not rows or self.is_busy:
            return
        steps = [s for i, s in enumerate(self.steps_model.steps) if i not in set(rows)]
        self._change(steps, tr("Remove"), [min(rows[0], len(steps) - 1)] if steps else [])

    def move_steps(self, delta: int):
        rows = self._selected_rows()
        if not rows or self.is_busy:
            return
        target = rows[0] + delta if delta < 0 else rows[-1] + 2
        self._drop_rows(rows, target)

    def _drop_rows(self, rows: list[int], dest: int):
        if self.is_busy:
            return
        steps = list(self.steps_model.steps)
        moving = [steps[r] for r in rows]
        dest -= sum(1 for r in rows if r < dest)
        rest = [s for i, s in enumerate(steps) if i not in set(rows)]
        dest = max(0, min(dest, len(rest)))
        new = rest[:dest] + moving + rest[dest:]
        if [id(s) for s in new] == [id(s) for s in steps]:
            return
        self._change(new, tr("Move"), list(range(dest, dest + len(moving))))

    def _toggle_step(self, row: int, on: bool):
        steps = [s.copy() for s in self.steps_model.steps]
        steps[row].enabled = on
        self._change(steps, tr("Enable step" if on else "Skip step"), self._selected_rows())

    def edit_points(self):
        idx = [i for i, s in enumerate(self.steps_model.steps) if s.has_point]
        if not idx:
            return
        pts = [(self.steps_model.steps[i].x, self.steps_model.steps[i].y) for i in idx]
        labels = [str(i + 1) for i in idx]
        result = self.pick("edit", pts, labels)
        if not result or result == pts:
            return
        steps = [s.copy() for s in self.steps_model.steps]
        for i, (x, y) in zip(idx, result, strict=False):
            steps[i].x, steps[i].y = x, y
        self._change(steps, tr("Move points"), [])

    def _table_menu(self, pos):
        if self.is_busy:
            return
        menu = QMenu(self)
        rows = self._selected_rows()
        if len(rows) == 1:
            menu.addAction(tr("Edit…"), self.edit_step)
        if rows:
            menu.addAction(tr("Duplicate"), self.duplicate_steps)
            menu.addAction(tr("Remove"), self.remove_steps)
            menu.addSeparator()
            menu.addAction(tr("Skip these steps"), lambda: self._set_enabled(rows, False))
            menu.addAction(tr("Don't skip these steps"), lambda: self._set_enabled(rows, True))
            menu.addSeparator()
        menu.addMenu(self.add_btn.menu())
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _set_enabled(self, rows, on):
        steps = [s.copy() for s in self.steps_model.steps]
        for r in rows:
            steps[r].enabled = on
        self._change(steps, tr("Skip steps" if not on else "Enable steps"), rows)

    # ------------------------------------------------------------ playing
    def start_playing(self, from_button: bool):
        if self.is_busy:
            return
        if self.trigger_runtime.running_ids():
            self.statusBar().showMessage(tr("A triggered macro is running; stop it first."), 6000)
            return
        self.play_mode = "clicker" if self.tabs.currentIndex() == 0 else "macro"
        macro = self._clicker_macro() if self.play_mode == "clicker" else self._macro_from_ui()
        if not [s for s in macro.steps if s.enabled]:
            QMessageBox.information(self, tr("Nothing to play"), tr("Add a step or record one first."))
            return
        bad = [s for s in macro.steps if s.has_point and not self._on_screen(s)]
        if bad:
            r = QMessageBox.warning(
                self,
                tr("Point off screen"),
                (
                    tr(
                        "{count} points are outside every screen, probably from a different monitor setup. "
                        "Play anyway?",
                        count=len(bad),
                    )
                    if len(bad) > 1
                    else tr(
                        "{count} point is outside every screen, probably from a different monitor setup. Play anyway?",
                        count=len(bad),
                    )
                ),
                QMessageBox.Yes | QMessageBox.No,
            )
            if r != QMessageBox.Yes:
                return
        if macro.repeat == 0 and macro.stop_after_s == 0 and not self.hub.active:
            r = QMessageBox.warning(
                self,
                tr("No stop hotkey"),
                tr(
                    "Hotkeys aren't working on this system, so this can only be stopped with the Stop button. "
                    "Start anyway?"
                ),
                QMessageBox.Yes | QMessageBox.No,
            )
            if r != QMessageBox.Yes:
                return
        self._pending = macro
        if from_button and self.opt_countdown.isChecked():
            self._countdown_left = 3
            self._countdown.start()
            self._sync_buttons()
            if self.opt_minimize.isChecked():
                self.showMinimized()
            return
        self._launch(macro)

    def _on_screen(self, s: Step) -> bool:
        from ..core import coords

        return coords.on_any_screen(s.x, s.y, self.backend.native_pixels)

    def _tick_countdown(self):
        self._countdown_left -= 1
        if self._countdown_left <= 0:
            self._countdown.stop()
            self._launch(self._pending)
        else:
            self._refresh_status()

    def _launch(self, macro: Macro):
        self._last_progress = None
        try:
            self.player = Player(
                self.backend,
                macro,
                on_progress=self.progress_signal.emit,
                on_finish=self.finish_signal.emit,
                progress_interval_s=0.1,
                resolve_macro=self._resolve_macro,
                on_variables=self.variables_signal.emit,
            )
        except MacroError as e:
            self.player = None
            QMessageBox.warning(self, tr("Can't play this macro"), tr_error(str(e)))
            return
        self.var_table.setRowCount(0)
        if self.opt_awake.isChecked():
            self.keepawake.start()
        if self.opt_minimize.isChecked() and not self.isMinimized():
            self.showMinimized()
        self.player.start()
        self._status_timer.start()
        self._sync_buttons()

    def _resolve_macro(self, name: str) -> Macro | None:
        entry = self.library.entry_by_name(name)
        if entry is None:
            return None
        try:
            return self.library.load_macro(entry.id)
        except (OSError, MacroError):
            return None

    def _macro_targets(self) -> list[str]:
        return [e.name for e in self.library.entries if e.id != self.current_id]

    def _show_variables(self, values: dict):
        if not isinstance(values, dict):
            return
        if not values:
            self.var_table.setRowCount(0)
            self.var_dock.hide()
            return
        self.var_table.setRowCount(len(values))
        for row, (name, value) in enumerate(sorted(values.items())):
            self.var_table.setItem(row, 0, QTableWidgetItem(str(name)))
            self.var_table.setItem(row, 1, QTableWidgetItem(str(value)))
        self.var_dock.show()

    def _on_progress(self, p: Progress):
        self._last_progress = p
        if self.play_mode == "macro" and 0 <= p.row < len(self.steps_model.steps):
            self.steps_model.set_current(p.row)

    def _on_finish(self, r: Result):
        self.player = None
        self._status_timer.stop()
        self.keepawake.stop()
        self.steps_model.set_current(-1)
        if self.isMinimized() and self.opt_minimize.isChecked():
            self.showNormal()
        what = "clicks" if self.play_mode == "clicker" else ("loops" if r.loops != 1 else "loop")
        count = r.actions if self.play_mode == "clicker" else r.loops
        if r.reason == "error":
            self.statusBar().showMessage(
                tr("Stopped by an error after {elapsed}", elapsed=fmt_elapsed(r.seconds)), 15000
            )
            QMessageBox.warning(self, tr("Playback stopped"), r.error)
        else:
            key = (
                "Finished: {count:,} {what} in {elapsed}"
                if r.reason == "done"
                else "Stopped: {count:,} {what} in {elapsed}"
            )
            self.statusBar().showMessage(tr(key, count=count, what=tr(what), elapsed=fmt_elapsed(r.seconds)), 15000)
        self._sync_buttons()

    def stop_all(self):
        self.trigger_runtime.set_armed(False)
        self.trigger_runtime.stop_all(immediate=True)
        if self._countdown.isActive():
            self._countdown.stop()
            if self.isMinimized() and self.opt_minimize.isChecked():
                self.showNormal()
            self._sync_buttons()
            return
        if self.hub.recording:
            self.toggle_recording(from_button=self.sender() is self.stop_btn)
            return
        if self.player is not None:
            self.player.stop(wait_s=0)

    # ------------------------------------------------------------ recording
    def toggle_recording(self, from_button: bool):
        if self.hub.recording:
            steps, full = self.hub.stop_recording(from_button=from_button)
            self.trigger_runtime.reset_keys()
            self._status_timer.stop()
            if self.isMinimized() and self.opt_minimize.isChecked():
                self.showNormal()
            self._finish_recording(steps, full)
            return
        if self.playing or self._countdown.isActive() or not self.hub.active:
            return
        if self.trigger_runtime.running_ids():
            self.statusBar().showMessage(tr("Stop the triggered macro before recording."), 6000)
            return
        self._record_mode = "replace"
        if self.steps_model.steps:
            box = QMessageBox(
                QMessageBox.Question,
                tr("Record"),
                tr("This macro already has steps. Add the recording to the end, or replace them?"),
                parent=self,
            )
            add = box.addButton(tr("Add to the end"), QMessageBox.AcceptRole)
            rep = box.addButton(tr("Replace"), QMessageBox.DestructiveRole)
            box.addButton(QMessageBox.Cancel)
            box.setDefaultButton(add)
            if from_button or self.isActiveWindow():
                box.exec()
                if box.clickedButton() is rep:
                    self._record_mode = "replace"
                elif box.clickedButton() is add:
                    self._record_mode = "append"
                else:
                    return
            else:
                self._record_mode = "append"
        self.tabs.setCurrentIndex(2)
        self.hub.start_recording(record_moves=self.m_moves.isChecked())
        self.statusBar().showMessage(tr("Recording into the macro editor…"), 4000)
        self._record_started = time.monotonic()
        self._status_timer.start()
        if self.opt_minimize.isChecked():
            self.showMinimized()
        if self.backend.name == "uinput" and not self.backend.can_read_pointer and self.m_moves.isChecked():
            self.statusBar().showMessage(
                tr("This desktop doesn't share the pointer position, so clicks are recorded without a place."), 10000
            )
        self._sync_buttons()

    def _finish_recording(self, steps: list[Step], full: bool):
        if full:
            QMessageBox.information(
                self,
                tr("Recording was cut short"),
                tr("The recording reached 500,000 events and stopped taking new ones."),
            )
        if not steps:
            self.statusBar().showMessage(tr("Nothing was recorded."), 8000)
            self._sync_buttons()
            return
        if self._record_mode == "append":
            base = list(self.steps_model.steps)
            new = base + steps
            sel = list(range(len(base), len(new)))
        else:
            new = steps
            sel = []
        self._change(new, tr("Record"), sel)
        self.statusBar().showMessage(tr("Recorded {count:,} steps.", count=len(steps)), 8000)
        self._sync_buttons()

    # ------------------------------------------------------------ options / help
    def edit_hotkeys(self):
        self.hub.suspended += 1
        try:
            dlg = HotkeysDialog(self.hub.hotkeys, HOTKEY_LABELS, self)
            if dlg.exec():
                self.hub.set_hotkeys(dlg.values())
                self._save_settings()
                self._sync_buttons()
        finally:
            self.hub.suspended -= 1

    def _set_on_top(self, on: bool):
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, on)
        if visible:
            self.show()

    def show_input_help(self):
        from ..backends.uinput_backend import SETUP_HELP

        st = session_type()
        if self.backend.name == "uinput":
            pos = (
                tr("This desktop reports the pointer position, so recordings keep it.")
                if self.backend.can_read_pointer
                else tr(
                    "This desktop doesn't tell apps where the pointer is. Clicks you add with Pick work "
                    "normally, but recorded clicks happen wherever the pointer is when they play."
                )
            )
            text = (
                tr(
                    "You're on Wayland. LinMacro sends input through a virtual keyboard and mouse "
                    "(Linux uinput) and reads hotkeys straight from your input devices.\n\n"
                )
                + pos
                + tr("\n\nIf hotkeys or playing don't work:\n\n")
                + SETUP_HELP
            )
        elif st == "macos":
            text = tr(
                "macOS asks for two permissions the first time: Accessibility (to click and type) and "
                "Input Monitoring (for hotkeys and recording). Turn on LinMacro in System Settings > "
                "Privacy & Security for both, then quit and reopen it.\n\nScreen Recording is optional: "
                "with it, the magnifier shows the real pixels when you pick a point."
            )
        elif st == "windows":
            text = tr(
                "LinMacro works with normal apps right away. To click in an app that runs as "
                "administrator, run LinMacro as administrator too."
            )
        else:
            text = tr("You're on X11. Clicking, typing, hotkeys and recording all work without setup.")
        QMessageBox.information(self, tr("How input works here"), text)

    def show_about(self):
        QMessageBox.about(
            self,
            tr("About LinMacro"),
            tr(
                "<b>LinMacro {version}</b><p>Record and replay mouse and keyboard "
                "macros, or run an auto clicker. Derived from Macro Tool by YatoVoid "
                "(MIT).</p><p><a href='https://github.com/YatoVoid/Macro-Tool'>"
                "github.com/YatoVoid/Macro-Tool</a></p>",
                version=__version__,
            ),
        )

    # ------------------------------------------------------------ shutdown
    def closeEvent(self, ev: QCloseEvent):
        self.trigger_runtime.stop_all(immediate=True)
        if self.hub.recording:
            self.hub.stop_recording(from_button=True)
        if self.player is not None:
            self.player.stop(wait_s=2)
            self.player = None
        self._countdown.stop()
        self.keepawake.stop()
        self._save_session()
        self._save_settings()
        self.hub.stop()
        self.backend.release_all()
        tray = getattr(self, "tray", None)
        if tray is not None:
            tray.hide()
        ev.accept()
