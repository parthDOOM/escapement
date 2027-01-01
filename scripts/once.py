"""Does a numbered command take effect exactly once while copies of the program stop and are replaced? python scripts/once.py

The device is test/pairs/tally.asm, a counter behind a UART, whose rules are at its head. A peer sends it commands 1, 2, 3
..., does not hear one of the answers, and repeats that command under its number. Four things are counted apart: the
requests the peer sent, the answers it took, the commands it believes done, and the changes of the value on the chip's
tape, each with the command it was made for. The value at the end is not enough to go by: a command done twice and
another left out give the same one.

  every tick   the driving copy of a pair is stopped at each tick of a session, once the lead copy and once the understudy
  replaced     another build is written into the silent copy, joins, takes the pins, and then the driver is stopped
  one copy     the same program alone is stopped and started again 200 ticks later, and the peer has to repeat
  planted      a device that counts a repeated command again, and one that also leaves out a later one to make up for it

With --stop TICK it shows one stop alone, in a few seconds: the same session and the same tick for one copy and for a pair,
and a record with one change too many, which has to be refused. Nobody starts the stopped copy again.

The chip is the simulator. test/cosim runs the first on its Verilog."""
from __future__ import annotations

import argparse
import json
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import takeovers as T  # noqa: E402
from interrupted import install  # noqa: E402
from repair import Chip  # noqa: E402
from escasm import assemble  # noqa: E402
from escert import certify  # noqa: E402
from eschost import Host  # noqa: E402
from eschost.live import plan_update, with_understudy  # noqa: E402
from escmodels import Board  # noqa: E402
from escmodels.board import Device  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
FILE = REPO / "test" / "pairs" / "tally.asm"
SOURCE = FILE.read_text(encoding="utf-8")
BIT, TX, RX, STATE, START = 50, 0, 1, 0x10, 40
ASK, REFUSED = 0, 0x80
# command 1; command 2, whose first answer is not heard; a question; command 3; one that was done long ago; a question
SESSION = [(1, 0), (2, 1), (ASK, 0), (3, 0), (1, 0), (ASK, 0)]
TICKS = 24_000


class Peer(Device):
    """Sends `session`, [(number or ASK, answers it does not hear)], one request at a time. Without a good answer within
    WAIT ticks it sends the same request again. It knows the wire's rules and nothing of the program."""
    WAIT, GAP, TRIES = 2600, 300, 12

    def __init__(self, session, start=400):
        self.session, self.at, self.tries, self.deaf = session, 0, 0, session[0][1]
        self.next, self.sent, self.bits, self.got = start, None, [], []
        self.low_from, self.results, self.requests, self.gave_up = None, [], [], False

    def step(self, t, bus):
        if self.at == len(self.session) or self.gave_up:
            return 0, 0
        if self.sent is None:
            if t < self.next:
                return 0, 0
            c = self.session[self.at][0]
            self.sent, self.got, self.low_from = t, [], None
            self.bits = [b for byte in (c, c ^ 0xFF) for b in (0, *(byte >> i & 1 for i in range(8)), 1)]
            self.requests.append((t, c))
            self.tries += 1
        k = (t - self.sent) // BIT
        if k < len(self.bits):
            return (0 if self.bits[k] else 1 << RX), 0
        self._listen(t, bus >> TX & 1)
        return 0, 0

    def _listen(self, t, level):
        if self.low_from is None:
            if not level:
                self.low_from, self.byte = t, 0
        elif (t - self.low_from) % BIT == BIT // 2:
            i = (t - self.low_from) // BIT
            if 1 <= i <= 8:
                self.byte |= level << i - 1
            elif i == 9:
                self.got.append(self.byte if level else None)
                self.low_from = None
        if len(self.got) == 3:
            n, v, x = self.got
            if None in self.got or n ^ v ^ 0xFF != x:
                return self._again(t)
            if self.deaf:                            # the answer was there, and the peer did not take it
                self.deaf -= 1
                return self._again(t)
            self.results.append((self.session[self.at][0], self.tries, n, v))
            self.at, self.tries = self.at + 1, 0
            self.sent, self.next = None, t + self.GAP
            self.deaf = self.session[self.at][1] if self.at < len(self.session) else 0
        elif t - self.sent > len(self.bits) * BIT + self.WAIT:
            self._again(t)

    def _again(self, t):
        self.sent, self.next, self.gave_up = None, t + self.GAP, self.tries >= self.TRIES


def effects(tape_log):
    """[(command, value)]: the changes of the word, whoever wrote it. The same word once more changes nothing."""
    out, last = [], START
    for _, a, w in tape_log:
        if a == STATE and w != last:
            out.append((w >> 8, w & 0xFF))
            last = w
    return out


def judge(session, peer, changed):
    """What is wrong, as a list. `changed` is what `effects` saw on the chip."""
    wrong, last, want = [], 0, []
    for i, (c, _) in enumerate(session):
        ok = c == ASK or c == last or c == last + 1
        if c == last + 1:
            last = c
            want.append((c, START + c))
        if i >= len(peer.results):
            wrong.append(f"request {i + 1} ({c}) was never answered")
            break
        _, _, n, v = peer.results[i]
        if (n, v) != (last | (0 if ok else REFUSED), START + last):
            wrong.append(f"request {i + 1} ({c}): answer {n}, {v}; right is {last | (0 if ok else REFUSED)}, {START + last}")
    done = [c for c, _ in changed]
    wrong += [f"command {c} was done {done.count(c)} times" for c in sorted(set(done)) if done.count(c) > 1]
    if changed != want and len(wrong) == 0:
        wrong.append(f"the value went {changed}, not {want}")
    return wrong


def image(source=SOURCE):
    return assemble(source, base_dir=FILE.parent, name="tally.asm")


def case():
    """The session as a case of test/cosim: a board, no host, the verdict."""
    peer = Peer(SESSION)

    def check(board, host):
        return [] if len(peer.results) == len(SESSION) and not judge(SESSION, peer, [(c, START + c) for c in (1, 2, 3)]) else \
            [f"{len(peer.results)} answers: {peer.results}"]
    return Board(peer, pullups=0b11, record=False), None, check


def play(img, session=SESSION, ticks=TICKS, act=()):
    """One session. `act`: {tick: what to do with the machine}."""
    peer = Peer(session)
    m = T.Machine(img, board=Board(peer, pullups=0b11, record=False), record=False)
    m.log_tape = True
    for at, do in sorted(dict(act).items()):
        m.run(at - m.now, stop_when_idle=False)
        do(m)
    while m.now < ticks and peer.at < len(session) and not peer.gave_up:
        m.run(200, stop_when_idle=False)
    return peer, effects(m.tape_log)


def every_tick(job):
    driver, first, last = job
    # only for the sweep: the table is shared, and everything else reads the co-simulation's cases from it
    with patch.dict(T.FIRMWARE_CASES, tally=("../test/pairs/tally.asm", TICKS, case)):
        return T.sweep(("tally", driver, first, last, True, False))


def alone(at):
    """A single copy stopped at tick `at`, and started again by a host that noticed."""
    peer, changed = play(image(), ticks=3 * TICKS, act={at: lambda m: m.host_ctx_stop(1), at + 200: lambda m: m.host_ctx_start(1)})
    return at, sum(r[1] for r in peer.results), judge(SESSION, peer, changed)


# another build of the same behaviour, to the tick: its subroutine lies elsewhere, so every call of it is another word
NEW = SOURCE.replace("rxbyte:  ", "    .org  0x80\nrxbyte:  ")


def replaced(seed):
    """Two builds change places under traffic: into the silent copy, in step, swapped in, and then the driver stopped.
    The session is longer than that takes, and ends eight answers after the stop."""
    rng = random.Random(seed)
    session, n = [], 0
    while len(session) < 400:
        c = rng.choice([n + 1, n or ASK, ASK, max(n - 1, 0), n + 2]) if n < 120 else ASK
        n = c if c == n + 1 else n
        session.append((c, rng.random() < 0.2))
    first, last = with_understudy(image(), 1), with_understudy(image(NEW), 1)
    peer = Peer(session, 400 + rng.randrange(1000))
    chip = Chip(first, peer)
    chip.board.pullups = chip.board.bus = 0b11
    chip.m.tape[STATE], chip.m.log_tape = START, True
    host = Host(chip)
    chip.run(rng.randrange(9000))
    idle = 1 - host.pair_state(0)["driver"]
    starts = install(host, chip, peer, idle, plan_update(first, last, idle))
    chip.run(rng.randrange(4000))
    drives, before = host.pair_state(0)["driver"], len(peer.results)
    host.ctx_stop(1 << idle)                         # the new build drove, and the old one takes over again
    while len(peer.results) < before + 8 and not peer.gave_up:
        chip.run(200)
    played, changed = session[:len(peer.results)], effects(chip.m.tape_log)
    wrong = judge(played, peer, [e for e in changed if e[0] <= max([c for c, *_ in peer.results if c], default=0)])
    return {"seed": seed, "requests": len(peer.requests), "answers": len(peer.results), "answers_before_the_stop": before,
            "starts": starts, "new_one_drove": drives == idle, "changes": len(changed),
            "wrong": wrong}


_CHECK = "    CMP   r4, r1\n    JZ    answer             ; done already\n    ADDI  r1, 1\n    CMP   r4, r1\n    JNZ   refuse\n"
_ADD = "    ADDI  r5, 1              ; the value\n"
_AGAIN = "    CMP   r4, r1\n    JZ    again\n    ADDI  r1, 1\n    CMP   r4, r1\n    JNZ   refuse\nagain:\n"
PLANTED = {"a repeated command counts again": SOURCE.replace(_CHECK, _AGAIN),
           "and a later one is left out": SOURCE.replace(_CHECK, _AGAIN).replace(_ADD, "    CMPI  r4, 3\n    JZ    miss\n" + _ADD + "miss:\n")}


def one_stop(at, say=print):
    """The session with the driving copy stopped at tick `at`, for one copy and for a pair. Whether the pair goes on, the one
    copy does not, and the judge refuses the pair's record with a change too many."""
    good = {}
    for name, img in (("one copy", image()), ("a pair", T.understudy(image()))):
        peer, changed = play(img, act={at: lambda m: m.host_ctx_stop(1)})
        wrong = good[name] = judge(SESSION, peer, changed)
        say(f"{name}, its driving copy stopped at tick {at}, {at / 25:g} us")
        sent = iter(peer.requests)
        for c, tries, n, v in peer.results:
            ticks = [next(sent)[0] for _ in range(tries)]
            say(f"  {f'command {c}' if c else 'a question'}, asked at tick {' and '.join(map(str, ticks))}: {n & 127} done, the value is {v}"
                + (", and this one refused" if n & REFUSED else ""))
        for t, c in list(sent)[:1]:
            say(f"  {f'command {c}' if c else 'a question'}, asked at tick {t} and {peer.TRIES - 1} times more: no answer")
        say(f"  changes on the tape: {', '.join(f'command {c} to {v}' for c, v in changed) or 'none'}; {wrong[0] if wrong else 'each command done once'}")
    spoilt = judge(SESSION, peer, changed + changed[1:2])
    say(f"the pair's record with a second change for command 2: {'refused, ' + spoilt[0] if spoilt else 'NOT SEEN'}")
    return not good["a pair"] and bool(good["one copy"]) and spoilt[:1] == ["command 2 was done 2 times"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jobs", type=int)
    ap.add_argument("--json")
    ap.add_argument("--every", type=int, default=37, help="one copy: stopped at every N-th tick")
    ap.add_argument("--stop", type=int, metavar="TICK", help="show this one stop, with one copy and with a pair")
    a = ap.parse_args()
    if a.stop is not None:
        ok = one_stop(a.stop)
        print("PASS" if ok else "FAIL")
        return not ok
    assert certify(image())[0].status == certify(image(NEW))[0].status == "CHECKED"
    out, bad = {}, 0
    with ProcessPoolExecutor(a.jobs) as pool:
        peer, changed = play(image())
        end = peer.requests[-1][0] + 2600            # the last answer has ended
        sweeps = [pool.submit(every_tick, (d, t, min(t + 2000, end))) for d in (0, 1) for t in range(0, end, 2000)]
        ones = [pool.submit(alone, t) for t in range(1, end, a.every)]
        swaps = [pool.submit(replaced, s) for s in range(1, 17)]
        bad += bool(judge(SESSION, peer, changed))
        print(f"undisturbed: {len(SESSION)} requests, one answer not heard: {len(peer.requests)} sent, {len(peer.results)} answers taken, "
              f"{len(changed)} changes of the value, {judge(SESSION, peer, changed) or 'all right'}")
        rows = [f.result() for f in sweeps]
        for d, who in ((0, "the lead copy"), (1, "the understudy")):
            n, seen = (sum(r[k] for r in rows if r["driver"] == d) for k in ("stops", "bad"))
            out[who] = {"stops": n, "seen": seen}
            bad += seen
            print(f"every tick, {who} driving and stopped: {n} stops, {seen} that the peer or the tape shows")
        rows = [f.result() for f in swaps]
        out["replaced"] = rows
        bad += sum(bool(r["wrong"]) or not r["new_one_drove"] for r in rows)
        print(f"replaced and the driver stopped, {len(rows)} sessions: {sum(r['requests'] for r in rows)} requests sent, {sum(r['answers'] for r in rows)} "
              f"answers taken, {sum(r['changes'] for r in rows)} changes of the value, "
              f"{sum(bool(r['wrong']) for r in rows)} sessions wrong")
        rows = [f.result() for f in ones]
        out["one copy"] = {"stops": len(rows), "repeated": sum(r[1] > len(peer.requests) for r in rows), "wrong": [r for r in rows if r[2]]}
        bad += sum(bool(r[2]) for r in rows)
        print(f"one copy, stopped and started again, every {a.every} ticks: {len(rows)} stops, {out['one copy']['repeated']} made the peer repeat a "
              f"request, {sum(bool(r[2]) for r in rows)} sessions wrong")
    for name, source in PLANTED.items():
        peer, changed = play(image(source))
        wrong, value = judge(SESSION, peer, changed), changed[-1][1]
        out[name] = {"value": value, "wrong": wrong}
        bad += not wrong
        print(f"planted, {name}: {len(changed)} changes, {value} at the end where {START + 3} is right; "
              f"{'refused: ' + wrong[0] if wrong else 'NOT SEEN'}")
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print("FAIL" if bad else "PASS")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
