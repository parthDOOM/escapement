; The far end of Pallet (pallet.md): puts a good command's levels on pins 1 to 7 at a fixed tick after the frame, and
; answers at another. After QUIET ticks without a good frame it lets go of the seven pins.
;
; Tape, shared with the program that makes the answers (motor.asm):
;   CMD    the word that the next answer sends
;   GOOD   the last good command
;   COUNT  good commands so far; it stands still in a silence
;   BAD    frames that were damaged

.default CTX, 0
.default PIN, 0

.equ BEAT, 750                    ; ticks from one frame of the controller to the next: 15 us
.equ FRAME, 256                   ; a frame: 64 bits of 4 ticks
.equ HEADER, 0x00D5
.equ POLY, 0x1021                 ; CRC-16, from all ones

.equ CMD, 0x00                    ; the word this end sends
.equ RXB, 0x08                    ; the frame that is coming in: the word and its CRC
.equ GOOD, 0x10
.equ TXC, 0xE0                    ; the line unit's five words for sending
.equ RXC, 0xE8                    ; and for receiving
.equ COUNT, 0x14
.equ BAD, 0x15
.equ ACT, 88                      ; from the end of the command's frame to its levels
.equ ANSWER, 108                  ; and to the answer
.equ QUIET, 4 * BEAT - ANSWER - FRAME - 40   ; from the end of an answer to the look: the pins go four beats after the command
.equ PINS, 0xFE & ~(1 << PIN)

.own   0, CTX
.own   1, CTX
.own   2, CTX
.own   3, CTX
.own   4, CTX
.own   5, CTX
.own   6, CTX
.own   7, CTX
.entry CTX, main

.tape TXC, PIN | (1 << 11) | (1 << 20) | (0x55 << 24)     ; low bit first, takes the pin, prefix 0x55
.tape TXC + 1, 2                                          ; a cell of 2 ticks
.tape TXC + 2, (1 << 16) | (1 << 18) | (1 << 25)          ; CRC from ones, a header byte, five words
.tape TXC + 3, 1 | (0b01 << 3) | (0b10 << 11)             ; two cells: a 1 is low, high; a 0 is high, low
.tape TXC + 4, POLY
.tape RXC, PIN | (PIN << 6) | (1 << 11) | (1 << 19)       ; low bit first, drops everything up to the header's two 1s
.tape RXC + 1, 8 | (6 << 20)                              ; in half ticks: a bit is 8, edges are ignored for 6
.tape RXC + 2, (1 << 16) | (1 << 25)
.tape RXC + 3, 1
.tape RXC + 4, POLY | (1 << 21) | (1 << 24)               ; the cell decoder, on both clock edges

main:
    MOVI  r0, RXC
    MOVHI r0, 0x3000
    LINE  r0                      ; the unit is ours before anything is asked of it
    MOVI  r3, 0
    MOVI  r2, 0
    MOVHI r2, 0x1830              ; the status of a good reception: RECV, 48 bits, a CRC of 0
    MOVI  r4, 0xA000 | CMD
    MOVHI r4, HEADER
    RDTIME r5                     ; the tick at which the silence is long enough
    ADDI  r5, QUIET
listen:
    MOVI  r0, (6 << 8) | RXB
    MOVHI r0, 0x1000
    LINE  r0
    JMP   wait
quiet:
    RDTIME r5
    SETT  r5
    ADDT  32
    EMIT  PINS, 0, 0              ; let go of the seven pins, and listen on
    ADDI  r5, QUIET
wait:
    SETT  r5                      ; a damaged frame does not put it off
    GETL  r1                      ; tmr = the tick on which the frame's last bit was read
    JNZ   quiet
    CMP   r1, r2
    JNZ   bad
    LDT   r1, r3, RXB
    MOV   r0, r1
    SHR   r0, 24
    ADDT  ACT
    EMITR PINS, r0, PINS
    MOVI  r0, TXC
    MOVHI r0, 0x3000
    LINE  r0                      ; turn the wire round. A SEND before that is done would fault
    STT   r1, r3, GOOD            ; the store waits until the unit has read its words
    ADDT  ANSWER - ACT
    SEND  r4
    STT   r1, r3, GOOD            ; twice, as every store that must not be lost (docs/32-UNDERSTUDY.md)
    LDT   r1, r3, COUNT
    ADDI  r1, 1
    STT   r1, r3, COUNT
    STT   r1, r3, COUNT
sent:
    ADDT  0xFFFFFF
    GETL  r1
    JNZ   sent
    RDTIME r5
    ADDI  r5, QUIET
again:
    MOVI  r0, RXC
    MOVHI r0, 0x3000
    LINE  r0
    JMP   listen
bad:
    LDT   r1, r3, BAD
    ADDI  r1, 1
    STT   r1, r3, BAD
    JMP   again
