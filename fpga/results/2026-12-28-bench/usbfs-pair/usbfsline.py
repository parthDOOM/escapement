import gc
import json
import machine
import os
import random
import struct
from protocol import Host
import time
from usbfs_capture import Capture


def xfer(data):
    # The same mode-0 order as bringup.Link. MISO is read before the SCK rise.
    m = machine.mem32
    gpio_out, gpio_in = 0xd0000010, 0xd0000004
    keep = m[gpio_out] & ~0x0e
    m[gpio_out] = keep
    out = bytearray(len(data))
    for n, byte in enumerate(data):
        value = 0
        for i in range(7, -1, -1):
            v = keep | (((byte >> i) & 1) << 3)
            m[gpio_out] = v
            value = (value << 1) | ((m[gpio_in] >> 10) & 1)
            m[gpio_out] = v | 4
            m[gpio_out] = v
        out[n] = value
    m[gpio_out] = keep | 2
    return out

class Pair:
    # Two takeovers a report: one while the computer polls an empty mailbox, one by a stop right after the report is pushed.
    # The copy that lost the drive starts again and is watched for 25 ms (about 25 frames, two or three polls) until it is in step.
    def __init__(self, host, seed):
        random.seed(seed); self.h = host; self.n = {"stop": 0, "swap": 0, "starts": 0, "again": 0}
    def join(self, k):
        h = self.h
        for _ in range(12):
            if k in h.pair_state(0)["live"]: h.ctx_stop(1 << k); self.n["again"] += 1
            h.ctx_start(1 << k); time.sleep_ms(14); h.pair_watch(0); time.sleep_ms(25)
            st = h.pair_state(0)
            if k in st["live"] and not st["differ"]: self.n["starts"] += 1; return
            h.irq_clear(2)
        raise RuntimeError("context %d did not get into step: %r" % (k, st))
    def idle(self):
        h = self.h; st = h.pair_state(0); d = st["driver"]
        if len(st["live"]) != 2: raise RuntimeError("a context is gone: %r" % st)
        if random.randrange(2): h.pair_swap(0, 1024); self.n["swap"] += 1; h.ctx_stop(1 << d)
        else: h.pair_switch(0); self.n["stop"] += 1
        self.join(d)
    def pending(self, acked, last):
        h = self.h; d = h.pair_state(0)["driver"]; h.pair_switch(0); self.n["stop"] += 1
        for _ in range(200):
            if h.read_tape(0x0c, 1)[0] == acked: break
            time.sleep_ms(1)
        else: raise RuntimeError("report %d not acknowledged after a takeover" % acked)
        if not last: self.join(d)


def run(trace_buffer, report_words, seed=1):
    # The line's reports, two words each; the probe halts after this many are acknowledged.
    # (Runs 1-2 named this `words`, which the program and tape loads below rebind to their
    # last 16-word block: the tape's last block was pushed as reports.)
    # Run 13 on: one word per report (the first half of the 8-byte boot report; the probe
    # stores the zero second half), and each push logged as it happens (run 12 ran out of memory).
    limit = len(report_words)
    # Only plain or left-Shift keys: never GUI, Ctrl or Alt (runs 1-2 sent Win+W by mistake).
    if any((w & 0xFF) not in (0, 2) or (w >> 8) & 0xFF or (w >> 24) for w in report_words):
        raise ValueError("report words: modifier other than none or left Shift, or more than one key")
    pull = machine.Pin(9, machine.Pin.IN, pull=None)
    machine.freq(144_000_000)
    machine.Pin(1, machine.Pin.OUT, value=1)
    machine.Pin(2, machine.Pin.OUT, value=0)
    machine.Pin(3, machine.Pin.OUT, value=0)
    machine.Pin(10, machine.Pin.IN, pull=None)
    reset = machine.Pin(28, machine.Pin.OUT, value=0)
    clk = machine.PWM(machine.Pin(0))
    host = None
    cap = None
    try:
        clk.freq(48_000_000)
        clk.duty_u16(32768)
        if clk.freq() != 48_000_000:
            raise RuntimeError("target clock is not 48 MHz")
        time.sleep_ms(2)
        reset.value(1)
        time.sleep_ms(2)
        host = Host(xfer)
        before = host.status()
        if before["version"] < 11 or before["running"]:
            raise RuntimeError("unexpected starting status %r" % before)
        host.stop()
        with open("/remote/hid-line-words.bin", "rb") as src:
            for page in range(2):
                host.imem_page(page)
                for addr in range(0, 256, 16):
                    words = struct.unpack("<16I", src.read(64))
                    host.write_imem(addr, words)
                    if tuple(host.read_imem(addr, len(words))) != words:
                        raise RuntimeError("program readback differs at page %d, 0x%02x" % (page, addr))
                gc.collect()
        host.imem_page(0)
        with open("/remote/hid-line-tape.bin", "rb") as src:
            for addr in range(0, 256, 16):
                words = struct.unpack("<16I", src.read(64))
                host.write_tape(addr, words)
                if tuple(host.read_tape(addr, len(words))) != words:
                    raise RuntimeError("tape readback differs at 0x%02x" % addr)
        host.write_tape(0x50, (limit,))
        if tuple(host.read_tape(0x50, 1)) != (limit,):
            raise RuntimeError("report limit readback differs")
        with open("/remote/hid-line-cfg.json") as src:
            host.write_cfg(*json.load(src))
        host.clear_err()
        gc.collect()
        cap = Capture(trace_buffer)
        host.start()
        time.sleep_ms(2)
        pull.init(machine.Pin.OUT, pull=None, value=1)
        print("ATTACHED")
        for _ in range(100):
            if host.read_tape(8, 1)[0] == 1:
                break
            time.sleep_ms(20)
        else:
            raise RuntimeError("host did not set configuration 1")
        cap.start(24_000_000)
        cap.save("refined-configured-24")
        for _ in range(100):
            led_done = host.read_tape(5, 1)[0] == 1
            setup_key = host.read_tape(0x0f, 1)[0]
            status_pid = host.read_tape(0x20, 1)[0]
            if led_done or (setup_key == 0x22000681 and status_pid == 0x4b):
                break
            time.sleep_ms(20)
        else:
            print("DIAG " + json.dumps({
                "status": host.status(), "tripwires": host.tripwires(),
                "line": host.read_dbg(0, 21), "tape": host.read_tape(0, 0x24),
            }))
            raise RuntimeError("host did not finish retrieving the HID descriptor or setting LEDs")
        cap.start(24_000_000)
        cap.save("refined-control-ready-24")
        print("CONTROL READY", int(led_done), hex(setup_key), hex(status_pid))
        print("READY_FOR_REPORT")
        for _ in range(160):
            try:
                os.stat("/remote/report-go")
            except OSError:
                time.sleep_ms(100)
            else:
                break
        else:
            raise RuntimeError("key capture window did not acquire focus")
        if host.read_tape(8, 1)[0] != 1:
            raise RuntimeError("Windows did not set configuration 1")
        cap.start(24_000_000)
        # Run 2 on: per push, [ms since the first push, (run 3 on) the word, polls waited, rx_full after, host_err
        # after, reports acknowledged after] -- run 1 lost words without a timeout or host error.
        t0 = time.ticks_ms()
        pair = Pair(host, seed)
        # Run 7 on: one mailbox word per report (the probe stores the zero second half itself).
        for k in range(limit):
            word = report_words[k]
            if True:
                try:
                    os.stat("/remote/report-stop")
                except OSError:
                    pass
                else:
                    print("STOPPED by the window before report %d" % k)
                    # all keys up before the pull-up drops, so nothing stays held in Windows
                    acked = host.read_tape(0x0c, 1)[0]
                    host.write_tape(0x50, (acked + 1,))
                    for w in (0,):
                        for _ in range(100):
                            if not host.status()["rx_full"] & 1:
                                host.mbx_push(0, w)
                                break
                            time.sleep_ms(4)
                    limit = acked + 1
                    break
            if seed == 99 and k == 10: print("CONTROL: both copies stopped"); host.ctx_stop(3)      # run 99: no copy is left
            dead = seed == 99 and k >= 10
            if not dead: pair.idle()
            for waited in range(100):
                if not host.status()["rx_full"] & 1:
                    host.mbx_push(0, word)
                    s = host.status()
                    print("PUSH %d %d %d %d %d %d" % (time.ticks_diff(time.ticks_ms(), t0), word, waited,
                                                       s["rx_full"] & 1, int(s["host_err"]), host.read_tape(0x0c, 1)[0]))
                    if not dead: pair.pending(k + 1, k + 1 == limit)
                    break
                time.sleep_ms(4)
            else:
                print("DIAG " + json.dumps({
                    "status": host.status(), "tripwires": host.tripwires(),
                    "ctx": host.read_dbg(0, 0), "line": host.read_dbg(0, 21),
                    "tape": host.read_tape(0, 0x24),
                }))
                raise RuntimeError("report mailbox stayed full")
        print("TAKEOVERS " + json.dumps(pair.n))
        gc.collect()
        cap.save("refined-report-trigger-24")
        cap.start(24_000_000)
        cap.save("refined-report-active-24")
        cap.start(48_000_000)
        cap.save("refined-report-active-48")
        cap.close()
        cap = None
        gc.collect()
        for _ in range(500):
            if host.read_tape(0x0c, 1)[0] == limit:
                break
            time.sleep_ms(10)
        time.sleep_ms(100)
        status = host.status()
        result = {
            "limit": limit,
            "status": status,
            "tripwires": host.tripwires(),
            "transaction": host.read_dbg(0, 21),
            "tape": host.read_tape(0, 0x24),
        }
        print("RESULT " + json.dumps(result))
    finally:
        pull.init(machine.Pin.IN, pull=None)
        if cap is not None:
            cap.close()
        try:
            if host is not None:
                host.stop()
        finally:
            reset.value(0)
            clk.deinit()
            machine.Pin(0, machine.Pin.OUT, value=0)
