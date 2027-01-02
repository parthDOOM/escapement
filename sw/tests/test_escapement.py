"""The package `escapement`: what a project may say, what is made of it, and what the other end has to see.

The expected bytes and levels are written here by hand, from the UART frame (one start bit, eight data bits with the
lowest first, one stop bit). None of them comes from a run."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from escapement import TEMPLATES, Problem, Project, Simulator
from escapement import build as B
from escapement import problems
from escapement.project import FILE, pretty

REPO = Path(__file__).resolve().parents[2]


def project(of="uart-send", peer=None, peer_raw=None, name="project", data=None, **change):
    """A new project with some of its values replaced."""
    files = dict(Project.new(of).files)
    raw = {**json.loads(files[FILE]), **change}
    files[FILE] = pretty(raw)
    if peer is not None:
        files["peer.json"] = pretty({**json.loads(files["peer.json"]), **peer})
    if peer_raw is not None:
        files["peer.json"] = peer_raw
    if data is not None:
        files["contents.bin"] = data
    return Project(files, name)


def refused(code, field=None, **kw):
    with pytest.raises(Problem) as e:
        project(**kw)
    assert (e.value.code, e.value.field) == (code, field or e.value.field)
    return e.value


def esc(*args, cwd=None):
    r = subprocess.run([sys.executable, "-m", "escapement", *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                       cwd=cwd, env={**os.environ, "PYTHONPATH": str(REPO / "sw")})
    assert "Traceback" not in r.stderr
    return r


# ---- what a project may say

@pytest.mark.parametrize("code, field, change", [
    ("project.schema", "project.schema", {"schema": 2}),
    ("project.type", "project.schema", {"schema": True}),
    ("project.unknown-template", "project.template", {"template": "toaster"}),
    ("project.unknown-field", "project.colour", {"colour": "red"}),
    ("project.type", "project.clock_hz", {"clock_hz": "25000000"}),
    ("project.out-of-range", "project.clock_hz", {"clock_hz": 3_999_000}),
    ("project.out-of-range", "project.clock_hz", {"clock_hz": 50_001_000}),
    ("project.clock", "project.clock_hz", {"clock_hz": 25_000_500}),
    ("project.pin", "project.pins.tx", {"pins": {"tx": 8}}),
    ("project.type", "project.pins.tx", {"pins": {"tx": True}}),
    ("project.missing-field", "project.pins.tx", {"pins": {}}),
    ("project.unknown-field", "project.pins.rx", {"pins": {"tx": 0, "rx": 1}}),
    ("project.unsupported-value", "project.settings.baud", {"settings": {"baud": 9600}}),
    ("project.unknown-field", "project.initial_data", {"initial_data": "x.bin"}),
    ("project.missing-file", "project.scenario", {"scenario": "other.json"}),
    ("project.same-file", "project.scenario", {"scenario": "project.json"})])
def test_a_value_that_is_not_right_is_refused_by_name(code, field, change):
    refused(code, field, **change)


@pytest.mark.parametrize("code, text", [
    ("project.duplicate-field", '{"schema": 1, "schema": 1}'), ("project.not-whole", '{"schema": 1.0}'),
    ("project.out-of-range", '{"schema": ' + "9" * 5000 + "}"), ("project.not-whole", '{"schema": NaN}'), ("project.not-whole", '{"schema": 1e0}'), ("project.syntax", '{"schema": 1'),
    ("project.type", "[1]"), ("project.encoding", b'{"schema": "\xff"}'), ("project.syntax", "[" * 100_000)],
    ids=["twice", "fraction", "5,000 digits", "nan", "exponent", "cut off", "a list", "not utf-8", "deep"])
def test_json_that_could_mean_two_things_is_refused(code, text):
    with pytest.raises(Problem) as e:
        Project({FILE: text if isinstance(text, bytes) else text.encode()})
    assert e.value.code == code


@pytest.mark.parametrize("code, field, peer", [
    ("project.unsupported-value", "peer.peer", {"peer": "i2c-controller"}),
    ("project.out-of-range", "peer.baud", {"baud": 299}),
    ("project.out-of-range", "peer.steps", {"steps": []}),
    ("project.out-of-range", "peer.steps", {"steps": [{"send": "00", "expect": "00"}] * 17}),
    ("project.hex", "peer.steps[1].send", {"steps": [{"send": "4", "expect": "04"}]}),
    ("project.hex", "peer.steps[2].expect", {"steps": [{"send": "04", "expect": "04"}, {"send": "04", "expect": "0x4"}]}),
    ("project.out-of-range", "peer.steps[1].send", {"steps": [{"send": "", "expect": ""}]}),
    ("project.out-of-range", "peer.steps[1].send", {"steps": [{"send": "00 " * 257, "expect": ""}]}),
    ("project.out-of-range", "peer.steps: bytes to send in all", {"steps": [{"send": "00 " * 200, "expect": ""}] * 2}),
    ("project.missing-field", "peer.steps[1].expect", {"steps": [{"send": "00"}]})])
def test_a_scenario_that_is_not_right_is_refused_by_name(code, field, peer):
    refused(code, field, peer=peer)


@pytest.mark.parametrize("name", ["../peer.json", "a/b", "C:peer", "..", "", "peer.json ", "a\\b", "x\n"])
def test_a_project_names_files_of_its_own_folder_only(tmp_path, name):
    Project.new("uart-send").write(tmp_path / "p")
    raw = json.loads((tmp_path / "p" / FILE).read_bytes())
    (tmp_path / "p" / FILE).write_bytes(pretty({**raw, "scenario": name}))
    with pytest.raises(Problem) as e:
        Project.open(tmp_path / "p")
    assert (e.value.code, e.value.field) == ("project.file-name", "project.scenario")


def test_a_new_project_is_written_once_and_read_back_the_same(tmp_path):
    for t in TEMPLATES:
        made = Project.new(t)
        made.write(tmp_path / t)
        again = Project.open(tmp_path / t)
        assert (again.digest, again.files) == (made.digest, made.files) and all(b"\r" not in v for k, v in made.files.items() if k != "contents.bin")
        with pytest.raises(Problem, match="already"):
            made.write(tmp_path / t)


def test_the_layout_of_the_files_does_not_change_a_project_and_a_value_does():
    a = project()
    files = {**a.files, FILE: b"\xef\xbb\xbf" + json.dumps(json.loads(a.files[FILE]), indent=7).encode()}
    assert Project(files).digest == a.digest
    others = [project(pins={"tx": 1}), project(clock_hz=24_000_000), project(peer={"baud": 9600})]
    assert len({a.digest, *(o.digest for o in others)}) == 4


# ---- the image, and what is shown about it

def test_the_default_uart_is_the_library_program_checked_and_admitted():
    c = project().check()
    assert c.build["image_sha256"] == "5c85fc88ff398b7df764b86c43c2ce62f3e35f2dfb1a7d7b0ada6615a9cdd9d5"   # the library's own, 25 MHz
    assert (c.timing["status"], c.admission["status"], c.build["contexts"]) == ("CHECKED", "ADMITTED", [0])
    assert c.record["target"]["isa"] == "4.0" and c.record["clock_hz"] == 25_000_000


def test_the_clock_is_part_of_what_was_checked():
    a, b = project().check(), project(clock_hz=50_000_000).check()
    assert a.build["image_sha256"] != b.build["image_sha256"]
    with pytest.raises(Problem, match="another project"):
        Simulator().run(b.project, a)


@pytest.mark.parametrize("status", ["POSSIBLE", "REFUTED", "NOT_PROVEN", None])
def test_nothing_is_run_unless_every_context_is_checked(monkeypatch, status):
    """escert says something else than CHECKED, or nothing at all about the context."""
    p, real = project(), B.certify

    def other(image):
        certs = real(image)
        for c in certs:
            c.status = status
        return certs if status else []

    monkeypatch.setattr(B, "certify", other)
    monkeypatch.setattr(p.template.device, "run", lambda *a: pytest.fail("it ran"))
    assert p.check().timing["status"] == "NOT_CHECKED"
    with pytest.raises(Problem) as e:
        Simulator().run(p)
    assert e.value.code == "timing.not-checked" and problems.exit_status(e.value) == problems.NOT_CHECKED


def test_a_checker_that_breaks_has_shown_nothing(monkeypatch):
    def broken(*a):
        raise RuntimeError("out of memory")
    monkeypatch.setattr(B, "certify", broken)
    monkeypatch.setattr(B.escproof, "certify", broken)
    c = project().check()
    assert (c.timing["status"], c.admission["status"]) == ("ERROR", "ERROR")
    with pytest.raises(Problem):
        c.require_checked()
    with pytest.raises(Problem):
        c.require_admitted()


def test_a_program_with_a_real_timing_fault_is_found_by_the_real_checkers(monkeypatch):
    """A bit of five ticks, in the same program: the loop is slower than that."""
    t = TEMPLATES["uart-send"]
    slow = (REPO / "firmware" / t.firmware).read_text(encoding="utf-8")
    slow = slow.replace(".equ BIT, NEAR + (FAST - NEAR) * (FAST > NEAR)", ".equ BIT, 5").replace(".assert", "; .assert")
    monkeypatch.setitem(t.__dict__, "source", lambda p: slow)
    c = project().check()
    assert c.timing["status"] == "NOT_CHECKED" and c.admission["status"] == "NOT_PROVED"
    assert "reason" in c.timing["contexts"][0]


# ---- the other end

FRAMES = {0x48: "0000100101", 0x69: "0100101101", 0x21: "0100001001", 0x00: "0000000001", 0xFF: "0111111111", 0x80: "0000000011",
          0xA5: "0101001011"}


@pytest.mark.parametrize("clock, tick", [(4_000_000, 35), (25_000_000, 217), (50_000_000, 434)])
@pytest.mark.parametrize("pin", [0, 7])
def test_the_line_has_the_frames_written_by_hand(clock, tick, pin):
    run = Simulator().run(project(clock_hz=clock, pins={"tx": pin})).require_expected()
    line = [v for (t, v), (e, _) in zip(run.edges["tx"], [*run.edges["tx"][1:], [run.ticks, 0]]) for _ in range(t, e)]
    seen, t = [], line.index(1)
    while 0 in line[t:]:
        t = line.index(0, t)
        cells = [set(line[t + i * tick:t + (i + 1) * tick]) for i in range(10)]
        assert all(len(c) == 1 for c in cells)
        seen.append("".join(str(*c) for c in cells))
        t += 10 * tick - 1
    assert seen == [FRAMES[b] for b in (0x48, 0x69, 0x21, 0x00, 0xFF, 0x80, 0xA5)]


@pytest.mark.parametrize("send, expect, what, wanted, got", [
    ("48 69 21", "48 69 20", "byte 3", "20", "21"), ("48 69 21", "49 69 21", "byte 1", "49", "48"),
    ("48 69", "48 69 21", "byte 3", "21", "nothing more"), ("48 69 21", "48 69", "byte 3", "nothing more", "21"),
    ("00", "", "byte 1", "nothing more", "00")])
def test_a_wrong_expectation_fails_at_its_byte_while_the_timing_stays_checked(send, expect, what, wanted, got):
    run = Simulator().run(project(peer={"steps": [{"send": "A5", "expect": "A5"}, {"send": send, "expect": expect},
                                                  {"send": "80", "expect": "80"}]}))
    m = run.mismatch
    assert (m["step"], m["what"], m["expected"], m["actual"]) == (2, what, wanted, got)
    assert run.checked.timing["status"] == "CHECKED" and run.report()["peer"]["status"] == "FAIL"
    assert [s["received"] for s in run.transactions] == ["A5", send, "80"]          # and the next step is right
    if "us" in m and got != "nothing more":                                        # the middle of that byte's stop bit
        falls = [t for t, v in run.edges["tx"] if t and not v]
        assert any(abs(m["us"] * 25 - (t + 9.5 * 217)) < 4 for t in falls)
    with pytest.raises(Problem) as e:
        run.require_expected()
    assert problems.exit_status(e.value) == problems.MISMATCH


def test_a_receiver_at_another_rate_does_not_pass():
    run = Simulator().run(project(peer={"baud": 57600}))
    assert not run.passed and run.transactions[0]["received"] != "48 69 21"


def test_a_long_message_arrives_whole():
    data = bytes(i * 37 + 11 & 255 for i in range(256)).hex(" ")
    Simulator().run(project(clock_hz=4_000_000, peer={"steps": [{"send": data, "expect": data}]})).require_expected()


# ---- the command

def test_the_command_and_the_library_say_the_same(tmp_path):
    assert esc("new", "uart-send", tmp_path / "p").returncode == 0
    r = esc("simulate", tmp_path / "p", "--json")
    assert r.returncode == 0 and r.stderr == ""
    assert json.loads(r.stdout) == json.loads(json.dumps(Simulator().run(Project.open(tmp_path / "p")).report()))


def test_the_command_s_exit_status(tmp_path):
    esc("new", "uart-send", tmp_path / "p")
    peer = tmp_path / "p" / "peer.json"
    peer.write_bytes(peer.read_bytes().replace(b'"expect": "48 69 21"', b'"expect": "48 69 20"'))
    r = esc("simulate", tmp_path / "p")
    assert r.returncode == 1 and "FAIL" in r.stdout and "timing     CHECKED" in r.stdout
    assert all(x in r.stderr for x in ("peer.mismatch", "step 1, byte 3", "expected 20", "found    21"))
    r = esc("simulate", tmp_path / "p", "--json")
    said = json.loads(r.stdout)                                                     # one object: the record, and what is wrong
    assert r.returncode == 1 and said["peer"]["status"] == "FAIL" and said["problem"]["code"] == "peer.mismatch" and "image_sha256" in said["build"]
    assert esc("check", tmp_path / "p").returncode == 0                             # the expectation is not a matter of timing
    r = esc("check", tmp_path / "nowhere", "--json")
    assert r.returncode == 2 and json.loads(r.stdout)["problem"]["code"] == "project.missing"
    assert esc("new", "uart-send", tmp_path / "p").returncode == 2


# ---- the package

def test_the_list_of_packaged_files_is_current():
    r = subprocess.run([sys.executable, "-B", REPO / "scripts" / "sdk.py", "list", "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def test_another_copy_of_a_tool_is_not_used(tmp_path):
    (tmp_path / "escasm").mkdir()
    (tmp_path / "escasm" / "__init__.py").write_text("")
    code = "import sys; sys.path.insert(0, sys.argv[1]); import escasm; sys.path.insert(0, sys.argv[2]); import escapement.project"
    r = subprocess.run([sys.executable, "-c", code, str(tmp_path), str(REPO / "sw")], capture_output=True, text=True,
                       env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
    assert "was already imported from" in r.stderr


# ---- the EEPROM. What a 24C02 at 0x51 does is written here by hand, and the wire is read by a decoder of this file's own

HELD = b"\0" * 16 + b"JANE"
ON_THE_WIRE = [[(0xA0, 1)], [(0xA2, 0), (16, 0), (0xA3, 0), (0x4A, 0), (0x41, 0), (0x4E, 0), (0x45, 1)],
               [(0xA2, 0), (16, 0), (1, 0), (2, 0)], [(0xA2, 0), (16, 0), (0xA3, 0), (1, 0), (2, 0), (0x4E, 0), (0x45, 1)],
               [(0xA2, 0), (30, 0), (1, 0), (2, 0), (3, 0)], [(0xA2, 0), (24, 0), (0xA3, 0), (3, 1)]]


def eeprom(**kw):
    return project("i2c-eeprom", **kw)


def wire(run):
    """[[(byte, the ninth bit)]] of each transaction, from the two lines' changes."""
    levels = {n: dict(run.edges[n]) for n in ("scl", "sda")}
    out, bits, c, d = [], [], 1, 1
    for t in sorted(levels["scl"].keys() | levels["sda"].keys()):
        c2, d2 = levels["scl"].get(t, c), levels["sda"].get(t, d)
        if c and c2 and d != d2:
            if not d2 and (not out or out[-1][-1:] == ["stop"]):
                out.append([])
            elif d2:
                out[-1].append("stop")
            bits = []
        elif not c and c2:
            bits.append(d2)
            if len(bits) == 9:
                out[-1].append((int("".join(map(str, bits[:8])), 2), bits[8]))
                bits = []
        c, d = c2, d2
    assert all(x[-1] == "stop" for x in out)
    return [x[:-1] for x in out]


@pytest.mark.parametrize("mode", ["standard", "fast"])
@pytest.mark.parametrize("clock, pins", [(20_000_000, (2, 3)), (25_000_000, (0, 7)), (50_000_000, (6, 1))])
def test_the_eeprom_s_wire_has_the_bytes_written_by_hand(mode, clock, pins):
    p = eeprom(clock_hz=clock, pins=dict(zip(("scl", "sda"), pins)), peer={"mode": mode})
    run = Simulator().run(p).require_expected()
    assert wire(run) == ON_THE_WIRE
    assert (run.checked.timing["status"], run.checked.admission["status"]) == ("CHECKED", "ADMITTED")
    run.checked.require_admitted()


def test_the_whole_memory_is_loaded_and_is_part_of_the_image():
    c = eeprom().check()
    assert c.build["image_sha256"] == "fe8dbd4cde6e54f7dda926671d349d00163adaf98e5311462df321e3a80689e4"
    assert c.build["tape_words"] == 256
    assert c.image.tape == [*HELD, *[0] * 236] and sorted(set(c.image.tape_used)) == list(range(256))
    others = {eeprom(data=d).check().build["image_sha256"] for d in (b"", HELD[:-1] + b"F", bytes(range(256)))}
    assert len(others | {c.build["image_sha256"]}) == 4


@pytest.mark.parametrize("size, good", [(0, True), (256, True), (257, False)])
def test_as_much_data_as_it_holds(size, good):
    data = bytes(i * 7 + 1 & 255 for i in range(size))
    if not good:
        assert "at most 256 bytes" in str(refused("project.too-large", "project.initial_data", of="i2c-eeprom", data=data))
        return
    last = (data + b"\0" * 256)[:256][252:]
    steps = [{"do": "read", "address": 81, "offset": 252, "count": 4, "expect": {"acks": "AAA", "data": last.hex(" ")}}]
    Simulator().run(eeprom(data=data, peer={"steps": steps, "memory_after": []})).require_expected()


@pytest.mark.parametrize("address, good", [(0x07, False), (0x08, True), (0x77, True), (0x78, False)])
def test_addresses_that_i2c_keeps_for_itself_are_refused(address, good):
    if not good:
        refused("project.out-of-range", "project.settings.address", of="i2c-eeprom", settings={"address": address})
    else:
        p = eeprom().changed(and_peer=True, address=address)
        Simulator().run(p).require_expected()


def test_a_moved_target_is_not_found_at_its_old_address():
    p = eeprom().changed(address=0x52)
    run = Simulator().run(p)
    assert (run.mismatch["step"], run.mismatch["what"], run.mismatch["actual"]) == (2, "acknowledgement 1", "N")
    assert [s["acks"] for s in run.transactions] == ["N"] * 6 and run.checked.timing["status"] == "CHECKED"
    with pytest.raises(Problem, match="(?s)asks 0x51.*at 0x52"):
        run.require_expected()
    both = eeprom().changed(and_peer=True, address=0x52)
    Simulator().run(both).require_expected()
    assert p.changed(and_peer=True).files == both.files                            # and also when the chip has moved before
    old, new = (json.loads(x.files["peer.json"]) for x in (eeprom(), both))
    assert [s["expect"] for s in old["steps"]] == [s["expect"] for s in new["steps"]]
    assert [s["address"] for s in new["steps"]] == [80, *[0x52] * 5]


def step(n, **change):
    """The sample scenario with something of step n changed."""
    steps = json.loads(Project.new("i2c-eeprom").files["peer.json"])["steps"]
    for k, v in change.items():
        steps[n - 1]["expect"][k] = v
    return {"steps": steps}


@pytest.mark.parametrize("peer, where", [
    (step(2, data="4A 41 4F 45"), (2, "byte 3", "4F", "4E")), (step(6, data="00"), (6, "byte 1", "00", "03")),
    (step(1, acks="A"), (1, "acknowledgement 1", "A", "N")), (step(3, acks="AAN"), (3, "acknowledgement 3", "N", "A")),
    ({"memory_after": [{"offset": 30, "data": "01 03"}]}, (None, "the memory from 30", "01 03", "01 02"))])
def test_a_wrong_expectation_of_the_bus_is_found_where_it_is(peer, where):
    run = Simulator().run(eeprom(peer=peer))
    m = run.mismatch
    assert (m.get("step"), m["what"], m["expected"], m["actual"]) == where
    assert run.checked.timing["status"] == "CHECKED" and len(run.transactions) == 6


@pytest.mark.parametrize("code, field, peer", [
    ("project.acks", "peer.steps[2].expect.acks", step(2, acks="AA")), ("project.acks", "peer.steps[2].expect.acks", step(2, acks="NA")),
    ("project.acks", "peer.steps[3].expect.acks", step(3, acks="AAAAA")), ("project.acks", "peer.steps[1].expect.acks", step(1, acks="")),
    ("project.unsupported-value", "peer.steps[2].expect.data: bytes", step(2, data="4A")),
    ("project.unsupported-value", "peer.steps[2].expect.data: bytes", step(2, acks="N")),
    ("project.unknown-field", "peer.steps[3].expect.data", step(3, data="01")),
    ("project.type", "peer.steps[1].do", {"steps": [{}]}),
    ("project.out-of-range", "peer.memory_after[1].offset", {"memory_after": [{"offset": 255, "data": "01 02"}]}),
    ("project.unsupported-value", "peer.mode", {"mode": "fast-plus"})])
def test_a_bus_scenario_that_is_not_right_is_refused_by_name(code, field, peer):
    refused(code, field, of="i2c-eeprom", peer=peer)


def test_read_next_goes_on_where_the_last_read_ended():
    steps = [{"do": "read", "address": 81, "offset": 16, "count": 2, "expect": {"acks": "AAA", "data": "4A 41"}},
             {"do": "read-next", "address": 81, "count": 2, "expect": {"acks": "A", "data": "4E 45"}}]
    run = Simulator().run(eeprom(peer={"steps": steps, "memory_after": []})).require_expected()
    assert wire(run)[1] == [(0xA3, 0), (0x4E, 0), (0x45, 1)]


def test_a_bus_that_stalls_ends_and_says_where(monkeypatch):
    """Something else holds the clock low from the middle of the second transaction."""
    from escapement.devices import i2c
    from escmodels.board import Device

    class Stuck(Device):
        def step(self, t, bus):
            return (4, 0) if t > 3000 else (0, 0)

    monkeypatch.setattr(i2c, "Board", lambda ctl, _real=i2c.Board: _real(ctl, Stuck()))
    run = Simulator().run(eeprom())
    assert run.mismatch["step"] == 2 and run.mismatch["actual"] == "the bus stalled" and len(run.transactions) == 2
    assert run.ticks < 200_000


def test_a_target_too_slow_for_the_bus_fails_although_its_timing_is_checked(monkeypatch):
    """Why the template has a lowest clock: at 12 MHz every edge is on time and Fast mode still does not work."""
    monkeypatch.setitem(TEMPLATES["i2c-eeprom"].__dict__, "clock", (4_000_000, 50_000_000, 25_000_000))
    run = Simulator().run(eeprom(clock_hz=12_000_000))
    assert run.checked.timing["status"] == "CHECKED" and not run.passed
    Simulator().run(eeprom(clock_hz=12_000_000, peer={"mode": "standard"})).require_expected()
    monkeypatch.undo()
    refused("project.out-of-range", "project.clock_hz", of="i2c-eeprom", clock_hz=19_999_000)


def test_one_run_leaves_nothing_for_the_next():
    p = eeprom()
    first, second = (Simulator().run(p).report() for _ in range(2))
    assert first == second


# ---- records, and values that change

def test_an_old_record_is_not_taken_for_a_changed_project(tmp_path):
    esc("new", "i2c-eeprom", tmp_path / "p")
    record = tmp_path / "record.json"
    record.write_text(esc("check", tmp_path / "p", "--json").stdout, encoding="utf-8")
    assert esc("check", tmp_path / "p", "--against", record).returncode == 0
    for change, back in (("address=0x52", "address=0x51"), ("clock_hz=24000000", "clock_hz=25000000"), ("sda=4", "sda=3")):
        assert esc("set", tmp_path / "p", change).returncode == 0
        r = esc("check", tmp_path / "p", "--against", record)
        assert r.returncode == 3 and "timing.stale" in r.stderr and "build.image_sha256" in r.stderr
        esc("set", tmp_path / "p", back)
        assert esc("check", tmp_path / "p", "--against", record).returncode == 0
    (tmp_path / "p" / "contents.bin").write_bytes(HELD + b"!")
    assert "timing.stale" in esc("check", tmp_path / "p", "--against", record).stderr
    (tmp_path / "p" / "contents.bin").write_bytes(HELD)
    old = json.loads(record.read_text(encoding="utf-8"))
    for group, name in (("target", "isa"), ("target", "design"), ("target", "isa_sha256"), ("tools", "digest")):
        record.write_text(json.dumps({**old, group: {**old[group], name: "4.0-other"}}), encoding="utf-8")
        r = esc("check", tmp_path / "p", "--against", record)
        assert r.returncode == 3 and f"{group}.{name}" in r.stderr


def test_a_check_is_not_used_after_the_project_s_files_changed():
    p = eeprom()
    checked = p.check()
    p.data = b"\1" * 256
    with pytest.raises(Problem, match="another project"):
        Simulator().run(p, checked)


@pytest.mark.parametrize("value, code", [("address=0x78", "project.out-of-range"), ("scl=4", "project.pin-conflict"),
                                         ("colour=1", "project.unknown-field"), ("address=fast", "project.type"),
                                         ("address", "project.type"), ("clock_hz=25000001", "project.clock")])
def test_a_refused_change_leaves_the_project_as_it_was(tmp_path, value, code):
    esc("new", "i2c-eeprom", tmp_path / "p")
    before = {f.name: f.read_bytes() for f in (tmp_path / "p").iterdir()}
    r = esc("set", tmp_path / "p", "sda=4", value)
    assert r.returncode == 2 and code in r.stderr
    assert {f.name: f.read_bytes() for f in (tmp_path / "p").iterdir()} == before


def test_the_command_and_the_library_say_the_same_of_the_eeprom(tmp_path):
    esc("new", "i2c-eeprom", tmp_path / "p")
    r = esc("simulate", tmp_path / "p", "--json")
    assert r.returncode == 0
    assert json.loads(r.stdout) == json.loads(json.dumps(Simulator().run(Project.open(tmp_path / "p")).report()))
