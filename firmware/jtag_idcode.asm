; JTAG controller in firmware: reset the TAP, walk to Shift-DR, read the 32-bit IDCODE,
; return to Run-Test/Idle (IEEE 1149.1). Another bus the design never names.
; Context 2; TCK pin 4, TMS pin 5, TDI pin 6 (push-pull outputs), TDO pin 7 (input).
; TCK = TCK_KHZ (625 kHz: 40 ticks at 25 MHz). Host: POP anything; the chip PUSHes the
; IDCODE.
;
; TMS changes with falling TCK during the scan. At the beginning of a request it is
; prepared during the idle low phase. TDI stays low. TDO is sampled one tick before
; rising TCK, where the target samples TMS and TDI.

.default CTX, 2
.default TCK_PIN, 4
.default TMS_PIN, 5
.default TDI_PIN, 6
.default TDO_PIN, 7
.equ TCK, 1 << TCK_PIN
.equ TMS, 1 << TMS_PIN
.equ TDI, 1 << TDI_PIN
.default CLK_KHZ, 25000
.default TCK_KHZ, 625
.equ H, (CLK_KHZ + 2 * TCK_KHZ - 1) // (2 * TCK_KHZ)   ; rounded up: TCK never above TCK_KHZ
.assert H >= 14, the seven instructions per shift need at least 28 ticks per TCK

.entry CTX, main
.own TCK_PIN, CTX
.own TMS_PIN, CTX
.own TDI_PIN, CTX

main:
    ADDT  12
    EMIT  TCK | TMS | TDI, 0, TCK | TMS | TDI       ; TCK low, TMS 0, TDI 0
next:
    POP   r0
    RDTIME r1
    ADDI  r1, 40
    SETT  r1
    ; ---- TMS = 1,1,1,1,1 (Test-Logic-Reset), 0 (Idle), 1 (Select-DR), 0 (Capture), 0 (Shift)
    LDLC  5
reset:
    EMIT  TCK | TMS, TMS, TCK | TMS
    ADDT  H
    EMIT  TCK, TCK, TCK
    ADDT  H
    DJNZ  reset
    EMIT  TCK | TMS, 0, TCK | TMS   ; Run-Test/Idle
    ADDT  H
    EMIT  TCK, TCK, TCK
    ADDT  H
    EMIT  TCK | TMS, TMS, TCK | TMS ; Select-DR
    ADDT  H
    EMIT  TCK, TCK, TCK
    ADDT  H
    LDLC  2
enter_shift:
    EMIT  TCK | TMS, 0, TCK | TMS   ; Capture-DR, then Shift-DR
    ADDT  H
    EMIT  TCK, TCK, TCK
    ADDT  H
    DJNZ  enter_shift
    ; ---- Shift-DR: 32 bits, TMS 0 except the last (to Exit1-DR); TDI 0; sample TDO
    LDLC  31
shift:
    EMIT  TCK, 0, TCK
    ADDT  H - 1
    SAMPLE TDO_PIN, LSB             ; T + H - 1: TDO (LSB first: IDCODE bit 0 first)
    ADDT  1
    EMIT  TCK, TCK, TCK
    ADDT  H
    DJNZ  shift
    EMIT  TCK | TMS, TMS, TCK | TMS ; last bit: TMS 1 to leave Shift-DR
    ADDT  H - 1
    SAMPLE TDO_PIN, LSB
    ADDT  1
    EMIT  TCK, TCK, TCK
    ADDT  H
    ; ---- TMS 1 (Update-DR), 0 (Idle)
    EMIT  TCK, 0, TCK
    ADDT  H
    EMIT  TCK, TCK, TCK
    ADDT  H
    EMIT  TCK | TMS, 0, TCK | TMS   ; same falling edge moves TMS low
    ADDT  H
    EMIT  TCK, TCK, TCK
    ADDT  H
    EMIT  TCK, 0, TCK
    WAITT                           ; drain the queue before the next RDTIME re-anchors:
    GETI  r0                        ; a new request must not start under queued events
    PUSH  r0
    JMP   next
