import time

import pytest

pytest.importorskip("PySide6")

from fakes import FakeBackend  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea  # noqa: E402

from macrotool.backends import InputEvent  # noqa: E402
from macrotool.core import model  # noqa: E402
from macrotool.core.model import Step  # noqa: E402


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(app, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    from PySide6.QtCore import QStandardPaths

    QStandardPaths.setTestModeEnabled(True)
    from macrotool.ui.window import MainWindow

    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)
    monkeypatch.setattr("macrotool.ui.window.config_dir", lambda: tmp_path)
    w = MainWindow(FakeBackend(), settings=settings)
    w.opt_countdown.setChecked(False)
    w.opt_awake.setChecked(False)
    yield w
    w.dirty = False
    w.close()


def pump(app, seconds=0.0):
    end = time.monotonic() + seconds
    while True:
        app.processEvents()
        if time.monotonic() >= end:
            return
        time.sleep(0.005)


def wait_until(app, cond, timeout=5):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "timed out"
        pump(app, 0.01)


def set_trigger(win, combo, macro_id=None):
    """Set a macro's trigger key through the Trigger tab."""
    if macro_id and macro_id != win.current_id:
        win.library_panel.select(macro_id)
    win.trigger_panel.key.setCombo(combo)


def test_language_switch_retranslates(win):
    from macrotool.i18n import set_language

    try:
        win._choose_language("zh")
        assert win.tabs.tabText(0) == "自动连点"
        assert win.tabs.tabText(1) == "宏触发"
        assert win.tabs.tabText(2) == "宏编辑器"
        assert win.play_btn.text().startswith("开始")
        assert win.add_btn.text() == "添加步骤"
        assert win.ac_mode.itemText(0) == "开关"
        assert win.ac_key_hint.text().startswith("未设置触发键")
        assert win.state_label.text() == "就绪"
        win._choose_language("en")
        assert win.tabs.tabText(0) == "Auto clicker"
        assert win.tabs.tabText(1) == "Macro triggers"
        assert win.tabs.tabText(2) == "Macro editor"
        assert win.play_btn.text().startswith("Start")
        assert win.ac_mode.itemText(0) == "Switch"
        assert win.ac_key_hint.text().startswith("No trigger key")
        assert win.state_label.text() == "Ready"
    finally:
        set_language("en")


def test_window_starts_ready(win):
    assert win.state_label.text() == "Ready"
    assert win.play_btn.text().startswith("Start")
    assert "F9" in win.play_btn.text()
    assert not win.trigger_runtime.armed
    assert win.hub.active
    assert not win.stop_btn.isEnabled()


def test_clicker_runs_and_stops(win, app):
    win.tabs.setCurrentIndex(0)
    win._set_interval(5)
    win.ac_point.setPoint((40, 50))
    win.start_playing(from_button=False)
    assert win.playing and win.stop_btn.isEnabled() and not win.play_btn.isEnabled()
    pump(app, 0.3)
    win.stop_all()
    wait_until(app, lambda: not win.playing)
    moves = win.backend.entries("move")
    assert moves and set(moves) == {("move", 40, 50)}
    assert not win.backend.holding
    assert "Stopped" in win.statusBar().currentMessage()


def test_clicker_count_finishes(win, app):
    win.tabs.setCurrentIndex(0)
    win._set_interval(1)
    win.ac_times_rb.setChecked(True)
    win.ac_times.setValue(25)
    win.start_playing(from_button=False)
    wait_until(app, lambda: not win.playing)
    assert len([e for e in win.backend.entries("button") if e[2]]) == 25
    assert "Finished: 25 clicks" in win.statusBar().currentMessage()


def test_hotkeys_arm_and_disarm_triggers(win, app):
    win.tabs.setCurrentIndex(0)
    win._set_interval(50)
    hub = win.hub

    # F9 arms the trigger table but starts nothing by itself.
    hub._on_event(InputEvent("key", 0, key="f9", down=True))
    hub._on_event(InputEvent("key", 0, key="f9", down=False))
    assert win.trigger_runtime.armed
    assert win.state_label.text() == "Triggers on"
    assert not win.playing

    # F10 disarms them again.
    hub._on_event(InputEvent("key", 0, key="f10", down=True))
    hub._on_event(InputEvent("key", 0, key="f10", down=False))
    assert not win.trigger_runtime.armed
    assert win.state_label.text() == "Ready"
    assert not win.playing


def test_start_button_arms_instead_of_clicking(win, app):
    win.tabs.setCurrentIndex(0)
    win._set_interval(50)
    win.play_btn.click()
    assert win.trigger_runtime.armed
    assert not win.playing
    assert win.state_label.text() == "Triggers on"

    # Stop (the button that shows F10) disarms as well.
    win.stop_btn.click()
    assert not win.trigger_runtime.armed
    assert not win.playing
    assert win.state_label.text() == "Ready"


def test_edit_undo_redo_and_save(win, app, tmp_path):
    win.tabs.setCurrentIndex(2)
    win._change([Step("click", x=1, y=2), Step("key", key="a")], "Add", [1])
    win._change(win.steps_model.steps + [Step("wait", delay_ms=500)], "Add", [2])
    assert len(win.steps_model.steps) == 3
    win.undo.undo()
    assert len(win.steps_model.steps) == 2
    win.undo.redo()
    assert win.steps_model.steps[2].kind == "wait"
    assert win.windowTitle().startswith("*")

    win.table.selectRow(0)
    win.duplicate_steps()
    assert [s.kind for s in win.steps_model.steps] == ["click", "click", "key", "wait"]
    win.table.clearSelection()
    win.table.selectRow(3)
    win.move_steps(-1)
    assert [s.kind for s in win.steps_model.steps] == ["click", "click", "wait", "key"]
    win._drop_rows([3], 0)
    assert [s.kind for s in win.steps_model.steps] == ["key", "click", "click", "wait"]
    win.table.clearSelection()
    win.table.selectRow(0)
    win.remove_steps()
    assert [s.kind for s in win.steps_model.steps] == ["click", "click", "wait"]

    path = tmp_path / "saved.json"
    assert win._write(path)
    assert not win.windowTitle().startswith("*")
    loaded = model.load(path)
    assert [s.kind for s in loaded.steps] == ["click", "click", "wait"]


def test_skip_checkbox(win, app):
    win._change([Step("click"), Step("key", key="b")], "Add", [])
    idx = win.steps_model.index(1, 0)
    win.steps_model.setData(idx, Qt.Unchecked.value, Qt.CheckStateRole)
    assert not win.steps_model.steps[1].enabled
    win.undo.undo()
    assert win.steps_model.steps[1].enabled


def test_macro_plays_and_highlights(win, app):
    win.tabs.setCurrentIndex(2)
    win._change([Step("click", x=3, y=4, delay_ms=5), Step("key", key="ctrl+s", delay_ms=5)], "Add", [])
    win.m_times.setValue(4)
    win.start_playing(from_button=False)
    wait_until(app, lambda: not win.playing)
    assert len(win.backend.entries("move")) == 4
    assert ("key", "ctrl", True) in win.backend.entries()
    assert win.steps_model.current == -1


def test_playback_error_is_shown(win, app, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    win.backend.fail_on = "type"
    win.tabs.setCurrentIndex(2)
    win._change([Step("text", text="x")], "Add", [])
    win.start_playing(from_button=False)
    wait_until(app, lambda: not win.playing)
    assert shown and "type failed" in shown[0]


def test_countdown_then_play(win, app):
    win.opt_countdown.setChecked(True)
    win.tabs.setCurrentIndex(0)
    win._set_interval(100)
    win._countdown.setInterval(20)
    win.start_playing(from_button=True)
    assert win.state_label.text().startswith("Starting in 3")
    assert win.stop_btn.isEnabled()
    wait_until(app, lambda: win.playing)
    win.stop_all()
    wait_until(app, lambda: not win.playing)


def test_countdown_can_be_cancelled(win, app):
    win.opt_countdown.setChecked(True)
    win.start_playing(from_button=True)
    win.stop_all()
    pump(app, 0.1)
    assert not win.is_busy and win.player is None


def test_recording_through_hub(win, app):
    win.tabs.setCurrentIndex(2)
    win.toggle_recording(from_button=False)
    assert win.hub.recording and "Recording" in win.state_label.text()
    t = time.monotonic()
    for ev in (
        InputEvent("button", t, x=10, y=20, button="left", down=True),
        InputEvent("button", t + 0.05, x=10, y=20, button="left", down=False),
        InputEvent("key", t + 0.2, key="z", down=True),
        InputEvent("key", t + 0.25, key="z", down=False),
        InputEvent("key", t + 0.3, key="f8", down=True),
    ):
        win.hub._on_event(ev)
    wait_until(app, lambda: not win.hub.recording)
    assert [(s.kind, s.key) for s in win.steps_model.steps] == [("click", ""), ("key", "z")]
    assert (win.steps_model.steps[0].x, win.steps_model.steps[0].y) == (10, 20)


def test_session_survives_restart(app, tmp_path, monkeypatch):
    from macrotool.ui.window import MainWindow

    monkeypatch.setattr("macrotool.ui.window.config_dir", lambda: tmp_path)
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    w = MainWindow(FakeBackend(), settings=settings)
    w._change([Step("click", x=9, y=9)], "Add", [])
    w.m_forever.setChecked(True)
    w.dirty = False
    w.close()
    w2 = MainWindow(FakeBackend(), settings=settings)
    assert w2.steps_model.steps == [Step("click", x=9, y=9)]
    assert w2.m_forever.isChecked()
    w2.dirty = False
    w2.close()


def test_open_bad_file_warns(win, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    p = tmp_path / "bad.json"
    p.write_text("{")
    assert win.open_path(p) is False
    assert "JSON" in shown[0]


def test_open_legacy_file(win, tmp_path):
    import json

    p = tmp_path / "old.json"
    p.write_text(
        json.dumps(
            {
                "mode": "multi",
                "items": [{"x": 1, "y": 2, "delay_ms": 3, "unit": "s", "action_type": "left", "key_char": None}],
            }
        )
    )
    assert win.open_path(p)
    assert win.steps_model.steps == [Step("click", x=1, y=2, delay_ms=3000)]
    assert win.m_forever.isChecked()


# ---------------------------------------------------------------- picker


def mouse(widget, kind, pos, button=Qt.LeftButton):
    types = {"move": QEvent.MouseMove, "press": QEvent.MouseButtonPress, "release": QEvent.MouseButtonRelease}
    buttons = Qt.NoButton if kind == "move" else button
    pt = QPointF(*pos)
    ev = QMouseEvent(types[kind], pt, pt, pt, button if kind != "move" else Qt.NoButton, buttons, Qt.NoModifier)
    QApplication.sendEvent(widget, ev)


def key(widget, k, mods=Qt.NoModifier):
    QApplication.sendEvent(widget, QKeyEvent(QEvent.KeyPress, k, mods))


def run_picker(app, mode, actions, points=None):
    from macrotool.ui.picker import Picker

    p = Picker(mode, points, native_pixels=True, screenshots={})
    out = []
    p.finished.connect(out.append)
    p.show()
    pump(app, 0.05)
    actions(p.windows[0])
    wait_until(app, lambda: out)
    return out[0]


def test_picker_single_click(app):
    res = run_picker(app, "single", lambda w: (mouse(w, "move", (100, 120)), mouse(w, "press", (100, 120))))
    assert res == [(100, 120)]


def test_picker_nudge_with_keys(app):
    def act(w):
        mouse(w, "move", (100, 100))
        key(w, Qt.Key_Right)
        key(w, Qt.Key_Down, Qt.ShiftModifier)
        key(w, Qt.Key_Return)

    assert run_picker(app, "single", act) == [(101, 110)]


def test_picker_multi_and_undo(app):
    def act(w):
        for p in ((10, 10), (20, 20), (30, 30)):
            mouse(w, "move", p)
            mouse(w, "press", p)
        key(w, Qt.Key_Backspace)
        mouse(w, "press", (5, 5), Qt.RightButton)

    assert run_picker(app, "multi", act) == [(10, 10), (20, 20)]


def test_picker_edit_drag(app):
    def act(w):
        mouse(w, "move", (52, 50))
        mouse(w, "press", (52, 50))
        mouse(w, "move", (300, 200))
        mouse(w, "release", (300, 200))
        key(w, Qt.Key_Return)

    assert run_picker(app, "edit", act, points=[(50, 50), (400, 400)]) == [(300, 200), (400, 400)]


def test_picker_escape_cancels(app):
    assert run_picker(app, "single", lambda w: key(w, Qt.Key_Escape)) is None


def test_picker_paints_with_and_without_screenshot(app):
    from PySide6.QtGui import QPixmap

    from macrotool.ui.picker import Picker

    shot = QPixmap(app.primaryScreen().geometry().size())
    shot.fill(Qt.darkCyan)
    for shots in ({}, {app.primaryScreen().name(): shot}):
        p = Picker("multi", [(10, 10), (60, 60)], screenshots=shots)
        p.show()
        mouse(p.windows[0], "move", (30, 30))
        img = p.windows[0].grab()
        assert not img.isNull()
        p.cancel()


# ---------------------------------------------------------------- dialogs


def test_key_capture(app):
    from macrotool.ui.widgets import KeyCapture

    cap = KeyCapture()
    key(cap, Qt.Key_S, Qt.ControlModifier | Qt.ShiftModifier)
    assert cap.combo() == "ctrl+shift+s"
    key(cap, Qt.Key_F7)
    assert cap.combo() == "f7"
    key(cap, Qt.Key_Exclam, Qt.ShiftModifier)
    assert cap.combo() == "shift+1"


def test_theme_modes_and_tray_icons(win):
    from macrotool.ui import theme

    assert theme.normalize_mode("nope") == "system"
    app = QApplication.instance()
    assert theme.is_dark(app, "dark")
    assert not theme.is_dark(app, "light")
    try:
        win._choose_theme("dark")
        assert win._theme_mode == "dark"
        assert win._theme_actions["dark"].isChecked()
        assert win.tray.icon_for("playing").isNull() is False
        assert win.tray.icon_for("recording").isNull() is False
        assert win.settings.value("ui/theme") == "dark"
    finally:
        win._choose_theme("system")
    assert win.settings.value("ui/theme") == "system"


def test_key_capture_accepts_shortcut_override(app):
    # Menu accelerators (Alt+F) and actions (Ctrl+S) must not swallow a
    # shortcut the user is trying to record.
    from macrotool.ui.widgets import KeyCapture

    cap = KeyCapture()
    ev = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_S, Qt.ControlModifier)
    assert cap.event(ev) is True
    assert ev.isAccepted()


def test_step_dialog_validation(app):
    from macrotool.ui.widgets import StepDialog

    dlg = StepDialog(Step("key", key="a"))
    dlg.keycap.setCombo("")
    dlg.accept()
    assert dlg.result() == 0 and "Press a key" in dlg.error.text()
    dlg.keycap.setCombo("ctrl+v")
    dlg.delay.setValue(1500)
    dlg.accept()
    assert dlg.result() == 1
    assert dlg.step == Step("key", key="ctrl+v", delay_ms=1500)

    dlg.deleteLater()

    dlg = StepDialog(Step("text", text="x"), full_unicode=False)
    dlg.text.setPlainText("héllo")
    dlg.accept()
    assert dlg.result() == 0 and "é" in dlg.error.text()
    dlg.deleteLater()
    pump(app)


def test_duration_edit_units(app):
    from macrotool.ui.widgets import DurationEdit

    d = DurationEdit(90_000)
    assert d.unit.currentText() == "s" and d.value() == 90_000
    d = DurationEdit(7_200_000)
    assert d.unit.currentText() == "h" and d.value() == 7_200_000
    d.unit.setCurrentText("min")
    d.num.setValue(1.5)
    assert d.value() == 90_000


def test_hotkey_dialog_rejects_clashes(app):
    from macrotool.runtime.hub import HOTKEY_LABELS
    from macrotool.ui.widgets import HotkeysDialog

    dlg = HotkeysDialog({"play": "f9", "stop": "f9", "record": "f8"}, HOTKEY_LABELS)
    dlg.accept()
    assert dlg.result() == 0 and "share" in dlg.error.text()
    dlg.edits["stop"].setCombo("a")
    dlg.accept()
    assert dlg.result() == 0 and "alone" in dlg.error.text()
    dlg.edits["stop"].setCombo("ctrl+a")
    dlg.accept()
    assert dlg.result() == 1


def test_hub_restarts_dead_listener(win, app):
    from fakes import FakeListener

    hub = win.hub
    old = hub.listener
    old.alive = lambda: False
    hub._check()
    assert hub.listener is not old and isinstance(hub.listener, FakeListener)
    assert hub.listener.started and hub.restarts == 1
    win.tabs.setCurrentIndex(0)
    win._set_interval(50)
    hub._on_event(InputEvent("key", 0, key="f9", down=True))
    hub._on_event(InputEvent("key", 0, key="f9", down=False))
    assert win.trigger_runtime.armed
    hub._on_event(InputEvent("key", 0, key="f10", down=True))
    hub._on_event(InputEvent("key", 0, key="f10", down=False))
    assert not win.trigger_runtime.armed


# ---------------------------------------------------------------- library


def test_window_starts_with_one_library_entry(win):
    assert len(win.library.entries) == 1
    assert win.current_id == win.library.entries[0].id
    assert win.library_panel.current == win.current_id


def test_library_switch_keeps_steps(win, app):
    first = win.current_id
    win._change([Step("click", x=1, y=1)], "Add", [])
    win._save_session()

    entry = win.library.add_macro("Second")
    win.library_panel.refresh()
    win.library_panel.select(entry.id)
    pump(app, 0.05)
    assert win.current_id == entry.id
    assert win.steps_model.steps == []

    win.library_panel.select(first)
    pump(app, 0.05)
    assert win.current_id == first
    assert win.steps_model.steps == [Step("click", x=1, y=1)]


def test_library_rename_updates_title(win, app):
    win.library.rename_macro(win.current_id, "Fishing")
    win.library_panel.refresh()
    win._update_title()
    assert "Fishing" in win.windowTitle()


def test_library_delete_current_loads_another(win, app):
    first = win.current_id
    win._change([Step("wait", delay_ms=5)], "Add", [])
    win._save_session()
    second = win.library.add_macro("Keep")

    win.library.remove_macro(first)
    win.library_panel.refresh()
    win.library_panel.select(second.id)
    pump(app, 0.05)
    assert win.current_id == second.id
    assert win.steps_model.steps == []
    assert win.library.entries and all(e.id != first for e in win.library.entries)


def test_library_entry_disabled_shows_unchecked(win, app):
    from PySide6.QtCore import Qt

    win.library.set_enabled(win.current_id, False)
    win.library_panel.refresh()
    row = win.library_panel._row_for(win.current_id)
    assert row >= 0
    item = win.library_panel.table.item(row, 2)
    assert item is not None and item.checkState() == Qt.Unchecked


def test_trigger_panel_key_saves_and_library_shows_it(win, app):
    from PySide6.QtCore import Qt

    set_trigger(win, "ctrl+f1")
    trigger = win.library.entry(win.current_id).trigger
    assert trigger.combo == "ctrl+f1"
    assert trigger.button == ""
    assert win.trigger_runtime._combos

    row = win.library_panel._row_for(win.current_id)
    item = win.library_panel.table.item(row, 1)
    assert "Ctrl" in item.text() and "F1" in item.text()
    assert not (item.flags() & Qt.ItemIsEditable)


def test_trigger_panel_key_captures_a_press(win, app):
    win.trigger_panel.key_capture.click()
    assert win.trigger_panel.key.capture_mode
    key(win.trigger_panel.key, Qt.Key_F7)
    assert not win.trigger_panel.key_capture.isChecked()
    assert win.library.entry(win.current_id).trigger.combo == "f7"
    assert win.trigger_runtime._combos


def test_trigger_panel_key_captures_a_mouse_button(win, app):
    win.trigger_panel.key_capture.click()
    win.trigger_panel._on_mouse_captured("right")
    trigger = win.library.entry(win.current_id).trigger
    assert trigger.button == "right" and trigger.combo == ""
    assert win.trigger_panel.key.text() == "Mouse right"
    assert not win.trigger_runtime._combos
    assert win.trigger_runtime._button_targets


def test_trigger_panel_key_pauses_hotkeys(win, app):
    win.show()
    app.processEvents()
    cap = win.trigger_panel.key
    before = win.hub.typing
    cap.setFocus()
    app.processEvents()
    assert win.hub.typing == before + 1
    cap.clearFocus()
    app.processEvents()
    assert win.hub.typing == before


def test_library_trigger_cell_requests_the_trigger_page(win, app):
    seen = []
    win.library_panel.triggerRequested.connect(seen.append)
    row = win.library_panel._row_for(win.current_id)
    item = win.library_panel.table.item(row, 1)
    win.library_panel._on_double_clicked(item)
    assert seen == [win.current_id]


def test_library_table_clear_trigger_key(win, app):
    macro_id = win.current_id
    entry = win.library.entry(macro_id)
    entry.trigger.button = "left"
    win.library.save()
    win.library_panel.refresh()
    row = win.library_panel._row_for(macro_id)
    item = win.library_panel.table.item(row, 1)
    assert item.text() and item.text() != "Not set"

    win.library_panel._clear_trigger(macro_id)
    assert entry.trigger.combo == "" and entry.trigger.button == ""
    assert win.library_panel.table.item(row, 1).text() == "Not set"
    assert win.trigger_panel.key.combo() == "" and win.trigger_panel.key.mouseButton() == ""


def test_library_table_new_macro(win, app, monkeypatch):
    monkeypatch.setattr("macrotool.ui.panels.library.QInputDialog.getText", lambda *a, **k: ("Added", True))
    win.library_panel.new_macro()
    pump(app, 0.02)
    assert any(e.name == "Added" for e in win.library.entries)
    assert win.library.entry(win.current_id).name == "Added"


def test_library_table_remove_macro(win, app, monkeypatch):
    first = win.current_id
    second = win.library.add_macro("Keep")
    win.library_panel.refresh()
    win.library_panel.select(first)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    win.library_panel.delete_current()
    pump(app, 0.02)
    assert all(e.id != first for e in win.library.entries)
    assert win.current_id == second.id


def test_library_table_name_edit_renames(win, app):
    row = win.library_panel._row_for(win.current_id)
    item = win.library_panel.table.item(row, 0)
    item.setText("Fishing")
    pump(app, 0.02)
    assert win.library.entry(win.current_id).name == "Fishing"
    assert "Fishing" in win.windowTitle()


def test_library_table_checkbox_enables(win, app):
    from PySide6.QtCore import Qt

    row = win.library_panel._row_for(win.current_id)
    item = win.library_panel.table.item(row, 2)
    item.setCheckState(Qt.Unchecked)
    pump(app, 0.02)
    assert win.library.entry(win.current_id).enabled is False
    win.trigger_panel.mode.setCurrentIndex(win.trigger_panel.mode.findData("toggle"))
    set_trigger(win, "f13")
    assert not win.trigger_runtime._combos
    row = win.library_panel._row_for(win.current_id)
    item = win.library_panel.table.item(row, 2)
    item.setCheckState(Qt.Checked)
    pump(app, 0.02)
    assert win.library.entry(win.current_id).enabled is True
    assert win.trigger_runtime._combos


# ---------------------------------------------------------------- triggers


def test_trigger_panel_saves_trigger(win, app):
    set_trigger(win, "ctrl+f1")
    index = win.trigger_panel.mode.findData("hold")
    win.trigger_panel.mode.setCurrentIndex(index)
    win.trigger_panel.count.setValue(4)
    win.trigger_panel.timer.setText("09:00-17:00")
    win.trigger_panel.timer.editingFinished.emit()
    pump(app, 0.02)

    trigger = win.library.entry(win.current_id).trigger
    assert trigger.combo == "ctrl+f1"
    assert trigger.mode == "hold"
    assert trigger.count == 4
    assert trigger.timer == "09:00-17:00"
    assert win.trigger_runtime._combos


def test_trigger_from_hub_runs_and_stops(win, app):
    win._change([Step("wait", delay_ms=60_000)], "Add", [])
    win._save_session()
    set_trigger(win, "ctrl+f1")
    win.trigger_panel.mode.setCurrentIndex(win.trigger_panel.mode.findData("toggle"))
    pump(app, 0.02)
    win.trigger_runtime.set_armed(True)

    win.hub._on_event(InputEvent("key", 0, key="ctrl", down=True))
    win.hub._on_event(InputEvent("key", 0, key="f1", down=True))
    wait_until(app, lambda: win.trigger_runtime.is_running(win.current_id))
    assert win.state_label.text().startswith("Running")
    assert win.stop_btn.isEnabled()

    win.stop_all()
    wait_until(app, lambda: not win.trigger_runtime.is_running(win.current_id))
    win.hub._on_event(InputEvent("key", 0, key="f1", down=False))
    win.hub._on_event(InputEvent("key", 0, key="ctrl", down=False))


def test_recording_suppresses_triggers(win, app):
    win._change([Step("wait", delay_ms=60_000)], "Add", [])
    win._save_session()
    set_trigger(win, "f11")
    win.trigger_panel.mode.setCurrentIndex(win.trigger_panel.mode.findData("toggle"))
    pump(app, 0.02)
    win.trigger_runtime.set_armed(True)

    win.toggle_recording(from_button=False)
    assert win.hub.recording
    win.hub._on_event(InputEvent("key", 0, key="f11", down=True))
    pump(app, 0.05)
    assert not win.trigger_runtime.is_running(win.current_id)
    win.hub._on_event(InputEvent("key", 0, key="f11", down=False))
    win.hub._on_event(InputEvent("key", 0, key="f8", down=True))
    wait_until(app, lambda: not win.hub.recording)


def test_manual_play_blocked_while_triggered(win, app):
    win._change([Step("wait", delay_ms=60_000)], "Add", [])
    win._save_session()
    set_trigger(win, "f12")
    win.trigger_panel.mode.setCurrentIndex(win.trigger_panel.mode.findData("toggle"))
    pump(app, 0.02)
    win.trigger_runtime.set_armed(True)
    win.hub._on_event(InputEvent("key", 0, key="f12", down=True))
    wait_until(app, lambda: win.trigger_runtime.is_running(win.current_id))

    win.tabs.setCurrentIndex(2)
    win.start_playing(from_button=False)
    assert win.player is None
    assert "triggered macro" in win.statusBar().currentMessage()

    win.stop_all()
    wait_until(app, lambda: not win.trigger_runtime.is_running(win.current_id))


# ---------------------------------------------------------------- actions


def test_control_flow_step_dialogs(app):
    from macrotool.ui.widgets import StepDialog

    dlg = StepDialog(Step("loop", expr="3"))
    dlg.accept()
    assert dlg.result() == 1 and dlg.step.expr == "3"
    dlg.deleteLater()

    dlg = StepDialog(Step("set", var="n", expr="0"))
    dlg.expr.setText("n + 1")
    dlg.accept()
    assert dlg.result() == 1 and dlg.step.var == "n" and dlg.step.expr == "n + 1"
    dlg.deleteLater()

    dlg = StepDialog(Step("call", target=""), targets=["Sub"])
    dlg.target.setCurrentText("Sub")
    dlg.accept()
    assert dlg.result() == 1 and dlg.step.target == "Sub"
    dlg.deleteLater()


def test_variables_panel_updates(win, app):
    win.tabs.setCurrentIndex(2)
    win._change([Step("set", var="count", expr="6 * 2")], "Add", [])
    win.start_playing(from_button=False)
    wait_until(app, lambda: not win.playing)
    pump(app, 0.05)
    assert win.var_table.rowCount() == 1
    assert win.var_table.item(0, 0).text() == "count"
    assert win.var_table.item(0, 1).text() == "12"
    assert not win.var_dock.isHidden()


def test_call_resolves_library_macro(win, app):
    win.tabs.setCurrentIndex(2)
    win.library.add_macro("Sub", macro=model.Macro(steps=[Step("click", delay_ms=1)]))
    win.library_panel.refresh()
    win._change([Step("call", target="Sub"), Step("call", target="Sub")], "Add", [])
    win.start_playing(from_button=False)
    wait_until(app, lambda: not win.playing)
    assert len([e for e in win.backend.entries("button") if e[2]]) == 2


def test_progress_highlights_original_row(win, app):
    win.tabs.setCurrentIndex(2)
    win._change([Step("loop", expr="2"), Step("click", delay_ms=20), Step("end_loop")], "Add", [])
    seen = []
    win.progress_signal.connect(lambda p: seen.append(p.row))
    win.start_playing(from_button=False)
    wait_until(app, lambda: not win.playing)
    assert seen and set(seen) == {1}


def test_unbalanced_blocks_refused_at_play(win, app, monkeypatch):
    win.tabs.setCurrentIndex(2)
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    win._change([Step("loop", expr="2"), Step("click")], "Add", [])
    win.start_playing(from_button=False)
    assert win.player is None
    assert shown and "never closed" in shown[0]


# ---------------------------------------------------------------- clickers


def test_clicker_profile_loads_and_syncs(win, app):
    win.tabs.setCurrentIndex(0)
    profile = win._current_clicker()
    assert profile is not None

    win._set_interval(250)
    win.ac_clicks.setCurrentIndex(1)
    win.ac_hold.setValue(40)
    pump(app, 0.02)
    assert profile.interval_ms == 250
    assert profile.clicks == 2
    assert profile.hold_ms == 40

    second = win.library.add_clicker("Second")
    win._refresh_clickers()
    win._select_clicker(second.id)
    pump(app, 0.02)
    assert win._current_clicker().id == second.id
    assert win._interval() == second.interval_ms


def test_clicker_trigger_from_hub(win, app):
    win.tabs.setCurrentIndex(0)
    profile = win._current_clicker()
    win._set_interval(5)
    win.ac_key.setCombo("f13")
    win.ac_mode.setCurrentIndex(win.ac_mode.findData("toggle"))
    pump(app, 0.02)
    assert profile.trigger.combo == "f13"
    win.trigger_runtime.set_armed(True)

    win.hub._on_event(InputEvent("key", 0, key="f13", down=True))
    wait_until(app, lambda: win.trigger_runtime.is_running("clicker:" + profile.id))
    assert win.state_label.text().startswith("Running Clicker")
    win.stop_all()
    wait_until(app, lambda: not win.trigger_runtime.is_running("clicker:" + profile.id))
    win.hub._on_event(InputEvent("key", 0, key="f13", down=False))


def test_clicker_rate_includes_hold_and_clicks(win, app):
    win.tabs.setCurrentIndex(0)
    win._set_interval(100)
    win.ac_hold.setValue(200)
    pump(app, 0.02)
    assert "3.3" in win.ac_rate.text() and "300 ms" in win.ac_rate.text()

    win.ac_clicks.setCurrentIndex(1)
    pump(app, 0.02)
    assert "1.9" in win.ac_rate.text() and "540 ms" in win.ac_rate.text()


def test_hold_duration_is_a_number_and_respects_its_maximum(win):
    win.tabs.setCurrentIndex(0)
    assert win.ac_hold.num.text() == "0"
    assert win.ac_hold.num.specialValueText() == ""
    win.ac_hold.setValue(700_000)
    assert win.ac_hold.value() == 600_000


def test_clicker_dependent_controls_follow_their_radios(win):
    win.tabs.setCurrentIndex(0)
    assert not win.ac_times.isEnabled()
    win.ac_times_rb.setChecked(True)
    assert win.ac_times.isEnabled()
    win.ac_forever.setChecked(True)
    assert not win.ac_times.isEnabled()

    assert not win.ac_point.pick_btn.isEnabled()
    win.ac_point.fixed.setChecked(True)
    assert win.ac_point.pick_btn.isEnabled()
    win.ac_point.at_pointer.setChecked(True)
    assert not win.ac_point.pick_btn.isEnabled()


def test_macro_count_follows_its_radio(win):
    assert win.m_times.isEnabled()
    win.m_forever.setChecked(True)
    assert not win.m_times.isEnabled()
    win.m_times_rb.setChecked(True)
    assert win.m_times.isEnabled()


def test_jitter_hint_follows_the_value(win):
    win.tabs.setCurrentIndex(0)
    assert "Fixed rhythm" in win.ac_jitter_hint.text()
    win.ac_jitter.setValue(15)
    assert "±15 ms" in win.ac_jitter_hint.text()


def test_trigger_key_empty_state_and_clear(win):
    win.tabs.setCurrentIndex(0)
    win.ac_key.setCombo("ctrl+shift+f13")
    assert win.ac_mode.isEnabled()
    assert "press once" in win.ac_key_hint.text()

    win.ac_mode.setCurrentIndex(win.ac_mode.findData("hold"))
    assert "runs while" in win.ac_key_hint.text()

    win.ac_key_clear.click()
    assert win.ac_key.combo() == ""
    assert not win.ac_mode.isEnabled()
    assert "No trigger key set" in win.ac_key_hint.text()


def test_trigger_key_accepts_typed_names(win, app):
    win.tabs.setCurrentIndex(0)
    key = win.ac_key
    assert not key.isReadOnly()
    key.setFocus()
    QTest.keyClicks(key, "ctrl+shift+s")
    QTest.keyClick(key, Qt.Key_Return)
    app.processEvents()
    assert key.combo() == "ctrl+shift+s"
    assert key.text() == "Ctrl+Shift+S"
    assert win.ac_mode.isEnabled()


def test_trigger_key_capture_button_records_a_press(win, app):
    win.tabs.setCurrentIndex(0)
    key = win.ac_key
    win.ac_key_capture.click()
    app.processEvents()
    assert key.capture_mode and key.isReadOnly() and win.ac_key_capture.isChecked()
    QTest.keyClick(key, Qt.Key_F13)
    app.processEvents()
    assert key.combo() == "f13"
    assert not win.ac_key_capture.isChecked()
    assert not key.isReadOnly()


def test_trigger_key_editing_pauses_triggers_but_not_hotkeys(win, app):
    win._change([Step("wait", delay_ms=60_000)], "Add", [])
    win._save_session()
    set_trigger(win, "f11")
    win.trigger_panel.mode.setCurrentIndex(win.trigger_panel.mode.findData("toggle"))
    win.tabs.setCurrentIndex(0)
    win.show()
    app.processEvents()
    before = (win.hub.typing, win.hub.suspended)
    win.ac_key.setFocus()
    app.processEvents()
    assert win.hub.typing == before[0] + 1

    # A trigger key must not fire while the user types in the key field...
    win.trigger_runtime.set_armed(True)
    win.hub._on_event(InputEvent("key", 0, key="f11", down=True))
    pump(app, 0.05)
    assert not win.trigger_runtime.is_running(win.current_id)
    win.hub._on_event(InputEvent("key", 0, key="f11", down=False))

    # ...but F9/F10 still work, so arming never silently fails.
    win.hub._on_event(InputEvent("key", 0, key="f10", down=True))
    win.hub._on_event(InputEvent("key", 0, key="f10", down=False))
    assert not win.trigger_runtime.armed

    win.ac_key.clearFocus()
    app.processEvents()
    assert win.hub.typing == before[0]


def test_capturing_a_key_suspends_hotkeys(win, app):
    win.tabs.setCurrentIndex(0)
    win.show()
    app.processEvents()
    win.ac_key_capture.setChecked(True)
    app.processEvents()
    assert win.ac_key.capture_mode
    assert win.hub.suspended == 1

    win.hub._on_event(InputEvent("key", 0, key="f9", down=True))
    win.hub._on_event(InputEvent("key", 0, key="f9", down=False))
    assert not win.trigger_runtime.armed

    win.ac_key_capture.setChecked(False)
    app.processEvents()
    assert win.hub.suspended == 0


def test_trigger_key_captures_a_mouse_button(win, app):
    win.tabs.setCurrentIndex(0)
    win.show()
    app.processEvents()
    key = win.ac_key
    win.ac_key_capture.click()
    app.processEvents()
    QTest.mouseClick(key, Qt.LeftButton)
    app.processEvents()
    assert key.mouseButton() == "left"
    assert key.combo() == ""
    assert key.text() == "Mouse left"
    assert win.ac_mode.isEnabled()
    profile = win._current_clicker()
    assert profile.trigger.button == "left"
    assert profile.trigger.combo == ""


def test_mouse_trigger_from_hub(win, app):
    win.tabs.setCurrentIndex(0)
    win.ac_key.setMouseButton("left", "Mouse left")
    win.ac_key.clearFocus()
    profile = win._current_clicker()
    profile.trigger.mode = "toggle"
    win.library.save_clicker(profile)
    win.trigger_runtime.reload()
    win.trigger_runtime.set_armed(True)
    key = "clicker:" + profile.id

    win.hub._on_event(InputEvent("button", 0, button="left", down=True))
    win.hub._on_event(InputEvent("button", 0, button="left", down=False))
    wait_until(app, lambda: win.trigger_runtime.is_running(key))
    win.hub._on_event(InputEvent("button", 0, button="left", down=True))
    wait_until(app, lambda: not win.trigger_runtime.is_running(key))
    win.hub._on_event(InputEvent("button", 0, button="left", down=False))


def test_variables_dock_hidden_when_empty(win, app):
    win.show()
    app.processEvents()
    win._show_variables({})
    assert win.var_dock.isHidden()
    win._show_variables({"n": 1})
    assert not win.var_dock.isHidden()


def test_clicker_form_scrolls_when_window_is_short(win, app):
    win.tabs.setCurrentIndex(0)
    win.resize(900, 560)
    win.show()
    app.processEvents()
    scroll = win.findChild(QScrollArea, "clickerScroll")
    assert scroll is not None and scroll.widgetResizable()
    assert scroll.verticalScrollBar().maximum() > 0


def test_cannot_delete_the_last_clicker(win):
    assert len(win.library.clickers) == 1
    assert not win.clicker_del_btn.isEnabled()
    win.library.add_clicker("Second")
    win._refresh_clickers()
    assert win.clicker_del_btn.isEnabled()


def test_clicker_rename_updates_list_and_title(win, monkeypatch):
    monkeypatch.setattr("macrotool.ui.window.QInputDialog.getText", lambda *a, **k: ("Renamed", True))
    win._rename_clicker()
    assert win._current_clicker().name == "Renamed"
    assert win.clicker_list.currentItem().text() == "Renamed"
    assert "Renamed" in win.clicker_title.text()


def test_autosave_clears_the_dirty_marker(win):
    win._change([Step("wait", delay_ms=5)], "Add", [])
    assert win.dirty
    win._save_session()
    assert not win.dirty
    assert not win.windowTitle().startswith("*")


def test_confirm_discard_is_available(win):
    assert win._confirm_discard() is True
