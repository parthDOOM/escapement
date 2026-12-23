; KNX TP1 sender through a transceiver in analog mode: the chip codes the bits, waits for the
; bus to be free, sends the host's telegram with its check field, hears the acknowledgement,
; and repeats as the data link layer does. References: KNX Association, "Serial Data
; Transmission and KNX Protocol" (KNX Tutor Seminar, Serial Data Transmission_E0808f), 2.3.7
; and 2.3.8: 9.6 kbit/s, a 0 a 35 us active pulse at the start of its bit, a 0 overriding a 1
; (CSMA/CA); characters start-stop, even parity, one stop bit, 2 bit times apart (13 each);
; the control field 1 0 R 1 P P 0 0 (R 0 in a repetition); the check field odd parity over
; all characters; the acknowledgement IACK CCh, INACK 0Ch, BUSY C0h, one character after a
; break of one character; 50 bit times of bus idle (t3), and 3 more for the low priorities
; (t1) but not for repetitions. onsemi NCN5121/D Rev. 5 (2026), the Set Repetition Service:
; after BUSY repeat once the bus has been idle 150 bit times, after INACK, a corrupt
; acknowledgement or none within 30 bit times once it has been idle 50; 3 of each at most.
;
; Pins: TX to the transceiver's driver, high for an active pulse; RX from its receiver, low
; while a pulse is on the bus (anyone's).
;
; Host (mailbox, context CTX): the telegram a character a word, control field first, without
; the check field: [7:0] the character, [8] 1 on the last. Up to 22 characters (the program
; adds the 23rd). Each telegram is answered by one word: [7:0] the last acknowledgement (CCh,
; 0Ch, C0h; 00h when none came, it was malformed, or the bus carried no pulse), [15:8] the transmissions begun, those
; cut short by a lost arbitration included. 1000h: more than 22 characters, nothing sent.
;
; Each bit is BIT ticks (1/9600 s, rounded), its timeline kept LEAD ticks ahead so each
; character's setup starts from the same point: TX goes high at its start for a 0 (the character
; is shifted out inverted, so the pulse needs no branch) and low 35 us later, and RX is read
; 17 us in. A bit that the bus did not carry as sent ends the transmission: a 1 heard as a 0 is
; a lost arbitration, and the telegram goes again, unchanged, once the bus is free; a 0 heard
; as a 1 is a bus that did not carry the pulse (none is connected, or the transceiver is off),
; and after three more transmissions that fail so the program gives up. Free: RX high for the bit times wanted, counted again
; from any pulse. The acknowledgement is watched for from the end of the check field to 30 bit
; times after its stop bit, and read 15 us into each of its bits from its start bit's pulse.
;
; Tape (from TAPE): 0 to 22 the telegram, 24 its length, 25 and 26 the repetitions made after
; INACK or none and after BUSY, 27 the transmissions begun, 28 the last acknowledgement, 29
; the transmissions whose pulse the bus did not carry.
; Registers: r0 a character or 0 (the tape base); r1 the character index; r2 and r3 scratch.

.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_TX, 0
.default PIN_RX, 1
.default TAPE, 0
.equ BIT, (CLK_KHZ * 1000 + 4800) // 9600            ; a bit, 104.17 us
.equ P35, (35 * CLK_KHZ + 500) // 1000               ; the active pulse, 35 us
.equ SMP, 17 * CLK_KHZ // 1000 + 2                   ; RX read 17 us into a bit (+2: synchroniser)
.equ ASMP, 15 * CLK_KHZ // 1000                      ; an acknowledgement bit read 15 us in
.equ TX, 1 << PIN_TX
.equ RX, 1 << PIN_RX
.equ LEAD, 160
.assert TAPE <= 226, "the tape region TAPE to TAPE + 29"
.assert BIT + ASMP < 1 << 16, the clock too fast for the acknowledgement's read
.assert BIT >= 280, "a bit of 280 ticks or more (2.684 MHz): below it escert cannot rule out a late edge"

.entry CTX, main
.own   PIN_TX, CTX

main:
    ADDT  40
    EMIT  TX, 0, TX                      ; no pulse
take0:
    MOVI  r1, 0
    MOVI  r3, 0
take:
    POP   r0                             ; a character
    STT   r0, r1, TAPE
    XOR   r3, r0
    ADDI  r1, 1
    TSTI  r0, 0x100
    JNZ   whole
    CMPI  r1, 22
    JNZ   take
long:                                    ; 22 characters and more to come: too long
    POP   r0
    TSTI  r0, 0x100
    JZ    long
    MOVI  r0, 0x1000
    PUSH  r0
    JMP   take0
whole:
    MOVI  r2, 0xFF
    XOR   r3, r2                         ; the check field: odd parity over all characters
    STT   r3, r1, TAPE
    ADDI  r1, 1
    MOVI  r0, 0
    STT   r1, r0, TAPE + 24
    STT   r0, r0, TAPE + 25
    STT   r0, r0, TAPE + 26
    STT   r0, r0, TAPE + 27
    STT   r0, r0, TAPE + 28
    STT   r0, r0, TAPE + 29
    MOVI  r3, 50                         ; t3
access:                                  ; r3: bit times of bus idle wanted; r0 = 0
    LDT   r2, r0, TAPE                   ; the control field
    TSTI  r2, 0x20
    JZ    count                          ; a repetition: no t1
    TSTI  r2, 0x04
    JZ    count                          ; system or alarm priority: no t1
    ADDI  r3, 3                          ; t1
count:
    LDT   r2, r0, TAPE + 27
    ADDI  r2, 1
    STT   r2, r0, TAPE + 27
idle:
    MOVI  r2, 0
    RDTIME r0
    SETT  r0
quiet:
    ADDT  BIT
    WAITP RX, 0                          ; a pulse (Z = 1): count again from its end
    JZ    idle
    ADDI  r2, 1
    CMP   r2, r3
    JNZ   quiet
    RDTIME r2                            ; the bus is free: the first bit LEAD from now
    SETT  r2
    MOVI  r1, 0
char:                                    ; tmr: LEAD before the character's start bit
    WAITT                                ; (so every character is entered alike)
    LDT   r0, r1, TAPE
    SHL   r0, 24
    SHR   r0, 24
    MOV   r3, r0                         ; even parity: fold the byte to one bit
    SHR   r3, 4
    XOR   r3, r0
    MOV   r2, r3
    SHR   r2, 2
    XOR   r3, r2
    MOV   r2, r3
    SHR   r2, 1
    XOR   r3, r2
    SHL   r3, 31
    SHR   r3, 22                         ; the parity bit, bit 9
    SHL   r0, 1
    OR    r0, r3
    MOVI  r2, 0x3FF
    XOR   r0, r2                         ; inverted: start 1 (a pulse), stop and 2 idle bits 0
    LDSH  r0
    LDLC  13
bit:                                     ; tmr: S - LEAD
    ADDT  LEAD
    EMITX TX, LSB, TX                    ; S: TX high for a 0, the active pulse (C = 1)
    ADDT  SMP
    SAMPLE PIN_RX, LSB                   ; S + 17 us: the bus
    ADDT  P35 - SMP
    EMIT  TX, 0, TX                      ; S + 35 us: the pulse ends
    ADDT  BIT - P35 - LEAD               ; the next bit's S - LEAD
    GETI  r2
    JC    sent0
    SHL   r2, 1                          ; sent 1: C = the bus
    JNC   lost                           ; a pulse: another sender's 0, arbitration lost
    DJNZ  bit
    JMP   next
sent0:
    SHL   r2, 1                          ; sent 0: the bus must carry it
    JC    dead
    DJNZ  bit
next:
    ADDI  r1, 1
    MOVI  r0, 0
    LDT   r3, r0, TAPE + 24
    CMP   r1, r3
    JNZ   char
    ADDT  28 * BIT + LEAD                ; to 30 bit times after the check field's stop bit
    WAITP RX, 0                          ; the acknowledgement's start bit
    JNZ   none
    RDTIME r2
    ADDI  r2, BIT + ASMP
    SETT  r2
    LDLC  10
ackbit:
    SAMPLE PIN_RX, LSB                   ; D0 to D7, parity, stop
    ADDT  BIT
    DJNZ  ackbit
    GETI  r2
    SHR   r2, 22                         ; [7:0] the byte, [8] parity, [9] stop
    MOVI  r0, 0
    CMPI  r2, 0x2CC
    JZ    acked
    CMPI  r2, 0x2C0
    JZ    busy
    CMPI  r2, 0x20C
    JZ    nak
none:
    MOVI  r0, 0
    MOVI  r2, 0                          ; none, or malformed
nak:
    STT   r2, r0, TAPE + 28
    LDT   r3, r0, TAPE + 25
    CMPI  r3, 3
    JZ    reply                          ; 3 repetitions made
    ADDI  r3, 1
    STT   r3, r0, TAPE + 25
    MOVI  r3, 50
    JMP   repeat
busy:
    STT   r2, r0, TAPE + 28
    LDT   r3, r0, TAPE + 26
    CMPI  r3, 3
    JZ    reply
    ADDI  r3, 1
    STT   r3, r0, TAPE + 26
    MOVI  r3, 150
repeat:                                  ; a repetition: R 0, and the check field with it
    LDT   r2, r0, TAPE
    TSTI  r2, 0x20
    JZ    access
    MOVI  r1, 0x20
    XOR   r2, r1
    STT   r2, r0, TAPE
    LDT   r1, r0, TAPE + 24
    LDT   r2, r1, (TAPE + 255) & 255     ; the check field, at length - 1
    MOVI  r0, 0x20
    XOR   r2, r0
    STT   r2, r1, (TAPE + 255) & 255
    MOVI  r0, 0
    JMP   access
dead:                                    ; the bus did not carry our pulse
    MOVI  r0, 0
    LDT   r3, r0, TAPE + 29
    CMPI  r3, 3
    JZ    reply
    ADDI  r3, 1
    STT   r3, r0, TAPE + 29
lost:                                    ; again, unchanged, once the bus is free
    MOVI  r0, 0
    MOVI  r3, 50
    JMP   access
acked:
    STT   r2, r0, TAPE + 28
reply:
    LDT   r2, r0, TAPE + 28
    SHL   r2, 24
    SHR   r2, 24
    LDT   r3, r0, TAPE + 27
    SHL   r3, 8
    OR    r2, r3
    PUSH  r2
    JMP   take0
