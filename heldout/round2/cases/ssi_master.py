"""Held-out round 2, pool 15: SSI master for absolute encoders. The cases the program is
judged by (heldout/round2/README.md). Each runs the program against an SSI encoder model
(sw/escmodels/ssi.py) whose shaft turns, with a host that asks for the latest frame now and
then; the model checks the clock trains, and the cases check that every frame the host got is
the one the encoder sent in the latest train before the request, bit for bit.

The program's parameters are the sheet's: CTX, CTX_HOST, CLK_KHZ, BAUD_KHZ, BITS, PERIOD_US,
PIN_CLK, PIN_DATA, TAPE.
"""

from escmodels import Board, HostFeed
from escmodels.ssi import SsiEncoder

PROGRAM = "ssi_master.asm"


def _case(clk_khz, baud_khz, bits, period_us, err_bits=1, err=0, gray=True, tv_ns=100.0,
          tm_ns=20000.0, mode="async", speed=0.37, ctx_host=1, pins=(0, 1), n=12, poll=500):
    h = -(-clk_khz // (2 * baud_khz))
    period = period_us * clk_khz // 1000
    train = 2 * h * bits
    ticks = period // 2 + (n - 1) * (period * 4 // 3) + 2 * period + 3000   # the last request answered

    def factory():
        enc = SsiEncoder(pins[0], pins[1], 1e6 / clk_khz, bits,
                         value=lambda ns: 0x5A5A5A + int(ns * speed), err_bits=err_bits, err=err,
                         gray_code=gray, tv_ns=tv_ns, tm_ns=tm_ns, mode=mode, baud_khz=baud_khz)
        # requests a period and a third apart, so they fall all over the train's cycle
        host = HostFeed({ctx_host: [0] * (n - 1)}, gap=period * 4 // 3, drain=[ctx_host], poll=poll,
                        start=period // 2)

        def check(board, hst):
            errs = []
            done = [(t + train + 4, (1 << bits) | f) for t, f in enc.frames]   # in the tape by then
            if len(enc.frames) < n - 1:
                errs.append(f"{len(enc.frames)} trains in {ticks} ticks, want {n - 1} or more")
            got, pushed = hst.received[ctx_host], [t for t, _, _ in hst.log]
            if len(got) != len(pushed) or len(got) != n - 1:
                errs.append(f"{len(got)} replies to {len(pushed)} requests, want {n - 1}")
            last = -1
            for i, (w, tp) in enumerate(zip(got, pushed)):
                # the latest frame stored by the request, or the next if it was stored while
                # the request was answered; 0 before the first
                before = [j for j, (td, _) in enumerate(done) if td <= tp]
                allowed = before[-1:] + [j for j, (td, _) in enumerate(done) if tp < td <= tp + 400][:1]
                match = [j for j in allowed if done[j][1] == w]
                if not match:
                    if w == 0 and not before:
                        continue
                    errs.append(f"reply {i} {w:#x} (asked at t={tp}) is not the latest frame "
                                f"{[hex(done[j][1]) for j in allowed]}")
                    continue
                if match[0] < last:
                    errs.append(f"reply {i} is an older frame than the one before it")
                last = match[0]
            return errs + board.errors()
        return Board(enc, host), host, check
    return factory, ticks


def _c(equ, *a, **kw):
    factory, ticks = _case(*a, **kw)
    return equ, ticks, factory


# One case to a line: (parameters, ticks, factory).
CASES = {
    # the defaults: 25 MHz, 500 kHz, 25 bits (24 Gray-coded position bits and an error bit),
    # a train every 500 us; the encoder asynchronous
    "ssi_async_25mhz": _c({}, 25000, 500, 25, 500),
    # the encoder at its slowest: tv 500 ns at 893 kHz (under T/2 = 560 ns) and tm 25 us, with
    # the clock high only 32 us between trains
    "ssi_slow_encoder_25mhz": _c({"BAUD_KHZ": 893, "PERIOD_US": 60}, 25000, 893, 25, 60,
                                 tv_ns=500.0, tm_ns=25000.0, n=30),
    # at its quickest: tv a tick, tm 15 us; 16 bits (13 binary position bits and 3 error bits,
    # 101) at the fastest clock the program allows at 50 MHz
    "ssi_quick_encoder_50mhz": _c({"CLK_KHZ": 50000, "BAUD_KHZ": 1786, "BITS": 16, "PERIOD_US": 200},
                                  50000, 1786, 16, 200, err_bits=3, err=0b101, gray=False, tv_ns=0.0,
                                  tm_ns=15000.0, n=16),
    # a synchronous encoder (a 150 us wait at least) at 4 MHz: 13 bits at 100 kHz every 400 us
    "ssi_sync_4mhz": _c({"CLK_KHZ": 4000, "BAUD_KHZ": 100, "BITS": 13, "PERIOD_US": 400},
                        4000, 100, 13, 400, err_bits=0, mode="sync", n=10, poll=100),
    # contexts 3 (clock) and 2 (host), pins 6 and 7, at 33.333 MHz: 31 bits at 400 kHz
    "ssi_ctx3_33mhz": _c({"CLK_KHZ": 33333, "BAUD_KHZ": 400, "BITS": 31, "PERIOD_US": 300, "CTX": 3,
                          "CTX_HOST": 2, "PIN_CLK": 6, "PIN_DATA": 7},
                         33333, 400, 31, 300, ctx_host=2, pins=(6, 7), n=10),
}
