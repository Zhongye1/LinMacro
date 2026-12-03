"""Plays a macro on a background thread."""

from __future__ import annotations

import random
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass

from ..backends import Backend
from . import expr as exprs
from . import keys
from .interpreter import Program
from .model import Macro, MacroError, Step
from .timing import PreciseTimers

MAX_LOOP = 1_000_000  # iterations of one loop per pass
MAX_CALL_DEPTH = 8  # nested "Run macro" steps
MAX_STEPS = 5_000_000  # executed steps per pass, a backstop for nested loops


@dataclass
class Progress:
    loop: int  # 1-based
    step: int  # index into the executed step list
    started: float  # monotonic
    actions: int  # steps performed so far
    row: int = -1  # original row in macro.steps


@dataclass
class Result:
    reason: str  # done, stopped, error
    loops: int
    actions: int
    seconds: float
    error: str = ""


class Player:
    """Runs one macro once or in a loop until it ends or stop() is called.

    Waits are measured against deadlines on the monotonic clock, so a 100 ms
    loop stays at 10 per second over hours instead of drifting by the time
    each action takes. Whatever is held down when playback ends is released.
    """

    MIN_GAP_S = 0.001  # never spin without yielding, even at delay 0

    def __init__(
        self,
        backend: Backend,
        macro: Macro,
        on_progress: Callable[[Progress], None] | None = None,
        on_finish: Callable[[Result], None] | None = None,
        progress_interval_s: float = 0.1,
        rng: random.Random | None = None,
        resolve_macro: Callable[[str], Macro | None] | None = None,
        on_variables: Callable[[dict], None] | None = None,
    ):
        self.backend = backend
        self.macro = macro.copy()
        self.program = Program(self.macro.steps)
        self.steps = [s for s in self.program.steps if s.kind not in ("loop", "end_loop", "if", "else", "end_if")]
        self.on_progress = on_progress
        self.on_finish = on_finish
        self.on_variables = on_variables
        self.resolve_macro = resolve_macro
        self.progress_interval_s = progress_interval_s
        self.rng = rng or random.Random()
        self.variables: dict[str, object] = {}
        self._stop = threading.Event()
        self._graceful = threading.Event()
        self._thread: threading.Thread | None = None
        self.loops = 0
        self.actions = 0
        self.started = 0.0
        self.result: Result | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.running:
            return
        self._thread = threading.Thread(target=self._run, name="macro-player", daemon=True)
        self._thread.start()

    def stop(self, wait_s: float = 2.0, graceful: bool = False) -> bool:
        """Stop playback.

        Immediate stop aborts the step that is running. A graceful stop lets
        the current pass finish and then ends, which is what a count-driven
        trigger does unless it asks for a forced stop.
        """
        if graceful:
            self._graceful.set()
        else:
            self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=wait_s)
            return not self._thread.is_alive()
        return True

    def run_blocking(self) -> Result:
        self._run()
        return self.result

    def _wait_until(self, deadline: float) -> bool:
        """Sleep until deadline. False if stopped first.

        Long waits block on the stop event; the last 50 ms are slept in 1 ms
        steps. A blocking wait can wake a whole timer tick late, and on some
        macOS machines far more than that, while short sleeps stay close.
        """
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return not self._stop.is_set()
            if remaining > 0.06:
                if self._stop.wait(min(remaining - 0.05, 0.25)):
                    return False
            else:
                if self._stop.is_set():
                    return False
                time.sleep(min(remaining, 0.001))

    def _jitter_point(self, x, y):
        j = self.macro.jitter_px
        if not j:
            return x, y
        return x + self.rng.randint(-j, j), y + self.rng.randint(-j, j)

    def _delay_s(self, ms: int) -> float:
        d = ms
        if self.macro.jitter_ms and ms:
            d = max(0, ms + self.rng.randint(-self.macro.jitter_ms, self.macro.jitter_ms))
        return d / 1000.0 / self.macro.speed

    def _glide(self, x: int, y: int, duration_s: float):
        start = self.backend.position()
        if start is None or duration_s <= 0:
            self.backend.move(x, y)
            return
        sx, sy = start
        t0 = time.monotonic()
        while not self._stop.is_set():
            k = min(1.0, (time.monotonic() - t0) / duration_s)
            k = k * k * (3 - 2 * k)
            self.backend.move(round(sx + (x - sx) * k), round(sy + (y - sy) * k))
            if k >= 1.0:
                return
            self._stop.wait(1 / 120)

    def perform(self, step: Step):
        b = self.backend
        k = step.kind
        if step.has_point and k != "wait":
            x, y = self._jitter_point(step.x, step.y)
            if k == "move":
                self._glide(x, y, step.duration_ms / 1000.0 / self.macro.speed)
                return
            b.move(x, y)
        if k == "click":
            b.click(step.button, step.clicks, hold_s=step.duration_ms / 1000.0)
        elif k == "mouse_down":
            b.button(step.button, True)
        elif k == "mouse_up":
            b.button(step.button, False)
        elif k == "scroll":
            b.scroll(step.dx, step.dy)
        elif k == "key":
            combo = keys.parse_combo(step.key)
            if step.duration_ms:
                for key in combo:
                    b.key(key, True)
                self._stop.wait(step.duration_ms / 1000.0)
                for key in reversed(combo):
                    b.key(key, False)
            else:
                b.combo(combo)
        elif k == "key_down":
            b.key(step.key, True)
        elif k == "key_up":
            b.key(step.key, False)
        elif k == "text":
            b.type_text(step.text)

    def _run(self):
        with PreciseTimers():
            self._play()

    def _notify_variables(self):
        if self.on_variables is not None:
            try:
                self.on_variables(dict(self.variables))
            except Exception:
                traceback.print_exc()

    def _play(self):
        self.started = time.monotonic()
        m = self.macro
        reason, error = "done", ""
        end_at = self.started + m.stop_after_s if m.stop_after_s else None
        try:
            self._notify_variables()
            if not self.steps:
                reason = "done"
                return
            while m.repeat == 0 or self.loops < m.repeat:
                if self._graceful.is_set() or self._stop.is_set():
                    reason = "stopped"
                    return
                self.loops += 1
                reason = self._pass(self.program, self.variables, 0, end_at)
                if reason != "continue":
                    break
        except Exception as e:
            reason = "error"
            error = str(e) or type(e).__name__
            traceback.print_exc()
        finally:
            try:
                self.backend.release_all()
            except Exception:
                pass
            self._notify_variables()
            if reason == "continue":
                reason = "done"
            if reason == "done" and (self._stop.is_set() or self._graceful.is_set()):
                reason = "stopped"
            self.result = Result(reason, self.loops, self.actions, time.monotonic() - self.started, error)
            if self.on_finish:
                self.on_finish(self.result)

    def _pass(self, program: Program, variables: dict, depth: int, end_at: float | None) -> str:
        """Run one pass. Returns continue, done, or stopped."""
        steps = program.steps
        counts: dict[int, int] = {}
        pc = 0
        executed = 0
        last_report = 0.0
        deadline = time.monotonic()
        while pc < len(steps):
            if self._stop.is_set():
                return "stopped"
            if end_at is not None and time.monotonic() >= end_at:
                return "done"
            executed += 1
            if executed > MAX_STEPS:
                raise MacroError("the macro runs too many steps in one pass; check its loops")

            step = steps[pc]
            kind = step.kind
            if kind == "loop":
                try:
                    count = int(exprs.evaluate_number(step.expr, variables))
                except exprs.ExprError as e:
                    raise MacroError(f"loop: {e}") from None
                if count > MAX_LOOP:
                    raise MacroError(f"loop: {count:,} is more than the {MAX_LOOP:,} limit")
                counts[pc] = max(0, count)
                pc = program.loop_end[pc] + 1 if counts[pc] == 0 else pc + 1
                continue
            if kind == "end_loop":
                start = program.loop_start[pc]
                counts[start] -= 1
                if counts[start] > 0:
                    pc = start + 1
                else:
                    counts.pop(start, None)
                    pc += 1
                continue
            if kind == "if":
                try:
                    truth = exprs.evaluate_bool(step.expr, variables)
                except exprs.ExprError as e:
                    raise MacroError(f"if: {e}") from None
                pc = pc + 1 if truth else program.if_skip[pc]
                continue
            if kind == "else":
                pc = program.if_end[pc] + 1
                continue
            if kind == "end_if":
                pc += 1
                continue
            if kind == "set":
                try:
                    variables[step.var] = exprs.evaluate(step.expr, variables)
                except exprs.ExprError as e:
                    raise MacroError(f"set {step.var}: {e}") from None
                self._notify_variables()
                pc += 1
            elif kind == "call":
                sub = self.resolve_macro(step.target) if self.resolve_macro else None
                if sub is None:
                    raise MacroError(f"run macro: {step.target!r} was not found")
                if depth >= MAX_CALL_DEPTH:
                    raise MacroError("macros are nested too deeply")
                result = self._pass(Program(sub.steps), variables, depth + 1, end_at)
                if result != "continue":
                    return result
                pc += 1
            else:
                if kind != "wait":
                    self.perform(step)
                    self.actions += 1
                pc += 1

            now = time.monotonic()
            if self.on_progress and now - last_report >= self.progress_interval_s:
                last_report = now
                self.on_progress(Progress(self.loops, pc - 1, self.started, self.actions, program.rows[pc - 1]))
            # A late step (the system stalled, a long glide) restarts the
            # schedule from now instead of firing a burst to catch up.
            deadline = max(deadline + self._delay_s(step.delay_ms), now + self.MIN_GAP_S)
            if end_at is not None:
                deadline_capped = min(deadline, end_at)
                if not self._wait_until(deadline_capped):
                    return "stopped"
                if deadline_capped < deadline:
                    return "done"
            elif not self._wait_until(deadline):
                return "stopped"
        return "continue"
