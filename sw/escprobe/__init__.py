"""escprobe: ask a device what timing it accepts, then emulate what was measured.

`esclearn` learns a protocol by listening to a recording. escprobe asks instead: for one
timing parameter at a time it runs short trial transactions whose edges sit at exact
ticks, and searches for the shortest phase the device still accepts. The result is the
device's measured acceptance window, at the chip's tick resolution.

    i2c       the trial programs for an I2C target (SCL low and high, data setup and hold),
              each one certified, the probed phase set per transaction by the host
    search    the threshold search with repeats and the address control (MicroPython-safe,
              so the Pico runs it on the bench)
    target    a simulated I2C target with a window we set: the ground truth on the ISS
    emulate   the measured window turned back into a device: an I2C target for the chip
              that acknowledges only when the window is kept (the bus timing monitor holds
              the rules, the capture unit reads the bits), alone or beside the probe
    sim       the probe on the ISS against simulated targets, a second chip running the
              emulator, and the bench's wire from the emulator's acknowledge pin to SDA
"""
