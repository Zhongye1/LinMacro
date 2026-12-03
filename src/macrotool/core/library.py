"""The macro library: a flat list of macro entries and their files.

On disk:

    <root>/library.json          the macro index
    <root>/macros/<id>.json      one Macro file per entry

The index is written atomically, and every macro file is written with the
same atomic helper the single-document app used, so a crash never leaves a
half-written file. Macro files stay in the plain format `model.save()` writes,
so they can be exported, edited by hand, or opened by Macro Tool.
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from ..i18n import tr
from . import model
from .clicker import ClickerError, ClickerProfile
from .model import Macro
from .trigger import Trigger, TriggerError

FORMAT = "linmacro"
VERSION = 2
MAX_MACROS = 10_000


class LibraryError(ValueError):
    pass


def _atomic_write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@dataclass
class MacroEntry:
    id: str
    name: str
    enabled: bool = True
    trigger: Trigger = field(default_factory=Trigger)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "enabled": self.enabled,
            "trigger": self.trigger.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> MacroEntry:
        if not isinstance(data, dict):
            raise LibraryError("a macro entry must be an object")
        try:
            ident = str(data["id"])
            name = str(data["name"])
        except KeyError as e:
            raise LibraryError(f"a macro entry is missing {e.args[0]!r}") from None
        if not ident or not name:
            raise LibraryError("a macro entry needs an id and a name")
        raw_trigger = data.get("trigger")
        try:
            trigger = Trigger.from_dict(raw_trigger)
        except TriggerError:
            # A hand-edited or older entry must not take the whole library down.
            trigger = Trigger()
        # Older files kept the switch on the trigger; fold it into the macro so
        # a disabled trigger does not silently become active.
        trigger_enabled = True
        if isinstance(raw_trigger, dict):
            trigger_enabled = bool(raw_trigger.get("enabled", True))
        return cls(
            id=ident,
            name=name,
            enabled=bool(data.get("enabled", True)) and trigger_enabled,
            trigger=trigger,
        )


class Library:
    """The ordered list of macros kept in `<root>/library.json`."""

    def __init__(self, root: str | os.PathLike):
        self.root = Path(root)
        self.entries: list[MacroEntry] = []
        self.clickers: list[ClickerProfile] = []
        self.error = ""

    # ------------------------------------------------------------ storage
    @property
    def index_path(self) -> Path:
        return self.root / "library.json"

    def macro_path(self, macro_id: str) -> Path:
        return self.root / "macros" / f"{macro_id}.json"

    def load(self):
        self.entries = []
        self.clickers = []
        self.error = ""
        path = self.index_path
        if not path.exists():
            self.clickers.append(ClickerProfile(name=tr("Clicks")))
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            self.error = f"could not read {path.name}: {e}"
            return
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            self.error = f"{path.name} is not a LinMacro library"
            return
        try:
            seen_names: set[str] = set()
            seen_ids: set[str] = set()
            for item in data.get("macros", []):
                entry = MacroEntry.from_dict(item)
                if entry.id in seen_ids or entry.name in seen_names:
                    continue
                seen_ids.add(entry.id)
                seen_names.add(entry.name)
                self.entries.append(entry)
            for item in data.get("clickers", []):
                try:
                    self.clickers.append(ClickerProfile.from_dict(item))
                except ClickerError:
                    continue
        except (LibraryError, TypeError) as e:
            self.error = f"{path.name}: {e}"
        if not self.clickers:
            self.clickers.append(ClickerProfile(name=tr("Clicks")))

    def save(self):
        data = {
            "format": FORMAT,
            "version": VERSION,
            "macros": [e.to_dict() for e in self.entries],
            "clickers": [c.to_dict() for c in self.clickers],
        }
        _atomic_write(self.index_path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    # ------------------------------------------------------------ lookups
    def entry(self, macro_id: str) -> MacroEntry | None:
        return next((e for e in self.entries if e.id == macro_id), None)

    def entry_by_name(self, name: str) -> MacroEntry | None:
        return next((e for e in self.entries if e.name == name), None)

    def unique_name(self, base: str, exclude_id: str = "") -> str:
        base = " ".join(str(base).split()) or "Macro"
        if len(base) > 120:
            base = base[:120]
        taken = {e.name for e in self.entries if e.id != exclude_id}
        if base not in taken:
            return base
        n = 2
        while f"{base} {n}" in taken:
            n += 1
        return f"{base} {n}"

    # ------------------------------------------------------------ macro files
    def load_macro(self, macro_id: str) -> Macro:
        entry = self.entry(macro_id)
        if entry is None:
            raise LibraryError("no such macro")
        return model.load(self.macro_path(macro_id))

    def save_macro(self, macro_id: str, macro: Macro):
        if self.entry(macro_id) is None:
            raise LibraryError("no such macro")
        path = self.macro_path(macro_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        model.save(macro, path)

    # ------------------------------------------------------------ editing
    def add_macro(self, name: str = "Macro", macro: Macro | None = None) -> MacroEntry:
        if len(self.entries) >= MAX_MACROS:
            raise LibraryError(f"the library can hold at most {MAX_MACROS} macros")
        entry = MacroEntry(id=uuid.uuid4().hex, name=self.unique_name(name))
        self.entries.append(entry)
        self.save_macro(entry.id, macro or Macro())
        self.save()
        return entry

    def rename_macro(self, macro_id: str, name: str):
        entry = self.entry(macro_id)
        if entry is None:
            raise LibraryError("no such macro")
        entry.name = self.unique_name(name, exclude_id=macro_id)
        self.save()

    def set_enabled(self, macro_id: str, enabled: bool):
        entry = self.entry(macro_id)
        if entry is None:
            raise LibraryError("no such macro")
        entry.enabled = bool(enabled)
        self.save()

    def duplicate_macro(self, macro_id: str) -> MacroEntry:
        entry = self.entry(macro_id)
        if entry is None:
            raise LibraryError("no such macro")
        macro = self.load_macro(macro_id)
        copy = MacroEntry(
            id=uuid.uuid4().hex,
            name=self.unique_name(entry.name),
            enabled=entry.enabled,
            trigger=entry.trigger.copy(),
        )
        self.entries.append(copy)
        self.save_macro(copy.id, macro)
        self.save()
        return copy

    def remove_macro(self, macro_id: str):
        entry = self.entry(macro_id)
        if entry is None:
            return
        self.entries = [e for e in self.entries if e.id != macro_id]
        try:
            self.macro_path(macro_id).unlink()
        except FileNotFoundError:
            pass
        self.save()

    # ------------------------------------------------------------ clickers
    def clicker(self, clicker_id: str) -> ClickerProfile | None:
        return next((c for c in self.clickers if c.id == clicker_id), None)

    def unique_clicker_name(self, base: str, exclude_id: str = "") -> str:
        base = " ".join(str(base).split()) or tr("Clicks")
        taken = {c.name for c in self.clickers if c.id != exclude_id}
        if base not in taken:
            return base
        n = 2
        while f"{base} {n}" in taken:
            n += 1
        return f"{base} {n}"

    def add_clicker(self, name: str | None = None) -> ClickerProfile:
        profile = ClickerProfile(name=self.unique_clicker_name(name or tr("Clicks")))
        self.clickers.append(profile)
        self.save()
        return profile

    def remove_clicker(self, clicker_id: str):
        self.clickers = [c for c in self.clickers if c.id != clicker_id]
        if not self.clickers:
            self.clickers.append(ClickerProfile(name=tr("Clicks")))
        self.save()

    def save_clicker(self, profile: ClickerProfile):
        profile.name = self.unique_clicker_name(profile.name, exclude_id=profile.id)
        profile.validate()
        self.save()

    # ------------------------------------------------------------ import/export
    def import_macro(self, path: str | os.PathLike) -> MacroEntry:
        path = Path(path)
        try:
            macro = model.load(path)
        except (OSError, model.MacroError) as e:
            raise LibraryError(str(e)) from None
        return self.add_macro(path.stem, macro=macro)

    def export_macro(self, macro_id: str, path: str | os.PathLike):
        macro = self.load_macro(macro_id)
        model.save(macro, path)
