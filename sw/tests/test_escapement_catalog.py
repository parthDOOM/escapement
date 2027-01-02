"""The templates, one by one: what each has to do, where its limits are, what goes wrong on purpose, and that the next step works
again. What the other end has to see is written here by hand from each protocol, and none of it comes from a run."""
import json

import pytest

from escapement import TEMPLATES, Problem, Project, Simulator
from escapement import bundle as B
from escapement.devices import common, infrared, signals
from escapement.listing import find, mistaken
from escapement.project import pretty
from escmodels.nec import NecSource

NEW = [t for t in TEMPLATES if t not in ("uart-send", "i2c-eeprom")]


def project(of, peer=None, steps=None, **change):
    files = dict(Project.new(of).changed(**change).files)
    raw = {**json.loads(files["peer.json"]), **(peer or {})}
    if steps is not None:
        raw = {k: v for k, v in raw.items() if k not in ("memory_after", "registers_after")} | {"steps": steps} | (peer or {})
    return Project({**files, "peer.json": pretty(raw)})


def run(of, *a, **kw):
    r = Simulator().run(project(of, *a, **kw))
    assert r.checked.timing["status"] == "CHECKED"
    return r


def received(r):
    return [s.get("received", s.get("acks")) for s in r.transactions]


def wrong(r):
    m = r.mismatch
    return (m.get("step"), m["what"], m["expected"], m["actual"])


# ---- all of them

@pytest.mark.parametrize("of", NEW)
def test_a_new_project_works_and_comes_back_from_its_file(of):
    p = Project.new(of)
    data, r = B.pack(p)
    assert r.passed, r.mismatch
    steps, again = B.verify(data)
    assert again.passed and "same again: PASS" in steps[-1]


ADMITTED = {"i2c-contract", "i2c-controller", "ir-receive", "midi-send", "spi-memory", "uart-receive"}


@pytest.mark.parametrize("of", NEW)
def test_the_image_is_checked_at_both_ends_of_its_clock(of):
    lo, hi, _ = TEMPLATES[of].clock
    for hz in (lo, hi):
        change = {"speed_khz": 100} if of == "i2c-controller" and hz < 23_000_000 else {"baud": 9600} if of == "uart-receive" and hz == lo else {}
        c = Project.new(of).changed(clock_hz=hz, **change).check()
        assert c.timing["status"] == "CHECKED" and (c.admission["status"] == "ADMITTED") == (of in ADMITTED or (of, hz) == ("led-chain", hi)), (hz, c.admission)


@pytest.mark.parametrize("of", [t for t in TEMPLATES if t not in ("i2c-eeprom", "i2c-contract")])     # (these two are stepped tick by tick)
def test_the_ticks_that_are_left_out_change_nothing(of):
    """Tick by tick and with leaps: the same bytes, edges and times. At a low clock where a run is long."""
    hz = {"ir-receive": 1_000_000, "logic-analyser": 1_000_000, "own-signal": 1_000_000}.get(of)
    p = project(of, steps=[{"do": "set", "after_us": n, "levels": v, "expect": v} for n, v in ((9, "0E"), (3000, "0F"), (1, "0D"))]) if of == "logic-analyser" else Project.new(of)
    p = p.changed(clock_hz=hz) if hz else p
    image, device = p.check().image, p.template.device
    assert device.run(image, p, leaps=False) == device.run(image, p, leaps=True)


@pytest.mark.parametrize("off", range(0, 320, 24))
def test_a_leap_ends_before_the_capture_s_time_starts_again(off):
    image, got, wrap = Project.new("logic-analyser").check().image, [], 1 << 24
    for leaps in (False, True):
        w = common.World({p: [(0, 1), (wrap + 300, 0)] if p == 0 else [(0, 1)] for p in range(8)})
        m = signals.Machine(image, board=w)
        common.pass_time(m, w, 100, leaps=False)
        common.leap(m, (wrap - 400 - off - m.now) // 4 * 4)
        common.pass_time(m, w, wrap + 400, leaps=leaps)
        got.append((m.tape[:m.cap.ptr], m.now))
    assert got[0] == got[1] and signals.records(got[0][0])[1:] == [(wrap, 0xFF), (wrap + 302, 0xFE)]


def test_two_drivers_on_one_wire_are_found():
    """The chip's MISO and a wire that holds it low."""
    w = common.World({0: [(0, 0)]})
    w(5, 1, 1)
    assert common.no_conflict(w, {})["mismatch"]["what"] == "the wires"


@pytest.mark.parametrize("of", list(TEMPLATES))
def test_the_mistake_in_the_guide_is_found_by_the_other_end_alone(of):
    r = Simulator().run(mistaken(of))
    assert not r.passed and r.checked.timing["status"] == "CHECKED"


@pytest.mark.parametrize("of, fix", [("uart-receive", {"baud": 57600}), ("spi-memory", {"clock_hz": 50_000_000}), ("i2c-controller", {"speed_khz": 100}),
                                     ("logic-analyser", {"watch": 3}), ("i2c-eeprom", None)])
def test_and_what_the_guide_says_puts_it_right(of, fix):
    p = mistaken(of)
    assert Simulator().run(p.changed(**fix) if fix else p.changed(and_peer=True)).passed


def test_the_catalogue_is_searched_by_task_clock_pins_and_board():
    ids = lambda **kw: {r["id"] for r in find(**kw)}
    assert ids(words=["eeprom", "driver"]) == {"i2c-eeprom"} and ids(words=["EDGES"]) == {"logic-analyser"} and not ids(words=["toaster"])
    assert ids(on_board=True) == {"uart-send", "i2c-eeprom", "midi-send"}
    assert ids(pins=0) == {"logic-analyser", "own-signal"} and "led-chain" not in ids(clock_hz=20_000_000) and "i2c-controller" in ids(clock_hz=20_000_000)


# ---- MIDI

def test_midi_has_its_own_rate_and_not_a_uart_s():
    assert received(run("midi-send")) == ["90 3C 64", "80 3C 00"]
    r = run("midi-send", {"baud": 38400})
    assert not r.passed
    edges = run("midi-send", steps=[{"send": "55", "expect": "55"}]).edges["tx"]
    lows = [t for t, v in edges[1:]]
    assert {b - a for a, b in zip(lows, lows[1:])} == {800}, "55 is a change at every bit: 32 us at 25 MHz"


# ---- UART receive

def test_what_arrives_is_given_to_the_host_and_a_missing_stop_bit_is_flagged():
    """After a missing stop bit the line is still low, which is the next start bit; eight ones and a stop bit follow: FF."""
    assert received(run("uart-receive")) == ["48 69 21", "41! FF", "00 FF 80 A5"]


@pytest.mark.parametrize("baud, good", [(116_300, True), (112_500, True), (128_000, False), (106_000, False)])
def test_the_sender_s_rate_has_limits(baud, good):
    """V.14's basic range is 1% fast to 2.5% slow, and at half a bit in ten, 5%, no receiver of this kind can follow."""
    assert run("uart-receive", {"baud": baud}, [{"do": "send", "data": "00 FF 55 AA", "expect": "00 FF 55 AA"}]).passed == good


def test_a_host_that_reads_too_slowly_loses_bytes_and_the_next_message_arrives():
    """Two words fit, and one more waits in the program. Everything after those is gone."""
    r = run("uart-receive", {"host_reads_every_us": 2000}, [{"do": "send", "data": "01 02 03 04 05 06 07 08", "expect": "01 02 03 04 05 06 07 08"}])
    assert not r.passed and received(r)[0].startswith("01 02")
    assert run("uart-receive", {"host_reads_every_us": 80}, [{"do": "send", "data": "01 02 03 04 05 06 07 08", "expect": "01 02 03 04 05 06 07 08"}]).passed


def test_a_rate_that_the_clock_cannot_serve_is_refused():
    with pytest.raises(Problem) as e:
        Project.new("uart-receive").changed(baud=1_000_000).check()
    assert e.value.code == "build.refused"


# ---- SPI memory

def test_the_memory_wraps_drops_a_cut_byte_and_lets_go_of_miso():
    r = run("spi-memory")
    assert [s.get("received") for s in r.transactions] == ["4A 41 4E 45", None, "11 22", None, "FF FF FF"]
    assert [x["read"] for x in r.record["host_reads"]] == ["22", "33 00", "11"]


@pytest.mark.parametrize("mode, ticks", [(0, 60), (1, 76), (2, 76), (3, 60)])
@pytest.mark.parametrize("hz", [25_000_000, 50_000_000])
def test_the_bus_has_the_clock_limit_that_the_template_states(mode, ticks, hz):
    assert run("spi-memory", {"mode": mode, "sck_hz": hz // ticks}, mode=mode, clock_hz=hz).passed
    assert not run("spi-memory", {"mode": mode, "sck_hz": hz // (ticks - 12)}, mode=mode, clock_hz=hz).passed, "its timing is CHECKED all the same"


def test_a_wrong_byte_is_found_and_the_next_frame_is_right():
    r = run("spi-memory", steps=[{"do": "read", "offset": 16, "count": 2, "expect": "4A 42"}, {"do": "read", "offset": 18, "count": 2, "expect": "4E 45"}])
    assert wrong(r) == (1, "byte 2", "42", "41") and received(r)[1] == "4E 45"


# ---- I2C controller

def test_registers_are_read_and_written_and_nobody_answers_for_another_address():
    r = run("i2c-controller")
    assert [(s["acks"], s.get("received")) for s in r.transactions] == [("AAA", "5A"), ("AAA", None), ("AAA", "C3"), ("NNN", "FF"), ("AAA", "10")]
    assert r.record["registers"] == [{"offset": 2, "expected": "C3", "read": "C3"}]


@pytest.mark.parametrize("stretch", [0, 20, 90])
def test_a_device_may_hold_the_clock(stretch):
    assert run("i2c-controller", {"stretch_us": stretch}).passed


def test_a_clock_that_stays_low_ends_the_program_and_says_so():
    read = {"do": "read", "address": 0x42, "register": 5, "expect": {"acks": "AAA", "data": "5A"}}
    assert received(run("i2c-controller", steps=[read, {"do": "hold-clock", "address": 0x42, "register": 5, "expect": "gives up"}])) == ["5A", "gives up"]
    with pytest.raises(Problem) as e:
        project("i2c-controller", steps=[{"do": "hold-clock", "address": 0x42, "register": 5, "expect": "gives up"}, read])
    assert e.value.code == "project.order"


def test_a_fast_controller_is_too_fast_for_a_standard_bus():
    r = run("i2c-controller", {"mode": "standard"})
    assert wrong(r)[1] == "the bus's timing"
    assert run("i2c-controller", {"mode": "standard"}, speed_khz=100).passed


def test_400_khz_needs_the_clock_that_the_template_states():
    with pytest.raises(Problem) as e:
        Project.new("i2c-controller").changed(clock_hz=20_000_000).check()
    assert e.value.code == "build.refused"


# ---- infrared

def test_a_frame_has_the_bursts_of_the_nec_code():
    """9 ms, 4.5 ms, then 32 bits of 562.5 us bursts with one or three units between, and a last burst: address 04 first, lowest bit first."""
    marks = NecSource(1, [(0, infrared.bits({"do": "frame", "address": 4, "command": 8}))], tick_ns=1000.0).marks
    spaces = [round((b[0] - a[1]) / 562.5) for a, b in zip(marks, marks[1:])]
    assert round(marks[0][1]) == 9000 and spaces[0] == 8 and len(marks) == 34
    byte = lambda v: [3 if v >> i & 1 else 1 for i in range(8)]
    assert spaces[1:] == byte(0x04) + byte(0xFB) + byte(0x08) + byte(0xF7)


def test_frames_repeats_and_a_wide_address_are_reported_and_a_damaged_one_is_not():
    assert received(run("ir-receive")) == ["0x04: 0x08", "repeat", "", "0x1234: 0xC3"]


@pytest.mark.parametrize("speed, good", [(91, True), (111, True), (85, False), (118, False)])
def test_the_remote_s_clock_has_limits(speed, good):
    frame = {"do": "frame", "address": 0x5A, "command": 0xC3, "expect": "0x5A: 0xC3"}
    r = run("ir-receive", {"speed_percent": speed}, [frame])
    assert r.passed == good and received(r)[0] in ("0x5A: 0xC3", "")


# ---- LEDs

def test_each_led_gets_its_colour_and_no_led_is_a_picture_too():
    assert received(run("led-chain")) == ["00FF10 00FF11 00FF12", "800000", ""]


def test_the_step_carries_from_blue_into_red():
    """It is one number of 24 bits: after 00 00 FF comes 00 01 00, and after FF FF FF nothing that an LED could show more."""
    r = run("led-chain", steps=[{"do": "show", "colour": "00 00 FF", "add": "00 00 01", "leds": 2, "expect": "0000FF 000100"},
                                {"do": "show", "colour": "FF FF FF", "add": "00 00 01", "leds": 2, "expect": "FFFFFF 000000"}])
    assert r.passed


def test_a_wrong_colour_is_found_by_its_led():
    r = run("led-chain", steps=[{"do": "show", "colour": "01 02 03", "add": "00 00 00", "leds": 2, "expect": "010203 010204"},
                                {"do": "show", "colour": "01 02 03", "add": "00 00 00", "leds": 1, "expect": "010203"}])
    assert wrong(r) == (1, "LED 2", "010204", "010203") and received(r)[1] == "010203"


# ---- logic analyser

def test_changes_are_recorded_with_their_times_over_a_wrap_of_the_clock():
    r = run("logic-analyser")
    assert received(r) == ["0E", "0C", "", "8F"]
    at = [s.get("recorded_at_us") for s in r.transactions]
    assert round(at[1] - at[0], 3) == 2 and round(at[3] - at[1], 3) == 700_005, "the change that nobody watches took 5 us"


def test_a_full_memory_stops_the_record():
    """Four records: the levels at the start and three changes."""
    steps = [{"do": "set", "after_us": 5, "levels": v, "expect": v if i < 3 else ""} for i, v in enumerate(("0E", "0F", "0E", "0F", "0E"))]
    r = run("logic-analyser", steps=steps, records=4)
    assert r.passed and r.record["capture"]["full"] and r.record["capture"]["records"] == 4


def test_a_pin_that_is_not_watched_leaves_no_record():
    steps = [{"do": "set", "after_us": 5, "levels": "0E", "expect": "0E"}, {"do": "set", "after_us": 5, "levels": "0C", "expect": "0C"}]
    assert run("logic-analyser", steps=steps, watch=3).passed
    assert wrong(run("logic-analyser", steps=steps, watch=1)) == (2, "the record", "0C", "none")


# ---- I2C monitor

OK = {"do": "clock", "low_ns": 6500, "setup_ns": 1000, "high_ns": 4200, "expect": ""}


@pytest.mark.parametrize("name, field, legal, short", [("high", "high_ns", 4000, 3980), ("low", "low_ns", 4700, 4680), ("setup", "setup_ns", 240, 220)])
def test_a_pulse_on_either_side_of_a_limit(name, field, legal, short):
    """One tick is 20 ns. The setup limit of 250 ns is 12 whole ticks, so 240 passes."""
    more = {"high_ns": 5800} if name == "low" else {}
    r = run("i2c-monitor", steps=[{**OK, **more}, {**OK, **more, field: legal}, {**OK, **more, field: short, "expect": name}, {**OK, **more}])
    assert r.passed, r.mismatch
    assert r.transactions[2]["measured_ns"] == {name: short}


def test_two_limits_at_once_and_a_wrong_expectation():
    r = run("i2c-monitor", steps=[OK, {**OK, "low_ns": 4000, "expect": "low period"}, {**OK, "expect": "high"}])
    assert received(r)[:2] == ["", "low period"] and wrong(r) == (3, "the report", "high", "nothing")


@pytest.mark.parametrize("of", ["i2c-monitor", "logic-analyser", "ir-receive", "uart-receive"])
def test_what_only_listens_drives_nothing(of):
    p = Project.new(of)
    assert not any(p.check().image.pin_owned)


# ---- a signal of one's own, from a table

def defined(of, change, peer=None, **kw):
    """The new project with some values of its definition changed, {"symbols.zero": ...}."""
    p = project(of, peer, **kw)
    raw = json.loads(p.files[p.definition_file])
    for where, v in change.items():
        at, keys = raw, where.split(".")
        for k in keys[:-1]:
            at = at[int(k) if k.isdigit() else k]
        at[int(keys[-1]) if keys[-1].isdigit() else keys[-1]] = v
    return Project({**p.files, p.definition_file: pretty(raw)})


def test_the_signal_is_the_table_s_to_the_tick():
    """A53C by hand: 1010 0101 0011 1100, highest bit first. T is 300 us, 7,500 ticks at 25 MHz."""
    edges = run("own-signal", steps=[{"do": "send", "word": "A53C", "expect": "A53C"}]).edges["signal"]
    spans = [b - a for (a, _), (b, _) in zip(edges[2:], edges[3:])]
    assert all(s % 7500 == 0 for s in spans)
    bit = {"0": [1, 3], "1": [3, 1]}
    assert [s // 7500 for s in spans] == [12, 4] + [n for b in "1010010100111100" for n in bit[b]] + [1]


def test_an_edited_table_runs_and_its_old_receiver_finds_the_difference():
    faster = {"constants.T": "CLK_KHZ * 2 // 10"}                         # 200 us
    r = Simulator().run(defined("own-signal", faster))
    assert wrong(r)[:3] == (1, "the start", "3,600 then 1,200 us")
    told = {"start_us": [2400, 800], "zero_us": [200, 600], "one_us": [600, 200]}
    assert received(Simulator().run(defined("own-signal", faster, told))) == ["A53C", "0001"]


def test_eight_bits_the_lowest_first_on_another_pin_at_rest_high():
    change = {"pins.TX": {"pin": 5, "idle": 1}, "symbols": {"zero": [[{"TX": 0}, "T"], [{"TX": 1}, "3 * T"]], "one": [[{"TX": 0}, "3 * T"], [{"TX": 1}, "T"]],
              "end": [[{"TX": 0}, "T"], [{"TX": 1}, "30 * T"]]}, "frame": [{"bits": 8, "order": "lsb", "choose": ["zero", "one"]}, "end"]}
    peer = {"pulse_level": 0, "start_us": [], "bits": 8, "order": "lsb", "steps": [{"do": "send", "word": "C5", "expect": "C5"}]}
    p = defined("own-signal", change, peer, clock_hz=10_000_000)
    assert Simulator().run(p).passed and p.check().image.pin_owned[5]


def test_a_rate_beyond_the_program_is_refused_with_the_instruction_that_falls_behind():
    with pytest.raises(Problem) as e:
        Simulator().run(defined("own-signal", {"constants.T": "3"}))
    assert e.value.code == "timing.not-checked" and "PAST" in e.value.actual and "project.asm:" in e.value.actual


@pytest.mark.parametrize("code, field, change", [
    ("project.unknown-field", "table.wait_for", {"wait_for": "ACK"}), ("project.table", "table.json", {"frame": ["start", "ack"]}),
    ("project.table", "table.json", {"symbols.zero": [[{"TX": "in"}, "T"]]}), ("project.pin", "table.pins", {"pins": {"A": {"pin": 0, "idle": 0}, "B": {"pin": 1, "idle": 0}}}),
    ("project.type", "table.name", {"name": "my remote"}), ("project.table", "table.json", {"frame": [{"bits": 33, "order": "msb", "choose": ["zero", "one"]}]}),
    ("tool.assembler", None, {"constants.T": "__import__('os')"})])
def test_what_a_table_cannot_say_is_refused(code, field, change):
    with pytest.raises(Problem) as e:
        defined("own-signal", change).check()
    assert (e.value.code, e.value.field) == (code, field)


def test_pulses_that_could_be_confused_are_no_receiver():
    with pytest.raises(Problem) as e:
        project("own-signal", {"tolerance_percent": 45, "zero_us": [300, 900], "one_us": [500, 700]})
    assert e.value.code == "project.ambiguous"


# ---- an I2C controller from a contract

def test_every_rule_of_the_contract_is_judged_in_every_step():
    r = run("i2c-contract")
    assert [(s.get("acks"), s.get("received"), s["rules"]) for s in r.transactions] == [
        ("AAA", "5A", "kept"), ("AAA", None, "kept"), ("AAA", "A7", "kept"), ("NNN", "FF", "kept"), (None, "gives up", "kept")]


READ = {"do": "read", "address": 0x42, "register": 5, "answers": "AAA", "gives": "5A", "hold_us": 0, "expect": {"acks": "AAA", "data": "5A"}}


STANDARD = {f"controller.{k}.min": v for k, v in (("t_low", "4700 ns"), ("t_high", "4 us"), ("t_period", "10 us"), ("t_hd_sta", "4 us"), ("t_su_sta", "4700 ns"),
                                                  ("t_su_sto", "4 us"), ("t_buf", "4700 ns"), ("t_su_dat", "250 ns"))}


@pytest.mark.parametrize("change", [STANDARD, {"peer.data_valid.max": "3450 ns", "peer.release.max": "3450 ns"}],
                         ids=["a slow bus", "a slow device"])
def test_an_edited_contract_is_compiled_and_kept(change):
    r = Simulator().run(defined("i2c-contract", change, steps=[READ]))
    assert r.passed and r.checked.build["image_sha256"] != Project.new("i2c-contract").check().build["image_sha256"]


def test_a_contract_that_cannot_be_kept_is_refused_with_its_reason():
    with pytest.raises(Problem) as e:
        defined("i2c-contract", {"controller.t_period_max": {"max": "2000 ns", "source": "mine"}}).check()
    assert e.value.code == "build.refused" and "73 ticks" in e.value.actual and "50 ticks" in e.value.actual


@pytest.mark.parametrize("rule, kind, value", [("reply", "max", "100 ns"), ("t_high", "min", "4 us")])
def test_a_rule_that_the_compiler_leaves_out_is_found_broken_by_the_judge(rule, kind, value):
    """It does not use the reply time at all, and a longer high time not for the clock of a repeated START."""
    r = Simulator().run(defined("i2c-contract", {f"controller.{rule}.{kind}": value}, steps=[READ]))
    assert r.checked.timing["status"] == "CHECKED" and wrong(r)[1:3] == (f"the rule controller.{rule}", f"{kind} {value}") and "ticks" in wrong(r)[3]


@pytest.mark.parametrize("change", [{"controller.t_low.min": "5 parsec"}, {"controller.t_foo": {"min": "1 us", "source": "x"}}, {"controller.t_low": {"min": "1 us"}}, {"wires": {}}])
def test_what_a_contract_cannot_say_is_refused(change):
    with pytest.raises(Problem) as e:
        defined("i2c-contract", change)
    assert e.value.code in ("project.contract", "project.unknown-field")


def test_the_definition_is_in_the_file_and_in_the_project_s_hash():
    p = defined("own-signal", {"title": "Another"})
    data, _ = B.pack(p)
    again = B.project_in(*B.read(data))
    assert again.files["table.json"] == p.files["table.json"] and again.digest == p.digest != Project.new("own-signal").digest


# ---- refusals, by the field's name

@pytest.mark.parametrize("of, field, peer", [
    ("uart-receive", "peer.steps[1].expect", {"steps": [{"do": "send", "data": "41", "expect": "41?"}]}),
    ("uart-receive", "peer.host_reads_every_us", {"host_reads_every_us": 5}),
    ("spi-memory", "peer.steps[1].expect", {"steps": [{"do": "read", "offset": 0, "count": 2, "expect": "00"}]}),
    ("spi-memory", "peer.steps[1].bits", {"steps": [{"do": "write-cut", "offset": 0, "data": "11", "bits": 8}]}),
    ("spi-memory", "peer.mode", {"mode": 4}),
    ("i2c-controller", "peer.steps[1].expect.acks", {"steps": [{"do": "read", "address": 66, "register": 0, "expect": {"acks": "AA", "data": "10"}}]}),
    ("i2c-controller", "peer.stretch_us", {"stretch_us": 100}),
    ("ir-receive", "peer.steps[1].expect", {"steps": [{"do": "repeat", "expect": "again"}]}),
    ("ir-receive", "peer.steps[1].address", {"steps": [{"do": "frame", "address": 65536, "command": 0, "expect": ""}]}),
    ("led-chain", "peer.steps[1].expect", {"steps": [{"do": "show", "colour": "00 00 00", "add": "00 00 00", "leds": 1, "expect": "00000"}]}),
    ("led-chain", "peer.steps[1].leds", {"steps": [{"do": "show", "colour": "00 00 00", "add": "00 00 00", "leds": 65, "expect": ""}]}),
    ("logic-analyser", "peer.steps[1].after_us", {"steps": [{"do": "set", "after_us": 0, "levels": "00", "expect": "00"}]}),
    ("i2c-monitor", "peer.steps[1].expect", {"steps": [{**OK, "expect": "stop"}]}),
    ("i2c-monitor", "peer.steps[1].setup_ns", {"steps": [{**OK, "setup_ns": 6500}]}), ("midi-send", "peer.peer", {"peer": "uart-sender"})])
def test_a_value_that_is_not_right_is_refused_by_name(of, field, peer):
    with pytest.raises(Problem) as e:
        project(of, peer)
    assert e.value.field == field or (e.value.field or "").startswith(field), e.value
