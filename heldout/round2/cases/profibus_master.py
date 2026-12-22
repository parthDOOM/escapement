"""Held-out round 2, pool 23: PROFIBUS DP master, the data link side. The cases the program is
judged by (heldout/round2/README.md). Each runs the program against a DP station model at
address 5 (sw/escmodels/profibus.py) with a host that gives it the requests of a DP master
bringing the station up and exchanging data, and checks every request the station read, every
report, and the station's checks of the line (TSYN, the slot time, the characters, the frames).

The program's parameters are the sheet's: CTX, CLK_KHZ, BAUD, SLOT_BITS, MAX_RETRY, PIN_RX,
PIN_TX, PIN_DE, TAPE.
"""

from escmodels import Board, HostFeed
from escmodels.profibus import DpStation, expects_reply, telegram

PROGRAM = "profibus_master.asm"

MASTER, STATION = 2, 5
FDL_STATUS = [STATION, MASTER, 0x49]
DIAG = [STATION | 0x80, MASTER | 0x80, 0x6D, 60, 62]                       # Slave_Diag, SAP 60
SET_PRM = [STATION | 0x80, MASTER | 0x80, 0x5D, 61, 62, 0xB8, 0x05, 0x0B, 0x00, 0x12, 0x34, 0x00]
CHK_CFG = [STATION | 0x80, MASTER | 0x80, 0x7D, 62, 62, 0x21, 0x11]
DATA = [STATION, MASTER, 0x5D, 0xA5, 0x0F]                                   # Data_Exchange, 2 outputs
DATA8 = [STATION, MASTER, 0x7D] + [0x10 + i for i in range(8)]               # 11 octets: SD3
GLOBAL = [0x7F | 0x80, MASTER | 0x80, 0x44, 58, 62, 0x08, 0x00]              # Global_Control, SDN
ABSENT = [9, MASTER, 0x49]                                                   # nobody at 9


def respond(o):
    """Station 5's answers: FDL status SD1; Diagnosis 6 octets; Set_Prm and Chk_Cfg SC; data
    exchange its inputs (3 for a short request, 8 for an 8-octet one: SD3)."""
    ftype = o[2] & 0x0F
    if ftype == 0x09:
        return [o[1] & 0x7F, STATION, 0x00]
    if o[0] & 0x80:
        dsap = o[3]
        if dsap == 60:
            return [o[1], o[0], 0x08, o[4], o[3], 0x08, 0x0C, 0x00, 0x05, 0x80, 0x22]
        return "SC"
    if len(o) == 11:
        return [o[1], o[0], 0x08] + [0xF0 - i for i in range(8)]
    return [o[1], o[0], 0x08, 0x3C, 0xC3, 0x5A]


def _expect(requests, faults, max_retry):
    """The reports and every request on the line, from the FDL's rules: no reply for SDN; a
    request to another station or one answered wrongly is sent again up to max_retry times."""
    out, sent, k = [], [], 0
    for o in requests:
        if not 3 <= len(o) <= 60:
            out.append(0x1000)
            continue
        if not expects_reply(o):
            out.append(0x400 | 1 << 12)
            sent.append(o)
            continue
        tx = 0
        while True:
            tx += 1
            sent.append(o)
            ans = respond(o) if (o[0] & 0x7F) == STATION else None
            if (o[0] & 0x7F) == STATION:
                fault = faults[k] if k < len(faults) else None
                k += 1
            else:
                fault = "silent"
            if ans is not None and fault is None:
                break
            if tx > max_retry:
                ans = None
                break
        if ans is None:
            out.append(0x200 | tx << 12)
        elif ans == "SC":
            out.append(0x100 | tx << 12)
        else:
            out.append(len(ans) | tx << 12)
            for i in range(0, len(ans), 4):
                c = ans[i:i + 4] + [0] * (4 - len(ans[i:i + 4]))
                out.append(c[0] << 24 | c[1] << 16 | c[2] << 8 | c[3])
    return out, sent


def _case(clk_khz, baud, requests, faults=(), slot=200, max_retry=1, tsdr=30, ctx=0, pins=(0, 1, 2)):
    want, want_sent = _expect(requests, list(faults), max_retry)
    tb = clk_khz * 1000 / baud
    bits = sum((33 + 11 * len(telegram(o)) + slot + 11 * 20 + 60) * (1 + max_retry)
               for o in requests if len(o) >= 3)
    ticks = int(bits * tb) + 5000

    def factory():
        st = DpStation(pins[0], pins[1], pins[2], 1e6 / clk_khz, baud, STATION, respond,
                       faults=faults, tsdr_bits=tsdr, slot_bits=slot)
        words = []
        for o in requests:
            words += [b | (0x100 if i == len(o) - 1 else 0) for i, b in enumerate(o)]
        host = HostFeed({ctx: words}, gap=200, drain=[ctx], poll=200)

        def check(board, h):
            errs = []
            if st.requests != want_sent:
                errs.append(f"{len(st.requests)} requests on the line, want {len(want_sent)}: "
                            f"{st.requests[:3]} ...")
            if h.received[ctx] != want:
                errs.append(f"reports {[hex(x) for x in h.received[ctx]]}, want {[hex(x) for x in want]}")
            return errs + board.errors()
        return Board(st, host), host, check
    return ticks, factory


def _c(equ, clk_khz, baud, requests, **kw):
    ticks, factory = _case(clk_khz, baud, requests, **kw)
    return equ, ticks, factory


STARTUP = [FDL_STATUS, DIAG, SET_PRM, CHK_CFG, DIAG, DATA, DATA8, GLOBAL]

# One case to a line: (parameters, ticks, factory).
CASES = {
    # the defaults: 500 kbit/s at 25 MHz, slot 200: a DP station brought up and run
    "pb_startup_25mhz": _c({}, 25000, 500000, STARTUP),
    # retries: data exchange unanswered once (sent again, answered), then answered with a wrong
    # FCS and a wrong parity (given up after one retry); a station that is not there; a
    # request too short, refused
    "pb_retries_25mhz": _c({}, 25000, 500000, [DATA, DATA, ABSENT, [STATION, MASTER], DATA],
                           faults=["silent", None, "fcs", "parity"]),
    # 9600 bit/s at 4 MHz, slot 100, the station at its slowest (TSDR 60 bits)
    "pb_9600_4mhz": _c({"CLK_KHZ": 4000, "BAUD": 9600, "SLOT_BITS": 100}, 4000, 9600,
                       [FDL_STATUS, DIAG, DATA], slot=100, tsdr=60),
    # 187.5 kbit/s at 50 MHz with three retries, the station answering at min TSDR (11 bits)
    "pb_187k_50mhz": _c({"CLK_KHZ": 50000, "BAUD": 187500, "SLOT_BITS": 100, "MAX_RETRY": 3}, 50000,
                        187500, [DATA, DATA8, ABSENT], faults=["silent", "fcs", None], slot=100,
                        max_retry=3, tsdr=11),
    # context 3, pins 5 to 7, 93.75 kbit/s at 33.333 MHz
    "pb_ctx3_33mhz": _c({"CLK_KHZ": 33333, "BAUD": 93750, "SLOT_BITS": 100, "CTX": 3, "PIN_RX": 5,
                         "PIN_TX": 6, "PIN_DE": 7}, 33333, 93750, [FDL_STATUS, CHK_CFG, DATA],
                        slot=100, ctx=3, pins=(5, 6, 7)),
}
