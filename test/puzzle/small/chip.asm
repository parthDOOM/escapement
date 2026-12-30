; small: the puzzle chip of 2026, from Verilog written after its layout
; Written by `python -m escrtl` from the chip's Verilog; do not edit.
;
; B0: clk
; B1: rst_n
; B2: enable
; B3: I
; A0, A1, A2, A3, A4, A5, A6, A7, B4: outputs
;
; was B0[1]: r2, the pins at the last step
; replying[1]: r1 bit 8
; bad[1]: r1 bit 9
; touch[1]: r1 bit 10
; success[1]: r1 bit 11
; k[7]: tape 0
; b[4]: tape 1
; sel[3]: tape 2
; ones[7]: tape 3
; twos[5]: tape 4
; colc[22]: tape 5
; regc[22]: tape 6
; c[4]: tape 7
; rowc[2]: tape 8
; last[13]: tape 9
; ~n0: tape 139

.equ CTX, 0
.equ HLP, 1
.equ STEP, 450               ; ticks of the longest step, with the jump back to the poll
.equ PERIOD, 478             ; shortest time from one change of the pins to the next
.default LAT, 9

.bank  CTX
.entry CTX, start
.pair  CTX
.span  CTX
.entry HLP, helper
.pair  HLP
.own   B4, CTX
.own   0, HLP
.own   1, HLP
.own   2, HLP
.own   3, HLP
.own   4, HLP
.own   5, HLP
.own   6, HLP
.own   7, HLP
.tape 10, 0x28, 0x2A, 0x20, 0x54, 0x57, 0x14F, 0x120, 0x253, 0x354, 0x341, 0x452, 0x53, 0x20, 0x52A, 0x29, 0x00
.tape 26, 0x154, 0x252, 0x259, 0x320, 0x341, 0x447, 0x41, 0x49, 0x54E, 0x100, 0x100, 0x100, 0x100, 0x200, 0x200, 0x300
.tape 42, 0x445, 0x4D, 0x50, 0x554, 0x159, 0x620, 0x653, 0x64B, 0x459, 0x200, 0x200, 0x400, 0x500, 0x00, 0x500, 0x100
.tape 58, 0x642, 0x449, 0x447, 0x420, 0x442, 0x441, 0x44E, 0x547, 0x500, 0x500, 0x100, 0x600, 0x600, 0x600, 0x400, 0x700
.tape 74, 0x754, 0x757, 0x14F, 0x122, 0x14E, 0x14F, 0x154, 0x120, 0x654, 0x44F, 0x755, 0x843, 0x848, 0x100, 0x900, 0x900
.tape 90, 0x900, 0x600, 0x600, 0x600, 0x400, 0x700, 0x800, 0x800, 0x100, 0x900, 0x900, 0xA00, 0x400, 0x400, 0x400, 0x400
.tape 106, 0x700, 0x800, 0x800, 0x100, 0x100, 0x900, 0xA00, 0xA00, 0x400, 0x400, 0x400, 0x700, 0x700, 0x700, 0x100, 0x900
.tape 122, 0x900, 0xA00, 0x400, 0x400, 0x400, 0x400, 0x400, 0x400, 0x400

; ---- the other bank: its inputs go to the tape for the chip, the chip's outputs come from there
.equ OB, 138
helper:
    MOVI   r1, 0
    RDTIME r2
    SETT   r2
    ADDT   4
h_loop:
    LDT    r0, r1, OB
    ADDT   10
    EMITR  0xFF, r0, 0xFF
    JMP    h_loop

; ---- the chip
start:
    MOVI   r1, 0
    GETP   r0
    MOV    r2, r0
    JMP    step
again:
loop:
    GETP   r0
    CMP    r0, r2
    JZ     loop
step:
    ; ~n0 <= add(twos, cat(eq(colc[0+:2], 2'd1), 4'd0))
    LDT    r3, r1, 4              ; twos
    MOVI   r4, 0
    LDT    r5, r1, 5              ; colc
    SHL    r5, 30
    SHR    r5, 30
    CMPI   r5, 1
    JNZ    N323
    ADDI   r4, 1
N323:
    ADD    r3, r4
    SHL    r3, 27
    SHR    r3, 27
    STT    r3, r1, 139
    TSTI   r2, 1                  ; was B0
    JZ     N317
N44:
    TSTI   r0, 2
    JNZ    N20
N42:
    ; k <= 7'd0
    MOVI   r3, 0
    STT    r3, r1, 0
    ; b <= 4'd0
    MOVI   r4, 0
    STT    r4, r1, 1
    ; sel <= 3'd0
    MOVI   r5, 0
    STT    r5, r1, 2
    ; ones <= 7'd0
    MOVI   r3, 0
    STT    r3, r1, 3
    ; twos <= 5'd0
    MOVI   r3, 0
    STT    r3, r1, 4
    ; colc <= 22'd0
    MOVI   r3, 0
    STT    r3, r1, 5
    ; regc <= 22'd0
    MOVI   r3, 0
    STT    r3, r1, 6
    ; c <= 4'd0
    MOVI   r3, 0
    STT    r3, r1, 7
    ; rowc <= 2'd0
    MOVI   r3, 0
    STT    r3, r1, 8
    ; last <= 13'd0
    MOVI   r3, 0
    STT    r3, r1, 9
    ; replying <= 1'd0; success <= 1'd0; bad <= 1'd0; touch <= 1'd0
    MOVI   r3, 0xf000
    AND    r1, r3
N20:
    TSTI   r1, 0x100              ; replying
    JZ     N11
    ; =tape <= mem(rom, cat(b, sel))[0+:8]
    LDT    r3, r1, 1              ; b
    LDT    r4, r1, 2              ; sel
    SHL    r4, 4
    ADD    r3, r4
    LDT    r3, r3, 10             ; rom[cat(b, sel)]
    SHL    r3, 24
    SHR    r3, 24
N10:
    STT    r3, r1, 138            ; the outputs of the other bank
    ; =reg <= cat(4'd0, success)
    MOVI   r5, 0
    TSTI   r1, 0x800              ; success
    JZ     N5
    ADDI   r5, 16
N5:
    RDTIME r3
    SETT   r3
    ADDT   LAT
    EMITR  16, r5, 16
    MOV    r2, r0
    JMP    again
N11:
    ; =tape <= 8'd0
    MOVI   r3, 0
    JMP    N10
N317:
    TSTI   r0, 1
    JZ     N44
    TSTI   r0, 2
    JZ     N42
    LDT    r4, r1, 0              ; k
    CMPI   r4, 121
    JNZ    N262
    ; k <= 7'd121
    MOVI   r3, 121
    STT    r3, r1, 0
    TSTI   r1, 0x100              ; replying
    JZ     N299
    LDT    r5, r1, 1              ; b
    CMPI   r5, 15
    JNZ    N302
    ; b <= 4'd15
    MOVI   r3, 15
N300:
    STT    r3, r1, 1
N265:
    ; replying <= 1'd1
    MOVI   r3, 0xfe00
    AND    r1, r3
    ADDI   r1, 0x100
    JMP    N20
N302:
    ; b <= add(b, 4'd1)
    MOV    r3, r5
    ADDI   r3, 1
    JMP    N300
N299:
    LDT    r5, r1, 3              ; ones
    CMPI   r5, 0
    JNZ    N295
    ; sel <= 3'd2
    MOVI   r5, 2
N278:
    STT    r5, r1, 2
    LDT    r3, r1, 4              ; twos
    CMPI   r3, 22
    JNZ    N267
    TSTI   r1, 0x200              ; bad
    JZ     N272
N267:
    ; success <= 1'd0
    MOVI   r3, 0xf700
    AND    r1, r3
    JMP    N265
N272:
    TSTI   r1, 0x400              ; touch
    JNZ    N267
    ; success <= 1'd1
    MOVI   r3, 0xf700
    AND    r1, r3
    ADDI   r1, 0x800
    JMP    N265
N295:
    CMPI   r5, 121
    JNZ    N292
    ; sel <= 3'd3
    MOVI   r5, 3
    JMP    N278
N292:
    ; sel <= cat(or(not(eq(twos, 5'd22)), bad), 1'd0, and(not(or(not(eq(twos, 5'...
    MOVI   r5, 0
    LDT    r3, r1, 4              ; twos
    CMPI   r3, 22
    JNZ    N286
    TSTI   r1, 0x200              ; bad
    JZ     N285
N286:
    ADDI   r5, 1
N285:
    CMPI   r3, 22
    JNZ    N278
    TSTI   r1, 0x200              ; bad
    JNZ    N278
    TSTI   r1, 0x400              ; touch
    JZ     N278
    ADDI   r5, 4
    JMP    N278
N262:
    TSTI   r1, 0x100              ; replying
    JZ     N253
    LDT    r3, r1, 1              ; b
    CMPI   r3, 15
    JNZ    N256
    ; b <= 4'd15
    MOVI   r5, 15
N254:
    STT    r5, r1, 1
    JMP    N20
N256:
    ; b <= add(b, 4'd1)
    MOV    r5, r3
    ADDI   r5, 1
    JMP    N254
N253:
    TSTI   r0, 4
    JZ     N20
    TSTI   r0, 8
    JZ     N79
    ; ones <= add(ones, 7'd1)
    LDT    r3, r1, 3              ; ones
    ADDI   r3, 1
    SHL    r3, 25
    SHR    r3, 25
    STT    r3, r1, 3
    ; twos <= sub(sub(add(~n0, cat(eq(shr(regc, cat(1'd0, mem(rom, k)[8+:4]))[0+:...
    MOVI   r3, 0
    LDT    r5, r1, 0              ; k
    LDT    r5, r5, 10             ; rom[k]
    SHR    r5, 8
    SHL    r5, 1
    LDT    r4, r1, 6              ; regc
    TSTI   r5, 1
    JZ     N235
    SHR    r4, 1
N235:
    TSTI   r5, 2
    JZ     N232
    SHR    r4, 2
N232:
    TSTI   r5, 4
    JZ     N229
    SHR    r4, 4
N229:
    TSTI   r5, 8
    JZ     N226
    SHR    r4, 8
N226:
    TSTI   r5, 16
    JZ     N223
    SHR    r4, 16
N223:
    SHL    r4, 30
    SHR    r4, 30
    CMPI   r4, 2
    JNZ    N218
    ADDI   r3, 1
N218:
    STT    r3, r1, 140            ; parked
    MOVI   r3, 0
    CMPI   r4, 1
    JNZ    N213
    ADDI   r3, 1
N213:
    STT    r3, r1, 141            ; parked
    LDT    r3, r1, 139            ; ~n0
    LDT    r4, r1, 141            ; parked
    ADD    r3, r4
    SHL    r3, 27
    SHR    r3, 27
    MOVI   r4, 0
    LDT    r5, r1, 5              ; colc
    SHL    r5, 30
    SHR    r5, 30
    CMPI   r5, 2
    JNZ    N200
    ADDI   r4, 1
N200:
    SUB    r3, r4
    SHL    r3, 27
    SHR    r3, 27
    LDT    r4, r1, 140            ; parked
    SUB    r3, r4
    SHL    r3, 27
    SHR    r3, 27
    STT    r3, r1, 4
    LDT    r4, r1, 9              ; last
    TSTI   r4, 0x400
    JZ     N189
N183:
    ; touch <= 1'd1
    MOVI   r3, 0xfb00
    AND    r1, r3
    ADDI   r1, 0x400
N180:
    LDT    r3, r1, 7              ; c
    CMPI   r3, 10
    JNZ    N160
    LDT    r3, r1, 8              ; rowc
    CMPI   r3, 3
    JNZ    N174
N172:
    ; bad <= 1'd1
    MOVI   r3, 0xfd00
    AND    r1, r3
    ADDI   r1, 0x200
N169:
    ; c <= 4'd0
    MOVI   r3, 0
    STT    r3, r1, 7
    ; rowc <= 2'd0
    MOVI   r3, 0
    STT    r3, r1, 8
    ; last <= cat(2'd2, last[0+:11])
    MOV    r3, r4
    SHL    r3, 21
    SHR    r3, 19
    ADDI   r3, 2
    STT    r3, r1, 9
N142:
    CMPI   r5, 3
    JNZ    N133
    ; colc <= cat(colc[2+:20], 2'd3)
    LDT    r4, r1, 5              ; colc
    SHL    r4, 14
    SHR    r4, 16
    LDT    r3, r1, 5              ; colc
    SHR    r3, 18
    ADDI   r3, 48
    SHL    r3, 16
N128:
    ADD    r3, r4
    STT    r3, r1, 5
    LDT    r5, r1, 0              ; k
    LDT    r5, r5, 10             ; rom[k]
    SHR    r5, 8
    SHL    r5, 1
    LDT    r4, r1, 6              ; regc
    TSTI   r5, 1
    JZ     N118
    SHR    r4, 1
N118:
    TSTI   r5, 2
    JZ     N115
    SHR    r4, 2
N115:
    TSTI   r5, 4
    JZ     N112
    SHR    r4, 4
N112:
    TSTI   r5, 8
    JZ     N109
    SHR    r4, 8
N109:
    TSTI   r5, 16
    JZ     N106
    SHR    r4, 16
N106:
    SHL    r4, 30
    SHR    r4, 30
    CMPI   r4, 3
    JZ     N49
    ; regc <= add(regc, shl(22'd1, cat(1'd0, mem(rom, k)[8+:4])))
    LDT    r4, r1, 6              ; regc
    MOVI   r3, 1
    TSTI   r5, 1
    JZ     N97
    SHL    r3, 1
N97:
    TSTI   r5, 2
    JZ     N94
    SHL    r3, 2
N94:
    TSTI   r5, 4
    JZ     N91
    SHL    r3, 4
N91:
    TSTI   r5, 8
    JZ     N88
    SHL    r3, 8
N88:
    TSTI   r5, 16
    JZ     N85
    SHL    r3, 16
N85:
    SHL    r3, 10
    SHR    r3, 10
    ADD    r4, r3
    SHL    r4, 10
    SHR    r4, 10
    STT    r4, r1, 6
N49:
    ; k <= add(k, 7'd1)
    LDT    r3, r1, 0              ; k
    ADDI   r3, 1
    SHL    r3, 25
    SHR    r3, 25
    STT    r3, r1, 0
    JMP    N20
N133:
    ; colc <= cat(colc[2+:20], add(colc[0+:2], 2'd1))
    LDT    r3, r1, 5              ; colc
    SHR    r3, 2
    MOV    r4, r5
    ADDI   r4, 1
    SHL    r4, 20
    JMP    N128
N174:
    CMPI   r3, 1
    JNZ    N172
    JMP    N169
N160:
    ; c <= add(c, 4'd1)
    LDT    r3, r1, 7              ; c
    ADDI   r3, 1
    SHL    r3, 28
    SHR    r3, 28
    STT    r3, r1, 7
    ; last <= cat(1'd1, last[0+:12])
    MOV    r3, r4
    SHL    r3, 20
    SHR    r3, 19
    ADDI   r3, 1
    STT    r3, r1, 9
    LDT    r4, r1, 8              ; rowc
    CMPI   r4, 3
    JNZ    N145
    ; rowc <= 2'd3
    MOVI   r4, 3
    STT    r4, r1, 8
    JMP    N142
N145:
    ; rowc <= add(rowc, 2'd1)
    MOV    r3, r4
    ADDI   r3, 1
    STT    r3, r1, 8
    JMP    N142
N189:
    TSTI   r4, 0x800
    JNZ    N183
    TSTI   r4, 0x1000
    JNZ    N183
    TSTI   r4, 1
    JNZ    N183
    JMP    N180
N79:
    LDT    r3, r1, 7              ; c
    CMPI   r3, 10
    JNZ    N64
    LDT    r3, r1, 8              ; rowc
    CMPI   r3, 2
    JZ     N70
    ; bad <= 1'd1
    MOVI   r3, 0xfd00
    AND    r1, r3
    ADDI   r1, 0x200
N70:
    ; c <= 4'd0
    MOVI   r3, 0
    STT    r3, r1, 7
    ; rowc <= 2'd0
    MOVI   r3, 0
    STT    r3, r1, 8
    ; last <= cat(2'd0, last[0+:11])
    LDT    r3, r1, 9              ; last
    SHL    r3, 21
N57:
    SHR    r3, 19
    STT    r3, r1, 9
    ; colc <= cat(colc[2+:20], colc[0+:2])
    LDT    r3, r1, 5              ; colc
    SHR    r3, 2
    MOV    r4, r5
    SHL    r4, 20
    ADD    r3, r4
    STT    r3, r1, 5
    JMP    N49
N64:
    ; c <= add(c, 4'd1)
    LDT    r3, r1, 7              ; c
    ADDI   r3, 1
    SHL    r3, 28
    SHR    r3, 28
    STT    r3, r1, 7
    ; last <= cat(1'd0, last[0+:12])
    LDT    r3, r1, 9              ; last
    SHL    r3, 20
    JMP    N57
