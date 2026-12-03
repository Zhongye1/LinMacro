"""Desktop app entry point."""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

from PySide6.QtCore import QLockFile, QSettings, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from .. import __version__
from ..backends import BackendError, create, session_type
from ..i18n import apply_settings_language, tr
from .qt_language import install as install_qt_language
from .theme import apply_theme, normalize_mode

ICON = Path(__file__).with_name("icon.png")
DESKTOP_ID = "io.github.linmacro.LinMacro"
SOCKET = "linmacro-" + (os.environ.get("USER") or os.environ.get("USERNAME") or "user")


def _notify_running(path: str | None) -> bool:
    sock = QLocalSocket()
    sock.connectToServer(SOCKET)
    if not sock.waitForConnected(500):
        return False
    sock.write(("open " + path if path else "show").encode())
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def setup_backend(app):
    pointer = None
    note = ""
    if session_type() == "wayland" and os.environ.get("MACRO_TOOL_BACKEND", "uinput") != "pynput":
        from ..backends.wayland_pointer import detect

        pointer = detect()
        note = tr("Pointer: {source}", source=pointer.name) if pointer else tr("No pointer position on this desktop")
    backend = create(pointer_source=pointer)
    if backend.name == "uinput":
        from ..core import coords

        def sync():
            b = coords.desktop_bounds()
            backend.set_bounds(b.x(), b.y(), b.width(), b.height())

        sync()
        for s in app.screens():
            s.geometryChanged.connect(lambda *_: sync())
        app.screenAdded.connect(lambda s: (s.geometryChanged.connect(lambda *_: sync()), sync()))
        app.screenRemoved.connect(lambda *_: QTimer.singleShot(0, sync))
    return backend, note


def _trace(message: str):
    """Startup milestones on stderr when QUICKINPUT_MACRO_TRACE is set."""
    if os.environ.get("QUICKINPUT_MACRO_TRACE"):
        print(f"[linmacro] {message}", file=sys.stderr, flush=True)


def _activate_window(win):
    """Ask the compositor to focus the window.

    QWidget.raise_() is not implemented on Wayland and prints a warning. A
    newly shown Wayland surface may not have a handle yet, so activation is
    retried on the next event-loop turns as well.
    """

    def poke():
        if win.isMinimized():
            win.showNormal()
        win.activateWindow()
        handle = win.windowHandle()
        if handle is not None:
            handle.requestActivate()

    poke()
    QTimer.singleShot(0, poke)
    QTimer.singleShot(150, poke)


def _desktop_file_installed() -> bool:
    """True when our .desktop file is visible to the session.

    Setting a desktop file name that the portal cannot find produces a noisy
    warning on every start, so only do it for packaged installs.
    """
    try:
        return bool(QStandardPaths.locate(QStandardPaths.ApplicationsLocation, DESKTOP_ID + ".desktop"))
    except Exception:
        return False


def _diagnose() -> int:
    """Print what the app will use, without opening a window or creating devices."""
    from ..backends import session_type

    print(f"LinMacro {__version__}")
    print(f"python: {sys.version.split()[0]} ({sys.executable})")
    print(f"session: {session_type()}")
    print(f"desktop: {os.environ.get('XDG_CURRENT_DESKTOP', '')}")
    print(f"wayland: {os.environ.get('WAYLAND_DISPLAY', '') or '-'}")
    print(f"display: {os.environ.get('DISPLAY', '') or '-'}")
    print(f"qt platform: {os.environ.get('QT_QPA_PLATFORM', '(default)')}")
    print(f"/dev/uinput writable: {os.access('/dev/uinput', os.R_OK | os.W_OK)}")
    inputs = [p for p in Path("/dev/input").glob("event*")] if sys.platform.startswith("linux") else []
    readable = sum(1 for p in inputs if os.access(p, os.R_OK))
    print(f"input devices: {readable}/{len(inputs)} readable")
    generic = Path(QStandardPaths.writableLocation(QStandardPaths.GenericConfigLocation))
    print(f"config: {generic / 'LinMacro' / 'LinMacro'}")
    print(f"desktop file installed: {_desktop_file_installed()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if len(argv) > 1 and argv[1] == "--cli":
        from ..cli import main as cli_main

        return cli_main(argv[2:])
    if "--diagnose" in argv:
        return _diagnose()
    if "--version" in argv:
        print(f"LinMacro {__version__}")
        return 0
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    if app.platformName() == "offscreen":
        print(
            "Qt is using the offscreen platform, so no window will appear.\n"
            "Unset QT_QPA_PLATFORM (or set it to wayland/xcb) before starting the app.",
            file=sys.stderr,
        )
    app.setApplicationName("LinMacro")
    app.setOrganizationName("LinMacro")
    app.setApplicationVersion(__version__)
    settings = QSettings()
    apply_settings_language(settings)
    apply_theme(app, normalize_mode(settings.value("ui/theme", "system")))
    install_qt_language(app)
    _trace(f"Qt ready: {app.platformName()}")
    if _desktop_file_installed():
        app.setDesktopFileName(DESKTOP_ID)
    if ICON.exists():
        app.setWindowIcon(QIcon(str(ICON)))
    file_arg = next((a for a in argv[1:] if not a.startswith("-")), None)

    lock_dir = Path(QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation))
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(lock_dir / "instance.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        if _notify_running(str(Path(file_arg).resolve()) if file_arg else None):
            print("LinMacro is already running; raised its window.", file=sys.stderr)
            return 0
        lock.removeStaleLockFile()
        if not lock.tryLock(100):
            print(
                "LinMacro is already running, but its window did not answer.\n"
                f"Remove {lock_dir / 'instance.lock'} and try again.",
                file=sys.stderr,
            )
            QMessageBox.critical(
                None,
                "LinMacro",
                tr(
                    "LinMacro is already running, but its window did not answer.\nRemove {path} and try again.",
                    path=lock_dir / "instance.lock",
                ),
            )
            return 1

    try:
        backend, note = setup_backend(app)
    except BackendError as e:
        print(f"LinMacro can't send input: {e}", file=sys.stderr)
        QMessageBox.critical(None, tr("LinMacro can't send input"), str(e))
        return 1
    _trace(f"input backend ready: {backend.name}")

    from .window import MainWindow

    win = MainWindow(backend, pointer_note=note)
    _trace("main window built")

    server = QLocalServer()
    QLocalServer.removeServer(SOCKET)
    server.listen(SOCKET)

    def on_connection():
        sock = server.nextPendingConnection()
        if sock is None:
            return

        def read():
            msg = bytes(sock.readAll()).decode(errors="replace")
            _activate_window(win)
            if msg.startswith("open ") and win._confirm_discard():
                win.open_path(Path(msg[5:]))

        sock.readyRead.connect(read)

    server.newConnection.connect(on_connection)

    win.show()
    # KDE (and other Wayland desktops) may keep the terminal focused and open
    # the window behind it. Ask for activation explicitly so the first run is
    # visible instead of looking like a hanging command.
    _activate_window(win)
    _trace("window shown")
    if file_arg:
        win.open_path(Path(file_arg))

    # Ctrl+C in a terminal should quit cleanly and release held input.
    signal.signal(signal.SIGINT, lambda *_: win.close())
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: win.close())
    tick = QTimer()
    tick.start(250)
    tick.timeout.connect(lambda: None)

    code = app.exec()
    server.close()
    backend.close()
    if getattr(backend, "pointer_source", None) is not None:
        backend.pointer_source.close()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
