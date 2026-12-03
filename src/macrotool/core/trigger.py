"""Macro triggers: how a key combination starts and stops a macro.

The semantics follow Quickinput:

- press    the combo going down starts the macro; letting it go stops it
           only when count is 0 (with count > 0 the run always finishes)
- release  the macro starts when the combo goes up; pressing it again while
           running (count == 0) stops it
- toggle   every combo press flips between running and stopped
- hold     the macro runs while the combo is held

`count` is the number of passes per trigger. 0 means "until stopped".
`timer` gates runs to a daily window (``"09:00-17:00"``, overnight allowed).
`force_stop` makes a stop interrupt the current pass instead of letting it
finish.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from . import keys
from .model import BUTTONS

MODES = ("press", "release", "toggle", "hold")
MODE_LABELS = {
    "press": "Press",
    "release": "Release",
    "toggle": "Toggle",
    "hold": "Hold",
}
MOUSE_LABELS = {
    "left": "Mouse left",
    "right": "Mouse right",
    "middle": "Mouse middle",
    "back": "Mouse back",
    "forward": "Mouse forward",
}
MAX_COUNT = 9999


class TriggerError(ValueError):
    pass


def _minutes(text: str) -> int | None:
    """'09:30' -> 570. None when the field is empty."""
    text = text.strip()
    if not text:
        return None
    parts = text.split(":")
    if len(parts) != 2:
        raise TriggerError(f"not a time: {text!r}")
    try:
        h, m = int(parts[0]), int(parts[1])
    except ValueError:
        raise TriggerError(f"not a time: {text!r}") from None
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise TriggerError(f"not a time: {text!r}")
    return h * 60 + m


def parse_window(text: str) -> tuple[int, int] | None:
    """'HH:MM-HH:MM' -> (start, end) in minutes of the day.

    Returns None for an empty string. An end before the start means the
    window runs past midnight. A start equal to the end means "all day".
    """
    text = (text or "").strip()
    if not text:
        return None
    if "-" not in text:
        raise TriggerError("a time window looks like 09:00-17:00")
    start_text, end_text = text.split("-", 1)
    start, end = _minutes(start_text), _minutes(end_text)
    if start is None or end is None:
        raise TriggerError("a time window looks like 09:00-17:00")
    return start, end


def in_window(window: tuple[int, int] | None, minute_of_day: int) -> bool:
    if window is None:
        return True
    start, end = window
    if start == end:
        return True
    if start < end:
        return start <= minute_of_day < end
    # Overnight, e.g. 22:00-06:00.
    return minute_of_day >= start or minute_of_day < end


@dataclass
class Trigger:
    combo: str = ""
    button: str = ""  # mouse button trigger; mutually exclusive with combo
    mode: str = "toggle"
    count: int = 0
    force_stop: bool = False
    timer: str = ""

    def copy(self) -> Trigger:
        return replace(self)

    @property
    def active(self) -> bool:
        return bool(self.combo or self.button)

    def validate(self):
        if self.button and self.button not in BUTTONS:
            raise TriggerError("unknown mouse button")
        if self.button:
            self.combo = ""
        if self.combo:
            try:
                keys.parse_combo(self.combo)
            except keys.KeyNameError as e:
                raise TriggerError(str(e)) from None
        if self.mode not in MODES:
            raise TriggerError(f"unknown trigger mode {self.mode!r}")
        if isinstance(self.count, bool) or not isinstance(self.count, int):
            raise TriggerError("count must be a whole number")
        if not 0 <= self.count <= MAX_COUNT:
            raise TriggerError(f"count must be between 0 and {MAX_COUNT}")
        parse_window(self.timer)
        return self

    def to_dict(self) -> dict:
        out = {}
        for name in ("combo", "button", "mode", "count", "force_stop", "timer"):
            value = getattr(self, name)
            default = getattr(Trigger(), name)
            if value != default:
                out[name] = value
        return out

    @classmethod
    def from_dict(cls, data) -> Trigger:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise TriggerError("trigger must be an object")
        trigger = cls()
        for name in ("combo", "button", "mode", "count", "force_stop", "timer"):
            if name in data:
                setattr(trigger, name, data[name])
        # `enabled` was moved to the owning macro or clicker profile; older
        # files are migrated by their from_dict methods.
        return trigger.validate()
