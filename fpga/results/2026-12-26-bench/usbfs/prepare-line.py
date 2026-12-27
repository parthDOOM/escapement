"""Full-speed keyboard probe that types a line (bench item E, 22 December 2026).

The 20 December probe (hid-report-nak-resume.asm, six bench passes) halts after exactly two
acknowledged endpoint-1 reports: one X press and its release. This variant changes only that
stop: the count is compared with tape word REPORT_LIMIT (0x50, unused by the probe; image
default 2), which the bench harness sets to the number of reports in the line. Everything else
is the 20 December source byte for byte.

Gates before the bench, as on 20 December:
  1. the 96 model cases of prepare-nak-resume.py, unchanged, on the new image (limit 2);
  2. line cases: the host model enumerates the keyboard, then polls endpoint 1 while the
     reports of a whole line arrive through the mailbox; the reports it receives must type the
     line exactly, with alternating DATA0/DATA1, the device must halt with REPORTS_ACKED equal
     to the limit, and a lost ACK mid-line must give the same report again, not the next;
  3. escert CHECKED.

    PYTHONPATH=<repo>/sw python prepare-line.py        (writes hid-line.asm, hid-line.json)
"""
import importlib.util
import inspect
import itertools
import json
import struct
import sys
from pathlib import Path

from escasm import assemble
from escert import certify
from escmodels import usb

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "usb-fs-physical-bench-2026-12-20"
spec = importlib.util.spec_from_file_location("nak_resume", OLD / "prepare-nak-resume.py")
res = importlib.util.module_from_spec(spec)
spec.loader.exec_module(res)
nak = res.nak
ep = nak.probe.ep

LIMIT = 0x50
LINES = ["escapement fs hid 123456\n", "the quick brown fox jumps over the lazy dog 0123456789.\n"]


def source():
    src = res.source()
    assert src.encode() == (HERE / "hid-report-nak-resume.asm").read_bytes(), "base differs from the bench image"
    stop = "    CMPI  r1, 2\n    JZ    report_done\n"
    assert src.count(stop) == 1
    src = src.replace(stop, "    LDT   r0, r3, REPORT_LIMIT\n    CMP   r1, r0\n    JZ    report_done\n")
    equ = ".equ REPORT_DATA, 0x0d\n"
    assert src.count(equ) == 1
    src = src.replace(equ, equ + f".equ REPORT_LIMIT, 0x{LIMIT:02x}\n.tape REPORT_LIMIT, 2\n")
    # One mailbox word per report (bench runs 1-6 of 22 December): a boot report with one key has
    # a zero second word, and the probe's second POP waited for it. The RX mailbox is two words
    # deep and the Pico's pushes are milliseconds apart, so in run 6 the context sat in that POP
    # for ~21 ms, missed Windows' polls, and Windows halted the endpoint. RXREADY guarantees the
    # one word POP takes; the second half of the report is stored as zero (r3 is 0 on every path
    # into report_take).
    take = "    POP   r1\n    STT   r1, r3, REPORT_DATA\n    POP   r1\n    STT   r1, r3, REPORT_DATA + 1\n"
    assert src.count(take) == 1
    src = src.replace(take, "    POP   r1\n    STT   r1, r3, REPORT_DATA\n    STT   r3, r3, REPORT_DATA + 1\n")
    return src


# ep.simulate with a run budget that grows with the line (the original stops at 40,000 cycles).
_sim = inspect.getsource(ep.simulate).replace("def simulate(image, phase, gap, addr, report_test=None, send_led=True):",
                                              "def simulate_long(image, phase, gap, addr, report_test=None, send_led=True, budget=40_000):")
assert "m.run(40_000, stop_when_idle=False)" in _sim
_sim = _sim.replace("m.run(40_000, stop_when_idle=False)", "m.run(budget, stop_when_idle=False)")
exec(compile(_sim, "simulate_long", "exec"), ep.__dict__)
simulate_long = ep.__dict__["simulate_long"]


def line_case(h, m, out, addr, reports, lost_at, slow=False):
    got = []
    for _ in range(3):
        r = yield from usb.in_txn(h, addr, 1)
        got.append(r.packet.name if r else None)
        yield ("idle", 200)
    if got != ["NAK"] * 3:
        out["nak_failed"] = (got, h.log[-8:])
        return
    out["nak"] = True
    toggle, received = "DATA0", []
    for k, rep in enumerate(reports):
        assert not any(rep[4:])
        if slow and k:                    # the pusher falls behind: the host polls an empty mailbox
            for _ in range(2):
                r = yield from usb.in_txn(h, addr, 1)
                if r is None or r.packet.name != "NAK":
                    out["report_failed"] = (k, "expected NAK while the mailbox is empty",
                                            r.packet.name if r else None, h.log[-5:])
                    return
                yield ("idle", 200)
        m.host_rx_push(0, int.from_bytes(rep[0:4], "little"))
        yield ("idle", 5)
        if k == 0:
            yield from usb.send(h, usb.token("SOF", 3, 0), "SOF")
            yield ("idle", 350)
        lose, tries = k == lost_at, 0
        while True:
            tries += 1
            if tries > 40:
                out["report_failed"] = (k, "too many polls", h.log[-6:])
                return
            r = yield from usb.in_txn(h, addr, 1, ack=not lose)
            if r is None:
                out["report_failed"] = (k, None, h.log[-6:])
                return
            if r.packet.name == "NAK":
                yield ("idle", 200)
                continue
            if r.packet.name != toggle or r.packet.body[:-2] != rep:
                out["report_failed"] = (k, toggle, rep.hex(), r.packet.name, r.packet.body.hex(), h.log[-5:])
                return
            if lose:                      # the device must send this report again, same toggle
                lose = False
                out["resent"] = k
                yield ("idle", 850)
                continue
            break
        received.append(rep)
        toggle = "DATA1" if toggle == "DATA0" else "DATA0"
        yield ("idle", 100)
    yield ("idle", 400)
    out["typed"] = usb.keyboard_text(received)
    out["reports"] = True


def main():
    src = source()
    im = assemble(src)
    assert im.tape[LIMIT] == 2
    # 1. the 20 December cases, unchanged
    params = itertools.product((1, 28), range(4), (2, 4.25, 12), (False, True), (False, True))
    for n, (addr, phase, gap, lost, led) in enumerate(params, 1):
        host, machine, out = ep.simulate(
            im, phase, gap, addr, lambda h, m, out, addr: res.late_string(h, m, out, addr, lost), send_led=led)
        if not out.get("nak") or not out.get("reports") or host.errors or machine.ff.valid or machine.tape[0x0c] != 2:
            print("FAIL (regression)", addr, phase, gap, lost, led, out, host.errors, machine.ctx[0].pc)
            return 1
    print(f"PASS: the 20 December model cases, {n} of {n}, on the new image (limit 2)", flush=True)
    # 2. whole lines through the mailbox
    cases = 0
    for line in LINES:
        reports = usb.keyboard_reports(line)
        for addr, phase, gap, lost_at, led, slow in itertools.product((1, 28), (0, 3), (2, 12), (None, 7), (True, False),
                                                                      (False, True)):
            img = assemble(src)
            img.tape[LIMIT] = len(reports)
            budget = 40_000 + (12_000 if slow else 4_000) * len(reports)
            host, machine, out = simulate_long(
                img, phase, gap, addr, lambda h, m, out, addr: line_case(h, m, out, addr, reports, lost_at, slow),
                send_led=led, budget=budget)
            ok = (out.get("reports") and out.get("typed") == line and not host.errors and not machine.ff.valid
                  and machine.tape[0x0c] == len(reports) and (lost_at is None or out.get("resent") == lost_at))
            if not ok:
                print("FAIL (line)", repr(line), addr, phase, gap, lost_at, led, slow, {k: v for k, v in out.items() if k != "typed"},
                      repr(out.get("typed")), host.errors, machine.ctx[0].pc, machine.tape[0x0c])
                return 1
            cases += 1
        print(f"PASS: {repr(line)}: {len(reports)} reports typed exactly, {cases} line cases so far", flush=True)
    certs = certify(im)
    print(*(str(c) for c in certs), sep="\n")
    if not certs or not all(c.status == "CHECKED" for c in certs):
        return 1
    data = dict(words=im.words, tape=list(im.tape),
                cfg=[im.ctx_enable_mask, im.entry_pcs_packed, im.pin_owned_mask,
                     im.pin_owner_packed, im.pin_od_mask, im.ctx_bank_mask,
                     im.ctx_pair_mask, im.ctx_page_packed, im.ctx_span_mask])
    assert not any(im.words[512:]), "the bench loads two pages"
    (HERE / "hid-line.asm").write_text(src, encoding="utf-8", newline="\n")
    (HERE / "hid-line.json").write_text(json.dumps(data) + "\n", encoding="utf-8", newline="\n")
    (HERE / "stage" / "hid-line-words.bin").write_bytes(struct.pack("<512I", *im.words[:512]))
    (HERE / "stage" / "hid-line-tape.bin").write_bytes(struct.pack("<256I", *im.tape))
    (HERE / "stage" / "hid-line-cfg.json").write_text(json.dumps(data["cfg"]), encoding="utf-8", newline="\n")
    print("wrote hid-line.asm, hid-line.json and the stage images")
    return 0


if __name__ == "__main__":
    sys.exit(main())
