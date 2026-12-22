"""The contract oracle: a hostile peer inside the envelope, and a judge of the pins.

Nothing here reads the program. `observe()` runs an image on the ISS against a closed-loop
open-drain peer and records three pin channels (controller drive, peer drive, resolved
level), the host mailbox and the IRQ. `judge()` checks the contract's rules on that
record alone. The same oracle judges the hand-written controller and generated ones.

The peer makes three choices for every SCL clock, independently, each inside the
contract's `peer` rules:

  hold     ticks it keeps SCL low after the controller releases it (None: for ever)
  valid    ticks after the controller's SCL fall at which its own bit (ACK or read data)
           is on SDA; before that it drives the opposite value, the worst it may do
  release  ticks after the SCL fall that ends its bit at which it lets SDA go, when the
           next bit is the controller's; it holds SDA low until then

A controller that samples before `valid`, or sets up its own bit before `release`, gets a
wrong bit or a setup violation on some legal choice.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from esciss import Machine

CHANNELS = ["core_tick", "controller_low_mask", "peer_low_mask", "resolved_high_mask"]


@dataclass(frozen=True)
class Transaction:
    command: int
    nacks: int = 0              # bit i: the target NACKs byte i (chronological)
    received: int = 0xA5        # the byte the target sends when the command reads


def bits(byte):
    return [(byte >> i) & 1 for i in range(7, -1, -1)]


def phases(contract, tx: Transaction):
    """Expected clocks: (role, bit, owner). Independent of any instruction address."""
    c = contract.command
    field = lambda hi_lo: (tx.command >> hi_lo[1]) & ((1 << (hi_lo[0] - hi_lo[1] + 1)) - 1)
    address = field(c["address"]) << 1
    writes = [address, field(c["register"])]
    if tx.command >> c["write_data_bit"] & 1:
        writes.append(field(c["data"]))
    read = tx.command >> c["read_bit"] & 1
    if read:
        writes.append(address | 1)
    out = []
    for i, byte in enumerate(writes):
        if read and i == len(writes) - 1:
            out.append(("repeated START", 1, "controller"))
        out.extend(("write", b, "controller") for b in bits(byte))
        out.append(("ack", (tx.nacks >> i) & 1, "peer"))
    if read:
        out.extend(("read", b, "peer") for b in bits(tx.received))
        out.append(("nack", 1, "controller"))
    return out + [("STOP", 0, "controller")]


def byte_count(contract, tx):
    c = contract.command
    return 2 + (tx.command >> c["write_data_bit"] & 1) + (tx.command >> c["read_bit"] & 1)


def expected_reply(contract, tx):
    count = byte_count(contract, tx)
    acks = int(f"{tx.nacks & ((1 << count) - 1):0{count}b}"[::-1], 2)
    data = tx.received if tx.command >> contract.command["read_bit"] & 1 else 0
    return (acks << 8) | data


def transcript(contract, transactions):
    out = []
    for tx in transactions:
        out.append(["start"])
        for role, bit, _ in phases(contract, tx):
            out.append(["rise", bit])
            if role in {"repeated START", "STOP"}:
                out.append([role])
    return out


def plan(contract, transactions):
    return [p for tx in transactions for p in phases(contract, tx)]


def random_choices(contract, transactions, rng: random.Random, long_holds=0.05):
    """Per-clock peer choices drawn inside the envelope, edges included."""
    hold_max = contract.ticks("peer.hold")
    valid_max = contract.ticks("peer.data_valid")
    release_max = contract.ticks("peer.release")
    pick = lambda hi: rng.choice([0, hi, rng.randint(0, hi)]) if hi else 0
    choices = []
    for _ in plan(contract, transactions):
        hold = rng.choice([0, rng.randint(0, 40), hold_max if rng.random() < long_holds else rng.randint(0, 200)])
        choices.append({"hold": hold, "valid": pick(valid_max), "release": pick(release_max)})
    return choices


def peer_choices(contract, transactions, hold=0, valid=None, release=None):
    """The same choice on every clock; valid and release default to the envelope's edge."""
    valid = contract.ticks("peer.data_valid") if valid is None else valid
    release = contract.ticks("peer.release") if release is None else release
    return [{"hold": hold, "valid": valid, "release": release} for _ in plan(contract, transactions)]


class Peer:
    """Closed-loop open-drain target; records the three pin channels."""

    def __init__(self, contract, transactions, choices):
        self.scl = 1 << contract.pins["SCL"]
        self.sda = 1 << contract.pins["SDA"]
        self.plan = plan(contract, transactions)
        if len(choices) != len(self.plan):
            raise ValueError("one peer choice per clock")
        self.choices = choices
        self.index = -1               # clock whose low phase is running (from its SCL fall)
        self.fall = self.release_at = None
        self.ctrl_low = False
        self.trace = []
        self.drive_high = []

    def _sda_low(self, tick):
        i = self.index
        if not 0 <= i < len(self.plan):
            return False
        role, bit, owner = self.plan[i]
        since = tick - self.fall
        if owner == "peer":
            valid = self.choices[i]["valid"]
            value = bit if since >= valid else 1 - bit
            return value == 0
        # The controller's bit: a peer that owned the previous bit holds SDA low until
        # its release, the worst it may do.
        return bool(i) and self.plan[i - 1][2] == "peer" and since < self.choices[i]["release"]

    def __call__(self, tick, out, oe):
        pair = self.scl | self.sda
        if tick < 0:
            return pair
        if oe & out & pair:
            self.drive_high.append(tick)
        controller_low = oe & ~out & pair
        low_now = bool(controller_low & self.scl)
        if low_now and not self.ctrl_low:
            self.index += 1
            self.fall, self.release_at = tick, None
        if self.ctrl_low and not low_now:
            self.release_at = tick
        self.ctrl_low = low_now
        peer_low = 0
        if 0 <= self.index < len(self.plan):
            hold = self.choices[self.index]["hold"]
            if not low_now and self.release_at is not None and (hold is None or tick < self.release_at + hold):
                peer_low |= self.scl
            if self._sda_low(tick):
                peer_low |= self.sda
        level = pair & ~(controller_low | peer_low)
        row = [controller_low, peer_low, level]
        if not self.trace or self.trace[-1][1:] != row:
            self.trace.append([tick, *row])
        return level | (0xFF & ~pair)


def observe(image, contract, transactions, queued_at, choices, limit=None):
    """Run the image with the peer; record pins, mailbox and IRQ. No program symbols."""
    peer = Peer(contract, transactions, choices)
    ctx = contract.context
    machine = Machine(image, board=peer, record=False)
    host = dict(zip(queued_at, (tx.command for tx in transactions)))
    holds = [c["hold"] for c in choices]
    stuck = any(h is None for h in holds)
    limit = limit or (max(queued_at) + 40_000 * len(transactions) + sum(h or 0 for h in holds)
                      + (contract.ticks("timeout.after") + 2_000 if stuck else 0))
    replies, irq = [], None
    pair = peer.scl | peer.sda
    for _ in range(limit):
        if machine.now in host:
            machine.host_rx_push(ctx, host[machine.now])
        machine.run(1, stop_when_idle=False)
        state = machine.ctx[ctx]
        if irq is None and state.irq_pending:
            irq = [machine.now, state.irq_code]
        if state.tx:                    # one host pop per edge, as the hardware allows
            replies.append([machine.now, machine.host_tx_pop(ctx)])
        last = peer.trace[-1]
        if irq is not None and machine.now >= irq[0] + 400 and not last[1] & pair:
            break
        if len(replies) == len(transactions) and machine.now > max(queued_at) and \
                last[3] & pair == pair and machine.now >= last[0] + 400:
            break
    return {"line_transitions": peer.trace, "replies": replies, "irq": irq,
            "fault": bool(machine.ff.valid), "drive_high_ticks": peer.drive_high[:4],
            "end_tick": machine.now, "queued_at": list(queued_at),
            "choices": choices, "transactions": [tx.__dict__ for tx in transactions]}


def _edges(trace, mask, column):
    """Ticks at which channel `column` changes for `mask`: [(tick, new_high_bool)]."""
    out, prev = [], None
    for row in trace:
        v = bool(row[column] & mask)
        if prev is not None and v != prev:
            out.append((row[0], v))
        prev = v
    return out


def wire_events(trace, scl, sda):
    """Decode the resolved lines: rise (with SDA), fall, start, repeated START, STOP."""
    events, bus, busy = [], scl | sda, False
    for tick, _, _, level in trace:
        if level & scl and not bus & scl:
            events.append([tick, "rise", int(bool(level & sda))])
        elif bus & scl and not level & scl:
            events.append([tick, "fall"])
        if level & bus & scl and (level ^ bus) & sda:
            if level & sda:
                events.append([tick, "STOP"])
                busy = False
            else:
                events.append([tick, "repeated START" if busy else "start"])
                busy = True
        bus = level
    return events


def judge(contract, transactions, obs):
    """Return the violated rules, earliest first; [] when the observation meets the contract."""
    scl, sda = 1 << contract.pins["SCL"], 1 << contract.pins["SDA"]
    t = contract.ticks
    trace = obs["line_transitions"]
    found = []

    def fail(rule, tick, **detail):
        found.append({"rule": rule, "tick": tick, **detail})

    if obs["drive_high_ticks"]:
        fail("open-drain", obs["drive_high_ticks"][0])
    if obs["fault"]:
        fail("no-fault", obs["end_tick"])

    holds = [c["hold"] for c in obs["choices"]]
    after = t("timeout.after")
    accept = t("peer.hold")
    stalled = next((i for i, h in enumerate(holds) if h is None or h >= after), None)
    ambiguous = next((i for i, h in enumerate(holds) if h is not None and accept < h < after), None)
    if ambiguous is not None and (stalled is None or ambiguous < stalled):
        raise ValueError(f"clock {ambiguous}: hold {holds[ambiguous]} lies between the served and stuck bounds")

    ctrl_scl = _edges(trace, scl, 1)             # (tick, now_low)
    falls = [tick for tick, low in ctrl_scl if low]
    releases = [tick for tick, low in ctrl_scl if not low]
    events = wire_events(trace, scl, sda)
    rises = [e[0] for e in events if e[1] == "rise"]
    resolved_sda = _edges(trace, sda, 3)          # (tick, now_high)
    ctrl_sda = _edges(trace, sda, 1)

    clocks = plan(contract, transactions)
    if stalled is not None:
        if len(releases) <= stalled:
            fail("stall-reached", obs["end_tick"], expected_clock=stalled, releases=len(releases))
            return sorted(found, key=lambda v: v["tick"])
        e = releases[stalled]
        irq_by = e + after + t("timeout.irq_within")
        free_by = e + after + t("timeout.release_within")
        if obs["irq"] is None or obs["irq"][1] != contract.irq or obs["irq"][0] > irq_by:
            fail("timeout.irq_within", irq_by, observed=obs["irq"], expected=[irq_by, contract.irq])
        drive = next((row[1] for row in reversed(trace) if row[0] <= free_by), None)
        later = [row for row in trace if row[0] > free_by and row[1] & (scl | sda)]
        if drive is None or drive & (scl | sda) or later:
            fail("timeout.release_within", free_by, observed=drive)
        if obs["irq"] is not None and obs["irq"][0] < e + accept:
            fail("peer.hold", obs["irq"][0], note="IRQ before the served hold ran out")
        lengths = [len(phases(contract, tx)) for tx in transactions]
        finished = sum(1 for k in range(len(lengths)) if sum(lengths[:k + 1]) <= stalled)
        expected = [expected_reply(contract, tx) for tx in transactions[:finished]]
        if [r[1] for r in obs["replies"]] != expected:
            fail("timeout.no-reply", obs["end_tick"], expected=expected, observed=obs["replies"])
        clocks = clocks[:stalled + 1]
        falls, releases = falls[:stalled + 1], releases[:stalled + 1]
    else:
        if obs["irq"] is not None:
            fail("peer.hold", obs["irq"][0], note="IRQ while every hold was served", irq=obs["irq"])
        want = transcript(contract, transactions)
        got = [[e[1], *e[2:]] for e in events if e[1] != "fall"]
        for index in range(max(len(want), len(got))):
            w = want[index] if index < len(want) else None
            g = got[index] if index < len(got) else None
            if w != g:
                tick = [e for e in events if e[1] != "fall"][index][0] if g else obs["end_tick"]
                fail("transcript", tick, index=index, expected=w, observed=g)
                break
        expected = [expected_reply(contract, tx) for tx in transactions]
        stops = [e[0] for e in events if e[1] == "STOP"]
        if [r[1] for r in obs["replies"]] != expected:
            fail("reply-value", obs["replies"][0][0] if obs["replies"] else obs["end_tick"],
                 expected=expected, observed=obs["replies"])
        for (tick, _), stop in zip(obs["replies"], stops):
            if tick > stop + t("controller.reply"):
                fail("controller.reply", tick, stop=stop)
        if found:
            return sorted(found, key=lambda v: v["tick"])

    # Clock timing: clock i runs from controller fall i to fall i+1.
    rise_after = lambda tick: next((r for r in rises if r >= tick), None)
    for i, (role, bit, owner) in enumerate(clocks):
        if i >= len(falls) or i >= len(releases):
            break
        f, e = falls[i], releases[i]
        if e - f < t("controller.t_low"):
            fail("controller.t_low", e, clock=i, observed=e - f)
        if i == stalled:
            break
        r = rise_after(e)
        if r is None:
            continue
        nf = falls[i + 1] if i + 1 < len(falls) else None
        if nf is not None and nf - r < t("controller.t_high"):
            fail("controller.t_high", nf, clock=i, observed=nf - r)
        if i + 1 < len(releases) and (role != "STOP"):
            r2 = rise_after(releases[i + 1])
            if r2 is not None and r2 - r < t("controller.t_period"):
                fail("controller.t_period", r2, clock=i, observed=r2 - r)
            in_byte = role in {"write", "read"} and i + 1 < len(clocks) and \
                clocks[i + 1][0] in {"write", "read", "ack", "nack"}
            if "controller.t_period_max" in contract.rules and in_byte and r2 is not None and \
                    holds[i] == 0 and holds[i + 1] == 0 and r2 - r > t("controller.t_period_max"):
                fail("controller.t_period_max", r2, clock=i, observed=r2 - r)
        changes = [tick for tick, _ in ctrl_sda if f <= tick < e]
        if changes and changes[0] - f < t("controller.t_hd_dat"):
            fail("controller.t_hd_dat", changes[0], clock=i, observed=changes[0] - f)
        if owner == "controller":
            last = max((tick for tick, _ in resolved_sda if tick <= r), default=None)
            if last is not None and last > f and r - last < t("controller.t_su_dat"):
                fail("controller.t_su_dat", r, clock=i, observed=r - last)
        if role == "repeated START" or role == "STOP":
            edge = next((tick for tick, high in resolved_sda if tick > r and high == (role == "STOP")), None)
            key = "controller.t_su_sto" if role == "STOP" else "controller.t_su_sta"
            if edge is None or edge - r < t(key):
                fail(key, edge if edge is not None else r, clock=i, observed=None if edge is None else edge - r)
            if role == "repeated START" and nf is not None and edge is not None and nf - edge < t("controller.t_hd_sta"):
                fail("controller.t_hd_sta", nf, clock=i, observed=nf - edge)
    starts = [e[0] for e in events if e[1] == "start"]
    stops = [e[0] for e in events if e[1] == "STOP"]
    if stalled is not None:
        starts = [s for s in starts if s < releases[-1]]
    for s in starts:
        nf = next((x for x in falls if x > s), None)
        if nf is not None and nf - s < t("controller.t_hd_sta"):
            fail("controller.t_hd_sta", nf, observed=nf - s)
    for stop, start in zip(stops, starts[1:]):
        if start - stop < t("controller.t_buf"):
            fail("controller.t_buf", start, observed=start - stop)
    return sorted(found, key=lambda v: v["tick"])
