"""Every fault of every context in an ISS run, for the soundness tests.

The chip's first-fault record (m.ff) holds only the first fault, so an ADMIT fault of a
certified context that comes after another context's fault is not in it. In test_escert's
300 random programs, 69 of the 102 certified contexts ran after another context had faulted,
so checking m.ff alone could not have seen their ADMIT faults (3.4.1; none occurred). The
machine below records each one; the ISS calls _fault for every fault (commit, CONFIG and
LATE_HEAD).
"""

from __future__ import annotations

from esciss import Machine
from esciss.machine import FAULT_CAUSE

ADMIT = FAULT_CAUSE["ADMIT"]


class FaultLog(Machine):
    """A Machine that keeps (ctx, cause, subcode, pc) for every fault, in order."""

    def __init__(self, *args, **kwargs):
        self.faults: list[tuple[int, int, int, int]] = []
        super().__init__(*args, **kwargs)

    def _fault(self, k, cause, subcode, pc, tm, new_oe, record=True):
        self.faults.append((k, cause, subcode, pc))
        return super()._fault(k, cause, subcode, pc, tm, new_oe, record)

    def admit_faults(self, ctx: int) -> list[tuple[int, int, int, int]]:
        """Context ctx's ADMIT faults (a context faults once, so at most one)."""
        return [f for f in self.faults if f[0] == ctx and f[1] == ADMIT]
