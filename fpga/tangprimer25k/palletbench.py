# The controller's side of Pallet's bench: the chip on the FPGA at 50 MHz with firmware/pallet's controller and regulator, loaded, stopped
# and started by the Pico with the bring-up's wiring. The far end is palletfar.py on a second Pico, which has to be waiting; palletrun.py
# starts both.
#
#     import palletbench as b; b.go("pairs", 55, 3); b.alone(40)
import gc, json, random, time
import chipbench

REF, LOSTAT, BEATAT = 30000, 0x12, 0x11


def say(**k): print(json.dumps(k))


class Bench:
    def __init__(self, board=None): self.board = board or chipbench.Board(); self.h = self.board.b.host

    def start(self, name):               # loads, starts, and gives the regulator its speed
        gc.collect()
        with open("/pallet/" + name + ".json") as f: d = json.load(f)
        self.board.load(d); self.h.mbx_push(2, REF)

    def lost(self):                      # beats without a good answer so far leave the last one's tick here: 0 if none
        return self.h.read_tape(LOSTAT, 1)[0]

    def bad(self): return [self.h.read_dbg(0, 14) >> 31, self.h.tripwires()]


def quiet(): Bench().board.stop()        # the chip still runs after a go(), and the far end must not come in in the middle of a frame


def go(name, seconds, every_ms=0, seed=1, bench=None):   # `every_ms`: a copy stopped at a random moment about so often, and started again
    B = bench or Bench(); h = B.h; random.seed(seed); B.start(name); t0 = time.ticks_ms(); n = [0, 0, 0, 0]; driving = 0; longest = 0
    while time.ticks_diff(time.ticks_ms(), t0) < 1000 * seconds:
        if not every_ms: time.sleep_ms(50); continue
        time.sleep_us(200 + random.randrange(2000 * every_ms - 400)); c = random.randrange(4)
        driving += h.pair_state(c >> 1)["driver"] == c; away = random.randrange(3000)
        h.ctx_stop(1 << c); time.sleep_us(away); h.ctx_start(1 << c); n[c] += 1; longest = max(longest, away)
    lost, bad, st = B.lost(), B.bad(), h.status(); ok = not lost and bad == [0, 0] and not st["host_err"]
    say(chip=name, PASS=ok, seconds=seconds, stops=sum(n), by_context=n, of_them_driving=driving, longest_away_us=longest, last_lost_beat=lost, fault=bad[0], tripwires=bad[1]); return ok


def alone(times, seed=2, bench=None):    # to compare: no second copies, one stop each time, of the link and of the regulator in turn
    B = bench or Bench(); random.seed(seed)
    for i in range(times):
        B.start("alone"); time.sleep_us(20000 + random.randrange(40000)); c = 2 * (i & 1); B.h.ctx_stop(1 << c); time.sleep_ms(900); B.board.stop()
        say(alone=i, stopped=("the link", "the regulator")[i & 1]); time.sleep_ms(1500)
    say(chip="alone", PASS=True, stops=times); return True
