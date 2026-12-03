# Contributing

This project is derived from [Macro Tool](https://github.com/YatoVoid/Macro-Tool).
Keep changes to the inherited parts small and in the upstream style so fixes can
still be compared with upstream.

## Running it

The environment is managed with [uv](https://docs.astral.sh/uv/) and wrapped in
a `Makefile`:

```
uv sync
uv run linmacro     # or: make run
```

On Windows, use `uv run` the same way. On Wayland, do the Wayland setup from
the README first.

## Tests and lint

```
make check        # ruff lint, format check and pytest
make test         # pytest (offscreen)
make lint         # ruff check
make fmt          # rewrite files with ruff format
make test-x11     # real X11 input under Xvfb
```

CI runs a lint job (`uv run ruff check` and `ruff format --check`) plus the
test matrix. `uv.lock` is committed; refresh it with `make lock` when changing
dependencies.

The suite is split by area:

- `test_core.py` — format, engine timing, recorder compaction
- `test_library.py` — groups, macro files, triggers on disk
- `test_triggers.py` — all four modes, counts, time windows, stop policy
- `test_control_flow.py` — expressions, markers, loops, branches, calls
- `test_clicker.py` — profiles and their triggers
- `test_gui.py` — window, library, trigger and clicker panels, themes and live language switching
- `test_i18n.py` — translation lookup, formatting and language notifications

## Layout

The package is split into a pure logic layer, a Qt runtime layer and a UI layer.
`core/` never imports Qt widgets, so it can be used from the CLI and tested
without a display.

| Path | What's there |
|---|---|
| `src/macrotool/core/model.py` | Steps, macros and the JSON file format (v3; v2 still loads), block validation |
| `src/macrotool/core/library.py` | Groups, macro index, clicker profiles and atomic saves |
| `src/macrotool/core/trigger.py` | Trigger config, time windows, mode rules |
| `src/macrotool/core/clicker.py` | Clicker profiles and their macro form |
| `src/macrotool/core/interpreter.py` | Compiles loop/if markers into a jump table |
| `src/macrotool/core/expr.py` | Safe expression evaluator (no `eval`) |
| `src/macrotool/core/engine.py` | Plays a macro on a background thread |
| `src/macrotool/core/recorder.py` | Turns raw input events into tidy steps |
| `src/macrotool/core/keys.py`, `timing.py`, `coords.py`, `keepawake.py` | Key names, clock helpers, screen geometry, sleep inhibition |
| `src/macrotool/runtime/` | `hub.py` (global input listener) and `trigger_runtime.py` (trigger dispatch); Qt signals, no widgets |
| `src/macrotool/backends/` | `pynput_backend.py` for X11/Windows/macOS, `uinput_backend.py` for Wayland |
| `src/macrotool/ui/app.py` | Desktop entry point: locking, IPC, theme and Qt translation setup |
| `src/macrotool/ui/window.py`, `widgets.py` | The main window and dialogs |
| `src/macrotool/ui/panels/` | Library and trigger panels |
| `src/macrotool/ui/picker.py` | The full-screen point picker |
| `src/macrotool/ui/theme.py` | Design tokens, system/light/dark palettes and the stylesheet |
| `src/macrotool/ui/tray.py` | Tray icon whose badge mirrors the macro state |
| `src/macrotool/ui/qt_language.py` | Loads Qt's own translations for standard buttons |
| `src/macrotool/i18n.py` | Shared `tr()` lookup and JSON catalog loader |
| `src/macrotool/locales/` | `zh.json` / `en.json` UI and validation-error catalogs |
| `src/macrotool/cli.py` | `linmacro-cli` |
| `packaging/` | Desktop file, udev rule, icons and the PyInstaller/Inno entry points |

## UI and languages

Visible strings go through `macrotool.i18n.tr("English source")`. The catalogs
live in `src/macrotool/locales/zh.json` and `en.json` (both must carry the same
keys); a missing entry falls back to English and then to the source text.
Chinese is the default. The language can be changed at runtime under
**Options > Language** or overridden with `QUICKINPUT_MACRO_LANG=en`.

Colors, spacing and control styles belong in `ui/theme.py`. Avoid per-widget
`setStyleSheet` calls; add a token or a rule instead. `apply_theme(app, mode)`
accepts `system`, `light` or `dark`; the window exposes the same choice under
**Options > Theme** and stores it in `ui/theme`. The tray badge in
`ui/tray.py` is drawn from the same token set, so it follows theme changes.

Distribution packages (AUR, PPA) are not maintained in this fork; they would
need a public repository URL first.

## Before opening a PR

- Run the tests. Add one for the change where one fits.
- If you touched input, try it for real: `MACRO_TOOL_X11=1 xvfb-run -a pytest tests/test_x11.py`
  on X11 with xdotool installed, and say which session you used.
- Keep macro files backward compatible. If a change can't be, bump `VERSION`
  in `model.py` and say why in the PR.
- Trigger semantics must stay close to Quickinput: `interruptOnStop` behaviour,
  count 0 meaning "until stopped", and toggle/hold ignoring count.
