"""Compile an SPI target READ contract (25xx style) into firmware, modes 0 and 3.

The generated target follows the modes as defined: it samples MOSI at each rising SCK edge
and changes MISO at each falling edge (in mode 3 the frame starts with SCK high, so it
first waits for the opening fall). The hand-written firmware/spi_target.asm instead puts
the next MISO bit out just after each rising edge, which serves modes 0 and 3 with one
image. The generated mode-3 build also serves mode 0: its opening wait is for SCK low,
which a mode-0 controller already shows at CS falling. The mode-0 build does not serve
mode 3.

Every SCK wait is `RDTIME; ADDI POLL; SETT; WAITP SCK|CS; JNZ`. Its timeout path, out of
line, reads CS: high ends the frame; low adds POLL to the timer and waits again. That path
leaves the pins unwatched for 28 ticks, so an edge is matched at most EDGE_LAG = 29 ticks
after it reaches the pad (5 when no timeout intervenes). The command byte is
checked after its eighth bit, so the sixteenth rising edge is followed only by the address,
the tape read and the first data byte's load. Times in ticks:

  S     SAMPLE after the RDTIME that follows a rising edge
  Q     MISO change after the RDTIME that follows a falling edge
  POLL  the wait timeout, which bounds how late CS rising is noticed

`feasibility()` derives the conditions on the controller's SCK times from these counts and
refuses (BOUND) a contract whose SCK is faster than the template can serve, naming the
chain that limits it. The oracle checks the generated image against the contract; it
caught all three mistakes made while this template was written (an extra JMP on the
matched path, the timeout's blind window, and then that window counted 4 ticks short).
"""

from __future__ import annotations

from escasm import assemble
from escert import certify

from .i2c import Result

MIN_OFFSET = 13       # RDTIME, ADDI, SETT, then the event: admitted 12 ticks after RDTIME
EDGE_LAG = 29         # an edge at c_t - 1 is not yet visible at a timeout in slot c_t, and the
                      # handler (JNZ, GETP, TSTI, JNZ, ADDT, JMP) waits again at c_t + 28
IDLE_LAG = 21         # the idle wait re-arms with RDTIME, ADDI, SETT: WAITP again at c_t + 20
# Ticks from a matched wait to the first attempt of the next one, along the template:
N_BIT = 40            # JNZ, RDTIME, ADDI, SETT, SAMPLE, DJNZ, then RDTIME, ADDI, SETT, WAITP
N_COMMAND = 56        # the 8th rising edge: also GETI, CMPI, JNZ, LDLC
N_ADDRESS = 64        # the 16th rising edge: also GETI, LDT, ADDI, SHL, LDSH, LDLC
N_TX_BIT = 24         # JNZ, DJNZ, then the wait's four
N_TX_BYTE = 48        # JNZ, DJNZ, JMP, LDT, ADDI, SHL, LDSH, LDLC, then the wait's four
N_FALL_TO_RISE = 36   # JNZ, RDTIME, ADDI, SETT, EMITX, then the wait's four
N_FRAME_START = 28    # from the CS wait to the first SCK wait (either mode)
END_CHAIN = 27        # timeout to MISO idle: JNZ, GETP, TSTI, JNZ end, RDTIME, ADDI, SETT, EMIT


def feasibility(contract):
    t = contract.ticks
    hi, lo = t("peer.t_sck_high"), t("peer.t_sck_low")
    setup, hold, release = t("controller.t_setup"), t("controller.t_hold"), t("controller.t_release")
    lead = t("peer.t_lead")
    S = Q = MIN_OFFSET
    n_max = max(N_BIT, N_COMMAND, N_ADDRESS, N_TX_BIT, N_TX_BYTE, N_FALL_TO_RISE)
    period = hi + lo
    out = 9 + Q                    # a matched fall to MISO on the pin
    reasons = []
    if period < EDGE_LAG + n_max:
        reasons.append(f"SCK period {period} ticks: after the 16th rising edge the target spends {N_ADDRESS} ticks "
                       f"(address, tape read, first byte) before it waits for SCK low, and the edge can be matched "
                       f"{EDGE_LAG} ticks late, so the period must be at least {EDGE_LAG + n_max}")
    if lo < EDGE_LAG + out + setup:
        reasons.append(f"SCK low {lo} ticks: a MISO bit reaches the pin up to {EDGE_LAG + out} ticks after the "
                       f"falling edge and needs {setup} ticks of set-up, so the low time must be at least "
                       f"{EDGE_LAG + out + setup}")
    if period < EDGE_LAG + N_ADDRESS + out + setup:
        reasons.append(f"SCK period {period} ticks: the first data bit can reach the pin "
                       f"{EDGE_LAG + N_ADDRESS + out} ticks after the 16th rising edge, so with {setup} ticks of "
                       f"set-up the period must be at least {EDGE_LAG + N_ADDRESS + out + setup}")
    if hi < EDGE_LAG + 6 + S + 1:
        reasons.append(f"SCK high {hi} ticks: MOSI is read up to {EDGE_LAG + 6 + S} ticks after the rising edge")
    if hi + 2 + out <= hold:
        reasons.append(f"t_hold {hold} ticks: MISO changes {hi + 2 + out} ticks after the rising edge at the earliest")
    if lead + min(hi, lo) <= IDLE_LAG + N_FRAME_START:
        reasons.append(f"t_lead {lead} ticks: CS falling can be seen {IDLE_LAG} ticks late and the first SCK wait "
                       f"comes {N_FRAME_START} ticks later")
    poll = release - (n_max + END_CHAIN + Q)
    if poll < MIN_OFFSET:
        reasons.append(f"t_release {release} ticks: noticing CS can wait out the longest chain ({n_max}), then a "
                       f"timeout, then {END_CHAIN + Q} ticks to release MISO, leaving {poll} ticks for the timeout")
    return reasons, {"S": S, "Q": Q, "POLL": min(max(poll, MIN_OFFSET), 0xFFFF)}


def source(contract, p) -> str:
    pins = contract.pins
    sck, miso, cs = (1 << pins[n] for n in ("SCK", "MISO", "CS"))
    k = contract.context
    mode = contract.options.get("mode", 0)
    read = contract.command.get("read", 0x03)
    bank_b = contract.options.get("bank", "A") == "B"
    S, Q, POLL = p["S"], p["Q"], p["POLL"]
    n = [0]
    handlers = []

    def wait(level_sck):
        n[0] += 1
        w = f"w{n[0]}"
        handlers.extend([f"{w}_cs:", "    GETP  r0", f"    TSTI  r0, {cs}", "    JNZ   end",
                         f"    ADDT  {POLL}", f"    JMP   {w}_re"])
        return [f"{w}:", "    RDTIME r0", f"    ADDI  r0, {POLL}", "    SETT  r0",
                f"{w}_re:", f"    WAITP {sck | cs}, {sck if level_sck else 0}", f"    JNZ   {w}_cs"]

    sample = ["    RDTIME r0", f"    ADDI  r0, {S}", "    SETT  r0", f"    SAMPLE {pins['MOSI']}, MSB"]
    lines = [f"; Generated by esccontract from {contract.path or contract.name}: {contract.title}",
             f"; clock {contract.clock_hz} Hz, mode {mode}; parameters {p}",
             f".entry {k}, main", *([f".bank {k}"] if bank_b else []), f".own {pins['MISO']}, {k}",
             "main:", "    ADDT  40", f"    EMIT  {miso}, {miso}, 0          ; MISO idle",
             "idle:                                 ; the quiescent point: CS high, nothing queued",
             "    RDTIME r0", f"    ADDI  r0, {POLL}", "    SETT  r0", f"    WAITP {cs}, 0", "    JNZ   idle"]
    if mode == 3:
        lines += ["    ; mode 3: SCK idles high; the frame opens with a falling edge"] + wait(0)
    lines += ["    LDLC  8", "    JMP   c_rise", "c_fall:"] + wait(0) + ["c_rise:"] + wait(1) + sample
    lines += ["    DJNZ  c_fall", "    GETI  r3                      ; the command",
              f"    CMPI  r3, {read}", "    JNZ   skip", "    LDLC  8", "a_fall:"] + wait(0)
    lines += ["a_rise:"] + wait(1) + sample + ["    DJNZ  a_fall", "    GETI  r1                      ; the address",
              "data:", "    LDT   r2, r1, 0", "    ADDI  r1, 1", "    SHL   r2, 24", "    LDSH  r2", "    LDLC  8",
              "tx:"] + wait(0)
    lines += ["    RDTIME r0", f"    ADDI  r0, {Q}", "    SETT  r0", f"    EMITX {miso}, MSB, {miso}"] + wait(1)
    lines += ["    DJNZ  tx", "    JMP   data",
              "skip:                                 ; not a READ: wait for CS high",
              "    RDTIME r0", f"    ADDI  r0, {POLL}", "    SETT  r0", f"    WAITP {cs}, {cs}", "    JNZ   skip",
              "end:", "    RDTIME r0", f"    ADDI  r0, {Q}", "    SETT  r0", f"    EMIT  {miso}, {miso}, 0",
              "    JMP   idle", "", "; wait timeouts: CS high ends the frame, else wait POLL more"] + handlers + [""]
    return "\n".join(lines)


def compile_contract(contract) -> Result:
    if contract.options.get("mode", 0) not in (0, 3):
        return Result("BOUND", "this template samples MOSI on the rising edge: modes 0 and 3 only")
    reasons, p = feasibility(contract)
    if reasons:
        return Result("BOUND", "; ".join(reasons), p)
    image = assemble(source(contract, p), name="contract_spi.asm")
    certs = certify(image)
    if not certs or any(c.status != "CHECKED" for c in certs):
        return Result("TIMEOUT", f"escert did not certify the template: {certs}", p)
    return Result("PASS", "escert CHECKED", p, source(contract, p), image, str(certs[0]),
                  {"words": image.used_words, "page_words": 256, "registers": "r0-r3", "min_lead": certs[0].min_lead})
