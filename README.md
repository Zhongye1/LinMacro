<div align="center">

<img src="src/macrotool/icon.png" width="96" alt="">

# LinMacro

**Linux 下的宏与连点器自动化工具 / Macro & auto-clicker automation for Linux**

Record and replay mouse and keyboard macros, run an auto clicker, and fire
either one from global triggers. Built for Linux first — X11 and Wayland,
including KDE Plasma and GNOME under Wayland's input restrictions.

> **Derived from [Macro Tool](https://github.com/YatoVoid/Macro-Tool) by
> YatoVoid (MIT).** The input backends, playback engine, recorder, point
> picker and base UI come from Macro Tool 2.0.0. This fork keeps that
> foundation and adds per-macro triggers, a macro library, control-flow
> steps, variables and clicker profiles.

<img src="docs/picker.png" alt="Picking a point with the magnifier" width="560">

</div>

## Why LinMacro

- **Wayland works.** Most macro tools stop at X11. LinMacro talks to the
  kernel directly: a virtual keyboard and pointer via `/dev/uinput` send the
  input, and hotkeys are read straight from `/dev/input` — the same approach
  as Steam Input. One `usermod` and it runs on KDE Plasma, GNOME and
  compositors that never expose a global-hotkey API.
- **Triggers, not just hotkeys.** Every macro and clicker profile can bind a
  key, shortcut or mouse button and decide what the key means: press, release,
  toggle or hold. F9 arms them all, F10 stops everything.
- **A real macro language.** Loops, conditionals, variables and macro calls —
  not a flat list of recorded events. Recordings stay editable because typing
  becomes one step and pointer paths become gliding moves.
- **Built for long runs.** Playback is measured against the clock, so a
  100 ms loop stays at 10 per second after an hour. Anything still held when
  playback stops is released, and the screen is kept awake.

## What it does

- **Macro library.** Keep any number of macros in one list. Each macro has its
  own trigger key, playback options and steps; everything is saved
  automatically as you edit.
- **Triggers.** Bind a macro to a key, shortcut or mouse button and choose
  what it does: press, release, toggle or hold. Optionally limit it to a
  number of passes, a daily time window, or make a stop interrupt the current
  pass.
- **Record once, replay forever.** Clicks, typing, shortcuts, scrolling and
  pointer movement are recorded with their timing.
- **Steps for real work.** Click, move, scroll, key, text and wait, plus
  control flow: `Loop` / `End loop`, `If` / `Else` / `End if`,
  `Set variable` and `Run macro`. Variables are visible while a macro plays.
- **Clicker profiles.** Save several auto-clicker setups (interval, button,
  hold time, place, count, jitter, own trigger) and switch between them.
- **Pick points on screen.** A frozen screen with a crosshair and magnifier;
  drag existing points to move them.
- **Undo, reorder, skip.** Every edit is undoable; drag steps to reorder and
  untick a step to skip it without deleting it.
- **Global hotkeys.** F9 enables trigger keys, F10 disables them and stops
  their runs, F8 records. They work while another app has focus.
- **中文 / English UI.** Chinese is the default; switch at any time under
  **Options > Language** (or set `QUICKINPUT_MACRO_LANG=en`). The window and
  dialogs update immediately.
- **Theme and tray icon.** Choose **Options > Theme > Follow system / Light /
  Dark**; the plain Fusion style recolors from the palette. The tray icon
  carries a colored badge for the current state: grey idle, green playing,
  red recording and blue counting down.

## Install from source

Needs Python 3.10 or newer and PySide6.

```
git clone <this repository>
cd LinMacro
python -m venv .venv
.venv/bin/pip install -e . pytest
.venv/bin/linmacro
```

The command line tool is `linmacro-cli`. With [uv](https://docs.astral.sh/uv/)
installed, `uv run linmacro` handles the environment for you.

### Wayland setup

Wayland doesn't let one app send input to another or read the keyboard
globally. Like Steam's controller support, LinMacro creates a virtual
keyboard and pointer through the kernel (`/dev/uinput`) and reads hotkeys
from your input devices (`/dev/input`). Grant access once:

```
sudo usermod -aG input $USER
```

Then log out and back in. Some systems also need the uinput module at boot:

```
echo uinput | sudo tee /etc/modules-load.d/uinput.conf
sudo modprobe uinput
```

X11 uses pynput and needs none of this. To force a backend, set
`MACRO_TOOL_BACKEND=pynput` or `uinput`.

## Using it

### The three tabs

| Tab | What's there |
|---|---|
| **Auto clicker** | Named clicker profiles: interval, button, hold, point, count, trigger |
| **Macro triggers** | The macro library on the left, the selected macro's trigger settings on the right |
| **Macro editor** | The selected macro's steps and playback options (upstream Macro Tool layout) |

### Macros

| Action | How |
|---|---|
| New macro | `New` under the library, or the File menu |
| Rename, duplicate, remove | Double-click a name; right-click for the rest |
| Trigger key | Select the macro, then click the **Key or shortcut** field in the trigger tab and press the key; **Capture** also records a mouse button |
| Jump to the trigger page | Double-click a macro's trigger-key cell in the library |
| Enable or disable a macro | Tick or untick its **Enabled** box |
| Record | Press **F8** (or Record) and do the task once; F8 again stops |
| Play the selected macro now | `Run this macro` in the Macro editor tab |
| Import / export | File menu; files are plain JSON |

Each step has a **Then wait** delay. Double-click a step to edit it, drag to
reorder, and untick it to skip it.

### Triggers

| Mode | Behaviour |
|---|---|
| Press | Starts when the key goes down. With count 0, letting go stops it; with a count it runs that many passes and ignores the release |
| Release | Starts when the key goes up. Pressing again while a count-0 run is active stops it |
| Toggle | Each press starts or stops |
| Hold | Runs while the key is held |

**Run** is the number of passes per trigger (`Until stopped` when 0).
**Time window** (`09:00-17:00`, overnight windows allowed) makes the macro wait
outside the window and repeat passes inside it. **Stop immediately** interrupts
the current pass instead of letting it finish.

Triggers start disarmed: key and mouse triggers do nothing until **F9** (or the
Start button) arms them. **F10** (or Stop) disarms them and stops every run
they started, so a stray key can never fire a macro on its own.

On Wayland, arming takes the relative pointer devices over: mouse buttons that
are configured as triggers are swallowed from the compositor, while movement,
scrolling and other buttons are forwarded through a virtual mouse. This is what
lets "hold the left button to auto-click" work — a target never sees the
physical trigger button held down. F10 hands the devices back. Touchpads stay
untouched (they use absolute axes).

### Control flow

Add these from **Add step** and nest them freely:

| Step | Fields |
|---|---|
| Loop / End loop | Repeat count: number or expression, e.g. `3` or `n + 1` |
| If / Else / End if | Condition, e.g. `n > 2 and name == "farm"` |
| Set variable | Name and value expression |
| Run macro | Another macro in the library (depth limit 8) |

Expressions support variables, `+ - * / // % **`, comparisons, `and/or/not`,
string concatenation, and `abs`, `int`, `float`, `str`, `len`, `min`, `max`,
`round`, `lower`, `upper`. Unknown variables read as 0. A loop is capped at
1,000,000 iterations and a pass at 5,000,000 executed steps.

### Auto clicker

Each profile has an interval, button, single/double/triple click, hold
duration, fixed point or "wherever the pointer is", until-stopped or a click
count, wait jitter and its own trigger key (switch or while held). Type a key
name such as `f13` or `ctrl+shift+s`, or click **Capture** and press it; mouse
buttons work there too. The interval is the wait after a click finishes, so
the real cycle is that interval plus the press time.

### Picking points

| Key | Action |
|---|---|
| Click | Pick the point |
| Arrow keys | Move the crosshair 1 pixel (Shift: 10) |
| Enter | Pick the point under the crosshair |
| Mouse wheel | Zoom the magnifier |
| Esc | Cancel |

In **Points on screen…** drag a point, press Tab for the next one, nudge with
the arrow keys and press Enter to save.

### Files and settings

Portable data lives under the XDG config directory, normally
`~/.config/LinMacro/LinMacro/`:

- `library.json` — macro index, triggers, clicker profiles
- `macros/<id>.json` — one macro per file, in the plain step format

Settings (hotkeys, options, window geometry) use Qt's `QSettings`. Editing is
saved automatically; importing and exporting use the same per-macro JSON.

## Command line

`linmacro-cli` plays a saved macro without opening the window:

```
linmacro-cli play farm.json
linmacro-cli play farm.json --repeat 0 --stop-after 3600
linmacro-cli check farm.json
```

| Option | What it does |
|---|---|
| `--repeat N` | Play N times; `0` repeats until stopped |
| `--stop-after SECONDS` | Stop after this long |
| `--speed X` | `2` plays twice as fast, `0.5` half as fast |
| `--delay SECONDS` | Wait before starting |
| `--stop-key KEY` | Global key that stops playback (default F10, `none` to disable) |
| `--screen WxH` | Wayland only, when run outside a desktop session |

The CLI reads the same JSON files, but `Run macro` steps need the library, so
they only resolve in the desktop app. Exit codes: `0` finished or stopped,
`1` playback error, `2` bad file or arguments, `3` input not available.

## If it doesn't start

- `uv run linmacro` runs in the foreground and keeps the terminal busy while
  the app is open; that is normal. Closing the window (or Ctrl+C) returns to
  the prompt.
- If the window does not appear, run `uv run linmacro --diagnose` and check
  the session, `/dev/uinput` and input-device lines.
- Make sure `QT_QPA_PLATFORM` is not set to `offscreen`: the app prints a
  warning and opens no window in that case. `make run` leaves the variable
  alone; `make test` sets it only for the test run.
- `QUICKINPUT_MACRO_TRACE=1 uv run linmacro` prints startup milestones
  (Qt, input backend, window shown), which shows where startup stops.
- "already running" means another instance holds the lock; its window was
  raised, or the message names the lock file to remove.

## Limits

- Linux is the target platform; the Windows and macOS code paths are
  inherited from upstream and untested here.
- On Wayland, typing uses the US keyboard layout. Letters, digits and common
  symbols work; accented letters and emoji don't. X11 types any character.
- There is no window matching, screen capture, colour picking, image
  recognition or OCR.
- Triggers are read from evdev without grabbing devices, so a hotkey also
  reaches the focused application. Key blocking is not supported on Linux.
- A macro called with `Run macro` shares the caller's variables and stop
  signal; the depth limit is 8.

## Development

The environment is managed with [uv](https://docs.astral.sh/uv/); the common
tasks are also wrapped in a `Makefile`.

```
uv sync          # create .venv from pyproject.toml + uv.lock
uv run linmacro  # start the app
uv run pytest    # tests (offscreen by default)
make check       # ruff lint + format check + tests
```

| Task | Command |
|---|---|
| Tests | `make test` |
| Ruff lint | `make lint` |
| Format (writes) | `make fmt` |
| Format check | `make fmt-check` |
| Real X11 input tests | `make test-x11` (needs Xvfb and xdotool) |
| Refresh `uv.lock` | `make lock` |

Without uv, `python -m venv .venv && .venv/bin/pip install -e . pytest ruff`
works too; run pytest with `PYTHONPATH=src:tests`.

| Path | What's there |
|---|---|
| `src/macrotool/model.py` | Steps, macros and the JSON file format (v3, v2 still loads) |
| `src/macrotool/core/library.py` | Macro index, clicker profiles, atomic saves |
| `src/macrotool/trigger.py`, `trigger_runtime.py` | Trigger config and the run dispatcher |
| `src/macrotool/interpreter.py`, `expr.py`, `engine.py` | Loop/branch compilation, safe expressions, playback |
| `src/macrotool/recorder.py` | Raw input to tidy steps |
| `src/macrotool/clicker.py` | Clicker profiles |
| `src/macrotool/backends/` | uinput/evdev for Wayland, pynput for X11/Windows/macOS |
| `src/macrotool/ui/` | Tabs, panels, point picker and dialogs |

The tests run offscreen. Real input on X11 is exercised with
`MACRO_TOOL_X11=1 xvfb-run -a pytest tests/test_x11.py` when xdotool is
installed. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. The fork keeps the upstream `LICENSE` and attribution; the original
project is [Macro Tool](https://github.com/YatoVoid/Macro-Tool).
