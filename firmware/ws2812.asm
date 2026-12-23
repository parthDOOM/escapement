; WS2812B LED chain driver - a protocol the chip was never designed for, in firmware.
; Context 3, data on pin 0 (push-pull). Timing from WorldSemi's current WS2812B datasheet
; (V5 of 2019 to V6 of 2025, the same Data Transfer Time table): T0H 220-380 ns, T1H, T0L
; and T1L 580-1000 ns each, reset (RES) above 280 us. The table is tight, and allows a 1
; at half the bit (T1H = T1L); a decoder that tells a 1 by a high over half the period,
; as sigrok's rgb_led_ws281x does, needs T1H above T1L. Both hold here, every limit 25 ns
; away: T0H 355, T0L 975, T1L 605 and T1H 725 ns (a 1,330 ns bit). Each of T0H, T0L and
; T1L is rounded to the nearest tick on its own (at most 23 ns off at the 22.1 MHz floor
; below), and the bit and T1H follow from them, so T1H stays at least 29 ns over T1L at
; any clock: at 25 MHz 9, 24 and 15 ticks (360, 960, 600 ns; T1H 720), at 50 MHz 18, 49
; and 30. (The 2013 WS2812B table, T0H 0.4 and T1L 0.45 us +/- 150 ns, was met until
; 3.4; its T1L, 300-600 ns, and the current 580-1000 cannot both be met.)
;
; One data bit = three events: rise at T, the DATA BIT ITSELF at T+T0H (EMITX: a 1
; keeps the line high, a 0 drops it), forced low at T+T1H. The pulse width is chosen
; by the data with no branch. The loop is 7 instructions (28 ticks) per bit (33 ticks
; at 25 MHz).
; If the firmware ever fell behind, admission would reject the late edge and fault
; the context: a visible error instead of a silently corrupted LED colour.
;
; Host protocol: POP start colour (GRB in [23:0]), POP per-LED colour step,
; POP LED count; drives the chain, holds the line low >= 300 us (latch), PUSHes 1. A count
; of 0 drives no LED: the latch and the reply alone.

.default CTX, 3              ; module parameters
.default PIN, 0
.default CLK_KHZ, 25000
.equ D, 1 << PIN
.equ T0H, (355 * CLK_KHZ + 500000) // 1000000    ; 355 ns
.equ T0L, (975 * CLK_KHZ + 500000) // 1000000    ; 975 ns
.equ T1L, (605 * CLK_KHZ + 500000) // 1000000    ; 605 ns
.equ PER, T0H + T0L                              ; 1,330 ns
.equ T1H, PER - T1L                              ; 725 ns
.equ LATCH, (300 * CLK_KHZ + 999) // 1000        ; 300 us, rounded up (RES > 280 us)
.assert PER >= 30, 28 ticks a bit plus the work between LEDs: escert certifies from PER 30 (CLK_KHZ >= 22052)

.entry CTX, main
.own   PIN, CTX

main:
    ADDT  20
    EMIT  D, 0, D            ; line low (idle / reset)
frame:
    POP   r1                 ; colour
    POP   r2                 ; step
    POP   r3                 ; count
    RDTIME r0
    ADDI  r0, 40
    SETT  r0
    CMPI  r3, 0
    JZ    latch
led:
    MOV   r0, r1
    SHL   r0, 8              ; GRB to bits 31:8, MSB (G7) first
    LDSH  r0
    LDLC  24
bit:
    EMIT  D, D, D            ; T     rise
    ADDT  T0H
    EMITX D, MSB, D          ; T+T0H stay high for a 1, fall for a 0
    ADDT  T1H - T0H
    EMIT  D, 0, D            ; T+T1H fall
    ADDT  PER - T1H          ; next bit at T+PER
    DJNZ  bit
    ADD   r1, r2             ; next LED colour
    MOVI  r0, 1
    SUB   r3, r0
    JNZ   led
latch:
    ADDT  LATCH              ; >= 300 us low: latch
    WAITT
    MOVI  r0, 1
    PUSH  r0
    JMP   frame
