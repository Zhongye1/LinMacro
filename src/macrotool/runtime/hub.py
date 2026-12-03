"""One global input listener shared by hotkeys and recording."""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from ..backends import Backend, BackendError, InputEvent
from ..core import keys
from ..core.model import Step
from ..core.recorder import Recorder

DEFAULT_HOTKEYS = {"play": "f9", "stop": "f10", "record": "f8"}
HOTKEY_LABELS = {
    "play": "Enable triggers",
    "stop": "Disable triggers and stop",
    "record": "Start / stop recording",
}


class InputHub(QObject):
    hotkey = Signal(str)
    triggerKey = Signal(str, bool)  # every key event, for per-macro triggers
    triggerButton = Signal(str, bool, str)  # button, down, source device

    def __init__(self, backend: Backend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.matcher = keys.ComboMatcher()
        self.listener = None
        self.error: str | None = None
        self.suspended = 0  # input is captured by a dialog or a key recorder
        self.typing = 0  # a trigger-key field has focus: triggers pause
        self._recorder: Recorder | None = None
        self._rec_lock = threading.Lock()
        self.hotkeys: dict[str, str] = dict(DEFAULT_HOTKEYS)
        self.restarts = 0
        self._watchdog = QTimer(self)
        self._watchdog.setInterval(5000)
        self._watchdog.timeout.connect(self._check)

    def start(self) -> bool:
        try:
            self.listener = self.backend.listener(self._on_event)
            self.listener.start()
            self.error = self.listener.error
        except BackendError as e:
            self.listener = None
            self.error = str(e)
        if self.listener is not None:
            self._watchdog.start()
        return self.listener is not None

    def _check(self):
        """Restart the listener if its thread died (X server hiccup, device error)."""
        if self.listener is None or self.listener.alive():
            return
        moves = self._recorder is not None and self._recorder.record_moves
        try:
            self.listener.stop()
        except Exception:
            pass
        try:
            self.listener = self.backend.listener(self._on_event)
            self.listener.start()
            if moves:
                self.listener.want_moves(True)
            self.restarts += 1
            self.matcher.reset()
        except BackendError as e:
            self.listener = None
            self.error = str(e)
            self._watchdog.stop()

    def stop(self):
        self._watchdog.stop()
        if self.listener is not None:
            self.listener.stop()
            self.listener = None

    @property
    def active(self) -> bool:
        return self.listener is not None

    def set_hotkeys(self, mapping: dict[str, str]):
        self.hotkeys = dict(mapping)
        combos = {}
        for action, combo in mapping.items():
            if combo:
                combos[keys.parse_combo(combo)] = action
        self.matcher.set_combos(combos)
        self.matcher.reset()

    def _on_event(self, ev: InputEvent):
        if ev.kind == "key":
            # Triggers and recording are mutually exclusive, like Quickinput:
            # while recording, keys go to the recorder only. Dialogs suspend
            # everything; a focused trigger-key field only pauses the triggers
            # (F9 must still be able to arm them).
            if not self.suspended and not self.typing and not self.recording:
                self.triggerKey.emit(ev.key, ev.down)
            if ev.down:
                action = self.matcher.press(ev.key)
                if action and not self.suspended:
                    self.hotkey.emit(action)
            else:
                self.matcher.release(ev.key)
        elif ev.kind == "button":
            if not self.suspended and not self.typing and not self.recording:
                self.triggerButton.emit(ev.button, ev.down, ev.device)
        with self._rec_lock:
            rec = self._recorder
        if rec is not None:
            rec.add(ev)

    # recording
    @property
    def recording(self) -> bool:
        return self._recorder is not None

    def arm_forwarding(self, swallowed_buttons: set[str]) -> int:
        """Grab relative pointers and swallow these buttons while armed."""
        if self.listener is None:
            return 0
        try:
            return int(self.listener.arm_forwarding(swallowed_buttons))
        except Exception:
            return 0

    def disarm_forwarding(self):
        if self.listener is None:
            return
        try:
            self.listener.disarm_forwarding()
        except Exception:
            pass

    def start_recording(self, record_moves: bool):
        combos = [keys.parse_combo(c) for c in self.hotkeys.values() if c]
        rec = Recorder(record_moves=record_moves, ignore_combos=combos)
        with self._rec_lock:
            self._recorder = rec
        if record_moves and self.listener is not None:
            self.listener.want_moves(True)

    def stop_recording(self, from_button: bool) -> tuple[list[Step], bool]:
        with self._rec_lock:
            rec, self._recorder = self._recorder, None
        if self.listener is not None:
            self.listener.want_moves(False)
        if rec is None:
            return [], False
        return rec.finish(time.monotonic(), drop_trailing_click=from_button), rec.full
