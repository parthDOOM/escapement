; HDLC framing, bit-synchronous, both ways: a sender and a receiver on a synchronous link, each
; side clocking its own data. Reference: RFC 1662, "PPP in HDLC-like Framing" (STD 51, July
; 1994), the HDLC framing of ISO 3309 as the Internet uses it: a frame is delimited by the flag
; 01111110 (3.1); a 0 is inserted after every five contiguous 1s, the FCS's included, and the
; receiver drops it (5.2); a frame that ends in more than six 1s (an abort), or is under 4
; octets, is discarded (5.3); flags fill the time between frames (5.4); octets go least
; significant bit first (5.5); the FCS is CRC-16 x^16 + x^12 + x^5 + 1, from 0xFFFF, sent
; complemented, low octet first, and a good frame leaves 0xF0B8 (3.1, appendix C).
;
; The sender (context CTX_TX) drives TXC and TXD: each bit a period of 2H ticks that starts
; with TXC falling at T, TXD at T + 1, TXC rising at T + H, where the far end samples it. It
; sends flags until the host gives a byte, then the frame and its FCS, then flags again. The
; FCS is taken a byte at a time (the crc8 routine, a nibble at a time from a table in the tape) before the byte's bits go out. If the host
; has no byte ready when the frame needs its next one, the sender aborts the frame (eight 1s,
; then flags), says so, and drops the rest of that frame's bytes: to the one marked last, or to
; one marked first, if the host has given the frame up.
;
; The receiver (context CTX_RX) follows RXC from the far end and reads RXD after each rising
; edge (the far end changes it while RXC is low). It counts 1s: a 0 after five is dropped, a 0
; after six is a flag, a seventh 1 an abort. Each byte is passed to the host as it completes,
; the FCS's two among them; at the closing flag a status word says what the frame was. After
; an abort it waits for a flag.
;
; Host, the sender's mailbox: to it, one word a byte, [7:0] the byte, [8] set on the frame's
; last, [9] set on its first (needed only after a frame the host did not finish). The sender counts its frames in the tape (TAPE + 1 sent, TAPE + 2 aborted because the
; host was late), which the host reads over its link: it never waits on the host to report.
; Host, the receiver's mailbox: from it, [7:0] each byte in turn, then a status word, the
; frame's byte count (FCS included) in [15:0] and in [31:24]: 1 good, 2 FCS wrong, 3 aborted,
; 4 not a whole number of octets, 5 under 4 octets. A good frame's last two bytes are its FCS.
;
; The receiver keeps up while its slowest bit (a byte's last, with its FCS step: 42
; instructions from the rising edge to the next wait) takes less than a bit period; the
; assertion below asks for 50 instructions' time, 200 ticks.
;
; Registers, both contexts: r1 the FCS, r2 the count of 1s, r3 scratch (crc8's byte); r0 the
; sender's byte, the receiver's bits (a marker bit walks down from bit 15 as bits come in at
; bit 15; at bit 7 a byte is complete; r0 = 0 while it waits for a flag). Tape: TAPE the
; receiver's byte count, TAPE + 1 and + 2 the sender's frames sent and aborted; TABLE the
; FCS's 16-entry table.

.default CTX_TX, 0
.default CTX_RX, 1
.default CLK_KHZ, 25000
.default BAUD, 64000                     ; the sender's bit rate
.default PIN_TXC, 0
.default PIN_TXD, 1
.default PIN_RXC, 2
.default PIN_RXD, 3
.default RX_BAUD, BAUD                   ; the fastest rate the receiver is to take
.default TAPE, 0xD0
.default TABLE, 0xC0                     ; 16 tape words
.equ H, (CLK_KHZ * 1000 + 2 * BAUD - 1) // (2 * BAUD)   ; half a bit, ticks (rounded up)
.equ TXC, 1 << PIN_TXC
.equ TXD, 1 << PIN_TXD
.equ RXC, 1 << PIN_RXC
.equ WAKE, 0xFFFFFF                      ; the receiver's wait for an edge, renewed
.assert H >= 39, "the sender needs a half bit of 39 ticks or more (escert refutes 38): 320 kbit/s at 25 MHz"
.assert CLK_KHZ * 1000 // RX_BAUD >= 200, "the receiver needs 50 instructions (200 ticks) a bit"

.entry CTX_TX, tx
.entry CTX_RX, rx
.own   PIN_TXC, CTX_TX
.own   PIN_TXD, CTX_TX
.tape  TAPE, 0
.tape  TAPE + 1, 0
.tape  TAPE + 2, 0
; the FCS's table: entry i is i stepped through four bits of x^16 + x^12 + x^5 + 1 (0x8408)
.tape  TABLE + 0, 0x0000
.tape  TABLE + 1, 0x1081
.tape  TABLE + 2, 0x2102
.tape  TABLE + 3, 0x3183
.tape  TABLE + 4, 0x4204
.tape  TABLE + 5, 0x5285
.tape  TABLE + 6, 0x6306
.tape  TABLE + 7, 0x7387
.tape  TABLE + 8, 0x8408
.tape  TABLE + 9, 0x9489
.tape  TABLE + 10, 0xA50A
.tape  TABLE + 11, 0xB58B
.tape  TABLE + 12, 0xC60C
.tape  TABLE + 13, 0xD68D
.tape  TABLE + 14, 0xE70E
.tape  TABLE + 15, 0xF78F

; ------------------------------------------------------------------ the sender
tx:
    ADDT  40
    EMIT  TXC | TXD, TXD, TXC | TXD      ; TXC low, TXD high
    ADDT  H
txflag:
    MOVI  r0, 0x7E
    LDSH  r0
    LDLC  8
tfl:
    EMIT  TXC, 0, TXC
    ADDT  1
    EMITX TXD, LSB, TXD
    ADDT  H - 1
    EMIT  TXC, TXC, TXC
    ADDT  H
    DJNZ  tfl
    RXREADY
    JZ    txflag                         ; no frame: flags
    TSTI  r2, 0x100
    JNZ   tdrop                          ; the rest of an aborted frame
    MOVI  r1, 0xFFFF
    MOVI  r2, 0
tnext:
    POP   r0
tbyte:
    MOV   r3, r0
    SHL   r3, 24
    SHR   r3, 24
    CALL  crc8
    LDSH  r0
    LDLC  8
    CALL  tbits
    TSTI  r0, 0x100
    JNZ   tfcs
    RXREADY
    JNZ   tnext
    MOVI  r0, 0xFF                       ; no byte in time: abort (eight 1s), then flags
    LDSH  r0
    LDLC  8
tab:
    EMIT  TXC, 0, TXC
    ADDT  1
    EMITX TXD, LSB, TXD
    ADDT  H - 1
    EMIT  TXC, TXC, TXC
    ADDT  H
    DJNZ  tab
    MOVI  r3, 0
    LDT   r0, r3, TAPE + 2               ; frames aborted
    ADDI  r0, 1
    STT   r0, r3, TAPE + 2
    MOVI  r2, 0x100                      ; drop bytes until the frame's last (r2 is otherwise
    JMP   txflag                         ; under 6 here)
tdrop:                                   ; one byte a flag
    POP   r0
    TSTI  r0, 0x200
    JNZ   tfirst                         ; another frame's first
    TSTI  r0, 0x100
    JZ    txflag
    MOVI  r2, 0
    JMP   txflag
tfirst:
    MOVI  r1, 0xFFFF
    MOVI  r2, 0
    JMP   tbyte
tfcs:
    MOVI  r0, 0xFFFF
    XOR   r0, r1                         ; the FCS, complemented, its low octet first
    LDSH  r0
    LDLC  16
    CALL  tbits
    MOVI  r3, 0
    LDT   r0, r3, TAPE + 1               ; frames sent
    ADDI  r0, 1
    STT   r0, r3, TAPE + 1
    JMP   txflag                         ; the closing flag

tbits:                                   ; lc bits of sh, with a 0 after five 1s
    EMIT  TXC, 0, TXC
    ADDT  1
    EMITX TXD, LSB, TXD                  ; C: the bit
    ADDT  H - 1
    EMIT  TXC, TXC, TXC
    ADDT  H
    JC    tone
    MOVI  r2, 0
    JMP   tdone
tone:
    ADDI  r2, 1
    CMPI  r2, 5
    JNZ   tdone
    MOVI  r2, 0                          ; five 1s: a 0 goes in
    EMIT  TXC, 0, TXC
    ADDT  1
    EMIT  TXD, 0, TXD
    ADDT  H - 1
    EMIT  TXC, TXC, TXC
    ADDT  H
tdone:
    DJNZ  tbits
    RET

crc8:                                    ; r1: the FCS after the byte in r3[7:0]; uses r3
    XOR   r1, r3                         ; a nibble at a time, from the table in the tape
    MOV   r3, r1
    SHL   r3, 28
    SHR   r3, 28
    SHR   r1, 4
    LDT   r3, r3, TABLE
    XOR   r1, r3
    MOV   r3, r1
    SHL   r3, 28
    SHR   r3, 28
    SHR   r1, 4
    LDT   r3, r3, TABLE
    XOR   r1, r3
    RET

; ------------------------------------------------------------------ the receiver
rx:
    RDTIME r3
    SETT  r3
    ADDT  WAKE
    MOVI  r0, 0                          ; wait for a flag
    MOVI  r2, 0
rlow:
    WAITP RXC, 0
    JNZ   rlwake
rhigh:
    WAITP RXC, RXC                       ; a rising edge: RXD holds the bit
    JNZ   rhwake
    GETP  r3
    SHR   r3, PIN_RXD
    TSTI  r3, 1
    JZ    rzero
    ADDI  r2, 1
    CMPI  r2, 7
    JZ    rabort
    CMPI  r2, 6
    JNC   rlow                           ; a sixth 1 (a flag or an abort to come), or more
    TSTI  r0, 0xFFFF
    JZ    rlow                           ; waiting for a flag
    SHR   r0, 1
    MOVI  r3, 0x8000
    OR    r0, r3                         ; a 1 in
    JMP   rbyte
rzero:
    CMPI  r2, 6
    JZ    rflag
    CMPI  r2, 5
    JZ    rstuff
    MOVI  r2, 0
    TSTI  r0, 0xFFFF
    JZ    rlow
    SHR   r0, 1                          ; a 0 in
rbyte:
    TSTI  r0, 0x80
    JZ    rlow
    SHR   r0, 8                          ; a byte
    PUSH  r0
    MOV   r3, r0
    CALL  crc8
    MOVI  r3, 0
    LDT   r0, r3, TAPE
    ADDI  r0, 1
    STT   r0, r3, TAPE
    MOVI  r0, 0x8000
    JMP   rlow
rstuff:
    MOVI  r2, 0                          ; the 0 after five 1s: dropped
    JMP   rlow
rflag:
    MOVI  r2, 0
    TSTI  r0, 0xFFFF
    JZ    rnew                           ; the flag the receiver waited for
    MOVI  r3, 0
    LDT   r3, r3, TAPE
    CMPI  r3, 0
    JZ    rnew                           ; no byte since the last flag: nothing
    SHL   r0, 23                         ; the marker bit is at bit 9 after six bits since the
    JNZ   rodd                           ; last byte, the flag's own: it goes to C, and
    JC    rlen                           ; nothing is below it
rodd:
    MOVHI r3, 0x0400                     ; not whole octets
    JMP   rsay
rlen:
    CMPI  r3, 4
    JNC   rfcs
    MOVHI r3, 0x0500                     ; under 4 octets
    JMP   rsay
rfcs:
    MOVI  r0, 0xF0B8
    CMP   r1, r0
    JZ    rgood
    MOVHI r3, 0x0200                     ; the FCS wrong
    JMP   rsay
rgood:
    MOVHI r3, 0x0100
rsay:
    PUSH  r3
rnew:
    MOVI  r1, 0xFFFF
    MOVI  r3, 0
    STT   r3, r3, TAPE
    MOVI  r0, 0x8000
    JMP   rlow
rabort:
    TSTI  r0, 0xFFFF
    JZ    rlow                           ; waiting for a flag already
    MOVI  r3, 0
    LDT   r3, r3, TAPE
    MOVI  r0, 0                          ; wait for a flag
    CMPI  r3, 0
    JZ    rlow                           ; nothing was received: idle 1s
    MOVHI r3, 0x0300
    PUSH  r3
    JMP   rlow
rlwake:
    RDTIME r3                            ; no edge for 0.67 s at 25 MHz: wait again
    SETT  r3
    ADDT  WAKE
    JMP   rlow
rhwake:
    RDTIME r3
    SETT  r3
    ADDT  WAKE
    JMP   rhigh
