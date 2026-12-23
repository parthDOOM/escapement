; ISO/IEC 7816-3 smart card reader (the interface device, or terminal), T = 0: the chip clocks
; the card, resets it, reads its answer to reset in either convention, and carries T = 0's
; characters both ways with the error signal and repetition T = 0 makes mandatory. Reference:
; ETSI TS 102 221 V18.4.0 (2026-05), which specifies the electrical layer, the character frame
; and T = 0 as ISO/IEC 7816-3 does: CLK 1 to 5 MHz, high 40 to 60% of the period (5.1.4);
; a character is a start bit, 8 data bits and even parity, each edge (n +- 0.2) etu after
; the start bit's leading edge, the convention given by TS (7.2.1); 12 etu at least between
; the leading edges of consecutive characters (7.2.2.1); a receiver that finds the parity
; wrong holds I/O low from (10.5 +- 0.2) etu for 1 to 2 etu, the sender looks at (11 +- 0.2)
; etu and sends the character again 2 etu later at the earliest (7.2.2.4). The reset (RST
; low for 400 clock cycles at least) is ISO/IEC 7816-3's, which TS 102 221 refers to.
;
; Two contexts. CTX_CLK drives CLK, a period of CP ticks, high half of it. CTX drives RST and
; I/O (open drain, the board's pull-up holds it high) and counts an etu as 372 periods of CLK
; (F = 372, D = 1: no PPS exchange, so the default holds).
;
; Host (mailbox, context CTX), one word each:
;   to the program:   [31:24] = 1: reset the card (RST low RST_CLKS cycles, then high); the
;                     next character is taken as TS, which sets the convention
;                     [31:24] = 2: send the byte in [7:0]
;   from the program: [7:0] a byte the card sent, its parity right (TS as '3B' or '3F')
;                     0x100 | levels: a first character after the reset that is no TS
;                     0x200 | levels: a byte the card refused TRIES times: given up, and
;                     the program then drops send words and the line until a reset
; A character of the card's with its parity wrong is refused (the error signal) and not
; passed on: the card sends it again. T = 0's commands and procedure bytes, and the answer
; to reset's structure, are the host's: the program carries characters.
;
; Receiving: WAITP finds the start bit's leading edge (about 12 ticks before the RDTIME two
; slots after it, as in uart_rx.asm), and SAMPLE events take the 10 bits at (n + 0.5) etu.
; The wait for the next one starts at 10.5 etu, once the parity bit is over (a low parity bit
; read as the next start bit lost the character after it, found by the cases).
; Sending: DRIVE events at whole etu from the leading edge; I/O is let go at 10 etu and looked
; at at 11. Between characters the program waits on I/O in windows of POLL ticks and looks
; at the mailbox between them.
;
; Registers: r0 the character; r1, r2 scratch (r2 the attempts, times 256, while sending);
; r3 the last character's leading edge (a tick), either way. Tape: TAPE the state (0 direct
; convention, 1 inverse, 2 waiting for TS, 3 stopped: given up until a reset), TAPE + 1 the
; error signals sent, TAPE + 2 the refusals seen.

.default CTX, 0
.default CTX_CLK, 1
.default CLK_KHZ, 25000
.default CP, 20                          ; CLK's period, ticks: 1.25 MHz at 25 MHz
.default PIN_IO, 0
.default PIN_CLK, 1
.default PIN_RST, 2
.default RST_CLKS, 500                   ; RST low, clock cycles (400 at least)
.default TRIES, 5                        ; attempts at a character the card refuses
.default TAPE, 0xE0
.equ ETU, 372 * CP                       ; ticks
.equ HALF, CP // 2
.equ IO, 1 << PIN_IO
.equ CLK, 1 << PIN_CLK
.equ RST, 1 << PIN_RST
.equ LEAD, 24
.equ POLL, 2000                          ; the wait on I/O between looks at the mailbox
.assert CP % 2 == 0, the CLK period must be an even number of ticks (high half of it)
.assert CP >= 20, "the clock loop takes five instructions (20 ticks) a period"
.assert CLK_KHZ >= CP * 1000, CLK must be 1 MHz at least
.assert CLK_KHZ <= CP * 5000, CLK must be 5 MHz at most
.assert RST_CLKS >= 400, RST must be low for 400 clock cycles at least
.assert TRIES >= 1, at least one attempt

.entry CTX, main
.entry CTX_CLK, clock
.own   PIN_IO, CTX
.own   PIN_RST, CTX
.own   PIN_CLK, CTX_CLK
.od    PIN_IO
.tape  TAPE, 2
.tape  TAPE + 1, 0
.tape  TAPE + 2, 0

clock:
    ADDT  40
ck:
    EMIT  CLK, CLK, CLK
    ADDT  HALF
    EMIT  CLK, 0, CLK
    ADDT  HALF
    JMP   ck

main:
    ADDT  40
    EMIT  IO | RST, IO, IO | RST         ; I/O let go, RST low
    MOVI  r3, 0
idle:
    RDTIME r1
    ADDI  r1, POLL
    SETT  r1
    WAITP IO, 0                          ; a start bit (Z), or the window's end
    JZ    rx
    RXREADY
    JZ    idle                           ; no word from the host
    POP   r0
    MOV   r1, r0
    SHR   r1, 24
    CMPI  r1, 2
    JZ    send
    CMPI  r1, 1
    JNZ   idle                           ; no such word: ignored
reset:
    RDTIME r1
    ADDI  r1, LEAD
    SETT  r1
    EMIT  RST, 0, RST                    ; RST low (already, at the first reset)
    ADDT  RST_CLKS * CP
    EMIT  RST, RST, RST                  ; RST high: the card answers
    MOVI  r2, 0
    MOVI  r1, 2
    STT   r1, r2, TAPE                   ; the next character is TS
    WAITT
    RDTIME r3
    JMP   idle

rx:
    RDTIME r3                            ; the leading edge was about 12 ticks before
    MOV   r1, r3
    ADDI  r1, ETU // 2 - 12
    SETT  r1                             ; the start bit's middle
    LDLC  9
rbit:
    SAMPLE PIN_IO, LSB
    ADDT  ETU
    DJNZ  rbit
    SAMPLE PIN_IO, LSB                   ; the parity, at 9.5 etu
    WAITT
    GETI  r0                             ; ish[31:22]: the start bit, 8 bits, the parity
    ADDT  ETU                            ; tmr: 10.5 etu
    SHR   r0, 22
    TSTI  r0, 1
    JNZ   done                           ; the start bit was not low: a glitch
    SHR   r0, 1                          ; [7:0] the 8 levels, [8] the parity's
    MOVI  r2, 0
    LDT   r1, r2, TAPE
    CMPI  r1, 3
    JZ    done                           ; stopped: nothing until a reset
    CMPI  r1, 2
    JNZ   check
    MOV   r2, r0                         ; TS: '3B' reads 0x3B (direct), '3F' 0x03 (inverse)
    SHL   r2, 24
    SHR   r2, 24
    MOVI  r1, 0
    CMPI  r2, 0x3B
    JZ    found
    MOVI  r1, 1
    CMPI  r2, 0x03
    JZ    found
    MOVI  r1, 0x100                      ; no TS
    OR    r2, r1
    PUSH  r2
    JMP   done
found:
    MOVI  r2, 0
    STT   r1, r2, TAPE
check:
    CALL  par                            ; r1[0]: the parity of the 9 levels
    MOVI  r2, 0
    LDT   r2, r2, TAPE
    XOR   r1, r2                         ; 0: right (direct even, inverse odd)
    TSTI  r1, 1
    JNZ   bad
    TSTI  r2, 1
    JZ    give
    CALL  inv
give:
    SHL   r0, 24
    SHR   r0, 24
    PUSH  r0
done:
    WAITT                                ; 10.5 etu: the parity bit is over, the line high
    JMP   idle
bad:
    EMIT  IO, 0, IO                      ; the error signal, from 10.5 etu
    ADDT  ETU + ETU // 2
    EMIT  IO, IO, IO                     ; to 12
    MOVI  r2, 0
    LDT   r1, r2, TAPE + 1
    ADDI  r1, 1
    STT   r1, r2, TAPE + 1
    ADDT  8                              ; and the line back high through the synchroniser
    WAITT
    JMP   idle

send:
    SHL   r0, 24
    SHR   r0, 24
    MOVI  r2, 0
    LDT   r1, r2, TAPE
    CMPI  r1, 3
    JZ    idle                           ; stopped: dropped
    TSTI  r1, 1
    JZ    level
    CALL  inv                            ; the inverse convention's levels
level:
    MOV   r1, r0                         ; r1[0]: the parity of the 8 levels, as par folds
    MOV   r2, r1                         ; it (inline: par is the receiver's alone, so
    SHR   r2, 4                          ; escert keeps its timing through the call)
    XOR   r1, r2
    MOV   r2, r1
    SHR   r2, 2
    XOR   r1, r2
    MOV   r2, r1
    SHR   r2, 1
    XOR   r1, r2
    MOVI  r2, 0
    LDT   r2, r2, TAPE
    XOR   r1, r2
    TSTI  r1, 1
    JZ    ready
    MOVI  r1, 0x100
    OR    r0, r1                         ; the parity's level high
ready:
    MOVI  r2, 0                          ; attempts, times 256 (so r2 is a tape base too)
    RDTIME r1
    SUB   r1, r3                         ; since the last leading edge (modulo 2^32: after a
    SHR   r1, 16                         ; long pause r3 itself would look like a tick to come)
    CMPI  r1, (12 * ETU >> 16) + 1
    JNC   again
    SETT  r3
    ADDT  12 * ETU                       ; 12 etu after the last leading edge
    WAITT
again:
    RDTIME r3
    ADDI  r3, LEAD
    SETT  r3                             ; this character's leading edge
    EMIT  IO, 0, IO                      ; the start bit
    ADDT  ETU
    LDSH  r0
    LDLC  9
sbit:
    EMITX IO, LSB, IO
    ADDT  ETU
    DJNZ  sbit
    EMIT  IO, IO, IO                     ; let go at 10 etu
    ADDT  ETU
    SAMPLE PIN_IO, LSB                   ; 11 etu: refused?
    GETI  r1
    SHR   r1, 31
    JNZ   idle                           ; high: taken
    LDT   r1, r2, TAPE + 2
    ADDI  r1, 1
    STT   r1, r2, TAPE + 2
    ADDI  r2, 0x100
    CMPI  r2, TRIES * 0x100
    JZ    giveup
    ADDT  2 * ETU                        ; 13 etu: 2 after the refusal
    WAITT
    JMP   again
giveup:
    MOVI  r1, 3
    STT   r1, r2, TAPE                   ; stopped (r2's low byte is 0)
    SHL   r0, 24
    SHR   r0, 24
    MOVI  r1, 0x200
    OR    r0, r1
    PUSH  r0
    JMP   idle

par:                                     ; r1[0] = the parity of r0's 9 bits; uses r2
    MOV   r1, r0
    MOV   r2, r1
    SHR   r2, 8
    XOR   r1, r2
    MOV   r2, r1
    SHR   r2, 4
    XOR   r1, r2
    MOV   r2, r1
    SHR   r2, 2
    XOR   r1, r2
    MOV   r2, r1
    SHR   r2, 1
    XOR   r1, r2
    RET

inv:                                     ; r0 = r0[7:0] complemented, its bit order reversed:
    MOVI  r1, 0xFF                       ; the inverse convention, either way; uses r1, r2
    XOR   r0, r1
    MOVI  r2, 0
    LDLC  8
irev:
    SHL   r2, 1
    SHR   r0, 1
    JNC   inext
    ADDI  r2, 1
inext:
    DJNZ  irev
    MOV   r0, r2
    RET
