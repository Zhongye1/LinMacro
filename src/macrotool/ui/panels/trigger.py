"""The trigger tab: the key, mode and timing that start the selected macro."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QToolButton,
    QWidget,
)

from ...core.trigger import MODE_LABELS, MODES, MOUSE_LABELS, Trigger, TriggerError
from ...i18n import tr, tr_error
from ..widgets import KeyCapture


class TriggerPanel(QWidget):
    """Edits `entry.trigger` in place.

    Every change is validated and saved immediately; `changed` tells the window
    to rebuild the trigger table of the runtime.
    """

    changed = Signal()
    keyChanged = Signal()
    captureEditing = Signal(bool)

    def __init__(self, library, parent=None):
        super().__init__(parent)
        self.library = library
        self.entry = None
        self._loading = False
        self.setObjectName("triggerPanel")
        self.setAttribute(Qt.WA_StyledBackground, True)

        form = QFormLayout(self)
        form.setContentsMargins(20, 18, 20, 18)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)

        self.title_label = QLabel(tr("Select a macro on the left"))
        self.title_label.setProperty("class", "section")
        self.title_label.setWordWrap(True)
        form.addRow(self.title_label)

        self.key = KeyCapture("", editable=True)
        self.key.setIdlePlaceholder(tr("Type a key or shortcut"))
        self.key.setToolTip(tr("Type a key name, or click Capture and press a key or mouse button"))
        self.key_label = QLabel(tr("Key or shortcut:"))
        key_row = QWidget()
        key_lay = QHBoxLayout(key_row)
        key_lay.setContentsMargins(0, 0, 0, 0)
        key_lay.setSpacing(6)
        key_lay.addWidget(self.key, 1)
        self.key_capture = QToolButton()
        self.key_capture.setText(tr("Capture"))
        self.key_capture.setToolTip(tr("Capture the next key or mouse press"))
        self.key_capture.setCheckable(True)
        self.key_capture.toggled.connect(self.key.setCaptureMode)
        self.key.captured.connect(lambda: self.key_capture.setChecked(False))
        self.key.captured.connect(self.key.clearFocus)
        self.key_clear = QPushButton(tr("Clear"))
        self.key_clear.clicked.connect(self._clear_key)
        key_lay.addWidget(self.key_capture)
        key_lay.addWidget(self.key_clear)
        form.addRow(self.key_label, key_row)

        self.mode = QComboBox()
        for mode in MODES:
            self.mode.addItem(tr(MODE_LABELS[mode]), mode)
        self.mode_label = QLabel(tr("When:"))
        form.addRow(self.mode_label, self.mode)

        self.count = QSpinBox()
        self.count.setRange(0, 9999)
        self.count.setSpecialValueText(tr("Until stopped"))
        self.count.setSuffix(" " + tr("pass"))
        self.count.valueChanged.connect(self._update_count_suffix)
        self.count_label = QLabel(tr("Run:"))
        form.addRow(self.count_label, self.count)

        self.mode_hint = QLabel()
        self.mode_hint.setWordWrap(True)
        self.mode_hint.setProperty("class", "hint")
        form.addRow(self.mode_hint)

        self.force = QCheckBox(tr("Stop immediately instead of finishing the current pass"))
        form.addRow(self.force)

        self.timer = QLineEdit()
        self.timer.setPlaceholderText(tr("09:00-17:00  (empty runs any time)"))
        self.timer_label = QLabel(tr("Time window:"))
        form.addRow(self.timer_label, self.timer)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setProperty("class", "hint")
        form.addRow(self.status)

        self.note = QLabel(
            tr(
                "Press and Release change what the key does. Toggle starts on each press. "
                "Hold runs while the key is down. A count of 0 keeps running until stopped."
            )
        )
        self.note.setWordWrap(True)
        self.note.setProperty("class", "hint")
        form.addRow(self.note)

        self.key.changed.connect(lambda _: self._apply())
        self.key.editing.connect(self.captureEditing)
        self.key.mouseCaptured.connect(self._on_mouse_captured)
        self.mode.currentIndexChanged.connect(self._apply)
        self.count.valueChanged.connect(self._apply)
        self.force.toggled.connect(self._apply)
        self.timer.editingFinished.connect(self._apply)

    def _on_mouse_captured(self, button: str):
        self.key.setMouseButton(button, tr(MOUSE_LABELS[button]))

    def _update_count_suffix(self, value: int):
        self.count.setSuffix(" " + tr("pass" if value == 1 else "passes"))

    def retranslate(self):
        self.key_label.setText(tr("Key or shortcut:"))
        self.key.setIdlePlaceholder(tr("Type a key or shortcut"))
        self.key.setToolTip(tr("Type a key name, or click Capture and press a key or mouse button"))
        self.key_capture.setText(tr("Capture"))
        self.key_capture.setToolTip(tr("Capture the next key or mouse press"))
        self.key_clear.setText(tr("Clear"))
        self.key.setPlaceholderText(tr("Click here, then press a key"))
        for index, mode in enumerate(MODES):
            self.mode.setItemText(index, tr(MODE_LABELS[mode]))
        self.mode_label.setText(tr("When:"))
        self.count_label.setText(tr("Run:"))
        self.count.setSpecialValueText(tr("Until stopped"))
        self._update_count_suffix(self.count.value())
        self.force.setText(tr("Stop immediately instead of finishing the current pass"))
        self.timer_label.setText(tr("Time window:"))
        self.timer.setPlaceholderText(tr("09:00-17:00  (empty runs any time)"))
        self.note.setText(
            tr(
                "Press and Release change what the key does. Toggle starts on each press. "
                "Hold runs while the key is down. A count of 0 keeps running until stopped."
            )
        )
        if self.entry is None:
            self.title_label.setText(tr("Select a macro on the left"))
        else:
            self.title_label.setText(tr("Trigger for {name}", name=self.entry.name))
        self._update_mode_hint()

    def set_entry(self, entry):
        self.entry = entry
        self._loading = True
        try:
            trigger = entry.trigger if entry is not None else Trigger()
            if trigger.button:
                self.key.setMouseButton(trigger.button, tr(MOUSE_LABELS[trigger.button]))
            else:
                self.key.setCombo(trigger.combo)
            index = self.mode.findData(trigger.mode)
            self.mode.setCurrentIndex(max(0, index))
            self.count.setValue(trigger.count)
            self.force.setChecked(trigger.force_stop)
            self.timer.setText(trigger.timer)
            self.status.setText("")
            if entry is None:
                self.title_label.setText(tr("Select a macro on the left"))
            else:
                self.title_label.setText(tr("Trigger for {name}", name=entry.name))
        finally:
            self._loading = False
        self.key_capture.setChecked(False)
        self._sync_enabled()

    def _update_mode_hint(self):
        if self.mode.currentData() in ("press", "release"):
            self.mode_hint.setText(tr("The run count applies to each trigger press."))
        else:
            self.mode_hint.setText(tr("Toggle and Hold follow the key gesture, so the run count does not apply."))

    def _sync_enabled(self):
        mode = self.mode.currentData()
        self.count.setEnabled(mode in ("press", "release"))
        self._update_mode_hint()
        self.setEnabled(self.entry is not None)

    def _clear_key(self):
        self.key.setCombo("")

    def _apply(self):
        if self._loading or self.entry is None:
            return
        combo = self.key.combo()
        button = "" if combo else self.key.mouseButton()
        trigger = Trigger(
            combo=combo,
            button=button,
            mode=self.mode.currentData() or "toggle",
            count=self.count.value(),
            force_stop=self.force.isChecked(),
            timer=self.timer.text().strip(),
        )
        try:
            trigger.validate()
        except TriggerError as e:
            self.status.setText(tr_error(str(e)))
            return
        self.status.setText("")
        old_key = (self.entry.trigger.combo, self.entry.trigger.button)
        self.entry.trigger = trigger
        self.library.save()
        self._sync_enabled()
        if (trigger.combo, trigger.button) != old_key:
            self.keyChanged.emit()
        self.changed.emit()
