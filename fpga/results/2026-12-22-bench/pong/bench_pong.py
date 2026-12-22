import sys
sys.path.insert(0, "/remote")
import gc
import struct
import barepico
gc.collect()
import bringup
gc.collect()

PHASE, FRAME, STEPS, NACKS = 172, 148, 95, 89
TQH, DQH = 38, 48
BX, PL, SL = 140, 144, 146
ESC, UP, DOWN = 1, 2, 4
io = barepico.open_io(sys_hz=125000000)
bench = bringup.Bringup(io, proof=None)
bench.stage0()
print(bench.stage1())
bench.connect()
h = bench.host
def load_image():
    h.stop()
    block_size = 32
    block_format = "<32I"
    with open("/remote/bench-image.bin", "rb") as image:
        cfg = struct.unpack("<9I", image.read(36))
        for page in range(4):
            h.imem_page(page)
            for address in range(0, 256, block_size):
                block = list(struct.unpack(block_format, image.read(4 * block_size)))
                h.write_imem(address, block)
                assert h.read_imem(address, block_size) == block, (page, address)
            print("verified program page", page)
        h.imem_page(0)
        for address in range(0, 256, block_size):
            block = list(struct.unpack(block_format, image.read(4 * block_size)))
            h.write_tape(address, block)
            assert h.read_tape(address, block_size) == block, address
        assert not image.read(1)
    h.write_cfg(*cfg)
    h.clear_err()
    print("verified program words: 1024; tape words: 256")


def tape(address):
    return h.read_tape(address, 1)[0]

def buttons(bits):
    bench.link.hi = bits << 3
    io.write_ui(bringup.CS | bench.link.hi)

def wait_for(check, limit_ms, label):
    start = io.ticks_us()
    while not check():
        if io.ticks_diff(io.ticks_us(), start) > limit_ms * 1000:
            raise RuntimeError("timeout waiting for " + label)
        io.sleep_ms(20)

def drained():
    tq = h.read_tape(TQH, 2)
    dq = h.read_tape(DQH, 2)
    return tq[0] == tq[1] and dq[0] == dq[1]

try:
    buttons(0)
    load_image()
    gc.collect()
    h.start()
    wait_for(lambda: tape(STEPS) > 2 and drained(), 3000, "title display")
    assert tape(PHASE) == 0 and tape(NACKS) == 0
    print("PASS title queues drained; OLED NACKs 0")

    buttons(UP)
    io.sleep_ms(140)
    buttons(0)
    wait_for(lambda: bool(tape(PHASE) & 1), 8500, "countdown and game")
    print("PASS game started after countdown")

    frame0 = tape(FRAME)
    paddle0 = tape(PL)
    direction = UP if paddle0 > 20 else DOWN
    buttons(direction)
    io.sleep_ms(250)
    paddle1 = tape(PL)
    buttons(0)
    assert (paddle1 < paddle0 if direction == UP else paddle1 > paddle0), (paddle0, paddle1)
    print("PASS paddle command moved left paddle", paddle0, "->", paddle1)
    io.sleep_ms(6000)
    state = h.read_tape(BX, FRAME - BX + 1)
    assert state[FRAME - BX] > frame0 + 100, state
    assert tape(NACKS) == 0, tape(NACKS)
    print("PASS gameplay: steps", state[FRAME - BX], "ball", state[:2],
          "score", state[SL - BX:SL - BX + 2], "OLED NACKs", tape(NACKS))

    buttons(ESC)
    wait_for(lambda: (tape(PHASE) & 1) == 0, 2500, "Esc return to menu")
    buttons(0)
    menu_step = tape(STEPS)
    wait_for(lambda: tape(STEPS) >= menu_step + 3 and drained(), 3000, "return to title display")
    assert tape(PHASE) == 0
    print("menu steps after Esc:", menu_step, "->", tape(STEPS))
    assert tape(NACKS) == 0, tape(NACKS)
    fault = h.read_dbg(0, 14)
    tripwires = h.tripwires()
    assert fault == 0 and tripwires == 0, (fault, tripwires)
    print("PASS Esc returned to title; OLED NACKs 0; first fault 0; tripwires 0")
finally:
    buttons(0)
    h.stop()
print("OLED PONG BENCH PASS")
