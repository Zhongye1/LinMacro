"""Compiles a step list (with loop/if markers) into a jump table.

The block markers are matched once when playback starts. Execution then walks
the list with a program counter, which keeps loops and branches cheap and
leaves the stored format flat and editable.
"""

from __future__ import annotations

from .model import STRUCTURAL, MacroError


class Program:
    def __init__(self, steps):
        # Disabled ordinary steps are skipped; markers always stay so the
        # block structure cannot change by unticking a row.
        self.steps = [s for s in steps if s.enabled or s.kind in STRUCTURAL]
        self.rows = [i for i, s in enumerate(steps) if s.enabled or s.kind in STRUCTURAL]
        self.loop_end: dict[int, int] = {}
        self.loop_start: dict[int, int] = {}
        self.if_skip: dict[int, int] = {}  # if/else -> where to go
        self.if_end: dict[int, int] = {}  # if/else -> matching end_if

        stack: list[dict] = []
        for i, step in enumerate(self.steps):
            kind = step.kind
            if kind == "loop":
                stack.append({"kind": "loop", "index": i})
            elif kind == "end_loop":
                if not stack or stack[-1]["kind"] != "loop":
                    raise MacroError("end loop without a matching loop")
                top = stack.pop()
                self.loop_end[top["index"]] = i
                self.loop_start[i] = top["index"]
            elif kind == "if":
                stack.append({"kind": "if", "index": i, "else": None})
            elif kind == "else":
                if not stack or stack[-1]["kind"] != "if" or stack[-1]["else"] is not None:
                    raise MacroError("else without a matching if")
                stack[-1]["else"] = i
            elif kind == "end_if":
                if not stack or stack[-1]["kind"] != "if":
                    raise MacroError("end if without a matching if")
                top = stack.pop()
                self.if_end[top["index"]] = i
                self.if_skip[top["index"]] = (top["else"] + 1) if top["else"] is not None else i + 1
                if top["else"] is not None:
                    self.if_end[top["else"]] = i
        if stack:
            kind, index = stack[-1]["kind"], stack[-1]["index"]
            row = self.rows[index] + 1
            raise MacroError(f"step {row}: this {kind} is never closed")

    def __len__(self):
        return len(self.steps)
