# The Pico W's side of round3bench.py, which makes the jobs and judges what comes back. It makes the chip's clock,
# loads a program, plays the other end of the protocol from a list of pin changes, gives the host's words at their times, and
# records the pins. The clock, the player and the recorder all divide the same system clock.
#   one word of the player: [0] wait for a fall and a rise of the first pin, [25:1] then wait so many cycles, [28:26] levels, [31:29] drive
import machine, rp2, time, json, gc, sys, binascii, array     # (json, sys and binascii serve what round3bench.py sends)

SYS = 100000000
UIO = (9, 18, 19, 20, 21, 22, 26, 27)


@rp2.asm_pio(out_init=rp2.PIO.OUT_LOW, sideset_init=rp2.PIO.OUT_LOW, out_shiftdir=rp2.PIO.SHIFT_LEFT, in_shiftdir=rp2.PIO.SHIFT_LEFT,
             autopull=True, pull_thresh=8, autopush=True, push_thresh=8)
def link():                                      # the host link: 480 ns a bit, in steps of 30, MISO taken just before the rise, as bringup.py does
    wrap_target()
    out(pins, 1).side(0)[7]
    in_(pins, 1).side(0)
    nop().side(1)[6]
    wrap()


@micropython.viper
def spi(data: ptr8, n: int, got: ptr8):          # machine 2 of PIO 0 has the link
    st = ptr32(0xD0000014); cl = ptr32(0xD0000018); pio = ptr32(0x50200000)
    cl[0] = 2                                    # CS_n low
    i = 0; k = 0
    while k < n:
        if i < n and i - k < 4:
            pio[6] = data[i] << 24; i += 1
        if pio[1] & 0x400 == 0:
            got[k] = pio[10]; k += 1
    k = 0
    while k < 12: k += 1                         # SCK falls
    st[0] = 2


@micropython.viper
def serve(when: ptr32, frames: ptr8, size_of: ptr8, ne: int, pop: ptr8, r: ptr8, got: ptr32, said: ptr32, dur: int, told: int, slips: int) -> int:
    clock = ptr32(0x40054028)                    # the microsecond timer: gives the host's words at their times and takes the chip's
    t0 = clock[0]; i = 0; n = 0; last = 0; slip = 0       # a word that had to wait for an answer moves the later ones
    while True:
        t = clock[0] - t0
        if i < ne and t >= when[2 * i] + slip and n >= when[2 * i + 1]:
            if slips and t - when[2 * i] - slip > 45: slip = t - when[2 * i]
            spi(ptr8(int(frames) + 8 * i), size_of[i], r); last = clock[0] - t0; said[i] = last; i += 1
            continue
        if t >= dur + slip and i == ne and n >= told and t >= last + 200: return n
        if t >= 3 * dur + 6000: return n
        if i < ne:
            w = when[2 * i] + slip - t
            if w >= 0 and w < 32: continue       # a pop takes 30 us and would make the next word late
        spi(pop, 7, r)
        if r[2] & 1 and n < 64:
            got[2 * n] = t; got[2 * n + 1] = r[3] << 24 | r[4] << 16 | r[5] << 8 | r[6]; n += 1


def xfer(f):
    r = bytearray(len(f)); spi(f, len(f), r); return r


@rp2.asm_pio(out_init=(rp2.PIO.IN_LOW,) * 3, out_shiftdir=rp2.PIO.SHIFT_RIGHT, autopull=True, pull_thresh=32, fifo_join=rp2.PIO.JOIN_TX)
def player():
    wrap_target()
    out(x, 1)
    jmp(not_x, "go")
    wait(0, pin, 0)
    wait(1, pin, 0)
    label("go")
    out(y, 25)
    label("d")
    jmp(y_dec, "d")
    out(pins, 3)
    out(pindirs, 3)
    wrap()


@rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_LEFT, autopush=True, push_thresh=32, fifo_join=rp2.PIO.JOIN_RX)
def edges():                                     # one pin: x loses 1 each 3 cycles and goes out at every change; a fall costs 1 more
    wrap_target()
    label("hi")
    jmp(x_dec, "h2")[1]
    label("h2")
    jmp(pin, "hi")
    in_(x, 32)
    label("lo")
    jmp(x_dec, "l2")
    label("l2")
    jmp(pin, "up")
    jmp("lo")
    label("up")
    in_(x, 32)
    wrap()


SAMPLERS = {}                                    # a program is loaded once and stays: PIO 0 has room for all


def sampler(n, thresh, every):
    if (n, every) in SAMPLERS: return SAMPLERS[n, every]

    @rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_LEFT, autopush=True, push_thresh=thresh, fifo_join=rp2.PIO.JOIN_RX)
    def p():
        wrap_target()
        in_(pins, n)[every - 1]
        wrap()
    SAMPLERS[n, every] = p
    return p


J = {}; KEEP = [None, None]                     # the job, which round3bench.py fills in over the serial link, and what it reads back


def run():
    dog = machine.WDT(timeout=8000)                  # a hang restarts the Pico (PIO 1 belongs to its radio: a machine there hung it)
    try: _run(dog)
    finally: machine.mem32[0x40058000 + 0x3000] = 1 << 30     # the watchdog off again


def _run(dog):
    gc.collect()
    clk, base, n = J["clk"], J["pin"], J["n"]
    machine.freq(SYS)
    gp = [UIO[base + k] for k in range(n)]
    for g in UIO: machine.Pin(g, machine.Pin.IN, machine.Pin.PULL_UP if J["pull"] else machine.Pin.PULL_DOWN)
    rst = machine.Pin(28, machine.Pin.OUT, value=0)
    machine.Pin(1, machine.Pin.OUT, value=1)
    for g in range(2, 9): machine.Pin(g, machine.Pin.OUT, value=0)
    for g in range(10, 18): machine.Pin(g, machine.Pin.IN)
    ck = machine.PWM(machine.Pin(0)); ck.freq(clk); ck.duty_u16(32768)
    if ck.freq() != clk: raise OSError("clock")
    sl = rp2.StateMachine(2, link, freq=SYS // 3, out_base=machine.Pin(3), sideset_base=machine.Pin(2), in_base=machine.Pin(10)); sl.active(1)
    time.sleep_ms(1); rst.value(1); time.sleep_ms(1)
    for s in J["load"]: xfer(s); dog.feed()
    for s, want in J["check"]:
        if bytes(xfer(s)[3:]) != want: raise OSError("readback differs")
    st = xfer(b"\0\0\0\0")
    stream = J["stream"]
    events = [(t, s, k) for t, s, k in J["events"]]; pop = J["pop"]; dur = J["us"]
    size = J["buf"]; gc.collect(); buf = bytearray(size)
    rec = rp2.StateMachine(1, edges if n == 1 else sampler(n, 32 // n * n, SYS // J["rate"]), freq=SYS, in_base=machine.Pin(gp[0]), **({"jmp_pin": machine.Pin(gp[0])} if n == 1 else {}))
    dr = rp2.DMA(); dp = rp2.DMA()
    if n == 1:
        rec.exec("mov(x, invert(null))")
    play = None
    if stream:
        play = rp2.StateMachine(0, player, freq=SYS, out_base=machine.Pin(gp[0]), in_base=machine.Pin(gp[0]))
        for g in gp: machine.Pin(g, machine.Pin.ALT, machine.Pin.PULL_UP if J["pull"] else machine.Pin.PULL_DOWN, alt=machine.Pin.ALT_PIO0)
    xfer(J["start"]); time.sleep_ms(1)
    dr.config(read=rec, write=buf, count=size // 4, ctrl=dr.pack_ctrl(inc_read=False, inc_write=True, size=2, treq_sel=5), trigger=True)
    if play:
        dp.config(read=stream, write=play, count=len(stream) // 4, ctrl=dp.pack_ctrl(inc_read=True, inc_write=False, size=2, treq_sel=0), trigger=True)
    gc.collect(); dog.feed()
    ne = len(events); when = array.array("I", [x for t, _, k in events for x in (t, k)] or [0]); frames = bytearray(b"".join(s + bytes(8 - len(s)) for _, s, _ in events) or b"\0")
    size_of = bytearray([len(s) for _, s, _ in events] or [0]); got_ = array.array("I", bytes(8 * 64)); said = array.array("I", bytes(4 * (ne + 1))); r8 = bytearray(8)
    gc.collect()
    rec.active(1)
    if play: play.active(1)
    n_got = serve(when, frames, size_of, ne, pop, r8, got_, said, dur, J["told"], J["slips"])
    got = [(got_[2 * i], got_[2 * i + 1]) for i in range(n_got)]; said = list(said)[:ne]
    left = dr.count; dog.feed()
    todo = dp.count if play else 0
    rec.active(0); dr.active(0); dp.active(0)
    if play: play.active(0)
    end = [bytes(xfer(s)).hex() for s in J["end"]]
    dr.close(); dp.close()
    for g in UIO: machine.Pin(g, machine.Pin.IN, machine.Pin.PULL_UP)
    used = size - 4 * left
    KEEP[0] = memoryview(buf)[:used]
    KEEP[1] = {"used": used, "full": left == 0, "stream_left": todo, "words": got, "said": said, "status": bytes(st).hex(), "end": end}
    dog.feed()
