; Packets of the line unit on pin 1, one after the other, for ever: 64 bits from the tape and a CRC-16, NRZ, 16 ticks a bit. The
; first word counts the packets and the second changes with it. The takeover bench's second program (pairbench.py).
.entry 0, main
.own 1, 0
.tape 0xF0, 0x00140809, 0x00800010, 0x00018005      ; W0: pin 1 out, NRZ; W1: 16 ticks a bit; W2: CRC-16, all-ones start
.equ BUF, 0x10
main:
    MOVI  r1, 0x00F0
    MOVHI r1, 0x3000               ; CONFIG from tape word 0xF0
    LINE  r1
    MOVI  r4, 0                    ; the packet's number
    MOVI  r5, 0x1D35
    MOVI  r3, 0
    ADDT  2000
loop:                              ; (the bench writes an illegal word here to crash one copy)
    ADDI  r4, 1
    STT   r4, r3, BUF
    MOV   r0, r5
    SHL   r5, 5
    ADD   r5, r0
    ADDI  r5, 0x2F1B
    STT   r5, r3, BUF + 1
    MOVI  r2, (1 << 15) | (64 << 8) | BUF    ; 64 bits from BUF, then the CRC
    SEND  r2
    ADDT  1500                     ; longer than a packet
    WAITT
    ADDT  200                      ; room to make the next one
    JMP   loop
