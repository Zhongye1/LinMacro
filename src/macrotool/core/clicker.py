"""Saved auto-clicker setups.

Each profile is a named click loop (interval, button, hold time, place and
repeat count) with its own trigger. Playback reuses the ordinary macro player:
a profile turns into a one-step Macro, so timing, jitter and release-on-stop
behave exactly like every other run.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace

from ..i18n import tr
from .model import BUTTONS, Macro, Step
from .trigger import Trigger, TriggerError

MAX_INTERVAL = 24 * 3600 * 1000
MAX_COUNT = 10_000_000


class ClickerError(ValueError):
    pass


@dataclass
class ClickerProfile:
    id: str = ""
    name: str = field(default_factory=lambda: tr("Clicks"))
    enabled: bool = True
    interval_ms: int = 100
    button: str = "left"
    clicks: int = 1
    hold_ms: int = 0
    x: int | None = None
    y: int | None = None
    count: int = 0  # 0 = until stopped
    jitter_ms: int = 0
    trigger: Trigger = field(default_factory=Trigger)

    def __post_init__(self):
        if not self.id:
            self.id = uuid.uuid4().hex

    def copy(self) -> ClickerProfile:
        return replace(self, trigger=self.trigger.copy())

    def validate(self):
        if not self.name.strip():
            raise ClickerError("a profile needs a name")
        if not 1 <= int(self.interval_ms) <= MAX_INTERVAL:
            raise ClickerError("the interval must be at least 1 ms")
        if self.button not in BUTTONS:
            raise ClickerError("unknown mouse button")
        if self.clicks not in (1, 2, 3):
            raise ClickerError("clicks must be 1, 2 or 3")
        if not 0 <= int(self.hold_ms) <= 600_000:
            raise ClickerError("the hold time is out of range")
        if (self.x is None) != (self.y is None):
            raise ClickerError("set both x and y, or neither")
        if not 0 <= int(self.count) <= MAX_COUNT:
            raise ClickerError("the count is out of range")
        if not 0 <= int(self.jitter_ms) <= 60_000:
            raise ClickerError("the jitter is out of range")
        try:
            self.trigger.validate()
        except TriggerError as e:
            raise ClickerError(str(e)) from None
        # The clicker UI only offers toggle and hold. Older files may carry
        # press/release; map them to the equivalent clicker behaviour.
        if self.trigger.mode == "press":
            self.trigger.mode = "hold"
        elif self.trigger.mode not in ("toggle", "hold"):
            self.trigger.mode = "toggle"
        return self

    def to_macro(self) -> Macro:
        step = Step(
            "click",
            x=self.x,
            y=self.y,
            button=self.button,
            clicks=self.clicks,
            delay_ms=max(1, int(self.interval_ms)),
            duration_ms=int(self.hold_ms),
        )
        return Macro(steps=[step], repeat=max(0, int(self.count)), jitter_ms=int(self.jitter_ms))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "enabled": self.enabled,
            "interval_ms": self.interval_ms,
            "button": self.button,
            "clicks": self.clicks,
            "hold_ms": self.hold_ms,
            "x": self.x,
            "y": self.y,
            "count": self.count,
            "jitter_ms": self.jitter_ms,
            "trigger": self.trigger.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> ClickerProfile:
        if not isinstance(data, dict):
            raise ClickerError("a clicker profile must be an object")
        raw_trigger = data.get("trigger")
        # Older files kept the switch on the trigger; fold it into the profile.
        trigger_enabled = True
        if isinstance(raw_trigger, dict):
            trigger_enabled = bool(raw_trigger.get("enabled", True))
        try:
            profile = cls(
                id=str(data.get("id") or ""),
                name=str(data.get("name") or tr("Clicks")),
                enabled=bool(data.get("enabled", True)) and trigger_enabled,
                interval_ms=int(data.get("interval_ms", 100)),
                button=str(data.get("button") or "left"),
                clicks=int(data.get("clicks", 1)),
                hold_ms=int(data.get("hold_ms", 0)),
                x=data.get("x"),
                y=data.get("y"),
                count=int(data.get("count", 0)),
                jitter_ms=int(data.get("jitter_ms", 0)),
                trigger=Trigger.from_dict(raw_trigger),
            )
        except (TypeError, ValueError) as e:
            raise ClickerError(str(e)) from None
        return profile.validate()
