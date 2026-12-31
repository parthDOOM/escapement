# The Pico's part of the ESP32 bench's repair step: a faulty program is found and replaced in the copy that does not drive, while the ESP32
# reads and writes the memory that the other copy keeps. The same steps as scripts/repair.py, which has them in simulation.
#
#     import esprepair; s = esprepair.Repair(); s.open("eefix"); s.first(); s.loose(True); s.look(); s.trap(); s.fix(); s.swap()
import time
import machine
from espside import Side

HALTED = 2


class Repair(Side):
    pwm = ()

    def loose(self, on):
        """uio[0] and uio[1], which the program does not use, move by themselves: two square waves with no common period"""
        for p in self.pwm: p.deinit()
        self.pwm = ()
        if on:
            self.pwm = tuple(machine.PWM(machine.Pin(g), freq=f, duty_u16=32768) for g, f in ((9, 1913), (18, 1409)))
        else:
            for g in (9, 18): machine.Pin(g, machine.Pin.IN)
        self.say(loose=on)

    def first(self):
        """Before the first transfer: the corrected copy, context 1, takes the pins"""
        d = self.h.pair_swap(0, 64); self.h.pair_watch(0); self.say(driver=d, state=self.h.pair_state(0))

    def look(self):
        self.say(state=self.h.pair_state(0))

    def trap(self, ms=4000):
        """The same faulty program with a trap at the suspect place, into the silent copy; then what the trap caught"""
        h = self.h; t0 = time.ticks_ms(); h.reload(0, self.d["runs"]["trap"], paged=True)
        while h.read_dbg(0, 7) >> 2 & 3 != HALTED:
            if time.ticks_diff(time.ticks_ms(), t0) > ms: self.say(caught=False); return
            time.sleep_ms(1)
        t = time.ticks_diff(time.ticks_ms(), t0); w = h.read_dbg(0, 7); before = h.read_dbg(0, 2) & 255; after = h.read_dbg(0, 1) & 255
        self.say(caught=True, ms=t, address=w >> 8 & 255, before=before, after=after, driver=h.pair_state(0)["driver"])

    def fix(self, settle=6, watch=40):
        """The corrected program into the silent copy, started until it is in step with the one that drives"""
        h = self.h; runs = self.d["runs"]["fix"]
        for n in range(1, 41):
            h.reload(0, runs, paged=True); runs = []
            time.sleep_ms(settle); h.pair_watch(0); time.sleep_ms(watch); st = h.pair_state(0)
            if len(st["live"]) == 2 and not st["differ"]: break
        self.say(starts=n, state=st)

    def swap(self, quiet=512):
        """The pins and the memory to the corrected copy, in a moment without a transfer"""
        d = self.h.pair_swap(0, quiet); self.say(driver=d, state=self.h.pair_state(0))
