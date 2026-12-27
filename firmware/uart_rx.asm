; UART RX, 8N1, BAUD (115200) at CLK_KHZ (25 MHz: 217 ticks/bit). Context 1, RX on pin 1.
; Each received byte is PUSHed to the host mailbox; a missing stop bit raises IRQ 0xFE
; (the byte is still pushed, with bit 8 set).
;
; What it must accept is ITU-T V.14 (03/93): a sender's rate within +1% to -2.5% of
; nominal (the basic range, sec. 3), each character a start element, the data and a stop
; element that may arrive shortened by up to 12.5% (sec. 7.2), and characters back to
; back or with any gap between them (sec. 4). From 30 ticks per bit (the floor below) it
; reads every gap at those corners; from 71 also V.14's extended range (+2.3%, stops 25%
; short), which below that loses some bytes sent back to back (sw/tests/test_firmware.py
; sweeps both).
;
; The start edge is found with WAITP (quantised to the 4-tick slot plus the 2-tick
; synchroniser: the edge happened 2..5 ticks before the observing commit). The bits are
; then captured by SAMPLE events at exact ticks, each at its own nearest tick from the
; edge, (k + 1.5) bits, so no rounding error builds up over the character (a step of one
; rounded bit was up to 4.75 ticks off at the stop bit, a slow sender's corner). The edge
; is taken as observed - 4 (the mean lag, 3.5, rounded to the early side), and 2 ticks are
; added back, because a SAMPLE too reads the pin as it was 2 ticks before its deadline. So
; over the edge's four slot phases the pin is read -2..+1 ticks off, plus under half a tick
; for the rounding of (k + 1.5) bits (sw/tests/test_firmware.py measures it). The edge time
; comes from RDTIME, which commits two slots (8 ticks) after the WAITP, the JNZ between them.
;
; The stop bit is read an eighth of a bit and 2 ticks before its centre: a fast sender's shortened
; stop ends 0.28 bits after the centre (basic range) and the next start edge may follow at
; once, while a slow sender's stop starts 0.27 bits before it. The byte is checked and
; pushed straight after (GETI, JZ, PUSH) and the line watched again in the fourth slot
; after the stop's sample, so there is no window after which a start edge is seen late;
; only the idle wait's timeout, every 0.67 s, leaves two slots unwatched. An earlier
; version pushed each byte during the next one, watched the line for 2.5 bits and then
; took 16 ticks to push and wait again: a start edge in those ticks was seen late, and
; from its floor of 28 ticks per bit it lost bytes 2 to 2.8 idle bits apart even from an
; exact sender.
; Found on a real STM32's continuous output (sw/tests/test_real_devices.py): the version
; before that pushed first and missed back-to-back bytes below about 100 ticks per bit.

.default CTX, 1              ; module parameters
.default RX_PIN, 1
.equ RX,     1 << RX_PIN
.default CLK_KHZ, 25000
.default BAUD, 115200
.default WAKE, 0xFFFFFF            ; the idle wait's timeout (0.67 s at 25 MHz)
.equ BIT,    (CLK_KHZ * 1000 + BAUD // 2) // BAUD
.default STOPE, BIT // 8 + 2       ; the stop bit is read this much before its centre
; Each sample at its own nearest tick from the start edge, (k + 1.5) bits: no rounding
; error builds up over the character
.equ C0,     (3 * CLK_KHZ * 1000 + BAUD) // (2 * BAUD)
.equ C1,     (5 * CLK_KHZ * 1000 + BAUD) // (2 * BAUD)
.equ C2,     (7 * CLK_KHZ * 1000 + BAUD) // (2 * BAUD)
.equ C3,     (9 * CLK_KHZ * 1000 + BAUD) // (2 * BAUD)
.equ C4,     (11 * CLK_KHZ * 1000 + BAUD) // (2 * BAUD)
.equ C5,     (13 * CLK_KHZ * 1000 + BAUD) // (2 * BAUD)
.equ C6,     (15 * CLK_KHZ * 1000 + BAUD) // (2 * BAUD)
.equ C7,     (17 * CLK_KHZ * 1000 + BAUD) // (2 * BAUD)
.equ C8,     (19 * CLK_KHZ * 1000 + BAUD) // (2 * BAUD)
.equ FIRST,  C0 - 4 + 2            ; 1.5 bits after the edge: its lag and the sample's (above)
.assert BIT >= 30, "uart_rx reads every gap in V.14's basic range from 30 ticks per bit"

.entry CTX, main

main:
    MOVI  r3, 0x0100           ; framing-error flag value
    RDTIME r1
    SETT  r1
    JMP   rearm
ferr:                          ; no stop bit: flag the byte, raise IRQ, push it
    XOR   r0, r3
    IRQ   0xFE
    PUSH  r0
rearm:
    ADDT  WAKE                 ; a long timeout from the last deadline
    WAITP RX, 0                ; wait for the line to go low (start bit)
    JNZ   rearm                ; timeout: keep waiting
    RDTIME r1
start:
    ADDI  r1, FIRST - 8        ; RDTIME commits two slots (8 ticks) after the WAITP
    SETT  r1                   ; the centre of data bit 0 reaches the chip at tmr
    SAMPLE RX_PIN, LSB         ; exact-tick samples, shifted in LSB-first
    ADDT  C1 - C0
    SAMPLE RX_PIN, LSB
    ADDT  C2 - C1
    SAMPLE RX_PIN, LSB
    ADDT  C3 - C2
    SAMPLE RX_PIN, LSB
    ADDT  C4 - C3
    SAMPLE RX_PIN, LSB
    ADDT  C5 - C4
    SAMPLE RX_PIN, LSB
    ADDT  C6 - C5
    SAMPLE RX_PIN, LSB
    ADDT  C7 - C6
    SAMPLE RX_PIN, LSB         ; data bit 7
    ADDT  C8 - C7 - STOPE
    GETI  r0                   ; the data, at bit 7's centre: ish[31:24]
    SAMPLE RX_PIN, MSB         ; the stop bit: ish[0]
    SHR   r0, 24
    ADDT  WAKE                 ; the timeout of the wait after this byte
    GETI  r2                   ; the stop bit; Z: it is missing
    JZ    ferr
    PUSH  r0
    WAITP RX, 0                ; the next start bit, the fourth slot after the stop's sample
    JNZ   rearm
    RDTIME r1                  ; as after rearm: two slots after the WAITP
    JMP   start
