"""The probe's ground truth on the bench: an I2C target on the Pico's PIO whose timing
window we set (escprobe, README.md "Probing a device").

It acknowledges address ADDR7 only if the SCL low phase before every one of the eight
address bits lasted at least the threshold, counted by the PIO at the system clock; a
shorter one and it lets the byte pass without an acknowledgement. Nothing else about the
bus is checked, so the probe's SCL-low search must find the threshold set here, and a
second threshold must move the answer by the difference: the control that the probe
measures the device and not itself.

The target shares the bus with the SSD1306 (0x3C): its own address is ADDR7 = 0x0C, whose
address byte 0x18 fits the 5-bit constant a PIO `set` can load, and neither answers the
probe's control address. SCL is uio[2] (GP19), SDA uio[3] (GP20), the bring-up wiring.
The bus's pull-ups must be the display module's: the Pico's alone make SCL rise so slowly
(over 900 ns) that the target sees every low phase that much longer, and a window under
the rise cannot be found (README.md, the ground truth). It runs on PIO block 1 (state
machine 4), so it does not meet learnbench's player on block 0.

    t = probetarget.Target(low_ns=1200); t.start(); ...; t.close()
"""

SCL_GP, SDA_GP = 19, 20
ADDR7 = 0x0C
ADDR_BYTE = ADDR7 << 1                    # write: 0x18, <= 31 for `set`
SM_ID = 4
SYS_HZ = 125_000_000                      # the bench's usual system clock; Target reads the real one


def count_for(low_ns, sys_hz=SYS_HZ):
    """The countdown that lasts at least low_ns: the loop is two instructions, so one count
    is 2 / sys_hz (16 ns at 125 MHz, 20 ns at 100 MHz); rounded up."""
    return max(1, -(-int(low_ns) * sys_hz // (2 * 1_000_000_000)))


class Target:
    def __init__(self, low_ns, sm_id=SM_ID):
        import machine
        import rp2
        from machine import Pin
        self.Pin, self.rp2, self.low_ns, self.sm_id = Pin, rp2, low_ns, sm_id
        self.sys_hz = machine.freq()          # the PIO runs undivided at the system clock

        @rp2.asm_pio(set_init=rp2.PIO.IN_LOW, in_shiftdir=rp2.PIO.SHIFT_LEFT)
        def target():
            pull(block)                    # noqa: F821  OSR = the threshold's count
            wrap_target()                  # noqa: F821
            label("start")                 # noqa: F821
            wait(1, gpio, 20)              # noqa: F821  SDA high,
            wait(0, gpio, 20)              # noqa: F821  then falling:
            jmp(pin, "started")            # noqa: F821  with SCL high, a START
            jmp("start")                   # noqa: F821  (with SCL low, a data bit or a STOP's set-up)
            label("started")               # noqa: F821
            set(y, 7)                      # noqa: F821
            mov(isr, null)                 # noqa: F821
            label("bit")                   # noqa: F821
            wait(0, gpio, 19)              # noqa: F821  SCL falls: a low phase begins
            mov(x, osr)                    # noqa: F821
            label("low")                   # noqa: F821
            jmp(pin, "early")              # noqa: F821  SCL already high: too short
            jmp(x_dec, "low")              # noqa: F821
            wait(1, gpio, 19)              # noqa: F821  long enough; the rise
            in_(pins, 1)                   # noqa: F821  SDA, MSB first
            jmp(y_dec, "bit")              # noqa: F821
            jmp("check")                   # noqa: F821
            label("early")                 # noqa: F821
            in_(pins, 1)                   # noqa: F821
            label("fail")                  # noqa: F821  count off the byte's other bits
            jmp(y_dec, "fail_bit")         # noqa: F821
            jmp("start")                   # noqa: F821  then no acknowledgement
            label("fail_bit")              # noqa: F821
            wait(0, gpio, 19)              # noqa: F821
            wait(1, gpio, 19)              # noqa: F821
            jmp("fail")                    # noqa: F821
            label("check")                 # noqa: F821
            mov(x, isr)                    # noqa: F821
            set(y, 0x18)                   # noqa: F821  ADDR_BYTE
            jmp(x_not_y, "start")          # noqa: F821  another address: no acknowledgement
            wait(0, gpio, 19)              # noqa: F821  the eighth fall:
            set(pindirs, 1)                # noqa: F821  hold SDA low
            wait(1, gpio, 19)              # noqa: F821  through the ninth clock
            wait(0, gpio, 19)              # noqa: F821
            set(pindirs, 0)                # noqa: F821  release
            wrap()                         # noqa: F821

        self.prog = target
        self.sm = rp2.StateMachine(sm_id, target, freq=self.sys_hz, set_base=Pin(SDA_GP),
                                   in_base=Pin(SDA_GP), jmp_pin=Pin(SCL_GP))

    def start(self):
        self.sm.put(count_for(self.low_ns, self.sys_hz))
        self.sm.active(1)

    def close(self):
        self.sm.active(0)
        self.rp2.PIO(self.sm_id // 4).remove_program(self.prog)
        for g in (SCL_GP, SDA_GP):         # back to plain inputs with pull-ups
            self.Pin(g, self.Pin.IN, self.Pin.PULL_UP)
