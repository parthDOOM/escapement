; A counter that is told what to do over a UART: the test fixture of scripts/once.py. It is not one of the library's
; programs. The rules of its wire, both ways 8N1, least significant bit first, BIT ticks a bit:
;
;   request, two bytes   c, and c with every bit inverted
;       c = 0            ask
;       c = 1 to 127     do command c: add one to the value. Commands are numbered 1, 2, 3, ... in a session
;   answer, three bytes  n, v, and n ^ v ^ 0xFF
;       n                the number of the last command that was done. Bit 7 is set if this request was refused
;       v                the value
;
; The command after the last one is done. The last one again is answered and not done again, so a peer that got no answer
; can repeat it. Any other number is refused. A request that is cut short or does not match its second byte gets no answer.
;
; The value and the number of the last command are one word of the tape, so neither can change without the other. That word
; is stored twice, with other work between, because a stop of a pair's driving copy can take one store (docs/32). Nothing is
; kept in a register from one request to the next, so a copy that is started alone knows what the other knows.
.default CTX, 0
.default BIT, 50
.default TX_PIN, 0
.default RX_PIN, 1
.default STATE, 0x10                        ; the word: [15:8] the last command, [7:0] the value
.default START, 40
.equ TX, 1 << TX_PIN
.equ RX, 1 << RX_PIN
.assert BIT >= 40, "a bit of 40 ticks or more"

.entry CTX, main
.own   TX_PIN, CTX
.tape  STATE, START

main:
    ADDT  16
    EMIT  TX, TX, TX         ; the line idle
idle:
    RDTIME r1
    SETT  r1
    ADDT  0xFFFFFF
    WAITP RX, 0
    JNZ   idle               ; nobody
    CALL  rxbyte
    MOV   r4, r0
    ADDT  3 * BIT            ; from the middle of the stop bit
    WAITP RX, 0
    JNZ   idle               ; cut short
    CALL  rxbyte
    XOR   r0, r4
    CMPI  r0, 0xFF
    JNZ   idle               ; spoilt
    MOVI  r3, STATE
    LDT   r5, r3, 0
    MOV   r1, r5
    SHR   r1, 8              ; the last command
    CMPI  r4, 0
    JZ    answer             ; a question
    CMP   r4, r1
    JZ    answer             ; done already
    ADDI  r1, 1
    CMP   r4, r1
    JNZ   refuse
    SHL   r5, 24
    SHR   r5, 24
    ADDI  r5, 1              ; the value
    MOV   r2, r4
    SHL   r2, 8
    OR    r5, r2
    STT   r5, r3, 0
    MOVI  r4, 0
    MOVI  r2, 0
    STT   r5, r3, 0
    JMP   answer
refuse:
    MOVI  r2, 0x8000
    OR    r5, r2
answer:                      ; r5 = n << 8 | v
    MOV   r0, r5
    SHR   r0, 8              ; n
    MOV   r2, r5
    SHL   r2, 24
    SHR   r2, 24             ; v
    MOV   r4, r0
    XOR   r4, r2
    MOVI  r1, 0xFF
    XOR   r4, r1             ; the third byte
    SHL   r4, 16
    SHL   r2, 8
    OR    r4, r2
    OR    r4, r0
    RDTIME r1
    SETT  r1
    ADDT  2 * BIT
    MOVI  r3, 3
byte:
    MOV   r2, r4
    SHL   r2, 24
    SHR   r2, 23             ; a start bit 0, eight of data
    ADDI  r2, 0x200          ; the stop bit
    LDSH  r2
    LDLC  10
bit:
    EMITX TX, LSB, TX
    ADDT  BIT
    DJNZ  bit
    SHR   r4, 8
    MOVI  r2, 1
    SUB   r3, r2
    JNZ   byte
    WAITT                    ; the last stop bit has ended
    JMP   idle

rxbyte:                      ; the start bit fell three slots before the RDTIME
    RDTIME r1
    ADDI  r1, (3 * BIT) // 2 - 14
    SETT  r1
    LDLC  8
rbit:
    SAMPLE RX_PIN, LSB
    ADDT  BIT
    DJNZ  rbit
    WAITT                    ; the middle of the stop bit
    GETI  r0
    SHR   r0, 24
    RET
