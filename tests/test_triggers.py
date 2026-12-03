import time

import pytest

pytest.importorskip("PySide6")

from fakes import FakeBackend  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from macrotool.core.library import Library  # noqa: E402
from macrotool.core.model import Macro, Step  # noqa: E402
from macrotool.core.trigger import Trigger, TriggerError, in_window, parse_window  # noqa: E402
from macrotool.runtime.trigger_runtime import TriggerRuntime, immediate_stop  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def lib(tmp_path):
    library = Library(tmp_path)
    library.load()
    return library


def make_runtime(app, library, **kw):
    rt = TriggerRuntime(FakeBackend(), library, **kw)
    rt.set_armed(True)
    return rt


def entry_with(library, trigger, steps=None, name="Macro"):
    entry = library.add_macro(name, macro=Macro(steps=steps or [Step("click", delay_ms=10)]))
    entry.trigger = trigger
    library.save()
    return entry


def wait_until(cond, timeout=3):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


# ---------------------------------------------------------------- config


def test_window_parsing_and_membership():
    assert parse_window("") is None
    assert parse_window("09:00-17:30") == (540, 1050)
    assert in_window((540, 1050), 9 * 60)
    assert in_window((540, 1050), 17 * 60 - 1)
    assert not in_window((540, 1050), 17 * 60 + 30)
    assert not in_window((540, 1050), 18 * 60)

    overnight = parse_window("22:00-06:00")
    assert in_window(overnight, 23 * 60) and in_window(overnight, 5 * 60)
    assert not in_window(overnight, 12 * 60)

    assert in_window(parse_window("10:00-10:00"), 3 * 60)

    with pytest.raises(TriggerError):
        parse_window("9-17")
    with pytest.raises(TriggerError):
        parse_window("24:00-01:00")


def test_trigger_validation():
    Trigger(combo="ctrl+f1", mode="hold", count=0, timer="22:00-06:00").validate()
    for combo in ("nope", "ctrl+a+b"):
        with pytest.raises(TriggerError):
            Trigger(combo=combo).validate()
    with pytest.raises(TriggerError):
        Trigger(mode="tap").validate()
    with pytest.raises(TriggerError):
        Trigger(count=-1).validate()


def test_mouse_button_trigger_roundtrip_and_validation():
    trigger = Trigger(button="left", mode="hold")
    assert trigger.active
    again = Trigger.from_dict(trigger.to_dict())
    assert again.button == "left" and again.combo == ""
    with pytest.raises(TriggerError):
        Trigger(button="wheel").validate()
    # A mouse button is exclusive with a keyboard combo.
    assert Trigger(combo="f1", button="right").validate().combo == ""


def test_immediate_stop_policy():
    assert immediate_stop(Trigger(mode="toggle"))
    assert immediate_stop(Trigger(mode="hold"))
    assert immediate_stop(Trigger(mode="press", count=0))
    assert immediate_stop(Trigger(mode="press", count=3, force_stop=True))
    assert not immediate_stop(Trigger(mode="press", count=3))
    assert not immediate_stop(Trigger(mode="release", count=1))


# ---------------------------------------------------------------- matching


def test_exact_modifiers(app, lib):
    entry_with(lib, Trigger(combo="ctrl+f1", mode="toggle"))
    rt = make_runtime(app, lib)
    rt.feed_key("f1", True)
    rt.feed_key("f1", False)
    assert not rt.is_running(entry_id(lib))
    rt.feed_key("ctrl", True)
    rt.feed_key("f1", True)
    wait_until(lambda: rt.is_running(entry_id(lib)))
    rt.stop_all()


def test_duplicate_combo_reports_conflict(app, lib):
    entry_with(lib, Trigger(combo="f2", mode="toggle"), name="A")
    entry_with(lib, Trigger(combo="f2", mode="toggle"), name="B")
    rt = make_runtime(app, lib)
    assert "F2" in rt.conflict_text()


def entry_id(library):
    return library.entries[0].id


# ---------------------------------------------------------------- arming


def test_triggers_do_nothing_until_armed(app, lib):
    entry = entry_with(lib, Trigger(combo="ctrl+f1", mode="toggle"))
    rt = TriggerRuntime(FakeBackend(), lib)
    assert not rt.armed
    rt.feed_key("ctrl", True)
    rt.feed_key("f1", True)
    rt.feed_key("f1", False)
    rt.feed_key("ctrl", False)
    time.sleep(0.1)
    assert not rt.is_running(entry.id)

    rt.set_armed(True)
    rt.feed_key("ctrl", True)
    rt.feed_key("f1", True)
    rt.feed_key("f1", False)
    rt.feed_key("ctrl", False)
    wait_until(lambda: rt.is_running(entry.id))
    rt.stop_all()


def test_mouse_trigger_needs_arming(app, lib):
    entry = entry_with(lib, Trigger(button="left", mode="toggle"))
    rt = TriggerRuntime(FakeBackend(), lib)
    rt.feed_button("left", True)
    rt.feed_button("left", False)
    time.sleep(0.1)
    assert not rt.is_running(entry.id)

    rt.set_armed(True)
    rt.feed_button("left", True)
    rt.feed_button("left", False)
    wait_until(lambda: rt.is_running(entry.id))
    rt.stop_all()


def test_disarming_stops_every_run(app, lib):
    entry = entry_with(lib, Trigger(combo="f4", mode="toggle"))
    rt = make_runtime(app, lib)
    rt.feed_key("f4", True)
    rt.feed_key("f4", False)
    wait_until(lambda: rt.is_running(entry.id))

    rt.set_armed(False)
    assert not rt.armed
    wait_until(lambda: not rt.is_running(entry.id))


# ---------------------------------------------------------------- modes


def test_toggle_starts_and_stops(app, lib):
    entry = entry_with(lib, Trigger(combo="f3", mode="toggle"))
    rt = make_runtime(app, lib)
    rt.feed_key("f3", True)
    wait_until(lambda: rt.is_running(entry.id))
    assert rt.status_text().startswith("Running Macro")
    rt.feed_key("f3", False)
    rt.feed_key("f3", True)
    wait_until(lambda: not rt.is_running(entry.id))
    rt.feed_key("f3", False)


def test_press_with_count_finishes_by_itself(app, lib):
    entry = entry_with(lib, Trigger(combo="f4", mode="press", count=2), steps=[Step("click", delay_ms=1)])
    rt = make_runtime(app, lib)
    rt.feed_key("f4", True)
    wait_until(lambda: not rt.is_running(entry.id))
    downs = [e for e in rt.backend.entries("button") if e[2]]
    assert len(downs) == 2
    rt.feed_key("f4", False)


def test_press_without_count_stops_on_release(app, lib):
    entry = entry_with(lib, Trigger(combo="f5", mode="press", count=0), steps=[Step("wait", delay_ms=60_000)])
    rt = make_runtime(app, lib)
    rt.feed_key("f5", True)
    wait_until(lambda: rt.is_running(entry.id))
    rt.feed_key("f5", False)
    wait_until(lambda: not rt.is_running(entry.id), timeout=2)


def test_hold_runs_while_held(app, lib):
    entry = entry_with(lib, Trigger(combo="f6", mode="hold"), steps=[Step("wait", delay_ms=60_000)])
    rt = make_runtime(app, lib)
    rt.feed_key("f6", True)
    wait_until(lambda: rt.is_running(entry.id))
    rt.feed_key("f6", False)
    wait_until(lambda: not rt.is_running(entry.id), timeout=2)


def test_release_mode_starts_on_release(app, lib):
    entry = entry_with(lib, Trigger(combo="f7", mode="release", count=1), steps=[Step("click", delay_ms=1)])
    rt = make_runtime(app, lib)
    rt.feed_key("f7", True)
    assert not rt.is_running(entry.id)
    rt.feed_key("f7", False)
    wait_until(lambda: len(rt.backend.entries("button")) >= 2)
    wait_until(lambda: not rt.is_running(entry.id))


def test_autorepeat_is_ignored(app, lib):
    entry = entry_with(lib, Trigger(combo="f8", mode="toggle"), steps=[Step("wait", delay_ms=60_000)])
    rt = make_runtime(app, lib)
    rt.feed_key("f8", True)
    rt.feed_key("f8", True)  # auto-repeat
    wait_until(lambda: rt.is_running(entry.id))
    rt.feed_key("f8", False)
    rt.feed_key("f8", True)
    wait_until(lambda: not rt.is_running(entry.id))
    rt.feed_key("f8", False)


def test_timer_waits_outside_window(app, lib, monkeypatch):
    import macrotool.runtime.trigger_runtime as tr

    entry = entry_with(
        lib, Trigger(combo="f9", mode="toggle", count=1, timer="09:00-17:00"), steps=[Step("click", delay_ms=1)]
    )
    inside = {"now": False}
    monkeypatch.setattr(tr, "in_window", lambda window, minute: inside["now"])
    rt = make_runtime(app, lib)
    rt.feed_key("f9", True)
    rt.feed_key("f9", False)
    wait_until(lambda: rt.is_running(entry.id))
    time.sleep(0.1)
    assert "waiting" in rt.status_text()
    assert not rt.backend.entries("button")

    inside["now"] = True
    wait_until(lambda: rt.backend.entries("button"))
    rt.feed_key("f9", True)
    wait_until(lambda: not rt.is_running(entry.id))
    rt.feed_key("f9", False)


def test_can_start_blocks_run(app, lib):
    entry = entry_with(lib, Trigger(combo="f10", mode="toggle"), steps=[Step("wait", delay_ms=60_000)])
    rt = make_runtime(app, lib, can_start=lambda: False)
    messages = []
    rt.message.connect(messages.append)
    rt.feed_key("f10", True)
    rt.feed_key("f10", False)
    assert not rt.is_running(entry.id)
    assert messages
    rt.feed_key("f10", True)
    rt.feed_key("f10", False)


def test_press_restarts_a_running_pass(app, lib):
    entry = entry_with(lib, Trigger(combo="f11", mode="press", count=2), steps=[Step("click", delay_ms=100)])
    rt = make_runtime(app, lib)
    rt.feed_key("f11", True)
    wait_until(lambda: rt.is_running(entry.id))
    rt.feed_key("f11", False)
    rt.feed_key("f11", True)
    assert rt.is_running(entry.id)
    rt.feed_key("f11", False)
    wait_until(lambda: not rt.is_running(entry.id))
