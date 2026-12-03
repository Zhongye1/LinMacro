import threading

import pytest
from fakes import FakeBackend

from macrotool.core import expr
from macrotool.core.engine import Player
from macrotool.core.model import Macro, MacroError, Step


def run(macro, backend=None, timeout=5, **kw):
    backend = backend or FakeBackend()
    done = threading.Event()
    results = []
    p = Player(backend, macro, on_finish=lambda r: (results.append(r), done.set()), **kw)
    p.start()
    assert done.wait(timeout), "playback did not finish"
    return backend, results[0], p


# ---------------------------------------------------------------- expressions


def test_expression_basics():
    variables = {"x": 3, "name": "farm"}
    assert expr.evaluate("x * 2 + 1", variables) == 7
    assert expr.evaluate("name + '-2'", variables) == "farm-2"
    assert expr.evaluate_bool("x > 2 and x < 5", variables) is True
    assert expr.evaluate_number("'12'", variables) == 12
    assert expr.evaluate("len(name)", variables) == 4


def test_expression_rejects_unsafe_input():
    for bad in ('__import__("os")', "x.y", "[1,2]", "lambda: 1", "1 / 0", "1 << 2"):
        with pytest.raises(expr.ExprError):
            expr.evaluate(bad, {})


# ---------------------------------------------------------------- model


def test_new_step_kinds_roundtrip():
    steps = [
        Step("loop", expr="3"),
        Step("set", var="n", expr="n + 1"),
        Step("if", expr="n > 1"),
        Step("call", target="Other"),
        Step("else"),
        Step("end_if"),
        Step("end_loop"),
    ]
    macro = Macro(steps=steps)
    data = macro.to_dict()
    assert data["version"] == 3
    again = Macro.from_dict(data)
    assert again.steps == steps


def test_v2_files_still_load():
    data = {
        "format": "macro-tool",
        "version": 2,
        "steps": [{"kind": "click", "x": 1, "y": 2}, {"kind": "wait", "delay_ms": 5}],
    }
    macro = Macro.from_dict(data)
    assert [s.kind for s in macro.steps] == ["click", "wait"]


def test_unbalanced_blocks_are_rejected():
    bad = [
        [Step("loop", expr="2"), Step("click")],
        [Step("end_loop")],
        [Step("if", expr="1"), Step("else"), Step("else"), Step("end_if")],
        [Step("else")],
        [Step("if", expr="1"), Step("end_if"), Step("end_if")],
    ]
    for steps in bad:
        with pytest.raises(MacroError):
            Macro(steps=steps).validate()
        with pytest.raises(MacroError):
            Macro.from_dict({"format": "macro-tool", "version": 3, "steps": [s.to_dict() for s in steps]})


def test_kind_specific_validation():
    for step in (Step("loop"), Step("if"), Step("set", var="x"), Step("set", expr="1"), Step("call")):
        with pytest.raises(MacroError):
            step.validate()


# ---------------------------------------------------------------- playback


def test_loop_repeats_steps():
    macro = Macro(steps=[Step("loop", expr="3"), Step("click", delay_ms=1), Step("end_loop", delay_ms=1)])
    backend, result, _ = run(macro)
    assert result.reason == "done"
    assert len([e for e in backend.entries("button") if e[2]]) == 3


def test_nested_loops():
    macro = Macro(
        steps=[
            Step("loop", expr="2"),
            Step("loop", expr="3"),
            Step("click", delay_ms=1),
            Step("end_loop"),
            Step("end_loop"),
        ]
    )
    backend, result, _ = run(macro)
    assert result.reason == "done"
    assert len([e for e in backend.entries("button") if e[2]]) == 6


def test_loop_count_comes_from_a_variable():
    macro = Macro(
        steps=[Step("set", var="n", expr="2 + 2"), Step("loop", expr="n"), Step("click", delay_ms=1), Step("end_loop")]
    )
    backend, result, _ = run(macro)
    assert result.reason == "done"
    assert len([e for e in backend.entries("button") if e[2]]) == 4


def test_if_else_picks_a_branch():
    def play(value):
        macro = Macro(
            steps=[
                Step("set", var="x", expr=str(value)),
                Step("if", expr="x > 3"),
                Step("click", delay_ms=1),
                Step("else"),
                Step("key", key="a"),
                Step("end_if"),
            ]
        )
        return run(macro)

    backend, _, _ = play(5)
    assert backend.entries("button") and not backend.entries("key")
    backend, _, _ = play(1)
    assert not backend.entries("button") and backend.entries("key") == [("key", "a", True), ("key", "a", False)]


def test_if_without_else_skips_the_body():
    macro = Macro(steps=[Step("if", expr="0"), Step("click"), Step("end_if"), Step("key", key="b")])
    backend, _, _ = run(macro)
    assert not backend.entries("button")
    assert backend.entries("key")[0] == ("key", "b", True)


def test_variables_are_reported():
    seen = []
    macro = Macro(steps=[Step("set", var="count", expr="1 + 1")])
    run(macro, on_variables=lambda v: seen.append(dict(v)))
    assert seen[-1]["count"] == 2


def test_call_runs_another_macro():
    sub = Macro(steps=[Step("click", delay_ms=1)])
    macro = Macro(steps=[Step("call", target="Sub"), Step("call", target="Sub")])
    backend, result, _ = run(macro, resolve_macro=lambda name: sub if name == "Sub" else None)
    assert result.reason == "done"
    assert len([e for e in backend.entries("button") if e[2]]) == 2


def test_call_missing_macro_is_an_error():
    macro = Macro(steps=[Step("call", target="Nope")])
    _, result, _ = run(macro, resolve_macro=lambda name: None)
    assert result.reason == "error" and "not found" in result.error


def test_call_depth_is_limited():
    def resolve(name):
        return Macro(steps=[Step("call", target="Loop")])

    _, result, _ = run(Macro(steps=[Step("call", target="Loop")]), resolve_macro=resolve)
    assert result.reason == "error" and "deep" in result.error


def test_disabled_ordinary_steps_are_skipped_but_markers_stay():
    macro = Macro(
        steps=[
            Step("loop", expr="2"),
            Step("click", enabled=False),
            Step("end_loop"),
            Step("key", key="a", enabled=False),
        ]
    )
    backend, _, _ = run(macro)
    assert not backend.entries("button") and not backend.entries("key")


def test_loop_budget_stops_runaway_nesting(monkeypatch):
    import macrotool.core.engine as engine

    monkeypatch.setattr(engine, "MAX_STEPS", 500)
    macro = Macro(
        steps=[
            Step("loop", expr="100000"),
            Step("loop", expr="100000"),
            Step("set", var="n", expr="n + 1"),
            Step("end_loop"),
            Step("end_loop"),
        ]
    )
    _, result, _ = run(macro)
    assert result.reason == "error" and "too many steps" in result.error


def test_progress_uses_original_rows():
    rows = []
    macro = Macro(steps=[Step("loop", expr="2"), Step("click", delay_ms=1), Step("end_loop")])
    run(macro, on_progress=lambda p: rows.append(p.row), progress_interval_s=0)
    assert rows and set(rows) == {1}


def test_stop_after_ends_a_loop():
    macro = Macro(steps=[Step("loop", expr="1000000"), Step("wait", delay_ms=10), Step("end_loop")], stop_after_s=0.15)
    _, result, _ = run(macro)
    assert result.reason == "done"
    assert result.seconds >= 0.14
