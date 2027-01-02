"""sw/chost, the C host, beside the Python host: the same bytes out, the same reading of what comes back, and a load on the
simulated chip. It is compiled here with the machine's own compiler and called through ctypes. A microcontroller is not involved."""
import ctypes as C
import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from escapement import Project
from escapement.cheader import header, parts
from eschost import protocol as P
from pico_mock import Chip, MockBoard

REPO = Path(__file__).resolve().parents[2]
CC = next((c for c in (os.environ.get("CC"), "cc", "gcc", "clang") if c and shutil.which(c)), None)
pytestmark = pytest.mark.skipif(CC is None, reason="no C compiler")
OK, TRANSPORT, ARGUMENT, IMAGE, CLOCK, VERSION, READBACK, REFUSED, FULL, EMPTY = range(10)
EXCHANGE = C.CFUNCTYPE(C.c_int, C.c_void_p, C.POINTER(C.c_uint8), C.c_size_t)


class Status(C.Structure):
    _fields_ = [(n, C.c_uint8) for n in ("running", "irq", "fault", "host_error", "version")] + [("context", C.c_uint8 * 4)] + [
        (n, C.c_uint8) for n in ("rx_full", "tx_empty", "irq_pending")]


class Fault(C.Structure):
    _fields_ = [(n, C.c_uint8) for n in ("valid", "cause", "subcode", "context")] + [("address", C.c_uint16), ("tick", C.c_uint32)]


class Image(C.Structure):
    _fields_ = [("words", C.POINTER(C.c_uint32)), ("count", C.c_uint16 * 4), ("tape", C.POINTER(C.c_uint32)), ("tape_first", C.c_uint16), ("tape_count", C.c_uint16),
                ("config", C.c_uint8 * 15), ("clock_hz", C.c_uint32), ("crc", C.c_uint32), ("sha256", C.c_char_p)]


PROJECTS = {"my_uart": Project.new("uart-send"), "my_memory": Project.new("i2c-eeprom")}


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    """The library and two headers that `esc header` wrote, as strict C99."""
    d = tmp_path_factory.mktemp("chost")
    for name, p in PROJECTS.items():
        (d / f"{name}.h").write_text(header(p, name), encoding="ascii")
    (d / "images.c").write_text("".join(f'#include "{n}.h"\n' for n in PROJECTS) + "".join(
        f"const esc_image *get_{n}(void);\nconst esc_image *get_{n}(void) {{ return &{n}; }}\n" for n in PROJECTS))
    subprocess.run([CC, "-std=c99", "-pedantic", "-Wall", "-Wextra", "-Wconversion", "-Wno-sign-conversion", "-Werror", "-O2", "-shared", "-fPIC", "-I", REPO / "sw/chost",
                    "-I", d, "-o", d / "host.so", REPO / "sw/chost/escapement.c", d / "images.c"], check=True)
    so = C.CDLL(str(d / "host.so"))
    for n in PROJECTS:
        getattr(so, f"get_{n}").restype = C.POINTER(Image)
    so.esc_says.restype = C.c_char_p
    return so


class CHost:
    """The C host over a Python function that exchanges a frame. `frames` has all that it sent."""

    def __init__(self, lib, xfer, size=1027):
        self.lib, self.frames, self.ref = lib, [], C.create_string_buffer(64)

        def exchange(_, buf, n):
            out = bytes(buf[:n])
            self.frames.append(out)
            back = xfer(out)
            if back is None:
                return 1
            C.memmove(buf, bytes(back), n)
            return 0
        self.cb, self.buf = EXCHANGE(exchange), (C.c_uint8 * size)()
        assert lib.esc_open(self.ref, self.cb, None, self.buf, C.c_size_t(size)) == OK

    def __getattr__(self, name):
        f = getattr(self.lib, f"esc_{name}")
        return lambda *a: f(self.ref, *a)

    def take(self):
        out, self.frames = self.frames, []
        return out


def words(v):
    return (C.c_uint32 * max(1, len(v)))(*v)


def quiet(frame):
    return bytes([0x0C]) + bytes(len(frame) - 1)


# ---- the same bytes as the Python host

def test_every_command_has_the_python_host_s_bytes(lib):
    rng, h = random.Random(1), CHost(lib, quiet)
    for _ in range(300):
        k, sel, mask, page = rng.randrange(4), rng.randrange(32), rng.randrange(16), rng.randrange(4)
        n, w = rng.randrange(1, 257), rng.getrandbits(32)
        at, v, got = rng.randrange(257 - n), [rng.getrandbits(32) for _ in range(n)], (C.c_uint32 * 256)()
        one, st = C.c_uint32(), Status()
        for call, plans in (
                (lambda: h.read_status(C.byref(st)), [P.plan_status()]), (h.start, [P.plan_start()]), (h.stop, [P.plan_stop()]), (h.clear_error, [P.plan_clear_err()]),
                (lambda: h.clear_irq(mask), [P.plan_irq_clear(mask)]), (lambda: h.read_debug(k, sel, C.byref(one)), [P.plan_read_dbg(k, sel)]),
                (lambda: h.push(k, C.c_uint32(w)), [P.plan_status(), P.plan_mbx_push(k, w)]), (lambda: h.pop(k, C.byref(one)), [P.plan_mbx_pop(k)]),
                (lambda: h.write_program(page, at, words(v), C.c_size_t(n)), [P.plan_imem_page(page), P.plan_write_imem(at, v)]),
                (lambda: h.read_program(page, at, got, C.c_size_t(n)), [P.plan_imem_page(page), P.plan_read_imem(at, n)]),
                (lambda: h.write_tape(at, words(v), C.c_size_t(n)), [P.plan_write_tape(at, v)]), (lambda: h.read_tape(at, got, C.c_size_t(n)), [P.plan_read_tape(at, n), P.plan_status()])):
            r = call()
            assert r in (OK, EMPTY) and h.take() == [f for f, _ in plans]


def test_every_answer_is_read_as_the_python_host_reads_it(lib):
    """Random bytes, all ones and all zeros: what a loose wire or a chip without power gives."""
    rng = random.Random(2)
    for i in range(400):
        answer = (lambda n: b"\xff" * n) if i == 0 else bytes if i == 1 else lambda n: bytes(rng.getrandbits(8) for _ in range(n))
        last = []
        h = CHost(lib, lambda f: last.append(answer(len(f))) or last[-1])
        st, one = Status(), C.c_uint32(0xDEADBEEF)
        h.read_status(C.byref(st))
        want = P.plan_status()[1](last[-1])
        assert (st.running, st.irq, st.fault, st.host_error, st.version, st.rx_full, st.tx_empty, st.irq_pending) == (
            want["running"], want["irq"], want["fault"], want["host_err"], want["version"], want["rx_full"], want["tx_empty"], want["irq_pending"])
        assert sum(s << 2 * k for k, s in enumerate(st.context)) == want["ctx_state"]
        r, want = h.pop(1, C.byref(one)), P.plan_mbx_pop(1)[1](last[-1])
        assert (r, one.value) == ((EMPTY, 0xDEADBEEF) if want is None else (OK, want))
        h.read_debug(2, 9, C.byref(one))
        assert one.value == P.plan_read_dbg(2, 9)[1](last[-1])
        got = (C.c_uint32 * 5)()
        h.read_program(0, 7, got, C.c_size_t(5))
        assert list(got) == P.plan_read_imem(7, 5)[1](last[-1])


# ---- a load

class Memory:
    """A chip that keeps what it is sent. `wrong` turns a bit over on the way back: (command, word)."""

    def __init__(self, version=12, wrong=None):
        self.version, self.wrong, self.page, self.error = version, wrong, 0, 0
        self.imem, self.tape, self.cfg = [0xFFFFFFFF] * 1024, [0xFFFFFFFF] * 256, None

    def __call__(self, f):
        out = bytearray(len(f))
        out[0] = self.version | self.error << 4
        if f[0] == P.IMEM_PAGE:
            self.page = f[1]
        elif f[0] in (P.WRITE_IMEM, P.WRITE_TAPE):
            for i in range((len(f) - 2) // 4):
                (self.imem if f[0] == P.WRITE_IMEM else self.tape)[(256 * self.page if f[0] == P.WRITE_IMEM else 0) + f[1] + i] = P._r32(f, 2 + 4 * i)
        elif f[0] in (P.READ_IMEM, P.READ_TAPE):
            for i in range((len(f) - 3) // 4):
                v = (self.imem if f[0] == P.READ_IMEM else self.tape)[(256 * self.page if f[0] == P.READ_IMEM else 0) + f[1] + i]
                out[3 + 4 * i:7 + 4 * i] = P._w32(v ^ (self.wrong == (f[0], f[1] + i)))
        elif f[0] == P.WRITE_CFG:
            self.cfg = f[1:]
        return bytes(out)


def image_of(lib, name):
    return getattr(lib, f"get_{name}")()


@pytest.mark.parametrize("name", list(PROJECTS))
@pytest.mark.parametrize("size", [16, 19, 67, 300, 1027])
def test_a_load_leaves_what_the_python_host_leaves(lib, name, size):
    mine, theirs = Memory(), Memory()
    h = CHost(lib, mine, size)
    assert h.load(image_of(lib, name), PROJECTS[name].clock_hz) == OK
    P.Host(theirs).load(PROJECTS[name].check().image)
    assert (mine.imem, mine.tape, mine.cfg) == (theirs.imem, theirs.tape, theirs.cfg)
    assert max(map(len, h.frames)) <= size and h.frames[0][0] == P.STATUS and P.START not in [f[0] for f in h.frames]


def test_with_the_largest_buffer_the_frames_are_the_python_host_s(lib):
    for name, p in PROJECTS.items():
        h, sent = CHost(lib, Memory()), []
        m = Memory()
        P.Host(lambda f: sent.append(bytes(f)) or m(f)).load(p.check().image)
        assert h.load(image_of(lib, name), p.clock_hz) == OK
        own = (P.STATUS, P.CLEAR_ERR, P.IMEM_PAGE)              # the C host asks first and last, and sets the page more often
        assert [f for f in h.frames if f[0] not in own] == [f for f in sent if f[0] not in own]


def test_nothing_is_sent_for_another_clock_or_a_changed_image(lib):
    h, m = CHost(lib, quiet), image_of(lib, "my_uart").contents
    assert h.load(C.byref(m), 50_000_000) == CLOCK
    v, count, first, tape, config = parts(PROJECTS["my_uart"].check().image, 25_000_000)
    for i in (0, 7, 18):
        w = list(v)
        w[i] ^= 1 << i
        bad = Image(words(w), (C.c_uint16 * 4)(*count), None, first, 0, (C.c_uint8 * 15)(*config), m.clock_hz, m.crc, b"")
        assert h.load(C.byref(bad), 25_000_000) == IMAGE
    moved = Image(words(v), (C.c_uint16 * 4)(*count), None, first, 0, (C.c_uint8 * 15)(*config[:5], 2, *config[6:]), m.clock_hz, m.crc, b"")
    other = Image(words(v), (C.c_uint16 * 4)(*count), None, first, 0, (C.c_uint8 * 15)(*config), 50_000_000, m.crc, b"")
    assert h.load(C.byref(moved), 25_000_000) == IMAGE and h.load(C.byref(other), 50_000_000) == IMAGE and h.load(None, 1) == IMAGE
    assert h.frames == []


@pytest.mark.parametrize("version", [0, 11, 15])
def test_another_version_is_left_as_it_is(lib, version):
    h = CHost(lib, Memory(version=version))
    assert h.load(image_of(lib, "my_uart"), 25_000_000) == VERSION and [f[0] for f in h.frames] == [P.STATUS]


@pytest.mark.parametrize("wrong", [(P.READ_IMEM, 0), (P.READ_IMEM, 187), (P.READ_TAPE, 255)])
def test_a_wrong_word_ends_the_load_before_the_settings(lib, wrong):
    h = CHost(lib, Memory(wrong=wrong), 67)
    assert h.load(image_of(lib, "my_memory"), 25_000_000) == READBACK
    assert not {P.WRITE_CFG, P.START} & {f[0] for f in h.frames}


def test_a_failed_exchange_ends_it_wherever_it_is(lib):
    whole = CHost(lib, Memory(), 67)
    assert whole.load(image_of(lib, "my_memory"), 25_000_000) == OK
    for n in range(len(whole.frames)):
        m = Memory()
        h = CHost(lib, lambda f, m=m, n=n: m(f) if len(h.frames) <= n else None, 67)
        assert h.load(image_of(lib, "my_memory"), 25_000_000) == TRANSPORT and len(h.frames) == n + 1


def test_a_chip_that_refused_something_is_reported(lib):
    m = Memory()
    m.error = 1
    h = CHost(lib, m)
    assert h.load(image_of(lib, "my_uart"), 25_000_000) == REFUSED
    assert h.read_tape(0, (C.c_uint32 * 4)(), C.c_size_t(4)) == REFUSED


def test_arguments_that_cannot_be_send_nothing(lib):
    h, one = CHost(lib, quiet), C.c_uint32()
    for r in (h.push(4, 0), h.pop(4, C.byref(one)), h.read_debug(0, 32, C.byref(one)), h.clear_irq(16), h.write_tape(200, words([0] * 57), C.c_size_t(57)),
              h.read_tape(0, None, C.c_size_t(1)), h.write_tape(1, words([0]), C.c_size_t(-1)), h.read_tape(1, (C.c_uint32 * 1)(), C.c_size_t(-1))):      # (1 more than the last two is 0)
        assert r == ARGUMENT
    assert h.frames == [] and lib.esc_open(h.ref, h.cb, None, h.buf, C.c_size_t(15)) == ARGUMENT
    assert all(lib.esc_says(r) for r in range(10)) and lib.esc_says(99) == b"unknown"


# ---- on the simulated chip, pin by pin

def test_it_runs_the_uart_on_the_simulated_chip(lib):
    """Load, start, two full mailbox words and a third that has to wait, the receiver's bytes, and no fault."""
    import bringup
    chip = Chip()
    io = MockBoard(chip, op_ns=400).io(bringup)
    io.select()
    h = CHost(lib, bringup.Link(io).xfer, 67)
    assert h.load(image_of(lib, "my_uart"), 25_000_000) == OK
    rx = chip.attach_uart(0, 115200)
    assert h.start() == OK
    sent, full = [], 0
    for b in b"\x00\xffHost":
        while (r := h.push(0, b)) == FULL:
            full += 1
        assert r == OK
        sent.append(b)
    io.sleep_us(300)
    f, st = Fault(), Status()
    assert h.read_fault(C.byref(f)) == OK and h.read_status(C.byref(st)) == OK
    assert rx.bytes == sent and not rx.errors() and not chip.timing_violations
    assert (f.valid, st.running, st.host_error, st.context[0]) == (0, 1, 0, 1) and isinstance(full, int)
    assert h.stop() == OK and h.read_status(C.byref(st)) == OK and not st.running
