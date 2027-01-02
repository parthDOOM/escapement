"""What can go wrong, said in one way everywhere."""
from __future__ import annotations


class Problem(Exception):
    """A refusal. `code` is stable and meant for programs; `field` is the user's own, as `peer.steps[1].expect`."""

    def __init__(self, code, message, field=None, expected=None, actual=None, next=None, confirmed=None):  # noqa: A002
        super().__init__(message)
        self.code, self.message, self.field = code, message, field
        self.expected, self.actual, self.next = expected, actual, next
        self.confirmed = confirmed       # on a board: the last thing that is known to have happened

    def record(self):
        names = ("code", "message", "field", "expected", "actual", "confirmed", "next")
        return {k: getattr(self, k) for k in names if getattr(self, k) is not None}

    def __str__(self):
        out = f"{self.field}: {self.message}" if self.field else self.message
        if self.expected is not None:
            out += f"\n  expected {self.expected}"
        if self.actual is not None:
            out += f"\n  found    {self.actual}"
        if self.confirmed is not None:
            out += f"\n  last confirmed: {self.confirmed}"
        return out + (f"\n  next: {self.next}" if self.next else "")


# what the command returns to the shell
OK, MISMATCH, BAD_INPUT, NOT_CHECKED, BROKEN = 0, 1, 2, 3, 4


def exit_status(problem):
    kind = problem.code.split(".")[0]
    return {"peer": MISMATCH, "timing": NOT_CHECKED, "bundle": BAD_INPUT, "admission": NOT_CHECKED, "target": NOT_CHECKED,
            "install": BROKEN, "tool": BROKEN, "board": BROKEN}.get(kind, BAD_INPUT)
