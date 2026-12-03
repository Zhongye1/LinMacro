"""Load Qt's own translations so standard buttons follow the UI language."""

from __future__ import annotations

from PySide6.QtCore import QLibraryInfo, QTranslator
from PySide6.QtWidgets import QApplication

from ..i18n import current_language

_translator: QTranslator | None = None


def install(app: QApplication):
    """Match Qt's built-in strings (Yes/No, OK/Cancel, …) to the UI language."""
    global _translator
    if _translator is not None:
        app.removeTranslator(_translator)
        _translator = None
    if current_language() != "zh":
        return
    translator = QTranslator(app)
    if translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(translator)
        _translator = translator
