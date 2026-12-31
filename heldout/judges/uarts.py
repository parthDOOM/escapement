"""Asynchronous characters: sending them as a party, and reading them off a recorded line."""
from bench import HIGH, LOW, at


def send(party, pin, byte, bit_us, bits=8, parity=None, stops=1.0, bad_stop=False, low=LOW, high=HIGH):
    """Send one character. Bit edges are placed from the start edge, so the error does not add up."""
    t0 = party.t
    data = [byte >> i & 1 for i in range(bits)]
    if parity is not None:
        data.append(sum(data) + parity & 1)
    for n, b in enumerate([0] + data):
        yield from sleep(party, t0 + n * bit_us * 1000 / party.ns)
        party.pull(pin, high if b else low)
    yield from sleep(party, t0 + (1 + len(data)) * bit_us * 1000 / party.ns)
    party.pull(pin, low if bad_stop else high)
    yield from sleep(party, t0 + (1 + len(data) + stops) * bit_us * 1000 / party.ns)
    party.pull(pin, high)


def sleep(party, tick):
    if round(tick) > party.t:
        yield 0, round(tick)


def read(levels, bit, bits=8, parity=None, start=0):
    """[(tick of the start edge, byte, parity right, stop bit)] of a line that rests high. `bit` in ticks. A start bit
    that is not low at its middle is a glitch."""
    out, free = [], start
    for t, x in levels[1:]:
        if x or t < free:
            continue
        if at(levels, round(t + bit / 2)):
            continue
        v = [at(levels, round(t + (n + 1.5) * bit)) for n in range(bits + (parity is not None) + 1)]
        ok = parity is None or (sum(v[:bits + 1]) & 1) == parity
        out.append((t, sum(b << i for i, b in enumerate(v[:bits])), ok, v[-1]))
        free = t + (bits + (parity is not None) + 1.5) * bit
    return out
