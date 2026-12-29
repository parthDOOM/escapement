; i2c_regs: tt_um_sanojn_ttrpg_dice, program 1 of 2
; Written by `python -m escrtl` from the chip's Verilog; do not edit.
; Source: https://github.com/sanojn/tt06_ttrpg_dice at 9652a95, Jonas Nilsson, Apache-2.0.
;
; A0: uio_in[0], uio_out[0]
; A1: uio_in[1], uio_out[1]
; A2: uio_in[2]
; A3: uio_in[3]
; A4: uio_in[4]
; A7: rst_n
; A1: outputs
; addr[8]: r2
; i2c_dbyte[8]: r3
; i2c_addr_ok[1]: r1 bit 8
; i2c_wen[1]: r1 bit 9
; uio_oe_1[1]: r1 bit 10
; i2c_state[4]: tape 16
; i2c_counter[4]: tape 17

.equ CTX, 0
.equ FIRST, 64              ; the tick of the first sample, for both programs
.equ SYNC, 160              ; both have read what the other had before the step
.equ DONE, 160              ; both have left their new values on the tape
.default PERIOD, 196           ; ticks per clock of the chip
.default OUT, 194              ; ticks from a sample to its outputs
.assert PERIOD % 4 == 0, a wait for a tick ends on a grid of four
.assert PERIOD >= 196, the longest step has to fit

.entry CTX, start
.pair  CTX
.span  CTX
.own   1, CTX
.od    1

start:
    RDTIME r0
    SETT   r0
    ADDT   FIRST - 3 - CTX
    MOVI   r1, 0
    MOVI   r2, 0
    MOVI   r3, 0
loop:
    WAITT
step:
    GETP   r0
    STT    r0, r1, 0
    TSTI   r2, 8
    JZ     N304
    MOVI   r4, 15
    AND    r4, r2
    CMPI   r4, 8
    JNZ    N315
    ; ~n0 <= IOctrl'
    LDT    r4, r1, 3              ; IOctrl'
N301:
    STT    r4, r1, 26
    TSTI   r2, 8
    JNZ    N293
    TSTI   r1, 0x200              ; i2c_wen
    JZ     N293
    ; @mem <= cat(addr[0+:3], i2c_dbyte)
    MOVI   r5, 7
    AND    r5, r2
    STT    r3, r5, 8
N293:
    LDT    r5, r1, 1              ; F1
    TSTI   r5, 0x100
    JZ     N279
    ; i2c_dbyte <= 8'd0
    MOVI   r3, 0
    ; i2c_counter <= 4'd0
    MOVI   r4, 0
    STT    r4, r1, 17
    ; uio_oe_1 <= 1'd0; i2c_wen <= 1'd0; i2c_addr_ok <= 1'd0
    MOVI   r5, 0xf800
    AND    r1, r5
    TSTI   r0, 128
    JZ     N282
    ; i2c_state <= 4'd1
    MOVI   r5, 1
N280:
    STT    r5, r1, 16
N13:
    ADDT   SYNC
    WAITT
    STT    r2, r1, 5              ; addr for the other program
    STT    r1, r1, 6              ; F0 for the other program
    STT    r3, r1, 7              ; i2c_dbyte for the other program
    ; =reg <= cat(1'd0, not(uio_oe_1))
    MOVI   r5, 0
    TSTI   r1, 0x400              ; uio_oe_1
    JNZ    N3
    ADDI   r5, 2
N3:
    ADDT   OUT - SYNC
    EMITR  2, r5, 2
    ADDT   PERIOD - OUT - 0
    JMP    loop
N282:
    ; addr <= 8'd0
    MOVI   r2, 0
    ; i2c_state <= 4'd0
    MOVI   r5, 0
    JMP    N280
N279:
    TSTI   r5, 0x200
    JZ     N267
    ; i2c_dbyte <= 8'd0
    MOVI   r3, 0
    ; i2c_state <= 4'd0
    MOVI   r4, 0
    STT    r4, r1, 16
    ; i2c_counter <= 4'd0
    MOVI   r5, 0
    STT    r5, r1, 17
    ; uio_oe_1 <= 1'd0; i2c_wen <= 1'd0; i2c_addr_ok <= 1'd0
    MOVI   r4, 0xf800
    AND    r1, r4
    TSTI   r0, 128
    JNZ    N13
    ; addr <= 8'd0
    MOVI   r2, 0
    JMP    N13
N267:
    LDT    r5, r1, 2              ; i2c_scl_d'
    CMPI   r5, 8
    JNZ    N135
    TSTI   r0, 128
    JZ     N142
    LDT    r5, r1, 16             ; i2c_state
    TSTI   r5, 1
    JZ     N179
    TSTI   r5, 4
    JZ     N226
    CMPI   r5, 5
    JNZ    N239
    ; i2c_state <= cat(1'd0, i2c_counter[3+:1], 2'd1)
    MOVI   r4, 4
    LDT    r5, r1, 17             ; i2c_counter
    TSTI   r5, 8
    JZ     N250
    ADDI   r4, 2
N250:
    STT    r4, r1, 16
    ; uio_oe_1 <= 1'd0; i2c_wen <= i2c_counter[3+:1]
    MOVI   r4, 0xf900
    AND    r1, r4
    TSTI   r5, 8
    JZ     N244
    ADDI   r1, 0x200
N244:
    TSTI   r5, 8
    JZ     N241
    ; i2c_counter <= 4'd0
    MOVI   r4, 0
N240:
    STT    r4, r1, 17
    JMP    N13
N241:
    ; i2c_counter <= cat(i2c_counter[0+:3], 1'd0)
    MOV    r4, r5
    JMP    N240
N239:
    CMPI   r5, 7
    JNZ    N230
    ; addr <= add(addr, 8'd1)
    ADDI   r2, 1
    SHL    r2, 24
    SHR    r2, 24
    ; i2c_state <= 4'd8
    MOVI   r4, 8
    STT    r4, r1, 16
    ; i2c_counter <= 4'd0
    MOVI   r5, 0
    STT    r5, r1, 17
N228:
    ; i2c_wen <= 1'd0
    MOVI   r5, 0xfd00
    AND    r1, r5
    JMP    N13
N230:
    ; i2c_state <= 4'd0
    MOVI   r4, 0
    STT    r4, r1, 16
    JMP    N228
N226:
    CMPI   r5, 3
    JNZ    N187
    MOV    r5, r3
    SHR    r5, 1
    SHL    r5, 1
    CMPI   r5, 224
    JNZ    N197
    ; uio_oe_1 <= 1'd0
    MOVI   r5, 0xfb00
    AND    r1, r5
    TSTI   r1, 0x100              ; i2c_addr_ok
    JZ     N212
    ; addr <= i2c_dbyte
    MOV    r2, r3
    ; i2c_state <= 4'd4
    MOVI   r4, 4
    STT    r4, r1, 16
N200:
    ; i2c_addr_ok <= 1'd1
    MOVI   r4, 0xfe00
    AND    r1, r4
    ADDI   r1, 0x100
N188:
    ; i2c_counter <= 4'd0
    MOVI   r4, 0
N60:
    STT    r4, r1, 17
N15:
    ; i2c_wen <= 1'd0
    MOVI   r4, 0xfd00
N14:
    AND    r1, r4
    JMP    N13
N212:
    ; i2c_state <= cat(1'd1, i2c_dbyte[0+:1], i2c_dbyte[0+:1], 1'd0)
    MOVI   r5, 1
    TSTI   r3, 1
    JZ     N208
    ADDI   r5, 2
N208:
    TSTI   r3, 1
    JZ     N205
    ADDI   r5, 4
N205:
    STT    r5, r1, 16
    TSTI   r3, 1
    JZ     N201
    ; i2c_dbyte <= ~n0
    MOV    r3, r4
    JMP    N200
N201:
    ; i2c_dbyte <= 8'd224
    MOVI   r3, 224
    JMP    N200
N197:
    TSTI   r1, 0x100              ; i2c_addr_ok
    JZ     N190
    ; addr <= i2c_dbyte
    MOV    r2, r3
    ; i2c_state <= 4'd4
    MOVI   r4, 4
    STT    r4, r1, 16
    ; uio_oe_1 <= 1'd0
    MOVI   r5, 0xfb00
    AND    r1, r5
    JMP    N188
N190:
    ; i2c_state <= 4'd0
    MOVI   r4, 0
    STT    r4, r1, 16
    JMP    N188
N187:
    CMPI   r5, 1
    JNZ    N184
    ; i2c_state <= 4'd1
    MOVI   r4, 1
N28:
    STT    r4, r1, 16
    ; uio_oe_1 <= 1'd0
    MOVI   r5, 0xfb00
    AND    r1, r5
    JMP    N15
N184:
    CMPI   r5, 9
    JNZ    N25
    ; i2c_dbyte <= ~n0
    MOV    r3, r4
    ; i2c_state <= 4'd7
    MOVI   r5, 7
    STT    r5, r1, 16
    JMP    N15
N25:
    ; i2c_state <= 4'd0
    MOVI   r4, 0
N24:
    STT    r4, r1, 16
    JMP    N15
N179:
    TSTI   r5, 4
    JZ     N169
    CMPI   r5, 6
    JNZ    N172
    ; addr <= add(addr, 8'd1)
    ADDI   r2, 1
    SHL    r2, 24
    SHR    r2, 24
N170:
    ; i2c_state <= 4'd4
    MOVI   r4, 4
    JMP    N28
N172:
    CMPI   r5, 4
    JNZ    N25
    JMP    N170
N169:
    CMPI   r5, 0
    JNZ    N167
N22:
    ; i2c_dbyte <= 8'd0
    MOVI   r3, 0
    ; i2c_state <= 4'd0
    MOVI   r4, 0
    STT    r4, r1, 16
    ; i2c_counter <= 4'd0
    MOVI   r5, 0
    STT    r5, r1, 17
    ; uio_oe_1 <= 1'd0; i2c_addr_ok <= 1'd0
    MOVI   r4, 0xfa00
N16:
    AND    r1, r4
    JMP    N15
N167:
    CMPI   r5, 8
    JNZ    N151
    LDT    r4, r1, 17             ; i2c_counter
    TSTI   r4, 8
    JZ     N161
    ; i2c_state <= 4'd9
    MOVI   r4, 9
    JMP    N28
N161:
    TSTI   r3, 128
    JZ     N157
    ; uio_oe_1 <= 1'd0
    MOVI   r4, 0xfb00
    AND    r1, r4
N154:
    ; i2c_dbyte <= cat(1'd0, i2c_dbyte[0+:7])
    SHL    r3, 25
    SHR    r3, 24
    ; i2c_state <= 4'd8
    MOVI   r4, 8
    JMP    N24
N157:
    ; uio_oe_1 <= 1'd1
    MOVI   r4, 0xfb00
    AND    r1, r4
    ADDI   r1, 0x400
    JMP    N154
N151:
    CMPI   r5, 2
    JNZ    N25
    ; i2c_state <= cat(1'd1, i2c_counter[3+:1], 2'd0)
    MOVI   r4, 1
    LDT    r5, r1, 17             ; i2c_counter
    TSTI   r5, 8
    JZ     N144
    ADDI   r4, 2
N144:
    STT    r4, r1, 16
    ; uio_oe_1 <= 1'd0
    MOVI   r4, 0xfb00
    JMP    N16
N142:
    ; addr <= 8'd0
    MOVI   r2, 0
    ; i2c_dbyte <= 8'd0
    MOVI   r3, 0
    ; i2c_state <= 4'd0
    MOVI   r4, 0
    STT    r4, r1, 16
    ; i2c_counter <= 4'd0
    MOVI   r5, 0
    STT    r5, r1, 17
    ; uio_oe_1 <= 1'd0; i2c_wen <= 1'd0; i2c_addr_ok <= 1'd0
    MOVI   r4, 0xf800
    JMP    N14
N135:
    TSTI   r0, 128
    JZ     N23
    LDT    r4, r1, 16             ; i2c_state
    TSTI   r4, 1
    JZ     N80
    TSTI   r4, 4
    JZ     N119
    CMPI   r4, 7
    JNZ    N122
    ; addr <= add(addr, 8'd1)
    ADDI   r2, 1
    SHL    r2, 24
    SHR    r2, 24
    ; i2c_state <= 4'd8
    MOVI   r4, 8
N109:
    STT    r4, r1, 16
N103:
    ; i2c_counter <= 4'd0
    MOVI   r5, 0
N32:
    STT    r5, r1, 17
    JMP    N15
N122:
    CMPI   r4, 5
    JNZ    N25
    ; i2c_state <= 4'd5
    MOVI   r4, 5
    JMP    N28
N119:
    CMPI   r4, 3
    JNZ    N102
    MOV    r4, r3
    SHR    r4, 1
    SHL    r4, 1
    CMPI   r4, 224
    JNZ    N112
N108:
    ; i2c_state <= 4'd3
    MOVI   r4, 3
    STT    r4, r1, 16
    ; uio_oe_1 <= 1'd1
    MOVI   r5, 0xfb00
    AND    r1, r5
    ADDI   r1, 0x400
    JMP    N103
N112:
    TSTI   r1, 0x100              ; i2c_addr_ok
    JNZ    N108
    ; i2c_state <= 4'd0
    MOVI   r4, 0
    JMP    N109
N102:
    CMPI   r4, 1
    JNZ    N88
    ; uio_oe_1 <= 1'd0
    MOVI   r4, 0xfb00
    AND    r1, r4
    CMPI   r5, 7
    JNZ    N89
    ; i2c_dbyte <= cat(i2c_sda_d'[0+:1], i2c_dbyte[0+:7])
    SHL    r3, 25
    SHR    r3, 24
    LDT    r4, r1, 4              ; i2c_sda_d'
    TSTI   r4, 1
    JZ     N90
    ADDI   r3, 1
N90:
    ; i2c_state <= 4'd2
    MOVI   r5, 2
N65:
    STT    r5, r1, 16
    ; i2c_counter <= add(i2c_counter, 4'd1)
    LDT    r4, r1, 17             ; i2c_counter
    ADDI   r4, 1
    SHL    r4, 28
    SHR    r4, 28
    JMP    N60
N89:
    ; i2c_state <= 4'd1
    MOVI   r4, 1
    JMP    N24
N88:
    CMPI   r4, 9
    JNZ    N25
    CMPI   r5, 7
    JNZ    N81
    LDT    r4, r1, 4              ; i2c_sda_d'
    TSTI   r4, 1
    JNZ    N25
N81:
    ; i2c_state <= 4'd9
    MOVI   r4, 9
    JMP    N24
N80:
    TSTI   r4, 4
    JZ     N51
    CMPI   r4, 4
    JNZ    N58
    ; uio_oe_1 <= 1'd0
    MOVI   r4, 0xfb00
    AND    r1, r4
    CMPI   r5, 7
    JNZ    N59
    ; i2c_dbyte <= cat(i2c_sda_d'[0+:1], i2c_dbyte[0+:7])
    SHL    r3, 25
    SHR    r3, 24
    LDT    r4, r1, 4              ; i2c_sda_d'
    TSTI   r4, 1
    JZ     N66
    ADDI   r3, 1
N66:
    ; i2c_state <= 4'd5
    MOVI   r5, 5
    JMP    N65
N59:
    ; i2c_state <= 4'd4
    MOVI   r4, 4
    JMP    N24
N58:
    CMPI   r4, 6
    JNZ    N25
    ; i2c_state <= 4'd6
    MOVI   r4, 6
    STT    r4, r1, 16
    ; uio_oe_1 <= 1'd1
    MOVI   r5, 0xfb00
    AND    r1, r5
    ADDI   r1, 0x400
    JMP    N15
N51:
    CMPI   r4, 0
    JZ     N22
    CMPI   r4, 8
    JNZ    N31
    TSTI   r3, 128
    JZ     N43
    ; uio_oe_1 <= 1'd0
    MOVI   r4, 0xfb00
    AND    r1, r4
N40:
    ; i2c_state <= 4'd8
    MOVI   r4, 8
    STT    r4, r1, 16
    CMPI   r5, 7
    JNZ    N15
    ; i2c_counter <= add(i2c_counter, 4'd1)
    LDT    r5, r1, 17             ; i2c_counter
    ADDI   r5, 1
    SHL    r5, 28
    SHR    r5, 28
    JMP    N32
N43:
    ; uio_oe_1 <= 1'd1
    MOVI   r4, 0xfb00
    AND    r1, r4
    ADDI   r1, 0x400
    JMP    N40
N31:
    CMPI   r4, 2
    JNZ    N25
    ; i2c_state <= 4'd2
    MOVI   r4, 2
    JMP    N28
N23:
    ; addr <= 8'd0
    MOVI   r2, 0
    JMP    N22
N315:
    CMPI   r4, 9
    JNZ    N310
    ; ~n0 <= cat(F1[10+:1], 7'd0)
    LDT    r4, r1, 1              ; F1
    SHL    r4, 21
    SHR    r4, 31
    JMP    N301
N310:
    CMPI   r4, 10
    JNZ    N305
    ; ~n0 <= cat(0, 1, 2, 3, 4, 3'd2)
    MOVI   r4, 31
    AND    r4, r0
    ADDI   r4, 64
    JMP    N301
N305:
    ; ~n0 <= 8'd0
    MOVI   r4, 0
    JMP    N301
N304:
    ; ~n0 <= mem(mem, addr[0+:3])
    MOVI   r4, 7
    AND    r4, r2
    LDT    r4, r4, 8              ; mem[addr[0+:3]]
    JMP    N301
