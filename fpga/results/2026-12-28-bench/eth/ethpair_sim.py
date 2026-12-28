"""python ethpair_sim.py pair|single|ping SEED: ethpair.py on the simulated chip, the frames decoded from the pins"""
import json, os, sys, zlib, time
os.environ["REPO"] = "<repo>"; T = "<repo>/fpga/tangprimer25k"
sys.path[:0] = ["<repo>/sw", T]
import test_ethbench as te, ethbench, barepico
sys.path.insert(0, "."); import ethpair
import demoboard_mock as dm
CMDS = {0x22, 0x23, 0x25}; dm.KNOWN = tuple(dm.KNOWN) + tuple(CMDS); _byte = dm.SimChip._byte; _full = dm.SimChip._mbx
def byte(self, rx):                                          # the context stop, start and swap that the model leaves out
    if self.idx == 1 and self.cmd in CMDS:
        if self.cmd == 0x22: self.m.host_ctx_stop(rx & 15)
        elif self.cmd == 0x23: self.m.host_ctx_start(rx & 15)
        else: self.m.host_ctx_swap(rx >> 4 & 1, rx & 15, bool(rx & 32))
    if self.cmd == dm.C_PUSH and self.idx == 5 and self.running:    # a pair's mailbox is its driver's
        self.idx = 6; w = (self.word << 8 | rx) & 0xFFFFFFFF
        if len(self.m.front(self.mbx_ctx).rx) >= 2: self.host_err = 1
        else: self.m.host_rx_push(self.mbx_ctx, w)
        return
    _byte(self, rx)
dm.SimChip._byte = byte; _q = dm.SimChip._quiescent; dm.SimChip._quiescent = lambda s: _q(s) and not s.m._ctx_start and not s.m._ctx_stop
mode, seed = sys.argv[1], int(sys.argv[2]); t0 = time.time(); lines = []
def say(s): lines.append(s); print(f"{time.time() - t0:4.0f}s", s, flush=True)
if mode == "ping":
    src = te.EthSource(2, [((30 + 30 * k) * te.TICKS_MS, te.wire_bits(f)) for k, f in enumerate([te.arp_request(), te.echo_request(1), te.udp_request()])], te.RX_BIT_HT, ppm=60.0)
    class C(te.RxChip, te.WireChip): pass
    chip = te.RxChip(src); chip.changes = []; last = [None]; old = chip._board
    def board(t, out, oe):
        k = (out & 3, oe & 3)
        if k != last[0]: chip.changes.append((t,) + k); last[0] = k
        return old(t, out, oe)
    chip._board = board
else: chip = te.WireChip()
b = te.MockBoard(chip, op_ns=300)
io = barepico.open_io(machine=te.GpioMachine(b), time_mod=b.time_mod, sys_hz=ethbench.SYS_HZ)
N = 3
if mode == "ping": r = ethpair.ping(seconds=1, count=3, seed=seed, bundles="eth-pair-bundles", io=io, out=say)
else: r = ethpair.tx(N, seed=seed, single=mode == "single", settle_ms=1, gap_ms=2, bundles="eth-pair-bundles", io=io, out=say)
print("returned", r, "SCK violations", chip.timing_violations)
runs = [x for x in te.driven(chip.changes) if x[1] - x[0] > 64]; good = 0
for s, e in runs:
    try:
        bits, _ = te.frame_bits(te.window(chip.changes, s, e + 1), 0); d = te.to_bytes(bits)[8:]
        ok = zlib.crc32(d[:-4]) == int.from_bytes(d[-4:], "little")
    except Exception as x: ok, d = False, repr(x)[:60]
    good += ok; print("frame", (e - s) / 40, "us on the wire", "GOOD" if ok else "BAD", len(d), d[12:34] if ok else d if isinstance(d, str) else "")
print(mode, seed, "frames", len(runs), "good", good)
