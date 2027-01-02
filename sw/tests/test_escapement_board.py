"""Projects on a board, against a simulated one (pico_mock.py). What reaches the chip is counted at the chip. None of this is a
measurement: a record made here says SIMULATED."""
import hashlib
import json
import re
import sys
import types
from pathlib import Path

import pytest

from escapement import Problem, Project, cli, link
from escapement import board as B
from escapement import deploy as D
from escapement.project import pretty
from eschost import protocol as P
from pico_mock import Chip, PicoPort, listed

REPO = Path(__file__).resolve().parents[2]
PROFILE = B.profile("tang-primer-25k")
SEED13, SEED15 = PROFILE["images"]
CHANGING = (P.STOP, P.START, P.WRITE_IMEM, P.WRITE_CFG, P.WRITE_TAPE, P.MBX_PUSH)


def record(image=SEED13, **change):
    return {"schema": 1, "board": "tang-primer-25k", "image_sha256": image["sha256"], "design": image["design"], "isa": image["isa"],
            "isa_sha256": image["isa_sha256"], "known_by": B.TESTED, "since": "2027-01-02", **change}


def eeprom(steps=None, data=None, **change):
    """The EEPROM for this board's controller, which has Standard mode."""
    files = dict(Project.new("i2c-eeprom").changed(**change).files)
    peer = {**json.loads(files["peer.json"]), "mode": "standard"}
    if steps:
        peer |= {"steps": steps, "memory_after": []}
    files |= {"peer.json": pretty(peer), **({"contents.bin": data} if data else {})}
    return Project(files)


def project(of="uart-send", steps=None, baud=None, **change):
    files = dict(Project.new(of).changed(**change).files)
    if steps or baud:
        peer = json.loads(files["peer.json"])
        files["peer.json"] = pretty({**peer, **({"steps": [{"send": a, "expect": b} for a, b in steps]} if steps else {}), **({"baud": baud} if baud else {})})
    return Project(files)


def deploy(port, p=None, rec=None, agree=lambda plan: True):
    return D.deploy(p or project(), rec or record(), PROFILE, lambda: port, agree)


def refused(code, *a, **kw):
    with pytest.raises(Problem) as e:
        deploy(*a, **kw)
    assert e.value.code == code, str(e.value)
    return e.value


def never_interrupted(port):
    """Ctrl-C was not sent, nor Ctrl-D before the raw prompt, where it would restart the board."""
    assert b"\x03" not in port.got
    assert b"\x04" not in port.got.split(b"\x01")[0]
    return True


# ---- the profile

def test_the_profile_is_the_bench_page_s_wiring():
    rows = re.findall(r"^\| \d+ \| [a-z]+ \| (\d+) (\S+) \| (\S+).*? \| (J\d) \| (.+?) \| .+? \|$",
                      (REPO / "fpga/tangprimer25k/README.md").read_text(encoding="utf-8"), re.M)
    page = [(int(pin), gp if gp != "GND" else None, sig.rstrip(","), f"{conn} {hole.replace('col ', 'column ')}") for pin, gp, sig, conn, hole in rows]
    mine = [(w["pico_pin"], f"GP{w['gpio']}" if "gpio" in w else None, w["signal"], w["at"]) for w in PROFILE["wires"]]
    assert len(mine) == 32 and mine == page


def test_the_profile_s_images_are_those_of_the_records():
    table = hashlib.sha256((REPO / "isa/isa.yaml").read_bytes()).hexdigest()
    for i in PROFILE["images"]:
        assert f"{i['sha256']}  chip.fs" in (REPO / i["from"]).read_text(encoding="utf-8")
        assert i["isa_sha256"] == table, "the instruction table has changed since these images were made: are they still this design?"


# ---- refused before the port is opened

def not_opened():
    raise AssertionError("the port was opened")


@pytest.mark.parametrize("code, p, rec", [
    ("target.mismatch", {}, {"design": "Escapement 4.0-speed123", "isa": "4.0-speed123", "isa_sha256": "", "image_sha256": "ab" * 32, "known_by": B.SAID}),
    ("target.mismatch", {}, {"isa_sha256": "0" * 64}),
    ("target.clock", {"clock_hz": 50_000_000}, record(SEED15)),
    ("target.clock", {"clock_hz": 50_000_000}, {"image_sha256": "ab" * 32, "known_by": B.SAID}),
    ("target.clock", {"clock_hz": 30_000_000}, {}),
    ("target.pin", {"tx": 1}, {}),
    ("target.mode", {"of": "i2c-eeprom"}, {})],
    ids=["another design, the same port", "another table", "too fast for this image", "too fast for an unknown image", "a clock nobody tried",
         "a pin without a receiver", "a bus too fast for the controller"])
def test_what_does_not_fit_is_refused_before_the_port_is_opened(code, p, rec):
    with pytest.raises(Problem) as e:
        D.deploy(project(**p), record(**rec), PROFILE, not_opened, lambda plan: True)
    assert e.value.code == code


def test_what_the_independent_checker_does_not_admit_goes_to_no_board(monkeypatch):
    def refuse(*a):
        raise D.escproof.Rejected("PC 7: no")
    monkeypatch.setattr(D.escproof, "admit", refuse)
    with pytest.raises(Problem) as e:
        D.deploy(project(), record(), PROFILE, not_opened, lambda plan: True)
    assert e.value.code == "admission.refused" and "PC 7" in e.value.actual


def test_the_same_chip_answers_for_two_designs_and_only_the_record_tells_them_apart(tmp_path):
    """Both boards say protocol version 12. The image of the second was built by the user, who says what it holds."""
    (tmp_path / "chip.fs").write_bytes(b"another design")
    other = B.record("tang-primer-25k", tmp_path / "chip.fs", is_="4.0-speed123")
    port = PicoPort()
    refused("target.mismatch", port, rec=other)
    assert not port.got and not port.chip.commands
    mine = B.record("tang-primer-25k", tmp_path / "chip.fs", is_="4.0")
    assert mine["known_by"] == B.SAID
    assert deploy(port, project(steps=[("A5", "A5")]), mine).passed


# ---- refused at the board, with nothing stopped, written or started

@pytest.mark.parametrize("code, port, kw", [
    ("board.busy", {"busy": True}, {}), ("target.host", {"banner": "MicroPython v1.24.1 on 2024-11-29; ESP32 module with ESP32"}, {}),
    ("board.not-agreed", {}, {"agree": lambda plan: False}), ("target.protocol", {"chip": 11}, {}), ("target.protocol", {"chip": "dead"}, {})],
    ids=["a program is running", "another board", "not agreed", "an older chip", "no answer"])
def test_a_board_that_is_not_right_is_left_as_it_is(code, port, kw):
    if "chip" in port:
        port = {"chip": Chip(version=11) if port["chip"] == 11 else Chip(miso_stuck=0)}
    port = PicoPort(**port)
    e = refused(code, port, **kw)
    assert port.chip.count(*CHANGING) == 0
    assert port.closed and never_interrupted(port)
    if code != "target.protocol":
        assert not port.chip.commands and not port.chip.resets and not port.machine.mode
        assert e.confirmed == "nothing on the board was changed"


def test_a_pico_that_makes_another_clock_is_refused(monkeypatch):
    port = PicoPort()
    monkeypatch.setitem(PROFILE["clock"], "system_hz", 130_000_000)
    e = refused("board.clock", port)
    assert e.actual == "26,000,000 Hz" and not port.chip.commands


# ---- a deploy

@pytest.fixture(scope="module")
def done():
    port, asked = PicoPort(), []
    run = deploy(port, agree=lambda plan: asked.append((plan, list(port.chip.commands), port.chip.resets)) or True)
    return port, run, asked


def test_both_payloads_arrive_and_the_record_says_how(done):
    port, run, asked = done
    assert [s["received"] for s in run.transactions] == ["48 69 21", "00 FF 80 A5"]
    assert run.passed and run.require_expected() is run
    (plan, commands, resets), = asked
    assert not commands and not resets, "the board was changed before the user agreed"
    assert "write 19 program words" in dict(plan)["then"] and "send 7 bytes" in dict(plan)["and"]
    r = run.report()
    h = r["hardware"]
    assert h["status"] == "SIMULATED" and r["peer"]["backend"] == "simulated board"
    assert (h["image_sha256"], h["known_by"], h["clock_hz"]) == (SEED13["sha256"], B.TESTED, 25_000_000)
    assert h["read_back"] == {"program_words": 19, "tape_words": 0} and len(h["taken_as_given"]) == 3
    assert r["peer"]["simulator"] == {"status": "PASS", "received_the_same": True}
    assert h["chip"]["least_lead_ticks"]["0"] >= r["timing"]["contexts"][0]["min_lead_ticks"] == 9
    assert (h["chip"]["running"], h["chip"]["first_fault"], h["chip"]["tripwires"]) == (True, None, 0)


def test_what_reached_the_chip_and_in_which_order(done):
    port, run, _ = done
    seen = [c for c in port.chip.commands if c not in (P.STATUS, P.READ_DBG, P.MBX_PUSH)]
    assert seen == [P.STOP, P.IMEM_PAGE, P.WRITE_IMEM, P.READ_IMEM, P.WRITE_CFG, P.START]
    assert port.chip.count(P.MBX_PUSH) == 7 and not port.chip.timing_violations and not port.chip.contention
    assert sum(run.hardware["frames"].values()) + 2 * 7 == len(port.chip.commands), "a byte is a status and a push, made on the Pico"
    assert never_interrupted(port) and not any("open(" in x and "def open" not in x and "_esc.open" not in x for x in port.pieces)


def test_the_record_has_no_port_and_no_serial_number(done):
    assert not re.search(r"COM\d|tty|E6000", json.dumps(done[1].report()))


def test_monitor_reads_and_changes_nothing(done):
    port, run, _ = done
    before = len(port.chip.commands)
    m = D.monitor(PROFILE, lambda: port.again())
    assert m["deployed"]["image_sha256"] == run.checked.build["image_sha256"] and m["chip"]["running"] and m["simulated"]
    assert set(port.chip.commands[before:]) == {P.STATUS, P.READ_DBG} and port.chip.resets == 1


def test_doctor_looks_at_a_running_board_and_changes_nothing(done):
    port, run, _ = done
    before, mode = (len(port.chip.commands), port.chip.resets), dict(port.machine.mode)
    seen = {w: (s, x) for w, s, x in D.doctor("COM8", record(), PROFILE, lambda: port.again(), known=[listed()])}
    assert seen["the Pico"][0] == seen["the chip"][0] == seen["the board's record"][0] == "ok"
    assert run.checked.build["image_sha256"][:16] in seen["the chip"][1]
    assert (len(port.chip.commands), port.chip.resets) == before and port.machine.mode == mode and never_interrupted(port)


def test_another_project_over_the_first(done):
    """The chip is reset and stopped first, and nothing of the earlier program is left."""
    port = done[0]
    run = deploy(port.again(), project(steps=[("7E 00", "7E 00")]))
    assert run.passed and port.chip.resets == 2


# ---- the other end

def test_a_wrong_expectation_fails_on_a_healthy_board():
    run = deploy(PicoPort(), project(steps=[("48 69 21", "48 69 20")]))
    with pytest.raises(Problem) as e:
        run.require_expected()
    assert (e.value.code, e.value.expected, e.value.actual) == ("peer.mismatch", "20", "21") and "step 1, byte 3" in str(e.value)
    assert run.record["simulator"] == {"status": "FAIL", "received_the_same": True} and run.hardware["chip"]["running"]


@pytest.mark.parametrize("port, kw, actual", [({"hears": {0x69: 0x68}}, {}, "68"), ({}, {"baud": 57600}, None)],
                         ids=["a wrong bit at the receiver", "a receiver at another rate"])
def test_what_the_board_s_receiver_gets_is_what_counts(port, kw, actual):
    run = deploy(PicoPort(**port), project(steps=[("48 69 21", "48 69 21")], **kw))
    assert not run.passed and actual in (None, run.mismatch["actual"])
    if actual:
        assert run.record["simulator"] == {"status": "PASS", "received_the_same": False}


def test_midi_goes_to_the_same_receiver_at_its_own_rate():
    run = deploy(PicoPort(), project("midi-send", steps=[("90 3C 64", "90 3C 64")]))
    assert run.require_expected() is run and run.record["other_end"] == "the Pico's UART1, 8N1 at 31,250 baud"


# ---- an EEPROM, with MicroPython's I2C controller at the other end

@pytest.fixture(scope="module")
def memory():
    port = PicoPort()
    return port, deploy(port, eeprom())


def test_the_controller_gets_what_the_project_expects(memory):
    """By hand: nobody at 0x50; JANE from 16; 01 02 over its first two bytes; and of three bytes from 30, the third at 24."""
    port, run = memory
    assert run.require_expected() is run
    assert [(s["acks"], s.get("received")) for s in run.transactions] == [
        ("N", None), ("AAA", "4A 41 4E 45"), ("AAAA", None), ("AAA", "01 02 4E 45"), ("AAAAA", None), ("AAA", "03")]
    assert run.record["host_reads"] == [{"offset": 16, "expected": "01 02 4E 45", "read": "01 02 4E 45"}, {"offset": 30, "expected": "01 02", "read": "01 02"}]
    assert run.hardware["read_back"] == {"program_words": 188, "tape_words": 256} and run.record["simulator"]["received_the_same"]
    assert run.hardware["chip"]["least_lead_ticks"] == {"0": 2} and run.checked.timing["contexts"][0]["min_lead_ticks"] == 2


def test_a_second_memory_leaves_nothing_of_the_first(memory):
    """The first run wrote to 16, 17, 24, 30 and 31, and its data went up to 19. Every cell is new afterwards."""
    data = bytes(range(255, -1, -1))
    steps = [{"do": "read", "address": 0x52, "offset": o, "count": 16, "expect": {"acks": "AAA", "data": data[o:o + 16].hex(" ")}} for o in (0, 16, 240)]
    port = memory[0]
    run = deploy(port.again(), eeprom([{"do": "probe", "address": 0x51, "expect": {"acks": "N"}}, *steps], data, address=0x52))
    assert run.require_expected() is run
    assert port.chip.m.tape == list(data)


@pytest.mark.parametrize("change, step, what, want, got", [
    ({"address": 0x52}, 2, "acknowledgement 1", "A", "N"),
    ({"steps": [{"do": "read", "address": 0x51, "offset": 16, "count": 2, "expect": {"acks": "AAA", "data": "4A 42"}}]}, 1, "byte 2", "42", "41")],
    ids=["the old address", "a wrong expectation"])
def test_what_the_controller_finds_is_what_counts(change, step, what, want, got):
    """The timing is CHECKED, the image read back right, and the next transaction goes on."""
    run = deploy(PicoPort(), eeprom(**change))
    m = run.mismatch
    assert (m["step"], m["what"], m["expected"], m["actual"]) == (step, what, want, got)
    assert len(run.transactions) == len(run.checked.project.scenario["steps"]) and run.record["simulator"]["status"] == "FAIL"


def test_a_clock_that_something_holds_low_ends_the_run():
    """The EEPROM runs on undisturbed; the bus does not."""
    port = PicoPort(Chip(uio_ext_low=1 << 2))
    run = deploy(port, eeprom([{"do": "probe", "address": 0x51, "expect": {"acks": "A"}}] * 2))
    assert run.mismatch["what"] == "the clock" and len(run.transactions) == 1


# ---- what goes wrong on the way: the n-th piece of code that the Pico gets
STAGES = [(1, "nothing on the board was changed"), (2, "the chip was to be reset"), (3, "the chip was reset, and runs nothing"), (4, "the chip was reset, and runs nothing"), (6, "the chip is stopped"),
          (7, "written but not yet compared"), (8, "written but not yet compared"), (11, "the settings written")]


NAMED = ["upload", "reset", "status", "stop", "write", "compare", "settings", "start"]


@pytest.mark.parametrize("how, n, state", [pytest.param(how, n, s, id=f"{how}-{name}") for how in ("cut", "stall", "garble") for (n, s), name in zip(STAGES, NAMED)
                                           if how != "garble" or n > 2])                               # those print nothing, or a number
def test_an_interrupted_load_says_what_is_known_and_the_next_one_is_clean(how, n, state):
    port = PicoPort(**{how: n})
    e = refused({"cut": "board.disconnected", "stall": "board.stalled", "garble": "board.garbled"}[how], port)
    assert state in e.confirmed and "esc deploy again" in e.next
    assert port.chip.count(P.START) == (1 if n == 11 else 0) and port.chip.count(P.MBX_PUSH) == 0, "nothing was tried again"
    assert len(port.pieces) == n + 1, "nothing was sent after it"
    if how == "cut" and n == 6:
        with pytest.raises(Problem) as e:
            D.monitor(PROFILE, lambda: port.again())
        assert e.value.code == "board.unfinished"
        assert deploy(port.again(), project(steps=[("A5", "A5")])).passed
    if how == "cut" and n == 11:                             # the start was done and only its answer was lost
        assert D.monitor(PROFILE, lambda: port.again())["chip"]["running"]


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    """An answer of the mock is there at once, so a wait for one that is not need not be long."""
    real, skew = link.time.monotonic, [0.0]

    def monotonic():
        skew[0] += 0.001
        return real() + skew[0] * 20
    monkeypatch.setattr(link, "time", types.SimpleNamespace(monotonic=monotonic, sleep=lambda s: None))


@pytest.mark.parametrize("fault, what", [({0: {"data_stuck": (7, 1)}}, "IMEM"), ({0: {"addr_stuck": (1, 0)}}, "IMEM")], ids=["a data line", "an address line"])
def test_a_program_that_reads_back_wrong_is_not_started(fault, what):
    port = PicoPort(Chip(mem_faults=fault))
    e = refused("board.readback", port)
    assert what in e.actual and port.chip.count(P.START, P.WRITE_CFG) == 0


def test_a_fault_of_the_chip_is_found_although_the_bytes_are_right():
    port = PicoPort(Chip(tripwire=0x8))
    run = deploy(port, project(steps=[("A5", "A5")]))
    assert run.transactions[0]["received"] == "A5" and not run.passed and "tripwires 0x8" in run.mismatch["actual"]


def test_nothing_to_monitor():
    port = PicoPort()
    with pytest.raises(Problem) as e:
        D.monitor(PROFILE, lambda: port)
    assert e.value.code == "board.nothing-deployed" and not port.chip.commands and not port.chip.resets


# ---- ports

@pytest.mark.parametrize("kw, code", [({"name": "COM9"}, "board.no-port"), ({"known": [listed(usb=(0x10C4, 0xEA60))]}, "board.wrong-port"),
                                      ({"known": [listed(usb=None)]}, "board.wrong-port"), ({"pico": "E6111111111111"}, "board.wrong-port")],
                         ids=["no port", "an ESP32's", "not USB", "another Pico"])
def test_a_port_with_something_else_on_it_is_not_opened(kw, code, monkeypatch):
    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=lambda *a, **k: not_opened()))
    with pytest.raises(Problem) as e:
        link.open_port(**{"name": "COM8", "usb": PROFILE["host"]["usb"], "known": [listed()], **kw})
    assert e.value.code == code


def test_without_pyserial_the_rest_works(monkeypatch):
    monkeypatch.setitem(sys.modules, "serial", None)
    monkeypatch.setitem(sys.modules, "serial.tools", None)
    with pytest.raises(Problem) as e:
        link.ports()
    assert e.value.code == "install.dependency" and "escapement-sdk[board]" in e.value.next
    assert dict((w, s) for w, s, _ in D.doctor())["serial ports"] == "no"


# ---- a board's record

@pytest.mark.parametrize("code, change", [
    ("target.unknown-image", {"image_sha256": "ab" * 32}), ("target.mismatch", {"known_by": B.SAID}), ("target.unknown-image", {"isa_sha256": "0" * 64}),
    ("project.unsupported-value", {"schema": 2}), ("project.unknown-field", {"port": "COM8"}), ("target.unknown-board", {"board": "toaster"}),
    ("project.type", {"image_sha256": "x"}), ("project.unsupported-value", {"known_by": "trust me"})])
def test_a_record_that_is_not_right_is_refused(code, change, tmp_path):
    (tmp_path / "b.json").write_bytes(pretty({**record(), **change}))
    with pytest.raises(Problem) as e:
        B.read(tmp_path / "b.json")
    assert e.value.code == code


def test_an_image_nobody_knows_needs_the_user_s_word(tmp_path):
    (tmp_path / "chip.fs").write_bytes(b"mine")
    with pytest.raises(Problem) as e:
        B.record("tang-primer-25k", tmp_path / "chip.fs")
    assert e.value.code == "target.unknown-image" and "--is 4.0" in e.value.next


# ---- the command

def test_the_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "chip.fs").write_bytes(b"mine")
    port = PicoPort()
    monkeypatch.setattr(link, "open_port", lambda *a, **k: port.again())
    assert cli.run(["board", "tang-primer-25k"]) == 0
    assert "ui_in[0] CS_n" in capsys.readouterr().out
    assert cli.run(["board", "tang-primer-25k", "--loaded", "chip.fs", "--record", "b.json"]) == 3
    assert cli.run(["board", "tang-primer-25k", "--loaded", "chip.fs", "--record", "b.json", "--is", "4.0"]) == 0
    assert cli.run(["new", "uart-send", "u"]) == 0
    at = ["--board", "b.json", "--port", "COM8"]
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(isatty=lambda: True, readline=lambda: "no\n"))
    assert cli.run(["deploy", "u", *at]) == 4
    out = capsys.readouterr()
    assert "taken as given" in out.err and "go on? [y/N]" in out.err and "board.not-agreed" in out.err and not port.chip.commands
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(isatty=lambda: False))
    assert cli.run(["deploy", "u", *at]) == 4, "without a terminal to ask at, only --yes will do"
    assert not port.chip.commands
    assert cli.run(["deploy", "u", *at, "--yes", "--json"]) == 0
    out = capsys.readouterr()
    assert json.loads(out.out)["hardware"]["status"] == "SIMULATED"
    assert cli.run(["monitor", *at]) == 0
    assert "context 0 running, 9 ticks ahead at the least, no fault" in capsys.readouterr().out
    (tmp_path / "u" / "peer.json").write_bytes(pretty({**json.loads((tmp_path / "u" / "peer.json").read_bytes()), "steps": [{"send": "01", "expect": "02"}]}))
    assert cli.run(["deploy", "u", *at, "--yes"]) == 1
    out = capsys.readouterr()
    assert "expected 02" in out.err and "this was a simulated board" in out.out
