; PS/2 device (keyboard side) in firmware: the chip GENERATES the clock - a role
; reversal of the usual host-clocked buses - and computes odd parity on-chip.
; Context 1; CLK on pin 4, DATA on pin 5, both open-drain (value 1 = release).
; Sources: IBM PS/2 Hardware Interface Technical Reference, Common Interfaces (84F9735,
; Oct 1990; Keyboard/Auxiliary Device Controller pages of September 1991), System
; Receiving Data and Figure 8; IBM Keyboards (101- and 102-Key), October 1990, Data Output.
;
; Host: POP a scancode byte; the chip waits for the bus to be idle, sends start, 8 data
; bits LSB first, odd parity and stop at 12.5 kHz, and PUSHes 1.
;  * Idle: CLK high for 50 us without a break (the host may inhibit up to T5 = 50 us after
;    clock 11 and still stop the next byte), and DATA high at the end of it: DATA low is
;    the host's request to send, and this device takes no commands, so it waits until the
;    host gives up (Data Output: it sends only when both lines are high).
;  * Per bit, from its slot start T: DATA at T (the middle of a CLK-high phase), CLK low
;    at T + 20 us (T1 = 20, 5 to 25), CLK released at T + 60 us; next bit at T + 80 us (T3 =
;    T4 = 40 us, 30 to 50; T2 = 20 us after the rise). EMITX picks DATA from the frame word.
;  * Line contention: 5 us after each of the first 10 clocks rises (every 80 us; the device
;    must look at least every 100 us, and once at least 5 us after the 10th clock) CLK must
;    read high. Low is the host terminating the byte: both lines are let go and the byte is
;    sent again from the start once the bus is idle. After the 10th clock the byte is
;    completed (the host must take it). The host could also ask for the byte again with a
;    Resend command, which this device does not read.

.default CTX, 1
.default CLK_PIN, 4
.default DATA_PIN, 5
.equ CLKM, 1 << CLK_PIN
.equ DATM, 1 << DATA_PIN
.default CLK_KHZ, 25000
.assert CLK_KHZ >= 1738, a clock of 1738 kHz or more for a CHECKED certificate
.assert (CLK_KHZ < 1750) | (CLK_KHZ > 1762), clock excluded by the timing certificate
.assert (CLK_KHZ < 1800) | (CLK_KHZ > 1812), clock excluded by the timing certificate
.equ HALFB, 20 * CLK_KHZ // 1000 ; 20 us
.equ LOWB, 40 * CLK_KHZ // 1000  ; 40 us
.equ BITT, 80 * CLK_KHZ // 1000  ; 80 us
.equ IDLE, 50 * CLK_KHZ // 1000  ; 50 us
.equ CHK, 5 * CLK_KHZ // 1000    ; 5 us: CLK read this long after its release
.equ LAT, 16                     ; RDTIME..EMIT is 12 ticks: deadline lead 4

.entry CTX, main
.own CLK_PIN, CTX
.own DATA_PIN, CTX
.od CLK_PIN
.od DATA_PIN

main:
    ADDT  12
    EMIT  CLKM | DATM, CLKM | DATM, CLKM | DATM    ; release both
next:
    POP   r0                     ; scancode
    MOV   r1, r0                 ; odd parity: fold the byte to one bit
    MOV   r2, r1
    SHR   r2, 4
    XOR   r1, r2
    MOV   r2, r1
    SHR   r2, 2
    XOR   r1, r2
    MOV   r2, r1
    SHR   r2, 1
    XOR   r1, r2                 ; r1[0] = XOR of the data bits
    MOVI  r2, 1
    AND   r1, r2
    XOR   r1, r2                 ; parity bit: 1 when the data has an even number of 1s
    SHL   r1, 9
    MOVI  r2, 0xFF
    AND   r0, r2
    SHL   r0, 1                  ; data at [8:1], start (0) at [0]
    OR    r0, r1
    MOVI  r2, 0x400              ; stop (1) at [10]
    OR    r0, r2
again:
    LDSH  r0                     ; sh = 11-bit frame, sent LSB first
idle:
    WAITP CLKM, CLKM             ; the PC is not inhibiting
    JNZ   idle
    RDTIME r1
    ADDI  r1, IDLE
    SETT  r1
    WAITP CLKM, 0                ; and does not for 50 us (a PC inhibits after a frame,
    JZ    idle                   ; and a byte may be queued behind it: F0h, then the key)
    GETP  r1                     ; DATA high too: low is a request to send
    TSTI  r1, DATM
    JZ    idle
    ADDT  40
    LDLC  10
bit:
    EMITX DATM, LSB, DATM        ; T: DATA = frame bit
    ADDT  HALFB
    EMIT  CLKM, 0, CLKM          ; T + 20 us: CLK low (host samples)
    ADDT  LOWB
    EMIT  CLKM, CLKM, CLKM       ; T + 60 us: CLK released
    ADDT  CHK
    WAITT
    GETP  r1                     ; CLK high 5 us after its release, or the host holds it
    TSTI  r1, CLKM
    JZ    contend
    ADDT  BITT - HALFB - LOWB - CHK
    DJNZ  bit
    EMITX DATM, LSB, DATM        ; the stop bit, clock 11: no check after it
    ADDT  HALFB
    EMIT  CLKM, 0, CLKM
    ADDT  LOWB
    EMIT  CLKM, CLKM, CLKM
    ADDT  BITT - HALFB - LOWB
    EMIT  DATM, DATM, DATM       ; DATA released after the stop bit
    ADDT  50 * CLK_KHZ // 1000   ; then >= 50 us idle before the next frame, and wait
    WAITT                        ; for it: the loop ran ahead of real time, and a new
    MOVI  r0, 1                  ; frame must not start under the queued old one
    PUSH  r0
    JMP   next
contend:                         ; line contention: let both lines go at once, then send
    RDTIME r1                    ; the byte again from the start
    ADDI  r1, LAT
    SETT  r1
    EMIT  CLKM | DATM, CLKM | DATM, CLKM | DATM
    JMP   again
