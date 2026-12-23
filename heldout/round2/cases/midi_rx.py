"""Held-out round 2, pool 11: MIDI receiver (31,250 baud, running status). The cases the program
is judged by (heldout/round2/README.md). Each drives the program's pin with the MIDI OUT model
(sw/escmodels/midi_source.py) and checks every word the program gives the host against what the
MIDI 1.0 message rules make of the bytes sent, worked out here by `expect`, written from the
rules and not from the program.

The program's parameters are the sheet's: CTX, CLK_KHZ, PIN_IN, TAPE.
"""

from escmodels import Board, HostScript
from escmodels.midi_source import MidiSource

PROGRAM = "midi_rx.asm"
TAPE = 0xFE


def data_len(status):
    """How many data bytes a status takes (None for SysEx's open count)."""
    if status < 0xF0:
        return 1 if 0xC0 <= status < 0xE0 else 2
    return {0xF0: None, 0xF1: 1, 0xF2: 2, 0xF3: 1}.get(status, 0)


def expect(script):
    """The host words, and the stray data bytes, the rules make of the script's bytes."""
    out, stray = [], 0
    running, msg, sysex = None, None, False
    for item in script:
        if item[0] != "bytes":
            continue
        _, data, *rest = item
        bad = set((rest[0] if rest else {}).get("bad", ()))
        for i, b in enumerate(data):
            if i in bad:                        # (after the round, 23 December 2026: which byte
                out.append(0x02000000 | b)      # comes next is unknown, so its message and the
                running, msg, sysex = None, None, False     # running status go with it)
                continue
            if b >= 0xF8:                       # Real-Time: as it comes, nothing else changes
                out.append(b << 16)
                continue
            if b & 0x80:                        # a status
                sysex = False
                if b < 0xF0:
                    running = b
                else:
                    running = None
                n = data_len(b)
                if b == 0xF0:
                    out.append(b << 16)
                    sysex, msg = True, None
                elif n == 0:
                    out.append(b << 16)
                    msg = None
                else:
                    msg = [b]
                continue
            if sysex:
                out.append(0x01000000 | b)
                continue
            if msg is None:
                if running is None:
                    stray += 1
                    continue
                msg = [running]
            msg.append(b)
            if len(msg) == 1 + data_len(msg[0]):
                out.append(msg[0] << 16 | msg[1] << 8 | (msg[2] if len(msg) > 2 else 0))
                msg = None
    return out, stray


def _case(clk_khz, script, pin=0, ctx=0, poll=2000):
    words, stray = expect(script)

    def factory():
        src = MidiSource(pin, 1e6 / clk_khz, script)
        h = HostScript([], drain=[ctx], poll=poll)

        def check(board, hh):
            errs = []
            got = hh.received[ctx]
            if got != words:
                errs.append(f"words {[hex(w) for w in got]}, want {[hex(w) for w in words]}")
            if hh.machine is not None and hh.machine.tape[TAPE] != stray:
                errs.append(f"{hh.machine.tape[TAPE]} stray data bytes counted, want {stray}")
            return errs + board.errors()
        return Board(src, h), h, check
    return factory


def ticks(clk_khz, script):
    us = 100.0
    for item in script:
        if item[0] == "idle":
            us += item[1]
        else:
            o = item[2] if len(item) > 2 else {}
            us += len(item[1]) * (320.0 * 31250 / o.get("baud", 31250.0) + o.get("gap", 0.0))
    return int((us + 1000) * clk_khz / 1000)


# Notes on and off with running status (a note on of velocity 0 is a note off), a program
# change and channel pressure (one data byte), pitch bend, a clock and an active sensing byte
# inside messages, a control change, all back to back
PLAY = [0x90, 0x3C, 0x64, 0x40, 0x64, 0xF8, 0x43, 0x64, 0x3C, 0x00, 0x40, 0xF8, 0x00, 0x43, 0x00,
        0xC5, 0x10, 0x11, 0xD5, 0x7F, 0xE0, 0x00, 0x40, 0xFE, 0xB0, 0x07, 0x64, 0x0A, 0x40]
# SysEx (a Real-Time byte inside it), System Common messages that end running status (a data
# byte after one is a stray), a song position and select, tune request, a SysEx ended by a
# status, a stray at the start
COMMON = [0x22, 0xF0, 0x7E, 0x7F, 0xF8, 0x09, 0x01, 0xF7, 0x55, 0x90, 0x3C, 0x64, 0xF2, 0x10, 0x20,
          0x3C, 0xF3, 0x05, 0xF6, 0xF1, 0x31, 0xF0, 0x01, 0x02, 0x80, 0x3C, 0x40, 0x3D, 0x41]

CASES = {
    # the defaults (25 MHz): playing, back to back
    "midi_rx_play": ({}, ticks(25000, [("bytes", PLAY)]), _case(25000, [("bytes", PLAY)])),
    # System Common and SysEx, with gaps between bytes
    "midi_rx_common": ({}, ticks(25000, [("bytes", COMMON, {"gap": 45})]),
                       _case(25000, [("bytes", COMMON, {"gap": 45})])),
    # a sender 1% slow and one 1% fast (CA-033's limits), and a framing error that is skipped
    "midi_rx_rates": ({}, ticks(25000, [("bytes", PLAY, {"baud": 30937.5}), ("idle", 400),
                                        ("bytes", PLAY[:9], {"baud": 31562.5, "bad": {4}})]),
                      _case(25000, [("bytes", PLAY, {"baud": 30937.5}), ("idle", 400),
                                    ("bytes", PLAY[:9], {"baud": 31562.5, "bad": {4}})])),
    # 8 MHz, the slowest clock the program takes, back to back at 1% fast
    "midi_rx_8mhz": ({"CLK_KHZ": 8000}, ticks(8000, [("bytes", PLAY, {"baud": 31562.5})]),
                     _case(8000, [("bytes", PLAY, {"baud": 31562.5})], poll=500)),
    # 50 MHz on context 1, pin 6
    "midi_rx_50mhz_ctx1": ({"CLK_KHZ": 50000, "CTX": 1, "PIN_IN": 6},
                           ticks(50000, [("bytes", COMMON)]), _case(50000, [("bytes", COMMON)], pin=6, ctx=1)),
}


def _judges():
    """sigrok's uart and midi decoders read the first case's line: the fifteen messages the
    bytes make, in the decoder's own words (a note on of velocity 0 it calls a note off, as MIDI
    does), the Real-Time bytes inside messages among them: so the sender model, and the reading
    of running status `expect` makes, are judged by someone else's decoder."""
    from judges import Judge, eq
    want = ["Channel 1: note on (note = 60 'C4', velocity = 100)",
            "Channel 1: note on (note = 64 'E4', velocity = 100)",
            "System Realtime: timing clock",
            "Channel 1: note on (note = 67 'G4', velocity = 100)",
            "Channel 1: note off (note = 60 'C4', velocity = 0)",
            "System Realtime: timing clock",
            "Channel 1: note off (note = 64 'E4', velocity = 0)",
            "Channel 1: note off (note = 67 'G4', velocity = 0)",
            "Channel 6: program change to instrument 17 (assuming Drawbar Organ)",
            "Channel 6: program change to instrument 18 (assuming Percussive Organ)",
            "Channel 6: channel pressure / aftertouch 127",
            "Channel 1: pitch bend change 0x00 0x40 (8192)",
            "System Realtime: active sensing",
            "Channel 1: control change 'channel volume MSB (formerly main volume)' (param = 0x64)",
            "Channel 1: control change 'pan MSB' (param = 0x40)"]
    return [Judge("midi_rx_play", ["uart:rx=midi:baudrate=31250", "midi"], {"midi": 0}, eq(want), "midi",
                  ann="midi", note="sigrok midi on uart: the fifteen messages the bytes make")]


def __getattr__(name):
    if name == "JUDGES":
        return _judges()
    raise AttributeError(name)
