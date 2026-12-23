; Joybus console: the chip plays the console on a Nintendo 64 or GameCube controller port,
; sending the host's commands and reading the controller's answers. Nintendo has published no
; specification; the references are public descriptions made by measurement: N64brew wiki,
; "Joybus Protocol" (revision 5942, 5 October 2026): one data line, high at rest, which a
; device not sending leaves alone; a Zero, a One and the Controller Stop Bit 4 us long, the
; Console Stop Bit 3 us; commands 8 bits, a command byte and its arguments then the Console
; Stop Bit, the answer one byte or more then the Controller Stop Bit; the command table (0x00
; Info and 0xFF Reset 1 byte out and 3 back, 0x01 Controller State 1 and 4, 0x02 Read
; Controller Accessory 3 and 33, 0x43 GameCube Long Poll 3 and 10); a device answers an
; accessory read within about 62.5 us and never answers a command it does not support; and
; J. (int03.co.uk), "Nintendo Gamecube Controller Protocol" (8 March 2004): an open-collector
; line with a pull-up; a 0 bit 3 us low then 1 us high, a 1 bit 1 us low then 3 us high; the
; leftmost (most significant) bit first.
;
; Host (mailbox, context CTX), one word a command: [31:8] up to 3 command bytes, the first in
; [31:24]; [7:6] how many (1 to 3); [5:0] the bytes of answer to read (0 to 33). Each is
; answered by a status word, [7:0] the bytes read, [8] fewer than asked (no answer within
; 100 us of the Console Stop Bit, no next bit within 8 us, or a bit held low), [9] no
; Controller Stop Bit after them; then the bytes read, four to a word, the first in [31:24]
; (the last word filled with zeros).
;
; Sending: each bit starts with the line pulled low at S, let go at S + 1 us for a 1 (EMITX of
; the bit: a 0 holds it low) and at S + 3 us in any case; the next bit at S + 4 us. The
; Console Stop Bit: low 1 us, then let go for 2 us.
;
; Reading: each bit is timed from its own falling edge F, so the controller's clock does not
; matter: the line high again by F + 2 us is a 1 (low 1 us), still low a 0 (low 3 us). A
; WAITP for the high level decides it, and decides it right as long as it starts before F +
; 3 us, so the bookkeeping is done in the bit's low phase. A 0 takes 18 instructions from its
; edge to the next, 72 ticks: at 20 MHz a controller 5% fast sends one every 76. To fit, one
; register counts and points: r3 = (bits read) - 8 * (bytes asked) - 1. The byte so far goes to
; the tape at every bit, at r3 / 8 (rounded down) from the end of the region, so a byte's last
; store, as the next one begins, has all of it; and r3 comes to 0 at the edge after the last
; bit, the Controller Stop Bit's.
;
; Tape (from TAPE): the N bytes read in TAPE + 34 - N to TAPE + 33 (the word before them takes a
; first, empty store), TAPE + 34 the count asked, N. Registers: r0 the host's word, then the
; status; r1 the bits; r2 a time, then an index; r3 as above, then the bytes given.

.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_DATA, 0
.default TAPE, 0
.equ US1, (CLK_KHZ + 999) // 1000                ; 1 us, rounded up
.equ US2, (2 * CLK_KHZ + 999) // 1000            ; 2 us
.equ US6, (6 * CLK_KHZ + 999) // 1000
.equ US8, (8 * CLK_KHZ + 999) // 1000
.equ US100, 100 * CLK_KHZ // 1000                ; 100 us: the answer's first edge, at the latest
.equ DATA, 1 << PIN_DATA
.equ LEAD, 24
.equ WANT, TAPE + 34
.assert TAPE <= 221, "the tape region TAPE to TAPE + 34"
.assert CLK_KHZ >= 20000, "a bit's bookkeeping in its low phase needs 20 MHz"

.entry CTX, main
.own   PIN_DATA, CTX
.od    PIN_DATA

main:
    ADDT  40
    EMIT  DATA, DATA, DATA               ; let go: the line at rest
word:
    POP   r0
    MOV   r1, r0
    SHL   r1, 26
    SHR   r1, 26
    MOVI  r3, 0
    STT   r1, r3, WANT                   ; the bytes to read
    LDSH  r0                             ; the command, most significant bit first
    MOV   r1, r0
    SHR   r1, 6
    SHL   r1, 30
    SHR   r1, 30                         ; the command bytes
    LDLC  24
    CMPI  r1, 3
    JZ    send
    LDLC  16
    CMPI  r1, 2
    JZ    send
    LDLC  8
send:
    WAITT                                ; the line at rest: take the timeline up
    RDTIME r2
    ADDI  r2, LEAD
    SETT  r2
bit:
    EMIT  DATA, 0, DATA                  ; S: low
    ADDT  US1
    EMITX DATA, MSB, DATA                ; S + 1 us: a 1 lets go, a 0 stays low
    ADDT  2 * US1
    EMIT  DATA, DATA, DATA               ; S + 3 us: let go
    ADDT  US1
    DJNZ  bit
    EMIT  DATA, 0, DATA                  ; the Console Stop Bit: low 1 us,
    ADDT  US1
    EMIT  DATA, DATA, DATA               ; then let go
    ADDT  2 * US1
    WAITT                                ; the stop bit out before listening
    MOVI  r1, 0
    LDT   r1, r1, WANT
    MOVI  r3, 0
    RDTIME r2
    ADDI  r2, US8                        ; no byte asked: a stop bit within 8 us
    CMPI  r1, 0
    JZ    first
    ADDI  r2, US100 - US8                ; else the answer's first edge within 100 us
first:
    SETT  r2
    SHL   r1, 3
    ADDI  r1, 1
    SUB   r3, r1                         ; -8N - 1
    MOVI  r1, 0
rbit:
    WAITP DATA, 0                        ; the bit's falling edge F
    JNZ   quiet
    RDTIME r2
    ADDI  r2, US2
    SETT  r2                             ; F + 2 us
    MOV   r2, r3                         ; the byte so far to the tape
    SHR   r2, 3
    STT   r1, r2, WANT
    ADDI  r3, 1
    JZ    stopbit                        ; every bit is in: this is the stop bit
    SHL   r1, 1
    WAITP DATA, DATA                     ; high by F + 2 us: a 1
    JZ    one
    ADDT  US2
    WAITP DATA, DATA                     ; a 0 ends by F + 4 us
    ADDT  US6                            ; the next edge by F + 10 us
    JZ    rbit
    JMP   cut                            ; held low: not a bit
one:
    ADDI  r1, 1
    ADDT  US8                            ; the next edge by F + 10 us
    JMP   rbit
stopbit:
    MOVI  r0, 0
    LDT   r0, r0, WANT                   ; all read
    ADDT  US6
    WAITP DATA, DATA                     ; and the line let go after the stop bit
    JZ    report
    JMP   nostop
quiet:                                   ; no edge in time
    MOV   r2, r3                         ; (the last byte may not be stored yet; one cut short
    SHR   r2, 3                          ; lands past the bytes given)
    STT   r1, r2, WANT
    ADDI  r3, 1
    JNZ   cut
    MOVI  r0, 0
    LDT   r0, r0, WANT
nostop:                                  ; all read, no stop bit
    ADDI  r0, 0x200
    JMP   report
cut:                                     ; r3 = (bits read) - 8N
    MOVI  r0, 0
    LDT   r0, r0, WANT
    SHL   r0, 3
    ADD   r0, r3
    SHR   r0, 3                          ; the bytes completed
    ADDI  r0, 0x100
report:
    PUSH  r0                             ; the status
    MOV   r3, r0
    SHL   r3, 24
    SHR   r3, 24                         ; the bytes read
    MOVI  r0, 0
    LDT   r0, r0, WANT
    MOVI  r2, 33
    SUB   r2, r0                         ; the first one's place - (TAPE + 1)
    ADD   r3, r2                         ; then the bytes, four to a word
pack:
    CMP   r2, r3
    JZ    word
    MOVI  r0, 0
    LDLC  4
four:
    SHL   r0, 8
    CMP   r2, r3
    JZ    pad                            ; past the last byte: zeros
    LDT   r1, r2, TAPE + 1
    SHL   r1, 24
    SHR   r1, 24
    OR    r0, r1
    ADDI  r2, 1
pad:
    DJNZ  four
    PUSH  r0
    JMP   pack
