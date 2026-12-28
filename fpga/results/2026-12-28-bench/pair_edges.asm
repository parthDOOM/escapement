; Two pins of pseudo-random levels, an edge every 37 ticks on pin 2 and random data on pin 1, for ever: the takeover bench's
; first program (pairbench.py). Everything it drives follows from the start of the run, so two runs are equal tick for tick.
.entry 0, main
.own 1, 0
.own 2, 0
.equ STEP, 37
main:
    MOVI  r4, 0x1D35               ; the generator's state: x -> x * 33 + 0x2F1B
    MOVI  r5, 0
    ADDT  400
word:
    MOV   r0, r4                   ; the next word
    SHL   r4, 5
    ADD   r4, r0
    ADDI  r4, 0x2F1B
    LDSH  r4
    LDLC  32
loop:                              ; (the bench writes an illegal word here to crash one copy)
    ADDT  STEP
    EMITX 2, LSB, 2                ; pin 1: the next bit
    XOR   r5, r4
    ADDT  STEP
    EMIT  4, 4, 4                  ; pin 2: a clock
    ADDT  4
    EMIT  4, 0, 4
    DJNZ  loop
    JMP   word
