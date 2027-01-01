"""The repair step of the ESP32 bench (fpga/esp32) may hand the pins to the repaired copy only if every step before went
right. Here its laptop side runs against a scripted Pico and ESP32, and its Pico side against the simulated chip with
every frame recorded: after a failed step no swap may be sent, and the copy that drives has to keep the pins."""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BENCH = REPO / "fpga" / "esp32"
GOOD = {"driver": 1, "live": [0, 1], "differ": False, "swapping": False}
CTX_SWAP, READ_DBG = 0x25, 0x30


def load(monkeypatch, name, argv=("run.py",), **stubs):
    """A script of the bench under a name of its own, with nothing left behind in this process."""
    monkeypatch.setattr(sys, "argv", list(argv))
    monkeypatch.setattr(sys, "path", [*sys.path])
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    for k, v in stubs.items():
        monkeypatch.setitem(sys.modules, k, v)
    spec = importlib.util.spec_from_file_location(f"esp32_{name}", BENCH / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------------------ the laptop's side

def serial_bench(monkeypatch, *batches):
    """Use the real command matcher, including rows arriving in the same serial read."""
    run = load(monkeypatch, "run")
    run.esp = esp = run.Esp.__new__(run.Esp)
    sent = []
    esp.s = types.SimpleNamespace(write=sent.append)
    replies = iter(batches)
    esp.drain = lambda t: next(replies)
    return run, sent


@pytest.mark.parametrize("filled, split", [(False, True), (True, False)])
def test_off_waits_for_its_reply_during_the_initial_fill(monkeypatch, filled, split):
    event = {"ev": "i2c", "what": "filled", "ok": filled}
    counts = {"job": "i2c", "ops": 0, "ready": int(filled), "running": False}
    memory = {"job": "i2c", "memory": "00" * 256, "read_at_end": True}
    end = [counts, memory, {"cmd": "off", "ok": True}]
    batches = [[event], end] if split else [[event, *end]]
    run, sent = serial_bench(monkeypatch, *batches)
    assert run.i2c_end() == (counts, memory)
    assert run.esp.also == [event, counts, memory] and sent == [b"off\n"]


def test_command_ack_is_for_the_verb_even_with_arguments(monkeypatch):
    old = {"cmd": "tries", "ok": True}
    reply = {"cmd": "i2c", "ok": False, "err": "ESP_ERR_INVALID_STATE"}
    run, sent = serial_bench(monkeypatch, [old, reply])
    assert run.esp.cmd("i2c 400 31 60 4") == reply
    assert run.esp.also == [old] and sent == [b"i2c 400 31 60 4\n"]


@pytest.mark.parametrize("rows", [
    [{"job": "i2c", "ops": 0, "running": False}],
    [{"job": "i2c", "memory": "00"}],
    [{"job": "i2c", "ops": 0, "running": True}, {"job": "i2c", "memory": "00"}],
    [{"job": "i2c", "ops": 0, "running": False}, {"job": "i2c", "memory": "00"}, {"cmd": "off", "ok": False}],
])
def test_incomplete_shutdown_reports_which_step_failed(monkeypatch, rows):
    run, _ = serial_bench(monkeypatch, [*rows, {"cmd": "off", "ok": True}])
    with pytest.raises(OSError, match="I2C shutdown"):
        run.i2c_end()


def test_simulated_shutdown_preserves_a_stuck_bus_failure(monkeypatch):
    sim = load(monkeypatch, "sim")
    job = sim.I2c(400, 31, 0, 40)
    # Let the controller start, then hold SDA low through STOP and the next idle wait.
    for t in range(12_000):
        job.step(t, 0xff if t <= job.c.start_at else 0xf7)
    fault = job.stat()
    assert fault["running"] and any("still holds SDA low" in s for s in fault["first"])
    job.cancel_blocked()
    assert job.busy                                  # no off command yet
    job.end()
    job.cancel_blocked()
    final = job.stat()
    assert final["aborted"] and not final["running"] and final["first"] == fault["first"]
    assert final["other"] > 0 and not job.more()["read_at_end"] and job.more()["differ_at_end"] == -1


def test_simulated_shutdown_cannot_cancel_a_healthy_job(monkeypatch):
    job = load(monkeypatch, "sim").I2c(400, 31, 0, 40)
    job.end()
    job.cancel_blocked()
    assert job.busy and not job.stat()["aborted"] and not job.more()["read_at_end"]


class Pico:
    """Answers each call of the step as a healthy bench does, but for those in `instead`."""

    def __init__(self, instead):
        self.sent, self.instead, self.looks = [], instead, 0

    def run(self, code):
        self.sent.append(code)
        call = code.split("(")[0]
        if call in self.instead:
            r = self.instead[call]
            return [] if r is None else [r]
        if call == "s.look":
            self.looks += 1
            return [{"state": {**GOOD, "driver": 0} if "s.swap()" in self.sent else {**GOOD, "differ": True}}]
        return [{"s.first": {"driver": 1}, "s.trap": {"caught": True, "before": 4, "after": 0, "driver": 1},
                 "s.fix": {"starts": 2, "state": GOOD}, "s.swap": {"driver": 0, "state": {**GOOD, "driver": 0}},
                 "s.close": {"closed": 1, "tape": "00", "fault": 0, "tripwires": 0}}.get(call, {"ok": 1})]

    def one(self, code, key):
        return next(r for r in reversed(self.run(code)) if key in r)


class Esp:
    def __init__(self, pico, stalls):
        self.pico, self.stalls, self.ops = pico, stalls, 0

    def cmd(self, line, want="ok", t=10):
        self.ops += 0 if self.stalls and self.stalls in self.pico.sent[-1] else 25
        return {"ready": 1, "ops": self.ops, "most_us": 962, "cur": 3, "ok": 1, "running": True,
                **dict.fromkeys(("bad_ops", "wrong", "nack", "timeout", "other"), 0)}

    def wait(self, s):
        pass


ENDS = (5, 5, 0, 0)                                  # errors: the faulty program alone and driving, the corrected one, the repair


def laptop(monkeypatch, instead=(), stalls=None):
    """The step with these answers: whether it passed, and the calls it made."""
    run = load(monkeypatch, "run")
    run.pico = pico = Pico(dict(instead))
    run.esp = esp = Esp(pico, stalls)
    ends = iter(ENDS)

    def i2c_end():
        return {**esp.cmd("stat"), "bad_ops": next(ends)}, {"read_at_end": True, "differ_at_end": 0, "memory": "00"}
    run.i2c_end = i2c_end
    return bool(run.s_repair()), pico.sent


def test_a_healthy_repair_hands_over_once(monkeypatch):
    ok, sent = laptop(monkeypatch)
    assert ok and sent.count("s.swap()") == 1
    assert sent.index("s.trap()") < sent.index("s.fix()") < sent.index("s.swap()") < sent.index("s.close()", sent.index("s.swap()"))


@pytest.mark.parametrize("call, answer", [
    ("s.first", {"driver": 0}),
    ("s.look", {"state": GOOD}),                                        # the faulty copy is not seen to differ
    ("s.look", {"state": {**GOOD, "driver": 0, "differ": True}}),
    ("s.trap", {"caught": False}),
    ("s.trap", {"caught": True, "before": 4, "after": 4, "driver": 1}),  # a trap that caught something else
    ("s.fix", {"starts": 40, "state": {**GOOD, "differ": True}}),
    ("s.fix", {"starts": 40, "state": {**GOOD, "live": [1]}}),
    ("s.fix", {"starts": 1, "state": {**GOOD, "driver": 0}}),
    ("s.fix", {"starts": 1, "state": {**GOOD, "swapping": True}}),
    ("s.fix", None),                                                    # no answer
])
def test_no_swap_is_asked_for_after_a_failed_step(monkeypatch, call, answer):
    ok, sent = laptop(monkeypatch, {call: answer})
    assert not ok and "s.swap()" not in sent
    assert sent[-1] == "s.close()"                   # the bench is still put away in order


@pytest.mark.parametrize("during", ["s.trap", "s.fix"])
def test_no_swap_without_traffic_to_judge_by(monkeypatch, during):
    ok, sent = laptop(monkeypatch, stalls=during)
    assert not ok and "s.swap()" not in sent


def after_the_start(monkeypatch, change):
    """The ESP32's answers once the pair of the repair has started are `change`d."""
    cmd = Esp.cmd

    def changed(self, *a, **kw):
        r = cmd(self, *a, **kw)
        return {**r, **change} if "s.first()" in self.pico.sent else r
    monkeypatch.setattr(Esp, "cmd", changed)


@pytest.mark.parametrize("change", [{"ready": 0}, {"ready": False}, {"wrong": 1}, {"nack": 2}, {"timeout": 1}, {"other": 1}])
def test_nothing_is_asked_of_the_pair_before_the_esp32_is_ready_and_clean(monkeypatch, change):
    after_the_start(monkeypatch, change)
    ok, sent = laptop(monkeypatch)
    after = sent[sent.index("s.first()"):]
    assert not ok and after == ["s.first()", "s.loose(False)", "s.close()"]


def test_no_repair_after_a_run_that_should_have_gone_otherwise(monkeypatch):
    """The faulty program alone makes no errors: then what follows would show nothing."""
    monkeypatch.setattr(sys.modules[__name__], "ENDS", (0, 5, 0, 0))
    ok, sent = laptop(monkeypatch)
    assert not ok and "s.first()" not in sent and "s.swap()" not in sent and sent[-1] == "s.close()"


@pytest.mark.parametrize("at", ["s.first()", "s.look()", "s.trap()", "s.fix()", "s.swap()"])
@pytest.mark.parametrize("away", [None, "s.loose(False)", "s.close()"])
def test_the_bench_is_put_away_after_an_exception_and_the_first_one_is_kept(monkeypatch, at, away):
    run, sent = Pico.run, []

    def broken(self, code):
        sent.append(code)
        if code == at or (at in sent and code == away):
            self.sent.append(code)
            raise OSError(f"on the Pico: {code}")
        return run(self, code)
    monkeypatch.setattr(Pico, "run", broken)
    with pytest.raises(OSError, match=at.replace("(", "[(]").replace(")", "[)]")):
        laptop(monkeypatch)
    after = sent[sent.index(at) + 1:]
    assert after == ["s.loose(False)", "s.close()"] and ("s.swap()" in sent) == (at == "s.swap()")


@pytest.mark.parametrize("change, cut", [({}, True), ({"ready": 0}, False), ({"wrong": 1}, False)])
def test_no_installation_is_cut_off_before_the_esp32_is_ready_and_clean(monkeypatch, change, cut):
    after_the_start(monkeypatch, change)
    run = load(monkeypatch, "run")
    run.pico = pico = Pico({"s.cuts": None})
    run.esp = esp = Esp(pico, None)
    run.i2c_end = lambda: (esp.cmd("stat"), {"read_at_end": True, "differ_at_end": 0, "memory": "00"})
    assert not run.s_cuts()                          # (this Pico has no result to give)
    assert ("s.cuts(1)" in pico.sent) is cut and pico.sent[-2:] == ["s.loose(False)", "s.close()"]


@pytest.mark.parametrize("answer", [None, {"driver": 1, "refused": "the silent copy is not in step", "state": GOOD}])
def test_a_swap_without_a_good_answer_fails_and_is_not_repeated(monkeypatch, answer):
    ok, sent = laptop(monkeypatch, {"s.swap": answer})
    assert not ok and sent.count("s.swap()") == 1
    if answer is None:
        assert sent[sent.index("s.swap()") + 1] == "s.look()"           # who drives is read, not assumed


@pytest.mark.parametrize("argv, module", [
    ([], "esprepair"), (["--hours=1", "--xcvr"], "esprepair"), (["repair"], "esprepair"), (["cuts", "--sim"], "esprepair"),
    (["soak", "--kind=0"], "esprepair"), (["i2c400", "uart"], "espside"), (["i2c400", "repair"], "esprepair"),
    (["four"], "espfour"), (["tally", "--rounds=3"], "espfour"),
    (["flash"], "espmore"), (["eeprom", "eepair"], "espmore")])
def test_the_pico_gets_the_module_that_the_steps_need(monkeypatch, argv, module):
    """And so does the simulated bench, which asks the same function. Nothing is run here."""
    run = load(monkeypatch, "run")
    started = []

    class SerialTransport:
        def __init__(self, port, baud): pass

        def enter_raw_repl(self, soft_reset): pass

        def exec_raw_no_follow(self, code): started.append(code)

        def follow(self, timeout, take): return b"", b""
    monkeypatch.setitem(sys.modules, "mpremote", types.ModuleType("mpremote"))
    monkeypatch.setitem(sys.modules, "mpremote.transport_serial", types.SimpleNamespace(SerialTransport=SerialTransport))
    monkeypatch.setattr(sys, "argv", ["run.py", *argv])
    run.Pico("COM0")
    assert run.side(argv)[0] == module and f"import {module}; s = {module}." in started[0]
    assert "R0.side(sys.argv[1:])" in (BENCH / "sim.py").read_text(encoding="utf-8")


# ------------------------------------------------------------------ the Pico's side, on the simulated chip

class Bench:
    """esprepair.Repair on the host library and the simulated chip of scripts/repair.py, its controller at work and two
    unused pins moving. `frames` has every frame sent, and `state` may change what the host reads of the pair."""

    def __init__(self, monkeypatch, state=lambda n, st: st):
        monkeypatch.syspath_prepend(str(REPO / "scripts"))
        import repair as R
        from eschost.live import plan_update
        self.frames, self.rows = [], []
        fixed = R.assemble_file(REPO / "firmware" / "i2c_eeprom.asm")
        old, trap = R.assemble(R.OLD), R.assemble(R.TRAPPED)
        first, diag, last = (R.with_understudy(x, 1, fixed) for x in (old, trap, fixed))
        self.ctl = R.Controller(1)
        self.chip = chip = R.Chip(first, self.ctl, R.LooseWires(1))

        def xfer(tx):
            self.frames.append(bytes(tx))
            return chip(tx)
        host = R.Host(xfer)
        read, n = host.pair_state, [0]

        def pair_state(p):
            n[0] += 1
            return state(n[0], read(p))
        ticks = lambda ms: int(ms * 25_000)
        clock = types.SimpleNamespace(sleep_ms=lambda ms: chip.run(ticks(ms)), ticks_ms=lambda: chip.now // 25_000,
                                      ticks_diff=lambda a, b: a - b)
        mod = load(monkeypatch, "esprepair", machine=types.ModuleType("machine"), barepico=types.ModuleType("barepico"),
                   espside=types.SimpleNamespace(Side=object))
        mod.time = clock
        self.s = s = mod.Repair()
        s.h, s.say = host, lambda **r: self.rows.append(r)
        s.d = {"runs": {"trap": plan_update(first, diag, 0), "fix": plan_update(diag, last, 0),
                        "new": plan_update(first, last, 0)}}
        s.first()
        host.pair_state = pair_state                 # from here on, what the host is told
        self.start = len(self.frames)

    def swaps(self):
        return [f for f in self.frames[self.start:] if f[0] == CTX_SWAP]


def test_the_repair_on_the_simulated_chip_serves_on(monkeypatch):
    b = Bench(monkeypatch)
    b.chip.run(10_000)
    b.s.trap(40)
    b.s.fix(0.8, 0.8)
    b.s.swap()
    assert b.rows[-1] == {"driver": 0, "state": {**GOOD, "driver": 0}} and len(b.swaps()) == 1
    before = len(b.ctl.results)
    b.chip.run(40_000)                               # and the next transfers, one of them without an address
    new = b.ctl.want[before:len(b.ctl.results)]
    assert len(new) > 4 and any(w[0] == "read on" for w in new) and not b.ctl.wrong()


def test_the_pico_looks_again_right_before_the_swap(monkeypatch):
    """What was right when the laptop looked may not be a moment later."""
    told = {}
    b = Bench(monkeypatch, lambda n, st: {**st, **told})
    b.s.d["runs"]["fix"] = b.s.d["runs"]["new"]      # (without the trap before it)
    b.s.fix(0.8, 0.8)
    assert b.rows[-1]["state"] == GOOD
    for change in ({"differ": True}, {"live": [1]}, {"swapping": True}, {"driver": 0}):
        told.clear()
        told.update(change)
        b.s.swap()
        assert b.rows[-1]["refused"] and not b.swaps(), change
    told.clear()
    b.chip.run(10_000)
    assert b.s.h.pair_state(0)["driver"] == 1 and len(b.ctl.results) > 4 and not b.ctl.wrong()
    b.s.swap()
    assert b.rows[-1]["driver"] == 0 and len(b.swaps()) == 1


@pytest.mark.parametrize("change", [{"differ": True}, {"live": [1]}, {"swapping": True}, {"driver": 0}])
def test_the_last_look_before_the_swap_counts(monkeypatch, change):
    """The pair goes wrong between the two looks: what the host read last has to stop it, and the other copy drives on."""
    looks, now = [], []

    def told(n, st):
        looks.append(n)
        return {**st, **(change if now and len(looks) >= 2 else {})}
    b = Bench(monkeypatch, told)
    b.s.d["runs"]["fix"] = b.s.d["runs"]["new"]
    b.s.fix(0.8, 0.8)
    looks.clear()
    now.append(1)
    b.s.swap()
    assert len(looks) == 3 and b.rows[-1]["refused"] and not b.swaps()      # (the third is for the report)
    now.clear()
    b.chip.run(10_000)
    assert b.s.h.pair_state(0)["driver"] == 1 and not b.ctl.wrong()


def test_the_loops_of_the_endurance_run_do_not_swap_out_of_step(monkeypatch):
    b = Bench(monkeypatch, lambda n, st: {**st, "differ": True})
    assert b.s.over(1) is False and not b.swaps()
    b = Bench(monkeypatch)
    b.s.d["runs"]["fix"] = b.s.d["runs"]["new"]
    b.s.fix(0.8, 0.8)
    assert b.s.over(0) is False and not b.swaps()                           # the wrong one is taken to drive
    assert b.s.over(1) is True and len(b.swaps()) == 1


def test_the_page_step_looks_before_its_swap_and_takes_one_back(monkeypatch):
    """espfour.py reads the pair from one frame: 1 the understudy drives, 2 and 4 live, 8 differ, 16 a swap waits."""
    from eschost import protocol
    sent, tells = [], []
    monkeypatch.setitem(sys.modules, "micropython", types.SimpleNamespace(native=lambda f: f))
    dbg = bytes(protocol.plan_read_dbg(0, 28)[0])

    def xfer(tx, rx, n):
        sent.append(bytes(tx))
        if bytes(tx) == dbg:
            v = tells.pop(0) if len(tells) > 1 else tells[0]
            rx[6], rx[5] = v & 15, v >> 4
    m = load(monkeypatch, "espfour", espside=types.SimpleNamespace(Side=object, _xfer=xfer), espdata=types.SimpleNamespace(byte_at=None),
             bringup=types.SimpleNamespace(P=protocol))
    s = m.Four()
    s.b = types.SimpleNamespace(link=types.SimpleNamespace(rx=bytearray(8)))
    s.h, s.serve = protocol.Host(None), lambda us: None

    def swap(to, *v):
        sent.clear()
        tells[:] = v
        try:
            s.swap(0, to)
            return None, [f for f in sent if f[0] == CTX_SWAP]
        except OSError as e:
            return e, [f for f in sent if f[0] == CTX_SWAP]
    assert swap(1, 6, 22, 7) == (None, [bytes((CTX_SWAP, 6))]) and swap(0, 7, 6) == (None, [bytes((CTX_SWAP, 6))])
    for v in (7, 4, 2, 14, 22):                      # context 1 drives already, one is not live, they differ, a swap waits
        e, frames = swap(1, v)
        assert isinstance(e, protocol.NotInStep) and not frames, v
    e, frames = swap(1, 6, 22)
    assert type(e) is OSError and frames == [bytes((CTX_SWAP, 6)), bytes((CTX_SWAP, 32))]


def test_a_copy_that_never_gets_into_step_does_not_get_the_pins(monkeypatch):
    b = Bench(monkeypatch, lambda n, st: {**st, "differ": True})
    b.s.fix(0.01, 0.01)
    assert b.rows[-1]["starts"] == 40 and b.rows[-1]["state"]["differ"]
    b.s.swap()
    assert b.rows[-1]["refused"] and not b.swaps()
    b.chip.run(10_000)
    assert b.s.h.pair_state(0)["driver"] == 1 and not b.ctl.wrong()
