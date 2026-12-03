"""The macro library panel: one flat table of macros.

Columns are the macro name, its trigger key (the same :class:`KeyCapture`
field used elsewhere) and whether the macro is enabled. The trigger key is
edited in place; double-clicking a name renames that macro.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core import keys
from ...core.library import Library, LibraryError
from ...core.trigger import MOUSE_LABELS
from ...i18n import tr, tr_error

ROLE_ID = Qt.UserRole
COL_NAME = 0
COL_TRIGGER = 1
COL_ENABLED = 2


class LibraryPanel(QWidget):
    """A flat table of macros with inline trigger keys and enable switches.

    Emits `selected` with a macro id when the user picks one, and `changed`
    after any edit that the window should persist.
    """

    selected = Signal(str)
    changed = Signal()
    triggerRequested = Signal(str)

    def __init__(self, library: Library, parent=None):
        super().__init__(parent)
        self.library = library
        self._current = ""
        self._refreshing = False
        self.setMinimumWidth(330)
        self.setMaximumWidth(470)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self.title_label = QLabel(tr("Macros"))
        self.title_label.setProperty("class", "section")
        lay.addWidget(self.title_label)

        self.table = QTableWidget(0, 3)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.setAccessibleName(tr("Macro library"))
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_NAME, QHeaderView.Stretch)
        header.setSectionResizeMode(COL_TRIGGER, QHeaderView.Fixed)
        header.resizeSection(COL_TRIGGER, 175)
        header.setSectionResizeMode(COL_ENABLED, QHeaderView.ResizeToContents)
        header.setHighlightSections(False)
        self.table.itemSelectionChanged.connect(self._on_selection)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.itemDoubleClicked.connect(self._on_double_clicked)
        self.table.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.new_btn = QPushButton(tr("New"))
        self.new_btn.setToolTip(tr("Add a macro"))
        self.new_btn.clicked.connect(self.new_macro)
        self.del_btn = QPushButton(tr("Remove"))
        self.del_btn.setToolTip(tr("Remove the selected macro"))
        self.del_btn.clicked.connect(self.delete_current)
        row.addWidget(self.new_btn)
        row.addWidget(self.del_btn)
        lay.addLayout(row)

        self.refresh()

    # ------------------------------------------------------------ state
    @property
    def current(self) -> str:
        return self._current

    def select(self, macro_id: str):
        if macro_id == self._current:
            self._sync_selection()
            return
        self._current = macro_id
        self._sync_selection()
        if macro_id:
            self.selected.emit(macro_id)

    def _sync_selection(self):
        row = self._row_for(self._current)
        self._refreshing = True
        try:
            if row < 0:
                self.table.clearSelection()
            else:
                self.table.selectRow(row)
                self.table.scrollToItem(self.table.item(row, COL_NAME))
        finally:
            self._refreshing = False

    def _row_for(self, macro_id: str) -> int:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, COL_NAME)
            if item is not None and item.data(ROLE_ID) == macro_id:
                return row
        return -1

    def _row_id(self, row: int) -> str:
        item = self.table.item(row, COL_NAME) if row >= 0 else None
        return item.data(ROLE_ID) if item is not None else ""

    def _entry_at(self, row: int):
        macro_id = self._row_id(row)
        return self.library.entry(macro_id) if macro_id else None

    # ------------------------------------------------------------ rendering
    def retranslate(self):
        self.title_label.setText(tr("Macros"))
        self.new_btn.setText(tr("New"))
        self.new_btn.setToolTip(tr("Add a macro"))
        self.del_btn.setText(tr("Remove"))
        self.del_btn.setToolTip(tr("Remove the selected macro"))
        self.table.setAccessibleName(tr("Macro library"))
        self.table.setHorizontalHeaderLabels([tr("Name"), tr("Trigger key"), tr("Enabled")])
        self.refresh()

    def refresh(self):
        self._refreshing = True
        try:
            self.table.setRowCount(0)
            self.table.setHorizontalHeaderLabels([tr("Name"), tr("Trigger key"), tr("Enabled")])
            self.table.setRowCount(len(self.library.entries))
            for row, entry in enumerate(self.library.entries):
                name = QTableWidgetItem(entry.name)
                name.setData(ROLE_ID, entry.id)
                name.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
                self.table.setItem(row, COL_NAME, name)

                trigger = QTableWidgetItem(self._trigger_text(entry))
                trigger.setData(ROLE_ID, entry.id)
                trigger.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                self.table.setItem(row, COL_TRIGGER, trigger)

                enabled = QTableWidgetItem()
                enabled.setData(ROLE_ID, entry.id)
                enabled.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                enabled.setCheckState(Qt.Checked if entry.enabled else Qt.Unchecked)
                enabled.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, COL_ENABLED, enabled)

                self._style_row(row, entry)
        finally:
            self._refreshing = False
        self._sync_selection()

    def _trigger_text(self, entry) -> str:
        if entry.trigger.button:
            return tr(MOUSE_LABELS[entry.trigger.button])
        if entry.trigger.combo:
            return keys.format_combo(entry.trigger.combo)
        return tr("Not set")

    def _style_row(self, row: int, entry):
        name = self.table.item(row, COL_NAME)
        trigger = self.table.item(row, COL_TRIGGER)
        if name is None:
            return
        previous = self._refreshing
        self._refreshing = True
        try:
            color = self.palette().placeholderText() if not entry.enabled else self.palette().text()
            name.setForeground(color)
            if trigger is not None:
                trigger.setForeground(
                    self.palette().text() if entry.trigger.active else self.palette().placeholderText()
                )
                trigger.setToolTip(tr("Double-click to set the trigger key"))
            if entry.trigger.active:
                detail = tr(MOUSE_LABELS[entry.trigger.button]) if entry.trigger.button else entry.trigger.combo
                name.setToolTip(tr("Trigger: {combo}", combo=detail))
            else:
                name.setToolTip("")
        finally:
            self._refreshing = previous

    # ------------------------------------------------------------ selection
    def _on_selection(self):
        if self._refreshing:
            return
        macro_id = self._row_id(self.table.currentRow())
        if macro_id and macro_id != self._current:
            self._current = macro_id
            self.selected.emit(macro_id)

    def _on_double_clicked(self, item: QTableWidgetItem):
        if item.column() != COL_TRIGGER:
            return
        macro_id = self._row_id(item.row())
        if macro_id:
            self.triggerRequested.emit(macro_id)

    # ------------------------------------------------------------ edits
    def _on_item_changed(self, item: QTableWidgetItem):
        if self._refreshing:
            return
        macro_id = self._row_id(item.row())
        if not macro_id:
            return
        entry = self.library.entry(macro_id)
        if entry is None:
            return
        if item.column() == COL_NAME:
            self.library.rename_macro(macro_id, item.text().strip())
            entry = self.library.entry(macro_id)
            if entry is None:
                return
            self._refreshing = True
            try:
                item.setText(entry.name)
            finally:
                self._refreshing = False
            self.changed.emit()
        elif item.column() == COL_ENABLED:
            enabled = item.checkState() == Qt.Checked
            if enabled != entry.enabled:
                self.library.set_enabled(macro_id, enabled)
                entry.enabled = enabled
                self._style_row(item.row(), entry)
                self.changed.emit()

    def _set_enabled(self, macro_id: str, enabled: bool):
        entry = self.library.entry(macro_id)
        if entry is None or entry.enabled == enabled:
            return
        self.library.set_enabled(macro_id, enabled)
        row = self._row_for(macro_id)
        if row < 0:
            return
        self._refreshing = True
        try:
            item = self.table.item(row, COL_ENABLED)
            if item is not None:
                item.setCheckState(Qt.Checked if enabled else Qt.Unchecked)
        finally:
            self._refreshing = False
        self._style_row(row, entry)
        self.changed.emit()

    def _clear_trigger(self, macro_id: str):
        entry = self.library.entry(macro_id)
        if entry is None:
            return
        entry.trigger.combo = ""
        entry.trigger.button = ""
        self.library.save()
        row = self._row_for(macro_id)
        if row >= 0:
            self._refreshing = True
            try:
                item = self.table.item(row, COL_TRIGGER)
                if item is not None:
                    item.setText(self._trigger_text(entry))
            finally:
                self._refreshing = False
            self._style_row(row, entry)
        self.changed.emit()

    def new_macro(self):
        name, ok = QInputDialog.getText(self, tr("New macro"), tr("Name:"), text=tr("Macro"))
        if not ok:
            return
        try:
            entry = self.library.add_macro(name)
        except LibraryError as e:
            QMessageBox.warning(self, tr("New macro"), tr_error(str(e)))
            return
        self.refresh()
        self.changed.emit()
        self.select(entry.id)

    def rename_current(self):
        row = self.table.currentRow()
        if row < 0:
            return
        item = self.table.item(row, COL_NAME)
        if item is not None:
            self.table.editItem(item)

    def duplicate_current(self):
        macro_id = self._row_id(self.table.currentRow())
        if not macro_id:
            return
        try:
            copy = self.library.duplicate_macro(macro_id)
        except LibraryError as e:
            QMessageBox.warning(self, tr("Duplicate"), tr_error(str(e)))
            return
        self.refresh()
        self.changed.emit()
        self.select(copy.id)

    def delete_current(self):
        row = self.table.currentRow()
        entry = self._entry_at(row)
        if entry is None:
            return
        if QMessageBox.question(self, tr("Remove macro"), tr("Remove {name}?", name=entry.name)) != QMessageBox.Yes:
            return
        self.library.remove_macro(entry.id)
        if self._current == entry.id:
            self._current = ""
        self.refresh()
        self.changed.emit()
        if self.library.entries:
            self.select(self.library.entries[min(max(row, 0), len(self.library.entries) - 1)].id)

    def _menu(self, pos):
        item = self.table.itemAt(pos)
        row = item.row() if item is not None else -1
        if row >= 0:
            self.table.selectRow(row)
        entry = self._entry_at(row)
        menu = QMenu(self)
        menu.addAction(tr("New macro…"), self.new_macro)
        if entry is not None:
            menu.addSeparator()
            menu.addAction(tr("Rename…"), self.rename_current)
            menu.addAction(tr("Duplicate"), self.duplicate_current)
            menu.addAction(tr("Remove…"), self.delete_current)
            menu.addSeparator()
            menu.addAction(tr("Set trigger key…"), lambda mid=entry.id: self.triggerRequested.emit(mid))
            enabled = menu.addAction(tr("Enabled"))
            enabled.setCheckable(True)
            enabled.setChecked(entry.enabled)
            enabled.toggled.connect(lambda on, mid=entry.id: self._set_enabled(mid, on))
            if entry.trigger.active:
                menu.addAction(tr("Clear trigger key"), lambda mid=entry.id: self._clear_trigger(mid))
        menu.exec(self.table.viewport().mapToGlobal(pos))
