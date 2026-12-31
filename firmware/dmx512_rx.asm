; DMX512 receiver: the chip reads a DMX512-A line and keeps the universe in the tape, laid out as
; dmx512_tx.asm sends it. Reference: ANSI E1.11-2024 (DMX512-A), as this repository reads it
; (sw/escmodels/dmx.py): a slot is a start bit, 8 data bits LSB first and two stop bits at
; 250 kbit/s (Table 5); Table 7, what a receiver must accept: a bit of 3.92 to 4.08 us, a
; BREAK of 88 us to under 1 s, a MARK AFTER BREAK of 8 us to under 1 s, any mark between
; slots under 1 s; a packet holds at most 513 slots, the START Code and 512 data slots (8.1);
; a receiver that finds a framing error discards that slot and every later slot of the packet
; (9.1).
;
; Each slot is read as uart_rx.asm reads a character: WAITP finds the start bit's leading edge,
; SAMPLE events take the start bit, the 8 data bits and the first stop bit at their centres,
; each at its own nearest tick from the edge. A stop bit sampled low is a framing error or the
; start of a BREAK: if the line is still low 87 us after the edge it is a BREAK, and the MARK
; AFTER BREAK that follows must last 7 us; else it is a framing error, and the rest of the
; packet is discarded. Table 7's minimums are 88 and 8 us: the program takes a little less, so
; that a BREAK or MAB at the minimum is taken whatever the few ticks it takes to see an edge
; (found by the cases: a BREAK of 88.5 us and a MAB of 8.5 us together were refused when the
; MAB was timed from a rise seen late). Slots are taken only after a good BREAK and MAB. The
; slots of a last part word go to the tape while the BREAK is still being timed, and the last
; packet is reported while the MAB runs.
;
; Slots may follow each other with no mark between them, so a slot's work, from the first stop
; bit's centre to the next wait for a start bit, fits the 1.5 bits (6 us) before the next start
; bit can come: 28 instructions at most, which needs a clock of 20 MHz.
;
; Tape: a packet with the NULL START Code (0, dimmer levels) is stored from word TAPE on, four
; slots a word, the lowest slot in the low byte: the START Code in word TAPE's low byte, data
; slot n in byte (n mod 4) of word TAPE + n / 4, as dmx512_tx.asm sends them: a whole universe,
; 513 slots, in 129 words (dmx512_tx.asm sends the first 512 of them). A packet with another
; START Code is counted, not stored. After a packet that ends within a word, the word's other slots
; (three at most) read 0; the words after it keep what an earlier, longer packet left.
;
; Host (mailbox, context CTX): from the program, one word a packet, once the next BREAK ends
; it: [7:0] the START Code, [25:16] the slots taken (the START Code among them, 513 at most),
; [31] set if a framing error cut the packet short (the slots after it were discarded).
; If the host's mailbox is still full then, the program waits for it, and the packet that
; begins meanwhile is not taken: its middle would be read as a packet's start.
;
; Registers: r0 the slot, scratch; r1 four slots, each new one in at the top; r2 the START Code
; [7:0], [8] taking slots, [9] cut short; r3 the slots taken.

.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_RX, 0
.default TAPE, 0                         ; 129 words
.equ RX, 1 << PIN_RX
.equ WAKE, 0xFFFFFF                      ; a wait for an edge, renewed (0.67 s at 25 MHz)
; the samples at (k + 0.5) bits from the edge, k = 0 (the start bit) to 9 (the first stop
; bit), each at its own nearest tick: (2k + 1) * 2 us
.equ C0, (1 * 2 * CLK_KHZ + 500) // 1000
.equ C1, (3 * 2 * CLK_KHZ + 500) // 1000
.equ C2, (5 * 2 * CLK_KHZ + 500) // 1000
.equ C3, (7 * 2 * CLK_KHZ + 500) // 1000
.equ C4, (9 * 2 * CLK_KHZ + 500) // 1000
.equ C5, (11 * 2 * CLK_KHZ + 500) // 1000
.equ C6, (13 * 2 * CLK_KHZ + 500) // 1000
.equ C7, (15 * 2 * CLK_KHZ + 500) // 1000
.equ C8, (17 * 2 * CLK_KHZ + 500) // 1000
.equ C9, (19 * 2 * CLK_KHZ + 500) // 1000
.equ BRK, (87 * CLK_KHZ + 999) // 1000   ; 87 us: a BREAK of 88 taken whatever the delay in seeing its edge
.equ MAB, (7 * CLK_KHZ + 999) // 1000    ; 7 us: a MAB of 8 likewise
.equ LAG, 12                             ; the edge, ticks before the RDTIME after its WAITP
.equ WBEFORE, (TAPE + 255) % 256         ; the tape word before TAPE + n (8-bit wrap)
.assert CLK_KHZ >= 20000, "a slot's work (28 instructions) inside the 6 us before the next start bit"

.entry CTX, main
.tape  TAPE, 0

main:
    MOVI  r2, 0                          ; no packet yet
    MOVI  r3, 0
    RDTIME r0
    SETT  r0
next:
    ADDT  WAKE
wait:
    WAITP RX, 0                          ; a start bit (or a BREAK)
    JNZ   next                           ; none for a while: wait again
    RDTIME r0                            ; the edge was LAG ticks before
    ADDI  r0, C0 - LAG
    SETT  r0
    SAMPLE PIN_RX, LSB                   ; the start bit
    ADDT  C1 - C0
    SAMPLE PIN_RX, LSB
    ADDT  C2 - C1
    SAMPLE PIN_RX, LSB
    ADDT  C3 - C2
    SAMPLE PIN_RX, LSB
    ADDT  C4 - C3
    SAMPLE PIN_RX, LSB
    ADDT  C5 - C4
    SAMPLE PIN_RX, LSB
    ADDT  C6 - C5
    SAMPLE PIN_RX, LSB
    ADDT  C7 - C6
    SAMPLE PIN_RX, LSB
    ADDT  C8 - C7
    SAMPLE PIN_RX, LSB                   ; data bit 7
    ADDT  C9 - C8
    SAMPLE PIN_RX, LSB                   ; the first stop bit
    WAITT
    GETI  r0                             ; ish[31:22]: start, 8 data, stop
    SHR   r0, 22
    TSTI  r0, 1
    JNZ   next                           ; the start bit was not low: a glitch
    TSTI  r0, 0x200
    JZ    low                            ; the stop bit low
    TSTI  r2, 0x200
    JNZ   next                           ; the rest of the packet is discarded
    TSTI  r2, 0x100
    JZ    next                           ; no packet
    CMPI  r3, 513
    JNC   next                           ; 513 slots already
    SHR   r0, 1
    SHL   r0, 24                         ; the slot, in r0[31:24]
    SHR   r1, 8
    OR    r1, r0
    CMPI  r3, 0
    JNZ   count
    SHR   r0, 24                         ; the START Code
    OR    r2, r0
count:
    ADDI  r3, 1
    TSTI  r3, 3
    JNZ   next                           ; not a word's fourth slot
    TSTI  r2, 0xFF
    JNZ   next                           ; another START Code: not stored
    MOV   r0, r3
    SHR   r0, 2
    STT   r1, r0, WBEFORE                ; word TAPE + count / 4 - 1
    JMP   next

low:                                     ; the stop bit low: a BREAK, or a framing error. Either
    CMPI  r2, 0x100                      ; way the packet ends: slots of a word not yet stored?
    JNZ   timed                          ; (only while taking slots, with the NULL START Code)
    MOV   r0, r3
    SHL   r0, 30
    SHR   r0, 30
    JZ    timed
fill:
    SHR   r1, 8                          ; down to the low bytes
    ADDI  r0, 1
    CMPI  r0, 4
    JNZ   fill
    MOV   r0, r3
    SHR   r0, 2
    STT   r1, r0, TAPE                   ; word TAPE + count / 4
timed:
    ADDT  BRK - C9                       ; 87 us from the edge
    WAITP RX, RX                         ; high again before then?
    JNZ   brk
    TSTI  r2, 0x100                      ; a framing error (or a low too short for a BREAK):
    JZ    next                           ; the rest of the packet is discarded
    MOVI  r0, 0x200
    OR    r2, r0
    JMP   next
brk:                                     ; a BREAK: wait for its end first, then the MAB runs
    ADDT  WAKE                           ; while the last packet is reported
bend:
    WAITP RX, RX                         ; the BREAK's end
    JNZ   brk
    RDTIME r0                            ; the rise was LAG ticks before
    SETT  r0
    ADDT  MAB - LAG                      ; the MAB's end, from the rise
    TSTI  r2, 0x100
    JZ    fresh                          ; no packet to report
    MOV   r0, r3                         ; [25:16] the count
    SHL   r0, 16
    MOV   r1, r2                         ; [7:0] the START Code
    SHL   r1, 24
    SHR   r1, 24
    OR    r0, r1
    TSTI  r2, 0x200
    JZ    say
    MOVI  r1, 0                          ; [31] cut short
    MOVHI r1, 0x8000
    OR    r0, r1
say:
    TXREADY
    JZ    slow                           ; the host's mailbox is full
    PUSH  r0
fresh:
    MOVI  r2, 0                          ; a new packet, if the MAB is long enough
    MOVI  r3, 0
    MOVI  r1, 0
    WAITP RX, 0                          ; a start bit before the MAB's end?
    JZ    next                           ; yes: no packet
    MOVI  r2, 0x100                      ; taking slots
    JMP   next
slow:
    PUSH  r0                             ; this waits, perhaps into the next packet:
    MOVI  r2, 0                          ; no slots until another BREAK
    MOVI  r3, 0
    MOVI  r1, 0
    JMP   next
