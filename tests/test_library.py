import json

import pytest

from macrotool.core import model
from macrotool.core.library import Library, LibraryError
from macrotool.core.model import Macro, Step
from macrotool.core.trigger import Trigger


def make(tmp_path):
    lib = Library(tmp_path)
    lib.load()
    return lib


def test_add_and_reload(tmp_path):
    lib = make(tmp_path)
    entry = lib.add_macro("Farm", macro=Macro(steps=[Step("click", x=1, y=2)]))
    assert entry.name == "Farm"
    assert lib.macro_path(entry.id).exists()

    again = Library(tmp_path)
    again.load()
    assert [e.name for e in again.entries] == ["Farm"]
    assert again.load_macro(entry.id).steps == [Step("click", x=1, y=2)]


def test_names_stay_unique(tmp_path):
    lib = make(tmp_path)
    a = lib.add_macro("Farm")
    b = lib.add_macro("Farm")
    assert a.name == "Farm" and b.name == "Farm 2"
    lib.rename_macro(b.id, "Farm")
    assert lib.entry(b.id).name == "Farm 2"
    lib.rename_macro(b.id, "Fisher")
    assert lib.entry(b.id).name == "Fisher"
    lib.rename_macro(a.id, "Fisher")
    assert lib.entry(a.id).name == "Fisher 2"


def test_duplicate_and_remove(tmp_path):
    lib = make(tmp_path)
    entry = lib.add_macro("A", macro=Macro(steps=[Step("key", key="a")]))
    copy = lib.duplicate_macro(entry.id)
    assert copy.id != entry.id and copy.name == "A 2"
    assert lib.load_macro(copy.id).steps == [Step("key", key="a")]

    path = lib.macro_path(entry.id)
    lib.remove_macro(entry.id)
    assert not path.exists()
    assert [e.id for e in lib.entries] == [copy.id]


def test_trigger_roundtrip(tmp_path):
    lib = make(tmp_path)
    entry = lib.add_macro("Timed")
    entry.trigger = Trigger(combo="ctrl+f1", mode="hold", count=3, force_stop=True, timer="22:00-06:00")
    lib.save()

    again = Library(tmp_path)
    again.load()
    trigger = again.entry(entry.id).trigger
    assert trigger.combo == "ctrl+f1"
    assert trigger.mode == "hold"
    assert trigger.count == 3
    assert trigger.force_stop is True
    assert trigger.timer == "22:00-06:00"


def test_bad_index_keeps_defaults(tmp_path):
    (tmp_path / "library.json").write_text("{nope")
    lib = make(tmp_path)
    assert lib.error and lib.entries == []

    (tmp_path / "library.json").write_text(json.dumps({"format": "something-else"}))
    lib = make(tmp_path)
    assert lib.error and lib.entries == []


def test_bad_entry_trigger_falls_back(tmp_path):
    data = {
        "format": "linmacro",
        "version": 1,
        "macros": [{"id": "x", "name": "M", "trigger": {"mode": "nope"}}],
    }
    (tmp_path / "library.json").write_text(json.dumps(data))
    lib = make(tmp_path)
    assert [e.name for e in lib.entries] == ["M"]
    assert lib.entry("x").trigger.mode == "toggle"


def test_legacy_groups_are_flattened(tmp_path):
    data = {
        "format": "linmacro",
        "version": 1,
        "groups": ["Fishing", "Mining"],
        "macros": [
            {"id": "a", "name": "Cast", "group": "Fishing"},
            {"id": "b", "name": "Dig", "group": "Mining"},
            {"id": "c", "name": "Fish", "group": "Fishing"},
        ],
    }
    (tmp_path / "library.json").write_text(json.dumps(data))
    lib = make(tmp_path)
    assert [e.name for e in lib.entries] == ["Cast", "Dig", "Fish"]

    lib.save()
    saved = json.loads((tmp_path / "library.json").read_text())
    assert "groups" not in saved
    assert all("group" not in entry for entry in saved["macros"])


def test_legacy_trigger_enabled_disables_the_macro(tmp_path):
    data = {
        "format": "linmacro",
        "version": 1,
        "macros": [
            {"id": "off", "name": "Off", "trigger": {"combo": "f1", "enabled": False}},
            {"id": "on", "name": "On", "enabled": True, "trigger": {"combo": "f2"}},
        ],
    }
    (tmp_path / "library.json").write_text(json.dumps(data))
    lib = make(tmp_path)
    assert lib.entry("off").enabled is False
    assert lib.entry("on").enabled is True


def test_legacy_clicker_trigger_enabled_disables_the_profile(tmp_path):
    data = {
        "format": "linmacro",
        "version": 1,
        "macros": [],
        "clickers": [{"id": "c1", "name": "Old", "trigger": {"combo": "f1", "enabled": False}}],
    }
    (tmp_path / "library.json").write_text(json.dumps(data))
    lib = make(tmp_path)
    assert lib.clicker("c1").enabled is False


def test_import_and_export(tmp_path):
    src = tmp_path / "outside.json"
    model.save(Macro(steps=[Step("wait", delay_ms=5)], repeat=2), src)

    lib = Library(tmp_path / "lib")
    lib.load()
    entry = lib.import_macro(src)
    assert entry.name == "outside"
    assert lib.load_macro(entry.id).repeat == 2

    out = tmp_path / "copy.json"
    lib.export_macro(entry.id, out)
    assert model.load(out).steps == [Step("wait", delay_ms=5)]

    with pytest.raises(LibraryError):
        lib.import_macro(tmp_path / "missing.json")
