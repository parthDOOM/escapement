"""Compile an I2C register-transaction contract into controller firmware.

The generated controller is built differently from firmware/i2c_ctrl.asm. Every byte is
the same nine-clock routine: each clock drives SDA from the shift register and samples
SDA with a SAMPLE event. Writing a byte loads it with a released ninth bit, so the target's
ACK is sampled like any other bit. Reading loads all ones, so SDA is released for the
target, and a released ninth bit is the final NACK. The ACK bits and the byte come out of
`ish` by shifts. No branch reads the bus. The program branches on the command word, on
the clock-wait timeouts and on loop counters only, so its schedule depends on the command
and on when each SCL wait completes.

Times inside a clock are offsets from an anchor (ticks):

  D    the controller's SDA change after the SCL fall
  L    the SCL release after the fall
  S    the SAMPLE after the RDTIME that follows the observed rise
  H    the SCL fall after that RDTIME
  RA   the re-anchor after a byte's set-up code ("now + RA" stands in for the fall)
  TO   the SCL-rise timeout after the release

`compile_contract()` derives each parameter's lower bound from the contract and from the
instruction timing, then tries candidates in order of clock period. escert must certify
each candidate CHECKED. It returns one of four verdicts:

  PASS      a CHECKED image; validate it with esccontract.validate
  BOUND     no program in this template space meets the contract; the reason gives the
            lower bound that the contract's limit is below
  REFUTED   (from validation) a legal peer choice breaks a candidate; the witness replays
  TIMEOUT   the candidate budget ran out before escert certified one
"""

from __future__ import annotations

from dataclasses import dataclass, field

from escasm import Image, assemble
from escert import certify

# Instruction timing of the template, ticks (one commit slot is 4 ticks for an unpaired
# context; see docs/11-SEMANTICS.md). After a WAITP completes in slot c: JNZ c+4,
# RDTIME c+8 (reads c+8), ADDI c+12, SETT c+16, SAMPLE c+20, ADDT c+24, EMIT c+28.
WAIT_TO_RDTIME = 8
SYNC = 2                     # pin to synchronised input, cycles
RISE_TO_FALL_EXTRA = WAIT_TO_RDTIME + 1 + SYNC     # wire high >= H + 11
UNSTRETCHED_WORST = 19       # wire high <= H + 19 when the target does not stretch
MIN_S = 13                   # SAMPLE admitted at c+20: deadline c+8+S must be later
MIN_H = 21                   # EMIT fall admitted at c+28
MIN_H_PLUS_D = 33            # next EMITX admitted at c+40, deadline c+8+H+D
MIN_RA_PLUS_D = 21           # RDTIME n, ADDI, SETT, (LDLC), ADDT, EMITX at n+20
MIN_ANCHOR = 13              # RDTIME, ADDI, SETT, EMIT: admitted 12 ticks after RDTIME
SLOT = 4


@dataclass
class Result:
    verdict: str
    reason: str = ""
    params: dict = field(default_factory=dict)
    source: str = ""
    image: Image | None = None
    certificate: str = ""
    resources: dict = field(default_factory=dict)
    candidates_tried: int = 0
    witness: dict | None = None


def timeout_ticks(contract):
    """TO such that every served hold matches and every stuck hold times out.

    A WAITP first tests SCL eight ticks after the slot of the release deadline d and then
    every four ticks until slot(d + TO), testing the pin before expiry. Over the four
    phases of d, the last matching hold is TO - 3 and the first timing-out hold TO + 1
    (fpga/tangprimer25k/I2C-REFERENCE.md, local wait timing)."""
    served = contract.ticks("peer.hold")
    stuck = contract.ticks("timeout.after")
    if served + 3 > stuck - 1:
        return None, (f"peer.hold ({served} ticks) and timeout.after ({stuck} ticks) are {stuck - served} ticks "
                      f"apart; a WAITP decides in 4-tick slots, so they must be at least 4 apart")
    return served + 3, ""


def parameter_floor(contract, respect_peer=True):
    """Lower bounds of D, L, S, H for each D, from the contract and the instruction timing."""
    t = contract.ticks
    valid, release = t("peer.data_valid"), t("peer.release")
    d0 = max(1, t("controller.t_hd_dat"))
    rows = []
    for d in range(d0, d0 + 40):
        s = MIN_S
        h = max(MIN_H, s + 1, MIN_H_PLUS_D - d, t("controller.t_high") - RISE_TO_FALL_EXTRA)
        floor_l = [t("controller.t_low"), d + t("controller.t_su_dat")]
        if respect_peer:
            # The target's bit is on SDA by fall + valid; the resolved rise must come later.
            # After a target bit it may hold SDA low until fall + release.
            floor_l += [valid + 1, release + t("controller.t_su_dat")]
        l = max(floor_l)
        l = max(l, t("controller.t_period") - h - RISE_TO_FALL_EXTRA)
        rows.append({"D": d, "L": l, "S": s, "H": h, "period": l + h + RISE_TO_FALL_EXTRA})
    return rows


def static_bounds(contract, to):
    """Recovery-time and throughput limits that no candidate in the template can change."""
    t = contract.ticks
    # Timeout decided at slot c <= d + TO + 3 with the release visible at e = d + 1.
    # IRQ visible at c + 9; the release EMIT retires at c + 12 + 14 and shows at c + 27.
    irq_latest = to + 3 - 1 + 9
    free_latest = to + 3 - 1 + 27
    reasons = []
    if irq_latest > t("timeout.after") + t("timeout.irq_within"):
        reasons.append(f"the IRQ can come {irq_latest} ticks after the release, past timeout.after + irq_within "
                       f"= {t('timeout.after') + t('timeout.irq_within')}")
    if free_latest > t("timeout.after") + t("timeout.release_within"):
        reasons.append(f"the controller's lines can be released {free_latest} ticks after the release, past "
                       f"timeout.after + release_within = {t('timeout.after') + t('timeout.release_within')}")
    return reasons


def source(contract, p) -> str:
    scl, sda = contract.pins["SCL"], contract.pins["SDA"]
    c = contract.command
    addr_hi, addr_lo = c["address"]
    reg_hi, reg_lo = c["register"]
    dat_hi, dat_lo = c["data"]
    width = lambda hi, lo: hi - lo + 1

    def field_to_r0(hi, lo):
        # r0 = field, alone in the low bits.
        return ["MOV   r0, r3", f"SHL   r0, {31 - hi}", f"SHR   r0, {31 - hi + lo}"]

    def load_byte(lines, extra_bit=None):
        # r0 holds the byte; append a released ninth bit and left-align the nine bits.
        if extra_bit is not None:
            lines += ["SHL   r0, 1", f"ADDI  r0, {extra_bit}"]
        return lines + ["SHL   r0, 1", "ADDI  r0, 1", "SHL   r0, 23", "LDSH  r0"]

    ack = ["GETI  r1", "SHL   r1, 31", "SHR   r1, 31", "SHL   r2, 1", "OR    r2, r1"]
    if width(addr_hi, addr_lo) != 7 or width(reg_hi, reg_lo) != 8 or width(dat_hi, dat_lo) != 8:
        raise ValueError("this template takes a 7-bit address and 8-bit register and data fields")
    D, L, S, H, RA, TO = (p[k] for k in ("D", "L", "S", "H", "RA", "TO"))
    lines = [
        f"; Generated by esccontract from {contract.path or contract.name}: {contract.title}",
        f"; clock {contract.clock_hz} Hz; parameters {p}",
        f".equ SCL, {1 << scl}",
        f".equ SDA, {1 << sda}",
        ".equ BOTH, SCL | SDA",
        f".entry {contract.context}, main",
        f".own {scl}, {contract.context}", f".own {sda}, {contract.context}",
        f".od {scl}", f".od {sda}",
        "main:",
        "    ADDT  40",
        "    EMIT  BOTH, BOTH, BOTH      ; idle: both lines released",
        "loop:",
        "    WAITT                       ; tBUF after the last STOP has passed",
        "    POP   r3                    ; command",
        "    MOVI  r2, 0                 ; ACK bits",
        "    RDTIME r0",
        f"    ADDI  r0, {p['LEAD']}",
        "    SETT  r0",
        "    EMIT  SDA, 0, SDA           ; START",
        f"    ADDT  {p['HDSTA']}",
        "    EMIT  SCL, 0, SCL",
    ]
    body = []
    body += load_byte(field_to_r0(addr_hi, addr_lo), extra_bit=0)      # address + W
    body += ["CALL  byte", *ack]
    body += load_byte(field_to_r0(reg_hi, reg_lo))
    body += ["CALL  byte", *ack]
    body += [f"TSTI  r3, {1 << c['write_data_bit']}", "JZ    no_data"]
    body += load_byte(field_to_r0(dat_hi, dat_lo))
    body += ["CALL  byte", *ack]
    lines += ["    " + x for x in body]
    lines += ["no_data:", "    MOVI  r1, 0                 ; byte read: 0 when the command does not read",
              f"    TSTI  r3, {1 << c['read_bit']}", "    JZ    stop",
              "    ; repeated START: SDA released while SCL is low, SCL released, then SDA falls",
              "    WAITT", "    RDTIME r1", f"    ADDI  r1, {RA}", "    SETT  r1",
              f"    ADDT  {D}", "    EMIT  SDA, SDA, SDA", f"    ADDT  {L - D}", "    EMIT  SCL, SCL, SCL",
              "    WAITT", f"    ADDT  {TO}", "    WAITP SCL, SCL", "    JNZ   recover",
              "    RDTIME r1", f"    ADDI  r1, {p['SUSTA']}", "    SETT  r1", "    EMIT  SDA, 0, SDA",
              f"    ADDT  {p['HDSTA']}", "    EMIT  SCL, 0, SCL"]
    read = load_byte(field_to_r0(addr_hi, addr_lo), extra_bit=1)       # address + R
    read += ["CALL  byte", *ack, "MOVI  r0, 0x1FF", "SHL   r0, 23", "LDSH  r0",
             "CALL  byte", "GETI  r1", "SHR   r1, 1"]
    lines += ["    " + x for x in read]
    lines += ["stop:", "    SHL   r2, 8", "    OR    r2, r1", "    ; STOP: SDA low while SCL is low, SCL released, then SDA rises",
              "    WAITT", "    RDTIME r1", f"    ADDI  r1, {RA}", "    SETT  r1",
              f"    ADDT  {D}", "    EMIT  SDA, 0, SDA", f"    ADDT  {L - D}", "    EMIT  SCL, SCL, SCL",
              "    WAITT", f"    ADDT  {TO}", "    WAITP SCL, SCL", "    JNZ   recover",
              "    RDTIME r1", f"    ADDI  r1, {p['SUSTO']}", "    SETT  r1", "    EMIT  SDA, SDA, SDA",
              "    PUSH  r2", f"    ADDT  {p['TBUF']}", "    JMP   loop",
              "",
              "; One byte: nine clocks. sh holds the nine bits left-aligned; each clock drives",
              "; SDA from sh, releases SCL, waits for its rise and samples SDA into ish.",
              "byte:",
              "    LDLC  9",
              "    WAITT                       ; the last SCL fall has happened",
              "    RDTIME r1", f"    ADDI  r1, {RA}", "    SETT  r1",
              "clock:",
              f"    ADDT  {D}", "    EMITX SDA, MSB, SDA", f"    ADDT  {L - D}", "    EMIT  SCL, SCL, SCL",
              "    WAITT", f"    ADDT  {TO}", "    WAITP SCL, SCL", "    JNZ   recover",
              "    RDTIME r1", f"    ADDI  r1, {S}", "    SETT  r1", f"    SAMPLE {sda}, MSB",
              f"    ADDT  {H - S}", "    EMIT  SCL, 0, SCL", "    DJNZ  clock", "    RET",
              "",
              "recover:",
              f"    IRQ   {contract.irq:#04x}", "    RDTIME r1", f"    ADDI  r1, {p['REC']}", "    SETT  r1",
              "    EMIT  BOTH, BOTH, BOTH", "    HALT", ""]
    return "\n".join(lines)


def build(contract, p):
    image = assemble(source(contract, p), name="contract_i2c.asm")
    certs = certify(image)
    return image, certs


def compile_contract(contract, budget=12, respect_peer=True) -> Result:
    t = contract.ticks
    to, why = timeout_ticks(contract)
    if to is None:
        return Result("BOUND", why)
    reasons = static_bounds(contract, to)
    if reasons:
        return Result("BOUND", "; ".join(reasons), {"TO": to})
    rows = parameter_floor(contract, respect_peer)
    if "controller.t_period_max" in contract.rules:
        # Unstretched, a clock's release deadline d is followed by the first WAITP test in
        # slot(d) + 8, up to d + 11, so the wire is high for H + 16 to H + 19 ticks; some
        # arrival phase reaches H + 19. The bit period is then L + H + 16 .. L + H + 19.
        limit = t("controller.t_period_max")
        fits = [r for r in rows if r["L"] + r["H"] + UNSTRETCHED_WORST <= limit]
        if not fits:
            best = min(rows, key=lambda r: (r["L"] + r["H"], r["D"]))
            worst = best["L"] + best["H"] + UNSTRETCHED_WORST
            return Result("BOUND", (
                f"the shortest worst-case unstretched bit period in this template is {worst} ticks "
                f"({worst * contract.tick_ns} ns), at D={best['D']}, L={best['L']}, H={best['H']}; "
                f"controller.t_period_max allows {limit} ticks. L >= {best['L']} comes from the contract's low "
                f"time and the target's data-valid time; H >= {MIN_H} so that the SAMPLE and the SCL fall are "
                f"admitted after the RDTIME; and the high phase adds {UNSTRETCHED_WORST} ticks for the 4-tick "
                f"wait slots, the {SYNC}-cycle synchroniser and the 8 ticks from the wait to RDTIME"),
                {"floor": best, "TO": to})
        rows = fits
    candidates = sorted(rows, key=lambda r: (r["period"], r["D"]))
    tried = 0
    for slack in range(budget):
        row = candidates[0] if slack == 0 else candidates[min(slack, len(candidates) - 1)]
        tried += 1
        p = {"D": row["D"], "L": row["L"] + slack, "S": row["S"] + slack, "H": row["H"] + slack,
             "RA": max(MIN_RA_PLUS_D - row["D"], 1) + slack, "TO": to,
             "LEAD": MIN_ANCHOR + slack, "HDSTA": t("controller.t_hd_sta"),
             "SUSTA": max(MIN_ANCHOR, t("controller.t_su_sta") - RISE_TO_FALL_EXTRA) + slack,
             "SUSTO": max(MIN_ANCHOR, t("controller.t_su_sto") - RISE_TO_FALL_EXTRA) + slack,
             "TBUF": t("controller.t_buf"), "REC": 14}
        try:
            image, certs = build(contract, p)
        except Exception as error:          # an assembler refusal is a finding, not a crash
            return Result("BOUND", f"the template does not assemble for {p}: {error}", p, candidates_tried=tried)
        if certs and all(c.status == "CHECKED" for c in certs):
            return Result("PASS", "escert CHECKED", p, source(contract, p), image, str(certs[0]),
                          {"words": image.used_words, "page_words": 256, "registers": "r0-r3",
                           "min_lead": certs[0].min_lead, "event_sites": certs[0].events,
                           "period_ticks": p["L"] + p["H"] + RISE_TO_FALL_EXTRA}, tried)
    return Result("TIMEOUT", f"no candidate certified within {budget} tries", candidates_tried=tried)
