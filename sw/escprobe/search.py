"""The shortest value a device still accepts, found by trials (runs on the Pico too).

`threshold(trial, lo, hi, repeats)` assumes acceptance is monotonic: a target that
accepts a phase of v ticks accepts any longer one. `trial(v)` runs one transaction and
returns True if the device accepted it. Each value is tried `repeats` times and counts as
accepted only if every try was, rejected only if every try was; anything else is mixed.

A binary search between a rejected lo and an accepted hi finds the smallest value that
was accepted every time; the values just below it are then tried in turn, down to the
first one rejected every time, so a fuzzy edge is measured rather than hidden. The
result says how sharp the edge is: `sharp` when the largest value always rejected is one
below the smallest always accepted.

Never guessed: a device that does not accept even `hi` gets no threshold (None, reason
"rejects hi"), and one that accepts `lo` gets lo with reason "accepts lo", a bound: its
threshold is lo or below. MicroPython has no dataclasses, so the result is a dict.
"""


def low_is_probed(addr7):
    """Whether the "low" program (i2c.py) shortens any SCL low phase of a write to `addr7`: it
    does so only before a bit whose SDA level is the last bit's (low after the START). At 0x55,
    1010101 and a write's 0, every bit changes, so every trial would be the same, long one and
    the search would report that the device accepts the shortest."""
    last, byte = 0, (addr7 & 0x7F) << 1
    for i in range(7, -1, -1):
        bit = byte >> i & 1
        if bit == last:
            return True
        last = bit
    return False


class AddressedTrial:
    """A trial with its control: at value v, send `wrong` (an address no device on the bus
    has) and then `addr`; accepted only if `addr` is acknowledged and `wrong` is not. A
    device that acknowledges the wrong address (or a bus whose SDA stays low) would make
    every value look accepted, so each such value is recorded in `control_acks` and the
    trial counts as not accepted. `ack(addr7, v)` runs one transaction. `mode` is the probed
    quantity: "low" is refused at an address it cannot measure (low_is_probed)."""

    def __init__(self, ack, addr, wrong, mode=None):
        if mode == "low" and not low_is_probed(addr):
            raise ValueError("the SCL low probe cannot measure address 0x%02x: SDA changes before "
                             "each of its bits, and only a bit that repeats the last gets the "
                             "probed low phase" % addr)
        self.ack, self.addr, self.wrong = ack, addr, wrong
        self.control_acks = []

    def __call__(self, v):
        if self.ack(self.wrong, v):
            self.control_acks.append(v)
            return False
        return self.ack(self.addr, v)


def _verdict(trial, v, repeats, log):
    acc = 0
    for _ in range(repeats):
        if trial(v):
            acc += 1
    log.append((v, acc, repeats))
    if acc == repeats:
        return 1
    if acc == 0:
        return -1
    return 0


def threshold(trial, lo, hi, repeats=5, fuzz_limit=16):
    """The smallest v in [lo, hi] accepted on every try; see the module docstring."""
    log = []
    res = {"lo": lo, "hi": hi, "repeats": repeats, "threshold": None, "rejected_below": None,
           "sharp": False, "reason": "", "log": log}
    if _verdict(trial, hi, repeats, log) != 1:
        res["reason"] = "rejects hi"
        return res
    if _verdict(trial, lo, repeats, log) == 1:
        res["threshold"], res["reason"] = lo, "accepts lo"
        return res
    a, b = lo, hi                       # b accepted every time; a not
    while b - a > 1:
        mid = (a + b) // 2
        if _verdict(trial, mid, repeats, log) == 1:
            b = mid
        else:
            a = mid
    res["threshold"] = b
    # walk down from b - 1 to the first value rejected every time
    v, steps = b - 1, 0
    while v >= lo and steps < fuzz_limit:
        seen = [x for x in log if x[0] == v]
        verdict = (1 if seen[-1][1] == seen[-1][2] else (-1 if seen[-1][1] == 0 else 0)) \
            if seen else _verdict(trial, v, repeats, log)
        if verdict == -1:
            res["rejected_below"] = v
            break
        v, steps = v - 1, steps + 1
    res["sharp"] = res["rejected_below"] == b - 1
    if not res["sharp"]:
        res["reason"] = "a fuzzy edge" if res["rejected_below"] is not None else "no rejection found below"
    return res
