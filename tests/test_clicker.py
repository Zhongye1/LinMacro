import time

import pytest

pytest.importorskip("PySide6")

from fakes import FakeBackend  # noqa: E402

from macrotool.core.clicker import ClickerError, ClickerProfile  # noqa: E402
from macrotool.core.library import Library  # noqa: E402
from macrotool.core.trigger import Trigger  # noqa: E402
from macrotool.runtime.trigger_runtime import TriggerRuntime  # noqa: E402


def test_profile_roundtrip_and_macro():
    profile = ClickerProfile(
        name="Fast",
        interval_ms=7,
        button="right",
        clicks=2,
        hold_ms=10,
        x=5,
        y=6,
        count=3,
        jitter_ms=2,
        trigger=Trigger(combo="f1", mode="toggle"),
    )
    again = ClickerProfile.from_dict(profile.to_dict())
    assert again.name == "Fast" and again.interval_ms == 7
    assert again.trigger.combo == "f1"
    assert not hasattr(again, "hold_button")

    macro = profile.to_macro()
    step = macro.steps[0]
    assert (step.kind, step.x, step.y, step.button, step.clicks) == ("click", 5, 6, "right", 2)
    assert macro.repeat == 3 and macro.jitter_ms == 2
    assert step.duration_ms == 10 and step.delay_ms == 7


def test_profile_validation():
    with pytest.raises(ClickerError):
        ClickerProfile(name="").validate()
    with pytest.raises(ClickerError):
        ClickerProfile(interval_ms=0).validate()
    with pytest.raises(ClickerError):
        ClickerProfile(x=1).validate()
    with pytest.raises(ClickerError):
        ClickerProfile(trigger=Trigger(combo="nope")).validate()


def test_clicker_modes_are_normalized():
    # The clicker UI only offers toggle and hold; older files may carry the
    # macro-only press/release modes.
    assert ClickerProfile(trigger=Trigger(combo="f1", mode="press")).validate().trigger.mode == "hold"
    assert ClickerProfile(trigger=Trigger(combo="f1", mode="release")).validate().trigger.mode == "toggle"


def test_old_hold_button_field_is_ignored():
    data = ClickerProfile(name="Old", trigger=Trigger(combo="f1", mode="toggle")).to_dict()
    data["hold_button"] = "right"
    again = ClickerProfile.from_dict(data)
    assert not hasattr(again, "hold_button")
    assert "hold_button" not in again.to_dict()


def test_library_clickers(tmp_path):
    lib = Library(tmp_path)
    lib.load()
    assert len(lib.clickers) == 1  # seeded default

    a = lib.add_clicker("Farm")
    b = lib.add_clicker("Farm")
    assert a.name == "Farm" and b.name == "Farm 2"
    lib.remove_clicker(a.id)
    ids = [c.id for c in lib.clickers]
    assert b.id in ids and a.id not in ids
    lib.remove_clicker(b.id)
    assert len(lib.clickers) == 1  # a fresh default is always left

    again = Library(tmp_path)
    again.load()
    assert len(again.clickers) == 1


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def make_runtime(app, lib, **kw):
    rt = TriggerRuntime(FakeBackend(), lib, **kw)
    rt.set_armed(True)
    return rt


class FakeForwarder:
    """Stands in for the hub's device takeover."""

    def __init__(self):
        self.buttons = None
        self.calls = []

    def arm_forwarding(self, buttons):
        self.buttons = set(buttons)
        self.calls.append("arm")
        return 2

    def disarm_forwarding(self):
        self.buttons = None
        self.calls.append("disarm")


def wait_until(cond, timeout=3):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


def test_clicker_toggle_trigger(app, tmp_path):
    lib = Library(tmp_path)
    lib.load()
    profile = lib.clickers[0]
    profile.interval_ms = 1
    profile.count = 2
    profile.trigger = Trigger(combo="f1", mode="toggle")
    lib.save()

    rt = make_runtime(app, lib)
    key = "clicker:" + profile.id
    rt.feed_key("f1", True)
    rt.feed_key("f1", False)
    wait_until(lambda: not rt.is_running(key))
    assert len([e for e in rt.backend.entries("button") if e[2]]) == 2


def test_clicker_hold_trigger(app, tmp_path):
    lib = Library(tmp_path)
    lib.load()
    profile = lib.clickers[0]
    profile.interval_ms = 50
    profile.trigger = Trigger(combo="f2", mode="hold")
    lib.save()

    rt = make_runtime(app, lib)
    key = "clicker:" + profile.id
    rt.feed_key("f2", True)
    wait_until(lambda: rt.is_running(key))
    rt.feed_key("f2", False)
    wait_until(lambda: not rt.is_running(key))


def test_clicker_mouse_button_hold_trigger(app, tmp_path):
    lib = Library(tmp_path)
    lib.load()
    profile = lib.clickers[0]
    profile.interval_ms = 5
    profile.trigger = Trigger(button="left", mode="hold")
    lib.save()

    rt = make_runtime(app, lib)
    key = "clicker:" + profile.id
    rt.feed_button("right", True)  # unrelated button does nothing
    assert not rt.is_running(key)
    rt.feed_button("left", True)
    wait_until(lambda: rt.is_running(key))
    rt.feed_button("left", False)
    wait_until(lambda: not rt.is_running(key))


def test_clicker_mouse_button_toggle_trigger(app, tmp_path):
    lib = Library(tmp_path)
    lib.load()
    profile = lib.clickers[0]
    profile.interval_ms = 50
    profile.trigger = Trigger(button="right", mode="toggle")
    lib.save()

    rt = make_runtime(app, lib)
    key = "clicker:" + profile.id
    rt.feed_button("right", True)
    rt.feed_button("right", False)
    wait_until(lambda: rt.is_running(key))
    rt.feed_button("right", True)
    rt.feed_button("right", False)
    wait_until(lambda: not rt.is_running(key))


def test_holding_the_click_button_releases_the_seat_first(app, tmp_path):
    lib = Library(tmp_path)
    lib.load()
    profile = lib.clickers[0]
    profile.interval_ms = 20
    profile.button = "left"
    profile.trigger = Trigger(button="left", mode="hold")
    lib.save()

    rt = make_runtime(app, lib)
    key = "clicker:" + profile.id
    rt.feed_button("left", True)
    wait_until(lambda: rt.is_running(key))
    wait_until(lambda: ("button", "left", True) in rt.backend.entries("button"))
    events = rt.backend.entries("button")
    # The held trigger button would hide these clicks from the target.
    assert events[0] == ("button", "left", False)
    assert ("button", "left", True) in events
    rt.feed_button("left", False)
    wait_until(lambda: not rt.is_running(key))


def test_holding_a_different_button_does_not_release(app, tmp_path):
    lib = Library(tmp_path)
    lib.load()
    profile = lib.clickers[0]
    profile.interval_ms = 20
    profile.button = "left"
    profile.trigger = Trigger(button="right", mode="hold")
    lib.save()

    forwarder = FakeForwarder()
    rt = make_runtime(app, lib, grabber=forwarder)
    key = "clicker:" + profile.id
    # Arming clears stale state for the trigger button...
    assert rt.backend.entries("button")[0] == ("button", "right", False)
    rt.feed_button("right", True, "/dev/input/event7")
    wait_until(lambda: rt.is_running(key))
    wait_until(lambda: ("button", "left", True) in rt.backend.entries("button"))
    # ...but the different output button is not released before its press.
    lefts = [e for e in rt.backend.entries("button") if e[1] == "left"]
    assert lefts[0] == ("button", "left", True)
    # Only the configured trigger button is swallowed from the compositor.
    assert forwarder.buttons == {"right"}
    rt.feed_button("right", False, "/dev/input/event7")
    wait_until(lambda: not rt.is_running(key))


def test_arming_takes_over_and_swallows_the_trigger_button(app, tmp_path):
    lib = Library(tmp_path)
    lib.load()
    profile = lib.clickers[0]
    profile.interval_ms = 20
    profile.button = "left"
    profile.trigger = Trigger(button="left", mode="hold")
    lib.save()

    forwarder = FakeForwarder()
    rt = make_runtime(app, lib, grabber=forwarder)
    assert rt.armed
    assert forwarder.buttons == {"left"}
    assert "arm" in forwarder.calls

    rt.set_armed(False)
    assert forwarder.buttons is None
    assert "disarm" in forwarder.calls


def test_reload_while_armed_updates_the_swallowed_buttons(app, tmp_path):
    lib = Library(tmp_path)
    lib.load()
    profile = lib.clickers[0]
    profile.button = "left"
    profile.trigger = Trigger(button="left", mode="hold")
    lib.save()

    forwarder = FakeForwarder()
    rt = make_runtime(app, lib, grabber=forwarder)
    assert forwarder.buttons == {"left"}

    profile.trigger = Trigger(button="right", mode="hold")
    lib.save()
    rt.reload()
    assert forwarder.buttons == {"right"}
