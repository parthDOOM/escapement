; MIDI IN: the chip receives MIDI 1.0 and gives the host whole messages, running status
; expanded. Reference: MIDI 1.0 Electrical Specification Update (CA-033, 2014): 31.25 kbaud
; +- 1%, 1 start bit, 8 data bits LSB first, 1 stop bit; and the MIDI 1.0 Detailed
; Specification's messages as The MIDI Association summarises them ("Summary of MIDI 1.0
; Messages", midi.org; the Detailed Specification itself is a members' download): a status
; byte has bit 7 set, data bytes do not; channel messages 0x8n to 0xEn take two data bytes,
; but 0xCn and 0xDn one; running status lets a sender drop a repeated channel status; System
; Common messages (0xF0 to 0xF7: SysEx 0xF0 ... 0xF7, 0xF1 and 0xF3 with one data byte, 0xF2
; with two, 0xF6 none) cancel running status; System Real-Time bytes (0xF8 to 0xFF) may come
; anywhere, inside another message too, and change nothing.
;
; Each byte is read as uart_rx.asm reads a character: WAITP finds the start bit's edge, SAMPLE
; events take the start bit, the 8 data bits and the stop bit at their centres, each at its
; own nearest tick from the edge.
;
; Host (mailbox, context CTX), from the program, one word each:
;   [23:16] status, [15:8] the first data byte, [7:0] the second: a whole channel or System
;           Common message (a data byte it has not got is 0), its status always there
;   [23:16] 0xF8 to 0xFF: a Real-Time byte, as it comes
;   0x01000000 | byte: a SysEx data byte (the 0xF0 before it and the 0xF7 after it come as
;           messages; any other status ends the SysEx too)
;   0x02000000 | byte: a byte whose stop bit was low (a framing error): not taken. The message
;           it was in is dropped, and the running status with it: which data byte the next one
;           is cannot be known, so data bytes are dropped until a status byte comes. A line still low
;           after it is taken for a start bit, so without a pause the next bytes can be lost too
; A data byte with no status to belong to (no running status) is dropped and counted in tape
; word TAPE.
;
; Registers: r0 the byte; r1 the running status << 16 (0: none); r2 the message being put together
; ([23:16] status, [15:8] first data byte; 0: none); r3 [0] the first data byte is in, [1] in a
; SysEx, [2] the message takes one data byte.

.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_IN, 0
.default TAPE, 0xFE
.equ RX, 1 << PIN_IN
.equ WAKE, 0xFFFFFF
; the samples at (k + 0.5) bits of 32 us from the edge, k = 0 (start) to 9 (stop), each at its
; own nearest tick: (2k + 1) * 16 us
.equ C0, (1 * 16 * CLK_KHZ + 500) // 1000
.equ C1, (3 * 16 * CLK_KHZ + 500) // 1000
.equ C2, (5 * 16 * CLK_KHZ + 500) // 1000
.equ C3, (7 * 16 * CLK_KHZ + 500) // 1000
.equ C4, (9 * 16 * CLK_KHZ + 500) // 1000
.equ C5, (11 * 16 * CLK_KHZ + 500) // 1000
.equ C6, (13 * 16 * CLK_KHZ + 500) // 1000
.equ C7, (15 * 16 * CLK_KHZ + 500) // 1000
.equ C8, (17 * 16 * CLK_KHZ + 500) // 1000
.equ C9, (19 * 16 * CLK_KHZ + 500) // 1000
.equ LAG, 12                             ; the edge, ticks before the RDTIME after its WAITP
.assert CLK_KHZ >= 8000, "a byte's work (32 instructions) inside the half bit before the next start bit"

.entry CTX, main
.tape  TAPE, 0

main:
    MOVI  r1, 0
    MOVI  r2, 0
    MOVI  r3, 0
    RDTIME r0
    SETT  r0
next:
    ADDT  WAKE
    WAITP RX, 0                          ; a start bit
    JNZ   next
    RDTIME r0                            ; the edge was LAG ticks before
    ADDI  r0, C0 - LAG
    SETT  r0
    SAMPLE PIN_IN, LSB                   ; the start bit
    ADDT  C1 - C0
    SAMPLE PIN_IN, LSB
    ADDT  C2 - C1
    SAMPLE PIN_IN, LSB
    ADDT  C3 - C2
    SAMPLE PIN_IN, LSB
    ADDT  C4 - C3
    SAMPLE PIN_IN, LSB
    ADDT  C5 - C4
    SAMPLE PIN_IN, LSB
    ADDT  C6 - C5
    SAMPLE PIN_IN, LSB
    ADDT  C7 - C6
    SAMPLE PIN_IN, LSB
    ADDT  C8 - C7
    SAMPLE PIN_IN, LSB                   ; data bit 7
    ADDT  C9 - C8
    SAMPLE PIN_IN, LSB                   ; the stop bit
    GETI  r0                             ; ish[31:22]: start, 8 data, stop (it waits for the last)
    SHR   r0, 23                         ; [7:0] the byte, [8] the stop bit, C the start bit
    JC    next                           ; the start bit was not low: a glitch
    CMPI  r0, 0x180
    JC    low                            ; a data byte, or the stop bit low
    SHL   r0, 24
    SHR   r0, 24
    CMPI  r0, 0xF8
    JNC   realtime
    MOV   r2, r0                         ; a status: a new message
    SHL   r2, 16
    CMPI  r0, 0xF0
    JC    channel
    MOVI  r1, 0                          ; System Common: no running status after it
    MOVI  r3, 0
    CMPI  r0, 0xF0
    JZ    sysex
    CMPI  r0, 0xF2
    JZ    next                           ; two data bytes to come
    MOVI  r3, 4
    CMPI  r0, 0xF1
    JZ    next                           ; one
    CMPI  r0, 0xF3
    JZ    next                           ; one
    PUSH  r2                             ; 0xF4 to 0xF7: none, the message is whole
    MOVI  r2, 0
    MOVI  r3, 0
    JMP   next
sysex:
    PUSH  r2                             ; the 0xF0, then its data bytes
    MOVI  r2, 0
    MOVI  r3, 2
    JMP   next
channel:
    MOV   r1, r2                         ; the running status
    MOVI  r3, 0
    SHR   r0, 5
    CMPI  r0, 6                          ; 0xCn and 0xDn: one data byte
    JNZ   next
    MOVI  r3, 4
    JMP   next
realtime:
    SHL   r0, 16
    PUSH  r0
    JMP   next
low:
    CMPI  r0, 0x100
    JC    ferr
    SHL   r0, 24                         ; a data byte
    SHR   r0, 24
    TSTI  r3, 2
    JNZ   sysdata
    CMPI  r2, 0
    JZ    stray                          ; no status to belong to
    TSTI  r3, 1
    JNZ   second
    SHL   r0, 8                          ; the first data byte
    OR    r2, r0
    TSTI  r3, 4
    JNZ   whole                          ; the only one
    ADDI  r3, 1
    JMP   next
second:
    OR    r2, r0
whole:
    PUSH  r2
    MOVI  r0, 6
    AND   r3, r0                         ; the next data byte is a first one
    MOV   r2, r1                         ; running status: the next message's status, or none
    JNZ   next
    MOVI  r3, 0                          ; a System Common message: nothing runs on
    JMP   next
sysdata:
    MOVHI r0, 0x0100
    PUSH  r0
    JMP   next
stray:
    MOVI  r0, 0
    LDT   r2, r0, TAPE
    ADDI  r2, 1
    STT   r2, r0, TAPE
    MOVI  r2, 0
    JMP   next
ferr:                                    ; (r0 is under 0x100: the byte alone)
    MOVHI r0, 0x0200
    PUSH  r0
    MOVI  r1, 0
    MOVI  r2, 0
    MOVI  r3, 0
    JMP   next
