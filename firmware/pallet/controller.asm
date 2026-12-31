; The controller's end of Pallet (pallet.md): a frame on every beat, and the answer. 12.5 Mbit/s on one wire at 50 MHz.
;
; Tape, shared with the program that decides what to send (law.asm):
;   CMD    the word that the next beat sends
;   GOOD   the last good answer
;   BEATAT the tick of the beat whose answer has been looked at, good or not. It changes once a beat
;   LOSTAT the tick of the last beat without a good answer
;   LAST   the tick of the last frame's beat. A copy that starts beside a running one takes the beat from it
; Every tick in the loop is the beat's own plus constants, and the next beat's is this one's plus BEAT. The program never
; waits for the wire, so nothing on the wire can move a beat.

.default CTX, 0
.default PIN, 0

.equ BEAT, 750                    ; ticks from one frame of the controller to the next: 15 us
.equ FRAME, 256                   ; a frame: 64 bits of 4 ticks
.equ HEADER, 0x00D5
.equ POLY, 0x1021                 ; CRC-16, from all ones

.equ CMD, 0x00                    ; the word this end sends
.equ RXB, 0x08                    ; the frame that is coming in: the word and its CRC
.equ GOOD, 0x10
.equ BEATAT, 0x11
.equ LOSTAT, 0x12
.equ LAST, 0x13
.equ TXC, 0xE0                    ; the line unit's five words for sending
.equ RXC, 0xE8                    ; and for receiving
.equ LOOK, 380                    ; from the end of the frame to the look at the answer: 0 to 100 ns of cable
.equ LEAD, 20                     ; from the wait to the frame
.equ CFGT, 28                     ; a configuration is in force
.equ SOON, 200                    ; a start is over

.own   PIN, CTX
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
    MOVI  r3, 0
    MOVI  r0, TXC
    MOVHI r0, 0x3000
    LINE  r0
    MOVI  r2, RXC
    MOVHI r2, 0x3000
    MOVI  r4, 0xA000 | CMD        ; 32 bits from CMD and the CRC, after the header
    MOVHI r4, HEADER
    LDT   r1, r3, LAST
    RDTIME r5
    SETT  r5
    SUB   r1, r5                  ; from now to two beats after the running copy's last, less LEAD, in two parts
    ADDI  r1, 2 * BEAT - LEAD - SOON
    SHL   r1, 21
    SHR   r1, 21                  ; without a running copy: anything below 2,048
    ADD   r5, r1
    TSTI  r1, 1                   ; the same sum in tmr, of constants, so escert bounds it
    JZ    b1
    ADDT  1
b1: TSTI  r1, 2
    JZ    b2
    ADDT  2
b2: TSTI  r1, 4
    JZ    b3
    ADDT  4
b3: TSTI  r1, 8
    JZ    b4
    ADDT  8
b4: TSTI  r1, 16
    JZ    b5
    ADDT  16
b5: TSTI  r1, 32
    JZ    b6
    ADDT  32
b6: TSTI  r1, 64
    JZ    b7
    ADDT  64
b7: TSTI  r1, 128
    JZ    b8
    ADDT  128
b8: TSTI  r1, 256
    JZ    b9
    ADDT  256
b9: TSTI  r1, 512
    JZ    b10
    ADDT  512
b10:
    TSTI  r1, 1024
    JZ    b11
    ADDT  1024
b11:
    ADDT  SOON
    MOVI  r0, BEAT - LEAD - SOON
    SUB   r5, r0                  ; the tick of the beat before this copy's first

beat:
    WAITT                         ; both copies of a pair are in step from here
    ADDT  LEAD
    SEND  r4                      ; on the beat's own tick
    ADDI  r5, BEAT
    STT   r5, r3, LAST            ; twice, as every store that must not be lost (docs/32-UNDERSTUDY.md)
    STT   r5, r3, LAST
    MOVI  r0, (6 << 8) | RXB      ; 48 bits: the word and its CRC
    MOVHI r0, 0x1000
    ADDT  FRAME
    WAITT
    LINE  r3                      ; the frame is out
    LINE  r2
    ADDT  CFGT
    WAITT
    LINE  r0                      ; listen
    ADDT  LOOK - CFGT
    WAITT
    GETM  r1, 4                   ; the CRC register: 0 after a good frame
    GETM  r0, 3                   ; bits received
    LINE  r3                      ; OFF: whatever comes in now, the next beat is ours
    CMPI  r1, 0
    JNZ   lost
    CMPI  r0, 48
    JNZ   lost
    LDT   r1, r3, RXB
    STT   r1, r3, GOOD
    STT   r1, r3, GOOD
turn:
    MOVI  r0, TXC
    MOVHI r0, 0x3000
    LINE  r0
    STT   r5, r3, BEATAT
    STT   r5, r3, BEATAT
    ADDT  BEAT - FRAME - LOOK - LEAD
    JMP   beat
lost:
    STT   r5, r3, LOSTAT
    STT   r5, r3, LOSTAT
    JMP   turn
