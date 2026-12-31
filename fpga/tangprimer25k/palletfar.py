# The far end of Pallet (firmware/pallet/pallet.md) and its motor on a second Pico, for palletbench.py: an implementation of its own, on
# its own crystal. The wire is GP2, with 1 kOhm to 3V3; the LED is as bright as the motor is fast.
#
#     import palletfar as f; f.play(1000000)      # beats, from the first command on
#
# It leaves out two things that the page asks of a far end: the seven pins, and silence after a damaged command, which here only counts.
#
# Three state machines keep the time: one reads a command, one answers 2.19 us after its end, one measures the time from each command to
# the next in steps of 10 ns. The processor has the rest of the beat. It works out from the speeds it sent what the regulator (law.asm) has
# to answer them with, and compares every drive and every number that comes. The load changes every 1,024 beats, so that neither ever rests.
import json, time
import machine, micropython, rp2
from array import array

SYS, PIN, LED = 200000000, 2, 25     # 16 cycles a bit
REF, KP, KI, TAU = 30000, 1, 6, 7    # law.asm and motor.asm
OUT = ("beats", "damaged", "wrong_drive", "wrong_number", "first_wrong", "shortest", "longest", "least_spare", "silent", "speed_low", "speed_high", "sum", "times")


@rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_RIGHT, autopush=True, push_thresh=32)
def _read():                         # 64 bits, each at the edge in its middle, then 4: the end. Not our own answer, which is on the same wire
    wrap_target()
    wait(1, pin, 0)
    wait(0, pin, 0)
    set(x, 1)
    label("word")
    set(y, 31)
    label("bit")
    jmp(pin, "high")                 # a quarter into the bit, 20 ns from the edges on either side, between two words too
    wait(1, pin, 0)
    jmp("take")
    label("high")
    wait(0, pin, 0)
    label("take")
    in_(pins, 1)[6]
    jmp(y_dec, "next")
    jmp(x_dec, "word")
    irq(4)
    wait(1, irq, 5)[31]
    wrap()
    label("next")
    jmp("bit")[1]


@rp2.asm_pio(set_init=rp2.PIO.IN_HIGH, out_shiftdir=rp2.PIO.SHIFT_RIGHT, autopull=True, pull_thresh=32)
def _send():                         # a word of 62, then the 64 bits; the first is a 1
    wrap_target()
    out(y, 32)
    wait(1, irq, 4)
    set(x, 31)[10]
    label("until")
    jmp(x_dec, "until")[12]
    out(null, 1)
    set(pins, 0)
    set(pindirs, 1)[7]
    set(pins, 1)[5]
    label("bit")
    out(x, 1)
    jmp(not_x, "zero")
    set(pins, 0)[7]
    set(pins, 1)[3]
    jmp("next")
    label("zero")
    set(pins, 1)[7]
    set(pins, 0)[4]
    label("next")
    jmp(y_dec, "bit")
    irq(5)[1]
    set(pindirs, 0)
    wrap()


@rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_RIGHT)
def _time():                         # from the start of a command: 13.6 us, then steps of two cycles until the next one starts
    wait(1, pin, 0)
    wait(0, pin, 0)
    wrap_target()
    set(y, 16)
    label("long")
    set(x, 9)
    label("short")
    jmp(x_dec, "short")[14]
    jmp(y_dec, "long")[7]
    mov(x, invert(null))
    label("high")
    jmp(pin, "still")
    jmp("low")
    label("still")
    jmp(x_dec, "high")
    label("low")
    mov(isr, invert(x))
    push(noblock)
    wrap()


def table():                         # CRC-16 with 0x1021, the lowest bit first
    t = array("I")
    for v in range(256):
        for _ in range(8): v = v >> 1 ^ (0x8408 if v & 1 else 0)
        t.append(v)
    return t


@micropython.viper
def _play(pio, pio1, beats: int, limit: int, patience: int, crc, load, s, led, keep):
    p = ptr32(pio)                   # FSTAT at 1; the FIFOs of the machines: to send at 4 + n, received at 8 + n
    h = ptr32(pio1)
    c = ptr32(crc)
    a = ptr32(load)
    o = ptr32(s)
    w = ptr32(led)
    j = ptr32(keep)                  # the damaged frames: when, and their 64 bits
    ref = int(REF)
    total = 0
    v = 0
    s0 = 0                           # the speeds of the last three answers
    s1 = 0
    s2 = 0
    num = 0
    n = 0
    going = 0
    low = 0x3FFFFFFF
    high = 0
    spare = 0x3FFFFFFF
    slow = 0x3FFFFFFF
    m = 0
    z = 0
    fast = 0
    force = a[0]
    while n < beats:
        q = 0
        t = limit
        if going == 0:
            t = patience
        while p[1] & 0x100:          # nothing from the reader yet
            q += 1
            if q > t:
                break
        if q > t:
            o[8] = 1
            break
        if q < spare and n > 8:
            spare = q
        x = p[8]
        q = 0
        while p[1] & 0x100:          # the other half: 2.6 us, unless the sender was cut off
            q += 1
            if q > limit:
                break
        if q > limit:
            o[8] = 1
            break
        y = p[8]
        k = 0xFFFF
        k = (k >> 8) ^ c[(k ^ (x >> 16)) & 0xFF]
        k = (k >> 8) ^ c[(k ^ (x >> 24)) & 0xFF]
        k = (k >> 8) ^ c[(k ^ y) & 0xFF]
        k = (k >> 8) ^ c[(k ^ (y >> 8)) & 0xFF]
        good = 1
        if k != ((y >> 16) & 0xFFFF):
            good = 0
        if (x & 0xFFFF) != 0xD555:
            good = 0
        drive = (x >> 16) & 0xFFFF
        if good == 0:
            t = 3 * o[1]
            j[t] = n
            j[t + 1] = x
            j[t + 2] = y
            o[1] = o[1] + 1
            if o[1] > 99:
                break
        else:
            if going == 0:
                if drive != 0:
                    going = 1
                    num = y & 0xFF
            if going:
                e = ref - s2
                total += e
                d = (e << 1) + (total >> 6)
                if d < 0:
                    d = 0
                    total -= e
                if d > 65535:
                    d = 65535
                    total -= e
                if d != drive:
                    if o[2] == 0:
                        o[4] = n
                    o[2] = o[2] + 1
                if (y & 0xFF) != num:
                    if o[2] + o[3] == 0:
                        o[4] = n
                    o[3] = o[3] + 1
                num = (num + 1) & 0xFF
                n += 1
                if (n & 1023) == 0:
                    force = a[(n >> 10) & 63]
            v += (((drive - force) << 8) - v) >> 7
            if v < 0:
                v = 0
        s2 = s1
        s1 = s0
        s0 = v >> 8
        if n > 1024:
            if s0 < slow:
                slow = s0
            if s0 > fast:
                fast = s0
        w[0] = s0 << 16
        k = 0xFFFF
        k = (k >> 8) ^ c[(k ^ s0) & 0xFF]
        k = (k >> 8) ^ c[(k ^ (s0 >> 8)) & 0xFF]
        k = (k >> 8) ^ c[(k ^ y) & 0xFF]
        k = (k >> 8) ^ c[k & 0xFF]
        p[5] = 62
        p[5] = 0xD555 | (s0 << 16)
        p[5] = (y & 0xFF) | (k << 16)
        while (h[1] & 0x100) == 0:   # the times that the third machine has
            t = h[8]
            if n > 8:
                m += 1
                z += t
                if t < low:
                    low = t
                if t > high:
                    high = t
    o[0] = n
    o[5] = low
    o[6] = high
    o[7] = spare
    o[9] = slow
    o[10] = fast
    o[11] = z
    o[12] = m


def loads(seed):                     # 0 to 12,000
    out, r = array("I"), seed * 2654435761 & 0xFFFFFFFF or 1
    for _ in range(64):
        r ^= r << 13 & 0xFFFFFFFF; r ^= r >> 17; r ^= r << 5 & 0xFFFFFFFF
        out.append((r >> 8) % 12001)
    return out


FIXED = 2709                         # cycles that _time does not count, a command's start to the next one's: palletrehearse.py


def report(s, keep=(), **more):      # times in ns by this Pico's crystal
    d = dict(zip(OUT, s)); m = d.pop("times") or 1; ns = 1000000000 // SYS
    d["beat_ns"] = [(FIXED + 2 * d.pop("shortest")) * ns, round((FIXED + 2 * d.pop("sum") / m) * ns, 2), (FIXED + 2 * d.pop("longest")) * ns]
    a, b, c = d["beat_ns"]           # one tick is 20 ns: the average holds to the two crystals, each beat to a tick and a step of the clock
    d["PASS"] = not d["damaged"] and not d["wrong_drive"] and not d["wrong_number"] and not d["silent"] and abs(b - 15000) < 5 and a >= 14970 and c <= 15030
    if d["damaged"]: d["first_damaged"] = ["%d %08x %08x" % (keep[3 * i], keep[3 * i + 1] & 0xFFFFFFFF, keep[3 * i + 2] & 0xFFFFFFFF) for i in range(min(d["damaged"], 100, len(keep) // 3))]
    d.update(more); print(json.dumps(d)); return d


def play(beats, seed=1, silence_us=60, wait_s=20, **more):
    machine.mem32[0x40064000] = 0xC1; time.sleep_ms(2)                           # 1.15 V for the core, as Raspberry Pi's SDK asks for 200 MHz
    machine.freq(SYS); pin = machine.Pin(PIN, machine.Pin.IN, machine.Pin.PULL_UP)
    led = machine.PWM(machine.Pin(LED)); led.freq(3000); led.duty_u16(0)
    for i in (0, 1): rp2.PIO(i).remove_program()
    machine.mem32[0x50200030] = machine.mem32[0x50300030] = 0xFF                 # flags of an earlier run: one of them means the end of a command
    k = dict(freq=SYS, in_base=pin, jmp_pin=pin, set_base=pin)
    m = [rp2.StateMachine(i, f, **k) for i, f in ((0, _read), (1, _send), (4, _time))]     # all 32 instructions of the first block, and the second one
    s = array("i", [0] * len(OUT)); keep = array("i", [0] * 300); c, a = table(), loads(seed)
    m[1].put(62); m[1].put(0xD555); m[1].put(crc16(c, 0) << 16)                  # the first answer: speed 0 after command 0
    for x in m: x.active(1)
    cc = 0x40050000 + 20 * ((LED >> 1) & 7) + 12                                 # the PWM's compare register, channel B in its high half
    print(json.dumps({"far": "ready", "beats": beats}))
    time.sleep_ms(100)                                                           # USB sends only while Python runs: nothing more until _play is over
    _play(0x50200000, 0x50300000, beats, SYS // 1000000 * silence_us // 8, SYS // 20 * wait_s, c, a, s, cc, keep)
    for x in m: x.active(0)
    pin.init(machine.Pin.IN, machine.Pin.PULL_UP); led.duty_u16(0)
    return report(s, keep, **more)


def crc16(c, word):
    k = 0xFFFF
    for i in range(4): k = k >> 8 ^ c[(k ^ word >> 8 * i) & 0xFF]
    return k
