"""Runs macros requested by their triggers.

A trigger owns at most one run. The run follows Quickinput's behaviour:

- press/release with count > 0 run exactly `count` passes per trigger;
  count 0 keeps going until the trigger (or global stop) stops it
- toggle and hold ignore count and run until stopped
- a daily time window makes the run wait outside the window and repeat
  passes while the window is open
- a stop is immediate for gesture modes (toggle, hold, count 0) and lets the
  current pass finish for count-driven ones, unless force_stop is set

Key combination matching happens on the GUI thread; playback happens on the
run's own thread and reports through Qt signals.
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, Signal

from ..backends import Backend
from ..core import keys
from ..core.engine import Player, Progress
from ..core.trigger import MOUSE_LABELS, Trigger, in_window, parse_window
from ..i18n import tr

# A run that cannot make progress must not spin.
WAIT_POLL_S = 0.5


def immediate_stop(trigger: Trigger) -> bool:
    """Does a stop interrupt the current pass instead of letting it finish?"""
    if trigger.force_stop:
        return True
    if trigger.mode in ("toggle", "hold"):
        return True
    return trigger.mode in ("press", "release") and trigger.count == 0


class _Run:
    def __init__(
        self, runtime: TriggerRuntime, macro_id: str, name: str, macro, trigger: Trigger, apply_count: bool = True
    ):
        self.runtime = runtime
        self.macro_id = macro_id
        self.name = name
        self.macro = macro
        self.trigger = trigger
        self.apply_count = apply_count
        self.stop_requested = threading.Event()
        self.waiting = False
        self.player: Player | None = None
        self.thread = threading.Thread(target=self._loop, name=f"trigger-{name}", daemon=True)

    @property
    def running(self) -> bool:
        return self.thread.is_alive()

    def start(self):
        self.thread.start()

    def stop(self, immediate: bool):
        self.stop_requested.set()
        player = self.player
        if player is not None:
            # The run thread waits on the player, so a zero join is enough.
            player.stop(wait_s=0, graceful=not immediate)

    def _loop(self):
        window = parse_window(self.trigger.timer)
        try:
            while not self.stop_requested.is_set():
                if window is not None:
                    while not self.stop_requested.is_set():
                        now = time.localtime()
                        if in_window(window, now.tm_hour * 60 + now.tm_min):
                            break
                        self.runtime._set_waiting(self, True)
                        self.stop_requested.wait(WAIT_POLL_S)
                    self.runtime._set_waiting(self, False)
                    if self.stop_requested.is_set():
                        break

                play = self.macro.copy()
                if self.apply_count:
                    if self.trigger.mode in ("press", "release") and self.trigger.count:
                        play.repeat = self.trigger.count
                    else:
                        play.repeat = 0
                try:
                    player = Player(
                        self.runtime.backend,
                        play,
                        on_progress=lambda p, run=self: self.runtime._progress(run, p),
                        progress_interval_s=0.1,
                        resolve_macro=self.runtime._resolve_macro,
                        on_variables=self.runtime._emit_variables,
                    )
                except Exception as e:
                    self.runtime._run_error(self, str(e))
                    break
                self.player = player
                if self.stop_requested.is_set():
                    # A stop arrived before this pass started; do not run it.
                    player.stop(wait_s=0)
                result = player.run_blocking()
                self.player = None

                if result.reason == "error":
                    self.runtime._run_error(self, result.error)
                    break
                if self.stop_requested.is_set():
                    break
                if window is None:
                    break
                # A stop_after limit ends the whole timed run, not just this pass.
                if play.stop_after_s and result.seconds >= play.stop_after_s - 0.05:
                    break
        finally:
            self.runtime._finished(self)


class TriggerRuntime(QObject):
    """Dispatches key events to the enabled triggers and owns their runs."""

    started = Signal(str)  # macro id
    stopped = Signal(str)  # macro id
    changed = Signal()  # runs, waiting state or conflicts changed
    message = Signal(str)
    progress = Signal(str, int, int)  # macro id, pass, step
    variables = Signal(object)  # variable dict from a run
    armedChanged = Signal(bool)

    def __init__(self, backend: Backend, library, can_start=None, keepawake=None, grabber=None, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.library = library
        self.can_start = can_start
        self.keepawake = keepawake
        self.grabber = grabber
        self._runs: dict[str, _Run] = {}
        self._combos: dict[tuple[str, ...], list[str]] = {}
        self._button_targets: dict[str, list[str]] = {}
        self._held: set[str] = set()
        self._held_buttons: set[str] = set()
        self._armed: set[str] = set()
        self.armed = False  # F9 arms triggers, F10 disarms them
        self.conflicts: list[str] = []
        self.reload()

    # ------------------------------------------------------------ config
    def reload(self):
        """Rebuild the trigger table after a macro or clicker changed."""
        self._combos = {}
        self._button_targets = {}
        self.conflicts = []
        targets = [("m:" + e.id, e.enabled, e.trigger) for e in self.library.entries]
        targets += [("c:" + c.id, c.enabled, c.trigger) for c in self.library.clickers]
        for target, enabled, trigger in targets:
            if not (enabled and trigger.active):
                continue
            if trigger.button:
                users = self._button_targets.setdefault(trigger.button, [])
                if users:
                    self.conflicts.append(tr("{combo} is used more than once", combo=tr(MOUSE_LABELS[trigger.button])))
                users.append(target)
                continue
            try:
                combo = keys.parse_combo(trigger.combo)
            except keys.KeyNameError:
                continue
            users = self._combos.setdefault(combo, [])
            if users:
                self.conflicts.append(tr("{combo} is used more than once", combo=keys.format_combo(combo)))
            users.append(target)
        valid = {target for targets in self._combos.values() for target in targets}
        valid |= {target for targets in self._button_targets.values() for target in targets}
        for target in list(self._armed):
            if target in valid:
                continue
            self._armed.discard(target)
            run_key = self._run_key(target)
            if run_key in self._runs:
                self.stop(run_key, immediate=True)
        if self.armed:
            # Trigger buttons may have changed while armed.
            self._arm_forwarding()
        self._emit(self.changed)

    def reset_keys(self):
        """Forget held keys and buttons, e.g. while recording takes over input."""
        self._held.clear()
        self._held_buttons.clear()
        self._armed.clear()

    def set_armed(self, on: bool):
        """F9 arms the trigger table; F10 and Stop disarm it.

        While disarmed, key and mouse triggers are ignored. Arming takes the
        pointer devices over (the trigger buttons are swallowed, everything
        else is forwarded), so a held trigger button never reaches the target
        and cannot hide the clicker's own presses. Disarming stops every
        trigger run and hands the devices back.
        """
        on = bool(on)
        if on == self.armed:
            return
        self.armed = on
        if on:
            self._arm_forwarding()
            # A trigger held while arming leaked its press before the grab;
            # clear that state so it cannot stay stuck.
            for button in self._button_targets:
                try:
                    self.backend.button(button, False)
                except Exception:
                    pass
        else:
            self.stop_all(immediate=True)
            self._disarm_forwarding()
        self.reset_keys()
        self._emit(self.armedChanged, on)
        self._emit(self.changed)

    def _arm_forwarding(self):
        if self.grabber is None:
            return
        try:
            self.grabber.arm_forwarding(set(self._button_targets))
        except Exception:
            pass

    def _disarm_forwarding(self):
        if self.grabber is None:
            return
        try:
            self.grabber.disarm_forwarding()
        except Exception:
            pass

    def conflict_text(self) -> str:
        return "; ".join(dict.fromkeys(self.conflicts))

    # ------------------------------------------------------------ keys
    def feed_key(self, key: str, down: bool):
        """Called on the GUI thread for every key event the hub reads."""
        if not self.armed:
            return
        if down:
            if key in self._held:
                return  # auto-repeat
            self._held.add(key)
            mods = {keys.MODIFIER_OF[k] for k in self._held if k in keys.MODIFIER_OF}
            for combo, targets in self._combos.items():
                if combo[-1] != key or set(combo[:-1]) != mods:
                    continue
                for target in targets:
                    if target in self._armed:
                        continue
                    self._armed.add(target)
                    self._pressed(target)
        else:
            self._held.discard(key)
            for combo, targets in list(self._combos.items()):
                if combo[-1] != key:
                    continue
                for target in targets:
                    if target not in self._armed:
                        continue
                    self._armed.discard(target)
                    self._released(target)

    def feed_button(self, button: str, down: bool, device: str = ""):
        """Called on the GUI thread for every mouse button event the hub reads."""
        targets = self._button_targets.get(button, ())
        if down:
            if not self.armed:
                return
            if button in self._held_buttons:
                return  # duplicate press
            self._held_buttons.add(button)
            for target in targets:
                if target in self._armed:
                    continue
                self._armed.add(target)
                self._pressed(target)
        else:
            self._held_buttons.discard(button)
            for target in targets:
                if target not in self._armed:
                    continue
                self._armed.discard(target)
                self._released(target)

    def _target(self, target: str):
        """(kind, object) for 'm:<id>' or 'c:<id>', or None if it is gone."""
        kind, _, ident = target.partition(":")
        if kind == "m":
            entry = self.library.entry(ident)
            return ("macro", entry) if entry is not None else (None, None)
        profile = self.library.clicker(ident)
        return ("clicker", profile) if profile is not None else (None, None)

    @staticmethod
    def _run_key(target: str) -> str:
        kind, _, ident = target.partition(":")
        return ident if kind == "m" else "clicker:" + ident

    def _pressed(self, target: str):
        kind, obj = self._target(target)
        if obj is None:
            return
        if kind == "macro":
            if not (obj.enabled and obj.trigger.active):
                return
            self._pressed_macro(obj)
        elif obj.enabled and obj.trigger.active:
            self._pressed_clicker(obj)

    def _released(self, target: str):
        kind, obj = self._target(target)
        if obj is None:
            return
        if kind == "macro":
            self._released_macro(obj)
        else:
            self._released_clicker(obj)

    def _pressed_macro(self, entry):
        trigger = entry.trigger
        running = entry.id in self._runs
        if trigger.mode == "press":
            if running:
                # Quickinput restarts a pass-driven run on a new press.
                self.stop(entry.id, immediate=True)
            self._start(entry)
        elif trigger.mode == "toggle":
            if running:
                self.stop(entry.id, immediate=immediate_stop(trigger))
            else:
                self._start(entry)
        elif trigger.mode == "hold":
            if not running:
                self._start(entry)
        elif trigger.mode == "release":
            if running and trigger.count == 0:
                self.stop(entry.id, immediate=immediate_stop(trigger))

    def _released_macro(self, entry):
        trigger = entry.trigger
        running = entry.id in self._runs
        if trigger.mode == "press":
            if running and trigger.count == 0:
                self.stop(entry.id, immediate=immediate_stop(trigger))
        elif trigger.mode == "release":
            self._start(entry)
        elif trigger.mode == "hold":
            if running:
                self.stop(entry.id, immediate=immediate_stop(trigger))
        # toggle does nothing on release

    def _pressed_clicker(self, profile):
        running = ("clicker:" + profile.id) in self._runs
        mode = profile.trigger.mode
        if mode in ("press", "hold"):
            if not running:
                self._release_held_button(profile)
                self._start_clicker(profile)
        elif mode == "toggle":
            if running:
                self.stop("clicker:" + profile.id, immediate=True)
            else:
                self._start_clicker(profile)

    def _release_held_button(self, profile):
        """Clear the trigger button's pressed state before clicking.

        The compositor merges every pointer into one seat: while the user
        holds the physical trigger button, a target sees the button as already
        down and drops the clicker's presses. One synthetic release clears
        that state; the physical release at the end is then a harmless no-op.
        """
        trigger = profile.trigger
        if trigger.button and trigger.button == profile.button:
            try:
                self.backend.button(trigger.button, False)
            except Exception:
                pass

    def _released_clicker(self, profile):
        if profile.trigger.mode in ("press", "hold"):
            self.stop("clicker:" + profile.id, immediate=True)

    # ------------------------------------------------------------ runs
    def _start(self, entry):
        try:
            macro = self.library.load_macro(entry.id)
        except Exception as e:  # a broken macro file must not break the trigger
            self._emit(self.message, f"{entry.name}: {e}")
            return None
        return self._start_run(entry.id, entry.name, macro, entry.trigger.copy())

    def _start_clicker(self, profile):
        return self._start_run(
            "clicker:" + profile.id,
            tr("Clicker: {name}", name=profile.name),
            profile.to_macro(),
            profile.trigger.copy(),
            apply_count=False,
        )

    def _start_run(self, run_key: str, name: str, macro, trigger: Trigger, apply_count: bool = True):
        if self.can_start is not None and not self.can_start():
            self._emit(self.message, tr("Stop the current run or recording first."))
            return
        existing = self._runs.get(run_key)
        if existing is not None and existing.running:
            # Starting a macro that is already running replaces the old run
            # (Quickinput's run_start stops the previous worker first).
            existing.stop(immediate=True)
        run = _Run(self, run_key, name, macro, trigger, apply_count)
        self._runs[run_key] = run
        self._emit(self.variables, {})
        if self.keepawake is not None:
            self.keepawake.start()
        self._emit(self.started, run_key)
        self._emit(self.changed)
        run.start()
        return run

    def _emit(self, signal, *args):
        """Signals can outlive their C++ object during shutdown."""
        try:
            signal.emit(*args)
        except RuntimeError:
            pass

    def _emit_variables(self, values: dict):
        self._emit(self.variables, dict(values))

    def stop(self, macro_id: str, immediate: bool | None = None):
        run = self._runs.get(macro_id)
        if run is None:
            return
        if immediate is None:
            immediate = immediate_stop(run.trigger)
        run.stop(immediate)

    def stop_all(self, immediate: bool = True):
        for run in list(self._runs.values()):
            run.stop(immediate)

    def is_running(self, macro_id: str) -> bool:
        return macro_id in self._runs

    def running_ids(self) -> set[str]:
        return set(self._runs)

    def status_text(self) -> str:
        if not self._runs:
            return ""
        parts = []
        for run in self._runs.values():
            suffix = tr(" (waiting)") if run.waiting else ""
            parts.append(run.name + suffix)
        return tr("Running {runs}", runs=", ".join(parts))

    # ------------------------------------------------------------ callbacks
    def _set_waiting(self, run: _Run, waiting: bool):
        if run.waiting != waiting:
            run.waiting = waiting
            self._emit(self.changed)

    def _progress(self, run: _Run, progress: Progress):
        self._emit(self.progress, run.macro_id, progress.loop, progress.row)

    def _resolve_macro(self, name: str):
        entry = self.library.entry_by_name(name)
        if entry is None:
            return None
        try:
            return self.library.load_macro(entry.id)
        except Exception:
            return None

    def _run_error(self, run: _Run, error: str):
        self._emit(self.message, f"{run.name}: {error}")

    def _finished(self, run: _Run):
        current = self._runs.get(run.macro_id)
        if current is not None and current is not run:
            # A newer run for the same target replaced this one; the new run
            # owns the state and the status line.
            return
        if current is run:
            del self._runs[run.macro_id]
        if run.macro_id in self._armed:
            self._armed.discard(run.macro_id)
        if not self._runs and self.keepawake is not None:
            self.keepawake.stop()
        self._emit(self.stopped, run.macro_id)
        self._emit(self.changed)
